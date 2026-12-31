import random
import re
from collections import deque
from pathlib import Path

from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from telethon import errors

from modules.adder import (
	MAX_PEER_FLOOD_ERRORS,
	prompt_campaign_settings,
	safe_sleep,
	select_campaign_accounts,
)
from modules.core import (
	n,
	lg,
	r,
	w,
	cy,
	ye,
	grey,
	info,
	error,
	success,
	plus,
	INPUT,
	console,
	render_screen_header,
	get_pending_members,
	get_members_summary,
	update_member_status,
	update_account_state,
	set_account_cooldown,
	quarantine_session,
	log_campaign_action,
	managed_client,
	log_event,
	TIMED_FLOOD_ERRORS,
	FROZEN_ACCOUNT_ERRORS,
	ACCOUNT_BANNED_ERRORS,
	SESSION_FATAL_ERRORS,
	get_flood_wait_seconds,
	prompt_text,
	prompt_choice,
	prompt_confirm,
	pause_menu,
)


PLACEHOLDER_PATTERN = re.compile(r"\{(first_name|last_name|name|username)\}")


def render_dm_template(template, member):
	raw_uname = (member.get("username") or "").strip().lstrip("@")
	full_name = (member.get("full_name") or "").strip()
	parts = full_name.split(None, 1) if full_name else []

	values = {
		"first_name": parts[0] if parts else raw_uname,
		"last_name": parts[1] if len(parts) > 1 else "",
		"name": full_name or raw_uname,
		"username": f"@{raw_uname}" if raw_uname else "",
	}
	return PLACEHOLDER_PATTERN.sub(lambda match: values.get(match.group(1), match.group(0)), template)


def _prompt_message_template(sample_member):
	while True:
		console.print(f"{info} {cy}Supported placeholders: {w}{{first_name}}{cy}, {w}{{last_name}}{cy}, {w}{{name}}{cy}, {w}{{username}}{n}\n")
		console.print(f"{w}   \\[1] Enter / Paste Message in Terminal{n}")
		console.print(f"{w}   \\[2] Load Message from a .txt File Path{n}")
		console.print(f"{cy}   \\[0] Go Back{n}")

		mode = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2])
		if mode is None or mode == 0:
			return None

		template_text = ""
		if mode == 1:
			console.print(
				f"\n{info} {cy}Paste or type your DM message below. "
				f"Type {w}END{cy} on a new line when finished (or {w}CANCEL{cy} to abort):{n}"
			)
			lines = []
			while True:
				try:
					line = console.input(f"{grey}  > {n}")
				except (EOFError, KeyboardInterrupt):
					console.print()
					return None
				if line.strip() == "END":
					break
				if line.strip() == "CANCEL":
					return None
				lines.append(line)
			template_text = "\n".join(lines).strip()
		else:
			file_raw = prompt_text(f"\n{INPUT} {cy}Enter path to message .txt file: {n}")
			if not file_raw:
				continue
			file_path = Path(file_raw.strip().strip('"').strip("'")).expanduser()
			if not file_path.exists() or not file_path.is_file():
				console.print(f"{error} {r}File not found: {escape(str(file_path))}{n}\n")
				continue
			try:
				template_text = file_path.read_text(encoding="utf-8-sig").strip()
			except (OSError, UnicodeDecodeError) as exc:
				console.print(f"{error} {r}Failed to read file: {escape(str(exc))}{n}\n")
				continue

		if not template_text:
			console.print(f"{error} {ye}Message cannot be empty. Please try again.{n}\n")
			continue

		preview = render_dm_template(template_text, sample_member)
		sample_uname = (sample_member.get("username") or "").strip().lstrip("@")
		console.print()
		console.print(
			Panel(
				escape(preview),
				title=f"Preview for @{escape(sample_uname)}",
				border_style="cyan",
			)
		)
		if prompt_confirm(f"\n{INPUT} {cy}Use this message? \\[y/n]: {n}", default=True):
			return template_text


