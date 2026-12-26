"""How Kiwix names archive files: `<book>_<YYYY-MM>.zim`, sometimes with a letter after the month."""

import re
from typing import NamedTuple

# No path separator can match, so a name from the network can't leave the archive directory.
_ZIM_FILE = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)_([0-9]{4}-[0-9]{2}[a-z]?)\.zim")


class ZimName(NamedTuple):
    stem: str
    """The part that stays the same across releases."""
    release: str
    """`YYYY-MM` plus an optional letter, so releases sort as plain text."""


def is_archive(file: str) -> bool:
    """Hidden files don't count: macOS leaves a `._<name>.zim` next to files it copies to some disks."""
    return file.endswith(".zim") and not file.startswith(".")


def parse_zim_name(file: str) -> ZimName | None:
    match = _ZIM_FILE.fullmatch(file)
    return ZimName(match[1], match[2]) if match else None
