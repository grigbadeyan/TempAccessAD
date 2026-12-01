"""Optional e-mail notifications (off by default), with editable templates.

Sends through an internal SMTP relay that accepts mail without a login
(the usual setup for internal relays). Configure in Settings → Notifications
and Settings → Templates. Sending happens in a background thread; failures
are logged, never shown as crashes.

Templates use {placeholders}. Unknown placeholders are left as typed, so a
typo never breaks sending. See PLACEHOLDERS below for what each event offers.
"""

from __future__ import annotations
import logging
import re
import smtplib
import ssl
import threading
from datetime import date, datetime
from email.message import EmailMessage

log = logging.getLogger("adgm")

DEFAULTS = {
    "enabled": False,
    "smtp_server": "",
    "smtp_port": 25,
    "use_starttls": False,
    "from_addr": "",
    "to_addrs": "",            # comma / semicolon separated
    "notify_grant": True,
    "notify_remove": True,
    "notify_expiring": True,   # one digest per day, sent by one PC only
    "notify_errors": True,     # automatic grant/remove failures
    "one_per_record": False,   # grant/remove: one e-mail per record instead of a list
    "templates": {},           # overrides of DEFAULT_TEMPLATES
}

# ── Templates ───────────────────────────────────────────────────────────────

TEMPLATE_NAMES = {
    "granted": "Access granted",
    "removed": "Access removed",
    "paused":  "Access paused (recurring off-day)",
    "digest":  "Daily summary",
    "failed":  "Automatic action failed",
    "line":    "Record line (used in {records} lists)",
}

DEFAULT_TEMPLATES = {
    "line": {
        "subject": "",
        "body": "  • {display_name} ({username}) → {group}   {start} → {end}   "
                "Jira: {jira}{schedule}",
    },
    "granted": {
        "subject": "[TempAccess AD] Access granted: {count} record(s)",
        "body": "Access granted {how} on {date} {time}:\n\n{records}\n",
    },
    "removed": {
        "subject": "[TempAccess AD] Access removed: {count} record(s)",
        "body": "Access removed {how} on {date} {time}:\n\n{records}\n",
    },
    "paused": {
        "subject": "[TempAccess AD] Access paused (off-day): {count} record(s)",
        "body": "Recurring access paused {how} on {date} {time} — it will be granted "
                "again on the next chosen day:\n\n{records}\n",
    },
    "digest": {
        "subject": "[TempAccess AD] Daily access summary — {date}",
        "body": "AD group access summary for {weekday} {date}\n\n"
                "ENDING TODAY:\n{ending_today}\n\n"
                "ENDING IN THE NEXT {days} DAY(S):\n{ending_soon}\n\n"
                "EXPIRED — access still in AD, needs Remove:\n{expired}\n",
    },
    "failed": {
        "subject": "[TempAccess AD] {count} automatic action(s) FAILED",
        "body": "These automatic actions failed and will be retried in 30 minutes:\n\n"
                "{failures}\n",
    },
}

_RECORD_FIELDS = ["display_name", "username", "group", "start", "end", "jira",
                  "jira_link", "notes", "status", "automation", "schedule"]
PLACEHOLDERS = {
    "line":    _RECORD_FIELDS,
    "granted": ["count", "records", "how", "performed_by", "date", "time"]
               + ["(one e-mail per record: also) " + ", ".join(_RECORD_FIELDS)],
    "digest":  ["date", "weekday", "days", "ending_today", "ending_soon", "expired",
                "count_ending_today", "count_ending_soon", "count_expired"],
    "failed":  ["count", "failures", "date", "time"],
}
PLACEHOLDERS["removed"] = PLACEHOLDERS["paused"] = PLACEHOLDERS["granted"]

_PH = re.compile(r"\{(\w+)\}")


def render(text: str, values: dict) -> str:
    """Replace {name} with values[name]; leave unknown placeholders untouched."""
    return _PH.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values
                   else m.group(0), text or "")


def settings(config: dict) -> dict:
    s = dict(DEFAULTS)
    s.update(config.get("email", {}) or {})
    return s


def template(config: dict, name: str) -> dict:
    t = dict(DEFAULT_TEMPLATES[name])
    t.update((settings(config).get("templates") or {}).get(name, {}))
    return t


def record_values(r, config: dict) -> dict:
    from core.models import AUTOMATION_LABELS
    bits = [b for b in (r.times_text(), r.schedule_text() if r.is_recurring else "") if b]
    base = (config.get("jira_base_url") or "").strip().rstrip("/")
    return {
        "display_name": r.display_name, "username": r.username,
        "group": r.group_name, "start": r.start_date,
        "end": r.end_date or "All Time", "jira": r.jira_ticket,
        "jira_link": f"{base}/{r.jira_ticket}" if base and r.jira_ticket else r.jira_ticket,
        "notes": r.notes, "status": r.display_status(),
        "automation": AUTOMATION_LABELS.get(r.automation, r.automation),
        "schedule": f"  [{' · '.join(bits)}]" if bits else "",
    }


