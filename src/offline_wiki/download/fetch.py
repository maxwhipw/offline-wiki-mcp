"""Downloading one archive: resume, verify, and only then give it its real name."""

import fcntl
import hashlib
import os
import re
import shutil
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from http.client import HTTPResponse
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit

from ..format import format_bytes
from .catalog import Release, published_sha256
from .web import NetworkError, UserError, get, read_some

SPACE_RESERVE = 500_000_000
"""Left free on the disk, so a download never fills it to the last byte."""
SIZE_TOLERANCE = 1 << 20
"""How far a server's size may be from the catalogue's (which rounds) before it's clearly another file."""
CHUNK = 1 << 20

type OnProgress = Callable[[int, int], None]
"""Called as work proceeds, with the bytes finished so far and the total."""


def _ignore(*_: object) -> None:
    pass


def _free_bytes(directory: Path) -> int:
    return shutil.disk_usage(directory).free


@dataclass(frozen=True)
class Options:
    on_progress: OnProgress = _ignore
    on_hash_progress: OnProgress = _ignore
    on_retry: Callable[[str, float], None] = _ignore
    free_bytes: Callable[[Path], int] = _free_bytes
    retry_delays: tuple[float, ...] = field(default=(2, 5, 15, 30, 60))
    """Seconds between attempts. Starts over whenever an attempt gets further into the file."""


@dataclass(frozen=True)
class Plan:
    release: Release
    sha256: str
    final: Path
    partial: Path
    """Doesn't end in `.zim`, so nothing serves it. The checksum in the name ties the partial to these
    exact contents: a different release, or the same filename published again, never resumes it."""

    @property
    def done(self) -> int:
        """Bytes already in the partial."""
        try:
            return self.partial.stat().st_size
        except FileNotFoundError:
            return 0

    @property
    def remaining(self) -> int:
        return max(0, self.release.size - self.done)


def plan_download(release: Release, directory: Path) -> Plan | None:
    """Works out what a download needs without writing anything. None: the archive is already there."""
    final = directory / release.file
    if final.exists():
        return None
    # Fetched first: no point in downloading gigabytes that can't be verified.
    sha256 = published_sha256(release.url)
    if sha256 is None:
        raise UserError(
            f"Kiwix publishes no checksum for {release.file}, so it can't be verified. Not downloading it."
        )
    return Plan(release, sha256, final, directory / f"{release.file}.{sha256}.part")


def partial_target(file: str) -> str | None:
    """The archive a partial's filename says it belongs to."""
    match = re.fullmatch(r"(.+\.zim)\.[0-9a-f]{64}\.part", file)
    return match[1] if match else None


def check_space(plans: Iterable[Plan], directory: Path, options: Options | None = None) -> None:
    """Checks up front that everything planned fits, so a long queue doesn't fail halfway through."""
    _require_space(directory, sum(plan.remaining for plan in plans), options or Options())


def _require_space(directory: Path, needed: int, options: Options) -> None:
    free = options.free_bytes(directory)
    if needed > 0 and needed + SPACE_RESERVE > free:
        raise UserError(
            f"Not enough disk space: {format_bytes(needed)} still to download plus "
            f"{format_bytes(SPACE_RESERVE)} to keep free, but only {format_bytes(free)} is available."
        )


def download(plan: Plan, options: Options | None = None) -> None:
    """Downloads, verifies and only then moves the archive to its final name."""
    options = options or Options()
    with _open_locked(plan.partial) as file:
        # Another run may have finished it while this one was busy with earlier archives.
        if plan.final.exists():
            return
        _transfer(plan, file, options)
        actual = sha256_of(plan.partial, options.on_hash_progress)
        if actual != plan.sha256:
            # Keeping it would make every later run "resume" the same bad bytes.
            plan.partial.unlink()
            raise UserError(
                f"{plan.release.file} failed its checksum, so the download was deleted. "
                f"Run the command again to start over.\n  expected {plan.sha256}\n  got      {actual}"
            )
        plan.partial.rename(plan.final)


