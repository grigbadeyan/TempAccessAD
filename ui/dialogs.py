"""Feature dialogs: Audit Log, Group Summary, Extend Access, Excel Import,
   Check against AD, Rename User."""

from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import date, datetime, timedelta
import threading
import uuid

from services.ad_check import ISSUE_LABELS, reconcile


# ══════════════════════════════════════════════════════════════════════════════
#  1. Audit Log Viewer
# ══════════════════════════════════════════════════════════════════════════════

class AuditLogDialog(tk.Toplevel):
    def __init__(self, parent, record=None):
        super().__init__(parent)
        self.title("Audit Log" if not record else
                   f"Audit Log — {record.display_name}")
        self.geometry("860x480")
        self.resizable(True, True)
        self.configure(bg="#F0F2F5")
        self._record = record
        self._build()
        self._load()

    def _build(self):
        # Search bar
        top = tk.Frame(self, bg="#1E3A5F")
        top.pack(fill="x")
        tk.Label(top, text="🕐  Audit Log", bg="#1E3A5F", fg="white",
                 font=(APP_FONT, 11, "bold"), pady=10, padx=14
                 ).pack(side="left")

        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._filter())
        tk.Label(top, text="Filter:", bg="#1E3A5F", fg="white",
                 font=(APP_FONT, 9)).pack(side="right", padx=(0, 4), pady=10)
        tk.Entry(top, textvariable=self._search_var, width=22,
                 font=(APP_FONT, 9)).pack(side="right", pady=10, padx=(0, 12))
        for text, fmt in (("⬇ Excel", "xlsx"), ("⬇ CSV", "csv")):
            tk.Button(top, text=text, command=lambda f=fmt: self._export(f),
                      bg="#4B5563", fg="white", relief="flat", padx=8, pady=3,
                      cursor="hand2", font=(APP_FONT, 9)
                      ).pack(side="right", padx=(0, 6))
        self._count_lbl = tk.Label(top, text="", bg="#1E3A5F", fg="#93C5FD",
                                   font=(APP_FONT, 8))
        self._count_lbl.pack(side="left", padx=6)

        # Table
        frame = tk.Frame(self, bg="#F0F2F5")
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        cols = ("ts", "display_name", "username", "group_name", "action", "detail", "performed_by")
        hdrs = ("Timestamp", "User", "Username", "Group", "Action", "Detail", "Performed By")
        self._tree = ttk.Treeview(frame, columns=cols, show="headings",
                                   selectmode="browse")
        widths = [150, 160, 130, 160, 90, 220, 130]
        for col, hdr, w in zip(cols, hdrs, widths):
            self._tree.heading(col, text=hdr)
            self._tree.column(col, width=w, minwidth=60)

        vsb = ttk.Scrollbar(frame, orient="vertical", command=self._tree.yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=self._tree.xview)
        self._tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self._tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        # Action colour tags
        self._tree.tag_configure("grant",  background="#DCFCE7", foreground="#166534")
        self._tree.tag_configure("remove", background="#FEE2E2", foreground="#991B1B")
        self._tree.tag_configure("delete", background="#FEF3C7", foreground="#92400E")
        self._tree.tag_configure("create", background="#DBEAFE", foreground="#1E40AF")
        self._tree.tag_configure("update", background="#FFFFFF", foreground="#374151")
        self._tree.tag_configure("error",  background="#FECACA", foreground="#7F1D1D")

        self._all_rows = []

    def _load(self):
        from core.models import get_audit_log
        record_id = self._record.id if self._record else None
        self._all_rows = get_audit_log(record_id=record_id, limit=20000)
        self._filter()

    def _filter(self):
        q = self._search_var.get().strip().lower()
        self._tree.delete(*self._tree.get_children())
        shown = []
        for row in self._all_rows:
            vals = (row["ts"], row["display_name"], row["username"],
                    row["group_name"], row["action"], row["detail"],
                    row["performed_by"])
            if q and not any(q in str(v).lower() for v in vals):
                continue
            tag = row["action"] if row["action"] in (
                "grant","remove","delete","create","error") else "update"
            self._tree.insert("", "end", values=vals, tags=(tag,))
            shown.append(vals)
        self._shown = shown
        self._count_lbl.config(text=f"{len(shown)} of {len(self._all_rows)} entries")

    _HEADERS = ("Timestamp", "User", "Username", "Group", "Action", "Detail", "Performed By")

    def _export(self, fmt: str):
        rows = getattr(self, "_shown", [])
        if not rows:
            messagebox.showinfo("Nothing to export", "No rows match the filter.", parent=self)
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            parent=self, initialfile=f"audit_log_{ts}.{fmt}", defaultextension=f".{fmt}",
            filetypes=[("Excel", "*.xlsx")] if fmt == "xlsx" else [("CSV", "*.csv")])
        if not path:
            return
        try:
            if fmt == "csv":
                import csv
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    w = csv.writer(f)
                    w.writerow(self._HEADERS)
                    w.writerows(rows)
            else:
                import openpyxl
                from openpyxl.styles import Font, PatternFill
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "Audit Log"
                ws.append(self._HEADERS)
                for c in ws[1]:
                    c.font = Font(bold=True, color="FFFFFF")
                    c.fill = PatternFill("solid", fgColor="1E3A5F")
                for r in rows:
                    ws.append(list(r))
                for col, w in zip("ABCDEFG", (20, 24, 18, 26, 10, 60, 24)):
                    ws.column_dimensions[col].width = w
                ws.freeze_panes = "A2"
                ws.auto_filter.ref = ws.dimensions
                wb.save(path)
            messagebox.showinfo("Exported", f"{len(rows)} rows exported to:\n{path}", parent=self)
        except Exception as e:
            messagebox.showerror("Export failed", str(e), parent=self)


