"""Dialog for adding or editing an access record — with calendar and autocomplete"""

from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import date, timedelta
import calendar
import threading
import uuid

from core.models import AccessRecord, AUTOMATION_LABELS, WEEKDAY_NAMES, parse_hhmm


# ══════════════════════════════════════════════════════════════════════════════
#  Calendar Picker Popup
# ══════════════════════════════════════════════════════════════════════════════

def _center_on_parent(win: tk.Toplevel, parent: tk.Widget) -> None:
    """Position a Toplevel centered over the root application window."""
    win.update_idletasks()
    # Always use the root window (walk up to find tk.Tk)
    root = parent
    while root.master is not None:
        root = root.master

    rx = root.winfo_x()
    ry = root.winfo_y()
    rw = root.winfo_width()
    rh = root.winfo_height()
    ww = win.winfo_width()
    wh = win.winfo_height()

    x = rx + (rw - ww) // 2
    y = ry + (rh - wh) // 2

    # Keep fully on screen
    sw = win.winfo_screenwidth()
    sh = win.winfo_screenheight()
    x = max(0, min(x, sw - ww))
    y = max(0, min(y, sh - wh))

    win.geometry(f"+{x}+{y}")


class CalendarPicker(tk.Toplevel):
    """A popup calendar that sets a StringVar in YYYY-MM-DD format."""

    def __init__(self, parent, var: tk.StringVar, title: str = "Pick a date"):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.grab_set()
        self.transient(parent)
        self.configure(bg="#F0F2F5")
        self._var = var
        self._parent = parent

        try:
            d = date.fromisoformat(var.get())
        except ValueError:
            d = date.today()
        self._year  = d.year
        self._month = d.month

        self._build()
        self.wait_visibility()
        _center_on_parent(self, parent)
        self.lift()

    # ------------------------------------------------------------------ #

    def _build(self):
        # Header: prev ◀  Month Year  ▶ next
        hdr = tk.Frame(self, bg="#1E3A5F")
        hdr.pack(fill="x")

        tk.Button(hdr, text="◀", command=self._prev_month,
                  bg="#1E3A5F", fg="white", relief="flat",
                  font=(APP_FONT, 11, "bold"), cursor="hand2",
                  padx=10, pady=4).pack(side="left")

        self._hdr_lbl = tk.Label(hdr, text="", bg="#1E3A5F", fg="white",
                                  font=(APP_FONT, 10, "bold"), width=18)
        self._hdr_lbl.pack(side="left", expand=True)

        tk.Button(hdr, text="▶", command=self._next_month,
                  bg="#1E3A5F", fg="white", relief="flat",
                  font=(APP_FONT, 11, "bold"), cursor="hand2",
                  padx=10, pady=4).pack(side="right")

        # Day-of-week headers
        dow_frame = tk.Frame(self, bg="#DCE8F7")
        dow_frame.pack(fill="x")
        for i, d in enumerate(["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]):
            fg = "#DC2626" if i >= 5 else "#093b99"
            tk.Label(dow_frame, text=d, width=4, bg="#DCE8F7", fg=fg,
                     font=(APP_FONT, 9, "bold"), pady=4).grid(
                row=0, column=i, padx=1)

        # Grid of day buttons
        self._grid_frame = tk.Frame(self, bg="#F0F2F5")
        self._grid_frame.pack(padx=4, pady=4)

        # Today button
        tk.Button(self, text="Today",
                  command=self._pick_today,
                  bg="#2563EB", fg="white", relief="flat",
                  font=(APP_FONT, 9), cursor="hand2",
                  padx=10, pady=4).pack(pady=(0, 6))

        self._draw_grid()

    def _draw_grid(self):
        for w in self._grid_frame.winfo_children():
            w.destroy()

        self._hdr_lbl.config(
            text=f"{calendar.month_name[self._month]}  {self._year}")

        today = date.today()
        try:
            selected = date.fromisoformat(self._var.get())
        except ValueError:
            selected = None

        cal = calendar.monthcalendar(self._year, self._month)
        for week_idx, week in enumerate(cal):
            for day_idx, day in enumerate(week):
                if day == 0:
                    tk.Label(self._grid_frame, text="", width=4, bg="#F0F2F5",
                             ).grid(row=week_idx, column=day_idx, padx=1, pady=1)
                    continue
                d = date(self._year, self._month, day)
                is_selected = (d == selected)
                is_today    = (d == today)
                is_weekend  = day_idx >= 5

                bg = "#2563EB" if is_selected else \
                     "#DBEAFE" if is_today else \
                     "#F9FAFB"
                fg = "white"   if is_selected else \
                     "#1E40AF" if is_today else \
                     "#DC2626" if is_weekend else \
                     "#111827"
                relief = "flat"
                font   = (APP_FONT, 9, "bold") if is_today or is_selected \
                         else (APP_FONT, 9)

                btn = tk.Button(
                    self._grid_frame, text=str(day),
                    width=3, bg=bg, fg=fg, relief=relief,
                    font=font, cursor="hand2",
                    command=lambda d=d: self._pick(d),
                )
                btn.grid(row=week_idx, column=day_idx, padx=1, pady=1, ipady=3)

    def _prev_month(self):
        if self._month == 1:
            self._month, self._year = 12, self._year - 1
        else:
            self._month -= 1
        self._draw_grid()

    def _next_month(self):
        if self._month == 12:
            self._month, self._year = 1, self._year + 1
        else:
            self._month += 1
        self._draw_grid()

    def _pick(self, d: date):
        self._var.set(d.isoformat())
        self.destroy()

    def _pick_today(self):
        self._pick(date.today())


# ══════════════════════════════════════════════════════════════════════════════
#  Username autocomplete widget
# ══════════════════════════════════════════════════════════════════════════════

class AutocompleteEntry(tk.Entry):
    """Entry with a dropdown suggestion list populated via a callback."""

    def __init__(self, master, textvariable: tk.StringVar,
                 fetch_fn, on_select=None, **kwargs):
        super().__init__(master, textvariable=textvariable, **kwargs)
        self._var       = textvariable
        self._fetch_fn  = fetch_fn
        self._on_select = on_select
        self._listbox   = None
        self._listbox_win = None
        self._after_id  = None
        self._suppress  = False   # True while we're setting value programmatically
        self._selected  = False   # True after user picks — blocks new dropdown
        self._last_val  = ""      # last value when _selected was set

        self._var.trace_add("write", self._on_write)
        self.bind("<Down>",     self._focus_list)
        self.bind("<Escape>",   lambda e: self._close())
        self.bind("<FocusOut>", self._on_focus_out)

    def _on_focus_out(self, event):
        self.after(200, self._maybe_close)

    def _maybe_close(self):
        focused = self.focus_get()
        if self._listbox and focused == self._listbox:
            return
        self._close()

    def _on_write(self, *_):
        if self._suppress:
            return
        # Cancel any pending fetch
        if self._after_id:
            self.after_cancel(self._after_id)
            self._after_id = None

        q = self._var.get().strip()

        # If user picked a suggestion and hasn't changed the text, do nothing
        if self._selected:
            if q == self._last_val:
                return
            # User started typing again — re-enable suggestions
            self._selected = False

        if len(q) < 2:
            self._close()
            return

        self._after_id = self.after(350, lambda q=q: self._do_fetch(q))

    def _do_fetch(self, query: str):
        # Don't fetch if user already selected or text changed since scheduling
        if self._selected:
            return
        def _run():
            try:
                results = self._fetch_fn(query)
            except Exception:
                results = []
            # Only show if still relevant (not selected, query still matches)
            def _maybe_show(r=results):
                if self._selected:
                    return
                if self._var.get().strip() != query:
                    return
                self._show(r)
            self.after(0, _maybe_show)
        threading.Thread(target=_run, daemon=True).start()

    def _show(self, items: list[str]):
        self._close()
        if not items:
            return

        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        w = max(self.winfo_width(), 300)
        h = min(len(items) * 22 + 4, 180)

        win = tk.Toplevel(self)
        win.wm_overrideredirect(True)
        win.wm_geometry(f"{w}x{h}+{x}+{y}")
        win.configure(bg="#FFFFFF")
        win.attributes("-topmost", True)
        self._listbox_win = win

        sb = tk.Scrollbar(win, orient="vertical")
        lb = tk.Listbox(win, yscrollcommand=sb.set,
                        font=(APP_FONT, 9),
                        bg="#FFFFFF", fg="#111827",
                        selectbackground="#2563EB",
                        selectforeground="white",
                        relief="flat", bd=0,
                        activestyle="dotbox",
                        height=min(len(items), 8))
        sb.config(command=lb.yview)
        lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        for item in items:
            lb.insert("end", item)

        lb.bind("<ButtonRelease-1>", lambda e: self._pick(lb))
        lb.bind("<Return>",          lambda e: self._pick(lb))
        lb.bind("<Double-1>",        lambda e: self._pick(lb))
        lb.bind("<Escape>",          lambda e: self._close_and_refocus())
        lb.bind("<FocusOut>",        lambda e: self.after(100, self._maybe_close))
        self._listbox = lb

    def _focus_list(self, event=None):
        if self._listbox:
            self._listbox.focus_set()
            if self._listbox.size() > 0:
                self._listbox.selection_set(0)
                self._listbox.activate(0)

    def _pick(self, lb):
        sel = lb.curselection()
        if not sel:
            active = lb.index("active")
            if active >= 0:
                sel = (active,)
        if not sel:
            return
        value = lb.get(sel[0])

        # Cancel any pending fetches
        if self._after_id:
            self.after_cancel(self._after_id)
            self._after_id = None

        # Set flag BEFORE setting value so _on_write sees it
        self._selected = True
        self._last_val = value

        self._suppress = True
        self._var.set(value)
        self._suppress = False

        self._close()
        self.focus_set()

        if self._on_select:
            self._on_select(value)

    def _close(self):
        if self._listbox_win:
            try:
                self._listbox_win.destroy()
            except Exception:
                pass
            self._listbox_win = None
            self._listbox = None

    def _close_and_refocus(self):
        self._close()
        self.focus_set()


# ══════════════════════════════════════════════════════════════════════════════
#  Access Record Dialog
# ══════════════════════════════════════════════════════════════════════════════

class AccessRecordDialog(tk.Toplevel):
    """Modal dialog to create or edit an AccessRecord."""

    def __init__(self, parent, config: dict, connector, on_save,
                 record: AccessRecord = None, notes_only: bool = False,
                 on_save_many=None, allow_split: bool | None = None):
        super().__init__(parent)
        # Splitting into one record per day is only for records not yet in the
        # DB (new record, or Copy Record).
        self._allow_split = (record is None) if allow_split is None else allow_split
        self._on_save_many = on_save_many
        self._config    = config
        self._connector = connector
        self._on_save   = on_save
        self._record    = record
        self._edit_mode = record is not None
        self._notes_only = notes_only
        self._guid = record.user_guid if record else ""

        if notes_only:
            self.title("Edit Note")
        elif self._edit_mode:
            self.title("Edit Access Record")
        else:
            self.title("New Access Record")

        self.resizable(False, False)
        self.grab_set()
        self.transient(parent)
        self.configure(bg="#F0F2F5")

        self._build_ui()
        if self._edit_mode:
            self._populate(record)
        self._update_duration()
        self._update_jira_preview()

        # Lock all fields except Notes for notes-only mode
        if notes_only:
            self._set_fields_readonly()

        # Center over parent
        self.wait_visibility()
        _center_on_parent(self, parent)
        self.lift()

    # ------------------------------------------------------------------ #

    def _build_ui(self):
        main = tk.Frame(self, bg="#F0F2F5", padx=20, pady=16)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)

        def lbl(text):
            return tk.Label(main, text=text, bg="#F0F2F5",
                            font=(APP_FONT, 9, "bold"), anchor="w")

        row = 0

        # ── Username ────────────────────────────────────────────────────
        lbl("Username *").grid(row=row, column=0, sticky="w", pady=(0, 2))
        row += 1

        self._username_var = tk.StringVar()
        user_frame = tk.Frame(main, bg="#F0F2F5")
        user_frame.grid(row=row, column=0, columnspan=3, sticky="ew")
        user_frame.columnconfigure(0, weight=1)

        def _fetch_users(query):
            if not self._connector or not self._connector.is_connected:
                return []
            users = self._connector.search_users(query, limit=20)
            return [u.username for u in users]

        self._user_entry = AutocompleteEntry(
            user_frame,
            textvariable=self._username_var,
            fetch_fn=_fetch_users,
            on_select=self._on_username_selected,
            width=26, font=(APP_FONT, 10), relief="solid", bd=1,
        )
        self._user_entry.grid(row=0, column=0, sticky="ew")
        self._user_entry._keep_editable = True   # username can change in any status

        lookup_btn = tk.Button(user_frame, text="🔍 Lookup",
                  command=self._lookup_user,
                  bg="#2563EB", fg="white", relief="flat",
                  padx=8, pady=4, cursor="hand2",
                  font=(APP_FONT, 9),
                  )
        lookup_btn.grid(row=0, column=1, padx=(6, 0), sticky="w")
        lookup_btn._keep_editable = True
        row += 1

        self._lookup_status = tk.Label(main, text="",
                                        bg="#F0F2F5",
                                        font=(APP_FONT, 8), fg="#6B7280")
        self._lookup_status.grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1

        # ── Display Name ────────────────────────────────────────────────
        lbl("Display Name").grid(row=row, column=0, sticky="w", pady=(6, 2))
        row += 1
        self._display_var = tk.StringVar()
        disp_entry = tk.Entry(main, textvariable=self._display_var, width=38,
                 font=(APP_FONT, 10), relief="solid", bd=1,
                 )
        disp_entry.grid(row=row, column=0, columnspan=3, sticky="ew")
        disp_entry._keep_editable = True
        row += 1

        # ── Jira ticket ─────────────────────────────────────────────────
        lbl("Jira Ticket *").grid(row=row, column=0, sticky="w", pady=(6, 2))
        row += 1
        self._jira_var = tk.StringVar()
        jira_frame = tk.Frame(main, bg="#F0F2F5")
        jira_frame.grid(row=row, column=0, columnspan=3, sticky="ew")
        jira_frame.columnconfigure(0, weight=1)

        tk.Entry(jira_frame, textvariable=self._jira_var, width=28,
                 font=(APP_FONT, 10), relief="solid", bd=1,
                 ).grid(row=0, column=0, sticky="ew")

        self._jira_open_btn = tk.Button(
            jira_frame, text="🔗 Open",
            command=self._open_jira,
            bg="#1D4ED8", fg="white", relief="flat",
            padx=8, pady=4, cursor="hand2",
            font=(APP_FONT, 9), state="disabled",
        )
        self._jira_open_btn.grid(row=0, column=1, padx=(6, 0), sticky="w")
        row += 1

        self._jira_link_lbl = tk.Label(
            main, text="", bg="#F0F2F5",
            fg="#1D4ED8", font=(APP_FONT, 8),
            cursor="hand2", anchor="w")
        self._jira_link_lbl.grid(row=row, column=0, columnspan=3, sticky="w")
        self._jira_link_lbl.bind("<Button-1>", lambda e: self._open_jira())
        row += 1

        self._jira_var.trace_add("write", lambda *_: self._update_jira_preview())

        # ── Group ───────────────────────────────────────────────────────
        lbl("Group to Assign *").grid(row=row, column=0, sticky="w", pady=(6, 2))
        row += 1
        self._group_var = tk.StringVar()
        groups = self._config.get("allowed_groups", [])
        ttk.Combobox(main, textvariable=self._group_var,
                     values=groups, width=37,
                     font=(APP_FONT, 10), state="readonly",
                     ).grid(row=row, column=0, columnspan=3, sticky="ew")
        row += 1

        # ── Automation ──────────────────────────────────────────────────
        lbl("Automation").grid(row=row, column=0, sticky="w", pady=(6, 2))
        row += 1
        self._auto_var = tk.StringVar(value=AUTOMATION_LABELS["manual"])
        auto_cb = ttk.Combobox(main, textvariable=self._auto_var,
                               values=list(AUTOMATION_LABELS.values()),
                               width=37, font=(APP_FONT, 10), state="readonly")
        auto_cb.grid(row=row, column=0, columnspan=3, sticky="ew")
        auto_cb._keep_editable = True
        auto_cb.bind("<<ComboboxSelected>>", lambda e: self._update_weekday_state())
        row += 1

        wd_frame = tk.Frame(main, bg="#F0F2F5")
        wd_frame.grid(row=row, column=0, columnspan=3, sticky="w", pady=(4, 0))
        tk.Label(wd_frame, text="Recurring on:", bg="#F0F2F5",
                 font=(APP_FONT, 8), fg="#374151").pack(side="left")
        self._wd_vars: list[tk.BooleanVar] = []
        self._wd_checks: list[tk.Checkbutton] = []
        for i, name in enumerate(WEEKDAY_NAMES):
            v = tk.BooleanVar(value=False)
            cb = tk.Checkbutton(wd_frame, text=name, variable=v, bg="#F0F2F5",
                                font=(APP_FONT, 8),
                                fg="#DC2626" if i >= 5 else "#111827")
            cb.pack(side="left")
            self._wd_vars.append(v)
            self._wd_checks.append(cb)
        row += 1
        tm = tk.Frame(main, bg="#F0F2F5")
        tm.grid(row=row, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self._grant_time_var = tk.StringVar()
        self._remove_time_var = tk.StringVar()
        tk.Label(tm, text="Grant at (HH:MM):", bg="#F0F2F5",
                 font=(APP_FONT, 8), fg="#374151").pack(side="left")
        self._grant_time_entry = tk.Entry(tm, textvariable=self._grant_time_var,
                                          width=6, font=(APP_FONT, 10),
                                          relief="solid", bd=1, justify="center")
        self._grant_time_entry.pack(side="left", padx=(4, 14))
        self._grant_time_entry._keep_editable = True
        tk.Label(tm, text="Remove at (HH:MM):", bg="#F0F2F5",
                 font=(APP_FONT, 8), fg="#374151").pack(side="left")
        self._remove_time_entry = tk.Entry(tm, textvariable=self._remove_time_var,
                                           width=6, font=(APP_FONT, 10),
                                           relief="solid", bd=1, justify="center")
        self._remove_time_entry.pack(side="left", padx=(4, 0))
        self._remove_time_entry._keep_editable = True
        row += 1

        self._split_var = tk.BooleanVar(value=False)
        self._split_cb = tk.Checkbutton(
            main, text="Create a separate record for each chosen day "
                       "(same details, only the date changes)",
            variable=self._split_var, bg="#F0F2F5", font=(APP_FONT, 8),
            command=self._update_weekday_state)
        self._split_cb.grid(row=row, column=0, columnspan=3, sticky="w")
        if not self._allow_split:
            self._split_cb.grid_remove()
        row += 1

        self._wd_hint = tk.Label(main, text="", bg="#F0F2F5", fg="#6B7280",
                                 font=(APP_FONT, 8), anchor="w", justify="left")
        self._wd_hint.grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1
        self._update_weekday_state()

        # ── Dates ───────────────────────────────────────────────────────
        lbl("Start Date *").grid(row=row, column=0, sticky="w", pady=(6, 2))
        lbl("End Date *").grid(row=row, column=1, sticky="w", pady=(6, 2))
        row += 1

        today = date.today().isoformat()
        self._start_var = tk.StringVar(value=today)
        self._end_var   = tk.StringVar(value=today)
        self._start_var.trace_add("write", lambda *_: self._update_duration())
        self._end_var.trace_add("write",   lambda *_: self._update_duration())

        # Start date entry + calendar button
        sf = tk.Frame(main, bg="#F0F2F5")
        sf.grid(row=row, column=0, sticky="w")
        self._start_entry = tk.Entry(sf, textvariable=self._start_var, width=12,
                                      font=(APP_FONT, 10), relief="solid", bd=1)
        self._start_entry.pack(side="left")
        tk.Button(sf, text="📅", command=lambda: CalendarPicker(self, self._start_var, "Start Date"),
                  bg="#F0F2F5", relief="flat", font=(APP_FONT, 11),
                  cursor="hand2", padx=2).pack(side="left")

        # End date entry + calendar button
        ef = tk.Frame(main, bg="#F0F2F5")
        ef.grid(row=row, column=1, sticky="w", padx=(8, 0))
        self._end_entry = tk.Entry(ef, textvariable=self._end_var, width=12,
                                    font=(APP_FONT, 10), relief="solid", bd=1)
        self._end_entry.pack(side="left")
        tk.Button(ef, text="📅", command=lambda: CalendarPicker(self, self._end_var, "End Date"),
                  bg="#F0F2F5", relief="flat", font=(APP_FONT, 11),
                  cursor="hand2", padx=2).pack(side="left")

        self._duration_lbl = tk.Label(main, text="Duration: —",
                                       bg="#F0F2F5", font=(APP_FONT, 9),
                                       fg="#059669")
        self._duration_lbl.grid(row=row, column=2, padx=(10, 0), sticky="w")
        row += 1

        # ── Notes ───────────────────────────────────────────────────────
        lbl("Notes").grid(row=row, column=0, sticky="w", pady=(6, 2))
        row += 1
        self._notes_text = tk.Text(main, height=3, width=42,
                                    font=("Sylfaen", 9), relief="solid", bd=1)
        self._notes_text.grid(row=row, column=0, columnspan=3, sticky="ew")
        row += 1

        # ── Buttons ─────────────────────────────────────────────────────
        btn_frame = tk.Frame(main, bg="#F0F2F5")
        btn_frame.grid(row=row, column=0, columnspan=3, sticky="e", pady=(14, 0))

        tk.Button(btn_frame, text="Cancel", command=self.destroy,
                  bg="#6B7280", fg="white", relief="flat",
                  padx=12, pady=6, cursor="hand2",
                  font=(APP_FONT, 9)).pack(side="right")

        tk.Button(btn_frame, text="Save Record",
                  command=self._save,
                  bg="#059669", fg="white", relief="flat",
                  padx=12, pady=6, cursor="hand2",
                  font=(APP_FONT, 9, "bold")).pack(side="right", padx=(0, 6))

    def _set_fields_readonly(self):
        """Disable all fields except the Notes text box."""
        # Grey info banner at top
        banner = tk.Frame(self, bg="#EFF6FF", relief="solid", bd=1)
        banner.pack(fill="x", padx=20, pady=(0, 0))
        banner.lift()  # place above other content
        tk.Label(banner,
                 text="ℹ  For this record you can edit: Username, Display Name, Automation and Notes.\n"
                      "    Use 🔁 Extend to change the end date.",
                 justify="left",
                 bg="#EFF6FF", fg="#1E40AF",
                 font=("Sylfaen", 9), anchor="w", padx=10, pady=6,
                 ).pack(fill="x")

        # Disable every widget that is not the notes Text or Save/Cancel buttons
        def _disable(widget):
            wtype = widget.winfo_class()
            if getattr(widget, "_keep_editable", False):
                return
            if wtype in ("Text",):
                return  # keep notes editable
            if wtype in ("Button",) and hasattr(widget, '_save_btn'):
                return
            try:
                if wtype in ("Entry", "TCombobox"):
                    widget.config(state="disabled")
                elif wtype == "Button":
                    # Only disable non-save buttons
                    if widget.cget("text") not in ("Save Record", "Cancel"):
                        widget.config(state="disabled", cursor="")
            except Exception:
                pass
            for child in widget.winfo_children():
                _disable(child)

        _disable(self)

    # ------------------------------------------------------------------ #
    #  Populate (edit mode)
    # ------------------------------------------------------------------ #

    def _populate(self, r: AccessRecord):
        self._username_var.set(r.username)
        self._display_var.set(r.display_name)
        self._jira_var.set(r.jira_ticket)
        self._group_var.set(r.group_name)
        self._start_var.set(r.start_date)
        self._end_var.set(r.end_date)
        self._notes_text.insert("1.0", r.notes)
        self._auto_var.set(AUTOMATION_LABELS.get(r.automation or "manual",
                                                 AUTOMATION_LABELS["manual"]))
        for i, v in enumerate(self._wd_vars):
            v.set(i in r.weekday_set)
        self._grant_time_var.set(r.grant_time)
        self._remove_time_var.set(r.remove_time)
        self._update_weekday_state()

    def _automation_key(self) -> str:
        label = self._auto_var.get()
        for k, v in AUTOMATION_LABELS.items():
            if v == label:
                return k
        return "manual"

    def _weekdays_value(self) -> str:
        picked = [str(i) for i, v in enumerate(self._wd_vars) if v.get()]
        return "" if len(picked) in (0, 7) else ",".join(picked)

    def _split_forced(self, mode: str) -> bool:
        """Manual grant modes can only repeat as separate records (a single
        record with a weekday schedule needs the app to grant it each day)."""
        return mode in ("manual", "auto_remove")

    def _update_weekday_state(self):
        mode = self._automation_key()
        if hasattr(self, "_split_var"):
            if self._split_forced(mode):
                self._split_var.set(True)
                self._split_cb.config(state="disabled")
            else:
                self._split_cb.config(state="normal")
        split_possible = self._allow_split
        days_ok = (mode in ("auto", "auto_grant")) or split_possible
        for cb in self._wd_checks:
            cb.config(state="normal" if days_ok else "disabled")
        if hasattr(self, "_grant_time_entry"):
            self._grant_time_entry.config(
                state="normal" if mode in ("auto", "auto_grant") else "disabled")
            self._remove_time_entry.config(
                state="normal" if mode in ("auto", "auto_remove") else "disabled")
        splitting = self._allow_split and getattr(self, "_split_var", None) is not None \
            and self._split_var.get()
        if splitting:
            hint = ("Ticked days → one separate record per day between Start and End "
                    "(Start = End = that day).\nNo days ticked = a single record.")
            if mode in ("auto", "auto_grant", "auto_remove"):
                hint += "  Each day uses the Grant at / Remove at times."
        elif mode == "auto":
            hint = ("Granted on the Start Date at 'Grant at', removed on the End Date at "
                    "'Remove at' (blank = 00:00 / after the end date).\n"
                    "Weekdays ticked: access only on those days, between the two times.")
        elif mode == "auto_remove":
            hint = ("You grant it manually (✓ Grant). Removed automatically on the End Date "
                    "at 'Remove at'\n(blank = right after the End Date, at midnight).")
        elif mode == "auto_grant":
            hint = ("Granted on the Start Date at 'Grant at' (blank = 00:00). "
                    "You remove it manually.\nWeekdays ticked: granted on those days only.")
        else:
            hint = "Times and weekdays apply only with automatic grant."
        self._wd_hint.config(text=hint)

    # ------------------------------------------------------------------ #
    #  Username autocomplete callback
    # ------------------------------------------------------------------ #

    def _on_username_selected(self, username: str):
        """Called when user picks a suggestion — trigger full lookup."""
        self._lookup_user(username=username)

    # ------------------------------------------------------------------ #
    #  Duration & Jira helpers
    # ------------------------------------------------------------------ #

    def _update_duration(self):
        try:
            s = date.fromisoformat(self._start_var.get())
            e = date.fromisoformat(self._end_var.get())
            days = (e - s).days + 1
            if days < 1:
                self._duration_lbl.config(text="⚠ End before start", fg="#DC2626")
            else:
                self._duration_lbl.config(
                    text=f"Duration: {days} day{'s' if days != 1 else ''}",
                    fg="#059669")
        except ValueError:
            self._duration_lbl.config(text="Duration: —", fg="#6B7280")

    def _jira_url(self) -> str:
        base   = self._config.get("jira_base_url", "").strip().rstrip("/")
        ticket = self._jira_var.get().strip()
        return f"{base}/{ticket}" if base and ticket else ""

    def _update_jira_preview(self):
        url = self._jira_url()
        self._jira_link_lbl.config(text=url)
        self._jira_open_btn.config(state="normal" if url else "disabled")

    def _open_jira(self):
        url = self._jira_url()
        if url:
            import webbrowser
            webbrowser.open(url)

    # ------------------------------------------------------------------ #
    #  LDAP user lookup
    # ------------------------------------------------------------------ #

    def _lookup_user(self, username: str = None):
        username = username or self._username_var.get().strip()
        if not username:
            messagebox.showwarning("Input needed", "Enter a username to look up.",
                                   parent=self)
            return

        if not self._connector or not self._connector.is_connected:
            self._lookup_status.config(
                text="⚠ Not connected to LDAP — enter Display Name manually",
                fg="#D97706")
            return

        self._lookup_status.config(text="Looking up…", fg="#6B7280")
        self.update()

        def _run():
            try:
                user = self._connector.get_user_by_username(username)
                if user:
                    self.after(0, lambda: self._apply_user(user))
                else:
                    self.after(0, lambda: self._lookup_status.config(
                        text=f"'{username}' not found in AD", fg="#DC2626"))
            except Exception as ex:
                err = str(ex)
                self.after(0, lambda err=err: self._lookup_status.config(
                    text=f"Error: {err}", fg="#DC2626"))

        threading.Thread(target=_run, daemon=True).start()

    def _apply_user(self, user):
        self._guid = user.guid or self._guid
        self._display_var.set(user.display_name)
        self._username_var.set(user.username)
        self._lookup_status.config(
            text=f"✓ Found: {user.display_name}", fg="#059669")

    # ------------------------------------------------------------------ #
    #  Save
    # ------------------------------------------------------------------ #

    def _save(self):
        username = self._username_var.get().strip()
        display  = self._display_var.get().strip() or username
        jira     = self._jira_var.get().strip()
        group    = self._group_var.get().strip()
        start    = self._start_var.get().strip()
        end      = self._end_var.get().strip()
        notes    = self._notes_text.get("1.0", "end-1c").strip()

        automation = self._automation_key()
        picked_days = [i for i, v in enumerate(self._wd_vars) if v.get()]
        split = bool(self._allow_split and picked_days and self._split_var.get())
        weekdays = (self._weekdays_value()
                    if automation in ("auto", "auto_grant") and not split else "")
        grant_time = remove_time = ""
        if automation != "manual":
            try:
                gt = (parse_hhmm(self._grant_time_var.get())
                      if automation in ("auto", "auto_grant") else None)
                rt = (parse_hhmm(self._remove_time_var.get())
                      if automation in ("auto", "auto_remove") else None)
            except ValueError:
                messagebox.showerror("Validation",
                                     "Times must be HH:MM, e.g. 09:00 or 18:30.", parent=self)
                return
            grant_time = gt.strftime("%H:%M") if gt else ""
            remove_time = rt.strftime("%H:%M") if rt else ""
            if gt and rt and weekdays and rt <= gt:
                messagebox.showerror("Validation",
                                     "For recurring access 'Remove at' must be later "
                                     "than 'Grant at'.", parent=self)
                return
            if gt and rt and (start == end or split) and rt <= gt:
                messagebox.showerror("Validation",
                                     "Start and End are the same day: 'Remove at' must be "
                                     "later than 'Grant at'.", parent=self)
                return

        # Limited-edit mode (non-pending records)
        if self._notes_only and self._edit_mode:
            if not username:
                messagebox.showerror("Validation", "Username is required.", parent=self)
                return
            r = self._record
            if username.lower() != r.username.lower() and \
                    not self._lookup_status.cget("text").startswith("✓"):
                if not messagebox.askyesno(
                        "Username not verified",
                        f"The new username '{username}' was not looked up in AD.\n"
                        "Save anyway?", parent=self):
                    return
            r.username     = username
            r.display_name = display
            r.notes        = notes
            r.automation   = automation
            r.weekdays     = weekdays
            r.user_guid    = self._guid
            r.grant_time   = grant_time
            r.remove_time  = remove_time
            self._on_save(r)
            self.destroy()
            return

        errors = []
        if not username:
            errors.append("Username is required.")
        if not jira:
            errors.append("Jira ticket is required.")
        if not group:
            errors.append("Group is required.")
        try:
            s = date.fromisoformat(start)
            e = date.fromisoformat(end)
            if e < s:
                errors.append("End date must be on or after start date.")
        except ValueError:
            errors.append("Dates must be in YYYY-MM-DD format.")

        if errors:
            messagebox.showerror("Validation", "\n".join(errors), parent=self)
            return

        initial_status = "pending"

        if self._edit_mode:
            r = self._record
            r.username     = username
            r.display_name = display
            r.jira_ticket  = jira
            r.group_name   = group
            r.start_date   = start
            r.end_date     = end
            r.notes        = notes
            r.automation   = automation
            r.weekdays     = weekdays
            r.user_guid    = self._guid
            r.grant_time   = grant_time
            r.remove_time  = remove_time
            if r.status in ("pending", "pending_today"):
                r.status = "pending"
        else:
            r = AccessRecord(
                id=str(uuid.uuid4()),
                username=username,
                display_name=display,
                jira_ticket=jira,
                group_name=group,
                start_date=start,
                end_date=end,
                notes=notes,
                status=initial_status,
                automation=automation,
                weekdays=weekdays,
                user_guid=self._guid,
                grant_time=grant_time,
                remove_time=remove_time,
            )

        if split:
            if not self._save_series(r, picked_days):
                return
            self.destroy()
            return

        self._on_save(r)
        self.destroy()

    def _save_series(self, template: AccessRecord, days: list[int]) -> bool:
        """One record per chosen weekday between start and end; everything
        except the dates (and id / created time) is copied."""
        import dataclasses
        from datetime import datetime as _dt
        s, e = date.fromisoformat(template.start_date), date.fromisoformat(template.end_date)
        dates = []
        d = s
        while d <= e:
            if d.weekday() in days:
                dates.append(d)
            d += timedelta(days=1)
        if not dates:
            messagebox.showerror("No matching days",
                                 "None of the ticked weekdays fall between the "
                                 "Start and End dates.", parent=self)
            return False
        if len(dates) > 400:
            messagebox.showerror("Too many records",
                                 f"That would create {len(dates)} records (max 400). "
                                 "Shorten the date range.", parent=self)
            return False
        shown = ", ".join(f"{x:%a %d %b}" for x in dates[:12])
        more = f"  … +{len(dates) - 12} more" if len(dates) > 12 else ""
        if not messagebox.askyesno(
                "Create separate records",
                f"Create {len(dates)} separate record(s) for "
                f"{template.display_name} → {template.group_name}?\n\n"
                f"{shown}{more}", parent=self):
            return False
        now = _dt.now().isoformat(timespec="seconds")
        series = []
        for x in dates:
            r = dataclasses.replace(template, id=str(uuid.uuid4()),
                                    start_date=x.isoformat(), end_date=x.isoformat(),
                                    weekdays="", status="pending", created_at=now,
                                    removed_at="")
            if hasattr(r, "_orig"):
                del r._orig
            series.append(r)
        if self._on_save_many:
            self._on_save_many(series)
        else:
            for r in series:
                self._on_save(r)
        return True
