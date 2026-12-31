import sys
import importlib
from pathlib import Path

if sys.version_info < (3, 11):
	print(f"\n  [!] TeleGenisys requires Python 3.11 or newer! (Current: {sys.version.split()[0]})")
	sys.exit(1)

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
	sys.path.insert(0, str(BASE_DIR))

try:
	from rich.markup import escape
	from modules.core import (
		script_name,
		current_version,
		n,
		lg,
		r,
		w,
		cy,
		ye,
		info,
		error,
		success,
		bootstrap_workspace,
		load_api_credentials,
		log_event,
		render_screen_header,
		prompt_choice,
		pause_menu,
		console,
	)
except ImportError as exc:
	missing_name = getattr(exc, "name", None) or str(exc)
	print(f"\n  [!] Missing or broken dependency ({missing_name}).")
	print("  [i] Please run 'python setup.py' first to install dependencies and configure TeleGenisys.\n")
	sys.exit(1)


def _dispatch_module(module_name, func_name, *args, **kwargs):
	try:
		mod = importlib.import_module(module_name)
		target_fn = getattr(mod, func_name, None)
		if not callable(target_fn):
			console.print(f"{error} {ye}Module '{escape(module_name)}' is not implemented yet.{n}")
			pause_menu()
			return
		target_fn(*args, **kwargs)
	except KeyboardInterrupt:
		console.print(f"\n{error} {r}Action cancelled by user.{n}")
		pause_menu()
	except Exception as exc:
		log_event("ERROR", f"Unhandled error in {module_name}.{func_name}: {exc}")
		console.print(f"\n{error} {r}Unexpected error: {escape(str(exc))}{n}")
		pause_menu()


def display_premium_menu():
	render_screen_header(show_dashboard=True)

	api_id, api_hash = load_api_credentials()
	if not api_id or not api_hash:
		console.print(
			f"{info} {ye}Telegram API credentials are not set. Open \\[10] Settings & Configuration or run setup.py.{n}\n"
		)

	console.print(f"{lg}  === TeleGenisys Premium Menu ==={n}\n")
	console.print(f"{ye}  Account Management:{n}\n")
	console.print(f"{cy}                \\[1] Manage & Login Accounts{n}")
	console.print(f"{cy}                \\[2] Accounts Health Check{n}")
	console.print(f"{cy}                \\[3] Unhealthy Accounts & Recovery{n}")
	console.print(f"{cy}                \\[4] Profile Manager{n}")
	console.print(f"{cy}                \\[5] Logout / Remove Account{n}\n")

	console.print(f"{ye}  Group Scraping & Data:{n}\n")
	console.print(f"{cy}                \\[6] Scrape Group Member{n}")
	console.print(f"{cy}                \\[7] Filter & Inspect Scraped Data{n}\n")

	console.print(f"{ye}  Campaign Operations:{n}\n")
	console.print(f"{cy}                \\[8] Member Adder (Single / Multi-Account Rotation){n}")
	console.print(f"{cy}                \\[9] Bulk Message Sender (DM){n}\n")

	console.print(f"{ye}  Configuration & System:{n}\n")
	console.print(f"{cy}                \\[10] Settings & Configuration{n}")
	console.print()
	console.print(f"                {r}\\[0]{n} {w}Close & Exit{n}")


def main():
	try:
		bootstrap_workspace()
	except Exception as exc:
		log_event("ERROR", f"Workspace bootstrap failed: {exc}")
		console.print(f"\n{error} {r}Failed to initialize workspace: {escape(str(exc))}{n}")
		console.print(f"{info} {ye}Please check folder permissions or run 'python setup.py'.{n}\n")
		sys.exit(1)

	menu_actions = {
		1: ("modules.accounts", "manage_accounts_menu", ()),
		2: ("modules.accounts", "accounts_health_menu", ()),
		3: ("modules.accounts", "unhealthy_recovery_menu", ()),
		4: ("modules.accounts", "profile_manager_menu", ()),
		5: ("modules.accounts", "logout_remove_menu", ()),
		6: ("modules.scraper", "scraper_menu", ()),
		7: ("modules.filters", "filters_menu", ()),
		8: ("modules.adder", "adder_menu", ()),
		9: ("modules.messenger", "messenger_menu", ()),
		10: ("modules.settings", "settings_menu", ()),
	}

	while True:
		display_premium_menu()
		choice = prompt_choice(f"\n{lg}  Enter Your Choice >>>  {n}", list(range(0, 11)))

		if choice is None or choice == 0:
			console.print(f"\n{success} {cy}Thank you for using {script_name} v{current_version}. Goodbye!{n}\n")
			sys.exit(0)

		mod_name, func_name, args = menu_actions[choice]
		_dispatch_module(mod_name, func_name, *args)


if __name__ == "__main__":
	try:
		main()
	except KeyboardInterrupt:
		console.print(f"\n\n{error} {r}Interrupted by user. Exiting {script_name}.{n}\n")
		sys.exit(0)
