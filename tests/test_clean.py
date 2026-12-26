from offline_wiki.server.clean import outline, page_to_markdown, section

from .make_zim import PENGUIN

MARKDOWN = page_to_markdown(PENGUIN)


def test_keeps_the_prose_and_drops_the_apparatus() -> None:
    assert MARKDOWN == (
        "# Penguin\n\nPenguins are flightless birds.\n\n## Diet\n\nThey eat krill and squid.\n\n"
        "### Hunting\n\nThey dive.\n\n## Range\n\nMostly the southern hemisphere."
    )


def test_keeps_tables() -> None:
    markdown = page_to_markdown("<table><tr><th>Height</th><td>1.1 m</td></tr></table>")
    assert "Height" in markdown and "1.1 m" in markdown


def test_dropped_sections_take_their_subsections_but_nothing_after() -> None:
    markdown = page_to_markdown("<h2>Notes</h2><p>a</p><h3>Citations</h3><p>b</p><h2>Legacy</h2><p>c</p>")
    assert markdown == "## Legacy\n\nc"
    wrapped = page_to_markdown("<section><h2>See also</h2><ul><li>a</li></ul></section><p>after</p>")
    assert wrapped == "after"


def test_a_heading_that_only_starts_like_a_dropped_one_stays() -> None:
    assert "Sources of energy" in page_to_markdown("<h2>Sources of energy</h2><p>Sun.</p>")


def test_only_real_headings_count_as_headings() -> None:
    markdown = "## Tags\n\n#hashtag\n####### seven\n\n## End\n\nx"
    assert outline(markdown).splitlines() == ["## Tags  (25 chars)", "## End  (3 chars)"]
    assert section(markdown, "Tags") == "## Tags\n\n#hashtag\n####### seven"
    assert section(markdown, "hashtag") is None


def test_outline_and_section() -> None:
    assert outline(MARKDOWN).splitlines()[1:3] == ["## Diet  (28 chars)", "### Hunting  (13 chars)"]
    diet = section(MARKDOWN, " diet ")
    assert diet == "## Diet\n\nThey eat krill and squid.\n\n### Hunting\n\nThey dive."
    assert section(MARKDOWN, "Range") == "## Range\n\nMostly the southern hemisphere."
    assert section(MARKDOWN, "Die") is None


def test_an_authors_list_of_books_stays() -> None:
    assert "Middlemarch" in page_to_markdown("<h2>Bibliography</h2><ul><li>Middlemarch</li></ul>")
