"""Re-checking archives that are already on disk."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urljoin

from ..zimfile import parse_zim_name
from .catalog import Catalog, Release, published_sha256
from .fetch import OnProgress, sha256_of


@dataclass(frozen=True)
class Verdict:
    status: Literal["ok", "corrupt", "unverifiable"]
    """`unverifiable`: nothing to compare against. Says nothing about whether the file is good."""
    detail: str = ""


def verify_file(catalog: Catalog, path: Path, on_progress: OnProgress) -> Verdict:
    """Checks one archive against the checksum Kiwix publishes for it."""
    book = _find_book(catalog, path.name)
    if book is None:
        return Verdict("unverifiable", "not in the Kiwix catalogue under this filename")
    # Releases of one archive sit in the same folder, so this also finds older ones still published.
    expected = published_sha256(urljoin(book.url, quote(path.name)))
    if expected is None:
        return Verdict("unverifiable", "Kiwix no longer publishes a checksum for this release")
    actual = sha256_of(path, on_progress)
    if actual != expected:
        return Verdict("corrupt", f"expected {expected}, got {actual}")
    return Verdict("ok")


def _find_book(catalog: Catalog, file: str) -> Release | None:
    """Finds the catalogue entry for a file of any release."""
    parsed = parse_zim_name(file)
    if parsed is None:
        return None
    # Filenames are `<name>_<release>` or `<name>_<flavour>_<release>`, and names contain "_" too.
    for name in (parsed.stem, parsed.stem.rpartition("_")[0]):
        for release in catalog.by_name(name) if name else []:
            found = parse_zim_name(release.file)
            if found and found.stem == parsed.stem:
                return release
    return None
