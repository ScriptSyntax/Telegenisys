script_name = "TeleGenisys"
current_version = "1.2.1"

author_username = "@MidnightEvolution"
author_name = "Sara Louise"

last_input_text = "\n  Press enter to goto main menu"

ascii_logo = [
	r'''   _______     _         _____               _                  ''',
	r'''  |__   __|   | |       / ____|             (_)                 ''',
	r'''     | |  ___ | |  ___ | |  __   ___  _ __   _  ___  _   _  ___ ''',
	r'''     | | / _ \| | / _ \| | |_ | / _ \| '_ \ | |/ __|| | | |/ __|''',
	r'''     | ||  __/| ||  __/| |__| ||  __/| | | || |\__ \| |_| |\__ \   ''',
	r'''     |_| \___||_| \___| \_____| \___||_| |_||_||___/ \__, ||___/ ''',
	r'''                                                      __/ |     ''',
	r'''                                                     |___/      ''',
]


import os
import re
import sys
import json
import time
import shutil
import random
import sqlite3
import logging
from logging.handlers import RotatingFileHandler
import datetime
from pathlib import Path
from contextlib import closing, contextmanager

from dotenv import load_dotenv, set_key
from rich.console import Console
from rich.markup import escape
from rich.text import Text
from telethon import errors, utils
from telethon.sync import TelegramClient

TIMED_FLOOD_ERRORS = (
	errors.FloodWaitError,
	errors.FloodPremiumWaitError,
	errors.SlowModeWaitError,
	errors.TwoFaConfirmWaitError,
)
FROZEN_ACCOUNT_ERRORS = (errors.FrozenMethodInvalidError,)
ACCOUNT_BANNED_ERRORS = (
	errors.UserDeactivatedBanError,
	errors.UserDeactivatedError,
	errors.PhoneNumberBannedError,
)
SESSION_FATAL_ERRORS = (
	errors.AuthKeyUnregisteredError,
	errors.SessionRevokedError,
	errors.SessionExpiredError,
	errors.AuthKeyDuplicatedError,
	errors.AuthKeyInvalidError,
	errors.AuthKeyPermEmptyError,
)
LOGIN_FLOOD_ERRORS = (
	errors.PhoneNumberFloodError,
	errors.PhonePasswordFloodError,
)

UNHEALTHY_ACCOUNT_STATUSES = ("banned", "invalid", "logged_out", "frozen")
CONFIRMED_SPAM_LIMIT_STATUSES = ("limited", "temp_limited", "unknown")


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SESSIONS_DIR = BASE_DIR / "sessions"
UNAVAILABLE_SESSIONS_DIR = SESSIONS_DIR / "unavailable accounts"
LOGS_DIR = BASE_DIR / "logs"

ENV_PATH = BASE_DIR / ".env"
CONFIG_PATH = DATA_DIR / "config.json"
ACCOUNTS_DB_PATH = DATA_DIR / "accounts.db"
MEMBERS_DB_PATH = DATA_DIR / "members.db"

DEFAULT_CONFIG = {
	"min_delay": 45,
	"max_delay": 90,
	"per_account_limit": 20,
	"batch_size": 5,
	"cooldown_between_accounts": 90,
}


console = Console(highlight=False)

n = "[default]"
lg = "[bright_green]"
r = "[red]"
w = "[white]"
cy = "[cyan]"
ye = "[yellow]"
grey = "[bright_white]"
colors = [lg, r, w, cy, ye]

info = lg + r'  \[' + w + 'i' + lg + ']' + n
error = lg + r'  \[' + r + '!' + lg + ']' + n
success = w + r'  \[' + lg + '*' + w + ']' + n
INPUT = lg + r'  \[' + cy + '~' + lg + ']' + n
plus = w + r'  \[' + lg + '+' + w + ']' + n
minus = w + r'  \[' + lg + '-' + w + ']' + n


def logo():
	console.print()
	for char in ascii_logo:
		console.print(f"{random.choice(colors)}{char}{n}")


def decorative_text(text_messages, delay=0.008):
	rich_text = Text.from_markup(text_messages)
	if delay <= 0:
		console.print(rich_text, end="")
		return
	for idx in range(len(rich_text)):
		console.print(rich_text[idx:idx + 1], end="", soft_wrap=True)
		time.sleep(delay)


def clear():
	os.system('cls' if os.name == 'nt' else 'clear')


def ensure_directories():
	for folder in (DATA_DIR, SESSIONS_DIR, UNAVAILABLE_SESSIONS_DIR, LOGS_DIR):
		folder.mkdir(parents=True, exist_ok=True)


def get_logger():
	ensure_directories()
	logger = logging.getLogger(script_name)
	if not logger.handlers:
		logger.setLevel(logging.INFO)
		log_file = LOGS_DIR / "telegenisys.log"
		handler = RotatingFileHandler(
			log_file,
			maxBytes=5_000_000,
			backupCount=3,
			encoding="utf-8",
		)
		formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
		handler.setFormatter(formatter)
		logger.addHandler(handler)
		logger.propagate = False
	return logger


def log_event(level, message):
	try:
		logger = get_logger()
		lvl = level.upper()
		if lvl == "ERROR":
			logger.error(message)
		elif lvl == "WARNING":
			logger.warning(message)
		else:
			logger.info(message)
	except Exception:
		pass


