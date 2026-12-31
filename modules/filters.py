import datetime
from contextlib import closing

from rich.markup import escape
from rich.table import Table
from telethon import errors
from telethon.tl.types import User

from modules.core import (
	MEMBERS_DB_PATH,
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
	INPUT,
	console,
	render_screen_header,
	load_api_credentials,
	get_eligible_active_accounts,
	get_device_timezone,
	device_now,
	connect_db,
	quarantine_session,
	set_account_cooldown,
	managed_client,
	TIMED_FLOOD_ERRORS,
	FROZEN_ACCOUNT_ERRORS,
	ACCOUNT_BANNED_ERRORS,
	SESSION_FATAL_ERRORS,
	get_flood_wait_seconds,
	log_event,
	prompt_text,
	prompt_int,
	prompt_choice,
	prompt_confirm,
	pause_menu,
)
from modules.scraper import SEARCH_PREFIXES, _resolve_target_group


SQL_CHUNK_SIZE = 900
VACUUM_DELETE_THRESHOLD = 1000


def _get_detailed_stats():
	stats = {
		"group_title": "None",
		"total": 0,
		"admins": 0,
		"with_username": 0,
		"no_username": 0,
		"bots": 0,
		"no_photo": 0,
		"pending_add": 0,
		"pending_dm": 0,
		"online_recent": 0,
		"last_week": 0,
		"last_month": 0,
		"offline": 0,
		"offline_other": 0,
	}
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		row = conn.execute(
			"""
			SELECT
				COUNT(*) AS total,
				SUM(CASE WHEN username IS NOT NULL AND username != '' AND username != 'No Username' THEN 1 ELSE 0 END) AS with_username,
				SUM(CASE WHEN username IS NULL OR username = '' OR username = 'No Username' THEN 1 ELSE 0 END) AS no_username,
				SUM(CASE WHEN is_bot = 1 THEN 1 ELSE 0 END) AS bots,
				SUM(CASE WHEN have_photo = 0 THEN 1 ELSE 0 END) AS no_photo,
				SUM(CASE WHEN add_status = 'pending' AND username IS NOT NULL AND username != '' AND username != 'No Username' THEN 1 ELSE 0 END) AS pending_add,
				SUM(CASE WHEN dm_status = 'pending' AND username IS NOT NULL AND username != '' AND username != 'No Username' THEN 1 ELSE 0 END) AS pending_dm,
				SUM(CASE WHEN online_status IN ('UserStatusOnline', 'UserStatusRecently') THEN 1 ELSE 0 END) AS online_recent,
				SUM(CASE WHEN online_status = 'UserStatusLastWeek' THEN 1 ELSE 0 END) AS last_week,
				SUM(CASE WHEN online_status = 'UserStatusLastMonth' THEN 1 ELSE 0 END) AS last_month,
				SUM(CASE WHEN online_status = 'Offline' THEN 1 ELSE 0 END) AS offline,
				SUM(CASE WHEN online_status NOT IN ('UserStatusOnline', 'UserStatusRecently', 'UserStatusLastWeek', 'UserStatusLastMonth', 'Offline') OR online_status IS NULL THEN 1 ELSE 0 END) AS offline_other
			FROM members;
			"""
		).fetchone()

		if row and row["total"]:
			for key in (
				"total",
				"with_username",
				"no_username",
				"bots",
				"no_photo",
				"pending_add",
				"pending_dm",
				"online_recent",
				"last_week",
				"last_month",
				"offline",
				"offline_other",
			):
				stats[key] = row[key] or 0

			grp = conn.execute(
				"SELECT source_group_title FROM members WHERE source_group_title IS NOT NULL AND source_group_title != '' LIMIT 1;"
			).fetchone()
			if grp:
				stats["group_title"] = grp["source_group_title"]

		adm = conn.execute("SELECT COUNT(*) AS total_admins FROM admins;").fetchone()
		if adm:
			stats["admins"] = adm["total_admins"] or 0

	return stats


