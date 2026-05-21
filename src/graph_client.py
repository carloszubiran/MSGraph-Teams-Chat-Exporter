"""
Microsoft Graph API client.

Talks to Graph v1.0 endpoints for Teams chats, channels, and messages.
Handles pagination, rate limiting, and token refresh transparently.
"""

import asyncio
from typing import Optional

import httpx

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class GraphError(Exception):
    """Raised when the Graph API returns an error."""


class GraphClient:
    """Async client for Microsoft Graph Teams endpoints."""

    def __init__(self, token_provider):
        """
        token_provider: callable that returns a fresh access token string.
        Pass `auth.login` so tokens are always fresh.
        """
        self._get_token = token_provider
        self._client: Optional[httpx.AsyncClient] = None

    async def _ensure_client(self):
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=GRAPH_BASE,
                timeout=httpx.Timeout(30.0),
            )

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._get_token()}",
            "Accept": "application/json",
        }

    async def _get(self, path: str, params: dict = None) -> dict:
        """Make a GET request, handling errors."""
        await self._ensure_client()
        resp = await self._client.get(path, headers=self._headers(), params=params)
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 10))
            await asyncio.sleep(retry_after)
            return await self._get(path, params)
        if resp.status_code >= 400:
            body = resp.text[:500]
            raise GraphError(f"Graph API {resp.status_code}: {body}")
        return resp.json()

    async def _post(self, path: str, json_data: dict = None) -> None:
        """Make a POST request."""
        await self._ensure_client()
        resp = await self._client.post(
            path, headers=self._headers(), json=json_data or {}
        )
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 10))
            await asyncio.sleep(retry_after)
            return await self._post(path, json_data)
        if resp.status_code >= 400:
            body = resp.text[:500]
            raise GraphError(f"Graph API {resp.status_code}: {body}")

    async def _paginate(self, path: str, params: dict = None, top: int = 50) -> list[dict]:
        """Fetch all pages from a paginated endpoint."""
        if params is None:
            params = {}
        params.setdefault("$top", top)

        all_items = []
        url = path
        while url:
            # If it's a full URL (nextLink), extract the path
            if url.startswith("https://"):
                # nextLink includes the full URL — strip base
                url_path = url.replace(GRAPH_BASE, "")
            else:
                url_path = url

            data = await self._get(url_path, params if url == path else None)
            all_items.extend(data.get("value", []))

            url = data.get("@odata.nextLink", "")
            # Reset params for subsequent pages (nextLink has its own)
            params = None

        return all_items

    # ── Me ────────────────────────────────────────────

    async def get_me(self) -> dict:
        """Get the current user's display name and id."""
        return await self._get("/me?$select=id,displayName,userPrincipalName")

    # ── Chats ─────────────────────────────────────────

    async def list_chats(self) -> list[dict]:
        """
        List all chats (personal, group, meeting).

        Returns list with fields: id, topic, chatType, viewpoint, members,
        lastUpdatedDateTime, createdDateTime.
        """
        return await self._paginate(
            "/me/chats",
            params={
                "$expand": "members",
                "$select": "id,topic,chatType,viewpoint,members,"
                           "lastUpdatedDateTime,createdDateTime",
                "$orderby": "lastUpdatedDateTime desc",
            },
            top=50,
        )

    async def get_chat_messages(self, chat_id: str) -> list[dict]:
        """Fetch all messages for a chat (handles pagination)."""
        return await self._paginate(
            f"/me/chats/{chat_id}/messages",
            params={"$orderby": "createdDateTime asc"},
            top=50,
        )

    # ── Chat visibility ───────────────────────────────

    async def hide_chat(self, chat_id: str) -> None:
        """Hide a chat for the current user. Syncs to Teams app."""
        await self._post(f"/chats/{chat_id}/hideForUser")

    async def unhide_chat(self, chat_id: str) -> None:
        """Unhide a chat for the current user. Syncs to Teams app."""
        await self._post(f"/chats/{chat_id}/unhideForUser")

    # ── Teams & Channels ──────────────────────────────

    async def list_joined_teams(self) -> list[dict]:
        """List teams the user is a member of."""
        return await self._paginate(
            "/me/joinedTeams",
            params={"$select": "id,displayName,description"},
            top=50,
        )

    async def list_channels(self, team_id: str) -> list[dict]:
        """List channels in a team (excludes private channels by default)."""
        return await self._paginate(
            f"/teams/{team_id}/channels",
            params={
                "$select": "id,displayName,description,membershipType",
                "$filter": "membershipType eq 'standard' or membershipType eq 'shared'",
            },
            top=50,
        )

    async def get_channel_messages(
        self, team_id: str, channel_id: str
    ) -> list[dict]:
        """Fetch all messages from a channel (handles pagination)."""
        return await self._paginate(
            f"/teams/{team_id}/channels/{channel_id}/messages",
            params={"$orderby": "createdDateTime asc"},
            top=50,
        )
