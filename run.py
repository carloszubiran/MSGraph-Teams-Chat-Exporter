#!/usr/bin/env python3
"""
MSGraph Teams Chat Exporter — Entry Point

Usage:
    python run.py              # Start web UI on http://localhost:8520
    python run.py --port 9000  # Custom port

First run: browser opens for Microsoft MFA sign-in.
Subsequent runs: cached token, silent start.
"""

import argparse
import sys
import webbrowser
from pathlib import Path

import uvicorn

# Ensure src/ is importable
sys.path.insert(0, str(Path(__file__).parent))

from src.auth import login, check_az_installed
from src.graph_client import GraphClient
from src.server import create_app

DEFAULT_PORT = 8520
DEFAULT_HOST = "127.0.0.1"


def main():
    parser = argparse.ArgumentParser(
        description="MSGraph Teams Chat Exporter — Web UI"
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT,
        help=f"Port to listen on (default: {DEFAULT_PORT})"
    )
    parser.add_argument(
        "--host", default=DEFAULT_HOST,
        help=f"Host to bind to (default: {DEFAULT_HOST})"
    )
    parser.add_argument(
        "--no-browser", action="store_true",
        help="Don't auto-open the browser"
    )
    args = parser.parse_args()

    # ── Pre-flight checks ────────────────────────────

    print("╔══════════════════════════════════════════════╗")
    print("║   MSGraph Teams Chat Exporter v1.0          ║")
    print("╚══════════════════════════════════════════════╝")
    print()

    if not check_az_installed():
        print("❌ Azure CLI ('az') is not installed or not in PATH.")
        print()
        print("   Install it from:")
        print("   https://learn.microsoft.com/en-us/cli/azure/install-azure-cli")
        sys.exit(1)

    print("✅ Azure CLI found")

    # ── Authenticate ─────────────────────────────────

    print()
    try:
        token = login()
        print("✅ Authenticated to Microsoft Graph")
    except Exception as e:
        print(f"❌ Authentication failed: {e}")
        sys.exit(1)

    # ── Build app ────────────────────────────────────

    graph = GraphClient(token_provider=login)
    app = create_app(graph)

    # ── Start server ─────────────────────────────────

    url = f"http://{args.host}:{args.port}"

    print()
    print(f"   ▸ Dashboard:  {url}")
    print(f"   ▸ Press Ctrl+C to stop")
    print()

    if not args.no_browser:
        webbrowser.open(url)

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
