# SPDX-License-Identifier: GPL-3.0-or-later
# fusclient — Samsung FUS firmware downloader
#
# A direct client for Samsung's FUS (Firmware Update Server) protocol:
#   * no account, no login, no throttling — straight from Samsung's CDN
#   * modern "SmartDownload" channel + legacy channel fallback
#   * resumable downloads (Range), CRC32 + Content-MD5 + tar-md5 verification
#   * .enc4/.enc2 decryption, per-part extraction (BL/AP/CP/CSC/HOME_CSC)
#   * factory (fac) channel via IMEI/serial
#
# Protocol reference implementations (GPL-3.0):
#   * samloader  (c) 2020 nlscc        — legacy flow
#   * Bifrost    (c) Zachary Wander    — modern flow + auth_param.dat scheme
# auth_param.dat is bundled from Bifrost (GPL-3.0, common/src/commonMain/
# composeResources/files/auth_param.dat); it is a fixed Samsung-proprietary
# block used to sign FUS nonces, distributed with attribution.

import argparse
import base64
import fnmatch
import hashlib
import json
import os
import random
import re
import struct
import sys
import tarfile
import threading
import time
import zlib
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlencode

import requests
from Cryptodome.Cipher import AES

import fastdl
import fwarchive

__version__ = "2.3.0"

MANIFEST_NAME = "SHA256SUMS.txt"

UA_MODERN = "SMART 2.0"
UA_LEGACY = "Kiss2.0_FUS"
UA_FOTA = "Kies2.0_FUS"

FUS_HOST = "https://neofussvr.sslcs.cdngc.net"
# Samsung serves both channels from this endpoint over HTTPS now
# (cloud-neofussvr.samsungmobile.com/NF_SmartDownloadBinaryForMass.do is dead —
#  the domain became an S3 bucket; verified 2026-10-22.)
CLOUD_URL = ("https://cloud-neofussvr.samsungmobile.com/"
             "NF_DownloadBinaryForMass.do")
FOTA_VER_URL = "https://fota-cloud-dn.ospserver.net/firmware/{region}/{model}/version.xml"
DOC_HOST = "https://doc.samsungmobile.com/{model}/{region}/doc.html"

# Second route: Orbit's own website Worker serves the same FUS metadata and
# the same encrypted payload (GET /api/orbit/resolve + GET /api/orbit/download).
# ORBIT_SITE overrides the host and
# ORBIT_ROUTE picks the route: auto (direct first, site on a throttle),
# direct (FUS only) or site (the endpoint only).
SITE_BASE = "https://www.getyahrootback.com"
SITE_RESOLVE_PATH = "/api/orbit/resolve"
SITE_DOWNLOAD_PATH = "/api/orbit/download"
ROUTE_MODES = ("auto", "direct", "site")

PARTS = ["BL", "AP", "CP", "CSC", "HOME_CSC"]

# ---------------------------------------------------------------- auth params

SHIFT_INDICES = [0, 5, 10, 15, 4, 9, 14, 3, 8, 13, 2, 7, 12, 1, 6, 11]


class AuthParams:
    """Wraps the bundled auth_param.dat blob (56-byte header + tables)."""

    def __init__(self, data: bytes):
        if len(data) < 56:
            raise ValueError("auth_param.dat too small/corrupt")
        self.data = data
        vals = [int.from_bytes(data[i * 4:(i + 1) * 4], "little") for i in range(14)]
        self.magic = vals[0]
        self.alignment = vals[1]
        # Kotlin order: block1..6 -> (offset, size) pairs
        self.b1 = (vals[2], vals[3])
        self.b2 = (vals[4], vals[5])
        self.b5 = (vals[6], vals[7])
        self.b6 = (vals[8], vals[9])
        self.b3 = (vals[10], vals[11])
        self.b4 = (vals[12], vals[13])

    def get(self, pos: int, length: int = 1) -> bytes:
        p = 56 + pos
        if p < 56 or p + length > len(self.data):
            raise IndexError(f"auth_param read out of range: {p}+{length}")
        return self.data[p:p + length]


def authenticate_block(ap: AuthParams, block: bytes) -> bytes:
    """Samsung's auth_params transform: 16-byte block -> 16-byte block."""
    if len(block) != 16:
        block = block[:16].ljust(16, b"0")
    tmp = [0] * 320
    for i in range(16):
        tmp[i] = block[i]
    v15 = [0] * 64
    base_final = ap.b1[1]
    b2s = ap.b2[1]
    b3s = ap.b3[1]
    for j in range(9):
        src_start = j * 32
        next_src_start = (j + 1) * 32
        blk_id_base = j * 16
        src_mid = src_start + 16
        for idx in range(16):
            tmp[src_start + 16 + idx] = tmp[src_start + SHIFT_INDICES[idx]]
        for i in range(4):
            i4 = i << 2
            i16 = i << 4
            blk_id_row = blk_id_base + i4
            base262 = base_final + b2s + b3s + 6144 * (i + (j << 2))
            for k in range(4):
                idx_val = tmp[src_mid + i4 + k]
                blk_id = blk_id_row + k
                base257 = (blk_id << 12) + (idx_val << 4)
                sel_offset = base_final + b2s + (blk_id << 5)
                src16 = ap.get(base257, 16)
                sel = ap.get(sel_offset, 32)
                out_start = i16 + (k << 2)
                for out_idx in range(4):
                    acc = 0
                    sel_base = out_idx << 3
                    for bit_idx in range(8):
                        sel_byte = sel[sel_base + bit_idx]
                        src_idx = (sel_byte >> 3) & 0x1F
                        bit_pos = 7 - (sel_byte & 7)
                        src_byte = src16[src_idx] if src_idx < 16 else 0
                        acc |= (((src_byte >> bit_pos) & 1) << (7 - bit_idx))
                    v15[out_start + out_idx] = acc & 0xFF
            for k2 in range(4):
                a1 = v15[i16 + k2]
                a2 = v15[i16 + k2 + 4]
                a3 = v15[i16 + k2 + 8]
                a4 = v15[i16 + k2 + 12]
                tbl = ap.get(base262 + 1536 * k2, 1536)
                hi1 = ((a1 & 0xF0) | (a2 >> 4)) & 0xFF
                lo1 = (((a1 & 0x0F) << 4) | (a2 & 0x0F)) & 0xFF
                v6 = ((16 * tbl[hi1]) ^ tbl[256 + lo1]) & 0xFF
                hi2 = ((a3 & 0xF0) | (a4 >> 4)) & 0xFF
                lo2 = (((a3 & 0x0F) << 4) | (a4 & 0x0F)) & 0xFF
                v7 = ((16 * tbl[512 + hi2]) ^ tbl[768 + lo2]) & 0xFF
                hi3 = ((v6 & 0xF0) | (v7 >> 4)) & 0xFF
                lo3 = (((v6 & 0x0F) << 4) | (v7 & 0x0F)) & 0xFF
                tmp[next_src_start + i4 + k2] = (
                    (16 * tbl[1024 + hi3]) ^ tbl[1280 + lo3]) & 0xFF
    out = bytearray(16)
    for idx in range(16):
        pos = base_final + (idx << 8) + tmp[SHIFT_INDICES[idx] + 288]
        out[idx] = ap.get(pos, 1)[0]
    return bytes(out)


def load_auth_params() -> AuthParams:
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [os.path.join(here, "auth_param.dat")]
    if getattr(sys, "_MEIPASS", None):  # PyInstaller onefile bundle
        cands.insert(0, os.path.join(sys._MEIPASS, "auth_param.dat"))
    for path in cands:
        if os.path.exists(path):
            with open(path, "rb") as f:
                return AuthParams(f.read())
    raise SystemExit(
        "auth_param.dat not found (looked in: " + ", ".join(cands) + ") — "
        "get it from the Bifrost repository (common/src/commonMain/"
        "composeResources/files/auth_param.dat).")


# ---------------------------------------------------------------- helpers

def logic_check(inp: str, nonce: str) -> str:
    if len(inp) < 16:
        return ""
    return "".join(inp[ord(c) & 0xF] for c in nonce)


def v4_key(fw_ver: str, logic_val: str) -> bytes:
    return hashlib.md5(logic_check(fw_ver, logic_val).encode()).digest()


def v2_key(region: str, model: str, version: str) -> bytes:
    return hashlib.md5(f"{region}:{model}:{version}".encode()).digest()


def _pkcs7_unpad(d: bytes) -> bytes:
    """Strip PKCS#7 padding, refusing anything that is not valid padding.

    Every public client is lenient here: samloader slices blindly, Bifrost
    writes the padding through, SamFirm validates only in inline mode. A wrong
    key or a truncated payload must fail loudly instead of yielding a file that
    merely looks plausible.
    """
    if not d:
        raise ValueError("empty final block")
    pad = d[-1]
    if pad < 1 or pad > 16 or pad > len(d):
        raise ValueError(f"invalid PKCS#7 padding length {pad}")
    if d[-pad:] != bytes([pad]) * pad:
        raise ValueError("PKCS#7 padding bytes are not uniform")
    return d[:-pad]


DECRYPT_CHUNK = 256 << 10      # 256 KiB streaming unit (multiple of 16/4096)
PROGRESS_MIN_INTERVAL = 0.1    # seconds between progress callbacks


def decrypt_stream(inf, outf, key: bytes, length: int,
                   chunk_size: int = DECRYPT_CHUNK, progress=None):
    """Stream-decrypt a `.enc2`/`.enc4` payload in fixed chunks.

    Samsung FUS payloads are AES-128-**ECB** over independent 4096-byte units
    with PKCS#7 padding on the final unit only, so every 16-byte-aligned unit
    can be fed through an incremental cipher context on its own. There is no
    CBC chaining and therefore no IV — using CBC here would corrupt output.

    `progress(done, total)` is throttled to PROGRESS_MIN_INTERVAL, and the
    plaintext is hashed as it passes, so a 20 GB partition is never held in
    RAM. Returns {"sha256": ..., "md5": ...} for the decrypted bytes.
    """
    if length % 16 != 0:
        raise ValueError("invalid input block size")
    if chunk_size % 16 != 0 or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive multiple of 16")
    cipher = AES.new(key, AES.MODE_ECB)
    h256, h5 = hashlib.sha256(), hashlib.md5()
    remaining = length
    done = 0
    last = 0.0
    while remaining > 0:
        chunk = inf.read(min(chunk_size, remaining))
        if not chunk:
            raise EOFError("unexpected end of encrypted file")
        remaining -= len(chunk)
        plain = cipher.decrypt(chunk)
        if remaining == 0:
            plain = _pkcs7_unpad(plain)
        outf.write(plain)
        h256.update(plain)
        h5.update(plain)
        done += len(chunk)
        if progress is not None:
            now = time.monotonic()
            if remaining == 0 or now - last >= PROGRESS_MIN_INTERVAL:
                last = now
                progress(done, length)
    return {"sha256": h256.hexdigest().upper(), "md5": h5.hexdigest()}


class VerifyError(RuntimeError):
    """The assembled encrypted bundle failed CRC32 / Content-MD5 verification.

    A subclass of RuntimeError so existing callers keep working; do_download
    catches exactly this to discard the bundle and re-download once, because a
    corrupt prefix can never be fixed by resuming.
    """


def verify_ciphertext(path: str, crc32: str = "", content_md5: str = "") -> dict:
    """Re-hash the encrypted bundle in one pass and verify every value.

    Checks Samsung's BINARY_CRC32 when the FUS response carries one and the
    server's Content-MD5 when the HEAD response has it, so both the FUS
    metadata and the transport are checked against the same assembled file -
    including after a resume, where the whole prefix is hashed again. The
    SHA-256 is always returned so every download is recorded even when neither
    check value exists.
    """
    want = (int(crc32) & 0xFFFFFFFF) if crc32 else None
    hcrc, hmd5, h256 = 0, hashlib.md5(), hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            hcrc = zlib.crc32(chunk, hcrc)
            hmd5.update(chunk)
            h256.update(chunk)
    got = hcrc & 0xFFFFFFFF
    if want is not None and got != want:
        raise VerifyError(f"encrypted-file CRC32 mismatch (got {got:08x}, "
                          f"want {want:08x}) - delete and re-download")
    if content_md5:
        if base64.b64encode(hmd5.digest()).decode() != content_md5.strip():
            raise VerifyError("encrypted-file Content-MD5 mismatch - "
                              "delete and re-download")
    return {"crc32": f"{got:08x}", "md5": hmd5.hexdigest(),
            "sha256": h256.hexdigest().upper(),
            "crc32_ok": None if want is None else True,
            "md5_ok": None if not content_md5 else True}


# --------------------------------------------------- safe archive extraction

class UnsafeArchiveMember(ValueError):
    """Raised when an archive member would escape the destination folder."""


def member_rejection_reason(name: str):
    """Why a member name is unsafe, or None when it is acceptable."""
    if not name or not str(name).strip():
        return "empty member name"
    if "\x00" in name:
        return "NUL byte in member name"
    norm = str(name).replace("\\", "/")
    if norm in ("", "."):
        return "empty member name"
    if str(name)[:1] in ("/", "\\") or norm.startswith("/"):
        return "absolute path"
    drive, _rest = os.path.splitdrive(str(name))
    if drive or ":" in norm:
        return "volume separator ':'"
    if any(part == ".." for part in norm.split("/")):
        return "path traversal '..'"
    return None


def safe_member_path(dest_dir: str, name: str) -> str:
    """Resolve a member name beneath `dest_dir`, refusing any escape."""
    reason = member_rejection_reason(name)
    if reason:
        raise UnsafeArchiveMember(f"{name!r}: {reason}")
    base = os.path.realpath(dest_dir)
    target = os.path.realpath(os.path.join(base, name.replace("\\", "/")))
    if target == base or not target.startswith(base + os.sep):
        raise UnsafeArchiveMember(f"{name!r}: resolves outside {dest_dir}")
    return target


def safe_extract_zip(zip_path: str, dest_dir: str, members=None,
                     log=lambda *a, **k: None, chunk: int = 1 << 20):
    """Extract zip members, rejecting traversal, absolute paths and links.

    Returns the list of paths written; every refusal is logged with the
    offending entry name and skipped (nothing is ever written outside
    `dest_dir`).
    """
    os.makedirs(dest_dir, exist_ok=True)
    written = []
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename
            if members is not None and name not in members:
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000 or mode == 0o060000:
                log(f"rejected archive member {name!r}: symbolic/hard link")
                continue
            if name.endswith("/"):
                try:
                    os.makedirs(safe_member_path(dest_dir, name), exist_ok=True)
                except UnsafeArchiveMember as exc:
                    log(f"rejected archive member {name!r}: {exc}")
                continue
            try:
                target = safe_member_path(dest_dir, name)
            except UnsafeArchiveMember as exc:
                log(f"rejected archive member {name!r}: {exc}")
                continue
            os.makedirs(os.path.dirname(target) or dest_dir, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                for block in iter(lambda: src.read(chunk), b""):
                    dst.write(block)
            written.append(target)
    return written


def safe_extract_tar(tar_path: str, dest_dir: str, members=None,
                     log=lambda *a, **k: None, chunk: int = 1 << 20):
    """Extract tar members, rejecting traversal, absolute paths and links."""
    os.makedirs(dest_dir, exist_ok=True)
    written = []
    with tarfile.open(tar_path, "r:*") as tf:
        for info in tf.getmembers():
            name = info.name
            if members is not None and name not in members:
                continue
            if info.issym() or info.islnk():
                log(f"rejected archive member {name!r}: symbolic/hard link")
                continue
            try:
                target = safe_member_path(dest_dir, name)
            except UnsafeArchiveMember as exc:
                log(f"rejected archive member {name!r}: {exc}")
                continue
            if info.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            if not info.isfile():
                log(f"rejected archive member {name!r}: not a regular file")
                continue
            src = tf.extractfile(info)
            if src is None:
                log(f"rejected archive member {name!r}: unreadable")
                continue
            os.makedirs(os.path.dirname(target) or dest_dir, exist_ok=True)
            with src, open(target, "wb") as dst:
                for block in iter(lambda: src.read(chunk), b""):
                    dst.write(block)
            written.append(target)
    return written


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}"
        n /= 1024


