# SPDX-License-Identifier: GPL-3.0-or-later
# fwtarscan — look inside huge Samsung firmware archives without downloading them.
#
# A Samsung firmware "zip" from a mirror holds multi-GB tar.md5 members. The
# interesting question for EDL work is "does this build ship a firehose
# programmer, and what PK hash is it signed for?" — you do not want to pull
# 25 GB to answer that.
#
# This module walks a remote ZIP's central directory (ZIP64 included), then
# streams the requested member through its decompressor and walks *tar headers*
# only, stopping at a caller-supplied byte cap. Small members are listed
# exactly; large ones are skipped by seeking over their data in the stream.
#
# Two honest limitations, both measured on real mirrors:
#   * deflate is not seekable, so a capped scan reports only what it reached;
#   * Samsung's own FUS serves AES-encrypted .enc4/.enc2 blobs, which must be
#     decrypted (fusclient.decrypt) before any tar exists.
#
# Read-only: only HTTP GET/Range calls, no writes, nothing sent to the device.

from __future__ import annotations

import struct
import time
import zlib
from typing import Iterable, Iterator, Optional

DEFAULT_UA = "Orbit/3.0 fwtarscan"
ZIP_LOCAL = b"PK\x03\x04"

# Names that would indicate a programmer/flashing payload inside a tar.
CANDIDATE_NEEDLES = ("firehose", "fhprg", "prog_", "programmer", "loader",
                     "rawprogram", "patch.xml", "_loader_bit")


class ScanError(RuntimeError):
    pass


