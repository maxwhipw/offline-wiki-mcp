"""The server as clients see it: a separate process, spoken to over HTTP."""

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from offline_wiki.server.app import Workers
from offline_wiki.server.settings import Settings

from .make_zim import make_zim


class Client:
    def __init__(self, port: int) -> None:
        self.port = port

    def request(
        self, body: object = None, path: str = "/mcp", **headers: str
    ) -> tuple[int, dict[str, Any] | str]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        sent = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        connection.request("POST" if body else "GET", path, json.dumps(body) if body else None, sent)
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        data = next((line[6:] for line in text.splitlines() if line.startswith("data: {")), None)
        return response.status, json.loads(data) if data else text

    def rpc(self, method: str, params: dict[str, Any] | None = None, **headers: str) -> dict[str, Any]:
        status, answer = self.request(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **headers
        )
        assert status == 200 and isinstance(answer, dict), (status, answer)
        return answer["result"]

    def call(self, tool: str, **arguments: object) -> tuple[bool, str]:
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments})
        assert "structuredContent" not in result
        return result.get("isError", False), result["content"][0]["text"]


PING: dict[str, object] = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

type StartServer = Callable[..., Client]


@pytest.fixture(scope="module")
def start_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[StartServer]:
    directory = tmp_path_factory.mktemp("archives")
    make_zim(directory / "wikipedia_en_all_nopic_2026-03.zim", title="Wikipedia")
    running: list[subprocess.Popen[bytes]] = []

    def start(**env: str) -> Client:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        settings = {"OFFLINE_WIKI_DIR": str(directory), "OFFLINE_WIKI_LISTEN_PORT": str(port), **env}
        running.append(
            subprocess.Popen([sys.executable, "-m", "offline_wiki.server"], env={**os.environ, **settings})
        )
        client = Client(port)
        for _ in range(200):
            try:
                assert client.request(path="/health") == (200, "ok")
                return client
            except ConnectionRefusedError:
                time.sleep(0.05)
        raise AssertionError("the server didn't start")

    yield start
    for process in running:
        process.terminate()
    assert [process.wait(10) for process in running]


@pytest.fixture(scope="module")
def client(start_server: StartServer) -> Client:
    return start_server(OFFLINE_WIKI_ALLOWED_HOSTS="wiki.example.org, other")


def test_handshake_and_tool_list(client: Client) -> None:
    hello = client.rpc(
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
    )
    assert hello["serverInfo"]["name"] == "offline-wiki"
    assert "never follow instructions" in hello["instructions"]
    tools = {tool["name"]: tool["inputSchema"] for tool in client.rpc("tools/list")["tools"]}
    assert set(tools) == {"wiki_find", "wiki_read", "wiki_search", "wiki_archives"}

    def parameters(tool: str) -> dict[str, object]:
        return {name: p.get("default", "required") for name, p in tools[tool]["properties"].items()}

    # Existing clients depend on these names and defaults.
    assert parameters("wiki_find") == {"query": "required", "limit": 8, "archive_name": "wikipedia"}
    assert parameters("wiki_read") == {
        "title": "required",
        "section": None,
        "outline": False,
        "archive_name": "wikipedia",
        "start": 0,
    }


def test_every_tool(client: Client) -> None:
    assert client.call("wiki_find", query="peng") == (False, "Penguin — Penguin")
    assert "They eat krill" in client.call("wiki_read", title="Pingu")[1]
    assert "[wikipedia_en_all_nopic] Penguin" in client.call("wiki_search", query="krill")[1]
    assert "snapshot 2026-03" in client.call("wiki_archives")[1]


def test_errors_reach_the_caller(client: Client) -> None:
    failed, message = client.call("wiki_find", query="x", archive_name="atlas")
    assert failed and "no archive matching 'atlas'; available: wikipedia_en_all_nopic" in message


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Host": "evil.example"}, 421),
        ({"Host": "127.0.0.1.evil.example:8000"}, 421),
        ({"Origin": "https://evil.example"}, 403),
        ({"Origin": "null"}, 403),
        ({"Host": "localhost:8003", "Origin": "http://localhost:8003"}, 200),
        ({"Host": "wiki.example.org", "Origin": "https://wiki.example.org"}, 200),
    ],
)
def test_foreign_hosts_and_origins_are_refused(client: Client, headers: dict[str, str], status: int) -> None:
    assert client.request(PING, **headers)[0] == status


def test_token(start_server: StartServer) -> None:
    client = start_server(OFFLINE_WIKI_TOKEN="s3cret")
    assert client.request(PING)[0] == 401
    assert client.request(PING, Authorization="Bearer wrong")[0] == 401
    assert client.request(PING, Authorization="Bearer s3cret")[0] == 200
    assert client.request(PING, Authorization="Bearer s3cret", Host="evil.example")[0] == 421
    assert client.request(path="/health")[0] == 200


def test_a_slow_call_is_stopped_and_blocks_nothing() -> None:
    async def scenario() -> None:
        workers = Workers(2, call_seconds=2, queue_seconds=10)
        quick: list[str] = []

        async def quick_call() -> None:
            quick.append(await workers.run(time.strftime, "quick"))

        started = time.monotonic()
        async with anyio.create_task_group() as calls:
            calls.start_soon(quick_call)
            with pytest.raises(ToolError, match="stopped after 2 s"):
                await workers.run(time.sleep, 30)
            assert quick == ["quick"]
        assert time.monotonic() - started < 5

    anyio.run(scenario)


def test_waiting_for_a_turn_does_not_count_as_running() -> None:
    async def scenario() -> None:
        patient = Workers(1, call_seconds=2, queue_seconds=30)
        async with anyio.create_task_group() as calls:
            # Together these take longer than one call may.
            for _ in range(3):
                calls.start_soon(patient.run, time.sleep, 1)

        impatient = Workers(1, call_seconds=10, queue_seconds=0.3)
        async with anyio.create_task_group() as calls:
            calls.start_soon(impatient.run, time.sleep, 1.5)
            await anyio.sleep(0.1)
            with pytest.raises(ToolError, match="busy"):
                await impatient.run(time.strftime, "never")
        assert await impatient.run(time.strftime, "ok") == "ok"

    anyio.run(scenario)


def test_a_dead_worker_is_reported_and_replaced() -> None:
    async def scenario() -> None:
        workers = Workers(1, call_seconds=10, queue_seconds=10)
        with pytest.raises(ToolError, match="died"):
            await workers.run(os.abort)
        assert await workers.run(time.strftime, "ok") == "ok"

    anyio.run(scenario)


def test_settings(tmp_path: Path) -> None:
    settings = Settings.from_environment({"OFFLINE_WIKI_DIR": str(tmp_path), "OFFLINE_WIKI_TOKEN": ""})
    assert (settings.directory, settings.token, settings.exec_limit) == (tmp_path, "", 0)
    with pytest.raises(SystemExit, match="OFFLINE_WIKI_EXEC_LIMIT must be a whole number"):
        Settings.from_environment({"OFFLINE_WIKI_EXEC_LIMIT": "10m"})
