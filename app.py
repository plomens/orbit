#!/usr/bin/env python3
"""Orbit web shell — the same host shape as PolyQon's webview_app.py.

Serves this folder's HTML in a QtWebEngine window and exposes a tiny bridge
(`unbolt`) so the page can read the phone through adb. Nothing here writes to a
device; the pages that do will call named bridge methods, never raw shell.
"""
from __future__ import annotations
import json, os, re, subprocess, sys, threading
from pathlib import Path

from PySide6.QtCore import QUrl, QObject, Slot, Signal
from PySide6.QtWidgets import QApplication, QMainWindow
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,
                                     QWebEngineSettings)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebChannel import QWebChannel

HERE = Path(__file__).resolve().parent
ADB = os.environ.get("ADB", "adb")


def _pick_serial():
    """First real handset on adb, ignoring emulators and offline rows."""
    for line in _sh([ADB, "devices"]).splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device" and not parts[0].startswith("emulator-"):
            return parts[0]
    return ""


def _sh(args, timeout=8):
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return (out.stdout or "").strip()
    except Exception:
        return ""


DATA = Path(os.environ.get("UNBOLT_DATA", str(Path.home() / ".local/share/unbolt")))
TUTORIAL_SEEN = DATA / "orbit-tutorial-seen"
DOWNLOADS_ENV = "UNBOLT_ORBIT_DOWNLOADS"


def _downloads_dir():
    """One downloads folder for fetch, archive and verify — never a dev path."""
    override = os.environ.get(DOWNLOADS_ENV, "").strip()
    return Path(override) if override else Path.home() / "Downloads" / "orbit"


def _human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d B" % int(n)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%d B" % int(n)


def _engine_dir():
    """The bundled engine that ships in the package (engine/ beside app.py)."""
    local = HERE / "engine"
    return local if (local / "app.py").is_file() else None


def _ensure_engine_path():
    eng = _engine_dir()
    if eng is not None and str(eng) not in sys.path:
        sys.path.insert(0, str(eng))
    return eng



# Cross-app handoff: Orbit owns firmware download/archive; rooting is Forge's
# job and image/AVB/forensics analysis is Crucible's, so the firmware page
# opens them instead of reimplementing their work.
_SIBLING_APPS = {
    "forge": ("Unbolt Forge", ("unbolt-forge-qt-gui",)),
    "crucible": ("Crucible", ()),
    "hub": ("Unbolt Hub", ("hub-qt-gui",)),
}


def _sibling_argv(name):
    import shutil
    key = str(name or "").strip().lower()
    if key not in _SIBLING_APPS:
        return None, "Unknown app: only forge, crucible or hub can be opened."
    label, binaries = _SIBLING_APPS[key]
    if key == "crucible":
        # matches Forge: staging shortcut (latest build) then the installed GUI
        staging = Path.home() / "Desktop" / "Unbolt One" / "Programs" / "crucible" / "crucible-ui.sh"
        if staging.is_file() and os.access(str(staging), os.X_OK):
            return [str(staging)], ""
        installed = Path("/opt/crucible/app.py")
        if installed.is_file():
            return [sys.executable, str(installed)], ""
        return None, "Crucible is not installed on this computer."
    for binary in binaries:
        found = shutil.which(binary)
        if found:
            return [found], ""
        direct = Path("/usr/bin") / binary
        if direct.is_file():
            return [str(direct)], ""
    return None, label + " is not installed on this computer."

