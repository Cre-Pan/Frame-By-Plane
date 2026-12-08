"""Better Image Editor: paint layers, filters and adjustments, Erase tool, paint bars and Randomize, shape tools and
Quick Shape, pixel selection with copy, paste, duplicate and move, OpenRaster (.ora) export and import.

Image Editor tools that grew in Frame By Plane, released as their own add-on.
"""

from __future__ import annotations

import importlib

import bpy

_MODULE_NAMES = (
    "preferences",
    "layers",
    "editing",
    "paint_tools",
    "selection",
    "shape_tools",
    "image_filters",
    "normal_maps",
    "openraster",
    "layer_styles",
)
_BACKGROUND_SKIP = set()

if "_modules" in globals():
    _modules = [importlib.reload(module) for module in _modules]  # noqa: F821
else:
    _modules = [importlib.import_module(f".{name}", __package__) for name in _MODULE_NAMES]


def _active_modules():
    if bool(getattr(bpy.app, "background", False)):
        return [module for module in _modules if module.__name__.rpartition(".")[2] not in _BACKGROUND_SKIP]
    return list(_modules)


def _import_later():
    from .preferences import import_from_frame_by_plane

    import_from_frame_by_plane()
    return None


def register():
    from ._shared import i18n
    from ._shared.tasks import schedule

    registered = []
    try:
        i18n.register()
        for module in _active_modules():
            module.register()
            registered.append(module)
    except Exception:
        for module in reversed(registered):
            try:
                module.unregister()
            except Exception:
                pass
        i18n.unregister()
        raise
    schedule("preferences.import", _import_later, first_interval=0.5)


def unregister():
    from ._shared import ADDON_ID, events, i18n, icons, tasks

    tasks.cancel_all()
    for module in reversed(_active_modules()):
        try:
            module.unregister()
        except Exception as exc:
            print(f"[Better Image Editor] Could not unregister {module.__name__}: {exc}")
    events.unsubscribe_owner(ADDON_ID)
    icons.release_icons()
    i18n.unregister()
