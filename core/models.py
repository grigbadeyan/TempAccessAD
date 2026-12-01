"""Data models and SQLite persistence for access records"""

from __future__ import annotations
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import functools
import logging
import os
import shutil
import threading
import time

from core.config import BASE_DIR, LOCAL_DIR

# ── Active database path ────────────────────────────────────────────────────
# The DB is no longer tied to the app folder. It is chosen at startup by the
# database picker (KeePass-style) and set via set_db_path().
DB_FILE: Optional[Path] = None
_initialised: set[str] = set()
_local = threading.local()       # one persistent connection per thread
log = logging.getLogger("adgm")

APP_MARKER = "ADGroupManager"   # internal DB marker — kept from the old name on purpose
SCHEMA_VERSION = "2"


class DatabaseUnavailable(Exception):
    """Raised when the network DB cannot be reached after several retries."""


class EditConflict(Exception):
    """Another admin changed (or deleted) the record since it was loaded."""


# Automation modes (stored in record_options.automation)
AUTOMATION_LABELS = {
    "manual":      "Manual grant / manual remove",
    "auto":        "Auto grant + auto remove",
    "auto_grant":  "Auto grant / manual remove",
    "auto_remove": "Manual grant / auto remove",
}
AUTOMATION_SHORT = {"auto": "Auto", "auto_grant": "Auto grant",
                    "auto_remove": "Auto remove"}
