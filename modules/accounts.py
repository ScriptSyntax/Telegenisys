import os
import csv
import re
import time
import random
import sqlite3
from pathlib import Path

from rich.markup import escape
from rich.table import Table
from telethon import errors
from telethon.tl.functions.account import UpdateProfileRequest, UpdateUsernameRequest
from telethon.tl.functions.contacts import UnblockRequest
from telethon.tl.functions.users import GetFullUserRequest

from modules.core import (
	script_name,
	SESSIONS_DIR,
	TIMED_FLOOD_ERRORS,
	FROZEN_ACCOUNT_ERRORS,
	ACCOUNT_BANNED_ERRORS,
	SESSION_FATAL_ERRORS,
	LOGIN_FLOOD_ERRORS,
	CONFIRMED_SPAM_LIMIT_STATUSES,
	n,
	lg,
	r,
	w,
	cy,
	ye,
	info,
	error,
	success,
	plus,
	minus,
	INPUT,
	console,
	render_screen_header,
	load_api_credentials,
	normalize_phone,
	is_cooldown_active,
	is_account_flagged,
	get_flood_wait_seconds,
	upsert_account,
	get_account,
	list_accounts,
	update_account_state,
	set_account_cooldown,
	delete_account,
	get_session_path,
	quarantine_session,
	restore_session,
	delete_session_files,
	managed_client,
	log_event,
	prompt_text,
	prompt_int,
	prompt_choice,
	prompt_confirm,
	pause_menu,
)

MAX_LOGIN_ATTEMPTS = 3
SPAM_RECHECK_STATUSES = ("temp_limited", "limited", "unknown", "spambot_check_failed", "unparsed_reply")


def _require_api_credentials():
	api_id, api_hash = load_api_credentials()
	if not api_id or not api_hash:
		console.print(
			f"{error} {r}Telegram API_ID / API_HASH are not configured. "
			f"Open \\[10] Settings & Configuration first.{n}"
		)
		pause_menu()
		return False
	return True


def _is_valid_session_sqlite(session_path):
	if not session_path.is_file() or session_path.stat().st_size == 0:
		return False
	conn = None
	try:
		ro_uri = session_path.resolve().as_uri() + "?mode=ro"
		conn = sqlite3.connect(ro_uri, uri=True)
		row = conn.execute(
			"SELECT name FROM sqlite_master WHERE type='table' AND name='sessions';"
		).fetchone()
		return bool(row)
	except (sqlite3.Error, OSError):
		return False
	finally:
		if conn is not None:
			try:
				conn.close()
			except sqlite3.Error:
				pass


def _fetch_user_bio(client, user):
	try:
		full = client(GetFullUserRequest(user))
		return getattr(getattr(full, "full_user", None), "about", None) or ""
	except Exception:
		return None


def _check_spambot_status(client):
	fatal_or_flood = TIMED_FLOOD_ERRORS + FROZEN_ACCOUNT_ERRORS + ACCOUNT_BANNED_ERRORS + SESSION_FATAL_ERRORS
	try:
		client(UnblockRequest(id="SpamBot"))
	except fatal_or_flood:
		raise
	except Exception:
		pass

	try:
		sent_msg = client.send_message("SpamBot", "/start")
		sent_id = getattr(sent_msg, "id", 0) or 0

		reply_text = ""
		for _ in range(6):
			time.sleep(1)
			msgs = client.get_messages("SpamBot", limit=3)
			for msg in msgs:
				if not getattr(msg, "out", False) and (getattr(msg, "id", 0) or 0) > sent_id:
					reply_text = (getattr(msg, "message", None) or "").strip()
					if reply_text:
						break
			if reply_text:
				break
	except fatal_or_flood:
		raise
	except Exception as exc:
		return "spambot_check_failed", f"@SpamBot check failed: {exc}"[:200]

	if not reply_text:
		return "spambot_check_failed", "No response received from @SpamBot."

	lowered = reply_text.lower()
	if "free as a bird" in lowered or "no limits are currently applied" in lowered:
		return "clean", ""
	if "automatically" in lowered or "temporary" in lowered or "until" in lowered:
		return "temp_limited", reply_text[:200]
	if "limited" in lowered or "spam" in lowered or "blocked" in lowered:
		return "limited", reply_text[:200]
	return "unparsed_reply", reply_text[:200]


def _select_accounts(accounts, mode="single", title="Select Account(s)"):
	if not accounts:
		console.print(f"{info} {ye}No matching accounts available.{n}")
		pause_menu()
		return []

	if mode == "all":
		return list(accounts)

	console.print(f"{info} {cy}{escape(title)}{n}\n")
	for idx, acct in enumerate(accounts, start=1):
		uname = f"@{acct['username']}" if acct.get("username") else "-"
		full_name = " ".join(
			p for p in (acct.get("first_name") or "", acct.get("last_name") or "") if p
		).strip() or "-"
		console.print(
			f"  {w}\\[{idx}]{n} {cy}{escape(str(acct.get('phone') or ''))}{n} "
			f"({escape(uname)} | {escape(full_name)}) "
			f"\\[{ye}{escape(str(acct.get('status') or 'pending'))}{n} / "
			f"{escape(str(acct.get('spam_status') or 'unchecked'))}]"
		)
	console.print(f"  {cy}\\[0]{n} {w}Cancel / Go Back{n}\n")

	if mode == "single":
		pick = prompt_int(f"{INPUT} {cy}Select account number: {n}", min_val=0, max_val=len(accounts))
		if not pick:
			return []
		return [accounts[pick - 1]]

	raw = prompt_text(
		f"{INPUT} {cy}Enter account numbers (e.g., 1,3 or 1-3, or 0 to cancel): {n}"
	)
	if raw is None or raw.strip() == "0":
		return []

	selected_indices = set()
	for part in raw.split(","):
		token = part.strip()
		if not token:
			continue
		if "-" in token:
			bounds = token.split("-", 1)
			if len(bounds) == 2 and bounds[0].strip().isdigit() and bounds[1].strip().isdigit():
				start_i, end_i = int(bounds[0].strip()), int(bounds[1].strip())
				if start_i > end_i:
					start_i, end_i = end_i, start_i
				start_i = max(1, start_i)
				end_i = min(len(accounts), end_i)
				for num in range(start_i, end_i + 1):
					selected_indices.add(num)
		elif token.isdigit():
			num = int(token)
			if 1 <= num <= len(accounts):
				selected_indices.add(num)

	if not selected_indices:
		console.print(f"{error} {r}No valid account numbers selected.{n}")
		pause_menu()
		return []

	return [accounts[i - 1] for i in sorted(selected_indices)]