def _fetch(session, url: str, start: int, end: int, timeout: int = 120,
           tries: int = 6, chunk_size: int = 1 << 20, on_progress=None) -> bytes:
    """Range GET with adaptive chunking and per-chunk retry.

    Mirrors throttle aggressively on large archives (archive.org answers HTTP
    500 after a few hundred MB). Reading in bounded chunks with backoff turns a
    hard failure into a slow success, and the chunk size halves on each 5xx so
    a stubborn mirror can still be drained.
    """
    headers_base = {}
    out = []
    pos = start
    cs = max(64 * 1024, min(chunk_size, 8 << 20))
    while pos <= end:
        stop = min(pos + cs - 1, end)
        last = None
        for attempt in range(tries):
            try:
                r = session.get(url, headers={**headers_base,
                                             "Range": f"bytes={pos}-{stop}"},
                                timeout=timeout, allow_redirects=True)
            except Exception as exc:                    # network hiccup
                last = str(exc)
            else:
                if r.status_code in (200, 206):
                    out.append(r.content)
                    if on_progress:
                        on_progress(pos + len(r.content) - start, end - start + 1)
                    pos = stop + 1
                    break
                last = f"HTTP {r.status_code}"
                if r.status_code < 500:
                    raise ScanError(f"range request failed: {last}")
                cs = max(64 * 1024, cs // 2)            # shrink and retry
            time.sleep(min(8.0, 0.5 * (attempt + 1) ** 2))
        else:
            raise ScanError(f"range request failed at offset {pos}: {last}")
    return b"".join(out)


def _remote_size(session, url: str, timeout: int = 60) -> int:
    r = session.head(url, timeout=timeout, allow_redirects=True)
    if r.status_code >= 400 or "Content-Length" not in r.headers:
        raise ScanError(f"cannot size {url}: HTTP {r.status_code}")
    return int(r.headers["Content-Length"])


def _find_eocd(session, url: str, size: int) -> tuple[int, int]:
    """Return (cd_offset, cd_size), transparently handling ZIP64."""
    limit = 66_000
    tail_start = max(0, size - limit)
    tail = _fetch(session, url, tail_start, size - 1)
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        raise ScanError("no end-of-central-directory record (not a zip?)")
    cd_size32, cd_off32 = struct.unpack("<II", tail[i + 12:i + 20])

    if cd_off32 != 0xFFFFFFFF and cd_size32 != 0xFFFFFFFF:
        return cd_off32, cd_size32

    # ZIP64: the locator sits immediately before the EOCD.
    j = tail.rfind(b"PK\x06\x07", 0, i)
    if j < 0:
        raise ScanError("ZIP64 locator missing")
    (z64_off,) = struct.unpack("<Q", tail[j + 8:j + 16])
    rec = _fetch(session, url, z64_off, z64_off + 55)
    if rec[:4] != b"PK\x06\x06":
        raise ScanError("bad ZIP64 end-of-central-directory")
    cd_size, cd_off = struct.unpack("<QQ", rec[40:56])
    return cd_off, cd_size


def parse_central_directory(buf: bytes) -> list[dict]:
    out: list[dict] = []
    i = 0
    while i + 46 <= len(buf) and buf[i:i + 4] == b"PK\x01\x02":
        (method,) = struct.unpack("<H", buf[i + 10:i + 12])
        csize, usize = struct.unpack("<II", buf[i + 20:i + 28])
        nlen, elen, clen = struct.unpack("<HHH", buf[i + 28:i + 34])
        (lho,) = struct.unpack("<I", buf[i + 42:i + 46])
        name = buf[i + 46:i + 46 + nlen].decode("utf-8", "replace")
        extra = buf[i + 46 + nlen:i + 46 + nlen + elen]
        # ZIP64 extra field (0x0001) carries the real sizes when the 32-bit
        # fields are saturated.
        if 0xFFFFFFFF in (csize, usize, lho):
            csize, usize, lho = _apply_zip64_extra(extra, csize, usize, lho)
        out.append({"name": name, "method": method, "csize": csize,
                    "usize": usize, "lho": lho})
        i += 46 + nlen + elen + clen
    return out


def _apply_zip64_extra(extra: bytes, csize: int, usize: int, lho: int):
    p = 0
    while p + 4 <= len(extra):
        tag, ln = struct.unpack("<HH", extra[p:p + 4])
        body = extra[p + 4:p + 4 + ln]
        if tag == 0x0001:
            q = 0
            vals = []
            while q + 8 <= len(body) and len(vals) < 3:
                vals.append(struct.unpack("<Q", body[q:q + 8])[0])
                q += 8
            it = iter(vals)
            if usize == 0xFFFFFFFF:
                usize = next(it, usize)
            if csize == 0xFFFFFFFF:
                csize = next(it, csize)
            if lho == 0xFFFFFFFF:
                lho = next(it, lho)
            break
        p += 4 + ln
    return csize, usize, lho


def list_members(session, url: str) -> list[dict]:
    size = _remote_size(session, url)
    cd_off, cd_size = _find_eocd(session, url, size)
    return parse_central_directory(_fetch(session, url, cd_off, cd_off + cd_size - 1))


def stream_member(session, url: str, entry: dict, timeout: int = 120) -> Iterator[bytes]:
    """Yield the *decompressed* bytes of one zip member, as a stream."""
    hdr = _fetch(session, url, entry["lho"], entry["lho"] + 29)
    if hdr[:4] != ZIP_LOCAL:
        raise ScanError(f"bad local header for {entry['name']}")
    nlen, elen = struct.unpack("<HH", hdr[26:30])
    pos = entry["lho"] + 30 + nlen + elen
    remaining = entry["csize"]

    inflate = zlib.decompressobj(-15) if entry["method"] == 8 else None
    while remaining > 0:
        chunk = min(65536, remaining)
        block = _fetch(session, url, pos, pos + chunk - 1, timeout=timeout)
        pos += len(block)
        remaining -= len(block)
        if inflate is None:
            yield block
        else:
            try:
                out = inflate.decompress(block)
            except zlib.error as exc:              # pragma: no cover - corrupt data
                raise ScanError(f"inflate failed: {exc}") from exc
            if out:
                yield out


class _ByteStream:
    """Pull exact byte counts out of an iterator of chunks."""

    def __init__(self, chunks: Iterable[bytes]):
        self._it = iter(chunks)
        self._buf = b""
        self.consumed = 0

    def read(self, n: int) -> bytes:
        while len(self._buf) < n:
            try:
                self._buf += next(self._it)
            except StopIteration:
                break
        out, self._buf = self._buf[:n], self._buf[n:]
        self.consumed += len(out)
        return out

    def skip(self, n: int) -> int:
        """Discard n bytes, counting them; returns how many were available."""
        skipped = 0
        while skipped < n:
            need = min(65536, n - skipped)
            got = self.read(need)
            if not got:
                break
            skipped += len(got)
        return skipped


def _octal(field: bytes) -> int:
    field = field.rstrip(b"\0 ").strip()
    if not field:
        return 0
    try:
        return int(field, 8)
    except ValueError:
        return 0


def iter_tar_members(chunks: Iterable[bytes], max_bytes: int,
                     ) -> Iterator[tuple[str, int]]:
    """Yield (name, size) for each tar member, stopping after max_bytes of stream."""
    stream = _ByteStream(chunks)
    while stream.consumed < max_bytes:
        block = stream.read(512)
        if len(block) < 512 or block == b"\0" * 512:
            return
        raw = block[:100].split(b"\0", 1)[0]
        name = raw.decode("utf-8", "replace")
        size = _octal(block[124:136])
        yield name, size
        if stream.consumed >= max_bytes:
            return
        stream.skip(((size + 511) // 512) * 512)


def _is_candidate(name: str, needles: Iterable[str]) -> bool:
    low = name.lower()
    return any(n in low for n in needles)


def scan_zip(session, url: str, member_prefix: str = "AP_",
             max_bytes: int = 512 * 1024 * 1024,
             needles: Optional[Iterable[str]] = None,
             timeout: int = 120) -> dict:
    """Scan one firmware member (default: the AP tar) and report what was seen."""
    needles = tuple(needles) if needles else CANDIDATE_NEEDLES
    entries = list_members(session, url)
    wanted = [e for e in entries
              if not member_prefix or e["name"].upper().startswith(member_prefix.upper())]
    report = {"url": url, "members": entries, "scans": []}
    for entry in wanted:
        seen: list[dict] = []
        candidates: list[dict] = []
        try:
            for name, size in iter_tar_members(stream_member(session, url, entry, timeout),
                                               max_bytes):
                rec = {"name": name, "size": size}
                seen.append(rec)
                if _is_candidate(name, needles):
                    candidates.append(rec)
        except ScanError as exc:
            report["scans"].append({"member": entry["name"], "error": str(exc),
                                    "seen": seen, "candidates": candidates})
            continue
        report["scans"].append({"member": entry["name"], "error": None,
                                "seen": seen, "candidates": candidates,
                                "capped": len(seen) > 0})
    return report


def format_report(report: dict, limit: int = 40) -> str:
    lines = [f"archive: {report['url']}"]
    for e in report.get("members", []):
        lines.append(f"  member {e['usize']:>14,}  {e['name']}")
    for scan in report.get("scans", []):
        lines.append("")
        lines.append(f"== {scan['member']}")
        if scan.get("error"):
            lines.append(f"   stopped: {scan['error']}")
        for m in scan.get("seen", [])[:limit]:
            lines.append(f"   {m['size']:>14,}  {m['name']}")
        if len(scan.get("seen", [])) > limit:
            lines.append(f"   ... {len(scan['seen']) - limit} more")
        cands = scan.get("candidates", [])
        lines.append("   candidates: " + (", ".join(c["name"] for c in cands) if cands else "none"))
    return "\n".join(lines)


def scan_encrypted_tar(session, url: str, key: bytes,
                       max_bytes: int = 512 * 1024 * 1024,
                       needles: Optional[Iterable[str]] = None,
                       timeout: int = 120) -> dict:
    """Walk tar headers inside an AES-ECB encrypted FUS payload (.enc2/.enc4).

    Samsung encrypts in independent 4096-byte blocks, so the stream can be
    decrypted lazily over HTTP Range — no full download required.
    """
    import fwstream

    needles = tuple(needles) if needles else CANDIDATE_NEEDLES
    blob = fwstream.PrefetchReader(fwstream.RemoteBlob(session, url, timeout=timeout))
    seen: list[dict] = []
    candidates: list[dict] = []
    error = None
    try:
        chunks = fwstream.iter_decrypted(blob, key, chunk=1 << 20)
        for name, size in iter_tar_members(chunks, max_bytes):
            rec = {"name": name, "size": size}
            seen.append(rec)
            if _is_candidate(name, needles):
                candidates.append(rec)
    except (ScanError, EOFError, ValueError) as exc:
        error = str(exc)
    return {"url": url, "encrypted": True, "size": blob.size,
            "scans": [{"member": "(direct tar)", "error": error,
                       "seen": seen, "candidates": candidates}]}
