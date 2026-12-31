import math
import datetime
from rich.markup import escape
from telethon import errors
from telethon.tl.functions.channels import GetFullChannelRequest, JoinChannelRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, GetFullChatRequest, ImportChatInviteRequest
from telethon.tl.types import (
	Channel,
	ChannelParticipantsAdmins,
	Chat,
	ChatParticipantAdmin,
	ChatParticipantCreator,
	User,
	UserStatusLastMonth,
	UserStatusLastWeek,
	UserStatusOffline,
	UserStatusOnline,
	UserStatusRecently,
)

from modules.core import (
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
	clear_members_db,
	bulk_insert_members,
	bulk_insert_admins,
	get_members_summary,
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


BATCH_COMMIT_SIZE = 1000
SEARCH_PREFIXES = list("abcdefghijklmnopqrstuvwxyz0123456789")
MIN_ROTATION_ACCOUNTS = 3
MAX_ROTATION_ACCOUNTS = 7


def _pick_scraping_accounts(min_accounts=1, max_accounts=7, title="Select Account(s) for Scraping"):
	api_id, api_hash = load_api_credentials()
	if not api_id or not api_hash:
		console.print(
			f"{error} {r}Telegram API_ID / API_HASH are not configured. "
			f"Open \\[10] Settings & Configuration first.{n}"
		)
		pause_menu()
		return []

	accounts = get_eligible_active_accounts()
	if len(accounts) < min_accounts:
		console.print(
			f"{error} {r}At least {min_accounts} eligible active account(s) are required "
			f"(currently available: {len(accounts)}).{n}"
		)
		pause_menu()
		return []

	if min_accounts == 1 and max_accounts == 1 and len(accounts) == 1:
		return [accounts[0]]

	allowed_max = min(max_accounts, len(accounts))
	console.print(f"\n{info} {cy}{escape(title)} (Min: {min_accounts}, Max: {allowed_max}){n}\n")
	for idx, acct in enumerate(accounts, start=1):
		uname = f"@{acct['username']}" if acct.get("username") else "-"
		console.print(f"  {w}\\[{idx}]{n} {cy}{escape(acct['phone'])}{n} ({escape(uname)})")
	console.print(f"  {cy}\\[0]{n} {w}Go Back{n}\n")

	if min_accounts == 1 and max_accounts == 1:
		pick = prompt_int(f"{INPUT} {cy}Enter account number: {n}", min_val=0, max_val=len(accounts))
		if not pick:
			return []
		return [accounts[pick - 1]]

	while True:
		hint = " (or 'all')" if min_accounts <= len(accounts) <= allowed_max else ""
		raw = prompt_text(
			f"{INPUT} {cy}Enter {min_accounts}-{allowed_max} account numbers (e.g. 1,2,3 or 1-4{hint}, 0 to cancel): {n}"
		)
		if raw is None or raw.strip() == "0":
			return []

		if raw.strip().lower() == "all":
			if min_accounts <= len(accounts) <= allowed_max:
				return list(accounts)
			console.print(
				f"{error} {r}Cannot select all {len(accounts)} accounts; maximum allowed is {allowed_max}.{n}"
			)
			continue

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

		if len(selected_indices) < min_accounts:
			console.print(f"{error} {r}Please select at least {min_accounts} valid account(s).{n}")
			continue
		if len(selected_indices) > allowed_max:
			console.print(f"{error} {r}Please select at most {allowed_max} account(s).{n}")
			continue

		return [accounts[i - 1] for i in selected_indices]


def _resolve_target_group(client, group_input, join=True):
	target = group_input.strip()
	if "/+" in target or "joinchat/" in target:
		invite_hash = target.split("/+")[-1] if "/+" in target else target.split("joinchat/")[-1]
		invite_hash = invite_hash.split("?", 1)[0].split("#", 1)[0].strip().strip("/")
		if not join:
			invite_info = client(CheckChatInviteRequest(invite_hash))
			chat_obj = getattr(invite_info, "chat", None)
			if chat_obj is not None:
				return chat_obj
			raise ValueError("Account is not a member of this private invite link.")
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
	if join and isinstance(entity, Channel):
		try:
			client(JoinChannelRequest(entity))
		except errors.UserAlreadyParticipantError:
			pass
		except (
			FROZEN_ACCOUNT_ERRORS
			+ TIMED_FLOOD_ERRORS
			+ ACCOUNT_BANNED_ERRORS
			+ SESSION_FATAL_ERRORS
			+ (
				errors.ChannelPrivateError,
				errors.ChannelsTooMuchError,
				errors.InviteRequestSentError,
			)
		):
			raise
		except Exception:
			pass
	return entity


def _extract_online_status(user):
	status_obj = getattr(user, "status", None)
	if status_obj is None:
		return "Unknown", None
	if isinstance(status_obj, UserStatusOffline):
		was_online = getattr(status_obj, "was_online", None)
		if was_online is not None:
			local_dt = was_online.astimezone(get_device_timezone())
			return "Offline", local_dt.isoformat()
		return "Offline", None
	return type(status_obj).__name__, None


def _matches_activity_filter(user, activity_choice, now_local):
	if activity_choice == 0:
		return True

	status_obj = getattr(user, "status", None)
	yesterday = now_local - datetime.timedelta(days=1)

	if activity_choice == 1:
		if isinstance(status_obj, (UserStatusRecently, UserStatusOnline)):
			return True
		if isinstance(status_obj, UserStatusOffline) and status_obj.was_online:
			d = status_obj.was_online.astimezone(now_local.tzinfo)
			return d.date() in (now_local.date(), yesterday.date())
		return False

	if activity_choice == 2:
		if isinstance(status_obj, (UserStatusRecently, UserStatusOnline, UserStatusLastWeek)):
			return True
		if isinstance(status_obj, UserStatusOffline) and status_obj.was_online:
			d = status_obj.was_online.astimezone(now_local.tzinfo)
			return (now_local.date() - d.date()).days < 7
		return False

	if activity_choice == 3:
		if isinstance(status_obj, (UserStatusRecently, UserStatusOnline, UserStatusLastWeek, UserStatusLastMonth)):
			return True
		if isinstance(status_obj, UserStatusOffline) and status_obj.was_online:
			d = status_obj.was_online.astimezone(now_local.tzinfo)
			return (now_local.date() - d.date()).days < 30
		return False

	if activity_choice == 4:
		if isinstance(status_obj, (UserStatusRecently, UserStatusOnline, UserStatusLastWeek, UserStatusLastMonth)):
			return False
		if isinstance(status_obj, UserStatusOffline) and status_obj.was_online:
			d = status_obj.was_online.astimezone(now_local.tzinfo)
			return (now_local.date() - d.date()).days >= 30
		return True

	return True


def _user_to_member_dict(user, group):
	first_name = getattr(user, "first_name", None) or ""
	last_name = getattr(user, "last_name", None) or ""
	full_name = (first_name + " " + last_name).strip()
	photo = getattr(user, "photo", None)
	dc_id = getattr(photo, "dc_id", None) if photo else None
	online_status, was_online = _extract_online_status(user)

	return {
		"user_id": user.id,
		"access_hash": getattr(user, "access_hash", None),
		"username": getattr(user, "username", None) or "No Username",
		"full_name": full_name,
		"source_group_id": getattr(group, "id", None),
		"source_group_title": getattr(group, "title", None) or "",
		"is_bot": bool(getattr(user, "bot", False)),
		"dc_id": dc_id,
		"have_photo": bool(photo),
		"phone": getattr(user, "phone", None) or "",
		"online_status": online_status,
		"was_online": was_online,
	}


def _prompt_activity_filter():
	console.print(f"\n{INPUT} {lg}How would you like to filter scraped users by activity?{n}\n")
	console.print(f"   {r}\\[{cy}0{r}]{w} All Users{n}")
	console.print(f"   {r}\\[{cy}1{r}]{w} Active Users (Online Today & Yesterday){n}")
	console.print(f"   {r}\\[{cy}2{r}]{w} Users Active in the Last Week{n}")
	console.print(f"   {r}\\[{cy}3{r}]{w} Users Active in the Last Month{n}")
	console.print(f"   {r}\\[{cy}4{r}]{w} Non-Active Users (Not Active in Last 30 Days){n}")
	console.print()
	return prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2, 3, 4])


