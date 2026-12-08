"""Every text the integration shows is in strings.json and in every translation.

Each translations/<language>.json must have every key of strings.json and no
other, keep its {placeholders}, and every translation_key the code raises must
have its message, so a missing translation is caught here and not in the UI.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

COMPONENT = Path(__file__).parent.parent / "custom_components" / "bticino_intercom"
STRINGS = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
LANGUAGES = sorted(p.stem for p in (COMPONENT / "translations").glob("*.json"))


def _flat(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            out.update(_flat(value, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = value
    return out


def _placeholders(text: str) -> list[str]:
    return sorted(re.findall(r"\{(\w+)\}", text))


EXPECTED = _flat(STRINGS)


def test_the_languages_are_there() -> None:
    assert (
        sorted(["ar", "de", "en", "es", "fr", "hi", "it", "ja", "nl", "pl", "pt", "ro", "ru", "zh-Hans", "zh-Hant"])
        == LANGUAGES
    )


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_language_has_every_text_with_its_placeholders(language: str) -> None:
    texts = _flat(json.loads((COMPONENT / "translations" / f"{language}.json").read_text(encoding="utf-8")))
    assert sorted(set(EXPECTED) - set(texts)) == [], "missing"
    assert sorted(set(texts) - set(EXPECTED)) == [], "not in strings.json"
    for key, english in EXPECTED.items():
        assert _placeholders(texts[key]) == _placeholders(english), key


def test_english_is_strings_json() -> None:
    assert _flat(json.loads((COMPONENT / "translations" / "en.json").read_text(encoding="utf-8"))) == EXPECTED


def test_every_raised_translation_key_has_a_message() -> None:
    raised: set[str] = set()
    for source in COMPONENT.glob("*.py"):
        text = source.read_text(encoding="utf-8")
        raised |= set(re.findall(r'translation_key="(\w+)"', text))
        # CallAnswerError(message, "key", ...) carries its key as the second argument
        raised |= set(re.findall(r'CallAnswerError\(\s*f?"[^"]*",\s*"(\w+)"', text))
    assert raised, "no translated exception found"
    assert sorted(raised - set(STRINGS["exceptions"])) == []


def test_every_service_is_translated() -> None:
    services = yaml.safe_load((COMPONENT / "services.yaml").read_text(encoding="utf-8"))
    for name, spec in services.items():
        assert name in STRINGS["services"], name
        assert set((spec or {}).get("fields", {})) == set(STRINGS["services"][name].get("fields", {})), name


def test_no_entity_name_is_written_in_the_code() -> None:
    """Fixed names come from strings.json (translation_key); only names from the cloud are set as they are."""
    found = []
    for source in COMPONENT.glob("*.py"):
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r'_attr_name\s*=\s*f?"', line) or re.search(
                r'_attr_name\s*=\s*module_data\.get\("name", "', line
            ):
                found.append(f"{source.name}:{number}: {line.strip()}")
    assert found == []
