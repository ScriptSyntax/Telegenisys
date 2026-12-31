# TeleGenisys

**v1.2.1** · Maintained by **Sara Louise** (Telegram: [@MidnightEvolution](https://t.me/MidnightEvolution))

A modular, terminal-based Telegram account and group management suite built with **Python 3.11+**, **Telethon**, and **Rich**.

This repository is the **Public Core** of TeleGenisys — fully readable, auditable, and released as pure Python source code under the **GNU General Public License v3.0 (GPLv3)** as part of an **Open-Core (Hybrid)** model.

---

## Why Pure Python Source?

- **Transparent & Auditable:** Inspect every line of code before connecting your Telegram accounts. Your `.session` files, `API_ID`, `API_HASH`, OTP codes, and 2FA passwords stay strictly on your local machine.
- **No Unsigned Binary Blocks:** Runs directly on Windows, Linux, and macOS with Python 3.11+ — no unsigned `.pyd`/`.so` DLL blocks from Windows 11 Smart App Control or browser quarantine warnings.
- **Cross-Platform:** Works identically on Windows, Linux, and macOS.

---

## Open-Core Model & Licensing

| Edition | Location | License |
| :--- | :--- | :--- |
| **TeleGenisys Core** (this repository) | Public GitHub repository | **GNU GPLv3** ([LICENSE](LICENSE)) |
| **Optional Pro / Hosted Services** *(separate)* | Private repository / backend API | Proprietary / separate commercial terms |

- Forks and modified redistributions of this core repository must remain open source under **GPLv3**.
- Optional future commercial/hosted add-ons or backend APIs are maintained separately outside this repository.

---

## Features

- **Account Management (`[1]`–`[5]`):** Phone/OTP login, bulk `.txt`/`.csv` import, session folder sync, health & spam status checks, quarantine/recovery, profile updates, and clean logout.
- **Group Scraping (`[6]`):** Public group (fast & deep) and hidden group scrapers with admin export saved to local SQLite (`data/members.db`).
- **Dataset Filters (`[7]`):** Dataset stats, remove unwanted/no-username users, exclude target group members, and activity filtering.
- **Member Adder (`[8]`):** Username-only sequential multi-account rotation with `FloodWaitError` and `PeerFloodError` safeguards.
- **Bulk Messenger (`[9]`):** Username-only bulk DM sender with templates and sequential multi-account rotation.
- **Settings (`[10]`):** API credentials, delays/limits, and database resets.

---

## Guides & Documentation

| Guide | What It Covers |
| :--- | :--- |
| [Setup Guide](Guide/Setup_Guide.md) | Prerequisites, Telegram API keys, `setup.py` walkthrough, `-y` flag, runtime files, and backups |
| [Adding Accounts Guide](Guide/Adding_Accounts_Guide.md) | Phone/OTP login, `.txt`/`.csv` import, session folder sync, 2FA, statuses, and quarantine |
| [User Guide](Guide/User_Guide.md) | Complete walkthrough of every menu option (`[1]`–`[10]`), templates, rotation, and workflows |
| [Troubleshooting & Safety Guide](Guide/Troubleshooting_and_Safety.md) | Telegram error codes, logs, SQLite schemas, config bounds, safety checklist, and FAQs |

---

## Requirements

- **Python 3.11 or newer**
- `pip`
- Your own Telegram `API_ID` and `API_HASH` from [my.telegram.org](https://my.telegram.org)

---

## Quick Start

### 1. Clone or Download

Download the source archive from the Releases page, or clone this repository:

```bash
git clone https://github.com/SyntaxStatic/Telegenisys.git
cd Telegenisys
```

### 2. Run Setup

```bash
python setup.py
```

`setup.py` verifies Python 3.11+, installs dependencies from `requirements.txt`, initializes local SQLite databases (`data/accounts.db`, `data/members.db`), configures `.env`, and checks all modules.

### 3. Launch TeleGenisys

```bash
python Main.py
```

*(On Linux/macOS, use `python3` if `python` is not mapped to Python 3.11+.)*

---

## Project Structure

```text
TeleGenisys/
├── Main.py                  # Entry point & TeleGenisys Premium Menu
├── setup.py                 # Stdlib-only setup & verification wizard
├── requirements.txt         # Runtime dependencies
├── .env.example             # Template for API_ID and API_HASH
├── README.md                # Project overview & quick start
├── CONTRIBUTING.md          # Contribution guidelines & conventions
├── SECURITY.md              # Security guarantees & vulnerability reporting
├── LICENSE                  # GNU General Public License v3.0
├── Guide/                   # Detailed documentation
│   ├── Setup_Guide.md
│   ├── Adding_Accounts_Guide.md
│   ├── User_Guide.md
│   └── Troubleshooting_and_Safety.md
└── modules/
    ├── __init__.py
    ├── core.py              # Paths, Rich UI, SQLite WAL helpers, managed_client()
    ├── accounts.py          # Account login, import, health check, recovery, profile, logout
    ├── scraper.py           # Public & hidden group scrapers + admin export
    ├── filters.py           # Dataset statistics & filtering tools
    ├── adder.py             # Username-only member adder
    ├── messenger.py         # Username-only bulk DM sender
    └── settings.py          # Credentials, delays/limits, DB maintenance
```

---

## Local Data & Privacy

All sensitive runtime files are stored **only on your device**:

- `.env` — your `API_ID` and `API_HASH`
- `data/` — local SQLite databases (`accounts.db`, `members.db`) and `config.json`
- `sessions/` — Telethon `.session` files (and `sessions/unavailable accounts/`)
- `logs/` — rotating local log file (`telegenisys.log`)

TeleGenisys **never** uploads `.session` files, phone OTP codes, 2FA passwords, or `API_HASH` credentials, and does not perform forced channel joins or unconsented telemetry.

> **Important:** Because this repository does not include a `.gitignore` file, avoid running `git add .` inside a live workspace that contains `.env`, `data/`, `sessions/`, `logs/`, or `__pycache__/`.

---

## Contributing & Security

- Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.
- To report a security vulnerability privately, see [SECURITY.md](SECURITY.md).

---

## Support, Feature Requests & Custom Development

If you need a new feature, are facing any error, or want to build any new tools, scripts, or bots, reach out to me on Telegram: **[@MidnightEvolution](https://t.me/MidnightEvolution)**.

---

## Disclaimer

Use TeleGenisys responsibly and strictly in compliance with Telegram's Terms of Service and applicable laws. The authors and contributors are not responsible for account restrictions, bans, or misuse.

## License

Copyright (C) 2026 Sara Louise / TeleGenisys.

This program is free software: you can redistribute it and/or modify it under the terms of the **GNU General Public License v3.0** as published by the Free Software Foundation. See [LICENSE](LICENSE) for full details.
