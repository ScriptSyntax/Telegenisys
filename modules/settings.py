import re
from rich.markup import escape
from rich.table import Table

from modules.core import (
	SESSIONS_DIR,
	UNAVAILABLE_SESSIONS_DIR,
	n,
	lg,
	r,
	w,
	cy,
	ye,
	info,
	error,
	success,
	INPUT,
	console,
	render_screen_header,
	load_api_credentials,
	save_api_credentials,
	load_config,
	save_config,
	list_accounts,
	get_members_summary,
	reset_member_statuses,
	clear_members_db,
	normalize_phone,
	log_event,
	prompt_text,
	prompt_int,
	prompt_choice,
	prompt_confirm,
	pause_menu,
)


def _mask_secret(value):
	text = str(value or "").strip()
	if not text:
		return "Not Set"
	if len(text) <= 4:
		return "*" * len(text)
	return ("*" * (len(text) - 4)) + text[-4:]


def _configure_api_credentials():
	render_screen_header(show_dashboard=False)
	api_id, api_hash = load_api_credentials()
	console.print(f"{info} {cy}Telegram API Credentials (.env){n}")
	console.print(f"      {w}Current API_ID  :{n} {lg}{api_id if api_id else 'Not Set'}{n}")
	console.print(f"      {w}Current API_HASH:{n} {lg}{_mask_secret(api_hash)}{n}\n")
	console.print(f"  {ye}Obtain your personal API ID and API Hash at https://my.telegram.org{n}\n")

	if not prompt_confirm(f"{INPUT} {ye}Do you want to update API_ID and API_HASH? \\[y/n]: {n}", default=False):
		return

	while True:
		raw_id = prompt_text(f"{INPUT} {cy}Enter new API_ID: {n}")
		if raw_id is None:
			return
		if raw_id.isdigit() and 1 <= int(raw_id) <= 2_147_483_647:
			new_api_id = int(raw_id)
			break
		console.print(f"{error} {r}API_ID must be a positive 32-bit integer (1-2147483647).{n}")

	while True:
		raw_hash = prompt_text(f"{INPUT} {cy}Enter new API_HASH: {n}")
		if raw_hash is None:
			return
		if re.fullmatch(r"[0-9a-fA-F]{16,64}", raw_hash):
			new_api_hash = raw_hash
			break
		console.print(f"{error} {r}API_HASH format looks invalid (expected 16-64 hex characters).{n}")

	save_api_credentials(new_api_id, new_api_hash)
	log_event("INFO", "Updated Telegram API credentials in .env.")
	console.print(f"\n{success} {lg}API credentials saved to .env successfully.{n}")
	pause_menu()


def _configure_delays_and_limits():
	render_screen_header(show_dashboard=False)
	config = load_config()
	console.print(f"{info} {cy}Default Job Settings (data/config.json){n}\n")
	console.print(f"      {w}Min Delay (sec)              :{n} {lg}{config['min_delay']}{n}")
	console.print(f"      {w}Max Delay (sec)              :{n} {lg}{config['max_delay']}{n}")
	console.print(f"      {w}Per-Account Action Limit     :{n} {lg}{config['per_account_limit']}{n}")
	console.print(f"      {w}Batch Size (per rotation)    :{n} {lg}{config['batch_size']}{n}")
	console.print(f"      {w}Cooldown Between Accounts (s):{n} {lg}{config['cooldown_between_accounts']}{n}\n")
	console.print(f"  {ye}Press Enter to keep the current value for any setting.{n}\n")

	min_delay = prompt_int(
		f"{INPUT} {cy}Minimum delay in seconds \\[{config['min_delay']}]: {n}",
		min_val=1,
		max_val=3600,
		default=min(3600, config["min_delay"]),
	)
	if min_delay is None:
		return

	max_delay = prompt_int(
		f"{INPUT} {cy}Maximum delay in seconds \\[{max(min_delay, min(7200, config['max_delay']))}]: {n}",
		min_val=min_delay,
		max_val=7200,
		default=max(min_delay, min(7200, config["max_delay"])),
	)
	if max_delay is None:
		return

	per_account_limit = prompt_int(
		f"{INPUT} {cy}Max actions per account \\[{min(500, config['per_account_limit'])}]: {n}",
		min_val=1,
		max_val=500,
		default=min(500, config["per_account_limit"]),
	)
	if per_account_limit is None:
		return

	batch_size = prompt_int(
		f"{INPUT} {cy}Sequential batch size per account \\[{min(per_account_limit, config['batch_size'])}]: {n}",
		min_val=1,
		max_val=per_account_limit,
		default=min(per_account_limit, config["batch_size"]),
	)
	if batch_size is None:
		return

	cooldown_between = prompt_int(
		f"{INPUT} {cy}Cooldown between accounts in seconds \\[{min(3600, max(0, config['cooldown_between_accounts']))}]: {n}",
		min_val=0,
		max_val=3600,
		default=min(3600, max(0, config["cooldown_between_accounts"])),
	)
	if cooldown_between is None:
		return

	updated = save_config(
		{
			"min_delay": min_delay,
			"max_delay": max_delay,
			"per_account_limit": per_account_limit,
			"batch_size": batch_size,
			"cooldown_between_accounts": cooldown_between,
		}
	)
	log_event("INFO", f"Updated job settings in config.json: {updated}")
	console.print(f"\n{success} {lg}Job settings saved successfully.{n}")
	pause_menu()


