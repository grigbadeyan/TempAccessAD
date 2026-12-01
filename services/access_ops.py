"""Grant / remove one record in AD — shared by manual actions and the scheduler.

Every operation:
  * finds the user by username, falling back to the stored objectGUID, so a
    renamed account (e.g. "a. aaaa" -> "a.aaaa") is still found, and the
    record's username is corrected automatically;
  * verifies the membership change actually happened before the record's
    status is changed.
"""

from __future__ import annotations
import time
from datetime import datetime

from services.ldap_connector import LDAPError


def _verify(connector, user_dn: str, group: str, want_member: bool,
            tries: int = 3) -> bool:
    for i in range(tries):
        try:
            if connector.is_user_in_group(user_dn, group) == want_member:
                return True
        except Exception:
            pass
        time.sleep(1 + i)
    return False


def apply(connector, r, action: str) -> str:
    """action: 'grant' | 'remove' | 'pause'.
    Mutates `r` (status, username, display_name, user_guid, removed_at).
    Returns a short human-readable note. Raises LDAPError on failure."""
    user, renamed = connector.resolve_user(r.username, r.user_guid)
    if not user:
        raise LDAPError(f"user '{r.username}' not found in AD")

    notes = []
    if renamed:
        notes.append(f"username changed in AD: {r.username} → {user.username}")
        r.username = user.username
    if user.guid:
        r.user_guid = user.guid
    if user.display_name and user.display_name != r.display_name:
        r.display_name = user.display_name

    if action == "grant":
        if user.disabled:
            notes.append("account is DISABLED in AD")
        connector.add_user_to_group(user.dn, r.group_name)
        if not _verify(connector, user.dn, r.group_name, True):
            raise LDAPError("add was accepted but membership is not visible — "
                            "check permissions on the group")
        r.status = "active"
        r.removed_at = ""
    elif action in ("remove", "pause"):
        connector.remove_user_from_group(user.dn, r.group_name)
        if not _verify(connector, user.dn, r.group_name, False):
            raise LDAPError("remove was accepted but the user is still a member — "
                            "check permissions or nested groups")
        if action == "pause":
            r.status = "paused"
        else:
            r.status = "removed"
            r.removed_at = datetime.now().isoformat(timespec="seconds")
    else:
        raise ValueError(action)
    return "; ".join(notes)
