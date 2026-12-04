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
