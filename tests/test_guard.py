import logging
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from offline_wiki.server import guard
from offline_wiki.server.guard import Guard, Process, overdue, read_processes

LIMIT = 600
INIT = Process(1, 0, 1, 9999, ("/sbin/docker-init", "--"))
SERVER = Process(7, 1, 1, 9999, ("python", "-m", "offline_wiki.server"))
WORKER = Process(9, 7, 1, 9999, ("python", "-u", "-m", "anyio.to_process"))


def exec_job(pid: int, age: float, parent: int = 0, session: int | None = None, *command: str) -> Process:
    return Process(pid, parent, session or pid, age, command or ("python", "-"))


def pids(*processes: Process) -> list[int]:
    return [process.pid for process in overdue([INIT, SERVER, WORKER, *processes], 1, LIMIT)]


def test_only_jobs_over_the_limit() -> None:
    assert pids(exec_job(50, 601), exec_job(60, 599)) == [50]
    assert pids() == []


def test_a_job_goes_with_everything_it_started() -> None:
    shell = exec_job(50, 601)
    young_child = exec_job(51, 2, parent=50, session=50)
    child_in_its_own_session = exec_job(52, 2, parent=51)
    assert pids(shell, young_child, child_in_its_own_session, exec_job(60, 2)) == [50, 51, 52]


def test_a_job_whose_parent_is_gone_is_still_found() -> None:
    # The kernel hands it to the init process, or to the server where that is process 1.
    assert pids(exec_job(51, 601, parent=1, session=50)) == [51]
    server = Process(1, 0, 1, 9999, SERVER.command)
    worker = Process(9, 1, 1, 9999, WORKER.command)
    orphan = exec_job(51, 601, parent=1, session=50)
    assert overdue([server, worker, orphan], 1, LIMIT) == [orphan]


def test_the_health_check_is_never_touched() -> None:
    assert pids(exec_job(50, 601, 0, None, "python", "-m", "offline_wiki.server.health")) == []


def test_reads_real_processes() -> None:
    sleeper = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        time.sleep(0.05)
        found = {process.pid: process for process in read_processes()}
        assert found[sleeper.pid].command == ("sleep", "30")
        assert found[sleeper.pid].parent == os.getpid()
        assert found[sleeper.pid].session == sleeper.pid
        assert 0 <= found[sleeper.pid].age < 10
        assert found[os.getpid()].session == os.getsid(0)
        # Killed but not waited for, it is a zombie. There is nothing left to stop.
        sleeper.kill()
        os.waitid(os.P_PID, sleeper.pid, os.WEXITED | os.WNOWAIT)
        assert sleeper.pid not in {process.pid for process in read_processes()}
    finally:
        sleeper.kill()
        sleeper.wait()


def test_asks_first_then_kills(monkeypatch: pytest.MonkeyPatch) -> None:
    ignore = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print('up', flush=True); time.sleep(60)"
    )
    stubborn = subprocess.Popen(
        [sys.executable, "-c", ignore], start_new_session=True, stdout=subprocess.PIPE
    )
    assert stubborn.stdout and stubborn.stdout.readline()

    def only_this_one() -> list[Process]:
        # Never let a sweep see the real processes of the machine running the tests.
        return [exec_job(stubborn.pid, 601)] if stubborn.poll() is None else []

    monkeypatch.setattr(guard, "read_processes", only_this_one)
    sweeper = Guard(LIMIT)
    sweeper.sweep()
    time.sleep(0.2)
    assert stubborn.poll() is None
    sweeper.sweep()
    assert stubborn.wait(5) == -9
    stubborn.stdout.close()
    sweeper.sweep()


def test_a_job_it_may_not_stop_is_reported_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def denied(pid: int, signal: int) -> None:
        raise PermissionError

    monkeypatch.setattr(guard, "read_processes", lambda: [exec_job(50, 601)])
    monkeypatch.setattr(os, "kill", denied)
    sweeper = Guard(LIMIT)
    sweeper.sweep()
    sweeper.sweep()
    assert [record.getMessage() for record in caplog.records] == [
        "exec job 50 is over the time limit but belongs to another user"
    ]


def test_stays_off_outside_a_container(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    with caplog.at_level(logging.WARNING):
        guard.start(LIMIT)
    assert "stays off" in caplog.text