def _export_group_admins(client, group):
	admins_list = []
	if isinstance(group, Channel):
		admins_list = list(client.iter_participants(group, filter=ChannelParticipantsAdmins))
	elif isinstance(group, Chat):
		full_chat = client(GetFullChatRequest(group.id))
		participants = getattr(getattr(full_chat, "full_chat", None), "participants", None)
		admin_ids = {
			p.user_id
			for p in getattr(participants, "participants", []) or []
			if isinstance(p, (ChatParticipantCreator, ChatParticipantAdmin))
		}
		admins_list = [
			u for u in getattr(full_chat, "users", []) or []
			if isinstance(u, User) and u.id in admin_ids
		]
	else:
		return 0
	admin_rows = []
	for admin in admins_list:
		if not isinstance(admin, User) or getattr(admin, "bot", False):
			continue
		first_name = getattr(admin, "first_name", None) or ""
		last_name = getattr(admin, "last_name", None) or ""
		admin_rows.append(
			{
				"user_id": admin.id,
				"access_hash": getattr(admin, "access_hash", None),
				"username": getattr(admin, "username", None) or "No Username",
				"full_name": (first_name + " " + last_name).strip(),
				"group_id": getattr(group, "id", None),
				"group_title": getattr(group, "title", None) or "",
			}
		)
	if admin_rows:
		return bulk_insert_admins(admin_rows, batch_size=BATCH_COMMIT_SIZE)
	return 0


