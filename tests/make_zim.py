"""Builds tiny real archives with libzim."""

from pathlib import Path

from libzim.writer import Creator, Hint, Item, StringProvider


class Page(Item):
    def __init__(self, path: str, title: str, body: str, mimetype: str = "text/html") -> None:
        super().__init__()
        self._path, self._title, self._mimetype = path, title, mimetype
        self._html = body if mimetype != "text/html" else f"<html><body>{body}</body></html>"

    def get_path(self) -> str:
        return self._path

    def get_title(self) -> str:
        return self._title

    def get_mimetype(self) -> str:
        return self._mimetype

    def get_contentprovider(self) -> StringProvider:
        return StringProvider(self._html)

    def get_hints(self) -> dict[Hint, int]:
        return {Hint.FRONT_ARTICLE: self._mimetype == "text/html"}


PENGUIN = """
<h1>Penguin</h1>
<p>Penguins are <a href="Bird">flightless birds</a>.<sup class="reference">[1]</sup></p>
<h2>Diet</h2><p>They eat krill and squid.</p>
<h3>Hunting</h3><p>They dive.</p>
<h2>Range</h2><p>Mostly the southern hemisphere.</p>
<h2>References</h2><p>A citation nobody needs.</p>
<table class="navbox"><tr><td>Navigation</td></tr></table>
"""


def make_zim(path: Path, pages: list[Page] | None = None, *, title: str = "Test", index: bool = True) -> Path:
    creator = Creator(path)
    creator.config_indexing(index, "eng")
    with creator:
        for page in pages or [Page("Penguin", "Penguin", PENGUIN)]:
            creator.add_item(page)
        creator.add_redirection("Pingu", "Pingu", "Penguin", {Hint.FRONT_ARTICLE: 1})
        creator.add_metadata("Title", title)
        creator.add_metadata("Language", "eng")
    return path
