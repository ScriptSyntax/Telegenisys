# TeleGenisys User Guide

Complete walkthrough of every menu option, workflow, setting, and safeguard in **TeleGenisys v1.2.1**.

---

## Table of Contents

1. [Menu Overview & Recommended Workflow](#1-menu-overview--recommended-workflow)
2. [Live Dashboard Bar](#2-live-dashboard-bar)
3. [Account Management (`[1]`–`[5]`)](#3-account-management-15)
   - [`[1]` Manage & Login Accounts](#1-manage--login-accounts)
   - [`[2]` Accounts Health Check](#2-accounts-health-check)
   - [`[3]` Unhealthy Accounts & Recovery](#3-unhealthy-accounts--recovery)
   - [`[4]` Profile Manager](#4-profile-manager)
   - [`[5]` Logout / Remove Account](#5-logout--remove-account)
4. [Group Scraping (`[6]`)](#4-group-scraping-6)
   - [Export Public Group Members (Fast vs Deep Prefix)](#export-public-group-members)
   - [Extract Members from Hidden Groups](#extract-members-from-hidden-groups)
   - [Activity Filters at Scrape Time](#activity-filters-at-scrape-time)
5. [Filter & Inspect Scraped Data (`[7]`)](#5-filter--inspect-scraped-data-7)
   - [Remove Unwanted Users](#remove-unwanted-users)
   - [Exclude Users Already in Target Group](#exclude-users-already-in-target-group)
   - [Filter Members by Activity](#filter-members-by-activity)
6. [Member Adder (`[8]`)](#6-member-adder-8)
7. [Bulk Message Sender / DM (`[9]`)](#7-bulk-message-sender-dm-9)
   - [Message Templates & Placeholders](#message-templates--placeholders)
8. [Settings & Configuration (`[10]`)](#8-settings--configuration-10)
9. [Account Selection Shorthand](#9-account-selection-shorthand)

---

## 1. Menu Overview & Recommended Workflow

Launch TeleGenisys with `python Main.py`. You will see the **TeleGenisys Premium Menu**:

```text
[1] Manage & Login Accounts
[2] Accounts Health Check
[3] Unhealthy Accounts & Recovery
[4] Profile Manager
[5] Logout / Remove Account

[6] Scrape Group Member
[7] Filter & Inspect Scraped Data

[8] Member Adder (Single / Multi-Account Rotation)
[9] Bulk Message Sender (DM)

[10] Settings & Configuration
[0] Close & Exit
```

Typical end-to-end workflow:

```mermaid
flowchart LR
    A["Setup & API Creds (setup.py / [10])"] --> B["Login / Sync Accounts ([1])"]
    B --> C["Health & Spam Check ([2])"]
    C --> D["Scrape Source Group ([6])"]
    D --> E["Clean & Filter Dataset ([7])"]
    E --> F["Member Adder ([8])"]
    E --> G["Bulk DM Sender ([9])"]
    F --> H["Recovery & Recheck ([3])"]
    G --> H
```

---

## 2. Live Dashboard Bar

Every main menu and module home screen displays live totals read from `data/accounts.db` and `data/members.db`:

```text
Accounts: 5 (Active: 4 | Cooldown: 1 | Unhealthy: 0)
Members DB: Group: MySourceGroup | Total: 2450 | Pending Add: 1820 | Pending DM: 1820
```

- **`Active`:** Accounts ready to run (including cooldown accounts whose timer has expired).
- **`Cooldown`:** Accounts temporarily paused by a Telegram flood limit.
- **`Unhealthy`:** Accounts flagged as `banned`, `invalid`, `logged_out`, `frozen`, or confirmed spam-limited (`limited`, `temp_limited`, `unknown`).
- **`Pending Add` / `Pending DM`:** Only counts rows that are still `pending` **and** have a valid username (since `[8]` and `[9]` target strictly by username).

---

## 3. Account Management (`[1]`–`[5]`)

### `[1]` Manage & Login Accounts

Add accounts by pasting phone numbers, importing a `.txt`/`.csv` file, or syncing existing `.session` files. See the dedicated [Adding Accounts Guide](Adding_Accounts_Guide.md) for every detail and format example.

### `[2]` Accounts Health Check

Checks all accounts in `data/accounts.db` except those marked `logged_out`.

| Option | Name | What It Does |
| :--- | :--- | :--- |
| `[1]` | **Quick Check** | Validates SQLite session integrity, connects, confirms authorization, refreshes `get_me()` profile fields, and releases expired cooldowns. Does **not** message `@SpamBot`. |
| `[2]` | **Full / Detailed Check** | Everything in Quick Check, **plus** fetches the account bio (`GetFullUserRequest`), unblocks `@SpamBot`, sends `/start`, and waits up to 6 seconds to classify the reply. |

How `@SpamBot` replies are classified:
- Contains `"free as a bird"` or `"no limits are currently applied"` → `clean`
- Contains `"automatically"`, `"temporary"`, or `"until"` → `temp_limited`
- Contains `"limited"`, `"spam"`, or `"blocked"` → `limited`
- Empty/timeout or network error → `spambot_check_failed` (preserves prior `clean` status if it was previously clean)
- Unrecognized text → `unparsed_reply` (preserves prior `clean` status if it was previously clean)

Any unauthorized, revoked, banned, or frozen account encountered during a check is quarantined to `sessions/unavailable accounts/`. Timed flood errors place the account on cooldown without quarantining it.

### `[3]` Unhealthy Accounts & Recovery

| Option | Action | Details |
| :--- | :--- | :--- |
| `[1]` | **Inspect Flagged Accounts** | Displays a table of all unhealthy, spam-limited, or actively cooling accounts with `Status`, `Spam Status`, `Cooldown Until`, and truncated `Last Error` (up to 60 chars). |
| `[2]` | **Re-check Cooldown / SpamBot** | For `cooldown` accounts without a spam flag, checks if the timer expired and restores them to `active` (without messaging `@SpamBot`). For spam-flagged or failed/unparsed accounts (`temp_limited`, `limited`, `unknown`, `spambot_check_failed`, `unparsed_reply`), re-queries `@SpamBot` and restores clean accounts. |
| `[3]` | **Re-login Invalid / Logged-Out Sessions** | Multi-select accounts with status `invalid`, `logged_out`, or `pending` and run OTP/2FA login again. |
| `[4]` | **Purge Banned Accounts** | Lists all `banned` accounts and, after confirmation, permanently deletes both their `.session` files (from active and quarantine folders) and database rows. |

### `[4]` Profile Manager

Update Telegram profile details on `[1] Single Account`, `[2] Multiple Accounts`, or `[3] All User Accounts` (only `active` accounts are listed).

| Option | Field | Rules & Behavior |
| :--- | :--- | :--- |
| `[1]` | **First & Last Name** | First name is required; last name is optional (press Enter to leave blank). |
| `[2]` | **Bio (About)** | Optional (press Enter to clear). Automatically truncated to **70 characters**. |
| `[3]` | **Username** | Enter without `@`. Local validation enforces Telegram rules: letters `A–Z`, digits `0–9`, underscores `_`; must start with a letter; no `__`. |

Username validation rules:
- **Exact username (single account, no suffix):** `5`–`32` characters, cannot end with `_`.
- **Random 4-digit suffix (auto-enabled for multiple accounts, optional for single):** Base must be `1`–`28` characters; appends a random number from `1000` to `9999` to prevent collisions.

After each update, TeleGenisys refreshes `data/accounts.db` immediately.

### `[5]` Logout / Remove Account

| Option | Scope | Behavior |
| :--- | :--- | :--- |
| `[1]` | Single Account | Calls `client.log_out()` on Telegram, deletes `.session` files (+ sidecars), and removes the DB row. |
| `[2]` | Multiple Accounts | Same as above for a comma/range selection. |
| `[3]` | All User Accounts | Same as above for every account in `data/accounts.db`. |
| `[4]` | **Remove Locally Only** | Lets you pick Single / Multiple / All and deletes local `.session` files and DB rows **without** calling `client.log_out()` — the session stays logged in on Telegram's servers. |

Confirmation always defaults to **No** to prevent accidental deletions.

---

## 4. Group Scraping (`[6]`)

Saves scraped users into `data/members.db` (`members` table) and optional group admins into the `admins` table. Deleted accounts are automatically skipped.

> [!NOTE]
> Starting a new scrape clears the previous `members` and `admins` tables **only once the first batch of results is ready to save** (batch size: `1000` rows). If a scrape returns `0` results, TeleGenisys preserves your existing dataset unless you explicitly confirm clearing it.

### Export Public Group Members

Choose **`[6]` → `[1] Export Public Group Members`**, then select a mode:

| Mode | Accounts Required | How It Works | Best For |
| :--- | :---: | :--- | :--- |
| **`[1]` Fast Scrape** | `1` | Iterates participants directly with `iter_participants()`. | Groups up to ~**10,000** members |
| **`[2]` Deep Prefix Scrape** | `3` – `7` | Splits the **36 search prefixes** (`a`–`z`, `0`–`9`) evenly across the selected accounts sequentially. Deduplicates by `user_id` across all accounts. | Large supergroups (`> 10k` members) |

Additional behavior:
- Accepts `@username`, `t.me/...`, or private invite links (`/+...` or `joinchat/...`) and automatically joins the group if needed.
- On **Deep Prefix Scrape**, if an account hits `FloodWaitError`, is frozen, banned, revoked, or fails to access the group, its unfinished prefixes are handed off to the next account automatically.
- You can optionally save group admins (bots excluded) into the `admins` table.
- Press `Ctrl+C` at any time — TeleGenisys flushes collected rows so progress is not lost.

### Extract Members from Hidden Groups

Choose **`[6]` → `[2] Extract Members from the Hidden Groups`**.

Use this when a group hides its participant list (`ChatAdminRequiredError`).

- Requires **`3` – `7`** eligible active accounts.
- Prompts for the group link/username and the **total number of recent messages to scan** (default: `1000`).
- Distributes the message quota sequentially across selected accounts, advancing `offset_id` across supergroup/channel messages and saving unique non-deleted senders.
- **Basic group (`Chat`) limitation:** Because basic chat message IDs are per-user in Telegram, TeleGenisys intentionally stops after the first account instead of sharing `offset_id` across accounts.

### Activity Filters at Scrape Time

For public group scrapes, choose which users to save (evaluated in your device's local timezone):

| Choice | Label | Matches |
| :---: | :--- | :--- |
| `0` | All Users | Every non-deleted user |
| `1` | Active Users (Today & Yesterday) | `Online`, `Recently`, or `Offline` with `was_online` date today/yesterday |
| `2` | Active in the Last Week | Above + `LastWeek`, or `Offline` `< 7` days ago |
| `3` | Active in the Last Month | Above + `LastMonth`, or `Offline` `< 30` days ago |
| `4` | Non-Active Users | `Offline` `>= 30` days ago, empty, or unknown status |

---

## 5. Filter & Inspect Scraped Data (`[7]`)

Opening `[7]` always renders a live **Dataset Summary Table**:
- Scraped Group title
- Total Scraped Members
- With Username / No Username
- Bots / No Photo
- Pending Add / Pending DM (with username)
- Saved Group Admins
- Activity Buckets (`Online/Recent | Week | Month | Offline | Other`)

### Remove Unwanted Users

Choose **`[7]` → `[1]`**:

| Option | Removes |
| :--- | :--- |
| `[1]` | Non-Username Users (`NULL`, `''`, or `'No Username'`) |
| `[2]` | Bots (`is_bot = 1`) |
| `[3]` | Users Without Profile Photo (`have_photo = 0`) |
| `[4]` | Already Processed (`add_status != 'pending'`) — warns that matching rows with pending `dm_status` will also be deleted |
| `[5]` | Quick Clean (Non-Username + Bots) |

Whenever `1000` or more rows are deleted in a single operation, TeleGenisys automatically runs SQLite `VACUUM;` afterward to reclaim disk space.

### Exclude Users Already in Target Group

Choose **`[7]` → `[2]`**:

1. Pick one eligible active account.
2. Enter the target group username or invite link. TeleGenisys resolves it **without joining** (`join=False`), so the account must already have access/membership if it is private.
3. Optionally enable **Deep A–Z / 0–9 scan** if the target group has more than `10k` members.
4. TeleGenisys intersects fetched participant IDs with `data/members.db` (processed in SQL chunks of `900` IDs).
5. If overlaps are found, choose:
   - **`[1]` Delete them from `data/members.db`**
   - **`[2]` Mark `add_status = 'already_member'`** (keeps them available for Bulk DM!)

### Filter Members by Activity

Choose **`[7]` → `[3]`**:

1. Select which tier to **keep**:
   - `[1]` Active Today & Yesterday
   - `[2]` Active in Last Week (7 days)
   - `[3]` Active in Last Month (30 days)
   - `[4]` Non-Active (> 30 days / Unknown)
2. TeleGenisys previews **`Keep: X | Remove: Y`** before asking for confirmation.
3. Confirming deletes only the non-matching rows (and runs `VACUUM` if `>= 1000` rows are removed).

---

## 6. Member Adder (`[8]`)

Invites pending users from `data/members.db` into a target group using single or sequential multi-account rotation.

> [!IMPORTANT]
> **Username-only targeting:** TeleGenisys strictly resolves targets via `@username` (`client.get_input_entity(username)`) and **never** falls back to `InputPeerUser(user_id, access_hash)`. Rows without a valid username are automatically skipped.

### Step-by-Step

1. Make sure `data/members.db` has pending targets with usernames (scrape via `[6]` or reset statuses via `[10]` → `[4]`).
2. Select one or more eligible active accounts (see [Account Selection Shorthand](#9-account-selection-shorthand)).
3. Enter the target group (`@username`, `t.me/...`, or invite link). Each account automatically joins the group when its turn starts.
   - If the target is a **broadcast channel** (`megagroup=False`) rather than a supergroup, TeleGenisys logs and displays a warning.
   - If the target is not a group/channel at all, the account aborts cleanly.
4. Accept or override campaign settings (defaults loaded from `data/config.json`):
   - Minimum delay between invites (`1`–`3600` s)
   - Maximum delay between invites (`min_delay`–`7200` s)
   - Max targets attempted per account (`1`–`500`)
   - *(Multi-account only)* Batch size per account turn (`1`–`per_account_limit`)
   - *(Multi-account only)* Cooldown between account switches (`0`–`3600` s)
5. Review the **Campaign Plan Summary** (showing total max run capacity) and confirm.

### Rotation & Error Handling

- Rotation is **strictly sequential** (one Telethon sync client active at a time — never multi-threaded).
- Random delay (`randint(min_delay, max_delay)`) with live countdown runs between invites.
- On `PeerFloodError`, the target is placed at the **back of the queue** for another account to retry. After **`3` `PeerFloodError`s** on an account, that account is stopped and marked `spam_status = 'temp_limited'`.
- On `FloodWaitError` (or related timed flood errors), the target is returned to the **front of the queue**, the exact cooldown is saved in `data/accounts.db`, and rotation moves to the next account.
- On `UsersTooMuchError` (group is full), the entire campaign stops immediately.
- Every action is recorded in `campaign_logs` inside `data/members.db`.

### Possible `add_status` Values

| `add_status` | Meaning |
| :--- | :--- |
| `pending` | Not processed yet (or re-queued after stop/interrupt) |
| `added` | Invite succeeded |
| `privacy_restricted` | User blocks group invites (`UserPrivacyRestrictedError`) |
| `already_member` | User is already in the target group |
| `invite_requested` | Invite sent and pending admin approval |
| `failed` | Invalid/non-existent username, bot, deactivated user, mutual-contact-only, etc. |

At completion (or after `Ctrl+C`), TeleGenisys prints two Rich tables:
1. **Member Adder Campaign Report**
2. **Account Rotation Summary**

---

## 7. Bulk Message Sender / DM (`[9]`)

Sends direct messages to pending username-bearing targets in `data/members.db` using sequential multi-account rotation and the same safeguard engine as Member Adder.

### Step-by-Step

1. Open **`[9] Bulk Message Sender (DM)`**.
2. Create or load your message template (see below).
3. Review the live **Preview Panel** rendered against the first pending target and confirm.
4. Select one or more eligible active accounts.
5. Accept or customize delays, per-account limit, batch size, and switch cooldown.
6. Review the **Bulk DM Plan Summary** and confirm to begin.

### Message Templates & Placeholders

Choose how to provide your message:
- **`[1]` Enter / Paste Message in Terminal:** Type or paste multiple lines. Type **`END`** on its own line to finish, or **`CANCEL`** to abort.
- **`[2]` Load Message from a `.txt` File Path:** Reads a UTF-8 (BOM supported) text file.

Supported personalization placeholders:

| Placeholder | Resolves To | Fallback If Missing |
| :--- | :--- | :--- |
| `{first_name}` | First token of `full_name` | Target's username (without `@`) |
| `{last_name}` | Remaining part of `full_name` after first space | `""` (empty string) |
| `{name}` | Full name | Target's username (without `@`) |
| `{username}` | `@username` | `""` (empty string) |

Templates use safe regex substitution rather than Python `str.format()`, so literal curly braces (e.g., `{deal}` or JSON snippets) will **not** crash the sender.

### Possible `dm_status` Values

| `dm_status` | Meaning |
| :--- | :--- |
| `pending` | Not messaged yet (or left pending after interrupt/account flood) |
| `sent` | Message sent successfully |
| `failed` | Privacy restricted, blocked, deactivated, bot, invalid username, Premium required, etc. |

`PeerFloodError` (max `3` per account), `FloodWaitError`, frozen/banned/revoked session quarantine, and end-of-run Rich report tables work identically to [Member Adder](#6-member-adder-8).

---

## 8. Settings & Configuration (`[10]`)

| Option | Name | Details |
| :--- | :--- | :--- |
| `[1]` | **Set Telegram API ID & API Hash** | Displays current `API_ID` and masked `API_HASH` (last 4 chars visible only). Validates and writes updates to `.env`. |
| `[2]` | **Configure Delays & Limits** | Updates `data/config.json` with validated ranges (`min_delay`: `1–3600`, `max_delay`: `min_delay–7200`, `per_account_limit`: `1–500`, `batch_size`: `1–per_account_limit`, `cooldown_between_accounts`: `0–3600`). Press Enter to keep current values. |
| `[3]` | **Inspect Accounts & Sessions Overview** | Renders a full table of registered accounts (`Phone`, `Username`, `Name`, `Status`, `Spam`, `Session File` state: `Active`, `Quarantined`, or `Missing`). Also flags unsynced `.session` files and counts quarantined files. |
| `[4]` | **Reset Pending Add/DM Statuses or Clear Scraped DB** | `[1]` Reset `add_status` → `pending`; `[2]` Reset `dm_status` → `pending`; `[3]` Reset both; `[4]` Clear all rows from both `members` and `admins` tables (`VACUUM`s DB). |

---

## 9. Account Selection Shorthand

Whenever a menu asks you to choose multiple accounts (`[3]`, `[4]`, `[5]`, `[6]`, `[8]`, `[9]`), you can enter:

| Input Example | Selects |
| :--- | :--- |
| `1` | Account #1 |
| `1,3,5` | Accounts #1, #3, and #5 |
| `1-4` | Accounts #1 through #4 (reversed ranges like `4-1` also work) |
| `1,3-5` | Combined list and range (duplicates automatically ignored) |
| `all` | All eligible accounts *(available in `[6]` when count is within `min–max`, and in `[8]`/`[9]`)* |
| `0` | Cancel / Go Back |

---

Need help, want to request a feature, or want to build any new tools, scripts, or bots? Reach out to me on Telegram: **[@MidnightEvolution](https://t.me/MidnightEvolution)**.
See also: [Setup Guide](Setup_Guide.md) · [Adding Accounts Guide](Adding_Accounts_Guide.md) · [Troubleshooting & Safety Guide](Troubleshooting_and_Safety.md).