def check_python_version(min_version=(3, 11)):
	if sys.version_info < min_version:
		req_str = ".".join(str(part) for part in min_version)
		cur_str = sys.version.split()[0]
		console.print(
			f"\n{error} [bold red]{script_name} requires Python {req_str} or newer! (Current: {cur_str})[/bold red]\n"
		)
		return False
	return True


def bootstrap_workspace():
	ensure_directories()
	init_accounts_db()
	init_members_db()
	raw_data = None
	if CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size > 0:
		try:
			with CONFIG_PATH.open("r", encoding="utf-8") as f:
				raw_data = json.load(f)
		except (OSError, json.JSONDecodeError):
			raw_data = None
	config = load_config()
	if raw_data != config:
		save_config(config)
	return config


def load_api_credentials():
	if not ENV_PATH.exists():
		return None, ""
	load_dotenv(ENV_PATH, override=True)
	raw_id = (os.getenv("API_ID") or "").strip()
	raw_hash = (os.getenv("API_HASH") or "").strip()
	api_id = int(raw_id) if raw_id.isdigit() and 1 <= int(raw_id) <= 2_147_483_647 else None
	return api_id, raw_hash


def save_api_credentials(api_id, api_hash):
	ensure_directories()
	try:
		parsed_id = int(api_id)
	except (TypeError, ValueError) as exc:
		raise ValueError("API_ID must be a positive 32-bit integer.") from exc
	if not (1 <= parsed_id <= 2_147_483_647):
		raise ValueError("API_ID must be between 1 and 2147483647.")
	cleaned_hash = str(api_hash or "").strip()
	if "\r" in cleaned_hash or "\n" in cleaned_hash or not re.fullmatch(r"[0-9a-fA-F]{16,64}", cleaned_hash):
		raise ValueError("API_HASH must be a single-line hex string (16-64 characters).")
	if not ENV_PATH.exists():
		ENV_PATH.write_text(
			"# Personal Telegram API credentials (obtain from https://my.telegram.org)\n"
			"API_ID=\n"
			"API_HASH=\n",
			encoding="utf-8",
		)
	set_key(str(ENV_PATH), "API_ID", str(parsed_id), quote_mode="never")
	set_key(str(ENV_PATH), "API_HASH", cleaned_hash, quote_mode="never")
	load_dotenv(ENV_PATH, override=True)


def load_config():
	ensure_directories()
	data = {}
	if CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size > 0:
		try:
			with CONFIG_PATH.open("r", encoding="utf-8") as f:
				loaded = json.load(f)
				if isinstance(loaded, dict):
					data = loaded
		except (OSError, json.JSONDecodeError) as e:
			log_event("WARNING", f"Failed to parse config.json, resetting defaults: {e}")

	sanitized = {}
	for key, default_val in DEFAULT_CONFIG.items():
		val = data.get(key, default_val)
		if isinstance(default_val, bool):
			sanitized[key] = val if isinstance(val, bool) else default_val
		elif isinstance(default_val, int):
			min_allowed = 0 if key == "cooldown_between_accounts" else 1
			sanitized[key] = val if isinstance(val, int) and not isinstance(val, bool) and val >= min_allowed else default_val
		else:
			sanitized[key] = val

	if sanitized["max_delay"] < sanitized["min_delay"]:
		sanitized["max_delay"] = sanitized["min_delay"]
	return sanitized


def save_config(config_data):
	ensure_directories()
	sanitized = dict(DEFAULT_CONFIG)
	for key, default_val in DEFAULT_CONFIG.items():
		if key in config_data:
			val = config_data[key]
			if isinstance(default_val, bool) and isinstance(val, bool):
				sanitized[key] = val
			elif isinstance(default_val, int) and isinstance(val, int) and not isinstance(val, bool):
				min_allowed = 0 if key == "cooldown_between_accounts" else 1
				if val >= min_allowed:
					sanitized[key] = val

	if sanitized["max_delay"] < sanitized["min_delay"]:
		sanitized["max_delay"] = sanitized["min_delay"]

	with CONFIG_PATH.open("w", encoding="utf-8") as f:
		json.dump(sanitized, f, indent=4)
	return sanitized


def update_config(updates):
	config = load_config()
	config.update(updates)
	return save_config(config)


def connect_db(db_path, enable_wal=False):
	ensure_directories()
	conn = sqlite3.connect(str(db_path), timeout=30.0)
	conn.row_factory = sqlite3.Row
	if enable_wal:
		conn.execute("PRAGMA journal_mode=WAL;")
	conn.execute("PRAGMA synchronous=NORMAL;")
	return conn


