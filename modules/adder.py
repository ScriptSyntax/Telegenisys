import math
import random
import time
from collections import deque

from rich.markup import escape
from rich.table import Table
from telethon import errors
from telethon.tl.functions.channels import InviteToChannelRequest, JoinChannelRequest
from telethon.tl.functions.messages import AddChatUserRequest, CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import Channel, Chat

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
	load_api_credentials,
	load_config,
	get_eligible_active_accounts,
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
	prompt_int,
	prompt_confirm,
	pause_menu,
)


MAX_PEER_FLOOD_ERRORS = 3


def select_campaign_accounts(title="Select Account(s) for Member Adding"):
	api_id, api_hash = load_api_credentials()
	if not api_id or not api_hash:
		console.print(
			f"{error} {r}Telegram API_ID / API_HASH are not configured. "
			f"Open \\[10] Settings & Configuration first.{n}"
		)
		pause_menu()
		return []

	accounts = get_eligible_active_accounts()
	if not accounts:
		console.print(
			f"{error} {r}No eligible active accounts available! "
			f"Login via \\[1] or check cooldown/SpamBot status via \\[2]/\\[3].{n}"
		)
		pause_menu()
		return []

	console.print(f"\n{info} {cy}{escape(title)} (Available: {len(accounts)}){n}\n")
	for idx, acct in enumerate(accounts, start=1):
		uname = f"@{acct['username']}" if acct.get("username") else "-"
		console.print(f"  {w}\\[{idx}]{n} {cy}{escape(acct['phone'])}{n} ({escape(uname)})")
	console.print(f"  {cy}\\[0]{n} {w}Go Back{n}\n")

	if len(accounts) == 1:
		pick = prompt_int(f"{INPUT} {cy}Enter 1 to use this account or 0 to go back: {n}", min_val=0, max_val=1, default=1)
		if not pick:
			return []
		return [accounts[0]]

	while True:
		raw = prompt_text(
			f"{INPUT} {cy}Enter account numbers (e.g. 1 or 1,2,3 or 1-4 or 'all', 0 to cancel): {n}"
		)
		if raw is None or raw.strip() == "0":
			return []

		if raw.strip().lower() == "all":
			return list(accounts)

		selected_indices = []
		seen_idx = set()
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
						if num not in seen_idx:
							seen_idx.add(num)
							selected_indices.append(num)
			elif token.isdigit():
				num = int(token)
				if 1 <= num <= len(accounts) and num not in seen_idx:
					seen_idx.add(num)
					selected_indices.append(num)

		if not selected_indices:
			console.print(f"{error} {r}Please select at least 1 valid account number.{n}")
			continue

		return [accounts[i - 1] for i in selected_indices]


def prompt_campaign_settings(num_accounts, action_label="invites"):
	cfg = load_config()
	console.print(f"\n{info} {cy}Campaign Settings (press Enter to keep defaults from data/config.json):{n}\n")

	min_delay = prompt_int(
		f"{INPUT} {cy}Minimum delay between {action_label} (sec) \\[{cfg['min_delay']}]: {n}",
		min_val=1,
		max_val=3600,
		default=cfg["min_delay"],
	)
	if min_delay is None:
		return None

	default_max = max(min_delay, cfg["max_delay"])
	max_delay = prompt_int(
		f"{INPUT} {cy}Maximum delay between {action_label} (sec) \\[{default_max}]: {n}",
		min_val=min_delay,
		max_val=7200,
		default=default_max,
	)
	if max_delay is None:
		return None

	per_account_limit = prompt_int(
		f"{INPUT} {cy}Max targets attempted per account \\[{cfg['per_account_limit']}]: {n}",
		min_val=1,
		max_val=500,
		default=cfg["per_account_limit"],
	)
	if per_account_limit is None:
		return None

	if num_accounts > 1:
		default_batch = min(cfg["batch_size"], per_account_limit)
		batch_size = prompt_int(
			f"{INPUT} {cy}Batch size per account turn \\[{default_batch}]: {n}",
			min_val=1,
			max_val=per_account_limit,
			default=default_batch,
		)
		if batch_size is None:
			return None

		cooldown_between = prompt_int(
			f"{INPUT} {cy}Cooldown between account switches (sec) \\[{cfg['cooldown_between_accounts']}]: {n}",
			min_val=0,
			max_val=3600,
			default=cfg["cooldown_between_accounts"],
		)
		if cooldown_between is None:
			return None
	else:
		batch_size = per_account_limit
		cooldown_between = 0

	return {
		"min_delay": min_delay,
		"max_delay": max_delay,
		"per_account_limit": per_account_limit,
		"batch_size": batch_size,
		"cooldown_between_accounts": cooldown_between,
	}


