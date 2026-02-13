from __future__ import annotations

from pathlib import Path

from bb.bot import (
    fetch_chat_ids,
    is_allowed,
    parse_id_set,
    parse_reminder_time,
    resolve_db_path,
    resolve_token,
)


def test_parse_id_set() -> None:
    assert parse_id_set(None) == set()
    assert parse_id_set("") == set()
    assert parse_id_set("1, 2,-99") == {1, 2, -99}


def test_parse_reminder_time() -> None:
    t = parse_reminder_time("07:30")
    assert t is not None
    assert t.hour == 7
    assert t.minute == 30


def test_is_allowed() -> None:
    allow = {123, 456}
    assert is_allowed(123, allow) is True
    assert is_allowed(999, allow) is False
    assert is_allowed(None, allow) is False


def test_resolve_db_path_prefers_cli(tmp_path: Path) -> None:
    cli_db = tmp_path / "cli.db"
    path = resolve_db_path(cli_db, None)
    assert path == cli_db


def test_resolve_token_from_cli() -> None:
    assert resolve_token("abc123") == "abc123"


def test_fetch_chat_ids(monkeypatch) -> None:
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def read(self) -> bytes:
            return (
                b'{\"ok\":true,\"result\":[{\"message\":{\"chat\":{\"id\":123,\"type\":\"private\",'
                b'\"first_name\":\"James\"}}},{\"message\":{\"chat\":{\"id\":-456,\"type\":\"group\",'
                b'\"title\":\"Bible Group\"}}}]}'
            )

    def fake_urlopen(url, timeout=20):  # noqa: ARG001
        return FakeResponse()

    monkeypatch.setattr("bb.bot.urlopen", fake_urlopen)
    rows = fetch_chat_ids("token", limit=25)
    assert rows == [(-456, "group", "Bible Group"), (123, "private", "James")]
