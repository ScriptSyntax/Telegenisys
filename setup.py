import os
import re
import sys
import json
import sqlite3
import py_compile
import subprocess
import importlib
import importlib.metadata
from contextlib import closing
from pathlib import Path


if sys.version_info < (3, 11):
	print("\n  [!] TeleGenisys requires Python 3.11 or higher.")
	print(f"      You are running Python {sys.version.split()[0]}")
	sys.exit(1)

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
	sys.path.insert(0, str(BASE_DIR))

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
current_version = "1.2.1"
author_name = "Sara Louise"
author_username = "@MidnightEvolution"
script_name = "TeleGenisys"

REQUIRED_PACKAGES = [
	("telethon", "telethon", "telethon>=1.36.0,<2.0.0"),
	("rich", "rich", "rich>=13.9.0,<16.0.0"),
	("python-dotenv", "dotenv", "python-dotenv>=1.0.1,<2.0.0"),
]

REQUIRED_DIRS = [
	"modules",
	"data",
	"sessions",
	"sessions/unavailable accounts",
	"logs",
]

REQUIRED_FILES = [
	"Main.py",
	"requirements.txt",
	".env.example",
	"modules/__init__.py",
	"modules/core.py",
	"modules/settings.py",
	"modules/accounts.py",
	"modules/scraper.py",
	"modules/filters.py",
	"modules/adder.py",
	"modules/messenger.py",
]

INTERNAL_MODULES = [
	"modules.core",
	"modules.settings",
	"modules.accounts",
	"modules.scraper",
	"modules.filters",
	"modules.adder",
	"modules.messenger",
]

DEFAULT_CONFIG_SCHEMA = {
	"min_delay": 45,
	"max_delay": 90,
	"per_account_limit": 20,
	"batch_size": 5,
	"cooldown_between_accounts": 90,
}


def clear():
	os.system('cls' if os.name == 'nt' else 'clear')


def print_logo():
	clear()
	print()
	for line in ascii_logo:
		print(line)
	print(f"\n  [#] {script_name} Setup & Diagnostic Utility (v{current_version})")
	print(f"  [#] Author: {author_name} ({author_username})\n")


def _prompt_input(prompt_text, default=""):
	try:
		value = input(prompt_text).strip()
		return value if value else default
	except (EOFError, KeyboardInterrupt):
		print("\n  [!] Setup cancelled by user.")
		sys.exit(1)


def _prompt_yes_no(prompt_text, default=False, auto_yes=False):
	if "-y" in sys.argv or "--yes" in sys.argv:
		return True if auto_yes else default
	raw = _prompt_input(prompt_text, "y" if default else "n").lower()
	return raw in ("y", "yes")


def _read_env_file(env_path):
	env_data = {}
	if not env_path.exists():
		return env_data
	with env_path.open("r", encoding="utf-8") as f:
		for raw_line in f:
			line = raw_line.strip()
			if not line or line.startswith("#") or "=" not in line:
				continue
			key, val = line.split("=", 1)
			env_data[key.strip()] = val.strip().strip('"').strip("'")
	return env_data