def _login_single_number(raw_number):
	norm = normalize_phone(raw_number)
	if len(norm) < 7:
		console.print(f"{error} {r}Invalid phone number skipped: {escape(str(raw_number))}{n}")
		return "invalid"

	prev_acct = get_account(norm)
	prev_status = (prev_acct or {}).get("status", "invalid")
	had_active_session = get_session_path(norm).exists()
	restored_path = None if had_active_session else restore_session(norm)
	e164 = f"+{norm}"
	console.print(f"{plus} {lg}Starting session for {cy}{norm}{n}")

	pending_quarantine = None

	def _re_quarantine_if_aborted(reason="Login aborted before completion", status_override=None):
		nonlocal pending_quarantine
		if restored_path is not None and get_session_path(norm).exists():
			q_status = (
				status_override
				if status_override is not None
				else (prev_status if prev_status in ("invalid", "banned", "frozen", "logged_out") else "invalid")
			)
			pending_quarantine = (reason, q_status)

	try:
		with managed_client(norm) as client:
			if not client.is_user_authorized():
				try:
					client.send_code_request(e164)
				except errors.PhoneNumberInvalidError:
					console.print(f"{error} {r}Phone number ({norm}) is invalid.{n}")
					upsert_account(norm, status="invalid", last_error="PhoneNumberInvalidError", checked=True)
					pending_quarantine = ("PhoneNumberInvalidError", "invalid")
					return "invalid"

				signed_in = False
				for otp_attempt in range(1, MAX_LOGIN_ATTEMPTS + 1):
					code = prompt_text(f"{INPUT} {ye}Enter login code for ({w}{norm}{ye}): {n}")
					if code is None:
						_re_quarantine_if_aborted("Login cancelled before OTP entry")
						if restored_path is None:
							upsert_account(norm, status="pending", last_error="Login cancelled before OTP entry")
						return "cancelled"

					try:
						client.sign_in(e164, code)
						signed_in = True
						break
					except errors.PhoneCodeInvalidError:
						if otp_attempt < MAX_LOGIN_ATTEMPTS:
							console.print(
								f"{error} {r}Invalid login code entered for {norm}. "
								f"Attempts remaining: {MAX_LOGIN_ATTEMPTS - otp_attempt}.{n}"
							)
							continue
						console.print(f"{error} {r}Invalid login code entered for {norm} (max attempts reached).{n}")
						_re_quarantine_if_aborted("PhoneCodeInvalidError (max attempts reached)")
						if restored_path is None:
							upsert_account(norm, status="pending", last_error="PhoneCodeInvalidError")
						return "failed"
					except errors.PhoneCodeExpiredError:
						console.print(f"{error} {r}Login code expired for {norm}. Please retry login.{n}")
						_re_quarantine_if_aborted("PhoneCodeExpiredError")
						if restored_path is None:
							upsert_account(norm, status="pending", last_error="PhoneCodeExpiredError")
						return "failed"
					except errors.SessionPasswordNeededError:
						for pwd_attempt in range(1, MAX_LOGIN_ATTEMPTS + 1):
							password = prompt_text(
								f"{INPUT} {ye}Enter 2FA password for ({w}{norm}{ye}): {n}",
								password=True,
							)
							if password is None:
								_re_quarantine_if_aborted("Login cancelled before 2FA entry")
								if restored_path is None:
									upsert_account(norm, status="pending", last_error="Login cancelled before 2FA entry")
								return "cancelled"
							try:
								client.sign_in(password=password)
								signed_in = True
								break
							except errors.PasswordHashInvalidError:
								if pwd_attempt < MAX_LOGIN_ATTEMPTS:
									console.print(
										f"{error} {r}Invalid 2FA password for {norm}. "
										f"Attempts remaining: {MAX_LOGIN_ATTEMPTS - pwd_attempt}.{n}"
									)
									continue
								console.print(
									f"{error} {r}Invalid 2FA password for {norm} (max attempts reached).{n}"
								)
								_re_quarantine_if_aborted("Invalid 2FA password (max attempts reached)")
								if restored_path is None:
									upsert_account(norm, status="pending", last_error="Invalid 2FA password")
								return "failed"
						if signed_in:
							break

				if not signed_in:
					_re_quarantine_if_aborted("Login failed before completion")
					return "failed"

			me = client.get_me()
			if me is None:
				console.print(f"{error} {r}Unable to fetch profile for {norm}.{n}")
				pending_quarantine = ("get_me() returned None", "invalid")
				return "invalid"

			bio = _fetch_user_bio(client, me)
			upsert_account(
				norm,
				session_name=norm,
				user=me,
				bio=bio,
				status="active",
				cooldown_until=None,
				last_error="",
				checked=True,
			)
			acct_name = escape(me.first_name or norm)
			console.print(f"{success} {lg}Login successful: {cy}{acct_name}{lg} ({w}{norm}{lg}){n}")
			log_event("INFO", f"Logged in account {norm} (user_id={me.id}).")
			return "active"

	except FROZEN_ACCOUNT_ERRORS as exc:
		err_name = type(exc).__name__
		console.print(f"{error} {r}Account ({norm}) is frozen by Telegram ({err_name}).{n}")
		upsert_account(norm, status="frozen", last_error=err_name, checked=True)
		pending_quarantine = (err_name, "frozen")
		return "frozen"
	except ACCOUNT_BANNED_ERRORS as exc:
		err_name = type(exc).__name__
		console.print(f"{error} {r}Account ({norm}) is banned/deactivated ({err_name}).{n}")
		upsert_account(norm, status="banned", last_error=err_name, checked=True)
		pending_quarantine = (err_name, "banned")
		return "banned"
	except SESSION_FATAL_ERRORS as exc:
		err_name = type(exc).__name__
		console.print(f"{error} {r}Session ({norm}) is invalid/revoked ({err_name}).{n}")
		upsert_account(norm, status="invalid", last_error=err_name, checked=True)
		pending_quarantine = (err_name, "invalid")
		return "invalid"
	except LOGIN_FLOOD_ERRORS as exc:
		err_name = type(exc).__name__
		console.print(f"{error} {r}{err_name} for {norm}. Cooldown set to 3600s.{n}")
		_re_quarantine_if_aborted(f"{err_name} during login", status_override="cooldown")
		upsert_account(norm, status="cooldown")
		set_account_cooldown(norm, 3600, f"{err_name} (3600s) during login")
		return "cooldown"
	except TIMED_FLOOD_ERRORS as exc:
		wait_s = get_flood_wait_seconds(exc)
		err_name = type(exc).__name__
		console.print(f"{error} {r}{err_name} of {wait_s}s for {norm}.{n}")
		_re_quarantine_if_aborted(f"{err_name} ({wait_s}s) during login", status_override="cooldown")
		upsert_account(norm, status="cooldown")
		set_account_cooldown(norm, wait_s, f"{err_name} ({wait_s}s) during login")
		return "cooldown"
	except KeyboardInterrupt:
		console.print(f"\n{error} {r}Login cancelled.{n}")
		_re_quarantine_if_aborted("Login interrupted")
		return "cancelled"
	except Exception as exc:
		console.print(f"{error} {r}Failed to login {norm}: {escape(str(exc))}{n}")
		log_event("ERROR", f"Login failed for {norm}: {exc}")
		_re_quarantine_if_aborted(str(exc))
		if restored_path is None:
			upsert_account(norm, status="pending", last_error=str(exc))
		return "failed"
	finally:
		if pending_quarantine is not None:
			q_reason, q_status = pending_quarantine
			quarantine_session(norm, reason=q_reason, status=q_status)


