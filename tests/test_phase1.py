from __future__ import annotations

from datetime import date, timedelta

from bb.db import init_schema
from bb.horner import generate_list_entries
from bb.service import BBService
import sqlite3


def make_service() -> BBService:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_schema(conn)
    svc = BBService(conn)
    svc.init_plan("Test", "UTC", force=True)
    return svc


def test_horner_totals_match_expected() -> None:
    entries = generate_list_entries()
    assert len(entries[1]) == 89
    assert len(entries[2]) == 187
    assert len(entries[3]) == 78
    assert len(entries[4]) == 65
    assert len(entries[5]) == 62
    assert len(entries[6]) == 150
    assert len(entries[7]) == 31
    assert len(entries[8]) == 249
    assert len(entries[9]) == 250
    assert len(entries[10]) == 28


def test_progression_and_wrap() -> None:
    svc = make_service()
    plan_id = int(svc.get_active_plan()["id"])

    idx, day0 = svc.next_readings(plan_id)
    assert idx == 0
    assert day0[0] == (1, "Matthew 1")
    assert day0[6] == (7, "Proverbs 1")

    start = date(2026, 1, 1)
    for i in range(31):
        svc.complete(plan_id, "UTC", start + timedelta(days=i))

    idx, day31 = svc.next_readings(plan_id)
    assert idx == 31
    # Proverbs wraps after 31 chapters
    assert day31[6] == (7, "Proverbs 1")


def test_backfill_recompute_ordering() -> None:
    svc = make_service()
    plan_id = int(svc.get_active_plan()["id"])

    svc.complete(plan_id, "UTC", date(2026, 1, 2))
    svc.complete(plan_id, "UTC", date(2026, 1, 4))

    rows = svc.history(plan_id, limit=10)
    by_date = {row["completed_on"]: row["completion_index"] for row in rows}
    assert by_date["2026-01-02"] == 0
    assert by_date["2026-01-04"] == 1

    svc.complete(plan_id, "UTC", date(2026, 1, 3))
    rows = svc.history(plan_id, limit=10)
    by_date = {row["completed_on"]: row["completion_index"] for row in rows}
    assert by_date["2026-01-02"] == 0
    assert by_date["2026-01-03"] == 1
    assert by_date["2026-01-04"] == 2


def test_uncomplete_recompute() -> None:
    svc = make_service()
    plan_id = int(svc.get_active_plan()["id"])

    svc.complete(plan_id, "UTC", date(2026, 1, 1))
    svc.complete(plan_id, "UTC", date(2026, 1, 2))
    svc.complete(plan_id, "UTC", date(2026, 1, 3))

    removed = svc.uncomplete(plan_id, date(2026, 1, 2), reason="mistake")
    assert removed is True

    rows = svc.history(plan_id, limit=10)
    by_date = {row["completed_on"]: row["completion_index"] for row in rows}
    assert "2026-01-02" not in by_date
    assert by_date["2026-01-01"] == 0
    assert by_date["2026-01-03"] == 1


def test_streaks_current_and_best() -> None:
    svc = make_service()
    plan = svc.get_active_plan()
    plan_id = int(plan["id"])
    tz_name = str(plan["timezone"])
    today = svc.today_in_tz(tz_name)

    for d in [today - timedelta(days=6), today - timedelta(days=5), today - timedelta(days=4)]:
        svc.complete(plan_id, tz_name, d)
    for d in [today - timedelta(days=1), today]:
        svc.complete(plan_id, tz_name, d)

    current, best = svc.streaks(plan_id, tz_name)
    assert current == 2
    assert best == 3


def test_export_import_and_dry_run(tmp_path) -> None:
    svc1 = make_service()
    plan1_id = int(svc1.get_active_plan()["id"])

    svc1.complete(plan1_id, "UTC", date(2026, 1, 1))
    svc1.complete(plan1_id, "UTC", date(2026, 1, 2))
    svc1.uncomplete(plan1_id, date(2026, 1, 2), reason="test")

    export_path = tmp_path / "export.json"
    svc1.export_json(plan1_id, export_path)

    svc2 = make_service()
    plan2_id = int(svc2.get_active_plan()["id"])

    dry = svc2.import_json(plan2_id, export_path, dry_run=True)
    assert dry["inserted_active"] >= 1
    assert dry["skipped"] == 0
    assert svc2.completion_count(plan2_id) == 0

    res1 = svc2.import_json(plan2_id, export_path, dry_run=False)
    assert res1["inserted_active"] >= 1
    assert res1["skipped"] == 0
    assert svc2.completion_count(plan2_id) == 1

    res2 = svc2.import_json(plan2_id, export_path, dry_run=False)
    assert res2["inserted_active"] == 0
    assert res2["skipped"] >= 1
    assert res2["skipped_active_duplicates"] >= 1
    assert svc2.completion_count(plan2_id) == 1


def test_complete_strict_duplicate_raises() -> None:
    svc = make_service()
    plan_id = int(svc.get_active_plan()["id"])
    day = date(2026, 1, 10)

    svc.complete(plan_id, "UTC", day)
    try:
        svc.complete(plan_id, "UTC", day, strict=True)
        assert False, "Expected strict duplicate complete to raise"
    except ValueError as exc:
        assert "Completion already exists" in str(exc)


def test_last_completion_and_next_positions() -> None:
    svc = make_service()
    plan_id = int(svc.get_active_plan()["id"])

    assert svc.last_completion_date(plan_id) is None

    svc.complete(plan_id, "UTC", date(2026, 1, 1))
    svc.complete(plan_id, "UTC", date(2026, 1, 2))
    assert svc.last_completion_date(plan_id) == date(2026, 1, 2)

    positions = svc.next_positions(plan_id)
    first = positions[0]
    assert first[0] == 1
    assert first[1] == 3
    assert first[2] == 89
    assert first[3] == "Matthew 3"


def test_import_strict_conflict_raises_and_rolls_back(tmp_path) -> None:
    svc1 = make_service()
    plan1_id = int(svc1.get_active_plan()["id"])
    svc1.complete(plan1_id, "UTC", date(2026, 1, 1))
    export_path = tmp_path / "strict.json"
    svc1.export_json(plan1_id, export_path)

    svc2 = make_service()
    plan2_id = int(svc2.get_active_plan()["id"])
    svc2.complete(plan2_id, "UTC", date(2026, 1, 1))
    before = svc2.completion_count(plan2_id)
    try:
        svc2.import_json(plan2_id, export_path, strict=True)
        assert False, "Expected strict import to raise on duplicate conflict"
    except ValueError as exc:
        assert "Import conflict" in str(exc)
    after = svc2.completion_count(plan2_id)
    assert before == after == 1
