# Development

Needs [uv](https://docs.astral.sh/uv/), which fetches the right Python itself.

```
scripts/check.sh                       # every gate below; must pass before a push
uv run pytest -m container             # builds the image and tests it with Docker, on a spare port
uv run offline-wiki-download --help    # the downloader
OFFLINE_WIKI_DIR=archives uv run python -m offline_wiki.server
```

## Gates

| Tool | Checks |
|---|---|
| `ruff format --check`, `ruff check` | Formatting, plus likely mistakes and insecure calls |
| `shellcheck` | Mistakes in shell scripts |
| `pyright` | Types, in strict mode |
| `pytest` | Behaviour. Tests use a local fake Kiwix server and tiny archives built on the spot, never the network |

To suppress a finding, do it on that one line and say why. Pin exact versions that are at least a week old, and list
the licence of every new dependency in `NOTICE.md`.

## Server (`src/offline_wiki/server/`)

- `app.py` defines the tools and checks access; `archives.py` reads and searches; `clean.py` turns a page into
  markdown; `guard.py` stops forgotten `docker exec` jobs; `settings.py` reads the environment.
- Archive work runs in worker processes. libzim holds Python's global lock while it reads and searches, so in the
  server's own process one slow search would freeze every other call and the health check. A call that runs
  for over 60 seconds loses its worker. One that waits over 30 seconds for its turn is told the server is busy.
- `wiki_find` and `wiki_read` have existing clients. Keep their parameter names, defaults and output format.
- The guard recognises exec jobs by their session, because Docker starts each in a new one. It only runs when the
  server is in the container's first session, so running the server on your own machine is safe. It can't stop jobs
  started with `docker exec -u 0`: a server that isn't root may not signal root's processes. It logs them instead.
- The image, `uv` and Python are pinned by digest in `Dockerfile` and `compose.yaml`.

## Setup script

`setup.sh` never interprets `.env` itself. It asks `docker compose config`, so that `~`, comments, quotes and
variables from the environment mean the same to both. Run as root, it changes
the owner only of what it created and of the checkout's own `archives/`.

## Downloader (`src/offline_wiki/download/`)

Standard library only.

- `catalog.py` reads the Kiwix catalogue and resolves names; `curated.py` is the short list; `fetch.py` downloads;
  `verify.py` re-checks; `cli.py` is the command line.
- A download is written to `<file>.zim.<sha256>.part` and renamed once its checksum matches. The checksum in the
  name is what stops a partial from being resumed with a different release.
- The catalogue's sizes are rounded up to a whole KiB. The exact size comes from the server's headers.
- Checksums come from Kiwix's own server, the archives from a mirror.
- `OFFLINE_WIKI_CATALOG_URL` points the downloader at another catalogue. The tests use it.
