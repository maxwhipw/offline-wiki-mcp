"""The downloader as a user runs it: a separate process."""

import os
import subprocess
import sys
import time
from pathlib import Path

from .fake_kiwix import FakeArchive, FakeKiwix, stall_after

ARCHIVE = FakeArchive()


def start(kiwix: FakeKiwix, directory: Path, *arguments: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", "offline_wiki.download", *arguments],
        env={**os.environ, "OFFLINE_WIKI_DIR": str(directory), "OFFLINE_WIKI_CATALOG_URL": kiwix.catalog_url},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def run(kiwix: FakeKiwix, directory: Path, *arguments: str) -> tuple[int, str]:
    process = start(kiwix, directory, *arguments)
    output, _ = process.communicate(timeout=30)
    return process.returncode, output


def test_a_killed_download_resumes_with_the_same_command(kiwix: FakeKiwix, tmp_path: Path) -> None:
    kiwix.interruptions = [stall_after(150_000)]
    process = start(kiwix, tmp_path, "get", "wiki_en_all")
    partial = tmp_path / ARCHIVE.partial
    deadline = time.monotonic() + 20
    # Data is written in chunks as it arrives, so wait until some of it is on disk.
    while not (partial.exists() and partial.stat().st_size) and time.monotonic() < deadline:
        time.sleep(0.02)
    process.kill()
    process.communicate()
    kept = partial.stat().st_size
    assert 0 < kept <= 150_000

    code, output = run(kiwix, tmp_path, "get", "wiki_en_all")
    assert code == 0, output
    assert "Resuming" in output
    assert kiwix.ranges == [None, f"bytes={kept}-"]
    assert os.listdir(tmp_path) == [ARCHIVE.file]
    assert (tmp_path / ARCHIVE.file).read_bytes() == ARCHIVE.body

    code, output = run(kiwix, tmp_path, "get", "wiki_en_all")
    assert (code, "left alone" in output) == (0, True)


def test_dry_run_shows_sizes_and_downloads_nothing(kiwix: FakeKiwix, tmp_path: Path) -> None:
    (tmp_path / ARCHIVE.partial).write_bytes(ARCHIVE.body[:150_000])
    code, output = run(kiwix, tmp_path, "get", "--dry-run", "wiki_en_all")
    assert code == 0
    assert f"{ARCHIVE.file}  400 kB" in output
    assert "To download: 250 kB. Free disk space: " in output
    assert kiwix.ranges == []
    assert os.listdir(tmp_path) == [ARCHIVE.partial]


def test_verify_exit_codes(kiwix: FakeKiwix, tmp_path: Path) -> None:
    (tmp_path / "old_en_all_2020-01.zim").write_text("whatever")
    code, output = run(kiwix, tmp_path, "verify")
    assert (code, "can't verify" in output) == (0, True)
    (tmp_path / f"._{ARCHIVE.file}").write_text("macOS metadata")
    assert "._" not in run(kiwix, tmp_path, "verify")[1]
    (tmp_path / ARCHIVE.file).write_text("damaged")
    code, output = run(kiwix, tmp_path, "verify")
    assert (code, "CORRUPT" in output) == (1, True)


def test_leftover_partials_of_other_releases_are_mentioned(kiwix: FakeKiwix, tmp_path: Path) -> None:
    leftover = f"wiki_en_all_nopic_2025-01.zim.{'a' * 64}.part"
    (tmp_path / leftover).write_text("old")
    code, output = run(kiwix, tmp_path, "get", "wiki_en_all")
    assert code == 0
    assert f"{leftover} is an unfinished download of another release" in output
    assert (tmp_path / leftover).exists()


def test_mistakes_get_a_message_not_a_traceback(kiwix: FakeKiwix, tmp_path: Path) -> None:
    for arguments in (
        ["get"],
        ["get", "nope"],
        ["frobnicate"],
        ["verify", "missing.zim"],
        ["list", "--bogus"],
    ):
        code, output = run(kiwix, tmp_path, *arguments)
        assert code in (1, 2)
        assert output and "Traceback" not in output
    kiwix.close()
    code, output = run(kiwix, tmp_path, "list")
    assert code == 1
    assert "Could not reach" in output and "Traceback" not in output