class Bridge(QObject):
 # Signals the page subscribes to for a transfer. Emitted from the engine's
 # own signals, so the Qt code stays the single implementation.
    fetchProgress = Signal(str)
    fetchLog = Signal(str)
    fetchDone = Signal(bool, str)
    verifyDone = Signal(bool, str)
    egressChanged = Signal(str)
    latestDone = Signal(str)
    deviceDone = Signal(str)
    partitionsDone = Signal(str)


 # ---- the Qt Orbit engine, loaded once -------------------------------
    def engine(self):
        """The download/decrypt/verify engine from the Qt build.

        It is shipped inside this package (engine/app.py + fusclient, fwstream,
        safety, fwarchive, fwtarscan). Keeping one implementation means the web
        UI and the Qt UI can never disagree about how a build is fetched.
        """
        if self._engine is not None:
            return self._engine
        import importlib.util
        engdir = _engine_dir()
        if engdir is None:
            return None
        _ensure_engine_path()
        try:
            spec = importlib.util.spec_from_file_location("orbit_engine", engdir / "app.py")
            if spec is None or spec.loader is None:
                raise RuntimeError("cannot load %s" % (engdir / "app.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            be = mod.Backend()
        except Exception as exc:            # noqa: BLE001
            _log("engine load failed: %s" % exc)
            return None
        be.progressChanged.connect(lambda v: self.fetchProgress.emit("%d" % int(float(v) * 100)))
        be.logLine.connect(lambda m: self.fetchLog.emit(str(m)))
        be.downloadDone.connect(lambda ok, msg: self.fetchDone.emit(bool(ok), str(msg)))
        if hasattr(be, "egressActive"):
            be.egressActive.connect(lambda url: self.egressChanged.emit(str(url)))
        self._engine = be
        return be

    @Slot(str, str, str, str, str, str, str, result=str)
    def fetch(self, model, csc, build, out_dir, serial, imei, nature):
        """Download + decrypt + verify one build. Answers: started / error.

        serial/imei select the FUS factory channel; nature overrides
        BINARY_NATURE ("" keeps the fusclient default).
        """
        be = self.engine()
        if be is None:
            self.fetchDone.emit(False, "The firmware engine is missing from this package.")
            return "no-engine"
        target = str(_downloads_dir())
        want = (out_dir or "").strip()
        if want and os.path.realpath(want) != os.path.realpath(target):
            _log("fetch refused for out_dir=%s" % want)
            return "refused: the downloads folder is the only target"
        be.downloadFirmware(model or "", csc or "", build or "", target,
                            serial or "", imei or "", nature or "")
        return "started"

    @Slot(str, bool, result=str)
    def setEgress(self, text, rotate):
        """Save the egress proxy list + rotate-on-throttle toggle.

        The list lives with the engine's download settings, so the Qt and web
        front ends read the same file. Proxies are the user's own config; the
        engine only ever dials the URLs given here.
        """
        be = self.engine()
        if be is None:
            return json.dumps({"ok": False, "urls": "", "rotate": True,
                               "active": "",
                               "error": "The firmware engine is missing from this package."})
        try:
            if hasattr(be, "setEgress"):
                be.setEgress(text or "")
            if hasattr(be, "setRotateOnThrottle"):
                be.setRotateOnThrottle(bool(rotate))
            out = json.loads(self.egressStatus())
            out["ok"] = True
            return json.dumps(out)
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "urls": "", "rotate": bool(rotate),
                               "active": "", "error": str(exc)[:160]})

    @Slot(result=str)
    def egressStatus(self):
        """Saved egress list, rotation toggle and the active egress."""
        be = self.engine()
        if be is None:
            return json.dumps({"ok": True, "urls": "", "rotate": True,
                               "active": ""})
        try:
            if hasattr(be, "egressStatus"):
                return be.egressStatus()
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "urls": "", "rotate": True,
                               "active": "", "error": str(exc)[:160]})
        return json.dumps({"ok": True, "urls": "", "rotate": True, "active": ""})

    @Slot(str, str, str, str, result=str)
    def fetchMirror(self, url, model, region, build):
        """Download a build from a mirror, then prove it is Samsung's.

        Samsung still tells us the size and CRC32 of the file (we resolve that
        without downloading), so the mirror only supplies bytes: if the CRC32
        does not match, the file is rejected and deleted. The engine folder is
        put on sys.path up front so a fresh launch can resolve the build too.
        """
        import threading, zlib, urllib.request

        _ensure_engine_path()

        def work():
            try:
                dest_dir = _downloads_dir()
                dest_dir.mkdir(parents=True, exist_ok=True)
                name = url.split("?")[0].rstrip("/").split("/")[-1] or "firmware.bin"
                out = dest_dir / name
                req = urllib.request.Request(url, headers={"User-Agent": "UnboltOrbit/3.5"})
                crc = 0
                done = 0
                with urllib.request.urlopen(req, timeout=60) as r, open(out, "wb") as f:
                    total = int(r.headers.get("Content-Length") or 0)
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        crc = zlib.crc32(chunk, crc)
                        done += len(chunk)
                        if total:
                            self.fetchProgress.emit("%d" % (done * 100 // total))
                self.fetchLog.emit("downloaded %s (%d bytes)" % (out.name, done))
 # Samsung's own record is the authority: resolve the same
 # build and compare its CRC32 with what the mirror gave us.
                expect = None
                try:
                    import fusclient as _fus
                    _c, _info = _fus.resolve_firmware(model, region, build, log=lambda *a: None)
                    expect = int(_info.get("crc32")) if _info.get("crc32") else None
                except Exception as exc:  # noqa: BLE001
                    self.fetchLog.emit("could not reach Samsung to verify: %s" % exc)
                if expect is None:
                    out.unlink(missing_ok=True)
                    self.fetchDone.emit(False, "No Samsung hash available — file deleted, cannot verify")
                    return
                got = crc & 0xFFFFFFFF
                if expect is not None and got != expect:
                    out.unlink(missing_ok=True)
                    self.fetchDone.emit(False, "CRC32 %08x does not match Samsung's %08x — rejected" % (got, expect))
                    return
                self.fetchDone.emit(True, "%s verified (CRC32 %08x) — decrypt with the Qt build" % (out.name, got))
            except Exception as exc:  # noqa: BLE001
                self.fetchDone.emit(False, "mirror fetch failed: %s" % exc)

        threading.Thread(target=work, daemon=True).start()
        return "started"

    @Slot(str, result=str)
    def verify(self, folder):
        be = self.engine()
        if be is None:
            self.verifyDone.emit(False, "The firmware engine is missing from this package.")
            return "no-engine"
        target = str(_downloads_dir())
        want = (folder or "").strip()
        if want and os.path.realpath(want) != os.path.realpath(target):
            self.verifyDone.emit(False, "Only the downloads folder can be verified.")
            return "refused: the downloads folder is the only target"
        res = be.verifyFolder(target)
        if not isinstance(res, dict):
            self.verifyDone.emit(False, "The engine gave no verification result.")
            return "error"
        if res.get("pending"):
            if not self._verify_wired and hasattr(be, "verifyChanged"):
                be.verifyChanged.connect(self._on_verify_changed)
                self._verify_wired = True
            return "started"
        ok = bool(res.get("ok"))
        self.verifyDone.emit(ok, str(res.get("detail") or ("Verified" if ok else "Verification failed")))
        return "done" if ok else "error"

    def _on_verify_changed(self):
        be = self._engine
        if be is None:
            return
        try:
            rep = be.verifyReport
        except Exception:  # noqa: BLE001
            rep = None
        if not isinstance(rep, dict) or rep.get("pending"):
            return
        ok = bool(rep.get("ok"))
        self.verifyDone.emit(ok, str(rep.get("detail") or ("Verified" if ok else "Verification failed")))

    @Slot()
    def tutorialSeen(self):
        try:
            TUTORIAL_SEEN.parent.mkdir(parents=True, exist_ok=True)
            TUTORIAL_SEEN.write_text("1", encoding="utf-8")
        except Exception:
            pass

    @Slot(result=str)
    def version(self):
        """The package's own VERSION, so the More page never guesses."""
        try:
            return (HERE / "VERSION").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _read_device(self):
        """One `adb shell getprop` dump instead of nine round trips; runs on a
        worker thread because Qt WebChannel slots execute on the GUI thread
        (9 calls over Wi-Fi adb froze rendering ~530 ms at launch, measured
        2026-12-28)."""
        serial = _pick_serial()
        if not serial:
            out = json.dumps({"connected": False})
        else:
            props = {}
            for line in _sh([ADB, "-s", serial, "shell", "getprop"], timeout=8).splitlines():
                m = re.match(r"^\[([^\]]+)\]:\s*\[(.*)\]\s*$", line.strip())
                if m:
                    props[m.group(1)] = m.group(2)
            def prop(name):
                return props.get(name, "")
            slot = prop("ro.boot.slot_suffix").strip().lstrip("_")
            out = json.dumps({
                "connected": True,
                "serial": serial,
                "model": prop("ro.product.model"),
                "csc": prop("ro.csc.sales_code") or prop("ro.product.csc"),
                "build": prop("ro.build.id"),
                "oneui": prop("ro.build.version.oneui"),
                "slot": slot,
                "ab": bool(slot),
                "bootloader": prop("ro.boot.bootloader"),
            })
        self._device_cache = out
        self._device_loading = False
        try:
            self.deviceDone.emit(out)
        except RuntimeError:
            pass

    @Slot(result=str)
    def device(self):
        """Cached phone facts now, fresh answer on deviceDone — never blocks."""
        if not self._device_loading:
            self._device_loading = True
            threading.Thread(target=self._read_device, daemon=True).start()
        return self._device_cache if self._device_cache is not None else "{}"

    # Safety rails: this shell exposes named bridge methods only. It never
    # accepts raw shell strings from the page.
    def __init__(self):
        super().__init__()
        self._engine = None
        self._token = ""
        self._verify_wired = False
        self._latest_cache = None
        self._latest_loading = False
        self._device_cache = None
        self._device_loading = False
        self._parts_cache = None
        self._parts_loading = False

    @Slot(result=str)
    def requestConfirm(self):
        import secrets
        self._token = secrets.token_hex(16)
        return json.dumps({"ok": True, "token": self._token})

    @Slot(str, result=str)
    def shell(self, command):
        """The page never gets a raw shell: only named bridge reads exist."""
        return "Blocked: raw shell is disabled. Orbit only exposes named device reads."

    updateDone = Signal(bool, str)

    @Slot(str, result=str)
    def installUpdate(self, token=""):
        """Download, verify and install the published update for this tool."""
        import secrets
        if not token or not self._token or not secrets.compare_digest(str(token), str(self._token)):
            return json.dumps({"ok": False, "error": "Confirmation required."})
        self._token = ""
        import threading
        threading.Thread(target=self._do_update, daemon=True).start()
        return json.dumps({"ok": True, "started": True})

    def _do_update(self):
        import hashlib, shutil, tempfile, urllib.request
        try:
            req = urllib.request.Request(
                "https://www.getyahrootback.com/assets/versions.json",
                headers={"User-Agent": "Unbolt-orbit/1.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                d = json.loads(r.read())
                _ok, _err = _verify_manifest(d)
                if not _ok:
                    _log("update manifest rejected: %s" % _err)
                    raise RuntimeError(_err or "manifest signature invalid")
            tool = d["tools"]["orbit"]
            version = _tool_desktop_version(tool)
            if sys.platform == "win32":
                rel = tool.get("exe") or ""
                sha = tool.get("exeSha256") or ""
                url = "https://www.getyahrootback.com" + rel
            else:
                rel = tool.get("deb") or ""
                sha = tool.get("debSha256") or ""
                url = "https://www.getyahrootback.com" + rel
            if not isinstance(rel, str) or not rel.startswith("/downloads/") or ".." in rel or "?" in rel or "#" in rel:
                raise RuntimeError("manifest path not allowed")
            if not rel.endswith(".deb") and not rel.endswith(".exe"):
                raise RuntimeError("manifest file type not allowed")
            import re as _re
            sha = str(sha or "").strip().lower()
            if not _re.fullmatch(r"[0-9a-f]{64}", sha):
                raise RuntimeError("missing SHA-256 — refusing to install")
            # Never install an older version over a newer one (deb only) -
            # unless the installed one is withdrawn, which makes it a rollback.
            if sys.platform != "win32" and version:
                try:
                    inst = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "orbit-qt"],
                                          capture_output=True, text=True, timeout=10)
                    cur = (inst.stdout or "").strip()
                    withdrawn = [str(x) for x in (tool.get("withdrawn") or [])]
                    if inst.returncode == 0 and cur and cur not in withdrawn:
                        cmp = subprocess.run(["dpkg", "--compare-versions", version, "gt", cur])
                        if cmp.returncode != 0:
                            raise RuntimeError("already current (" + cur + ")")
                except FileNotFoundError:
                    pass
            fd, path = tempfile.mkstemp(prefix="unbolt-update-", suffix=".deb" if rel.endswith(".deb") else ".exe")
            digest = hashlib.sha256()
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Unbolt-orbit/1.0"}), timeout=120) as r, os.fdopen(fd, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk); digest.update(chunk)
            if digest.hexdigest() != sha:
                raise RuntimeError("SHA-256 mismatch — refusing to install")
            if sys.platform == "win32":
                subprocess.Popen([path])
                self.updateDone.emit(True, "Installer opened for v" + version)
            else:
                pk = shutil.which("pkexec")
                cmd = ([pk] if pk else ["sudo", "-n"]) + ["apt-get", "install", "-y", "--no-install-recommends", path]
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=420)
                if p.returncode != 0:
                    raise RuntimeError((p.stderr or p.stdout or "install failed").strip()[-300:])
                self.updateDone.emit(True, "Installed v" + version)
        except Exception as exc:  # noqa: BLE001
            self.updateDone.emit(False, str(exc)[:240])

    watchDone = Signal(str)

    @Slot(str, str, result=str)
    def latestBuild(self, model, region):
        """Resolve the newest published build for this model/CSC (background)."""
        import threading
        def work():
            try:
                _ensure_engine_path()
                import fusclient as _fus
                _c, info = _fus.resolve_firmware(model or "SM-F956B", region or "BTU", "",
                                                  log=lambda *a, **k: None)
                self.watchDone.emit(json.dumps({
                    "version": str(info.get("version", "")),
                    "filename": str(info.get("filename", "")),
                    "size": int(info.get("size", 0) or 0),
                    "crc32": str(info.get("crc32", "")),
                }))
            except Exception as exc:  # noqa: BLE001
                self.watchDone.emit(json.dumps({"error": str(exc)[:160]}))
        threading.Thread(target=work, daemon=True).start()
        return "started"

    targetDone = Signal(str)

    @Slot(str, str, str, result=str)
    def checkTarget(self, model, region, build):
        """Resolve a target with Samsung: version, size, CRC32 and the update-bit verdict."""
        import threading

        def work():
            try:
                _ensure_engine_path()
                import fusclient as _fus, safety as _safety
                _c, info = _fus.resolve_firmware((model or "").strip(), (region or "").strip(),
                                                 (build or "").strip(), log=lambda *a, **k: None)
                ver = str(info.get("version", ""))
                device_build = ""
                serial = _pick_serial()
                if serial:
                    device_build = _sh([ADB, "-s", serial, "shell", "getprop", "ro.build.id"], timeout=8)
                verdict = _safety.assess(ver, device_build or None)
                self.targetDone.emit(json.dumps({
                    "version": ver,
                    "filename": str(info.get("filename", "")),
                    "size": int(info.get("size", 0) or 0),
                    "crc32": str(info.get("crc32", "")),
                    "safety": {
                        "level": str(getattr(verdict, "level", "info")),
                        "headline": str(getattr(verdict, "headline", "")),
                        "detail": str(getattr(verdict, "detail", "")),
                        "blocks": bool(getattr(verdict, "blocks", False)),
                    },
                }))
            except Exception as exc:  # noqa: BLE001
                self.targetDone.emit(json.dumps({"error": str(exc)[:200]}))
        threading.Thread(target=work, daemon=True).start()
        return "started"

    @Slot(result=str)
    def pauseFetch(self):
        be = self._engine
        if be is None or not getattr(be, "_dl_active", False):
            return json.dumps({"ok": False, "message": "No transfer is running."})
        be.pauseDownload()
        return json.dumps({"ok": True, "message": "Paused — partial file kept for resume."})

    @Slot(result=str)
    def resumeFetch(self):
        be = self._engine
        if be is None or not getattr(be, "_dl_active", False):
            return json.dumps({"ok": False, "message": "No transfer is running."})
        be.resumeDownload()
        return json.dumps({"ok": True, "message": "Resumed."})

    @Slot(result=str)
    def cancelFetch(self):
        be = self._engine
        if be is None or not getattr(be, "_dl_active", False):
            return json.dumps({"ok": False, "message": "No transfer is running."})
        be.cancelDownload()
        return json.dumps({"ok": True, "message": "Cancelling…"})

    def _fetch_latest(self):
        """Fetch + verify the published manifest; runs on a worker thread so a
        slow or offline network can never freeze the GUI (Qt WebChannel slots
        execute on the main thread — a blocking urlopen stalled launch up to
        6 s)."""
        try:
            import json as _json, urllib.request
            req = urllib.request.Request(
                "https://www.getyahrootback.com/assets/versions.json",
                headers={"User-Agent": "Unbolt-orbit/1.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=6) as r:
                d = _json.loads(r.read())
                if not _verify_manifest(d)[0]:
                    out = _json.dumps({"error": "manifest signature invalid"})
                else:
                    tool = d["tools"]["orbit"]
                    out = _json.dumps({"version": _tool_desktop_version(tool),
                                       "withdrawn": [str(x) for x in (tool.get("withdrawn") or [])],
                                       "whatsNew": [str(x) for x in (tool.get("whatsNew") or [])][:8]})
        except Exception as exc:  # noqa: BLE001
            out = _json.dumps({"error": str(exc)[:100]})
        self._latest_cache = out
        self._latest_loading = False
        try:
            self.latestDone.emit(out)
        except RuntimeError:
            pass

    @Slot(result=str)
    def latest(self):
        """Published version for this tool, read server-side (no CORS)."""
        if self._latest_cache is not None:
            return self._latest_cache
        if not self._latest_loading:
            self._latest_loading = True
            threading.Thread(target=self._fetch_latest, daemon=True).start()
        return json.dumps({"pending": True})

    @Slot(str, str, str, result=str)
    def brandList(self, provider, query, option):
        """Live firmware lookup for Google Pixel and Xiaomi / Redmi / POCO.

        Calls the public Orbit endpoints on getyahrootback.com (the Worker
        talks to Google's own tables and the MIUI Updates Tracker index) so the
        desktop and Android apps share one implementation.
        """
        import urllib.parse
        import urllib.request
        p = (provider or "").strip().lower()
        q = (query or "").strip()[:60]
        opt = (option or "").strip().lower()
        try:
            if p == "google":
                kind = "ota" if opt == "ota" else "factory"
                url = "https://www.getyahrootback.com/api/orbit/google/list?kind=%s&q=%s" % (
                    kind, urllib.parse.quote(q))
            elif p == "xiaomi":
                method = opt if opt in ("recovery", "fastboot") else ""
                url = "https://www.getyahrootback.com/api/orbit/xiaomi/list?method=%s&q=%s" % (
                    method, urllib.parse.quote(q))
            else:
                return json.dumps({"ok": False, "error": "unknown provider"})
            req = urllib.request.Request(url, headers={
                "User-Agent": "Orbit/%s (desktop)" % _app_version(),
                "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read(2_000_000).decode("utf-8", "replace")
            return json.dumps(json.loads(raw))
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:180]})

    @Slot(str, result=str)
    def openExternal(self, url):
        """Open an https link (Android Flash Tool etc.) in the default browser."""
        u = str(url or "").strip()
        if not u.startswith("https://"):
            return "refused: only https links"
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            ok = QDesktopServices.openUrl(QUrl(u))
            return "opened" if ok else "could not open link"
        except Exception as exc:  # noqa: BLE001
            return "open failed: " + str(exc)[:120]

    @Slot(str, result=str)
    def openApp(self, name):
        """Open an allow-listed sibling app (Forge/Crucible/Hub); never a shell."""
        try:
            argv, err = _sibling_argv(name)
            if not argv:
                return json.dumps({"ok": False, "app": str(name or ""), "error": err})
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return json.dumps({"ok": True, "app": str(name or "").strip().lower(), "path": argv[0]})
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "app": str(name or ""), "error": str(exc)[:160]})

    def _brand_fetch(self, url, name, algo, expected):
        """Stream one official package into the downloads folder in a thread.

        Verifies the published hash when one exists and removes the .part on
        any mismatch or error. Emits fetchProgress / fetchDone like the
        Samsung engine so the UI and archive follow the same flow.
        """
        if getattr(self, "_brand_active", False):
            return "A fetch is already running."
        self._brand_active = True
        import hashlib
        import threading
        import urllib.request

        def work():
            target = _downloads_dir()
            try:
                target.mkdir(parents=True, exist_ok=True)
                part = target / (name + ".part")
                req = urllib.request.Request(url, headers={
                    "User-Agent": "Orbit/%s (desktop)" % _app_version()})
                h = hashlib.new(algo)
                last = -1
                done = 0
                with urllib.request.urlopen(req, timeout=60) as resp, part.open("wb") as fh:
                    total = int(resp.headers.get("Content-Length") or 0)
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        fh.write(chunk)
                        h.update(chunk)
                        done += len(chunk)
                        if total > 0:
                            pct = int(done * 100 / total)
                            if pct != last:
                                last = pct
                                self.fetchProgress.emit(str(pct))
                if expected and h.hexdigest().lower() != expected:
                    try:
                        part.unlink()
                    except OSError:
                        pass
                    self.fetchDone.emit(False, "%s mismatch — file removed" % algo.upper())
                    return
                out = target / name
                os.replace(part, out)
                self.fetchDone.emit(True, "saved in %s (%s)" % (target, _human_size(out.stat().st_size)))
            except Exception as exc:  # noqa: BLE001
                try:
                    (target / (name + ".part")).unlink()
                except OSError:
                    pass
                self.fetchDone.emit(False, str(exc)[:200])
            finally:
                self._brand_active = False

        threading.Thread(target=work, daemon=True).start()
        return "started"

    @Slot(str, str, str, result=str)
    def googleDownload(self, url, filename, sha256):
        """Download an official Google Pixel factory/OTA zip into downloads."""
        u = str(url or "").strip()
        name = str(filename or "").strip()
        digest = str(sha256 or "").strip().lower()
        if not u.startswith("https://dl.google.com/") or ".zip" not in u:
            return "refused: only official dl.google.com zip links"
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$", name):
            return "refused: bad filename"
        if digest and not re.match(r"^[0-9a-f]{64}$", digest):
            return "refused: bad sha256"
        return self._brand_fetch(u, name, "sha256", digest)

    @Slot(str, str, str, str, str, result=str)
    def xiaomiDownload(self, codename, version, method, filename, md5):
        """Download an official Xiaomi recovery/fastboot package via Orbit."""
        import urllib.parse
        c = str(codename or "").strip()
        v = str(version or "").strip()
        m = str(method or "").strip()
        name = str(filename or "").strip()
        digest = str(md5 or "").strip().lower()
        if not re.match(r"^[A-Za-z0-9_-]{1,48}$", c):
            return "refused: invalid codename"
        if not re.match(r"^[A-Za-z0-9._-]{1,48}$", v):
            return "refused: invalid version"
        if m not in ("Recovery", "Fastboot"):
            return "refused: invalid method"
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$", name):
            return "refused: bad filename"
        if digest and not re.match(r"^[0-9a-f]{32}$", digest):
            digest = ""
        url = "https://www.getyahrootback.com/api/orbit/xiaomi/download?" + urllib.parse.urlencode(
            {"codename": c, "version": v, "method": m})
        return self._brand_fetch(url, name, "md5", digest)

    @Slot(str, result=str)
    def cscList(self, model):
        """Every region/CSC with a released build for this model."""
        model = (model or "").strip().upper()
        if not model:
            return json.dumps({"ok": False, "error": "Enter a model first", "list": []})
        try:
            _ensure_engine_path()
            import fusclient as _fus
            found = [str(c) for c in _fus.get_csc_list(model)]
            return json.dumps({"ok": True, "list": found})
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:120], "list": []})

    @Slot(result=str)
    def usb(self):
        """Host-side `adb devices` for the connection doctor."""
        try:
            return _sh([ADB, "devices"], timeout=8).strip() or "adb returned nothing"
        except Exception as exc:  # noqa: BLE001
            return "adb failed: " + str(exc)[:160]

    def _read_partitions(self):
        serial = _pick_serial()
        if not serial:
            out = "[]"
        else:
            raw = _sh([ADB, "-s", serial, "shell", "ls", "/dev/block/by-name"], timeout=12)
            out = json.dumps([n for n in raw.split() if n])
        self._parts_cache = out
        self._parts_loading = False
        try:
            self.partitionsDone.emit(out)
        except RuntimeError:
            pass

    @Slot(result=str)
    def partitions(self):
        """Partition names as the phone reports them (read-only), off-thread."""
        if not self._parts_loading:
            self._parts_loading = True
            threading.Thread(target=self._read_partitions, daemon=True).start()
        return self._parts_cache if self._parts_cache is not None else "[]"

    @Slot(str, str, result=str)
    def buildHistory(self, model, region):
        """Every released build for model/CSC (SmartHistory, FOTA fallback)."""
        model = (model or "").strip().upper()
        region = (region or "").strip().upper()
        if not model or not region:
            return json.dumps({"ok": False, "error": "Enter a model and CSC first.", "builds": []})
        try:
            _ensure_engine_path()
            import fusclient as _fus
            rows = _fus.version_history(model, region)
            out = [{"version": str(r.get("version", "")), "os": str(r.get("os", ""))}
                   for r in rows if r.get("version")]
            return json.dumps({"ok": bool(out), "model": model, "csc": region, "builds": out})
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:200], "builds": []})

    @Slot(result=str)
    def serviceStatus(self):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.status())
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160], "tools": {}})

    @Slot(result=str)
    def detectDownload(self):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.detect_download())
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160]})

    @Slot(str, result=str)
    def dumpPit(self, folder):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.dump_pit(str(_downloads_dir())))
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160]})

    @Slot(str, result=str)
    def printPit(self, file):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.print_pit(file or ""))
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160]})

    @Slot(str, result=str)
    def verifyMd5(self, folder):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.verify_md5(folder or str(_downloads_dir())))
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160], "files": []})

    @Slot(str, result=str)
    def scanSlots(self, folder):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.scan_slots(folder or str(_downloads_dir())))
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160], "slots": {}})

    @Slot(str, bool, bool, bool, result=str)
    def flashFirmware(self, folder, check_only, reboot, use_csc):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.flash(folder or str(_downloads_dir()), bool(check_only), bool(reboot), bool(use_csc)))
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160]})

    @Slot(str, result=str)
    def rebootDevice(self, mode):
        try:
            _ensure_engine_path()
            import service as _svc
            return json.dumps(_svc.reboot("download" if str(mode) == "download" else "normal"))
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)[:160]})

    @Slot(str)
    def copyText(self, text):
        """Copy a short string (a SHA-256) to the desktop clipboard."""
        try:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                app.clipboard().setText(str(text or "")[:512])
        except Exception:  # noqa: BLE001
            pass

    @Slot(result=str)
    def openDownloads(self):
        """Open the shared downloads folder in the desktop file manager."""
        try:
            target = _downloads_dir()
            target.mkdir(parents=True, exist_ok=True)
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
            return "opened" if ok else "could not open the folder"
        except Exception as exc:  # noqa: BLE001
            return "open failed: %s" % str(exc)[:120]

    @Slot(result=str)
    def archive(self):
        """Downloaded files with their hashes, from the one downloads folder.

        Firmware is hundreds of megabytes, so hashing it on every page view made
        the whole desktop stutter. The hash is cached by path+size+mtime; only a
        new or changed file is read again.
        """
        import hashlib
        root = _downloads_dir()
        cache_path = Path.home() / ".cache" / "unbolt-orbit" / "archive.json"
        cache = {}
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cache = {}
        rows = []
        dirty = False
        if root.is_dir():
            files = []
            for f in root.rglob("*"):
                try:
                    if f.is_file():
                        files.append((f.stat().st_mtime_ns, f))
                except OSError:
                    continue
            files.sort(key=lambda pair: -pair[0])
            for _mt, f in files[:60]:
                try:
                    st = f.stat()
                except OSError:
                    continue
                if st.st_size > 400 * 1024 * 1024:
                    continue
                key = str(f.relative_to(root))
                ent = cache.get(key)
                if ent and ent.get("size") == st.st_size and ent.get("mtime") == st.st_mtime_ns and ent.get("sha"):
                    h = ent["sha"]
                else:
                    try:
                        hh = hashlib.sha256()
                        with f.open("rb") as fh:
                            for chunk in iter(lambda: fh.read(1 << 20), b""):
                                hh.update(chunk)
                        h = hh.hexdigest()
                    except OSError:
                        h = ""
                    cache[key] = {"size": st.st_size, "mtime": st.st_mtime_ns, "sha": h}
                    dirty = True
                rows.append({"name": key,
                             "size": _human_size(st.st_size),
                             "sha": h})
        if dirty:
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(cache), encoding="utf-8")
            except OSError:
                pass
        return json.dumps(rows)