def _write_env_file(env_path, env_data):
	if not env_path.exists():
		lines = [
			"# Personal Telegram API credentials (obtain from https://my.telegram.org)",
			f"API_ID={env_data.get('API_ID', '')}",
			f"API_HASH={env_data.get('API_HASH', '')}",
			"",
		]
		env_path.write_text("\n".join(lines), encoding="utf-8")
		return

	updated_keys = set()
	out_lines = []
	for raw_line in env_path.read_text(encoding="utf-8").splitlines():
		stripped = raw_line.strip()
		if stripped and not stripped.startswith("#") and "=" in stripped:
			k = stripped.split("=", 1)[0].strip()
			if k in ("API_ID", "API_HASH"):
				out_lines.append(f"{k}={env_data.get(k, '')}")
				updated_keys.add(k)
				continue
		out_lines.append(raw_line)
	for k in ("API_ID", "API_HASH"):
		if k not in updated_keys:
			out_lines.append(f"{k}={env_data.get(k, '')}")
	env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def _is_valid_telethon_session(session_path):
	if not session_path.is_file() or session_path.stat().st_size == 0:
		return False, "empty or non-regular file"
	conn = None
	try:
		ro_uri = session_path.resolve().as_uri() + "?mode=ro"
		conn = sqlite3.connect(ro_uri, uri=True)
		row = conn.execute(
			"SELECT name FROM sqlite_master WHERE type='table' AND name='sessions';"
		).fetchone()
		if not row:
			return False, "missing Telethon 'sessions' table"
		check = conn.execute("PRAGMA quick_check;").fetchone()
		if not check or check[0].lower() != "ok":
			return False, "failed SQLite integrity check"
		conn.execute("SELECT 1 FROM sessions LIMIT 1;").fetchone()
		return True, ""
	except sqlite3.Error as e:
		return False, f"SQLite error ({e})"
	except OSError as e:
		return False, f"OS error ({e})"
	finally:
		if conn is not None:
			try:
				conn.close()
			except sqlite3.Error:
				pass


def _import_sessions_interactive():
	if not _prompt_yes_no("\n  [~] Do you want to import existing .session files into sessions/? [y/n]: ", default=False):
		return

	raw_path = _prompt_input("      Enter source folder path containing .session files (or press Enter to skip): ")
	if not raw_path:
		print("      [i] No folder path entered. Skipping session import.")
		return

	cleaned_path = raw_path.strip().strip('"').strip("'")
	try:
		src_dir = Path(cleaned_path).expanduser().resolve()
	except (OSError, RuntimeError, ValueError) as e:
		print(f"      [!] Invalid path '{cleaned_path}': {e}")
		return

	if not src_dir.exists():
		print(f"      [!] Source folder does not exist: {src_dir}")
		return
	if not src_dir.is_dir():
		print(f"      [!] Path is not a directory: {src_dir}")
		return

	dest_dir = (BASE_DIR / "sessions").resolve()
	if src_dir == dest_dir:
		print("      [i] Source folder is already the workspace sessions/ directory. Skipping copy.")
		return

	try:
		candidates = sorted(src_dir.glob("*.session"))
	except PermissionError as e:
		print(f"      [!] Permission denied reading source folder: {e}")
		return
	except OSError as e:
		print(f"      [!] Unable to scan source folder: {e}")
		return

	if not candidates:
		print(f"      [!] No .session files found in: {src_dir}")
		return

	copied = 0
	skipped_existing = 0
	skipped_invalid = 0
	failed = 0

	for item in candidates:
		valid, reason = _is_valid_telethon_session(item)
		if not valid:
			print(f"      [!] Skipped invalid session '{item.name}': {reason}")
			skipped_invalid += 1
			continue

		target_file = dest_dir / item.name
		if target_file.exists():
			print(f"      [i] Skipped '{item.name}': already exists in sessions/")
			skipped_existing += 1
			continue

		try:
			src_uri = item.resolve().as_uri() + "?mode=ro"
			with closing(sqlite3.connect(src_uri, uri=True)) as src_conn:
				with closing(sqlite3.connect(str(target_file))) as dst_conn:
					src_conn.backup(dst_conn)
			copied += 1
		except (sqlite3.Error, PermissionError, OSError) as e:
			print(f"      [!] Failed to copy '{item.name}': {e}")
			failed += 1
			if target_file.exists():
				try:
					target_file.unlink()
				except OSError:
					pass

	print(
		f"      [+] Session import summary -- Imported: {copied} | "
		f"Already present: {skipped_existing} | Invalid/Corrupt: {skipped_invalid} | Failed: {failed}"
	)
	if copied > 0:
		print("      [i] Run '[1] Manage & Login Accounts -> Sync the Session Folder' in Main.py to register them.")