def _render_dataset_summary():
	stats = _get_detailed_stats()
	table = Table(show_header=True, header_style="bold cyan")
	table.add_column("Dataset Metric", style="white")
	table.add_column("Count / Value", style="bright_green")

	table.add_row("Scraped Group", escape(str(stats["group_title"])))
	table.add_row("Total Scraped Members", str(stats["total"]))
	table.add_row("With Username / No Username", f"{stats['with_username']} / {stats['no_username']}")
	table.add_row("Bots / No Photo", f"{stats['bots']} / {stats['no_photo']}")
	table.add_row("Pending Add / Pending DM (With Username)", f"{stats['pending_add']} / {stats['pending_dm']}")
	table.add_row("Saved Group Admins", str(stats["admins"]))
	table.add_row(
		"Activity Buckets (Online/Recent | Week | Month | Offline | Other)",
		f"{stats['online_recent']} | {stats['last_week']} | {stats['last_month']} | {stats['offline']} | {stats['offline_other']}",
	)
	console.print(table)
	console.print()
	return stats


def _maybe_vacuum_members_db(deleted_count, threshold=None, vacuum=None):
	if threshold is None:
		threshold = VACUUM_DELETE_THRESHOLD
	should_vacuum = vacuum if vacuum is not None else (deleted_count >= threshold)
	if not should_vacuum:
		return False
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		conn.execute("VACUUM;")
	return True


def _delete_user_ids_chunked(user_ids, vacuum=None):
	if not user_ids:
		return 0
	id_list = list(user_ids)
	deleted = 0
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		for i in range(0, len(id_list), SQL_CHUNK_SIZE):
			chunk = id_list[i:i + SQL_CHUNK_SIZE]
			placeholders = ", ".join("?" for _ in chunk)
			cur = conn.execute(f"DELETE FROM members WHERE user_id IN ({placeholders});", chunk)
			deleted += cur.rowcount or 0
		conn.commit()
	_maybe_vacuum_members_db(deleted, vacuum=vacuum)
	return deleted


def _mark_already_member_chunked(user_ids):
	if not user_ids:
		return 0
	id_list = list(user_ids)
	updated = 0
	now_iso = device_now().isoformat()
	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		for i in range(0, len(id_list), SQL_CHUNK_SIZE):
			chunk = id_list[i:i + SQL_CHUNK_SIZE]
			placeholders = ", ".join("?" for _ in chunk)
			cur = conn.execute(
				f"UPDATE members SET add_status = 'already_member', updated_at = ? WHERE user_id IN ({placeholders});",
				[now_iso] + chunk,
			)
			updated += cur.rowcount or 0
		conn.commit()
	return updated


