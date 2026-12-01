"""Settings and configuration management"""

import json
import os
import stat
import sys
from pathlib import Path


# ── Base directory ──────────────────────────────────────────────────────────
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent   # program folder (core\..)

CONFIG_FILE = BASE_DIR / "config.json"

# Per-user local folder: recent databases list, local DB backups, error log.
# %LOCALAPPDATA%\TempAccessAD on Windows, ~/.tempaccessad elsewhere.
_lad = os.environ.get("LOCALAPPDATA")
LOCAL_DIR = (Path(_lad) / "TempAccessAD") if _lad else (Path.home() / ".tempaccessad")
_OLD_LOCAL_DIR = (Path(_lad) / "ADGroupManager") if _lad else (Path.home() / ".adgroupmanager")
if not LOCAL_DIR.exists() and _OLD_LOCAL_DIR.exists():
    # renamed from "AD Group Manager": keep recent databases, backups, window state
    try:
        import shutil
        shutil.copytree(_OLD_LOCAL_DIR, LOCAL_DIR)
    except Exception:
        pass
try:
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    pass
RECENT_FILE = LOCAL_DIR / "recent_databases.json"
LOG_FILE = LOCAL_DIR / "app.log"
MAX_RECENT = 10

DEFAULT_CONFIG = {
    "ldap": {
        "server": "",
        "port": 389,
        "use_ssl": False,
        "base_dn": "",
        "user_search_base": "",
        "group_search_base": "",
    },
    "allowed_groups": [],
    "jira_base_url": "",
    "status_colors": {
        "pending":      "#DBEAFE",
        "active":       "#DCFCE7",
        "last_day":     "#FED7AA",
        "expired":      "#FECACA",
        "removed":      "#F3F4F6",
    },
    "status_fg": {
        "pending":      "#1E40AF",
        "active":       "#166534",
        "last_day":     "#9A3412",
        "expired":      "#991B1B",
        "removed":      "#6B7280",
    },
    "export_dir": str(Path.home() / "Documents"),
    "auto_refresh_minutes": 30,
    "expiry_warning_days": 3,
    "update_dir": "",
    "email": {},
}


# ── Read-only file helpers ──────────────────────────────────────────────────

def _set_readonly(path: Path) -> None:
    """Remove write permission so the file can't be edited manually."""
    try:
        current = stat.S_IMODE(os.stat(path).st_mode)
        os.chmod(path, current & ~(stat.S_IWRITE | stat.S_IWGRP | stat.S_IWOTH))
    except Exception:
        pass


def _set_writable(path: Path) -> None:
    """Temporarily grant write permission for the app to overwrite the file."""
    try:
        current = stat.S_IMODE(os.stat(path).st_mode)
        os.chmod(path, current | stat.S_IWRITE)
    except Exception:
        pass


def _write_json(path: Path, data: dict) -> None:
    """Write JSON to path, then lock it read-only immediately after."""
    if path.exists():
        _set_writable(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    _set_readonly(path)


# ── Config load / save ──────────────────────────────────────────────────────

def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            data.get("ldap", {}).pop("bind_password", None)
            data.get("ldap", {}).pop("bind_dn", None)
            return _deep_merge(DEFAULT_CONFIG, data)
        except Exception:
            pass
    return _deep_merge({}, DEFAULT_CONFIG)


def save_config(config: dict) -> None:
    to_write = _deep_merge({}, config)
    to_write.get("ldap", {}).pop("bind_password", None)
    to_write.get("ldap", {}).pop("bind_dn", None)
    _write_json(CONFIG_FILE, to_write)


def _deep_merge(base: dict, override: dict) -> dict:
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


# ── Recent databases (KeePass-style) ────────────────────────────────────────

def load_recent_dbs() -> list[str]:
    try:
        with open(RECENT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [p for p in data.get("recent", []) if isinstance(p, str)]
    except Exception:
        return []


def remember_db(path: str) -> None:
    path = str(path)
    recent = [p for p in load_recent_dbs() if os.path.normcase(p) != os.path.normcase(path)]
    recent.insert(0, path)
    try:
        with open(RECENT_FILE, "w", encoding="utf-8") as f:
            json.dump({"recent": recent[:MAX_RECENT]}, f, indent=2)
    except Exception:
        pass


def forget_db(path: str) -> None:
    recent = [p for p in load_recent_dbs() if os.path.normcase(p) != os.path.normcase(str(path))]
    try:
        with open(RECENT_FILE, "w", encoding="utf-8") as f:
            json.dump({"recent": recent}, f, indent=2)
    except Exception:
        pass


# ── Per-user UI state (window size, last tab) ───────────────────────────────
UI_STATE_FILE = LOCAL_DIR / "ui_state.json"


def load_ui_state() -> dict:
    try:
        with open(UI_STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_ui_state(state: dict) -> None:
    try:
        with open(UI_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception:
        pass
