"""LDAP / Active Directory connector"""

from __future__ import annotations
import threading
from typing import Optional
from dataclasses import dataclass, field


@dataclass
class ADUser:
    username: str
    display_name: str
    dn: str
    groups: list[str] = field(default_factory=list)
    guid: str = ""            # objectGUID — never changes, even when the user is renamed
    disabled: bool = False    # userAccountControl ACCOUNTDISABLE bit


def _esc(value: str) -> str:
    """Escape a value for use inside an LDAP search filter (RFC 4515)."""
    from ldap3.utils.conv import escape_filter_chars
    return escape_filter_chars(value or "")


_USER_ATTRS = ["sAMAccountName", "displayName", "memberOf",
               "distinguishedName", "objectGUID", "userAccountControl"]


@dataclass
class ADGroup:
    name: str
    dn: str
    display_name: str = ""


class LDAPError(Exception):
    pass


class ADConnector:
    """Wraps ldap3 for AD operations. Thread-safe."""

    def __init__(self, config: dict):
        self._cfg = config
        self._conn = None
        self._lock = threading.Lock()
        self._connected = False
        self._bound_as = ""

    @property
    def bound_as(self) -> str:
        return self._bound_as

    # ------------------------------------------------------------------ #
    #  Connection
    # ------------------------------------------------------------------ #

    def connect(self) -> None:
        try:
            import ldap3
        except ImportError:
            raise LDAPError(
                "ldap3 package not installed.\n"
                "Run:  pip install ldap3"
            )

        ldap_cfg = self._cfg["ldap"]
        server = ldap3.Server(
            ldap_cfg["server"],
            port=int(ldap_cfg["port"]),
            use_ssl=bool(ldap_cfg["use_ssl"]),
            get_info=ldap3.ALL,
        )

        # ── Windows Integrated Authentication (SSPI / Kerberos) ──────────
        # Bind as the currently logged-in Windows domain user.
        # No username or password is ever required or stored.
        #
        # ldap3 supports this via SASL GSSAPI (Kerberos) on Windows when
        # the machine is domain-joined. We try GSSAPI first, then fall back
        # to NTLM SSPI (also credential-free on a domain machine).

        conn = None
        last_error = None

        # Attempt 1 — SASL GSSAPI (Kerberos)
        try:
            conn = ldap3.Connection(
                server,
                authentication=ldap3.SASL,
                sasl_mechanism="GSSAPI",
                auto_bind=True,
            )
        except Exception as e:
            last_error = e
            conn = None

        # Attempt 2 — NTLM SSPI (domain-joined Windows, no explicit credentials)
        if conn is None:
            try:
                import ldap3.protocol.sasl.sasl  # noqa — ensure sasl is available
                conn = ldap3.Connection(
                    server,
                    authentication=ldap3.NTLM,
                    user=None,          # None = use current Windows session
                    password=None,
                    auto_bind=True,
                )
            except Exception as e:
                last_error = e
                conn = None

        # NOTE: no anonymous fallback. An anonymous bind "connects" but every
        # Grant/Remove then fails with a confusing permissions error.

        if conn is None:
            raise LDAPError(
                f"Could not bind to LDAP server '{ldap_cfg['server']}'.\n"
                f"Make sure this machine is joined to the domain.\n"
                f"Last error: {last_error}"
            )

        if not conn.bound:
            raise LDAPError(
                f"LDAP bind failed.\n"
                f"Server response: {conn.result}"
            )

        # Capture which identity was used (for display in the UI)
        try:
            who = conn.extend.standard.who_am_i() or ""
            self._bound_as = who[2:] if who.lower().startswith("u:") else who
        except Exception:
            self._bound_as = "Windows session user"

        if not self._bound_as or self._bound_as.lower() in ("", "anonymous"):
            try:
                conn.unbind()
            except Exception:
                pass
            raise LDAPError("Connected anonymously — Windows login was not used.\n"
                            "Grant/Remove would fail. Check that this PC is domain-joined.")

        with self._lock:
            self._conn = conn
            self._connected = True

    def disconnect(self) -> None:
        with self._lock:
            if self._conn:
                try:
                    self._conn.unbind()
                except Exception:
                    pass
                self._conn = None
                self._connected = False
                self._bound_as = ""

    @property
    def is_connected(self) -> bool:
        return self._connected

    # ------------------------------------------------------------------ #
    #  User search
    # ------------------------------------------------------------------ #

    def _user_search(self, search_filter: str, limit: int) -> list[ADUser]:
        self._ensure_connected()
        import ldap3
        base = self._cfg["ldap"]["user_search_base"] or self._cfg["ldap"]["base_dn"]
        with self._lock:
            self._conn.search(
                search_base=base,
                search_filter=search_filter,
                search_scope=ldap3.SUBTREE,
                attributes=_USER_ATTRS,
                size_limit=limit,
            )
            entries = list(self._conn.entries)
        return [_entry_to_user(e) for e in entries]

    def search_users(self, query: str, limit: int = 50) -> list[ADUser]:
        """Search users by displayName or sAMAccountName (input is escaped)."""
        q = _esc(query.strip())
        return self._user_search(
            "(&(objectClass=user)(objectCategory=person)"
            f"(|(sAMAccountName=*{q}*)(displayName=*{q}*)(cn=*{q}*)))", limit)

    def get_user_by_username(self, username: str) -> Optional[ADUser]:
        """Exact sAMAccountName match. Returns None if not found — never a
        'closest' match, so a grant can't go to the wrong person."""
        res = self._user_search(
            "(&(objectClass=user)(objectCategory=person)"
            f"(sAMAccountName={_esc(username.strip())}))", 2)
        return res[0] if res else None

    def get_user_by_guid(self, guid: str) -> Optional[ADUser]:
        """Find a user by objectGUID — works after the account was renamed."""
        if not guid:
            return None
        import uuid as _uuid
        try:
            raw = _uuid.UUID(guid).bytes_le
        except ValueError:
            return None
        hexed = "".join(f"\\{b:02x}" for b in raw)
        res = self._user_search(f"(&(objectClass=user)(objectGUID={hexed}))", 2)
        return res[0] if res else None

    def resolve_user(self, username: str, guid: str = "") -> tuple[Optional[ADUser], bool]:
        """Find by username, falling back to GUID. Returns (user, renamed)."""
        u = self.get_user_by_username(username)
        if u:
            return u, False
        u = self.get_user_by_guid(guid)
        if u:
            return u, u.username.lower() != username.lower()
        return None, False

    # ------------------------------------------------------------------ #
    #  Group membership
    # ------------------------------------------------------------------ #

    def add_user_to_group(self, user_dn: str, group_name: str) -> None:
        self._ensure_connected()
        group_dn = self._resolve_group_dn(group_name)
        import ldap3
        with self._lock:
            self._conn.modify(
                group_dn,
                {"member": [(ldap3.MODIFY_ADD, [user_dn])]},
            )
            if self._conn.result["result"] not in (0, 68):  # 68 = already member
                raise LDAPError(
                    f"Add member failed: {self._conn.result['description']}"
                )

    def remove_user_from_group(self, user_dn: str, group_name: str) -> None:
        self._ensure_connected()
        group_dn = self._resolve_group_dn(group_name)
        import ldap3
        with self._lock:
            self._conn.modify(
                group_dn,
                {"member": [(ldap3.MODIFY_DELETE, [user_dn])]},
            )
            if self._conn.result["result"] not in (0, 32):  # 32 = not a member
                raise LDAPError(
                    f"Remove member failed: {self._conn.result['description']}"
                )

    def is_user_in_group(self, user_dn: str, group_name: str) -> bool:
        self._ensure_connected()
        import ldap3
        base = self._cfg["ldap"]["group_search_base"] or self._cfg["ldap"]["base_dn"]
        f = f"(&(objectClass=group)(cn={_esc(group_name)})(member={_esc(user_dn)}))"
        with self._lock:
            self._conn.search(base, f, attributes=["cn"])
            return len(self._conn.entries) > 0

    # ------------------------------------------------------------------ #
    #  Group lookup
    # ------------------------------------------------------------------ #

    def _resolve_group_dn(self, group_name: str) -> str:
        import ldap3
        base = self._cfg["ldap"]["group_search_base"] or self._cfg["ldap"]["base_dn"]
        f = f"(&(objectClass=group)(cn={ldap3.utils.conv.escape_filter_chars(group_name)}))"
        with self._lock:
            self._conn.search(base, f, attributes=["distinguishedName"])
            entries = list(self._conn.entries)
        if not entries:
            raise LDAPError(f"Group not found in AD: {group_name}")
        return str(entries[0].entry_dn)

    # ------------------------------------------------------------------ #
    #  Helpers
    # ------------------------------------------------------------------ #

    def _ensure_connected(self) -> None:
        if not self._connected:
            raise LDAPError("Not connected to LDAP server.")

    def refresh_user_display_name(self, username: str) -> Optional[str]:
        """Return current displayName from AD, or None on error."""
        try:
            user = self.get_user_by_username(username)
            return user.display_name if user else None
        except Exception:
            return None

    def group_members(self, group_name: str) -> set[str]:
        """All direct member DNs of a group, lower-cased (handles >1500 members
        via ranged retrieval)."""
        self._ensure_connected()
        import ldap3
        group_dn = self._resolve_group_dn(group_name)
        members: set[str] = set()
        start = 0
        while True:
            attr = f"member;range={start}-*"
            with self._lock:
                self._conn.search(group_dn, "(objectClass=group)",
                                  search_scope=ldap3.BASE, attributes=[attr])
                if not self._conn.entries:
                    break
                e = self._conn.entries[0]
                raw = e.entry_raw_attributes
            key = next((k for k in raw if k.lower().startswith("member")), None)
            if not key:
                break
            members.update(v.decode("utf-8", "replace").lower() for v in raw[key])
            if key.endswith("*") or ";range=" not in key:
                break
            start = int(key.rsplit("-", 1)[1]) + 1
        return members

    def search_groups(self, query: str, limit: int = 100) -> list[str]:
        """Search AD groups by CN. Returns a sorted list of CN strings."""
        self._ensure_connected()
        import ldap3
        base = self._cfg["ldap"]["group_search_base"] or self._cfg["ldap"]["base_dn"]
        safe = ldap3.utils.conv.escape_filter_chars(query)
        search_filter = f"(&(objectClass=group)(cn=*{safe}*))"
        with self._lock:
            self._conn.search(
                search_base=base,
                search_filter=search_filter,
                search_scope=ldap3.SUBTREE,
                attributes=["cn"],
                size_limit=limit,
            )
            entries = list(self._conn.entries)
        results = []
        for e in entries:
            cn = str(e.cn) if e.cn else _extract_cn(str(e.entry_dn))
            if cn:
                results.append(cn)
        return sorted(results, key=str.lower)


def _entry_to_user(e) -> ADUser:
    username = str(e.sAMAccountName) if e.sAMAccountName else ""
    display = str(e.displayName) if e.displayName else username
    groups = []
    if e.memberOf:
        raw = e.memberOf.value
        if isinstance(raw, str):
            raw = [raw]
        for g in raw:
            cn = _extract_cn(g)
            if cn:
                groups.append(cn)
    guid = ""
    try:
        v = e.objectGUID.value
        guid = str(v).strip("{}").lower() if v else ""
    except Exception:
        pass
    disabled = False
    try:
        uac = int(e.userAccountControl.value or 0)
        disabled = bool(uac & 0x2)
    except Exception:
        pass
    return ADUser(username=username, display_name=display, dn=str(e.entry_dn),
                  groups=groups, guid=guid, disabled=disabled)


def _extract_cn(dn: str) -> str:
    """Extract CN from a DN string."""
    for part in dn.split(","):
        part = part.strip()
        if part.upper().startswith("CN="):
            return part[3:]
    return dn
