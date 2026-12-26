"""Checks that hassfest does not make on the translations."""

import json
from pathlib import Path
import re
from typing import Any

INTEGRATION = Path(__file__).parent.parent / "custom_components" / "saj_as1"


def _flatten(node: dict[str, Any], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in node.items():
        if isinstance(value, dict):
            flat |= _flatten(value, f"{prefix}{key}.")
        else:
            flat[prefix + key] = value
    return flat


def _load(language: str) -> dict[str, str]:
    path = INTEGRATION / "translations" / f"{language}.json"
    return _flatten(json.loads(path.read_text(encoding="utf-8")))


def test_spanish_covers_english() -> None:
    english, spanish = _load("en"), _load("es")
    assert spanish.keys() == english.keys()
    for key, text in english.items():
        placeholders = set(re.findall(r"{\w+}", text))
        assert set(re.findall(r"{\w+}", spanish[key])) == placeholders, key
