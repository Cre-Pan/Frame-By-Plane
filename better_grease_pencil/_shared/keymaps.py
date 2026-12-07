# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Add-on keymap helpers and platform modifier labels."""

from __future__ import annotations

import sys

import bpy

from .errors import DATA_ERRORS
from .log import warn

IS_MACOS = sys.platform == "darwin"


def primary_modifier_name() -> str:
    return "Cmd" if IS_MACOS else "Ctrl"


def primary_modifier_pressed(event) -> bool:
    return bool(getattr(event, "oskey" if IS_MACOS else "ctrl", False))


def primary_shortcut_label(key: str, *, shift: bool = False) -> str:
    parts = [primary_modifier_name()] + (["Shift"] if shift else []) + [str(key or "").strip()]
    return "+".join(part for part in parts if part)


def keyconfig_pair():
    """Return the add-on and default keyconfigs (``None`` in background)."""
    keyconfigs = getattr(getattr(bpy.context, "window_manager", None), "keyconfigs", None)
    if keyconfigs is None:
        return None, None
    return getattr(keyconfigs, "addon", None), getattr(keyconfigs, "default", None)


def addon_keymap(name: str, *, fallback_space_type: str = "EMPTY", fallback_region_type: str = "WINDOW"):
    """Create or reuse an add-on keymap with the space/region of Blender's own."""
    addon_config, default_config = keyconfig_pair()
    if addon_config is None:
        return None
    try:
        reference = default_config.keymaps.get(name) if default_config else None
    except DATA_ERRORS:
        reference = None
    space_type = str(getattr(reference, "space_type", "") or fallback_space_type)
    region_type = str(getattr(reference, "region_type", "") or fallback_region_type)
    try:
        return addon_config.keymaps.new(name=name, space_type=space_type, region_type=region_type)
    except DATA_ERRORS as exc:
        warn(f"Could not create keymap {name}", exc)
        return None


def native_keymap_names(candidates) -> tuple[str, ...]:
    """Return the candidate keymap names that exist in Blender's default config."""
    _addon_config, default_config = keyconfig_pair()
    if default_config is None:
        return ()
    found = []
    for name in candidates:
        try:
            if default_config.keymaps.get(name) is not None:
                found.append(name)
        except DATA_ERRORS:
            continue
    return tuple(found)


def remove_matching_keymap_items(keymap, predicate) -> int:
    removed = 0
    for item in tuple(getattr(keymap, "keymap_items", ()) or ()):
        try:
            if predicate(item):
                keymap.keymap_items.remove(item)
                removed += 1
        except DATA_ERRORS:
            continue
    return removed


def unregister_keymap_items(storage: list) -> None:
    """Remove every ``(keymap, item)`` pair and empty ``storage``."""
    while storage:
        keymap, item = storage.pop()
        try:
            keymap.keymap_items.remove(item)
        except DATA_ERRORS:
            pass


def shortcut_enabled(preference_name: str, default: bool = True) -> bool:
    """Read one shortcut switch from this add-on's preferences."""
    if bool(getattr(bpy.app, "background", False)):
        return False
    from .prefs import get_addon_preferences

    preferences = get_addon_preferences()
    if preferences is None:
        return bool(default)
    return bool(getattr(preferences, preference_name, default))