# ══════════════════════════════════════════════════════════════════════════════
#  2. Group Summary View
# ══════════════════════════════════════════════════════════════════════════════

class GroupSummaryDialog(tk.Toplevel):
    def __init__(self, parent, records: list):
        super().__init__(parent)
        self.title("Group Summary")
        self.geometry("700x440")
        self.resizable(True, True)
        self.configure(bg="#F0F2F5")
        self._records = records
        self._build()

    def _build(self):
        tk.Frame(self, bg="#1E3A5F").pack(fill="x")
        tk.Label(self, text="📊  Group Summary — Active Users per Group",
                 bg="#1E3A5F", fg="white", font=(APP_FONT, 11, "bold"),
                 pady=10, padx=14).pack(fill="x")

        frame = tk.Frame(self, bg="#F0F2F5")
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        cols = ("group", "active", "pending", "expired", "removed", "total")
        hdrs = ("Group", "Active", "Pending", "Expired", "Removed", "Total")
        tree = ttk.Treeview(frame, columns=cols, show="headings")
        widths = [260, 80, 80, 80, 80, 80]
        for col, hdr, w in zip(cols, hdrs, widths):
            tree.heading(col, text=hdr,
                         command=lambda c=col, t=tree: self._sort(t, c))
            tree.column(col, width=w, minwidth=50, anchor="center")
        tree.column("group", anchor="w")

        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")

        # Aggregate
        from collections import defaultdict
        groups: dict[str, dict] = defaultdict(
            lambda: {"active":0,"pending":0,"expired":0,"removed":0})
        for r in self._records:
            g = r.group_name or "(no group)"
            st = r.status
            if st in ("active","starts_today","last_day"):
                groups[g]["active"] += 1
            elif st in ("pending","pending_today"):
                groups[g]["pending"] += 1
            elif st == "expired":
                groups[g]["expired"] += 1
            elif st == "removed":
                groups[g]["removed"] += 1

        for g, counts in sorted(groups.items()):
            total = sum(counts.values())
            tree.insert("", "end", values=(
                g, counts["active"], counts["pending"],
                counts["expired"], counts["removed"], total
            ))

        self._sort_col = None
        self._sort_asc = True
        self._tree = tree

    def _sort(self, tree, col):
        data = [(tree.set(child, col), child)
                for child in tree.get_children("")]
        try:
            data.sort(key=lambda x: int(x[0]),
                      reverse=not self._sort_asc if self._sort_col == col else False)
        except (ValueError, TypeError):
            data.sort(key=lambda x: x[0].lower(),
                      reverse=not self._sort_asc if self._sort_col == col else False)
        for i, (_, child) in enumerate(data):
            tree.move(child, "", i)
        self._sort_asc = not self._sort_asc if self._sort_col == col else True
        self._sort_col = col


# ══════════════════════════════════════════════════════════════════════════════
#  3. Extend Access Dialog
# ══════════════════════════════════════════════════════════════════════════════

