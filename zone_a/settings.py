"""Shared settings for Zone A local tooling."""

from __future__ import annotations

import os
from pathlib import Path


ZONE_A_SQLITE_PATH = Path("data/zone_a.sqlite3")
ZONE_A_LOCAL_ENV_PATH = Path(".env.zone_a.local")
HERMES_HOME_ENV_PATH = Path.home() / ".hermes" / ".env"


def _load_local_env() -> dict[str, str]:
    if not ZONE_A_LOCAL_ENV_PATH.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in ZONE_A_LOCAL_ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def _load_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


LOCAL_ENV = _load_env_file(HERMES_HOME_ENV_PATH)
LOCAL_ENV.update(_load_local_env())


def _get_setting(name: str, default: str = "") -> str:
    return os.getenv(name, LOCAL_ENV.get(name, default)).strip()


DEFAULT_AGENT_MODE = _get_setting("ZONE_A_AGENT_MODE", "heuristic").lower() or "heuristic"
HERMES_API_BASE = _get_setting("ZONE_A_HERMES_API_BASE", "https://api.deepseek.com")
HERMES_API_KEY = _get_setting("ZONE_A_HERMES_API_KEY", _get_setting("DEEPSEEK_API_KEY"))
HERMES_MODEL = _get_setting("ZONE_A_HERMES_MODEL", "deepseek-chat") or "deepseek-chat"
HERMES_TIMEOUT_SECONDS = int(_get_setting("ZONE_A_HERMES_TIMEOUT_SECONDS", "45"))
ENABLE_WEB_RESEARCH = _get_setting("ZONE_A_ENABLE_WEB_RESEARCH", "true").lower() == "true"
EXA_API_KEY = _get_setting("EXA_API_KEY")
FIRECRAWL_API_KEY = _get_setting("FIRECRAWL_API_KEY")
PARALLEL_API_KEY = _get_setting("PARALLEL_API_KEY")
GITHUB_PERSONAL_ACCESS_TOKEN = _get_setting("GITHUB_PERSONAL_ACCESS_TOKEN")


def normalize_agent_mode(mode: str | None) -> str:
    if not mode:
        return DEFAULT_AGENT_MODE
    normalized = mode.strip().lower()
    return normalized if normalized in {"heuristic", "hermes"} else DEFAULT_AGENT_MODE


def hermes_is_configured() -> bool:
    return bool(HERMES_API_BASE and HERMES_API_KEY and HERMES_MODEL)
