"""Self-update from a shared folder.

Publish a new build by copying into the update folder (Settings → General):
    TempAccessAD.exe
    version.txt            ← one line, e.g. 1.0.1

At startup the app compares version.txt with its own version. If newer, it
offers to update: the new exe is copied next to the running one, a tiny batch
file waits for the app to exit, swaps the files and restarts the app.
Only works for the packaged exe; when run as `python main.py` it just tells
you a newer version exists.
"""

from __future__ import annotations
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from core.version import APP_VERSION
from core.models import _vtuple

log = logging.getLogger("adgm")
EXE_NAME = "TempAccessAD.exe"


def available(update_dir: str) -> tuple[str, Path] | None:
    """Return (version, exe_path) if the folder holds a newer build."""
    if not update_dir:
        return None
    try:
        folder = Path(update_dir)
        vfile = folder / "version.txt"
        if not vfile.exists():
            return None
        ver = vfile.read_text(encoding="utf-8").strip().splitlines()[0].strip()
        if _vtuple(ver) <= _vtuple(APP_VERSION):
            return None
        return ver, folder / EXE_NAME
    except Exception as e:
        log.warning("Update check failed: %s", e)
        return None


def install_and_restart(new_exe: Path) -> None:
    """Copy the new exe locally, then hand over to a batch file that swaps it
    in once this process exits. Caller must exit the app right after."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Self-update only works for the packaged exe.")
    if not new_exe.exists():
        raise FileNotFoundError(f"{new_exe} not found in the update folder.")
    current = Path(sys.executable).resolve()
    staged = current.with_name(current.stem + ".new.exe")
    shutil.copy2(new_exe, staged)

    bat = Path(tempfile.gettempdir()) / "adgm_update.bat"
    pid = os.getpid()
    bat.write_text(
        "@echo off\r\n"
        ":wait\r\n"
        f'tasklist /FI "PID eq {pid}" | find "{pid}" >nul && '
        "(timeout /t 1 /nobreak >nul & goto wait)\r\n"
        f'move /Y "{staged}" "{current}" >nul\r\n'
        f'start "" "{current}"\r\n'
        'del "%~f0"\r\n',
        encoding="oem" if os.name == "nt" else "utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=flags, close_fds=True)
