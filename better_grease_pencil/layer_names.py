"""Follow Grease Pencil layers and groups when they are renamed.

Grease Pencil layers have no identifier other than their name, so what the
add-on stores per layer (Puppet pins, clipping) has to move to the new name.
The names of the layer tree, in order, are kept in the Grease Pencil data; a
name replaced by a new one in the same place is a rename.
"""

from __future__ import annotations

import bpy

from ._shared.registration import append_handler_once, remove_handlers_by_name

NAMES_PROPERTY = "bgp_layer_names"
_ERRORS = (AttributeError, KeyError, ReferenceError, RuntimeError, TypeError, ValueError)
# (properties stored by name, callback(grease_pencil, renames))
_FOLLOWERS = []
_WORKING = False


def is_group(node):
    return isinstance(node, bpy.types.GreasePencilLayerGroup)


def node_key(node):
    """Stable key for a layer or group: layers and groups may share names."""
    return ("G:" if is_group(node) else "L:") + str(getattr(node, "name", "") or "")


def iter_nodes(grease_pencil):
    stack = list(getattr(grease_pencil, "root_nodes", ()) or ())
    while stack:
        node = stack.pop()
        yield node
        if is_group(node):
            stack.extend(tuple(getattr(node, "children", ()) or ()))


def find_renames(before, now):
    """{old key: new key} between two lists of the keys of a layer tree."""
    if len(before) != len(now):
        return {}  # layers were added or removed, not only renamed
    had, has = set(before), set(now)
    return {
        old: new for old, new in zip(before, now)
        if old != new and old[:2] == new[:2] and old not in has and new not in had
    }


def follow(grease_pencil):
    """Move what is stored by name to the new names. Cheap when nothing is
    stored, or no name changed."""
    global _WORKING
    if grease_pencil is None or _WORKING:
        return
    _WORKING = True
    try:
        used = any(name in grease_pencil for names, _callback in _FOLLOWERS for name in names)
        if not used:
            if NAMES_PROPERTY in grease_pencil:
                del grease_pencil[NAMES_PROPERTY]
            return
        now = [node_key(node) for node in iter_nodes(grease_pencil)]
        before = [str(name) for name in grease_pencil.get(NAMES_PROPERTY, ()) or ()]
        if before == now:
            return
        renames = find_renames(before, now)
        if renames:
            for names, callback in _FOLLOWERS:
                if any(name in grease_pencil for name in names):
                    callback(grease_pencil, renames)
        if now:
            grease_pencil[NAMES_PROPERTY] = now
        else:
            del grease_pencil[NAMES_PROPERTY]
    except _ERRORS:
        pass  # linked data cannot be written
    finally:
        _WORKING = False


def add_follower(names, callback):
    remove_follower(names)
    _FOLLOWERS.append((tuple(names), callback))


def remove_follower(names):
    _FOLLOWERS[:] = [entry for entry in _FOLLOWERS if entry[0] != tuple(names)]


@bpy.app.handlers.persistent
def bgp_layer_names_update(_scene, depsgraph):
    try:
        updated = {
            update.id.original for update in depsgraph.updates if isinstance(update.id, bpy.types.GreasePencil)
        }
    except _ERRORS:
        return
    for grease_pencil in updated:
        follow(grease_pencil)


@bpy.app.handlers.persistent
def bgp_layer_names_load(*_args):
    # Files saved before the names were stored: remember them now.
    for grease_pencil in bpy.data.grease_pencils:
        follow(grease_pencil)


def register():
    append_handler_once(bpy.app.handlers.depsgraph_update_post, bgp_layer_names_update)
    append_handler_once(bpy.app.handlers.load_post, bgp_layer_names_load)


def unregister():
    remove_handlers_by_name(bpy.app.handlers.depsgraph_update_post, bgp_layer_names_update.__name__)
    remove_handlers_by_name(bpy.app.handlers.load_post, bgp_layer_names_load.__name__)
