# Third-party software

This project is licensed under GPL-3.0-or-later (see `LICENSE`), because it loads libzim and html2text, which are.
Everything below keeps its own licence. Exact versions are in `uv.lock`, exact images in `Dockerfile` and `compose.yaml`.

## In the image

| Python package | Licence |
|---|---|
| annotated-types | MIT |
| anyio | MIT |
| attrs | MIT |
| beautifulsoup4 | MIT |
| cffi | MIT-0 |
| click | BSD-3-Clause |
| cryptography | Apache-2.0 OR BSD-3-Clause |
| h11 | MIT |
| html2text | GPL-3.0-or-later |
| httpcore2 | BSD-3-Clause |
| httpx2 | BSD-3-Clause |
| idna | BSD-3-Clause |
| jsonschema | MIT |
| jsonschema-specifications | MIT |
| libzim | GPL-3.0-or-later |
| mcp | MIT |
| mcp-types | MIT |
| opentelemetry-api | Apache-2.0 |
| pycparser | BSD-3-Clause |
| pydantic | MIT |
| pydantic-core | MIT |
| pyjwt | MIT |
| python-multipart | Apache-2.0 |
| referencing | MIT |
| rpds-py | MIT |
| soupsieve | MIT |
| sse-starlette | BSD-3-Clause |
| starlette | BSD-3-Clause |
| truststore | MIT |
| typing-extensions | PSF-2.0 |
| typing-inspection | MIT |
| uvicorn | BSD-3-Clause |

The libzim package contains compiled copies of the C++ library libzim and of Xapian (both GPL-2.0-or-later), and of
ICU (Unicode licence), Zstandard (BSD-3-Clause) and liblzma (public domain). Its source is at <https://github.com/openzim/python-libzim>.
Each package's licence text is in its `.dist-info` directory in the image.

| Base image | Contents |
|---|---|
| `python:3.13-slim-trixie` | Python (PSF-2.0) on Debian. Licences of the Debian packages are in `/usr/share/doc` |
| `ghcr.io/astral-sh/uv` | uv (MIT OR Apache-2.0). Used to build the image, not part of it |

## Optional services

Separate programs that run in their own containers. They are downloaded only when you turn them on.

| Image | Licence |
|---|---|
| `ghcr.io/kiwix/kiwix-tools` (`web`) | GPL-3.0-or-later |
| `ghcr.io/cameronrye/openzim-mcp` (`full`) | MIT, and it contains libzim and html2text (GPL-3.0-or-later) |

## Development only

| Python package | Licence |
|---|---|
| iniconfig | MIT |
| nodeenv | BSD-3-Clause |
| packaging | Apache-2.0 OR BSD-2-Clause |
| pluggy | MIT |
| pygments | BSD-2-Clause |
| pyright | MIT |
| pytest | MIT |
| ruff | MIT |
| shellcheck-py | MIT, and it contains ShellCheck (GPL-3.0-or-later) |

## Archives

The archives you download are not part of this project. Each has its own licence, usually named on its pages.
