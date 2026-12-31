# TeleGenisys Troubleshooting & Safety Guide

Reference for Telegram RPC errors, automatic safeguards, local database schemas, logs, operational safety, and FAQs for **TeleGenisys v1.2.1**.

---

## Table of Contents

1. [Telegram Error Reference & Recovery](#1-telegram-error-reference--recovery)
2. [Setup & Runtime Troubleshooting](#2-setup--runtime-troubleshooting)
3. [Logs & Diagnostics](#3-logs--diagnostics)
4. [Local Database & Config Reference](#4-local-database--config-reference)
5. [Security & Operational Safety Checklist](#5-security--operational-safety-checklist)
6. [Frequently Asked Questions (FAQ)](#6-frequently-asked-questions-faq)
7. [Getting Help](#7-getting-help)

---

## 1. Telegram Error Reference & Recovery

### Timed Flood & Rate Limits

TeleGenisys groups these into `TIMED_FLOOD_ERRORS` and handles them **before** generic exception handlers:

- `FloodWaitError`
- `FloodPremiumWaitError`
- `SlowModeWaitError`
- `TwoFaConfirmWaitError`

| What TeleGenisys Does | How to Recover |
| :--- | :--- |
| Sets `status = 'cooldown'` and `cooldown_until = now + wait_seconds` in `data/accounts.db`. Leaves current target pending (in `[8]`/`[9]`) and rotates to the next account (or flushes scraped rows in `[6]`). Does **not** quarantine the session. | Wait until `cooldown_until` passes. Eligible accounts are automatically released back to `active` on the next run, or via **`[3] → [2] Re-check Cooldown / SpamBot`**. |

### Login Flood Limits

- `PhoneNumberFloodError`
- `PhonePasswordFloodError`

| What TeleGenisys Does | How to Recover |
| :--- | :--- |
| Sets a **3600-second (1-hour)** cooldown on that phone number and saves the error in `last_error`. | Wait at least 1 hour before retrying OTP/2FA login on that number. |

### `PeerFloodError` (Spam / Invite / DM Limit)

| What TeleGenisys Does | How to Recover |
| :--- | :--- |
| Moves the target to the back of the queue and increments the account's `PeerFlood` counter. After **`3` `PeerFloodError`s**, stops that account and sets `spam_status = 'temp_limited'`. | Stop pushing that account immediately. Check it in Telegram via `@SpamBot` or run **`[3] → [2] Re-check Cooldown / SpamBot`** later. Consider increasing `min_delay`, `max_delay`, and lowering `per_account_limit` / `batch_size`. |

### Frozen, Banned & Deactivated Accounts

- `FrozenMethodInvalidError` → `status = 'frozen'`
- `UserDeactivatedBanError`, `UserDeactivatedError`, `PhoneNumberBannedError` → `status = 'banned'`

| What TeleGenisys Does | How to Recover |
| :--- | :--- |
| Quarantines the `.session` file (and sidecars) into `sessions/unavailable accounts/` and removes it from campaign rotation. | Frozen accounts may be appealable inside Telegram. Permanently banned accounts can be cleaned up via **`[3] → [4] Purge Banned Accounts`**. |

### Fatal Session Errors

- `AuthKeyUnregisteredError`
- `SessionRevokedError`
- `SessionExpiredError`
- `AuthKeyDuplicatedError`
- `AuthKeyInvalidError`
- `AuthKeyPermEmptyError`

| What TeleGenisys Does | How to Recover |
| :--- | :--- |
| Quarantines the session with `status = 'invalid'`. | Usually happens if you logged out from another device, terminated sessions in Telegram Settings, or used the same `.session` file simultaneously on two IPs/processes (`AuthKeyDuplicatedError`). Re-login via **`[3] → [3] Re-login Invalid / Logged-Out Sessions`**. |

### Scraping & Group Errors

| Error | Cause | Fix |
| :--- | :--- | :--- |
| `ChatAdminRequiredError` | Group member list is hidden (or you lack admin rights) | Use **`[6] → [2] Extract Members from the Hidden Groups`**. For target exclusion (`[7] → [2]`), use an account that can view members. |
| `ChannelPrivateError` | Group is private and the account isn't a member (or link expired) | Provide a valid invite link (`t.me/+...`), or join manually first (required for `[7] → [2]`, which does not auto-join). |
| `ChannelsTooMuchError` | Account reached Telegram's joined-channel limit | Leave old groups/channels on that account or rotate in another account. |
| `InviteRequestSentError` | Group requires admin approval to join | Wait for approval or use an account that is already a member. |
| `UsersTooMuchError` | Target group is full | Member Adder stops the campaign automatically; target a different group or remove inactive members first. |
| `UserBannedInChannelError` / `ChatWriteForbiddenError` | Account is banned or restricted from adding in that group | Account is rotated out; grant permissions or switch accounts. |
| `UsernameNotOccupiedError` / `UsernameInvalidError` | Target username changed or does not exist | Target is marked `failed` automatically. |
| `UserPrivacyRestrictedError` | User's privacy settings block group invites or DMs | Marked `privacy_restricted` (adder) or `failed` (DM) automatically. |
| `UserNotMutualContactError` | Target only accepts invites from mutual contacts | Marked `failed` automatically. |

---

## 2. Setup & Runtime Troubleshooting

### `TeleGenisys requires Python 3.11 or newer!`
Install Python `3.11+` from [python.org](https://www.python.org/downloads/) (check *Add Python to PATH* on Windows) or invoke the newer binary explicitly (e.g., `python3.12 setup.py`).

### `Missing or broken dependency (...)`
Run:
```bash
python setup.py
```
or manually:
```bash
pip install -r requirements.txt
```

### `Telegram API_ID / API_HASH are not configured`
Open **`[10] Settings & Configuration` → `[1] Set Telegram API ID & API Hash`**, or run `python setup.py`. Verify `.env` exists in the root `TeleGenisys/` folder (not inside `modules/`).

### `database is locked` (SQLite)
- Make sure only **one** instance of `Main.py` is running at a time.
- Close any external SQLite viewers holding a write lock on `data/accounts.db`, `data/members.db`, or `.session` files.
- All TeleGenisys DB connections already use WAL mode (initialized at startup) and a `30.0`s busy timeout.

### `Session file missing` or `Corrupt/invalid SQLite session`
- Open **`[10] Settings & Configuration` → `[3] Inspect Accounts & Sessions Overview`** to see which files are `Active`, `Quarantined`, or `Missing`.
- If you placed `.session` files in `sessions/` manually, run **`[1] → [3] Sync the Session Folder`**.
- Re-login corrupted sessions via **`[3] → [3]`**.

### `No pending members with a valid username found`
- Member Adder (`[8]`) and Bulk DM (`[9]`) strictly skip rows without usernames.
- If all username-bearing rows have already been processed, reset statuses in **`[10] Settings & Configuration` → `[4]`**.

### `At least 3 eligible active account(s) are required`
- Deep Prefix Scrape (`[6] → [1] → [2]`) and Hidden Group Extraction (`[6] → [2]`) require **3–7** eligible active accounts.
- Log in more accounts via `[1]` or check why existing accounts are excluded via `[3] → [1] Inspect Flagged Accounts`.

---

## 3. Logs & Diagnostics

TeleGenisys writes a rotating log file at:

```text
logs/telegenisys.log
```

- **Max size per file:** `5,000,000` bytes (~5 MB)
- **Backups kept:** `3` (`telegenisys.log.1`, `.2`, `.3`)
- **Format:** `YYYY-MM-DD HH:MM:SS,mmm [LEVEL] message`

Check this file for unexpected errors, timestamps, config updates, session sync issues, and campaign failures. Campaign-level per-target audit records are stored in the `campaign_logs` table inside `data/members.db`.

---

## 4. Local Database & Config Reference

### `data/accounts.db` — `accounts` Table

Stores one row per phone number (`phone` and `session_name` are `UNIQUE`):
- Identity & profile: `user_id`, `access_hash`, `phone`, `session_name`, `username`, `first_name`, `last_name`, `bio`, `lang_code`, `dc_id`, `has_photo`
- Flags: `is_bot`, `is_verified`, `is_restricted`, `is_scam`, `is_fake`, `is_premium`, `restriction_reason`, `get_me_json`
- Health/lifecycle: `status`, `spam_status`, `cooldown_until`, `last_error`, `last_checked_at`, `created_at`, `updated_at`

Indexes: `idx_accounts_status`, `idx_accounts_spam`.

### `data/members.db` — Tables

- **`members`:** `user_id` (`UNIQUE`), `access_hash`, `username`, `full_name`, `source_group_id`, `source_group_title`, `is_bot`, `dc_id`, `have_photo`, `phone`, `online_status`, `was_online`, `add_status`, `dm_status`, `scraped_at`, `updated_at`
  - Indexes: `idx_members_username`, `idx_members_add_status`, `idx_members_dm_status`, `idx_members_is_bot`
- **`admins`:** `user_id` (`UNIQUE`), `access_hash`, `username`, `full_name`, `group_id`, `group_title`, `scraped_at`
- **`campaign_logs`:** `account_phone`, `action` (`add`/`dm`), `target_user_id`, `status`, `details`, `created_at`

### `data/config.json`

| Key | Default | Bounds | Notes |
| :--- | :---: | :---: | :--- |
| `min_delay` | `45` | `1` – `3600` | Seconds |
| `max_delay` | `90` | `min_delay` – `7200` | Automatically clamped `>= min_delay` |
| `per_account_limit` | `20` | `1` – `500` | Max attempts per account per run |
| `batch_size` | `5` | `1` – `per_account_limit` | Actions per rotation turn |
| `cooldown_between_accounts` | `90` | `0` – `3600` | Seconds between account switches |

---

## 5. Security & Operational Safety Checklist

- **Never share** your `.env`, `sessions/*.session`, OTP codes, or 2FA password with anyone.
- **Never commit** `.env`, `data/`, `sessions/`, or `logs/` to Git (note: this repository intentionally does not include a `.gitignore` file).
- **Use conservative delays and limits:** Aggressive settings trigger `FloodWaitError`, `PeerFloodError`, or permanent bans. Newer accounts generally need lower limits and longer delays.
- **One session, one machine:** Do not run the same `.session` file on two devices or scripts at the same time.
- **Only run trusted source code:** TeleGenisys is pure Python — you can audit every line under `Main.py`, `setup.py`, and `modules/`.
- **Comply with Telegram's Terms of Service** and applicable privacy/anti-spam laws. Avoid unsolicited messaging or adding people without consent.

---

## 6. Frequently Asked Questions (FAQ)

**Does TeleGenisys send my `.session` files, OTP codes, or `API_HASH` anywhere?**
No. Everything is stored locally on your machine and connects strictly to Telegram via Telethon.

**Why does TeleGenisys only target users with `@username`?**
To avoid falling back to `InputPeerUser(user_id, access_hash)`, which is fragile across sessions and frequently fails or triggers restrictions. Username-only resolution ensures consistent behavior across multi-account rotation.

**Can I run Member Adder and Bulk DM on the same scraped dataset?**
Yes. `add_status` and `dm_status` are tracked independently in `data/members.db`. When excluding existing target group members (`[7] → [2]`), choose **`[2] Mark add_status = 'already_member'`** instead of deleting if you still want to DM those users. *(Note: `[7] → [1] → [4] Remove Already Processed` deletes rows where `add_status != 'pending'`, including rows with pending `dm_status`.)*

**Why are my scraped timestamps in local time instead of UTC?**
TeleGenisys converts `was_online` timestamps and cooldown comparisons into your device's detected local timezone for intuitive "Today & Yesterday" filtering.

**Why did Deep Prefix Scrape miss some users?**
Telegram caps search results per prefix in very large groups. Deep Prefix (`a`–`z`, `0`–`9`) collects substantially more than the single 10k Fast Scrape cap, though no prefix list guarantees 100% coverage of 100k+ groups.

**Can I stop a running scrape, adder, or DM campaign safely?**
Yes — press `Ctrl+C`. Scraped batches are flushed immediately, and completed/pending `add_status`/`dm_status` values remain saved in `data/members.db` so you can resume later.

---

## 7. Getting Help

If you need a new feature, are facing any error, or want to build any new tools, scripts, or bots:
- Reach out to me on Telegram: **[@MidnightEvolution](https://t.me/MidnightEvolution)** (for errors, include your OS, Python version, the menu option you ran, and the relevant lines from `logs/telegenisys.log` — **never** include `.env`, `.session` files, OTP codes, or 2FA passwords).
- For **security vulnerabilities**, please follow [SECURITY.md](../SECURITY.md) instead of posting details publicly.

See also: [Setup Guide](Setup_Guide.md) · [Adding Accounts Guide](Adding_Accounts_Guide.md) · [User Guide](User_Guide.md).
