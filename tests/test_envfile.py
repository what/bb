from __future__ import annotations

import os
from pathlib import Path

from bb.envfile import find_dotenv, load_dotenv, load_dotenv_auto


def test_load_dotenv_basic(tmp_path: Path, monkeypatch) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        """
# comment
FOO=bar
export BAZ='hello world'
QUX=\"quoted\"
""".strip(),
        encoding="utf-8",
    )

    monkeypatch.delenv("FOO", raising=False)
    monkeypatch.delenv("BAZ", raising=False)
    monkeypatch.delenv("QUX", raising=False)

    loaded = load_dotenv(env_path)
    assert loaded is True
    assert os.environ["FOO"] == "bar"
    assert os.environ["BAZ"] == "hello world"
    assert os.environ["QUX"] == "quoted"


def test_load_dotenv_no_override(tmp_path: Path, monkeypatch) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("FOO=newvalue\n", encoding="utf-8")

    monkeypatch.setenv("FOO", "keepme")
    load_dotenv(env_path, override=False)
    assert os.environ["FOO"] == "keepme"

    load_dotenv(env_path, override=True)
    assert os.environ["FOO"] == "newvalue"


def test_load_dotenv_fills_empty_env_value(tmp_path: Path, monkeypatch) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("TELEGRAM_BOT_TOKEN=from_file\n", encoding="utf-8")

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    load_dotenv(env_path, override=False)
    assert os.environ["TELEGRAM_BOT_TOKEN"] == "from_file"


def test_find_dotenv_walks_parents(tmp_path: Path) -> None:
    root = tmp_path / "root"
    child = root / "a" / "b"
    child.mkdir(parents=True)
    (root / ".env").write_text("FOO=bar\n", encoding="utf-8")
    found = find_dotenv(start=child)
    assert found == root / ".env"


def test_load_dotenv_auto_uses_explicit_env_file(tmp_path: Path, monkeypatch) -> None:
    env_path = tmp_path / "custom.env"
    env_path.write_text("AUTO_KEY=from_custom\n", encoding="utf-8")
    monkeypatch.setenv("BB_ENV_FILE", str(env_path))
    monkeypatch.delenv("AUTO_KEY", raising=False)
    assert load_dotenv_auto() is True
    assert os.environ["AUTO_KEY"] == "from_custom"