def init_accounts_db():
	with closing(connect_db(ACCOUNTS_DB_PATH, enable_wal=True)) as conn:
		conn.execute(
			"""
			CREATE TABLE IF NOT EXISTS accounts (
				id INTEGER PRIMARY KEY AUTOINCREMENT,
				user_id INTEGER,
				access_hash INTEGER,
				phone TEXT NOT NULL UNIQUE,
				session_name TEXT NOT NULL UNIQUE,
				username TEXT,
				first_name TEXT,
				last_name TEXT,
				bio TEXT,
				is_bot INTEGER DEFAULT 0,
				is_verified INTEGER DEFAULT 0,
				is_restricted INTEGER DEFAULT 0,
				is_scam INTEGER DEFAULT 0,
				is_fake INTEGER DEFAULT 0,
				is_premium INTEGER DEFAULT 0,
				lang_code TEXT,
				dc_id INTEGER,
				has_photo INTEGER DEFAULT 0,
				restriction_reason TEXT,
				get_me_json TEXT,
				status TEXT NOT NULL DEFAULT 'pending',
				spam_status TEXT NOT NULL DEFAULT 'unchecked',
				cooldown_until TEXT,
				last_error TEXT,
				last_checked_at TEXT,
				created_at TEXT DEFAULT CURRENT_TIMESTAMP,
				updated_at TEXT DEFAULT CURRENT_TIMESTAMP
			);
			"""
		)
		conn.execute("CREATE INDEX IF NOT EXISTS idx_accounts_status ON accounts(status);")
		conn.execute("CREATE INDEX IF NOT EXISTS idx_accounts_spam ON accounts(spam_status);")
		conn.commit()


def init_members_db():
	with closing(connect_db(MEMBERS_DB_PATH, enable_wal=True)) as conn:
		conn.execute(
			"""
			CREATE TABLE IF NOT EXISTS members (
				id INTEGER PRIMARY KEY AUTOINCREMENT,
				user_id INTEGER NOT NULL UNIQUE,
				access_hash INTEGER,
				username TEXT,
				full_name TEXT,
				source_group_id INTEGER,
				source_group_title TEXT,
				is_bot INTEGER DEFAULT 0,
				dc_id INTEGER,
				have_photo INTEGER DEFAULT 0,
				phone TEXT,
				online_status TEXT,
				was_online TEXT,
				add_status TEXT NOT NULL DEFAULT 'pending',
				dm_status TEXT NOT NULL DEFAULT 'pending',
				scraped_at TEXT DEFAULT CURRENT_TIMESTAMP,
				updated_at TEXT DEFAULT CURRENT_TIMESTAMP
			);
			"""
		)
		conn.execute("CREATE INDEX IF NOT EXISTS idx_members_username ON members(username);")
		conn.execute("CREATE INDEX IF NOT EXISTS idx_members_add_status ON members(add_status);")
		conn.execute("CREATE INDEX IF NOT EXISTS idx_members_dm_status ON members(dm_status);")
		conn.execute("CREATE INDEX IF NOT EXISTS idx_members_is_bot ON members(is_bot);")
		conn.execute(
			"""
			CREATE TABLE IF NOT EXISTS admins (
				id INTEGER PRIMARY KEY AUTOINCREMENT,
				user_id INTEGER NOT NULL UNIQUE,
				access_hash INTEGER,
				username TEXT,
				full_name TEXT,
				group_id INTEGER,
				group_title TEXT,
				scraped_at TEXT DEFAULT CURRENT_TIMESTAMP
			);
			"""
		)
		conn.execute(
			"""
			CREATE TABLE IF NOT EXISTS campaign_logs (
				id INTEGER PRIMARY KEY AUTOINCREMENT,
				account_phone TEXT,
				action TEXT NOT NULL,
				target_user_id INTEGER,
				status TEXT NOT NULL,
				details TEXT,
				created_at TEXT DEFAULT CURRENT_TIMESTAMP
			);
			"""
		)
		conn.commit()


def get_device_timezone():
	return datetime.datetime.now().astimezone().tzinfo


def device_now():
	return datetime.datetime.now().astimezone()


def device_now_iso():
	return device_now().isoformat()


def normalize_phone(phone):
	if phone is None:
		return ""
	raw = str(phone).strip()
	if not raw:
		return ""
	parsed = utils.parse_phone(raw)
	if parsed:
		return re.sub(r"\D", "", parsed)
	if re.fullmatch(r"[+\d\s().-]+", raw):
		return re.sub(r"\D", "", raw)
	return ""


def extract_get_me_fields(user, bio=None):
	if user is None:
		return {}
	photo = getattr(user, "photo", None)
	dc_id = getattr(photo, "dc_id", None) if photo else None
	restriction_reason = getattr(user, "restriction_reason", None)
	if restriction_reason:
		try:
			reason_text = json.dumps(
				[r_item.to_dict() if hasattr(r_item, "to_dict") else str(r_item) for r_item in restriction_reason],
				default=str,
			)
		except Exception:
			reason_text = str(restriction_reason)
	else:
		reason_text = None

	try:
		raw_json = json.dumps(user.to_dict(), default=str)
	except Exception:
		raw_json = None

	fields = {
		"user_id": getattr(user, "id", None),
		"access_hash": getattr(user, "access_hash", None),
		"phone": normalize_phone(getattr(user, "phone", None)),
		"username": getattr(user, "username", None),
		"first_name": getattr(user, "first_name", None),
		"last_name": getattr(user, "last_name", None),
		"is_bot": int(bool(getattr(user, "bot", False))),
		"is_verified": int(bool(getattr(user, "verified", False))),
		"is_restricted": int(bool(getattr(user, "restricted", False))),
		"is_scam": int(bool(getattr(user, "scam", False))),
		"is_fake": int(bool(getattr(user, "fake", False))),
		"is_premium": int(bool(getattr(user, "premium", False))),
		"lang_code": getattr(user, "lang_code", None),
		"dc_id": dc_id,
		"has_photo": int(bool(photo)),
		"restriction_reason": reason_text,
		"get_me_json": raw_json,
	}
	if bio is not None:
		fields["bio"] = bio
	return fields