class ExtendAccessDialog(tk.Toplevel):
    def __init__(self, parent, record, on_save):
        super().__init__(parent)
        self.title("Extend Access")
        self.resizable(False, False)
        self.grab_set()
        self.transient(parent)
        self.configure(bg="#F0F2F5")
        self._record = record
        self._on_save = on_save
        self._build()
        self.wait_visibility()
        from ui.record_dialog import _center_on_parent
        _center_on_parent(self, parent)
        self.lift()

    def _build(self):
        from ui.record_dialog import CalendarPicker

        main = tk.Frame(self, bg="#F0F2F5", padx=20, pady=16)
        main.pack(fill="both", expand=True)

        tk.Label(main,
                 text=f"Extend access for  {self._record.display_name}",
                 bg="#F0F2F5", font=(APP_FONT, 10, "bold")).pack(anchor="w")
        tk.Label(main,
                 text=f"Group: {self._record.group_name}",
                 bg="#F0F2F5", fg="#6B7280", font=(APP_FONT, 9)).pack(anchor="w")

        sep = tk.Frame(main, bg="#E5E7EB", height=1)
        sep.pack(fill="x", pady=10)

        tk.Label(main, text=f"Current end date:  {self._record.end_date or 'All Time'}",
                 bg="#F0F2F5", font=(APP_FONT, 9)).pack(anchor="w")

        tk.Label(main, text="New end date: *",
                 bg="#F0F2F5", font=(APP_FONT, 9, "bold")).pack(anchor="w", pady=(10, 2))

        row = tk.Frame(main, bg="#F0F2F5")
        row.pack(anchor="w")

        self._end_var = tk.StringVar(value=self._record.end_date or "")
        tk.Entry(row, textvariable=self._end_var, width=14,
                 font=(APP_FONT, 10), relief="solid", bd=1).pack(side="left")
        tk.Button(row, text="📅",
                  command=lambda: CalendarPicker(self, self._end_var, "New End Date"),
                  bg="#F0F2F5", relief="flat", font=(APP_FONT, 11),
                  cursor="hand2", padx=2).pack(side="left")

        # Quick extend buttons
        qrow = tk.Frame(main, bg="#F0F2F5")
        qrow.pack(anchor="w", pady=(8, 0))
        tk.Label(qrow, text="Quick extend:", bg="#F0F2F5",
                 font=(APP_FONT, 8), fg="#6B7280").pack(side="left")
        for days, label in [(30,"30d"), (60,"60d"), (90,"90d"), (180,"6m"), (365,"1y")]:
            tk.Button(qrow, text=label,
                      command=lambda d=days: self._quick_extend(d),
                      bg="#E5E7EB", fg="#374151", relief="flat",
                      padx=6, pady=2, cursor="hand2",
                      font=(APP_FONT, 8)).pack(side="left", padx=2)

        self._duration_lbl = tk.Label(main, text="", bg="#F0F2F5",
                                       fg="#059669", font=(APP_FONT, 9))
        self._duration_lbl.pack(anchor="w", pady=(6, 0))
        self._end_var.trace_add("write", lambda *_: self._update_preview())
        self._update_preview()

        btns = tk.Frame(main, bg="#F0F2F5")
        btns.pack(anchor="e", pady=(14, 0))
        tk.Button(btns, text="Cancel", command=self.destroy,
                  bg="#6B7280", fg="white", relief="flat",
                  padx=12, pady=6, cursor="hand2",
                  font=(APP_FONT, 9)).pack(side="right")
        tk.Button(btns, text="Save Extension",
                  command=self._save,
                  bg="#059669", fg="white", relief="flat",
                  padx=12, pady=6, cursor="hand2",
                  font=(APP_FONT, 9, "bold")).pack(side="right", padx=(0, 6))

    def _quick_extend(self, days: int):
        try:
            base = date.fromisoformat(self._record.end_date)
        except (ValueError, TypeError):
            base = date.today()
        self._end_var.set((base + timedelta(days=days)).isoformat())

    def _update_preview(self):
        try:
            old = date.fromisoformat(self._record.end_date) if self._record.end_date else None
            new = date.fromisoformat(self._end_var.get())
            if old:
                extra = (new - old).days
                self._duration_lbl.config(
                    text=f"Extension: +{extra} day{'s' if extra != 1 else ''}  "
                         f"(new end: {new.isoformat()})",
                    fg="#059669" if extra > 0 else "#DC2626")
            else:
                self._duration_lbl.config(text=f"New end: {new.isoformat()}", fg="#059669")
        except ValueError:
            self._duration_lbl.config(text="Enter a valid date", fg="#6B7280")

    def _save(self):
        new_end = self._end_var.get().strip()
        try:
            date.fromisoformat(new_end)
        except ValueError:
            messagebox.showerror("Invalid Date",
                                 "Please enter a valid date (YYYY-MM-DD).", parent=self)
            return
        self._record.end_date = new_end
        if self._record.status == "expired" and date.fromisoformat(new_end) >= date.today():
            self._record.status = "active"      # still in AD, valid again
        self._on_save(self._record)
        self.destroy()


