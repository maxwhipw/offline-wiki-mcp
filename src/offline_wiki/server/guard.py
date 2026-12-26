"""Stops forgotten `docker exec` jobs.

When a client runs `timeout 60 docker exec <container> python -`, the timeout ends the client, not the
process in the container. That process can then keep a CPU core busy for hours. Only something inside
the container can end it, so the server looks for such jobs and does.

Docker starts every exec job in a session of its own. The server, its workers and the init process all
share the container's first session, which is what tells the two apart, even for a job whose parent has
already gone.
"""

import logging
import os
import signal
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .health import MODULE as HEALTH_MODULE

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Process:
    pid: int
    parent: int
    session: int
    age: float
    """Seconds since it started."""
    command: tuple[str, ...]

    @property
    def is_health_check(self) -> bool:
        return self.command[1:] == ("-m", HEALTH_MODULE)


def overdue(processes: Iterable[Process], own_session: int, limit: float) -> list[Process]:
    """Every process of each exec job that has run longer than the limit.

    A job goes as a whole: its main process, whatever that started, and anything sharing its session.
    """
    foreign = {
        p.pid: p for p in processes if p.pid != 1 and p.session != own_session and not p.is_health_check
    }
    doomed = {pid for pid, process in foreign.items() if process.age > limit}
    while True:
        sessions = {foreign[pid].session for pid in doomed}
        more = {pid for pid, p in foreign.items() if p.parent in doomed or p.session in sessions} - doomed
        if not more:
            return [foreign[pid] for pid in sorted(doomed)]
        doomed |= more


def read_processes(proc: Path = Path("/proc")) -> list[Process]:
    uptime = float((proc / "uptime").read_text().split()[0])
    ticks = os.sysconf("SC_CLK_TCK")
    processes: list[Process] = []
    for directory in proc.iterdir():
        if not directory.name.isdecimal():
            continue
        try:
            stat = (directory / "stat").read_text()
            command = (directory / "cmdline").read_bytes().decode("utf-8", "replace")
        except OSError:
            continue  # It ended in the meantime.
        # The program name comes second, in brackets, and may itself contain spaces and brackets.
        fields = stat.rpartition(")")[2].split()
        if fields[0] == "Z":
            continue  # It has ended, and only waits for its parent to notice.
        processes.append(
            Process(
                pid=int(directory.name),
                parent=int(fields[1]),
                session=int(fields[3]),
                age=uptime - int(fields[19]) / ticks,
                command=tuple(command.rstrip("\0").split("\0")),
            )
        )
    return processes


class Guard:
    def __init__(self, limit: float) -> None:
        self._limit = limit
        self._own_session = os.getsid(0)
        self._warned: set[int] = set()
        self._asked: set[int] = set()

    def sweep(self) -> None:
        """Asks each overdue process to stop. One that's still there at the next sweep is killed."""
        targets = overdue(read_processes(), self._own_session, self._limit)
        current = {process.pid for process in targets}
        self._asked &= current
        self._warned &= current
        for process in targets:
            force = process.pid in self._asked
            try:
                os.kill(process.pid, signal.SIGKILL if force else signal.SIGTERM)
            except ProcessLookupError:
                continue
            except PermissionError:
                if process.pid not in self._warned:
                    self._warned.add(process.pid)
                    log.warning("exec job %d is over the time limit but belongs to another user", process.pid)
                continue
            self._asked.add(process.pid)
            log.warning(
                "%s exec job %d (%s) after %.0f s, the limit is %.0f s",
                "killed" if force else "stopping",
                process.pid,
                Path(process.command[0]).name,
                process.age,
                self._limit,
            )

    def run(self, stop: threading.Event) -> None:
        while not stop.wait(min(30, max(1, self._limit / 4))):
            try:
                self.sweep()
            except Exception:
                log.exception("the exec guard failed, trying again later")


def start(limit: float) -> None:
    """Starts guarding in the background. A limit of 0 turns it off."""
    if limit <= 0:
        return
    # Outside a container this would see every process of the machine as a forgotten job.
    if os.getsid(0) != os.getsid(1) or os.getsid(1) != 1:
        log.warning("not the main process of a container, so the exec guard stays off")
        return
    threading.Thread(
        target=Guard(limit).run, args=(threading.Event(),), name="exec-guard", daemon=True
    ).start()