def _remove_unwanted_users(vacuum=None):
	while True:
		render_screen_header(show_dashboard=False)
		console.print(f"{lg}  Remove Unwanted Users ==={n}\n")
		stats = _render_dataset_summary()
		if stats["total"] == 0:
			console.print(f"{info} {ye}No scraped members in data/members.db.{n}")
			pause_menu()
			return

		console.print(f"{w}   \\[1] Remove Non-Username Users ({stats['no_username']}){n}")
		console.print(f"{w}   \\[2] Remove Bots ({stats['bots']}){n}")
		console.print(f"{w}   \\[3] Remove Users Without Profile Photo ({stats['no_photo']}){n}")
		console.print(f"{w}   \\[4] Remove Already Processed (add_status != 'pending'){n}")
		console.print(f"{w}   \\[5] Quick Clean (Remove Non-Username + Bots){n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3, 4, 5])
		if choice is None or choice == 0:
			return

		where_map = {
			1: ("No-Username users", "username IS NULL OR username = '' OR username = 'No Username'"),
			2: ("Bot accounts", "is_bot = 1"),
			3: ("Users without profile photos", "have_photo = 0"),
			4: ("Already processed add targets", "add_status != 'pending'"),
			5: ("No-Username users and Bots", "(username IS NULL OR username = '' OR username = 'No Username' OR is_bot = 1)"),
		}
		label, where_sql = where_map[choice]

		with closing(connect_db(MEMBERS_DB_PATH)) as conn:
			count_row = conn.execute(f"SELECT COUNT(*) AS cnt FROM members WHERE {where_sql};").fetchone()
			match_count = count_row["cnt"] if count_row else 0

		if match_count == 0:
			console.print(f"{info} {ye}No rows matched '{label}'.{n}")
			pause_menu()
			continue

		extra_warn = " (Note: matching rows with pending dm_status will also be removed!)" if choice == 4 else ""
		if prompt_confirm(f"{INPUT} {ye}Delete {match_count} {label} from data/members.db?{extra_warn} \\[y/n]: {n}", default=False):
			with closing(connect_db(MEMBERS_DB_PATH)) as conn:
				cur = conn.execute(f"DELETE FROM members WHERE {where_sql};")
				conn.commit()
				deleted = cur.rowcount or 0
			_maybe_vacuum_members_db(deleted, vacuum=vacuum)
			log_event("INFO", f"Filter removed {deleted} rows ({label}).")
			console.print(f"{success} {lg}Removed {w}{deleted}{lg} row(s) successfully.{n}")
			pause_menu()


def _exclude_users_in_target_group():
	render_screen_header(show_dashboard=False)
	stats = _get_detailed_stats()
	if stats["total"] == 0:
		console.print(f"{info} {ye}No scraped members in data/members.db to filter.{n}")
		pause_menu()
		return

	api_id, api_hash = load_api_credentials()
	if not api_id or not api_hash:
		console.print(
			f"{error} {r}Telegram API_ID / API_HASH are not configured. "
			f"Open \\[10] Settings & Configuration first.{n}"
		)
		pause_menu()
		return

	accounts = get_eligible_active_accounts()
	if not accounts:
		console.print(f"{error} {r}No eligible active accounts available.{n}")
		pause_menu()
		return

	if len(accounts) == 1:
		acct = accounts[0]
	else:
		console.print(f"{info} {cy}Select Account to Fetch Target Group Participants:{n}\n")
		for idx, item in enumerate(accounts, start=1):
			uname = f"@{item['username']}" if item.get("username") else "-"
			console.print(f"  {w}\\[{idx}]{n} {cy}{escape(item['phone'])}{n} ({escape(uname)})")
		console.print(f"  {cy}\\[0]{n} {w}Go Back{n}\n")
		pick = prompt_int(f"{INPUT} {cy}Enter account number: {n}", min_val=0, max_val=len(accounts))
		if not pick:
			return
		acct = accounts[pick - 1]

	group_input = prompt_text(f"{INPUT} {cy}Enter Target Group username or invite link: {n}")
	if group_input is None:
		return

	use_deep = prompt_confirm(
		f"{INPUT} {cy}Use Deep A-Z / 0-9 scan if target group has > 10k members? \\[y/n]: {n}",
		default=False,
	)

	phone = acct["phone"]
	sess_name = acct["session_name"]
	target_ids = set()
	unauth = False
	group_title = group_input

	try:
		with managed_client(sess_name) as client:
			if not client.is_user_authorized():
				unauth = True
			else:
				group = _resolve_target_group(client, group_input, join=False)
				group_title = getattr(group, "title", None) or group_input
				console.print(f"\n{plus} {lg}Fetching participants from '{cy}{escape(group_title)}{lg}'...{n}\n")

				if not use_deep:
					for member in client.iter_participants(group):
						if isinstance(member, User):
							target_ids.add(member.id)
							if len(target_ids) % 25 == 0:
								console.print(f"{info} {lg}Fetched IDs: {w}{len(target_ids)}{n}   ", end="\r")
				else:
					total_keys = len(SEARCH_PREFIXES)
					for idx, key in enumerate(SEARCH_PREFIXES, start=1):
						for member in client.iter_participants(group, search=key):
							if isinstance(member, User):
								target_ids.add(member.id)
						pct = (idx / total_keys) * 100.0
						console.print(
							f"{info} {lg}Prefix '{w}{key}{lg}' ({w}{pct:.1f}%{lg}) | Unique IDs: {w}{len(target_ids)}{n}   ",
							end="\r",
						)
				console.print()

		if unauth:
			quarantine_session(sess_name, reason="Session unauthorized during target exclusion", status="invalid")
			console.print(f"{error} {r}Account {escape(phone)} session revoked (quarantined).{n}")
			pause_menu()
			return

	except errors.ChatAdminRequiredError:
		console.print(f"\n{error} {r}Cannot read participant list of '{escape(group_title)}' (admin rights required).{n}")
		pause_menu()
		return
	except (errors.ChannelPrivateError, errors.UsernameNotOccupiedError, ValueError) as exc:
		console.print(f"\n{error} {r}Could not access target group: {escape(str(exc))}{n}")
		pause_menu()
		return
	except FROZEN_ACCOUNT_ERRORS as exc:
		quarantine_session(sess_name, reason=f"Account frozen: {type(exc).__name__}", status="frozen")
		console.print(f"\n{error} {r}Account {escape(phone)} is frozen (quarantined).{n}")
		pause_menu()
		return
	except ACCOUNT_BANNED_ERRORS as exc:
		quarantine_session(sess_name, reason=str(exc), status="banned")
		console.print(f"\n{error} {r}Account {escape(phone)} banned/deactivated (quarantined).{n}")
		pause_menu()
		return
	except SESSION_FATAL_ERRORS as exc:
		quarantine_session(sess_name, reason=str(exc), status="invalid")
		console.print(f"\n{error} {r}Account {escape(phone)} session revoked (quarantined).{n}")
		pause_menu()
		return
	except KeyboardInterrupt:
		console.print(f"\n{error} {ye}Target group fetch cancelled by user.{n}")
		pause_menu()
		return
	except TIMED_FLOOD_ERRORS as exc:
		wait_s = get_flood_wait_seconds(exc)
		set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) in target filter")
		console.print(f"\n{error} {ye}{escape(type(exc).__name__)} ({wait_s}s) hit on {escape(phone)}.{n}")
		pause_menu()
		return
	except Exception as exc:
		log_event("ERROR", f"Target exclusion error: {exc}")
		console.print(f"\n{error} {r}Error fetching target participants: {escape(str(exc))}{n}")
		pause_menu()
		return

	if not target_ids:
		console.print(f"{info} {ye}No participants fetched from target group.{n}")
		pause_menu()
		return

	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		db_ids = {row["user_id"] for row in conn.execute("SELECT user_id FROM members;").fetchall()}

	overlap_ids = db_ids.intersection(target_ids)
	if not overlap_ids:
		console.print(f"{success} {lg}None of your scraped members are already in '{escape(group_title)}'.{n}")
		pause_menu()
		return

	console.print(
		f"\n{info} {lg}Found {w}{len(overlap_ids)}{lg} scraped member(s) already in '{cy}{escape(group_title)}{lg}'.{n}\n"
	)
	console.print(f"{w}   \\[1] Delete them from data/members.db{n}")
	console.print(f"{w}   \\[2] Mark add_status = 'already_member' (keep for Bulk DM){n}")
	console.print()
	console.print(f"{cy}   \\[0] Cancel{n}")

	action = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2])
	if action is None or action == 0:
		return

	if action == 1:
		affected = _delete_user_ids_chunked(overlap_ids)
		log_event("INFO", f"Deleted {affected} already-in-target members from members.db.")
		console.print(f"{success} {lg}Deleted {w}{affected}{lg} member(s) from data/members.db.{n}")
	else:
		affected = _mark_already_member_chunked(overlap_ids)
		log_event("INFO", f"Marked {affected} members as 'already_member' in members.db.")
		console.print(f"{success} {lg}Marked {w}{affected}{lg} member(s) as 'already_member'.{n}")

	pause_menu()