AUTO_GRANT_MODES = ("auto", "auto_grant")     # the app grants
AUTO_REMOVE_MODES = ("auto", "auto_remove")   # the app removes
WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ── Schema ──────────────────────────────────────────────────────────────────
_DDL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS records (
    id           TEXT PRIMARY KEY,
    username     TEXT NOT NULL,
    display_name TEXT NOT NULL,
    jira_ticket  TEXT NOT NULL DEFAULT '',
    group_name   TEXT NOT NULL DEFAULT '',
    start_date   TEXT NOT NULL DEFAULT '',
    end_date     TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',
    created_at   TEXT NOT NULL DEFAULT '',
    removed_at   TEXT NOT NULL DEFAULT '',
    notes        TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id   TEXT NOT NULL,
    username    TEXT NOT NULL,
    display_name TEXT NOT NULL,
    group_name  TEXT NOT NULL,
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    performed_by TEXT NOT NULL DEFAULT '',
    ts          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hidden_columns (
    col_id TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS record_options (
    record_id  TEXT PRIMARY KEY,
    automation TEXT NOT NULL DEFAULT 'manual',
    weekdays   TEXT NOT NULL DEFAULT '',
    user_guid  TEXT NOT NULL DEFAULT '',
    grant_time  TEXT NOT NULL DEFAULT '',
    remove_time TEXT NOT NULL DEFAULT ''
);
"""

# Errors worth retrying: network hiccup, share briefly gone, another user
# holding the write lock.
_RETRYABLE = ("locked", "busy", "disk i/o", "unable to open", "readonly",
              "network", "i/o error")
_RETRIES = 4
_RETRY_DELAY = 0.75   # seconds, doubled each attempt


def _is_retryable(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(k in msg for k in _RETRYABLE)


def _raw_connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # IMPORTANT: WAL mode does NOT work on network shares (it needs shared
    # memory between processes) and is the most likely cause of the random
    # crashes / "database disk image is malformed" errors. Use a classic
    # rollback journal instead.
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
    except sqlite3.OperationalError:
        pass  # another client still has it open in WAL; it will switch later
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA foreign_keys=ON")
    # Keep up to ~16 MB of pages in memory. With a persistent connection the
    # cache survives between queries, so repeated reads don't go back over the
    # network unless another PC changed the file.
    conn.execute("PRAGMA cache_size=-16000")
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_DDL)
    # record_options created by early builds lacks the time columns — add them
    cols = {r[1] for r in conn.execute("PRAGMA table_info(record_options)")}
    for col in ("grant_time", "remove_time"):
        if col not in cols:
            conn.execute(f"ALTER TABLE record_options ADD COLUMN {col} "
                         "TEXT NOT NULL DEFAULT ''")
    # Only write when something is missing — an unconditional write on every
    # startup costs a lock + journal file + fsync on the share.
    have = dict(conn.execute("SELECT key, value FROM meta "
                             "WHERE key IN ('app','schema')").fetchall())
    if have.get("app") != APP_MARKER:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('app', ?)",
                     (APP_MARKER,))
    if have.get("schema") != SCHEMA_VERSION:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema', ?)",
                     (SCHEMA_VERSION,))
    conn.commit()


def _drop_conn() -> None:
    c = getattr(_local, "conn", None)
    _local.conn = None
    _local.path = None
    if c is not None:
        try:
            c.close()
        except Exception:
            pass


def _get_conn() -> sqlite3.Connection:
    """Reuse this thread's open connection. Opening a file on a network share
    costs several round trips (open, lock negotiation, header + schema read),
    so doing it once per thread instead of once per query is a big speed-up."""
    key = str(DB_FILE)
    c = getattr(_local, "conn", None)
    if c is not None and getattr(_local, "path", None) == key:
        return c
    _drop_conn()
    c = _raw_connect(DB_FILE)
    if key not in _initialised:          # run DDL once per session, not per query
        _init_schema(c)
        _initialised.add(key)
    _local.conn = c
    _local.path = key
    return c


def close_connection() -> None:
    """Close this thread's connection (on DB switch / app exit)."""
    _drop_conn()


@contextmanager
def _db():
    if DB_FILE is None:
        raise DatabaseUnavailable("No database is open.")
    last = None
    delay = _RETRY_DELAY
    conn = None
    for attempt in range(_RETRIES):
        try:
            conn = _get_conn()
            break
        except sqlite3.OperationalError as e:
            last = e
            conn = None
            _drop_conn()
            if not _is_retryable(e) or attempt == _RETRIES - 1:
                break
            time.sleep(delay)
            delay *= 2
    if conn is None:
        raise DatabaseUnavailable(
            f"Cannot reach the database:\n{DB_FILE}\n\n{last}")
    try:
        yield conn
        conn.commit()
    except sqlite3.Error:
        try: conn.rollback()
        except Exception: pass
        _drop_conn()          # connection may be broken (share dropped) — reopen next time
        raise
    except Exception:
        try: conn.rollback()
        except Exception: pass
        raise


def _retry(fn):
    """Re-run a whole DB operation if the share drops mid-transaction.
    Each operation runs in one transaction, so a failed attempt is rolled back
    and retrying cannot create duplicates."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        delay = _RETRY_DELAY
        for attempt in range(_RETRIES):
            try:
                return fn(*args, **kwargs)
            except sqlite3.OperationalError as e:
                if not _is_retryable(e) or attempt == _RETRIES - 1:
                    raise DatabaseUnavailable(
                        f"Database error on {DB_FILE}:\n{e}") from e
                time.sleep(delay)
                delay *= 2
    return wrapper


# ── Opening / creating a database (used by the startup picker) ──────────────

def validate_db(path: str | Path, full: bool = False) -> tuple[bool, str]:
    """Check that `path` is a reachable TempAccess AD database.
    `full=True` also runs an integrity check, which reads the WHOLE file —
    slow over the network, so opening uses the quick version and the full
    check runs in the background / from the Check & Repair button."""
    path = Path(path)
    if not path.exists():
        return False, f"File not found:\n{path}"
    try:
        # Plain read-only connection: no journal-mode change here, so the check
        # can't wait on a lock held by another user (conversion happens later).
        conn = sqlite3.connect(str(path), timeout=5)
        try:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "records" not in tables:
                return False, ("This file is not an TempAccess AD database "
                               "(no 'records' table).")
            if full:
                ok = conn.execute("PRAGMA quick_check").fetchone()[0]
                if ok != "ok":
                    return False, f"Database integrity check failed:\n{ok}"
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        return False, f"Cannot open database:\n{e}"
    return True, ""


def repair_db(path: str | Path) -> tuple[Path, str]:
    """Rebuild a damaged database into a fresh file.

    Rows are read with NOT INDEXED (so broken indexes are ignored) and copied
    into a brand-new file with a clean schema. Duplicate record IDs are
    collapsed (the most recently written row wins). The damaged original is
    kept next to it as  <name>.corrupt-YYYYMMDD-HHMMSS.db.
    Returns (backup_path, summary)."""
    path = Path(path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    tmp = path.with_name(f"{path.stem}.repairing-{stamp}.db")
    bad = path.with_name(f"{path.stem}.corrupt-{stamp}{path.suffix}")

    src = sqlite3.connect(str(path), timeout=10)
    src.row_factory = sqlite3.Row
    dst = sqlite3.connect(str(tmp))
    dst.row_factory = sqlite3.Row
    counts = {}
    try:
        dst.execute("PRAGMA journal_mode=DELETE")
        _init_schema(dst)
        tables = {r[0] for r in src.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ("records", "audit_log", "hidden_columns", "meta"):
            if table not in tables:
                continue
            dst_cols = [r[1] for r in dst.execute(f"PRAGMA table_info({table})")]
            src_cols = [r[1] for r in src.execute(f"PRAGMA table_info({table})")]
            cols = [c for c in dst_cols if c in src_cols]
            col_sql = ",".join(cols)
            ph = ",".join("?" * len(cols))
            n = 0
            # ORDER BY rowid so for duplicate IDs the newest row is kept
            for row in src.execute(
                    f"SELECT {col_sql} FROM {table} NOT INDEXED ORDER BY rowid"):
                verb = "INSERT OR IGNORE" if table == "meta" else "INSERT OR REPLACE"
                dst.execute(f"{verb} INTO {table} ({col_sql}) VALUES ({ph})",
                            tuple(row))
                n += 1
            counts[table] = (n, dst.execute(
                f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        dst.commit()
        chk = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if chk != "ok":
            raise RuntimeError(f"Rebuilt file still fails integrity check: {chk}")
    except Exception:
        dst.close(); src.close()
        try: tmp.unlink()
        except Exception: pass
        raise
    dst.close(); src.close()

    # Swap files: original -> .corrupt-..., rebuilt -> original name
    try:
        os.replace(path, bad)
    except OSError as e:
        try: tmp.unlink()
        except Exception: pass
        raise RuntimeError(
            f"Could not rename the damaged file — is someone else still using it?\n"
            f"Close TempAccess AD on all PCs and try again.\n\n{e}")
    for ext in ("-wal", "-shm", "-journal"):            # leftovers of the old file
        side = Path(str(path) + ext)
        if side.exists():
            try: os.replace(side, Path(str(bad) + ext))
            except Exception: pass
    os.replace(tmp, path)

    lines = []
    for t, (read, kept) in counts.items():
        extra = f"  ({read - kept} duplicate(s) merged)" if read != kept else ""
        lines.append(f"  {t}: {kept} rows{extra}")
    return bad, "\n".join(lines)


def create_db(path: str | Path) -> None:
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"File already exists:\n{path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = _raw_connect(path)
    try:
        _init_schema(conn)
    finally:
        conn.close()


def set_db_path(path: str | Path) -> None:
    global DB_FILE
    _drop_conn()
    DB_FILE = Path(path)


def integrity_check() -> str:
    """Full check of the open DB on a separate connection. Returns 'ok' or
    the first problem found."""
    if DB_FILE is None:
        return "ok"
    conn = sqlite3.connect(str(DB_FILE), timeout=15)
    try:
        return conn.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        conn.close()


def compact() -> tuple[int, int]:
    """VACUUM: rewrite the file without free space. Needs everyone else to have
    the app closed. Returns (size_before, size_after) in bytes."""
    before = DB_FILE.stat().st_size
    _drop_conn()
    conn = _raw_connect(DB_FILE)
    try:
        conn.execute("VACUUM")
    finally:
        conn.close()
    return before, DB_FILE.stat().st_size


def current_db_path() -> Optional[Path]:
    return DB_FILE


def backup_locally(keep: int = 14) -> Optional[Path]:
    """Once a day, copy the network DB to local disk using SQLite's online
    backup API (consistent even while others are writing)."""
    if DB_FILE is None:
        return None
    try:
        bdir = LOCAL_DIR / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        stem = DB_FILE.stem
        target = bdir / f"{stem}_{date.today():%Y%m%d}.db"
        if target.exists():
            return target
        tmp = target.with_suffix(".partial")
        src = sqlite3.connect(str(DB_FILE), timeout=15)
        dst = sqlite3.connect(str(tmp))
        try:
            # copy in small steps with pauses so other admins' saves are not
            # held up behind one long read lock
            src.backup(dst, pages=256, sleep=0.05)
        finally:
            dst.close()
            src.close()
        os.replace(tmp, target)
        old = sorted(bdir.glob(f"{stem}_*.db"))
        for f in old[:-keep]:
            try: f.unlink()
            except Exception: pass
        return target
    except Exception as e:
        log.warning("Local backup failed: %s", e)
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  AccessRecord dataclass
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class AccessRecord:
    id:           str
    username:     str
    display_name: str
    jira_ticket:  str
    group_name:   str
    start_date:   str
    end_date:     str
    status:       str = "pending"
    created_at:   str = ""
    removed_at:   str = ""
    notes:        str = ""
    # ── stored in record_options (side table), not in `records` ──
    automation:   str = "manual"
    weekdays:     str = ""        # "0,1,2,3,4" = Mon–Fri; "" = every day
    user_guid:    str = ""        # AD objectGUID, survives username renames
    grant_time:   str = ""        # "HH:MM" — auto grant not before this time
    remove_time:  str = ""        # "HH:MM" — auto remove at this time on the end date

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat(timespec="seconds")
        if not self.id:
            self.id = str(uuid.uuid4())

    @property
    def start(self) -> date:
        try:
            return date.fromisoformat(self.start_date)
        except (ValueError, TypeError):
            return date.today()

    @property
    def end(self) -> date:
        try:
            return date.fromisoformat(self.end_date)
        except (ValueError, TypeError):
            return date(9999, 12, 31)

    @property
    def duration_days(self) -> int:
        try:
            return max(1, (self.end - self.start).days + 1)
        except Exception:
            return 0

    @property
    def is_expired(self) -> bool:
        try:
            return date.today() > self.end and self.status == "active"
        except Exception:
            return False

    def row_color_tag(self) -> str:
        today = date.today()
        try:
            end = self.end
            start = self.start
        except ValueError:
            return "default"
        if self.status == "removed":
            return "removed"
        if self.status == "expired":
            return "expired"
        if self.status == "paused":
            return "pending"
        if self.status in ("pending", "pending_today"):
            return "starts_today" if start == today else "pending"
        days_left = (end - today).days
        if days_left < 0:
            return "expired"
        if days_left == 0:
            return "last_day"
        if start == today:
            return "starts_today"
        return "active"

    def display_status(self) -> str:
        today = date.today()
        try:
            end = self.end
            start = self.start
        except ValueError:
            return self.status.replace("_", " ").capitalize()
        if self.status == "removed":
            return "Removed"
        if self.status == "expired":
            return "Expired"
        if self.status == "pending_today":
            return "Pending / Starts Today"
        if self.status == "pending":
            return "Pending"
        if self.status == "paused":
            return "Paused (off-day)"
        days_left = (end - today).days
        if days_left < 0:
            return "Active / Expired"
        if days_left == 0:
            return "Active / Last Day ‼"
        if start == today:
            return "Active / Started Today"
        return "Active"

    def to_dict(self) -> dict:
        return {
            "id": self.id, "username": self.username,
            "display_name": self.display_name, "jira_ticket": self.jira_ticket,
            "group_name": self.group_name, "start_date": self.start_date,
            "end_date": self.end_date, "status": self.status,
            "created_at": self.created_at, "removed_at": self.removed_at,
            "notes": self.notes,
        }

    @property
    def weekday_set(self) -> set[int]:
        try:
            return {int(x) for x in self.weekdays.split(",") if x.strip() != ""}
        except ValueError:
            return set()

    @property
    def is_recurring(self) -> bool:
        if self.automation == "auto_remove":
            return False          # weekdays need automatic grant
        ws = self.weekday_set
        return bool(ws) and len(ws) < 7

    def scheduled_on(self, d: date) -> bool:
        """True if access should be in place on day `d`."""
        if not (self.start <= d <= self.end):
            return False
        return (not self.is_recurring) or d.weekday() in self.weekday_set

    def schedule_text(self) -> str:
        if not self.is_recurring:
            return ""
        return ",".join(WEEKDAY_NAMES[i] for i in sorted(self.weekday_set))

    def options_dict(self) -> dict:
        return {"record_id": self.id, "automation": self.automation or "manual",
                "weekdays": self.weekdays or "", "user_guid": self.user_guid or "",
                "grant_time": self.grant_time or "", "remove_time": self.remove_time or ""}

    def times_text(self) -> str:
        g = self.grant_time if self.automation in AUTO_GRANT_MODES else ""
        r = self.remove_time if self.automation in AUTO_REMOVE_MODES else ""
        if g and r:
            return f"{g}–{r}"
        if g:
            return f"from {g}"
        if r:
            return f"until {r}"
        return ""

    @classmethod
    def from_row(cls, row) -> "AccessRecord":
        keys = set(row.keys())
        r = cls(**{k: (row[k] if row[k] is not None else "")
                   for k in keys if k in _ALL_FIELDS})
        r._orig = r.to_dict()          # snapshot for edit-conflict detection
        return r

    @classmethod
    def from_dict(cls, d: dict) -> "AccessRecord":
        return cls(**{k: v for k, v in d.items() if k in _ALL_FIELDS})


_DB_FIELDS = ("id", "username", "display_name", "jira_ticket", "group_name",
              "start_date", "end_date", "status", "created_at", "removed_at", "notes")
_ALL_FIELDS = set(_DB_FIELDS) | {"automation", "weekdays", "user_guid",
                                  "grant_time", "remove_time"}


def parse_hhmm(v: str):
    """'9:05' / '09:05' -> datetime.time, '' -> None, invalid -> ValueError."""
    from datetime import time as _t
    v = (v or "").strip()
    if not v:
        return None
    h, _, m = v.partition(":")
    return _t(int(h), int(m or 0))


# ══════════════════════════════════════════════════════════════════════════════
#  DB operations — Records
# ══════════════════════════════════════════════════════════════════════════════

@_retry
def load_records() -> list[AccessRecord]:
    _migrate_from_json_if_needed()
    with _db() as conn:
        rows = conn.execute("""
            SELECT r.*, COALESCE(o.automation,'manual') AS automation,
                   COALESCE(o.weekdays,'') AS weekdays,
                   COALESCE(o.user_guid,'') AS user_guid,
                   COALESCE(o.grant_time,'') AS grant_time,
                   COALESCE(o.remove_time,'') AS remove_time
            FROM records r LEFT JOIN record_options o ON o.record_id = r.id
            ORDER BY r.created_at DESC
        """).fetchall()
    return [AccessRecord.from_row(r) for r in rows]


@_retry
def get_record(record_id: str) -> Optional[AccessRecord]:
    """Fresh copy of one record straight from the DB."""
    with _db() as conn:
        row = conn.execute("""
            SELECT r.*, COALESCE(o.automation,'manual') AS automation,
                   COALESCE(o.weekdays,'') AS weekdays,
                   COALESCE(o.user_guid,'') AS user_guid,
                   COALESCE(o.grant_time,'') AS grant_time,
                   COALESCE(o.remove_time,'') AS remove_time
            FROM records r LEFT JOIN record_options o ON o.record_id = r.id
            WHERE r.id=?""", (record_id,)).fetchone()
    return AccessRecord.from_row(row) if row else None


def _save_in(conn, r: AccessRecord, performed_by: str, action: str,
             force: bool, detail: str, begin: bool = True) -> None:
    if begin:
        conn.execute("BEGIN IMMEDIATE")      # lock before reading → no race
    existing = conn.execute(
        "SELECT * FROM records WHERE id=?", (r.id,)
    ).fetchone()
    old_status = existing["status"] if existing else None
    orig = getattr(r, "_orig", None)
    if not force and orig is not None:
        if existing is None:
            raise EditConflict(
                f"The record for {r.display_name} was deleted by another admin.")
        current = {k: existing[k] for k in _DB_FIELDS}
        if current != orig:
            changed = [k for k in _DB_FIELDS if current[k] != orig.get(k)]
            raise EditConflict(
                f"{r.display_name} / {r.group_name} was changed by another admin "
                f"while you were editing ({', '.join(changed)}).")

    conn.execute("""
        INSERT INTO records
            (id,username,display_name,jira_ticket,group_name,
             start_date,end_date,status,created_at,removed_at,notes)
        VALUES
            (:id,:username,:display_name,:jira_ticket,:group_name,
             :start_date,:end_date,:status,:created_at,:removed_at,:notes)
        ON CONFLICT(id) DO UPDATE SET
            username=excluded.username,
            display_name=excluded.display_name,
            jira_ticket=excluded.jira_ticket,
            group_name=excluded.group_name,
            start_date=excluded.start_date,
            end_date=excluded.end_date,
            status=excluded.status,
            removed_at=excluded.removed_at,
            notes=excluded.notes
    """, r.to_dict())
    conn.execute("""
        INSERT INTO record_options
            (record_id, automation, weekdays, user_guid, grant_time, remove_time)
        VALUES (:record_id, :automation, :weekdays, :user_guid,
                :grant_time, :remove_time)
        ON CONFLICT(record_id) DO UPDATE SET
            automation=excluded.automation, weekdays=excluded.weekdays,
            user_guid=excluded.user_guid, grant_time=excluded.grant_time,
            remove_time=excluded.remove_time
    """, r.options_dict())

    # Auto-audit
    parts = []
    if old_status is None:
        parts.append("Record created")
    elif old_status != r.status:
        parts.append(f"Status changed: {old_status} → {r.status}")
    if existing is not None and existing["username"] != r.username:
        parts.append(f"Username changed: {existing['username']} → {r.username}")
    if detail:
        parts.append(detail)
    detail = "; ".join(parts) or "Record updated"

    conn.execute("""
        INSERT INTO audit_log
            (record_id,username,display_name,group_name,action,detail,performed_by,ts)
        VALUES (?,?,?,?,?,?,?,?)
    """, (r.id, r.username, r.display_name, r.group_name,
          action or "update", detail, performed_by,
          datetime.now().isoformat(timespec="seconds")))
    r._orig = r.to_dict()


@_retry
def save_record(r: AccessRecord, performed_by: str = "", action: str = "",
                force: bool = False, detail: str = "") -> None:
    """Upsert one record. Unless `force`, refuses (EditConflict) when another
    admin changed or deleted the row since this copy was loaded."""
    with _db() as conn:
        _save_in(conn, r, performed_by, action, force, detail)


@_retry
def save_many(records: list, performed_by: str = "") -> list:
    """Save several records in ONE transaction (one lock + one journal write on
    the share instead of one per record). Records that hit an edit conflict
    are skipped and returned."""
    skipped = []
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for r in records:
            conn.execute("SAVEPOINT one")
            try:
                _save_in(conn, r, performed_by, "", False, "", begin=False)
                conn.execute("RELEASE one")
            except EditConflict:
                conn.execute("ROLLBACK TO one")
                conn.execute("RELEASE one")
                skipped.append(r)
    return skipped


@_retry
def save_records(records: list[AccessRecord]) -> None:
    with _db() as conn:
        conn.execute("DELETE FROM records")
        conn.executemany("""
            INSERT INTO records
                (id,username,display_name,jira_ticket,group_name,
                 start_date,end_date,status,created_at,removed_at,notes)
            VALUES
                (:id,:username,:display_name,:jira_ticket,:group_name,
                 :start_date,:end_date,:status,:created_at,:removed_at,:notes)
        """, [r.to_dict() for r in records])


@_retry
def delete_record(record_id: str, performed_by: str = "") -> None:
    with _db() as conn:
        row = conn.execute(
            "SELECT username,display_name,group_name FROM records WHERE id=?",
            (record_id,)
        ).fetchone()
        conn.execute("DELETE FROM records WHERE id=?", (record_id,))
        conn.execute("DELETE FROM record_options WHERE record_id=?", (record_id,))
        if row:
            conn.execute("""
                INSERT INTO audit_log
                    (record_id,username,display_name,group_name,action,detail,performed_by,ts)
                VALUES (?,?,?,?,?,?,?,?)
            """, (record_id, row["username"], row["display_name"], row["group_name"],
                  "delete", "Record deleted", performed_by,
                  datetime.now().isoformat(timespec="seconds")))


# ══════════════════════════════════════════════════════════════════════════════
#  DB operations — Audit Log
# ══════════════════════════════════════════════════════════════════════════════

@_retry
def log_action(record_id: str, username: str, display_name: str,
               group_name: str, action: str, detail: str = "",
               performed_by: str = "") -> None:
    with _db() as conn:
        conn.execute("""
            INSERT INTO audit_log
                (record_id,username,display_name,group_name,action,detail,performed_by,ts)
            VALUES (?,?,?,?,?,?,?,?)
        """, (record_id, username, display_name, group_name, action, detail,
              performed_by, datetime.now().isoformat(timespec="seconds")))


@_retry
def get_audit_log(record_id: str = None, limit: int = 200) -> list[dict]:
    with _db() as conn:
        if record_id:
            rows = conn.execute("""
                SELECT * FROM audit_log WHERE record_id=?
                ORDER BY ts DESC LIMIT ?
            """, (record_id, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT * FROM audit_log ORDER BY ts DESC LIMIT ?
            """, (limit,)).fetchall()
    return [dict(r) for r in rows]


# ══════════════════════════════════════════════════════════════════════════════
#  Meta key/value, cross-PC locks, app version gate
# ══════════════════════════════════════════════════════════════════════════════

@_retry
def meta_get(key: str, default: str = "") -> str:
    with _db() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


@_retry
def meta_set(key: str, value: str) -> None:
    with _db() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (key, value))


