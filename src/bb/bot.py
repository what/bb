from __future__ import annotations

import argparse
import asyncio
import json
import os
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Iterable
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from .config import env_config_path, load_config
from .db import connect, default_db_path, init_schema
from .envfile import load_dotenv_auto
from .service import BBService


@dataclass
class BotSettings:
    token: str
    allowlist: set[int]
    db_path: Path
    reminder_time: time | None
    reminder_tz: ZoneInfo


def parse_id_set(raw: str | None) -> set[int]:
    if not raw:
        return set()
    out: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        out.add(int(part))
    return out


def parse_reminder_time(raw: str | None) -> time | None:
    if not raw:
        return None
    return datetime.strptime(raw.strip(), "%H:%M").time()


def format_readings(readings: list[tuple[int, str]]) -> str:
    return "\n".join(f"{list_number}. {ref}" for list_number, ref in readings)


def resolve_db_path(cli_db: Path | None, config_path: Path | None) -> Path:
    if cli_db:
        return cli_db.expanduser()
    env_db = os.environ.get("BB_DB_PATH")
    if env_db:
        return Path(env_db).expanduser()
    cfg = load_config(config_path or env_config_path())
    if cfg.db_path:
        return cfg.db_path
    return default_db_path()


def build_settings(args: argparse.Namespace) -> BotSettings:
    token = args.token or os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ValueError("Missing TELEGRAM_BOT_TOKEN. Set env var or pass --token.")

    allowlist = parse_id_set(args.allowlist or os.environ.get("CHAT_ID_ALLOWLIST"))
    if not allowlist:
        raise ValueError("Missing CHAT_ID_ALLOWLIST. Provide comma-separated chat IDs.")

    db_path = resolve_db_path(args.db, args.config)

    reminder_tz_name = args.reminder_tz or os.environ.get("TZ") or "UTC"
    reminder_tz = ZoneInfo(reminder_tz_name)
    reminder_time = parse_reminder_time(args.reminder_time or os.environ.get("BB_BOT_REMINDER_TIME"))

    return BotSettings(
        token=token,
        allowlist=allowlist,
        db_path=db_path,
        reminder_time=reminder_time,
        reminder_tz=reminder_tz,
    )


def resolve_token(cli_token: str | None) -> str:
    token = cli_token or os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ValueError("Missing TELEGRAM_BOT_TOKEN. Set env var or pass --token.")
    return token


def get_service(db_path: Path) -> BBService:
    conn = connect(db_path)
    init_schema(conn)
    return BBService(conn)


def is_allowed(chat_id: int | None, allowlist: set[int]) -> bool:
    return chat_id is not None and chat_id in allowlist