_PEP440_VERSION_RE = re.compile(
	r"""^\s*v?
	(?:(?P<epoch>[0-9]+)!)?
	(?P<release>[0-9]+(?:\.[0-9]+)*)
	(?P<pre>[-_.]?(?P<pre_l>a|b|c|rc|alpha|beta|pre|preview)[-_.]?(?P<pre_n>[0-9]+)?)?
	(?P<post>(?:-(?P<post_n1>[0-9]+))|(?:[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n2>[0-9]+)?))?
	(?P<dev>[-_.]?dev[-_.]?(?P<dev_n>[0-9]+)?)?
	(?:\+(?P<local>[a-z0-9]+(?:[-_.][a-z0-9]+)*))?
	\s*$""",
	re.VERBOSE | re.IGNORECASE,
)

_PEP440_PRE_MAP = {
	"a": "a",
	"alpha": "a",
	"b": "b",
	"beta": "b",
	"c": "rc",
	"rc": "rc",
	"pre": "rc",
	"preview": "rc",
}

_PEP440_WILDCARD_RE = re.compile(
	r"^\s*v?(?:(?P<epoch>[0-9]+)!)?(?P<prefix>[0-9]+(?:\.[0-9]+)*)\.\*\s*$",
	re.IGNORECASE,
)

_PEP440_CLAUSE_RE = re.compile(r"^\s*(===|~=|>=|<=|==|!=|>|<)\s*(.+?)\s*$")


def _parse_pep440_version(version_str):
	match = _PEP440_VERSION_RE.match(str(version_str or ""))
	if not match:
		return None

	epoch = int(match.group("epoch") or 0)
	release = tuple(int(part) for part in match.group("release").split("."))

	pre = None
	if match.group("pre") is not None:
		pre_label = _PEP440_PRE_MAP[match.group("pre_l").lower()]
		pre_num = int(match.group("pre_n") or 0)
		pre = (pre_label, pre_num)

	post = None
	if match.group("post") is not None:
		if match.group("post_n1") is not None:
			post = int(match.group("post_n1"))
		else:
			post = int(match.group("post_n2") or 0)

	dev = None
	if match.group("dev") is not None:
		dev = int(match.group("dev_n") or 0)

	trimmed_release = list(release)
	while trimmed_release and trimmed_release[-1] == 0:
		trimmed_release.pop()

	if pre is None and post is None and dev is not None:
		cmp_pre = (0,)
	elif pre is None:
		cmp_pre = (2,)
	else:
		cmp_pre = (1, pre[0], pre[1])

	cmp_post = (0,) if post is None else (1, post)
	cmp_dev = (1,) if dev is None else (0, dev)

	return {
		"epoch": epoch,
		"release": release,
		"pre": pre,
		"post": post,
		"dev": dev,
		"cmp_key": (epoch, tuple(trimmed_release), cmp_pre, cmp_post, cmp_dev),
	}


def _release_prefix_matches(inst, spec_epoch, prefix):
	if inst["epoch"] != spec_epoch:
		return False
	inst_release = inst["release"]
	if len(inst_release) < len(prefix):
		inst_release = inst_release + (0,) * (len(prefix) - len(inst_release))
	return inst_release[:len(prefix)] == prefix


