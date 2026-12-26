import fcntl
import os
import re
from dataclasses import replace
from pathlib import Path

import pytest

from offline_wiki.download.catalog import Catalog, parse_catalog
from offline_wiki.download.fetch import Options, Plan, check_space, download, plan_download
from offline_wiki.download.verify import Verdict, verify_file
from offline_wiki.download.web import UserError

from .fake_kiwix import FakeArchive, FakeKiwix, body, drop_after, send, sha256

ARCHIVE = FakeArchive()
OPTIONS = Options(free_bytes=lambda _: 10**12, retry_delays=(0, 0))


def make_plan(kiwix: FakeKiwix, directory: Path, partial: bytes | None = None) -> Plan:
    """Plans a download, optionally as if an earlier run had already fetched `partial`."""
    plan = plan_download(Catalog(kiwix.catalog_url).resolve("wiki_en_all"), directory)
    assert plan
    if partial is not None:
        plan.partial.write_bytes(partial)
    return plan


def assert_only_the_archive(directory: Path) -> None:
    assert os.listdir(directory) == [ARCHIVE.file]
    assert (directory / ARCHIVE.file).read_bytes() == ARCHIVE.body


def test_fresh_download(kiwix: FakeKiwix, tmp_path: Path) -> None:
    seen: list[tuple[int, int]] = []
    options = Options(lambda done, total: seen.append((done, total)), free_bytes=OPTIONS.free_bytes)
    download(make_plan(kiwix, tmp_path), options)
    assert_only_the_archive(tmp_path)
    assert kiwix.ranges == [None]
    assert kiwix.user_agents == {"zim-downloader/1.0"}
    assert seen[-1] == (400_000, 400_000)


def test_resumes_where_it_stopped(kiwix: FakeKiwix, tmp_path: Path) -> None:
    download(make_plan(kiwix, tmp_path, ARCHIVE.body[:150_000]), OPTIONS)
    assert_only_the_archive(tmp_path)
    assert kiwix.ranges == ["bytes=150000-"]


def test_finishes_a_partial_that_has_every_byte(kiwix: FakeKiwix, tmp_path: Path) -> None:
    download(make_plan(kiwix, tmp_path, ARCHIVE.body), OPTIONS)
    assert_only_the_archive(tmp_path)


def test_starts_over_when_the_partial_is_too_long(kiwix: FakeKiwix, tmp_path: Path) -> None:
    download(make_plan(kiwix, tmp_path, body(500_000, seed=1)), OPTIONS)
    assert_only_the_archive(tmp_path)


