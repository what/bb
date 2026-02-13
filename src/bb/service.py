from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .horner import generate_list_entries


@dataclass
class CompletionResult:
    created: bool
    progress_id: int
    completed_on: date


class BBService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def init_plan(self, name: str, tz_name: str, force: bool = False) -> int:
        now_utc = datetime.now(timezone.utc).isoformat()
        with self.conn:
            if force:
                self.conn.execute("DELETE FROM plans")
            row = self.conn.execute(
                "SELECT id FROM plans WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row:
                return int(row["id"])

            plan_id = self.conn.execute(
                "INSERT INTO plans(name, timezone, created_at, is_active) VALUES (?, ?, ?, 1)",
                (name, tz_name, now_utc),
            ).lastrowid
            self._seed_horner_lists(plan_id)
            return int(plan_id)

    def get_active_plan(self) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM plans WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            raise RuntimeError("No active plan. Run `bb init` first.")
        return row

    def _seed_horner_lists(self, plan_id: int) -> None:
        entries = generate_list_entries()
        for list_number, refs in entries.items():
            list_id = self.conn.execute(
                "INSERT INTO reading_lists(plan_id, list_number, name) VALUES (?, ?, ?)",
                (plan_id, list_number, f"List {list_number}"),
            ).lastrowid
            self.conn.executemany(
                "INSERT INTO list_entries(reading_list_id, position, ref) VALUES (?, ?, ?)",
                [(list_id, i + 1, ref) for i, ref in enumerate(refs)],
            )

    def _list_refs(self, plan_id: int) -> dict[int, list[str]]:
        rows = self.conn.execute(
            """
            SELECT rl.list_number, le.position, le.ref
            FROM reading_lists rl
            JOIN list_entries le ON le.reading_list_id = rl.id
            WHERE rl.plan_id = ?
            ORDER BY rl.list_number, le.position
            """,
            (plan_id,),
        ).fetchall()
        refs: dict[int, list[str]] = {}
        for row in rows:
            refs.setdefault(int(row["list_number"]), []).append(str(row["ref"]))
        return refs

    def list_lengths(self, plan_id: int) -> dict[int, int]:
        refs = self._list_refs(plan_id)
        return {list_number: len(list_refs) for list_number, list_refs in refs.items()}

    def completion_count(self, plan_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM progress WHERE plan_id = ? AND deleted_at_utc IS NULL",
            (plan_id,),
        ).fetchone()
        return int(row["c"])

    def readings_for_index(self, plan_id: int, completion_index: int) -> list[tuple[int, str]]:
        refs = self._list_refs(plan_id)
        readings: list[tuple[int, str]] = []
        for list_number in sorted(refs):
            list_refs = refs[list_number]
            pos = completion_index % len(list_refs)
            readings.append((list_number, list_refs[pos]))
        return readings

    def next_readings(self, plan_id: int) -> tuple[int, list[tuple[int, str]]]:
        next_index = self.completion_count(plan_id)
        return next_index, self.readings_for_index(plan_id, next_index)

    def _today_in_tz(self, tz_name: str) -> date:
        return datetime.now(ZoneInfo(tz_name)).date()

    def today_in_tz(self, tz_name: str) -> date:
        return self._today_in_tz(tz_name)

    def complete(
        self,
        plan_id: int,
        tz_name: str,
        completed_on: date,
        source: str = "cli",
        strict: bool = False,
    ) -> CompletionResult:
        today = self._today_in_tz(tz_name)
        if completed_on > today:
            raise ValueError("Cannot complete a future date.")

        now_utc = datetime.now(timezone.utc).isoformat()
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            existing = self.conn.execute(
                "SELECT id FROM progress WHERE plan_id = ? AND completed_on = ? AND deleted_at_utc IS NULL",
                (plan_id, completed_on.isoformat()),
            ).fetchone()
            if existing:
                if strict:
                    raise ValueError(f"Completion already exists for {completed_on.isoformat()}.")
                return CompletionResult(False, int(existing["id"]), completed_on)

            is_backfill = int(completed_on < today)
            progress_id = self.conn.execute(
                """
                INSERT INTO progress(
                    plan_id, completed_on, completed_at_utc, completion_index, is_backfill, source, created_at
                ) VALUES (?, ?, ?, 0, ?, ?, ?)
                """,
                (plan_id, completed_on.isoformat(), now_utc, is_backfill, source, now_utc),
            ).lastrowid
            self._recompute_from(plan_id, completed_on)
            return CompletionResult(True, int(progress_id), completed_on)

    def uncomplete(
        self,
        plan_id: int,
        completed_on: date,
        deleted_by: str = "cli",
        reason: str | None = None,
    ) -> bool:
        now_utc = datetime.now(timezone.utc).isoformat()
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.conn.execute(
                "SELECT id FROM progress WHERE plan_id = ? AND completed_on = ? AND deleted_at_utc IS NULL",
                (plan_id, completed_on.isoformat()),
            ).fetchone()
            if not row:
                return False
            self.conn.execute(
                """
                UPDATE progress
                SET deleted_at_utc = ?, deleted_reason = ?, deleted_by = ?
                WHERE id = ?
                """,
                (now_utc, reason, deleted_by, int(row["id"])),
            )
            self._recompute_from(plan_id, completed_on)
            return True

    def _recompute_from(self, plan_id: int, from_date: date) -> None:
        base_row = self.conn.execute(
            """
            SELECT COUNT(*) AS c
            FROM progress
            WHERE plan_id = ? AND deleted_at_utc IS NULL AND completed_on < ?
            """,
            (plan_id, from_date.isoformat()),
        ).fetchone()
        index = int(base_row["c"])

        rows = self.conn.execute(
            """
            SELECT id, completed_on
            FROM progress
            WHERE plan_id = ? AND deleted_at_utc IS NULL AND completed_on >= ?
            ORDER BY completed_on, id
            """,
            (plan_id, from_date.isoformat()),
        ).fetchall()
        for row in rows:
            progress_id = int(row["id"])
            self.conn.execute(
                "UPDATE progress SET completion_index = ? WHERE id = ?",
                (index, progress_id),
            )
            readings = self.readings_for_index(plan_id, index)
            self.conn.execute("DELETE FROM daily_readings WHERE progress_id = ?", (progress_id,))
            self.conn.executemany(
                "INSERT INTO daily_readings(progress_id, list_number, ref) VALUES (?, ?, ?)",
                [(progress_id, list_number, ref) for list_number, ref in readings],
            )
            index += 1

    def history(self, plan_id: int, limit: int = 30) -> list[sqlite3.Row]:
        return self.conn.execute(
            """
            SELECT completed_on, completion_index, is_backfill, source
            FROM progress
            WHERE plan_id = ? AND deleted_at_utc IS NULL
            ORDER BY completed_on DESC, id DESC
            LIMIT ?
            """,
            (plan_id, limit),
        ).fetchall()

    def last_completion_date(self, plan_id: int) -> date | None:
        row = self.conn.execute(
            """
            SELECT completed_on
            FROM progress
            WHERE plan_id = ? AND deleted_at_utc IS NULL
            ORDER BY completed_on DESC, id DESC
            LIMIT 1
            """,
            (plan_id,),
        ).fetchone()
        if not row:
            return None
        return date.fromisoformat(str(row["completed_on"]))

    def next_positions(self, plan_id: int) -> list[tuple[int, int, int, str]]:
        next_index, readings = self.next_readings(plan_id)
        lengths = self.list_lengths(plan_id)
        out: list[tuple[int, int, int, str]] = []
        for list_number, ref in readings:
            total = lengths[list_number]
            position = (next_index % total) + 1
            out.append((list_number, position, total, ref))
        return out

    def streaks(self, plan_id: int, tz_name: str) -> tuple[int, int]:
        rows = self.conn.execute(
            """
            SELECT completed_on
            FROM progress
            WHERE plan_id = ? AND deleted_at_utc IS NULL
            ORDER BY completed_on ASC
            """,
            (plan_id,),
        ).fetchall()
        dates = [date.fromisoformat(str(row["completed_on"])) for row in rows]
        date_set = set(dates)

        today = self._today_in_tz(tz_name)
        current = 0
        d = today
        while d in date_set:
            current += 1
            d = d - timedelta(days=1)

        best = 0
        run = 0
        prev: date | None = None
        for d in dates:
            if prev and d == prev + timedelta(days=1):
                run += 1
            else:
                run = 1
            best = max(best, run)
            prev = d
        return current, best

    def export_json(self, plan_id: int, out_path: Path) -> None:
        plan = self.conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
        list_rows = self.conn.execute(
            """
            SELECT rl.list_number, le.position, le.ref
            FROM reading_lists rl
            JOIN list_entries le ON le.reading_list_id = rl.id
            WHERE rl.plan_id = ?
            ORDER BY rl.list_number, le.position
            """,
            (plan_id,),
        ).fetchall()
        rows = self.conn.execute(
            "SELECT * FROM progress WHERE plan_id = ? ORDER BY completed_on, id", (plan_id,)
        ).fetchall()
        payload = {
            "version": 1,
            "reading_system": "horner-v1",
            "plan": dict(plan) if plan else None,
            "reading_lists": [dict(row) for row in list_rows],
            "progress": [dict(row) for row in rows],
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def import_json(
        self,
        plan_id: int,
        in_path: Path,
        dry_run: bool = False,
        strict: bool = False,
    ) -> dict[str, int]:
        payload = json.loads(in_path.read_text(encoding="utf-8"))
        if payload.get("version") != 1:
            raise ValueError("Unsupported import version. Expected version=1.")
        progress_rows = payload.get("progress")
        if not isinstance(progress_rows, list):
            raise ValueError("Invalid import payload: `progress` must be a list.")

        inserted_active = 0
        inserted_deleted = 0
        skipped = 0
        skipped_active_duplicates = 0
        skipped_deleted_duplicates = 0
        earliest_affected: date | None = None

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for row in progress_rows:
                completed_on_raw = row.get("completed_on")
                completed_at_utc = row.get("completed_at_utc")
                source = row.get("source") or "import"
                created_at = row.get("created_at") or completed_at_utc
                deleted_at_utc = row.get("deleted_at_utc")
                deleted_reason = row.get("deleted_reason")
                deleted_by = row.get("deleted_by")
                is_backfill = int(row.get("is_backfill") or 0)

                if not isinstance(completed_on_raw, str):
                    raise ValueError("Invalid import row: missing `completed_on`.")
                if not isinstance(completed_at_utc, str):
                    raise ValueError("Invalid import row: missing `completed_at_utc`.")
                if not isinstance(created_at, str):
                    raise ValueError("Invalid import row: missing `created_at`.")
                completed_on = date.fromisoformat(completed_on_raw)

                if deleted_at_utc is None:
                    existing = self.conn.execute(
                        """
                        SELECT id FROM progress
                        WHERE plan_id = ? AND completed_on = ? AND deleted_at_utc IS NULL
                        """,
                        (plan_id, completed_on.isoformat()),
                    ).fetchone()
                    if existing:
                        if strict:
                            raise ValueError(
                                f"Import conflict: active completion already exists for {completed_on.isoformat()}."
                            )
                        skipped += 1
                        skipped_active_duplicates += 1
                        continue
                    self.conn.execute(
                        """
                        INSERT INTO progress(
                            plan_id, completed_on, completed_at_utc, completion_index, is_backfill, source, created_at
                        ) VALUES (?, ?, ?, 0, ?, ?, ?)
                        """,
                        (
                            plan_id,
                            completed_on.isoformat(),
                            completed_at_utc,
                            is_backfill,
                            source,
                            created_at,
                        ),
                    )
                    inserted_active += 1
                    if earliest_affected is None or completed_on < earliest_affected:
                        earliest_affected = completed_on
                else:
                    existing_deleted = self.conn.execute(
                        """
                        SELECT id FROM progress
                        WHERE plan_id = ? AND completed_on = ? AND completed_at_utc = ? AND deleted_at_utc = ?
                        """,
                        (
                            plan_id,
                            completed_on.isoformat(),
                            completed_at_utc,
                            deleted_at_utc,
                        ),
                    ).fetchone()
                    if existing_deleted:
                        if strict:
                            raise ValueError(
                                "Import conflict: matching deleted completion already exists for "
                                f"{completed_on.isoformat()} ({completed_at_utc})."
                            )
                        skipped += 1
                        skipped_deleted_duplicates += 1
                        continue
                    self.conn.execute(
                        """
                        INSERT INTO progress(
                            plan_id, completed_on, completed_at_utc, completion_index, is_backfill, source, created_at,
                            deleted_at_utc, deleted_reason, deleted_by
                        ) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            plan_id,
                            completed_on.isoformat(),
                            completed_at_utc,
                            is_backfill,
                            source,
                            created_at,
                            deleted_at_utc,
                            deleted_reason,
                            deleted_by,
                        ),
                    )
                    inserted_deleted += 1

            if earliest_affected is not None:
                self._recompute_from(plan_id, earliest_affected)
        except Exception:
            self.conn.rollback()
            raise

        if dry_run:
            self.conn.rollback()
        else:
            self.conn.commit()

        return {
            "inserted_active": inserted_active,
            "inserted_deleted": inserted_deleted,
            "skipped": skipped,
            "skipped_active_duplicates": skipped_active_duplicates,
            "skipped_deleted_duplicates": skipped_deleted_duplicates,
        }

    def export_csv(self, plan_id: int, out_path: Path) -> None:
        rows = self.conn.execute(
            """
            SELECT completed_on, completed_at_utc, completion_index, is_backfill, source,
                   deleted_at_utc, deleted_reason, deleted_by
            FROM progress
            WHERE plan_id = ?
            ORDER BY completed_on, id
            """,
            (plan_id,),
        ).fetchall()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "completed_on",
                    "completed_at_utc",
                    "completion_index",
                    "is_backfill",
                    "source",
                    "deleted_at_utc",
                    "deleted_reason",
                    "deleted_by",
                ]
            )
            for row in rows:
                writer.writerow([row[k] for k in row.keys()])

    def backup(self, plan_id: int, backup_dir: Path) -> Path:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = backup_dir / f"bb-backup-{timestamp}.json"
        self.export_json(plan_id, out)
        return out