LOG = Path(os.environ.get("UNBOLT_LOG", str(Path.home()/".local/share/unbolt-run/orbit-web.log")))


def _log(line):
    # Log handling: cap the file and keep it private (it carries the device serial).
    path = LOG
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > 200_000:
            keep = path.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
            path.write_text("\n".join(keep) + "\n", encoding="utf-8")
        with path.open("a", encoding="utf-8") as f:
            f.write(line.rstrip() + "\n")
        os.chmod(path, 0o600)
    except OSError:
        pass


# Crash handling + support bundle (support.py, same shape in every program).
def _app_version():
    try:
        return (Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip()
    except Exception:
        return "unknown"


def _tool_desktop_version(tool):
    """Desktop release version from the site manifest: desktopVersion, then version."""
    tool = tool or {}
    return str(tool.get("desktopVersion") or tool.get("version") or "")


def _wire_support(app):
    """Install the crash handler and answer `--support-bundle <file>`."""
    import support as _support
    from PySide6.QtWidgets import QMessageBox

    def show(title, text):
        QMessageBox.critical(None, title, text)

    _support.install_crash_handler(_log, _app_version(), show=show,
                                  app_name='Orbit', log_path=LOG)
    sys.excepthook.set_bundle_writer(
        lambda dest: _support.write_support_bundle(
            dest, LOG, Path(__file__).resolve().parent.name, _app_version()))

    args = list(sys.argv[1:])
    if "--support-bundle" in args:
        i = args.index("--support-bundle")
        dest = Path(args[i + 1]) if len(args) > i + 1 else Path.home() / "unbolt-support.zip"
        out = _support.write_support_bundle(dest, LOG, Path(__file__).resolve().parent.name, _app_version())
        print(out)
        raise SystemExit(0)


def _verify_manifest(manifest):
    """Fail closed unless the update manifest carries a valid signature.

    The manifest decides which .deb this program installs as root, so an
    unsigned or edited manifest is treated as empty. Signature covers the
    canonical JSON (sorted keys, compact separators, signature fields removed)
    and is checked with the same verifier and trusted key file Hub ships.
    """
    sig = manifest.get("manifestSignature") or ""
    kid = manifest.get("manifestSigKeyId") or ""
    alg = manifest.get("manifestSignatureAlg") or ""
    if not sig or not kid:
        return False, "manifest is unsigned"
    here = Path(__file__).resolve().parent
    keys = here / "tools" / "update-trusted-keys.json"
    if keys.is_file():
        os.environ.setdefault("UNBOLT_UPDATE_TRUSTED_KEYS", str(keys))
    sys.path.insert(0, str(here / "tools"))
    try:
        import updater_signature as _us
    except Exception as exc:
        return False, "verifier missing: %s" % exc
    body = {k: v for k, v in manifest.items()
            if k not in ("manifestSignature", "manifestSigKeyId", "manifestSignatureAlg")}
    payload = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ok, err = _us.verify_signature_fields(
        {"manifestSignature": sig, "manifestSigKeyId": kid, "manifestSignatureAlg": alg},
        prefix="", message=payload)
    return bool(ok), (err or "")


class _LocalPage(QWebEnginePage):
    """The bundled UI is the only thing this view may show.

    The Qt web channel is reachable from whatever page this page object loads,
    so a remote navigation would hand the bridge (device reads, fetch,
    install) to foreign JavaScript. Only local content is allowed.
    """

    _ALLOWED = ("file", "data", "about", "qrc")

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if url.scheme() in self._ALLOWED:
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)
        _log("blocked navigation to %s" % url.toString())
        return False


