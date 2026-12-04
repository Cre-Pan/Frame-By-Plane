# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Custom PNG icons from the add-on's ``icons`` folder.

``icon_kwargs("floating_timeline", "ACTION")`` returns ``{"icon_value": ...}``
when ``icons/floating_timeline.png`` exists, and the native fallback icon
otherwise, so a missing file never breaks a panel.
"""

from __future__ import annotations

import os

from .errors import DATA_IO_ERRORS

_ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icons")
_PREVIEWS = None


def _collection():
    global _PREVIEWS
    if _PREVIEWS is None:
        try:
            import bpy.utils.previews

            _PREVIEWS = bpy.utils.previews.new()
        except DATA_IO_ERRORS + (ImportError,):
            return None
    return _PREVIEWS


def icon_value(name: str) -> int:
    collection = _collection()
    if collection is None:
        return 0
    try:
        if name not in collection:
            path = os.path.join(_ICON_DIR, f"{name}.png")
            if not os.path.isfile(path):
                return 0
            collection.load(name, path, "IMAGE")
        return int(collection[name].icon_id)
    except DATA_IO_ERRORS:
        return 0


def icon_kwargs(name: str, fallback: str = "NONE") -> dict:
    value = icon_value(name)
    return {"icon_value": value} if value else {"icon": fallback}


def release_icons() -> None:
    """Free the previews; call from the add-on's ``unregister``."""
    global _PREVIEWS
    if _PREVIEWS is not None:
        try:
            import bpy.utils.previews

            bpy.utils.previews.remove(_PREVIEWS)
        except DATA_IO_ERRORS + (ImportError,):
            pass
    _PREVIEWS = None