def messenger_menu():
	render_screen_header(show_dashboard=True)
	console.print(f"{lg}  === Bulk Message Sender (DM) ==={n}\n")

	summary = get_members_summary()
	if summary["total"] == 0:
		console.print(f"{error} {r}data/members.db is empty! Please scrape members via \\[6] first.{n}")
		pause_menu()
		return

	pending_members = get_pending_members(mode="dm", require_username=True)
	if not pending_members:
		console.print(
			f"{error} {ye}No pending DM targets with a valid username found in data/members.db "
			f"(Total rows: {summary['total']}, With username: {summary['with_username']}).{n}"
		)
		console.print(f"{info} {cy}Tip: You can reset dm_status to pending in \\[10] Settings -> \\[4].{n}")
		pause_menu()
		return

	skipped_no_uname = max(0, summary["total"] - summary["with_username"])
	console.print(
		f"{info} {lg}Pending DM targets with valid username: {w}{len(pending_members)}{lg} "
		f"{cy}(No-username rows automatically excluded: {skipped_no_uname}){n}\n"
	)

	message_template = _prompt_message_template(pending_members[0])
	if not message_template:
		return

	selected_accounts = select_campaign_accounts("Select Account(s) for Bulk DM")
	if not selected_accounts:
		return

	settings = prompt_campaign_settings(len(selected_accounts), action_label="messages")
	if settings is None:
		return

	max_capacity = len(selected_accounts) * settings["per_account_limit"]
	console.print(f"\n{info} {cy}Bulk DM Plan Summary:{n}")
	console.print(f"      {w}Accounts Selected:{n} {lg}{len(selected_accounts)}{n}")
	console.print(f"      {w}Pending DM Queue :{n} {lg}{len(pending_members)}{n} (Max run capacity: {max_capacity})")
	console.print(f"      {w}Delay Range      :{n} {lg}{settings['min_delay']}s - {settings['max_delay']}s{n}")
	console.print(
		f"      {w}Limits           :{n} {lg}{settings['per_account_limit']}{n}/account, "
		f"batch {lg}{settings['batch_size']}{n}, switch cooldown {lg}{settings['cooldown_between_accounts']}s{n}\n"
	)

	if not prompt_confirm(f"{INPUT} {cy}Start Bulk DM campaign now? \\[y/n]: {n}", default=True):
		return

	queue = deque(pending_members)
	account_states = [
		{
			"account": acct,
			"succeeded": 0,
			"attempted": 0,
			"peer_floods": 0,
			"active": True,
			"stop_reason": "",
		}
		for acct in selected_accounts
	]

	totals = {
		"sent": 0,
		"failed_target": 0,
	}

	console.print(f"\n{success} {lg}Starting sequential Bulk DM with {w}{len(account_states)}{lg} account(s)...{n}\n")

	try:
		while queue:
			eligible_in_round = [
				st for st in account_states
				if st["active"] and st["attempted"] < settings["per_account_limit"]
			]
			if not eligible_in_round:
				break

			progressed_any = False

			for state in eligible_in_round:
				if not queue:
					break

				acct = state["account"]
				phone = acct["phone"]
				sess_name = acct["session_name"]
				remaining_for_acct = settings["per_account_limit"] - state["attempted"]
				turn_budget = min(settings["batch_size"], remaining_for_acct)
				if turn_budget <= 0:
					continue

				console.print(f"{plus} {w}User: {cy}{escape(phone)}{lg} -- Starting session...{n}")

				quarantine_reason = None
				quarantine_status = None
				turn_attempts = 0

				try:
					with managed_client(sess_name) as client:
						if not client.is_user_authorized():
							quarantine_reason = "Session unauthorized during Bulk DM"
							quarantine_status = "invalid"
							state["active"] = False
							state["stop_reason"] = "Unauthorized"
							console.print(f"{error} {r}User: {cy}{escape(phone)}{r} -- Session unauthorized; moving to quarantine.{n}")
						else:
							me = client.get_me()
							acct_name = (me.first_name or phone) if me else phone
							console.print(f"{plus} {grey}User: {cy}{escape(acct_name)}{lg} -- Ready to send DMs{n}")

							while queue and turn_attempts < turn_budget and state["active"]:
								if state["peer_floods"] >= MAX_PEER_FLOOD_ERRORS:
									state["active"] = False
									state["stop_reason"] = "3x PeerFloodError"
									update_account_state(
										phone,
										spam_status="temp_limited",
										last_error="Reached 3 PeerFloodErrors in Bulk DM",
										checked=True,
									)
									console.print(
										f"{error} {r}User: {cy}{escape(acct_name)}{r} -- "
										f"Too many PeerFloodErrors ({MAX_PEER_FLOOD_ERRORS}); stopping account.{n}"
									)
									break

								member = queue.popleft()
								raw_uname = (member.get("username") or "").strip().lstrip("@")
								if not raw_uname or raw_uname.lower() == "no username":
									continue

								user_id = member["user_id"]
								display_name = (member.get("full_name") or "").strip() or f"@{raw_uname}"
								body = render_dm_template(message_template, member)
								progressed_any = True
								turn_attempts += 1

								try:
									target_peer = client.get_input_entity(raw_uname)
									client.send_message(target_peer, body)
									state["succeeded"] += 1
									state["attempted"] += 1
									totals["sent"] += 1
									update_member_status(user_id, "dm", "sent")
									log_campaign_action(phone, "dm", user_id, "sent", f"@{raw_uname}")
									console.print(
										f"{plus} {grey}User: {cy}{escape(acct_name)}{lg} -- "
										f"Sent DM to {cy}{escape(display_name)}{lg} (@{escape(raw_uname)}){n}"
									)

								except (
									ValueError,
									errors.UsernameNotOccupiedError,
									errors.UsernameInvalidError,
									errors.UserPrivacyRestrictedError,
									errors.InputUserDeactivatedError,
									errors.UserIsBlockedError,
									errors.YouBlockedUserError,
									errors.UserBotInvalidError,
									errors.UserIsBotError,
									errors.PremiumAccountRequiredError,
									errors.PeerIdInvalidError,
								) as exc:
									state["attempted"] += 1
									totals["failed_target"] += 1
									update_member_status(user_id, "dm", "failed")
									log_campaign_action(phone, "dm", user_id, "failed", f"@{raw_uname}: {type(exc).__name__}")
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{ye} -- "
										f"Skipped @{escape(raw_uname)} ({type(exc).__name__}){n}"
									)

								except errors.PeerFloodError:
									queue.append(member)
									state["peer_floods"] += 1
									log_campaign_action(phone, "dm", user_id, "peer_flood", f"PeerFlood on @{raw_uname}")
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
										f"PeerFloodError ({state['peer_floods']}/{MAX_PEER_FLOOD_ERRORS}){n}"
									)
									if state["peer_floods"] >= MAX_PEER_FLOOD_ERRORS:
										state["active"] = False
										state["stop_reason"] = "3x PeerFloodError"
										update_account_state(
											phone,
											spam_status="temp_limited",
											last_error="Reached 3 PeerFloodErrors in Bulk DM",
											checked=True,
										)
										console.print(
											f"{error} {r}User: {cy}{escape(acct_name)}{r} -- "
											f"Max PeerFloodErrors reached; rotating to next account.{n}"
										)
										break

								except FROZEN_ACCOUNT_ERRORS as exc:
									queue.appendleft(member)
									quarantine_reason = f"Account frozen: {type(exc).__name__}"
									quarantine_status = "frozen"
									state["active"] = False
									state["stop_reason"] = "FrozenMethodInvalidError"
									console.print(
										f"{error} {r}User: {cy}{escape(acct_name)}{r} -- "
										f"Account frozen (FrozenMethodInvalidError); moving session to quarantine.{n}"
									)
									break

								except TIMED_FLOOD_ERRORS as exc:
									queue.appendleft(member)
									wait_s = get_flood_wait_seconds(exc)
									set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) in Bulk DM")
									log_campaign_action(phone, "dm", user_id, "flood_wait", f"FloodWait {wait_s}s")
									state["active"] = False
									state["stop_reason"] = f"FloodWait ({wait_s}s)"
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{ye} -- "
										f"{type(exc).__name__} ({wait_s}s); saved cooldown and rotating.{n}"
									)
									break

								except ACCOUNT_BANNED_ERRORS as exc:
									queue.appendleft(member)
									quarantine_reason = f"Session error in Bulk DM: {type(exc).__name__}"
									quarantine_status = "banned"
									state["active"] = False
									state["stop_reason"] = type(exc).__name__
									console.print(
										f"{error} {r}User: {cy}{escape(acct_name)}{r} -- "
										f"{type(exc).__name__}; moving session to quarantine.{n}"
									)
									break

								except SESSION_FATAL_ERRORS as exc:
									queue.appendleft(member)
									quarantine_reason = f"Session error in Bulk DM: {type(exc).__name__}"
									quarantine_status = "invalid"
									state["active"] = False
									state["stop_reason"] = type(exc).__name__
									console.print(
										f"{error} {r}User: {cy}{escape(acct_name)}{r} -- "
										f"{type(exc).__name__}; moving session to quarantine.{n}"
									)
									break

								except Exception as exc:
									queue.appendleft(member)
									log_event("ERROR", f"Unexpected DM error on {phone} for @{raw_uname}: {exc}")
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
										f"Unexpected error: {escape(str(exc))}{n}"
									)
									state["active"] = False
									state["stop_reason"] = str(exc)
									break

								if queue and turn_attempts < turn_budget and state["active"]:
									delay = random.randint(settings["min_delay"], settings["max_delay"])
									console.print(
										f"{info} {grey}User: {cy}{escape(acct_name)}{lg} -- Sleeping {w}{delay}{lg}s...{n}"
									)
									safe_sleep(delay, label=f"Delay ({acct_name})")

				except FROZEN_ACCOUNT_ERRORS as exc:
					quarantine_reason = f"Account frozen: {type(exc).__name__}"
					quarantine_status = "frozen"
					state["active"] = False
					state["stop_reason"] = "FrozenMethodInvalidError"
					console.print(
						f"{error} {r}User: {cy}{escape(phone)}{r} -- "
						f"Account frozen (FrozenMethodInvalidError); moving session to quarantine.{n}"
					)

				except TIMED_FLOOD_ERRORS as exc:
					wait_s = get_flood_wait_seconds(exc)
					set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) in Bulk DM")
					state["active"] = False
					state["stop_reason"] = f"FloodWait ({wait_s}s)"
					console.print(
						f"{error} {r}User: {cy}{escape(phone)}{ye} -- "
						f"{type(exc).__name__} ({wait_s}s); saved cooldown and rotating.{n}"
					)

				except ACCOUNT_BANNED_ERRORS as exc:
					quarantine_reason = f"Session connect error in Bulk DM: {type(exc).__name__}"
					quarantine_status = "banned"
					state["active"] = False
					state["stop_reason"] = type(exc).__name__
					console.print(
						f"{error} {r}User: {cy}{escape(phone)}{r} -- "
						f"{type(exc).__name__}; moving session to quarantine.{n}"
					)

				except SESSION_FATAL_ERRORS as exc:
					quarantine_reason = f"Session connect error in Bulk DM: {type(exc).__name__}"
					quarantine_status = "invalid"
					state["active"] = False
					state["stop_reason"] = type(exc).__name__
					console.print(
						f"{error} {r}User: {cy}{escape(phone)}{r} -- "
						f"{type(exc).__name__}; moving session to quarantine.{n}"
					)

				except Exception as exc:
					log_event("ERROR", f"DM session failure on {phone}: {exc}")
					state["active"] = False
					state["stop_reason"] = str(exc)
					console.print(f"{error} {r}User: {cy}{escape(phone)}{r} -- Session error: {escape(str(exc))}{n}")

				if quarantine_reason and quarantine_status:
					quarantine_session(sess_name, reason=quarantine_reason, status=quarantine_status)

				if not state["stop_reason"] and state["attempted"] >= settings["per_account_limit"]:
					state["stop_reason"] = "Limit Reached"

				has_other_eligible = any(
					st is not state and st["active"] and st["attempted"] < settings["per_account_limit"]
					for st in account_states
				)
				if queue and has_other_eligible and turn_attempts > 0 and settings["cooldown_between_accounts"] > 0:
					switch_wait = settings["cooldown_between_accounts"]
					console.print(
						f"{info} {cy}Rotation switch cooldown: sleeping {w}{switch_wait}{cy}s before next account...{n}\n"
					)
					safe_sleep(switch_wait, label="Rotation switch cooldown")

			if not progressed_any:
				break

	except KeyboardInterrupt:
		console.print(f"\n{error} {ye}Bulk DM interrupted by user. All sent statuses remain saved in data/members.db.{n}")

	summary_table = Table(title="Bulk DM Campaign Report", border_style="cyan")
	summary_table.add_column("Metric", style="white")
	summary_table.add_column("Count", justify="right", style="bright_green")
	summary_table.add_row("Messages Sent", str(totals["sent"]))
	summary_table.add_row("Failed / Blocked / Privacy", str(totals["failed_target"]))
	summary_table.add_row("Remaining Pending in Queue", str(len(queue)))
	console.print()
	console.print(summary_table)

	acct_table = Table(title="Account Rotation Summary", border_style="cyan")
	acct_table.add_column("Phone", style="cyan")
	acct_table.add_column("Succeeded", justify="right", style="bright_green")
	acct_table.add_column("Attempted", justify="right", style="white")
	acct_table.add_column("Status / Note", style="yellow")
	for st in account_states:
		note = st["stop_reason"] or "Active / Queue Finished"
		acct_table.add_row(
			escape(st["account"]["phone"]),
			str(st["succeeded"]),
			str(st["attempted"]),
			escape(note),
		)
	console.print()
	console.print(acct_table)

	pause_menu()