def _login_paste_numbers():
	render_screen_header(show_dashboard=False)
	if not _require_api_credentials():
		return

	console.print(f"{info} {cy}Single / Multiline Paste Login{n}\n")
	console.print(f"      {w}Paste one or more phone numbers (one per line, e.g. +198765430).{n}")
	console.print(f"      {ye}Press Enter on an empty line when finished.{n}\n")

	raw_numbers = []
	while True:
		try:
			line = console.input(f"{INPUT} ").strip()
		except (EOFError, KeyboardInterrupt):
			console.print(f"\n{error} {r}Cancelled.{n}")
			pause_menu()
			return
		if not line:
			break
		for token in re.split(r"[,;]+", line):
			cleaned_token = token.strip()
			if cleaned_token:
				raw_numbers.append(cleaned_token)

	unique_norms = []
	seen = set()
	for raw in raw_numbers:
		norm = normalize_phone(raw)
		if len(norm) >= 7 and norm not in seen:
			seen.add(norm)
			unique_norms.append(norm)

	if not unique_norms:
		console.print(f"{error} {r}No valid phone numbers provided.{n}")
		pause_menu()
		return

	console.print(f"\n{info} {lg}Processing {w}{len(unique_norms)}{lg} phone number(s)...{n}\n")
	for norm in unique_norms:
		_login_single_number(norm)

	pause_menu()


def _extract_numbers_from_file(file_path):
	numbers = []
	suffix = file_path.suffix.lower()

	if suffix == ".csv":
		with file_path.open("r", encoding="utf-8-sig", errors="ignore") as f:
			rows = list(csv.reader(f))
		phone_col_idx = None
		start_idx = 0
		if rows:
			header_lower = [c.strip().lower() for c in rows[0]]
			for idx, col_name in enumerate(header_lower):
				if col_name in ("phone", "phone_number", "number", "mobile", "tel"):
					phone_col_idx = idx
					start_idx = 1
					break
		for row in rows[start_idx:]:
			if not row:
				continue
			if phone_col_idx is not None and phone_col_idx < len(row):
				norm = normalize_phone(row[phone_col_idx])
				if len(norm) >= 7:
					numbers.append(norm)
				continue
			plus_match = ""
			fallback_match = ""
			for cell in row:
				raw_cell = cell.strip()
				norm = normalize_phone(raw_cell)
				if len(norm) >= 7:
					if raw_cell.startswith("+"):
						plus_match = norm
						break
					if not fallback_match:
						fallback_match = norm
			picked = plus_match or fallback_match
			if picked:
				numbers.append(picked)
	else:
		with file_path.open("r", encoding="utf-8-sig", errors="ignore") as f:
			for raw_line in f:
				line = raw_line.strip()
				if not line or line.startswith("#"):
					continue
				for token in re.split(r"[,;]+", line):
					cleaned_token = token.strip()
					if not cleaned_token:
						continue
					norm = normalize_phone(cleaned_token)
					if len(norm) >= 7:
						numbers.append(norm)

	deduped = []
	seen = set()
	for num in numbers:
		if num not in seen:
			seen.add(num)
			deduped.append(num)
	return deduped


def _login_import_file():
	render_screen_header(show_dashboard=False)
	if not _require_api_credentials():
		return

	console.print(f"{info} {cy}Import Phone Numbers from File (.txt or .csv){n}\n")
	raw_path = prompt_text(f"{INPUT} {cy}Enter path to .txt or .csv file: {n}")
	if raw_path is None:
		return

	cleaned = raw_path.strip().strip('"').strip("'")
	try:
		src_file = Path(cleaned).expanduser().resolve()
	except (OSError, RuntimeError, ValueError) as exc:
		console.print(f"{error} {r}Invalid file path: {escape(str(exc))}{n}")
		pause_menu()
		return

	if not src_file.is_file():
		console.print(f"{error} {r}File not found: {escape(str(src_file))}{n}")
		pause_menu()
		return

	try:
		numbers = _extract_numbers_from_file(src_file)
	except OSError as exc:
		console.print(f"{error} {r}Could not read file: {escape(str(exc))}{n}")
		pause_menu()
		return

	if not numbers:
		console.print(f"{error} {r}No valid phone numbers found in {escape(src_file.name)}.{n}")
		pause_menu()
		return

	console.print(f"{info} {lg}Found {w}{len(numbers)}{lg} valid number(s). Logging in one by one...{n}\n")
	for norm in numbers:
		if get_account(norm) is None:
			upsert_account(norm, status="pending")
		_login_single_number(norm)

	pause_menu()


def _backup_session_file(src_file, dest_file):
	src_file = Path(src_file)
	dest_file = Path(dest_file)
	dest_file.parent.mkdir(parents=True, exist_ok=True)
	tmp_file = dest_file.with_suffix(".session.tmp")

	for suffix in ("", "-journal", "-wal", "-shm"):
		stale_tmp = Path(str(tmp_file) + suffix)
		if stale_tmp.exists():
			try:
				stale_tmp.unlink()
			except OSError:
				pass

	src_conn = None
	dst_conn = None
	try:
		try:
			ro_uri = src_file.resolve().as_uri() + "?mode=ro"
			src_conn = sqlite3.connect(ro_uri, uri=True, timeout=30.0)
			dst_conn = sqlite3.connect(str(tmp_file), timeout=30.0)
			src_conn.backup(dst_conn)
			dst_conn.commit()
		finally:
			if dst_conn is not None:
				try:
					dst_conn.close()
				except sqlite3.Error:
					pass
			if src_conn is not None:
				try:
					src_conn.close()
				except sqlite3.Error:
					pass

		for suffix in ("-journal", "-wal", "-shm"):
			for base_path in (dest_file, tmp_file):
				sidecar = Path(str(base_path) + suffix)
				if sidecar.exists():
					try:
						sidecar.unlink()
					except OSError:
						pass
		os.replace(str(tmp_file), str(dest_file))
	finally:
		for suffix in ("", "-journal", "-wal", "-shm"):
			leftover = Path(str(tmp_file) + suffix)
			if leftover.exists():
				try:
					leftover.unlink()
				except OSError:
					pass


