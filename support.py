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

# The one address every program reports to. The site's support form and the
# About page use the same mailbox, so a report never lands somewhere nobody
# reads.
SUPPORT_EMAIL = "support@getyahrootback.com"

# Opt-in, off by default. The UI toggle writes it; the crash hook reads it.
# No report ever leaves the machine unless the user acts on it.
_OPTIN = {"on": False}


def set_optin(on: bool) -> None:
    """Remember the user's crash-report choice for this run."""
    _OPTIN["on"] = bool(on)


def optin() -> bool:
    return _OPTIN["on"]


def email_report(app_name: str, version: str, log_path: Path,
                 bundle: Optional[Path] = None) -> bool:
    """Open the user's mail client with a pre-filled report to SUPPORT_EMAIL.

    Nothing is sent automatically: the draft is theirs to read, edit and send.
    """
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    subject = "[%s] report (%s)" % (app_name, version)
    lines = [
        "What happened:",
        "",
        "",
        "-- details --",
        "app: %s" % app_name,
        "version: %s" % version,
        "platform: %s (%s)" % (platform.platform(), platform.machine()),
        "log: %s" % log_path,
    ]
    if bundle:
        lines.append("bundle: %s  (attach this file)" % bundle)
    body = "\n".join(lines)
    import urllib.parse
    url = QUrl("mailto:%s?subject=%s&body=%s" % (
        SUPPORT_EMAIL, urllib.parse.quote(subject), urllib.parse.quote(body)),
        QUrl.StrictMode)
    return QDesktopServices.openUrl(url)


def install_crash_handler(log: Callable[[str], None], version: str,
                          show: Optional[Callable[[str, str], None]] = None,
                          app_name: str = "Unbolt",
                          log_path: Optional[Path] = None) -> None:
    """Log unhandled exceptions and tell the user where the details went."""

    bundle = [None]  # set by the program through set_bundle_writer()

    def hook(exc_type, exc, tb):  # noqa: ANN001 - sys.excepthook signature
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            log("UNHANDLED %s: %s" % (exc_type.__name__, text))
        except Exception:
            pass
        # Write the support bundle NOW: asking a user to reproduce a crash so
        # they can find a menu item is how reports get lost.
        path = None
        if bundle[0] is not None:
            try:
                import datetime
                stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                dest = Path.home() / ".local/share/unbolt-run" / ("crash-%s.zip" % stamp)
                path = bundle[0](dest)
            except Exception:
                path = None
        if show is not None:
            try:
                where = ("\nA support bundle was written to:\n%s" % path) if path else \
                        "\nThe details were written to the run log."
                if _OPTIN["on"]:
                    from PySide6.QtWidgets import QMessageBox
                    box = QMessageBox(QMessageBox.Critical, "Something broke",
                                      "%s\n%s" % (exc_type.__name__ + ": " + str(exc)[:400], where))
                    mail = box.addButton("Email the report", QMessageBox.AcceptRole)
                    box.addButton("Open the folder", QMessageBox.ActionRole)
                    box.addButton(QMessageBox.Close)
                    box.exec()
                    clicked = box.clickedButton()
                    if clicked is mail:
                        email_report(app_name, version, log_path or Path(""), path)
                    elif clicked is not mail and clicked is not box.button(QMessageBox.Close) and path:
                        from PySide6.QtCore import QUrl
                        from PySide6.QtGui import QDesktopServices
                        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
                else:
                    show("Something broke",
                         "%s\n%s\nAttach that file to a report."
                         % (exc_type.__name__ + ": " + str(exc)[:400], where))
            except Exception:
                pass
        sys.__excepthook__(exc_type, exc, tb)

    hook.set_bundle_writer = lambda fn: bundle.__setitem__(0, fn)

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


def add_help_menu(window, *, app_name: str, version: str, log_path: Path,
                  write_bundle: Callable[[Path], Path]) -> None:
    """Add Help > Save support bundle / Open run log / About to a QMainWindow.

    Without this the bundle only exists for people who read the man page, and
    a crashing program writes one that nobody knows to send. The menu is a
    native menubar item so it works whatever the embedded page looks like.
    """
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    menu = window.menuBar().addMenu("&Help")

    def save():
        stamp = __import__("datetime").datetime.now().strftime("%Y%m%d-%H%M%S")
        default = str(Path.home() / ("unbolt-%s-support-%s.zip" % (app_name, stamp)))
        dest, _ = QFileDialog.getSaveFileName(window, "Save support bundle", default,
                                              "Zip archive (*.zip)")
        if not dest:
            return
        try:
            out = write_bundle(Path(dest))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(window, "Support bundle",
                                "Could not write the bundle: %s" % exc)
            return
        QMessageBox.information(window, "Support bundle",
                                "Saved to:\n%s\n\nAttach this file to a report." % out)

    act_save = menu.addAction("Save support bundle…")
    act_save.triggered.connect(save)
    def open_bundle():
        dest, _ = QFileDialog.getOpenFileName(
            window, "Open a support bundle", str(Path.home()), "Zip archive (*.zip)")
        if not dest:
            return
        try:
            import zipfile
            with zipfile.ZipFile(dest) as z:
                facts = z.read("facts.txt").decode("utf-8", "replace") if "facts.txt" in z.namelist() else ""
                log = z.read("run.log").decode("utf-8", "replace") if "run.log" in z.namelist() else ""
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(window, "Support bundle", "Could not read it: %s" % exc)
            return
        tail = "\n".join(log.splitlines()[-60:])
        box = QMessageBox(window)
        box.setWindowTitle("Support bundle - %s" % Path(dest).name)
        box.setText(facts or "(no facts.txt)")
        box.setDetailedText(tail or "(no run.log)")
        box.exec()

    act_open = menu.addAction("Open a support bundle…")
    act_open.triggered.connect(open_bundle)
    act_mail = menu.addAction("Email a report…")
    act_mail.triggered.connect(lambda: email_report(app_name, version, log_path))
    act_log = menu.addAction("Open run log")
    act_log.triggered.connect(
        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_path))))
    menu.addSeparator()
    act_about = menu.addAction("About %s" % app_name)
    act_about.triggered.connect(
        lambda: QMessageBox.about(window, "About %s" % app_name,
                                  "%s %s\n\nPart of the Unbolt suite.\n"
                                  "Report problems to %s\nor with Help > Save support bundle."
                                  % (app_name, version, SUPPORT_EMAIL)))
