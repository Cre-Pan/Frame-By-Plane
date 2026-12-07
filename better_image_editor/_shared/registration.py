# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Transactional registration of classes and handlers.

Blender keeps RNA classes and handlers alive across Python module reloads, so a
failed or interrupted enable can leave a stale generation behind. These helpers
replace only this add-on's own stale generation (decided by module name, never
by class prefix) and roll back a partial batch on failure.
"""

from __future__ import annotations

from collections.abc import Iterable

import bpy

from . import ADDON_PACKAGE
from .errors import DATA_IO_ERRORS
from .log import error, warn


def _owned_module(module_name: str) -> bool:
    module_name = str(module_name or "").strip(".")
    package = ADDON_PACKAGE.strip(".")
    if not module_name or not package:
        return False
    return module_name == package or module_name.startswith(package + ".")


def _identity(cls):
    return (
        str(getattr(cls, "__module__", "") or ""),
        str(getattr(cls, "__name__", "") or ""),
        str(getattr(cls, "bl_idname", "") or ""),
    )


def _registered_class_for(cls):
    try:
        return getattr(bpy.types, str(getattr(cls, "__name__", "") or ""), None)
    except DATA_IO_ERRORS:
        return None


def _stale_class_matches(current, expected) -> bool:
    if current is expected:
        return True
    current_module, current_name, current_id = _identity(current)
    expected_module, expected_name, expected_id = _identity(expected)
    if not _owned_module(current_module):
        return False
    if current_name != expected_name:
        return False
    if current_id and expected_id and current_id != expected_id:
        return False
    return True


def _try(function, cls) -> bool:
    try:
        function(cls)
        return True
    except DATA_IO_ERRORS:
        return False


def register_classes(classes: Iterable[type]) -> tuple[type, ...]:
    """Register classes in order; restore the previous generation on failure."""
    active: list[type] = []
    newly_registered: list[type] = []
    replaced: list[type] = []
    cls = None
    try:
        for cls in tuple(classes or ()):
            existing = _registered_class_for(cls)
            if existing is cls:
                active.append(cls)
                continue
            if existing is not None:
                if not _stale_class_matches(existing, cls):
                    raise RuntimeError(
                        f"Refusing to replace foreign Blender class "
                        f"{existing.__module__}.{existing.__name__} while registering "
                        f"{cls.__module__}.{cls.__name__}"
                    )
                if not _try(bpy.utils.unregister_class, existing):
                    raise RuntimeError(f"Could not unregister stale class {existing.__name__}")
                replaced.append(existing)
            bpy.utils.register_class(cls)
            active.append(cls)
            newly_registered.append(cls)
    except Exception as exc:
        for registered in reversed(newly_registered):
            _try(bpy.utils.unregister_class, registered)
        for previous in replaced:
            if _registered_class_for(previous) is None:
                _try(bpy.utils.register_class, previous)
        error(f"Class registration failed at {getattr(cls, '__name__', '<unknown>')}", exc)
        raise
    return tuple(active)


def unregister_classes(classes: Iterable[type]) -> int:
    """Unregister current or stale owned generations without aborting teardown."""
    removed = 0
    for cls in reversed(tuple(classes or ())):
        existing = _registered_class_for(cls)
        if existing is not None and not _stale_class_matches(existing, cls):
            continue
        removed += int(_try(bpy.utils.unregister_class, existing if existing is not None else cls))
    return removed


def register_interactive_classes(classes: Iterable[type]) -> tuple[type, ...]:
    """Register UI-only classes, skipped in background (command line) sessions."""
    if bool(getattr(bpy.app, "background", False)):
        return ()
    return register_classes(classes)


def unregister_tools(storage: list) -> None:
    """Unregister every WorkSpaceTool in ``storage`` (last first) and empty it."""
    while storage:
        tool = storage.pop()
        try:
            bpy.utils.unregister_tool(tool)
        except (ValueError, *DATA_IO_ERRORS):
            pass


def unregister_type_properties(owner, names: Iterable[str]) -> int:
    """Remove RNA properties from one Blender type without aborting teardown."""
    removed = 0
    if owner is None:
        return removed
    for name in reversed(tuple(names or ())):
        try:
            delattr(owner, str(name))
            removed += 1
        except DATA_IO_ERRORS:
            continue
    return removed


def _handler_owned(callback, name: str) -> bool:
    return (
        str(getattr(callback, "__name__", "") or "") == name
        and _owned_module(str(getattr(callback, "__module__", "") or ""))
    )


def remove_handlers_by_name(handler_list, *names: str, module_suffix: str = "") -> int:
    """Remove only this add-on's callbacks with the given names.

    ``module_suffix`` is accepted for code ported from Frame By Plane; the
    add-on package alone decides ownership.
    """
    wanted = {str(name) for name in names if name}
    if not wanted or handler_list is None:
        return 0
    removed = 0
    try:
        callbacks = tuple(handler_list)
    except DATA_IO_ERRORS:
        return 0
    for callback in reversed(callbacks):
        if any(_handler_owned(callback, name) for name in wanted):
            try:
                handler_list.remove(callback)
                removed += 1
            except DATA_IO_ERRORS:
                continue
    return removed


def append_handler_once(handler_list, callback, *, module_suffix: str = "") -> bool:
    """Add ``callback`` once, replacing stale generations of the same callback."""
    if handler_list is None or callback is None:
        return False
    name = str(getattr(callback, "__name__", "") or "")
    try:
        for item in tuple(handler_list):
            if item is callback:
                continue
            if _handler_owned(item, name):
                handler_list.remove(item)
        if callback not in tuple(handler_list):
            handler_list.append(callback)
        return True
    except DATA_IO_ERRORS as exc:
        warn(f"Could not register handler {name}", exc)
        return False
