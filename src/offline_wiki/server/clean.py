"""Turns an archived page into lean markdown.

The prose, the infobox and tables are kept. Citations, navboxes, edit links, hyperlink markup and the
sections named in _DROP_SECTIONS are dropped.
"""

import re

import html2text
from bs4 import BeautifulSoup, Tag
from bs4.element import PageElement

# Not "Bibliography": in an article about an author that is the list of their books.
_DROP_SECTIONS = re.compile(
    r"(references|notes|external links|further reading|see also|citations|sources|footnotes|"
    r"notes and references|explanatory notes|works cited|references and notes)",
    re.IGNORECASE,
)
_DROP_ELEMENTS = ", ".join(
    [
        "sup.reference",
        "sup.noprint",
        ".mw-editsection",
        ".navbox",
        ".navbox-styles",
        ".reflist",
        "ol.references",
        ".mw-references-wrap",
        ".sistersitebox",
        ".noprint",
        "style",
        "script",
        "link",
        "meta",
        ".mw-empty-elt",
        "#footer",
        ".authority-control",
    ]
)
_HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
_HEADING_LINE = re.compile(r"(#{1,6}) +(.*)")


def page_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.select(_DROP_ELEMENTS):
        element.decompose()
    for heading in soup.find_all(_HEADINGS):
        # An earlier section's removal may have taken this heading with it.
        if not heading.decomposed and _DROP_SECTIONS.fullmatch(heading.get_text(" ", strip=True)):
            _drop_section(heading)

    converter = html2text.HTML2Text(bodywidth=0)
    converter.ignore_links = True
    converter.ignore_images = True
    converter.ignore_emphasis = True
    converter.unicode_snob = True
    markdown = converter.handle(str(soup))
    markdown = markdown.split("This article is issued from Wikipedia")[0]
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    return re.sub(r"\n{3,}", "\n\n", markdown).strip()


def _drop_section(heading: Tag) -> None:
    """Removes a heading and everything that belongs to it."""
    for wrapper in ("details", "section"):
        box = heading.find_parent(wrapper)
        if box is not None and box.find(_HEADINGS) is heading:
            box.decompose()
            return
    level = _level(heading)
    node: PageElement | None = heading.next_sibling
    heading.decompose()
    while node is not None and not (
        isinstance(node, Tag) and node.name in _HEADINGS and _level(node) <= level
    ):
        following = node.next_sibling
        node.extract()
        node = following


def _level(heading: Tag) -> int:
    return int(heading.name[1])


def outline(markdown: str) -> str:
    """The headings with the size of each section, for choosing what to read."""
    sections: list[tuple[str, int]] = []
    for line in markdown.splitlines():
        if _HEADING_LINE.fullmatch(line):
            sections.append((line, 0))
        elif sections:
            heading, size = sections[-1]
            sections[-1] = (heading, size + len(line) + 1)
    return "\n".join(f"{heading}  ({size} chars)" for heading, size in sections)


def section(markdown: str, name: str) -> str | None:
    """One section with its subsections, by heading text in any case. None if there is no such heading."""
    lines = markdown.splitlines()
    wanted = name.strip().lower()
    start, level = None, 0
    for index, line in enumerate(lines):
        match = _HEADING_LINE.fullmatch(line)
        if not match:
            continue
        if start is None:
            if match[2].strip().lower() == wanted:
                start, level = index, len(match[1])
        elif len(match[1]) <= level:
            return "\n".join(lines[start:index]).strip()
    return None if start is None else "\n".join(lines[start:]).strip()
