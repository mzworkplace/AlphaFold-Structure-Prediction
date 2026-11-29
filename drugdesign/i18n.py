"""Bilingual i18n layer: English (LTR) and Persian / فارسی (RTL).

Translations live in JSON files bundled with the application.  ``tr(key)``
falls back to English and finally to the key itself, so a missing string can
never crash the UI.
"""

from __future__ import annotations

import json
from typing import Any

from .resources import asset_path

_LANG = "en"
_CACHE: dict[str, dict[str, str]] = {}


def _load(lang: str) -> dict[str, str]:
    if lang not in _CACHE:
        path = asset_path("i18n", f"{lang}.json")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                _CACHE[lang] = json.load(fh)
        except (OSError, json.JSONDecodeError):
            _CACHE[lang] = {}
    return _CACHE[lang]


def set_language(lang: str) -> None:
    global _LANG
    _LANG = lang if lang in ("en", "fa") else "en"


def get_language() -> str:
    return _LANG


def is_rtl() -> bool:
    return _LANG == "fa"


def tr(key: str, **fmt: Any) -> str:
    """Translate *key* into the active language with optional {} formatting."""
    text = _load(_LANG).get(key) or _load("en").get(key) or key
    if fmt:
        try:
            return text.format(**fmt)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def available_languages() -> list[tuple[str, str]]:
    return [("en", "English"), ("fa", "فارسی (Persian)")]
