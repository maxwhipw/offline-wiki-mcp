"""The downloader's command line."""

import argparse
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..format import format_bytes
from ..zimfile import is_archive, parse_zim_name
from .catalog import DEFAULT_CATALOG_URL, Catalog
from .curated import CURATED
from .fetch import Options, Plan, check_space, download, partial_target, plan_download
from .progress import Progress
from .verify import verify_file
from .web import UserError

EPILOG = """\
Names come from "list". Add ":version" to pick a version, for example wikipedia:maxi.
  mini   introductions only
  nopic  full text, no pictures
  maxi   full text and pictures

"get" and "verify" need the archive directory: --dir <path>, or OFFLINE_WIKI_DIR.
"""

SEARCH_LIMIT = 50


def main(argv: list[str] | None = None) -> int:
    """Runs one command and returns the exit code."""
    arguments = _parser().parse_args(argv)
    try:
        # OFFLINE_WIKI_CATALOG_URL is only useful for tests or a mirror of the catalogue.
        catalog = Catalog(os.environ.get("OFFLINE_WIKI_CATALOG_URL") or DEFAULT_CATALOG_URL)
        match arguments.command:
            case "list" if arguments.search is not None:
                return _search(catalog, arguments.search, arguments.lang)
            case "list":
                return _list(catalog)
            case "get":
                return _get(catalog, _directory(arguments.dir), arguments.names, arguments.dry_run)
            case _:
                return _verify(catalog, _directory(arguments.dir), arguments.files)
    except (UserError, OSError) as error:
        # OSError: a full disk, no permission. The message is enough.
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. A download resumes when you run the same command again.", file=sys.stderr)
        return 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="offline-wiki-download",
        description="Download offline archives (ZIM files) from Kiwix.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    directory = argparse.ArgumentParser(add_help=False)
    directory.add_argument("--dir", help="archive directory (default: OFFLINE_WIKI_DIR)")

    listing = commands.add_parser("list", help="show useful archives with their current sizes")
    listing.add_argument("--search", metavar="WORDS", help="search the whole Kiwix catalogue instead")
    listing.add_argument("--lang", metavar="CODE", help="with --search: only this language, for example eng")
    getting = commands.add_parser(
        "get", parents=[directory], help="download the newest release, or resume an interrupted download"
    )
    getting.add_argument("names", nargs="+", metavar="name")
    getting.add_argument(
        "--dry-run", action="store_true", help="show sizes and free disk space, download nothing"
    )
    verifying = commands.add_parser(
        "verify", parents=[directory], help="check archives on disk against Kiwix's checksums"
    )
    verifying.add_argument("files", nargs="*", metavar="file", help="default: every archive")
    return parser


def _directory(option: str | None) -> Path:
    path = option or os.environ.get("OFFLINE_WIKI_DIR")
    if not path:
        raise UserError("Where should archives go? Pass --dir <path> or set OFFLINE_WIKI_DIR.")
    return Path(path)


def _list(catalog: Catalog) -> int:
    with ThreadPoolExecutor(max_workers=6) as pool:
        found = list(pool.map(catalog.by_name, [archive.name for archive in CURATED]))
    for archive, releases in zip(CURATED, found, strict=True):
        # The default version first, then smallest to largest.
        releases.sort(key=lambda release: (release.flavour != (archive.flavour or ""), release.size))
        sizes = [f"{release.spec(archive.alias)} {format_bytes(release.size)}" for release in releases]
        first, *others = sizes or ["not in the catalogue right now"]
        also = f" (default)   also: {', '.join(others)}" if others else ""
        print(f"{archive.alias:<17} {archive.description}\n{'':<17} {first}{also}")
    print('\nDownload with: get <name...>   Find others with: list --search "<words>"')
    return 0