def _version_satisfies(installed_ver, spec_str):
	inst = _parse_pep440_version(installed_ver)
	if inst is None:
		return False

	for raw_clause in str(spec_str or "").split(","):
		clause = raw_clause.strip()
		if not clause:
			continue

		op_match = _PEP440_CLAUSE_RE.match(clause)
		if not op_match:
			return False

		op, raw_req = op_match.group(1), op_match.group(2)

		if op == "===":
			if str(installed_ver).strip() != raw_req.strip():
				return False
			continue

		if op in ("==", "!="):
			wc_match = _PEP440_WILDCARD_RE.match(raw_req)
			if wc_match:
				spec_epoch = int(wc_match.group("epoch") or 0)
				prefix = tuple(int(part) for part in wc_match.group("prefix").split("."))
				matched = _release_prefix_matches(inst, spec_epoch, prefix)
				if (op == "==" and not matched) or (op == "!=" and matched):
					return False
				continue

		req = _parse_pep440_version(raw_req)
		if req is None:
			return False

		if op == ">=":
			if inst["cmp_key"] < req["cmp_key"]:
				return False
		elif op == "<=":
			if inst["cmp_key"] > req["cmp_key"]:
				return False
		elif op == "==":
			if inst["cmp_key"] != req["cmp_key"]:
				return False
		elif op == "!=":
			if inst["cmp_key"] == req["cmp_key"]:
				return False
		elif op == "~=":
			if len(req["release"]) < 2:
				return False
			if inst["cmp_key"] < req["cmp_key"]:
				return False
			if not _release_prefix_matches(inst, req["epoch"], req["release"][:-1]):
				return False
		elif op == ">":
			if inst["cmp_key"] <= req["cmp_key"]:
				return False
		elif op == "<":
			if inst["cmp_key"] >= req["cmp_key"]:
				return False

	return True


def _load_required_packages():
	req_path = BASE_DIR / "requirements.txt"
	import_map = {
		"telethon": "telethon",
		"rich": "rich",
		"python-dotenv": "dotenv",
	}
	if not req_path.exists():
		return REQUIRED_PACKAGES

	parsed = []
	try:
		with req_path.open("r", encoding="utf-8") as f:
			for raw_line in f:
				line = raw_line.split("#", 1)[0].strip()
				if not line:
					continue
				match = re.match(r"^([A-Za-z0-9_.\-]+)\s*(.*)$", line)
				if not match:
					continue
				pkg_name = match.group(1)
				bounds = match.group(2).strip()
				pkg_spec = f"{pkg_name}{bounds}" if bounds else pkg_name
				import_name = import_map.get(pkg_name.lower(), pkg_name.replace("-", "_"))
				parsed.append((pkg_name, import_name, pkg_spec))
	except OSError:
		return REQUIRED_PACKAGES

	return parsed if parsed else REQUIRED_PACKAGES


def check_file_structure():
	print("  [*] Step 1: Checking Project Files & Directory Structure...")

	for dir_rel in REQUIRED_DIRS:
		full_dir = BASE_DIR / dir_rel
		full_dir.mkdir(parents=True, exist_ok=True)
		print(f"      [+] Directory: {dir_rel}/ -- OK")

	missing_files = []
	for file_rel in REQUIRED_FILES:
		full_path = BASE_DIR / file_rel
		if full_path.exists():
			print(f"      [+] File: {file_rel} -- Present")
		else:
			print(f"      [!] File: {file_rel} -- MISSING")
			missing_files.append(file_rel)

	if missing_files:
		print(f"\n  [!] Error: The following essential files are missing: {missing_files}")
		sys.exit(1)