def _lines(config: dict, records: list) -> str:
    if not records:
        return "  (none)"
    line = template(config, "line")["body"]
    return "\n".join(render(line, record_values(r, config)) for r in records)


def _now_values() -> dict:
    n = datetime.now()
    return {"date": f"{n:%Y-%m-%d}", "time": f"{n:%H:%M}", "weekday": f"{n:%A}"}


# ── Sending ─────────────────────────────────────────────────────────────────

def _recipients(s: dict) -> list[str]:
    raw = s.get("to_addrs", "").replace(";", ",")
    return [a.strip() for a in raw.split(",") if a.strip()]


def send_now(config: dict, subject: str, body: str) -> None:
    """Blocking send — raises on failure (used by the Settings test buttons)."""
    s = settings(config)
    to = _recipients(s)
    if not s["smtp_server"] or not s["from_addr"] or not to:
        raise ValueError("SMTP server, From address and at least one recipient are required.")
    msg = EmailMessage()
    msg["Subject"] = subject.replace("\n", " ").strip()
    msg["From"] = s["from_addr"]
    msg["To"] = ", ".join(to)
    msg.set_content(body)
    with smtplib.SMTP(s["smtp_server"], int(s["smtp_port"] or 25), timeout=20) as smtp:
        if s.get("use_starttls"):
            smtp.starttls(context=ssl.create_default_context())
        smtp.send_message(msg)


def send(config: dict, subject: str, body: str) -> None:
    """Fire-and-forget send if notifications are enabled."""
    if not settings(config)["enabled"]:
        return

    def _run():
        try:
            send_now(config, subject, body)
            log.info("E-mail sent: %s", subject)
        except Exception as e:
            log.error("E-mail failed (%s): %s", subject, e)
    threading.Thread(target=_run, daemon=True, name="email").start()


# ── Building messages (also used for the Settings preview) ──────────────────

def build_access_changed(config: dict, action: str, records: list, performed_by: str,
                         automatic: bool = False) -> list[tuple[str, str]]:
    """Returns [(subject, body), ...] — one item, or one per record."""
    name = {"grant": "granted", "remove": "removed", "pause": "paused"}[action]
    t = template(config, name)
    how = "automatically" if automatic else f"by {performed_by or 'an admin'}"
    common = {"how": how, "performed_by": performed_by or "automatic", **_now_values()}
    if settings(config)["one_per_record"]:
        out = []
        for r in records:
            v = {**common, **record_values(r, config), "count": 1,
                 "records": _lines(config, [r])}
            out.append((render(t["subject"], v), render(t["body"], v)))
        return out
    v = {**common, "count": len(records), "records": _lines(config, records)}
    if len(records) == 1:                    # single record: its fields work too
        v = {**record_values(records[0], config), **v}
    return [(render(t["subject"], v), render(t["body"], v))]


def build_digest(config: dict, expiring: list, ending_today: list, expired: list,
                 days: int) -> tuple[str, str]:
    t = template(config, "digest")
    v = {**_now_values(), "days": days,
         "ending_today": _lines(config, ending_today),
         "ending_soon": _lines(config, expiring),
         "expired": _lines(config, expired),
         "count_ending_today": len(ending_today),
         "count_ending_soon": len(expiring),
         "count_expired": len(expired)}
    return render(t["subject"], v), render(t["body"], v)


def build_failed(config: dict, failures: list) -> tuple[str, str]:
    t = template(config, "failed")
    lines = [f"  • {a.upper()}  {r.display_name} ({r.username}) → {r.group_name}: {err}"
             for a, r, err in failures]
    v = {**_now_values(), "count": len(failures), "failures": "\n".join(lines)}
    return render(t["subject"], v), render(t["body"], v)


# ── Events (called by the app) ──────────────────────────────────────────────

def access_changed(config: dict, action: str, records: list, performed_by: str,
                   automatic: bool = False) -> None:
    s = settings(config)
    if not records or not s["enabled"]:
        return
    if action == "grant" and not s["notify_grant"]:
        return
    if action in ("remove", "pause") and not s["notify_remove"]:
        return
    for subject, body in build_access_changed(config, action, records,
                                              performed_by, automatic):
        send(config, subject, body)


def automation_failed(config: dict, failures: list) -> None:
    s = settings(config)
    if not failures or not s["enabled"] or not s["notify_errors"]:
        return
    send(config, *build_failed(config, failures))


def expiry_digest(config: dict, expiring: list, ending_today: list, expired: list,
                  days: int) -> None:
    send(config, *build_digest(config, expiring, ending_today, expired, days))