def _handle_zero_scrape_results():
	existing_total = get_members_summary()["total"]
	if existing_total > 0:
		if prompt_confirm(
			f"\n{INPUT} {ye}0 members scraped. Clear existing {existing_total} member(s) in data/members.db? \\[y/n]: {n}",
			default=False,
		):
			clear_members_db(clear_admins=True)
			return True
		console.print(f"{info} {cy}Preserved existing {existing_total} member(s) in data/members.db.{n}")
	return False


def _run_fast_public_scrape(acct, group_input, activity_choice, save_admins):
	phone = acct["phone"]
	sess_name = acct["session_name"]
	now_local = device_now()
	seen_ids = set()
	buffer = []
	total_scanned = 0
	total_saved = 0
	admins_saved = 0
	group_title = group_input
	unauth = False
	cleared_db = False

	def _flush_buffer():
		nonlocal cleared_db, total_saved
		if not buffer:
			return
		if not cleared_db:
			clear_members_db(clear_admins=True)
			cleared_db = True
		total_saved += bulk_insert_members(buffer, batch_size=BATCH_COMMIT_SIZE)
		buffer.clear()

	try:
		with managed_client(sess_name) as client:
			if not client.is_user_authorized():
				unauth = True
			else:
				group = _resolve_target_group(client, group_input)
				group_title = getattr(group, "title", None) or group_input

				total_est = 0
				if isinstance(group, Channel):
					try:
						full_info = client(GetFullChannelRequest(group))
						total_est = full_info.full_chat.participants_count or 0
					except Exception:
						total_est = 0

				if total_est > 10000:
					console.print(
						f"{info} {ye}Group has ~{total_est} members (>10k). Fast mode caps around 10,000; "
						f"use Deep Prefix mode with 3-7 accounts for full coverage.{n}"
					)

				console.print(
					f"\n{plus} {lg}Scraping '{cy}{escape(group_title)}{lg}' "
					f"(Estimated: {w}{total_est if total_est else 'Unknown'}{lg})...{n}\n"
				)

				try:
					for member in client.iter_participants(group):
						if not isinstance(member, User) or getattr(member, "deleted", False):
							continue
						total_scanned += 1
						if member.id in seen_ids:
							continue
						seen_ids.add(member.id)

						if _matches_activity_filter(member, activity_choice, now_local):
							buffer.append(_user_to_member_dict(member, group))
							if len(buffer) >= BATCH_COMMIT_SIZE:
								_flush_buffer()

						if total_scanned % 25 == 0:
							console.print(
								f"{info} {lg}Scanned: {w}{total_scanned}{lg} | Saved: {cy}{total_saved + len(buffer)}{n}   ",
								end="\r",
							)
				except FROZEN_ACCOUNT_ERRORS as stop_exc:
					_flush_buffer()
					console.print()
					quarantine_session(sess_name, reason=f"Account frozen: {type(stop_exc).__name__}", status="frozen")
					console.print(
						f"{error} {r}Account {escape(phone)} is frozen (moved to unavailable accounts/). Saved {total_saved} members before pause.{n}"
					)
					pause_menu()
					return
				except TIMED_FLOOD_ERRORS as stop_exc:
					_flush_buffer()
					console.print()
					wait_s = get_flood_wait_seconds(stop_exc)
					set_account_cooldown(phone, wait_s, f"{type(stop_exc).__name__} ({wait_s}s) while scraping")
					console.print(
						f"{error} {ye}{escape(type(stop_exc).__name__)} ({wait_s}s) hit. Saved {total_saved} members before pause.{n}"
					)
					pause_menu()
					return
				except KeyboardInterrupt:
					_flush_buffer()
					console.print()
					console.print(f"{error} {ye}Scrape interrupted. Saved {total_saved} members collected so far.{n}")
					pause_menu()
					return

				_flush_buffer()
				if total_saved == 0:
					cleared_db = _handle_zero_scrape_results()

				console.print()
				if save_admins and (total_saved > 0 or cleared_db):
					try:
						admins_saved = _export_group_admins(client, group)
					except FROZEN_ACCOUNT_ERRORS:
						raise
					except TIMED_FLOOD_ERRORS as exc:
						wait_s = get_flood_wait_seconds(exc)
						set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) exporting admins")
						console.print(f"{error} {ye}{escape(type(exc).__name__)} ({wait_s}s) while exporting admins.{n}")
					except ACCOUNT_BANNED_ERRORS + SESSION_FATAL_ERRORS:
						raise
					except Exception as exc:
						log_event("WARNING", f"Failed to export admins for {group_title}: {exc}")

		if unauth:
			quarantine_session(sess_name, reason="Session unauthorized during fast scrape", status="invalid")
			console.print(f"{error} {r}Account {escape(phone)} session revoked (moved to unavailable accounts/).{n}")
			pause_menu()
			return

		log_event("INFO", f"Fast-scraped {total_saved} members and {admins_saved} admins from '{group_title}'.")
		console.print(
			f"\n{success} {lg}Scrape complete! Saved {w}{total_saved}{lg} member(s) "
			f"and {w}{admins_saved}{lg} admin(s) to data/members.db.{n}"
		)

	except errors.ChatAdminRequiredError:
		console.print(
			f"\n{error} {r}Group member list is hidden. Use \\[2] Extract Members from the Hidden Groups instead.{n}"
		)
	except (
		errors.ChannelPrivateError,
		errors.UsernameNotOccupiedError,
		errors.ChannelsTooMuchError,
		errors.InviteRequestSentError,
		ValueError,
	) as exc:
		console.print(f"\n{error} {r}Could not access group: {escape(str(exc))}{n}")
	except FROZEN_ACCOUNT_ERRORS as exc:
		_flush_buffer()
		quarantine_session(sess_name, reason=f"Account frozen: {type(exc).__name__}", status="frozen")
		console.print(f"\n{error} {r}Account {escape(phone)} is frozen (moved to unavailable accounts/).{n}")
	except ACCOUNT_BANNED_ERRORS as exc:
		_flush_buffer()
		quarantine_session(sess_name, reason=str(exc), status="banned")
		console.print(f"\n{error} {r}Account {escape(phone)} banned/deactivated (moved to unavailable accounts/).{n}")
	except SESSION_FATAL_ERRORS as exc:
		_flush_buffer()
		quarantine_session(sess_name, reason=str(exc), status="invalid")
		console.print(f"\n{error} {r}Account {escape(phone)} session revoked (moved to unavailable accounts/).{n}")
	except TIMED_FLOOD_ERRORS as exc:
		_flush_buffer()
		wait_s = get_flood_wait_seconds(exc)
		set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s)")
		console.print(f"\n{error} {ye}{escape(type(exc).__name__)} ({wait_s}s) required for {escape(phone)}.{n}")
	except Exception as exc:
		log_event("ERROR", f"Fast scraper error: {exc}")
		console.print(f"\n{error} {r}Scraping failed: {escape(str(exc))}{n}")

	pause_menu()


