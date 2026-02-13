from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
import tomllib


@dataclass
class BBConfig:
    config_path: Path
    loaded: bool
    db_path: Path | None
    timezone: str | None
    backup_dir: Path | None


def default_config_path() -> Path:
    return Path.home() / ".config" / "bb" / "config.toml"


def _as_path(value: object) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return Path(value).expanduser()


def _as_str(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def load_config(config_path: Path | None = None) -> BBConfig:
    resolved_path = (config_path or default_config_path()).expanduser()
    if not resolved_path.exists():
        return BBConfig(resolved_path, False, None, None, None)

    raw = tomllib.loads(resolved_path.read_text(encoding="utf-8"))
    section = raw.get("bb") if isinstance(raw.get("bb"), dict) else raw

    return BBConfig(
        config_path=resolved_path,
        loaded=True,
        db_path=_as_path(section.get("db_path")),
        timezone=_as_str(section.get("timezone")),
        backup_dir=_as_path(section.get("backup_dir")),
    )


def env_db_path() -> Path | None:
    value = os.environ.get("BB_DB_PATH")
    return Path(value).expanduser() if value else None


def env_config_path() -> Path | None:
    value = os.environ.get("BB_CONFIG_PATH")
    return Path(value).expanduser() if value else None
