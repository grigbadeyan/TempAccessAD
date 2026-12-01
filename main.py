#!/usr/bin/env python3
"""TempAccess AD - Entry point"""

import sys
import os

# Ensure the app directory is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from core.app import TempAccessApp
except Exception as _e:  # missing module / syntax error in a file
    TempAccessApp = None
    _import_error = _e
else:
    _import_error = None

def _fatal(exc: BaseException):
    """Last-resort error report — pythonw/the exe has no console, so without
    this a startup crash just makes the app vanish."""
    import traceback
    details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    log_path = ""
    try:
        from core.config import LOG_FILE
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("\n=== FATAL ===\n" + details)
        log_path = str(LOG_FILE)
    except Exception:
        pass
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk(); r.withdraw()
        messagebox.showerror(
            "TempAccess AD — startup error",
            f"{type(exc).__name__}: {exc}\n\n{details[-1500:]}\n\nLog: {log_path}")
        r.destroy()
    except Exception:
        pass


if __name__ == "__main__":
    try:
        if _import_error:
            raise _import_error
        app = TempAccessApp()
        app.run()
    except Exception as e:
        _fatal(e)