def _run_deep_public_scrape(accounts, group_input, activity_choice, save_admins):
	now_local = device_now()
	seen_ids = set()
	buffer = []
	pending_prefixes = list(SEARCH_PREFIXES)
	total_prefixes = len(SEARCH_PREFIXES)
	completed_prefixes = 0
	total_saved = 0
	admins_saved = 0
	group_title = group_input
	cleared_db = False
	interrupted = False
	failed_phones = set()

	def _flush_buffer():
		nonlocal cleared_db, total_saved
		if not buffer:
			return
		if not cleared_db:
			clear_members_db(clear_admins=True)
			cleared_db = True
		total_saved += bulk_insert_members(buffer, batch_size=BATCH_COMMIT_SIZE)
		buffer.clear()

	console.print(
		f"\n{plus} {lg}Starting Deep Prefix Scrape across {w}{len(accounts)}{lg} account(s) "
		f"({total_prefixes} prefixes)...{n}\n"
	)

	for acct_idx, acct in enumerate(accounts):
		if not pending_prefixes or interrupted:
			break

		phone = acct["phone"]
		sess_name = acct["session_name"]
		remaining_accts = len(accounts) - acct_idx
		take_count = math.ceil(len(pending_prefixes) / remaining_accts)
		assigned = pending_prefixes[:take_count]
		pending_prefixes = pending_prefixes[take_count:]

		console.print(f"{plus} {cy}{escape(phone)}{lg} -- Processing {w}{len(assigned)}{lg} prefix(es)...{n}")
		unauth = False
		processed_in_acct = 0

		try:
			with managed_client(sess_name) as client:
				if not client.is_user_authorized():
					unauth = True
				else:
					group = _resolve_target_group(client, group_input)
					group_title = getattr(group, "title", None) or group_input

					for key in assigned:
						for member in client.iter_participants(group, search=key):
							if not isinstance(member, User) or getattr(member, "deleted", False):
								continue
							if member.id in seen_ids:
								continue
							seen_ids.add(member.id)

							if _matches_activity_filter(member, activity_choice, now_local):
								buffer.append(_user_to_member_dict(member, group))
								if len(buffer) >= BATCH_COMMIT_SIZE:
									_flush_buffer()

						processed_in_acct += 1
						completed_prefixes += 1
						pct = (completed_prefixes / total_prefixes) * 100.0
						console.print(
							f"{info} {lg}Account {cy}{escape(phone)}{lg} | Prefix '{w}{key}{lg}' ({w}{pct:.1f}%{lg}) | "
							f"Unique: {w}{len(seen_ids)}{lg} | Saved: {cy}{total_saved + len(buffer)}{n}   ",
							end="\r",
						)

			if unauth:
				failed_phones.add(phone)
				quarantine_session(sess_name, reason="Session unauthorized during deep scrape", status="invalid")
				console.print(f"\n{error} {r}{escape(phone)} session revoked (quarantined); reassigning prefixes...{n}")
				pending_prefixes = assigned[processed_in_acct:] + pending_prefixes

		except errors.ChatAdminRequiredError:
			console.print(
				f"\n{error} {r}Group member list is hidden. Use \\[2] Extract Members from the Hidden Groups instead.{n}"
			)
			pause_menu()
			return
		except (
			errors.ChannelPrivateError,
			errors.UsernameNotOccupiedError,
			errors.ChannelsTooMuchError,
			errors.InviteRequestSentError,
			ValueError,
		) as exc:
			failed_phones.add(phone)
			console.print(f"\n{error} {r}{escape(phone)} could not access group: {escape(str(exc))}{n}")
			pending_prefixes = assigned[processed_in_acct:] + pending_prefixes
		except FROZEN_ACCOUNT_ERRORS as exc:
			failed_phones.add(phone)
			_flush_buffer()
			quarantine_session(sess_name, reason=f"Account frozen: {type(exc).__name__}", status="frozen")
			console.print(f"\n{error} {r}{escape(phone)} is frozen (quarantined); reassigning prefixes...{n}")
			pending_prefixes = assigned[processed_in_acct:] + pending_prefixes
		except ACCOUNT_BANNED_ERRORS as exc:
			failed_phones.add(phone)
			_flush_buffer()
			quarantine_session(sess_name, reason=str(exc), status="banned")
			console.print(f"\n{error} {r}{escape(phone)} banned/deactivated (quarantined); reassigning prefixes...{n}")
			pending_prefixes = assigned[processed_in_acct:] + pending_prefixes
		except SESSION_FATAL_ERRORS as exc:
			failed_phones.add(phone)
			_flush_buffer()
			quarantine_session(sess_name, reason=str(exc), status="invalid")
			console.print(f"\n{error} {r}{escape(phone)} session revoked (quarantined); reassigning prefixes...{n}")
			pending_prefixes = assigned[processed_in_acct:] + pending_prefixes
		except TIMED_FLOOD_ERRORS as exc:
			failed_phones.add(phone)
			_flush_buffer()
			wait_s = get_flood_wait_seconds(exc)
			set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) in deep scrape")
			console.print(
				f"\n{error} {ye}{escape(phone)} hit {escape(type(exc).__name__)} ({wait_s}s); handing remaining prefixes to next account.{n}"
			)
			pending_prefixes = assigned[processed_in_acct:] + pending_prefixes
		except KeyboardInterrupt:
			_flush_buffer()
			console.print(f"\n{error} {ye}Deep scrape interrupted. Saved {total_saved} members collected so far.{n}")
			interrupted = True
			break
		except Exception as exc:
			failed_phones.add(phone)
			_flush_buffer()
			log_event("ERROR", f"Deep scraper error on {phone}: {exc}")
			console.print(f"\n{error} {r}{escape(phone)} error: {escape(str(exc))}; handing remaining prefixes to next account.{n}")
			pending_prefixes = assigned[processed_in_acct:] + pending_prefixes

	if not interrupted:
		_flush_buffer()
		if total_saved == 0:
			cleared_db = _handle_zero_scrape_results()
		console.print()
		if save_admins and (total_saved > 0 or cleared_db):
			for acct in accounts:
				adm_phone = acct["phone"]
				if adm_phone in failed_phones:
					continue
				adm_unauth = False
				try:
					with managed_client(acct["session_name"]) as admin_client:
						if not admin_client.is_user_authorized():
							adm_unauth = True
						else:
							adm_group = _resolve_target_group(admin_client, group_input)
							admins_saved = _export_group_admins(admin_client, adm_group)
							break
					if adm_unauth:
						quarantine_session(acct["session_name"], reason="Session unauthorized during admin export", status="invalid")
				except FROZEN_ACCOUNT_ERRORS as exc:
					quarantine_session(acct["session_name"], reason=f"Account frozen: {type(exc).__name__}", status="frozen")
				except TIMED_FLOOD_ERRORS as exc:
					wait_s = get_flood_wait_seconds(exc)
					set_account_cooldown(adm_phone, wait_s, f"{type(exc).__name__} ({wait_s}s) exporting admins")
				except ACCOUNT_BANNED_ERRORS as exc:
					quarantine_session(acct["session_name"], reason=str(exc), status="banned")
				except SESSION_FATAL_ERRORS as exc:
					quarantine_session(acct["session_name"], reason=str(exc), status="invalid")
				except Exception as exc:
					log_event("WARNING", f"Failed to export admins via {adm_phone}: {exc}")
		if pending_prefixes:
			console.print(
				f"{info} {ye}{len(pending_prefixes)} prefix(es) remained unfinished due to account limits.{n}"
			)
		log_event("INFO", f"Deep-scraped {total_saved} members and {admins_saved} admins from '{group_title}'.")
		console.print(
			f"\n{success} {lg}Deep scrape complete! Saved {w}{total_saved}{lg} member(s) "
			f"and {w}{admins_saved}{lg} admin(s) to data/members.db.{n}"
		)

	pause_menu()


