# SPDX-License-Identifier: GPL-3.0-or-later
# fwstream — random-access, streaming decryption of Samsung FUS firmware files.
#
# Samsung's FUS payloads (.enc2/.enc4) are AES-ECB encrypted in *independent
# 4096-byte blocks*, with PKCS#7 padding on the final block only. ECB has no
# chaining, so any 4096-aligned block can be decrypted on its own — which means
# a remote file can be decrypted lazily over HTTP Range instead of being pulled
# in full first. That is what lets `orbit scan` look inside an encrypted FUS
# binary without downloading 25 GB.
#
# Read-only: HTTP GET/Range only.

from __future__ import annotations

import hashlib
import random
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator, Optional

from Cryptodome.Cipher import AES

BLOCK = 4096            # Samsung encrypts in 4096-byte, independently-keyed blocks
DEFAULT_UA = "Orbit/3.0 fwstream"


def _pkcs7_unpad(data: bytes) -> bytes:
    """Strict PKCS#7 strip: length 1..16, uniform bytes, nothing else.

    Same rule as fusclient._pkcs7_unpad (the two modules mirror each other to
    stay import-cycle free); invalid padding is a hard error, never silent
    truncation.
    """
    if not data:
        raise ValueError("empty final block")
    pad = data[-1]
    if pad < 1 or pad > 16 or pad > len(data):
        raise ValueError(f"invalid PKCS#7 padding length {pad}")
    if data[-pad:] != bytes([pad]) * pad:
        raise ValueError("PKCS#7 padding bytes are not uniform")
    return data[:-pad]


def pkcs7_unpad(data: bytes) -> bytes:
    """Public alias (same padding rule Orbit already uses)."""
    return _pkcs7_unpad(data)


def key_from_md5(text: str) -> bytes:
    """v2 and v4 both derive the AES-128 key as MD5 of a protocol string."""
    return hashlib.md5(text.encode()).digest()


class RemoteBlob:
    """A remote file read by HTTP Range, with an optional local-size override."""

    def __init__(self, session, url: str, size: Optional[int] = None,
                 timeout: int = 120):
        self.session = session
        self.url = url
        self.timeout = timeout
        if size is None:
            r = session.head(url, timeout=60, allow_redirects=True)
            if r.status_code >= 400 or "Content-Length" not in r.headers:
                raise RuntimeError(f"cannot size {url}: HTTP {r.status_code}")
            size = int(r.headers["Content-Length"])
        if size % 16 != 0:
            raise ValueError("encrypted size must be a multiple of 16")
        self.size = size

    def read(self, offset: int, length: int) -> bytes:
        if length <= 0:
            return b""
        end = min(offset + length, self.size) - 1
        if end < offset:
            return b""
        r = self.session.get(self.url, headers={"Range": f"bytes={offset}-{end}"},
                             timeout=self.timeout, allow_redirects=True)
        if r.status_code not in (200, 206):
            raise RuntimeError(f"range request failed: HTTP {r.status_code}")
        return r.content


