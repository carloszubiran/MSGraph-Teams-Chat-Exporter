"""
Fetch, format, and write Teams conversations to markdown.

Handles HTML→Markdown conversion specific to Teams message format,
including mentions, attachments, reactions, and system messages.
"""

import html
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .graph_client import GraphClient

# ── HTML → Markdown ──────────────────────────────────


def _html_to_md(html_body: str) -> str:
    """Convert Teams message HTML body to clean markdown."""
    text = html_body

    # Attachment placeholders (Teams wraps these in special divs)
    text = re.sub(
        r'<attachment[^>]*id="([^"]*)"[^>]*>.*?</attachment>',
        r"[📎 attachment: \1]",
        text,
        flags=re.DOTALL,
    )

    # Images
    text = re.sub(r'<img[^>]*>', "[🖼️ image]", text)

    # Mentions — Teams uses <at id="...">Name</at> or <mention>
    text = re.sub(r'<at[^>]*>(.*?)</at>', r"@\1", text)
    text = re.sub(r'<mention[^>]*>(.*?)</mention>', r"@\1", text)

    # Bold / italic
    text = re.sub(r'</?strong>', "**", text)
    text = re.sub(r'</?b>', "**", text)
    text = re.sub(r'</?em>', "*", text)
    text = re.sub(r'</?i>', "*", text)

    # Links
    text = re.sub(r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', r"[\2](\1)", text)

    # Line breaks
    text = re.sub(r"<br\s*/?>", "\n", text)

    # Paragraphs — double newline
    text = re.sub(r"</p>\s*<p[^>]*>", "\n\n", text)
    text = re.sub(r"<p[^>]*>", "", text)
    text = re.sub(r"</p>", "\n", text)

    # Divs — single newline
    text = re.sub(r"</div>\s*<div[^>]*>", "\n", text)
    text = re.sub(r"<div[^>]*>", "", text)
    text = re.sub(r"</div>", "\n", text)

    # Remove remaining HTML tags
    text = re.sub(r"<[^>]+>", "", text)

    # Decode HTML entities
    text = html.unescape(text)

    # Collapse excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Trim
    text = text.strip()

    return text


def _reaction_summary(reactions: list[dict]) -> str:
    """Build a compact reaction string like '👍 3  ❤️ 1'."""
    if not reactions:
        return ""
    parts = []
    for r in reactions:
        emoji = r.get("reactionType", "?")
        count = r.get("userIds", [])
        parts.append(f"{emoji} {len(count)}")
    return "  ".join(parts)


def _format_timestamp(ts: str) -> str:
    """Convert ISO timestamp to readable local time."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        local = dt.astimezone()
        return local.strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return ts[:19] if ts else ""


def _safe_name(from_data: Optional[dict]) -> str:
    """Extract sender display name."""
    if not from_data:
        return "Unknown"
    user = from_data.get("user") or {}
    return user.get("displayName") or from_data.get("application", {}).get(
        "displayName", "Unknown"
    )


def _slug(text: str, max_len: int = 60) -> str:
    """Create a filesystem-safe slug from a name."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len]


# ── Exporter ─────────────────────────────────────────


@dataclass
class ExportResult:
    chat_name: str
    file_path: str
    message_count: int
    chat_type: str  # "chat" or "channel"


class Exporter:
    """Orchestrates fetching and writing chat/channel exports."""

    def __init__(self, graph: GraphClient, exports_dir: Path):
        self.graph = graph
        self.exports_dir = exports_dir

    def _date_dir(self) -> Path:
        today = datetime.now().strftime("%Y-%m-%d")
        d = self.exports_dir / today
        d.mkdir(parents=True, exist_ok=True)
        return d

    async def export_chat(self, chat: dict) -> ExportResult:
        """Export a single chat's messages to markdown."""
        chat_id = chat["id"]
        topic = chat.get("topic") or "Untitled Chat"
        members = chat.get("members", [])
        member_names = [
            m.get("displayName", "Unknown") for m in members
            if m.get("displayName")
        ]

        messages = await self.graph.get_chat_messages(chat_id)

        # Build filename
        name_part = topic
        if not name_part or name_part == topic:
            # Try to build from member names
            others = [n for n in member_names[:3]]
            name_part = ", ".join(others) if others else topic
        filename = f"chat-{_slug(name_part)}.md"

        md = self._build_chat_markdown(
            title=f"Chat: {topic}",
            subtitle=f"Members: {', '.join(member_names[:8])}",
            chat_type="chat",
            messages=messages,
        )

        file_path = self._date_dir() / filename
        file_path.write_text(md, encoding="utf-8")
        return ExportResult(
            chat_name=topic or name_part,
            file_path=str(file_path),
            message_count=len(messages),
            chat_type="chat",
        )

    async def export_channel(
        self, team_id: str, channel: dict
    ) -> ExportResult:
        """Export a single channel's messages to markdown."""
        channel_id = channel["id"]
        channel_name = channel.get("displayName", "Unknown Channel")
        team_name = channel.get("_team_name", "Unknown Team")

        messages = await self.graph.get_channel_messages(team_id, channel_id)

        filename = f"channel-{_slug(team_name)}-{_slug(channel_name)}.md"

        md = self._build_chat_markdown(
            title=f"Channel: {team_name} / {channel_name}",
            subtitle=f"Team: {team_name}",
            chat_type="channel",
            messages=messages,
        )

        file_path = self._date_dir() / filename
        file_path.write_text(md, encoding="utf-8")
        return ExportResult(
            chat_name=f"{team_name} / {channel_name}",
            file_path=str(file_path),
            message_count=len(messages),
            chat_type="channel",
        )

    def _build_chat_markdown(
        self,
        title: str,
        subtitle: str,
        chat_type: str,
        messages: list[dict],
    ) -> str:
        """Build a complete markdown document from messages."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        lines = [
            f"# {title}",
            f"**{subtitle}**  ",
            f"**Exported:** {now} | **Messages:** {len(messages)} | **Type:** {chat_type}",
            "",
            "---",
            "",
        ]

        current_date = None
        for msg in messages:
            ts = msg.get("createdDateTime", "")
            ts_formatted = _format_timestamp(ts)
            date_str = ts_formatted[:10] if ts_formatted else ""
            time_str = ts_formatted[11:] if len(ts_formatted) > 11 else ""

            # Date header
            if date_str and date_str != current_date:
                current_date = date_str
                lines.append(f"## {date_str}")
                lines.append("")

            from_name = _safe_name(msg.get("from"))
            msg_type = msg.get("messageType", "message")
            body = msg.get("body", {}).get("content", "")

            # Deleted messages
            if msg.get("deletedDateTime"):
                lines.append(f"**{time_str} — {from_name}:** ⚠️ *[message deleted]*")
                lines.append("")
                continue

            # System messages
            if msg_type == "systemEventMessage":
                lines.append(f"**{time_str} — System:** *{_html_to_md(body)}*")
                lines.append("")
                continue

            # Chat event messages (member added/removed, renamed, etc.)
            if msg_type in ("chatRenamedEventMessage", "membersAddedEventMessage",
                            "membersDeletedEventMessage", "channelAddedEventMessage"):
                lines.append(f"**{time_str} — System:** *{_html_to_md(body)}*")
                lines.append("")
                continue

            # Regular message
            md_body = _html_to_md(body)
            reactions = _reaction_summary(msg.get("reactions", []))
            attachments = msg.get("attachments", [])

            # Importance
            importance = ""
            if msg.get("importance") == "high":
                importance = " 🔴"

            lines.append(f"**{time_str} — {from_name}:**{importance}")
            lines.append(md_body)

            # Attachments
            for att in attachments:
                att_name = att.get("name", "attachment")
                lines.append(f"> 📎 *{att_name}*")

            # Reactions
            if reactions:
                lines.append(f"> {reactions}")

            lines.append("")

        lines.append("---")
        lines.append(f"*Exported {now} via MSGraph Chat Exporter*")
        return "\n".join(lines)

    async def write_index(
        self, results: list[ExportResult], export_dir: Path
    ) -> Path:
        """Write an _index.md file summarizing the export run."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        chats = [r for r in results if r.chat_type == "chat"]
        channels = [r for r in results if r.chat_type == "channel"]

        lines = [
            f"# Teams Export — {export_dir.name}",
            f"**Exported:** {now}  ",
            f"**Chats:** {len(chats)} | **Channels:** {len(channels)} | "
            f"**Total Messages:** {sum(r.message_count for r in results)}",
            "",
            "---",
            "",
        ]

        if chats:
            lines.append("## Chats")
            lines.append("")
            for r in chats:
                fname = Path(r.file_path).name
                lines.append(
                    f"- [{r.chat_name}]({fname}) — {r.message_count} messages"
                )
            lines.append("")

        if channels:
            lines.append("## Channels")
            lines.append("")
            for r in channels:
                fname = Path(r.file_path).name
                lines.append(
                    f"- [{r.chat_name}]({fname}) — {r.message_count} messages"
                )
            lines.append("")

        file_path = export_dir / "_index.md"
        file_path.write_text("\n".join(lines), encoding="utf-8")
        return file_path
