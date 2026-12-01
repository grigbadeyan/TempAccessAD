"""Main application window — responsive layout with Dashboard"""

from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import date, datetime
import threading
import uuid

from core import config as cfg_module
from core.models import (AccessRecord, load_records, save_records, save_record,
                    delete_record, log_action, get_hidden_columns,
                    set_column_hidden, DatabaseUnavailable, current_db_path,
                    _db, EditConflict, get_record, rename_username,
                    claim_once, AUTOMATION_LABELS, AUTOMATION_SHORT)
from services import access_ops
from services import notifier
from services import scheduler
from services.ldap_connector import ADConnector, LDAPError
from ui.settings_dialog import SettingsDialog
from ui.record_dialog import AccessRecordDialog
from services import exporter
from ui.dialogs import (AuditLogDialog, GroupSummaryDialog, ExtendAccessDialog,
                        ExcelImportDialog, ADCheckDialog, RenameUserDialog)
from services.pdf_export import export_pdf


COLUMNS = [
    ("display_name",  "Display Name",    180),
    ("username",      "Username",        120),
    ("jira_ticket",   "Jira Ticket",     110),
    ("group_name",    "Group",           180),
    ("start_date",    "Start Date",       95),
    ("end_date",      "End Date",         95),
    ("duration_days", "Duration (days)",  95),
    ("status",        "Status",          150),
    ("schedule",      "Automation",      150),
    ("notes",         "Notes",           200),
]