class PrefetchReader:
    """Ordered multi-range prefetch over a RemoteBlob.

    Same read(offset, length) contract as RemoteBlob, but the bytes are
    fetched by WORKERS threads in fixed-size ranges ahead of the consumer,
    so the AES loop stays sequential while up to eight HTTP ranges are in
    flight. Ranges materialise in order and stay buffered until consumed,
    so a slow consumer never re-fetches a range. Failed ranges retry with
    capped exponential backoff and full jitter (transient HTTP codes and
    connection errors only), and the bytes returned are identical to a
    sequential read, so every downstream verification is unchanged.
    """

    def __init__(self, blob: RemoteBlob, workers: int = 8, chunk: int = 1 << 20,
                 depth: int = 16, retries: int = 5):
        if chunk % BLOCK:
            raise ValueError("chunk must be a multiple of 4096")
        self.blob = blob
        self.chunk = chunk
        self.retries = retries
        self.depth = max(depth, workers)
        self.pool = ThreadPoolExecutor(max_workers=workers,
                                      thread_name_prefix="fus-prefetch")
        self._futures: "OrderedDict[int, object]" = OrderedDict()
        self._buf: "OrderedDict[int, bytes]" = OrderedDict()
        self._next = 0

    def _fetch(self, idx: int) -> bytes:
        start = idx * self.chunk
        end = min(start + self.chunk, self.blob.size)
        last: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                data = self.blob.read(start, end - start)
                if len(data) != end - start:
                    raise IOError("short range at %d: %d of %d"
                                  % (start, len(data), end - start))
                return data
            except Exception as exc:  # noqa: BLE001
                last = exc
                msg = str(exc)
                fatal = any(("HTTP %d" % code) in msg
                            for code in (400, 401, 403, 404, 410, 416))
                if fatal or attempt >= self.retries:
                    break
                cap = 60.0
                time.sleep(random.uniform(0, min(cap, 0.5 * (2 ** attempt))))
        raise RuntimeError("range %d failed after retries: %s" % (idx, last))

    def _schedule(self) -> None:
        while (len(self._futures) < self.depth
               and self._next * self.chunk < self.blob.size):
            self._futures[self._next] = self.pool.submit(self._fetch, self._next)
            self._next += 1

    def _materialize(self, upto: int) -> None:
        self._schedule()
        for idx in list(self._futures.keys()):
            if idx > upto:
                break
            fut = self._futures.pop(idx)
            self._buf[idx] = fut.result()
            self._schedule()
        if upto not in self._buf:
            self._buf[upto] = self._fetch(upto)

    def read(self, offset: int, length: int) -> bytes:
        if length <= 0:
            return b""
        end = min(offset + length, self.blob.size)
        if end <= offset:
            return b""
        first = offset // self.chunk
        last = (end - 1) // self.chunk
        self._materialize(last)
        parts = []
        for idx in range(first, last + 1):
            data = self._buf.get(idx)
            if data is None:  # consumed earlier: fetch this one directly
                data = self._fetch(idx)
            s = max(offset, idx * self.chunk) - idx * self.chunk
            e = min(end, (idx + 1) * self.chunk) - idx * self.chunk
            parts.append(data[s:e])
        for idx in list(self._buf.keys()):
            if (idx + 1) * self.chunk <= end:
                del self._buf[idx]
            else:
                break
        return b"".join(parts)

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


def iter_decrypted(blob: RemoteBlob, key: bytes, start: int = 0,
                   length: Optional[int] = None,
                   chunk: int = BLOCK) -> Iterator[bytes]:
    """Yield plaintext from an encrypted remote blob, lazily.

    Only whole BLOCK-sized encrypted units are fetched; the final partial unit
    (padding) is unwrapped when the requested range reaches EOF.
    """
    if start % BLOCK:
        raise ValueError("start must be a multiple of 4096")
    if chunk % BLOCK:
        raise ValueError("chunk must be a multiple of 4096")
    cipher = AES.new(key, AES.MODE_ECB)
    remaining = blob.size - start if length is None else min(length, blob.size - start)
    pos = start
    while remaining > 0:
        want = min(chunk, remaining)
        # fetch in BLOCK units so each ECB unit is complete
        fetch = min(blob.size - pos, ((want + BLOCK - 1) // BLOCK) * BLOCK)
        data = blob.read(pos, fetch)
        if len(data) != fetch:
            raise EOFError(f"short read at {pos}: got {len(data)} of {fetch}")
        plain = b"".join(cipher.decrypt(data[i:i + BLOCK])
                         for i in range(0, len(data), BLOCK))
        at_eof = pos + fetch >= blob.size
        out = _pkcs7_unpad(plain) if at_eof else plain
        out = out[:want]
        if out:
            yield out
        pos += len(data)
        remaining -= len(out)


def decrypt_to_file(blob: RemoteBlob, key: bytes, path: str,
                    chunk: int = 1 << 20, on_progress=None) -> int:
    """Stream-decrypt a remote blob to a local file; returns bytes written."""
    written = 0
    with open(path, "wb") as fh:
        for part in iter_decrypted(blob, key, chunk=chunk):
            fh.write(part)
            written += len(part)
            if on_progress:
                on_progress(written, blob.size)
    return written


def local_key_for(fw_ver: str = "", logic_val: str = "",
                  region: str = "", model: str = "", version: str = "") -> bytes:
    """Derive the AES key the same way fusclient does, for convenience."""
    if fw_ver and logic_val:
        # fusclient.logic_check produces the v4 derivation string; callers that
        # already have it can use key_from_md5 directly.
        raise ValueError("pass the v4 derivation string via key_from_md5()")
    if region and model and version:
        return key_from_md5(f"{region}:{model}:{version}")
    raise ValueError("need (region, model, version) or an explicit key")
