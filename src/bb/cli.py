from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import (
    BBConfig,
    env_config_path,
    env_db_path,
    load_config,
)
from .db import connect, default_db_path, init_schema
from .envfile import load_dotenv_auto
from .service import BBService


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bb", description="Bible reading tracker")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Config file path (default: ~/.config/bb/config.toml)",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="SQLite database path",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize schema and seed Horner plan")
    p_init.add_argument("--name", default="Grant Horner Plan")
    p_init.add_argument("--tz", default=None, help="IANA timezone, e.g. America/Chicago")
    p_init.add_argument("--force", action="store_true", help="Reset and reinitialize")

    sub.add_parser("next", help="Show next reading set")

    p_complete = sub.add_parser("complete", help="Mark completion for a date")
    p_complete.add_argument("--date", dest="completed_on", default=None, help="YYYY-MM-DD")
    p_complete.add_argument(
        "--strict",
        action="store_true",
        help="Return non-zero if the date is already completed",
    )

    p_uncomplete = sub.add_parser("uncomplete", help="Remove a completion for a date")
    p_uncomplete.add_argument("--date", dest="completed_on", required=True, help="YYYY-MM-DD")
    p_uncomplete.add_argument("--reason", default=None)
    p_uncomplete.add_argument("--yes", action="store_true", help="Skip confirmation")

    sub.add_parser("status", help="Show status summary")

    p_history = sub.add_parser("history", help="Show recent completions")
    p_history.add_argument("--limit", type=int, default=30)

    sub.add_parser("streaks", help="Show current and best streak")

    p_export = sub.add_parser("export", help="Export data")
    p_export.add_argument("--format", choices=["json", "csv"], required=True)
    p_export.add_argument("--out", type=Path, required=True)

    p_import = sub.add_parser("import", help="Import data from JSON")
    p_import.add_argument("--in", dest="in_path", type=Path, required=True)
    p_import.add_argument("--dry-run", action="store_true")
    p_import.add_argument(
        "--strict",
        action="store_true",
        help="Fail import on any conflict instead of skipping duplicates",
    )

    p_backup = sub.add_parser("backup", help="Write timestamped JSON backup")
    p_backup.add_argument(
        "--dir",
        type=Path,
        default=None,
    )

    sub.add_parser("doctor", help="Show configuration and health diagnostics")

    return parser.parse_args(argv)


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def format_readings(readings: list[tuple[int, str]]) -> str:
    return "\n".join(f"{list_number}. {ref}" for list_number, ref in readings)


def resolve_db_path(args: argparse.Namespace, cfg: BBConfig) -> tuple[Path, str]:
    if args.db:
        return args.db.expanduser(), "cli"
    from_env = env_db_path()
    if from_env:
        return from_env, "env"
    if cfg.db_path:
        return cfg.db_path, "config"
    return default_db_path(), "default"


def resolve_init_timezone(args: argparse.Namespace, cfg: BBConfig) -> tuple[str, str]:
    if args.tz:
        return str(args.tz), "cli"
    if cfg.timezone:
        return cfg.timezone, "config"
    tz = datetime.now().astimezone().tzinfo
    return str(getattr(tz, "key", None) or "UTC"), "system"


def resolve_backup_dir(args: argparse.Namespace, cfg: BBConfig) -> tuple[Path, str]:
    if args.dir:
        return args.dir.expanduser(), "cli"
    if cfg.backup_dir:
        return cfg.backup_dir, "config"
    return Path.home() / ".local" / "share" / "bb" / "backups", "default"