def _row_matches_activity(online_status, was_online_iso, mode, now_local):
	local_tz = get_device_timezone()
	yesterday = now_local - datetime.timedelta(days=1)

	parsed_dt = None
	if was_online_iso:
		try:
			parsed_dt = datetime.datetime.fromisoformat(was_online_iso)
			if parsed_dt.tzinfo is None:
				parsed_dt = parsed_dt.replace(tzinfo=local_tz)
			else:
				parsed_dt = parsed_dt.astimezone(local_tz)
		except ValueError:
			parsed_dt = None

	if mode == 1:
		if online_status in ("UserStatusOnline", "UserStatusRecently"):
			return True
		if online_status == "Offline" and parsed_dt is not None:
			return parsed_dt.date() in (now_local.date(), yesterday.date())
		return False

	if mode == 2:
		if online_status in ("UserStatusOnline", "UserStatusRecently", "UserStatusLastWeek"):
			return True
		if online_status == "Offline" and parsed_dt is not None:
			return (now_local.date() - parsed_dt.date()).days < 7
		return False

	if mode == 3:
		if online_status in ("UserStatusOnline", "UserStatusRecently", "UserStatusLastWeek", "UserStatusLastMonth"):
			return True
		if online_status == "Offline" and parsed_dt is not None:
			return (now_local.date() - parsed_dt.date()).days < 30
		return False

	if mode == 4:
		if online_status in ("UserStatusOnline", "UserStatusRecently", "UserStatusLastWeek", "UserStatusLastMonth"):
			return False
		if online_status == "Offline" and parsed_dt is not None:
			return (now_local.date() - parsed_dt.date()).days >= 30
		return True

	return True