def _sync_session_folder():
	render_screen_header(show_dashboard=False)
	if not _require_api_credentials():
		return

	console.print(f"{info} {cy}Sync Session Folder{n}")
	console.print(f"      {w}Leave empty to scan workspace sessions/ folder.{n}\n")

	raw_dir = prompt_text(
		f"{INPUT} {cy}Enter session folder path \\[{escape(str(SESSIONS_DIR))}]: {n}",
		default=str(SESSIONS_DIR),
	)
	if raw_dir is None:
		return

	cleaned = raw_dir.strip().strip('"').strip("'")
	try:
		src_dir = Path(cleaned).expanduser().resolve()
	except (OSError, RuntimeError, ValueError) as exc:
		console.print(f"{error} {r}Invalid folder path: {escape(str(exc))}{n}")
		pause_menu()
		return

	if not src_dir.is_dir():
		console.print(f"{error} {r}Directory does not exist: {escape(str(src_dir))}{n}")
		pause_menu()
		return

	try:
		candidates = sorted(src_dir.glob("*.session"))
	except OSError as exc:
		console.print(f"{error} {r}Unable to read folder: {escape(str(exc))}{n}")
		pause_menu()
		return

	if not candidates:
		console.print(f"{info} {ye}No .session files found in {escape(str(src_dir))}.{n}")
		pause_menu()
		return

	is_local_sessions = src_dir == SESSIONS_DIR.resolve()
	synced = 0
	quarantined = 0
	skipped = 0

	console.print(f"\n{info} {lg}Checking {w}{len(candidates)}{lg} session file(s)...{n}\n")

	for sess_file in candidates:
		if not _is_valid_session_sqlite(sess_file):
			console.print(f"{error} {r}Corrupt/invalid SQLite session: {escape(sess_file.name)}{n}")
			if is_local_sessions:
				quarantine_session(sess_file, reason="Corrupt or invalid session file", status="invalid")
				quarantined += 1
			else:
				skipped += 1
			continue

		me = None
		bio = None
		authorized = False
		err_reason = ""
		fail_status = "invalid"
		should_quarantine = False
		is_transient_error = False

		try:
			with managed_client(sess_file) as client:
				authorized = client.is_user_authorized()
				if authorized:
					me = client.get_me()
					if me is not None:
						bio = _fetch_user_bio(client, me)
					else:
						err_reason = "get_me() returned None"
						should_quarantine = True
				else:
					err_reason = "Session unauthorized or revoked"
					should_quarantine = True
		except FROZEN_ACCOUNT_ERRORS as exc:
			err_reason = f"Account frozen: {type(exc).__name__}"
			fail_status = "frozen"
			should_quarantine = True
		except TIMED_FLOOD_ERRORS as exc:
			wait_s = get_flood_wait_seconds(exc)
			err_name = type(exc).__name__
			err_reason = f"{err_name} ({wait_s}s)"
			norm_hint = normalize_phone(sess_file.stem)
			if norm_hint and get_account(norm_hint):
				set_account_cooldown(norm_hint, wait_s, f"{err_reason} during sync")
			console.print(
				f"{error} {ye}{err_name} ({wait_s}s) on {escape(sess_file.name)}; skipped without quarantining.{n}"
			)
			skipped += 1
			continue
		except ACCOUNT_BANNED_ERRORS as exc:
			err_reason = str(exc) or type(exc).__name__
			fail_status = "banned"
			should_quarantine = True
		except SESSION_FATAL_ERRORS as exc:
			err_reason = str(exc) or type(exc).__name__
			fail_status = "invalid"
			should_quarantine = True
		except (OSError, TimeoutError, ConnectionError) as exc:
			is_transient_error = True
			log_event("WARNING", f"Transient/network error syncing {sess_file.name}: {exc}")
			console.print(
				f"{error} {ye}Transient/network error on {escape(sess_file.name)} "
				f"({escape(str(exc))}); skipped without quarantining.{n}"
			)
		except Exception as exc:
			is_transient_error = True
			log_event("WARNING", f"Unexpected error syncing {sess_file.name}: {exc}")
			console.print(
				f"{error} {ye}Transient/network error on {escape(sess_file.name)} "
				f"({escape(str(exc))}); skipped without quarantining.{n}"
			)

		if is_transient_error:
			skipped += 1
			continue

		if authorized and me is not None:
			norm_phone = normalize_phone(getattr(me, "phone", None) or sess_file.stem)
			if not norm_phone:
				console.print(f"{error} {r}Could not determine phone number for {escape(sess_file.name)}.{n}")
				skipped += 1
				continue

			dest_file = get_session_path(norm_phone)
			if sess_file.resolve() != dest_file.resolve():
				if dest_file.exists():
					if not prompt_confirm(
						f"{INPUT} {ye}Active session {w}{escape(dest_file.name)}{ye} already exists. Overwrite? \\[y/n]: {n}",
						default=False,
					):
						skipped += 1
						continue
				try:
					_backup_session_file(sess_file, dest_file)
					if is_local_sessions:
						for suffix in ("", "-journal", "-wal", "-shm"):
							old_path = Path(str(sess_file) + suffix)
							if old_path.exists():
								try:
									old_path.unlink()
								except OSError:
									pass
				except (OSError, sqlite3.Error) as exc:
					console.print(f"{error} {r}Failed copying {escape(sess_file.name)} to sessions/: {escape(str(exc))}{n}")
					skipped += 1
					continue

			existing = get_account(norm_phone)
			still_cooling = (
				existing is not None
				and existing.get("status") == "cooldown"
				and is_cooldown_active(existing.get("cooldown_until"))
			)
			upsert_account(
				norm_phone,
				session_name=norm_phone,
				user=me,
				bio=bio,
				status="cooldown" if still_cooling else "active",
				cooldown_until=... if still_cooling else None,
				last_error=... if still_cooling else "",
				checked=True,
			)
			console.print(
				f"{success} {lg}Synced: {cy}{escape(me.first_name or norm_phone)}{lg} ({w}{norm_phone}{lg}){n}"
			)
			synced += 1
		else:
			reason = err_reason or "Session unauthorized or revoked"
			console.print(f"{error} {r}Unauthorized/revoked session {escape(sess_file.name)}: {escape(reason)}{n}")
			if is_local_sessions and should_quarantine:
				quarantine_session(sess_file, reason=reason, status=fail_status)
				quarantined += 1
			else:
				skipped += 1

	console.print(
		f"\n{success} {cy}Session sync complete -- Synced: {lg}{synced}{cy} | "
		f"Quarantined: {r}{quarantined}{cy} | Skipped: {ye}{skipped}{n}"
	)
	pause_menu()


