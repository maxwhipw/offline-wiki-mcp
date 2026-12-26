import time
from typing import TextIO

from ..format import format_bytes


class Progress:
    """Shows progress: a live line in a terminal, an occasional line in a log."""

    def __init__(self, label: str, stream: TextIO) -> None:
        self._label = label
        self._stream = stream
        self._live = stream.isatty()
        self._interval = 0.5 if self._live else 30
        self._last_time = time.monotonic()
        self._last_done: int | None = None
        self._drawn = False

    def update(self, done: int, total: int) -> None:
        now = time.monotonic()
        if self._last_done is None:
            self._last_done = done
        elapsed = now - self._last_time
        if elapsed < self._interval:
            return
        speed = max(0, done - self._last_done) / elapsed
        line = (
            f"{self._label} {done / total:.1%}  {format_bytes(done)} of {format_bytes(total)}"
            f"  {format_bytes(speed)}/s"
        )
        self._stream.write(f"\r\x1b[K{line}" if self._live else f"{line}\n")
        self._stream.flush()
        self._last_time, self._last_done, self._drawn = now, done, True

    def clear(self) -> None:
        if self._drawn and self._live:
            self._stream.write("\r\x1b[K")
            self._stream.flush()
        self._drawn = False
