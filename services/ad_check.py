"""Check against AD: compare database records with real group membership.
Pure logic, no UI (the dialog lives in ui/dialogs.py)."""

from __future__ import annotations


# ══════════════════════════════════════════════════════════════════════════════
#  6. Check against AD (reconciliation)
# ══════════════════════════════════════════════════════════════════════════════

ISSUE_LABELS = {
    "renamed":       "Username changed in AD",
    "not_found":     "User not found in AD",
    "disabled":      "Account disabled",
    "missing":       "Active, but NOT in group",
    "still_member":  "Removed, but STILL in group",
    "group_missing": "Group not found in AD",
}


def reconcile(records: list, connector, progress=None) -> list[dict]:
    """Compare DB records with AD. Returns a list of issue dicts:
    {kind, record, user (ADUser|None), detail}. Pure logic, no UI."""
    issues = []
    relevant = [r for r in records
                if r.status in ("active", "starts_today", "last_day", "expired",
                                "removed", "paused")]
    members_cache: dict[str, set | None] = {}
    user_cache: dict[str, tuple] = {}

    for i, r in enumerate(relevant):
        if progress:
            progress(i + 1, len(relevant))
        key = (r.username.lower(), r.user_guid)
        if key not in user_cache:
            try:
                user_cache[key] = connector.resolve_user(r.username, r.user_guid)
            except Exception as e:
                user_cache[key] = (None, False)
        user, renamed = user_cache[key]

        if user is None:
            if r.status != "removed":
                issues.append({"kind": "not_found", "record": r, "user": None,
                               "detail": "No account with this username (or stored GUID)"})
            continue
        if renamed:
            issues.append({"kind": "renamed", "record": r, "user": user,
                           "detail": f"{r.username} → {user.username}"})
        if user.disabled and r.status != "removed":
            issues.append({"kind": "disabled", "record": r, "user": user,
                           "detail": "Account is disabled in AD"})

        g = r.group_name
        if g not in members_cache:
            try:
                members_cache[g] = connector.group_members(g)
            except Exception:
                members_cache[g] = None
        members = members_cache[g]
        if members is None:
            issues.append({"kind": "group_missing", "record": r, "user": user,
                           "detail": f"Group '{g}' could not be read"})
            continue
        is_member = user.dn.lower() in members
        if r.status in ("active", "starts_today", "last_day", "expired") and not is_member:
            issues.append({"kind": "missing", "record": r, "user": user,
                           "detail": "Record says access is granted, AD disagrees"})
        elif r.status in ("removed", "paused") and is_member:
            # a user may legitimately have another active record for the same group
            other_active = any(
                o is not r and o.group_name == g and
                o.username.lower() == r.username.lower() and
                o.status in ("active", "starts_today", "last_day", "expired")
                for o in records)
            if not other_active:
                issues.append({"kind": "still_member", "record": r, "user": user,
                               "detail": f"Status is {r.status} but user is a member"})
    return issues

