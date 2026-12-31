# Contributing to TeleGenisys

Thank you for contributing to **TeleGenisys**! This document covers how to work on the Public Core repository cleanly and safely.

---

## License for Contributions

TeleGenisys Core is licensed under the **GNU General Public License v3.0 (GPLv3)** ([LICENSE](LICENSE)). By submitting a pull request, you agree that your contribution will be licensed under GPLv3.

---

## Development Setup

1. Ensure you have **Python 3.11+**.
2. Clone the repository and run the setup wizard:
   ```bash
   git clone https://github.com/SyntaxStatic/Telegenisys.git
   cd Telegenisys
   python setup.py
   ```
3. Never commit local runtime files (`.env`, `data/`, `sessions/`, `logs/`) or Python bytecode (`__pycache__/`, `*.pyc`). Since this repository does not include a `.gitignore` file, stage files explicitly instead of running `git add .` in an active workspace.
4. For quick non-interactive environment verification, you can run `python setup.py -y`.

---

## Code Conventions

- Target **Python 3.11+**.
- Use **tabs (`\t`)** for indentation consistently across Python files (do not mix tabs and spaces).
- Keep `setup.py` **Python stdlib only** (no third-party imports).
- Use `snake_case` for functions and variables; keep `INPUT` uppercase for the prompt prefix constant.
- Use `modules/core.py` helpers for Rich UI (`console.print`, `escape(...)`), SQLite (`contextlib.closing(connect_db(...))`), and Telethon (`managed_client(...)`).
- Handle Telegram RPC errors using the canonical tuples in `modules/core.py` (`TIMED_FLOOD_ERRORS`, `FROZEN_ACCOUNT_ERRORS`, `ACCOUNT_BANNED_ERRORS`, `SESSION_FATAL_ERRORS`, `LOGIN_FLOOD_ERRORS`) **before** generic `except Exception`.
- Keep multi-account rotation **sequential** (do not share `telethon.sync` or SQLite across threads).
- **Username-only targeting:** never fall back to `InputPeerUser(user_id, access_hash)`.

---

## Security & Trust Rules (Strict)

Pull requests will **not** be accepted if they introduce:
- Uploading or exfiltrating `.session` files, `API_ID`/`API_HASH`, OTP codes, or 2FA passwords.
- Forced channel joins, forced views/reactions, or hidden kill-switches.
- Unconsented telemetry or hardcoded personal tokens/credentials.

---

## Before Opening a Pull Request

1. Verify syntax across modified Python files:
   ```bash
   python -m py_compile Main.py setup.py modules/*.py
   ```
2. Test importing modules cleanly (on Windows, Linux, or macOS) and confirm no stale `__pycache__/` or local runtime files are staged in `git status`.
3. Update the relevant documentation under `Guide/` (and `README.md` if needed) when changing menus, prompts, defaults, or behaviors.
4. Keep pull requests focused, explain what changed and why, and note any breaking changes.
5. Use [Conventional Commits](https://www.conventionalcommits.org/) style titles (e.g., `fix(accounts): ...`, `feat(filters): ...`, `docs: ...`).

---

## Questions & Contact

Have a feature idea, found an error, want to discuss a change before submitting a PR, or need custom tools, scripts, or bots? Reach out to me on Telegram: **[@MidnightEvolution](https://t.me/MidnightEvolution)**.
