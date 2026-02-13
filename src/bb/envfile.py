from __future__ import annotations

import os
from pathlib import Path


def _strip_wrapping_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def load_dotenv(path: Path | str = ".env", override: bool = False) -> bool:
    dotenv_path = Path(path).expanduser()
    if not dotenv_path.exists() or not dotenv_path.is_file():
        return False

    for raw in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = _strip_wrapping_quotes(value.strip())

        if override or key not in os.environ or os.environ.get(key, "") == "":
            os.environ[key] = value

    return True


def find_dotenv(start: Path | None = None, filename: str = ".env") -> Path | None:
    current = (start or Path.cwd()).expanduser().resolve()
    if current.is_file():
        current = current.parent
    for candidate_dir in [current, *current.parents]:
        candidate = candidate_dir / filename
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def load_dotenv_auto(override: bool = False) -> bool:
    explicit = os.environ.get("BB_ENV_FILE")
    if explicit:
        return load_dotenv(explicit, override=override)
    found = find_dotenv()
    if found:
        return load_dotenv(found, override=override)
    return False