def is_cooldown_active(cooldown_until):
	if not cooldown_until:
		return False
	now = device_now()
	try:
		cd_dt = datetime.datetime.fromisoformat(cooldown_until)
		if cd_dt.tzinfo is None:
			cd_dt = cd_dt.replace(tzinfo=now.tzinfo)
		return cd_dt > now
	except ValueError:
		return False


def upsert_account(
	phone,
	session_name=None,
	user=None,
	bio=None,
	status=None,
	spam_status=None,
	cooldown_until=...,
	last_error=...,
	checked=False,
):
	norm_phone = normalize_phone(phone)
	if not norm_phone and user is not None:
		norm_phone = normalize_phone(getattr(user, "phone", None))
	if not norm_phone:
		raise ValueError("Cannot store account without a valid phone number.")

	profile = extract_get_me_fields(user, bio=bio) if user is not None else {}
	now_iso = device_now_iso()
	ins_cooldown = None if cooldown_until is ... else cooldown_until
	ins_error = None if last_error is ... else last_error

	with closing(connect_db(ACCOUNTS_DB_PATH)) as conn:
		existing = conn.execute(
			"SELECT * FROM accounts WHERE phone = ?;",
			(norm_phone,),
		).fetchone()
		if existing is None and session_name:
			existing = conn.execute(
				"SELECT * FROM accounts WHERE session_name = ?;",
				(session_name,),
			).fetchone()

		if existing is None:
			sess_name = session_name or norm_phone
			conn.execute(
				"""
				INSERT INTO accounts (
					user_id, access_hash, phone, session_name, username,
					first_name, last_name, bio, is_bot, is_verified,
					is_restricted, is_scam, is_fake, is_premium, lang_code,
					dc_id, has_photo, restriction_reason, get_me_json,
					status, spam_status, cooldown_until, last_error,
					last_checked_at, created_at, updated_at
				) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
				""",
				(
					profile.get("user_id"),
					profile.get("access_hash"),
					norm_phone,
					sess_name,
					profile.get("username"),
					profile.get("first_name"),
					profile.get("last_name"),
					profile.get("bio"),
					profile.get("is_bot", 0),
					profile.get("is_verified", 0),
					profile.get("is_restricted", 0),
					profile.get("is_scam", 0),
					profile.get("is_fake", 0),
					profile.get("is_premium", 0),
					profile.get("lang_code"),
					profile.get("dc_id"),
					profile.get("has_photo", 0),
					profile.get("restriction_reason"),
					profile.get("get_me_json"),
					status or "pending",
					spam_status or "unchecked",
					ins_cooldown,
					ins_error,
					now_iso if checked else None,
					now_iso,
					now_iso,
				),
			)
		else:
			sess_name = session_name or existing["session_name"] or norm_phone
			conflict = conn.execute(
				"SELECT id FROM accounts WHERE (phone = ? OR session_name = ?) AND id != ?;",
				(norm_phone, sess_name, existing["id"]),
			).fetchone()
			if conflict is not None:
				raise ValueError(f"Account conflict between phone '{norm_phone}' and session '{sess_name}'.")
			updates = {
				"phone": norm_phone,
				"session_name": sess_name,
				"updated_at": now_iso,
			}
			for key, val in profile.items():
				if key != "phone":
					updates[key] = val
			if status is not None:
				updates["status"] = status
			if spam_status is not None:
				updates["spam_status"] = spam_status
			if cooldown_until is not ...:
				updates["cooldown_until"] = cooldown_until
			if last_error is not ...:
				updates["last_error"] = last_error
			if checked:
				updates["last_checked_at"] = now_iso

			set_clause = ", ".join(f"{col} = ?" for col in updates.keys())
			params = list(updates.values()) + [existing["id"]]
			conn.execute(f"UPDATE accounts SET {set_clause} WHERE id = ?;", params)

		conn.commit()
	return get_account(norm_phone)


def get_account(phone):
	raw_key = str(phone or "").strip()
	if not raw_key:
		return None
	candidate = Path(raw_key)
	lookup = candidate.stem if candidate.suffix == ".session" else raw_key
	norm_phone = normalize_phone(lookup)
	sess_key = norm_phone or lookup
	if not norm_phone and not sess_key:
		return None
	with closing(connect_db(ACCOUNTS_DB_PATH)) as conn:
		row = conn.execute(
			"SELECT * FROM accounts WHERE phone = ? OR session_name = ?;",
			(norm_phone, sess_key),
		).fetchone()
		return dict(row) if row else None


