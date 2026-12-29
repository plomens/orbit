"""Orbit — Qt Quick edition.

Samsung firmware downloader. Reuses the existing `fusclient` module (the real
FUS client) unchanged; the GUI is Qt Quick with Orbit's blue identity, sharing
the family components with RootForge.

Run: ./run.sh
"""

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Unbolt Inc <root@getyahrootback.com>
from __future__ import annotations

import hashlib
import json as _json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = Path.home() / ".local" / "share" / "unbolt-orbit"
STATE.mkdir(parents=True, exist_ok=True)
ORBIT = Path.home() / "orbit-src"
for cand in (HERE, ORBIT):
    if (cand / "fusclient.py").is_file():
        sys.path.insert(0, str(cand))
        break

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QObject, Property, QThread, Signal, Slot, QUrl, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterSingletonType

_SEEN_SWALLOWED: set[str] = set()


def _warn_swallowed(exc: BaseException, where: str = "") -> None:
    """Visible replacement for `except Exception: pass`.

    Keeps the app alive but stops a failure from disappearing: one line per
    unique site/exception class, so a polling loop cannot flood the console.
    """
    key = f"{where}:{type(exc).__name__}"
    if key in _SEEN_SWALLOWED:
        return
    _SEEN_SWALLOWED.add(key)
    try:
        import sys as _sys
        _sys.stderr.write(f"[swallowed] {where}: {type(exc).__name__}: {exc}\n")
    except Exception:
        pass



# ------------------------------------------------ process / tool sanitisation
#
# The Windows EXE ships in a writable folder, so a planted DLL or a stray
# adb.exe next to the bundle must never be picked up implicitly. Anchor the
# DLL search to System32 + the app's own directories, and resolve every
# external binary to an absolute path from a fixed whitelist.

LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800
LOAD_LIBRARY_SEARCH_DEFAULT_DIRS = 0x00001000

ALLOWED_TOOLS = frozenset({
    "adb", "adb.exe",
    "fastboot", "fastboot.exe",
    "heimdall", "heimdall.exe",
})

if getattr(sys, "frozen", False):          # PyInstaller one-file/dir EXE
    APP_ROOT = Path(sys.executable).resolve().parent
else:
    APP_ROOT = HERE


