# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Access to the owning add-on's preferences."""

from __future__ import annotations

import bpy

from . import ADDON_PACKAGE
from .errors import DATA_ERRORS


def get_addon_preferences(context=None):
    """Return this add-on's ``AddonPreferences`` instance, or ``None``."""
    try:
        preferences = getattr(context or bpy.context, "preferences", None)
        addon = preferences.addons.get(ADDON_PACKAGE) if preferences else None
        return getattr(addon, "preferences", None) if addon else None
    except DATA_ERRORS:
        return None


def find_addon_preferences(module_suffix: str):
    """Return the preferences of another enabled add-on by its module name.

    Extensions are installed as ``bl_ext.<repository>.<id>``; a legacy add-on
    as ``<id>``. Match either so a migration finds the user's settings.
    """
    try:
        for addon in bpy.context.preferences.addons:
            module = str(getattr(addon, "module", "") or "")
            if module == module_suffix or module.endswith("." + module_suffix):
                return getattr(addon, "preferences", None)
    except DATA_ERRORS:
        return None
    return None


def tag_preferences_redraw() -> None:
    try:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "PREFERENCES":
                    area.tag_redraw()
    except DATA_ERRORS:
        pass


def _stored_value(source, name):
    """Read one setting from another add-on's preferences, ``None`` when absent.

    Python cannot read add-on preferences that an add-on no longer defines, so
    Frame By Plane keeps the moved settings (hidden) until users had a release
    to move over.
    """
    try:
        if name not in type(source).bl_rna.properties:
            return None
        return getattr(source, name)
    except DATA_ERRORS:
        return None


def import_settings(source_module: str, names, flag: str) -> int:
    """Copy ``names`` from another add-on's preferences into ours, once.

    ``names`` is a sequence of names both add-ons share, or a mapping of our
    name to the other add-on's name. ``flag`` is a BoolProperty of our preferences that records the import. The
    import only happens while the other add-on is enabled.
    """
    from .log import warn

    preferences = get_addon_preferences()
    if preferences is None or bool(getattr(preferences, flag, True)):
        return 0
    source = find_addon_preferences(source_module)
    if source is None:
        return 0
    copied = 0
    pairs = names.items() if isinstance(names, dict) else ((name, name) for name in names)
    for name, source_name in pairs:
        value = _stored_value(source, source_name)
        if value is None:
            continue
        rna = preferences.bl_rna.properties[name]
        try:
            if getattr(rna, "array_length", 0):
                value = tuple(value)
            setattr(preferences, name, value)
            copied += 1
        except DATA_ERRORS as exc:
            warn(f"Could not import the {source_module} setting {name}", exc)
    setattr(preferences, flag, True)
    return copied
