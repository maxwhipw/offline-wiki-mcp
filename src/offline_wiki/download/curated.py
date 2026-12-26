"""The short list a newcomer picks from."""

from typing import NamedTuple


class CuratedArchive(NamedTuple):
    alias: str
    """Short name for the command line."""
    name: str
    """Exact name in the Kiwix catalogue."""
    description: str
    flavour: str | None = None
    """Version fetched when the user doesn't pick one. None for archives that have only one."""


# The defaults are the full text without pictures: a text-only reader has no use for the images.
CURATED = (
    CuratedArchive("wikipedia", "wikipedia_en_all", "The full English Wikipedia", "nopic"),
    CuratedArchive(
        "simple-wikipedia",
        "wikipedia_en-simple_all",
        "Wikipedia in simple English: shorter and far smaller",
        "nopic",
    ),
    CuratedArchive(
        "wiktionary", "wiktionary_en_all", "Dictionary: definitions, etymology, translations", "nopic"
    ),
    CuratedArchive("wikiquote", "wikiquote_en_all", "Quotations with their sources", "nopic"),
    CuratedArchive(
        "wikisource", "wikisource_en_all", "Primary texts: books, speeches, historical documents", "nopic"
    ),
    CuratedArchive("ifixit", "ifixit_en_all", "Repair guides for electronics, appliances and more"),
    CuratedArchive("superuser", "superuser.com_en_all", "Stack Exchange Q&A for computer power users"),
    CuratedArchive("askubuntu", "askubuntu.com_en_all", "Stack Exchange Q&A about Ubuntu"),
    CuratedArchive("unix", "unix.stackexchange.com_en_all", "Stack Exchange Q&A about Linux and Unix"),
    CuratedArchive("diy", "diy.stackexchange.com_en_all", "Stack Exchange Q&A about home improvement"),
    CuratedArchive("cooking", "cooking.stackexchange.com_en_all", "Stack Exchange Q&A about cooking"),
)