def list_accounts(statuses=None, spam_statuses=None):
	query = "SELECT * FROM accounts"
	clauses = []
	params = []

	if statuses:
		placeholders = ", ".join("?" for _ in statuses)
		clauses.append(f"status IN ({placeholders})")
		params.extend(statuses)
	if spam_statuses:
		placeholders = ", ".join("?" for _ in spam_statuses)
		clauses.append(f"spam_status IN ({placeholders})")
		params.extend(spam_statuses)

	if clauses:
		query += " WHERE " + " AND ".join(clauses)
	query += " ORDER BY id ASC;"

	with closing(connect_db(ACCOUNTS_DB_PATH)) as conn:
		rows = conn.execute(query, params).fetchall()
		return [dict(row) for row in rows]


def get_eligible_active_accounts():
	now = device_now()
	now_iso = now.isoformat()
	eligible = []

	with closing(connect_db(ACCOUNTS_DB_PATH)) as conn:
		placeholders = ", ".join("?" for _ in CONFIRMED_SPAM_LIMIT_STATUSES)
		rows = conn.execute(
			f"""
			SELECT * FROM accounts
			WHERE status IN ('active', 'cooldown')
			AND user_id IS NOT NULL
			AND spam_status NOT IN ({placeholders})
			ORDER BY id ASC;
			""",
			CONFIRMED_SPAM_LIMIT_STATUSES,
		).fetchall()
		for row in rows:
			acct = dict(row)
			if is_cooldown_active(acct.get("cooldown_until")):
				continue

			if acct["status"] == "cooldown":
				conn.execute(
					"UPDATE accounts SET status = 'active', cooldown_until = NULL, updated_at = ? WHERE id = ?;",
					(now_iso, acct["id"]),
				)
				acct["status"] = "active"
				acct["cooldown_until"] = None

			session_file = get_session_path(acct["session_name"])
			if session_file.exists():
				eligible.append(acct)

		conn.commit()
	return eligible


def update_account_state(
	phone,
	status=None,
	spam_status=None,
	cooldown_until=...,
	last_error=...,
	checked=False,
):
	raw_key = str(phone or "").strip()
	if not raw_key:
		return
	candidate = Path(raw_key)
	lookup = candidate.stem if candidate.suffix == ".session" else raw_key
	norm_phone = normalize_phone(lookup)
	sess_key = norm_phone or lookup
	if not norm_phone and not sess_key:
		return
	now_iso = device_now_iso()
	updates = {"updated_at": now_iso}

	if status is not None:
		updates["status"] = status
	if spam_status is not None:
		updates["spam_status"] = spam_status
	if cooldown_until is not ...:
		updates["cooldown_until"] = cooldown_until
	if last_error is not ...:
		updates["last_error"] = last_error
	if checked:
		updates["last_checked_at"] = now_iso

	set_clause = ", ".join(f"{col} = ?" for col in updates.keys())
	params = list(updates.values()) + [norm_phone, sess_key]

	with closing(connect_db(ACCOUNTS_DB_PATH)) as conn:
		conn.execute(
			f"UPDATE accounts SET {set_clause} WHERE phone = ? OR session_name = ?;",
			params,
		)
		conn.commit()


def set_account_cooldown(phone, wait_seconds, error_msg="FloodWaitError"):
	seconds = max(1, int(wait_seconds))
	until_dt = device_now() + datetime.timedelta(seconds=seconds)
	update_account_state(
		phone,
		status="cooldown",
		cooldown_until=until_dt.isoformat(),
		last_error=error_msg,
		checked=True,
	)


def delete_account(phone):
	raw_key = str(phone or "").strip()
	if not raw_key:
		return
	candidate = Path(raw_key)
	lookup = candidate.stem if candidate.suffix == ".session" else raw_key
	norm_phone = normalize_phone(lookup)
	sess_key = norm_phone or lookup
	if not norm_phone and not sess_key:
		return
	with closing(connect_db(ACCOUNTS_DB_PATH)) as conn:
		conn.execute(
			"DELETE FROM accounts WHERE phone = ? OR session_name = ?;",
			(norm_phone, sess_key),
		)
		conn.commit()


def is_account_flagged(acct):
	if not acct:
		return False
	st = acct.get("status")
	sp = acct.get("spam_status")
	if st in UNHEALTHY_ACCOUNT_STATUSES or sp in CONFIRMED_SPAM_LIMIT_STATUSES:
		return True
	if st == "cooldown" and is_cooldown_active(acct.get("cooldown_until")):
		return True
	return False


def get_accounts_summary():
	summary = {"total": 0, "active": 0, "cooldown": 0, "unhealthy": 0, "pending": 0}
	with closing(connect_db(ACCOUNTS_DB_PATH)) as conn:
		rows = conn.execute("SELECT status, spam_status, cooldown_until FROM accounts;").fetchall()
		summary["total"] = len(rows)
		for row in rows:
			st = row["status"]
			sp = row["spam_status"]
			if st in UNHEALTHY_ACCOUNT_STATUSES or sp in CONFIRMED_SPAM_LIMIT_STATUSES:
				summary["unhealthy"] += 1
			elif st == "cooldown" and is_cooldown_active(row["cooldown_until"]):
				summary["cooldown"] += 1
			elif st in ("active", "cooldown"):
				summary["active"] += 1
			else:
				summary["pending"] += 1
	return summary


