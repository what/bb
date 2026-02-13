from __future__ import annotations

from pathlib import Path

from bb.config import load_config
from bb.cli import resolve_backup_dir, resolve_db_path, resolve_init_timezone


class Args:
    def __init__(self, db=None, tz=None, dir=None):
        self.db = db
        self.tz = tz
        self.dir = dir


def test_load_config_top_level(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        'db_path = "~/tmp/bb.db"\ntimezone = "America/Chicago"\nbackup_dir = "~/tmp/backups"\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_path)
    assert cfg.loaded is True
    assert str(cfg.db_path).endswith("/tmp/bb.db")
    assert cfg.timezone == "America/Chicago"
    assert str(cfg.backup_dir).endswith("/tmp/backups")


def test_load_config_bb_section(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[bb]\ndb_path = "/tmp/a.db"\ntimezone = "UTC"\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_path)
    assert cfg.loaded is True
    assert cfg.db_path == Path("/tmp/a.db")
    assert cfg.timezone == "UTC"


def test_resolve_precedence_cli_over_config(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('db_path = "/tmp/config.db"\n', encoding="utf-8")
    cfg = load_config(cfg_path)

    args = Args(db=Path("/tmp/cli.db"))
    db_path, db_source = resolve_db_path(args, cfg)
    assert db_path == Path("/tmp/cli.db")
    assert db_source == "cli"


def test_resolve_init_tz_from_config(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('timezone = "UTC"\n', encoding="utf-8")
    cfg = load_config(cfg_path)

    args = Args(tz=None)
    tz_name, tz_source = resolve_init_timezone(args, cfg)
    assert tz_name == "UTC"
    assert tz_source == "config"


def test_resolve_backup_dir_from_config(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('backup_dir = "/tmp/bb-backups"\n', encoding="utf-8")
    cfg = load_config(cfg_path)

    args = Args(dir=None)
    backup_dir, source = resolve_backup_dir(args, cfg)
    assert backup_dir == Path("/tmp/bb-backups")
    assert source == "config"