# ══════════════════════════════════════════════════════════════════════════════
#  4. Bulk Excel Import Dialog
# ══════════════════════════════════════════════════════════════════════════════

class ExcelImportDialog(tk.Toplevel):
    def __init__(self, parent, on_import):
        super().__init__(parent)
        self.title("Import from Excel")
        self.geometry("640x480")
        self.resizable(True, True)
        self.grab_set()
        self.transient(parent)
        self.configure(bg="#F0F2F5")
        self._on_import = on_import
        self._df = None
        self._col_vars: dict[str, tk.StringVar] = {}
        self._build()
        self.wait_visibility()
        from ui.record_dialog import _center_on_parent
        _center_on_parent(self, parent)
        self.lift()

    def _build(self):
        tk.Label(self, text="📥  Import Records from Excel",
                 bg="#1E3A5F", fg="white", font=(APP_FONT, 11, "bold"),
                 pady=10, padx=14).pack(fill="x")

        top = tk.Frame(self, bg="#F0F2F5", padx=14, pady=10)
        top.pack(fill="x")
        top.columnconfigure(0, weight=1)

        self._path_var = tk.StringVar()
        tk.Entry(top, textvariable=self._path_var, font=(APP_FONT, 9),
                 relief="solid", bd=1, state="readonly"
                 ).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        tk.Button(top, text="📂 Browse Excel",
                  command=self._browse,
                  bg="#6366F1", fg="white", relief="flat",
                  padx=8, pady=4, cursor="hand2",
                  font=(APP_FONT, 9)).grid(row=0, column=1)

        # Column mapping
        self._map_frame = tk.LabelFrame(self, text="Column Mapping",
                                         font=(APP_FONT, 9, "bold"),
                                         bg="#F0F2F5", padx=10, pady=8)
        self._map_frame.pack(fill="x", padx=14, pady=6)

        fields = [
            ("display_name", "Display Name *"),
            ("username",     "Username *"),
            ("jira_ticket",  "Jira Ticket"),
            ("group_name",   "Group *"),
            ("start_date",   "Start Date *"),
            ("end_date",     "End Date"),
            ("notes",        "Notes"),
        ]
        self._field_labels = fields
        for i, (key, label) in enumerate(fields):
            tk.Label(self._map_frame, text=label, bg="#F0F2F5",
                     font=(APP_FONT, 9), width=16, anchor="w"
                     ).grid(row=i, column=0, sticky="w", pady=2)
            var = tk.StringVar()
            self._col_vars[key] = var
            cb = ttk.Combobox(self._map_frame, textvariable=var,
                               width=24, state="readonly")
            cb.grid(row=i, column=1, sticky="w", padx=(8, 0), pady=2)
            self.__dict__[f"_cb_{key}"] = cb

        # Preview
        self._preview_lbl = tk.Label(self, text="",
                                      bg="#F0F2F5", fg="#6B7280",
                                      font=(APP_FONT, 8))
        self._preview_lbl.pack(padx=14, anchor="w")

        btns = tk.Frame(self, bg="#F0F2F5")
        btns.pack(fill="x", padx=14, pady=10)
        tk.Button(btns, text="Cancel", command=self.destroy,
                  bg="#6B7280", fg="white", relief="flat",
                  padx=12, pady=6, cursor="hand2",
                  font=(APP_FONT, 9)).pack(side="right")
        tk.Button(btns, text="⬆  Import",
                  command=self._do_import,
                  bg="#2563EB", fg="white", relief="flat",
                  padx=12, pady=6, cursor="hand2",
                  font=(APP_FONT, 9, "bold")).pack(side="right", padx=(0, 6))

    def _browse(self):
        path = filedialog.askopenfilename(
            title="Select Excel file",
            filetypes=[("Excel files", "*.xlsx *.xls"),
                       ("CSV files", "*.csv"),
                       ("All files", "*.*")],
            parent=self)
        if not path:
            return
        self._path_var.set(path)
        self._load_columns(path)

    def _load_columns(self, path: str):
        try:
            import pandas as pd
            if path.endswith(".csv"):
                df = pd.read_csv(path, nrows=3)
            else:
                df = pd.read_excel(path, nrows=3)
            self._df_path = path
            cols = ["(skip)"] + list(df.columns.astype(str))

            # Auto-match by common names
            auto = {
                "display_name": ["display name","displayname","full name","name","Ֆ"],
                "username":     ["username","user name","login","sAMAccountName"],
                "jira_ticket":  ["jira","ticket","jira ticket","task"],
                "group_name":   ["group","group name","ad group","assigned"],
                "start_date":   ["start","start date","from","begin"],
                "end_date":     ["end","end date","to","until","expire"],
                "notes":        ["note","notes","comment","remarks"],
            }
            for key, _ in self._field_labels:
                cb = self.__dict__[f"_cb_{key}"]
                cb["values"] = cols
                matched = "(skip)"
                for c in df.columns:
                    for hint in auto.get(key, []):
                        if hint.lower() in str(c).lower():
                            matched = str(c)
                            break
                self._col_vars[key].set(matched)

            self._preview_lbl.config(
                text=f"✓ Loaded — {len(df.columns)} columns, "
                     f"check mapping then click Import",
                fg="#059669")
        except ImportError:
            messagebox.showerror("Missing library",
                                 "pandas and openpyxl are required:\n"
                                 "pip install pandas openpyxl", parent=self)
        except Exception as ex:
            self._preview_lbl.config(text=f"Error: {ex}", fg="#DC2626")

    def _do_import(self):
        path = self._path_var.get()
        if not path:
            messagebox.showwarning("No file", "Select an Excel file first.", parent=self)
            return
        mapping = {k: v.get() for k, v in self._col_vars.items()}
        required = ["display_name", "username", "group_name", "start_date"]
        missing = [k for k in required if mapping.get(k) in ("(skip)", "")]
        if missing:
            messagebox.showerror("Required fields missing",
                                 f"Please map: {', '.join(missing)}", parent=self)
            return

        self._preview_lbl.config(text="Importing…", fg="#6B7280")
        self.update()

        def _run():
            try:
                import pandas as pd
                from core.models import AccessRecord, save_record, _db

                if path.endswith(".csv"):
                    df = pd.read_csv(path, dtype=str)
                else:
                    df = pd.read_excel(path, dtype=str)
                df = df.fillna("")

                def col(row, key):
                    c = mapping.get(key, "(skip)")
                    if c == "(skip)" or c not in df.columns:
                        return ""
                    return str(row.get(c, "")).strip()

                def to_iso(val):
                    import pandas as pd
                    if not val:
                        return ""
                    try:
                        return pd.to_datetime(val).date().isoformat()
                    except Exception:
                        return val.strip()

                today = date.today()
                added = skipped = errors = 0
                past_end = 0
                now_ts = datetime.now().isoformat(timespec="seconds")

                for _, row in df.iterrows():
                    try:
                        start = to_iso(col(row, "start_date"))
                        end   = to_iso(col(row, "end_date"))
                        # Always import as Pending: the app never assumes AD
                        # state it didn't set itself. Grant (or Delete) after review.
                        status = "pending"
                        try:
                            if end and date.fromisoformat(end) < today:
                                past_end += 1
                        except Exception:
                            pass

                        r = AccessRecord(
                            id=str(uuid.uuid4()),
                            username=col(row,"username"),
                            display_name=col(row,"display_name"),
                            jira_ticket=col(row,"jira_ticket"),
                            group_name=col(row,"group_name"),
                            start_date=start,
                            end_date=end,
                            status=status,
                            created_at=now_ts,
                            notes=col(row,"notes"),
                        )
                        if not r.username or not r.display_name:
                            errors += 1
                            continue
                        save_record(r)
                        added += 1
                    except Exception:
                        errors += 1

                msg = f"✓ Imported — Added: {added} (all as Pending)"
                if errors:
                    msg += f", Errors: {errors}"
                if past_end:
                    msg += (f"\n\n⚠ {past_end} row(s) have an end date already in the past — "
                            "review them (Delete, or edit dates) before granting.")
                self.after(0, lambda m=msg: [
                    self._preview_lbl.config(text=m, fg="#059669"),
                    messagebox.showinfo("Import Complete", m, parent=self),
                    self._on_import(),
                    self.destroy(),
                ])
            except Exception as ex:
                err = str(ex)
                self.after(0, lambda e=err: [
                    self._preview_lbl.config(text=f"Error: {e}", fg="#DC2626"),
                    messagebox.showerror("Import Failed", e, parent=self),
                ])

        threading.Thread(target=_run, daemon=True).start()