def check_and_install_packages(auto_install=False):
	print("\n  [*] Step 2: Checking Python Environment & Dependencies...")
	py_ver = sys.version.split()[0]
	print(f"      [+] Python Version: {py_ver} -- OK (Python 3.11+)")

	packages = _load_required_packages()
	needs_install = []
	for pkg_name, import_name, pkg_spec in packages:
		bounds = pkg_spec[len(pkg_name):].strip()
		try:
			installed_ver = importlib.metadata.version(pkg_name)
			if bounds and not _version_satisfies(installed_ver, bounds):
				print(f"      [!] Dependency: {pkg_name} ({installed_ver}) -- OUTDATED (requires {bounds})")
				needs_install.append((pkg_name, pkg_spec))
			else:
				importlib.import_module(import_name)
				print(f"      [+] Dependency: {pkg_name} ({installed_ver}) -- INSTALLED")
		except (ImportError, importlib.metadata.PackageNotFoundError):
			print(f"      [!] Dependency: {pkg_name} -- MISSING")
			needs_install.append((pkg_name, pkg_spec))

	if needs_install:
		missing_names = ", ".join(name for name, _ in needs_install)
		print(f"\n  [!] Missing or incompatible dependencies detected: {missing_names}")
		if auto_install or _prompt_yes_no(
			"  [~] Do you want to automatically install/update packages into Python? [y/n]: ",
			default=True,
			auto_yes=True,
		):
			try:
				subprocess.run(
					[sys.executable, "-m", "pip", "--version"],
					check=True,
					stdout=subprocess.DEVNULL,
					stderr=subprocess.DEVNULL,
				)
			except (subprocess.CalledProcessError, OSError):
				print("  [!] pip is not available for this Python interpreter. Install pip and retry.")
				sys.exit(1)

			for pkg_name, pkg_spec in needs_install:
				print(f"  [+] Installing {pkg_name} ({pkg_spec}) via pip...")
				try:
					subprocess.run([sys.executable, "-m", "pip", "install", pkg_spec], check=True)
				except (subprocess.CalledProcessError, OSError) as e:
					print(f"  [!] Failed to install {pkg_name}: {e}")
					sys.exit(1)
			importlib.invalidate_caches()
			print("  [*] All dependencies installed successfully!")
		else:
			print("  [!] Please install dependencies manually using: pip install -r requirements.txt")
			sys.exit(1)


def initialize_databases():
	print("\n  [*] Step 3: Initializing SQLite Databases (accounts.db & members.db)...")
	accounts_db_path = BASE_DIR / "data" / "accounts.db"
	members_db_path = BASE_DIR / "data" / "members.db"

	with closing(sqlite3.connect(accounts_db_path)) as conn:
		conn.execute("PRAGMA journal_mode=WAL;")
		conn.execute("PRAGMA synchronous=NORMAL;")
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
	print("      [+] data/accounts.db initialized -- OK")

	with closing(sqlite3.connect(members_db_path)) as conn:
		conn.execute("PRAGMA journal_mode=WAL;")
		conn.execute("PRAGMA synchronous=NORMAL;")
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
	print("      [+] data/members.db initialized -- OK")


