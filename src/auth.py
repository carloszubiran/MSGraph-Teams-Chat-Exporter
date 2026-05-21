"""
Authentication via Azure CLI.

No app registration needed — uses `az login` for interactive MFA auth,
then `az account get-access-token` to get a Graph API token.

Token is cached in-memory and auto-refreshed when within 5 min of expiry.
"""

import json
import subprocess
import time
from dataclasses import dataclass
from typing import Optional


@dataclass
class GraphToken:
    access_token: str
    expires_on: int  # Unix timestamp
    tenant: str


_token_cache: Optional[GraphToken] = None


def _run_az(args: list[str]) -> str:
    """Run an az CLI command, return stdout. Raises on failure."""
    result = subprocess.run(
        ["az"] + args,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        stderr = result.stderr.strip()
        # Common: not logged in
        if "az login" in stderr.lower() or "credential" in stderr.lower():
            raise AuthNeeded(stderr)
        raise AuthError(f"az {' '.join(args)} failed: {stderr}")
    return result.stdout.strip()


class AuthError(Exception):
    """Raised when auth fails for unexpected reasons."""


class AuthNeeded(AuthError):
    """Raised when the user needs to log in interactively."""


def _fetch_token() -> GraphToken:
    """Get a fresh token from Azure CLI."""
    raw = _run_az([
        "account", "get-access-token",
        "--resource-type", "ms-graph",
        "-o", "json",
    ])
    data = json.loads(raw)
    return GraphToken(
        access_token=data["accessToken"],
        expires_on=int(data["expiresOn"]),
        tenant=data["tenant"],
    )


def login() -> str:
    """
    Ensure the user is logged in and return a valid access token.
    
    First run: opens browser for interactive MFA login.
    Subsequent runs: uses cached token, silently refreshes when needed.
    """
    global _token_cache

    # Check cached token — refresh if within 5 minutes of expiry
    if _token_cache and _token_cache.expires_on > time.time() + 300:
        return _token_cache.access_token

    try:
        _token_cache = _fetch_token()
        return _token_cache.access_token
    except AuthNeeded:
        # Not logged in — do interactive login
        print("\n🔑 Opening browser for Microsoft sign-in...\n")
        subprocess.run(["az", "login", "--allow-no-subscriptions"], check=True)
        _token_cache = _fetch_token()
        print("✅ Authenticated successfully.\n")
        return _token_cache.access_token


def get_token_info() -> dict:
    """Get token metadata without triggering login (for dashboard display)."""
    global _token_cache
    if _token_cache:
        remaining = max(0, _token_cache.expires_on - time.time())
        return {
            "authenticated": True,
            "tenant": _token_cache.tenant,
            "expires_in_minutes": int(remaining // 60),
        }
    # Try a silent fetch
    try:
        _token_cache = _fetch_token()
        remaining = max(0, _token_cache.expires_on - time.time())
        return {
            "authenticated": True,
            "tenant": _token_cache.tenant,
            "expires_in_minutes": int(remaining // 60),
        }
    except AuthError:
        return {"authenticated": False}


def check_az_installed() -> bool:
    """Verify Azure CLI is available."""
    try:
        subprocess.run(
            ["az", "--version"],
            capture_output=True,
            timeout=10,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
