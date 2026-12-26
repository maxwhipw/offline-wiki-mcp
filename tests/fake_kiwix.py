"""A local stand-in for the Kiwix catalogue and a mirror, with switches for misbehaving."""

import hashlib
import re
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from random import Random
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape


def body(size: int = 400_000, seed: int = 0) -> bytes:
    return Random(seed).randbytes(size)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class FakeArchive:
    name: str = "wiki_en_all"
    flavour: str = "nopic"
    release: str = "2026-10"
    body: bytes = body()
    digest: str | None = "real"
    """The checksum to publish. None publishes none."""
    listed: bool = True
    """False: still downloadable, but no longer in the catalogue."""

    @property
    def file(self) -> str:
        return "_".join(filter(None, (self.name, self.flavour, self.release))) + ".zim"

    @property
    def partial(self) -> str:
        return f"{self.file}.{sha256(self.body)}.part"


type Interruption = Callable[["_Handler", bytes], None]


@dataclass
class FakeKiwix:
    archives: list[FakeArchive]
    ignore_range: bool = False
    interruptions: list[Interruption] = field(default_factory=list[Interruption])
    """Each handles one archive request instead of the normal answer."""
    ranges: list[str | None] = field(default_factory=list[str | None])
    """The Range header of every archive request, in order."""
    user_agents: set[str | None] = field(default_factory=set[str | None])

    def __post_init__(self) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), type("Handler", (_Handler,), {"kiwix": self}))
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self.catalog_url = f"{self.url}/catalog"
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def feed(self, name: str | None) -> bytes:
        """Same layout as the real feed, including the size being rounded up to a whole KiB."""
        listed = [a for a in self.archives if a.listed and name in (None, a.name)]
        entries = "".join(
            f"""
  <entry>
    <title>Tom &amp; Jerry&#39;s wiki</title>
    <summary>A test archive</summary>
    <name>{a.name}</name>
    <flavour>{escape(a.flavour)}</flavour>
    <link type="text/html" href="https://example.org/content" />
    <author>
      <name>Somebody</name>
    </author>
    <link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim"
          href="{self.url}/zim/test/{escape(a.file)}.meta4" length="{-(-len(a.body) // 1024) * 1024}" />
  </entry>"""
            for a in listed
        )
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Filtered Entries</title>
  <totalResults>{len(listed)}</totalResults>{entries}
</feed>""".encode()


class _Handler(BaseHTTPRequestHandler):
    kiwix: FakeKiwix

    def log_message(self, format: str, *args: object) -> None:
        pass

    def answer(self, status: int, data: bytes = b"", **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        kiwix = self.kiwix
        kiwix.user_agents.add(self.headers.get("User-Agent"))
        url = urlsplit(self.path)
        if url.path == "/catalog":
            return self.answer(200, kiwix.feed(parse_qs(url.query).get("name", [None])[0]))
        requested = url.path.rsplit("/", 1)[-1]
        archive = next((a for a in kiwix.archives if requested in (a.file, f"{a.file}.sha256")), None)
        if archive is None:
            return self.answer(404)
        if requested.endswith(".sha256"):
            digest = sha256(archive.body) if archive.digest == "real" else archive.digest
            return self.answer(200, f"{digest}  {archive.file}\n".encode()) if digest else self.answer(404)
        if url.path.startswith("/zim/"):
            # Like the real server, hand the file itself to a mirror.
            return self.answer(302, Location=f"/mirror/{archive.file}")

        wanted = self.headers.get("Range")
        kiwix.ranges.append(wanted)
        if kiwix.interruptions:
            return kiwix.interruptions.pop(0)(self, archive.body)
        match = re.fullmatch(r"bytes=(\d+)-", wanted or "")
        if match is None or kiwix.ignore_range:
            return self.answer(200, archive.body)
        start, size = int(match[1]), len(archive.body)
        if start >= size:
            return self.answer(416, Content_Range=f"bytes */{size}")
        return self.answer(206, archive.body[start:], Content_Range=f"bytes {start}-{size - 1}/{size}")


def drop_after(count: int) -> Interruption:
    """Sends the first bytes of the file, then closes the connection."""

    def interrupt(handler: _Handler, data: bytes) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data[:count])
        handler.connection.shutdown(socket.SHUT_RDWR)

    return interrupt


def stall_after(count: int) -> Interruption:
    """Sends the first bytes of the file, then nothing more."""

    def interrupt(handler: _Handler, data: bytes) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data[:count])
        time.sleep(30)

    return interrupt


def send(status: int, data: bytes) -> Interruption:
    return lambda handler, _: handler.answer(status, data)