def fetch_chat_ids(token: str, limit: int = 100) -> list[tuple[int, str, str]]:
    query = urlencode({"limit": limit})
    url = f"https://api.telegram.org/bot{token}/getUpdates?{query}"
    with urlopen(url, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if not payload.get("ok"):
        description = payload.get("description", "Unknown Telegram API error")
        raise RuntimeError(f"Telegram API error: {description}")

    chats: dict[int, tuple[str, str]] = {}
    for update in payload.get("result", []):
        message = update.get("message") or update.get("edited_message")
        if not isinstance(message, dict):
            continue
        chat = message.get("chat")
        if not isinstance(chat, dict):
            continue
        chat_id = chat.get("id")
        if not isinstance(chat_id, int):
            continue
        chat_type = str(chat.get("type", "unknown"))
        label = (
            chat.get("title")
            or " ".join(
                p for p in [chat.get("first_name"), chat.get("last_name")] if isinstance(p, str)
            ).strip()
            or chat.get("username")
            or "unknown"
        )
        chats[chat_id] = (chat_type, str(label))

    return [(chat_id, chats[chat_id][0], chats[chat_id][1]) for chat_id in sorted(chats)]


async def run_bot(settings: BotSettings) -> None:
    try:
        from telegram import Update
        from telegram.ext import (
            Application,
            ApplicationBuilder,
            CommandHandler,
            ContextTypes,
        )
    except ImportError as exc:
        raise RuntimeError(
            "python-telegram-bot with job queue support is not installed. "
            "Install with: uv sync --extra bot"
        ) from exc

    async def require_auth(update: Update) -> bool:
        chat_id = update.effective_chat.id if update.effective_chat else None
        if is_allowed(chat_id, settings.allowlist):
            return True
        if update.effective_message:
            await update.effective_message.reply_text("Unauthorized chat.")
        return False

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await require_auth(update):
            return
        await update.effective_message.reply_text(
            "Commands: /next, /complete, /status, /streaks"
        )

    async def cmd_next(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await require_auth(update):
            return
        svc = get_service(settings.db_path)
        try:
            plan = svc.get_active_plan()
            plan_id = int(plan["id"])
            idx, readings = svc.next_readings(plan_id)
            await update.effective_message.reply_text(
                f"Next completion index: {idx}\n{format_readings(readings)}"
            )
        except RuntimeError as exc:
            await update.effective_message.reply_text(str(exc))
        finally:
            svc.conn.close()

    async def cmd_complete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await require_auth(update):
            return
        svc = get_service(settings.db_path)
        try:
            plan = svc.get_active_plan()
            plan_id = int(plan["id"])
            tz_name = str(plan["timezone"])
            today = svc.today_in_tz(tz_name)
            result = svc.complete(plan_id, tz_name, today, source="telegram")
            prefix = "Completed" if result.created else "Already completed"
            _, readings = svc.next_readings(plan_id)
            await update.effective_message.reply_text(
                f"{prefix}: {today.isoformat()}\nNext up:\n{format_readings(readings)}"
            )
        except RuntimeError as exc:
            await update.effective_message.reply_text(str(exc))
        except ValueError as exc:
            await update.effective_message.reply_text(f"Error: {exc}")
        finally:
            svc.conn.close()

    async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await require_auth(update):
            return
        svc = get_service(settings.db_path)
        try:
            plan = svc.get_active_plan()
            plan_id = int(plan["id"])
            tz_name = str(plan["timezone"])
            current, best = svc.streaks(plan_id, tz_name)
            idx, readings = svc.next_readings(plan_id)
            last_done = svc.last_completion_date(plan_id)
            await update.effective_message.reply_text(
                "\n".join(
                    [
                        f"Plan: {plan['name']}",
                        f"Timezone: {tz_name}",
                        f"Completed days: {idx}",
                        f"Last completion: {last_done.isoformat() if last_done else 'none'}",
                        f"Current streak: {current}",
                        f"Best streak: {best}",
                        "Next reading:",
                        format_readings(readings),
                    ]
                )
            )
        except RuntimeError as exc:
            await update.effective_message.reply_text(str(exc))
        finally:
            svc.conn.close()

    async def cmd_streaks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await require_auth(update):
            return
        svc = get_service(settings.db_path)
        try:
            plan = svc.get_active_plan()
            plan_id = int(plan["id"])
            tz_name = str(plan["timezone"])
            current, best = svc.streaks(plan_id, tz_name)
            await update.effective_message.reply_text(
                f"Current streak: {current}\nBest streak: {best}"
            )
        except RuntimeError as exc:
            await update.effective_message.reply_text(str(exc))
        finally:
            svc.conn.close()

    async def send_daily_reminder(context: ContextTypes.DEFAULT_TYPE) -> None:
        svc = get_service(settings.db_path)
        try:
            plan = svc.get_active_plan()
            plan_id = int(plan["id"])
            _, readings = svc.next_readings(plan_id)
            msg = f"Daily reminder\n{format_readings(readings)}"
            for chat_id in settings.allowlist:
                await context.bot.send_message(chat_id=chat_id, text=msg)
        except RuntimeError:
            # If no plan is initialized, reminder is skipped.
            return
        finally:
            svc.conn.close()

    app: Application = ApplicationBuilder().token(settings.token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("next", cmd_next))
    app.add_handler(CommandHandler("complete", cmd_complete))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("streaks", cmd_streaks))

    if settings.reminder_time:
        if app.job_queue is None:
            print("Reminder scheduling unavailable: job queue support is not installed.")
        else:
            app.job_queue.run_daily(
                send_daily_reminder,
                time=settings.reminder_time.replace(tzinfo=settings.reminder_tz),
                days=(0, 1, 2, 3, 4, 5, 6),
                name="daily-reminder",
            )

    print("Bot started (polling). Press Ctrl+C to stop.")
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bb-bot", description="Telegram bot for bb")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--token", default=None, help="Telegram bot token")
    parser.add_argument(
        "--chat-ids",
        action="store_true",
        help="Print discovered chat IDs from recent Telegram updates and exit",
    )
    parser.add_argument(
        "--chat-ids-limit",
        type=int,
        default=100,
        help="Max updates to fetch for --chat-ids (default: 100)",
    )
    parser.add_argument(
        "--allowlist",
        default=None,
        help="Comma-separated allowed chat IDs (fallback CHAT_ID_ALLOWLIST)",
    )
    parser.add_argument(
        "--reminder-time",
        default=None,
        help="Daily reminder time (HH:MM, 24h). Fallback BB_BOT_REMINDER_TIME.",
    )
    parser.add_argument(
        "--reminder-tz",
        default=None,
        help="Reminder timezone (IANA). Fallback TZ, default UTC.",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Iterable[str] | None = None) -> int:
    try:
        load_dotenv_auto()
        args = parse_args(argv)
        if args.chat_ids:
            token = resolve_token(args.token)
            rows = fetch_chat_ids(token, limit=args.chat_ids_limit)
            if not rows:
                print("No chat IDs found yet. Send a message to the bot, then retry.")
                return 0
            print("Discovered chat IDs:")
            for chat_id, chat_type, label in rows:
                print(f"{chat_id}\t{chat_type}\t{label}")
            return 0
        settings = build_settings(args)
        asyncio.run(run_bot(settings))
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f"Error: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