def _verify_tar_md5(path: str) -> bool:
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - 512))
        tail = f.read().decode(errors="replace")
    m = re.search(r"([0-9a-fA-F]{32})\s{2}(\S+\.tar)\s*$", tail)
    if not m:
        return False
    want, name = m.group(1).lower(), m.group(2)
    if os.path.basename(path).replace(".md5", "") != name:
        sys.stderr.write(f"  ! trailer name mismatch in {os.path.basename(path)}\n")
        return False
    payload_len = size - (len(tail) - m.start())
    h = hashlib.md5()
    with open(path, "rb") as f:
        remaining = payload_len
        while remaining > 0:
            chunk = f.read(min(1 << 20, remaining))
            if not chunk:
                return False
            h.update(chunk)
            remaining -= len(chunk)
    return h.hexdigest() == want


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def write_manifest(out_dir: str, hashes: dict, files: dict = None,
                   meta: dict = None) -> str:
    """Write a sha256sum-compatible manifest next to the extracted parts.

    `hashes` maps PART -> sha256; `files` maps PART -> filename in out_dir.
    Comment lines record what the download was, so the file is self-describing
    later (model / region / build / date)."""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, MANIFEST_NAME)
    files = files or {}
    meta = meta or {}
    lines = [f"# Orbit {__version__} — SHA256 manifest"]
    for key in ("model", "region", "version", "display"):
        val = meta.get(key)
        if val:
            lines.append(f"# {key:<7}: {val}")
    lines.append(f"# created: {time.strftime('%Y-%m-%dT%H:%M:%S')}")
    for part, digest in hashes.items():
        name = files.get(part) or part
        lines.append(f"{digest.lower()}  {name}")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return path


def verify_manifest(target: str, log=lambda *a, **k: print(*a, **k),
                    hash_hook=None):
    """Verify a SHA256SUMS.txt (or a folder holding one, or a single file).

    Returns (ok_count, problems) where problems is a list of human-readable
    strings. Every listed file is re-hashed; Samsung `.tar.md5` trailers are
    checked too when present. `hash_hook(path)` may replace the local sha256
    pass (used by the GUI to run hashing on its worker thread).
    """
    def _sha256(path):
        if hash_hook is not None:
            return str((hash_hook(path) or {}).get("sha256") or "").upper()
        return sha256_file(path)

    problems = []
    if os.path.isdir(target):
        manifest = os.path.join(target, MANIFEST_NAME)
        base = target
        if not os.path.exists(manifest):
            return 0, [f"no {MANIFEST_NAME} in {target}"]
    else:
        manifest, base = target, os.path.dirname(os.path.abspath(target))
        if not os.path.exists(manifest):
            return 0, [f"not found: {manifest}"]

    if os.path.basename(manifest) != MANIFEST_NAME:
        # single file: sha256 + (optional) Samsung md5 trailer
        digest = _sha256(manifest)
        log(f"{os.path.basename(manifest)}  sha256 {digest}")
        if manifest.lower().endswith(".md5") and not _verify_tar_md5(manifest):
            problems.append(f"{os.path.basename(manifest)}: tar.md5 trailer FAIL")
        return (0 if problems else 1), problems

    ok = 0
    with open(manifest, encoding="utf-8") as f:
        entries = [ln.strip() for ln in f
                   if ln.strip() and not ln.lstrip().startswith("#")]
    if not entries:
        return 0, [f"{manifest}: no entries"]
    for line in entries:
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if not m:
            problems.append(f"unparsable line: {line}")
            continue
        want, name = m.group(1).upper(), m.group(2).strip()
        try:
            path = safe_member_path(base, name)
        except UnsafeArchiveMember as exc:
            problems.append(f"{name}: {exc}")
            continue
        if not os.path.exists(path):
            problems.append(f"{name}: missing")
            continue
        got = _sha256(path)
        if got != want:
            problems.append(f"{name}: sha256 mismatch")
            log(f"  {name}: sha256 MISMATCH")
            continue
        if name.lower().endswith(".md5") and not _verify_tar_md5(path):
            problems.append(f"{name}: tar.md5 trailer mismatch")
            log(f"  {name}: tar.md5 FAIL")
            continue
        ok += 1
        log(f"  {name}: OK")
    return ok, problems


def get_latest_version(model: str, region: str) -> str:
    """Latest version string from Samsung's FOTA endpoint (403 = unknown pair).
    Returned raw — FUS accepts the 3-part form as-is."""
    resp = requests.get(FOTA_VER_URL.format(model=model, region=region),
                        headers={"User-Agent": UA_FOTA}, timeout=30)
    if resp.status_code == 403:
        raise RuntimeError(f"model/region pair not found: {model}/{region}")
    resp.raise_for_status()
    root = ET.fromstring(resp.text)
    v = root.findtext("./firmware/version/latest")
    if not v:
        raise RuntimeError("no latest firmware in FOTA response")
    return v


def _norm_fw(fw: str) -> str:
    parts = fw.upper().split("/")
    while len(parts) < 4:
        parts.append(parts[0])
    return "/".join(parts[:4])


def _version_candidates(fw: str):
    """FUS is picky about the version format. Try, in order:
    as-given, 4-part normalized, 3-part. First success wins."""
    fw = fw.strip().upper()
    seen = []
    for cand in (fw, _norm_fw(fw), "/".join(fw.split("/")[:3])):
        if cand not in seen:
            seen.append(cand)
    return seen


# ---------------------------------------------------------------- egress
# Samsung's CDN cools a client address down after a few hundred MB (HTTP 401
# on every range, 2026-11-27). The answer is to move the next request to
# another egress the user configured - over WireGuard tunnels that is a
# different public IP - while the download keeps its bytes and resumes from
# the same offset. One egress is active at a time and rotations are capped,
# so a throttled server can never become a blind retry loop.

PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")
COOLDOWN_HINTS = ("cooldown", "cool down", "cooling", "too many", "limit",
                  "blocked", "try again", "retry", "later")


def normalize_proxy(url: str) -> str:
    """Validate one proxy URL. Empty input -> ''; anything else -> ValueError."""
    url = str(url or "").strip()
    if not url:
        return ""
    scheme = url.split("://", 1)[0].lower() if "://" in url else ""
    if scheme not in PROXY_SCHEMES:
        raise ValueError(f"proxy {url!r} needs an http(s):// or socks5:// scheme")
    return url


def throttle_reason(resp) -> str:
    """Why this HTTP response is a cooldown signal, or '' when it is not.

    The FUS CDN answers a throttled address with 401 and a cooldown body
    (2026-11-27); 429 always means slow down and a 503 with a cooldown body
    is the same wall by another name.
    """
    if resp is None:
        return ""
    code = int(getattr(resp, "status_code", 0) or 0)
    if code not in (401, 429, 503):
        return ""
    body = (getattr(resp, "text", "") or "")[:2048].lower()
    hinted = any(h in body for h in COOLDOWN_HINTS)
    if code == 401:
        return "HTTP 401" + (" (cooldown body)" if hinted else "")
    if code == 429:
        return "HTTP 429"
    return "HTTP 503 (cooldown body)" if hinted else ""


def throttle_reason_from_error(exc) -> str:
    """Cooldown signal carried by an exception (requests.HTTPError.response)."""
    reason = throttle_reason(getattr(exc, "response", None))
    if reason:
        return reason
    text = str(exc or "").lower()
    if "401" in text:
        return "HTTP 401"
    if "429" in text:
        return "HTTP 429"
    return ""


class EgressPool:
    """A rotating set of egress proxies shared by one download.

    Rotations are capped at ``len(urls) * 2`` (override with max_rotations),
    and a burst of workers hitting the same throttle inside `rotate_cooldown`
    costs one rotation, not one per worker. `note_progress` / `note_drop` feed
    the speed-floor and repeated-drop signals.
    """

    def __init__(self, urls=(), rotate_on_throttle: bool = True,
                 log=lambda *a, **k: None, speed_floor: float = 0,
                 low_speed_seconds: float = 20.0, drops_before_rotate: int = 5,
                 rotate_cooldown: float = 5.0, max_rotations=None,
                 on_change=None):
        self.urls = []
        seen = set()
        for raw in urls or ():
            try:
                url = normalize_proxy(raw)
            except ValueError as exc:
                log(f"egress: ignoring {raw!r}: {exc}")
                continue
            if url and url not in seen:
                seen.add(url)
                self.urls.append(url)
        self.rotate_on_throttle = bool(rotate_on_throttle)
        self.log = log
        self.speed_floor = float(speed_floor or 0)
        self.low_speed_seconds = max(0.0, float(low_speed_seconds))
        self.drops_before_rotate = max(0, int(drops_before_rotate))
        self.rotate_cooldown = max(0.0, float(rotate_cooldown))
        self.max_rotations = (len(self.urls) * 2 if max_rotations is None
                              else max(0, int(max_rotations)))
        self.on_change = on_change
        self._index = 0
        self.rotations = 0
        self._last_rotate = 0.0
        self._drops = 0
        self._done = 0
        self._speed_ref = (time.monotonic(), 0)
        self.last_rate = None

    def __len__(self) -> int:
        return len(self.urls)

    @property
    def current(self) -> str:
        return self.urls[self._index] if self.urls else ""

    def attach(self, client) -> "EgressPool":
        """Point the client at the active egress (no-op for an empty pool)."""
        if self.current:
            client.set_proxy(self.current)
        return self

    def rotate(self, reason: str = "") -> str:
        """Move to the next egress; returns it, or '' when no move happened.

        An empty return means rotate-on-throttle is off, there is only one
        egress, or the cap is reached - the caller must not retry blindly.
        A move inside the cooldown window returns the current egress: the
        burst is coalesced onto the rotation that just happened.
        """
        if not self.rotate_on_throttle or len(self.urls) < 2:
            return ""
        now = time.monotonic()
        if self.rotations and now - self._last_rotate < self.rotate_cooldown:
            return self.current
        if self.rotations >= self.max_rotations:
            self.log(f"egress: rotation cap reached "
                     f"({self.rotations}/{self.max_rotations}) - not retrying")
            return ""
        self._index = (self._index + 1) % len(self.urls)
        self.rotations += 1
        self._last_rotate = now
        self._drops = 0
        self._speed_ref = (now, self._done)
        self.log(f"egress: switched to {self.current}"
                 + (f" ({reason})" if reason else ""))
        if self.on_change is not None:
            try:
                self.on_change(self.current)
            except Exception:  # noqa: BLE001
                pass
        return self.current

    def note_drop(self) -> bool:
        """Count a dropped connection; True when the drops warrant rotating."""
        self._drops += 1
        return bool(self.drops_before_rotate) and self._drops >= self.drops_before_rotate

    def note_success(self) -> None:
        self._drops = 0

    def coalesce_wait(self) -> float:
        """Seconds left in the cooldown window of the last rotation."""
        if not self.rotations:
            return 0.0
        return max(0.0, self.rotate_cooldown
                   - (time.monotonic() - self._last_rotate))

    def on_throttle(self, reason: str = "") -> str:
        """Rotate for a throttle signal; returns the egress to retry on or ''.

        A burst hitting the same wall coalesces: the first caller rotates, the
        rest get the new egress and wait out the remaining cooldown, so eight
        workers never spin on the address that was just abandoned.
        """
        before = self.rotations
        url = self.rotate(reason)
        if url and self.rotations == before:
            wait = self.coalesce_wait()
            if wait > 0:
                time.sleep(wait)
        return url

    def note_progress(self, done: int) -> bool:
        """Feed transferred bytes; True when this egress stayed too slow."""
        now = time.monotonic()
        self._done = int(done or 0)
        t0, d0 = self._speed_ref
        if now - t0 < self.low_speed_seconds:
            return False
        rate = max(0, self._done - d0) / max(now - t0, 1e-6)
        self.last_rate = rate
        self._speed_ref = (now, self._done)
        return bool(self.speed_floor) and rate < self.speed_floor

    @classmethod
    def from_env(cls, log=lambda *a, **k: None, **kwargs) -> "EgressPool":
        """Pool from ORBIT_EGRESS (comma list or a file path) else ORBIT_PROXY."""
        raw = os.environ.get("ORBIT_EGRESS", "").strip()
        urls = []
        if raw:
            path = os.path.expanduser(raw)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    urls = [ln.strip() for ln in f
                            if ln.strip() and not ln.lstrip().startswith("#")]
            else:
                urls = [u for u in re.split(r"[\s,;]+", raw) if u]
        if not urls:
            single = os.environ.get("ORBIT_PROXY", "").strip()
            urls = [single] if single else []
        return cls(urls, log=log, **kwargs)


# ---------------------------------------------------------------- FUS client