def _join_and_resolve_target(client, group_input):
	target = group_input.strip()
	if "/+" in target or "joinchat/" in target:
		invite_hash = target.split("/+")[-1] if "/+" in target else target.split("joinchat/")[-1]
		invite_hash = invite_hash.split("?", 1)[0].split("#", 1)[0].strip().strip("/")
		try:
			updates = client(ImportChatInviteRequest(invite_hash))
			chats = getattr(updates, "chats", None) or []
			if chats:
				return chats[0]
		except errors.UserAlreadyParticipantError:
			invite_info = client(CheckChatInviteRequest(invite_hash))
			chat_obj = getattr(invite_info, "chat", None)
			if chat_obj is not None:
				return chat_obj
		return client.get_entity(target)

	entity = client.get_entity(target)
	if isinstance(entity, Channel):
		try:
			client(JoinChannelRequest(entity))
		except errors.UserAlreadyParticipantError:
			pass
	return entity


def _invite_user_by_username(client, target_entity, username):
	user_entity = client.get_input_entity(username)
	if isinstance(target_entity, Channel):
		client(InviteToChannelRequest(target_entity, [user_entity]))
	elif isinstance(target_entity, Chat):
		client(AddChatUserRequest(target_entity.id, user_entity, fwd_limit=50))
	else:
		raise ValueError("Target entity is not a Channel or Chat group.")


def safe_sleep(seconds, label="Sleeping"):
	if seconds <= 0:
		return
	remaining = float(seconds)
	while remaining > 0:
		console.print(
			f"{info} {cy}{escape(str(label))}: {w}{math.ceil(remaining)}s{cy} remaining...{n}   ",
			end="\r",
		)
		step = min(1.0, remaining)
		time.sleep(step)
		remaining -= step
	console.print()