def _inspect_accounts_overview():
	render_screen_header(show_dashboard=False)
	accounts = list_accounts()
	active_files = {p.stem: p for p in SESSIONS_DIR.glob("*.session")} if SESSIONS_DIR.exists() else {}
	quarantined_files = (
		{p.stem: p for p in UNAVAILABLE_SESSIONS_DIR.glob("*.session")}
		if UNAVAILABLE_SESSIONS_DIR.exists()
		else {}
	)

	console.print(f"{info} {cy}Accounts & Sessions Overview{n}\n")

	if not accounts:
		console.print(f"{info} {ye}No accounts registered in data/accounts.db yet.{n}")
	else:
		table = Table(show_header=True, header_style="bold cyan")
		table.add_column("Phone", style="white")
		table.add_column("Username", style="cyan")
		table.add_column("Name", style="bright_white")
		table.add_column("Status", style="bright_green")
		table.add_column("Spam", style="yellow")
		table.add_column("Session File", style="white")

		tracked_stems = set()
		for acct in accounts:
			sess_stem = acct.get("session_name") or normalize_phone(acct.get("phone"))
			tracked_stems.add(sess_stem)
			full_name = " ".join(
				part for part in (acct.get("first_name") or "", acct.get("last_name") or "") if part
			).strip() or "-"
			uname = f"@{acct['username']}" if acct.get("username") else "-"

			if sess_stem in active_files:
				sess_state = "Active (sessions/)"
			elif sess_stem in quarantined_files or any(k.startswith(f"{sess_stem}_") for k in quarantined_files):
				sess_state = "Quarantined"
			else:
				sess_state = "Missing"

			table.add_row(
				escape(str(acct.get("phone") or "")),
				escape(uname),
				escape(full_name),
				escape(str(acct.get("status") or "pending")),
				escape(str(acct.get("spam_status") or "unchecked")),
				sess_state,
			)
		console.print(table)
		console.print()

	untracked_active = [name for name in sorted(active_files) if name not in tracked_stems] if accounts else sorted(active_files)
	if untracked_active:
		console.print(
			f"{info} {ye}Unsynced .session file(s) in sessions/: {escape(', '.join(untracked_active))}{n}"
		)
	if quarantined_files:
		console.print(
			f"{info} {r}Quarantined .session file(s) in unavailable accounts/: {len(quarantined_files)}{n}"
		)
	pause_menu()


def _reset_or_clear_members_db():
	while True:
		render_screen_header(show_dashboard=False)
		stats = get_members_summary()
		console.print(f"{info} {cy}Members Database Maintenance (data/members.db){n}\n")
		console.print(
			f"      {w}Group:{n} {escape(str(stats['group_title']))} | "
			f"{w}Total:{n} {stats['total']} | "
			f"{w}Pending Add:{n} {stats['pending_add']} | "
			f"{w}Pending DM:{n} {stats['pending_dm']}\n"
		)
		console.print(f"{w}   \\[1] Reset Pending Add Status (add_status -> pending){n}")
		console.print(f"{w}   \\[2] Reset Pending DM Status (dm_status -> pending){n}")
		console.print(f"{w}   \\[3] Reset Both Add & DM Statuses{n}")
		console.print(f"{r}   \\[4] Clear All Scraped Members & Admins{n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		sub_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3, 4])
		if sub_choice is None or sub_choice == 0:
			return

		if sub_choice == 1:
			if prompt_confirm(f"{INPUT} {ye}Reset add_status to 'pending' for all members? \\[y/n]: {n}"):
				reset_member_statuses("add")
				log_event("INFO", "Reset add_status to pending for all members.")
				console.print(f"{success} {lg}Add statuses reset to pending.{n}")
				pause_menu()
		elif sub_choice == 2:
			if prompt_confirm(f"{INPUT} {ye}Reset dm_status to 'pending' for all members? \\[y/n]: {n}"):
				reset_member_statuses("dm")
				log_event("INFO", "Reset dm_status to pending for all members.")
				console.print(f"{success} {lg}DM statuses reset to pending.{n}")
				pause_menu()
		elif sub_choice == 3:
			if prompt_confirm(f"{INPUT} {ye}Reset BOTH add_status and dm_status to 'pending'? \\[y/n]: {n}"):
				reset_member_statuses("both")
				log_event("INFO", "Reset add_status and dm_status to pending for all members.")
				console.print(f"{success} {lg}All member campaign statuses reset to pending.{n}")
				pause_menu()
		elif sub_choice == 4:
			if prompt_confirm(f"{INPUT} {r}Delete ALL scraped members and admins from data/members.db? \\[y/n]: {n}"):
				clear_members_db(clear_admins=True)
				log_event("INFO", "Cleared all rows from members and admins tables.")
				console.print(f"{success} {lg}Scraped database cleared successfully.{n}")
				pause_menu()


def settings_menu():
	while True:
		render_screen_header(show_dashboard=True)
		console.print(f"{lg}  === Settings & Configuration ==={n}\n")
		console.print(f"{w}   \\[1] Set Telegram API ID & API Hash{n}")
		console.print(f"{w}   \\[2] Configure Delays & Limits{n}")
		console.print(f"{w}   \\[3] Inspect Accounts & Sessions Overview{n}")
		console.print(f"{w}   \\[4] Reset Pending Add/DM Statuses or Clear Scraped Database{n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3, 4])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			_configure_api_credentials()
		elif user_choice == 2:
			_configure_delays_and_limits()
		elif user_choice == 3:
			_inspect_accounts_overview()
		elif user_choice == 4:
			_reset_or_clear_members_db()
