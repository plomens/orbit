# SPDX-License-Identifier: GPL-3.0-or-later
# fastdl - multi-route parallel Range download scheduler
#
# Splits a remote file into fixed-size chunks, fetches them over several
# routes (CDN edges, proxies, mirrors) with a bounded retry budget and keeps
# a SHA-256 sidecar so an interrupted run resumes where it stopped.
# No external dependencies: a route is any callable returning an
# http-response-like object with iter_content().

"""Multi-route parallel downloader with a resumable SHA-256 sidecar.

The scheduler owns the target file, the chunk table and the worker pool;
the caller only supplies routes::

    Route("cdn-a", lambda off, ln: session.get(url, headers={
        "Range": f"bytes={off}-{off + ln - 1}"}, stream=True, timeout=60))

    dl = MultiRouteDownloader(path, size, [route_a, route_b], workers=8)
    dl.run()
    dl.finish()

A chunk is recorded only after its full length arrived; each attempt that
fails (HTTP 401/403/429/5xx, connection error, short or over-long read)
penalises the route exponentially and requeues the chunk on another route.
The sidecar (``path + ".fastdl.json"``) maps chunk index -> SHA-256 and is
written atomically, so a killed process resumes without trusting blind bytes.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, Optional

__all__ = ["Route", "MultiRouteDownloader", "DownloadCancelled"]

# Chunks between sidecar flushes: a crash loses at most this much bookkeeping
# (the bytes stay on disk and are re-downloaded, never trusted blindly).
SYNC_EVERY = 10
READ_SIZE = 64 << 10
PROGRESS_INTERVAL = 0.25

ProgressFn = Callable[[int, int, float], None]
LogFn = Callable[..., None]


class DownloadCancelled(Exception):
    """Raised internally when the cancel event fires; partial data is kept."""


class _ChunkFailure(RuntimeError):
    """One attempt at one chunk failed; the chunk is requeued elsewhere."""


def _status_of(exc: BaseException) -> Optional[int]:
    """Best-effort HTTP status carried by an exception (requests or custom)."""
    for obj in (exc, getattr(exc, "response", None)):
        code = getattr(obj, "status_code", None)
        if isinstance(code, int):
            return code
    return None


class Route:
    """One download path (CDN edge, proxy or mirror) with a health score.

    ``opener(offset, length)`` returns an http-response-like object whose
    ``iter_content(chunk_size)`` yields the bytes of [offset, offset+length);
    it raises on failure. ``weight`` > 1 makes the route preferred.

    ``penalty`` is multiplicative: every failure doubles it (quadruples for a
    throttle or 5xx), every success halves it down to 1.0. The scheduler picks
    the route with the lowest ``penalty / weight``.
    """

    FAILURE_FACTOR = 2.0
    THROTTLE_FACTOR = 4.0
    SUCCESS_DECAY = 0.5
    MIN_PENALTY = 1.0
    MAX_PENALTY = 1e9

    def __init__(self, name: str, opener: Callable[[int, int], Any],
                 weight: float = 1.0) -> None:
        if weight <= 0:
            raise ValueError("route weight must be > 0")
        self.name = name
        self.opener = opener
        self.weight = float(weight)
        self.bytes = 0
        self.failures = 0
        self.penalty = self.MIN_PENALTY
        self.last_error = ""
        self._lock = threading.Lock()

    def score(self) -> float:
        """Selection cost; the lowest score wins."""
        with self._lock:
            return self.penalty / self.weight

    def note_success(self, nbytes: int) -> None:
        """A chunk completed on this route: decay the penalty towards 1."""
        with self._lock:
            self.bytes += nbytes
            self.penalty = max(self.MIN_PENALTY,
                               self.penalty * self.SUCCESS_DECAY)

    def note_failure(self, reason: str = "", throttled: bool = False) -> None:
        """An attempt failed: grow the penalty exponentially."""
        with self._lock:
            self.failures += 1
            self.last_error = reason
            factor = (self.THROTTLE_FACTOR if throttled
                      else self.FAILURE_FACTOR)
            self.penalty = min(self.MAX_PENALTY, self.penalty * factor)

    def snapshot(self) -> Dict[str, Any]:
        """Thread-safe copy of the counters, for logs and tests."""
        with self._lock:
            return {"name": self.name, "bytes": self.bytes,
                    "failures": self.failures, "penalty": self.penalty,
                    "weight": self.weight, "last_error": self.last_error}

    def __repr__(self) -> str:
        snap = self.snapshot()
        return (f"Route({snap['name']!r}, penalty={snap['penalty']:.1f}, "
                f"bytes={snap['bytes']}, failures={snap['failures']})")


class MultiRouteDownloader:
    """Parallel, resumable, multi-route download of one file.

    ``routes`` is a non-empty list of :class:`Route`. ``pause`` and ``cancel``
    are threading.Event-compatible objects (anything with ``is_set()``);
    ``progress(done_bytes, total, rate_bytes_s)`` is throttled to ~4 Hz.
    ``sidecar`` defaults to ``path + ".fastdl.json"``.

    Call :meth:`run` to download and :meth:`finish` to verify that every chunk
    is present. ``verify_all`` re-hashes every recorded chunk on resume;
    otherwise a sample of up to eight is checked.
    """

    def __init__(self, path, total_size: int, routes,
                 chunk_size: int = 8 << 20, workers: int = 8,
                 sidecar: Optional[str] = None,
                 progress: Optional[ProgressFn] = None,
                 pause: Any = None, cancel: Any = None,
                 log: Optional[LogFn] = None,
                 verify_all: bool = False,
                 max_attempts: int = 12) -> None:
        if total_size < 0:
            raise ValueError("total_size must be >= 0")
        if chunk_size <= 0:
            raise ValueError("chunk_size must be > 0")
        routes = list(routes)
        if not routes:
            raise ValueError("at least one route is required")
        for route in routes:
            if not isinstance(route, Route):
                raise TypeError("routes must be Route instances")
        self.path = os.fspath(path)
        self.total_size = int(total_size)
        self.routes = routes
        self.chunk_size = int(chunk_size)
        self.workers = max(1, int(workers))
        self.sidecar = sidecar or (self.path + ".fastdl.json")
        self.verify_all = bool(verify_all)
        self.max_attempts = max(1, int(max_attempts))
        self.chunk_count = (
            (self.total_size + self.chunk_size - 1) // self.chunk_size)

        self._progress = progress
        self._pause = pause
        self._cancel = cancel
        self._log = log or (lambda *a, **k: None)

        self._done: Dict[int, str] = {}
        self._pending: Deque[int] = deque(range(self.chunk_count))
        self._attempts: Dict[int, int] = {}
        self._inflight = 0
        self._error: Optional[BaseException] = None
        self._cond = threading.Condition()
        self._sync_lock = threading.Lock()
        self._completed_since_sync = 0
        self._done_bytes = 0
        self._last_progress_at = 0.0
        self._last_progress_bytes = 0
        self._rate = 0.0
        self._fd: Optional[int] = None
        self._started = False

    # ------------------------------------------------------------- controls

    @staticmethod
    def _flag(event: Any) -> bool:
        if event is None:
            return False
        is_set = getattr(event, "is_set", None)
        if callable(is_set):
            return bool(is_set())
        return bool(event)

    def _cancelled(self) -> bool:
        return self._flag(self._cancel)

    def _paused(self) -> bool:
        return self._flag(self._pause)

    def _wait_unpaused(self) -> bool:
        """Block while paused; False when cancelled."""
        while self._paused():
            if self._cancelled():
                return False
            time.sleep(0.05)
        return not self._cancelled()

    # -------------------------------------------------------------- helpers

    def _chunk_len(self, index: int) -> int:
        offset = index * self.chunk_size
        return min(self.chunk_size, self.total_size - offset)

    @property
    def done_chunks(self) -> Dict[int, str]:
        """Copy of the completed chunk table (index -> sha256)."""
        with self._cond:
            return dict(self._done)

    @property
    def done_bytes(self) -> int:
        with self._cond:
            return self._done_bytes

    def _pick_route(self) -> Route:
        return min(self.routes, key=lambda route: route.score())

    def _open_target(self) -> None:
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        size = os.fstat(fd).st_size
        if size != self.total_size:
            if size:
                self._log(f"fastdl: resizing {self.path} {size} -> "
                          f"{self.total_size} bytes")
            os.ftruncate(fd, self.total_size)
        self._fd = fd

    def _load_sidecar(self) -> None:
        try:
            with open(self.sidecar, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            self._log(f"fastdl: ignoring unreadable sidecar ({exc})")
            return
        if not isinstance(data, dict):
            self._log("fastdl: ignoring sidecar with a non-object body")
            return
        try:
            size = int(data.get("size", -1))
            chunk_size = int(data.get("chunk_size", -1))
        except (TypeError, ValueError):
            self._log("fastdl: ignoring sidecar with bad size metadata")
            return
        if size != self.total_size or chunk_size != self.chunk_size:
            self._log(f"fastdl: sidecar is for size={size} chunk={chunk_size}; "
                      f"starting fresh")
            return
        done = data.get("done") or {}
        if not isinstance(done, dict):
            return
        for key, digest in done.items():
            try:
                index = int(key)
            except (TypeError, ValueError):
                continue
            if (0 <= index < self.chunk_count
                    and isinstance(digest, str) and len(digest) == 64):
                self._done[index] = digest.lower()
        self._pending = deque(i for i in range(self.chunk_count)
                              if i not in self._done)
        self._done_bytes = sum(self._chunk_len(i) for i in self._done)
        self._verify_done()

    def _verify_done(self) -> None:
        """Re-hash recorded chunks before trusting them; drop bad entries."""
        indices = sorted(self._done)
        if not indices:
            return
        if not self.verify_all and len(indices) > 8:
            step = max(1, len(indices) // 8)
            indices = indices[::step][:8]
        bad = []
        for index in indices:
            offset = index * self.chunk_size
            data = os.pread(self._fd, self._chunk_len(index), offset)
            if hashlib.sha256(data).hexdigest() != self._done[index]:
                bad.append(index)
        for index in bad:
            self._done.pop(index, None)
            self._done_bytes -= self._chunk_len(index)
            self._pending.append(index)
            self._log(f"fastdl: chunk {index} failed resume verification; "
                      f"will re-download")

    def _write_sidecar(self) -> None:
        """Atomically persist {size, chunk_size, done}; tmp file + rename."""
        with self._sync_lock:
            with self._cond:
                done = {str(i): self._done[i] for i in sorted(self._done)}
                snapshot = {"size": self.total_size,
                            "chunk_size": self.chunk_size, "done": done}
            parent = os.path.dirname(os.path.abspath(self.sidecar))
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = self.sidecar + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(snapshot, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.sidecar)

    def _emit_progress(self, force: bool = False) -> None:
        # The caller holds self._cond.
        if self._progress is None:
            return
        now = time.monotonic()
        if not force and now - self._last_progress_at < PROGRESS_INTERVAL:
            return
        if self._last_progress_at <= 0:
            self._rate = 0.0
        else:
            dt = now - self._last_progress_at
            delta = self._done_bytes - self._last_progress_bytes
            if dt > 0 and delta >= 0:
                instant = delta / dt
                self._rate = (instant if self._rate <= 0
                              else 0.5 * self._rate + 0.5 * instant)
        self._last_progress_at = now
        self._last_progress_bytes = self._done_bytes
        try:
            self._progress(self._done_bytes, self.total_size, self._rate)
        except Exception as exc:  # noqa: BLE001 - a callback must not kill us
            self._log(f"fastdl: progress callback failed: {exc}")

    # ------------------------------------------------------------ the pool

    def _download_chunk(self, index: int, route: Route) -> str:
        """Stream one chunk from one route; return its sha256 or raise."""
        offset = index * self.chunk_size
        length = self._chunk_len(index)
        resp = route.opener(offset, length)
        try:
            status = getattr(resp, "status_code", None)
            if isinstance(status, int) and (
                    status >= 400 or (status == 200 and offset > 0)):
                # A 200 for a non-zero offset means the server ignored Range
                # and the body starts at byte 0 - writing it here would corrupt
                # the file.
                raise _ChunkFailure(
                    f"HTTP {status} for range {offset}+{length}")
            digest = hashlib.sha256()
            written = 0
            for piece in resp.iter_content(chunk_size=READ_SIZE):
                if self._cancelled():
                    raise DownloadCancelled()
                if not piece:
                    continue
                room = length - written
                if room <= 0 or len(piece) > room:
                    raise _ChunkFailure(
                        f"range {offset}+{length} sent more than {length} bytes")
                pos = 0
                while pos < len(piece):
                    wrote = os.pwrite(self._fd, piece[pos:],
                                      offset + written + pos)
                    if wrote <= 0:
                        raise _ChunkFailure("write to target file failed")
                    pos += wrote
                digest.update(piece)
                written += len(piece)
            if written != length:
                raise _ChunkFailure(
                    f"short read: {written}/{length} bytes at {offset}")
            return digest.hexdigest()
        finally:
            close = getattr(resp, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001 - best-effort cleanup
                    pass

    def _fetch(self, index: int) -> None:
        """Try one chunk until it completes, is cancelled or runs out of tries."""
        while True:
            if not self._wait_unpaused():
                return
            with self._cond:
                if self._error is not None:
                    return
                attempts = self._attempts.get(index, 0) + 1
                if attempts > self.max_attempts:
                    if self._error is None:
                        self._error = RuntimeError(
                            f"chunk {index} failed after "
                            f"{self.max_attempts} attempts")
                    self._cond.notify_all()
                    return
                self._attempts[index] = attempts
            route = self._pick_route()
            try:
                digest = self._download_chunk(index, route)
            except DownloadCancelled:
                return
            except Exception as exc:  # noqa: BLE001 - any route error requeues
                status = _status_of(exc)
                throttled = (status in (401, 403, 429)
                             or (status is not None and status >= 500))
                route.note_failure(str(exc), throttled=throttled)
                self._log(f"fastdl: {route.name} chunk {index} attempt "
                          f"{attempts} failed ({exc}); requeueing")
                with self._cond:
                    self._pending.append(index)
                    self._cond.notify_all()
                # Release it: another worker (this one included) re-claims it,
                # so one chunk is never downloaded twice concurrently.
                return
            route.note_success(self._chunk_len(index))
            sync = False
            with self._cond:
                self._done[index] = digest
                self._done_bytes += self._chunk_len(index)
                self._completed_since_sync += 1
                if self._completed_since_sync >= SYNC_EVERY:
                    self._completed_since_sync = 0
                    sync = True
                self._emit_progress()
                self._cond.notify_all()
            if sync:
                self._write_sidecar()
            return

    def _worker(self) -> None:
        while True:
            with self._cond:
                while True:
                    if self._cancelled() or self._error is not None:
                        self._cond.notify_all()
                        return
                    if self._paused():
                        self._cond.wait(0.1)
                        continue
                    if self._pending:
                        index = self._pending.popleft()
                        self._inflight += 1
                        break
                    if self._inflight == 0:
                        self._cond.notify_all()
                        return
                    self._cond.wait(0.1)
            try:
                self._fetch(index)
            finally:
                with self._cond:
                    self._inflight -= 1
                    self._cond.notify_all()

    def _worker_safe(self) -> None:
        try:
            self._worker()
        except BaseException as exc:  # noqa: BLE001 - surface in run()
            with self._cond:
                if self._error is None:
                    self._error = exc
                self._cond.notify_all()

    # ------------------------------------------------------------ public

    def run(self) -> str:
        """Download every missing chunk; returns the target path.

        Returns normally on cancel (the sidecar keeps what completed) and
        raises the first fatal error otherwise. Call :meth:`finish` to assert
        completeness.
        """
        if self._started:
            raise RuntimeError("run() may only be called once")
        self._started = True
        self._open_target()
        try:
            self._load_sidecar()
            self._log(f"fastdl: {len(self._done)}/{self.chunk_count} chunks "
                      f"already done, {self.workers} workers")
            with self._cond:
                self._emit_progress(force=True)
            threads = [threading.Thread(target=self._worker_safe,
                                        name=f"fastdl-{i}", daemon=True)
                       for i in range(self.workers)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            with self._cond:
                self._emit_progress(force=True)
            if self._error is not None:
                raise self._error
            return self.path
        finally:
            self._write_sidecar()
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None

    def finish(self) -> str:
        """Raise unless every chunk is done; return the target path."""
        with self._cond:
            missing = [i for i in range(self.chunk_count)
                       if i not in self._done]
        if missing:
            raise RuntimeError(
                f"{len(missing)}/{self.chunk_count} chunk(s) missing "
                f"(first: {missing[0]}); rerun to resume")
        self._write_sidecar()
        return self.path
