# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""A tiny event bus shared by every add-on in the Blender session.

Add-ons cannot import each other, so an add-on that wants to react to another
(for example Frame By Plane's tutorial noticing that the Scrub Bar was used)
subscribes here by name. The listener table lives in
``bpy.app.driver_namespace``, which every add-on sees. Missing listeners are
fine: emitting an event nobody listens to does nothing.

Frame By Plane, which does not carry this package, reads the same table with
the same key.
"""

from __future__ import annotations

import bpy

from .log import warn_once

_KEY = "better_addons_events"


def _table() -> dict:
    namespace = bpy.app.driver_namespace
    table = namespace.get(_KEY)
    if not isinstance(table, dict):
        table = namespace[_KEY] = {}
    return table


def subscribe(event: str, owner: str, callback) -> None:
    """Call ``callback(context)`` on ``event``; ``owner`` replaces older entries."""
    _table().setdefault(str(event), {})[str(owner)] = callback


def unsubscribe_owner(owner: str) -> None:
    for listeners in _table().values():
        listeners.pop(str(owner), None)


def emit(event: str, context=None) -> None:
    for owner, callback in tuple(_table().get(str(event), {}).items()):
        try:
            callback(context)
        except Exception as exc:
            warn_once(f"event.{event}.{owner}", f"Listener {owner} failed on {event}", exc)
