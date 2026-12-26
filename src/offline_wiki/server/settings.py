import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    directory: Path
    port: int = 8000
    token: str = ""
    """When set, clients must send it as a bearer token."""
    allowed_hosts: tuple[str, ...] = ()
    """Names besides localhost that clients may use to reach the server."""
    exec_limit: float = 0
    """Seconds a `docker exec` job may run. 0 is no limit; the image sets a real one."""
    max_chars: int = 500_000
    """The most text one call returns."""

    @staticmethod
    def from_environment(env: Mapping[str, str] = os.environ) -> "Settings":
        def number(name: str, default: int) -> int:
            value = env.get(name) or str(default)
            if not value.isdecimal():
                raise SystemExit(f"{name} must be a whole number, not {value!r}")
            return int(value)

        hosts = env.get("OFFLINE_WIKI_ALLOWED_HOSTS", "").split(",")
        return Settings(
            directory=Path(env.get("OFFLINE_WIKI_DIR") or "."),
            port=number("OFFLINE_WIKI_LISTEN_PORT", Settings.port),
            token=env.get("OFFLINE_WIKI_TOKEN", "").strip(),
            allowed_hosts=tuple(host.strip().lower() for host in hosts if host.strip()),
            exec_limit=number("OFFLINE_WIKI_EXEC_LIMIT", 0),
            max_chars=max(1000, number("OFFLINE_WIKI_MAX_CHARS", Settings.max_chars)),
        )
