"""The library must not depend on the integration, so that it can be split out."""

import ast
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from custom_components.saj_as1 import api

FOLDER = Path(api.__file__).parent
SOURCES = sorted(FOLDER.rglob("*.py"))


def outside_imports(source: str) -> set[str]:
    """Return what a file of the package imports from outside it.

    That is anything not in the standard library, and relative imports that climb out.
    """
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level != 1:
            names.add("." * node.level + (node.module or ""))
    return {name for name in names if name.split(".")[0] not in sys.stdlib_module_names}


@pytest.mark.parametrize(
    ("source", "outside"),
    [
        ("from homeassistant.core import HomeAssistant", {"homeassistant.core"}),
        ("import modbus_connection", {"modbus_connection"}),
        ("def f():\n    from ..const import DOMAIN", {"..const"}),
        ("from .. import const", {".."}),
        (
            "from custom_components.saj_as1.const import DOMAIN",
            {"custom_components.saj_as1.const"},
        ),
        ("import asyncio\nfrom collections.abc import Mapping", set()),
        ("from .models import SajData\nfrom . import client", set()),
    ],
)
def test_the_check_sees_every_way_out(source: str, outside: set[str]) -> None:
    assert outside_imports(source) == outside


def test_only_the_standard_library_is_imported() -> None:
    assert len(SOURCES) == 16
    found = {
        path.name: outside
        for path in SOURCES
        if (outside := outside_imports(path.read_text(encoding="utf-8")))
    }
    assert found == {}


def test_it_works_on_its_own(tmp_path: Path) -> None:
    """In another folder, under another name, and with no package installed."""
    shutil.copytree(
        FOLDER, tmp_path / "split_out", ignore=shutil.ignore_patterns("__pycache__")
    )
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import split_out;"
        " assert split_out.SajAs1Client(None).data == split_out.SajData()"
    )
    subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-S", "-c", code, str(tmp_path)], check=True
    )
