#!/usr/bin/env python3
# Orbit — FWAtlas (archive.org) firmware source.
# GPL-3.0, same as Orbit.
"""
FWAtlas provider.

The FWAtlas uploader publishes complete Samsung FUS sets on archive.org as
    fwatlas-samsung-<model>-<build>
e.g. fwatlas-samsung-sm-f956b-f956bxxs4dzi1

Each item holds one ZIP per region/CSC (built from the same four-file Odin set
Samsung serves) plus an archive.org metadata file with size + MD5 per blob.

This module is deliberately dependency-light (requests only) and read-only: it
lists items, lists files, and downloads a chosen file with resume + MD5 check.
It never posts, never authenticates, and never touches Samsung.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable, Optional

import requests

ADVANCEDSEARCH = "https://archive.org/advancedsearch.php"
METADATA = "https://archive.org/metadata/{identifier}"
DOWNLOAD = "https://archive.org/download/{identifier}/{name}"
USER_AGENT = "Orbit-FWAtlas/1.0 (+https://www.getyahrootback.com)"

MODEL_RE = re.compile(r"^SM-[A-Z0-9]{4,6}$", re.I)


def csc_from_name(name: str) -> str:
    """Region/CSC triple from a Samsung firmware filename.

    Samsung names a set `SM-<model>_<PDA build>_<CSC build>.zip`, e.g.
        SM-F956B_F956BXXU4EZIH_F956BOLE4EZIH.zip
    The PDA and CSC segments start with the same model code (F956B here), so
    the three characters that follow that shared prefix in the CSC segment are
    the region code — OLE, not the model code. Returns "" when the name does
    not carry a recognisable CSC segment.
    """
    stem = os.path.basename(name)
    if stem.lower().endswith(".zip"):
        stem = stem[:-4]
    parts = stem.split("_")
    if len(parts) < 3:
        return ""
    pda, csc_build = parts[1], parts[-1]
    shared = 0
    while (shared < min(len(pda), len(csc_build))
           and pda[shared] == csc_build[shared]):
        shared += 1
    code = csc_build[shared:shared + 3].upper()
    return code if re.fullmatch(r"[A-Z0-9]{3}", code) else ""


@dataclass(frozen=True)
class FwItem:
    """One archive.org item = one Samsung build for one model."""
    identifier: str
    title: str
    build: str
    public_date: str = ""

    @property
    def display(self) -> str:
        return f"{self.build}  ({self.public_date[:10]})" if self.public_date else self.build


@dataclass(frozen=True)
class FwFile:
    name: str
    size: int
    md5: str

    @property
    def human(self) -> str:
        n = float(self.size)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if n < 1024 or unit == "TB":
                return f"{n:.1f} {unit}"
            n /= 1024
        return f"{self.size} B"

    @property
    def csc(self) -> str:
        """Region tag from Samsung's own filename (best effort, "" if none)."""
        return csc_from_name(self.name)


def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def _get(url: str, **kw) -> requests.Response:
    kw.setdefault("timeout", 30)
    r = _session().get(url, **kw)
    r.raise_for_status()
    return r


def list_items(model: str, rows: int = 200) -> list[FwItem]:
    """Every FWAtlas item for a Samsung model, newest build first."""
    if not MODEL_RE.match(model.strip()):
        raise ValueError(f"not a Samsung model name: {model!r}")
    slug = model.strip().lower()
    q = f"identifier:fwatlas-samsung-{slug}*"
    params = {
        "q": q,
        "fl[]": ["identifier", "title", "publicdate"],
        "rows": str(rows),
        "page": "1",
        "output": "json",
    }
    r = _get(ADVANCEDSEARCH, params=params)
    docs = r.json().get("response", {}).get("docs", [])
    out: list[FwItem] = []
    for d in docs:
        ident = d.get("identifier", "")
        m = re.search(r"-([a-z0-9]{6,})\s*$", ident, re.I)
        build = (m.group(1) if m else ident.split("-")[-1]).upper()
        out.append(FwItem(identifier=ident, title=d.get("title", ""),
                          build=build, public_date=d.get("publicdate", "")))
    out.sort(key=lambda i: i.build, reverse=True)
    return out


