"""KeePass-style database picker shown every time the app starts.

The application runs from local disk; the SQLite database lives on the
network share. This dialog lets the user choose (or create) which database
file to open, remembers recently used ones, and validates the file in a
background thread so a slow or unreachable share never freezes the UI.
"""

from __future__ import annotations
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from core import config as cfg_module
from core import models
_BG      = "#F0F2F5"
_NAVY    = "#1E3A5F"
_FILETYPES = [("TempAccess AD database", "*.db"),
              ("SQLite database", "*.sqlite *.sqlite3"),
              ("All files", "*.*")]


def _font(*rest):
    import builtins
    return (getattr(builtins, "APP_FONT", "TkDefaultFont"),) + rest


class DatabasePicker(tk.Toplevel):
    """Modal dialog. After wait_window(), `self.result` is the chosen path
    (already validated and set active in models) or None if the user exited."""

    def __init__(self, parent: tk.Tk, message: str = ""):
        super().__init__(parent)
        self.title("TempAccess AD — Open Database")
        self.resizable(False, False)
        self.configure(bg=_BG)
        self.protocol("WM_DELETE_WINDOW", self._exit)
        self.result: str | None = None
        self._busy = False

        self._recent = cfg_module.load_recent_dbs()
        self._path_var = tk.StringVar(value=self._recent[0] if self._recent else "")

        self._build(message)
        self._center()
        self.lift()
        self.focus_force()
        self.grab_set()
        self._open_btn.focus_set()

    # ------------------------------------------------------------------ #

    def _build(self, message: str):
        hdr = tk.Frame(self, bg=_NAVY)
        hdr.pack(fill="x")
        tk.Label(hdr, text="🗄  Open Database", bg=_NAVY, fg="white",
                 font=_font(13, "bold"), padx=18, pady=12).pack(side="left")

        body = tk.Frame(self, bg=_BG, padx=18, pady=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)

        if message:
            tk.Label(body, text=message, bg="#FEF2F2", fg="#991B1B",
                     font=_font(9), justify="left", anchor="w", wraplength=560,
                     padx=10, pady=6, relief="solid", bd=1,
                     ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))

        tk.Label(body, text="Database file (local path, mapped drive or \\\\server\\share\\…):",
                 bg=_BG, font=_font(9, "bold"), anchor="w",
                 ).grid(row=1, column=0, columnspan=2, sticky="w")

        self._entry = tk.Entry(body, textvariable=self._path_var, width=70,
                               font=_font(10), relief="solid", bd=1)
        self._entry.grid(row=2, column=0, sticky="ew", pady=(2, 0), ipady=3)
        self._entry.bind("<Return>", lambda e: self._open())

        tk.Button(body, text="📂 Browse…", command=self._browse,
                  bg="#6366F1", fg="white", relief="flat", padx=10, pady=3,
                  cursor="hand2", font=_font(9),
                  ).grid(row=2, column=1, padx=(6, 0), sticky="w")

        # Recent list
        tk.Label(body, text="Recent databases:", bg=_BG, font=_font(9, "bold"),
                 anchor="w").grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 2))

        lf = tk.Frame(body, bg=_BG)
        lf.grid(row=4, column=0, columnspan=2, sticky="ew")
        lf.columnconfigure(0, weight=1)
        self._lb = tk.Listbox(lf, height=6, font=_font(9), activestyle="dotbox",
                              selectbackground="#2563EB", selectforeground="white",
                              exportselection=False)
        sb = tk.Scrollbar(lf, orient="vertical", command=self._lb.yview)
        self._lb.config(yscrollcommand=sb.set)
        self._lb.grid(row=0, column=0, sticky="ew")
        sb.grid(row=0, column=1, sticky="ns")
        for p in self._recent:
            self._lb.insert("end", p)
        if self._recent:
            self._lb.selection_set(0)
        self._lb.bind("<<ListboxSelect>>", self._on_select)
        self._lb.bind("<Double-1>", lambda e: self._open())
        self._lb.bind("<Return>", lambda e: self._open())
        self._lb.bind("<Delete>", lambda e: self._forget())

        tk.Button(body, text="Remove from list", command=self._forget,
                  bg=_BG, fg="#6B7280", relief="flat", cursor="hand2",
                  font=_font(8)).grid(row=5, column=0, sticky="w", pady=(2, 0))
        self._check_btn = tk.Button(body, text="🛠 Check && Repair", command=self._check_repair,
                  bg=_BG, fg="#1D4ED8", relief="flat", cursor="hand2",
                  font=_font(8))
        self._check_btn.grid(row=5, column=1, sticky="e", pady=(2, 0))

        self._status = tk.Label(body, text="", bg=_BG, fg="#6B7280",
                                font=_font(9), anchor="w")
        self._status.grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # Buttons
        btns = tk.Frame(body, bg=_BG)
        btns.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(12, 0))

        self._new_btn = tk.Button(btns, text="✚ Create New…", command=self._create,
                                  bg="#059669", fg="white", relief="flat",
                                  padx=12, pady=6, cursor="hand2", font=_font(9))
        self._new_btn.pack(side="left")

        tk.Button(btns, text="Exit", command=self._exit,
                  bg="#6B7280", fg="white", relief="flat",
                  padx=14, pady=6, cursor="hand2", font=_font(9),
                  ).pack(side="right")
        self._open_btn = tk.Button(btns, text="Open", command=self._open,
                                   bg="#2563EB", fg="white", relief="flat",
                                   padx=18, pady=6, cursor="hand2",
                                   font=_font(9, "bold"))
        self._open_btn.pack(side="right", padx=(0, 6))

        self.bind("<Escape>", lambda e: self._exit())

    def _center(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")

    # ------------------------------------------------------------------ #

    def _on_select(self, _e=None):
        sel = self._lb.curselection()
        if sel:
            self._path_var.set(self._lb.get(sel[0]))

    def _initial_dir(self) -> str:
        cur = self._path_var.get().strip()
        d = os.path.dirname(cur) if cur else ""
        return d if d else os.path.expanduser("~")

    def _browse(self):
        if self._busy:
            return
        path = filedialog.askopenfilename(
            parent=self, title="Open TempAccess AD database",
            initialdir=self._initial_dir(), filetypes=_FILETYPES)
        if path:
            self._path_var.set(os.path.normpath(path))
            self._open()

    def _create(self):
        if self._busy:
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="Create new database",
            initialdir=self._initial_dir(), initialfile="tempaccess.db",
            defaultextension=".db", filetypes=_FILETYPES,
            confirmoverwrite=True)
        if not path:
            return
        path = os.path.normpath(path)
        if os.path.exists(path):
            messagebox.showerror(
                "File exists",
                "That file already exists. Use Open to open an existing database,\n"
                "or choose a different name.", parent=self)
            return
        try:
            models.create_db(path)
        except Exception as e:
            messagebox.showerror("Create failed", str(e), parent=self)
            return
        self._path_var.set(path)
        self._open()

    def _forget(self):
        sel = self._lb.curselection()
        if not sel:
            return
        p = self._lb.get(sel[0])
        cfg_module.forget_db(p)
        self._lb.delete(sel[0])

    # ------------------------------------------------------------------ #

    def _set_busy(self, busy: bool, msg: str = ""):
        self._busy = busy
        state = "disabled" if busy else "normal"
        for b in (self._open_btn, self._new_btn, self._check_btn):
            b.config(state=state)
        self._status.config(text=msg, fg="#6B7280")
        self.config(cursor="watch" if busy else "")

    def _open(self):
        if self._busy:
            return
        path = self._path_var.get().strip().strip('"')
        if not path:
            messagebox.showwarning("No database", "Choose a database file first.",
                                   parent=self)
            return
        path = os.path.normpath(path)
        self._set_busy(True, f"Checking {path} …")

        # Network paths can block for 20+ seconds if the server is down, so
        # validate off the UI thread. The worker must NOT touch Tk (the main
        # loop isn't running yet during startup) — it only fills a dict, and
        # the UI thread polls it.
        box: dict = {}

        def _run():
            import time, logging
            t0 = time.perf_counter()
            try:
                box["res"] = models.validate_db(path)
            except Exception as e:
                box["res"] = (False, str(e))
            logging.getLogger("adgm").info("Opened/validated %s in %.2fs",
                                           path, time.perf_counter() - t0)

        threading.Thread(target=_run, daemon=True, name="db-validate").start()
        self._poll(path, box, waited=0)

    def _poll(self, path: str, box: dict, waited: int):
        if "res" in box:
            ok, err = box["res"]
            self._finish_open(path, ok, err)
            return
        waited += 150
        if waited >= 10_000 and waited % 5_000 < 150:
            self._status.config(
                text=f"Still checking… ({waited // 1000}s) — share slow or unreachable?",
                fg="#D97706")
        if waited >= 60_000:
            self._set_busy(False)
            self._status.config(text="✗ Timed out", fg="#DC2626")
            messagebox.showerror(
                "Cannot open database",
                f"No response from the share after 60 seconds:\n{path}", parent=self)
            return
        self.after(150, lambda: self._poll(path, box, waited))

    def _finish_open(self, path: str, ok: bool, err: str):
        self._set_busy(False)
        if not ok:
            self._status.config(text="✗ Could not open database", fg="#DC2626")
            if "integrity" in err.lower() or "malformed" in err.lower():
                self._offer_repair(path, err)
            else:
                messagebox.showerror("Cannot open database", err, parent=self)
            return
        models.set_db_path(path)
        cfg_module.remember_db(path)
        self.result = path
        self.grab_release()
        self.destroy()

    def _check_repair(self):
        """Full integrity check (reads the whole file — can take a while on the
        share); offers Repair if anything is wrong."""
        if self._busy:
            return
        path = os.path.normpath(self._path_var.get().strip().strip('"'))
        if not path or path == ".":
            return
        self._set_busy(True, f"Checking the whole file {path} …")
        box: dict = {}

        def _run():
            try:
                box["res"] = models.validate_db(path, full=True)
            except Exception as e:
                box["res"] = (False, str(e))
        threading.Thread(target=_run, daemon=True).start()

        def _poll():
            if "res" not in box:
                self.after(200, _poll)
                return
            self._set_busy(False)
            ok, err = box["res"]
            if ok:
                self._status.config(text="✓ Database is healthy", fg="#059669")
                messagebox.showinfo("Check", "No problems found.", parent=self)
            elif "integrity" in err.lower() or "malformed" in err.lower():
                self._offer_repair(path, err)
            else:
                messagebox.showerror("Check", err, parent=self)
        _poll()

    def _offer_repair(self, path: str, err: str):
        if not messagebox.askyesno(
                "Database damaged",
                f"{err}\n\n"
                "The file can usually be rebuilt without losing data.\n\n"
                "Before repairing, make sure TempAccess AD is CLOSED on all other PCs "
                "(including any old copy still running from the share).\n\n"
                "The damaged file will be kept as  *.corrupt-<date>.db  next to it.\n\n"
                "Repair now?",
                icon="warning", parent=self):
            return
        self._set_busy(True, "Repairing database…")
        box: dict = {}

        def _run():
            try:
                box["res"] = (True, models.repair_db(path))
            except Exception as e:
                box["res"] = (False, str(e))
        threading.Thread(target=_run, daemon=True, name="db-repair").start()

        def _poll():
            if "res" not in box:
                self.after(200, _poll)
                return
            self._set_busy(False)
            ok, payload = box["res"]
            if not ok:
                self._status.config(text="✗ Repair failed", fg="#DC2626")
                messagebox.showerror("Repair failed", payload, parent=self)
                return
            bad, summary = payload
            messagebox.showinfo(
                "Repair complete",
                f"Database rebuilt successfully:\n{summary}\n\n"
                f"Damaged original kept as:\n{bad}", parent=self)
            self._open()
        _poll()

    def _exit(self):
        self.result = None
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()


def ask_for_database(root: tk.Tk, message: str = "") -> str | None:
    dlg = DatabasePicker(root, message=message)
    root.wait_window(dlg)
    return dlg.result