def _open_locked(path: Path) -> BinaryIO:
    """Opens the partial, creating it if needed, and keeps other runs away from it until it's closed.

    The kernel drops the lock when the process ends, however it ends.
    """
    while True:
        file = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o644), "r+b", buffering=0)
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.close()
            raise UserError("Another download of this archive is already running.") from None
        # Between opening and locking, another run may have renamed or deleted the file.
        if path.exists() and os.path.samestat(os.fstat(file.fileno()), path.stat()):
            return file
        file.close()


def _transfer(plan: Plan, file: BinaryIO, options: Options) -> None:
    """Fetches until the partial is complete, resuming after connection problems."""
    failures = 0
    while True:
        before = plan.done
        try:
            _attempt(plan, file, before, options)
            os.fsync(file.fileno())
            return
        except NetworkError as error:
            if plan.done > before:
                failures = 0
            if failures == len(options.retry_delays):
                raise UserError(
                    f"{error}\nGave up for now. What's downloaded is kept: run the command again to resume."
                ) from error
            delay = options.retry_delays[failures]
            failures += 1
            options.on_retry(str(error), delay)
            time.sleep(delay)


def _attempt(plan: Plan, file: BinaryIO, have: int, options: Options) -> None:
    """One request. Returns once the file is complete, raises NetworkError if it's worth trying again."""
    name = plan.release.file
    with get(plan.release.url, {"Range": f"bytes={have}-"} if have else None) as response:
        if response.status == 416:
            # Asked for bytes past the end: the partial is either complete or longer than the file.
            size = re.fullmatch(r"bytes \*/([0-9]+)", response.headers.get("Content-Range", ""))
            if size and int(size[1]) == have:
                return
            if not size and abs(have - plan.release.size) <= SIZE_TOLERANCE:
                return  # Probably complete. The checksum decides.
            if not size and have < plan.release.size:
                raise NetworkError(f"The server refused to continue {name}")
            file.truncate(0)
            raise NetworkError(f"The partial download of {name} didn't fit the server's file, starting over")

        start, total = _body_extent(response)
        if start not in (0, have):
            raise NetworkError(f"The server sent the wrong part of {name}")
        if abs(total - plan.release.size) > SIZE_TOLERANCE:
            raise UserError(
                f"The server's copy of {name} is {format_bytes(total)}, but the catalogue says "
                f"{format_bytes(plan.release.size)}. Not downloading it."
            )
        _require_space(plan.partial.parent, total - have, options)

        # A server that ignores Range starts from 0. Writing over the partial, rather than emptying it
        # first, keeps the progress if this attempt is interrupted too.
        file.seek(start)
        position = start
        while chunk := read_some(response, CHUNK):
            _write_all(file, chunk)
            position += len(chunk)
            options.on_progress(position, total)
        if position != total:
            raise NetworkError("The connection closed early")
        file.truncate(total)


def _body_extent(response: HTTPResponse) -> tuple[int, int]:
    """Where the response body starts in the file, and how big the whole file is."""
    host = urlsplit(response.url).netloc
    if response.status >= 500 or response.status in (408, 429):
        raise NetworkError(f"{host} answered HTTP {response.status}")
    if response.status == 206:
        content_range = response.headers.get("Content-Range", "")
        if match := re.fullmatch(r"bytes ([0-9]+)-[0-9]+/([0-9]+)", content_range):
            return int(match[1]), int(match[2])
    elif response.status == 200:
        length = response.headers.get("Content-Length", "")
        if length.isdecimal():
            return 0, int(length)
    else:
        raise UserError(f"{host} answered HTTP {response.status}")
    raise UserError(f"{host} didn't say how big the file is.")


def _write_all(file: BinaryIO, data: bytes) -> None:
    """The file is unbuffered, so one write may take only part of the data."""
    view = memoryview(data)
    while view:
        view = view[file.write(view) :]


def sha256_of(path: Path, on_progress: OnProgress = _ignore) -> str:
    digest = hashlib.sha256()
    done = 0
    with path.open("rb") as file:
        total = os.fstat(file.fileno()).st_size
        while chunk := file.read(CHUNK):
            digest.update(chunk)
            done += len(chunk)
            on_progress(done, total)
    return digest.hexdigest()
