"""The Kiwix catalogue: which archives exist, how big they are and where they live."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree

from ..format import format_bytes
from ..zimfile import parse_zim_name
from .curated import CURATED
from .web import NetworkError, UserError, get_text

DEFAULT_CATALOG_URL = "https://opds.library.kiwix.org/catalog/v2/entries"

_ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass(frozen=True)
class Release:
    """One downloadable archive file."""

    name: str
    flavour: str
    title: str
    summary: str
    size: int
    """From the catalogue, which rounds up to a whole KiB. The server's Content-Length is exact."""
    url: str
    file: str
    release: str

    def spec(self, name: str | None = None) -> str:
        """What to type to get this release, optionally under a short name."""
        name = name or self.name
        return f"{name}:{self.flavour}" if self.flavour else name


@dataclass(frozen=True)
class SearchResult:
    total: int
    releases: list[Release]


def parse_catalog(xml: str) -> SearchResult:
    try:
        # A feed can't define entities that blow up in memory: expat limits their expansion.
        feed = ElementTree.fromstring(xml)  # noqa: S314
        total = int(feed.findtext(f"{_ATOM}totalResults", ""))
    except (ElementTree.ParseError, ValueError) as error:
        raise UserError("The catalogue's answer wasn't in the expected format.") from error
    return SearchResult(total, [_parse_entry(entry) for entry in feed.iter(f"{_ATOM}entry")])


def _parse_entry(entry: ElementTree.Element) -> Release:
    def text(tag: str) -> str:
        return (entry.findtext(f"{_ATOM}{tag}") or "").strip()

    link = next((el for el in entry.iter(f"{_ATOM}link") if el.get("type") == "application/x-zim"), None)
    metalink = link.get("href", "") if link is not None else ""
    size = link.get("length", "") if link is not None else ""
    url = metalink.removesuffix(".meta4")
    file = url.rsplit("/", 1)[-1]
    parsed = parse_zim_name(file)
    name = text("name")
    if not (
        name and parsed and size.isdecimal() and len(size) < 20 and urlsplit(url).scheme in ("http", "https")
    ):
        raise UserError(f"Unexpected catalogue entry: name {name!r}, link {metalink!r}, size {size!r}")
    return Release(
        name, text("flavour"), text("title"), text("summary"), int(size), url, file, parsed.release
    )


class Catalog:
    def __init__(self, url: str = DEFAULT_CATALOG_URL) -> None:
        if urlsplit(url).scheme not in ("http", "https"):
            raise UserError(f"The catalogue address must start with http:// or https://, not {url!r}")
        self._url = url

    def by_name(self, name: str) -> list[Release]:
        """Every flavour of one archive, matched on its exact catalogue name."""
        return self._query(name=name, count="-1").releases

    def search(self, text: str, language: str | None, count: int) -> SearchResult:
        return self._query(q=text, count=str(count), **({"lang": language} if language else {}))

    def resolve(self, spec: str) -> Release:
        """Turns what the user typed into the newest matching release.

        A spec is a short name or a catalogue name, either with an optional `:flavour`.
        """
        typed_name, colon, typed_flavour = spec.partition(":")
        curated = next((archive for archive in CURATED if archive.alias == typed_name.lower()), None)
        name = curated.name if curated else typed_name
        releases = self.by_name(name) if name else []
        if not releases:
            raise UserError(f'No archive is called "{typed_name}". Find names with: list --search "<words>"')

        flavour = typed_flavour if colon else curated.flavour if curated else None
        candidates = [release for release in releases if flavour is None or release.flavour == flavour]
        if len({release.flavour for release in candidates}) != 1:
            problem = (
                f'"{typed_name}" comes in several versions'
                if candidates
                else f'"{typed_name}" has no version "{flavour}"'
            )
            choices = "\n".join(f"  {r.spec(typed_name)}  {format_bytes(r.size)}" for r in releases)
            raise UserError(f"{problem}. Pick one of:\n{choices}")
        return newest(candidates)

    def _query(self, **parameters: str) -> SearchResult:
        xml = get_text(f"{self._url}?{urlencode(parameters)}")
        if xml is None:
            raise NetworkError(f"The catalogue wasn't found at {self._url}")
        return parse_catalog(xml)


def newest(releases: Iterable[Release]) -> Release:
    return max(releases, key=lambda release: release.release)


def published_sha256(zim_url: str) -> str | None:
    """The SHA-256 Kiwix publishes next to an archive, or None if it publishes none."""
    text = get_text(f"{zim_url}.sha256")
    if text is None:
        return None
    match = re.match(r"([0-9a-fA-F]{64})(?:\s|$)", text)
    if not match:
        raise UserError(f"{zim_url}.sha256 doesn't contain a SHA-256 checksum.")
    return match[1].lower()
