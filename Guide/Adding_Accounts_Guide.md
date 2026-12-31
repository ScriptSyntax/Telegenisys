# TeleGenisys Adding Accounts Guide

Step-by-step instructions for logging in, bulk-importing, syncing, recovering, and managing Telegram accounts in **TeleGenisys v1.2.1**.

---

## Table of Contents

1. [Before You Start](#1-before-you-start)
2. [Opening the Account Manager](#2-opening-the-account-manager)
3. [Method 1: Single / Multiline Paste](#3-method-1-single--multiline-paste)
4. [Method 2: Import from a File (`.txt` or `.csv`)](#4-method-2-import-from-a-file-txt-or-csv)
5. [Method 3: Sync the Session Folder](#5-method-3-sync-the-session-folder)
6. [OTP & 2FA Login Flow](#6-otp--2fa-login-flow)
7. [Verifying Accounts After Adding](#7-verifying-accounts-after-adding)
8. [Understanding Account & Spam Statuses](#8-understanding-account--spam-statuses)
9. [Quarantined Sessions & Re-Login](#9-quarantined-sessions--re-login)
10. [Best Practices & Common Issues](#10-best-practices--common-issues)

---

## 1. Before You Start

- Make sure you have run `python setup.py` and configured **`API_ID`** and **`API_HASH`** (either in `.env` or via **`[10] Settings & Configuration` → `[1]`**).
- Include the **country code** on every phone number (for example `+14155550123`, `+447700900123`, or `919876543210`). TeleGenisys normalizes phone numbers to digits only (minimum **7 digits**).
- If you have existing Telethon `.session` files from another machine or tool, make sure they are valid SQLite Telethon sessions (with a `sessions` table) and are **not** currently open in another process.

> [!NOTE]
> TeleGenisys stores each session locally at `sessions/<digits_only_phone>.session` and its metadata in `data/accounts.db`. OTP codes, 2FA passwords, and session files never leave your machine.

---

## 2. Opening the Account Manager

From the **TeleGenisys Premium Menu**, choose:

```text
[1] Manage & Login Accounts
```

You will see:

```text
[1] Single/Multiline Paste
[2] Import from a File
[3] Sync the Session Folder
[0] Go Back
```

---

## 3. Method 1: Single / Multiline Paste

Best for adding one account or a small batch of phone numbers directly in the terminal.

1. Select **`[1] Single/Multiline Paste`**.
2. Type or paste phone numbers **one per line**, or separated by commas (`,`) or semicolons (`;`):
   ```text
   +14155550123
   +447700900123
   +919876543210, +4915123456789
   ```
3. Press **Enter on an empty line** when finished.
4. TeleGenisys automatically:
   - Strips formatting characters (`+`, spaces, hyphens, parentheses, dots).
   - Skips entries shorter than 7 digits.
   - Deduplicates repeated phone numbers while preserving order.
5. Each number is processed sequentially through the [OTP & 2FA login flow](#6-otp--2fa-login-flow).

---

## 4. Method 2: Import from a File (`.txt` or `.csv`)

Best for onboarding many phone numbers from a saved list.

1. Select **`[2] Import from a File`**.
2. Enter the path to your `.txt` or `.csv` file (surrounding quotes and `~` are handled automatically).
3. TeleGenisys parses, normalizes, deduplicates, registers each number as `pending` (if not already in `data/accounts.db`), and logs them in one by one.

### Supported `.txt` Format

- UTF-8 (BOM supported).
- Blank lines and lines starting with `#` are ignored.
- One phone number per line, or multiple separated by `,` or `;`.

Example `numbers.txt`:

```text
# Campaign batch 1
+14155550123
+447700900123, +919876543210
919811112222; +12025550199
```

### Supported `.csv` Format

- UTF-8 (BOM supported).
- **Header auto-detection (case-insensitive):** If the first row contains any of these column names, TeleGenisys reads only that column and skips the header row:
  - `phone`
  - `phone_number`
  - `number`
  - `mobile`
  - `tel`
- **No matching header:** TeleGenisys inspects each row and prefers the first cell starting with `+` (with at least 7 digits); otherwise it takes the first valid numeric cell with at least 7 digits.

Example `accounts.csv`:

```csv
label,phone_number,notes
Main,+14155550123,Primary account
Backup,+447700900123,Secondary
```

---

## 5. Method 3: Sync the Session Folder

Best for registering pre-existing Telethon `.session` files (including files copied during `setup.py` or placed manually into `sessions/`).

1. Select **`[3] Sync the Session Folder`**.
2. Press **Enter** to scan the workspace's default `sessions/` directory, **or** enter a custom folder path containing `.session` files.
3. For each `*.session` file found, TeleGenisys:
   1. Verifies the file is a valid non-empty SQLite database containing a `sessions` table.
   2. Connects via Telethon using your `.env` `API_ID` and `API_HASH`.
   3. Checks `is_user_authorized()`, fetches `get_me()`, and retrieves the account bio.
   4. Normalizes the filename to `<phone>.session` using the Telegram account's real phone number (falling back to the filename stem if unavailable).
   5. Copies external sessions safely into `sessions/` using `sqlite3.Connection.backup()`. If `<phone>.session` already exists in `sessions/`, you are prompted before overwriting.
   6. Inserts or updates the account row in `data/accounts.db`, marking it `active` (or keeping `cooldown` if an active FloodWait cooldown has not expired).

### What Happens on Errors During Sync

| Situation | Scanning Workspace `sessions/` | Scanning External Folder |
| :--- | :--- | :--- |
| Corrupt SQLite / missing `sessions` table | Quarantined to `sessions/unavailable accounts/` (`invalid`) | Skipped (untouched) |
| Unauthorized / revoked session | Quarantined (`invalid`) | Skipped (untouched) |
| Frozen account (`FrozenMethodInvalidError`) | Quarantined (`frozen`) | Skipped (untouched) |
| Banned / deactivated account | Quarantined (`banned`) | Skipped (untouched) |
| Timed FloodWait (`FloodWaitError`, etc.) | Cooldown saved (if registered); **not** quarantined | Skipped (untouched) |
| Network / transient OS error | Skipped; **not** quarantined | Skipped; **not** quarantined |

At the end, a summary shows: `Synced | Quarantined | Skipped`.

---

## 6. OTP & 2FA Login Flow

When logging in a phone number that is not yet authorized:

1. TeleGenisys calls `send_code_request(+<digits>)`.
2. Enter the **OTP login code** sent to your Telegram app or SMS.
   - You get up to **3 attempts** on `PhoneCodeInvalidError`.
   - If the code expires (`PhoneCodeExpiredError`), that number stops as `failed` so you can retry.
3. If the account has **Two-Step Verification (2FA)** enabled (`SessionPasswordNeededError`):
   - Enter your 2FA password (input is hidden).
   - You get up to **3 attempts** on `PasswordHashInvalidError`.
4. On success:
   - Fetches full profile (`get_me()`) and bio (`GetFullUserRequest`).
   - Saves the account in `data/accounts.db` with `status = 'active'`, clears cooldowns/errors, and records `last_checked_at`.
5. On cancellation or failure:
   - If the account had been temporarily restored from quarantine for re-login, it is safely moved **back** to `sessions/unavailable accounts/` so broken sessions never pollute `sessions/`.
   - On `PhoneNumberFloodError` or `PhonePasswordFloodError`, a **3600-second (1-hour)** cooldown is recorded.
   - On `FloodWaitError` (or other timed flood errors), the exact wait time from Telegram is recorded as a cooldown.

---

## 7. Verifying Accounts After Adding

After adding or syncing accounts, run a health check before launching campaigns:

1. Return to the main menu and open **`[2] Accounts Health Check`**.
2. Run **`[1] Quick Check`** for a fast authorization/profile check without messaging `@SpamBot`.
3. Optionally run **`[2] Full / Detailed Check`** to also update bios and query `@SpamBot` for spam limits.

> [!TIP]
> Campaign modules (`[6]`, `[7]`, `[8]`, `[9]`) automatically skip accounts that are quarantined, unhealthy, spam-limited, or currently inside an active FloodWait cooldown.

---

## 8. Understanding Account & Spam Statuses

### Account `status` Values

| Status | Meaning | Eligible for Campaigns? |
| :--- | :--- | :---: |
| `active` | Authorized and ready | Yes (if `spam_status` is not limited) |
| `cooldown` | Temporarily paused due to FloodWait | Automatically released once `cooldown_until` expires |
| `pending` | Registered, login not completed yet | No |
| `invalid` | Revoked, expired, corrupt, or missing session | No (quarantined) |
| `banned` | Account banned or deactivated by Telegram | No (quarantined) |
| `frozen` | Restricted/frozen (`FrozenMethodInvalidError`) | No (quarantined) |
| `logged_out` | Explicitly logged out via menu `[5]` | No |

### Account `spam_status` Values (from `@SpamBot` / campaigns)

| `spam_status` | Meaning | Eligible for Campaigns? |
| :--- | :--- | :---: |
| `unchecked` | `@SpamBot` check has not been run yet | Yes |
| `clean` | No limits reported by `@SpamBot` | Yes |
| `temp_limited` | Temporary restriction (or hit 3× `PeerFloodError`) | No |
| `limited` | Persistent spam/sending limit reported | No |
| `unknown` | Flagged as unknown spam limit | No |
| `spambot_check_failed` | Could not reach/read reply from `@SpamBot` | Yes (unless previously confirmed limited) |
| `unparsed_reply` | Received an unexpected message format from `@SpamBot` | Yes (re-check manually in Telegram) |

---

## 9. Quarantined Sessions & Re-Login

When a session becomes invalid, banned, frozen, or corrupt, TeleGenisys moves `<phone>.session` (plus any `-journal`, `-wal`, `-shm` sidecar files) into:

```text
sessions/unavailable accounts/
```

If a file with the same name already exists there, TeleGenisys appends a timestamp suffix (`_<YYYYMMDD_HHMMSS>.session`) instead of overwriting it.

To recover an account that can be signed back into:

- **Option A:** Open **`[3] Unhealthy Accounts & Recovery` → `[3] Re-login Invalid / Logged-Out Sessions`**, select the account(s), and complete OTP/2FA login.
- **Option B:** Paste or import the phone number again via **`[1] Manage & Login Accounts`** — TeleGenisys automatically checks quarantine and restores the session if login succeeds.

To inspect all currently registered accounts and their session file states (`Active (sessions/)`, `Quarantined`, or `Missing`), open **`[10] Settings & Configuration` → `[3] Inspect Accounts & Sessions Overview`**.

---

## 10. Best Practices & Common Issues

- **Use 3–7 active accounts** if you plan to run **Deep Prefix Scrape** or **Hidden Group Extraction** (both require 3 to 7 eligible accounts).
- **Avoid reusing the exact same `.session` file** simultaneously in two apps or terminals — doing so can trigger `AuthKeyDuplicatedError` or SQLite lock errors.
- **Always include the country code** (e.g., `+1`, `+44`, `+91`). Local-format numbers without a country code will fail with `PhoneNumberInvalidError`.
- **Keep backup copies** of `sessions/` and `data/accounts.db` outside this repository in a private encrypted folder.
- **Hit `PhoneNumberFloodError`?** Wait at least 1 hour (or longer if Telegram extends it) before retrying login requests on that number.

For more error explanations, see the [Troubleshooting & Safety Guide](Troubleshooting_and_Safety.md).
