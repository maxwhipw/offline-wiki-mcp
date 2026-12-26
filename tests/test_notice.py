from importlib.metadata import distributions
from pathlib import Path


def test_every_installed_package_is_in_the_notice() -> None:
    notice = (Path(__file__).parent.parent / "NOTICE.md").read_text()
    installed = {package.name.lower().replace("_", "-") for package in distributions()}
    assert [name for name in sorted(installed - {"offline-wiki-mcp"}) if f"| {name} |" not in notice] == []
