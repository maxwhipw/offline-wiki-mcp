"""The whole thing in Docker. Not part of the normal run: uv run pytest -m container"""

import json
import os
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from .make_zim import make_zim
from .test_server import Client

pytestmark = pytest.mark.container

ROOT = Path(__file__).parent.parent
PROJECT = "offline-wiki-test"
CONTAINER = f"{PROJECT}-server-1"
EXEC_LIMIT = 6
SPIN = "while True: pass"
# Its own image name, so that cleaning up never removes an image someone is using.
OVERRIDE = """
services:
  server: { image: "offline-wiki-mcp:test" }
  download: { image: "offline-wiki-mcp:test" }
"""


def docker(*arguments: str, check: bool = True, stdin: str | None = None) -> str:
    result = subprocess.run(["docker", *arguments], capture_output=True, text=True, input=stdin)
    assert not check or result.returncode == 0, result.stderr
    return result.stdout + result.stderr


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@dataclass
class Stack:
    client: Client
    web: Client
    full: Client
    archives: Path
    compose: Callable[..., str]


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    directory = tmp_path_factory.mktemp("container")
    archives = directory / "archives"
    archives.mkdir()
    make_zim(archives / "wikipedia_en_all_nopic_2026-03.zim", title="Wikipedia")
    (directory / "override.yaml").write_text(OVERRIDE)
    port, web, full = free_port(), free_port(), free_port()
    (directory / "env").write_text(
        f"OFFLINE_WIKI_DIR={archives}\nOFFLINE_WIKI_PORT={port}\nOFFLINE_WIKI_EXEC_LIMIT={EXEC_LIMIT}\n"
        f"OFFLINE_WIKI_WEB_PORT={web}\nOFFLINE_WIKI_FULL_PORT={full}\n"
        f"OFFLINE_WIKI_UID={os.getuid()}\nOFFLINE_WIKI_GID={os.getgid()}\n"
    )

    def compose(*arguments: str, check: bool = True) -> str:
        files = ["-f", str(ROOT / "compose.yaml"), "-f", str(directory / "override.yaml")]
        return docker(
            "compose", "-p", PROJECT, "--env-file", str(directory / "env"), *files, *arguments, check=check
        )

    try:
        compose("up", "-d", "--build", "--wait", "server")
        yield Stack(Client(port), Client(web), Client(full), archives, compose)
    finally:
        compose("--profile", "*", "down", "--volumes", "--timeout", "2")
        # Not "down --rmi all": the optional services' images may be in use by someone else.
        docker("rmi", "offline-wiki-mcp:test")


def jobs() -> str:
    return docker("top", CONTAINER, "-eo", "pid,args")


def wait_until(condition: Callable[[], bool], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.3)
    return False


def test_tools_answer(stack: Stack) -> None:
    hello = stack.client.rpc(
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
    )
    assert hello["serverInfo"]["name"] == "offline-wiki"
    assert stack.client.call("wiki_find", query="peng") == (False, "Penguin — Penguin")
    assert "They eat krill" in stack.client.call("wiki_read", title="Pingu")[1]
    assert "Penguin" in stack.client.call("wiki_search", query="krill")[1]
    assert "snapshot 2026-03" in stack.client.call("wiki_archives")[1]
    make_zim(stack.archives / "wikipedia_en_all_nopic_2026-10.zim")
    assert "snapshot 2026-10" in stack.client.call("wiki_archives")[1]


def test_is_locked_down(stack: Stack) -> None:
    assert docker("port", CONTAINER) == f"8000/tcp -> 127.0.0.1:{stack.client.port}\n"
    config = json.loads(docker("inspect", CONTAINER))[0]["HostConfig"]
    assert config["ReadonlyRootfs"] and config["CapDrop"] == ["ALL"]
    for path in ("/archives/x", "/app/x"):
        assert "Read-only file system" in docker("exec", CONTAINER, "touch", path, check=False)


def test_the_downloader_can_write_where_the_server_can_not(stack: Stack) -> None:
    output = stack.compose("run", "--rm", "--entrypoint", "touch", "download", "/archives/written")
    assert (stack.archives / "written").stat().st_uid == os.getuid(), output
    assert "usage: offline-wiki-download" in stack.compose("run", "--rm", "download", "--help")


def test_forgotten_exec_jobs_are_stopped_while_the_server_keeps_answering(stack: Stack) -> None:
    before = json.loads(docker("inspect", CONTAINER))[0]["State"]
    # The incident this exists for: the timeout ends the client, and the job inside runs on.
    client = subprocess.Popen(["docker", "exec", "-i", CONTAINER, "python", "-"], stdin=subprocess.PIPE)
    assert client.stdin
    client.stdin.write(SPIN.encode())
    client.stdin.close()
    # Also one that outlives the process which started it.
    docker("exec", CONTAINER, "sh", "-c", f"python -c '{SPIN}' >/dev/null 2>&1 &")
    time.sleep(1.5)
    client.kill()
    client.wait()
    time.sleep(1)
    running = jobs()
    assert "python -\n" in running and SPIN in running

    slowest = 0.0

    def gone() -> bool:
        nonlocal slowest
        started = time.monotonic()
        assert "krill" in stack.client.call("wiki_read", title="Penguin", archive_name="wikipedia")[1]
        slowest = max(slowest, time.monotonic() - started)
        listing = jobs()
        return "python -\n" not in listing and SPIN not in listing

    assert wait_until(gone, EXEC_LIMIT * 3), jobs()
    assert slowest < 3
    log = docker("logs", CONTAINER)
    assert "stopping exec job" in log

    after = json.loads(docker("inspect", CONTAINER))[0]["State"]
    assert after["StartedAt"] == before["StartedAt"] and after["Health"]["Status"] == "healthy"


def test_a_job_run_as_root_is_out_of_reach_but_reported(stack: Stack) -> None:
    docker("exec", "-d", "-u", "0", CONTAINER, "sleep", "300")
    assert wait_until(lambda: "belongs to another user" in docker("logs", CONTAINER), EXEC_LIMIT * 3)
    assert "sleep 300" in jobs()
    assert stack.client.request(path="/health") == (200, "ok")


def answers(client: Client, status: int) -> bool:
    try:
        return client.request(path="/")[0] == status
    except OSError:
        return False


def test_the_web_profile_starts_locked_down(stack: Stack) -> None:
    stack.compose("--profile", "web", "up", "-d", "web")
    assert wait_until(lambda: answers(stack.web, 200), 15), docker("logs", f"{PROJECT}-web-1")
    container = json.loads(docker("inspect", f"{PROJECT}-web-1"))[0]
    assert container["HostConfig"]["ReadonlyRootfs"] and container["HostConfig"]["CapDrop"] == ["ALL"]
    assert container["Config"]["User"] == f"{os.getuid()}:{os.getgid()}"


def test_the_full_profile_needs_a_token(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    output = stack.compose("--profile", "full", "up", "-d", "full", check=False)
    assert 'service "full-needs-a-token" didn\'t complete successfully' in output
    assert json.loads(docker("inspect", f"{PROJECT}-full-1"))[0]["State"]["Status"] == "created"

    monkeypatch.setenv("OFFLINE_WIKI_TOKEN", "test-token-0123456789abcdef")
    stack.compose("--profile", "full", "up", "-d", "full")
    # It answers, and asks for the token.
    assert wait_until(lambda: answers(stack.full, 401), 20), docker("logs", f"{PROJECT}-full-1")
    # The policy that also brings a container back after a reboot.
    container = json.loads(docker("inspect", f"{PROJECT}-full-1"))[0]
    assert container["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"