def run_doctor(cfg: BBConfig, db_path: Path, db_source: str) -> int:
    print("bb doctor")
    print(f"Config path: {cfg.config_path}")
    print(f"Config loaded: {'yes' if cfg.loaded else 'no'}")
    print(f"Resolved DB path: {db_path} ({db_source})")
    print(f"DB file exists: {'yes' if db_path.exists() else 'no'}")
    print(f"DB parent writable: {'yes' if os.access(db_path.parent, os.W_OK) else 'no'}")

    if cfg.timezone:
        try:
            ZoneInfo(cfg.timezone)
            print(f"Config timezone: {cfg.timezone} (valid)")
        except Exception:
            print(f"Config timezone: {cfg.timezone} (invalid)")
    else:
        print("Config timezone: not set")

    if not db_path.exists():
        print("Active plan: none (run `bb init`)")
        return 0

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_schema(conn)
    svc = BBService(conn)
    try:
        plan = svc.get_active_plan()
        plan_id = int(plan["id"])
        tz_name = str(plan["timezone"])
        ZoneInfo(tz_name)
        current, best = svc.streaks(plan_id, tz_name)
        idx, _ = svc.next_readings(plan_id)
        last_done = svc.last_completion_date(plan_id)
        print(
            f"Active plan: {plan['name']} (id={plan_id}, timezone={tz_name}, timezone_valid=yes)"
        )
        print(f"Completed days: {idx}")
        print(f"Last completion: {last_done.isoformat() if last_done else 'none'}")
        print(f"Streaks: current={current} best={best}")
    except RuntimeError:
        print("Active plan: none (run `bb init`)")
    except Exception:
        print("Active plan: present (error reading details)")
        raise
    finally:
        conn.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv_auto()
    args = parse_args(argv or sys.argv[1:])
    cfg = load_config(args.config or env_config_path())
    db_path, db_source = resolve_db_path(args, cfg)

    try:
        if args.command == "doctor":
            return run_doctor(cfg, db_path, db_source)

        conn = connect(db_path)
        init_schema(conn)
        svc = BBService(conn)

        if args.command == "init":
            tz_name, tz_source = resolve_init_timezone(args, cfg)
            ZoneInfo(tz_name)
            plan_id = svc.init_plan(args.name, tz_name, force=args.force)
            print(f"Initialized plan {plan_id} in timezone {tz_name}")
            print(f"Timezone source: {tz_source}")
            return 0

        plan = svc.get_active_plan()
        plan_id = int(plan["id"])
        tz_name = str(plan["timezone"])

        if args.command == "next":
            idx, readings = svc.next_readings(plan_id)
            print(f"Next completion index: {idx}")
            print(format_readings(readings))
            return 0

        if args.command == "complete":
            completed_on = (
                parse_date(args.completed_on)
                if args.completed_on
                else svc.today_in_tz(tz_name)
            )
            result = svc.complete(plan_id, tz_name, completed_on, strict=args.strict)
            action = "Completed" if result.created else "Already completed"
            print(f"{action}: {result.completed_on.isoformat()}")
            _, readings = svc.next_readings(plan_id)
            print("Next up:")
            print(format_readings(readings))
            return 0

        if args.command == "uncomplete":
            completed_on = parse_date(args.completed_on)
            if not args.yes:
                confirm = input(f"Remove completion for {completed_on.isoformat()}? [y/N] ")
                if confirm.lower() != "y":
                    print("Cancelled")
                    return 0
            removed = svc.uncomplete(plan_id, completed_on, reason=args.reason)
            if not removed:
                print(f"No completion exists for {completed_on.isoformat()}")
                return 1
            print(f"Removed completion for {completed_on.isoformat()}")
            return 0

        if args.command == "status":
            idx, readings = svc.next_readings(plan_id)
            current, best = svc.streaks(plan_id, tz_name)
            last_done = svc.last_completion_date(plan_id)
            print(f"Plan: {plan['name']}")
            print(f"Timezone: {tz_name}")
            print(f"Completed days: {idx}")
            print(f"Last completion: {last_done.isoformat() if last_done else 'none'}")
            print(f"Current streak: {current}")
            print(f"Best streak: {best}")
            print("Next positions:")
            for list_number, position, total, ref in svc.next_positions(plan_id):
                print(f"  List {list_number}: {position}/{total} -> {ref}")
            print("Next reading:")
            print(format_readings(readings))
            return 0

        if args.command == "history":
            rows = svc.history(plan_id, limit=args.limit)
            for row in rows:
                backfill = " backfill" if int(row["is_backfill"]) else ""
                print(f"{row['completed_on']} idx={row['completion_index']} src={row['source']}{backfill}")
            return 0

        if args.command == "streaks":
            current, best = svc.streaks(plan_id, tz_name)
            print(f"Current streak: {current}")
            print(f"Best streak: {best}")
            return 0

        if args.command == "export":
            if args.format == "json":
                svc.export_json(plan_id, args.out)
            else:
                svc.export_csv(plan_id, args.out)
            print(f"Exported to {args.out}")
            return 0

        if args.command == "import":
            result = svc.import_json(
                plan_id,
                args.in_path,
                dry_run=args.dry_run,
                strict=args.strict,
            )
            mode = "Dry-run import" if args.dry_run else "Import"
            print(
                f"{mode} complete: inserted_active={result['inserted_active']} "
                f"inserted_deleted={result['inserted_deleted']} skipped={result['skipped']} "
                f"(active_dupe={result['skipped_active_duplicates']} "
                f"deleted_dupe={result['skipped_deleted_duplicates']})"
            )
            return 0

        if args.command == "backup":
            backup_dir, _ = resolve_backup_dir(args, cfg)
            out = svc.backup(plan_id, backup_dir)
            print(f"Backup written: {out}")
            return 0

        raise RuntimeError(f"Unhandled command: {args.command}")
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
