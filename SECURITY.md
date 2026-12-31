# Security Policy

## Core Security Guarantees

TeleGenisys Core is designed so you can audit and verify everything that touches your Telegram accounts:

- **Local-Only Credentials & Sessions:** `.env` (`API_ID`, `API_HASH`), `sessions/*.session`, `data/*.db`, and `logs/` remain strictly on your device.
- **No Session Exfiltration:** TeleGenisys never uploads `.session` files, OTP codes, 2FA passwords, or API hashes anywhere.
- **No Forced Actions:** No hidden channel joins, reactions, views, kill-switches, or unconsented telemetry.
- **No Auto-Updater / External Backends:** Runs purely from local Python source and connects only to Telegram through Telethon.

---

## Supported Versions

Only the latest release on the `main` branch receives security fixes.

| Version | Supported |
| :--- | :--- |
| `1.2.x` (current: `1.2.1`) | Yes |
| `< 1.2.0` | No |

---

## Reporting a Vulnerability

**Please do not open a public GitHub issue for security vulnerabilities.**

Instead, report vulnerabilities privately using either:
- **GitHub Security Advisories** on this repository (*Security* tab → *Report a vulnerability*), or
- Reach out to me on Telegram: **[@MidnightEvolution](https://t.me/MidnightEvolution)**.

Include as much detail as possible:
- Affected file(s) and version
- Steps to reproduce or proof of concept
- Potential impact and suggested fix (if known)

Please avoid testing with real third-party accounts or publishing exploit details before a fix is released.

---

## Safe Usage Checklist for Users

- Only run TeleGenisys cloned or downloaded directly from the official GitHub repository.
- Never share your `.env` file, `.session` files, OTP codes, or 2FA password with anyone (including in bug reports or screenshots).
- Because this repository does not include a `.gitignore` file, never run `git add .` in a folder containing live `.env`, `data/`, `sessions/`, or `logs/` files.
- Keep `data/`, `sessions/`, and `.env` backed up outside version control.
- For operational safety tips and Telegram error handling, see [Guide/Troubleshooting_and_Safety.md](Guide/Troubleshooting_and_Safety.md).