def _filter_members_by_activity():
	render_screen_header(show_dashboard=False)
	stats = _get_detailed_stats()
	if stats["total"] == 0:
		console.print(f"{info} {ye}No scraped members in data/members.db to filter.{n}")
		pause_menu()
		return

	console.print(f"{lg}  Filter Members by Activity ==={n}\n")
	console.print(f"{w}   \\[1] Keep Only Active Today & Yesterday{n}")
	console.print(f"{w}   \\[2] Keep Only Active in Last Week (7 days){n}")
	console.print(f"{w}   \\[3] Keep Only Active in Last Month (30 days){n}")
	console.print(f"{w}   \\[4] Keep Only Non-Active (> 30 days / Unknown){n}")
	console.print()
	console.print(f"{cy}   \\[0] Go Back{n}")

	mode = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3, 4])
	if mode is None or mode == 0:
		return

	now_local = device_now()
	remove_ids = []
	keep_count = 0

	with closing(connect_db(MEMBERS_DB_PATH)) as conn:
		rows = conn.execute("SELECT user_id, online_status, was_online FROM members;").fetchall()
		for row in rows:
			if _row_matches_activity(row["online_status"], row["was_online"], mode, now_local):
				keep_count += 1
			else:
				remove_ids.append(row["user_id"])

	if not remove_ids:
		console.print(f"{success} {lg}All {keep_count} member(s) already match this activity filter.{n}")
		pause_menu()
		return

	console.print(
		f"\n{info} {cy}Preview -- Keep: {lg}{keep_count}{cy} | Remove: {r}{len(remove_ids)}{n}"
	)
	if prompt_confirm(f"{INPUT} {ye}Delete the {len(remove_ids)} non-matching member(s)? \\[y/n]: {n}", default=False):
		deleted = _delete_user_ids_chunked(remove_ids)
		log_event("INFO", f"Activity filter (mode={mode}) kept {keep_count}, deleted {deleted} rows.")
		console.print(f"{success} {lg}Activity filter applied! Kept {w}{keep_count}{lg}, removed {w}{deleted}{lg}.{n}")
	pause_menu()


def filters_menu():
	while True:
		render_screen_header(show_dashboard=True)
		console.print(f"{lg}  Filter & Inspect Scraped Data ==={n}\n")
		_render_dataset_summary()

		console.print(f"{w}   \\[1] Remove Unwanted Users{n}")
		console.print(f"{w}   \\[2] Exclude the Users Already in the Target Group{n}")
		console.print(f"{w}   \\[3] Filter Members by Activity{n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			_remove_unwanted_users()
		elif user_choice == 2:
			_exclude_users_in_target_group()
		elif user_choice == 3:
			_filter_members_by_activity()
