# Security Policy

## Supported Versions

This project is currently pre-1.0 and developed on the `main` branch.
Security fixes are applied to the latest code.

## Reporting a Vulnerability

Please do not open public issues for suspected security vulnerabilities.

Instead, report privately to the maintainer with:
- A clear description of the issue
- Reproduction steps or proof-of-concept
- Impact assessment (what data or behavior is at risk)
- Suggested remediation (if available)

I will acknowledge receipt and work on a fix as quickly as possible.

## Secrets and Configuration

- Do not commit real secrets to the repository.
- Use local `.env` files for development only.
- `.env` is gitignored; keep it that way.
- Production should use real environment variables or a secrets manager.

Sensitive values include:
- `TELEGRAM_BOT_TOKEN`
- `CHAT_ID_ALLOWLIST` (not a secret, but still operationally sensitive)
- Any database paths containing private user data

## Telegram Bot Security Notes

- Restrict bot usage with `CHAT_ID_ALLOWLIST`.
- Rotate `TELEGRAM_BOT_TOKEN` immediately if exposed.
- Avoid logging raw secrets or full update payloads.
- Prefer running bot processes with least privilege.

## Data Handling

- SQLite database contents may include personal reading history and timestamps.
- Treat exports/backups as sensitive personal data.
- Do not upload backups to public locations.