def manage_accounts_menu():
	while True:
		render_screen_header(show_dashboard=True)
		console.print(f"{lg}  Manage & Login Accounts ==={n}\n")
		console.print(f"{w}   \\[1] Single/Multiline Paste{n}")
		console.print(f"{w}   \\[2] Import from a File{n}")
		console.print(f"{w}   \\[3] Sync the Session Folder{n}\n")
		console.print(f"{r}   \\[{w}0{r}]{cy} Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			_login_paste_numbers()
		elif user_choice == 2:
			_login_import_file()
		elif user_choice == 3:
			_sync_session_folder()


def _run_health_check(detailed=False):
	render_screen_header(show_dashboard=False)
	if not _require_api_credentials():
		return

	accounts = [a for a in list_accounts() if a.get("status") != "logged_out"]
	if not accounts:
		console.print(f"{info} {ye}No accounts found in data/accounts.db.{n}")
		pause_menu()
		return

	mode_label = "Full / Detailed Check" if detailed else "Quick Check"
	console.print(f"{info} {cy}Running {mode_label} on {w}{len(accounts)}{cy} account(s)...{n}\n")

	healthy_count = 0
	unhealthy_count = 0

	for acct in accounts:
		phone = acct["phone"]
		sess_path = get_session_path(acct["session_name"])
		if not sess_path.exists() or not _is_valid_session_sqlite(sess_path):
			console.print(f"{error} {r}{escape(str(phone))} -- Session file missing or corrupt.{n}")
			if sess_path.exists():
				quarantine_session(sess_path, reason="Corrupt session file", status="invalid")
			else:
				existing_status = acct.get("status")
				preserved_status = existing_status if existing_status in ("banned", "frozen") else "invalid"
				update_account_state(phone, status=preserved_status, last_error="Session file missing", checked=True)
			unhealthy_count += 1
			continue

		unauth_reason = ""
		try:
			with managed_client(sess_path) as client:
				if not client.is_user_authorized():
					unauth_reason = "Session unauthorized or revoked"
				else:
					me = client.get_me()
					if me is None:
						unauth_reason = "Session unauthorized or profile unavailable"
					else:
						bio = _fetch_user_bio(client, me) if detailed else None
						spam_st = None
						last_err = ...

						still_cooling = acct.get("status") == "cooldown" and is_cooldown_active(acct.get("cooldown_until"))
						if detailed:
							spam_st, spam_detail = _check_spambot_status(client)
							if spam_st in ("spambot_check_failed", "unparsed_reply") and acct.get("spam_status") == "clean":
								spam_st = "clean"
							if spam_detail:
								last_err = spam_detail
							elif not still_cooling:
								last_err = ""
						elif not still_cooling:
							last_err = ""

						new_status = "cooldown" if still_cooling else "active"
						cooldown_update = ... if still_cooling else None
						upsert_account(
							phone,
							session_name=acct["session_name"],
							user=me,
							bio=bio,
							status=new_status,
							spam_status=spam_st,
							cooldown_until=cooldown_update,
							last_error=last_err,
							checked=True,
						)

						disp_spam = spam_st or acct.get("spam_status") or "unchecked"
						console.print(
							f"{success} {lg}{escape(str(phone))} ({cy}@{escape(me.username or '-')}{lg}) -- "
							f"Status: {w}{escape(new_status)}{lg} | "
							f"Spam: {ye if disp_spam != 'clean' else lg}{escape(str(disp_spam))}{n}"
						)
						if new_status == "active" and disp_spam not in CONFIRMED_SPAM_LIMIT_STATUSES:
							healthy_count += 1
						else:
							unhealthy_count += 1

			if unauth_reason:
				console.print(f"{error} {r}{escape(str(phone))} -- {escape(unauth_reason)} (quarantined).{n}")
				quarantine_session(sess_path, reason=unauth_reason, status="invalid")
				unhealthy_count += 1

		except FROZEN_ACCOUNT_ERRORS as exc:
			err_name = type(exc).__name__
			console.print(f"{error} {r}{escape(str(phone))} -- Account frozen ({escape(err_name)}; quarantined).{n}")
			quarantine_session(sess_path, reason=f"Account frozen ({err_name})", status="frozen")
			unhealthy_count += 1
		except ACCOUNT_BANNED_ERRORS as exc:
			console.print(f"{error} {r}{escape(str(phone))} -- Account banned/deactivated (quarantined).{n}")
			quarantine_session(sess_path, reason=str(exc) or type(exc).__name__, status="banned")
			unhealthy_count += 1
		except SESSION_FATAL_ERRORS as exc:
			err_name = type(exc).__name__
			console.print(
				f"{error} {r}{escape(str(phone))} -- Session unauthorized or revoked ({escape(err_name)}; quarantined).{n}"
			)
			quarantine_session(sess_path, reason=f"Session unauthorized or revoked ({err_name})", status="invalid")
			unhealthy_count += 1
		except TIMED_FLOOD_ERRORS as exc:
			wait_s = get_flood_wait_seconds(exc)
			err_name = type(exc).__name__
			console.print(f"{error} {ye}{escape(str(phone))} -- {escape(err_name)} ({wait_s}s). Marked on cooldown.{n}")
			set_account_cooldown(phone, wait_s, f"{err_name} ({wait_s}s)")
			unhealthy_count += 1
		except Exception as exc:
			console.print(f"{error} {r}{escape(str(phone))} -- Check failed: {escape(str(exc))}{n}")
			update_account_state(phone, last_error=str(exc), checked=True)
			unhealthy_count += 1

	console.print(
		f"\n{success} {cy}{mode_label} finished -- Healthy: {lg}{healthy_count}{cy} | Flagged/Unhealthy: {r}{unhealthy_count}{n}"
	)
	pause_menu()


def accounts_health_menu():
	while True:
		render_screen_header(show_dashboard=True)
		console.print(f"{lg}  Accounts Health Check ==={n}\n")
		console.print(f"{w}   \\[1] Quick Check (Safe & Fast Session Check){n}")
		console.print(f"{w}   \\[2] Full / Detailed Check (Profile + Bio + @SpamBot){n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			_run_health_check(detailed=False)
		elif user_choice == 2:
			_run_health_check(detailed=True)


def _get_flagged_accounts():
	return [acct for acct in list_accounts() if is_account_flagged(acct)]


def _inspect_flagged_accounts():
	render_screen_header(show_dashboard=False)
	flagged = _get_flagged_accounts()
	if not flagged:
		console.print(f"{success} {lg}All accounts are currently healthy!{n}")
		pause_menu()
		return

	table = Table(show_header=True, header_style="bold yellow")
	table.add_column("Phone", style="white")
	table.add_column("Status", style="red")
	table.add_column("Spam Status", style="yellow")
	table.add_column("Cooldown Until", style="cyan")
	table.add_column("Last Error", style="bright_white")

	for acct in flagged:
		table.add_row(
			escape(str(acct.get("phone") or "")),
			escape(str(acct.get("status") or "")),
			escape(str(acct.get("spam_status") or "")),
			escape(str(acct.get("cooldown_until") or "-")),
			escape(str(acct.get("last_error") or "-")[:60]),
		)
	console.print(table)
	pause_menu()


def _recheck_cooldown_spambot():
	render_screen_header(show_dashboard=False)
	if not _require_api_credentials():
		return

	candidates = [
		a for a in list_accounts(statuses=["active", "cooldown"])
		if a.get("status") == "cooldown" or a.get("spam_status") in SPAM_RECHECK_STATUSES
	]
	if not candidates:
		console.print(f"{info} {ye}No cooldown or spam-flagged accounts to re-check.{n}")
		pause_menu()
		return

	restored = 0
	for acct in candidates:
		phone = acct["phone"]
		needs_spambot = acct.get("spam_status") in SPAM_RECHECK_STATUSES

		if not needs_spambot:
			if is_cooldown_active(acct.get("cooldown_until")):
				console.print(
					f"{info} {ye}{escape(str(phone))} FloodWait cooldown still active until "
					f"{escape(str(acct.get('cooldown_until') or '-'))} (skipped @SpamBot).{n}"
				)
			else:
				update_account_state(
					phone,
					status="active",
					cooldown_until=None,
					last_error="",
					checked=True,
				)
				console.print(f"{success} {lg}{escape(str(phone))} cooldown expired -> status=active{n}")
				restored += 1
			continue

		sess_path = get_session_path(acct["session_name"])
		if not sess_path.exists() or not _is_valid_session_sqlite(sess_path):
			if sess_path.exists():
				quarantine_session(sess_path, reason="Corrupt session file during recovery", status="invalid")
			else:
				update_account_state(phone, status="invalid", last_error="Session file missing", checked=True)
			console.print(f"{error} {r}{escape(str(phone))} session file missing or corrupt (marked invalid).{n}")
			continue

		unauth = False
		try:
			with managed_client(sess_path) as client:
				if not client.is_user_authorized():
					unauth = True
				else:
					me = client.get_me()
					if me is None:
						unauth = True
					else:
						spam_st, detail = _check_spambot_status(client)
						still_cooling = acct.get("status") == "cooldown" and is_cooldown_active(acct.get("cooldown_until"))
						if spam_st == "clean":
							new_status = "cooldown" if still_cooling else "active"
							upsert_account(
								phone,
								user=me,
								status=new_status,
								spam_status="clean",
								cooldown_until=... if still_cooling else None,
								last_error=... if still_cooling else "",
								checked=True,
							)
							if still_cooling:
								console.print(
									f"{info} {ye}{escape(str(phone))} @SpamBot=clean, but FloodWait cooldown is still active.{n}"
								)
							else:
								console.print(
									f"{success} {lg}{escape(str(phone))} recovered -> status=active, spam_status=clean{n}"
								)
								restored += 1
						else:
							new_spam_st = (
								acct.get("spam_status")
								if spam_st in ("spambot_check_failed", "unparsed_reply")
								and acct.get("spam_status") == "clean"
								else spam_st
							)
							new_status = "cooldown" if still_cooling else "active"
							update_account_state(
								phone,
								status=new_status,
								spam_status=new_spam_st,
								cooldown_until=... if still_cooling else None,
								last_error=detail or ...,
								checked=True,
							)
							console.print(
								f"{info} {ye}{escape(str(phone))} check result "
								f"(status={escape(new_status)}, spam={escape(str(new_spam_st))}).{n}"
							)
			if unauth:
				quarantine_session(sess_path, reason="Session unauthorized during recovery", status="invalid")
				console.print(f"{error} {r}{escape(str(phone))} session revoked (moved to unavailable accounts/).{n}")
		except FROZEN_ACCOUNT_ERRORS as exc:
			err_name = type(exc).__name__
			quarantine_session(sess_path, reason=f"Account frozen during recovery ({err_name})", status="frozen")
			console.print(f"{error} {r}{escape(str(phone))} account frozen (moved to unavailable accounts/).{n}")
		except ACCOUNT_BANNED_ERRORS as exc:
			quarantine_session(sess_path, reason=str(exc) or type(exc).__name__, status="banned")
			console.print(f"{error} {r}{escape(str(phone))} account banned/deactivated (moved to unavailable accounts/).{n}")
		except SESSION_FATAL_ERRORS as exc:
			err_name = type(exc).__name__
			quarantine_session(sess_path, reason=f"Session unauthorized during recovery ({err_name})", status="invalid")
			console.print(f"{error} {r}{escape(str(phone))} session revoked (moved to unavailable accounts/).{n}")
		except TIMED_FLOOD_ERRORS as exc:
			wait_s = get_flood_wait_seconds(exc)
			err_name = type(exc).__name__
			set_account_cooldown(phone, wait_s, f"{err_name} ({wait_s}s)")
			console.print(f"{error} {ye}{escape(str(phone))} hit {escape(err_name)} ({wait_s}s).{n}")
		except Exception as exc:
			console.print(f"{error} {r}{escape(str(phone))} error: {escape(str(exc))}{n}")

	console.print(f"\n{success} {cy}Recovery re-check complete -- Restored: {lg}{restored}{n}")
	pause_menu()


def _relogin_invalid_sessions():
	render_screen_header(show_dashboard=False)
	if not _require_api_credentials():
		return

	targets = list_accounts(statuses=["invalid", "logged_out", "pending"])
	selected = _select_accounts(targets, mode="multiple", title="Select Invalid / Logged-Out Accounts to Re-Login")
	if not selected:
		return

	console.print()
	for acct in selected:
		_login_single_number(acct["phone"])
	pause_menu()


def _purge_banned_accounts():
	render_screen_header(show_dashboard=False)
	banned = list_accounts(statuses=["banned"])
	if not banned:
		console.print(f"{info} {ye}No banned accounts found in data/accounts.db.{n}")
		pause_menu()
		return

	console.print(f"{info} {r}Found {len(banned)} banned account(s):{n}")
	for acct in banned:
		console.print(f"      {minus} {w}{escape(acct['phone'])}{n} ({escape(str(acct.get('last_error') or 'banned'))})")

	if prompt_confirm(f"\n{INPUT} {r}Permanently delete these banned records and their .session files? \\[y/n]: {n}"):
		for acct in banned:
			delete_session_files(acct["session_name"])
			delete_account(acct["phone"])
		log_event("INFO", f"Purged {len(banned)} banned account(s) from accounts.db.")
		console.print(f"{success} {lg}Purged {len(banned)} banned account(s).{n}")
	pause_menu()


def unhealthy_recovery_menu():
	while True:
		render_screen_header(show_dashboard=True)
		console.print(f"{lg}  Unhealthy Accounts & Recovery ==={n}\n")
		console.print(f"{w}   \\[1] Inspect Flagged Accounts{n}")
		console.print(f"{w}   \\[2] Re-check Cooldown / SpamBot{n}")
		console.print(f"{w}   \\[3] Re-login Invalid / Logged-Out Sessions{n}")
		console.print(f"{r}   \\[4] Purge Banned Accounts{n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3, 4])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			_inspect_flagged_accounts()
		elif user_choice == 2:
			_recheck_cooldown_spambot()
		elif user_choice == 3:
			_relogin_invalid_sessions()
		elif user_choice == 4:
			_purge_banned_accounts()


def validate_telegram_username(username, append_suffix=False):
	cleaned = str(username or "").strip().lstrip("@")
	if not cleaned:
		return False, "Username cannot be empty."
	if not re.fullmatch(r"[A-Za-z0-9_]+", cleaned):
		return False, "Username may only contain letters (A-Z), digits (0-9), and underscores (_)."
	if not re.match(r"[A-Za-z]", cleaned):
		return False, "Username must start with a letter (A-Z)."
	if "__" in cleaned:
		return False, "Username cannot contain consecutive underscores (__)."
	if append_suffix:
		if not (1 <= len(cleaned) <= 28):
			return False, "Base username must be 1 to 28 characters when appending a 4-digit suffix."
		sample_target = f"{cleaned[:28]}1234"
		if not re.fullmatch(r"[A-Za-z](?:[A-Za-z0-9]|_(?=[A-Za-z0-9])){4,31}", sample_target):
			return False, "Username format is invalid."
		return True, ""
	if not (5 <= len(cleaned) <= 32):
		return False, "Username must be 5 to 32 characters long."
	if cleaned.endswith("_"):
		return False, "Username cannot end with an underscore (_)."
	if not re.fullmatch(r"[A-Za-z](?:[A-Za-z0-9]|_(?=[A-Za-z0-9])){4,31}", cleaned):
		return False, "Username format is invalid."
	return True, ""


def _update_profiles_for_accounts(selected):
	if not selected:
		return

	console.print(f"\n{info} {cy}What would you like to update?{n}\n")
	console.print(f"{w}   \\[1] First & Last Name{n}")
	console.print(f"{w}   \\[2] Bio (About){n}")
	console.print(f"{w}   \\[3] Username{n}")
	console.print()
	console.print(f"{cy}   \\[0] Go Back{n}")

	action = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3])
	if action is None or action == 0:
		return

	first_name = last_name = bio_text = base_username = None
	append_suffix = False

	if action == 1:
		first_name = prompt_text(f"{INPUT} {ye}Enter first name: {n}")
		if first_name is None:
			return
		last_name = prompt_text(f"{INPUT} {ye}Enter last name (Optional, press Enter to skip): {n}", allow_empty=True)
		if last_name is None:
			return
	elif action == 2:
		bio_text = prompt_text(f"{INPUT} {ye}Enter new bio (max 70 chars, Enter to clear): {n}", allow_empty=True)
		if bio_text is None:
			return
		bio_text = bio_text[:70]
	elif action == 3:
		base_username = prompt_text(f"{INPUT} {ye}Enter base username (without @): {n}")
		if base_username is None:
			return
		base_username = base_username.strip().lstrip("@")
		append_suffix = len(selected) > 1 or prompt_confirm(
			f"{INPUT} {cy}Append random numeric suffix to avoid collisions? \\[y/n]: {n}", default=False
		)
		valid_uname, uname_err = validate_telegram_username(base_username, append_suffix=append_suffix)
		if not valid_uname:
			console.print(f"{error} {r}{escape(uname_err)}{n}")
			pause_menu()
			return

	console.print()
	for acct in selected:
		phone = acct["phone"]
		sess_path = get_session_path(acct["session_name"])
		if not sess_path.exists():
			console.print(f"{error} {r}{escape(str(phone))} -- Session file missing.{n}")
			continue

		unauth = False
		try:
			with managed_client(sess_path) as client:
				if not client.is_user_authorized():
					unauth = True
				else:
					if action == 1:
						client(UpdateProfileRequest(first_name=first_name, last_name=last_name))
					elif action == 2:
						client(UpdateProfileRequest(about=bio_text))
					elif action == 3:
						suffix = str(random.randint(1000, 9999)) if append_suffix else ""
						target_uname = (base_username[:28] + suffix) if append_suffix else base_username[:32]
						valid_target, target_err = validate_telegram_username(target_uname, append_suffix=False)
						if not valid_target:
							console.print(
								f"{error} {r}{escape(str(phone))} -- Invalid username: {escape(target_err)}{n}"
							)
							continue
						client(UpdateUsernameRequest(username=target_uname))

					me = client.get_me()
					if me is None:
						unauth = True
					else:
						updated_bio = _fetch_user_bio(client, me) if action == 2 else None
						upsert_account(
							phone,
							session_name=acct["session_name"],
							user=me,
							bio=updated_bio,
							status="active",
							last_error="",
							checked=True,
						)
						console.print(f"{plus} {lg}Updated profile for {cy}{escape(str(phone))}{lg} successfully.{n}")
			if unauth:
				quarantine_session(sess_path, reason="Session unauthorized or revoked", status="invalid")
				console.print(f"{error} {r}{escape(str(phone))} -- Session invalid/revoked (quarantined).{n}")

		except errors.UsernameOccupiedError:
			console.print(f"{error} {r}{escape(str(phone))} -- Username is already taken.{n}")
		except errors.UsernameInvalidError:
			console.print(f"{error} {r}{escape(str(phone))} -- Invalid username format.{n}")
		except errors.UsernameNotModifiedError:
			console.print(f"{info} {ye}{escape(str(phone))} -- Username unchanged.{n}")
		except errors.AboutTooLongError:
			console.print(f"{error} {r}{escape(str(phone))} -- Bio text is too long.{n}")
		except FROZEN_ACCOUNT_ERRORS as exc:
			err_name = type(exc).__name__
			quarantine_session(sess_path, reason=f"Account frozen ({err_name})", status="frozen")
			console.print(f"{error} {r}{escape(str(phone))} -- Account frozen ({escape(err_name)}; quarantined).{n}")
		except TIMED_FLOOD_ERRORS as exc:
			wait_s = get_flood_wait_seconds(exc)
			err_name = type(exc).__name__
			set_account_cooldown(phone, wait_s, f"{err_name} ({wait_s}s) in Profile Manager")
			console.print(f"{error} {ye}{escape(str(phone))} -- {escape(err_name)} ({wait_s}s).{n}")
		except ACCOUNT_BANNED_ERRORS as exc:
			quarantine_session(sess_path, reason=str(exc) or type(exc).__name__, status="banned")
			console.print(f"{error} {r}{escape(str(phone))} -- Account banned/deactivated (quarantined).{n}")
		except SESSION_FATAL_ERRORS as exc:
			quarantine_session(sess_path, reason=str(exc) or type(exc).__name__, status="invalid")
			console.print(f"{error} {r}{escape(str(phone))} -- Session invalid/revoked (quarantined).{n}")
		except Exception as exc:
			log_event("ERROR", f"Profile update failed for {phone}: {exc}")
			console.print(f"{error} {r}{escape(str(phone))} -- Profile update failed: {escape(str(exc))}{n}")

	pause_menu()


def profile_manager_menu():
	while True:
		render_screen_header(show_dashboard=True)
		if not _require_api_credentials():
			return

		accounts = list_accounts(statuses=["active"])
		console.print(f"{lg}  Profile Manager ==={n}\n")
		console.print(f"{w}   \\[1] Single Account{n}")
		console.print(f"{w}   \\[2] Multiple Accounts{n}")
		console.print(f"{w}   \\[3] All User Accounts{n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			selected = _select_accounts(accounts, mode="single", title="Select Account to Update")
			_update_profiles_for_accounts(selected)
		elif user_choice == 2:
			selected = _select_accounts(accounts, mode="multiple", title="Select Multiple Accounts to Update")
			_update_profiles_for_accounts(selected)
		elif user_choice == 3:
			selected = _select_accounts(accounts, mode="all")
			_update_profiles_for_accounts(selected)


def _logout_and_remove_accounts(selected, remote_logout=True):
	if not selected:
		return

	if remote_logout:
		console.print(f"\n{info} {r}Accounts queued for safe logout & removal: {w}{len(selected)}{n}")
	else:
		console.print(f"\n{info} {ye}Accounts queued for local removal only (remote sessions kept): {w}{len(selected)}{n}")

	for acct in selected:
		console.print(f"      {minus} {cy}{escape(acct['phone'])}{n} ({escape(str(acct.get('status') or ''))})")

	confirm_prompt = (
		f"\n{INPUT} {r}Proceed to log out and remove selected account(s)? \\[y/n]: {n}"
		if remote_logout
		else f"\n{INPUT} {ye}Proceed to remove selected account(s) locally only? \\[y/n]: {n}"
	)
	if not prompt_confirm(confirm_prompt, default=False):
		console.print(f"{info} {ye}Operation cancelled.{n}")
		pause_menu()
		return

	api_id, api_hash = load_api_credentials() if remote_logout else (None, "")
	removed = 0

	for acct in selected:
		phone = acct["phone"]
		sess_name = acct["session_name"]
		sess_path = get_session_path(sess_name)

		if remote_logout and api_id and api_hash and sess_path.exists():
			try:
				with managed_client(sess_path, api_id=api_id, api_hash=api_hash) as client:
					if client.is_user_authorized():
						client.log_out()
						console.print(f"{minus} {lg}{escape(str(phone))} -- Logged out from Telegram.{n}")
			except Exception as exc:
				console.print(
					f"{info} {ye}{escape(str(phone))} -- Remote logout skipped ({escape(str(exc))}); cleaning local files.{n}"
				)

		delete_session_files(sess_name)
		delete_account(phone)
		action_desc = "Logged out and removed" if remote_logout else "Removed locally (remote session kept)"
		log_event("INFO", f"{action_desc} account {phone}.")
		console.print(f"{success} {lg}{escape(str(phone))} -- Session & database record removed.{n}")
		removed += 1

	console.print(f"\n{success} {cy}Safely removed {w}{removed}{cy} account(s) from {cy}{script_name}{n}.")
	pause_menu()


def logout_remove_menu():
	while True:
		render_screen_header(show_dashboard=True)
		accounts = list_accounts()
		console.print(f"{lg}  Logout / Remove Account ==={n}\n")
		console.print(f"{w}   \\[1] Single Account{n}")
		console.print(f"{w}   \\[2] Multiple Accounts{n}")
		console.print(f"{r}   \\[3] All User Accounts{n}")
		console.print(f"{ye}   \\[4] Remove Locally Only (Keep Remote Session){n}\n")
		console.print(f"{cy}   \\[0] Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3, 4])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			selected = _select_accounts(accounts, mode="single", title="Select Account to Logout & Remove")
			_logout_and_remove_accounts(selected, remote_logout=True)
		elif user_choice == 2:
			selected = _select_accounts(accounts, mode="multiple", title="Select Multiple Accounts to Logout & Remove")
			_logout_and_remove_accounts(selected, remote_logout=True)
		elif user_choice == 3:
			if accounts:
				_logout_and_remove_accounts(accounts, remote_logout=True)
			else:
				console.print(f"{info} {ye}No accounts found to remove.{n}")
				pause_menu()
		elif user_choice == 4:
			if not accounts:
				console.print(f"{info} {ye}No accounts found to remove.{n}")
				pause_menu()
				continue
			console.print(f"{info} {cy}Remove Locally Only (Keep Remote Session){n}\n")
			console.print(f"{w}   \\[1] Single Account{n}")
			console.print(f"{w}   \\[2] Multiple Accounts{n}")
			console.print(f"{r}   \\[3] All User Accounts{n}\n")
			console.print(f"{cy}   \\[0] Go Back{n}")
			scope_choice = prompt_choice(f"\n{cy}  Select removal scope >>>  {n}", [0, 1, 2, 3])
			if scope_choice is None or scope_choice == 0:
				continue
			if scope_choice == 1:
				selected = _select_accounts(accounts, mode="single", title="Select Account to Remove Locally")
			elif scope_choice == 2:
				selected = _select_accounts(accounts, mode="multiple", title="Select Accounts to Remove Locally")
			else:
				selected = _select_accounts(accounts, mode="all")
			_logout_and_remove_accounts(selected, remote_logout=False)