def _export_public_group_members():
	render_screen_header(show_dashboard=False)
	console.print(f"{info} {cy}Export Public Group Members{n}\n")
	console.print(f"{w}   \\[1] Fast Scrape (1 Account, up to 10k members){n}")
	console.print(f"{w}   \\[2] Deep Prefix Scrape (3-7 Accounts, a-z / 0-9 search bypass){n}")
	console.print()
	console.print(f"{cy}   \\[0] Go Back{n}")

	mode_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2])
	if mode_choice is None or mode_choice == 0:
		return

	deep_mode = mode_choice == 2
	if deep_mode:
		accounts = _pick_scraping_accounts(
			min_accounts=MIN_ROTATION_ACCOUNTS,
			max_accounts=MAX_ROTATION_ACCOUNTS,
			title="Select Accounts for Deep Prefix Scrape",
		)
	else:
		accounts = _pick_scraping_accounts(
			min_accounts=1,
			max_accounts=1,
			title="Select Account for Fast Scrape",
		)
	if not accounts:
		return

	group_input = prompt_text(f"{INPUT} {cy}Enter Public Group username or link (e.g. @group or https://t.me/group): {n}")
	if group_input is None:
		return

	activity_choice = _prompt_activity_filter()
	if activity_choice is None:
		return

	save_admins = prompt_confirm(
		f"{INPUT} {cy}Also extract group admins into data/members.db? \\[y/n]: {n}",
		default=True,
	)

	if deep_mode:
		_run_deep_public_scrape(accounts, group_input, activity_choice, save_admins)
	else:
		_run_fast_public_scrape(accounts[0], group_input, activity_choice, save_admins)


