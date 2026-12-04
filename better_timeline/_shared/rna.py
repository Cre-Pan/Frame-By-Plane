# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Small RNA helpers."""

from __future__ import annotations

from .errors import DATA_ERRORS


def rna_pointer(value) -> int:
    """Memory address of an RNA struct, or 0 when it is gone."""
    try:
        return int(value.as_pointer()) if value is not None else 0
    except DATA_ERRORS:
        return 0


def action_fcurves(id_block):
    """Return the F-Curves of an ID's Action, across Blender 5.x action slots."""
    animation_data = getattr(id_block, "animation_data", None) if id_block else None
    action = getattr(animation_data, "action", None) if animation_data else None
    slot = getattr(animation_data, "action_slot", None) if animation_data else None
    if not action:
        return None
    if slot is not None:
        try:
            from bpy_extras import anim_utils

            channelbag = anim_utils.action_get_channelbag_for_slot(action, slot)
            curves = getattr(channelbag, "fcurves", None) if channelbag else None
            if curves is not None:
                return curves
        except (ImportError,) + DATA_ERRORS:
            pass
    try:
        return getattr(action, "fcurves", None)
    except DATA_ERRORS:
        return None


def restore_modal_cursor(context) -> bool:
    """Restore Blender's modal cursor without leaking stale-window errors."""
    try:
        context.window.cursor_modal_restore()
        return True
    except DATA_ERRORS:
        return False


_DATA_UNAVAILABLE = object()


def main_data_collection(name, default=None):
    """One ``bpy.data`` collection, or ``default`` while Blender restricts ``bpy.data``.

    During extension registration and file loading ``bpy.data`` is a proxy that
    raises on attribute access; timers and startup callbacks use this instead.
    """
    import bpy

    data = getattr(bpy, "data", None)
    if data is None:
        return default
    try:
        value = getattr(data, str(name), _DATA_UNAVAILABLE)
    except (AttributeError, RuntimeError):
        return default
    return default if value is _DATA_UNAVAILABLE else value