def _search(catalog: Catalog, text: str, language: str | None) -> int:
    result = catalog.search(text, language, SEARCH_LIMIT)
    for release in result.releases:
        print(f"{release.spec()}  {format_bytes(release.size)}  {release.release}")
        print(f"    {release.title}: {release.summary}")
    if not result.releases:
        print("Nothing found.")
    elif result.total > len(result.releases):
        print(f"\nShowing {len(result.releases)} of {result.total}. Add words or --lang to narrow it down.")
    return 0


def _get(catalog: Catalog, directory: Path, names: list[str], dry_run: bool) -> int:
    # Resolve everything before downloading anything: a typo shouldn't surface hours into the first one.
    releases = {release.file: release for release in map(catalog.resolve, names)}
    directory.mkdir(parents=True, exist_ok=True)
    plans: list[Plan] = []
    for release in releases.values():
        plan = plan_download(release, directory)
        if plan:
            plans.append(plan)
        else:
            print(f'{release.file} is already there, left alone. "verify" checks it.')
    _report_leftovers(directory, plans)
    if plans:
        for plan in plans:
            print(f"{plan.release.file}  {format_bytes(plan.release.size)}")
        remaining = sum(plan.remaining for plan in plans)
        free = shutil.disk_usage(directory).free
        print(f"To download: {format_bytes(remaining)}. Free disk space: {format_bytes(free)}.", flush=True)
    check_space(plans, directory)
    if dry_run:
        return 0

    failed = False
    for plan in plans:
        try:
            _download_with_progress(plan)
        except (UserError, OSError) as error:
            print(error, file=sys.stderr)
            failed = True
    return 1 if failed else 0


def _download_with_progress(plan: Plan) -> None:
    verb = f"Resuming at {format_bytes(plan.done)}:" if plan.done else "Downloading"
    print(f"{verb} {plan.release.file}. You can stop at any time, the same command resumes it.", flush=True)
    fetching = Progress("Downloading", sys.stderr)
    hashing = Progress("Verifying", sys.stderr)

    def on_hash_progress(done: int, total: int) -> None:
        fetching.clear()
        hashing.update(done, total)

    def on_retry(message: str, delay: float) -> None:
        fetching.clear()
        print(f"{message}. Trying again in {delay:.0f} s.", file=sys.stderr, flush=True)

    try:
        download(plan, Options(fetching.update, on_hash_progress, on_retry))
    finally:
        fetching.clear()
        hashing.clear()
    print(f"Verified and saved: {plan.release.file}", flush=True)


def _report_leftovers(directory: Path, plans: list[Plan]) -> None:
    """Mentions partials of other releases. They can be huge, and nothing will ever resume them."""
    current = {plan.partial.name for plan in plans}
    wanted = {parsed.stem for plan in plans if (parsed := parse_zim_name(plan.release.file))}
    for file in sorted(os.listdir(directory)):
        parsed = parse_zim_name(partial_target(file) or "")
        if parsed and parsed.stem in wanted and file not in current:
            print(f"Note: {file} is an unfinished download of another release. You can delete it.")


def _verify(catalog: Catalog, directory: Path, names: list[str]) -> int:
    present = sorted(file for file in os.listdir(directory) if is_archive(file))
    if missing := [name for name in names if name not in present]:
        raise UserError(f"Not in {directory}: {', '.join(missing)}")
    if not present:
        print(f"No archives in {directory}.")

    failed = False
    for file in names or present:
        hashing = Progress(f"Verifying {file}", sys.stderr)
        try:
            verdict = verify_file(catalog, directory / file, hashing.update)
        except (UserError, OSError) as error:
            label, detail, failed = "not checked", str(error), True
        else:
            labels = {"ok": "OK", "corrupt": "CORRUPT", "unverifiable": "can't verify"}
            label, detail = labels[verdict.status], verdict.detail
            failed = failed or verdict.status == "corrupt"
        hashing.clear()
        print(f"{label:<13} {file}{f' ({detail})' if detail else ''}", flush=True)
    return 1 if failed else 0
