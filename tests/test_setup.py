"""setup.sh against real Docker. Not part of the normal run: uv run pytest -m container"""

import json
import os
import shutil
import socket
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from .fake_kiwix import FakeArchive, FakeKiwix
from .make_zim import make_zim
from .test_server import Client

pytestmark = pytest.mark.container

ROOT = Path(__file__).parent.parent
# Per process, so that parts of these tests can run side by side.
PROJECT = f"offline-wiki-setuptest-{os.getpid()}"
IMAGE = f"offline-wiki-mcp:setuptest-{os.getpid()}"
DOCKER_CLI = "docker:29.10.2-cli@sha256:cc8dfc3346c62e18fef4a763004e6a4a09edbe23c2796b5a531bc416fea27439"
FILES = [
    "setup.sh",
    "compose.yaml",
    "Dockerfile",
    ".dockerignore",
    "pyproject.toml",
    "uv.lock",
    "LICENSE",
    "NOTICE.md",
]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Checkout:
    """A copy of the project with its own image and project name, and a home directory of its own."""

    def __init__(self, base: Path) -> None:
        self.home = base / "home"
        self.path = base / "checkout"
        self.home.mkdir()
        self.path.mkdir()
        for file in FILES:
            shutil.copy(ROOT / file, self.path / file)
        shutil.copytree(ROOT / "src", self.path / "src", ignore=shutil.ignore_patterns("__pycache__"))
        compose = self.path / "compose.yaml"
        compose.write_text(compose.read_text().replace("offline-wiki-mcp:0.1.0", IMAGE))
        self.dotenv = self.path / ".env"
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("OFFLINE_WIKI_")}
        self.env |= {"HOME": str(self.home), "COMPOSE_PROJECT_NAME": PROJECT}

    def run(self, *command: str, **env: str) -> tuple[int, str]:
        result = subprocess.run(
            command,
            cwd=self.home,
            env={**self.env, **env},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return result.returncode, result.stdout

    def setup(self, *arguments: str, **env: str) -> tuple[int, str]:
        return self.run(str(self.path / "setup.sh"), *arguments, **env)

    def archives(self, path: Path) -> Path:
        path.mkdir(parents=True, exist_ok=True)
        make_zim(path / "wikipedia_en_all_nopic_2026-03.zim")
        return path

    def running(self) -> tuple[str, str]:
        """The archive directory and user of the running server."""
        output = subprocess.run(
            ["docker", "inspect", f"{PROJECT}-server-1"], capture_output=True, text=True, check=True
        ).stdout
        container = json.loads(output)[0]
        return container["Mounts"][0]["Source"], container["Config"]["User"]


@pytest.fixture
def checkout(tmp_path: Path) -> Iterator[Checkout]:
    copy = Checkout(tmp_path)
    yield copy
    names = ["docker", "compose", "-p", PROJECT, "-f", str(copy.path / "compose.yaml")]
    subprocess.run([*names, "down", "--timeout", "2"], check=True, capture_output=True)


@pytest.fixture(scope="module", autouse=True)
def remove_image() -> Iterator[None]:
    yield
    subprocess.run(["docker", "rmi", IMAGE], check=True, capture_output=True)


@pytest.mark.parametrize(
    "line",
    [
        "OFFLINE_WIKI_DIR=~/zim  # mine\r",
        'OFFLINE_WIKI_DIR="$HOME/zim"',
        "export OFFLINE_WIKI_DIR=${HOME}/zim",
    ],
)
def test_reads_dotenv_the_way_compose_does(checkout: Checkout, line: str) -> None:
    port = free_port()
    checkout.dotenv.write_text(f"{line}\nOFFLINE_WIKI_PORT={port}  # spare\r\n")
    archives = checkout.archives(checkout.home / "zim")
    code, output = checkout.setup()
    assert code == 0, output
    assert f"Ready: http://127.0.0.1:{port}/mcp" in output
    assert checkout.running() == (str(archives), f"{os.getuid()}:{os.getgid()}")
    assert not (checkout.path / "~").exists()
    assert "krill" in Client(port).call("wiki_read", title="Penguin")[1]


def test_options_win_over_the_environment_and_are_remembered(checkout: Checkout) -> None:
    port, other = free_port(), free_port()
    archives = checkout.archives(checkout.home / "my $HOME & #1")
    exported = {"OFFLINE_WIKI_DIR": str(checkout.home / "elsewhere"), "OFFLINE_WIKI_PORT": str(other)}
    # Options also work after an archive name; none is given here, because that would download it.
    code, output = checkout.setup("--port", str(port), "--dir", archives.name, **exported)
    assert code == 0, output
    assert "OFFLINE_WIKI_PORT is also set in your environment" in output
    assert f"Ready: http://127.0.0.1:{port}/mcp" in output
    assert checkout.running()[0] == str(archives)
    assert not (checkout.home / "elsewhere").exists()
    assert checkout.dotenv.stat().st_mode & 0o777 == 0o600

    code, output = checkout.setup()
    assert (code, f"127.0.0.1:{port}" in output, checkout.running()[0]) == (0, True, str(archives)), output


def test_token_command_works_from_anywhere(checkout: Checkout) -> None:
    port = free_port()
    checkout.dotenv.write_text(f"OFFLINE_WIKI_PORT={port}\nOFFLINE_WIKI_TOKEN='s3cret' # keep\r\n")
    checkout.archives(checkout.path / "archives")
    code, output = checkout.setup()
    assert code == 0 and "s3cret" not in output, output
    command = next(line for line in output.splitlines() if "claude mcp add" in line)
    # Stands in for claude: shows the last argument.
    code, header = checkout.run("sh", "-c", f'claude() {{ for last; do :; done; echo "$last"; }}\n{command}')
    assert (code, header) == (0, "Authorization: Bearer s3cret\n")
    assert Client(port).request(path="/mcp")[0] == 401


@pytest.mark.parametrize("sudo", [True, False])
def test_as_root(checkout: Checkout, sudo: bool) -> None:
    # Pretends to be root and writes down what would change hands.
    tools = checkout.home / "bin"
    tools.mkdir()
    (tools / "id").write_text("#!/bin/sh\necho 0\n")
    (tools / "chown").write_text(f'#!/bin/sh\necho "$@" >>{tools}/log\n')
    for tool in ("id", "chown"):
        (tools / tool).chmod(0o755)
    env = {"PATH": f"{tools}:{os.environ['PATH']}"}
    if sudo:
        env |= {"SUDO_UID": str(os.getuid()), "SUDO_GID": str(os.getgid())}
    # Left behind by an earlier version run with sudo.
    port = free_port()
    checkout.dotenv.write_text(f"OFFLINE_WIKI_UID='0'\nOFFLINE_WIKI_GID='0'\nOFFLINE_WIKI_PORT={port}\n")
    existing = checkout.archives(checkout.home / "existing")

    user = f"{os.getuid()}:{os.getgid()}" if sudo else "1000:1000"
    # Stops before the server, because there is nothing in the new directory. That's far enough.
    code, output = checkout.setup("--dir", str(existing / "new" / "deeper"), **env)
    assert code == 1 and "Nobody to ask" in output, output
    expected = [f"-h {user} {existing}/new", f"-h {user} {existing}/new/deeper"]
    assert (tools / "log").read_text().splitlines() == ([f"-h {user} .env"] if sudo else []) + expected

    code, output = checkout.setup("--dir", str(existing), **env)
    assert code == 0, output
    assert checkout.running() == (str(existing), user)
    assert str(existing) not in (tools / "log").read_text().split()


def test_mistakes(checkout: Checkout) -> None:
    for arguments, message in [
        (["--dir", "a:b"], "can't contain a colon"),
        (["--port"], "--port needs a value"),
        (["--port", "80x"], "--port needs a number"),
        (["wikiquote", "--bogus"], "Unknown option: --bogus"),
        (["wikiquote", "--dir", ""], "--dir needs a value"),
        (["wikiquote", "--dir", "a:b"], "can't contain a colon"),
    ]:
        code, output = checkout.setup(*arguments)
        assert code == 1 and message in output, output
    assert not checkout.dotenv.exists()


class RootShell:
    """Real root, in a container that sees the checkout under the same path and talks to the same Docker."""

    def __init__(self, checkout: Checkout, kiwix: FakeKiwix) -> None:
        self.checkout = checkout
        # Downloads come from the fake Kiwix on this machine.
        (checkout.path / "compose.override.yaml").write_text(
            "services:\n  download:\n    network_mode: host\n"
            f"    environment: {{ OFFLINE_WIKI_CATALOG_URL: '{kiwix.catalog_url}' }}\n"
        )
        (checkout.path / "archives").mkdir()
        self.port = free_port()

    def run(self, script: str, **env: str) -> tuple[int, str]:
        options = [
            f"--env={name}={value}" for name, value in {"COMPOSE_PROJECT_NAME": PROJECT, **env}.items()
        ]
        base = str(self.checkout.path.parent)
        socket_path = "/var/run/docker.sock"
        mounts = ["-v", f"{base}:{base}", "-v", f"{socket_path}:{socket_path}", "-w", str(self.checkout.path)]
        return self.checkout.run("docker", "run", "--rm", *mounts, *options, DOCKER_CLI, "sh", "-c", script)

    def owner(self, path: str) -> str:
        code, output = self.run(f"stat -c %u:%g '{path}'")
        assert code == 0, output
        return output.strip()


@pytest.fixture
def root(checkout: Checkout, kiwix: FakeKiwix) -> Iterator[RootShell]:
    shell = RootShell(checkout, kiwix)
    code, output = shell.run("chown -R 0:0 .")
    assert code == 0, output
    yield shell
    # Otherwise the tests couldn't be cleaned up by whoever runs them.
    code, output = shell.run(f"chown -R {os.getuid()}:{os.getgid()} {checkout.path.parent}")
    assert code == 0, output


ME = f"{os.getuid()}:{os.getgid()}"


@pytest.mark.parametrize(
    ("sudo", "archives_owner", "dotenv_owner"),
    [
        ({"SUDO_UID": str(os.getuid()), "SUDO_GID": str(os.getgid())}, ME, ME),
        ({}, "1000:1000", "0:0"),
        ({"SUDO_UID": "0", "SUDO_GID": "0"}, "1000:1000", "0:0"),
    ],
    ids=["sudo", "plain-root", "root-using-sudo"],
)
def test_a_checkout_that_belongs_to_root(
    root: RootShell, sudo: dict[str, str], archives_owner: str, dotenv_owner: str
) -> None:
    setup = f"echo OFFLINE_WIKI_TOKEN=s3cret >.env; ./setup.sh --port {root.port} wiki_en_all"
    code, output = root.run(setup, **sudo)
    assert code == 0, output
    assert root.owner("archives") == root.owner(f"archives/{FakeArchive().file}") == archives_owner
    assert root.owner(".env") == dotenv_owner
    # Only what is needed changes hands.
    assert root.owner("compose.yaml") == "0:0"
    assert ("$(sudo docker exec " in output, "$(docker exec " in output) == (bool(sudo), not sudo)


def test_a_failing_token_command_adds_nothing(checkout: Checkout) -> None:
    checkout.dotenv.write_text(f"OFFLINE_WIKI_PORT={free_port()}\nOFFLINE_WIKI_TOKEN=s3cret\n")
    checkout.archives(checkout.path / "archives")
    code, output = checkout.setup()
    assert code == 0, output
    command = next(line for line in output.splitlines() if "claude mcp add" in line)
    # As for someone who may not use Docker without sudo.
    code, output = checkout.run(
        "sh", "-c", f"docker() {{ return 1; }}; claude() {{ echo added; }}\n{command}"
    )
    assert (code, output) == (1, "")


def test_a_directory_the_containers_cannot_write_to(root: RootShell, kiwix: FakeKiwix) -> None:
    other = root.checkout.path / "it is mine"
    root.run(f"mkdir '{other}'")
    setup = f"./setup.sh --port {root.port} --dir '{other}' wiki_en_all"
    code, output = root.run(setup)
    assert code == 1 and "Traceback" not in output and "Errno" not in output, output
    assert root.owner(str(other)) == "0:0"
    assert kiwix.ranges == []
    command = next(line.strip() for line in output.splitlines() if "chown" in line)
    assert command == f"chown 1000:1000 '{other}'"
    code, output = root.run(f"{command} && {setup}")
    assert code == 0, output