@_retry
def try_acquire_lock(name: str, owner: str, ttl_seconds: int = 180) -> bool:
    """Lease-style lock shared by all PCs using this DB. Holder renews it each
    run; if a PC dies, the lease expires after `ttl_seconds`."""
    now = datetime.now()
    key = f"lock:{name}"
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        if row and row["value"]:
            holder, _, ts = row["value"].rpartition("|")
            try:
                age = (now - datetime.fromisoformat(ts)).total_seconds()
            except ValueError:
                age = ttl_seconds + 1
            if holder != owner and 0 <= age < ttl_seconds:
                return False
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (key, f"{owner}|{now.isoformat(timespec='seconds')}"))
    return True


@_retry
def lock_holder(name: str) -> str:
    v = meta_get(f"lock:{name}")
    return v.rpartition("|")[0] if v else ""


@_retry
def claim_once(key: str, value: str) -> bool:
    """Atomically set meta[key]=value if it isn't already. Used so a daily job
    (e.g. the expiry e-mail) runs on exactly one PC per day."""
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        if row and row["value"] == value:
            return False
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (key, value))
    return True


def _vtuple(v: str) -> tuple:
    out = []
    for p in (v or "0").split("."):
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    return tuple(out)


@_retry
def check_app_version(app_version: str) -> tuple[bool, str]:
    """(Stored under 'app_version_lock'; the old 'min_app_version' key from the
    pre-1.0 numbering is ignored.) Refuse to run if this DB requires a newer app; otherwise raise the DB's
    minimum to this version so older copies are locked out from now on.
    Returns (ok, required_version)."""
    with _db() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='app_version_lock'").fetchone()
        required = row["value"] if row else "0"
        if _vtuple(app_version) < _vtuple(required):
            return False, required
        if _vtuple(app_version) == _vtuple(required):
            return True, required            # common case: no write needed
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM meta WHERE key='app_version_lock'").fetchone()
        required = row["value"] if row else "0"
        if _vtuple(app_version) > _vtuple(required):
            conn.execute("INSERT OR REPLACE INTO meta (key, value) "
                         "VALUES ('app_version_lock', ?)", (app_version,))
    return True, required