def list_files(identifier: str) -> list[FwFile]:
    """Files in one item, with size and md5 as published by archive.org."""
    r = _get(METADATA.format(identifier=urllib.parse.quote(identifier)))
    meta = r.json()
    files = []
    for f in meta.get("files", []):
        name = f.get("name", "")
        if not name or name.endswith((".xml", ".sqlite", ".torrent")):
            continue
        try:
            size = int(f.get("size", 0))
        except (TypeError, ValueError):
            size = 0
        files.append(FwFile(name=name, size=size, md5=f.get("md5", "")))
    files.sort(key=lambda f: f.name)
    return files


def direct_url(identifier: str, name: str) -> str:
    return DOWNLOAD.format(identifier=urllib.parse.quote(identifier),
                           name=urllib.parse.quote(name))


def _md5_of(path: str, progress: Optional[Callable[[int, int], None]] = None) -> str:
    h = hashlib.md5()
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return h.hexdigest()


def download(identifier: str, name: str, dest_dir: str,
             expected_md5: str = "", expected_size: int = 0,
             progress: Optional[Callable[[int, int], None]] = None,
             chunk: int = 1 << 20, retries: int = 4) -> str:
    """
    Resumable download of one file, verified against the published size + md5.

    Returns the final path. Reuses a .part file when present, so a dropped
    connection costs nothing. Raises on a hash mismatch (the file is left in
    place, renamed .bad, so it can be inspected rather than silently trusted).
    """
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(name))
    part = dest + ".part"
    url = direct_url(identifier, name)

    have = os.path.getsize(part) if os.path.exists(part) else 0
    if expected_size and have == expected_size:
        pass  # already complete, just verify below
    else:
        for attempt in range(1, retries + 1):
            headers = {"Range": f"bytes={have}-"} if have else {}
            try:
                with _session().get(url, headers=headers, stream=True,
                                    timeout=(30, 120)) as r:
                    if r.status_code == 416:      # nothing left to send
                        break
                    if have and r.status_code == 200:
                        have = 0                  # server ignored Range; restart
                    r.raise_for_status()
                    total = int(r.headers.get("Content-Length", 0)) + have
                    mode = "ab" if have else "wb"
                    with open(part, mode) as fh:
                        done = have
                        for block in r.iter_content(chunk):
                            if not block:
                                continue
                            fh.write(block)
                            done += len(block)
                            if progress:
                                progress(done, total or (expected_size or done))
                break
            except Exception:
                have = os.path.getsize(part) if os.path.exists(part) else 0
                if attempt == retries:
                    raise
                time.sleep(min(2 ** attempt, 15))

    size = os.path.getsize(part)
    if expected_size and size != expected_size:
        raise IOError(f"size mismatch: got {size}, published {expected_size}")

    if expected_md5:
        digest = _md5_of(part, progress)
        if digest.lower() != expected_md5.lower():
            bad = dest + ".bad"
            os.replace(part, bad)
            raise IOError(f"md5 mismatch: got {digest}, published {expected_md5} "
                          f"-> kept as {bad}")

    os.replace(part, dest)
    if expected_md5:
        with open(dest + ".md5", "w", encoding="utf-8") as fh:
            fh.write(f"{expected_md5}  {os.path.basename(dest)}\n")
    return dest


def catalogue(model: str) -> dict[str, list[FwFile]]:
    """Convenience: {build: [files]} for every FWAtlas item of a model."""
    return {i.build: list_files(i.identifier) for i in list_items(model)}


if __name__ == "__main__":  # tiny smoke test
    import sys
    model = sys.argv[1] if len(sys.argv) > 1 else "SM-F956B"
    items = list_items(model)
    print(f"{len(items)} FWAtlas items for {model}")
    for it in items:
        files = list_files(it.identifier)
        total = sum(f.size for f in files if f.name.endswith(".zip"))
        print(f"  {it.identifier}  {it.public_date[:10]}  "
              f"{len(files)} files  {total/1e9:.1f} GB")
