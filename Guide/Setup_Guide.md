# TeleGenisys Setup Guide

Complete installation, configuration, and verification guide for **TeleGenisys v1.2.1** on Windows, Linux, and macOS.

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Getting Telegram API Credentials](#2-getting-telegram-api-credentials)
3. [Downloading TeleGenisys](#3-downloading-telegenisys)
4. [Running the Setup Wizard (`setup.py`)](#4-running-the-setup-wizard-setuppy)
   - [Interactive Setup (Recommended)](#interactive-setup-recommended)
   - [Non-Interactive Setup (`-y` / `--yes`)](#non-interactive-setup--y----yes)
   - [What Each Setup Step Does](#what-each-setup-step-does)
5. [Manual Installation (Alternative)](#5-manual-installation-alternative)
6. [Launching TeleGenisys](#6-launching-telegenisys)
7. [Runtime Files & Folders](#7-runtime-files--folders)
8. [Verifying Your Installation](#8-verifying-your-installation)
9. [Updating or Moving TeleGenisys](#9-updating-or-moving-telegenisys)
10. [Next Steps](#10-next-steps)

---

## 1. Prerequisites

| Requirement | Minimum / Notes |
| :--- | :--- |
| **Python** | **3.11 or newer** (`Main.py` and `setup.py` enforce this at startup) |
| **pip** | Available via `python -m pip` (or `python3 -m pip`) |
| **Operating System** | Windows, Linux, or macOS |
| **Telegram API Credentials** | Personal `API_ID` and `API_HASH` from [my.telegram.org](https://my.telegram.org) |
| **Internet Connection** | Required for `pip` installation and connecting to Telegram servers |

Check your Python version:

```bash
python --version
```

On Linux or macOS, if `python` points to Python 2 or is not found, use `python3` throughout this guide:

```bash
python3 --version
```

---

## 2. Getting Telegram API Credentials

TeleGenisys connects directly to Telegram through Telethon using **your own** API credentials. They are stored locally in `.env` and are never uploaded anywhere.

1. Open [my.telegram.org](https://my.telegram.org) in a browser.
2. Sign in with your Telegram phone number and enter the confirmation code sent to your Telegram app.
3. Select **API development tools**.
4. Create a new application (any app title and short name work; platform can be *Desktop*).
5. Copy your **`App api_id`** and **`App api_hash`**.

Validation rules enforced by TeleGenisys:

- **`API_ID`:** Positive 32-bit integer (`1` to `2147483647`).
- **`API_HASH`:** Single-line hexadecimal string, `16` to `64` characters (`[0-9a-fA-F]{16,64}`).

> [!IMPORTANT]
> Treat your `API_HASH` like a password. Never commit `.env` to Git or share it publicly.

---

## 3. Downloading TeleGenisys

Clone the repository with Git:

```bash
git clone https://github.com/SyntaxStatic/Telegenisys.git
cd Telegenisys
```

Or download the source archive from the repository page, extract it, and open a terminal inside the extracted `Telegenisys/` folder.

> [!TIP]
> Consider using a Python virtual environment so dependencies stay isolated:
> ```bash
> python -m venv .venv
> # Windows (PowerShell)
> .\.venv\Scripts\Activate.ps1
> # Linux / macOS
> source .venv/bin/activate
> ```

---

## 4. Running the Setup Wizard (`setup.py`)

`setup.py` uses only the Python standard library, so it works before any third-party packages are installed.

### Interactive Setup (Recommended)

```bash
python setup.py
```

You will be guided through verifying files, installing packages, initializing SQLite databases, entering `API_ID`/`API_HASH`, optionally customizing default campaign delays/limits, optionally importing existing `.session` files, and verifying all modules. At the end, it offers to launch `Main.py` right away.

### Non-Interactive Setup (`-y` / `--yes`)

For automated environments or quick re-checks:

```bash
python setup.py -y
```

With `-y` or `--yes`:
- Automatically installs missing or outdated dependencies via `pip`.
- Preserves an existing `.env` file (or creates a blank template if `.env` does not exist).
- Keeps existing valid values in `data/config.json` (filling in defaults for missing/invalid keys).
- Skips interactive API prompts, config customization, session import, and auto-launch.

### What Each Setup Step Does

| Step | Action | Details |
| :--- | :--- | :--- |
| **Step 1** | Project Files & Directory Check | Creates `modules/`, `data/`, `sessions/`, `sessions/unavailable accounts/`, and `logs/` if missing. Verifies all 11 required source/config files exist (`Main.py`, `requirements.txt`, `.env.example`, and all 8 files in `modules/`). |
| **Step 2** | Environment & Dependencies | Checks Python `3.11+`. Reads `requirements.txt`, compares installed package versions using PEP 440 bounds, and offers to run `pip install` for missing or incompatible packages. |
| **Step 3** | Initialize SQLite Databases | Creates `data/accounts.db` (`accounts` table + indexes) and `data/members.db` (`members`, `admins`, and `campaign_logs` tables + indexes) in **WAL mode** (`PRAGMA journal_mode=WAL;`, `synchronous=NORMAL`). |
| **Step 4** | `.env`, `config.json` & Session Import | Saves `API_ID`/`API_HASH` into `.env` (preserving unrelated lines), validates/saves `data/config.json`, and optionally imports valid `.session` files from a folder using SQLite's safe `backup()` API. |
| **Step 5** | Syntax & Import Verification | Compiles every required `.py` file with `py_compile` and imports every module under `modules/` to confirm the suite is ready to run. |

#### Default `data/config.json` Values

```json
{
    "min_delay": 45,
    "max_delay": 90,
    "per_account_limit": 20,
    "batch_size": 5,
    "cooldown_between_accounts": 90
}
```

| Key | Default | Allowed Range in `Settings` | Meaning |
| :--- | :---: | :---: | :--- |
| `min_delay` | `45` | `1` – `3600` s | Minimum random delay between invites or DMs |
| `max_delay` | `90` | `min_delay` – `7200` s | Maximum random delay between invites or DMs |
| `per_account_limit` | `20` | `1` – `500` | Maximum targets attempted per account per campaign |
| `batch_size` | `5` | `1` – `per_account_limit` | Targets handled per account turn before rotating |
| `cooldown_between_accounts` | `90` | `0` – `3600` s | Pause when switching to the next account in rotation |

#### Existing `.session` File Import Checks

When you import existing `.session` files during Step 4, each file is validated before copying:
1. Must be a non-empty regular file.
2. Must open cleanly as read-only SQLite.
3. Must contain a `sessions` table.
4. Must pass `PRAGMA quick_check` (`ok`).
5. Existing files with the same name in `sessions/` are skipped rather than overwritten.
6. Files are copied safely via `sqlite3.Connection.backup()`.

After importing `.session` files during setup, register them inside TeleGenisys via **`[1] Manage & Login Accounts` → `[3] Sync the Session Folder`**.

---

## 5. Manual Installation (Alternative)

If you prefer not to let `setup.py` invoke `pip`:

```bash
pip install -r requirements.txt
```

Current runtime dependencies in `requirements.txt`:

- `telethon>=1.36.0,<2.0.0`
- `rich>=13.9.0,<16.0.0`
- `python-dotenv>=1.0.1,<2.0.0`

Then copy `.env.example` to `.env`, add your `API_ID` and `API_HASH`, and run `python setup.py -y` (or launch `Main.py` directly, which bootstraps directories, databases, and `config.json` automatically).

---

## 6. Launching TeleGenisys

```bash
python Main.py
```

*(Use `python3 Main.py` on Linux/macOS if needed.)*

If API credentials are not configured yet, the main menu will display a reminder pointing you to **`[10] Settings & Configuration`** or `setup.py`.

---

## 7. Runtime Files & Folders

All user data stays locally inside the TeleGenisys folder:

| Path | Created By | Contents |
| :--- | :--- | :--- |
| `.env` | `setup.py` / Settings | Personal `API_ID` and `API_HASH` |
| `data/accounts.db` | `setup.py` / `Main.py` | Registered account metadata, health, spam status, cooldowns |
| `data/members.db` | `setup.py` / `Main.py` | Scraped members, group admins, and campaign audit logs |
| `data/config.json` | `setup.py` / `Main.py` | Default delays, batch size, and per-account limits |
| `sessions/*.session` | Login / Session Import | Active Telethon SQLite session files (named by digits-only phone) |
| `sessions/unavailable accounts/` | Quarantine | Revoked, banned, frozen, invalid, or corrupt sessions |
| `logs/telegenisys.log` | `core.py` | Rotating log file (5 MB max, up to 3 backup files) |

> [!WARNING]
> Because this repository does not include a `.gitignore` file, **do not run `git add .`** inside an active workspace containing `.env`, `data/`, `sessions/`, or `logs/`. Keep your live working folder separate from any Git checkout.

---

## 8. Verifying Your Installation

Run a quick syntax check across all Python files:

```bash
python -m py_compile Main.py setup.py modules/*.py
```

If there is no output and exit code `0`, all modules compile cleanly.

---

## 9. Updating or Moving TeleGenisys

- **Backing up:** Copy `.env`, `data/`, and `sessions/` to a safe private location.
- **Migrating to another machine:** Install Python `3.11+`, place the new TeleGenisys source files in a folder, copy your backed-up `.env`, `data/`, and `sessions/` into it, then run `python setup.py -y`.
- **Re-syncing sessions after a move:** Open `Main.py` → **`[1] Manage & Login Accounts` → `[3] Sync the Session Folder`** and press Enter to scan the workspace `sessions/` folder.

---

## 10. Next Steps

- Add and verify your accounts: [Adding Accounts Guide](Adding_Accounts_Guide.md)
- Learn every menu feature and campaign workflow: [User Guide](User_Guide.md)
- Error codes, database schema, and safety tips: [Troubleshooting & Safety Guide](Troubleshooting_and_Safety.md)

Need a new feature, hitting an error, or want to build any new tools, scripts, or bots? Reach out to me on Telegram: **[@MidnightEvolution](https://t.me/MidnightEvolution)**.