def _extract_hidden_group_members():
	render_screen_header(show_dashboard=False)
	accounts = _pick_scraping_accounts(
		min_accounts=MIN_ROTATION_ACCOUNTS,
		max_accounts=MAX_ROTATION_ACCOUNTS,
		title="Select Accounts for Hidden Group Extraction",
	)
	if not accounts:
		return

	group_input = prompt_text(f"{INPUT} {cy}Enter Hidden Group username or invite link: {n}")
	if group_input is None:
		return

	message_limit = prompt_int(f"{INPUT} {cy}Enter total number of recent messages to scan \\[1000]: {n}", min_val=1, default=1000)
	if message_limit is None:
		return

	seen_ids = set()
	buffer = []
	remaining_msgs = message_limit
	scanned_total = 0
	total_saved = 0
	offset_id = 0
	group_title = group_input
	cleared_db = False
	interrupted = False
	history_exhausted = False

	def _flush_hidden_buffer():
		nonlocal cleared_db, total_saved
		if not buffer:
			return
		if not cleared_db:
			clear_members_db(clear_admins=True)
			cleared_db = True
		total_saved += bulk_insert_members(buffer, batch_size=BATCH_COMMIT_SIZE)
		buffer.clear()

	console.print(
		f"\n{plus} {lg}Scanning up to {w}{message_limit}{lg} messages across {w}{len(accounts)}{lg} account(s)...{n}\n"
	)

	for acct_idx, acct in enumerate(accounts):
		if remaining_msgs <= 0 or history_exhausted or interrupted:
			break

		phone = acct["phone"]
		sess_name = acct["session_name"]
		remaining_accts = len(accounts) - acct_idx
		acct_quota = math.ceil(remaining_msgs / remaining_accts)
		acct_scanned = 0
		unauth = False

		console.print(
			f"{plus} {cy}Account {escape(phone)}{lg} -- Scanning up to {w}{acct_quota}{lg} message(s) "
			f"(offset_id={offset_id})...{n}"
		)

		try:
			with managed_client(sess_name) as client:
				if not client.is_user_authorized():
					unauth = True
				else:
					group = _resolve_target_group(client, group_input)
					group_title = getattr(group, "title", None) or group_input

					iter_kwargs = {"limit": acct_quota}
					if isinstance(group, Channel) and offset_id > 0:
						iter_kwargs["offset_id"] = offset_id
					elif not isinstance(group, Channel) and scanned_total > 0:
						history_exhausted = True
						continue

					for message in client.iter_messages(group, **iter_kwargs):
						acct_scanned += 1
						scanned_total += 1
						remaining_msgs -= 1
						if isinstance(group, Channel):
							offset_id = message.id

						sender = getattr(message, "sender", None)
						if isinstance(sender, User) and not getattr(sender, "deleted", False):
							if sender.id not in seen_ids:
								seen_ids.add(sender.id)
								buffer.append(_user_to_member_dict(sender, group))
								if len(buffer) >= BATCH_COMMIT_SIZE:
									_flush_hidden_buffer()

						if scanned_total % 25 == 0 or remaining_msgs == 0:
							console.print(
								f"{info} {lg}Account {cy}{escape(phone)}{lg} | Messages: {w}{scanned_total}/{message_limit}{lg} | "
								f"Unique Users: {cy}{total_saved + len(buffer)}{n}   ",
								end="\r",
							)

					if acct_scanned < acct_quota:
						history_exhausted = True

			if unauth:
				quarantine_session(sess_name, reason="Session unauthorized during hidden scrape", status="invalid")
				console.print(f"\n{error} {r}{escape(phone)} session revoked (quarantined); handing off to next account...{n}")

		except (
			errors.ChannelPrivateError,
			errors.UsernameNotOccupiedError,
			errors.ChannelsTooMuchError,
			errors.InviteRequestSentError,
			ValueError,
		) as exc:
			console.print(f"\n{error} {r}{escape(phone)} could not access group: {escape(str(exc))}{n}")
		except FROZEN_ACCOUNT_ERRORS as exc:
			_flush_hidden_buffer()
			quarantine_session(sess_name, reason=f"Account frozen: {type(exc).__name__}", status="frozen")
			console.print(f"\n{error} {r}{escape(phone)} is frozen (quarantined); handing off to next account...{n}")
		except ACCOUNT_BANNED_ERRORS as exc:
			_flush_hidden_buffer()
			quarantine_session(sess_name, reason=str(exc), status="banned")
			console.print(f"\n{error} {r}{escape(phone)} banned/deactivated (quarantined); handing off to next account...{n}")
		except SESSION_FATAL_ERRORS as exc:
			_flush_hidden_buffer()
			quarantine_session(sess_name, reason=str(exc), status="invalid")
			console.print(f"\n{error} {r}{escape(phone)} session revoked (quarantined); handing off to next account...{n}")
		except TIMED_FLOOD_ERRORS as exc:
			_flush_hidden_buffer()
			wait_s = get_flood_wait_seconds(exc)
			set_account_cooldown(phone, wait_s, f"{type(exc).__name__} ({wait_s}s) in hidden scrape")
			console.print(
				f"\n{error} {ye}{escape(phone)} hit {escape(type(exc).__name__)} ({wait_s}s); handing off to next account...{n}"
			)
		except KeyboardInterrupt:
			_flush_hidden_buffer()
			console.print(f"\n{error} {ye}Interrupted. Saved {total_saved} users collected so far.{n}")
			interrupted = True
			break
		except Exception as exc:
			_flush_hidden_buffer()
			log_event("ERROR", f"Hidden scraper error on {phone}: {exc}")
			console.print(f"\n{error} {r}{escape(phone)} error: {escape(str(exc))}; handing off to next account...{n}")

	if not interrupted:
		_flush_hidden_buffer()
		if total_saved == 0:
			cleared_db = _handle_zero_scrape_results()
		console.print()
		log_event(
			"INFO",
			f"Hidden-group scrape scanned {scanned_total} messages across {len(accounts)} accounts, saved {total_saved} users from '{group_title}'.",
		)
		console.print(
			f"\n{success} {lg}Extracted {w}{total_saved}{lg} unique sender(s) from {w}{scanned_total}{lg} message(s) into data/members.db.{n}"
		)

	pause_menu()


def scraper_menu():
	while True:
		render_screen_header(show_dashboard=True)
		console.print(f"{lg}  Scrape Group Member ==={n}\n")
		console.print(f"{w}   \\[1] Export Public Group Members{n}")
		console.print(f"{w}   \\[2] Extract Members from the Hidden Groups{n}")
		console.print()
		console.print(f"{cy}   \\[0] Go Back{n}")

		user_choice = prompt_choice(f"\n{cy}  Enter Your Choice >>>  {n}", [0, 1, 2])
		if user_choice is None or user_choice == 0:
			return

		if user_choice == 1:
			_export_public_group_members()
		elif user_choice == 2:
			_extract_hidden_group_members()
