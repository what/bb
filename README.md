# bb

Local-first Bible reading tracker CLI for the Grant Horner reading system.

## Quick start

```bash
uv run bb init --tz America/Chicago
uv run bb next
uv run bb complete
uv run bb status
```

Local `.env` support is built in. For testing:

```bash
cp .env.example .env
# edit .env with your local values
```

Both `bb` and `bb-bot` auto-load `.env` from the current working directory.
They also search parent directories for `.env`.
You can override the file path with `BB_ENV_FILE=/absolute/path/to/.env`.

Import data with conflict handling:

```bash
uv run bb import --in /path/to/export.json
uv run bb import --in /path/to/export.json --strict
```

Use a config file (default path: `~/.config/bb/config.toml`):

```toml
[bb]
db_path = "~/.local/share/bb/plan.db"
timezone = "America/Chicago"
backup_dir = "~/.local/share/bb/backups"
```

Run diagnostics:

```bash
uv run bb doctor
uv run bb --config /path/to/config.toml doctor
```

## Telegram bot skeleton

Install bot dependency:

```bash
uv sync --extra bot
```

Required env vars:

```bash
export TELEGRAM_BOT_TOKEN='...'
export CHAT_ID_ALLOWLIST='123456789'
```

Optional env vars:

```bash
export BB_DB_PATH='~/.local/share/bb/plan.db'
export BB_BOT_REMINDER_TIME='07:30'   # HH:MM
export TZ='America/Chicago'
```

Reminder behavior:
- Sends once per day at `BB_BOT_REMINDER_TIME`.
- Sends to every chat ID in `CHAT_ID_ALLOWLIST`.
- If `BB_BOT_REMINDER_TIME` is unset, no scheduled reminders are sent.

Run bot (polling):

```bash
uv run bb-bot
```

Discover chat IDs for `CHAT_ID_ALLOWLIST`:

```bash
# 1) Send any message to your bot in Telegram first
# 2) Then run:
uv run bb-bot --chat-ids
```

You can increase lookup depth for chat discovery:

```bash
uv run bb-bot --chat-ids --chat-ids-limit 200
```

If you want a managed virtualenv and editable install:

```bash
uv venv
source .venv/bin/activate
uv pip install -e .
bb init
bb next
bb complete
bb status
```