def harden_process() -> None:
    """Pin the DLL search order (Windows only) before any library loads."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.SetDefaultDllDirectories(
            LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS)
        k32.SetDllDirectoryW("")
    except Exception as e:
        _warn_swallowed(e, "app.py:72")


def tool_dirs():
    """Directories searched for a whitelisted binary, app-anchored first."""
    return [
        APP_ROOT / "platform-tools",
        APP_ROOT / "bundled" / "platform-tools",
        Path("/usr/lib/orbit-qt/bundled/platform-tools"),
        Path("/usr/lib/orbit-qt/platform-tools"),
    ]


def find_adb() -> str:
    """Resolve adb without trusting the desktop session PATH.

    A GUI launched from the app menu inherits a minimal PATH, so the SDK's
    platform-tools directory - where adb actually lives - is usually missing
    and the device list stays empty even with a phone plugged in.
    """
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(env)
        if root:
            cand = Path(root) / "platform-tools" / "adb"
            if cand.is_file():
                return str(cand)
    for cand in (Path.home() / "Android/Sdk/platform-tools/adb",
                 Path("/usr/lib/android-sdk/platform-tools/adb"),
                 Path("/opt/android-sdk/platform-tools/adb")):
        if cand.is_file():
            return str(cand)
    return shutil.which("adb") or "adb"


def resolve_tool(name: str) -> str:
    """Absolute path for a whitelisted external binary.

    Raises ValueError for anything not on ALLOWED_TOOLS so a caller can never
    smuggle an arbitrary program through, and FileNotFoundError when the tool
    is genuinely absent.
    """
    base = os.path.basename(str(name or "").strip())
    if base not in ALLOWED_TOOLS:
        raise ValueError("refusing to run non-whitelisted binary: %r" % (name,))
    for folder in tool_dirs():
        cand = folder / base
        if cand.is_file():
            return str(cand.resolve())
    found = shutil.which(base)
    if found:
        return str(Path(found).resolve())
    raise FileNotFoundError(base)


def _run(args, timeout=6):
    """Run a whitelisted tool with an argv list — never a shell string."""
    try:
        if not isinstance(args, (list, tuple)) or not args:
            raise TypeError("argv list required")
        if not all(isinstance(a, (str, int)) for a in args):
            raise TypeError("argv entries must be strings")
        argv = [resolve_tool(args[0])] + [str(a) for a in args[1:]]
        return subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, shell=False,
                              check=False).stdout.strip()
    except Exception as e:
        return ""



def _bg(fn, done):
    def work():
        try:
            done(fn())
        except Exception as exc:  # noqa: BLE001
            done(exc)
    threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------- firmware I/O worker
#
# Decryption and hashing of multi-gigabyte firmware runs on a dedicated
# QThread and reports through queued signals, so the QML scene thread never
# blocks and never sees a burst of progress events.

DECRYPT_CHUNK = 256 << 10        # 256 KiB — fixed streaming unit
PROGRESS_MIN_INTERVAL = 0.1      # seconds between progressUpdated emissions


class FirmwareStreamDecryptor(QObject):
    """Streaming decrypt / hash worker living on its own QThread.

    Public API (thread-safe, blocks only the calling worker thread):
      decrypt_file(src, dst, key, length) -> {"sha256", "md5"}
      hash_file(path) -> {"sha256", "md5", "md5_ok"}
    Signals (emitted from the worker thread, delivered queued):
      progressUpdated(int percent, qint64 done, qint64 total)
      logLine(str)
      finished(bool ok, str message)
    """

    progressUpdated = Signal(int, "qint64", "qint64")
    logLine = Signal(str)
    finished = Signal(bool, str)
    requestJob = Signal(object)      # internal hop into the worker thread

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_pct = -1
        self._last_emit = 0.0
        self._thread = QThread()
        self._thread.setObjectName("orbit-firmware-io")
        self.moveToThread(self._thread)
        self.requestJob.connect(self._handle, Qt.QueuedConnection)
        self._thread.start()

    # ---- public helpers (call from any thread except the worker thread)
    def decrypt_file(self, src, dst, key, length=None, timeout=None):
        job = self.submit({"mode": "decrypt", "src": str(src),
                           "dst": str(dst), "key": key, "length": length},
                          timeout=timeout)
        if not job.get("ok"):
            raise RuntimeError(job.get("message") or "decrypt failed")
        return job.get("result") or {}

    def hash_file(self, path, timeout=None):
        job = self.submit({"mode": "hash", "path": str(path)}, timeout=timeout)
        if not job.get("ok"):
            raise RuntimeError(job.get("message") or "hash failed")
        return job.get("result") or {}

    def submit(self, job, timeout=None):
        job = dict(job)
        job["_done"] = threading.Event()
        self.requestJob.emit(job)
        if not job["_done"].wait(timeout):
            raise TimeoutError("firmware worker did not answer in time")
        return job

    def shutdown(self):
        try:
            self._thread.quit()
            self._thread.wait(5000)
        except Exception as e:
            _warn_swallowed(e, "app.py:195")

    # ---- worker thread
    @Slot(object)
    def _handle(self, job):
        ok, msg, result = True, "", {}
        try:
            mode = job.get("mode")
            if mode == "decrypt":
                result = self._do_decrypt(job)
                msg = "decrypted %d bytes" % int(job.get("length") or 0)
            elif mode == "hash":
                result = self._do_hash(job)
                msg = "hashed %s" % os.path.basename(job.get("path", ""))
            else:
                raise ValueError("unknown job mode %r" % (mode,))
        except BaseException as exc:  # noqa: BLE001 — report, never crash
            ok, msg = False, (str(exc)[:200] or exc.__class__.__name__)
        job["ok"], job["message"], job["result"] = ok, msg, result
        job["_done"].set()
        self.finished.emit(ok, msg)

    def _emit_progress(self, done, total):
        done, total = int(done), int(total or 0)
        final = total > 0 and done >= total
        pct = int(done * 100 / total) if total else 100
        now = time.monotonic()
        if not final:
            if pct == self._last_pct:
                return
            if now - self._last_emit < PROGRESS_MIN_INTERVAL:
                return
        self._last_pct, self._last_emit = pct, now
        self.progressUpdated.emit(pct, done, total)

    def _do_decrypt(self, job):
        import fusclient
        src, dst = job["src"], job["dst"]
        key = job["key"]
        length = int(job.get("length") or os.path.getsize(src))
        self._last_pct, self._last_emit = -1, 0.0
        part = dst + ".part"
        self.logLine.emit("decrypting %s (%s)" % (
            os.path.basename(src), fusclient._human(length)))
        try:
            with open(src, "rb") as inf, open(part, "wb") as outf:
                digests = fusclient.decrypt_stream(
                    inf, outf, key, length, chunk_size=DECRYPT_CHUNK,
                    progress=self._emit_progress)
            os.replace(part, dst)
        except BaseException:
            try:
                os.remove(part)
            except OSError as e:
                _warn_swallowed(e, "app.py:249")
            raise
        self.logLine.emit("decrypted → %s (sha256 %s)" % (
            os.path.basename(dst), digests.get("sha256", "")))
        return digests

    def _do_hash(self, job):
        import fusclient
        path = job["path"]
        self._last_pct, self._last_emit = -1, 0.0
        total = os.path.getsize(path)
        h256, h5 = hashlib.sha256(), hashlib.md5()
        done = 0
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(DECRYPT_CHUNK), b""):
                h256.update(block)
                h5.update(block)
                done += len(block)
                self._emit_progress(done, total)
        md5_ok = None
        if path.lower().endswith(".md5"):
            md5_ok = fusclient._verify_tar_md5(path)
        return {"sha256": h256.hexdigest().upper(),
                "md5": h5.hexdigest(), "md5_ok": md5_ok,
                "size": total}



def _split_egress(text):
    """Proxy URLs from a textarea: commas, semicolons, spaces or newlines."""
    return [t for t in str(text or "").replace(",", " ").replace(";", " ").split()
            if t]


class Backend(QObject):
    latestChanged = Signal()
    historyChanged = Signal()
    settingsChanged = Signal()
    announcementChanged = Signal()
    polyqonSeedChanged = Signal()
    appearanceChanged = Signal()
    actionDone = Signal(str, bool, str)
    egressActive = Signal(str)
    progressChanged = Signal(float)
    logLine = Signal(str)
    downloadDone = Signal(bool, str)
    deviceChanged = Signal()
    fpsChanged = Signal()
    # --- firmware details, transfer state, provenance ---
    firmwareChanged = Signal()
    versionsChanged = Signal()
    cscChanged = Signal()
    dlChanged = Signal()
    verifyChanged = Signal()
    requestLogChanged = Signal()

    def __init__(self):
        super().__init__()
        self._model = "SM-F956B"
        self._region = "VAU"
        self._latest = ""
        self._busy = False
        self._serial = ""
        self._csc = ""
        self._patch = ""
        self._storage = ""
        self._android = ""
        self._root = ""
        self._bootloader = ""
        self._build = ""
        self._devbusy = False
        try:
            from core.adb import find_adb as _core_find_adb
            self._adb = _core_find_adb()
        except Exception:
            self._adb = find_adb()
        # firmware lookup / transfer / provenance state
        self._firmware = {}
        self._versions = []
        self._csc = []
        self._reqlog = []
        self._verify = {}
        self._dl = {"phase": "idle", "pct": 0.0, "done": 0, "total": 0,
                    "speed": "", "eta": "", "message": "", "folder": "",
                    "version": ""}
        self._workers = 8
        self._keep_enc = False
        self._auto_verify = True
        self._egress = ""
        self._rotate_on_throttle = True
        self._egress_active = ""
        self._load_dl_settings()
        self._dl_pause = threading.Event()
        self._dl_cancel = threading.Event()
        self._dl_active = False
        self._dtimer = QTimer(self)
        self._dtimer.timeout.connect(self._poll)
        self._dtimer.start(5000)
        QTimer.singleShot(400, self._poll)
        self._appearanceMode = "dark"
        self._appearanceScheme = "preset"
        self._appearancePreset = "orbit"
        self._customSeed = ""
        self._polyqonSync = False
        self._motion = "auto"
        self._glow = 0.6
        self._cornerScale = 1.0
        self._density = "comfortable"
        self._backdrop = "aurora"
        self._backdropMotion = True
        self._uiScale = 1.0
        self._glowSweep = True
        self._appearanceTimer = QTimer(self)
        self._appearanceTimer.setSingleShot(True)
        self._appearanceTimer.timeout.connect(self._save_appearance)
        self._load_appearance()
        # heavy firmware I/O lives on its own QThread; GUI only sees signals
        self._decryptor = FirmwareStreamDecryptor()
        self._decryptor.progressUpdated.connect(self._onFirmwareProgress)
        self._decryptor.logLine.connect(self.logLine)
        self._decryptor.finished.connect(self._onFirmwareFinished)

    @Slot(int, "qint64", "qint64")
    def _onFirmwareProgress(self, percent, done, total):
        self.progressChanged.emit(min(1.0, max(0.0, percent / 100.0)))

    @Slot(bool, str)
    def _onFirmwareFinished(self, ok, message):
        if not ok:
            self.logLine.emit("firmware worker: " + str(message))

    @Property(bool, constant=True)
    def auditMode(self):
        return os.environ.get("UNBOLT_AUDIT") == "1"

    @Property(str, notify=latestChanged)
    def latest(self): return self._latest
    @Property(bool, notify=latestChanged)
    def busy(self): return self._busy
    @Property(str, constant=True)
    def defaultModel(self): return "SM-F956B"
    @Property(str, constant=True)
    def defaultRegion(self): return "VAU"
    @Property(str, constant=True)
    def defaultOutDir(self): return str(Path.home() / "Downloads" / "orbit")

    @Slot()
    def refresh(self):
        """Re-run the device poll immediately (DeviceScreen 'Refresh' button)."""
        self._poll()

    def _poll(self):
        if self._devbusy:
            return
        self._devbusy = True
        threading.Thread(target=self._devwork, daemon=True).start()

    def _devwork(self):
        serial = ""
        try:
            ready = [ln.split()[0] for ln in _run([self._adb, "devices"]).splitlines()[1:]
                     if len(ln.split()) >= 2 and ln.split()[1] == "device"]
            physical = [s for s in ready if not s.startswith("emulator-")]
            serial = (physical or ready or [""])[0]
            if serial:
                self._serial = serial
                self._android = _run([self._adb, "-s", serial, "shell", "getprop", "ro.build.version.release"])
                self._build = _run([self._adb, "-s", serial, "shell", "getprop", "ro.build.display.id"])
                self._bootloader = _run([self._adb, "-s", serial, "shell", "getprop", "ro.boot.bootloader"])
                self._root = "rooted" if "uid=0" in _run([self._adb, "-s", serial, "shell", "su", "-c", "id"]) else "unrooted"
                self._model = _run([self._adb, "-s", serial, "shell", "getprop", "ro.product.model"])
                self._csc = _run([self._adb, "-s", serial, "shell", "getprop", "ro.csc.sales_code"])
                self._patch = _run([self._adb, "-s", serial, "shell", "getprop",
                                    "ro.build.version.security_patch"])
                df = _run([self._adb, "-s", serial, "shell", "df", "-h", "/data"])
                lines = df.splitlines()
                self._storage = ""
                if len(lines) > 1:
                    parts = lines[1].split()
                    if len(parts) >= 5:
                        self._storage = parts[4] + " free of " + parts[1]
            else:
                # Clear every field, not just serial/build: a stale CSC or storage
                # line next to a "No phone connected" banner is a lie. (RootForge
                # and PolyQon already reset the whole set on the no-device path.)
                self._serial = self._android = self._root = self._build = self._bootloader = ""
                self._model = self._csc = self._patch = self._storage = ""
        finally:
            self._devbusy = False
        self.deviceChanged.emit()

    @Property(bool, constant=True)
    def grabMode(self):
        return bool(os.environ.get("UNBOLT_GRAB"))

    @Slot(int)
    def reportFps(self, value):
        try:
            self._fps = int(value)
            self.fpsChanged.emit()
            path = pathlib.Path.home() / ".local" / "share" / "unbolt-orbit" / "fps.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write("%s %d\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), self._fps))
        except (OSError, TypeError, ValueError) as e:
            _warn_swallowed(e, "app.py:reportFps")

    @Property(int, notify=fpsChanged)
    def fps(self):
        return int(getattr(self, "_fps", 0))

    @Property(str, constant=True)
    def appVersion(self):
        """Version stamped into the package by build-deb.sh (fallback: dev)."""
        try:
            from pathlib import Path
            p = Path(__file__).resolve().parent / "VERSION"
            if p.exists():
                return p.read_text().strip() or "dev"
        except OSError as e:
            _warn_swallowed(e, "app.py:438")
        return "dev"

    @Property(str, notify=deviceChanged)
    def model(self): return self._model if self._serial else "No phone connected"
    @Property(str, notify=deviceChanged)
    def android(self): return self._android
    @Property(str, notify=deviceChanged)
    def root(self): return self._root
    @Property(str, notify=deviceChanged)
    def serial(self): return self._serial
    @Property(str, notify=deviceChanged)
    def build(self): return self._build
    @Property(str, notify=deviceChanged)
    def csc(self): return self._csc or "—"
    @Property(str, notify=deviceChanged)
    def patch(self): return self._patch or "—"
    @Property(str, notify=deviceChanged)
    def storage(self): return self._storage or "—"
    @Property(str, notify=deviceChanged)
    def bit(self):
        import re as _re
        b = (self._build or "").strip().upper()
        m = _re.match(r"^[A-Z0-9]{5}[A-Z]{2}[A-Z]([0-9])", b) or \
            _re.search(r"[A-Z]\d{3}[A-Z0-9][A-Z]{2}[A-Z](\d)", b)
        return m.group(1) if m else "—"
    @Property(str, notify=deviceChanged)
    def bootloader(self): return self._bootloader
    @Property(bool, notify=deviceChanged)
    def connected(self): return bool(self._serial)

    # ----------------------------------------------------------- history
    def _history_file(self):
        return STATE / "history.json"

    def _record(self, kind, detail, ok=True):
        import json as _json
        import time as _t
        try:
            f = self._history_file()
            rows = _json.loads(f.read_text()) if f.exists() else []
            rows.insert(0, {"when": _t.strftime("%Y-%m-%d %H:%M"),
                            "kind": kind, "detail": str(detail)[:300], "ok": bool(ok)})
            f.write_text(_json.dumps(rows[:100], indent=1))
            self.historyChanged.emit()
        except OSError as e:
            _warn_swallowed(e, "app.py:484")

    @Property("QVariantList", notify=historyChanged)
    def history(self):
        import json as _json
        try:
            f = self._history_file()
            return _json.loads(f.read_text()) if f.exists() else []
        except (OSError, ValueError):
            return []

    @Slot()
    def clearHistory(self):
        try:
            self._history_file().unlink(missing_ok=True)
        except OSError as e:
            _warn_swallowed(e, "app.py:500")
        self.historyChanged.emit()

    # ---------------------------------------------------------- settings
    def _settings_file(self):
        return STATE / "settings.json"

    @Property(str, notify=settingsChanged)
    def outDir(self):
        import json as _json
        try:
            f = self._settings_file()
            if f.exists():
                return _json.loads(f.read_text()).get("out_dir") or self.defaultOutDir
        except (OSError, ValueError) as e:
            _warn_swallowed(e, "app.py:515")
        return self.defaultOutDir

    @Slot(str)
    def setOutDir(self, path):
        import json as _json
        path = (path or "").strip()
        if not path:
            return
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
            self._settings_file().write_text(_json.dumps({"out_dir": path}, indent=1))
            self.settingsChanged.emit()
            self.actionDone.emit("settings", True, "Download folder: " + path)
        except OSError as exc:
            self.actionDone.emit("settings", False, "Cannot use that folder: " + str(exc)[:120])

    # -------------------------------------- download preferences
    def _dl_settings_path(self):
        return STATE / "downloads.json"

    def _load_dl_settings(self):
        try:
            p = self._dl_settings_path()
            if p.exists():
                d = _json.loads(p.read_text())
                self._workers = max(1, min(16, int(d.get("workers", 8))))
                self._keep_enc = bool(d.get("keepEncrypted", False))
                self._auto_verify = bool(d.get("autoVerify", True))
                self._egress = str(d.get("egress", "") or "")
                self._rotate_on_throttle = bool(d.get("rotateOnThrottle", True))
        except Exception as exc:  # noqa: BLE001
            print("download settings:", str(exc)[:120], file=sys.stderr)

    def _save_dl_settings(self):
        try:
            p = self._dl_settings_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(_json.dumps({"workers": self._workers,
                                      "keepEncrypted": self._keep_enc,
                                      "autoVerify": self._auto_verify,
                                      "egress": self._egress,
                                      "rotateOnThrottle": self._rotate_on_throttle},
                                     indent=1))
        except Exception as exc:  # noqa: BLE001
            print("download settings save:", str(exc)[:120], file=sys.stderr)

    @Slot(int)
    def setWorkers(self, n):
        self._workers = max(1, min(16, int(n)))
        self._save_dl_settings()
        self.settingsChanged.emit()
        self.actionDone.emit("settings", True, "Parallel connections: %d" % self._workers)

    @Slot(bool)
    def setKeepEncrypted(self, on):
        self._keep_enc = bool(on)
        self._save_dl_settings()
        self.settingsChanged.emit()

    @Slot(bool)
    def setAutoVerify(self, on):
        self._auto_verify = bool(on)
        self._save_dl_settings()
        self.settingsChanged.emit()

    @Property(int, notify=settingsChanged)
    def downloadWorkers(self):
        return self._workers

    @Property(bool, notify=settingsChanged)
    def keepEncrypted(self):
        return self._keep_enc

    @Property(bool, notify=settingsChanged)
    def autoVerify(self):
        return self._auto_verify

    # -------------------------------------- egress (proxy rotation)
    @Slot(str)
    def setEgress(self, text):
        """Save the proxy URLs (one per line or comma list) for rotation."""
        self._egress = str(text or "").strip()
        self._save_dl_settings()
        self.settingsChanged.emit()
        n = len(_split_egress(self._egress))
        self.actionDone.emit("settings", True,
                             ("Egress: %d endpoint(s)" % n) if n
                             else "Egress cleared - connecting directly")

    @Slot(bool)
    def setRotateOnThrottle(self, on):
        self._rotate_on_throttle = bool(on)
        self._save_dl_settings()
        self.settingsChanged.emit()

    @Slot(result=str)
    def egressStatus(self):
        """Saved egress list, rotation toggle and the egress in use."""
        return _json.dumps({"ok": True, "urls": self._egress,
                            "rotate": self._rotate_on_throttle,
                            "active": self._egress_active})

    @Property(str, notify=settingsChanged)
    def egress(self):
        return self._egress

    @Property(bool, notify=settingsChanged)
    def rotateOnThrottle(self):
        return self._rotate_on_throttle

    @Slot(str, str)
    def checkLatest(self, model, region):
        model = (model or "").strip().upper()
        region = (region or "").strip().upper()
        if not model or not region:
            self.actionDone.emit("check", False, "Enter a model and a region/CSC.")
            return
        self._busy = True
        self.latestChanged.emit()

        def work():
            try:
                import fusclient
                ver = fusclient.get_latest_version(model, region)
                self._latest = ver
                self._busy = False
                self.latestChanged.emit()
                self._record("check", "%s / %s → %s" % (model, region, ver))
                self.actionDone.emit("check", True, model + " / " + region + " → " + ver)
            except Exception as exc:  # noqa: BLE001
                self._busy = False
                self.latestChanged.emit()
                self._record("check", "%s / %s failed: %s" % (model, region, str(exc)[:120]), False)
                self.actionDone.emit("check", False, str(exc)[:140])

        threading.Thread(target=work, daemon=True).start()

    @Slot(str, str, str)
    def download(self, model, region, out_dir):
        """Full FUS download + decrypt + verify, using the real fusclient."""
        model = (model or "").strip().upper()
        region = (region or "").strip().upper()
        out_dir = (out_dir or "").strip()
        if not model or not region or not out_dir:
            self.downloadDone.emit(False, "Need model, region and an output folder.")
            return
        try:
            Path(out_dir).mkdir(parents=True, exist_ok=True)
        except Exception as exc:  # noqa: BLE001
            self.downloadDone.emit(False, "Cannot create folder: %s" % exc)
            return
        self._busy = True
        self.latestChanged.emit()

        def work():
            try:
                import fusclient
                import safety
                log = lambda m: self.logLine.emit(str(m))
                log("Resolving %s / %s…" % (model, region))
                client, info = fusclient.resolve_firmware(model, region, "", log=log)
                ver = info.get("version", "")
                # anti-rollback gate, same as the Tk build
                verdict = safety.assess(ver, "", model, "")
                if getattr(verdict, "blocks", False):
                    self._busy = False
                    self.latestChanged.emit()
                    self._record("download", "Refused: " + verdict.headline, False)
                    self.downloadDone.emit(False, "Refused: " + verdict.headline)
                    return
                def prog(done, total, rate):
                    if total:
                        self.progressChanged.emit(min(1.0, done / total))
                        self.logLine.emit("%s / %s" % (fusclient._human(done),
                                                       fusclient._human(total)))
                parts = list(fusclient.PARTS)
                log("Downloading %d parts…" % len(parts))
                status, payload = fusclient.do_download(
                    client, info, model, region, out_dir, parts,
                    progress=prog, log=log,
                    cancel_check=lambda: False, pause_check=lambda: False,
                    workers=8)
                self._busy = False
                self._latest = ver or self._latest
                self.latestChanged.emit()
                if status == "err":
                    self.downloadDone.emit(False, str(payload))
                else:
                    self._record("download",
                                 "Complete — %d parts verified in %s" % (len(payload), out_dir))
                    self.downloadDone.emit(
                        True, "Complete — %d parts verified in %s" % (len(payload), out_dir))
            except Exception as exc:  # noqa: BLE001
                self._busy = False
                self.latestChanged.emit()
                self._record("download", "Failed: " + str(exc)[:160], False)
                self.downloadDone.emit(False, str(exc)[:200])

        threading.Thread(target=work, daemon=True).start()


    # -------------------------------------- device helpers for the flow
    @Property(str, notify=deviceChanged)
    def deviceModel(self):
        """Raw model from the phone (never the placeholder text)."""
        return self._model or ""

    @Property(str, notify=deviceChanged)
    def deviceCsc(self):
        return self._csc or ""

    # -------------------------------------- provenance / request log
    def _note_request(self, host, purpose):
        self._reqlog = ([{"t": time.strftime("%H:%M:%S"), "host": host,
                          "purpose": purpose}] + self._reqlog)[:14]
        self.requestLogChanged.emit()

    @Property("QVariantList", notify=requestLogChanged)
    def requestLog(self):
        return self._reqlog

    # -------------------------------------- CSC list (region picker)
    @Slot(str)
    def loadCscList(self, model):
        model = (model or "").strip().upper()
        if not model:
            return

        def work():
            try:
                import fusclient
                found = fusclient.get_csc_list(model)
                self._csc = [str(c) for c in found]
                self._note_request("doc.samsungmobile.com", "CSC list for " + model)
            except Exception as exc:  # noqa: BLE001
                self._csc = []
                self.logLine.emit("CSC list failed: " + str(exc)[:120])
            self.cscChanged.emit()

        threading.Thread(target=work, daemon=True).start()

    @Property("QVariantList", notify=cscChanged)
    def cscOptions(self):
        return self._csc

    # -------------------------------------- known builds for a device
    @Slot(str, str)
    def loadVersions(self, model, region):
        model = (model or "").strip().upper()
        region = (region or "").strip().upper()
        if not model or not region:
            return

        def work():
            try:
                import fusclient
                self._versions = fusclient.list_versions(model, region)
                self._note_request("fota-cloud-dn.ospserver.net",
                                   "latest build for %s / %s" % (model, region))
            except Exception as exc:  # noqa: BLE001
                self._versions = []
                self.logLine.emit("Version list failed: " + str(exc)[:120])
            self.versionsChanged.emit()

        threading.Thread(target=work, daemon=True).start()

    @Property("QVariantList", notify=versionsChanged)
    def versionOptions(self):
        return self._versions

    # -------------------------------------- firmware details + provenance
    @Slot(str, str, str)
    def loadFirmware(self, model, region, version):
        model = (model or "").strip().upper()
        region = (region or "").strip().upper()
        version = (version or "").strip().upper()
        if not model or not region:
            self.actionDone.emit("info", False, "Enter a model and a region/CSC.")
            return
        self._firmware = {"busy": True, "model": model, "region": region}
        self.firmwareChanged.emit()

        def work():
            try:
                import fusclient
                import safety
                info = fusclient.check_info(model, region, version)
                ver = str(info.get("version", "") or "")
                self._note_request("neofussvr.sslcs.cdngc.net",
                                   "firmware details for %s / %s" % (model, region))
                verdict = safety.assess(ver, self._build or "", model, self._model or "")
                size = int(info.get("size") or 0)
                self._firmware = {
                    "busy": False, "ok": True,
                    "model": model, "region": region, "version": ver,
                    "filename": str(info.get("filename", "")),
                    "size": size,
                    "sizeHuman": fusclient._human(size) if size else "—",
                    "md5": str(info.get("md5") or ""),
                    "path": str(info.get("path") or ""),
                    "modelType": str(info.get("model_type") or ""),
                    "channel": str(info.get("channel") or "modern"),
                    "bit": str(getattr(safety.parse_build(ver), "bit", "")),
                    "source": "Samsung FUS (official)",
                    "host": "neofussvr.sslcs.cdngc.net",
                    "verdictLevel": str(getattr(verdict, "level", "info")),
                    "verdictHeadline": str(getattr(verdict, "headline", "")),
                    "verdictDetail": str(getattr(verdict, "detail", "")),
                    "blocks": bool(getattr(verdict, "blocks", False)),
                    "outDir": self.outDir,
                }
                self._latest = ver or self._latest
                self.latestChanged.emit()
                self._record("check", "%s / %s → %s" % (model, region, ver))
            except Exception as exc:  # noqa: BLE001
                self._firmware = {"busy": False, "ok": False,
                                  "model": model, "region": region,
                                  "error": str(exc)[:200]}
                self._record("check", "%s / %s failed: %s"
                             % (model, region, str(exc)[:120]), False)
            self.firmwareChanged.emit()

        threading.Thread(target=work, daemon=True).start()

    @Property("QVariantMap", notify=firmwareChanged)
    def firmware(self):
        return self._firmware

    # -------------------------------------- transfer control
    def _set_dl(self, **kw):
        self._dl.update(kw)
        self.dlChanged.emit()

    @Property("QVariantMap", notify=dlChanged)
    def transfer(self):
        return self._dl

    @Slot()
    def pauseDownload(self):
        if not self._dl_active:
            return
        self._dl_pause.set()
        self._set_dl(phase="paused", message="Paused — partial file kept")

    @Slot()
    def resumeDownload(self):
        self._dl_pause.clear()
        if self._dl_active:
            self._set_dl(phase="downloading", message="Resumed")

    @Slot()
    def cancelDownload(self):
        self._dl_pause.clear()
        self._dl_cancel.set()
        if self._dl_active:
            self._set_dl(phase="cancelling", message="Cancelling…")

    @Slot(str, str, str, str, str, str, str)
    def downloadFirmware(self, model, region, version, out_dir, serial="", imei="", nature=""):
        """Download + verify + decrypt a specific build, with pause/resume/cancel.

        serial/imei enable the FUS factory channel; nature overrides
        BINARY_NATURE ("" = fusclient default: 2 with serial/imei, else 1).
        """
        model = (model or "").strip().upper()
        region = (region or "").strip().upper()
        version = (version or "").strip().upper()
        out_dir = (out_dir or "").strip()
        serial = (serial or "").strip()
        imei = (imei or "").strip()
        nature = (nature or "").strip() or None
        if not model or not region or not out_dir:
            self.downloadDone.emit(False, "Need model, region and an output folder.")
            return
        if self._dl_active:
            self.actionDone.emit("download", False, "A transfer is already running.")
            return
        try:
            Path(out_dir).mkdir(parents=True, exist_ok=True)
        except Exception as exc:  # noqa: BLE001
            self.downloadDone.emit(False, "Cannot create folder: %s" % exc)
            return
        self._dl_pause.clear()
        self._dl_cancel.clear()
        self._dl_active = True
        self._busy = True
        self.latestChanged.emit()
        self._set_dl(phase="resolving", pct=0.0, done=0, total=0, speed="",
                     eta="", message="Contacting Samsung…", folder=out_dir,
                     version=version)

        def work():
            t0 = time.time()
            last = {"t": t0, "done": 0, "speed": ""}
            try:
                import fusclient
                import safety
                log = lambda m: self.logLine.emit(str(m))
                egress = None
                urls = _split_egress(self._egress)
                if urls:
                    egress = fusclient.EgressPool(
                        urls, rotate_on_throttle=self._rotate_on_throttle,
                        log=log,
                        on_change=lambda url: self.egressActive.emit(url))
                    self._egress_active = egress.current
                    self.egressActive.emit(egress.current)
                    log("Egress: %d endpoint(s), active %s"
                        % (len(egress), egress.current))
                log("Resolving %s / %s %s…" % (model, region, version or "(latest)"))
                if serial or imei or nature:
                    log("Channel: nature=%s%s%s" % (
                        nature or "auto", " serial" if serial else "",
                        " imei" if imei else ""))
                client, info = fusclient.resolve_firmware(
                    model, region, version, serial=serial, imei=imei,
                    nature=nature, log=log,
                    proxy=(egress.current if egress is not None else ""))
                ver = info.get("version", "")
                self._note_request("neofussvr.sslcs.cdngc.net",
                                   "resolve %s / %s" % (model, region))
                verdict = safety.assess(ver, self._build or "", model, self._model or "")
                if getattr(verdict, "blocks", False):
                    self._set_dl(phase="error", message=verdict.headline)
                    self._dl_active = False
                    self._busy = False
                    self.latestChanged.emit()
                    self._record("download", "Refused: " + verdict.headline, False)
                    self.downloadDone.emit(False, "Refused: " + verdict.headline)
                    return
                if self._dl_cancel.is_set():
                    self._set_dl(phase="cancelled", message="Cancelled")
                    self._dl_active = False
                    self._busy = False
                    self.latestChanged.emit()
                    return
                self._set_dl(phase="downloading", version=ver, total=info.get("size", 0),
                             message="Downloading from Samsung FUS")

                def prog(done, total, rate):
                    now = time.time()
                    if now - last["t"] >= 0.4:
                        inst = (done - last["done"]) / (now - last["t"])
                        last["t"], last["done"] = now, done
                        last["speed"] = (fusclient._human(inst) + "/s") if inst > 0 else ""
                    eta = ""
                    if total and last["speed"]:
                        try:
                            speed_b = (done - last["done"]) / max(0.001, (time.time() - last["t"]))
                        except Exception as e:
                            speed_b = 0
                        if speed_b > 0:
                            secs = int((total - done) / speed_b)
                            eta = "%d:%02d" % (secs // 60, secs % 60) if secs < 3600 \
                                else "%dh %02dm" % (secs // 3600, (secs % 3600) // 60)
                    self._set_dl(pct=(done / total) if total else 0.0,
                                 done=done, total=total or info.get("size", 0),
                                 speed=last["speed"], eta=eta)

                parts = list(fusclient.PARTS)
                if self._keep_enc:
                    log("Keeping the encrypted payload (Settings → Downloads).")
                status, payload = fusclient.do_download(
                    client, info, model, region, out_dir, parts,
                    keep=self._keep_enc,
                    progress=prog, log=log,
                    cancel_check=lambda: self._dl_cancel.is_set(),
                    pause_check=lambda: self._dl_pause.is_set(),
                    workers=self._workers, egress=egress,
                    # decrypt + hash run on the QThread worker, not here
                    decrypt_hook=lambda src, dst, key, size:
                        self._decryptor.decrypt_file(src, dst, key, size),
                    hash_hook=self._decryptor.hash_file)
                self._dl_active = False
                self._busy = False
                self._latest = ver or self._latest
                self.latestChanged.emit()
                if status == "err":
                    if self._dl_cancel.is_set():
                        self._set_dl(phase="cancelled", message="Cancelled — partial file kept for resume")
                        self._record("download", "Cancelled %s" % ver, False)
                        self.downloadDone.emit(False, "Cancelled — partial file kept")
                    else:
                        self._set_dl(phase="error", message=str(payload)[:200])
                        self._record("download", "Failed: " + str(payload)[:160], False)
                        self.downloadDone.emit(False, str(payload))
                    return
                detail = "Downloaded, decrypted and verified"
                if self._auto_verify:
                    try:
                        count, problems = fusclient.verify_manifest(
                            out_dir, log=log, hash_hook=self._decryptor.hash_file)
                        self._verify = {"folder": out_dir,
                                        "ok": count > 0 and not problems,
                                        "detail": ("Re-hashed %d file(s) — all match" % count)
                                                  if (count > 0 and not problems)
                                                  else "; ".join(str(x) for x in problems[:3]),
                                        "files": []}
                        self.verifyChanged.emit()
                        detail += " · re-hashed %d file(s)" % count
                    except Exception as exc:  # noqa: BLE001
                        detail += " · verify skipped: " + str(exc)[:60]
                self._set_dl(phase="done", pct=1.0, message=detail, speed="", eta="")
                self._record("download", "Complete — %d parts verified in %s"
                             % (len(payload), out_dir))
                self.downloadDone.emit(
                    True, "Complete — %d parts verified in %s" % (len(payload), out_dir))
            except BaseException as exc:  # noqa: BLE001 - also swallows exit races
                self._dl_active = False
                self._busy = False
                try:
                    self.latestChanged.emit()
                except Exception as e:
                    _warn_swallowed(e, "app.py:967")
                if self._dl_cancel.is_set():
                    self._set_dl(phase="cancelled",
                                 message="Cancelled — partial file kept for resume")
                    self._record("download", "Cancelled", False)
                    self.downloadDone.emit(False, "Cancelled — partial file kept")
                else:
                    self._set_dl(phase="error", message=str(exc)[:200])
                    self._record("download", "Failed: " + str(exc)[:160], False)
                    self.downloadDone.emit(False, str(exc)[:200])

        threading.Thread(target=work, daemon=True).start()

    # -------------------------------------- verify a finished folder
    @Slot(str, result="QVariantMap")
    def verifyFolder(self, folder):
        """Queue a manifest verification on the firmware worker.

        Hashing a 20 GB set must not block the scene thread, so the reply is
        immediate ("Verifying…") and `verifyReport` updates when the worker
        finishes. QML already binds `backend.verifyReport`.
        """
        folder = (folder or "").strip()
        out = {"folder": folder, "ok": False, "detail": "", "files": []}
        try:
            import fusclient
            log = lambda m: self.logLine.emit(str(m))
            files = []
            if Path(folder).exists():
                for f in sorted(Path(folder).iterdir()):
                    if f.is_file() and f.suffix in (".tar", ".md5", ".zip", ".enc2", ".enc4", ".json", ".txt"):
                        files.append({"name": f.name, "size": f.stat().st_size})
            if not Path(folder).exists():
                out.update(ok=False, files=[], detail="That folder does not exist yet")
                self._verify = out
                self.verifyChanged.emit()
                return out
            if not (Path(folder) / fusclient.MANIFEST_NAME).exists():
                out.update(ok=False, files=files,
                           detail="No manifest yet — finish a download first")
                self._verify = out
                self.verifyChanged.emit()
                return out

            out.update(files=files, detail="Verifying %d file(s)…" % len(files),
                       pending=True)
            self._verify = out
            self.verifyChanged.emit()

            def work():
                result = dict(out)
                try:
                    count, problems = fusclient.verify_manifest(
                        folder, log=log, hash_hook=self._decryptor.hash_file)
                    good = count > 0 and not problems
                    detail = ("All %d file(s) match the SHA-256 manifest" % count) if good \
                        else ("; ".join(str(x) for x in problems[:3]) or "manifest has no entries")
                    result.update(ok=good, detail=detail, verified=count,
                                  problems=[str(x) for x in problems[:6]],
                                  pending=False)
                except Exception as exc:  # noqa: BLE001
                    result.update(ok=False, detail=str(exc)[:180], pending=False)
                self._verify = result
                self.verifyChanged.emit()

            self._bg_start(work)
        except Exception as exc:  # noqa: BLE001
            out.update(detail=str(exc)[:180])
            self._verify = out
            self.verifyChanged.emit()
        return out

    def _bg_start(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    @Property("QVariantMap", notify=verifyChanged)
    def verifyReport(self):
        return self._verify

    @Slot(str, result="QVariantMap")
    def assessBuild(self, target):
        try:
            import safety
            v = safety.assess(target or "", self._build or "", self._model or "", self._model or "")
            return {"level": str(getattr(v, "level", "info")),
                    "headline": str(getattr(v, "headline", "")),
                    "detail": str(getattr(v, "detail", "")),
                    "blocks": bool(getattr(v, "blocks", False))}
        except Exception as exc:  # noqa: BLE001
            return {"level": "info", "headline": "Could not assess", "detail": str(exc)[:160], "blocks": False}

    @Slot(str, result="QVariantList")
    def archiveItems(self, model):
        try:
            import fwarchive
            items = fwarchive.list_items(model or "", rows=80)
            return [{"identifier": i.identifier, "title": i.title, "build": i.build, "display": i.display}
                    for i in items]
        except Exception as e:
            return []

    @Slot(str, str)
    def archiveDownload(self, identifier, dest_dir):
        def work():
            try:
                import fwarchive
                files = fwarchive.list_files(identifier)
                if not files:
                    self.actionDone.emit("archive", False, "No files in that item.")
                    return
                f = files[0]
                dest = dest_dir or str(Path.home() / "Downloads" / "orbit")
                fwarchive.download(identifier, f.name, dest, log=lambda m: self.logLine.emit(str(m)))
                self.actionDone.emit("archive", True, "Downloaded " + f.name)
            except Exception as exc:  # noqa: BLE001
                self.actionDone.emit("archive", False, str(exc)[:180])
        threading.Thread(target=work, daemon=True).start()

    # -------------------------------------- appearance (Manager standard)
    # ---- validated look values: a bad/hand-edited file must never produce an
    # unreadable shell (an unknown mode used to fall through to the light palette)
    _MODES = ("system", "light", "dark", "amoled")
    _MOTIONS = ("auto", "full", "balanced", "reduced")
    _BACKDROPS = ("aurora", "plain", "grid")
    _PRESETS = ("orbit", "obsidian", "paper", "phosphor", "sakura", "abyss")

    def _look_choice(self, value, allowed, fallback):
        text = str(value or "").strip().lower()
        return text if text in allowed else fallback

    def _appearance_path(self):
        return STATE / "appearance.json"

    def _load_appearance(self):
        import json
        try:
            p = self._appearance_path()
            if p.exists():
                d = json.loads(p.read_text())
                self._appearanceMode = self._look_choice(d.get("mode"), self._MODES, "dark")
                self._appearanceScheme = str(d.get("scheme", "preset"))
                self._appearancePreset = self._look_choice(d.get("preset"), self._PRESETS, "orbit")
                self._customSeed = str(d.get("customSeed", ""))
                self._polyqonSync = bool(d.get("polyqonSync", False))
                self._motion = self._look_choice(d.get("motion"), self._MOTIONS, "auto")
                self._glow = self._look_num(d.get("glow"), 0.0, 1.0, 0.6)
                self._cornerScale = self._look_num(d.get("cornerScale"), 0.6, 1.6, 1.0)
                self._density = "compact" if d.get("density") == "compact" else "comfortable"
                self._backdrop = self._look_choice(d.get("backdrop"), self._BACKDROPS, "aurora")
                if self._backdrop not in ("aurora", "plain", "grid"):
                    self._backdrop = "aurora"
                self._backdropMotion = bool(d.get("backdropMotion", True))
                self._uiScale = self._look_num(d.get("uiScale"), 0.9, 1.2, 1.0)
                self._glowSweep = bool(d.get("glowSweep", True))
        except Exception as exc:  # noqa: BLE001
            print("appearance load failed:", str(exc)[:120], file=sys.stderr)

    def _save_appearance(self):
        import json
        try:
            p = self._appearance_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({
                "mode": self._appearanceMode,
                "scheme": self._appearanceScheme,
                "preset": self._appearancePreset,
                "customSeed": self._customSeed,
                "polyqonSync": self._polyqonSync,
                "motion": self._motion,
                "glow": round(self._glow, 3),
                "cornerScale": round(self._cornerScale, 3),
                "density": self._density,
                "backdrop": self._backdrop,
                "backdropMotion": self._backdropMotion,
                "uiScale": round(self._uiScale, 3),
                "glowSweep": self._glowSweep,
            }))
        except Exception as exc:  # noqa: BLE001
            print("appearance save failed:", str(exc)[:120], file=sys.stderr)

    @staticmethod
    def _look_num(value, lo, hi, fallback):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return fallback
        return max(lo, min(hi, v))

    def _save_appearance_soon(self):
        # Sliders fire on every dragged pixel; coalesce the disk write instead
        # of rewriting appearance.json dozens of times per second.
        self._appearanceTimer.start(250)

    @Slot(str, str, str, bool, str)
    def setAppearance(self, mode, scheme, seed, sync, motion):
        self._appearanceMode = mode or "system"
        self._appearanceScheme = scheme or "preset"
        self._customSeed = seed or ""
        self._polyqonSync = bool(sync)
        self._motion = motion or "auto"
        self._save_appearance()
        self.appearanceChanged.emit()

    @Property(str, notify=appearanceChanged)
    def appearanceMode(self):
        return self._appearanceMode

    @Property(str, notify=appearanceChanged)
    def appearanceScheme(self):
        return self._appearanceScheme

    @Slot(str)
    def setPreset(self, name):
        """Switch the whole theme (shell + accents + radius), not just a tint."""
        self._appearancePreset = (name or "orbit")
        self._appearanceScheme = "preset"
        self._save_appearance()
        self.appearanceChanged.emit()

    @Property(str, notify=appearanceChanged)
    def appearancePreset(self):
        return self._appearancePreset

    # ------------------------------------- Manager customisation (look)
    @Property(float, notify=appearanceChanged)
    def glow(self):
        return getattr(self, "_glow", 0.6)

    @Slot(float)
    def setGlow(self, value):
        self._glow = Backend._look_num(value, 0.0, 1.0, 0.6)
        self._save_appearance_soon()
        self.appearanceChanged.emit()

    @Property(float, notify=appearanceChanged)
    def cornerScale(self):
        return getattr(self, "_cornerScale", 1.0)

    @Slot(float)
    def setCornerScale(self, value):
        self._cornerScale = Backend._look_num(value, 0.6, 1.6, 1.0)
        self._save_appearance_soon()
        self.appearanceChanged.emit()

    @Property(str, notify=appearanceChanged)
    def density(self):
        return getattr(self, "_density", "comfortable")

    @Slot(str)
    def setDensity(self, value):
        self._density = "compact" if value == "compact" else "comfortable"
        self._save_appearance()
        self.appearanceChanged.emit()

    @Property(str, notify=appearanceChanged)
    def backdrop(self):
        return getattr(self, "_backdrop", "aurora")

    @Slot(str)
    def setBackdrop(self, value):
        self._backdrop = value if value in ("aurora", "plain", "grid") else "aurora"
        self._save_appearance()
        self.appearanceChanged.emit()

    @Property(bool, notify=appearanceChanged)
    def backdropMotion(self):
        return getattr(self, "_backdropMotion", True)

    @Slot(bool)
    def setBackdropMotion(self, value):
        self._backdropMotion = bool(value)
        self._save_appearance()
        self.appearanceChanged.emit()

    @Property(float, notify=appearanceChanged)
    def uiScale(self):
        return getattr(self, "_uiScale", 1.0)

    @Slot(float)
    def setUiScale(self, value):
        self._uiScale = Backend._look_num(value, 0.9, 1.2, 1.0)
        self._save_appearance_soon()
        self.appearanceChanged.emit()

    @Property(bool, notify=appearanceChanged)
    def glowSweep(self):
        return getattr(self, "_glowSweep", True)

    @Slot(bool)
    def setGlowSweep(self, value):
        self._glowSweep = bool(value)
        self._save_appearance()
        self.appearanceChanged.emit()

    @Property(str, notify=appearanceChanged)
    def customSeed(self):
        return self._customSeed

    @Property(bool, notify=appearanceChanged)
    def polyqonSync(self):
        return self._polyqonSync

    @Property(str, notify=appearanceChanged)
    def motion(self):
        return self._motion

    @Property(str, notify=polyqonSeedChanged)
    def polyqonSeed(self):
        try:
            from pathlib import Path
            p = Path.home() / ".local" / "share" / "polyqon" / "last_seed.txt"
            if p.exists():
                return p.read_text().strip()
        except OSError as e:
            _warn_swallowed(e, "app.py:1281")
        return ""


    # ------------------------------------------------------- ecosystem notice
    def _notice_cache(self):
        from pathlib import Path
        return Path.home() / ".cache" / "unbolt" / "announcement.json"

    def _notice_seen_path(self):
        from pathlib import Path
        return Path.home() / ".config" / "unbolt" / "announcement-seen.json"

    @Property("QVariantMap", notify=announcementChanged)
    def announcement(self):
        return getattr(self, "_notice", {}) or {}

    @Slot()
    def loadAnnouncement(self):
        def work():
            import json as _json
            import time as _t
            import urllib.request
            data = {}
            try:
                cache = self._notice_cache()
                if cache.exists() and _t.time() - cache.stat().st_mtime < 6 * 3600:
                    data = _json.loads(cache.read_text())
                else:
                    req = urllib.request.Request(
                        "https://www.getyahrootback.com/assets/versions.json?v=%d" % _t.time(),
                        headers={"User-Agent": "UnboltDesktop/1.0"})
                    with urllib.request.urlopen(req, timeout=6) as r:
                        data = (_json.loads(r.read().decode("utf-8")).get("announcement") or {})
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text(_json.dumps(data))
            except Exception as e:
                data = {}
            try:
                seen = {}
                sp = self._notice_seen_path()
                if sp.exists():
                    seen = _json.loads(sp.read_text())
                if data.get("id") and seen.get("id") == data.get("id"):
                    data = {}
            except (OSError, ValueError, TypeError, KeyError) as e:
                _warn_swallowed(e, "app.py:1327")
            self._notice = data if isinstance(data, dict) else {}
            self.announcementChanged.emit()
        threading.Thread(target=work, daemon=True).start()

    @Slot(str)
    def dismissAnnouncement(self, notice_id):
        try:
            import json as _json
            sp = self._notice_seen_path()
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(_json.dumps({"id": notice_id or ""}))
        except (OSError, ValueError, TypeError) as e:
            _warn_swallowed(e, "app.py:1340")
        self._notice = {}
        self.announcementChanged.emit()



def main():
    harden_process()          # pin the DLL search order before any import
    _software = (os.environ.get("UNBOLT_SOFTWARE") == "1"
                 or (sys.platform == "win32" and os.environ.get("UNBOLT_GPU") != "1"))
    if _software:
        try:
            from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
            QQuickWindow.setGraphicsApi(QSGRendererInterface.Software)
        except Exception:  # noqa: BLE001
            pass
    app = QGuiApplication(sys.argv)
    app.setApplicationName("Orbit")
    app.setOrganizationName("Unbolt Inc")
    icon = HERE / "assets" / "orbit.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))

    qmlRegisterSingletonType(QUrl.fromLocalFile(str(HERE / "qml" / "Theme.qml")),
                             "Orbit", 1, 0, "Theme")

    backend = Backend()
    try:
        from PySide6.QtQuickControls2 import QQuickStyle
        QQuickStyle.setStyle("Basic")
    except Exception as e:
        _warn_swallowed(e, "app.py:1362")
    engine = QQmlApplicationEngine()
    backend.setParent(engine)
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    if not engine.rootObjects():
        sys.exit(1)

    grab_path = os.environ.get("UNBOLT_GRAB")
    if grab_path:
        page_env = os.environ.get("UNBOLT_PAGE")
        sub_env = os.environ.get("UNBOLT_SUB")
        want_w = int(os.environ.get("UNBOLT_W", "0") or 0)
        want_h = int(os.environ.get("UNBOLT_H", "0") or 0)

        def _qquick_root():
            from PySide6.QtQuick import QQuickWindow
            return next((o for o in engine.rootObjects()
                         if isinstance(o, QQuickWindow)), None)

        def set_size():
            r = _qquick_root()
            if r is None:
                return
            if want_w:
                r.setProperty("width", want_w)
            if want_h:
                r.setProperty("height", want_h)

        def set_page():
            r = _qquick_root()
            if r is None or not page_env:
                return
            r.setProperty("page", page_env)
            if sub_env:
                r.setProperty("sub", sub_env)

        def do_grab():
            r = _qquick_root()
            if r is None:
                app.quit()
                return
            r.grabWindow().save(grab_path)
            print("grabbed ->", grab_path)
            app.quit()

        if want_w or want_h:
            QTimer.singleShot(500, set_size)
        if page_env:
            QTimer.singleShot(600, set_page)
        grab_ms = int(os.environ.get("UNBOLT_GRAB_MS", "0") or 0)
        if not grab_ms:
            grab_ms = 3000 if os.environ.get("UNBOLT_AUDIT") else 1700
        QTimer.singleShot(grab_ms, do_grab)

    code = app.exec()
    try:
        backend._decryptor.shutdown()
    except Exception as e:
        _warn_swallowed(e, "app.py:1407")
    # Tear the QML tree down while the backend is alive: last-frame bindings
    # re-evaluate during destruction and log "of null" errors otherwise.
    try:
        import gc
        for _o in engine.rootObjects():
            _o.deleteLater()
        app.processEvents()
        engine = None
        gc.collect()
    except Exception as e:
        _warn_swallowed(e, "app.py:1418")
    sys.exit(code or 0)


if __name__ == "__main__":
    main()
