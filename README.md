# MSGraph Teams Chat Exporter

Export Microsoft Teams chats and channel messages to clean markdown — with selective export, chat hiding, and a web UI. Zero app registration required.

## Quick Start

```bash
pip install -r requirements.txt
python run.py
```

Browser opens. Sign in with your work Microsoft account (MFA supported). Done.

## Features

- **Chat export** — select individual or all personal/group/meeting chats
- **Channel export** — browse teams, pick channels, export only what you need
- **Hide chats** — syncs with Teams `hideForUser` so hidden chats stay hidden everywhere
- **Markdown output** — clean, Copilot-ready format with no HTML cruft
- **History** — browse and re-export past runs
- **No app registration** — uses `az login` for interactive MFA auth

## Requirements

- Python 3.10+
- Azure CLI (`az`) installed and in PATH
- Microsoft Teams account with MFA

## Output

```
exports/
└── 2026-05-20/
    ├── chat-alice-chen-project-falcon.md
    ├── chat-bob-rivera-standup.md
    ├── channel-fabric-team-governance.md
    └── _index.md
```
