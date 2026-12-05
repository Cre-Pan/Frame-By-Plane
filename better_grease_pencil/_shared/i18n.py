# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Interface translations from ``<addon>/translations/<language>.json``.

Each catalog maps an English interface string to its translation. The catalog
for Blender's current interface language is registered with
``bpy.app.translations`` and swapped when the language changes in Preferences.
English needs no catalog.
"""

from __future__ import annotations

import json
from pathlib import Path

import bpy

from . import ADDON_PACKAGE
from .errors import DATA_IO_ERRORS

_DIR = Path(__file__).resolve().parent.parent / "translations"
# catalog file stem -> Blender locales it serves
LANGUAGES = {
    "it": ("it_IT", "it"),
    "es": ("es", "es_ES"),
    "fr": ("fr_FR", "fr"),
    "de": ("de_DE", "de"),
    "zh_hans": ("zh_HANS", "zh_CN"),
    "ja": ("ja_JP", "ja"),
}
# Operator buttons are translated in the "Operator" context, the rest in "*".
_CONTEXTS = ("*", "Operator")
_OWNER = object()
_registered = False


def _catalog(code: str) -> dict:
    try:
        data = json.loads((_DIR / f"{code}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = {}
    if isinstance(data, dict):
        for english, translated in data.items():
            if isinstance(english, str) and isinstance(translated, str) and translated and translated != english:
                for context in _CONTEXTS:
                    entries[(context, english)] = translated
    return entries


def _locale() -> str:
    try:
        return str(bpy.app.translations.locale or "")
    except DATA_IO_ERRORS:
        return ""


def apply() -> bool:
    """(Re)register the catalog for Blender's current language."""
    global _registered
    _unregister()
    current = _locale()
    for code, locales in LANGUAGES.items():
        if current in locales or current.split("_")[0] in locales:
            catalog = _catalog(code)
            if not catalog:
                return False
            try:
                bpy.app.translations.register(ADDON_PACKAGE, {current: catalog})
                _registered = True
            except DATA_IO_ERRORS:
                _registered = False
            return _registered
    return False


def _unregister() -> None:
    global _registered
    if _registered:
        try:
            bpy.app.translations.unregister(ADDON_PACKAGE)
        except DATA_IO_ERRORS:
            pass
    _registered = False


def register() -> None:
    apply()
    try:
        bpy.msgbus.subscribe_rna(
            key=(bpy.types.PreferencesView, "language"),
            owner=_OWNER,
            args=(),
            notify=apply,
            options={"PERSISTENT"},
        )
    except DATA_IO_ERRORS:
        pass


def unregister() -> None:
    try:
        bpy.msgbus.clear_by_owner(_OWNER)
    except DATA_IO_ERRORS:
        pass
    _unregister()