class FUSClient:
    """Modern SmartDownload client, with legacy-channel fallback."""

    def __init__(self, auth_params: AuthParams, proxy: str = ""):
        self.ap = auth_params
        self.sess = requests.Session()
        self.proxy = ""
        self.set_proxy(proxy or os.environ.get("ORBIT_PROXY", ""))
        self.nonce_full = ""   # raw NONCE header value (modern header uses this)
        self.nonce = ""        # first 16 chars (legacy header + logic_check)
        self.auth = ""
        self._init_args = None
        self._reauth_lock = __import__("threading").Lock()
        self.legacy = False
        self._jsessionid = ""
        self._session = ""

    # ---- auth state
    def set_proxy(self, proxy: str) -> str:
        """Point every request of this client at one egress proxy.

        http(s):// and socks5:// URLs are handled by requests (socks needs
        PySocks installed); an empty string clears the proxy again.
        """
        proxy = normalize_proxy(proxy)
        if proxy.startswith("socks"):
            try:
                import socks  # noqa: F401  (PySocks, needed by requests)
            except ImportError:
                raise ValueError(
                    "socks proxies need PySocks: pip install 'requests[socks]'")
        self.proxy = proxy
        for scheme in ("http", "https"):
            if proxy:
                self.sess.proxies[scheme] = proxy
            else:
                self.sess.proxies.pop(scheme, None)
        return proxy

    def _update_from_response(self, resp) -> None:
        new_enc = resp.headers.get("NONCE") or resp.headers.get("nonce")
        if new_enc:
            self.nonce_full = new_enc
            self.nonce = new_enc[:16]
            block = new_enc[:16].ljust(16, "0")
            self.auth = authenticate_block(self.ap, block.encode()).hex()
        for cookie in resp.raw.headers.getlist("Set-Cookie"):
            pair = cookie.split(";")[0].strip()
            if pair.startswith("JSESSIONID="):
                self._jsessionid = pair[len("JSESSIONID="):]
            elif pair.startswith("SESSION="):
                self._session = pair[len("SESSION="):]

    def _cookie_header(self) -> str:
        parts = []
        if self._jsessionid:
            parts.append(f"JSESSIONID={self._jsessionid}")
        if self._session:
            parts.append(f"SESSION={self._session}")
        return ";".join(parts)

    def clone(self) -> "FUSClient":
        """Independent client sharing auth state (thread-safe sessions)."""
        c = FUSClient(self.ap, proxy=self.proxy)
        c.sess = requests.Session()
        c.sess.proxies.update(self.sess.proxies)
        c.sess.cookies.update(self.sess.cookies)
        c.nonce_full, c.nonce, c.auth = self.nonce_full, self.nonce, self.auth
        c.legacy = self.legacy
        c._init_args = self._init_args
        c._jsessionid, c._session = self._jsessionid, self._session
        return c

    def _auth_header(self) -> str:
        nonce = self.nonce_full if not self.legacy else self.nonce
        return (f'FUS nonce="{nonce}", signature="{self.auth}", '
                f'nc="", type="", realm=""')

    # ---- requests
    def _make_req(self, endpoint: str, data: str = "") -> str:
        if not self.nonce and "GenerateNonce" not in endpoint:
            self.generate_nonce()
        ua = UA_LEGACY if self.legacy else UA_MODERN
        headers = {
            "Authorization": self._auth_header(),
            "User-Agent": ua,
            "Content-Length": str(len(data.encode())),
        }
        cookie = self._cookie_header()
        if cookie:
            headers["Cookie"] = cookie
        # Samsung's Imperva layer answers some requests with HTTP 401 and a
        # fresh-challenge body. Retrying with a regenerated nonce is the only
        # way through; the XML-only 401 check in binary_init never saw this.
        for attempt in range(3):
            resp = self.sess.post(FUS_HOST + "/" + endpoint, data=data,
                                  headers=headers, timeout=60)
            if (resp.status_code == 401 and attempt < 2
                    and "GenerateNonce" not in endpoint):
                self.generate_nonce()
                nonce = self.nonce_full if not self.legacy else self.nonce
                headers["Authorization"] = (
                    f'FUS nonce="{nonce}", signature="{self.auth}", '
                    f'nc="", type="", realm=""')
                continue
            break
        self._update_from_response(resp)
        resp.raise_for_status()
        return resp.text

    def generate_nonce(self) -> None:
        endpoint = ("NF_DownloadGenerateNonce.do" if self.legacy
                    else "NF_SmartDownloadGenerateNonce.do")
        self._make_req(endpoint)

    # ---- SmartHistory (modern latest-version listing)
    def _signature_hash(self, signature: str) -> str:
        a = hashlib.md5(f"auth:{self.nonce_full}:00000001".encode()).hexdigest()
        b = hashlib.md5(f"interface:{signature}".encode()).hexdigest()
        return hashlib.md5(f"{a}:FUS:{b}".encode()).hexdigest()

    def smart_history(self, model: str, region: str) -> list:
        """BINARY_INFO list, newest last (beta excluded), from SmartHistory.do."""
        import random as _random
        import string as _string
        rnd = "".join(_random.choices(_string.ascii_lowercase
                                      + "0123456789", k=16))
        headers = {
            "Authorization": f'FUS nonce="{rnd}", signature="'
                             f'{self._signature_hash(model)}", nc="00000001", '
                             f'type="auth", realm="interface"',
            "User-Agent": UA_MODERN,
            "Content-Length": "0",
        }
        root = ET.Element("FUSMsg")
        hdr = ET.SubElement(root, "FUSHdr")
        ET.SubElement(hdr, "ProtoVer").text = "1"
        ET.SubElement(hdr, "SessionID").text = "0"
        ET.SubElement(hdr, "MsgID").text = "1"
        p = ET.SubElement(ET.SubElement(root, "FUSBody"), "Put")
        for k, v in {"ACCESS_MODE": "1", "BINARY_MODEL_NAME": model,
                     "BINARY_LOCAL_CODE": region}.items():
            d = ET.SubElement(ET.SubElement(p, k), "Data")
            d.text = v
        body = ET.tostring(root, encoding="utf-8").decode()
        resp = self.sess.post(FUS_HOST + "/SmartHistory.do", data=body,
                              headers=headers, timeout=60)
        self._update_from_response(resp)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        infos = []
        for el in root.findall(".//BINARY_INFO"):
            def v(tag):
                e = el.find(tag)
                if e is None:
                    return None
                d = e.find("Data")
                return d.text if d is not None else e.text
            infos.append({
                "sw": v("BINARY_SW_VERSION") or "",
                "os": v("BINARY_OS_NAME") or "",
                "seq": int(v("BINARY_SEQUENCE") or 0),
            })
        infos = [i for i in infos if i["os"] != "Z(Android 99)"]
        infos.sort(key=lambda i: i["seq"])
        return infos

    def get_latest_smart(self, model: str, region: str) -> str:
        infos = self.smart_history(model, region)
        if not infos:
            raise RuntimeError("SmartHistory returned no binaries")
        return infos[-1]["sw"]

    # ---- XML builders
    def binary_inform_xml(self, fw: str, model: str, region: str,
                          serial: str = "", imei: str = "",
                          nature=None) -> str:
        fw = _norm_fw(fw)
        pda, csc, phone, data = fw.split("/")
        lc = logic_check(fw, self.nonce)
        if nature is None:
            nature = "2" if (serial or imei) else "1"
        nature = str(nature)
        if self.legacy:
            put = {
                "CLIENT_PRODUCT": "Smart Switch",
                "CLIENT_VERSION": "4.3.23123_1",
                "DEVICE_IMEI_PUSH": imei.strip(),
                "DEVICE_FW_VERSION": fw,
                "DEVICE_LOCAL_CODE": region,
                "DEVICE_AID_CODE": region,
                "DEVICE_MODEL_NAME": model,
                "DEVICE_CONTENTS_DATA_VERSION": data,
                "DEVICE_CSC_CODE2_VERSION": csc,
                "DEVICE_PDA_CODE1_VERSION": pda,
                "DEVICE_PHONE_FONT_VERSION": phone,
                "ACCESS_MODE": "2",
                "BINARY_NATURE": nature,
                "LOGIC_CHECK": lc,
            }
            if serial:
                put["DEVICE_SERIAL_NUMBER"] = serial
            root = ET.Element("FUSMsg")
            hdr = ET.SubElement(root, "FUSHdr")
            ET.SubElement(hdr, "ProtoVer").text = "1.0"
            body = ET.SubElement(root, "FUSBody")
            p = ET.SubElement(body, "Put")
            for k, v in put.items():
                d = ET.SubElement(ET.SubElement(p, k), "Data")
                d.text = v
            lang = ET.SubElement(p, "CLIENT_LANGUAGE")
            for t in ("String", "ISO 3166-1-alpha-3"):
                ET.SubElement(lang, "Type").text = t
            ET.SubElement(lang, "Data").text = "1033"
            g = ET.SubElement(body, "Get")
            ET.SubElement(g, "CmdID").text = "2"
            ET.SubElement(g, "LATEST_FW_VERSION")
        else:
            root = ET.Element("FUSMsg")
            hdr = ET.SubElement(root, "FUSHdr")
            ET.SubElement(hdr, "ProtoVer").text = "1"
            ET.SubElement(hdr, "SessionID").text = "0"
            ET.SubElement(hdr, "MsgID").text = "1"
            body = ET.SubElement(root, "FUSBody")
            p = ET.SubElement(body, "Put")
            ET.SubElement(p, "CmdID").text = "1"
            for k, v in {
                "REQUEST_TYPE": "2",
                "BINARY_SW_VERSION": fw,
                "DEVICE_SN_NUMBER": serial or "",
                "BINARY_LOCAL_CODE": region,
                "BINARY_MODEL_NAME": model,
                "ACCESS_MODE": "1",
                "BINARY_NATURE": nature,
                "LOGIC_CHECK": lc,
            }.items():
                d = ET.SubElement(ET.SubElement(p, k), "Data")
                d.text = v
            lang = ET.SubElement(p, "CLIENT_LANGUAGE")
            for t in ("String", "ISO 3166-1-alpha-3"):
                ET.SubElement(lang, "Type").text = t
            ET.SubElement(lang, "Data").text = "1033"
            if region == "EUX":
                for k, v in (("DEVICE_CC_CODE", "DE"), ("MCC_NUM", "262"),
                             ("MNC_NUM", "01")):
                    d = ET.SubElement(ET.SubElement(p, k), "Data")
                    d.text = v
            elif region == "EUY":
                for k, v in (("DEVICE_CC_CODE", "RS"), ("MCC_NUM", "220"),
                             ("MNC_NUM", "01")):
                    d = ET.SubElement(ET.SubElement(p, k), "Data")
                    d.text = v
            g = ET.SubElement(body, "Get")
            ET.SubElement(g, "CmdID").text = "2"
            ET.SubElement(g, "BINARY_SW_VERSION")
        return ET.tostring(root, encoding="utf-8").decode()

    def binary_init_xml(self, filename: str, fw: str, model_type: str,
                        region: str) -> str:
        fw = _norm_fw(fw)
        if self.legacy:
            special = filename.split(".")[0][-16:]
            lc = logic_check(special, self.nonce)
            root = ET.Element("FUSMsg")
            hdr = ET.SubElement(root, "FUSHdr")
            ET.SubElement(hdr, "ProtoVer").text = "1.0"
            p = ET.SubElement(ET.SubElement(root, "FUSBody"), "Put")
            for k, v in {"BINARY_FILE_NAME": filename, "LOGIC_CHECK": lc}.items():
                d = ET.SubElement(ET.SubElement(p, k), "Data")
                d.text = v
        else:
            special = filename[len(filename) - 25: len(filename) - 9]
            lc = logic_check(special, self.nonce)
            root = ET.Element("FUSMsg")
            hdr = ET.SubElement(root, "FUSHdr")
            ET.SubElement(hdr, "ProtoVer").text = "1"
            ET.SubElement(hdr, "SessionID").text = "0"
            ET.SubElement(hdr, "MsgID").text = "1"
            p = ET.SubElement(ET.SubElement(root, "FUSBody"), "Put")
            for k, v in {"BINARY_NAME": filename, "BINARY_SW_VERSION": fw,
                         "DEVICE_LOCAL_CODE": region, "LOGIC_CHECK": lc}.items():
                d = ET.SubElement(ET.SubElement(p, k), "Data")
                d.text = v
            if model_type:
                d = ET.SubElement(ET.SubElement(p, "DEVICE_MODEL_TYPE"), "Data")
                d.text = model_type
        return ET.tostring(root, encoding="utf-8").decode()

    # ---- high level
    def binary_inform(self, fw: str, model: str, region: str,
                      serial: str = "", imei: str = "",
                      nature=None) -> dict:
        endpoint = ("NF_DownloadBinaryInform.do" if self.legacy
                    else "NF_SmartDownloadBinaryInform.do")
        last_err = None
        for cand in _version_candidates(fw):
            for attempt in range(2):
                resp = self._make_req(
                    endpoint,
                    self.binary_inform_xml(cand, model, region, serial, imei,
                                           nature))
                root = ET.fromstring(resp)
                status = root.findtext("./FUSBody/Results/Status") or ""
                if status == "401" and attempt == 0:
                    # body embeds LOGIC_CHECK from the old nonce — rebuild it
                    self.generate_nonce()
                    continue
                if status not in ("200", "S00"):
                    last_err = RuntimeError(
                        f"BinaryInform status {status} (version {cand})")
                    break
                put = root.find("./FUSBody/Put")
                res = root.find("./FUSBody/Results")

                def v(tag, parent=None):
                    el = (parent if parent is not None else put).find(tag)
                    if el is None:
                        return None
                    d = el.find("Data")
                    if d is not None:
                        return d.text
                    return el.text

                return {
                    "version": cand,
                    "filename": v("BINARY_NAME"),
                    "size": int(v("BINARY_BYTE_SIZE") or 0),
                    "path": v("MODEL_PATH") or "",
                    "crc32": v("BINARY_CRC"),
                    "fw_ver": (v("BINARY_SW_VERSION", res)
                               or v("LATEST_FW_VERSION", res)),
                    "model_type": v("DEVICE_MODEL_TYPE"),
                    "logic_val": (v("LOGIC_VALUE_FACTORY")
                                  or v("LOGIC_VALUE_HOME")),
                    "display": v("BINARY_MODEL_DISPLAYNAME") or model,
                    "part_files": {
                        "BL": v("DEVICE_BOOT_FILE") or "",
                        "AP": v("DEVICE_PDA_CODE1_FILE") or "",
                        "CP": v("DEVICE_PHONE_FONT_FILE") or "",
                        "CSC": v("DEVICE_CSC_FILE") or "",
                        "HOME_CSC": v("DEVICE_CSC_HOME_FILE") or "",
                    },
                }
        raise last_err or RuntimeError("BinaryInform failed")

    def binary_init(self, filename: str, fw: str, model_type: str,
                    region: str) -> None:
        self._init_args = (filename, fw, model_type, region)
        endpoint = ("NF_DownloadBinaryInitForMass.do" if self.legacy
                    else "NF_SmartDownloadBinaryInitForMass.do")
        for attempt in range(2):
            resp = self._make_req(
                endpoint, self.binary_init_xml(filename, fw, model_type,
                                               region))
            status = _xml_status(resp)
            if status == "401" and attempt == 0:
                self.generate_nonce()
                continue
            if status not in (None, "200", "S00"):
                raise RuntimeError(f"BinaryInit status {status}")
            return

    def head_file(self, path: str) -> str:
        # NOTE: the server does NOT URL-decode %2F in the file param — build
        # the query string raw (do not use requests params= here).
        url = CLOUD_URL + "?file=" + path
        resp = self.sess.head(url,
                              headers={"Authorization": self._auth_header(),
                                       "User-Agent": (UA_LEGACY if self.legacy
                                                      else UA_MODERN)},
                              timeout=60)
        return resp.headers.get("Content-MD5") or ""

    def size_head(self, path: str) -> int:
        url = CLOUD_URL + "?file=" + path
        resp = self.sess.head(url,
                              headers={"Authorization": self._auth_header(),
                                       "User-Agent": (UA_LEGACY if self.legacy
                                                      else UA_MODERN)},
                              timeout=60)
        resp.raise_for_status()
        return int(resp.headers.get("Content-Length") or 0)

    def _raw_get(self, path: str, range_header: str):
        url = CLOUD_URL + "?file=" + path
        headers = {"Authorization": self._auth_header(),
                   "User-Agent": UA_LEGACY if self.legacy else UA_MODERN,
                   "Cache-Control": "no-cache",
                   "Range": range_header}
        resp = self.sess.get(url, headers=headers, timeout=120)
        if resp.status_code not in (200, 206):
            resp.raise_for_status()
        return resp

    def _refresh_auth_header(self, headers: dict):
        # Do NOT generate another nonce here: binary_init has just authorised
        # the current nonce for this file. Only rebuild the header from it.
        nonce = self.nonce_full if not self.legacy else self.nonce
        headers["Authorization"] = (
            f'FUS nonce="{nonce}", signature="{self.auth}", '
            f'nc="", type="", realm=""')

    def download(self, path: str, start: int = 0):
        url = CLOUD_URL + "?file=" + path
        headers = {"Authorization": self._auth_header(),
                   "User-Agent": UA_LEGACY if self.legacy else UA_MODERN,
                   "Cache-Control": "no-cache"}
        if start:
            headers["Range"] = f"bytes={start}-"
        for attempt in range(3):
            resp = self.sess.get(url, headers=headers, stream=True, timeout=60)
            if resp.status_code == 401 and attempt < 2:
                # Samsung limits how many bytes one nonce authorises. A fresh
                # nonce alone is not enough: binary_init must be repeated to
                # re-authorise the same file before resuming the range.
                with self._reauth_lock:
                    self.generate_nonce()
                    if getattr(self, "_init_args", None):
                        self.binary_init(*self._init_args)
                    self._refresh_auth_header(headers)
                continue
            break
        resp.raise_for_status()
        return resp


