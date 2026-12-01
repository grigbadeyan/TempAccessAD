"""Automatic grant / remove for records whose automation is not 'manual'.

Runs every minute on every PC, but only the PC holding the shared
"scheduler" lease (a row in the DB's meta table) actually does anything, so
two admins never grant/remove the same access twice. If that PC closes the
app, another PC takes over within ~3 minutes.

Rules per record (automation = "auto" | "auto_grant"):
  * scheduled today (inside start..end, and on a chosen weekday if the record
    is recurring) and not in AD yet (pending / pending_today / paused)
        -> GRANT
  * automation "auto" only:
      - active / expired / paused and today is after the end date -> REMOVE
      - active, recurring, today is NOT a chosen weekday            -> PAUSE
        (removed from AD, status "paused", re-granted on the next chosen day)
  * automation "auto_remove": never grants (an admin clicks Grant); removed
    after the End Date, or on it at remove_time.
  * automation "auto_grant": never removes — expired records wait for a
    manual Remove, exactly like manual records.

Times (optional, "HH:MM", checked every minute):
  * grant_time  — auto grant happens on the start date (or each chosen weekday)
                  not before this time.
  * remove_time — "auto" only: removal happens ON the end date at this time
                  (instead of after the end date). For recurring records it is
                  the daily end of the window: paused at this time each day.
"""

from __future__ import annotations
import getpass
import socket
import time
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime

from core import models
from services import access_ops
LOCK_NAME = "scheduler"
_RETRY_AFTER_FAIL = 30 * 60      # seconds before retrying a record that failed


def owner_id() -> str:
    try:
        user = getpass.getuser()
    except Exception:
        user = "?"
    return f"{socket.gethostname()}:{user}"


@dataclass
class CycleResult:
    ran: bool = False                       # False = another PC holds the lease
    done: list = field(default_factory=list)    # (action, record, note)
    failed: list = field(default_factory=list)  # (action, record, error)


_failures: dict[str, float] = {}           # record id -> time of last failure


def _t(v):
    try:
        return models.parse_hhmm(v)
    except ValueError:
        return None


def decide(r, now) -> str | None:
    """Pure decision function (unit-tested): what should happen to `r` now?
    `now` may be a datetime, or a date (treated as 12:00 that day)."""
    if r.automation not in ("auto", "auto_grant", "auto_remove"):
        return None
    if r.status == "removed":
        return None
    if not isinstance(now, datetime):
        now = datetime.combine(now, dtime(12, 0))
    today, t = now.date(), now.time()
    gt = _t(r.grant_time)
    rt = _t(r.remove_time) if r.automation in models.AUTO_REMOVE_MODES else None

    want_day = r.scheduled_on(today)
    # access window over for good: after the end date, or end date past remove time
    past_end = today > r.end or (today == r.end and rt is not None and t >= rt)
    # recurring with a remove time: today's window closed
    day_closed = r.is_recurring and rt is not None and want_day and t >= rt
    grant_ok = want_day and (gt is None or t >= gt) and not past_end and not day_closed

    if (grant_ok and r.automation in models.AUTO_GRANT_MODES
            and r.status in ("pending", "pending_today", "paused")):
        return "grant"
    if r.automation in models.AUTO_REMOVE_MODES:
        if past_end and r.status in ("active", "expired", "paused", "last_day"):
            return "remove"
        if (r.status == "active" and r.is_recurring and r.start <= today <= r.end
                and (not want_day or day_closed)):
            return "pause"
    return None


def run_cycle(records, connector, performed_by: str = "",
              today=None) -> CycleResult:
    """`today` may be a date or datetime (for tests); default = now."""
    res = CycleResult()
    if not connector or not connector.is_connected:
        return res
    if not models.try_acquire_lock(LOCK_NAME, owner_id()):
        return res
    res.ran = True
    when = today or datetime.now()
    now = time.time()
    who = f"auto ({performed_by or owner_id()})"

    for r in records:
        action = decide(r, when)
        if not action:
            continue
        if now - _failures.get(r.id, 0) < _RETRY_AFTER_FAIL:
            continue
        fresh = models.get_record(r.id)          # act on the DB's current state
        if fresh is None or decide(fresh, when) != action:
            continue
        try:
            note = access_ops.apply(connector, fresh, action)
            detail = f"Automatic {action}" + (f" — {note}" if note else "")
            models.save_record(fresh, performed_by=who, action=action,
                               force=True, detail=detail)
            res.done.append((action, fresh, note))
            _failures.pop(r.id, None)
        except Exception as e:
            _failures[r.id] = now
            res.failed.append((action, fresh, str(e)))
            try:
                models.log_action(fresh.id, fresh.username, fresh.display_name,
                                  fresh.group_name, "error",
                                  f"Automatic {action} failed: {e}", who)
            except Exception:
                pass
    return res


def expiring_soon(records, days: int, today: date | None = None) -> list:
    """Active records ending within the next `days` days (today excluded —
    those are on the 'Ending Today' panel)."""
    today = today or date.today()
    out = []
    for r in records:
        if r.status in ("active", "paused") and r.end_date:
            left = (r.end - today).days
            if 1 <= left <= days:
                out.append(r)
    return sorted(out, key=lambda r: r.end)
