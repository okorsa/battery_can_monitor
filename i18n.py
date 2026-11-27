"""Translation helper: tr("key", name=value) returns the text in the current language.

The texts themselves live in translations.py.
"""
from __future__ import annotations

import config
from translations import LANGUAGES, TRANSLATIONS

_current = config.DEFAULT_LANGUAGE if config.DEFAULT_LANGUAGE in TRANSLATIONS else "en"


def available_languages() -> dict[str, str]:
    """Language code -> display name, in the order of translations.LANGUAGES."""
    return {code: name for code, name in LANGUAGES.items() if code in TRANSLATIONS}


def set_language(code: str) -> None:
    """Select the language used by tr(). Unknown codes are ignored."""
    global _current
    if code in TRANSLATIONS:
        _current = code


def get_language() -> str:
    return _current


def tr(key: str, **params) -> str:
    """Text for `key` in the current language (fallback: English, then the key itself).

    {placeholders} are filled from `params`; a bad placeholder never raises.
    """
    text = TRANSLATIONS.get(_current, {}).get(key)
    if text is None:
        text = TRANSLATIONS["en"].get(key, key)
    if params:
        try:
            return text.format(**params)
        except (KeyError, IndexError, ValueError):
            return text
    return text