def _xml_status(body: str):
    try:
        return ET.fromstring(body).findtext("./FUSBody/Results/Status")
    except ET.ParseError:
        return None


# ---------------------------------------------------------------- commands

class DownloadCancelled(Exception):
    """Raised when the user cancels; partial files are kept for resume."""


class _Seg:
    def __init__(self):
        self.lock = threading.Lock()
        self.done = 0
        self.next = 0
        self.retry = []
        self.fails = {}
        self.cancel = False
        self.error = None
        self.t0 = time.monotonic()


class _Throttled(RuntimeError):
    """A CDN response that says this egress address is cooling down."""

    def __init__(self, reason: str, response=None):
        super().__init__(reason)
        self.response = response


def segmented_download(client: FUSClient, path: str, out_path: str,
                       start: int, end: int, workers: int = 8,
                       chunk: int = 8 << 20,
                       progress=lambda done, total, rate: None,
                       cancel_check=None, pause_check=None,
                       log=lambda *a, **k: None,
                       max_retries: int = 8, backoff: float = 0.25,
                       egress: EgressPool = None):
    """Fetch [start, end) of a remote FUS file into out_path using `workers`
    parallel Range connections. Falls back to a single stream if the server
    ignores Range requests.

    A segment that fails is put back on a retry queue (up to `max_retries`
    attempts per segment) instead of aborting the whole download — one flaky
    chunk on a 21 GB bundle no longer kills the run.

    With an `egress` pool a cooldown (401/429), repeated connection drops or a
    speed below the pool's floor rotates to the next proxy; the failed segment
    is requeued, so every byte already on disk stays and the retry resumes from
    the segment's own offset. The pool's rotation cap is the retry cap.
    """
    total_work = end - start
    if total_work <= 0:
        return
    workers = max(1, min(int(workers), 32))
    # small bundles: shrink the chunk so all workers actually have work
    chunk = max(1 << 20, min(chunk, total_work // workers + 1))
    auth = client._auth_header()
    cookies = client._cookie_header()
    ua = UA_LEGACY if client.legacy else UA_MODERN
    url = CLOUD_URL + "?file=" + path

    def sync_proxy(sess):
        proxy = egress.current if (egress is not None and egress.current) \
            else client.proxy
        if proxy:
            sess.proxies.update({"http": proxy, "https": proxy})
        else:
            sess.proxies.pop("http", None)
            sess.proxies.pop("https", None)

    def rotate(reason: str) -> str:
        if egress is None:
            return ""
        new = egress.on_throttle(reason)
        if new:
            egress.attach(client)
        return new

    probe = None
    while True:
        try:
            probe = client._raw_get(path, f"bytes={start}-{start}")
            break
        except requests.RequestException as exc:
            if not rotate(throttle_reason_from_error(exc)):
                raise
    if probe.status_code != 206:
        log("server ignored Range — single-stream fallback")
        while True:
            try:
                resp = client.download(path, start)
                with open(out_path, "r+b") as f:
                    f.seek(start)
                    for chunk_ in resp.iter_content(chunk_size=1 << 16):
                        if cancel_check and cancel_check():
                            raise DownloadCancelled()
                        if chunk_:
                            f.write(chunk_)
                return
            except DownloadCancelled:
                raise
            except (requests.RequestException, RuntimeError) as exc:
                if not rotate(throttle_reason_from_error(exc)):
                    raise

    state = _Seg()
    state.next = start

    # The FUS auth nonce expires: after ~250 MB every range came back 401 and
    # all eight retries replayed the same dead header (2026-11-27). Refresh the
    # nonce on a 401 (throttled across workers) instead of caching it forever.
    auth_lock = threading.Lock()
    auth_state = {"hdr": auth, "cookie": cookies, "at": time.monotonic()}

    def refresh_auth(force: bool = False):
        with auth_lock:
            gap = 2 if force else 15
            if time.monotonic() - auth_state["at"] < gap:
                return
            try:
                client.generate_nonce()
                # A new egress may not be authorised for this file: re-run
                # binary_init so the same Range is legal on the new address.
                if force and getattr(client, "_init_args", None):
                    client.binary_init(*client._init_args)
                auth_state["hdr"] = client._auth_header()
                auth_state["cookie"] = client._cookie_header()
                auth_state["at"] = time.monotonic()
                log("auth refreshed (new nonce)")
            except Exception as exc:  # noqa: BLE001
                log(f"auth refresh failed: {exc}")

    def headers_for(a, b):
        return {
            "Authorization": auth_state["hdr"],
            "User-Agent": ua,
            "Cache-Control": "no-cache",
            "Range": f"bytes={a}-{b - 1}",
            # FUS authorises the *session*, not just the nonce: without this the
            # mass-download endpoint answers 401 at offset 0 (proven 2026-11-27
            # after it was briefly removed).
            "Cookie": "; ".join(f"{c.name}={c.value}" for c in client.sess.cookies),
        }

    def worker():
        # Share the client's cookie jar. Imperva (X-CDN: Imperva) sets a SCOUTER
        # cookie and starts answering 401 after ~248 MB to any connection that
        # does not replay it — the old per-worker session never saw it
        # (2026-11-27).
        sess = requests.Session()
        sess.cookies.update(client.sess.cookies)
        while True:
            while pause_check is not None and pause_check():
                time.sleep(0.2)
                if cancel_check is not None and cancel_check():
                    with state.lock:
                        state.cancel = True
                    return
            with state.lock:
                if state.cancel or state.error:
                    return
                if state.retry:
                    off, seg_end = state.retry.pop()
                else:
                    off = state.next
                    if off >= end:
                        return
                    seg_end = min(off + chunk, end)
                    state.next = seg_end
            if cancel_check and cancel_check():
                with state.lock:
                    state.cancel = True
                return
            try:
                sync_proxy(sess)
                r = sess.get(url, headers=headers_for(off, seg_end),
                             timeout=(15, 90))
                try:
                    if r.cookies:
                        client.sess.cookies.update(r.cookies)
                        sess.cookies.update(r.cookies)
                except Exception:
                    pass
                if r.status_code == 401:
                    # One-shot diagnostic (2026-11-27): the body names the reason.
                    try:
                        log("401 probe: status=%s len=%s type=%s loc=%s" % (
                            r.status_code, r.headers.get("Content-Length"),
                            r.headers.get("Content-Type"), r.headers.get("Location")))
                        log("401 body: " + r.text[:240].replace("\n", " "))
                        log("401 hdrs: " + str({k: v for k, v in r.headers.items()
                                                if k.lower().startswith(("www-auth", "set-cookie", "x-"))})[:240])
                    except Exception:
                        pass
                    raise _Throttled(throttle_reason(r) or "HTTP 401", r)
                if r.status_code != 206:
                    raise RuntimeError(f"range rejected ({r.status_code})")
                data = r.content
                if len(data) != seg_end - off:
                    raise RuntimeError(
                        f"short segment {len(data)}/{seg_end - off}")
                with open(out_path, "r+b") as f:
                    f.seek(off)
                    f.write(data)
                with state.lock:
                    state.done += len(data)
                    d = state.done
                    dt = max(time.monotonic() - state.t0, 1e-6)
                progress(d, total_work, d / dt)
                if egress is not None:
                    egress.note_success()
                    if egress.note_progress(d):
                        rotate("speed below floor")
            except _Throttled as e:
                # A 401 is the CDN refusing this address, not a flaky chunk.
                # Rotating keeps the bytes and retries from the same offset;
                # without a rotation left, stop instead of hammering the wall
                # (2026-11-27).
                if rotate(str(e)):
                    refresh_auth(force=True)
                    with state.lock:
                        state.retry.append((off, seg_end))
                    continue
                refresh_auth()
                with state.lock:
                    if not state.error:
                        state.error = RuntimeError(
                            "Samsung is refusing this connection (401). "
                            "This address is cooling down — retry later.")
                    state.cancel = True
                return
            except (requests.RequestException, RuntimeError) as e:
                if egress is not None and egress.note_drop():
                    if rotate("repeated connection drops"):
                        with state.lock:
                            state.retry.append((off, seg_end))
                        log("retrying the segment on the new egress")
                        continue
                with state.lock:
                    n = state.fails.get(off, 0) + 1
                    state.fails[off] = n
                    if n > max_retries:
                        state.error = e
                        state.cancel = True
                        return
                    state.retry.append((off, seg_end))
                wait = min(backoff * (2 ** min(n, 6)), 8.0) \
                    + random.random() * 0.2
                log(f"segment @{_human(off)} failed ({e}) — retry "
                    f"{n}/{max_retries} in {wait:.1f}s")
                time.sleep(wait)

    threads = [threading.Thread(target=worker, daemon=True)
               for _ in range(max(1, workers))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if state.error:
        raise RuntimeError(f"segmented download failed: {state.error}")
    if state.done != total_work:
        raise RuntimeError(
            f"segmented download short: {state.done}/{total_work}")


def sweep_regions(model: str, regions=None, workers: int = 8,
                  log=lambda *a, **k: None) -> list:
    """Newest FOTA build for every CSC of a model, fetched concurrently.

    One row per region: {"csc", "version", "error"}. Regions that answered are
    sorted newest first; failures follow, sorted by CSC, with the reason kept
    instead of being hidden.
    """
    model = (model or "").strip().upper()
    if regions is None:
        regions = get_csc_list(model, log=lambda *a, **k: None)
    regions = sorted({str(r).strip().upper() for r in regions if str(r).strip()})
    log(f"sweeping {len(regions)} regions of {model} "
        f"({max(1, min(workers, 16))} workers) …")
    rows = []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 16))) as pool:
        futures = {pool.submit(get_latest_version, model, r): r for r in regions}
        for fut in as_completed(futures):
            csc = futures[fut]
            try:
                rows.append({"csc": csc, "version": fut.result(), "error": ""})
            except Exception as exc:  # noqa: BLE001
                rows.append({"csc": csc, "version": "",
                             "error": str(exc)[:160]})
    ok = [r for r in rows if r["version"]]
    ok.sort(key=lambda r: r["csc"])
    ok.sort(key=lambda r: r["version"], reverse=True)
    failed = sorted((r for r in rows if not r["version"]),
                    key=lambda r: r["csc"])
    return ok + failed


def version_history(model: str, region: str) -> list:
    """Every build SmartHistory knows for model/region, newest first.

    SmartHistory is Samsung's own release list for the pair, so it is the
    authoritative history rather than a third-party catalogue. Falls back to
    the FOTA latest when the endpoint returns nothing.
    """
    model = (model or "").strip().upper()
    region = (region or "").strip().upper()
    client = FUSClient(load_auth_params())
    client.generate_nonce()
    try:
        infos = client.smart_history(model, region)
    except Exception:  # noqa: BLE001
        infos = []
    rows = [{"version": i.get("sw") or "", "os": i.get("os") or ""}
            for i in reversed(infos) if i.get("sw")]
    if not rows:
        rows = [{"version": get_latest_version(model, region),
                 "os": "latest (FOTA)"}]
    return rows


def compare_regions(model: str, a: str, b: str) -> dict:
    """Latest build of two CSCs side by side, with a per-part diff.

    Parts are PDA/CSC/CP/DATA; "same" marks identical strings, so a rollout
    skew shows exactly which component is behind.
    """
    model = (model or "").strip().upper()
    a, b = a.strip().upper(), b.strip().upper()
    va, vb = get_latest_version(model, a), get_latest_version(model, b)
    pa = _norm_fw(va).split("/")
    pb = _norm_fw(vb).split("/")
    names = ("PDA", "CSC", "CP", "DATA")
    return {
        "model": model,
        "a": {"csc": a, "version": va},
        "b": {"csc": b, "version": vb},
        "diff": [{"part": n, "a": x, "b": y, "same": x == y}
                 for n, x, y in zip(names, pa, pb)],
    }


# ---------------------------------------------------------------- site route
# The same metadata + encrypted payload is also served by Orbit's own website
# Worker. It is a second route to the same bytes: the payload is still
# Samsung's encrypted FUS stream, so verification, decryption and extraction
# are identical. The site allows one in-flight download per client, so this
# route is always a single stream - never segmented.


def site_base() -> str:
    """Base URL of the site route: ORBIT_SITE, else SITE_BASE."""
    return (os.environ.get("ORBIT_SITE") or SITE_BASE).strip().rstrip("/")


def route_mode(value: str = "") -> str:
    """auto | direct | site from the argument, ORBIT_ROUTE, else 'auto'."""
    raw = (value or os.environ.get("ORBIT_ROUTE", "") or "auto").strip().lower()
    if raw not in ROUTE_MODES:
        raise ValueError("route must be one of " + ", ".join(ROUTE_MODES)
                         + f" (got {raw!r})")
    return raw


def _site_params(model: str, region: str, version: str = "",
                 serial: str = "", nature=None) -> dict:
    params = {"model": (model or "").strip().upper(),
              "csc": (region or "").strip().upper()}
    if version:
        params["version"] = str(version).strip().upper()
    if serial:
        params["serial"] = str(serial).strip()
    if nature is not None:
        params["nature"] = str(nature)
    return params


def resolve_via_site(model: str, region: str, version: str = "",
                     serial: str = "", imei: str = "", nature=None,
                     log=lambda *a, **k: None) -> dict:
    """Resolve firmware metadata through the site endpoint.

    Returns the same info dict do_download reads from binary_inform (`path`
    is empty - the site owns the upstream FUS path) plus `site=True` and the
    query used, so the download URL is exactly the resolve query. `imei` is
    accepted for symmetry with resolve_firmware; the endpoint only takes
    `serial`.
    """
    params = _site_params(model, region, version, serial, nature)
    url = site_base() + SITE_RESOLVE_PATH
    resp = requests.get(url, params=params,
                        headers={"User-Agent": UA_MODERN}, timeout=60)
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError(f"site resolve: not JSON (HTTP {resp.status_code})")
    if not isinstance(data, dict) or not data.get("ok"):
        err = data.get("error") if isinstance(data, dict) else None
        raise RuntimeError(f"site resolve failed: {err or 'no detail'}")
    info = {
        "version": data.get("version") or params.get("version") or "",
        "filename": data.get("filename") or "",
        "size": int(data.get("size") or 0),
        "path": "",
        "crc32": data.get("crc32") or "",
        "fw_ver": data.get("fw_ver") or data.get("version") or "",
        "model_type": data.get("model_type") or "",
        "logic_val": data.get("logic_val") or "",
        "md5": data.get("md5") or "",
        "display": model,
        "part_files": data.get("parts") or {},
        "site": True,
        "site_params": params,
    }
    if not info["filename"] or not info["size"]:
        raise RuntimeError("site resolve incomplete: filename/size missing")
    log(f"site resolve: {info['version']} {info['filename']} "
        f"({_human(info['size'])})")
    return info


