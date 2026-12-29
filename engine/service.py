# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Unbolt Inc <root@getyahrootback.com>
"""Device service helpers for Orbit: download-mode detect, PIT, verify, flash.

Every action is an explicit, named function driven by the desktop bridge.
Flashing is composed from odin4 for Odin archives and heimdall for raw
partitions; nothing runs without a user confirmation in the UI.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

SLOT_RE = {
    "BL": re.compile(r"^BL[_-]", re.I),
    "AP": re.compile(r"^AP[_-]", re.I),
    "CP": re.compile(r"^CP[_-]", re.I),
    "CSC": re.compile(r"^CSC[_-]", re.I),
    "HOME_CSC": re.compile(r"^HOME[_-]?CSC[_-]", re.I),
    "USERDATA": re.compile(r"^USERDATA[_-]", re.I),
}
ODIN4_FLAGS = {"BL": "-b", "AP": "-a", "CP": "-c", "CSC": "-s", "USERDATA": "-u"}


def _which(name: str) -> str:
    return shutil.which(name) or shutil.which(name, path=str(Path.home() / ".local/bin")) or ""


def _run(argv: list[str], timeout: int = 60) -> dict:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"ok": p.returncode == 0, "rc": p.returncode,
                "out": ((p.stdout or "") + "\n" + (p.stderr or "")).strip()}
    except FileNotFoundError:
        return {"ok": False, "rc": 127, "out": f"{argv[0]} is not installed"}
    except subprocess.TimeoutExpired as exc:
        out = ((exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""))
        return {"ok": False, "rc": 124, "out": (out + "\ntimed out").strip()}


def status() -> dict:
    tools = {n: bool(_which(n)) for n in ("odin4", "heimdall", "adb", "samloader")}
    adb_devices: list[str] = []
    adb = _which("adb")
    if adb:
        r = _run([adb, "devices"], timeout=10)
        for line in r["out"].splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device" and not parts[0].startswith("emulator-"):
                adb_devices.append(parts[0])
    return {"ok": True, "tools": tools, "adb": adb_devices}


def detect_download() -> dict:
    out: dict = {"ok": False, "odin4": "", "heimdall": ""}
    odin = _which("odin4")
    if odin:
        r = _run([odin, "-l"], timeout=25)
        out["odin4"] = r["out"][:2000]
        if r["ok"] and r["out"] and "no device" not in r["out"].lower():
            out["ok"] = True
    hei = _which("heimdall")
    if hei:
        r = _run([hei, "detect"], timeout=20)
        out["heimdall"] = r["out"][:2000]
        if r["ok"]:
            out["ok"] = True
    return out


def dump_pit(folder: str = "") -> dict:
    hei = _which("heimdall")
    if not hei:
        return {"ok": False, "error": "heimdall is not installed"}
    out_dir = Path(folder).expanduser() if folder else Path.home() / "Downloads" / "orbit"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / ("pit-%s.bin" % time.strftime("%Y%m%d-%H%M%S"))
    r = _run([hei, "download-pit", "--output", str(path)], timeout=120)
    ok = bool(r["ok"] and path.is_file())
    return {"ok": ok, "path": str(path) if ok else "", "out": r["out"][-3000:]}


def print_pit(file: str = "") -> dict:
    hei = _which("heimdall")
    if not hei:
        return {"ok": False, "error": "heimdall is not installed"}
    argv = [hei, "print-pit"]
    if file.strip():
        argv += ["--file", str(Path(file).expanduser())]
    r = _run(argv, timeout=90)
    return {"ok": r["ok"], "out": r["out"][-12000:]}


def verify_md5(folder: str = "") -> dict:
    base = Path(folder).expanduser() if folder else Path.home() / "Downloads" / "orbit"
    files = sorted(p for p in base.iterdir() if p.is_file() and p.name.lower().endswith(".tar.md5")) if base.is_dir() else []
    rows = []
    for p in files:
        size = p.stat().st_size
        if size < 33:
            rows.append({"file": p.name, "ok": False, "why": "too small"})
            continue
        h = hashlib.md5()
        remaining = size - 32
        with p.open("rb") as fh:
            while remaining > 0:
                chunk = fh.read(min(1 << 20, remaining))
                if not chunk:
                    break
                h.update(chunk)
                remaining -= len(chunk)
            trailer = fh.read(32).decode("ascii", "replace").strip().lower()
        calc = h.hexdigest()
        rows.append({"file": p.name, "ok": calc == trailer, "md5": calc, "trailer": trailer})
    return {"ok": all(r.get("ok") for r in rows) if rows else True, "folder": str(base), "files": rows}


def scan_slots(folder: str) -> dict:
    base = Path(folder).expanduser()
    found: dict[str, str] = {}
    if not base.is_dir():
        return {"ok": False, "error": "folder not found: %s" % base, "slots": {}}
    for p in sorted(base.iterdir()):
        if not p.is_file():
            continue
        low = p.name.lower()
        if not (low.endswith(".tar.md5") or low.endswith(".tar") or low.endswith(".zip")):
            continue
        for slot, pat in SLOT_RE.items():
            if pat.search(p.name) and slot not in found:
                found[slot] = str(p)
    return {"ok": bool(found), "folder": str(base), "slots": found}


def flash(folder: str, check_only: bool = True, reboot: bool = True,
          use_csc: bool = False, device: str = "") -> dict:
    odin = _which("odin4")
    if not odin:
        return {"ok": False, "error": "odin4 is not installed"}
    scan = scan_slots(folder)
    if not scan.get("ok"):
        return {"ok": False, "error": scan.get("error") or "no BL/AP/CP/CSC archives found", "slots": scan.get("slots", {})}
    slots = dict(scan["slots"])
    if not use_csc and "HOME_CSC" in slots:
        slots.pop("CSC", None)
    elif use_csc:
        slots.pop("HOME_CSC", None)
    argv = [odin]
    used = []
    for slot in ("BL", "AP", "CP", "CSC", "USERDATA"):
        if slot in slots and slot in ODIN4_FLAGS:
            argv += [ODIN4_FLAGS[slot], slots[slot]]
            used.append(slot)
    if device.strip():
        argv += ["-d", device.strip()]
    if check_only:
        argv.append("--check-only")
    if reboot and not check_only:
        argv.append("--reboot")
    r = _run(argv, timeout=180 if check_only else 3600)
    return {"ok": r["ok"], "rc": r["rc"], "dry_run": bool(check_only),
            "used": used, "slots": slots, "out": r["out"][-12000:]}


def reboot(mode: str = "download") -> dict:
    adb = _which("adb")
    if not adb:
        return {"ok": False, "error": "adb is not installed"}
    r = _run([adb, "devices"], timeout=8)
    serial = ""
    for line in r["out"].splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device" and not parts[0].startswith("emulator-"):
            serial = parts[0]
            break
    if not serial:
        return {"ok": False, "error": "no adb device connected"}
    target = "download" if mode == "download" else ""
    res = _run([adb, "-s", serial, "reboot"] + ([target] if target else []), timeout=20)
    return {"ok": res["ok"], "serial": serial, "out": res["out"]}