def test_a_416_that_does_not_say_the_size(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.interruptions = [send(416, b"")]
    download(make_plan(kiwix, tmp_path, ARCHIVE.body), OPTIONS)
    assert_only_the_archive(tmp_path)


def test_a_416_never_costs_an_unfinished_partial(kiwix: FakeKiwix, tmp_path: Path) -> None:
    # Large enough for the partial to be clearly incomplete.
    large = replace(ARCHIVE, body=body(3_000_000))
    kiwix.archives, kiwix.interruptions = [large], [send(416, b"")]
    download(make_plan(kiwix, tmp_path, large.body[:500_000]), OPTIONS)
    assert (tmp_path / large.file).read_bytes() == large.body
    assert kiwix.ranges == ["bytes=500000-", "bytes=500000-"]


def test_continues_by_itself_after_a_dropped_connection(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.interruptions = [drop_after(100_000), send(503, b"busy")]
    download(make_plan(kiwix, tmp_path), OPTIONS)
    assert_only_the_archive(tmp_path)
    assert kiwix.ranges == [None, "bytes=100000-", "bytes=100000-"]


def test_gives_up_eventually_and_keeps_the_partial(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.interruptions = [drop_after(100_000), drop_after(0), drop_after(0), drop_after(0)]
    plan = make_plan(kiwix, tmp_path)
    with pytest.raises(UserError, match="run the command again to resume"):
        download(plan, OPTIONS)
    assert os.listdir(tmp_path) == [ARCHIVE.partial]
    assert plan.done == 100_000


def test_server_that_ignores_range(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.ignore_range = True
    download(make_plan(kiwix, tmp_path, ARCHIVE.body[:150_000]), OPTIONS)
    assert_only_the_archive(tmp_path)


def test_interrupted_restart_keeps_the_partial(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.interruptions = [drop_after(1_000)]
    plan = make_plan(kiwix, tmp_path, ARCHIVE.body[:150_000])
    with pytest.raises(UserError, match="resume"):
        download(plan, replace(OPTIONS, retry_delays=()))
    assert plan.partial.read_bytes() == ARCHIVE.body[:150_000]


def test_checksum_mismatch_never_reaches_the_final_name(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.archives = [replace(ARCHIVE, digest="0" * 64)]
    with pytest.raises(UserError, match="failed its checksum"):
        download(make_plan(kiwix, tmp_path), OPTIONS)
    assert os.listdir(tmp_path) == []


def test_never_resumes_other_contents_under_the_same_name(kiwix: FakeKiwix, tmp_path: Path) -> None:
    make_plan(kiwix, tmp_path, ARCHIVE.body[:150_000])
    republished = replace(ARCHIVE, body=body(seed=1))
    kiwix.archives = [republished]
    download(make_plan(kiwix, tmp_path), OPTIONS)
    assert kiwix.ranges == [None]
    assert (tmp_path / ARCHIVE.file).read_bytes() == republished.body


def test_insufficient_disk(kiwix: FakeKiwix, tmp_path: Path) -> None:
    nearly_full = Options(free_bytes=lambda _: 500_000_000 + 100_000)
    plan = make_plan(kiwix, tmp_path)
    with pytest.raises(UserError, match="Not enough disk space"):
        check_space([plan], tmp_path, nearly_full)
    assert kiwix.ranges == []
    assert os.listdir(tmp_path) == []
    # Checked again per archive, because an earlier one in the queue may have used the space.
    with pytest.raises(UserError, match="Not enough disk space"):
        download(plan, nearly_full)
    # What's already downloaded doesn't count as space still needed.
    check_space([make_plan(kiwix, tmp_path, ARCHIVE.body[:350_000])], tmp_path, nearly_full)


def test_leaves_an_existing_file_alone(kiwix: FakeKiwix, tmp_path: Path) -> None:
    (tmp_path / ARCHIVE.file).write_text("mine")
    assert plan_download(Catalog(kiwix.catalog_url).resolve("wiki_en_all"), tmp_path) is None
    assert (tmp_path / ARCHIVE.file).read_text() == "mine"


def test_refuses_what_it_could_not_verify(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.archives = [replace(ARCHIVE, digest=None)]
    with pytest.raises(UserError, match="no checksum"):
        make_plan(kiwix, tmp_path)
    kiwix.archives = [replace(ARCHIVE, digest="<html>")]
    with pytest.raises(UserError, match="doesn't contain a SHA-256"):
        make_plan(kiwix, tmp_path)


def test_refuses_a_file_nothing_like_the_catalogues_size(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.interruptions = [send(200, bytes(3_000_000))]
    plan = make_plan(kiwix, tmp_path, ARCHIVE.body[:150_000])
    with pytest.raises(UserError, match="the catalogue says"):
        download(plan, OPTIONS)
    assert plan.done == 150_000


def test_two_runs_never_share_a_partial(kiwix: FakeKiwix, tmp_path: Path) -> None:
    plan = make_plan(kiwix, tmp_path, b"")
    with plan.partial.open("rb") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(UserError, match="already running"):
            download(plan, OPTIONS)
    download(plan, OPTIONS)
    assert_only_the_archive(tmp_path)


def test_resolve_picks_the_newest_release(kiwix: FakeKiwix) -> None:
    kiwix.archives = [replace(ARCHIVE, release=r) for r in ("2026-02", "2026-10a", "2026-10", "2025-12")]
    catalog = Catalog(kiwix.catalog_url)
    assert catalog.resolve("wiki_en_all").release == "2026-10a"
    assert catalog.resolve("wiki_en_all:nopic").release == "2026-10a"


def test_resolve_asks_when_there_are_several_versions(kiwix: FakeKiwix) -> None:
    kiwix.archives = [ARCHIVE, replace(ARCHIVE, flavour="maxi"), replace(ARCHIVE, name="wiki2", flavour="")]
    catalog = Catalog(kiwix.catalog_url)
    with pytest.raises(UserError, match=r"(?s)several versions.*wiki_en_all:nopic.*wiki_en_all:maxi"):
        catalog.resolve("wiki_en_all")
    with pytest.raises(UserError, match='no version "mini"'):
        catalog.resolve("wiki_en_all:mini")
    with pytest.raises(UserError, match='No archive is called "nope"'):
        catalog.resolve("nope")
    assert catalog.resolve("wiki_en_all:maxi").flavour == "maxi"
    assert catalog.resolve("wiki2").spec() == "wiki2"


def test_short_names_have_a_default_version(kiwix: FakeKiwix) -> None:
    kiwix.archives = [replace(ARCHIVE, name="wikipedia_en_all", flavour=f) for f in ("maxi", "nopic")]
    catalog = Catalog(kiwix.catalog_url)
    assert catalog.resolve("wikipedia").flavour == "nopic"
    assert catalog.resolve("wikipedia:maxi").flavour == "maxi"


def test_catalogue_answers_are_checked(kiwix: FakeKiwix) -> None:
    catalog = Catalog(kiwix.catalog_url)
    assert catalog.search("tom", None, 5).releases[0].title == "Tom & Jerry's wiki"
    kiwix.archives = [replace(ARCHIVE, flavour="..\\evil")]
    with pytest.raises(UserError, match="Unexpected catalogue entry"):
        catalog.resolve("wiki_en_all")
    with pytest.raises(UserError, match="expected format"):
        Catalog(f"{kiwix.url}/zim/test/{kiwix.archives[0].file}.sha256").by_name("x")
    with pytest.raises(UserError, match="http"):
        Catalog("file:///etc/passwd")


def test_an_absurd_size_in_the_catalogue(kiwix: FakeKiwix) -> None:
    kiwix.archives = [ARCHIVE]
    feed = re.sub(r'length="\d+"', f'length="{"9" * 5000}"', kiwix.feed(None).decode())
    with pytest.raises(UserError, match="Unexpected catalogue entry"):
        parse_catalog(feed)


def test_verify(kiwix: FakeKiwix, tmp_path: Path) -> None:
    older = replace(ARCHIVE, release="2026-07", body=body(1000), listed=False)
    dropped = replace(older, release="2025-01", digest=None)
    kiwix.archives = [ARCHIVE, older, dropped]
    catalog = Catalog(kiwix.catalog_url)

    def verdict(file: str, contents: bytes) -> Verdict:
        (tmp_path / file).write_bytes(contents)
        return verify_file(catalog, tmp_path / file, lambda _done, _total: None)

    assert verdict(ARCHIVE.file, ARCHIVE.body).status == "ok"
    assert verdict(older.file, older.body).status == "ok"
    damaged = verdict(older.file, b"damaged")
    assert damaged.status == "corrupt"
    assert sha256(older.body) in damaged.detail
    assert verdict(dropped.file, b"").status == "unverifiable"
    assert verdict("unknown_en_all_2020-01.zim", b"").status == "unverifiable"
    assert verdict("my own.zim", b"").status == "unverifiable"