def site_download_url(info: dict, model: str = "", region: str = "") -> str:
    """The download URL for a site-resolved info: the resolve query, verbatim."""
    params = dict(info.get("site_params") or {})
    if not params:
        params = _site_params(model, region, info.get("version") or "")
    return site_base() + SITE_DOWNLOAD_PATH + "?" + urlencode(params)


class SiteDownloadClient:
    """Minimal FUSClient stand-in for _resume_stream on the site route.

    Only `download` (Range passthrough) and the proxy plumbing _resume_stream
    touches are provided. There is no nonce/init here: the site authorises the
    upstream FUS session itself.
    """

    def __init__(self, url: str, proxy: str = ""):
        self.url = url
        self.sess = requests.Session()
        self.proxy = ""
        self.legacy = False
        self.set_proxy(proxy)

    def set_proxy(self, proxy: str) -> str:
        proxy = normalize_proxy(proxy)
        if proxy:
            self.sess.proxies.update({"http": proxy, "https": proxy})
        else:
            self.sess.proxies.pop("http", None)
            self.sess.proxies.pop("https", None)
        self.proxy = proxy
        return proxy

    def download(self, path: str, start: int = 0):
        headers = {"User-Agent": UA_MODERN, "Cache-Control": "no-cache"}
        if start:
            headers["Range"] = f"bytes={start}-"
        resp = self.sess.get(self.url, headers=headers, stream=True,
                             timeout=60)
        resp.raise_for_status()
        return resp


def resolve_firmware(model: str, region: str, version: str,
                     serial: str = "", imei: str = "", nature=None,
                     log=lambda *a, **k: print(*a, **k),
                     proxy: str = "", route: str = ""):
    """Pick a version, query FUS (modern channel, legacy fallback).
    Returns (client, info_dict).

    `route` (or ORBIT_ROUTE) selects where the metadata comes from:
    auto = direct FUS first, the site endpoint on a throttle/401; direct =
    FUS only; site = the site endpoint only.
    """
    mode = route_mode(route)
    ap = load_auth_params()
    client = FUSClient(ap, proxy=proxy)
    if mode == "site":
        info = resolve_via_site(model, region, version, serial, imei, nature,
                                log=log)
        log(f"resolved via site: {info['version']}")
        return client, info
    try:
        if version:
            fw = version
        else:
            if not client.nonce_full:
                client.generate_nonce()
            try:
                fw = client.get_latest_smart(model, region)
                log(f"SmartHistory latest: {fw}")
            except Exception as e:
                log(f"SmartHistory failed ({e}); falling back to FOTA")
                fw = get_latest_version(model, region)
        try:
            info = client.binary_inform(fw, model, region, serial, imei,
                                        nature)
        except Exception as e:
            log(f"modern channel failed: {e}; trying legacy ...")
            client.legacy = True
            info = client.binary_inform(fw, model, region, serial, imei,
                                        nature)
        log(f"resolved: {info['version']} via "
            f"{'legacy' if client.legacy else 'modern (SmartDownload)'} channel")
        return client, info
    except Exception as e:
        reason = throttle_reason_from_error(e)
        if mode != "auto" or not reason:
            raise
        log(f"direct route throttled ({reason}); retrying via site")
        info = resolve_via_site(model, region, version, serial, imei, nature,
                                log=log)
        log(f"resolved via site: {info['version']}")
        return client, info


def _dl_paths(out_dir: str, filename: str):
    enc_path = os.path.join(out_dir, filename)
    zip_path = enc_path[:-5] if enc_path.endswith((".enc4", ".enc2")) \
        else enc_path + ".zip"
    return enc_path, zip_path


