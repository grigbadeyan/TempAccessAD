"""Application bootstrap"""

import logging
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import font as tkfont, messagebox

from core.config import load_config, LOG_FILE, BASE_DIR, load_ui_state, save_ui_state
from core import models
from services import updater
from core.version import APP_VERSION
from ui.db_picker import ask_for_database

logging.basicConfig(
    filename=str(LOG_FILE), level=logging.INFO, encoding="utf-8",
    format="%(asctime)s %(levelname)s [%(threadName)s] %(message)s")
log = logging.getLogger("adgm")

# Fonts with Armenian script support (ordered by preference on Windows)
ARMENIAN_FONTS = ["Sylfaen", "Arial Unicode MS", "Arial", "DejaVu Sans",
                  "FreeSans", "Segoe UI"]


def _best_font(root: tk.Tk) -> str:
    available = set(tkfont.families(root))
    for f in ARMENIAN_FONTS:
        if f in available:
            return f
    return "TkDefaultFont"


class TempAccessApp:
    def __init__(self):
        self._config = load_config()

        self._root = tk.Tk()
        self._root.title("TempAccess AD")
        st = load_ui_state()
        self._root.geometry(st.get("geometry") or "1200x650")
        if st.get("zoomed"):
            try:
                self._root.state("zoomed")
            except Exception:
                pass
        self._root.minsize(900, 500)

        # ── Override ALL default fonts to use Armenian-capable font ──────
        best = _best_font(self._root)

        # Replace every named font tkinter uses internally
        for name in ("TkDefaultFont", "TkTextFont", "TkFixedFont",
                     "TkMenuFont", "TkHeadingFont", "TkCaptionFont",
                     "TkSmallCaptionFont", "TkIconFont", "TkTooltipFont"):
            try:
                f = tkfont.nametofont(name)
                f.configure(family=best)
            except Exception:
                pass

        # Also set as wildcard option — catches any widget not using a named font
        self._root.option_add("*Font", f"{best} 9")
        self._root.option_add("*font", f"{best} 9")

        # Store best font name for use in explicit font= args
        import builtins
        builtins.APP_FONT = best

        try:
            ico = BASE_DIR / "icon.ico"
            if ico.exists():
                self._root.iconbitmap(default=str(ico))
        except Exception:
            pass

        # Errors in Tk callbacks / background threads: log + show, don't die
        self._root.report_callback_exception = self._on_tk_error
        threading.excepthook = self._on_thread_error

        self._root.configure(bg="#F0F2F5")
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._window = None

        # Hide the main window until a database has been chosen
        self._root.withdraw()

        if self._check_for_update():
            self._root.destroy()
            self._root = None
            return

        if not self._open_database():
            self._root.destroy()
            self._root = None
            return

    # ------------------------------------------------------------------ #

    def _check_for_update(self) -> bool:
        """Returns True if an update was started (the app must exit)."""
        found = updater.available(self._config.get("update_dir", ""))
        if not found:
            return False
        ver, exe = found
        if not getattr(sys, "frozen", False):
            messagebox.showinfo(
                "Update available",
                f"Version {ver} is available in:\n{exe.parent}\n\n"
                f"You are running {APP_VERSION} from source — update the files manually.")
            return False
        if not messagebox.askyesno(
                "Update available",
                f"A new version is available: {ver}  (you have {APP_VERSION}).\n\n"
                "Update now? The app will restart."):
            return False
        try:
            updater.install_and_restart(exe)
            log.info("Updating to %s", ver)
            return True
        except Exception as e:
            log.exception("Update failed")
            messagebox.showerror("Update failed", str(e))
            return False

    def _open_database(self, message: str = "") -> bool:
        """Show the KeePass-style picker, then build the main window."""
        path = ask_for_database(self._root, message=message)
        if not path:
            return False
        t0 = time.perf_counter()
        try:
            ok, required = models.check_app_version(APP_VERSION)
            log.info("Version check in %.2fs", time.perf_counter() - t0)
        except Exception as e:
            return self._open_database(message=f"Could not check database version: {e}")
        if not ok:
            return self._open_database(
                message=f"This database requires TempAccess AD {required} or newer "
                        f"(you have {APP_VERSION}). Please update the app.")
        log.info("Opened database %s (app %s)", path, APP_VERSION)
        self._start_background_checks()

        from ui.main_window import MainWindow
        t0 = time.perf_counter()
        try:
            self._window = MainWindow(self._root, self._config,
                                      on_switch_db=self._switch_database)
            log.info("Main window loaded in %.2fs (%d records)",
                     time.perf_counter() - t0, len(self._window._records))
        except Exception as e:
            # Any failure while loading: log full details and go back to the
            # picker with the error shown in red, instead of silently exiting.
            log.exception("Failed to load database %s", path)
            try:
                if self._window is not None:
                    self._window.destroy()
            except Exception:
                pass
            self._window = None
            for w in self._root.winfo_children():
                try: w.destroy()
                except Exception: pass
            return self._open_database(
                message=f"Could not load {path}:\n{type(e).__name__}: {e}\n"
                        f"(details in {LOG_FILE})")
        self._root.title(f"TempAccess AD {APP_VERSION} — {path}")
        self._root.deiconify()
        self._root.lift()
        return True

    def _start_background_checks(self):
        """Full integrity check and the daily local backup both read the WHOLE
        file — run them in the background, a little after opening, so they
        don't slow down startup."""
        box: dict = {}

        def _run():
            time.sleep(30)
            t0 = time.perf_counter()
            try:
                box["check"] = models.integrity_check()
            except Exception as e:
                box["check"] = f"check failed: {e}"
            log.info("Integrity check: %s (%.1fs)", box["check"],
                     time.perf_counter() - t0)
            time.sleep(90)
            t0 = time.perf_counter()
            b = models.backup_locally()
            log.info("Local backup %s (%.1fs)", b, time.perf_counter() - t0)

        threading.Thread(target=_run, daemon=True, name="db-checks").start()

        def _poll():
            if self._root is None:
                return
            if "check" not in box:
                self._root.after(2000, _poll)
                return
            if box["check"] != "ok":
                messagebox.showwarning(
                    "Database problem detected",
                    f"The background check found a problem in the database:\n\n"
                    f"{box['check']}\n\nAsk everyone to close the app, then click "
                    "🗄 Database → select this file → 🛠 Check && Repair.",
                    parent=self._root)
        self._root.after(2000, _poll)

    def _switch_database(self):
        if self._window is not None:
            self._config = self._window.config_dict
            self._window.shutdown()
            self._window = None
        self._root.withdraw()
        if not self._open_database():
            self._root.destroy()

    # ------------------------------------------------------------------ #

    def _on_tk_error(self, exc, val, tb):
        log.error("UI error:\n%s", "".join(traceback.format_exception(exc, val, tb)))
        if isinstance(val, models.DatabaseUnavailable):
            msg = (f"{val}\n\nThe network share may be temporarily unavailable. "
                   "Your last action was NOT saved — try again in a moment.")
            title = "Database unavailable"
        else:
            msg = f"{exc.__name__}: {val}\n\nDetails were written to:\n{LOG_FILE}"
            title = "Unexpected error"
        try:
            messagebox.showerror(title, msg, parent=self._root)
        except Exception:
            pass

    def _on_thread_error(self, args):
        log.error("Thread error:\n%s", "".join(traceback.format_exception(
            args.exc_type, args.exc_value, args.exc_traceback)))

    def run(self):
        if self._root is not None:
            self._root.mainloop()

    def _on_close(self):
        try:
            zoomed = self._root.state() == "zoomed"
            st = load_ui_state()
            st["zoomed"] = zoomed
            if not zoomed:
                st["geometry"] = self._root.geometry()
            save_ui_state(st)
        except Exception:
            pass
        if self._window is not None:
            self._window.shutdown()
        models.close_connection()
        self._root.destroy()
        self._root = None