class ADCheckDialog(tk.Toplevel):
    """Runs reconcile() in the background and offers a fix for each issue."""

    def __init__(self, parent, records: list, connector, performed_by: str,
                 on_changed):
        super().__init__(parent)
        self.title("Check against AD")
        self.geometry("980x520")
        self.configure(bg="#F0F2F5")
        self._records = records
        self._connector = connector
        self._performed_by = performed_by
        self._on_changed = on_changed
        self._issues: list[dict] = []
        self._build()
        self._start()

    def _build(self):
        top = tk.Frame(self, bg="#1E3A5F")
        top.pack(fill="x")
        tk.Label(top, text="🔎  Check against AD", bg="#1E3A5F", fg="white",
                 font=(APP_FONT, 11, "bold"), pady=10, padx=14).pack(side="left")
        self._status = tk.Label(top, text="", bg="#1E3A5F", fg="#93C5FD",
                                font=(APP_FONT, 9))
        self._status.pack(side="left", padx=8)

        frame = tk.Frame(self, bg="#F0F2F5")
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        cols = ("issue", "user", "username", "group", "status", "detail")
        hdrs = ("Issue", "Display Name", "Username", "Group", "DB Status", "Detail")
        widths = (190, 170, 120, 170, 90, 260)
        self._tree = ttk.Treeview(frame, columns=cols, show="headings",
                                  selectmode="extended")
        for c, h, w in zip(cols, hdrs, widths):
            self._tree.heading(c, text=h)
            self._tree.column(c, width=w, minwidth=60)
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=vsb.set)
        self._tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        for kind, bg in (("missing", "#FEE2E2"), ("still_member", "#FFEDD5"),
                         ("renamed", "#DBEAFE"), ("not_found", "#FECACA"),
                         ("disabled", "#F3F4F6"), ("group_missing", "#FEF3C7")):
            self._tree.tag_configure(kind, background=bg)

        btns = tk.Frame(self, bg="#F0F2F5")
        btns.pack(fill="x", padx=8, pady=(0, 8))
        spec = [
            ("✎ Fix username", "#2563EB", self._fix_rename,
             "Renamed: update the username on all of this user's records"),
            ("✓ Re-grant", "#059669", self._fix_regrant,
             "Missing: add the user back to the group"),
            ("✕ Mark removed", "#6B7280", self._fix_mark_removed,
             "Missing / not found: set status Removed (no AD change)"),
            ("✕ Remove from AD", "#DC2626", self._fix_remove,
             "Still member: remove the user from the group now"),
        ]
        for text, bg, cmd, _tip in spec:
            tk.Button(btns, text=text, command=cmd, bg=bg, fg="white",
                      relief="flat", padx=10, pady=4, cursor="hand2",
                      font=(APP_FONT, 9)).pack(side="left", padx=(0, 6))
        tk.Button(btns, text="⟳ Run again", command=self._start,
                  bg="#4B5563", fg="white", relief="flat", padx=10, pady=4,
                  cursor="hand2", font=(APP_FONT, 9)).pack(side="right")
        tk.Label(self, text="Select one or more rows, then the matching fix. "
                            "Each fix only applies to rows of its own issue type.",
                 bg="#F0F2F5", fg="#6B7280", font=(APP_FONT, 8)
                 ).pack(anchor="w", padx=10, pady=(0, 6))

    # ------------------------------------------------------------------ #

    def _start(self):
        if not self._connector or not self._connector.is_connected:
            self._status.config(text="⚠ Not connected to LDAP")
            return
        self._tree.delete(*self._tree.get_children())
        self._status.config(text="Checking…")
        box: dict = {"p": (0, 0)}

        def _progress(i, n):
            box["p"] = (i, n)

        def _run():
            try:
                box["res"] = reconcile(self._records, self._connector, _progress)
            except Exception as e:
                box["err"] = str(e)
        threading.Thread(target=_run, daemon=True, name="ad-check").start()

        def _poll():
            if not self.winfo_exists():
                return
            if "res" in box:
                self._show(box["res"])
            elif "err" in box:
                self._status.config(text=f"✗ {box['err']}")
            else:
                i, n = box["p"]
                self._status.config(text=f"Checking… {i}/{n}")
                self.after(300, _poll)
        _poll()

    def _show(self, issues: list[dict]):
        self._issues = issues
        self._tree.delete(*self._tree.get_children())
        order = list(ISSUE_LABELS)
        for idx, it in sorted(enumerate(issues),
                              key=lambda x: order.index(x[1]["kind"])):
            r = it["record"]
            self._tree.insert("", "end", iid=str(idx), tags=(it["kind"],), values=(
                ISSUE_LABELS[it["kind"]], r.display_name, r.username, r.group_name,
                r.status, it["detail"]))
        self._status.config(
            text=f"✓ {len(issues)} issue(s) found" if issues else "✓ Everything matches AD")

    def _selected(self, kind: str) -> list[dict]:
        sel = [self._issues[int(i)] for i in self._tree.selection()]
        hit = [it for it in sel if it["kind"] == kind]
        if not hit:
            messagebox.showinfo("Nothing to fix",
                                f"Select rows of type '{ISSUE_LABELS[kind]}' first.",
                                parent=self)
        return hit

    def _run_fix(self, title: str, items: list[dict], fn):
        if not items:
            return
        names = "\n".join(f"  • {it['record'].display_name} → {it['record'].group_name}"
                           for it in items[:20])
        if not messagebox.askyesno(title, f"{title} for {len(items)} record(s)?\n\n{names}",
                                   parent=self):
            return
        ok, bad = 0, []
        for it in items:
            try:
                fn(it)
                ok += 1
            except Exception as e:
                bad.append(f"{it['record'].display_name}: {e}")
        msg = f"✓ {ok} fixed"
        if bad:
            msg += f", {len(bad)} failed:\n" + "\n".join(bad[:15])
        messagebox.showinfo(title, msg, parent=self)
        self._on_changed()
        self._start()

    def _fix_rename(self):
        from core.models import rename_username
        done = set()

        def fn(it):
            old, new = it["record"].username, it["user"].username
            if old.lower() in done:
                return
            rename_username(old, new, it["user"].display_name, self._performed_by)
            done.add(old.lower())
        self._run_fix("Fix username", self._selected("renamed"), fn)

    def _fix_regrant(self):
        from services import access_ops
        from core.models import get_record, save_record

        def fn(it):
            r = get_record(it["record"].id)
            access_ops.apply(self._connector, r, "grant")
            save_record(r, performed_by=self._performed_by, action="grant",
                        force=True, detail="Re-granted by AD check")
        self._run_fix("Re-grant", self._selected("missing"), fn)

    def _fix_mark_removed(self):
        from core.models import get_record, save_record
        items = [it for it in (self._issues[int(i)] for i in self._tree.selection())
                 if it["kind"] in ("missing", "not_found")]
        if not items:
            messagebox.showinfo("Nothing to fix",
                                "Select 'Active, but NOT in group' or 'User not found' rows.",
                                parent=self)
            return

        def fn(it):
            r = get_record(it["record"].id)
            r.status = "removed"
            r.removed_at = datetime.now().isoformat(timespec="seconds")
            save_record(r, performed_by=self._performed_by, action="remove",
                        force=True, detail="Marked removed by AD check (no AD change)")
        self._run_fix("Mark removed", items, fn)

    def _fix_remove(self):
        def fn(it):
            self._connector.remove_user_from_group(it["user"].dn, it["record"].group_name)
            from core.models import log_action
            r = it["record"]
            log_action(r.id, r.username, r.display_name, r.group_name, "remove",
                       "Removed from AD by AD check (record already removed)",
                       self._performed_by)
        self._run_fix("Remove from AD", self._selected("still_member"), fn)