def configure_environment_and_settings():
	print("\n  [*] Step 4: Configuring .env & data/config.json...")
	env_path = BASE_DIR / ".env"
	env_data = _read_env_file(env_path)

	if "-y" not in sys.argv and "--yes" not in sys.argv:
		if not env_data.get("API_ID") or not env_data.get("API_HASH"):
			print("\n  [~] Telegram API Credentials Setup (https://my.telegram.org):")
			while not env_data.get("API_ID"):
				raw_id = _prompt_input("      Enter API_ID (or press Enter to skip for now): ")
				if not raw_id:
					break
				if raw_id.isdigit() and 1 <= int(raw_id) <= 2_147_483_647:
					env_data["API_ID"] = raw_id
				else:
					print("      [!] API_ID must be a positive 32-bit integer (1-2147483647).")

			while not env_data.get("API_HASH"):
				raw_hash = _prompt_input("      Enter API_HASH (or press Enter to skip for now): ")
				if not raw_hash:
					break
				if re.fullmatch(r"[0-9a-fA-F]{16,64}", raw_hash):
					env_data["API_HASH"] = raw_hash
				else:
					print("      [!] API_HASH format looks invalid (expected hex string).")
		_write_env_file(env_path, env_data)
		print("      [+] .env configuration saved -- OK")
	elif not env_path.exists():
		_write_env_file(env_path, env_data)
		print("      [+] .env template created -- OK")
	else:
		print("      [+] Existing .env preserved -- OK")

	config_path = BASE_DIR / "data" / "config.json"
	data = {}
	if config_path.exists() and config_path.stat().st_size > 0:
		try:
			with config_path.open("r", encoding="utf-8") as f:
				loaded = json.load(f)
				if isinstance(loaded, dict):
					data = loaded
		except Exception:
			data = {}

	for key, default_val in DEFAULT_CONFIG_SCHEMA.items():
		if key not in data:
			data[key] = default_val
		elif isinstance(default_val, bool):
			if not isinstance(data[key], bool):
				data[key] = default_val
		elif isinstance(default_val, int):
			min_val = 0 if key == "cooldown_between_accounts" else 1
			if not isinstance(data[key], int) or isinstance(data[key], bool) or data[key] < min_val:
				data[key] = default_val

	if "-y" not in sys.argv and "--yes" not in sys.argv:
		customize = _prompt_yes_no(
			f"\n  [~] Default job settings -> Delays: {data['min_delay']}-{data['max_delay']}s, "
			f"Limit/Account: {data['per_account_limit']}, Batch: {data['batch_size']}. Customize now? [y/n]: ",
			default=False,
		)
		if customize:
			for key, label in [
				("min_delay", "Minimum delay in seconds"),
				("max_delay", "Maximum delay in seconds"),
				("per_account_limit", "Max actions per account"),
				("batch_size", "Batch size per rotation"),
				("cooldown_between_accounts", "Cooldown between accounts (seconds)"),
			]:
				raw_val = _prompt_input(f"      {label} [{data[key]}]: ")
				if not raw_val:
					continue
				min_val = 0 if key == "cooldown_between_accounts" else 1
				if raw_val.isascii() and raw_val.isdigit() and int(raw_val) >= min_val:
					data[key] = int(raw_val)
				else:
					kind = "non-negative integer" if min_val == 0 else "positive integer"
					print(f"      [!] Invalid {kind} '{raw_val}'; keeping {data[key]}.")

	if data["max_delay"] < data["min_delay"]:
		data["max_delay"] = data["min_delay"]

	with config_path.open("w", encoding="utf-8") as f:
		json.dump(data, f, indent=4)
	print("      [+] data/config.json structure verified and saved -- OK")

	if "-y" not in sys.argv and "--yes" not in sys.argv:
		_import_sessions_interactive()


def verify_internal_imports():
	print("\n  [*] Step 5: Testing Python Syntax & Internal Module Imports...")
	for file_rel in REQUIRED_FILES:
		full_path = BASE_DIR / file_rel
		if full_path.suffix != ".py":
			continue
		if full_path.exists():
			try:
				py_compile.compile(str(full_path), doraise=True)
			except (py_compile.PyCompileError, OSError) as e:
				print(f"      [!] {file_rel} syntax check -- FAILED: {e}")
				sys.exit(1)

	for mod in INTERNAL_MODULES:
		try:
			importlib.import_module(mod)
			print(f"      [+] {mod} import -- SUCCESS")
		except Exception as e:
			print(f"      [!] {mod} import -- FAILED: {e}")
			sys.exit(1)


def main():
	print_logo()
	check_file_structure()
	check_and_install_packages()
	initialize_databases()
	configure_environment_and_settings()
	verify_internal_imports()

	print("\n  [=======================================================]")
	print(f"  [*] Setup Complete: {script_name} is 100% Ready!")
	print("  [*] Launch the application using: python Main.py")
	print("  [=======================================================]\n")

	if "-y" not in sys.argv and "--yes" not in sys.argv:
		try:
			launch = input("  [~] Do you want to launch TeleGenisys now? [y/n]: ").strip().lower()
			if launch in ("y", "yes"):
				subprocess.run([sys.executable, str(BASE_DIR / "Main.py")], cwd=str(BASE_DIR))
		except (EOFError, KeyboardInterrupt):
			pass
		except OSError as e:
			print(f"  [!] Failed to launch Main.py: {e}")


if __name__ == "__main__":
	main()
