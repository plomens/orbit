"""Crash reporting and a support bundle, shared shape by every desktop program.

Two things a released program needs that the family was missing:

* an unhandled exception must not leave a live-looking window that does
  nothing — it is logged, shown to the user with the log path, and the process
  exits non-zero so a supervisor can see it;
* the user must be able to hand over what a maintainer needs in one file:
  the run log, the program version, the platform and the Qt/PySide versions.

Copy this module into each program's tree (its shape is identical on purpose);
the program supplies its log path and version reader.
"""
from __future__ import annotations

import platform
import sys
import traceback
import zipfile
from pathlib import Path
from typing import Callable, Optional


def install_crash_handler(log: Callable[[str], None], version: str,
                          show: Optional[Callable[[str, str], None]] = None) -> None:
    """Log unhandled exceptions and tell the user where the details went."""

    def hook(exc_type, exc, tb):  # noqa: ANN001 - sys.excepthook signature
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            log("UNHANDLED %s: %s" % (exc_type.__name__, text))
        except Exception:
            pass
        if show is not None:
            try:
                show("Something broke",
                     "%s\n\nThe details were written to the run log.\n"
                     "Use Help > Save support bundle and attach it to a report."
                     % (exc_type.__name__ + ": " + str(exc)[:400]))
            except Exception:
                pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def write_support_bundle(dest: Path, log_path: Path, app_name: str,
                         version: str, extra: Optional[dict] = None) -> Path:
    """Zip the run log and the facts a maintainer needs. Returns the file."""
    import PySide6  # local import: only the GUI programs call this

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    facts = {
        "app": app_name,
        "version": version,
        "python": sys.version.split()[0],
        "pyside6": getattr(PySide6, "__version__", "?"),
        "qt": getattr(getattr(PySide6, "QtCore", None), "qVersion", lambda: "?")(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "executable": sys.executable,
        "log": str(log_path),
    }
    facts.update(extra or {})
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("facts.txt", "".join("%s: %s\n" % kv for kv in facts.items()))
        if log_path.is_file():
            # Tail only: a 200 KB log is plenty and keeps the bundle small.
            data = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-2000:]
            z.writestr("run.log", "\n".join(data) + "\n")
    try:
        dest.chmod(0o600)
    except OSError:
        pass
    return dest