class MainWindow(tk.Frame):
    def __init__(self, master: tk.Tk, config: dict, on_switch_db=None):
        super().__init__(master, bg="#F0F2F5")
        self._on_switch_db = on_switch_db
        self._expiry_job = None
        self._db_ok = True
        self._db_fingerprint = None
        self._sched_running = False
        self.pack(fill="both", expand=True)
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        self._master = master
        self._config = config
        self._records: list[AccessRecord] = load_records()
        self._connector: ADConnector | None = None
        self._filter_status = tk.StringVar(value="all")
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._refresh_table())
        self._dark_mode = tk.BooleanVar(value=False)
        self._date_from_var = tk.StringVar()
        self._date_to_var = tk.StringVar()
        self._date_from_var.trace_add("write", lambda *_: self._refresh_table())
        self._date_to_var.trace_add("write", lambda *_: self._refresh_table())
        self._hidden_cols: set[str] = get_hidden_columns()
        self._col_visible: dict[str, tk.BooleanVar] = {}
        self._bound_username: str = ""   # Windows identity for audit log

        self._db_fingerprint = self._read_fingerprint()

        self._build_ui()
        self._refresh_all()
        self._bind_shortcuts()
        self._restore_tab()
        self._try_connect_background()
        self._schedule_expiry_check()

    # ── Shortcuts & remembered UI state ─────────────────────────────────

    def _bind_shortcuts(self):
        top = self._master
        top.bind("<Control-f>", self._focus_search)
        top.bind("<Control-F>", self._focus_search)
        top.bind("<F5>", lambda e: (self._reload_from_db(quiet=True),
                                    self._set_status("Reloaded from database.")))

    def _focus_search(self, _e=None):
        try:
            self._nb.select(self._tab_records)
            self._search_entry.focus_set()
            self._search_entry.select_range(0, "end")
        except Exception:
            pass
        return "break"

    def _restore_tab(self):
        st = cfg_module.load_ui_state()
        if st.get("last_tab") == "records":
            try:
                self._nb.select(self._tab_records)
            except Exception:
                pass

    # ── Lifecycle ────────────────────────────────────────────────────────

    @property
    def config_dict(self) -> dict:
        return self._config

    def shutdown(self):
        """Stop timers, disconnect LDAP and destroy this window's widgets."""
        if self._expiry_job:
            try:
                self.after_cancel(self._expiry_job)
            except Exception:
                pass
            self._expiry_job = None
        if self._connector:
            try:
                self._connector.disconnect()
            except Exception:
                pass
        for seq in ("<Control-f>", "<Control-F>", "<F5>"):
            try:
                self._master.unbind(seq)
            except Exception:
                pass
        for w in self._master.winfo_children():
            if isinstance(w, tk.Toplevel):
                try:
                    w.destroy()
                except Exception:
                    pass
        self.destroy()

    def _show_help(self):
        """Show README.md (next to the app, or bundled inside the exe)."""
        import sys
        from pathlib import Path
        from core.version import APP_VERSION, APP_NAME, APP_DESCRIPTION
        candidates = [cfg_module.BASE_DIR / "README.md"]
        if getattr(sys, "_MEIPASS", None):
            candidates.insert(0, Path(sys._MEIPASS) / "README.md")
        path = next((p for p in candidates if p.exists()), None)
        if path is None:
            messagebox.showinfo("Help", f"{APP_NAME} {APP_VERSION}\n\n{APP_DESCRIPTION}\n\n"
                                "README.md was not found next to the program.",
                                parent=self._master)
            return
        win = tk.Toplevel(self._master)
        win.title(f"{APP_NAME} {APP_VERSION} — Help")
        win.geometry("900x650")
        frame = tk.Frame(win)
        frame.pack(fill="both", expand=True)
        txt = tk.Text(frame, wrap="word", font=("Consolas", 10), padx=12, pady=10)
        sb = tk.Scrollbar(frame, command=txt.yview)
        txt.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", f"{APP_NAME} {APP_VERSION}\n{APP_DESCRIPTION}\n\n"
                   + "─" * 80 + "\n\n" + path.read_text(encoding="utf-8"))
        txt.config(state="disabled")

    def _switch_database(self):
        if not self._on_switch_db:
            return
        if not messagebox.askyesno(
                "Switch Database",
                f"Close the current database and open another one?\n\n"
                f"Current: {current_db_path()}",
                parent=self._master):
            return
        self._on_switch_db()


    # ================================================================== #
    #  UI Construction
    # ================================================================== #

    def _build_ui(self):
        self._build_topbar()
        self._build_tabs()
        self._build_statusbar()

    # ── Top bar ─────────────────────────────────────────────────────────

    def _build_topbar(self):
        bar = tk.Frame(self, bg="#1E3A5F")
        bar.grid(row=0, column=0, sticky="ew")
        bar.columnconfigure(1, weight=1)

        tk.Label(
            bar, text="TempAccess AD",
            bg="#1E3A5F", fg="white",
            font=(APP_FONT, 14, "bold"), pady=12, padx=18,
        ).grid(row=0, column=0, sticky="w")

        self._conn_lbl = tk.Label(
            bar, text="● Disconnected",
            bg="#1E3A5F", fg="#F87171",
            font=(APP_FONT, 9), padx=8,
        )
        self._conn_lbl.grid(row=0, column=1, sticky="w")

        btn_frame = tk.Frame(bar, bg="#1E3A5F")
        btn_frame.grid(row=0, column=2, sticky="e", padx=12)

        tk.Button(
            btn_frame, text="❓  Help",
            command=self._show_help,
            bg="#374151", fg="white", relief="flat",
            padx=10, pady=5, cursor="hand2", font=(APP_FONT, 9),
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            btn_frame, text="🗄  Database",
            command=self._switch_database,
            bg="#374151", fg="white", relief="flat",
            padx=10, pady=5, cursor="hand2", font=(APP_FONT, 9),
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            btn_frame, text="⟳  Reconnect",
            command=self._try_connect_background,
            bg="#374151", fg="white", relief="flat",
            padx=10, pady=5, cursor="hand2", font=(APP_FONT, 9),
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            btn_frame, text="⚙  Settings",
            command=self._open_settings,
            bg="#2563EB", fg="white", relief="flat",
            padx=12, pady=5, cursor="hand2", font=(APP_FONT, 9),
        ).pack(side="left")

    # ── Notebook tabs ────────────────────────────────────────────────────

    def _build_tabs(self):
        style = ttk.Style()
        style.configure("Main.TNotebook",
                        background="#1E293B", borderwidth=0, tabmargins=0)
        style.configure("Main.TNotebook.Tab",
                        font=(APP_FONT, 10, "bold"),
                        padding=(20, 9),
                        background="#334155", foreground="#94A3B8",
                        borderwidth=0)
        style.map("Main.TNotebook.Tab",
                  background=[("selected", "#2563EB"), ("active", "#475569")],
                  foreground=[("selected", "#000000"),  ("active", "#FFFFFF")])

        nb = ttk.Notebook(self, style="Main.TNotebook")
        nb.grid(row=1, column=0, sticky="nsew")
        self._nb = nb

        self._tab_dashboard = tk.Frame(nb, bg="#CBD5E1")
        self._tab_records   = tk.Frame(nb, bg="#E8EDF2")

        nb.add(self._tab_dashboard, text="  📊  Dashboard  ")
        nb.add(self._tab_records,   text="  📋  Records  ")

        self._build_dashboard(self._tab_dashboard)
        self._build_records_tab(self._tab_records)

        nb.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    # ── Dashboard tab ────────────────────────────────────────────────────

    def _build_dashboard(self, parent: tk.Frame):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)

        # ── Date header ──────────────────────────────────────────────────
        date_bar = tk.Frame(parent, bg="#1E3A5F")
        date_bar.grid(row=0, column=0, sticky="ew")
        today_str = datetime.now().strftime("%A, %d %B %Y")
        tk.Label(
            date_bar, text=f"Today — {today_str}",
            bg="#1E3A5F", fg="white",
            font=(APP_FONT, 11, "bold"), pady=10, padx=18,
        ).pack(side="left")

        # ── Stats row ────────────────────────────────────────────────────
        stats_bar = tk.Frame(parent, bg="#1E293B")
        stats_bar.grid(row=1, column=0, sticky="ew")
        for i in range(5):
            stats_bar.columnconfigure(i, weight=1)

        self._stat_labels: dict[str, tk.Label] = {}
        for col, (key, label, num_fg, label_fg, bg) in enumerate([
            ("total",    "Total Records", "#14532D", "#166534", "#DCFCE7"),  # light green
            ("pending",  "Pending",       "#1E40AF", "#1D4ED8", "#DBEAFE"),  # light blue
            ("active",   "Active",        "#34D399", "#6EE7B7", "#064E3B"),  # dark green
            ("last_day", "Last Day ‼",    "#FB923C", "#FCA5A5", "#7C2D12"),  # dark orange
            ("expired",  "Expired",       "#F87171", "#FCA5A5", "#450A0A"),  # dark red
        ]):
            cell = tk.Frame(stats_bar, bg=bg)
            cell.grid(row=0, column=col, sticky="nsew", padx=1, pady=0,
                      ipadx=12, ipady=10)
            tk.Label(cell, text=label, bg=bg, fg=label_fg,
                     font=(APP_FONT, 8, "bold")).pack()
            lbl = tk.Label(cell, text="0", bg=bg, fg=num_fg,
                           font=(APP_FONT, 26, "bold"))
            lbl.pack()
            self._stat_labels[key] = lbl

        # ── Three panels side by side ─────────────────────────────────
        panels = tk.Frame(parent, bg="#94A3B8")
        panels.grid(row=2, column=0, sticky="nsew", padx=0, pady=0)
        for i in range(4):
            panels.columnconfigure(i, weight=1, uniform="dash")
        panels.rowconfigure(0, weight=1)

        self._starting_frame = self._build_dash_panel(
            panels, col=0,
            title="🟢  Pending — Starting Today",
            title_bg="#065F46", title_fg="#A7F3D0",
        )
        self._ending_frame = self._build_dash_panel(
            panels, col=1,
            title="🟠  Active — Ending Today",
            title_bg="#92400E", title_fg="#FDE68A",
        )
        self._soon_frame = self._build_dash_panel(
            panels, col=2,
            title="🟡  Ending Soon",
            title_bg="#854D0E", title_fg="#FEF08A",
        )
        self._expired_frame = self._build_dash_panel(
            panels, col=3,
            title="🔴  Expired — Remove Access",
            title_bg="#7F1D1D", title_fg="#FECACA",
        )

    def _build_dash_panel(self, parent, col: int, title: str,
                          title_bg: str, title_fg: str) -> tk.Frame:
        outer = tk.Frame(parent, bg="#FFFFFF", relief="flat", bd=0)
        outer.grid(row=0, column=col, sticky="nsew", padx=1, pady=1)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        tk.Label(outer, text=title, bg=title_bg, fg=title_fg,
                 font=(APP_FONT, 10, "bold"), anchor="w",
                 padx=12, pady=9).grid(row=0, column=0, columnspan=2, sticky="ew")

        canvas = tk.Canvas(outer, bg="#FAFAFA", highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        canvas.grid(row=1, column=0, sticky="nsew")
        sb.grid(row=1, column=1, sticky="ns")

        inner = tk.Frame(canvas, bg="#FAFAFA")
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")

        inner.bind("<Configure>",
                   lambda e, c=canvas: c.configure(scrollregion=c.bbox("all")))
        canvas.bind("<Configure>",
                    lambda e, c=canvas, w=win_id: c.itemconfig(w, width=e.width))
        canvas.bind("<MouseWheel>",
                    lambda e, c=canvas: c.yview_scroll(-1*(e.delta//120), "units"))
        inner.bind("<MouseWheel>",
                   lambda e, c=canvas: c.yview_scroll(-1*(e.delta//120), "units"))

        return inner

    def _refresh_dashboard(self):
        today = date.today()

        total    = len(self._records)
        pending  = sum(1 for r in self._records if r.status in ("pending", "pending_today"))
        active   = sum(1 for r in self._records if r.status == "active")
        last_day = sum(1 for r in self._records
                       if r.status == "active" and (r.end - today).days == 0)
        expired  = sum(1 for r in self._records if r.status == "expired")

        self._stat_labels["total"].config(text=str(total))
        self._stat_labels["pending"].config(text=str(pending))
        self._stat_labels["active"].config(text=str(active))
        self._stat_labels["last_day"].config(text=str(last_day))
        self._stat_labels["expired"].config(text=str(expired))

        # Pending whose start is today (not yet granted — show Grant button)
        starting = [r for r in self._records if r.status == "pending_today"]

        # Active access ending today (no remove button — just info + edit)
        ending = [r for r in self._records
                  if r.status == "active" and (r.end - today).days == 0]

        # Expired — show Remove Access button
        expired_list = [r for r in self._records if r.status == "expired"]

        self._populate_dash_panel(self._starting_frame, starting,
                                  "No pending access starting today",
                                  "#065F46", panel="starting")
        self._populate_dash_panel(self._ending_frame, ending,
                                  "No active access ending today",
                                  "#92400E", panel="ending")
        days = int(self._config.get("expiry_warning_days", 3) or 3)
        soon = scheduler.expiring_soon(self._records, days)
        self._populate_dash_panel(self._soon_frame, soon,
                                  f"Nothing ending in the next {days} day(s)",
                                  "#854D0E", panel="soon")
        self._populate_dash_panel(self._expired_frame, expired_list,
                                  "No expired records",
                                  "#7F1D1D", panel="expired")

    def _populate_dash_panel(self, frame: tk.Frame, records: list[AccessRecord],
                             empty_msg: str, accent: str, panel: str = ""):
        for w in frame.winfo_children():
            w.destroy()

        bg = "#FAFAFA"

        if not records:
            tk.Label(frame, text=empty_msg,
                     bg=bg, fg="#9CA3AF",
                     font=(APP_FONT, 10, "italic"), pady=28,
                     ).pack(fill="x", padx=16)
            return

        for r in records:
            # Card container with left accent border via a coloured frame
            wrapper = tk.Frame(frame, bg=bg)
            wrapper.pack(fill="x", padx=10, pady=(6, 0))
            wrapper.columnconfigure(1, weight=1)

            # Accent bar
            tk.Frame(wrapper, bg=accent, width=5).grid(
                row=0, column=0, rowspan=4, sticky="ns")

            # Card body
            body = tk.Frame(wrapper, bg="#FFFFFF",
                            relief="flat", bd=0)
            body.grid(row=0, column=1, rowspan=3, sticky="nsew",
                      padx=(0, 0), ipadx=8, ipady=4)
            body.columnconfigure(0, weight=1)

            tk.Label(body, text=r.display_name,
                     bg="#FFFFFF", fg="#0F172A",
                     font=("Sylfaen", 10, "bold"), anchor="w",
                     ).grid(row=0, column=0, sticky="ew", padx=(10, 4), pady=(6, 0))
            tk.Label(body, text=f"@{r.username}   ·   {r.group_name}",
                     bg="#FFFFFF", fg="#475569",
                     font=("Sylfaen", 9), anchor="w",
                     ).grid(row=1, column=0, sticky="ew", padx=(10, 4))
            auto_txt = ""
            if r.automation != "manual":
                auto_txt = "   ·   ⚙ " + AUTOMATION_SHORT.get(r.automation, "").lower()
                if r.times_text():
                    auto_txt += f" {r.times_text()}"
                if r.is_recurring:
                    auto_txt += f" {r.schedule_text()}"
            tk.Label(body,
                     text=f"Jira: {r.jira_ticket}   ·   {r.start_date} → {r.end_date or 'All Time'}  ({r.duration_days}d){auto_txt}",
                     bg="#FFFFFF", fg="#94A3B8",
                     font=("Sylfaen", 8), anchor="w",
                     ).grid(row=2, column=0, sticky="ew", padx=(10, 4))
            # Notes row — only shown if record has a note
            next_row = 3
            if r.notes:
                tk.Label(body,
                         text=f"📝 {r.notes}",
                         bg="#FFFBEB", fg="#92400E",
                         font=("Sylfaen", 8), anchor="w",
                         wraplength=300,
                         ).grid(row=3, column=0, sticky="ew",
                                padx=(10, 4), pady=(0, 6))
                next_row = 4
            else:
                tk.Frame(body, bg="#FFFFFF", height=6).grid(
                    row=3, column=0, sticky="ew")

            # Buttons — only where appropriate
            btn_col = tk.Frame(body, bg="#FFFFFF")
            btn_col.grid(row=0, column=1, rowspan=4, padx=(4, 8), sticky="e")

            if panel == "starting":
                # Pending today: only Grant
                tk.Button(btn_col, text="✓ Grant",
                          command=lambda rec=r: self._grant_access_record(rec),
                          bg="#1D4ED8", fg="white", relief="flat",
                          padx=8, pady=3, cursor="hand2",
                          font=(APP_FONT, 8, "bold")).pack(pady=1)

            elif panel == "ending":
                # Active ending today: Edit only (user decides if they want to remove)
                tk.Button(btn_col, text="✎ Edit",
                          command=lambda rec=r: self._edit_specific(rec),
                          bg="#6366F1", fg="white", relief="flat",
                          padx=8, pady=3, cursor="hand2",
                          font=(APP_FONT, 8)).pack(pady=1)

            elif panel == "soon":
                tk.Button(btn_col, text="🔁 Extend",
                          command=lambda rec=r: ExtendAccessDialog(
                              self._master, rec, on_save=self._on_record_saved),
                          bg="#CA8A04", fg="white", relief="flat",
                          padx=8, pady=3, cursor="hand2",
                          font=(APP_FONT, 8)).pack(pady=1)

            elif panel == "expired":
                # Expired: Remove Access + Edit
                tk.Button(btn_col, text="✕ Remove",
                          command=lambda rec=r: self._remove_access_record(rec),
                          bg="#DC2626", fg="white", relief="flat",
                          padx=8, pady=3, cursor="hand2",
                          font=(APP_FONT, 8, "bold")).pack(pady=1)
                tk.Button(btn_col, text="✎ Edit",
                          command=lambda rec=r: self._edit_specific(rec),
                          bg="#6366F1", fg="white", relief="flat",
                          padx=8, pady=3, cursor="hand2",
                          font=(APP_FONT, 8)).pack(pady=1)

            # Separator
            tk.Frame(frame, bg="#E2E8F0", height=1).pack(
                fill="x", padx=10, pady=(4, 0))

    # ── Records tab ──────────────────────────────────────────────────────

    def _build_records_tab(self, parent: tk.Frame):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)
        self._build_toolbar(parent)
        self._build_table(parent)
        self._update_toolbar_state()  # tree now exists
        self._apply_hidden_columns()

    def _build_toolbar(self, parent: tk.Frame):
        # Two-row toolbar
        bar = tk.Frame(parent, bg="#D1D9E3", relief="flat")
        bar.grid(row=0, column=0, sticky="ew")

        # ── Row 1: search + filter + CRUD ────────────────────────────────
        row1 = tk.Frame(bar, bg="#D1D9E3")
        row1.pack(fill="x")

        left = tk.Frame(row1, bg="#D1D9E3")
        left.pack(side="left", fill="y")

        tk.Label(left, text="Search:", bg="#D1D9E3",
                 font=(APP_FONT, 9)).pack(side="left", padx=(10, 3), pady=6)
        self._search_entry = tk.Entry(left, textvariable=self._search_var, width=18,
                 font=(APP_FONT, 9), relief="solid", bd=1,
                 )
        self._search_entry.pack(side="left", pady=6)

        tk.Label(left, text="  Status:", bg="#D1D9E3",
                 font=(APP_FONT, 9)).pack(side="left", padx=(8, 3))
        for val, lbl in [("all","All"), ("pending","Pending"),
                         ("active","Active"), ("removed","Removed"),
                         ("expired","Expired")]:
            tk.Radiobutton(left, text=lbl, value=val,
                           variable=self._filter_status,
                           command=self._refresh_table,
                           bg="#D1D9E3", font=(APP_FONT, 9),
                           ).pack(side="left", padx=2, pady=6)

        # CRUD buttons
        self._btn_grant  = tk.Button(left, text="✓ Grant",  command=self._grant_access,
                                      bg="#2563EB", fg="white", relief="flat",
                                      padx=8, pady=4, cursor="hand2", font=(APP_FONT, 9))
        self._btn_remove = tk.Button(left, text="✕ Remove", command=self._remove_access,
                                      bg="#DC2626", fg="white", relief="flat",
                                      padx=8, pady=4, cursor="hand2", font=(APP_FONT, 9))
        self._btn_edit   = tk.Button(left, text="✎ Edit",   command=self._edit_record,
                                      bg="#6366F1", fg="white", relief="flat",
                                      padx=8, pady=4, cursor="hand2", font=(APP_FONT, 9))
        self._btn_delete = tk.Button(left, text="🗑 Delete", command=self._delete_record,
                                      bg="#9CA3AF", fg="white", relief="flat",
                                      padx=8, pady=4, cursor="hand2", font=(APP_FONT, 9))

        tk.Button(left, text="+ Add", command=self._add_record,
                  bg="#059669", fg="white", relief="flat",
                  padx=8, pady=4, cursor="hand2",
                  font=(APP_FONT, 9, "bold"),
                  ).pack(side="left", padx=(12, 3), pady=6)
        for btn in (self._btn_grant, self._btn_remove,
                    self._btn_edit, self._btn_delete):
            btn.pack(side="left", padx=3, pady=6)

        # Right side of row1: export + feature buttons
        right1 = tk.Frame(row1, bg="#D1D9E3")
        right1.pack(side="right", fill="y")

        for text, fmt in [("⬇ PDF","pdf"), ("⬇ Excel","excel"), ("⬇ CSV","csv")]:
            tk.Button(right1, text=text,
                      command=lambda f=fmt: self._export(f),
                      bg="#4B5563", fg="white", relief="flat",
                      padx=8, pady=4, cursor="hand2",
                      font=(APP_FONT, 9),
                      ).pack(side="right", padx=3, pady=6)

        # ── Row 2: date range + feature buttons ──────────────────────────
        row2 = tk.Frame(bar, bg="#C8D1DC")
        row2.pack(fill="x")

        left2 = tk.Frame(row2, bg="#C8D1DC")
        left2.pack(side="left", fill="y")

        tk.Label(left2, text="End date from:", bg="#C8D1DC",
                 font=(APP_FONT, 8)).pack(side="left", padx=(10, 2), pady=4)
        tk.Entry(left2, textvariable=self._date_from_var, width=11,
                 font=(APP_FONT, 8), relief="solid", bd=1,
                 ).pack(side="left", pady=4)
        tk.Label(left2, text=" to:", bg="#C8D1DC",
                 font=(APP_FONT, 8)).pack(side="left", padx=(4, 2))
        tk.Entry(left2, textvariable=self._date_to_var, width=11,
                 font=(APP_FONT, 8), relief="solid", bd=1,
                 ).pack(side="left", pady=4)
        tk.Button(left2, text="✕ Clear dates",
                  command=self._clear_date_filter,
                  bg="#C8D1DC", relief="flat",
                  font=(APP_FONT, 8), cursor="hand2",
                  ).pack(side="left", padx=4)

        right2 = tk.Frame(row2, bg="#C8D1DC")
        right2.pack(side="right", fill="y")

        feature_btns = [
            ("📊 Groups",      self._show_group_summary),
            ("🕐 Audit Log",   self._show_audit_log),
            ("📥 Import Excel",self._show_excel_import),
            ("📋 Copy Record", self._copy_record),
            ("🔁 Extend",      self._extend_access),
            ("🔎 Check AD",    self._show_ad_check),
            ("✎ Rename User",  self._show_rename_user),
            ("👁 Columns",     self._show_column_toggle),
        ]
        for text, cmd in reversed(feature_btns):
            tk.Button(right2, text=text, command=cmd,
                      bg="#6B7280", fg="white", relief="flat",
                      padx=7, pady=3, cursor="hand2",
                      font=(APP_FONT, 8),
                      ).pack(side="right", padx=2, pady=3)


    def _build_table(self, parent: tk.Frame):
        frame = tk.Frame(parent, bg="#E8EDF2")
        frame.grid(row=1, column=0, sticky="nsew", padx=8, pady=(4, 4))
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        style = ttk.Style()
        style.configure("ADTable.Treeview",
                        background="#FFFFFF", fieldbackground="#FFFFFF",
                        foreground="#111827", rowheight=26,
                        font=("Sylfaen", 9))
        style.configure("ADTable.Treeview.Heading",
                        background="#DCE8F7", foreground="#093b99",
                        font=("Sylfaen", 9, "bold"), relief="flat")
        style.map("ADTable.Treeview",
                  background=[("selected", "#8aa7de")],
                  foreground=[("selected", "#000000")])

        cols = [c[0] for c in COLUMNS]
        self._tree = ttk.Treeview(frame, columns=cols, show="headings",
                                   style="ADTable.Treeview", selectmode="extended")

        for col_id, col_label, col_width in COLUMNS:
            self._tree.heading(col_id, text=col_label,
                               command=lambda c=col_id: self._sort_by(c))
            self._tree.column(col_id, width=col_width, minwidth=50, anchor="w")

        vsb = ttk.Scrollbar(frame, orient="vertical", command=self._tree.yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=self._tree.xview)
        self._tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        self._tree.bind("<Double-1>", lambda e: self._edit_record())
        self._tree.bind("<Button-1>", self._on_tree_click)
        self._tree.bind("<Motion>", self._on_tree_motion)
        self._tree.bind("<<TreeviewSelect>>", lambda e: self._update_toolbar_state())

        self._apply_status_tags()

        self._sort_col = "start_date"
        self._sort_asc = False

    def _update_toolbar_state(self):
        """Grey out / re-enable action buttons based on current selection."""
        records = self._selected_records()

        # Resolve per-action eligibility across all selected rows
        if not records:
            can_grant  = False
            can_remove = False
            can_edit   = False
            can_delete = False
        else:
            can_grant  = any(self._can_grant(r)  for r in records)
            can_remove = any(self._can_remove(r) for r in records)
            can_edit   = len(records) == 1 and self._can_edit(records[0])
            can_delete = any(self._can_delete(r) for r in records)

        def _apply(btn, enabled: bool, active_bg: str):
            if enabled:
                btn.config(state="normal", bg=active_bg,
                           fg="white", cursor="hand2")
            else:
                btn.config(state="disabled", bg="#D1D5DB",
                           fg="#9CA3AF", cursor="")

        _apply(self._btn_grant,  can_grant,  "#2563EB")
        _apply(self._btn_remove, can_remove, "#DC2626")
        _apply(self._btn_edit,   can_edit,   "#6366F1")
        _apply(self._btn_delete, can_delete, "#9CA3AF")

    def _apply_status_tags(self):
        """Apply status colour tags from config to the single Treeview."""
        from core.config import DEFAULT_CONFIG
        bg = self._config.get("status_colors", DEFAULT_CONFIG["status_colors"])
        fg = self._config.get("status_fg",     DEFAULT_CONFIG["status_fg"])

        # Map row_color_tag values → config key
        tag_map = {
            "pending":      "pending",
            "pending_today":"pending",
            "starts_today": "active",
            "active":       "active",
            "last_day":     "last_day",
            "expired":      "expired",
            "removed":      "removed",
            "default":      "active",
        }
        for tree_tag, cfg_key in tag_map.items():
            self._tree.tag_configure(
                tree_tag,
                background=bg.get(cfg_key, "#FFFFFF"),
                foreground=fg.get(cfg_key, "#111827"),
            )

    # ── Status bar ───────────────────────────────────────────────────────

    def _build_statusbar(self):
        bar = tk.Frame(self, bg="#D1D5DB")
        bar.grid(row=2, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)

        self._status_lbl = tk.Label(
            bar, text="Ready", bg="#D1D5DB", fg="#374151",
            font=(APP_FONT, 8), anchor="w", padx=10, pady=4,
        )
        self._status_lbl.grid(row=0, column=0, sticky="w")

        legend_frame = tk.Frame(bar, bg="#D1D5DB")
        legend_frame.grid(row=0, column=1, sticky="e", padx=6)
        for emoji, txt in [
            ("🔵", "Pending"),
            ("🟢", "Active"),
            ("🟠", "Last Day ‼"),
            ("🔴", "Expired"),
            ("⚪", "Removed"),
        ]:
            tk.Label(legend_frame, text=f" {emoji} {txt} ",
                     bg="#D1D5DB", fg="#374151",
                     font=(APP_FONT, 7), relief="solid", bd=1, padx=2,
                     ).pack(side="left", padx=2, pady=3)

        self._count_lbl = tk.Label(
            bar, text="", bg="#D1D5DB", fg="#374151",
            font=(APP_FONT, 8), padx=8,
        )
        self._count_lbl.grid(row=0, column=2, sticky="e")

        self._db_lbl = tk.Label(
            bar, text=f"🗄 {current_db_path()}", bg="#D1D5DB", fg="#374151",
            font=(APP_FONT, 8), padx=8,
        )
        self._db_lbl.grid(row=1, column=0, columnspan=3, sticky="w")

    # ================================================================== #
    #  Tab events
    # ================================================================== #

    def _on_tab_changed(self, event):
        try:
            tab = event.widget.tab("current", "text")
            st = cfg_module.load_ui_state()
            st["last_tab"] = "dashboard" if "Dashboard" in tab else "records"
            cfg_module.save_ui_state(st)
            if "Dashboard" in tab:
                self._refresh_dashboard()
        except Exception:
            pass

    # ================================================================== #
    #  Table management
    # ================================================================== #

    def _on_tree_motion(self, event):
        region = self._tree.identify_region(event.x, event.y)
        if region == "cell":
            col = self._tree.identify_column(event.x)
            try:
                col_idx = int(col.replace("#", "")) - 1
            except ValueError:
                col_idx = -1
            if 0 <= col_idx < len(COLUMNS):
                if COLUMNS[col_idx][0] == "jira_ticket" and \
                        self._config.get("jira_base_url", ""):
                    self._tree.config(cursor="hand2")
                    return
        self._tree.config(cursor="")

    def _on_tree_click(self, event):
        region = self._tree.identify_region(event.x, event.y)
        if region != "cell":
            return
        col = self._tree.identify_column(event.x)
        try:
            col_idx = int(col.replace("#", "")) - 1
        except ValueError:
            return
        if col_idx < 0 or col_idx >= len(COLUMNS):
            return
        if COLUMNS[col_idx][0] != "jira_ticket":
            return
        item = self._tree.identify_row(event.y)
        if not item:
            return
        r = next((rec for rec in self._records if rec.id == item), None)
        if not r:
            return
        base = self._config.get("jira_base_url", "").strip().rstrip("/")
        if not base:
            return
        import webbrowser
        webbrowser.open(f"{base}/{r.jira_ticket}")

    def _visible_records(self) -> list[AccessRecord]:
        status_filter = self._filter_status.get()
        query = self._search_var.get().strip().lower()
        date_from = self._date_from_var.get().strip()
        date_to   = self._date_to_var.get().strip()

        try:
            df = date.fromisoformat(date_from) if date_from else None
        except ValueError:
            df = None
        try:
            dt = date.fromisoformat(date_to) if date_to else None
        except ValueError:
            dt = None

        result = []
        for r in self._records:
            if status_filter != "all":
                if status_filter == "pending":
                    if r.status not in ("pending", "pending_today"):
                        continue
                elif status_filter == "active":
                    if r.status not in ("active", "paused"):
                        continue
                elif r.status != status_filter:
                    continue
            if query and not any(
                query in str(getattr(r, attr, "")).lower()
                for attr in ("display_name", "username", "jira_ticket",
                             "group_name", "notes")
            ):
                continue
            # Date range: filter by end_date
            if df or dt:
                try:
                    end = r.end
                    if df and end < df:
                        continue
                    if dt and end > dt:
                        continue
                except Exception:
                    pass
            result.append(r)

        def key(r):
            if self._sort_col == "duration_days":
                return r.duration_days
            if self._sort_col == "schedule":
                return self._automation_text(r).lower()
            return str(getattr(r, self._sort_col, "")).lower()

        result.sort(key=key, reverse=not self._sort_asc)
        return result

    def _clear_date_filter(self):
        self._date_from_var.set("")
        self._date_to_var.set("")


    _TAG_SQUARE = {}

    def _status_display(self, r: AccessRecord) -> str:
        return r.display_status()

    def _refresh_table(self):
        prev_sel = set(self._tree.selection())
        self._tree.delete(*self._tree.get_children())
        visible = self._visible_records()
        for r in visible:
            if r.status == "active" and r.is_expired:
                r.status = "expired"
            end_display = r.end_date if r.end_date else "All Time"
            dur = f"{r.duration_days}d" if r.end_date else "∞"
            self._tree.insert("", "end", iid=r.id, values=(
                r.display_name, r.username, r.jira_ticket, r.group_name,
                r.start_date, end_display, dur, r.display_status(),
                self._automation_text(r), r.notes,
            ), tags=(r.row_color_tag(),))
        keep = [iid for iid in prev_sel if self._tree.exists(iid)]
        if keep:
            self._tree.selection_set(keep)
        self._count_lbl.config(
            text=f"Showing {len(visible)} of {len(self._records)}")
        self._update_toolbar_state()

    @staticmethod
    def _automation_text(r: AccessRecord) -> str:
        if r.automation == "manual" or not r.automation:
            return ""
        parts = [AUTOMATION_SHORT.get(r.automation, r.automation)]
        if r.times_text():
            parts.append(r.times_text())
        if r.is_recurring:
            parts.append(r.schedule_text())
        return " · ".join(parts)

    def _refresh_all(self):
        self._refresh_table()
        self._refresh_dashboard()

    def _sort_by(self, col: str):
        if self._sort_col == col:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_col = col
            self._sort_asc = True
        for col_id, col_label, _ in COLUMNS:
            arrow = ("  ▲" if self._sort_asc else "  ▼") if col_id == self._sort_col else ""
            self._tree.heading(col_id, text=col_label + arrow)
        self._refresh_table()

    def _selected_records(self) -> list[AccessRecord]:
        """All currently selected rows."""
        sel = self._tree.selection()
        if not sel:
            return []
        sel_set = set(sel)
        return [r for r in self._records if r.id in sel_set]

    def _selected_record(self) -> AccessRecord | None:
        """First selected record — used by edit/delete."""
        records = self._selected_records()
        return records[0] if records else None

    # ================================================================== #
    #  CRUD
    # ================================================================== #

    def _add_record(self):
        if not self._config.get("allowed_groups"):
            messagebox.showwarning(
                "No Groups Configured",
                "Please configure allowed groups in Settings before adding records.",
                parent=self._master)
            return
        AccessRecordDialog(self._master, self._config, self._connector,
                           on_save=self._on_record_saved_with_dupe_check,
                           on_save_many=self._on_records_saved_many)

    def _on_record_saved_with_dupe_check(self, r: AccessRecord):
        """Check for duplicate active user+group before saving a new record."""
        existing_ids = [rec.id for rec in self._records]
        if r.id not in existing_ids:  # new record only
            dupes = [
                rec for rec in self._records
                if rec.username.lower() == r.username.lower()
                and rec.group_name == r.group_name
                and rec.status in ("active", "starts_today", "last_day", "pending",
                                   "pending_today")
                and rec.id != r.id
            ]
            if dupes:
                d = dupes[0]
                if not messagebox.askyesno(
                    "Duplicate Detected",
                    f"⚠  '{r.username}' already has an entry for '{r.group_name}':\n\n"
                    f"  Status: {d.display_status()}\n"
                    f"  Period: {d.start_date} → {d.end_date or 'All Time'}\n\n"
                    "Save anyway?",
                    parent=self._master):
                    return
        self._on_record_saved(r)

    def _on_records_saved_many(self, records: list[AccessRecord]):
        """Save a series of single-day records in one transaction."""
        if not records:
            return
        first = records[0]
        days = {r.start_date for r in records}
        clash = [
            o for o in self._records
            if o.username.lower() == first.username.lower()
            and o.group_name == first.group_name
            and o.status in ("active", "starts_today", "last_day", "pending",
                             "pending_today", "paused")
            and any(o.start_date <= d <= (o.end_date or "9999-12-31") for d in days)
        ]
        if clash and not messagebox.askyesno(
                "Overlapping records",
                f"⚠  '{first.username}' already has {len(clash)} record(s) for "
                f"'{first.group_name}' covering some of these days, e.g.\n\n"
                f"  {clash[0].start_date} → {clash[0].end_date or 'All Time'}  "
                f"({clash[0].display_status()})\n\nCreate the new records anyway?",
                parent=self._master):
            return
        from core.models import save_many
        try:
            save_many(records, performed_by=self._bound_username)
        except DatabaseUnavailable as e:
            messagebox.showerror("Not saved", f"{e}\n\nNothing was saved.",
                                 parent=self._master)
            return
        self._reload_from_db(quiet=True)
        self._set_status(f"Created {len(records)} records: {first.display_name} → "
                         f"{first.group_name} ({records[0].start_date} … {records[-1].start_date})")

    # ── New Feature Methods ──────────────────────────────────────────────

    def _copy_record(self):
        r = self._selected_record()
        if not r:
            messagebox.showinfo("Select a record",
                                "Select a row to duplicate.", parent=self._master)
            return
        import copy as _copy
        new_r = _copy.copy(r)
        new_r.id = str(uuid.uuid4())
        new_r.status = "pending"
        new_r.created_at = datetime.now().isoformat(timespec="seconds")
        new_r.removed_at = ""
        if hasattr(new_r, "_orig"):
            del new_r._orig          # brand-new record: no conflict check
        AccessRecordDialog(self._master, self._config, self._connector,
                           on_save=self._on_record_saved_with_dupe_check,
                           record=new_r, on_save_many=self._on_records_saved_many,
                           allow_split=True)

    def _extend_access(self):
        r = self._selected_record()
        if not r:
            messagebox.showinfo("Select a record",
                                "Select an active record to extend.", parent=self._master)
            return
        if r.status not in ("active", "starts_today", "last_day", "expired", "paused"):
            messagebox.showwarning("Cannot Extend",
                                   "Only active, paused or expired records can be extended.",
                                   parent=self._master)
            return
        ExtendAccessDialog(self._master, r,
                           on_save=self._on_record_saved)

    def _show_ad_check(self):
        if not self._connector or not self._connector.is_connected:
            messagebox.showerror("Not Connected", "Connect to LDAP first.",
                                 parent=self._master)
            return
        ADCheckDialog(self._master, self._records, self._connector,
                      self._bound_username,
                      on_changed=lambda: self._reload_from_db(quiet=True))

    def _show_rename_user(self):
        r = self._selected_record()
        RenameUserDialog(self._master, self._records, self._connector,
                         self._bound_username,
                         on_changed=lambda: self._reload_from_db(quiet=True),
                         initial=r.username if r else "")

    def _show_group_summary(self):
        GroupSummaryDialog(self._master, self._records)

    def _show_audit_log(self):
        r = self._selected_record()
        AuditLogDialog(self._master, record=r)  # None = show all

    def _show_excel_import(self):
        def _on_import():
            self._records = load_records()
            self._refresh_all()
        ExcelImportDialog(self._master, on_import=_on_import)

    def _apply_hidden_columns(self):
        """Apply persisted hidden column widths on startup."""
        for col_id, col_label, col_width in COLUMNS:
            hidden = col_id in self._hidden_cols
            var = self._col_visible.setdefault(col_id, tk.BooleanVar(value=not hidden))
            self._tree.column(col_id,
                              width=0 if hidden else col_width,
                              minwidth=0 if hidden else 50,
                              stretch=not hidden)



    _DARK  = {"bg":"#1E293B","fg":"#E2E8F0","entry_bg":"#334155",
               "btn_bg":"#334155","sel":"#3B82F6","topbar":"#0F172A",
               "toolbar":"#1E293B"}
    _LIGHT = {"bg":"#F0F2F5","fg":"#111827","entry_bg":"#FFFFFF",
               "btn_bg":"#6B7280","sel":"#8aa7de","topbar":"#1E3A5F",
               "toolbar":"#D1D9E3"}

    def _toggle_dark_mode(self):
        dark = not self._dark_mode.get()
        self._dark_mode.set(dark)
        theme = self._DARK if dark else self._LIGHT
        self._apply_theme(self._master, theme)

    def _apply_theme(self, widget, theme: dict):
        wtype = widget.winfo_class()
        try:
            if wtype in ("Frame", "Toplevel", "Tk"):
                widget.config(bg=theme["bg"])
            elif wtype == "Label":
                widget.config(bg=theme["bg"], fg=theme["fg"])
            elif wtype == "Button":
                widget.config(bg=widget.cget("bg"))  # preserve colour
            elif wtype == "Entry":
                widget.config(bg=theme["entry_bg"], fg=theme["fg"],
                               insertbackground=theme["fg"])
            elif wtype == "Radiobutton":
                widget.config(bg=theme["bg"], fg=theme["fg"],
                               selectcolor=theme["bg"])
            elif wtype == "Checkbutton":
                widget.config(bg=theme["bg"], fg=theme["fg"],
                               selectcolor=theme["bg"])
        except Exception:
            pass
        for child in widget.winfo_children():
            self._apply_theme(child, theme)
        # Treeview
        try:
            style = ttk.Style()
            bg = theme["entry_bg"] if theme == self._DARK else "#FFFFFF"
            style.configure("ADTable.Treeview",
                            background=bg, fieldbackground=bg,
                            foreground=theme["fg"])
        except Exception:
            pass

    # ── Column visibility toggle ─────────────────────────────────────────

    def _show_column_toggle(self):
        win = tk.Toplevel(self._master)
        win.title("Show / Hide Columns")
        win.resizable(False, False)
        win.grab_set()
        win.transient(self._master)
        win.configure(bg="#F0F2F5")

        tk.Label(win, text="Toggle column visibility",
                 bg="#F0F2F5", font=(APP_FONT, 10, "bold"),
                 pady=10, padx=14).pack(anchor="w")

        for col_id, col_label, col_width in COLUMNS:
            var = self._col_visible.setdefault(col_id, tk.BooleanVar(
                value=col_id not in self._hidden_cols))
            def _on_toggle(cid=col_id, v=var, w=col_width):
                hidden = not v.get()
                self._hidden_cols.discard(cid) if not hidden else self._hidden_cols.add(cid)
                set_column_hidden(cid, hidden)
                self._tree.column(cid, width=0 if hidden else w,
                                  minwidth=0 if hidden else 50,
                                  stretch=not hidden)
            tk.Checkbutton(win, text=col_label,
                           variable=var, command=_on_toggle,
                           bg="#F0F2F5", font=(APP_FONT, 9)
                           ).pack(anchor="w", padx=20, pady=2)

        tk.Button(win, text="Close", command=win.destroy,
                  bg="#6B7280", fg="white", relief="flat",
                  padx=12, pady=5, cursor="hand2",
                  font=(APP_FONT, 9)).pack(pady=8)

        from ui.record_dialog import _center_on_parent
        win.wait_visibility()
        _center_on_parent(win, self._master)
        win.lift()


    def _edit_record(self):
        r = self._selected_record()
        if not r:
            messagebox.showinfo("Select a record", "Select a row to edit.",
                                parent=self._master)
            return
        self._edit_specific(r)
    def _edit_specific(self, r: AccessRecord):
        if not self._can_edit(r):
            return
        notes_only = r.status not in self._FULL_EDIT
        AccessRecordDialog(self._master, self._config, self._connector,
                           on_save=self._on_record_saved, record=r,
                           notes_only=notes_only)

    def _on_record_saved(self, r: AccessRecord):
        old_username = (getattr(r, "_orig", None) or {}).get("username", r.username)
        if r.status == "expired" and r.end_date:
            try:
                if r.end >= date.today():
                    r.status = "active"        # extended past today again
            except Exception:
                pass
        try:
            save_record(r, performed_by=self._bound_username)   # write to DB first
        except EditConflict as e:
            messagebox.showwarning(
                "Changed by someone else",
                f"{e}\n\nYour change was NOT saved. The latest data has been "
                "loaded — please make your change again.",
                parent=self._master)
            self._reload_from_db(quiet=True)
            return
        except DatabaseUnavailable as e:
            messagebox.showerror(
                "Not saved",
                f"{e}\n\nThe record was NOT saved. Try again when the share is reachable.",
                parent=self._master)
            self._reload_from_db(quiet=True)   # drop the unsaved in-memory change
            return
        existing_ids = [rec.id for rec in self._records]
        if r.id in existing_ids:
            self._records[existing_ids.index(r.id)] = r
        else:
            self._records.append(r)
        self._db_fingerprint = self._read_fingerprint()
        self._refresh_all()
        self._set_status(f"Record saved: {r.display_name} → {r.group_name}")

        # Username changed → offer to apply it to the user's other records too
        if old_username and old_username.lower() != r.username.lower():
            others = [o for o in self._records
                      if o.id != r.id and o.username.lower() == old_username.lower()]
            if others and messagebox.askyesno(
                    "Rename other records?",
                    f"{len(others)} other record(s) still use '{old_username}'.\n\n"
                    f"Change them to '{r.username}' as well?",
                    parent=self._master):
                n = rename_username(old_username, r.username, "", self._bound_username)
                self._reload_from_db(quiet=True)
                self._set_status(f"Username {old_username} → {r.username} on {n + 1} record(s)")

    def _delete_record(self):
        r = self._selected_record()
        if not r:
            messagebox.showinfo("Select a record", "Select a row to delete.",
                                parent=self._master)
            return
        if not self._can_delete(r):
            messagebox.showwarning(
                "Cannot Delete",
                f"Records with status '{r.display_status()}' cannot be deleted.\n\n"
                f"• Active / Last Day / Expired → remove access from AD first\n"
                f"• Removed → record is read-only once access has been removed",
                parent=self._master)
            return
        if not messagebox.askyesno(
            "Delete",
            f"Delete record for {r.display_name} / {r.group_name}?\n"
            "This does NOT affect AD group membership.",
            parent=self._master):
            return
        try:
            delete_record(r.id, performed_by=self._bound_username)
        except DatabaseUnavailable as e:
            messagebox.showerror("Not deleted", str(e), parent=self._master)
            return
        self._records = [rec for rec in self._records if rec.id != r.id]
        self._db_fingerprint = self._read_fingerprint()
        self._refresh_all()
        self._set_status("Record deleted.")

    # ================================================================== #
    #  Status rules
    # ================================================================== #

    _GRANTABLE  = {"pending", "pending_today", "paused"}
    _REMOVABLE  = {"active", "starts_today", "last_day", "expired", "paused"}
    _DELETABLE  = {"pending", "pending_today"}
    # Every status can be opened: non-pending ones allow Username, Display
    # Name, Automation and Notes only (usernames can change in AD over time).
    _EDITABLE   = {"pending", "pending_today", "active", "starts_today", "last_day",
                   "expired", "paused", "removed"}
    _FULL_EDIT  = {"pending", "pending_today"}   # all fields editable
    # non-pending statuses: notes only

    def _can_grant(self, r: AccessRecord) -> bool:
        return r.status in self._GRANTABLE

    def _can_remove(self, r: AccessRecord) -> bool:
        return r.status in self._REMOVABLE

    def _can_delete(self, r: AccessRecord) -> bool:
        return r.status in self._DELETABLE

    def _can_edit(self, r: AccessRecord) -> bool:
        return r.status in self._EDITABLE

    # ================================================================== #
    #  AD Access Operations
    # ================================================================== #

    def _grant_access(self):
        all_selected = self._selected_records()
        if not all_selected:
            messagebox.showinfo("Select records",
                                "Select one or more records to grant access.\n"
                                "Use Ctrl+click or Shift+click to select multiple.",
                                parent=self._master)
            return

        # Filter to grantable only
        records = [r for r in all_selected if self._can_grant(r)]
        blocked = [r for r in all_selected if not self._can_grant(r)]

        if blocked and not records:
            statuses = ", ".join(sorted({r.status for r in blocked}))
            messagebox.showwarning(
                "Cannot Grant",
                f"Grant is only available for Pending records.\n\n"
                f"Selected record(s) have status: {statuses}\n\n"
                f"• Active / Last Day → use Remove Access\n"
                f"• Expired → use Remove Access\n"
                f"• Removed → no action needed",
                parent=self._master)
            return

        if blocked:
            skipped = "\n".join(f"  ⚠ {r.display_name} ({r.status})" for r in blocked)
            if not messagebox.askyesno(
                "Some records skipped",
                f"{len(blocked)} record(s) cannot be granted and will be skipped:\n{skipped}\n\n"
                f"Continue granting {len(records)} eligible record(s)?",
                parent=self._master):
                return

        if not self._connector or not self._connector.is_connected:
            messagebox.showerror("Not Connected", "Not connected to LDAP. Check Settings.",
                                 parent=self._master)
            return

        names = "\n".join(f"  • {r.display_name}  →  {r.group_name}" for r in records)
        if not messagebox.askyesno(
            "Grant Access",
            f"Add {len(records)} user(s) to their AD groups?\n\n{names}",
            parent=self._master):
            return

        self._set_status(f"Granting access for {len(records)} record(s)…")
        self._run_bulk_ldap(records, action="grant")

    def _grant_access_record(self, r: AccessRecord):
        """Single-record grant — used from dashboard cards."""
        if not self._can_grant(r):
            messagebox.showwarning("Cannot Grant",
                                   f"This record has status '{r.status}' and cannot be granted.",
                                   parent=self._master)
            return
        if not self._connector or not self._connector.is_connected:
            messagebox.showerror("Not Connected", "Not connected to LDAP. Check Settings.",
                                 parent=self._master)
            return
        if not messagebox.askyesno(
            "Grant Access",
            f"Add '{r.username}' to group '{r.group_name}' in Active Directory?",
            parent=self._master):
            return
        self._set_status(f"Adding {r.username} to {r.group_name}…")
        self._run_bulk_ldap([r], action="grant")

    def _remove_access(self):
        all_selected = self._selected_records()
        if not all_selected:
            messagebox.showinfo("Select records",
                                "Select one or more records to remove access.\n"
                                "Use Ctrl+click or Shift+click to select multiple.",
                                parent=self._master)
            return

        records = [r for r in all_selected if self._can_remove(r)]
        blocked = [r for r in all_selected if not self._can_remove(r)]

        if blocked and not records:
            statuses = ", ".join(sorted({r.status for r in blocked}))
            messagebox.showwarning(
                "Cannot Remove",
                f"Remove Access is only available for Active or Expired records.\n\n"
                f"Selected record(s) have status: {statuses}\n\n"
                f"• Pending → use Grant Access first\n"
                f"• Removed → already removed",
                parent=self._master)
            return

        if blocked:
            skipped = "\n".join(f"  ⚠ {r.display_name} ({r.status})" for r in blocked)
            if not messagebox.askyesno(
                "Some records skipped",
                f"{len(blocked)} record(s) will be skipped:\n{skipped}\n\n"
                f"Continue removing {len(records)} eligible record(s)?",
                parent=self._master):
                return

        if not self._connector or not self._connector.is_connected:
            messagebox.showerror("Not Connected", "Not connected to LDAP. Check Settings.",
                                 parent=self._master)
            return

        names = "\n".join(f"  • {r.display_name}  →  {r.group_name}" for r in records)
        if not messagebox.askyesno(
            "Remove Access",
            f"Remove {len(records)} user(s) from their AD groups?\n\n{names}",
            parent=self._master):
            return

        self._set_status(f"Removing access for {len(records)} record(s)…")
        self._run_bulk_ldap(records, action="remove")

    def _remove_access_record(self, r: AccessRecord):
        """Single-record remove — used from dashboard cards."""
        if not self._can_remove(r):
            messagebox.showwarning("Cannot Remove",
                                   f"This record has status '{r.status}' and access cannot be removed.",
                                   parent=self._master)
            return
        if not self._connector or not self._connector.is_connected:
            messagebox.showerror("Not Connected", "Not connected to LDAP. Check Settings.",
                                 parent=self._master)
            return
        if not messagebox.askyesno(
            "Remove Access",
            f"Remove '{r.username}' from group '{r.group_name}' in Active Directory?",
            parent=self._master):
            return
        self._set_status(f"Removing {r.username} from {r.group_name}…")
        self._run_bulk_ldap([r], action="remove")

    # ================================================================== #
    #  Bulk LDAP worker
    # ================================================================== #

    def _run_bulk_ldap(self, records: list[AccessRecord], action: str):
        """Process grant or remove for a list of records in a background thread."""

        def _run():
            succeeded, failed = [], []
            changed = []
            save_failed = []
            for r in records:
                try:
                    try:
                        fresh = get_record(r.id) or r     # latest copy from DB
                    except Exception:
                        fresh = r
                    note = access_ops.apply(self._connector, fresh, action)
                    arrow = "→" if action == "grant" else "←"
                    extra = f"  ({note})" if note else ""
                    succeeded.append(f"{fresh.display_name} {arrow} {fresh.group_name}{extra}")
                    changed.append(fresh)
                except LDAPError as e:
                    failed.append(f"{r.display_name}: {e}")
                    continue
                except Exception as e:
                    failed.append(f"{r.display_name}: {e}")
                    continue
                # AD has changed — save even if someone edited meanwhile.
                # If the share is down, tell the user loudly.
                try:
                    save_record(fresh, performed_by=self._bound_username,
                                action=action, force=True, detail=note)
                except Exception as e:
                    save_failed.append(f"{fresh.display_name} → {fresh.status}: {e}")
            notifier.access_changed(self._config, action, changed, self._bound_username)

            def _done():
                self._reload_from_db(quiet=True)
                if save_failed:
                    messagebox.showerror(
                        "AD changed but DB NOT updated",
                        "These changes were made in Active Directory but could not "
                        "be written to the database (network share unreachable):\n\n"
                        + "\n".join(save_failed[:15]) +
                        "\n\nDo NOT repeat the action. Re-open the app when the share "
                        "is back and correct these records' status manually.",
                        parent=self._master)
                verb = "granted" if action == "grant" else "removed"
                status_msg = f"✓ {len(succeeded)} access {verb}"
                if failed:
                    status_msg += f",  {len(failed)} failed"
                self._set_status(status_msg)

                if succeeded and not failed:
                    lines = "\n".join(f"  ✓  {s}" for s in succeeded)
                    messagebox.showinfo(
                        f"Access {verb.capitalize()}",
                        f"Completed {len(succeeded)} record(s):\n\n{lines}",
                        parent=self._master)
                elif failed:
                    ok_lines  = "\n".join(f"  ✓  {s}" for s in succeeded)
                    err_lines = "\n".join(f"  ✗  {f}" for f in failed)
                    parts = []
                    if ok_lines:
                        parts.append(f"Succeeded ({len(succeeded)}):\n{ok_lines}")
                    parts.append(f"Failed ({len(failed)}):\n{err_lines}")
                    messagebox.showwarning(
                        "Partial Completion",
                        "\n\n".join(parts),
                        parent=self._master)

            self.after(0, _done)

        threading.Thread(target=_run, daemon=True).start()

    # ================================================================== #
    #  Export
    # ================================================================== #

    def _export(self, fmt: str):
        records = self._visible_records()
        if not records:
            messagebox.showinfo("No Data", "No records to export.",
                                parent=self._master)
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        if fmt == "csv":
            default = f"ad_access_{ts}.csv"
            ftype = [("CSV files", "*.csv"), ("All files", "*.*")]
        elif fmt == "excel":
            default = f"ad_access_{ts}.xlsx"
            ftype = [("Excel files", "*.xlsx"), ("All files", "*.*")]
        else:
            default = f"ad_access_{ts}.pdf"
            ftype = [("PDF files", "*.pdf"), ("All files", "*.*")]
        path = filedialog.asksaveasfilename(
            initialfile=default, filetypes=ftype,
            defaultextension=default.rsplit(".", 1)[-1],
            parent=self._master)
        if not path:
            return
        try:
            if fmt == "csv":
                out = exporter.export_csv(records, path)
            elif fmt == "excel":
                out = exporter.export_excel(records, path)
            else:
                out = export_pdf(records, path)
            self._set_status(f"Exported {len(records)} records → {out}")
            messagebox.showinfo("Export Complete", f"Exported to:\n{out}",
                                parent=self._master)
        except Exception as e:
            messagebox.showerror("Export Error", str(e), parent=self._master)

    # ================================================================== #
    #  LDAP connectivity
    # ================================================================== #

    def _try_connect_background(self):
        if not self._config.get("ldap", {}).get("server"):
            self._set_conn_status(False, "No server configured")
            return
        self._set_conn_status(None, "Connecting…")

        def _run():
            try:
                c = ADConnector(self._config)
                c.connect()
                self._connector = c
                self.after(0, lambda: self._set_conn_status(True))
            except Exception as e:
                msg = str(e)[:60]
                self.after(0, lambda msg=msg: self._set_conn_status(False, msg))

        threading.Thread(target=_run, daemon=True).start()

    def _set_conn_status(self, ok, msg=""):
        if ok is True:
            who = (self._connector.bound_as or "Windows user") if self._connector else ""
            self._bound_username = who   # store for audit log
            label = f"● Connected  ({who})" if who else "● Connected"
            self._conn_lbl.config(text=label, fg="#4ADE80")
            self._set_status(f"Connected as {who}" if who else "Connected to LDAP")
        elif ok is False:
            txt = f"● Disconnected — {msg}" if msg else "● Disconnected"
            self._conn_lbl.config(text=txt, fg="#F87171")
        else:
            self._conn_lbl.config(text=f"● {msg}", fg="#FCD34D")

    # ================================================================== #
    #  Settings
    # ================================================================== #

    def _open_settings(self):
        def on_save(new_cfg):
            self._config = new_cfg
            self._apply_status_tags()
            self._reload_from_db(quiet=True)   # picks up JSON import / clear-all
            self._try_connect_background()
        SettingsDialog(self._master, self._config,
                       on_save=on_save, connector=self._connector)

    # ================================================================== #
    #  Expiry & scheduled refresh
    # ================================================================== #

    def _schedule_expiry_check(self):
        try:
            self._reload_if_changed()
            self._check_expiry()
            self._run_scheduler()
            self._maybe_send_digest()
        except Exception as e:      # never let the timer die
            self._set_db_state(False, str(e))
        finally:
            self._expiry_job = self.after(60_000, self._schedule_expiry_check)

    def _run_scheduler(self):
        """Automatic grant/remove — in a background thread; only the PC that
        holds the shared lease actually acts (see scheduler.py)."""
        if self._sched_running or not self._db_ok:
            return
        if not self._connector or not self._connector.is_connected:
            return
        if not any(r.automation != "manual" for r in self._records):
            return
        self._sched_running = True
        records = list(self._records)
        box: dict = {}

        def _run():
            try:
                box["res"] = scheduler.run_cycle(records, self._connector,
                                                 self._bound_username)
            except Exception as e:
                box["err"] = e

        threading.Thread(target=_run, daemon=True, name="scheduler").start()

        def _poll():
            if "res" not in box and "err" not in box:
                self.after(500, _poll)
                return
            self._sched_running = False
            if "err" in box:
                self._set_status(f"Automation error: {box['err']}")
                return
            res = box["res"]
            if res.done:
                by_action: dict[str, list] = {}
                for a, r, _n in res.done:
                    by_action.setdefault(a, []).append(r)
                for a, recs in by_action.items():
                    notifier.access_changed(self._config, a, recs, "", automatic=True)
                self._reload_from_db(quiet=True)
                self._set_status("Automation: " + ", ".join(
                    f"{len(v)} {k}" for k, v in by_action.items()))
            if res.failed:
                notifier.automation_failed(self._config, res.failed)
                self._set_status(f"⚠ Automation: {len(res.failed)} action(s) failed — "
                                 "see Audit Log")
        _poll()

    def _maybe_send_digest(self):
        es = notifier.settings(self._config)
        if not (es["enabled"] and es["notify_expiring"] and self._db_ok):
            return
        now = datetime.now()
        if now.hour < 8:
            return
        today = date.today()
        days = int(self._config.get("expiry_warning_days", 3) or 3)
        soon = scheduler.expiring_soon(self._records, days, today)
        ending = [r for r in self._records
                  if r.status == "active" and r.end_date and r.end == today]
        expired = [r for r in self._records if r.status == "expired"]
        if not (soon or ending or expired):
            return
        if not claim_once("email_digest_date", today.isoformat()):
            return          # another PC already sent today's summary
        notifier.expiry_digest(self._config, soon, ending, expired, days)

    def _read_fingerprint(self):
        """Cheap 'has anyone changed the DB?' check (every save/delete writes
        an audit row)."""
        with _db() as conn:
            a = conn.execute("SELECT COALESCE(MAX(id),0) FROM audit_log").fetchone()[0]
            n = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        return (a, n)

    def _reload_from_db(self, quiet: bool = False):
        try:
            self._records = load_records()
            self._db_fingerprint = self._read_fingerprint()
            self._set_db_state(True)
            self._refresh_all()
        except DatabaseUnavailable as e:
            self._set_db_state(False, str(e))
            if not quiet:
                raise

    def _reload_if_changed(self):
        """Pick up changes made by colleagues using the same DB."""
        try:
            fp = self._read_fingerprint()
        except DatabaseUnavailable as e:
            self._set_db_state(False, str(e))
            return
        self._set_db_state(True)
        if fp != self._db_fingerprint:
            self._reload_from_db(quiet=True)
            self._set_status("Database changed by another user — reloaded.")

    def _set_db_state(self, ok: bool, msg: str = ""):
        if ok == self._db_ok:
            return
        self._db_ok = ok
        if ok:
            self._db_lbl.config(text=f"🗄 {current_db_path()}", fg="#374151", bg="#D1D5DB")
            self._set_status("Database reachable again.")
        else:
            self._db_lbl.config(
                text=f"⚠ Database unreachable — retrying every minute ({current_db_path()})",
                fg="#FFFFFF", bg="#DC2626")

    def _check_expiry(self):
        if not self._db_ok:
            return
        today = date.today()
        changed = []
        for r in self._records:
            if r.status == "active" and r.is_expired:
                r.status = "expired"
                changed.append(r)
            elif r.status == "pending" and r.start == today:
                r.status = "pending_today"
                changed.append(r)
            elif r.status == "pending_today" and r.start != today:
                r.status = "pending"
                changed.append(r)
        if changed:
            # one transaction for all of them (much faster on the share);
            # records someone else changed meanwhile are skipped
            from core.models import save_many
            save_many(changed, performed_by="system (auto status)")
            self._db_fingerprint = self._read_fingerprint()
            self._refresh_all()

    # ================================================================== #
    #  Helpers
    # ================================================================== #

    def _set_status(self, msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        self._status_lbl.config(text=f"[{ts}]  {msg}")