@_retry
def rename_username(old: str, new: str, display_name: str = "",
                    performed_by: str = "") -> int:
    """Change a username on every record (any status). Returns count."""
    ts = datetime.now().isoformat(timespec="seconds")
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "SELECT id, display_name, group_name FROM records "
            "WHERE lower(username)=lower(?)", (old,)).fetchall()
        for row in rows:
            dn = display_name or row["display_name"]
            conn.execute("UPDATE records SET username=?, display_name=? WHERE id=?",
                         (new, dn, row["id"]))
            conn.execute("""
                INSERT INTO audit_log
                    (record_id,username,display_name,group_name,action,detail,performed_by,ts)
                VALUES (?,?,?,?,?,?,?,?)
            """, (row["id"], new, dn, row["group_name"], "rename",
                  f"Username changed: {old} → {new}", performed_by, ts))
    return len(rows)


# ══════════════════════════════════════════════════════════════════════════════
#  DB operations — Hidden Columns
# ══════════════════════════════════════════════════════════════════════════════

@_retry
def get_hidden_columns() -> set[str]:
    with _db() as conn:
        rows = conn.execute("SELECT col_id FROM hidden_columns").fetchall()
    return {r["col_id"] for r in rows}


@_retry
def set_column_hidden(col_id: str, hidden: bool) -> None:
    with _db() as conn:
        if hidden:
            conn.execute(
                "INSERT OR IGNORE INTO hidden_columns (col_id) VALUES (?)",
                (col_id,))
        else:
            conn.execute("DELETE FROM hidden_columns WHERE col_id=?", (col_id,))


# ══════════════════════════════════════════════════════════════════════════════
#  Migration from old JSON file
# ══════════════════════════════════════════════════════════════════════════════

def _migrate_from_json_if_needed() -> None:
    import json, os, stat as _stat
    if DB_FILE is None:
        return
    json_path = DB_FILE.parent / "records.json"
    if not json_path.exists():
        return
    with _db() as conn:
        count = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        if count > 0:
            return
        try:
            try:
                current = _stat.S_IMODE(os.stat(json_path).st_mode)
                os.chmod(json_path, current | _stat.S_IWRITE)
            except Exception:
                pass
            with open(json_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            records = [AccessRecord.from_dict(r) for r in raw]
            conn.executemany("""
                INSERT OR IGNORE INTO records
                    (id,username,display_name,jira_ticket,group_name,
                     start_date,end_date,status,created_at,removed_at,notes)
                VALUES
                    (:id,:username,:display_name,:jira_ticket,:group_name,
                     :start_date,:end_date,:status,:created_at,:removed_at,:notes)
            """, [r.to_dict() for r in records])
            print(f"[Migration] Imported {len(records)} records from records.json → DB")
        except Exception as e:
            print(f"[Migration] Failed: {e}")
