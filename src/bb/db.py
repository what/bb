from __future__ import annotations

import sqlite3
from pathlib import Path


def default_db_path() -> Path:
    return Path.home() / ".local" / "share" / "bb" / "plan.db"


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS plans (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            timezone TEXT NOT NULL,
            created_at TEXT NOT NULL,
            is_active INTEGER NOT NULL CHECK (is_active IN (0,1)) DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS reading_lists (
            id INTEGER PRIMARY KEY,
            plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
            list_number INTEGER NOT NULL,
            name TEXT NOT NULL,
            UNIQUE(plan_id, list_number)
        );

        CREATE TABLE IF NOT EXISTS list_entries (
            id INTEGER PRIMARY KEY,
            reading_list_id INTEGER NOT NULL REFERENCES reading_lists(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            ref TEXT NOT NULL,
            UNIQUE(reading_list_id, position)
        );

        CREATE TABLE IF NOT EXISTS progress (
            id INTEGER PRIMARY KEY,
            plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
            completed_on TEXT NOT NULL,
            completed_at_utc TEXT NOT NULL,
            completion_index INTEGER NOT NULL,
            is_backfill INTEGER NOT NULL CHECK (is_backfill IN (0,1)) DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'cli',
            created_at TEXT NOT NULL,
            deleted_at_utc TEXT,
            deleted_reason TEXT,
            deleted_by TEXT
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_progress_plan_date_active
        ON progress(plan_id, completed_on)
        WHERE deleted_at_utc IS NULL;

        CREATE TABLE IF NOT EXISTS daily_readings (
            id INTEGER PRIMARY KEY,
            progress_id INTEGER NOT NULL REFERENCES progress(id) ON DELETE CASCADE,
            list_number INTEGER NOT NULL,
            ref TEXT NOT NULL,
            UNIQUE(progress_id, list_number)
        );
        """
    )