def _extract_factory_payload(z, names, want, parts, out_dir, hashes, log) -> bool:
    """Extract the _fac member of a factory bundle (it has no BL/AP/... parts).

    Returns True when the bundle must be kept - it is the factory payload.
    """
    fac_names = [n for n in names if "_fac" in os.path.basename(n)]
    if not fac_names or any(want.get(p) for p in parts):
        return False
    for n in fac_names:
        try:
            out = safe_member_path(out_dir, n)
        except UnsafeArchiveMember as exc:
            log(f"rejected archive member {n!r}: {exc}")
            continue
        if os.path.exists(out) and _verify_tar_md5(out):
            log(f"fac: {os.path.basename(n)} already extracted + md5 OK")
        else:
            log(f"extracting factory payload {n} ...")
            with z.open(n) as src, open(out, "wb") as dst:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    dst.write(chunk)
            ok = _verify_tar_md5(out)
            log(f"  fac: md5 {'OK' if ok else 'FAIL'}")
            if not ok:
                os.remove(out)
                raise RuntimeError("fac md5 mismatch")
        h = hashlib.sha256()
        with open(out, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        hashes["FAC"] = h.hexdigest().upper()
        log(f"  fac: sha256 {hashes['FAC']}")
    return True


def _resume_stream(client: FUSClient, path: str, enc_path: str, size: int,
                   offset: int, progress, cancel_check=None, pause_check=None,
                   log=lambda *a, **k: None, egress: EgressPool = None) -> int:
    """Append from `offset` to `size`, keeping every written byte.

    A cooldown rotates the egress and continues from the current file offset -
    the file is the source of truth, so nothing already on disk is refetched.
    The pool's rotation cap bounds the retries; without egress the historical
    retry-on-drop behaviour is unchanged.
    """
    t0 = time.monotonic()
    last_upd = 0.0
    while offset < size:
        try:
            with open(enc_path, "ab") as f:
                resp = client.download(path, offset)
                if offset and resp.status_code == 200:
                    f.seek(0)
                    f.truncate()
                    offset = 0
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    while pause_check is not None and pause_check():
                        time.sleep(0.2)
                    if cancel_check and cancel_check():
                        raise DownloadCancelled()
                    if chunk:
                        f.write(chunk)
                        offset += len(chunk)
                        now = time.monotonic()
                        if now - last_upd > 0.25 or offset >= size:
                            dt = max(now - t0, 1e-6)
                            progress(offset, size, offset / dt)
                            last_upd = now
                            if egress is not None and egress.note_progress(offset):
                                if egress.rotate("speed below floor"):
                                    egress.attach(client)
                                    log(f"egress: switched to {egress.current} "
                                        f"at {_human(offset)}")
        except DownloadCancelled:
            raise
        except (requests.RequestException, RuntimeError) as e:
            reason = throttle_reason_from_error(e)
            if reason and egress is not None:
                new = egress.on_throttle(reason)
                if new:
                    egress.attach(client)
                    log(f"egress: {reason} at {_human(offset)} - switched to "
                        f"{new}; resuming from the same offset")
                    continue
                raise
            if reason:
                raise
            if egress is not None and egress.note_drop():
                new = egress.rotate("repeated connection drops")
                if new:
                    egress.attach(client)
                    log(f"egress: switched to {new} after dropped connections; "
                        f"resuming at {_human(offset)}")
                    continue
            log(f"stream dropped at {_human(offset)} — retrying …")
            continue
    return offset


class _EventFlag:
    """is_set() adapter so a CLI/GUI check function works as a fastdl event."""

    def __init__(self, check=None):
        self._check = check

    def is_set(self) -> bool:
        check = self._check
        if check is None:
            return False
        is_set = getattr(check, "is_set", None)
        if callable(is_set):
            return bool(is_set())
        return bool(check())


def _range_opener(client: FUSClient, path: str,
                  log=lambda *a, **k: None):
    """fastdl route opener: one closed Range GET through this client's egress.

    ``opener(offset, length)`` requests exactly [offset, offset+length) from the
    FUS mass-download URL and returns the streamed response. FUS authorises a
    file per nonce and per client address, so a 401 refreshes the nonce and
    re-runs binary_init once (coalesced across the route's workers), then the
    same range is retried exactly once; anything else is left to fastdl's
    route penalty and requeue.
    """
    lock = threading.Lock()
    state = {"at": 0.0}

    def opener(offset: int, length: int):
        url = CLOUD_URL + "?file=" + path
        headers = {
            "Authorization": client._auth_header(),
            "User-Agent": UA_LEGACY if client.legacy else UA_MODERN,
            "Cache-Control": "no-cache",
            "Range": f"bytes={offset}-{offset + length - 1}",
        }
        resp = client.sess.get(url, headers=headers, stream=True,
                               timeout=(15, 90))
        if resp.status_code == 401:
            resp.close()
            refreshed = False
            with lock:
                now = time.monotonic()
                if now - state["at"] >= 2.0:
                    state["at"] = now
                    try:
                        client.generate_nonce()
                        if getattr(client, "_init_args", None):
                            client.binary_init(*client._init_args)
                    except Exception as exc:  # noqa: BLE001
                        log(f"auth refresh failed: {exc}")
                        raise
                    refreshed = True
                headers["Authorization"] = client._auth_header()
            if refreshed:
                log("auth refreshed (new nonce)")
            resp = client.sess.get(url, headers=headers, stream=True,
                                   timeout=(15, 90))
        if resp.status_code not in (200, 206):
            resp.raise_for_status()
        return resp

    return opener


def _fastdl_routes(client: FUSClient, path: str, egress: EgressPool = None,
                   log=lambda *a, **k: None) -> list:
    """One fastdl Route per egress proxy, or a single direct route.

    Every route gets its own client clone pointed at that proxy, so a nonce
    refresh and binary_init run over the same address the chunks use. All
    routes share the one cookie jar: Imperva's cookies belong to the client,
    not to an egress, and a route without them starts answering 401.
    """
    urls = list(egress.urls) if egress else []
    if not urls:
        return [fastdl.Route("direct", _range_opener(client, path, log))]
    routes = []
    for index, url in enumerate(urls, 1):
        route_client = client.clone()
        route_client.set_proxy(url)
        route_client.sess.cookies = client.sess.cookies
        routes.append(fastdl.Route(f"egress-{index}",
                                   _range_opener(route_client, path, log)))
    return routes


def _fastdl_download(client: FUSClient, path: str, enc_path: str, size: int,
                     egress: EgressPool = None, workers: int = 8,
                     progress=lambda done, total, rate: None,
                     cancel_check=None, pause_check=None,
                     log=lambda *a, **k: None) -> None:
    """Fresh download of the encrypted bundle over every available route.

    Writes ``enc_path + ".part"`` plus its ``.fastdl.json`` sidecar, so a
    killed process resumes chunk-exactly: recorded chunks are re-hashed before
    they are trusted. Renames to enc_path when complete. With one route the
    chunk sizing matches segmented_download. On cancel the partial file and
    sidecar are kept and DownloadCancelled is raised.
    """
    workers = max(1, min(int(workers), 32))
    part = enc_path + ".part"
    sidecar = part + ".fastdl.json"
    if os.path.exists(part) and not os.path.exists(sidecar):
        os.remove(part)      # bytes without bookkeeping: restart cleanly
    elif os.path.exists(sidecar) and not os.path.exists(part):
        os.remove(sidecar)   # bookkeeping of a finished run: drop it
    routes = _fastdl_routes(client, path, egress, log)
    if len(routes) > 1:
        log(f"downloading (multi-route ×{workers} over {len(routes)} routes) …")
    else:
        log(f"downloading (segmented ×{workers}) …")
    # Same chunk sizing as segmented_download, so a one-route run requests the
    # exact same ranges it always did.
    chunk = max(1 << 20, min(8 << 20, size // workers + 1))
    dl = fastdl.MultiRouteDownloader(
        part, size, routes, chunk_size=chunk, workers=workers,
        sidecar=sidecar, progress=progress,
        pause=_EventFlag(pause_check), cancel=_EventFlag(cancel_check),
        log=log)
    dl.run()
    try:
        dl.finish()
    except RuntimeError:
        if _EventFlag(cancel_check).is_set():
            raise DownloadCancelled()
        raise
    os.replace(part, enc_path)


def do_download(client: FUSClient, info: dict, model: str, region: str,
                out_dir: str, parts, keep: bool = False,
                log=lambda *a, **k: print(*a, **k),
                progress=lambda done, total, rate: None,
                cancel_check=None, pause_check=None, workers: int = 8,
                manifest: bool = True, decrypt_hook=None, hash_hook=None,
                egress: EgressPool = None) -> dict:
    """Download + verify + decrypt + extract. Returns {PART: sha256}.

    `decrypt_hook(src, dst, key, length)` and `hash_hook(path)` let a GUI hand
    the two heavy CPU stages to its own worker thread; when omitted the local
    streaming implementation is used.

    `egress` is an EgressPool of user-supplied proxy endpoints. When omitted,
    ORBIT_EGRESS / ORBIT_PROXY are read. On a cooldown the pool rotates and the
    download resumes from the current offset; the pool's cap stops the retry
    loop instead of hammering one throttled address.
    """
    os.makedirs(out_dir, exist_ok=True)
    workers = max(1, min(int(workers), 32))
    enc_path, zip_path = _dl_paths(out_dir, info["filename"])
    size = info["size"]
    fw = info["version"]
    site_route = bool(info.get("site"))

    egress = egress if egress is not None else EgressPool.from_env(log=log)
    if egress:
        egress.attach(client)
        log(f"egress: {len(egress)} endpoint(s), active {egress.current}")
    elif client.proxy:
        log(f"egress: proxy {client.proxy}")

    offset = os.path.getsize(enc_path) if os.path.exists(enc_path) else 0
    decrypted = (os.path.exists(zip_path)
                 and os.path.getsize(zip_path) > 0)

    if not decrypted:
        # One automatic restart when the assembled file fails verification: a
        # resumed prefix can be corrupt (server error, bad range), and resuming
        # can never fix it - only a clean re-download can. A second failure is
        # real and raises.
        for _attempt in range(2):
            md5_head = ""
            if offset < size:
                if site_route:
                    url = site_download_url(info, model, region)
                    stream = SiteDownloadClient(url, proxy=client.proxy)
                    # The site allows one in-flight download per client: never fan
                    # out into parallel Range connections - resume on one stream.
                    log("route: site - single-stream download (one in-flight "
                        "download per client; segmentation disabled)")
                    offset = _resume_stream(
                        stream, "", enc_path, size, offset, progress,
                        cancel_check=cancel_check, pause_check=pause_check,
                        log=log, egress=None)
                else:
                    client.binary_init(info["filename"], fw,
                                       info["model_type"] or "", region)
                    md5_head = client.head_file(info["path"] + info["filename"])
                    log(f"Content-MD5 (server): {md5_head or 'n/a'}")
                    if offset == 0:
                        # fresh → parallel download over every available route
                        _fastdl_download(
                            client, info["path"] + info["filename"], enc_path, size,
                            egress=egress, workers=workers, progress=progress,
                            cancel_check=cancel_check, pause_check=pause_check,
                            log=log)
                        offset = size
                    else:
                        log(f"downloading (resume at {_human(offset)}) …")
                        offset = _resume_stream(
                            client, info["path"] + info["filename"], enc_path, size,
                            offset, progress, cancel_check=cancel_check,
                            pause_check=pause_check, log=log, egress=egress)
                if offset != size:
                    raise RuntimeError(f"short download {offset}/{size} — rerun "
                                       f"with same --out-dir (resume is automatic)")

            try:
                digest = verify_ciphertext(enc_path, info["crc32"], md5_head)
                break
            except VerifyError as e:
                if _attempt:
                    raise
                log(f"verify failed ({e}) - discarding the bundle and "
                    f"downloading it again from 0")
                os.remove(enc_path)
                offset = 0

        if offset == size:
            log(f"CRC32 {'OK (' + info['crc32'] + ')' if digest['crc32_ok'] else 'n/a'}"
                f" · Content-MD5 {'OK' if digest['md5_ok'] else 'n/a'}"
                f" · SHA-256 {digest['sha256']}")
            log("decrypting …")
            key = (v4_key(info["fw_ver"] or fw, info["logic_val"] or "")
                   if enc_path.endswith(".enc4")
                   else v2_key(region, model, fw))
            if decrypt_hook is not None:
                decrypt_hook(enc_path, zip_path, key, size)
            else:
                with open(enc_path, "rb") as inf, \
                        open(zip_path + ".part", "wb") as outf:
                    decrypt_stream(inf, outf, key, size)
                os.replace(zip_path + ".part", zip_path)
            if not keep:
                os.remove(enc_path)
                log("removed encrypted bundle")

    hashes = {}
    with zipfile.ZipFile(zip_path) as z:
        bad = z.testzip()
        if bad:
            raise RuntimeError(f"zip CRC failure in {bad}")
        names = z.namelist()
        want = {p: next((n for n in names if n.startswith(p + "_")), None)
                for p in PARTS}
        log("bundle contents:")
        for p, n in want.items():
            log(f"  {p:8s} {'—' if not n else n}")
        for p in parts:
            n = want.get(p)
            if not n:
                continue
            try:
                out = safe_member_path(out_dir, n)
            except UnsafeArchiveMember as exc:
                log(f"rejected archive member {n!r}: {exc}")
                continue
            if os.path.exists(out) and _verify_tar_md5(out):
                log(f"{p}: already extracted + md5 OK")
            else:
                log(f"extracting {p} ...")
                with z.open(n) as src, open(out, "wb") as dst:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        dst.write(chunk)
                ok = _verify_tar_md5(out)
                log(f"  {p}: md5 {'OK' if ok else 'FAIL'}")
                if not ok:
                    os.remove(out)
                    raise RuntimeError(f"{p} md5 mismatch")
            if hash_hook is not None:
                digests = hash_hook(out) or {}
                hashes[p] = str(digests.get("sha256") or "").upper()
            else:
                h = hashlib.sha256()
                with open(out, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                hashes[p] = h.hexdigest().upper()
            log(f"  {p}: sha256 {hashes[p]}")
        if _extract_factory_payload(z, names, want, parts, out_dir, hashes, log):
            keep = True  # the bundle is the factory payload - never delete it
            log("kept the factory bundle")
    if not keep:
        os.remove(zip_path)
        log("removed bundle zip")
    files = {}
    for p in parts:
        n = want.get(p)
        if n:
            files[p] = os.path.basename(n)
    if manifest:
        write_manifest(out_dir, hashes, files,
                       meta={"model": model, "region": region,
                             "version": info.get("version"),
                             "display": info.get("display")})
        log(f"wrote {MANIFEST_NAME}")
    return hashes


# ------------------------------------------------- zip range extraction

EOCD_SIG = b"PK\x05\x06"
EOCD64_SIG = b"PK\x06\x06"
EOCD64_LOC_SIG = b"PK\x06\x07"
CDFH_SIG = b"PK\x01\x02"
LFH_SIG = b"PK\x03\x04"


def _locate_cd(tail: bytes, total: int, tail_start: int):
    """Find and parse the (possibly zip64) central directory from a decrypted
    tail chunk. Returns (cd_offset, cd_size, n_entries). Raises _NeedMoreCd
    with absolute offsets when a larger window is needed."""
    pos = tail.rfind(EOCD_SIG)
    if pos == -1 or pos + 22 > len(tail):
        raise _NeedMoreCd(total - len(tail) - 64, 64)
    eocd = tail[pos:pos + 22]
    n = struct.unpack("<H", eocd[10:12])[0]
    cd_size = struct.unpack("<I", eocd[12:16])[0]
    cd_off = struct.unpack("<I", eocd[16:20])[0]
    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF or n == 0xFFFF:
        loc_pos = tail.rfind(EOCD64_LOC_SIG, max(0, pos - 40), pos)
        if loc_pos == -1:
            raise _NeedMoreCd(total - len(tail) - 64, 64)
        eocd64_off = struct.unpack("<Q", tail[loc_pos + 8:loc_pos + 16])[0]
        rel = eocd64_off - tail_start
        if rel < 0 or rel + 56 > len(tail):
            raise _NeedMoreCd(eocd64_off, 56)
        rec = tail[rel:rel + 56]
        if rec[:4] != EOCD64_SIG:
            raise RuntimeError("bad EOCD64 record")
        if cd_size == 0xFFFFFFFF:
            cd_size = struct.unpack("<Q", rec[40:48])[0]
        if cd_off == 0xFFFFFFFF:
            cd_off = struct.unpack("<Q", rec[48:56])[0]
        if n == 0xFFFF:
            n = struct.unpack("<Q", rec[32:40])[0]
    rel = cd_off - tail_start
    if rel < 0 or rel + cd_size > len(tail):
        raise _NeedMoreCd(cd_off, cd_size)
    return cd_off, cd_size, n


class _NeedMoreCd(Exception):
    def __init__(self, cd_offset, size):
        self.cd_offset = cd_offset
        self.size = size
        super().__init__("need more central directory bytes")


def _iter_cd_entries(cd: bytes, count: int):
    off = 0
    for _ in range(count):
        if off + 46 > len(cd) or cd[off:off + 4] != CDFH_SIG:
            break
        method = struct.unpack("<H", cd[off + 10:off + 12])[0]
        crc = struct.unpack("<I", cd[off + 16:off + 20])[0]
        csize = struct.unpack("<I", cd[off + 20:off + 24])[0]
        usize = struct.unpack("<I", cd[off + 24:off + 28])[0]
        name_len = struct.unpack("<H", cd[off + 28:off + 30])[0]
        extra_len = struct.unpack("<H", cd[off + 30:off + 32])[0]
        comment_len = struct.unpack("<H", cd[off + 32:off + 34])[0]
        lho = struct.unpack("<I", cd[off + 42:off + 46])[0]
        name = cd[off + 46:off + 46 + name_len].decode(errors="replace")
        extra = cd[off + 46 + name_len:
                   off + 46 + name_len + extra_len]
        # zip64 extra (0x0001): uncompressed(8) compressed(8) offset(8) disk(4)
        e = 0
        while e + 4 <= len(extra):
            eid, esz = struct.unpack("<HH", extra[e:e + 4])
            if eid == 0x0001:
                v = extra[e + 4:e + 4 + esz]
                p = 0
                if usize == 0xFFFFFFFF and p + 8 <= len(v):
                    usize = struct.unpack("<Q", v[p:p + 8])[0]
                    p += 8
                if csize == 0xFFFFFFFF and p + 8 <= len(v):
                    csize = struct.unpack("<Q", v[p:p + 8])[0]
                    p += 8
                if lho == 0xFFFFFFFF and p + 8 <= len(v):
                    lho = struct.unpack("<Q", v[p:p + 8])[0]
                    p += 8
            e += 4 + esz
        yield {"name": name, "method": method, "crc": crc,
               "csize": csize, "usize": usize, "lho": lho}
        off += 46 + name_len + extra_len + comment_len


def _aligned_slice(total: int, start: int, end: int):
    """16-byte-aligned fetch window covering [start, end)."""
    a = start - (start % 16)
    b = min(total, ((end + 15) // 16) * 16)
    return a, b


def _ecb_decrypt_range(data: bytes, key: bytes, at_eof: bool) -> bytes:
    """AES-ECB-decrypt an aligned range of the .enc4 stream."""
    cipher = AES.new(key, AES.MODE_ECB)
    out = cipher.decrypt(data)
    if at_eof:
        out = _pkcs7_unpad(out)
    return out


def _fetch_cd_entries(client: FUSClient, info: dict, region: str,
                      log=lambda *a, **k: None) -> dict:
    """Fetch + decrypt the bundle's central directory; return name→entry."""
    client.binary_init(info["filename"], info["version"],
                       info["model_type"] or "", region)
    path = info["path"] + info["filename"]
    key = v4_key(info["fw_ver"] or info["version"],
                 info["logic_val"] or "")
    total = client.size_head(path)
    if not total:
        raise RuntimeError("cannot determine remote bundle size")
    entries = {}
    want = 131072
    for _attempt in range(6):
        a, b = _aligned_slice(total, total - want, total)
        resp = client._raw_get(path, f"bytes={a}-{b - 1}")
        enc = resp.content
        dec = _ecb_decrypt_range(enc, key, at_eof=(b == total))
        try:
            cd_offset, cd_size, n = _locate_cd(dec, total, a)
        except _NeedMoreCd as e:
            want = max(want, total - e.cd_offset + e.size + 128)
            if want > 256 * 1024 * 1024:
                raise RuntimeError("central directory beyond 256 MB tail")
            continue
        cd = dec[cd_offset - a: cd_offset - a + cd_size]
        entries = {e["name"]: e for e in _iter_cd_entries(cd, n)}
        log(f"central directory parsed: {len(entries)} members")
        break
    if not entries:
        raise RuntimeError("could not parse bundle central directory")
    return entries


def part_sizes(client: FUSClient, info: dict, region: str,
               log=lambda *a, **k: None) -> dict:
    """Per-part on-wire sizes from the bundle's central directory.
    Returns {PART: compressed_bytes} for the parts the server listed."""
    entries = _fetch_cd_entries(client, info, region, log)
    out = {}
    for p, name in info["part_files"].items():
        if name in entries:
            out[p] = entries[name]["csize"]
    return out


def do_download_parts(client: FUSClient, info: dict, model: str, region: str,
                      out_dir: str, parts, log=lambda *a, **k: None,
                      progress=lambda done, total, rate: None,
                      cancel_check=None, pause_check=None,
                      workers: int = 8, manifest: bool = True) -> dict:
    """Download individual BL/AP/CP/CSC/HOME_CSC from the encrypted bundle
    via aligned HTTP Range requests — only the requested members' bytes
    cross the wire (ECB offsets map 1:1 from ciphertext to zip)."""
    os.makedirs(out_dir, exist_ok=True)
    workers = max(1, min(int(workers), 32))
    part_map = {p: info["part_files"].get(p, "") for p in parts}
    missing = [p for p in parts if not part_map[p]]
    if missing:
        raise RuntimeError(
            f"parts not listed by the server: {missing} — use full-bundle "
            "mode instead")
    key = v4_key(info["fw_ver"] or info["version"],
                 info["logic_val"] or "")
    path = info["path"] + info["filename"]
    log("fetching central directory (encrypted tail) …")

    entries = _fetch_cd_entries(client, info, region, log)
    total = client.size_head(path)
    if not total:
        raise RuntimeError("cannot determine remote bundle size")
    for p in parts:
        if part_map[p] not in entries:
            raise RuntimeError(
                f"{p}: {part_map[p]} not in bundle — use full-bundle mode")

    shared = {"cancel": False}

    def check():
        return shared["cancel"] or (cancel_check is not None
                                    and cancel_check())

    hashes = {}
    lock = threading.Lock()
    errors = []

    def run_part(p):
        c = client.clone()
        try:
            h = _dl_one_part(c, info, part_map[p], entries[part_map[p]],
                             key, total, path, p, out_dir,
                             log=lambda m: log(f"[{p}] {m}"),
                             progress=lambda d, t, r: progress(d, t, r),
                             cancel_check=check,
                             pause_check=pause_check)
            with lock:
                hashes[p] = h
        except DownloadCancelled:
            pass
        except Exception as e:
            with lock:
                errors.append((p, e))
                shared["cancel"] = True

    workers = max(1, min(workers, len(parts)))
    if workers > 1:
        log(f"pulling {len(parts)} parts in parallel (×{workers}) …")
    threads = [threading.Thread(target=run_part, args=(p,), daemon=True)
               for p in parts]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        p, e = errors[0]
        raise RuntimeError(f"{p}: {e}")
    if shared["cancel"] and not errors:
        raise DownloadCancelled()
    files = {p: os.path.basename(part_map.get(p, p)) for p in parts
             if p in hashes}
    if manifest and hashes:
        write_manifest(out_dir, hashes, files,
                       meta={"model": model, "region": region,
                             "version": info.get("version"),
                             "display": info.get("display")})
        log(f"wrote {MANIFEST_NAME}")
    return hashes


def _dl_one_part(client: FUSClient, info: dict, name: str, ent: dict,
                 key: bytes, total: int, path: str, p: str, out_dir: str,
                 log=lambda *a, **k: None,
                 progress=lambda done, total, rate: None,
                 cancel_check=None, pause_check=None) -> str:
    """Download one bundle member via aligned ranges; returns sha256."""
    out = safe_member_path(out_dir, os.path.basename(name))
    if os.path.exists(out) and _verify_tar_md5(out):
        log("already extracted + md5 OK")
    else:
        log(f"pulling {_human(ent['usize'])} "
            f"({_human(ent['csize'])} on wire) …")
        ha, hb = _aligned_slice(total, ent["lho"], ent["lho"] + 1024)
        lh_enc = client._raw_get(path, f"bytes={ha}-{hb - 1}").content
        lh = _ecb_decrypt_range(lh_enc, key, at_eof=False)
        lh_off = ent["lho"] - ha
        if lh[lh_off:lh_off + 4] != LFH_SIG:
            raise RuntimeError("bad local header")
        name_len = struct.unpack("<H", lh[lh_off + 26:lh_off + 28])[0]
        extra_len = struct.unpack("<H", lh[lh_off + 28:lh_off + 30])[0]
        data_start = ent["lho"] + 30 + name_len + extra_len
        data_end = data_start + ent["csize"]

        tmp = out + ".part"
        offset = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        mode = "ab" if offset else "wb"
        t0 = time.monotonic()
        last = 0.0
        with open(tmp, mode) as f:
            while offset < ent["csize"]:
                while pause_check is not None and pause_check():
                    time.sleep(0.2)
                if cancel_check and cancel_check():
                    raise DownloadCancelled()
                fa, fb = _aligned_slice(total, data_start + offset,
                                        min(data_end,
                                            data_start + offset
                                            + (8 << 20)))
                resp = client._raw_get(path, f"bytes={fa}-{fb - 1}")
                chunk_enc = resp.content
                if not chunk_enc:
                    raise RuntimeError("empty range response")
                chunk = _ecb_decrypt_range(chunk_enc, key,
                                           at_eof=(fb == total))
                lo = max(0, (data_start + offset) - fa)
                hi = len(chunk) - max(0, fb - min(data_end,
                                                  data_start + offset
                                                  + (8 << 20)))
                chunk = chunk[lo:hi]
                f.write(chunk)
                offset += len(chunk)
                now = time.monotonic()
                if now - last > 0.25 or offset >= ent["csize"]:
                    dt = max(now - t0, 1e-6)
                    progress(offset, ent["csize"], offset / dt)
                    last = now
        crc = 0
        with open(tmp, "rb") as src, open(out, "wb") as dst:
            if ent["method"] == 0:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    crc = zlib.crc32(chunk, crc)
                    dst.write(chunk)
            elif ent["method"] == 8:
                d = zlib.decompressobj(-15)
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    outchunk = d.decompress(chunk)
                    crc = zlib.crc32(outchunk, crc)
                    dst.write(outchunk)
                tail = d.flush()
                if tail:
                    crc = zlib.crc32(tail, crc)
                    dst.write(tail)
            else:
                raise RuntimeError(f"unsupported zip method {ent['method']}")
        os.remove(tmp)
        if (crc & 0xFFFFFFFF) != (ent["crc"] & 0xFFFFFFFF):
            os.remove(out)
            raise RuntimeError("CRC mismatch — delete and retry")
        if not _verify_tar_md5(out):
            os.remove(out)
            raise RuntimeError("md5 trailer mismatch")
        log("extracted + crc + md5 OK")
    h = hashlib.sha256()
    with open(out, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    log(f"sha256 {h.hexdigest().upper()}")
    return h.hexdigest().upper()


def check_info(model: str, region: str, version: str = "",
               serial: str = "", imei: str = "", nature=None,
               route: str = "") -> dict:
    """GUI-friendly firmware query."""
    client, info = resolve_firmware(model, region, version, serial, imei,
                                    nature, route=route)
    return {"channel": "legacy" if client.legacy else "modern",
            **info}


def get_csc_list(model: str, log=lambda *a, **k: print(*a, **k)):
    """Every region/CSC this model has released builds for.

    The SamFrew catalogue is the live source: Samsung's doc page stopped
    listing CSCs and the FOTA endpoint refuses direct requests (both checked
    2026-12-22). The doc page is still parsed in case it lists them again,
    and the FOTA probe of the known CSC set is the last resort."""
    model = (model or "").strip().upper()
    found = []
    try:
        rows = catalogue(model, log=log)
        found = sorted({str(r.get("csc") or "").strip().upper()
                        for r in rows if r.get("csc")})
    except Exception:  # noqa: BLE001
        found = []
    if not found:
        try:
            resp = requests.get(DOC_HOST.format(model=model, region="EUX"),
                                timeout=30)
            if resp.status_code == 200:
                found = sorted(set(re.findall(r"value=['\"]([A-Z]{3})['\"]", resp.text)))
        except requests.RequestException:
            pass
    if not found:
        log("catalogue unavailable — scanning FOTA for common CSCs ...")
        for csc in COMMON_CSC:
            try:
                r = requests.get(FOTA_VER_URL.format(model=model, region=csc),
                                 headers={"User-Agent": UA_FOTA}, timeout=10)
                if r.status_code == 200:
                    found.append(csc)
            except requests.RequestException:
                continue
        found.sort()
    return found


def cmd_check(args):
    client, info = resolve_firmware(args.model, args.region, args.version,
                                    args.serial, args.imei, args.nature,
                                    proxy=args.proxy, route=args.route)
    print(f"model        : {args.model}")
    print(f"region       : {args.region}")
    print(f"version      : {info['version']}")
    print(f"channel      : {'legacy' if client.legacy else 'modern (SmartDownload)'}"
          f"{' + factory' if (args.serial or args.imei) else ''}")
    print(f"bundle       : {info['filename']}")
    print(f"size         : {_human(info['size'])} ({info['size']} B)")
    print(f"crc32 (enc)  : {info['crc32']}")
    print(f"fw (server)  : {info['fw_ver']}")
    print(f"logic value  : {info['logic_val']}")


def _cli_progress(done, total, rate):
    pct = done * 100 / total if total else 0
    bar = "#" * int(pct // 2) + "-" * (50 - int(pct // 2))
    sys.stderr.write(f"\r[{bar}] {pct:5.1f}%  {_human(done)}/{_human(total)}"
                     f"  {_human(rate)}/s   ")
    sys.stderr.flush()


def cmd_download(args):
    # One egress is active at a time; the pool rotates it when Samsung
    # cools this address down. --proxy is a single egress and wins over
    # ORBIT_EGRESS; ORBIT_PROXY is the same single-egress setting from the env.
    pool = EgressPool.from_env(log=print)
    if getattr(args, "proxy", ""):
        pool = EgressPool([args.proxy], log=print)
    client, info = resolve_firmware(args.model, args.region, args.version,
                                    args.serial, args.imei, args.nature,
                                    proxy=pool.current or args.proxy,
                                    route=args.route)
    parts = ["BL", "AP", "CP", "CSC", "HOME_CSC"] if "ALL" in args.parts \
        else args.parts
    if "ALL" in args.parts:
        do_download(client, info, args.model, args.region, args.out_dir,
                    parts, args.keep, progress=_cli_progress, egress=pool)
    else:
        if pool:
            print("egress rotation applies to full-bundle downloads "
                  "(--parts ALL)", file=sys.stderr)
        do_download_parts(client, info, args.model, args.region,
                          args.out_dir, parts, progress=_cli_progress)
    sys.stderr.write("\n")


def cmd_csc(args):
    found = []
    try:
        resp = requests.get(DOC_HOST.format(model=args.model, region="EUX"),
                            timeout=30)
        if resp.status_code == 200:
            found = sorted(set(re.findall(r'value="([A-Z]{3})"', resp.text)))
    except requests.RequestException:
        pass
    if not found:
        print("doc page unavailable — scanning FOTA for common CSCs ...",
              file=sys.stderr)
        for csc in COMMON_CSC:
            try:
                r = requests.get(FOTA_VER_URL.format(model=args.model,
                                                     region=csc),
                                 headers={"User-Agent": UA_FOTA}, timeout=10)
                if r.status_code == 200:
                    found.append(csc)
            except requests.RequestException:
                continue
        found.sort()
    print(f"{len(found)} CSC(s) for {args.model}:")
    print(" ".join(found))


def cmd_decrypt(args):
    size = os.path.getsize(args.in_file)
    if args.enc_ver == 4:
        if not args.logic_val:
            raise SystemExit("--logic-val required for v4 (from the BinaryInform "
                             "response: LOGIC_VALUE_FACTORY)")
        key = v4_key(args.fw_ver, args.logic_val)
    else:
        key = v2_key(args.region, args.model, args.version)
    print(f"decrypting {args.in_file} (v{args.enc_ver}, {_human(size)}) ...")
    with open(args.in_file, "rb") as inf, open(args.out_file, "wb") as outf:
        decrypt_stream(inf, outf, key, size)
    print("done")


def list_versions(model: str, region: str):
    """Versions a user can choose: FOTA latest + bundled known-builds catalog.
    Every entry can be validated against Samsung via check_info (F01 = bogus)."""
    out = []
    try:
        out.append({"v": get_latest_version(model, region),
                    "os": "latest (FOTA)", "source": "Samsung FOTA"})
    except Exception:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    cat = None
    for cand in (os.path.join(here, "versions.json"),
                 os.path.join(getattr(sys, "_MEIPASS", ""), "versions.json")):
        if os.path.exists(cand):
            try:
                with open(cand) as f:
                    cat = json.load(f)
                break
            except (OSError, ValueError):
                pass
    if cat:
        model_key = next((k for k in cat if model.startswith(k)), None)
        for entry in cat.get(model_key, []):
            if entry.get("v") and entry["v"] not in [x["v"] for x in out]:
                out.append({"v": entry["v"],
                            "os": entry.get("os", ""),
                            "source": "community catalog"})
    return out


# ------------------------------------------------------------- catalogue

SAMFREW_UPLOADS = ("https://samfrew.com/firmware/model/{model}/upload/"
                   "Desc/{page}/{size}")
SAMFREW_BASE = "https://samfrew.com"


def _catalogue_cache_path(model: str) -> str:
    base = os.environ.get("LOCALAPPDATA",
                          os.path.join(os.path.expanduser("~"), ".cache"))
    return os.path.join(base, "Orbit", f"catalogue-{model}.json")


def catalogue(model: str, refresh: bool = False, max_pages: int = 15,
              log=lambda *a, **k: None) -> list:
    """All released firmware builds for a model, from SamFrew's catalogue.
    Rows: {csc, pda, cscver, href}. Cached 24 h."""
    model = model.strip().upper()
    cache = _catalogue_cache_path(model)
    if not refresh:
        try:
            st = os.stat(cache)
            if time.time() - st.st_mtime < 86400:
                with open(cache) as f:
                    rows = json.load(f)
                if rows:
                    log(f"catalogue: {len(rows)} builds (cache)")
                    return rows
        except (OSError, ValueError):
            pass
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    rows = []
    seen = set()

    def add_links(text, label):
        new = 0
        for href in re.findall(r"/download/[^\"\\]+", text):
            parts = href.split("/")
            if len(parts) < 5:
                continue
            csc, pda, cscver = parts[-3], parts[-2], parts[-1]
            key = (csc, pda, cscver)
            if key in seen or not re.match(r"^[A-Z]{3}$", csc):
                continue
            seen.add(key)
            rows.append({"csc": csc, "pda": pda, "cscver": cscver,
                         "href": href})
            new += 1
        if new:
            log(f"catalogue {label}: {new} new rows")

    # 1) uploads listing (historical rows + the device slug)
    slug = None
    for page in range(max_pages):
        url = SAMFREW_UPLOADS.format(model=model, page=page, size=50)
        try:
            r = requests.get(url, headers=ua, timeout=30)
            r.raise_for_status()
        except requests.RequestException as e:
            log(f"catalogue page {page} failed: {e}")
            break
        if slug is None:
            m = re.search(r"/download/([^/]+)/", r.text)
            if m:
                slug = m.group(1)
        before = len(rows)
        add_links(r.text, f"uploads p{page}")
        if len(rows) - before == 0:
            break

    # 2) model page (full region grid: every CSC with its current build)
    if slug:
        dev_slug = slug.lower().replace("__", "-").strip("-")
        for cand in (dev_slug, slug):
            try:
                r = requests.get(
                    f"https://samfrew.com/devices/{cand}/{model.lower()}",
                    headers=ua, timeout=30)
                r.raise_for_status()
                if "/download/" in r.text:
                    add_links(r.text, f"model page ({cand})")
                    break
            except requests.RequestException:
                continue
        else:
            log("catalogue model page failed for all slug variants")

    rows.sort(key=lambda r: (r["csc"], r["pda"]))
    if rows:
        try:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "w") as f:
                json.dump(rows, f)
        except OSError:
            pass
    return rows


def catalogue_version(row: dict) -> str:
    """Resolve a catalogue row to the full 3-part FUS version
    (PDA/CSC/CP) by reading the release page for the modem version."""
    pda, csc = row["pda"], row["cscver"]
    cp = None
    try:
        r = requests.get(SAMFREW_BASE + row["href"],
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        r.raise_for_status()
        tokens = sorted(set(re.findall(r"F956B[A-Z0-9]{8}", r.text)))
        # also generic: any 13-char build-like token starting with the
        # model's base (works for non-F956B models too)
        base = re.sub(r"(XX|U\d|S\d|W\d)[A-Z0-9]+$", "", pda)
        cands = sorted(set(
            re.findall(re.escape(base) + r"[A-Z0-9]{8}", r.text)))
        for t in cands + tokens:
            if t != pda and t != csc and "O" not in t[5:6]:
                cp = t
                break
    except requests.RequestException:
        pass
    if not cp:
        # fall back: same letter sequence as the PDA build
        m = re.match(r"^(.*?\d)([A-Z]{4})$", pda)
        cp = pda
        if m:
            cp = m.group(1) + "S" + m.group(2)[1:]
    return f"{pda}/{csc}/{cp}"


COMMON_CSC = [
    "XSA", "VAU", "OPS", "TEL", "XSP", "XME", "XID", "XXV", "THL", "GLB",
    "KSA", "XSG", "LYS", "ILO", "TUR", "EGY", "TUN", "MWD", "PAK", "SLK",
    "NPL", "BKD", "INS", "INU", "CAC", "SER", "SKZ", "SEC", "XEO", "ETL",
    "BTU", "EUX", "EVR", "VOD", "H3G", "O2U", "TSC", "CRO", "MOT", "MAX",
    "ORX", "SEK", "COA", "TIM", "OMN", "WIN", "ITV", "HUI", "PHE", "XEC",
    "ATL", "AMO", "XEF", "BOG", "SFR", "AUT", "MOB", "SWC", "TMS", "EON",
    "DBT", "VD2", "LUX", "PHN", "DNL", "BGL", "GBL", "ROM", "CNX", "VIP",
    "TWO", "BRI", "TGY", "CWW", "CHC", "CHN", "CTC", "CHU", "JPN", "DCM",
    "KOO", "KTC", "LUC", "SKC", "XNZ", "NZC", "VNZ", "PAN", "TPA", "ZTO",
    "ZTA", "ZVV", "BVO", "UFU", "UYO", "UPO", "PEO", "PCT", "MXO", "TCE",
    "IUS", "TMM", "TMB", "SPR", "USC", "CCT", "CHA", "VZW", "AIO", "ATT",
    "ACG", "LRA", "TFN", "DSH", "FKR", "GCF", "LAO", "MM1", "MYM", "CAM",
    "SEA", "STH", "SMA", "BAA", "BSE", "CPW", "NEE",
]


def cmd_list(args):
    """Show available firmware versions (FOTA latest + community catalog)."""
    for e in list_versions(args.model, args.region):
        print(f"  {e['v']:32s} {e['os']:14s} ({e['source']})")


def cmd_catalogue(args):
    """Browse every released build for a model (SamFrew catalogue)."""
    rows = catalogue(args.model, refresh=args.refresh,
                     log=lambda *a, **k: None)
    if not rows:
        print("  (no catalogue entries)")
        return
    for r in rows:
        print(f"  {r.get('pda',''):26s} {r.get('csc',''):18s} {r.get('cscver','')}")


def cmd_sweep(args):
    """Newest build per region for a model, grouped so the rollout is visible."""
    rows = sweep_regions(args.model, workers=args.workers,
                         log=lambda *a, **k: None)
    ok = [r for r in rows if r["version"]]
    failed = [r for r in rows if not r["version"]]
    print(f"  region sweep {args.model}")
    groups = {}
    for r in ok:
        groups.setdefault(r["version"], []).append(r["csc"])
    for version, cscs in groups.items():
        shown = ", ".join(cscs[:8]) + (" …" if len(cscs) > 8 else "")
        print(f"  {version:34s} {len(cscs):3d} region(s)  {shown}")
    if failed:
        print(f"  {len(failed)} region(s) did not answer:")
        for r in failed:
            print(f"    {r['csc']:6s} {r['error']}")


def cmd_history(args):
    """Samsung's own build history for model/region, newest first."""
    rows = version_history(args.model, args.region)
    if args.json:
        print(json.dumps(rows, indent=1))
        return
    print(f"  history {args.model}/{args.region} ({len(rows)} build(s))")
    for r in rows:
        print(f"  {r['version']:34s} {r['os']}")


def cmd_compare(args):
    """Compare the latest build of two CSCs part by part."""
    res = compare_regions(args.model, args.region, args.other)
    print(f"  {res['model']}  {res['a']['csc']} vs {res['b']['csc']}")
    print(f"  latest {res['a']['csc']:6s} {res['a']['version']}")
    print(f"  latest {res['b']['csc']:6s} {res['b']['version']}")
    for d in res["diff"]:
        mark = "same" if d["same"] else "DIFF"
        print(f"  {d['part']:5s} {mark}  {d['a']:24s} {d['b']}")


def cmd_verify(args):
    """Verify a downloaded file: SHA256 + the Samsung .tar.md5 trailer."""
    path = args.file
    if not os.path.exists(path):
        sys.exit("not found: " + path)
    print("sha256      :", sha256_file(path))
    if path.endswith(".tar.md5") or path.endswith(".tar"):
        ok = _verify_tar_md5(path)
        print("tar.md5     :", "OK" if ok else "FAIL (trailer mismatch)")
        if not ok:
            sys.exit(1)


# ---------------------------------------------------------------- FWAtlas
# Second, read-only source: the FWAtlas collection on archive.org mirrors
# complete Samsung FUS sets (community uploads of Samsung's own four-file
# bundles, one ZIP per region) with a size and MD5 published per file.
# Nothing in this section authenticates, posts, or contacts Samsung.


def _archive_progress(done: int, total: int) -> None:
    """Byte-progress line for archive.org downloads — archive.org reports no
    transfer rate, so only bytes and percent are shown."""
    pct = done * 100 / total if total else 0
    bar = "#" * int(pct // 2) + "-" * (50 - int(pct // 2))
    sys.stderr.write(f"\r[{bar}] {pct:5.1f}%  {_human(done)}/{_human(total)}"
                     "   ")
    sys.stderr.flush()


def _archive_item(model: str, build: str = ""):
    """The FWAtlas item for `build` (or the newest one) plus every item.

    Raises LookupError with the available builds so the CLI can answer
    "which build did you mean" instead of a traceback."""
    items = fwarchive.list_items(model)
    if not items:
        raise LookupError(f"no FWAtlas items for {model} on archive.org")
    if not build:
        return items[0], items
    want = build.strip().upper()
    for item in items:
        if want in (item.build.upper(), item.identifier.upper()):
            return item, items
    raise LookupError(f"no FWAtlas build {build} for {model} — available: "
                      + ", ".join(i.build for i in items))


def _archive_pick_file(files, want: str, item):
    """One file of an item: exact name, unique substring, or the only file."""
    if want:
        key = want.strip()
        exact = [f for f in files if f.name == key]
        if exact:
            return exact[0]
        hits = [f for f in files if key.lower() in f.name.lower()]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise LookupError(f"no file matching {want!r} in {item.build} — "
                              "available: " + ", ".join(f.name for f in files))
        raise LookupError(f"{want!r} matches {len(hits)} files in "
                          f"{item.build} — be more specific: "
                          + ", ".join(f.name for f in hits))
    if len(files) == 1:
        return files[0]
    raise LookupError(f"{item.build} holds {len(files)} files — choose one "
                      "with --file: " + ", ".join(f.name for f in files))


def cmd_archive_list(args):
    """Builds FWAtlas holds for a model: build, date, file count, total size."""
    items = fwarchive.list_items(args.model)
    if not items:
        print(f"  (no FWAtlas items for {args.model})")
        return
    print(f"{len(items)} FWAtlas item(s) for {args.model}:")
    for item in items:
        files = fwarchive.list_files(item.identifier)
        total = sum(f.size for f in files)
        print(f"  {item.build:14s} {(item.public_date or '')[:10]:10s}  "
              f"{len(files)} file(s)  {_human(total):>9s}  {item.identifier}")


def cmd_archive_files(args):
    """File table for one build: name, size, CSC and the published MD5."""
    item, _items = _archive_item(args.model, args.build)
    files = fwarchive.list_files(item.identifier)
    if getattr(args, "match", ""):
        files = [f for f in files if fnmatch.fnmatch(f.name, args.match)]
        if not files:
            print(f"  no file matches {args.match!r}", file=sys.stderr)
            sys.exit(1)
    print(f"{len(files)} file(s) in {item.identifier} ({item.build}, "
          f"{(item.public_date or '')[:10]}):")
    print(f"  {'name':54s} {'size':>9s}   csc   md5")
    for f in files:
        print(f"  {f.name:54s} {f.human:>9s}   {f.csc or '---':3s}   "
              f"{f.md5 or 'not published'}")


def _archive_fetch_one(item, f, out_dir: str) -> list:
    """Download + verify one archive file; returns the problems found."""
    print(f"file         : {f.name}")
    print(f"csc          : {f.csc or '---'}")
    print(f"size         : {f.human} ({f.size} B)")
    print(f"md5 (source) : {f.md5 or 'not published'}")
    sys.stderr.write("downloading from archive.org — resumable …\n")
    dest = fwarchive.download(
        item.identifier, f.name, out_dir,
        expected_md5=f.md5, expected_size=f.size,
        progress=_archive_progress)
    sys.stderr.write("\n")
    checks = ["size"] + (["md5"] if f.md5 else [])
    print(f"saved        : {dest}")
    print(f"verified     : {' + '.join(checks)} match the published values")
    lines = []
    _ok, problems = verify_manifest(dest, log=lines.append)
    for line in lines:
        print(f"file         : {line}")
    for problem in problems:
        print(f"verify       : {problem}", file=sys.stderr)
    return problems


def cmd_archive_get(args):
    """Download one file (or every file matching a glob) and verify it."""
    item, _items = _archive_item(args.model, args.build)
    files = fwarchive.list_files(item.identifier)
    match = getattr(args, "match", "")
    if match and args.file:
        print("use either --file or --match, not both", file=sys.stderr)
        sys.exit(2)
    if match:
        chosen = [f for f in files if fnmatch.fnmatch(f.name, match)]
        if not chosen:
            print(f"no file matches {match!r} in {item.build} — available: "
                  + ", ".join(f.name for f in files), file=sys.stderr)
            sys.exit(1)
    else:
        chosen = [_archive_pick_file(files, args.file, item)]
    print(f"model        : {args.model}")
    print(f"build        : {item.build}  ({item.identifier})")
    print(f"files        : {len(chosen)} selected")
    print(f"out dir      : {os.path.abspath(args.out_dir)}")
    failures = []
    for f in chosen:
        problems = _archive_fetch_one(item, f, args.out_dir)
        if problems:
            failures.append((f.name, problems))
    if failures:
        for name, problems in failures:
            print(f"FAILED       : {name}: {'; '.join(problems)}",
                  file=sys.stderr)
        sys.exit(1)
    if len(chosen) > 1:
        print(f"done         : {len(chosen)} file(s) downloaded and verified")
    print("note         : FWAtlas is a community mirror of Samsung's own "
          "set; the MD5 is archive.org's published value.")


def cmd_archive(args):
    """FWAtlas verbs: list builds, list one build's files, download one file."""
    verb = getattr(args, "archive_cmd", None)
    if verb not in ("list", "files", "get"):
        sys.exit("archive: pick a verb —\n"
                 "  archive list  -m SM-F956B\n"
                 "  archive files -m SM-F956B [-b BUILD]\n"
                 "  archive get   -m SM-F956B -b BUILD [--file NAME] -o DIR")
    try:
        {"list": cmd_archive_list, "files": cmd_archive_files,
         "get": cmd_archive_get}[verb](args)
    except (LookupError, ValueError) as exc:
        sys.exit(f"archive: {exc}")
    except requests.RequestException as exc:
        sys.exit(f"archive: archive.org request failed — {exc}")


def cmd_scan(args):
    """Look inside a remote firmware archive without downloading the whole thing.

    Walks the ZIP central directory (ZIP64 aware), then streams the chosen
    member through its decompressor and reads only tar headers, stopping at
    --max-bytes. Reports every member seen plus anything that looks like an
    EDL firehose programmer, so a build can be checked before pulling 25 GB.
    """
    import json as _json
    import requests
    import fwtarscan

    session = requests.Session()
    session.headers.update({"User-Agent": "Orbit/3.0"})

    if args.encrypted:
        import fwstream
        if args.key:
            key = bytes.fromhex(args.key)
        elif args.key_md5:
            key = fwstream.key_from_md5(args.key_md5)
        else:
            raise SystemExit("--encrypted needs --key <hex> or --key-md5 <string>")
        if len(key) not in (16, 24, 32):
            raise SystemExit("key must be 16/24/32 bytes")
        blob = fwstream.PrefetchReader(fwstream.RemoteBlob(session, args.url))
        if args.out:
            print(f"stream-decrypting {args.url} ({blob.size:,} B) -> {args.out}")
            n = fwstream.decrypt_to_file(blob, key, args.out)
            print(f"done: {n:,} bytes written")
            return
        report = fwtarscan.scan_encrypted_tar(session, args.url, key,
                                              max_bytes=args.max_bytes)
    else:
        report = fwtarscan.scan_zip(session, args.url, member_prefix=args.member,
                                    max_bytes=args.max_bytes)
    if args.json:
        print(_json.dumps({k: v for k, v in report.items() if k != "members"},
                          indent=2))
        return
    print(fwtarscan.format_report(report))
    hits = [c for s in report["scans"] for c in s.get("candidates", [])]
    print()
    if hits:
        print(f"{len(hits)} candidate(s) — check each PK hash before use:")
        for c in hits:
            print(f"  {c['name']}")
    else:
        print("no firehose/programmer-looking members in the scanned range")


def main():
    ap = argparse.ArgumentParser(
        prog="orbit",
        description="Orbit — Samsung firmware, straight from Samsung's FUS "
                    "servers. No login, no throttling, full speed.")
    ap.add_argument("-m", "--model", default="SM-F956B",
                    help="device model (default SM-F956B)")
    ap.add_argument("-r", "--region", default="XSA",
                    help="CSC/region code (default XSA)")
    ap.add_argument("--serial", default="",
                    help="device serial (enables factory channel)")
    ap.add_argument("--imei", default="",
                    help="device IMEI (enables factory channel)")
    ap.add_argument("--nature", default=None,
                    help="BINARY_NATURE override (2 = factory/test channel "
                         "for beta-enrolled devices)")
    ap.add_argument("--proxy", default="",
                    help="egress proxy URL (http(s):// or socks5://); "
                         "ORBIT_PROXY does the same, ORBIT_EGRESS takes a "
                         "comma list or a file for rotation")
    ap.add_argument("--route", default="", choices=("",) + ROUTE_MODES,
                    help="metadata route: auto (direct FUS, site on a "
                         "throttle/401), direct (FUS only) or site (Orbit's "
                         "website endpoint); ORBIT_ROUTE does the same")
    ap.add_argument("--gui", action="store_true",
                    help="launch the desktop GUI")
    sub = ap.add_subparsers(dest="cmd")

    c = sub.add_parser("check", help="show firmware info for model/region")
    c.add_argument("-v", "--version", default="", help="specific version")

    sub.add_parser("csc", help="list CSC codes for the model")

    l = sub.add_parser("list", help="list available firmware versions")
    l.add_argument("-v", "--version", default="", help=argparse.SUPPRESS)

    ct = sub.add_parser("catalogue", help="browse all released builds (SamFrew)")
    ct.add_argument("--refresh", action="store_true", help="ignore cache")

    sw = sub.add_parser("sweep",
                        help="newest build for every CSC of a model")
    sw.add_argument("--workers", type=int, default=8,
                    help="parallel FOTA queries (default 8)")

    hi = sub.add_parser("history",
                        help="Samsung's build history for model/region")
    hi.add_argument("--json", action="store_true", help="machine-readable output")

    cmp_ = sub.add_parser("compare",
                          help="compare the latest build of two CSCs")
    cmp_.add_argument("other", help="second CSC (first is --region)")

    d = sub.add_parser("download",
                       help="download + decrypt + extract firmware parts")
    d.add_argument("-v", "--version", default="", help="4-part version")
    d.add_argument("-o", "--out-dir", required=True, help="output directory")
    d.add_argument("--parts", default="ALL",
                   help="BL,AP,CP,CSC,HOME_CSC comma list or ALL")
    d.add_argument("--keep", action="store_true",
                   help="keep .enc4 and .zip artifacts")

    d = sub.add_parser("decrypt", help="decrypt a local .enc4/.enc2")
    d.add_argument("-V", "--enc-ver", type=int, choices=[2, 4], default=4)
    d.add_argument("-i", "--in-file", required=True)
    d.add_argument("-o", "--out-file", required=True)
    d.add_argument("--fw-ver", default="", help="v4: LATEST_FW_VERSION value")
    d.add_argument("--logic-val", default="", help="v4: LOGIC_VALUE_FACTORY")

    v = sub.add_parser("verify", help="verify a file (sha256 + tar.md5)")
    v.add_argument("file")

    ar = sub.add_parser("archive",
                        help="browse community mirrors (FWAtlas on archive.org)")
    ar.add_argument("-m", "--model", default=argparse.SUPPRESS,
                    help="device model (default: the top-level -m)")
    ar_sub = ar.add_subparsers(dest="archive_cmd")
    al = ar_sub.add_parser("list", help="builds available for a model")
    al.add_argument("-m", "--model", default=argparse.SUPPRESS,
                    help="device model (default: the top-level -m)")
    af = ar_sub.add_parser("files",
                           help="files in one build (name/size/csc/md5)")
    af.add_argument("-m", "--model", default=argparse.SUPPRESS,
                    help="device model (default: the top-level -m)")
    af.add_argument("-b", "--build", default="",
                    help="build string (default: the newest)")
    af.add_argument("--match", default="",
                    help="only files matching this glob (e.g. 'AP*')")
    ag = ar_sub.add_parser("get", help="download + verify one file")
    ag.add_argument("-m", "--model", default=argparse.SUPPRESS,
                    help="device model (default: the top-level -m)")
    ag.add_argument("-b", "--build", default="",
                    help="build string (default: the newest)")
    ag.add_argument("--file", default="",
                    help="file name (default: the only file in the build)")
    ag.add_argument("--match", default="",
                    help="download every file matching this glob (e.g. 'BL*')")
    ag.add_argument("-o", "--out-dir", required=True, help="output directory")

    sc = sub.add_parser("scan",
                        help="look inside a mirror archive without downloading it "
                             "(tar members + EDL loader candidates)")
    sc.add_argument("url", help="direct URL of a firmware .zip")
    sc.add_argument("--member", default="AP_",
                    help="zip member prefix to scan (default AP_; '' = all)")
    sc.add_argument("--max-bytes", type=int, default=512 * 1024 * 1024,
                    help="stop after this many decompressed bytes (default 512 MiB)")
    sc.add_argument("--json", action="store_true", help="machine-readable output")
    sc.add_argument("--encrypted", action="store_true",
                    help="URL is an AES-ECB FUS payload (.enc2/.enc4), not a zip")
    sc.add_argument("--key", default="",
                    help="hex AES key (32 hex chars) for --encrypted")
    sc.add_argument("--key-md5", default="", dest="key_md5",
                    help="derive the AES key as MD5 of this protocol string")
    sc.add_argument("--out", default="",
                    help="with --encrypted: decrypt-stream to this file instead of scanning")

    args = ap.parse_args()
    if args.gui:
        import os, shutil
        exe = shutil.which("orbit-qt-gui") or "/usr/bin/orbit-qt-gui"
        if not os.path.isfile(exe):
            raise SystemExit("orbit-qt-gui is not installed; run Orbit from the app menu")
        os.execv(exe, [exe])
    
    if hasattr(args, "parts"):
        args.parts = [p.strip().upper() for p in args.parts.split(",")]
    if args.cmd == "check":
        cmd_check(args)
    elif args.cmd == "csc":
        cmd_csc(args)
    elif args.cmd == "list":
        cmd_list(args)
    elif args.cmd == "catalogue":
        cmd_catalogue(args)
    elif args.cmd == "sweep":
        cmd_sweep(args)
    elif args.cmd == "history":
        cmd_history(args)
    elif args.cmd == "compare":
        cmd_compare(args)
    elif args.cmd == "download":
        cmd_download(args)
    elif args.cmd == "decrypt":
        cmd_decrypt(args)
    elif args.cmd == "verify":
        cmd_verify(args)
    elif args.cmd == "archive":
        cmd_archive(args)
    elif args.cmd == "scan":
        cmd_scan(args)


if __name__ == "__main__":
    main()