def clear_members_db(clear_admins=True):
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		conn.execute("DELETE FROM members;")
		if clear_admins:
			conn.execute("DELETE FROM admins;")
		conn.commit()
		conn.execute("VACUUM;")


def bulk_insert_members(rows, batch_size=1000):
	if not rows:
		return 0
	sql = """
		INSERT INTO members (
			user_id, access_hash, username, full_name,
			source_group_id, source_group_title, is_bot, dc_id,
			have_photo, phone, online_status, was_online,
			add_status, dm_status, scraped_at, updated_at
		) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'pending', ?, ?)
		ON CONFLICT(user_id) DO UPDATE SET
			access_hash = excluded.access_hash,
			username = excluded.username,
			full_name = excluded.full_name,
			source_group_id = excluded.source_group_id,
			source_group_title = excluded.source_group_title,
			is_bot = excluded.is_bot,
			dc_id = excluded.dc_id,
			have_photo = excluded.have_photo,
			phone = excluded.phone,
			online_status = excluded.online_status,
			was_online = excluded.was_online,
			updated_at = excluded.updated_at;
	"""
	now_iso = device_now_iso()
	inserted = 0
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		for i in range(0, len(rows), batch_size):
			batch = [
				(
					r_item["user_id"],
					r_item.get("access_hash"),
					r_item.get("username") or "No Username",
					r_item.get("full_name") or "",
					r_item.get("source_group_id"),
					r_item.get("source_group_title") or "",
					int(bool(r_item.get("is_bot", False))),
					r_item.get("dc_id"),
					int(bool(r_item.get("have_photo", False))),
					r_item.get("phone"),
					r_item.get("online_status") or "Unknown",
					r_item.get("was_online"),
					now_iso,
					now_iso,
				)
				for r_item in rows[i:i + batch_size]
			]
			conn.executemany(sql, batch)
			conn.commit()
			inserted += len(batch)
	return inserted


def bulk_insert_admins(rows, batch_size=1000):
	if not rows:
		return 0
	sql = """
		INSERT INTO admins (
			user_id, access_hash, username, full_name,
			group_id, group_title, scraped_at
		) VALUES (?, ?, ?, ?, ?, ?, ?)
		ON CONFLICT(user_id) DO UPDATE SET
			access_hash = excluded.access_hash,
			username = excluded.username,
			full_name = excluded.full_name,
			group_id = excluded.group_id,
			group_title = excluded.group_title,
			scraped_at = excluded.scraped_at;
	"""
	now_iso = device_now_iso()
	inserted = 0
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		for i in range(0, len(rows), batch_size):
			batch = [
				(
					r_item["user_id"],
					r_item.get("access_hash"),
					r_item.get("username") or "No Username",
					r_item.get("full_name") or "",
					r_item.get("group_id"),
					r_item.get("group_title") or "",
					now_iso,
				)
				for r_item in rows[i:i + batch_size]
			]
			conn.executemany(sql, batch)
			conn.commit()
			inserted += len(batch)
	return inserted


def get_pending_members(mode="add", require_username=True, limit=None, exclude_bots=False, exclude_admins=False):
	if mode not in ("add", "dm"):
		raise ValueError(f"Invalid mode '{mode}': expected 'add' or 'dm'.")
	col = "add_status" if mode == "add" else "dm_status"
	clauses = [f"{col} = 'pending'"]
	if require_username:
		clauses.append("username IS NOT NULL AND username != '' AND username != 'No Username'")
	if exclude_bots:
		clauses.append("is_bot = 0")
	if exclude_admins:
		clauses.append("user_id NOT IN (SELECT user_id FROM admins)")

	sql = f"SELECT * FROM members WHERE {' AND '.join(clauses)} ORDER BY id ASC"
	params = []
	if limit is not None:
		limit_int = int(limit)
		if limit_int <= 0:
			return []
		sql += " LIMIT ?"
		params.append(limit_int)
	sql += ";"

	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		rows = conn.execute(sql, params).fetchall()
		return [dict(row) for row in rows]


def update_member_status(user_id, mode, new_status):
	if mode not in ("add", "dm"):
		raise ValueError(f"Invalid mode '{mode}': expected 'add' or 'dm'.")
	col = "add_status" if mode == "add" else "dm_status"
	now_iso = device_now_iso()
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		conn.execute(
			f"UPDATE members SET {col} = ?, updated_at = ? WHERE user_id = ?;",
			(new_status, now_iso, int(user_id)),
		)
		conn.commit()


def reset_member_statuses(mode="both"):
	now_iso = device_now_iso()
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		if mode == "add":
			conn.execute("UPDATE members SET add_status = 'pending', updated_at = ?;", (now_iso,))
		elif mode == "dm":
			conn.execute("UPDATE members SET dm_status = 'pending', updated_at = ?;", (now_iso,))
		else:
			conn.execute("UPDATE members SET add_status = 'pending', dm_status = 'pending', updated_at = ?;", (now_iso,))
		conn.commit()


def log_campaign_action(account_phone, action, target_user_id, status, details=""):
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		conn.execute(
			"""
			INSERT INTO campaign_logs (account_phone, action, target_user_id, status, details, created_at)
			VALUES (?, ?, ?, ?, ?, ?);
			""",
			(normalize_phone(account_phone), action, target_user_id, status, details, device_now_iso()),
		)
		conn.commit()


