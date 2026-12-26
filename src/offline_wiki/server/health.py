"""The container's health check: exits 0 when the server answers."""

import http.client
import sys

from .settings import Settings

MODULE = "offline_wiki.server.health"


def main() -> int:
    connection = http.client.HTTPConnection("127.0.0.1", Settings.from_environment().port, timeout=5)
    try:
        connection.request("GET", "/health")
        return 0 if connection.getresponse().status == 200 else 1
    except OSError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