# ══════════════════════════════════════════════════════════════════════════════
#  7. Rename user (all records of one username)
# ══════════════════════════════════════════════════════════════════════════════

class RenameUserDialog(tk.Toplevel):
    def __init__(self, parent, records: list, connector, performed_by: str,
                 on_changed, initial: str = ""):
        super().__init__(parent)
        self.title("Rename User")
        self.resizable(False, False)
        self.grab_set()
        self.transient(parent)
        self.configure(bg="#F0F2F5")
        self._records = records
        self._connector = connector
        self._performed_by = performed_by
        self._on_changed = on_changed
        self._found_display = ""
        self._build(initial)
        self.wait_visibility()
        from ui.record_dialog import _center_on_parent
        _center_on_parent(self, parent)

    def _build(self, initial: str):
        m = tk.Frame(self, bg="#F0F2F5", padx=20, pady=16)
        m.pack(fill="both", expand=True)
        tk.Label(m, text="Change a username on ALL its records (any status)",
                 bg="#F0F2F5", font=(APP_FONT, 10, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))

        usernames = sorted({r.username for r in self._records}, key=str.lower)
        tk.Label(m, text="Current username:", bg="#F0F2F5",
                 font=(APP_FONT, 9)).grid(row=1, column=0, sticky="w")
        self._old = tk.StringVar(value=initial)
        cb = ttk.Combobox(m, textvariable=self._old, values=usernames, width=30)
        cb.grid(row=1, column=1, sticky="w", pady=3)
        self._old.trace_add("write", lambda *_: self._count())

        tk.Label(m, text="New username:", bg="#F0F2F5",
                 font=(APP_FONT, 9)).grid(row=2, column=0, sticky="w")
        self._new = tk.StringVar()
        tk.Entry(m, textvariable=self._new, width=33, font=(APP_FONT, 10),
                 relief="solid", bd=1).grid(row=2, column=1, sticky="w", pady=3)
        tk.Button(m, text="🔍 Check in AD", command=self._check,
                  bg="#2563EB", fg="white", relief="flat", padx=8, pady=2,
                  cursor="hand2", font=(APP_FONT, 9)).grid(row=2, column=2, padx=(6, 0))

        self._upd_display = tk.BooleanVar(value=True)
        tk.Checkbutton(m, text="Also update Display Name from AD",
                       variable=self._upd_display, bg="#F0F2F5",
                       font=(APP_FONT, 9)).grid(row=3, column=1, sticky="w")

        self._info = tk.Label(m, text="", bg="#F0F2F5", fg="#6B7280",
                              font=(APP_FONT, 9), justify="left", anchor="w")
        self._info.grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))

        b = tk.Frame(m, bg="#F0F2F5")
        b.grid(row=5, column=0, columnspan=3, sticky="e", pady=(12, 0))
        tk.Button(b, text="Cancel", command=self.destroy, bg="#6B7280", fg="white",
                  relief="flat", padx=12, pady=5, font=(APP_FONT, 9)).pack(side="right")
        tk.Button(b, text="Rename", command=self._apply, bg="#059669", fg="white",
                  relief="flat", padx=12, pady=5, font=(APP_FONT, 9, "bold")
                  ).pack(side="right", padx=(0, 6))
        self._count()

    def _count(self):
        old = self._old.get().strip().lower()
        n = sum(1 for r in self._records if r.username.lower() == old)
        self._info.config(text=f"{n} record(s) use this username." if old else "")

    def _check(self):
        new = self._new.get().strip()
        if not new:
            return
        if not self._connector or not self._connector.is_connected:
            self._info.config(text="⚠ Not connected to LDAP — cannot verify", fg="#D97706")
            return
        try:
            u = self._connector.get_user_by_username(new)
        except Exception as e:
            self._info.config(text=f"Error: {e}", fg="#DC2626")
            return
        if u:
            self._found_display = u.display_name
            dis = "  (DISABLED)" if u.disabled else ""
            self._info.config(text=f"✓ Found in AD: {u.display_name}{dis}", fg="#059669")
        else:
            self._found_display = ""
            self._info.config(text=f"✗ '{new}' not found in AD", fg="#DC2626")

    def _apply(self):
        from core.models import rename_username
        old, new = self._old.get().strip(), self._new.get().strip()
        if not old or not new or old == new:
            messagebox.showwarning("Rename", "Enter the current and the new username.",
                                   parent=self)
            return
        if not self._found_display and not messagebox.askyesno(
                "Not verified", f"'{new}' was not verified in AD. Rename anyway?",
                parent=self):
            return
        display = self._found_display if self._upd_display.get() else ""
        try:
            n = rename_username(old, new, display, self._performed_by)
        except Exception as e:
            messagebox.showerror("Rename failed", str(e), parent=self)
            return
        messagebox.showinfo("Renamed", f"{n} record(s) changed: {old} → {new}", parent=self)
        self._on_changed()
        self.destroy()
