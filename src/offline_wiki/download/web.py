"""HTTP requests, with failures sorted into "try again" and "tell the user"."""

import http.client
import urllib.error
import urllib.request
from urllib.parse import urlsplit

# Deliberately generic: identifies neither the user nor the machine.
USER_AGENT = "zim-downloader/1.0"
# Applies to connecting and to each wait for more data, not to the whole request.
STALL_SECONDS = 60


class UserError(Exception):
    """An expected failure with a message meant for the user, shown without a traceback."""


class NetworkError(UserError):
    """A failure on the way to the server that may go away on a retry."""


class _ReturnEveryStatus(urllib.request.HTTPErrorProcessor):
    """Follows redirects as usual, but hands back 4xx and 5xx answers instead of raising them."""

    def http_response(
        self, request: urllib.request.Request, response: http.client.HTTPResponse
    ) -> http.client.HTTPResponse:
        return super().http_response(request, response) if 300 <= response.status < 400 else response

    https_response = http_response


_opener = urllib.request.build_opener(_ReturnEveryStatus)


def get(url: str, headers: dict[str, str] | None = None) -> http.client.HTTPResponse:
    """Sends a GET request. Any HTTP status is returned, not raised.

    Follows redirects, because Kiwix hands file requests to a mirror.
    """
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})  # noqa: S310
    try:
        return _opener.open(request, timeout=STALL_SECONDS)
    except (OSError, http.client.HTTPException) as error:
        reason = error.reason if isinstance(error, urllib.error.URLError) else error
        raise NetworkError(f"Could not reach {urlsplit(url).netloc}: {reason}") from error


def read_some(response: http.client.HTTPResponse, limit: int) -> bytes:
    """Returns what has arrived, without waiting for `limit` bytes. Empty at the end."""
    try:
        return response.read1(limit)
    except (OSError, http.client.HTTPException) as error:
        raise NetworkError(f"The connection dropped: {error or type(error).__name__}") from error


def get_text(url: str) -> str | None:
    """Fetches a small text document. None when the server says it doesn't exist."""
    with get(url) as response:
        if response.status in (404, 410):
            return None
        if response.status != 200:
            raise NetworkError(f"{url} answered HTTP {response.status}")
        return b"".join(iter(lambda: read_some(response, 1 << 16), b"")).decode("utf-8", "replace")