def adder_menu():
	render_screen_header(show_dashboard=True)
	console.print(f"{lg}  === Member Adder (Single / Multi-Account Rotation) ==={n}\n")

	summary = get_members_summary()
	if summary["total"] == 0:
		console.print(f"{error} {r}data/members.db is empty! Please scrape members via \\[6] first.{n}")
		pause_menu()
		return

	pending_members = get_pending_members(mode="add", require_username=True)
	if not pending_members:
		console.print(
			f"{error} {ye}No pending members with a valid username found in data/members.db "
			f"(Total rows: {summary['total']}, With username: {summary['with_username']}).{n}"
		)
		console.print(f"{info} {cy}Tip: You can reset add_status to pending in \\[10] Settings -> \\[4].{n}")
		pause_menu()
		return

	skipped_no_uname = max(0, summary["total"] - summary["with_username"])
	console.print(
		f"{info} {lg}Pending targets with valid username: {w}{len(pending_members)}{lg} "
		f"{cy}(No-username rows automatically excluded: {skipped_no_uname}){n}"
	)

	selected_accounts = select_campaign_accounts("Select Account(s) for Member Adding")
	if not selected_accounts:
		return

	target_group = prompt_text(
		f"\n{INPUT} {cy}Enter target group (@username, t.me/..., or invite link): {n}"
	)
	if not target_group:
		return

	settings = prompt_campaign_settings(len(selected_accounts), action_label="invites")
	if settings is None:
		return

	max_capacity = len(selected_accounts) * settings["per_account_limit"]
	console.print(f"\n{info} {cy}Campaign Plan Summary:{n}")
	console.print(f"      {w}Target Group     :{n} {cy}{escape(target_group)}{n}")
	console.print(f"      {w}Accounts Selected:{n} {lg}{len(selected_accounts)}{n}")
	console.print(f"      {w}Pending Queue    :{n} {lg}{len(pending_members)}{n} (Max run capacity: {max_capacity})")
	console.print(f"      {w}Delay Range      :{n} {lg}{settings['min_delay']}s - {settings['max_delay']}s{n}")
	console.print(
		f"      {w}Limits           :{n} {lg}{settings['per_account_limit']}{n}/account, "
		f"batch {lg}{settings['batch_size']}{n}, switch cooldown {lg}{settings['cooldown_between_accounts']}s{n}\n"
	)

	if not prompt_confirm(f"{INPUT} {cy}Start Member Adder campaign now? \\[y/n]: {n}", default=True):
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
		"added": 0,
		"privacy_restricted": 0,
		"already_member": 0,
		"invite_requested": 0,
		"failed_target": 0,
	}

	console.print(f"\n{success} {lg}Starting sequential Member Adder with {w}{len(account_states)}{lg} account(s)...{n}\n")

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
				stop_campaign = False

				try:
					with managed_client(sess_name) as client:
						if not client.is_user_authorized():
							quarantine_reason = "Session unauthorized during Member Adder"
							quarantine_status = "invalid"
							state["active"] = False
							state["stop_reason"] = "Unauthorized"
							console.print(f"{error} {r}User: {cy}{escape(phone)}{r} -- Session unauthorized; moving to quarantine.{n}")
						else:
							me = client.get_me()
							acct_name = (me.first_name or phone) if me else phone

							try:
								target_entity = _join_and_resolve_target(client, target_group)
								if not isinstance(target_entity, (Channel, Chat)):
									state["active"] = False
									state["stop_reason"] = "Target is not a group/channel"
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
										f"Target '{escape(target_group)}' is not a group or channel! Aborting account.{n}"
									)
									continue
								target_title = getattr(target_entity, "title", None) or target_group
								if isinstance(target_entity, Channel) and not getattr(target_entity, "megagroup", False):
									log_event("WARNING", f"Target '{target_title}' is a broadcast channel (megagroup=False), not a supergroup.")
									console.print(
										f"{info} {ye}Warning: '{escape(str(target_title))}' is a broadcast channel (megagroup=False), not a supergroup.{n}"
									)
								console.print(
									f"{plus} {grey}User: {cy}{escape(acct_name)}{lg} -- "
									f"Connected to {cy}{escape(str(target_title))}{n}"
								)
							except (errors.UserBannedInChannelError, errors.ChannelPrivateError) as exc:
								state["active"] = False
								state["stop_reason"] = type(exc).__name__
								console.print(
									f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
									f"Cannot access/join group: {escape(str(exc))}{n}"
								)
								continue
							except errors.InviteRequestSentError:
								state["active"] = False
								state["stop_reason"] = "InviteRequestSentError"
								log_event("INFO", f"Join request pending admin approval on {phone} for '{target_group}'.")
								console.print(
									f"{info} {grey}User: {cy}{escape(acct_name)}{ye} -- "
									f"Join request pending approval; rotating to next account.{n}"
								)
								continue
							except errors.ChannelsTooMuchError:
								state["active"] = False
								state["stop_reason"] = "ChannelsTooMuchError"
								log_event("WARNING", f"Account {phone} joined too many channels (ChannelsTooMuchError).")
								console.print(
									f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
									f"Account joined too many channels (ChannelsTooMuchError); rotating.{n}"
								)
								continue
							except FROZEN_ACCOUNT_ERRORS as exc:
								quarantine_reason = f"Account frozen: {type(exc).__name__}"
								quarantine_status = "frozen"
								state["active"] = False
								state["stop_reason"] = "FrozenMethodInvalidError"
								console.print(
									f"{error} {r}User: {cy}{escape(acct_name)}{r} -- "
									f"Account frozen (FrozenMethodInvalidError); moving session to quarantine.{n}"
								)
								continue
							except TIMED_FLOOD_ERRORS as exc:
								wait_s = get_flood_wait_seconds(exc)
								set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) joining target")
								state["active"] = False
								state["stop_reason"] = f"FloodWait ({wait_s}s)"
								console.print(
									f"{error} {grey}User: {cy}{escape(acct_name)}{ye} -- "
									f"{type(exc).__name__} ({wait_s}s) while joining group; rotating.{n}"
								)
								continue
							except ACCOUNT_BANNED_ERRORS + SESSION_FATAL_ERRORS:
								raise
							except Exception as exc:
								state["active"] = False
								state["stop_reason"] = f"Join failed: {exc}"
								console.print(
									f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
									f"Failed to resolve/join group: {escape(str(exc))}{n}"
								)
								continue

							while queue and turn_attempts < turn_budget and state["active"]:
								if state["peer_floods"] >= MAX_PEER_FLOOD_ERRORS:
									state["active"] = False
									state["stop_reason"] = "3x PeerFloodError"
									update_account_state(
										phone,
										spam_status="temp_limited",
										last_error="Reached 3 PeerFloodErrors in Member Adder",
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
								progressed_any = True
								turn_attempts += 1

								try:
									_invite_user_by_username(client, target_entity, raw_uname)
									state["succeeded"] += 1
									state["attempted"] += 1
									totals["added"] += 1
									update_member_status(user_id, "add", "added")
									log_campaign_action(phone, "add", user_id, "added", f"@{raw_uname} -> {target_title}")
									console.print(
										f"{plus} {grey}User: {cy}{escape(acct_name)}{lg} -- "
										f"Added {cy}{escape(display_name)}{lg} (@{escape(raw_uname)}) --> {cy}{escape(str(target_title))}{n}"
									)

								except errors.UserPrivacyRestrictedError:
									state["attempted"] += 1
									totals["privacy_restricted"] += 1
									update_member_status(user_id, "add", "privacy_restricted")
									log_campaign_action(phone, "add", user_id, "privacy_restricted", f"@{raw_uname}")
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{ye} -- "
										f"Privacy restricted: @{escape(raw_uname)}{n}"
									)

								except errors.UserAlreadyParticipantError:
									state["attempted"] += 1
									totals["already_member"] += 1
									update_member_status(user_id, "add", "already_member")
									log_campaign_action(phone, "add", user_id, "already_member", f"@{raw_uname}")
									console.print(
										f"{info} {grey}User: {cy}{escape(acct_name)}{cy} -- "
										f"Already in group: @{escape(raw_uname)}{n}"
									)

								except errors.InviteRequestSentError:
									state["attempted"] += 1
									totals["invite_requested"] += 1
									update_member_status(user_id, "add", "invite_requested")
									log_campaign_action(phone, "add", user_id, "invite_requested", f"@{raw_uname}")
									console.print(
										f"{info} {grey}User: {cy}{escape(acct_name)}{ye} -- "
										f"Invite request sent (pending approval): @{escape(raw_uname)}{n}"
									)

								except errors.UsersTooMuchError:
									queue.appendleft(member)
									state["active"] = False
									state["stop_reason"] = "Target group is full (UsersTooMuchError)"
									stop_campaign = True
									console.print(
										f"{error} {r}Target group is full (UsersTooMuchError). Stopping campaign.{n}"
									)
									break

								except (
									ValueError,
									errors.UsernameNotOccupiedError,
									errors.UsernameInvalidError,
									errors.UserNotMutualContactError,
									errors.UserChannelsTooMuchError,
									errors.UserKickedError,
									errors.InputUserDeactivatedError,
									errors.PeerIdInvalidError,
									errors.UserBotInvalidError,
									errors.UserIsBotError,
									errors.PremiumAccountRequiredError,
								) as exc:
									state["attempted"] += 1
									totals["failed_target"] += 1
									update_member_status(user_id, "add", "failed")
									log_campaign_action(phone, "add", user_id, "failed", f"@{raw_uname}: {type(exc).__name__}")
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
										f"Skipped @{escape(raw_uname)} ({type(exc).__name__}){n}"
									)

								except errors.PeerFloodError:
									queue.append(member)
									state["peer_floods"] += 1
									log_campaign_action(phone, "add", user_id, "peer_flood", f"PeerFlood on @{raw_uname}")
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
											last_error="Reached 3 PeerFloodErrors in Member Adder",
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
									set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) in Member Adder")
									log_campaign_action(phone, "add", user_id, "flood_wait", f"FloodWait {wait_s}s")
									state["active"] = False
									state["stop_reason"] = f"FloodWait ({wait_s}s)"
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{ye} -- "
										f"{type(exc).__name__} ({wait_s}s); saved cooldown and rotating.{n}"
									)
									break

								except (
									errors.ChatWriteForbiddenError,
									errors.ChatAdminRequiredError,
									errors.ChannelsTooMuchError,
									errors.ChatSendPlainForbiddenError,
								) as exc:
									queue.appendleft(member)
									state["active"] = False
									state["stop_reason"] = type(exc).__name__
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
										f"Cannot continue with account ({type(exc).__name__}); rotating.{n}"
									)
									break

								except errors.UserBannedInChannelError:
									queue.appendleft(member)
									state["active"] = False
									state["stop_reason"] = "UserBannedInChannelError"
									console.print(
										f"{error} {grey}User: {cy}{escape(acct_name)}{r} -- "
										f"Account banned from writing in channel; rotating.{n}"
									)
									break

								except ACCOUNT_BANNED_ERRORS as exc:
									queue.appendleft(member)
									quarantine_reason = f"Session error in Member Adder: {type(exc).__name__}"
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
									quarantine_reason = f"Session error in Member Adder: {type(exc).__name__}"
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
									log_event("ERROR", f"Unexpected adder error on {phone} for @{raw_uname}: {exc}")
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
					set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) in Member Adder")
					state["active"] = False
					state["stop_reason"] = f"FloodWait ({wait_s}s)"
					console.print(
						f"{error} {r}User: {cy}{escape(phone)}{ye} -- "
						f"{type(exc).__name__} ({wait_s}s); saved cooldown and rotating.{n}"
					)

				except ACCOUNT_BANNED_ERRORS as exc:
					quarantine_reason = f"Session connect error in Member Adder: {type(exc).__name__}"
					quarantine_status = "banned"
					state["active"] = False
					state["stop_reason"] = type(exc).__name__
					console.print(
						f"{error} {r}User: {cy}{escape(phone)}{r} -- "
						f"{type(exc).__name__}; moving session to quarantine.{n}"
					)

				except SESSION_FATAL_ERRORS as exc:
					quarantine_reason = f"Session connect error in Member Adder: {type(exc).__name__}"
					quarantine_status = "invalid"
					state["active"] = False
					state["stop_reason"] = type(exc).__name__
					console.print(
						f"{error} {r}User: {cy}{escape(phone)}{r} -- "
						f"{type(exc).__name__}; moving session to quarantine.{n}"
					)

				except Exception as exc:
					log_event("ERROR", f"Adder session failure on {phone}: {exc}")
					state["active"] = False
					state["stop_reason"] = str(exc)
					console.print(f"{error} {r}User: {cy}{escape(phone)}{r} -- Session error: {escape(str(exc))}{n}")

				if quarantine_reason and quarantine_status:
					quarantine_session(sess_name, reason=quarantine_reason, status=quarantine_status)

				if not state["stop_reason"] and state["attempted"] >= settings["per_account_limit"]:
					state["stop_reason"] = "Limit Reached"

				if stop_campaign:
					break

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

			if stop_campaign or not progressed_any:
				break

	except KeyboardInterrupt:
		console.print(f"\n{error} {ye}Member Adder interrupted by user. All processed targets remain saved in data/members.db.{n}")

	summary_table = Table(title="Member Adder Campaign Report", border_style="cyan")
	summary_table.add_column("Metric", style="white")
	summary_table.add_column("Count", justify="right", style="bright_green")
	summary_table.add_row("Added Successfully", str(totals["added"]))
	summary_table.add_row("Privacy Restricted", str(totals["privacy_restricted"]))
	summary_table.add_row("Already in Target Group", str(totals["already_member"]))
	summary_table.add_row("Invite Requests Sent", str(totals["invite_requested"]))
	summary_table.add_row("Failed / Invalid Username", str(totals["failed_target"]))
	summary_table.add_row("Remaining Pending in Queue", str(len(queue)))
	console.print()
	console.print(summary_table)

	acct_table = Table(title="Account Rotation Summary", border_style="cyan")
	acct_table.add_column("Phone", style="cyan")
	acct_table.add_column("Succeeded", justify="right", style="bright_green")
	acct_table.add_column("Attempted", justify="right", style="white")
	acct_table.add_column("Status / Note", style="yellow")
	for st in account_states:
		note = st["stop_reason"] or ("Active / Queue Finished")
		acct_table.add_row(
			escape(st["account"]["phone"]),
			str(st["succeeded"]),
			str(st["attempted"]),
			escape(note),
		)
	console.print()
	console.print(acct_table)

	pause_menu()