def main():
    if "--version" in sys.argv[1:]:
        print("Orbit %s" % _app_version())
        return 0
    if "--help" in sys.argv[1:] or "-h" in sys.argv[1:]:
        print("Orbit %s\nUsage: orbit-qt-gui [--version] [--support-bundle <zip>]" % _app_version())
        return 0
 # Bundled Android platform-tools (Windows installer/onedir).
    _pt = HERE / "platform-tools"
    if _pt.is_dir():
        os.environ["PATH"] = str(_pt) + os.pathsep + os.environ.get("PATH", "")
 # High-DPI . Qt 6 scales by
 # default, but the rounding policy has to be PassThrough or a 1.25/1.5
 # desktop scale snaps to 1 and the whole UI renders soft.
    from PySide6.QtCore import Qt
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    os.environ.setdefault("QT_SCALE_FACTOR_ROUNDING_POLICY", "PassThrough")
    app = QApplication(sys.argv)
    _wire_support(app)
    _log("start %s" % __import__("datetime").datetime.now().isoformat(timespec="seconds"))
 # Persistent profile: localStorage must survive restarts so the first-run
 # tutorial really is first-run only, not every launch.
    prof = QWebEngineProfile("unbolt-orbit", app)
    prof.setPersistentStoragePath(str(DATA / "web"))
    prof.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
    prof.setHttpCacheType(QWebEngineProfile.NoCache)
    view = QWebEngineView()
    page = _LocalPage(prof, view)
    view.setPage(page)
    channel = QWebChannel(page)
    bridge = Bridge()
    channel.registerObject("unbolt", bridge)
    page.setWebChannel(channel)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
    if TUTORIAL_SEEN.is_file():
        mark = QWebEngineScript()
        mark.setName("orbit-tutorial-seen")
        mark.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        mark.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        mark.setSourceCode("window.__orbitTutorialSeen = true;")
        page.scripts().insert(mark)
    def _kit(name):
        """Read a shared-kit file; a packaged build without it degrades, never crashes."""
        try:
            return (_shell_dir / name).read_text(encoding="utf-8")
        except OSError as exc:
            _log("kit file missing: %s (%s)" % (name, exc))
            return ""

    _html = (HERE / "index.html").read_text(encoding="utf-8")
    _shell_dir = HERE if (HERE / "suite-shell.js").is_file() else HERE.parent
    _shell_css = _kit("suite-shell.css")
    _shell_js = _kit("suite-shell.js")
    _presets_js = _kit("suite-presets.js")
    _motion_js = _kit("suite-motion.js")
    # Languages: every i18n/*.json beside the shared shell, injected before the
    # shell runs. Missing or broken files fall back to English, never a crash.
    _locales = {}
    _i18n_dir = _shell_dir / "i18n"
    if _i18n_dir.is_dir():
        for _f in sorted(_i18n_dir.glob("*.json")):
            try:
                _locales[_f.stem] = json.loads(_f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as _exc:
                _log("i18n: skipped %s: %s" % (_f, _exc))
    if _locales:
        _shell_js = "window.__UNBOLT_LOCALES__ = %s;\n" % json.dumps(_locales, ensure_ascii=False) + _shell_js
    _html = _html.replace('<link rel="stylesheet" href="/__kit__/suite-shell.css">',
                          '<style>' + _shell_css + '</style>')
    _html = _html.replace('<script src="/__kit__/suite-shell.js"></script>',
                          '<script>' + _shell_js + '</script>')
    _html = _html.replace('<script src="/__kit__/suite-presets.js"></script>',
                          '<script>' + _presets_js + '</script>')
    _html = _html.replace('<script src="/__kit__/suite-motion.js"></script>',
                          '<script>' + _motion_js + '</script>')
 # Packaged builds carry their own copy of the shared kit beside the app; the
 # dev tree keeps it one level up. Resolve whichever exists.
    _local = (HERE / "ui.css").is_file()
    _css = HERE / "ui.css" if _local else HERE.parent / "ui.css"
    _stamp = max((HERE / "index.html").stat().st_mtime, _css.stat().st_mtime)
    if _local:
        _html = _html.replace('href="../ui.css"', 'href="ui.css?v=%d"' % int(_stamp))
        _html = _html.replace('href="../bolt-splash.css"', 'href="bolt-splash.css?v=%d"' % int(_stamp))
        _html = _html.replace('src="../bolt-splash.js"', 'src="bolt-splash.js?v=%d"' % int(_stamp))
    else:
        _html = _html.replace('href="../ui.css"', 'href="../ui.css?v=%d"' % int(_stamp))
    _html = _html.replace('src="app.js"', 'src="app.js?v=%d"' % int(_stamp))
 # The "kit <epoch>" corner stamp was a development marker; it is visible to
 # users and has no place in a shipped screen .
 # The stamp is still computed above and still busts the HTML cache.
    _html = _html
    win = QMainWindow()
    win.setCentralWidget(view)
    # Opt-in crash reports: the toggle lives in the page; remember it for the
    # crash hook. Nothing is ever sent - the hook only opens a draft.
    # The page loads from a file:// origin, where localStorage access is denied
    # (opaque origin); read it through a guarded closure so a denied read never
    # raises an uncaught SecurityError into the console on every launch.
    view.page().runJavaScript(
        "(function(){try{return localStorage.getItem('polyqon.suite.telemetry')}catch(e){return null}})()",
        lambda v: _support.set_optin(str(v) == "1"))
    win.setWindowTitle("Orbit")
    app.setDesktopFileName("orbit-qt")  # Wayland/X11 app_id must match the .desktop file

    import support as _support
    _support.add_help_menu(
        win, app_name="Orbit", version=_app_version(), log_path=LOG,
        write_bundle=lambda dest: _support.write_support_bundle(
            dest, LOG, Path(__file__).resolve().parent.name, _app_version()))
    win.resize(1360, 900)
    def on_load(ok):
        _log("load finished ok=%s url=%s" % (ok, view.url().toString()))
    view.loadFinished.connect(on_load)
    view.page().javaScriptConsoleMessage = lambda level, msg, line, src: _log("js[%s] %s (%s:%s)" % (level, msg, src, line))
    view.setHtml(_html, QUrl.fromLocalFile(str(HERE / "index.html")))
    win.show()
    # Verification hook: UNBOLT_GRAB=<png> renders the kit
    # headless and exits, so a desktop UI can be reviewed without a display.
    _grab = os.environ.get("UNBOLT_GRAB")
    if _grab:
        def _do_grab():
            try:
                pix = win.grab()
                pix.save(_grab)
            finally:
                app.quit()
        from PySide6.QtCore import QTimer as _QTimer
        _QTimer.singleShot(int(os.environ.get("UNBOLT_GRAB_DELAY", "7000")), _do_grab)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
