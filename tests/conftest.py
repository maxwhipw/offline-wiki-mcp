from collections.abc import Iterator

import pytest

from .fake_kiwix import FakeArchive, FakeKiwix


@pytest.fixture
def kiwix() -> Iterator[FakeKiwix]:
    server = FakeKiwix([FakeArchive()])
    yield server
    server.close()
