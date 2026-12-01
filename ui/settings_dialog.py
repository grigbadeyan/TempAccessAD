"""Settings dialog — LDAP config + allowed groups"""

from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading

from core import config as cfg_module
class SettingsDialog(tk.Toplevel):
    def __init__(self, parent, config: dict, on_save=None, connector=None):
        super().__init__(parent)
        self.title("Settings")
        self.resizable(False, False)
        self.grab_set()
        self._config = dict(config)
        self._on_save = on_save
        self._connector = connector
        self._build_ui()
        self._load_values()
        self.transient(parent)
        self.wait_visibility()
        from ui.record_dialog import _center_on_parent
        _center_on_parent(self, parent)
        self.lift()

    # ------------------------------------------------------------------ #

    def _build_ui(self):
        self.configure(bg="#F0F2F5")
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)

        self._tab_ldap    = ttk.Frame(nb)
        self._tab_groups  = ttk.Frame(nb)
        self._tab_general = ttk.Frame(nb)
        self._tab_data    = ttk.Frame(nb)
        self._tab_email   = ttk.Frame(nb)
        self._tab_tpl     = ttk.Frame(nb)
        nb.add(self._tab_ldap,    text="  LDAP Connection  ")
        nb.add(self._tab_groups,  text="  Allowed Groups  ")
        nb.add(self._tab_general, text="  General  ")
        nb.add(self._tab_email,   text="  Notifications  ")
        nb.add(self._tab_tpl,     text="  Templates  ")
        nb.add(self._tab_data,    text="  Data  ")

        self._build_ldap_tab()
        self._build_groups_tab()
        self._build_general_tab()
        self._build_email_tab()
        self._build_templates_tab()
        self._build_data_tab()

        # Buttons
        btn_frame = tk.Frame(self, bg="#F0F2F5")
        btn_frame.pack(fill="x", padx=10, pady=(0, 10))

        tk.Button(
            btn_frame, text="Test Connection",
            command=self._test_connection,
            bg="#2563EB", fg="white", relief="flat",
            padx=12, pady=6, cursor="hand2", font=(APP_FONT, 9)
        ).pack(side="left")

        tk.Button(
            btn_frame, text="Cancel",
            command=self.destroy,
            bg="#6B7280", fg="white", relief="flat",
            padx=12, pady=6, cursor="hand2", font=(APP_FONT, 9)
        ).pack(side="right")

        tk.Button(
            btn_frame, text="Save",
            command=self._save,
            bg="#059669", fg="white", relief="flat",
            padx=12, pady=6, cursor="hand2", font=(APP_FONT, 9)
        ).pack(side="right", padx=(0, 6))

    def _build_ldap_tab(self):
        f = self._tab_ldap
        pad = {"padx": 10, "pady": 5}

        self._ldap_vars: dict[str, tk.StringVar] = {}
        self._ldap_bools: dict[str, tk.BooleanVar] = {}

        # ── Info banner ─────────────────────────────────────────────────
        info = tk.Frame(f, bg="#EFF6FF", relief="solid", bd=1)
        info.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 6))
        tk.Label(
            info,
            text=(
                "🔐  Connects using your current Windows login — no password needed.\n"
                "    The machine must be joined to the domain."
            ),
            bg="#EFF6FF", fg="#1E40AF",
            font=(APP_FONT, 9), justify="left", anchor="w",
            padx=10, pady=6,
        ).pack(fill="x")

        # ── Connection fields ────────────────────────────────────────────
        fields = [
            ("LDAP Server  (hostname or IP)", "server"),
            ("Port  (389 for LDAP · 636 for LDAPS)", "port"),
            ("Base DN  (e.g. DC=company,DC=com)", "base_dn"),
            ("User Search Base  (blank = Base DN)", "user_search_base"),
            ("Group Search Base  (blank = Base DN)", "group_search_base"),
        ]

        for row, (label, key) in enumerate(fields, start=1):
            tk.Label(f, text=label, anchor="w",
                     font=(APP_FONT, 9)).grid(row=row, column=0, sticky="w", **pad)
            var = tk.StringVar()
            self._ldap_vars[key] = var
            tk.Entry(f, textvariable=var, width=42,
                     font=(APP_FONT, 9)
                     ).grid(row=row, column=1, sticky="ew", **pad)

        # ── SSL checkbox ─────────────────────────────────────────────────
        row_ssl = len(fields) + 1
        self._ldap_bools["use_ssl"] = tk.BooleanVar()
        tk.Checkbutton(f, text="Use SSL  (LDAPS, switch port to 636)",
                       variable=self._ldap_bools["use_ssl"],
                       font=(APP_FONT, 9)
                       ).grid(row=row_ssl, column=0, columnspan=2, sticky="w", **pad)

        # ── Who am I label (populated after Test Connection) ─────────────
        self._whoami_var = tk.StringVar(value="")
        self._whoami_lbl = tk.Label(f, textvariable=self._whoami_var,
                                    fg="#059669", bg="white",
                                    font=(APP_FONT, 9, "italic"), anchor="w")
        self._whoami_lbl.grid(row=row_ssl + 1, column=0, columnspan=2,
                              sticky="w", padx=10, pady=(6, 2))

        f.columnconfigure(1, weight=1)

    def _build_groups_tab(self):
        f = self._tab_groups
        f.columnconfigure(0, weight=1)
        f.rowconfigure(2, weight=1)

        # ── AD Search ────────────────────────────────────────────────────
        search_frame = tk.LabelFrame(f, text="Search AD for groups",
                                     font=(APP_FONT, 9, "bold"),
                                     bg="#F0F2F5", padx=8, pady=6)
        search_frame.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        search_frame.columnconfigure(0, weight=1)

        self._group_search_var = tk.StringVar()
        search_entry = tk.Entry(search_frame, textvariable=self._group_search_var,
                                font=(APP_FONT, 9), width=32)
        search_entry.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        search_entry.bind("<Return>", lambda e: self._search_ad_groups())

        tk.Button(search_frame, text="🔍 Search AD",
                  command=self._search_ad_groups,
                  bg="#2563EB", fg="white", relief="flat",
                  padx=8, pady=3, cursor="hand2",
                  font=(APP_FONT, 9)
                  ).grid(row=0, column=1)

        self._ad_search_status = tk.Label(search_frame, text="",
                                          fg="#6B7280", bg="#F0F2F5",
                                          font=(APP_FONT, 8))
        self._ad_search_status.grid(row=1, column=0, columnspan=2,
                                    sticky="w", pady=(3, 0))

        # Results list
        res_frame = tk.Frame(search_frame, bg="#F0F2F5")
        res_frame.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(4, 0))
        res_frame.columnconfigure(0, weight=1)
        search_frame.rowconfigure(2, weight=1)

        self._ad_results_lb = tk.Listbox(res_frame, font=(APP_FONT, 9),
                                          selectmode="extended", height=7,
                                          exportselection=False)
        res_sb = tk.Scrollbar(res_frame, orient="vertical",
                               command=self._ad_results_lb.yview)
        self._ad_results_lb.config(yscrollcommand=res_sb.set)
        self._ad_results_lb.grid(row=0, column=0, sticky="nsew")
        res_sb.grid(row=0, column=1, sticky="ns")
        self._ad_results_lb.bind("<Double-1>", lambda e: self._add_selected_from_ad())

        tk.Button(search_frame, text="⬇  Add Selected to Allowed Groups",
                  command=self._add_selected_from_ad,
                  bg="#059669", fg="white", relief="flat",
                  padx=8, pady=3, cursor="hand2",
                  font=(APP_FONT, 9)
                  ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(5, 0))

        # ── Allowed groups list ──────────────────────────────────────────
        allowed_frame = tk.LabelFrame(f, text="Allowed groups (assignable via this app)",
                                      font=(APP_FONT, 9, "bold"),
                                      bg="#F0F2F5", padx=8, pady=6)
        allowed_frame.grid(row=2, column=0, sticky="nsew", padx=10, pady=(4, 6))
        allowed_frame.columnconfigure(0, weight=1)
        allowed_frame.rowconfigure(0, weight=1)

        lb_frame = tk.Frame(allowed_frame, bg="#F0F2F5")
        lb_frame.grid(row=0, column=0, columnspan=2, sticky="nsew")
        lb_frame.columnconfigure(0, weight=1)

        self._groups_lb = tk.Listbox(lb_frame, font=(APP_FONT, 9),
                                     selectmode="single", height=6,
                                     exportselection=False)
        allowed_sb = tk.Scrollbar(lb_frame, orient="vertical",
                                   command=self._groups_lb.yview)
        self._groups_lb.config(yscrollcommand=allowed_sb.set)
        self._groups_lb.grid(row=0, column=0, sticky="nsew")
        allowed_sb.grid(row=0, column=1, sticky="ns")

        manual_frame = tk.Frame(allowed_frame, bg="#F0F2F5")
        manual_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        manual_frame.columnconfigure(0, weight=1)

        self._group_entry = tk.Entry(manual_frame, font=(APP_FONT, 9))
        self._group_entry.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._group_entry.bind("<Return>", lambda e: self._add_group())

        tk.Button(manual_frame, text="Add Manually",
                  command=self._add_group,
                  bg="#6366F1", fg="white", relief="flat",
                  padx=6, pady=3, cursor="hand2",
                  font=(APP_FONT, 9)).grid(row=0, column=1, padx=(0, 4))

        tk.Button(manual_frame, text="Remove",
                  command=self._remove_group,
                  bg="#DC2626", fg="white", relief="flat",
                  padx=6, pady=3, cursor="hand2",
                  font=(APP_FONT, 9)).grid(row=0, column=2)

    def _build_general_tab(self):
        f = self._tab_general
        f.columnconfigure(1, weight=1)
        pad = {"padx": 12, "pady": 6}

        # ── Jira section ─────────────────────────────────────────────────
        info = tk.Frame(f, bg="#FFFBEB", relief="solid", bd=1)
        info.grid(row=0, column=0, columnspan=3, sticky="ew", padx=12, pady=(14, 8))
        tk.Label(
            info,
            text=(
                "🔗  Jira Base URL\n"
                "    Ticket numbers in records will become clickable links.\n"
                "    Example: https://jira.example.com/browse/"
            ),
            bg="#FFFBEB", fg="#92400E",
            font=(APP_FONT, 9), justify="left", anchor="w",
            padx=10, pady=8,
        ).pack(fill="x")

        tk.Label(f, text="Jira Base URL:", anchor="w",
                 font=(APP_FONT, 9, "bold")).grid(
            row=1, column=0, sticky="w", **pad)

        self._jira_base_var = tk.StringVar()
        tk.Entry(f, textvariable=self._jira_base_var,
                 width=44, font=(APP_FONT, 9)
                 ).grid(row=1, column=1, columnspan=2, sticky="ew", **pad)

        preview_frame = tk.Frame(f, bg="#F0FDF4", relief="solid", bd=1)
        preview_frame.grid(row=2, column=0, columnspan=3,
                           sticky="ew", padx=12, pady=(0, 10))
        tk.Label(preview_frame, text="Preview:", bg="#F0FDF4", fg="#166534",
                 font=(APP_FONT, 8, "bold"), padx=8).pack(side="left")
        self._jira_preview_lbl = tk.Label(
            preview_frame, text="", bg="#F0FDF4", fg="#1D4ED8",
            font=(APP_FONT, 8), cursor="hand2", padx=4)
        self._jira_preview_lbl.pack(side="left")

        def _update_preview(*_):
            base = self._jira_base_var.get().rstrip("/")
            self._jira_preview_lbl.config(
                text=f"{base}/TICKET-001" if base else "(enter base URL above)")
        self._jira_base_var.trace_add("write", _update_preview)
        _update_preview()

        # ── Status colours section ────────────────────────────────────────
        sep = tk.Frame(f, bg="#D1D5DB", height=1)
        sep.grid(row=3, column=0, columnspan=3, sticky="ew", padx=12, pady=(4, 10))

        tk.Label(f, text="Status Colours  (click swatch to change)",
                 font=(APP_FONT, 9, "bold"), anchor="w"
                 ).grid(row=4, column=0, columnspan=3, sticky="w", padx=12, pady=(0, 4))

        self._color_bg_vars: dict[str, tk.StringVar] = {}
        self._color_fg_vars: dict[str, tk.StringVar] = {}

        status_labels = [
            ("pending",  "Pending"),
            ("active",   "Active"),
            ("last_day", "Last Day ‼"),
            ("expired",  "Expired"),
            ("removed",  "Removed"),
        ]

        for row_off, (key, label) in enumerate(status_labels):
            r = 5 + row_off

            tk.Label(f, text=label, font=(APP_FONT, 9), anchor="w",
                     width=14).grid(row=r, column=0, sticky="w", padx=(16, 4), pady=3)

            # Background swatch
            bg_var = tk.StringVar()
            self._color_bg_vars[key] = bg_var
            bg_swatch = tk.Label(f, width=8, relief="solid", bd=1,
                                 cursor="hand2", font=(APP_FONT, 9))
            bg_swatch.grid(row=r, column=1, sticky="w", padx=(4, 2), pady=3)

            def _pick_bg(k=key, sw=bg_swatch, v=bg_var):
                from tkinter.colorchooser import askcolor
                current = v.get() or "#FFFFFF"
                result = askcolor(color=current, title=f"Background — {k}",
                                  parent=self)
                if result[1]:
                    v.set(result[1])
                    sw.config(bg=result[1], text=result[1], fg=self._contrast(result[1]))
            bg_swatch.bind("<Button-1>", lambda e, fn=_pick_bg: fn())

            bg_var.trace_add("write",
                lambda *_, sw=bg_swatch, v=bg_var: sw.config(
                    bg=v.get() or "#FFFFFF",
                    text=v.get() or "#FFFFFF",
                    fg=self._contrast(v.get() or "#FFFFFF")))

            # Foreground swatch
            fg_var = tk.StringVar()
            self._color_fg_vars[key] = fg_var
            fg_swatch = tk.Label(f, width=8, relief="solid", bd=1,
                                 cursor="hand2", font=(APP_FONT, 9))
            fg_swatch.grid(row=r, column=2, sticky="w", padx=(2, 8), pady=3)

            def _pick_fg(k=key, sw=fg_swatch, v=fg_var):
                from tkinter.colorchooser import askcolor
                current = v.get() or "#000000"
                result = askcolor(color=current, title=f"Text colour — {k}",
                                  parent=self)
                if result[1]:
                    v.set(result[1])
                    sw.config(bg=result[1], text=result[1], fg=self._contrast(result[1]))
            fg_swatch.bind("<Button-1>", lambda e, fn=_pick_fg: fn())

            fg_var.trace_add("write",
                lambda *_, sw=fg_swatch, v=fg_var: sw.config(
                    bg=v.get() or "#000000",
                    text=v.get() or "#000000",
                    fg=self._contrast(v.get() or "#000000")))

        # ── Expiry warning + update folder ────────────────────────────────
        r0 = 5 + len(status_labels)
        tk.Frame(f, bg="#D1D5DB", height=1).grid(
            row=r0, column=0, columnspan=3, sticky="ew", padx=12, pady=(10, 8))
        tk.Label(f, text="Warn about access ending within (days):",
                 font=(APP_FONT, 9), anchor="w").grid(
            row=r0 + 1, column=0, columnspan=2, sticky="w", padx=12)
        self._warn_days_var = tk.StringVar()
        tk.Spinbox(f, from_=1, to=60, textvariable=self._warn_days_var, width=5,
                   font=(APP_FONT, 9)).grid(row=r0 + 1, column=2, sticky="w", padx=4)

        tk.Label(f, text="Update folder (share with TempAccessAD.exe + version.txt):",
                 font=(APP_FONT, 9), anchor="w").grid(
            row=r0 + 2, column=0, columnspan=3, sticky="w", padx=12, pady=(8, 0))
        uf = tk.Frame(f)
        uf.grid(row=r0 + 3, column=0, columnspan=3, sticky="ew", padx=12)
        uf.columnconfigure(0, weight=1)
        self._update_dir_var = tk.StringVar()
        tk.Entry(uf, textvariable=self._update_dir_var, font=(APP_FONT, 9)
                 ).grid(row=0, column=0, sticky="ew")
        tk.Button(uf, text="📂", relief="flat", cursor="hand2",
                  command=lambda: self._update_dir_var.set(
                      filedialog.askdirectory(parent=self) or self._update_dir_var.get())
                  ).grid(row=0, column=1, padx=(4, 0))

        # Column header labels
        tk.Label(f, text="Background", font=(APP_FONT, 8), fg="#6B7280"
                 ).grid(row=4, column=1, sticky="w", padx=4)
        tk.Label(f, text="Text colour", font=(APP_FONT, 8), fg="#6B7280"
                 ).grid(row=4, column=2, sticky="w", padx=4)

    @staticmethod
    def _contrast(hex_color: str) -> str:
        """Return black or white depending on which has better contrast."""
        try:
            h = hex_color.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
            return "#000000" if luminance > 0.5 else "#FFFFFF"
        except Exception:
            return "#000000"

    def _build_email_tab(self):
        from services import notifier
        f = self._tab_email
        f.columnconfigure(1, weight=1)
        pad = {"padx": 10, "pady": 4}
        self._email_vars: dict[str, tk.Variable] = {}

        info = tk.Frame(f, bg="#EFF6FF", relief="solid", bd=1)
        info.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 6))
        tk.Label(info, text="✉  Optional e-mail notifications through your internal SMTP relay\n"
                            "    (no login). Off by default. Settings are saved on this PC only.",
                 bg="#EFF6FF", fg="#1E40AF", font=(APP_FONT, 9), justify="left",
                 anchor="w", padx=10, pady=6).pack(fill="x")

        en = tk.BooleanVar()
        self._email_vars["enabled"] = en
        tk.Checkbutton(f, text="Enable e-mail notifications", variable=en,
                       font=(APP_FONT, 9, "bold")).grid(row=1, column=0, columnspan=2,
                                                        sticky="w", **pad)
        fields = [("SMTP server", "smtp_server"), ("Port", "smtp_port"),
                  ("From address", "from_addr"),
                  ("To (comma-separated)", "to_addrs")]
        for i, (label, key) in enumerate(fields, start=2):
            tk.Label(f, text=label, font=(APP_FONT, 9), anchor="w").grid(
                row=i, column=0, sticky="w", **pad)
            v = tk.StringVar()
            self._email_vars[key] = v
            tk.Entry(f, textvariable=v, width=44, font=(APP_FONT, 9)).grid(
                row=i, column=1, sticky="ew", **pad)
        r = 2 + len(fields)
        tls = tk.BooleanVar()
        self._email_vars["use_starttls"] = tls
        tk.Checkbutton(f, text="Use STARTTLS", variable=tls,
                       font=(APP_FONT, 9)).grid(row=r, column=1, sticky="w", **pad)

        tk.Label(f, text="Send e-mail when:", font=(APP_FONT, 9, "bold"),
                 anchor="w").grid(row=r + 1, column=0, sticky="w", padx=10, pady=(10, 2))
        for j, (key, label) in enumerate([
                ("notify_grant", "Access is granted (manual or automatic)"),
                ("notify_remove", "Access is removed (manual or automatic)"),
                ("notify_expiring", "Daily summary of access ending soon / expired"),
                ("notify_errors", "An automatic grant/remove fails"),
                ("one_per_record", "Grant / remove: send one e-mail per record (not one list)")]):
            v = tk.BooleanVar()
            self._email_vars[key] = v
            tk.Checkbutton(f, text=label, variable=v, font=(APP_FONT, 9)).grid(
                row=r + 2 + j, column=0, columnspan=2, sticky="w", padx=24)

        self._email_test_lbl = tk.Label(f, text="", font=(APP_FONT, 9), anchor="w")
        tk.Button(f, text="✉ Send test e-mail", command=self._send_test_email,
                  bg="#2563EB", fg="white", relief="flat", padx=10, pady=3,
                  cursor="hand2", font=(APP_FONT, 9)).grid(
            row=r + 8, column=0, sticky="w", padx=10, pady=(10, 4))
        self._email_test_lbl.grid(row=r + 8, column=1, sticky="w")

    # ── Message templates ────────────────────────────────────────────────

    def _build_templates_tab(self):
        from services import notifier
        f = self._tab_tpl
        f.columnconfigure(1, weight=1)
        self._templates = {k: dict(v) for k, v in
                           (notifier.settings(self._config).get("templates") or {}).items()}
        self._tpl_current = None

        tk.Label(f, text="Message:", font=(APP_FONT, 9, "bold")).grid(
            row=0, column=0, sticky="w", padx=10, pady=(10, 4))
        self._tpl_names = dict(notifier.TEMPLATE_NAMES)       # key -> label
        self._tpl_var = tk.StringVar()
        cb = ttk.Combobox(f, textvariable=self._tpl_var, state="readonly", width=40,
                          values=list(self._tpl_names.values()))
        cb.grid(row=0, column=1, sticky="w", padx=4, pady=(10, 4))
        cb.bind("<<ComboboxSelected>>", lambda e: self._tpl_switch())

        tk.Label(f, text="Subject:", font=(APP_FONT, 9)).grid(
            row=1, column=0, sticky="w", padx=10)
        self._tpl_subject = tk.StringVar()
        self._tpl_subject_entry = tk.Entry(f, textvariable=self._tpl_subject,
                                           font=(APP_FONT, 9))
        self._tpl_subject_entry.grid(row=1, column=1, sticky="ew", padx=(4, 10), pady=2)

        tk.Label(f, text="Body:", font=(APP_FONT, 9)).grid(
            row=2, column=0, sticky="nw", padx=10, pady=(4, 0))
        self._tpl_body = tk.Text(f, height=11, width=64, font=("Sylfaen", 9),
                                 relief="solid", bd=1, wrap="word", undo=True)
        self._tpl_body.grid(row=2, column=1, sticky="nsew", padx=(4, 10), pady=(4, 2))
        f.rowconfigure(2, weight=1)

        self._tpl_ph = tk.Label(f, text="", fg="#6B7280", font=(APP_FONT, 8),
                                justify="left", anchor="w", wraplength=520)
        self._tpl_ph.grid(row=3, column=1, sticky="w", padx=4)

        b = tk.Frame(f)
        b.grid(row=4, column=1, sticky="w", padx=4, pady=(6, 10))
        for text, cmd, bg in (("👁 Preview", self._tpl_preview, "#2563EB"),
                              ("✉ Send as test", self._tpl_send_test, "#059669"),
                              ("↺ Reset to default", self._tpl_reset, "#6B7280")):
            tk.Button(b, text=text, command=cmd, bg=bg, fg="white", relief="flat",
                      padx=10, pady=3, cursor="hand2", font=(APP_FONT, 9)
                      ).pack(side="left", padx=(0, 6))
        self._tpl_status = tk.Label(b, text="", font=(APP_FONT, 8))
        self._tpl_status.pack(side="left")

        self._tpl_var.set(self._tpl_names["granted"])
        self._tpl_switch()

    def _tpl_key(self) -> str:
        label = self._tpl_var.get()
        return next((k for k, v in self._tpl_names.items() if v == label), "granted")

    def _tpl_store(self):
        """Save the editor contents into self._templates (only if changed
        from the default, so future default improvements still apply)."""
        from services import notifier
        key = self._tpl_current
        if not key:
            return
        cur = {"subject": self._tpl_subject.get(),
               "body": self._tpl_body.get("1.0", "end-1c")}
        default = notifier.DEFAULT_TEMPLATES[key]
        if cur["subject"] == default["subject"] and cur["body"] == default["body"]:
            self._templates.pop(key, None)
        else:
            self._templates[key] = cur

    def _tpl_switch(self):
        from services import notifier
        self._tpl_store()
        key = self._tpl_key()
        self._tpl_current = key
        t = dict(notifier.DEFAULT_TEMPLATES[key])
        t.update(self._templates.get(key, {}))
        self._tpl_subject_entry.config(state="normal")
        self._tpl_subject.set(t["subject"])
        if key == "line":
            self._tpl_subject_entry.config(state="disabled")
        self._tpl_body.delete("1.0", "end")
        self._tpl_body.insert("1.0", t["body"])
        ph = notifier.PLACEHOLDERS.get(key, [])
        self._tpl_ph.config(text="Placeholders: " + "  ".join(
            p if p.startswith("(") else "{" + p + "}" for p in ph))

    def _tpl_reset(self):
        key = self._tpl_key()
        self._templates.pop(key, None)
        self._tpl_current = None
        self._tpl_switch()
        self._tpl_status.config(text="Reset to default (save to keep)", fg="#6B7280")

    def _tpl_sample(self):
        """(subject, body) of the selected template, filled with sample data."""
        from services import notifier
        from core.models import AccessRecord
        self._tpl_store()
        cfg = self._collect_config()
        recs = [
            AccessRecord(id="s1", username="a.petrosyan", display_name="Արմեն Պետրոսյան",
                         jira_ticket="HD-1042", group_name="VPN_Users",
                         start_date="2026-12-01", end_date="2026-12-31", status="active",
                         automation="auto", grant_time="09:00", remove_time="18:00"),
            AccessRecord(id="s2", username="j.smith", display_name="John Smith",
                         jira_ticket="HD-1043", group_name="RemoteDesktop_Servers",
                         start_date="2026-12-01", end_date="2026-12-05", status="active"),
        ]
        key = self._tpl_key()
        if key == "digest":
            return notifier.build_digest(cfg, recs[:1], recs[1:], [], 3)
        if key == "failed":
            return notifier.build_failed(cfg, [("grant", recs[0], "insufficient rights")])
        action = {"granted": "grant", "removed": "remove", "paused": "pause"}.get(key, "grant")
        return notifier.build_access_changed(cfg, action, recs, "DOMAIN\\admin")[0]

    def _tpl_preview(self):
        subject, body = self._tpl_sample()
        win = tk.Toplevel(self)
        win.title("Preview")
        win.transient(self)
        tk.Label(win, text=f"Subject:  {subject}", font=(APP_FONT, 9, "bold"),
                 anchor="w", padx=10, pady=8).pack(fill="x")
        t = tk.Text(win, width=90, height=20, font=("Sylfaen", 9), wrap="word")
        t.insert("1.0", body)
        t.config(state="disabled")
        t.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        tk.Label(win, text="Sample data. With 'one e-mail per record' each record gets "
                           "its own message.", fg="#6B7280", font=(APP_FONT, 8)
                 ).pack(anchor="w", padx=10, pady=(0, 8))

    def _tpl_send_test(self):
        from services import notifier
        subject, body = self._tpl_sample()
        cfg = self._collect_config()
        self._tpl_status.config(text="Sending…", fg="#6B7280")
        box: dict = {}

        def _run():
            try:
                notifier.send_now(cfg, "[TEST] " + subject, body)
                box["ok"] = True
            except Exception as e:
                box["err"] = str(e)
        threading.Thread(target=_run, daemon=True).start()

        def _poll():
            if "ok" in box:
                self._tpl_status.config(text="✓ Sent", fg="#059669")
            elif "err" in box:
                self._tpl_status.config(text=f"✗ {box['err'][:70]}", fg="#DC2626")
            else:
                self.after(200, _poll)
        _poll()

    def _send_test_email(self):
        from services import notifier
        cfg = self._collect_config()
        self._email_test_lbl.config(text="Sending…", fg="#6B7280")
        self.update()
        box: dict = {}

        def _run():
            try:
                notifier.send_now(cfg, "[TempAccess AD] Test e-mail",
                                  "This is a test message from TempAccess AD.")
                box["ok"] = True
            except Exception as e:
                box["err"] = str(e)
        threading.Thread(target=_run, daemon=True).start()

        def _poll():
            if "ok" in box:
                self._email_test_lbl.config(text="✓ Sent", fg="#059669")
            elif "err" in box:
                self._email_test_lbl.config(text=f"✗ {box['err'][:80]}", fg="#DC2626")
            else:
                self.after(200, _poll)
        _poll()

    def _build_data_tab(self):
        f = self._tab_data
        f.columnconfigure(0, weight=1)

        # ── Import JSON ──────────────────────────────────────────────────
        import_frame = tk.LabelFrame(
            f, text="Import from JSON",
            font=(APP_FONT, 9, "bold"), bg="#F0F2F5", padx=10, pady=10)
        import_frame.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 6))
        import_frame.columnconfigure(0, weight=1)

        tk.Label(import_frame,
                 text="Import records from an old records.json file into the database.\n"
                      "Records with the same ID are skipped. New records are added.",
                 bg="#F0F2F5", fg="#374151",
                 font=(APP_FONT, 9), justify="left", anchor="w",
                 ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        self._import_path_var = tk.StringVar()
        tk.Entry(import_frame, textvariable=self._import_path_var,
                 width=44, font=(APP_FONT, 9), relief="solid", bd=1,
                 state="readonly",
                 ).grid(row=1, column=0, sticky="ew", padx=(0, 6))

        tk.Button(import_frame, text="📂 Browse",
                  command=self._browse_json,
                  bg="#6366F1", fg="white", relief="flat",
                  padx=8, pady=3, cursor="hand2",
                  font=(APP_FONT, 9),
                  ).grid(row=1, column=1, sticky="w")

        self._import_status = tk.Label(import_frame, text="",
                                        bg="#F0F2F5", fg="#6B7280",
                                        font=(APP_FONT, 8), anchor="w")
        self._import_status.grid(row=2, column=0, columnspan=2,
                                  sticky="w", pady=(4, 0))

        tk.Button(import_frame, text="⬆  Import Now",
                  command=self._import_json,
                  bg="#2563EB", fg="white", relief="flat",
                  padx=12, pady=5, cursor="hand2",
                  font=(APP_FONT, 9, "bold"),
                  ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # ── Export DB → JSON ─────────────────────────────────────────────
        export_frame = tk.LabelFrame(
            f, text="Export to JSON (backup)",
            font=(APP_FONT, 9, "bold"), bg="#F0F2F5", padx=10, pady=10)
        export_frame.grid(row=1, column=0, sticky="ew", padx=14, pady=6)

        tk.Label(export_frame,
                 text="Export all records from the database to a JSON backup file.",
                 bg="#F0F2F5", fg="#374151",
                 font=(APP_FONT, 9), justify="left", anchor="w",
                 ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        tk.Button(export_frame, text="⬇  Export DB to JSON",
                  command=self._export_to_json,
                  bg="#059669", fg="white", relief="flat",
                  padx=12, pady=5, cursor="hand2",
                  font=(APP_FONT, 9, "bold"),
                  ).grid(row=1, column=0, sticky="w")

        # ── Compact ──────────────────────────────────────────────────────
        comp = tk.LabelFrame(
            f, text="Compact database",
            font=(APP_FONT, 9, "bold"), bg="#F0F2F5", padx=10, pady=10)
        comp.grid(row=3, column=0, sticky="ew", padx=14, pady=6)
        try:
            from core.models import current_db_path
            size_mb = current_db_path().stat().st_size / 1_048_576
            size_txt = f"Current size: {size_mb:.1f} MB. "
        except Exception:
            size_txt = ""
        tk.Label(comp, text=size_txt + "Rewrites the file without unused space so it "
                 "opens faster.\nEveryone else must close the app first.",
                 bg="#F0F2F5", fg="#374151", font=(APP_FONT, 9), justify="left",
                 anchor="w").grid(row=0, column=0, sticky="w", pady=(0, 8))
        tk.Button(comp, text="🗜  Compact now", command=self._compact_db,
                  bg="#4B5563", fg="white", relief="flat", padx=12, pady=5,
                  cursor="hand2", font=(APP_FONT, 9, "bold")).grid(row=1, column=0, sticky="w")

        # ── Danger zone ──────────────────────────────────────────────────
        danger_frame = tk.LabelFrame(
            f, text="⚠  Danger Zone",
            font=(APP_FONT, 9, "bold"), bg="#FEF2F2",
            fg="#991B1B", padx=10, pady=10)
        danger_frame.grid(row=4, column=0, sticky="ew", padx=14, pady=(6, 14))

        tk.Label(danger_frame,
                 text="Permanently delete ALL records from the database.\n"
                      "This cannot be undone. Export a backup first.",
                 bg="#FEF2F2", fg="#991B1B",
                 font=(APP_FONT, 9), justify="left", anchor="w",
                 ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        tk.Button(danger_frame, text="🗑  Clear All Records",
                  command=self._clear_all_records,
                  bg="#DC2626", fg="white", relief="flat",
                  padx=12, pady=5, cursor="hand2",
                  font=(APP_FONT, 9, "bold"),
                  ).grid(row=1, column=0, sticky="w")

    def _compact_db(self):
        if not messagebox.askyesno(
                "Compact database",
                "Make sure TempAccess AD is closed on all other PCs.\n\nCompact now?",
                parent=self):
            return
        self.config(cursor="watch")
        self.update()
        try:
            from core import models
            before, after = models.compact()
            messagebox.showinfo("Compact database",
                                f"Done: {before / 1_048_576:.1f} MB → "
                                f"{after / 1_048_576:.1f} MB", parent=self)
        except Exception as e:
            messagebox.showerror("Compact failed",
                                 f"{e}\n\nIs someone else still using the database?",
                                 parent=self)
        finally:
            self.config(cursor="")

    def _browse_json(self):
        path = filedialog.askopenfilename(
            title="Select records.json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
            parent=self,
        )
        if path:
            self._import_path_var.set(path)
            self._import_status.config(text="", fg="#6B7280")

    def _import_json(self):
        path = self._import_path_var.get().strip()
        if not path:
            messagebox.showwarning("No file selected",
                                   "Please browse and select a records.json file first.",
                                   parent=self)
            return
        self._import_status.config(text="Importing…", fg="#6B7280")
        self.update()

        def _run():
            try:
                import json, os, stat as _stat
                from pathlib import Path
                from core.models import AccessRecord, save_record, _db

                json_path = Path(path)
                try:
                    current = _stat.S_IMODE(os.stat(json_path).st_mode)
                    os.chmod(json_path, current | _stat.S_IWRITE)
                except Exception:
                    pass

                with open(json_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)

                added = skipped = errors = 0
                for item in raw:
                    try:
                        r = AccessRecord.from_dict(item)
                        with _db() as conn:
                            exists = conn.execute(
                                "SELECT 1 FROM records WHERE id=?", (r.id,)
                            ).fetchone()
                        if exists:
                            skipped += 1
                        else:
                            save_record(r)
                            added += 1
                    except Exception:
                        errors += 1

                msg = f"✓ Done — Added: {added}, Skipped: {skipped}"
                if errors:
                    msg += f", Errors: {errors}"
                fg = "#059669" if not errors else "#D97706"

                def _finish(m=msg, c=fg):
                    self._import_status.config(text=m, fg=c)
                    messagebox.showinfo("Import Complete", m, parent=self)
                    if self._on_save:
                        self._on_save(self._config)

                self.after(0, _finish)

            except Exception as ex:
                err = str(ex)
                self.after(0, lambda e=err: [
                    self._import_status.config(text=f"✗ Error: {e}", fg="#DC2626"),
                    messagebox.showerror("Import Failed", e, parent=self),
                ])

        threading.Thread(target=_run, daemon=True).start()

    def _export_to_json(self):
        from pathlib import Path
        from core.models import load_records
        from core.config import _write_json
        import json

        path = filedialog.asksaveasfilename(
            title="Export records to JSON",
            initialfile="records_backup.json",
            defaultextension=".json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
            parent=self,
        )
        if not path:
            return
        try:
            records = load_records()
            _write_json(Path(path), [r.to_dict() for r in records])
            messagebox.showinfo("Export Complete",
                                f"Exported {len(records)} records to:\n{path}",
                                parent=self)
        except Exception as ex:
            messagebox.showerror("Export Failed", str(ex), parent=self)

    def _clear_all_records(self):
        if not messagebox.askyesno(
            "⚠ Clear All Records",
            "This will permanently delete ALL records from the database.\n\n"
            "Are you absolutely sure? This cannot be undone.\n\n"
            "Consider exporting a backup first.",
            icon="warning", parent=self,
        ):
            return
        if not messagebox.askyesno(
            "Confirm — Last Warning",
            "Really delete ALL records permanently?",
            icon="warning", parent=self,
        ):
            return
        try:
            from core.models import _db
            with _db() as conn:
                count = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
                conn.execute("DELETE FROM records")
                conn.execute("DELETE FROM record_options")
            messagebox.showinfo("Done",
                                f"Deleted {count} records from the database.",
                                parent=self)
            if self._on_save:
                self._on_save(self._config)
        except Exception as ex:
            messagebox.showerror("Error", str(ex), parent=self)

    def _load_values(self):
        ldap = self._config.get("ldap", {})
        for key, var in self._ldap_vars.items():
            var.set(str(ldap.get(key, "")))
        for key, var in self._ldap_bools.items():
            var.set(bool(ldap.get(key, False)))

        self._groups_lb.delete(0, "end")
        for g in self._config.get("allowed_groups", []):
            self._groups_lb.insert("end", g)

        self._jira_base_var.set(self._config.get("jira_base_url", ""))
        self._whoami_var.set("")
        self._warn_days_var.set(str(self._config.get("expiry_warning_days", 3)))
        self._update_dir_var.set(self._config.get("update_dir", ""))
        from services import notifier
        es = notifier.settings(self._config)
        for k, v in self._email_vars.items():
            v.set(str(es.get(k, "")) if not isinstance(v, tk.BooleanVar) else bool(es.get(k)))

        # Load status colours
        from core.config import DEFAULT_CONFIG
        bg_defaults = DEFAULT_CONFIG["status_colors"]
        fg_defaults = DEFAULT_CONFIG["status_fg"]
        saved_bg = self._config.get("status_colors", {})
        saved_fg = self._config.get("status_fg", {})
        for key, var in self._color_bg_vars.items():
            var.set(saved_bg.get(key, bg_defaults.get(key, "#FFFFFF")))
        for key, var in self._color_fg_vars.items():
            var.set(saved_fg.get(key, fg_defaults.get(key, "#000000")))

    def _search_ad_groups(self):
        query = self._group_search_var.get().strip()
        if not self._connector or not self._connector.is_connected:
            self._ad_search_status.config(
                text="⚠  Not connected to LDAP — save settings and reconnect first.",
                fg="#D97706"
            )
            return
        self._ad_search_status.config(text="Searching…", fg="#6B7280")
        self.update()

        def _run():
            try:
                results = self._connector.search_groups(query)
                def _apply(results=results):
                    self._ad_results_lb.delete(0, "end")
                    for name in results:
                        self._ad_results_lb.insert("end", name)
                    count = len(results)
                    self._ad_search_status.config(
                        text=f"Found {count} group{'s' if count != 1 else ''}"
                             + (" — double-click or use Add button" if count else ""),
                        fg="#059669" if count else "#6B7280"
                    )
                self.after(0, _apply)
            except Exception as ex:
                err = str(ex)
                self.after(0, lambda err=err: self._ad_search_status.config(
                    text=f"Error: {err}", fg="#DC2626"
                ))

        threading.Thread(target=_run, daemon=True).start()

    def _add_selected_from_ad(self):
        selected = self._ad_results_lb.curselection()
        if not selected:
            return
        existing = list(self._groups_lb.get(0, "end"))
        added = 0
        for idx in selected:
            name = self._ad_results_lb.get(idx)
            if name not in existing:
                self._groups_lb.insert("end", name)
                existing.append(name)
                added += 1
        if added:
            self._ad_search_status.config(
                text=f"✓ Added {added} group{'s' if added != 1 else ''} to allowed list",
                fg="#059669"
            )

    def _add_group(self):
        name = self._group_entry.get().strip()
        if not name:
            return
        existing = list(self._groups_lb.get(0, "end"))
        if name not in existing:
            self._groups_lb.insert("end", name)
        self._group_entry.delete(0, "end")

    def _remove_group(self):
        sel = self._groups_lb.curselection()
        if sel:
            self._groups_lb.delete(sel[0])

    def _collect_config(self) -> dict:
        ldap = {}
        for key, var in self._ldap_vars.items():
            ldap[key] = var.get().strip()
        ldap["port"] = int(ldap.get("port") or 389)
        for key, var in self._ldap_bools.items():
            ldap[key] = var.get()

        groups = list(self._groups_lb.get(0, "end"))

        c = dict(self._config)
        c["ldap"] = ldap
        c["allowed_groups"] = groups
        c["jira_base_url"] = self._jira_base_var.get().strip().rstrip("/")
        c["status_colors"] = {k: v.get() for k, v in self._color_bg_vars.items()}
        c["status_fg"]     = {k: v.get() for k, v in self._color_fg_vars.items()}
        try:
            c["expiry_warning_days"] = max(1, int(self._warn_days_var.get()))
        except ValueError:
            c["expiry_warning_days"] = 3
        c["update_dir"] = self._update_dir_var.get().strip()
        email = {}
        for k, v in self._email_vars.items():
            email[k] = str(v.get()).strip() if isinstance(v, tk.StringVar) else bool(v.get())
        try:
            email["smtp_port"] = int(email.get("smtp_port") or 25)
        except ValueError:
            email["smtp_port"] = 25
        if hasattr(self, "_templates"):
            self._tpl_store()
            email["templates"] = {k: dict(v) for k, v in self._templates.items()}
        c["email"] = email
        return c

    def _save(self):
        c = self._collect_config()
        cfg_module.save_config(c)
        if self._on_save:
            self._on_save(c)
        messagebox.showinfo("Saved", "Settings saved successfully.", parent=self)
        self.destroy()

    def _test_connection(self):
        c = self._collect_config()
        self._whoami_var.set("Connecting…")
        self.update()

        def _run():
            from services.ldap_connector import ADConnector, LDAPError
            connector = ADConnector(c)
            try:
                connector.connect()
                who = connector.bound_as or "Windows session user"
                connector.disconnect()
                self.after(0, lambda: [
                    self._whoami_var.set(f"✓ Connected as:  {who}"),
                    messagebox.showinfo(
                        "Connection OK",
                        f"Successfully connected to the LDAP server.\n\nBound as:  {who}",
                        parent=self,
                    )
                ])
            except LDAPError as e:
                err = str(e)
                self.after(0, lambda err=err: [
                    self._whoami_var.set("✗ Connection failed"),
                    messagebox.showerror("Connection Failed", err, parent=self)
                ])
            except Exception as e:
                err = f"Unexpected error:\n{e}"
                self.after(0, lambda err=err: [
                    self._whoami_var.set("✗ Connection failed"),
                    messagebox.showerror("Error", err, parent=self)
                ])

        threading.Thread(target=_run, daemon=True).start()