def get_members_summary():
	summary = {
		"group_title": "None",
		"total": 0,
		"pending_add": 0,
		"pending_dm": 0,
		"with_username": 0,
		"bots": 0,
	}
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		row = conn.execute(
			"""
			SELECT
				COUNT(*) AS total,
				SUM(CASE WHEN add_status = 'pending' AND username IS NOT NULL AND username != '' AND username != 'No Username' THEN 1 ELSE 0 END) AS pending_add,
				SUM(CASE WHEN dm_status = 'pending' AND username IS NOT NULL AND username != '' AND username != 'No Username' THEN 1 ELSE 0 END) AS pending_dm,
				SUM(CASE WHEN username IS NOT NULL AND username != '' AND username != 'No Username' THEN 1 ELSE 0 END) AS with_username,
				SUM(CASE WHEN is_bot = 1 THEN 1 ELSE 0 END) AS bots
			FROM members;
			"""
		).fetchone()
		if row and row["total"]:
			summary["total"] = row["total"] or 0
			summary["pending_add"] = row["pending_add"] or 0
			summary["pending_dm"] = row["pending_dm"] or 0
			summary["with_username"] = row["with_username"] or 0
			summary["bots"] = row["bots"] or 0
			grp = conn.execute(
				"SELECT source_group_title FROM members WHERE source_group_title IS NOT NULL AND source_group_title != '' LIMIT 1;"
			).fetchone()
			if grp:
				summary["group_title"] = grp["source_group_title"]
	return summary


def get_session_path(phone_or_stem):
	stem = Path(str(phone_or_stem)).stem
	norm = normalize_phone(stem) or stem
	return SESSIONS_DIR / f"{norm}.session"


def _move_session_artifacts(src_file, dest_dir):
	dest_dir.mkdir(parents=True, exist_ok=True)
	dest_file = dest_dir / src_file.name
	if dest_file.exists():
		stem = src_file.stem
		stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
		dest_file = dest_dir / f"{stem}_{stamp}{src_file.suffix}"
		counter = 1
		while dest_file.exists():
			dest_file = dest_dir / f"{stem}_{stamp}_{counter}{src_file.suffix}"
			counter += 1
	shutil.move(str(src_file), str(dest_file))

	for suffix in ("-journal", "-wal", "-shm"):
		sidecar = Path(str(src_file) + suffix)
		if sidecar.exists():
			try:
				shutil.move(str(sidecar), str(dest_file) + suffix)
			except OSError:
				pass
	return dest_file


def quarantine_session(phone_or_path, reason="Unauthorized or revoked session", status="invalid"):
	ensure_directories()
	raw_target = str(phone_or_path or "").strip()
	if not raw_target:
		return None
	candidate = Path(raw_target)
	if candidate.suffix != ".session":
		candidate = get_session_path(raw_target)

	acct_key = normalize_phone(candidate.stem) or candidate.stem
	acct = get_account(acct_key) or get_account(raw_target)
	if (not candidate.exists() or not candidate.is_file()) and acct and acct.get("session_name"):
		alt_candidate = get_session_path(acct["session_name"])
		if alt_candidate.exists() and alt_candidate.is_file():
			candidate = alt_candidate

	moved_path = None
	if candidate.exists() and candidate.is_file():
		try:
			moved_path = _move_session_artifacts(candidate, UNAVAILABLE_SESSIONS_DIR)
		except OSError as e:
			log_event("ERROR", f"Failed to quarantine session {candidate.name}: {e}")

	if acct:
		update_account_state(acct["phone"], status=status, last_error=reason, checked=True)
	elif acct_key and get_account(acct_key):
		update_account_state(acct_key, status=status, last_error=reason, checked=True)
	return moved_path


def get_flood_wait_seconds(exc, default=60):
	try:
		val = int(getattr(exc, "seconds", None) or default)
	except (TypeError, ValueError):
		val = int(default)
	return max(1, val)


def restore_session(phone_or_stem):
	ensure_directories()
	norm = normalize_phone(Path(str(phone_or_stem)).stem) or Path(str(phone_or_stem)).stem
	target = SESSIONS_DIR / f"{norm}.session"
	if target.exists():
		return target

	exact_q = UNAVAILABLE_SESSIONS_DIR / f"{norm}.session"
	if exact_q.exists():
		return _move_session_artifacts(exact_q, SESSIONS_DIR)

	matches = sorted(UNAVAILABLE_SESSIONS_DIR.glob(f"{norm}_*.session"))
	if matches:
		moved = _move_session_artifacts(matches[-1], SESSIONS_DIR)
		if moved.name != f"{norm}.session" and not target.exists():
			for suffix in ("-journal", "-wal", "-shm"):
				moved_sidecar = Path(str(moved) + suffix)
				if moved_sidecar.exists():
					try:
						moved_sidecar.rename(Path(str(target) + suffix))
					except OSError:
						pass
			moved.rename(target)
			return target
		return moved
	return None


