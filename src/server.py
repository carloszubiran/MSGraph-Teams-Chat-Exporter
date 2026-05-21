"""
FastAPI server for the MSGraph Chat Exporter web UI.

HTMX + Pico.css frontend, async Graph API backend.
"""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .graph_client import GraphClient, GraphError
from .exporter import Exporter
from .auth import get_token_info

TEMPLATES_DIR = Path(__file__).parent / "templates"
EXPORTS_DIR = Path(__file__).parent.parent / "exports"


def create_app(
    graph_client: GraphClient,
    exports_dir: Path | None = None,
) -> FastAPI:
    """Create the FastAPI application with all routes wired up."""

    if exports_dir is None:
        exports_dir = EXPORTS_DIR

    exporter = Exporter(graph_client, exports_dir)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    app = FastAPI(title="MSGraph Chat Exporter", version="1.0.0")

    # ── Page routes ──────────────────────────────────

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request):
        auth_info = get_token_info()
        return templates.TemplateResponse(
            "dashboard.html",
            {
                "request": request,
                "auth": auth_info,
            },
        )

    @app.get("/chats", response_class=HTMLResponse)
    async def chats_page(request: Request):
        try:
            chats = await graph_client.list_chats()
            me = await graph_client.get_me()
            user_name = me.get("displayName", "You")
        except GraphError as e:
            return templates.TemplateResponse(
                "error.html",
                {"request": request, "error": str(e)},
                status_code=500,
            )

        # Separate hidden and visible
        visible = [c for c in chats if not c.get("viewpoint", {}).get("isHidden")]
        hidden = [c for c in chats if c.get("viewpoint", {}).get("isHidden")]

        return templates.TemplateResponse(
            "chats.html",
            {
                "request": request,
                "chats": visible,
                "hidden_chats": hidden,
                "hidden_count": len(hidden),
                "total_count": len(chats),
                "user_name": user_name,
            },
        )

    @app.get("/channels", response_class=HTMLResponse)
    async def channels_page(request: Request):
        try:
            teams = await graph_client.list_joined_teams()
        except GraphError as e:
            return templates.TemplateResponse(
                "error.html",
                {"request": request, "error": str(e)},
                status_code=500,
            )

        return templates.TemplateResponse(
            "channels.html",
            {
                "request": request,
                "teams": teams,
            },
        )

    @app.get("/history", response_class=HTMLResponse)
    async def history_page(request: Request):
        if not exports_dir.exists():
            return templates.TemplateResponse(
                "history.html",
                {"request": request, "runs": []},
            )

        runs = []
        for d in sorted(exports_dir.iterdir(), reverse=True):
            if d.is_dir():
                files = list(d.glob("*.md"))
                runs.append({
                    "date": d.name,
                    "path": str(d),
                    "files": [f.name for f in sorted(files)],
                    "count": len(files),
                })

        return templates.TemplateResponse(
            "history.html",
            {"request": request, "runs": runs},
        )

    # ── API routes ───────────────────────────────────

    @app.post("/api/export/chats")
    async def export_chats(request: Request, chat_ids: list = Form(...)):
        """Export selected chats. Expects Form data with multiple 'chat_ids'."""
        # chat_ids comes as a list from form data
        if isinstance(chat_ids, str):
            chat_ids = [chat_ids]

        try:
            chats = await graph_client.list_chats()
        except GraphError as e:
            return JSONResponse({"error": str(e)}, status_code=500)

        # Build a lookup: matches by id
        chat_map = {c["id"]: c for c in chats}
        selected = [chat_map[cid] for cid in chat_ids if cid in chat_map]

        if not selected:
            return HTMLResponse("<p>No chats selected.</p>")

        results = []
        for chat in selected:
            result = await exporter.export_chat(chat)
            results.append(result)

        export_dir = exporter._date_dir()
        await exporter.write_index(results, export_dir)

        return templates.TemplateResponse(
            "export_results.html",
            {
                "request": request,
                "results": results,
                "export_dir": str(export_dir),
            },
        )

    @app.post("/api/export/channels")
    async def export_channels(
        request: Request,
        channel_refs: list = Form(default=[]),
    ):
        """
        Export selected channels.

        Each channel_refs value is "team_id|channel_id" from the checkboxes.
        """
        if isinstance(channel_refs, str):
            channel_refs = [channel_refs]

        if not channel_refs:
            return HTMLResponse("<p>No channels selected.</p>")

        # Parse "team_id|channel_id" pairs
        pairs = []
        for ref in channel_refs:
            parts = ref.split("|", 1)
            if len(parts) == 2:
                pairs.append((parts[0], parts[1]))

        if not pairs:
            return HTMLResponse("<p>No valid channel references found.</p>")

        try:
            all_teams = await graph_client.list_joined_teams()
        except GraphError as e:
            return JSONResponse({"error": str(e)}, status_code=500)

        team_map = {t["id"]: t for t in all_teams}

        # Fetch channels and export
        results = []
        for team_id, channel_id in pairs:
            if team_id not in team_map:
                continue
            team = team_map[team_id]
            try:
                channels = await graph_client.list_channels(team_id)
            except GraphError:
                continue

            ch = next((c for c in channels if c["id"] == channel_id), None)
            if ch:
                ch["_team_name"] = team.get("displayName", "Unknown")
                result = await exporter.export_channel(team_id, ch)
                results.append(result)

        if not results:
            return HTMLResponse("<p>No channels found matching selection.</p>")

        export_dir = exporter._date_dir()
        await exporter.write_index(results, export_dir)

        return templates.TemplateResponse(
            "export_results.html",
            {
                "request": request,
                "results": results,
                "export_dir": str(export_dir),
            },
        )

    @app.post("/api/chat/{chat_id}/toggle-visibility")
    async def toggle_chat_visibility(request: Request, chat_id: str):
        """Toggle hide/unhide for a chat. Returns updated row HTML."""
        try:
            chats = await graph_client.list_chats()
        except GraphError as e:
            return HTMLResponse(f"<p>Error: {e}</p>", status_code=500)

        chat = next((c for c in chats if c["id"] == chat_id), None)
        if not chat:
            return HTMLResponse("<p>Chat not found.</p>", status_code=404)

        is_hidden = chat.get("viewpoint", {}).get("isHidden", False)

        try:
            if is_hidden:
                await graph_client.unhide_chat(chat_id)
            else:
                await graph_client.hide_chat(chat_id)
        except GraphError as e:
            return HTMLResponse(f"<p>Error: {e}</p>", status_code=500)

        # Reload the chat to get updated state
        try:
            chats = await graph_client.list_chats()
            chat = next((c for c in chats if c["id"] == chat_id), chat)
        except GraphError:
            pass

        new_hidden = chat.get("viewpoint", {}).get("isHidden", not is_hidden)
        return templates.TemplateResponse(
            "chat_row.html",
            {
                "request": request,
                "chat": chat,
                "is_hidden": new_hidden,
            },
        )

    @app.get("/api/channels/{team_id}")
    async def get_team_channels(request: Request, team_id: str):
        """HTMX partial: return channel list for a team."""
        try:
            channels = await graph_client.list_channels(team_id)
        except GraphError as e:
            return HTMLResponse(f"<p>Error loading channels: {e}</p>")

        return templates.TemplateResponse(
            "channel_list.html",
            {"request": request, "channels": channels, "team_id": team_id},
        )

    @app.get("/api/auth-status")
    async def auth_status():
        return JSONResponse(get_token_info())

    return app
