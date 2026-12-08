"""Keep each layer's animation its own.

``Object.copy()`` keeps the same Action (and the Graph Editor pin) on the
copy, so a duplicated layer and its original move together: a key set on one
is a key of the other. Duplicates get their own Action here, and files saved
with layers that already share one are repaired when they load.
"""

from __future__ import annotations

import bpy

from .runtime import FBP_DATA_ERRORS, fbp_warn


def _animated_ids(obj):
    """The object and its data: the IDs of a layer object that hold keys."""
    ids = [obj]
    data = getattr(obj, "data", None)
    if data is not None and hasattr(data, "animation_data"):
        ids.append(data)
    return ids


def _assign_action(animation_data, action, slot_identifier: str):
    animation_data.action = action
    if action is None or not hasattr(animation_data, "action_slot"):
        return
    try:
        if animation_data.action_slot is not None:
            return
        slots = tuple(getattr(action, "slots", ()) or ())
        slot = next((s for s in slots if s.identifier == slot_identifier), None)
        if slot is None and len(slots) == 1:
            slot = slots[0]
        if slot is not None:
            animation_data.action_slot = slot
    except FBP_DATA_ERRORS + (AttributeError,):
        pass


def give_own_action(id_data, name: str | None = None) -> bool:
    """Give ``id_data`` a copy of its Action (and of its NLA strips' Actions).

    The Graph Editor pin is not carried over: a new copy is not pinned.
    Returns True when something changed.
    """
    animation_data = getattr(id_data, "animation_data", None)
    if animation_data is None:
        return False
    changed = False
    try:
        if animation_data.use_pin:
            animation_data.use_pin = False
            changed = True
    except FBP_DATA_ERRORS + (AttributeError,):
        pass
    action = getattr(animation_data, "action", None)
    if action is not None and not getattr(action, "library", None):
        try:
            slot = getattr(animation_data, "action_slot", None)
            identifier = str(getattr(slot, "identifier", "") or "")
            copy = action.copy()
            if name:
                copy.name = name
            _assign_action(animation_data, copy, identifier)
            changed = True
        except FBP_DATA_ERRORS + (AttributeError,) as exc:
            fbp_warn(f"Could not copy the animation of {getattr(id_data, 'name', '?')}", exc)
    copies = {}
    for track in tuple(getattr(animation_data, "nla_tracks", ()) or ()):
        for strip in tuple(getattr(track, "strips", ()) or ()):
            strip_action = getattr(strip, "action", None)
            if strip_action is None or getattr(strip_action, "library", None):
                continue
            try:
                if strip_action not in copies:
                    copies[strip_action] = strip_action.copy()
                strip.action = copies[strip_action]
                changed = True
            except FBP_DATA_ERRORS + (AttributeError,):
                continue
    return changed


def give_layer_own_animation(*objects) -> None:
    """Called on fresh duplicates (rig, plane): each gets its own Actions."""
    for obj in objects:
        if obj is None:
            continue
        for id_data in _animated_ids(obj):
            name = None
            if id_data is obj:
                name = f"{obj.name}Action"
            give_own_action(id_data, name)


def _layer_objects():
    for obj in tuple(getattr(bpy.data, "objects", ()) or ()):
        if getattr(obj, "library", None):
            continue
        if bool(getattr(obj, "is_fbp_control", False)) or bool(getattr(obj, "is_fbp_plane", False)):
            yield obj


def split_shared_layer_actions() -> int:
    """Repair layers that share one Action with another layer.

    Among the layers that share an Action the first one by name (the
    original, ``Layer`` before ``Layer_Copy``) keeps it; every other gets its
    own copy and loses the Graph Editor pin it inherited. Returns how many
    layers were given their own Action.
    """
    owners: dict = {}
    for obj in _layer_objects():
        animation_data = getattr(obj, "animation_data", None)
        action = getattr(animation_data, "action", None) if animation_data else None
        if action is None or getattr(action, "library", None):
            continue
        owners.setdefault(action, []).append(obj)
    repaired = 0
    for action, objects in owners.items():
        if len(objects) < 2:
            continue
        objects.sort(key=lambda o: (len(o.name), o.name))
        for obj in objects[1:]:
            if give_own_action(obj, f"{obj.name}Action"):
                repaired += 1
    return repaired