def delete_session_files(phone_or_stem):
	norm = normalize_phone(Path(str(phone_or_stem)).stem) or Path(str(phone_or_stem)).stem
	removed = 0
	for folder in (SESSIONS_DIR, UNAVAILABLE_SESSIONS_DIR):
		for candidate in [folder / f"{norm}.session"] + list(folder.glob(f"{norm}_*.session")):
			if candidate.exists():
				try:
					candidate.unlink()
					removed += 1
				except OSError:
					pass
			for suffix in ("-journal", "-wal", "-shm"):
				sidecar = Path(str(candidate) + suffix)
				if sidecar.exists():
					try:
						sidecar.unlink()
					except OSError:
						pass
	return removed


def telegram_client(session_target, api_id=None, api_hash=None, flood_sleep_threshold=0, receive_updates=False):
	if api_id is None or not api_hash:
		env_id, env_hash = load_api_credentials()
		api_id = api_id or env_id
		api_hash = api_hash or env_hash

	if not api_id or not api_hash:
		msg = "Telegram API_ID / API_HASH are not configured. Set them in Settings or run setup.py."
		console.print(f"\n{error} [bold red]{msg}[/bold red]\n")
		log_event("ERROR", msg)
		raise RuntimeError(msg)

	ensure_directories()
	raw_target = str(session_target or "").strip()
	if not raw_target:
		raise ValueError("Session target cannot be empty.")
	target_path = Path(raw_target)
	if len(target_path.parts) == 1:
		stem = normalize_phone(target_path.stem) or target_path.stem
		session_stem = str(SESSIONS_DIR / stem)
	else:
		session_stem = str(target_path.with_suffix(""))

	return TelegramClient(
		session_stem,
		int(api_id),
		str(api_hash),
		flood_sleep_threshold=flood_sleep_threshold,
		receive_updates=receive_updates,
	)


@contextmanager
def managed_client(session_target, api_id=None, api_hash=None, flood_sleep_threshold=0, receive_updates=False):
	client = telegram_client(
		session_target,
		api_id=api_id,
		api_hash=api_hash,
		flood_sleep_threshold=flood_sleep_threshold,
		receive_updates=receive_updates,
	)
	try:
		client.connect()
		yield client
	finally:
		try:
			client.disconnect()
		except Exception:
			pass


def render_screen_header(show_dashboard=True):
	clear()
	logo()
	console.print()
	decorative_text(
		f" {lg} Version:{w} {current_version}{lg}  | Author:{w} {author_name} ({author_username}){n}\n"
	)
	if show_dashboard:
		try:
			acct_stats = get_accounts_summary()
			mem_stats = get_members_summary()
			console.print(
				f"\n  {cy}Accounts:{n} {w}{acct_stats['total']}{n} "
				f"({lg}Active: {acct_stats['active']}{n} | "
				f"{ye}Cooldown: {acct_stats['cooldown']}{n} | "
				f"{r}Unhealthy: {acct_stats['unhealthy']}{n})"
			)
			console.print(
				f"  {cy}Members DB:{n} Group: {w}{escape(str(mem_stats['group_title']))}{n} | "
				f"Total: {w}{mem_stats['total']}{n} | "
				f"Pending Add: {lg}{mem_stats['pending_add']}{n} | "
				f"Pending DM: {lg}{mem_stats['pending_dm']}{n}"
			)
		except sqlite3.Error as exc:
			console.print(f"\n  {ye}Dashboard unavailable (run setup.py to initialize DBs): {escape(str(exc))}{n}")
	console.print()


def prompt_text(prompt, default="", allow_empty=False, password=False):
	while True:
		try:
			raw = console.input(prompt, password=password).strip()
		except (EOFError, KeyboardInterrupt):
			console.print(f"\n{error} {r}Input cancelled.{n}")
			return None
		if raw:
			return raw
		if default != "":
			return default
		if allow_empty:
			return ""
		console.print(f"{error} {r}Value cannot be empty. Please try again.{n}")


def prompt_int(prompt, min_val=None, max_val=None, default=None):
	while True:
		try:
			raw = console.input(prompt).strip()
		except (EOFError, KeyboardInterrupt):
			console.print(f"\n{error} {r}Input cancelled.{n}")
			return None
		if not raw and default is not None:
			val = default
		else:
			try:
				val = int(raw)
			except ValueError:
				console.print(f"{error} {r}Please enter a valid number.{n}")
				continue
		if min_val is not None and val < min_val:
			console.print(f"{error} {r}Value must be at least {min_val}.{n}")
			continue
		if max_val is not None and val > max_val:
			console.print(f"{error} {r}Value must be at most {max_val}.{n}")
			continue
		return val


def prompt_choice(prompt, valid_choices):
	allowed = set(valid_choices)
	while True:
		val = prompt_int(prompt)
		if val is None:
			return None
		if val in allowed:
			console.print()
			return val
		console.print(f"{error} {r}Please select a valid option from {sorted(allowed)}.{n}")


def prompt_confirm(prompt, default=False, allow_cancel=False):
	try:
		raw = console.input(prompt).strip().lower()
	except (EOFError, KeyboardInterrupt):
		console.print()
		return None if allow_cancel else False
	if not raw:
		return default
	return raw in ("y", "yes")


def pause_menu(text=last_input_text):
	try:
		console.input(text)
	except (EOFError, KeyboardInterrupt):
		pass
