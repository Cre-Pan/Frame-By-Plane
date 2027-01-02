"""Lattice effect: helper objects, Camera Flatten, live updates and property callbacks.

Moved out of :mod:`geometry_nodes`, which re-exports every name defined here, so
``geometry_nodes.<name>`` keeps working for callers and tests. Helpers this
module still needs from :mod:`geometry_nodes` are imported from it; that module
imports this one after defining them.
"""

import bpy
import math
import time
from mathutils import Matrix, Vector

from .effects_registry import FBP_EFFECT_LATTICE
from .runtime import (
    FBP_DATA_ERRORS,
    fbp_find_id_by_runtime_key,
    fbp_stamp_reference,
    fbp_is_silent_property_update,
    fbp_obj_runtime_key,
    fbp_render_mutation_blocked,
    fbp_set_rna_property_silent,
    fbp_undo_guard_active,
    fbp_warn,
)

from .mesh_effect_order import FBP_MESH_PIECE_EFFECTS
from .geometry_nodes import (  # defined before geometry_nodes imports this module
    _fbp_geometry_effect_id_for_modifier,
    _fbp_is_enabled,
    _fbp_plane,
    _fbp_select_effect_row,
    _fbp_set_enabled,
    _fbp_stored_effect_render_visibility,
    _fbp_stored_effect_visibility,
)


def _fbp_lattice_compatibility_issue(rig):
    """Return a user-facing reason when Lattice cannot be created."""
    if rig is None:
        return "Select a Frame By Plane layer"
    plane = _fbp_plane(rig, repair=True)
    if plane is None:
        return "The selected rig has no recoverable mesh plane. Run Tools > Repair Safe Issues"
    try:
        if getattr(plane, "data", None) is None:
            return "The linked plane has no mesh datablock"
        if len(getattr(plane.data, "vertices", ())) < 3:
            return "The linked mesh has insufficient geometry for a Lattice"
    except FBP_DATA_ERRORS:
        return "The linked mesh is temporarily unavailable"
    if fbp_render_mutation_blocked():
        return "Lattice cannot be created while Blender is rendering or rebuilding data"
    return ""


_FBP_LATTICE_OWNER_KEY = "fbp_lattice_owner"
_FBP_LATTICE_EFFECT_KEY = "fbp_lattice_effect"
_FBP_LATTICE_SCHEMA_KEY = "fbp_lattice_schema"
_FBP_LATTICE_MODE_KEY = "fbp_lattice_mode"
_FBP_LATTICE_BAKED_KEY = "fbp_lattice_baked"
_FBP_LATTICE_SCHEMA_VERSION = 9
_FBP_LATTICE_MODIFIER_NAME = "FBP • Lattice"
_FBP_LATTICE_DETAIL_MODIFIER_NAME = "FBP • Lattice Detail"

# Blender 5.2 exposes Geometry Nodes modifier inputs through the generated
# ``modifier.properties.inputs`` RNA interface. Stable effect ownership lives
# on the node group and rig; modifier ID properties are not part of the 5.2
# contract.
_FBP_LATTICE_MODIFIER_REF_KEY = "fbp_lattice_modifier_name"
_FBP_LATTICE_DETAIL_REF_KEY = "fbp_lattice_detail_modifier_name"
_FBP_LATTICE_HELPER_NAME_KEY = "fbp_lattice_helper_name"
_FBP_LATTICE_FLATTEN_CACHE = {}
_FBP_LATTICE_UPDATE_PENDING = set()
_FBP_LATTICE_LAST_ACTIVITY = {}
_FBP_LATTICE_LAST_ERROR = {}
# Helper resolution is called by UI drawing, stack syncing and audits. Cache
# both positive and negative scans so a missing cage never causes a full
# bpy.data.objects walk on every redraw. The cache is naturally invalidated
# when the object count changes and explicitly cleared on load/undo/rebuild.
_FBP_LATTICE_HELPER_RESOLVE_CACHE = {}
_FBP_LATTICE_REPAIR_PENDING = set()
_FBP_LATTICE_REPAIR_ATTEMPTED = {}
# Live Camera Flatten rigs are indexed per Scene. Freeform cages are fully native
# and therefore keep an indefinitely reusable empty index until an explicit
# effect/property/object-count change invalidates it.
_FBP_LATTICE_LIVE_SCENE_CACHE = {}


def _fbp_lattice_error_key(rig):
    try:
        key = fbp_obj_runtime_key(rig)
        if key is not None:
            return ("PTR", int(key))
    except FBP_DATA_ERRORS:
        pass
    try:
        return ("NAME", str(getattr(rig, "name_full", getattr(rig, "name", "")) or ""))
    except FBP_DATA_ERRORS:
        return ("NAME", "")


def _fbp_set_lattice_error(rig, message, exc=None):
    text = str(message or "Lattice setup failed").strip() or "Lattice setup failed"
    if exc is not None:
        detail = str(exc).strip()
        if detail and detail.lower() not in text.lower():
            text = f"{text}: {detail}"
    if len(text) > 240:
        text = text[:239].rstrip() + "…"
    key = _fbp_lattice_error_key(rig)
    if len(_FBP_LATTICE_LAST_ERROR) >= 512 and key not in _FBP_LATTICE_LAST_ERROR:
        _FBP_LATTICE_LAST_ERROR.clear()
    _FBP_LATTICE_LAST_ERROR[key] = text
    fbp_warn(text, exc)
    return text


def _fbp_clear_lattice_error(rig):
    _FBP_LATTICE_LAST_ERROR.pop(_fbp_lattice_error_key(rig), None)


def _fbp_last_lattice_error(rig):
    return str(_FBP_LATTICE_LAST_ERROR.get(_fbp_lattice_error_key(rig), "") or "")


def _fbp_stabilize_lattice_helper(helper):
    """Keep the cage in a stable native Lattice coordinate space.

    A previous bridge watched Object Mode transforms, baked them into every
    control point, and then restored the object matrix. Both writes generated
    new depsgraph updates, so Blender could alternate forever between the rig
    transform and the temporary cage transform. Native Lattice deformation is
    reliable when the cage object remains fixed and its planar points are edited
    in Edit Mode. A single point controls one visible cage intersection; pressing
    A still selects the entire cage for whole-grid G/R/S transforms.
    """
    if helper is None:
        return False
    changed = False
    try:
        locked = (True, True, True)
        for attribute in ("lock_location", "lock_rotation", "lock_scale"):
            if tuple(bool(value) for value in getattr(helper, attribute, (False, False, False))) != locked:
                setattr(helper, attribute, locked)
                changed = True
    except FBP_DATA_ERRORS:
        return changed
    return changed


def _fbp_lattice_contract_is_valid(rig, plane=None, helper=None, modifier=None):
    """Return True only when the complete generated Lattice contract is usable."""
    if rig is None:
        return False
    plane = plane or _fbp_plane(rig, repair=False)
    helper = helper or _fbp_lattice_object(rig)
    modifier = modifier or _fbp_lattice_modifier(plane)
    try:
        return bool(
            plane is not None
            and getattr(plane, "type", "") == "MESH"
            and getattr(plane, "data", None) is not None
            and helper is not None
            and getattr(helper, "type", "") == "LATTICE"
            and getattr(helper, "data", None) is not None
            and modifier is not None
            and getattr(modifier, "type", "") == "LATTICE"
            and getattr(modifier, "object", None) is helper
        )
    except FBP_DATA_ERRORS:
        return False


def _fbp_scene_collections(scene):
    """Yield Scene collections once without relying on the active UI context."""
    if scene is None:
        return
    try:
        stack = [scene.collection]
    except FBP_DATA_ERRORS:
        return
    seen = set()
    while stack:
        collection = stack.pop()
        try:
            key = int(collection.as_pointer())
        except FBP_DATA_ERRORS:
            key = id(collection)
        if key in seen:
            continue
        seen.add(key)
        yield collection
        try:
            stack.extend(tuple(collection.children))
        except FBP_DATA_ERRORS:
            pass


def _fbp_collection_in_scene(scene, collection):
    if scene is None or collection is None:
        return False
    try:
        return any(candidate is collection for candidate in _fbp_scene_collections(scene))
    except FBP_DATA_ERRORS:
        return False


def _fbp_lattice_target_collection(rig, plane, context=None):
    """Choose a writable collection that belongs to the current Scene.

    The old implementation blindly used ``plane.users_collection[0]``. A plane
    can be linked into multiple Scenes, so that collection may be outside the
    active View Layer; the later visibility call then raises and leaves a
    half-created cage behind. Prefer collections owned by the active Scene and
    fall back to its root collection.
    """
    context = context or getattr(bpy, "context", None)
    scene = getattr(context, "scene", None) if context is not None else None
    candidates = []
    for obj in (plane, rig):
        try:
            candidates.extend(tuple(getattr(obj, "users_collection", ()) or ()))
        except FBP_DATA_ERRORS:
            pass
    try:
        active_collection = getattr(context, "collection", None)
        if active_collection is not None:
            candidates.append(active_collection)
    except FBP_DATA_ERRORS:
        pass
    seen = set()
    for collection in candidates:
        if collection is None:
            continue
        try:
            key = int(collection.as_pointer())
        except FBP_DATA_ERRORS:
            key = id(collection)
        if key in seen:
            continue
        seen.add(key)
        if scene is None or _fbp_collection_in_scene(scene, collection):
            return collection
    try:
        return scene.collection if scene is not None else None
    except FBP_DATA_ERRORS:
        return None


def _fbp_ensure_lattice_link(helper, rig, plane, context=None):
    context = context or getattr(bpy, "context", None)
    target_collection = _fbp_lattice_target_collection(rig, plane, context)
    if helper is None or target_collection is None:
        _fbp_set_lattice_error(rig, "No writable Scene collection is available for the Lattice cage")
        return False
    first_error = None
    candidates = [target_collection]
    try:
        scene_root = getattr(getattr(context, "scene", None), "collection", None)
        if scene_root is not None and scene_root is not target_collection:
            candidates.append(scene_root)
    except FBP_DATA_ERRORS:
        pass
    for collection in candidates:
        try:
            if not any(existing is collection for existing in helper.users_collection):
                collection.objects.link(helper)
            try:
                view_layer = getattr(context, "view_layer", None)
                if view_layer is not None:
                    view_layer.update()
            except FBP_DATA_ERRORS:
                pass
            return True
        except FBP_DATA_ERRORS as exc:
            if first_error is None:
                first_error = exc
    _fbp_set_lattice_error(rig, "Could not link the Lattice cage to the active Scene", first_error)
    return False


def _fbp_cleanup_incomplete_lattice_setup(rig, *, force=False):
    """Remove owned partial Lattice data, including failed previous attempts.

    A merely linked helper/modifier pair is not enough to count as healthy. The
    previous early return preserved broken cages after a visibility or View
    Layer error, which explains the common pattern where the first click created
    something but reported an error and every following click failed again.
    """
    if rig is None:
        return False
    plane = _fbp_plane(rig, repair=False)
    helper = _fbp_lattice_object(rig)
    modifier = _fbp_lattice_modifier(plane)
    if not force and _fbp_lattice_contract_is_valid(rig, plane, helper, modifier):
        return False

    changed = False
    if plane is not None:
        stored_names = set()
        for key in (_FBP_LATTICE_MODIFIER_REF_KEY, _FBP_LATTICE_DETAIL_REF_KEY):
            try:
                name = str(plane.get(key, "") or "")
                if name:
                    stored_names.add(name)
            except FBP_DATA_ERRORS:
                pass
        for owned in tuple(getattr(plane, "modifiers", ()) or ()):
            try:
                name = str(getattr(owned, "name", "") or "")
                is_owned = (
                    name in stored_names
                    or (getattr(owned, "type", "") == "LATTICE" and _fbp_modifier_name_matches(
                        owned, _FBP_LATTICE_MODIFIER_NAME
                    ))
                    or (getattr(owned, "type", "") == "SUBSURF" and _fbp_modifier_name_matches(
                        owned, _FBP_LATTICE_DETAIL_MODIFIER_NAME
                    ))
                )
                if is_owned:
                    plane.modifiers.remove(owned)
                    changed = True
            except FBP_DATA_ERRORS:
                continue
        _fbp_store_modifier_reference(plane, _FBP_LATTICE_MODIFIER_REF_KEY, None)
        _fbp_store_modifier_reference(plane, _FBP_LATTICE_DETAIL_REF_KEY, None)

    try:
        # One armature holds every handle and bone: drop it, then its Hooks.
        from .lattice_bones import remove_armature
        changed = bool(remove_armature(rig, helper)) or changed
        from .lattice_pins import remove_all_pins
        changed = bool(remove_all_pins(rig, helper)) or changed
    except (ImportError,) + FBP_DATA_ERRORS:
        pass

    owner_name = str(getattr(rig, "name", "") or "")
    helpers = []
    if helper is not None:
        helpers.append(helper)
    try:
        for obj in tuple(getattr(bpy.data, "objects", ()) or ()):
            if getattr(obj, "type", "") != "LATTICE" or obj in helpers:
                continue
            try:
                owned = (
                    str(obj.get(_FBP_LATTICE_OWNER_KEY, "") or "") == owner_name
                    or (
                        getattr(obj, "parent", None) is rig
                        and str(obj.get(_FBP_LATTICE_EFFECT_KEY, "") or "") == FBP_EFFECT_LATTICE
                    )
                )
            except FBP_DATA_ERRORS:
                owned = False
            if owned:
                helpers.append(obj)
    except FBP_DATA_ERRORS:
        pass

    for owned_helper in helpers:
        data = getattr(owned_helper, "data", None)
        try:
            bpy.data.objects.remove(owned_helper, do_unlink=True)
            changed = True
        except FBP_DATA_ERRORS:
            pass
        try:
            if data is not None and data.users == 0:
                bpy.data.lattices.remove(data)
        except FBP_DATA_ERRORS:
            pass
    try:
        if getattr(rig, "fbp_lattice_object", None) is not None:
            rig.fbp_lattice_object = None
            changed = True
        if _FBP_LATTICE_HELPER_NAME_KEY in rig:
            del rig[_FBP_LATTICE_HELPER_NAME_KEY]
            changed = True
    except FBP_DATA_ERRORS:
        pass
    repair_key = _fbp_lattice_error_key(rig)
    _FBP_LATTICE_HELPER_RESOLVE_CACHE.pop(repair_key, None)
    _FBP_LATTICE_REPAIR_ATTEMPTED.pop(repair_key, None)
    _FBP_LATTICE_REPAIR_PENDING.discard(repair_key)
    return changed

def _fbp_claim_lattice_helper(rig, helper, *, trusted=False):
    """Repair and return a cage owned by ``rig``.

    A rig pointer, parent relation or Lattice modifier binding is authoritative.
    Older builds stored only a readable owner name, which becomes stale after a
    layer rename and previously made a perfectly valid cage look missing.
    """
    if rig is None or helper is None:
        return None
    try:
        if getattr(helper, "type", "") != "LATTICE" or getattr(helper, "data", None) is None:
            return None
        owner_name = str(getattr(rig, "name", "") or "")
        stored_owner = str(helper.get(_FBP_LATTICE_OWNER_KEY, "") or "")
        helper_parent = getattr(helper, "parent", None)
        parent_matches = helper_parent is rig
        # Duplicating a layer can temporarily copy PointerProperties and modifier
        # bindings to the original cage. Never steal a cage that is still owned
        # by another live Frame By Plane rig; the transactional apply path will
        # instead remove the copied binding and create a private helper.
        foreign_parent = bool(
            helper_parent is not None
            and helper_parent is not rig
            and bool(getattr(helper_parent, "is_fbp_control", False))
        )
        foreign_owner = None
        if stored_owner and stored_owner != owner_name:
            foreign_owner = bpy.data.objects.get(stored_owner)
        foreign_owner_live = bool(
            foreign_owner is not None
            and foreign_owner is not rig
            and bool(getattr(foreign_owner, "is_fbp_control", False))
        )
        if (foreign_parent or foreign_owner_live) and not parent_matches:
            return None
        if not trusted and stored_owner not in {"", owner_name} and not parent_matches:
            return None
        # Resolver calls happen during every sidebar redraw. Write Blender data
        # only when repair is actually needed; assigning an unchanged ID property
        # still tags the datablock and can trigger unnecessary depsgraph work.
        if stored_owner != owner_name:
            helper[_FBP_LATTICE_OWNER_KEY] = owner_name
        if str(helper.get(_FBP_LATTICE_EFFECT_KEY, "") or "") != FBP_EFFECT_LATTICE:
            helper[_FBP_LATTICE_EFFECT_KEY] = FBP_EFFECT_LATTICE
        if not parent_matches:
            world = helper.matrix_world.copy()
            helper.parent = rig
            helper.matrix_world = world
        if getattr(rig, "fbp_lattice_object", None) is not helper:
            rig.fbp_lattice_object = helper
            fbp_stamp_reference(rig, helper)
        try:
            from .ownership import tag_lattice_helper_contract
            tag_lattice_helper_contract(helper, rig)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
        try:
            if str(rig.get(_FBP_LATTICE_HELPER_NAME_KEY, "") or "") != str(helper.name):
                rig[_FBP_LATTICE_HELPER_NAME_KEY] = str(helper.name)
        except FBP_DATA_ERRORS:
            pass
        cache_key = _fbp_lattice_error_key(rig)
        try:
            object_count = len(bpy.data.objects)
        except FBP_DATA_ERRORS:
            object_count = -1
        _FBP_LATTICE_HELPER_RESOLVE_CACHE[cache_key] = (object_count, str(helper.name))
        return helper
    except FBP_DATA_ERRORS:
        return None


def _fbp_lattice_object(rig):
    """Resolve the owned cage with O(1) common paths and one cached recovery scan."""
    if rig is None:
        return None

    # 1. The saved pointer is the fastest and strongest ownership signal.
    try:
        helper = _fbp_claim_lattice_helper(
            rig, getattr(rig, "fbp_lattice_object", None), trusted=True
        )
        if helper is not None:
            return helper
    except FBP_DATA_ERRORS:
        pass

    # Cached recovery resolution comes before any collection/property walks. The
    # common missing-cage UI state then costs only two dictionary lookups.
    cache_key = _fbp_lattice_error_key(rig)
    try:
        object_count = len(bpy.data.objects)
    except FBP_DATA_ERRORS:
        object_count = -1
    cached = _FBP_LATTICE_HELPER_RESOLVE_CACHE.get(cache_key)
    if cached is not None and int(cached[0]) == object_count:
        cached_name = str(cached[1] or "")
        if not cached_name:
            return None
        helper = _fbp_claim_lattice_helper(
            rig, bpy.data.objects.get(cached_name), trusted=True
        )
        if helper is not None:
            return helper

    # 2. The modifier binding is authoritative even when rename/undo invalidated
    # the rig pointer or readable owner metadata. This is the main recovery path
    # after rename, duplication or Undo.
    try:
        plane = _fbp_plane(rig, repair=False)
        modifier = _fbp_lattice_modifier(plane)
        candidate = getattr(modifier, "object", None) if modifier is not None else None
        helper = _fbp_claim_lattice_helper(rig, candidate, trusted=True)
        if helper is not None:
            return helper
    except FBP_DATA_ERRORS:
        pass

    # 3. Stored helper name survives PointerProperty recovery failures cheaply.
    try:
        helper_name = str(rig.get(_FBP_LATTICE_HELPER_NAME_KEY, "") or "")
        if helper_name:
            helper = _fbp_claim_lattice_helper(
                rig, bpy.data.objects.get(helper_name), trusted=True
            )
            if helper is not None:
                return helper
    except FBP_DATA_ERRORS:
        pass

    # 4. Metadata-only recovery requires one global scan. Cache the negative
    # result as well: this function is called from panel draw and must stay O(1)
    # after the first recovery attempt. ``Object.children`` is intentionally not
    # used here because Blender computes it by scanning every Object.
    owner_name = str(getattr(rig, "name", "") or "")
    if not owner_name:
        return None
    cached = _FBP_LATTICE_HELPER_RESOLVE_CACHE.get(cache_key)
    if cached is not None and int(cached[0]) == object_count:
        cached_name = str(cached[1] or "")
        if not cached_name:
            return None
        helper = _fbp_claim_lattice_helper(
            rig, bpy.data.objects.get(cached_name), trusted=True
        )
        if helper is not None:
            return helper

    helper = None
    try:
        for obj in tuple(getattr(bpy.data, "objects", ()) or ()):
            try:
                if getattr(obj, "type", "") != "LATTICE":
                    continue
                metadata_owner = str(obj.get(_FBP_LATTICE_OWNER_KEY, "") or "") == owner_name
                parent_owner = (
                    getattr(obj, "parent", None) is rig
                    and str(obj.get(_FBP_LATTICE_EFFECT_KEY, "") or "") == FBP_EFFECT_LATTICE
                )
                if not (metadata_owner or parent_owner):
                    continue
            except FBP_DATA_ERRORS:
                continue
            helper = _fbp_claim_lattice_helper(rig, obj, trusted=True)
            if helper is not None:
                break
    except FBP_DATA_ERRORS:
        helper = None
    _FBP_LATTICE_HELPER_RESOLVE_CACHE[cache_key] = (
        object_count, str(getattr(helper, "name", "") or "")
    )
    return helper


def _fbp_modifier_name_matches(modifier, base_name):
    """Match an addon-owned modifier without relying on unsupported ID props."""
    try:
        name = str(getattr(modifier, "name", "") or "")
        return name == base_name or name.startswith(f"{base_name}.")
    except FBP_DATA_ERRORS:
        return False


def _fbp_stored_modifier(plane, key, modifier_type):
    if plane is None:
        return None
    try:
        name = str(plane.get(key, "") or "")
        if not name:
            return None
        modifier = plane.modifiers.get(name)
        if modifier is not None and str(getattr(modifier, "type", "") or "") == modifier_type:
            return modifier
    except FBP_DATA_ERRORS:
        pass
    return None


def _fbp_store_modifier_reference(plane, key, modifier):
    if plane is None:
        return False
    try:
        if modifier is None:
            if key in plane:
                del plane[key]
        else:
            plane[key] = str(modifier.name)
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_lattice_modifier(plane):
    if plane is None:
        return None
    stored = _fbp_stored_modifier(plane, _FBP_LATTICE_MODIFIER_REF_KEY, "LATTICE")
    if stored is not None:
        return stored
    for modifier in tuple(getattr(plane, "modifiers", ())):
        try:
            if getattr(modifier, "type", "") == "LATTICE" and _fbp_modifier_name_matches(
                modifier, _FBP_LATTICE_MODIFIER_NAME
            ):
                _fbp_store_modifier_reference(plane, _FBP_LATTICE_MODIFIER_REF_KEY, modifier)
                return modifier
        except FBP_DATA_ERRORS:
            continue
    return None


def _fbp_lattice_detail_modifier(plane):
    if plane is None:
        return None
    stored = _fbp_stored_modifier(plane, _FBP_LATTICE_DETAIL_REF_KEY, "SUBSURF")
    if stored is not None:
        return stored
    for modifier in tuple(getattr(plane, "modifiers", ())):
        try:
            if getattr(modifier, "type", "") == "SUBSURF" and _fbp_modifier_name_matches(
                modifier, _FBP_LATTICE_DETAIL_MODIFIER_NAME
            ):
                _fbp_store_modifier_reference(plane, _FBP_LATTICE_DETAIL_REF_KEY, modifier)
                return modifier
        except FBP_DATA_ERRORS:
            continue
    return None


def _fbp_lattice_mesh_detail_mode(rig):
    try:
        mode = str(getattr(rig, "fbp_lattice_mesh_detail_mode", "AUTO") or "AUTO").upper()
    except FBP_DATA_ERRORS:
        mode = "AUTO"
    return mode if mode in {"AUTO", "CUSTOM"} else "AUTO"


def _fbp_lattice_mesh_density_multiplier(rig):
    try:
        density = str(getattr(rig, "fbp_lattice_mesh_density", "DOUBLE") or "DOUBLE").upper()
    except FBP_DATA_ERRORS:
        density = "DOUBLE"
    return {"MATCH": 1.0, "DOUBLE": 2.0, "QUADRUPLE": 4.0}.get(density, 2.0)


_FBP_LATTICE_GRID_PRESET_LOOPS = {
    "CORNERS": (0, 0),
    "BASIC": (1, 1),
    "LOOPS_2": (2, 2),
    "LOOPS_4": (4, 4),
}


def _fbp_lattice_grid_loops(rig):
    """Return internal loop counts; corner control points are not counted."""
    try:
        preset = str(getattr(rig, "fbp_lattice_grid_preset", "LOOPS_2") or "LOOPS_2").upper()
    except FBP_DATA_ERRORS:
        preset = "LOOPS_2"
    if preset in _FBP_LATTICE_GRID_PRESET_LOOPS:
        return _FBP_LATTICE_GRID_PRESET_LOOPS[preset]
    try:
        loops_u = max(0, min(62, int(getattr(rig, "fbp_lattice_custom_loops_u", 6) or 0)))
        loops_v = max(0, min(62, int(getattr(rig, "fbp_lattice_custom_loops_v", 6) or 0)))
    except FBP_DATA_ERRORS:
        loops_u = loops_v = 6
    return loops_u, loops_v


def _fbp_apply_lattice_grid_settings(rig):
    """Translate user-facing internal loops to Blender Lattice point counts."""
    if rig is None:
        return False
    loops_u, loops_v = _fbp_lattice_grid_loops(rig)
    target_u = max(2, min(64, loops_u + 2))
    target_v = max(2, min(64, loops_v + 2))
    changed = False
    try:
        if int(getattr(rig, "fbp_lattice_points_u", 4) or 4) != target_u:
            fbp_set_rna_property_silent(rig, "fbp_lattice_points_u", target_u)
            changed = True
        if int(getattr(rig, "fbp_lattice_points_v", 4) or 4) != target_v:
            fbp_set_rna_property_silent(rig, "fbp_lattice_points_v", target_v)
            changed = True
    except FBP_DATA_ERRORS:
        return False
    return changed


def _fbp_lattice_mesh_detail_levels(rig):
    """Return Simple Subdivision levels for the requested planar mesh density.

    Blender's Simple Subdivision doubles the number of face segments per level,
    so automatic mode converts the cage cell count into the smallest power-of-two
    mesh grid meeting the requested density. Custom mode exposes Blender's native
    levels directly.
    """
    if _fbp_lattice_mesh_detail_mode(rig) == "CUSTOM":
        try:
            return max(0, min(6, int(getattr(rig, "fbp_lattice_mesh_subdivisions", 2) or 0)))
        except FBP_DATA_ERRORS:
            return 2
    try:
        cage_cells = max(
            1,
            int(getattr(rig, "fbp_lattice_points_u", 2) or 2) - 1,
            int(getattr(rig, "fbp_lattice_points_v", 2) or 2) - 1,
        )
    except FBP_DATA_ERRORS:
        cage_cells = 1
    target_segments = max(1, int(math.ceil(cage_cells * _fbp_lattice_mesh_density_multiplier(rig))))
    return max(0, min(6, int(math.ceil(math.log2(target_segments)))))


def _fbp_sync_lattice_detail_modifier(rig, plane, lattice_modifier=None):
    """Create or update the lightweight Simple Subdivision before Lattice."""
    levels = _fbp_lattice_mesh_detail_levels(rig)
    detail = _fbp_lattice_detail_modifier(plane)
    if levels <= 0:
        if detail is not None:
            try:
                plane.modifiers.remove(detail)
                _fbp_store_modifier_reference(plane, _FBP_LATTICE_DETAIL_REF_KEY, None)
                return None
            except FBP_DATA_ERRORS:
                return detail
        _fbp_store_modifier_reference(plane, _FBP_LATTICE_DETAIL_REF_KEY, None)
        return None
    if detail is None:
        try:
            detail = plane.modifiers.new(_FBP_LATTICE_DETAIL_MODIFIER_NAME, "SUBSURF")
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not add Lattice detail modifier", exc)
            return None
    try:
        detail.subdivision_type = 'SIMPLE'
        detail.levels = levels
        detail.render_levels = levels
        # SIMPLE subdivision has no smoothing cost. Hide generated interior
        # control edges and disable edit-cage evaluation to keep dense planes
        # responsive while the user manipulates the Lattice points.
        detail.show_only_control_edges = True
        detail.show_in_editmode = False
        detail.show_on_cage = False
        detail.show_viewport = _fbp_stored_effect_visibility(rig, FBP_EFFECT_LATTICE, True)
        detail.show_render = _fbp_stored_effect_render_visibility(rig, FBP_EFFECT_LATTICE, True)
        _fbp_store_modifier_reference(plane, _FBP_LATTICE_DETAIL_REF_KEY, detail)
        if lattice_modifier is not None:
            detail_index = next((i for i, item in enumerate(plane.modifiers) if item == detail), -1)
            lattice_index = next((i for i, item in enumerate(plane.modifiers) if item == lattice_modifier), -1)
            if detail_index >= 0 and lattice_index >= 0 and detail_index > lattice_index:
                plane.modifiers.move(detail_index, lattice_index)
    except FBP_DATA_ERRORS:
        pass
    return detail


def _fbp_lattice_local_bounds(plane):
    """Return stable undeformed local bounds for the image plane.

    Read the mesh data first: ``Object.bound_box`` reports the evaluated
    object, so a deformed cage (or a Thickness effect) would otherwise refit
    the Lattice around its own deformation.
    """
    try:
        points = [vertex.co.copy() for vertex in plane.data.vertices]
    except FBP_DATA_ERRORS:
        points = []
    if not points:
        try:
            points = [Vector(point) for point in tuple(plane.bound_box or ())]
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            points = []
    if not points:
        points = [Vector((-0.5, -0.5, 0.0)), Vector((0.5, 0.5, 0.0))]
    minimum = Vector((
        min(point.x for point in points),
        min(point.y for point in points),
        min(point.z for point in points),
    ))
    maximum = Vector((
        max(point.x for point in points),
        max(point.y for point in points),
        max(point.z for point in points),
    ))
    return minimum, maximum


def _fbp_lattice_fit_matrix(plane, bounds=None):
    """Return a world transform enclosing the plane in its own local axes."""
    minimum, maximum = bounds or _fbp_lattice_local_bounds(plane)
    center = (minimum + maximum) * 0.5
    size = maximum - minimum
    size.x = max(abs(float(size.x)), 0.001)
    size.y = max(abs(float(size.y)), 0.001)
    # Keep a small non-zero local Z scale even for the planar one-layer cage.
    # This preserves an invertible object transform without adding overlapping
    # front/back control points.
    size.z = max(abs(float(size.z)), min(size.x, size.y) * 0.08, 0.01)
    local = Matrix.Translation(center) @ Matrix.Diagonal((size.x, size.y, size.z, 1.0))
    return plane.matrix_world @ local


def _fbp_lattice_runtime_key(rig):
    try:
        return fbp_obj_runtime_key(rig)
    except FBP_DATA_ERRORS:
        return None


def _fbp_lattice_matrix_signature(matrix, precision=7):
    try:
        return tuple(round(float(value), precision) for row in matrix for value in row)
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return ()


def _fbp_lattice_bounds_signature(plane, precision=7):
    try:
        minimum, maximum = _fbp_lattice_local_bounds(plane)
        return tuple(round(float(value), precision) for value in (*minimum, *maximum))
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return ()


def _fbp_lattice_scene_camera(scene=None):
    scene = scene or getattr(bpy.context, "scene", None)
    try:
        camera = getattr(scene, "camera", None)
        if camera is not None and getattr(camera, "type", "") == "CAMERA":
            return camera
    except FBP_DATA_ERRORS:
        pass
    return None


def _fbp_lattice_mode(rig):
    try:
        return str(getattr(rig, "fbp_lattice_mode", "FREEFORM") or "FREEFORM").upper()
    except FBP_DATA_ERRORS:
        return "FREEFORM"


def _fbp_lattice_camera_flatten_enabled(rig):
    try:
        return (
            _fbp_is_enabled(rig, FBP_EFFECT_LATTICE)
            and _fbp_lattice_mode(rig) == "CAMERA_FLATTEN"
        )
    except FBP_DATA_ERRORS:
        return False


def _fbp_lattice_live_enabled(rig):
    """True for cages Python rewrites on motion and frame change."""
    try:
        if not _fbp_is_enabled(rig, FBP_EFFECT_LATTICE):
            return False
        mode = _fbp_lattice_mode(rig)
        if mode == "CORNER_PIN":
            return True
        return mode == "CAMERA_FLATTEN" and bool(getattr(rig, "fbp_lattice_live_update", True))
    except FBP_DATA_ERRORS:
        return False


def _fbp_apply_lattice_corner_pin(rig, *, force=False):
    """Map the cage onto the four corner handles with a true perspective."""
    if rig is None or _fbp_lattice_mode(rig) != "CORNER_PIN":
        return False
    helper = _fbp_lattice_object(rig)
    plane = _fbp_plane(rig, repair=False)
    if helper is None or plane is None:
        return False
    try:
        # Handles are only created by Set Up (it needs Edit Mode); a live
        # update with no handles leaves the cage as it is.
        from .lattice_corner_pin import apply
        return bool(apply(rig, helper, force=force))
    except (ImportError,) + FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update the Corner Pin", exc)
        return False


def _fbp_apply_lattice_live(rig, *, scene=None, force=False):
    if _fbp_lattice_mode(rig) == "CORNER_PIN":
        return _fbp_apply_lattice_corner_pin(rig, force=force)
    return _fbp_apply_lattice_camera_flatten(rig, scene=scene, force=force)


def schedule_lattice_corner_pin_update(rig):
    """Rewrite a Corner Pin cage right after its handles moved (no debounce)."""
    rig_name = str(getattr(rig, "name", "") or "")
    if not rig_name:
        return False

    def _run():
        current = bpy.data.objects.get(rig_name)
        if current is not None:
            _fbp_apply_lattice_corner_pin(current, force=False)
        return None

    try:
        from .safe_tasks import schedule_once
        return bool(schedule_once(f"lattice.corner_pin.{rig_name}", _run, first_interval=0.0))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def schedule_lattice_bones_rebind(rig):
    """Rebuild bone weights once the rest bones changed (after Edit Mode)."""
    rig_name = str(getattr(rig, "name", "") or "")
    if not rig_name:
        return False

    def _run():
        current = bpy.data.objects.get(rig_name)
        if current is None:
            return None
        helper = _fbp_lattice_object(current)
        plane = _fbp_plane(current, repair=False)
        try:
            from .lattice_bones import bind
            bind(current, helper, plane, force=False)
        except (ImportError,) + FBP_DATA_ERRORS:
            pass
        return None

    try:
        from .safe_tasks import schedule_once
        return bool(schedule_once(f"lattice.bones.rebind.{rig_name}", _run, first_interval=0.05))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def _fbp_update_lattice_data(rig, helper):
    """Synchronize cage topology and interpolation.

    Return True only when the point topology changed. Interpolation changes are
    deliberately excluded: older builds treated every interpolation update as a
    topology rebuild and silently reset all manual cage deformation.
    """
    data = getattr(helper, "data", None) if helper else None
    if data is None:
        return False
    # Frame By Plane layers are planar, therefore the cage uses one depth
    # layer. Each visible grid intersection is one selectable control point: a
    # 2 × 2 cage has exactly four corner points rather than front/back pairs.
    # Resizing resamples the current shape and its poses instead of resetting
    # them (Blender also locks the resolution while poses exist).
    try:
        from .lattice_poses import resize_preserving_shape
        topology_changed = resize_preserving_shape(
            helper,
            max(2, int(getattr(rig, "fbp_lattice_points_u", 4) or 4)),
            max(2, int(getattr(rig, "fbp_lattice_points_v", 4) or 4)),
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not resize the Lattice cage", exc)
        topology_changed = False
    interpolation = (
        "KEY_LINEAR"
        if _fbp_lattice_mode(rig) in {"CAMERA_FLATTEN", "CORNER_PIN"}
        else {
            "LINEAR": "KEY_LINEAR",
            "CARDINAL": "KEY_CARDINAL",
            "CATMULL_ROM": "KEY_CATMULL_ROM",
            "BSPLINE": "KEY_BSPLINE",
        }.get(str(getattr(rig, "fbp_lattice_interpolation", "BSPLINE") or "BSPLINE"), "KEY_BSPLINE")
    )
    for attribute in ("interpolation_type_u", "interpolation_type_v", "interpolation_type_w"):
        try:
            if str(getattr(data, attribute, "")) != interpolation:
                setattr(data, attribute, interpolation)
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
    return topology_changed


def _fbp_lattice_point_index(u_index, v_index, w_index, points_u, points_v):
    # Blender stores U as the fastest axis, followed by V and then W.
    return (
        int(u_index)
        + int(v_index) * int(points_u)
        + int(w_index) * int(points_u) * int(points_v)
    )


def _fbp_reset_lattice_points(helper):
    """Restore a regular undeformed lattice without replacing the datablock."""
    data = getattr(helper, "data", None) if helper else None
    if data is None:
        return False
    try:
        points_u = max(2, int(data.points_u))
        points_v = max(2, int(data.points_v))
        points_w = max(1, int(data.points_w))
        coordinates = [0.0] * (points_u * points_v * points_w * 3)
        for u_index in range(points_u):
            x = u_index / float(points_u - 1) - 0.5
            for v_index in range(points_v):
                y = v_index / float(points_v - 1) - 0.5
                for w_index in range(points_w):
                    z = 0.0 if points_w == 1 else (w_index / float(points_w - 1)) - 0.5
                    index = _fbp_lattice_point_index(
                        u_index, v_index, w_index, points_u, points_v
                    ) * 3
                    coordinates[index:index + 3] = (x, y, z)
        # Poses keep their own deformation on top of the reset rest cage.
        from .lattice_poses import write_rest_cage
        write_rest_cage(helper, coordinates)
        return True
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, IndexError):
        return False


def _fbp_lattice_flatten_signature(rig, plane, helper, camera, bounds=None):
    data = getattr(helper, "data", None)
    camera_data = getattr(camera, "data", None)
    try:
        influence = round(float(getattr(rig, "fbp_lattice_flatten_influence", 1.0) or 0.0), 7)
        dimensions = (
            int(getattr(data, "points_u", 0) or 0),
            int(getattr(data, "points_v", 0) or 0),
            int(getattr(data, "points_w", 0) or 0),
        )
        if bounds is None:
            bounds_signature = _fbp_lattice_bounds_signature(plane)
        else:
            minimum, maximum = bounds
            bounds_signature = tuple(
                round(float(value), 7) for value in (*minimum, *maximum)
            )
        return (
            _fbp_lattice_matrix_signature(plane.matrix_world),
            bounds_signature,
            _fbp_lattice_matrix_signature(camera.matrix_world),
            str(getattr(camera_data, "type", "PERSP") or "PERSP"),
            influence,
            dimensions,
            int(getattr(helper, "as_pointer", lambda: 0)()),
        )
    except FBP_DATA_ERRORS:
        return None


def _fbp_apply_lattice_camera_flatten(rig, *, scene=None, force=False):
    """Bake camera-space perspective using one projection setup per cage.

    Earlier builds rebuilt the camera basis for every control point and sampled
    plane bounds three times per update. A 64 × 64 cage therefore performed
    thousands of redundant matrix copies and quaternion conversions.
    """
    if not _fbp_lattice_camera_flatten_enabled(rig):
        return False
    plane = _fbp_plane(rig, repair=False)
    helper = _fbp_lattice_object(rig)
    camera = _fbp_lattice_scene_camera(scene)
    if plane is None or helper is None or camera is None:
        return False
    data = getattr(helper, "data", None)
    if data is None:
        return False

    try:
        expected_u = max(2, int(getattr(rig, "fbp_lattice_points_u", 4) or 4))
        expected_v = max(2, int(getattr(rig, "fbp_lattice_points_v", 4) or 4))
        if (int(data.points_u), int(data.points_v), int(data.points_w)) != (expected_u, expected_v, 1):
            _fbp_update_lattice_data(rig, helper)

        minimum, maximum = _fbp_lattice_local_bounds(plane)
        bounds = (minimum, maximum)
        signature = _fbp_lattice_flatten_signature(
            rig, plane, helper, camera, bounds=bounds
        )
        cache_key = _fbp_lattice_runtime_key(rig)
        if not force and cache_key is not None and _FBP_LATTICE_FLATTEN_CACHE.get(cache_key) == signature:
            return False

        fit_matrix = _fbp_lattice_fit_matrix(plane, bounds=bounds)
        if _fbp_lattice_matrix_signature(helper.matrix_world) != _fbp_lattice_matrix_signature(fit_matrix):
            helper.matrix_world = fit_matrix
        inverse_fit = fit_matrix.inverted_safe()
        plane_matrix = plane.matrix_world.copy()
        center_local = (minimum + maximum) * 0.5
        pivot_world = plane_matrix @ center_local

        camera_matrix = camera.matrix_world.copy()
        camera_forward = camera_matrix.to_quaternion() @ Vector((0.0, 0.0, -1.0))
        if camera_forward.length_squared <= 1.0e-12:
            return False
        camera_forward.normalize()
        camera_origin = camera_matrix.translation.copy()
        camera_type = str(getattr(getattr(camera, "data", None), "type", "PERSP") or "PERSP").upper()
        if camera_type not in {"PERSP", "ORTHO"}:
            return False
        perspective_plane_distance = (pivot_world - camera_origin).dot(camera_forward)
        influence = max(0.0, min(1.0, float(getattr(rig, "fbp_lattice_flatten_influence", 1.0) or 0.0)))

        points_u = max(2, int(data.points_u))
        points_v = max(2, int(data.points_v))
        points_w = max(1, int(data.points_w))
        min_x, max_x = float(minimum.x), float(maximum.x)
        min_y, max_y = float(minimum.y), float(maximum.y)
        center_z = float(center_local.z)
        span_x = max_x - min_x
        span_y = max_y - min_y
        inv_u = 1.0 / float(points_u - 1)
        inv_v = 1.0 / float(points_v - 1)
        layer_stride = points_u * points_v
        coordinates = [0.0] * (layer_stride * points_w * 3)

        for v_index in range(points_v):
            local_y = min_y + span_y * (v_index * inv_v)
            row_offset = v_index * points_u
            for u_index in range(points_u):
                local_x = min_x + span_x * (u_index * inv_u)
                source_world = plane_matrix @ Vector((local_x, local_y, center_z))
                if camera_type == "ORTHO":
                    target_world = source_world + camera_forward * (
                        (pivot_world - source_world).dot(camera_forward)
                    )
                else:
                    direction = source_world - camera_origin
                    denominator = direction.dot(camera_forward)
                    if abs(float(denominator)) <= 1.0e-10:
                        return False
                    target_world = camera_origin + direction * (
                        perspective_plane_distance / denominator
                    )
                if influence < 1.0:
                    target_world = source_world.lerp(target_world, influence)
                surface = inverse_fit @ target_world
                base_index = row_offset + u_index
                if points_w == 1:
                    target = base_index * 3
                    coordinates[target] = float(surface.x)
                    coordinates[target + 1] = float(surface.y)
                    coordinates[target + 2] = float(surface.z)
                else:
                    for w_index in range(points_w):
                        depth = (w_index / float(points_w - 1)) - 0.5
                        target = (base_index + w_index * layer_stride) * 3
                        coordinates[target] = float(surface.x)
                        coordinates[target + 1] = float(surface.y)
                        coordinates[target + 2] = float(surface.z + depth)

        # One bulk RNA write replaces thousands of individual co_deform
        # assignments and is the dominant Camera Flatten performance gain.
        # With poses the Basis key is rewritten too (Blender evaluates keys).
        from .lattice_poses import write_rest_cage
        write_rest_cage(helper, coordinates)

        helper[_FBP_LATTICE_SCHEMA_KEY] = _FBP_LATTICE_SCHEMA_VERSION
        helper[_FBP_LATTICE_MODE_KEY] = "CAMERA_FLATTEN"
        if bool(getattr(rig, "fbp_lattice_live_update", True)):
            helper[_FBP_LATTICE_BAKED_KEY] = False
        data.update_tag()
        helper.update_tag(refresh={'DATA'})
        if cache_key is not None and signature is not None:
            if len(_FBP_LATTICE_FLATTEN_CACHE) >= 512 and cache_key not in _FBP_LATTICE_FLATTEN_CACHE:
                _FBP_LATTICE_FLATTEN_CACHE.clear()
            _FBP_LATTICE_FLATTEN_CACHE[cache_key] = signature
        return True
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not flatten Lattice to camera", exc)
        return False


def _fbp_configure_lattice_visibility(rig, plane, helper, modifier, detail_modifier=None, *, context=None):
    """Apply presentation state without making cosmetic failures transactional."""
    viewport_visible = _fbp_stored_effect_visibility(rig, FBP_EFFECT_LATTICE, True)
    render_visible = _fbp_stored_effect_render_visibility(rig, FBP_EFFECT_LATTICE, True)
    show_cage = bool(getattr(rig, "fbp_lattice_show_cage", True))
    for owned_modifier in (modifier, detail_modifier):
        if owned_modifier is None:
            continue
        try:
            owned_modifier.show_viewport = viewport_visible
            owned_modifier.show_render = render_visible
        except FBP_DATA_ERRORS:
            pass
    try:
        helper.hide_render = True
        helper.display_type = "WIRE"
        helper.show_in_front = True
        # Only disable evaluation when the effect itself is disabled. Cage
        # drawing is controlled separately through hide_set.
        helper.hide_viewport = not viewport_visible
    except FBP_DATA_ERRORS:
        pass

    context = context or getattr(bpy, "context", None)
    try:
        view_layer = getattr(context, "view_layer", None)
        if view_layer is not None and view_layer.objects.get(helper.name) is not None:
            active = getattr(context, "active_object", None) or getattr(context, "object", None)
            selected = bool(
                (rig is not None and rig.select_get())
                or (plane is not None and plane.select_get())
                or helper.select_get()
                or active is helper
                or active is rig
                or active is plane
            )
            helper.hide_set(not bool(viewport_visible and show_cage and selected))
    except FBP_DATA_ERRORS:
        # An object outside the active View Layer can still evaluate correctly;
        # do not destroy a valid modifier just because its drawing state failed.
        pass


def fbp_focus_lattice_ui(context, rig):
    """Keep the Lattice row selected while its cage is active."""
    if context is None or rig is None:
        return False
    changed = False
    try:
        changed = _fbp_select_effect_row(rig, FBP_EFFECT_LATTICE, [rig]) or changed
    except FBP_DATA_ERRORS:
        pass
    return changed


def _fbp_select_lattice_helper(rig, helper, *, context=None):
    context = context or getattr(bpy, "context", None)
    if rig is None or helper is None or context is None:
        return False
    try:
        view_layer = getattr(context, "view_layer", None)
        if view_layer is None or view_layer.objects.get(helper.name) is None:
            return False
        if getattr(context, "mode", "OBJECT") != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in tuple(getattr(context, "selected_objects", ()) or ()):
            try:
                obj.select_set(False)
            except FBP_DATA_ERRORS:
                pass
        helper.hide_viewport = False
        helper.hide_set(False)
        helper.select_set(True)
        view_layer.objects.active = helper
        fbp_focus_lattice_ui(context, rig)
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_place_new_lattice(plane, modifier, detail_modifier):
    """Bend the plane before the effects that cover it with separate pieces.

    Blender's Lattice moves only real mesh: after Text Matrix, Array or tufts it
    changes nothing, and its detail subdivides every strand of Felt Fuzz.
    """
    target = next(
        (
            index for index, item in enumerate(plane.modifiers)
            if _fbp_geometry_effect_id_for_modifier(item) in FBP_MESH_PIECE_EFFECTS
        ),
        -1,
    )
    for item in (modifier, detail_modifier):
        index = list(plane.modifiers).index(item) if item is not None else -1
        if 0 <= target < index:
            plane.modifiers.move(index, target)


def _fbp_apply_lattice_effect(rig, *, select=False):
    """Create or repair a complete, editable Lattice setup transactionally."""
    issue = _fbp_lattice_compatibility_issue(rig)
    if issue:
        _fbp_set_lattice_error(rig, issue)
        return False
    plane = _fbp_plane(rig, repair=True)
    if plane is None:
        _fbp_set_lattice_error(rig, "The selected layer has no recoverable mesh plane")
        return False

    helper = _fbp_lattice_object(rig)
    modifier = _fbp_lattice_modifier(plane)
    detail_modifier = _fbp_lattice_detail_modifier(plane)
    # Never reuse a half-created pair from a previous failed attempt.
    if any(item is not None for item in (helper, modifier, detail_modifier)) and not _fbp_lattice_contract_is_valid(
        rig, plane, helper, modifier
    ):
        _fbp_cleanup_incomplete_lattice_setup(rig, force=True)
        helper = None
        modifier = None
        detail_modifier = None

    created_helper = False
    created_modifier = False
    data = None
    try:
        if helper is None:
            data = bpy.data.lattices.new(f"FBP Lattice • {rig.name}")
            helper = bpy.data.objects.new(f"FBP Lattice • {rig.name}", data)
            created_helper = True
            # Claim ownership before linking so rollback can still find and
            # remove the object when collection linking itself fails.
            helper[_FBP_LATTICE_OWNER_KEY] = str(rig.name)
            helper[_FBP_LATTICE_EFFECT_KEY] = FBP_EFFECT_LATTICE
            helper[_FBP_LATTICE_SCHEMA_KEY] = _FBP_LATTICE_SCHEMA_VERSION
            helper[_FBP_LATTICE_MODE_KEY] = _fbp_lattice_mode(rig)
            helper[_FBP_LATTICE_BAKED_KEY] = False
            rig.fbp_lattice_object = helper
            fbp_stamp_reference(rig, helper)
            if not _fbp_ensure_lattice_link(helper, rig, plane, getattr(bpy, "context", None)):
                raise RuntimeError(_fbp_last_lattice_error(rig) or "No writable Scene collection is available")
            helper.hide_render = True
            helper.display_type = "WIRE"
            helper.show_in_front = True
            helper.parent = rig
            helper.matrix_world = _fbp_lattice_fit_matrix(plane)
        else:
            if not _fbp_ensure_lattice_link(helper, rig, plane, getattr(bpy, "context", None)):
                raise RuntimeError(_fbp_last_lattice_error(rig) or "Could not relink the existing cage")

        helper_data = getattr(helper, "data", None)
        if helper_data is None:
            raise RuntimeError("The Lattice cage has no datablock")
        if int(getattr(helper_data, "users", 1) or 1) > 1:
            helper.data = helper_data.copy()
            helper_data = helper.data
        resolution_changed = _fbp_update_lattice_data(rig, helper)
        if created_helper or resolution_changed:
            helper.matrix_world = _fbp_lattice_fit_matrix(plane)
            if created_helper and not _fbp_reset_lattice_points(helper):
                raise RuntimeError("Could not initialize the Lattice control points")
            _fbp_stabilize_lattice_helper(helper)

        helper[_FBP_LATTICE_OWNER_KEY] = str(rig.name)
        helper[_FBP_LATTICE_EFFECT_KEY] = FBP_EFFECT_LATTICE
        helper[_FBP_LATTICE_SCHEMA_KEY] = _FBP_LATTICE_SCHEMA_VERSION
        helper[_FBP_LATTICE_MODE_KEY] = _fbp_lattice_mode(rig)
        try:
            from .ownership import tag_lattice_helper_contract
            tag_lattice_helper_contract(helper, rig)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
        _fbp_stabilize_lattice_helper(helper)
        if _fbp_lattice_mode(rig) == "CAMERA_FLATTEN" and bool(getattr(rig, "fbp_lattice_live_update", True)):
            helper[_FBP_LATTICE_BAKED_KEY] = False

        modifier = _fbp_lattice_modifier(plane)
        if modifier is None:
            modifier = plane.modifiers.new(_FBP_LATTICE_MODIFIER_NAME, "LATTICE")
            created_modifier = True
        modifier.object = helper
        _fbp_store_modifier_reference(plane, _FBP_LATTICE_MODIFIER_REF_KEY, modifier)

        # Mesh detail improves deformation but is not allowed to invalidate an
        # otherwise functional cage. A failed Subdivision modifier can be
        # repaired later without blocking the Lattice itself.
        try:
            detail_modifier = _fbp_sync_lattice_detail_modifier(rig, plane, modifier)
        except FBP_DATA_ERRORS as exc:
            detail_modifier = None
            fbp_warn("Could not update optional Lattice mesh detail", exc)

        if created_modifier:
            _fbp_place_new_lattice(plane, modifier, detail_modifier)

        if not _fbp_lattice_contract_is_valid(rig, plane, helper, modifier):
            raise RuntimeError("Blender did not accept the Lattice modifier binding")

        _fbp_configure_lattice_visibility(
            rig, plane, helper, modifier, detail_modifier, context=getattr(bpy, "context", None)
        )
        if _fbp_lattice_mode(rig) == "CAMERA_FLATTEN":
            _fbp_apply_lattice_camera_flatten(
                rig,
                scene=getattr(getattr(bpy, "context", None), "scene", None),
                force=bool(created_helper or created_modifier or resolution_changed),
            )
        elif _fbp_lattice_mode(rig) == "CORNER_PIN":
            _fbp_stabilize_lattice_helper(helper)
            _fbp_apply_lattice_corner_pin(
                rig, force=bool(created_helper or created_modifier or resolution_changed)
            )
        else:
            _fbp_stabilize_lattice_helper(helper)

        try:
            # The cage may have moved or changed resolution: keep pins bound.
            from .lattice_pins import sync_after_cage_change
            sync_after_cage_change(rig, helper, plane)
        except (ImportError,) + FBP_DATA_ERRORS as exc:
            fbp_warn("Could not rebind the Lattice pins", exc)

        if select:
            _fbp_select_lattice_helper(rig, helper, context=getattr(bpy, "context", None))
        _fbp_invalidate_live_lattice_cache()
        repair_key = _fbp_lattice_error_key(rig)
        _FBP_LATTICE_REPAIR_ATTEMPTED.pop(repair_key, None)
        _FBP_LATTICE_REPAIR_PENDING.discard(repair_key)
        _fbp_clear_lattice_error(rig)
        return True
    except Exception as exc:
        # This is the transaction boundary for Blender RNA calls. Keep the exact
        # reason for the UI and always remove generated partial state.
        _fbp_set_lattice_error(rig, "Lattice setup failed", exc)
        if created_helper or created_modifier or not _fbp_lattice_contract_is_valid(rig, plane, helper, modifier):
            _fbp_cleanup_incomplete_lattice_setup(rig, force=True)
        else:
            _fbp_configure_lattice_visibility(
                rig, plane, helper, modifier, detail_modifier, context=getattr(bpy, "context", None)
            )
        try:
            if data is not None and data.users == 0:
                bpy.data.lattices.remove(data)
        except FBP_DATA_ERRORS:
            pass
        return False

def _fbp_lattice_repair_signature(rig):
    """Cheap signature used to attempt automatic repair once per broken state."""
    plane = _fbp_plane(rig, repair=False)
    modifier = _fbp_lattice_modifier(plane)
    try:
        helper_pointer = getattr(rig, "fbp_lattice_object", None)
        helper_name = str(getattr(helper_pointer, "name", "") or "")
    except FBP_DATA_ERRORS:
        helper_name = ""
    try:
        stored_name = str(rig.get(_FBP_LATTICE_HELPER_NAME_KEY, "") or "")
    except FBP_DATA_ERRORS:
        stored_name = ""
    try:
        bound_name = str(getattr(getattr(modifier, "object", None), "name", "") or "")
    except FBP_DATA_ERRORS:
        bound_name = ""
    try:
        object_count = len(bpy.data.objects)
    except FBP_DATA_ERRORS:
        object_count = -1
    return (
        object_count,
        str(getattr(plane, "name", "") or ""),
        str(getattr(modifier, "name", "") or ""),
        helper_name,
        stored_name,
        bound_name,
    )


def _fbp_schedule_lattice_contract_repair(rig, *, first_interval=0.02):
    """Queue one non-recursive repair for an active incomplete Lattice."""
    if rig is None or fbp_render_mutation_blocked():
        return False
    try:
        active = bool(
            _fbp_is_enabled(rig, FBP_EFFECT_LATTICE)
            or getattr(rig, "fbp_lattice_object", None)
            or _fbp_lattice_modifier(_fbp_plane(rig, repair=False))
        )
    except FBP_DATA_ERRORS:
        active = False
    if not active:
        return False
    plane = _fbp_plane(rig, repair=False)
    helper = _fbp_lattice_object(rig)
    modifier = _fbp_lattice_modifier(plane)
    if _fbp_lattice_contract_is_valid(rig, plane, helper, modifier):
        return False

    key = _fbp_lattice_error_key(rig)
    signature = _fbp_lattice_repair_signature(rig)
    if key in _FBP_LATTICE_REPAIR_PENDING:
        return True
    if _FBP_LATTICE_REPAIR_ATTEMPTED.get(key) == signature:
        return False
    _FBP_LATTICE_REPAIR_PENDING.add(key)
    _FBP_LATTICE_REPAIR_ATTEMPTED[key] = signature
    rig_key = _fbp_lattice_runtime_key(rig)
    rig_name = str(getattr(rig, "name", "") or "")

    def _run():
        _FBP_LATTICE_REPAIR_PENDING.discard(key)
        active_rig = fbp_find_id_by_runtime_key(bpy.data.objects, rig_key, rig_name)
        if active_rig is None or fbp_render_mutation_blocked():
            return None
        try:
            _fbp_set_enabled(active_rig, FBP_EFFECT_LATTICE, True)
            if _fbp_apply_lattice_effect(active_rig, select=False):
                _FBP_LATTICE_REPAIR_ATTEMPTED.pop(key, None)
        except FBP_DATA_ERRORS:
            pass
        return None

    try:
        from .safe_tasks import schedule_once
        if schedule_once(
            f"lattice.contract_repair.{rig_key or rig_name}",
            _run,
            first_interval=max(0.0, float(first_interval)),
        ):
            return True
        # An equivalent safe task may already exist after module reload.
        return True
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        _FBP_LATTICE_REPAIR_PENDING.discard(key)
        _run()
        return _fbp_lattice_contract_is_valid(rig)


def fbp_repair_existing_lattice_contracts():
    """Repair enabled/owned Lattice effects once after register or file load."""
    repaired = 0
    seen = set()
    try:
        from .layers import iter_scene_fbp_rigs
    except (ImportError, AttributeError):
        iter_scene_fbp_rigs = None
    for scene in tuple(getattr(bpy.data, "scenes", ()) or ()):
        rigs = iter_scene_fbp_rigs(scene, fallback=True) if iter_scene_fbp_rigs else ()
        for rig in rigs:
            try:
                key = fbp_obj_runtime_key(rig)
                if key is None or key in seen or not bool(getattr(rig, "is_fbp_control", False)):
                    continue
                seen.add(key)
                plane = _fbp_plane(rig, repair=False)
                modifier = _fbp_lattice_modifier(plane)
                active = bool(
                    _fbp_is_enabled(rig, FBP_EFFECT_LATTICE)
                    or getattr(rig, "fbp_lattice_object", None)
                    or modifier
                )
                if not active:
                    continue
                helper = _fbp_lattice_object(rig)
                if _fbp_lattice_contract_is_valid(rig, plane, helper, modifier):
                    _fbp_stabilize_lattice_helper(helper)
                    continue
                _fbp_set_enabled(rig, FBP_EFFECT_LATTICE, True)
                repaired += int(_fbp_apply_lattice_effect(rig, select=False))
            except FBP_DATA_ERRORS:
                continue
    return repaired


def _fbp_remove_lattice_effect(rig):
    # Deleting the active cage datablock while Blender is in Lattice Edit Mode
    # is unreliable. Return to Object Mode first, then remove only the generated
    # helper and modifiers and finally restore the layer rig selection.
    helper = _fbp_lattice_object(rig)
    context = getattr(bpy, "context", None)
    try:
        if (
            helper is not None
            and context is not None
            and getattr(context, "active_object", None) is helper
            and str(getattr(context, "mode", "OBJECT") or "OBJECT") != "OBJECT"
        ):
            bpy.ops.object.mode_set(mode="OBJECT")
    except FBP_DATA_ERRORS:
        pass
    cache_key = _fbp_lattice_runtime_key(rig)
    if cache_key is not None:
        _FBP_LATTICE_FLATTEN_CACHE.pop(cache_key, None)
    changed = _fbp_cleanup_incomplete_lattice_setup(rig, force=True)
    try:
        if context is not None and rig is not None:
            for obj in tuple(getattr(context, "selected_objects", ()) or ()):
                obj.select_set(False)
            rig.hide_set(False)
            rig.select_set(True)
            context.view_layer.objects.active = rig
    except FBP_DATA_ERRORS:
        pass
    _fbp_invalidate_live_lattice_cache()
    _fbp_clear_lattice_error(rig)
    return changed


def fbp_lattice_contract_report(rig, *, repair=False):
    """Return lightweight release-audit data for one active Lattice effect."""
    result = {
        "active": False,
        "valid": True,
        "repaired": 0,
        "issues": [],
        "warnings": [],
    }
    if rig is None:
        return result
    try:
        plane_hint = _fbp_plane(rig, repair=False)
        result["active"] = bool(
            _fbp_is_enabled(rig, FBP_EFFECT_LATTICE)
            or _fbp_lattice_object(rig)
            or _fbp_lattice_modifier(plane_hint)
        )
    except FBP_DATA_ERRORS:
        return result
    if not result["active"]:
        return result

    issue = _fbp_lattice_compatibility_issue(rig)
    if issue:
        result["valid"] = False
        result["issues"].append(issue)
        return result

    plane = _fbp_plane(rig, repair=bool(repair))
    helper = _fbp_lattice_object(rig)
    modifier = _fbp_lattice_modifier(plane)
    if repair and not _fbp_lattice_contract_is_valid(rig, plane, helper, modifier):
        if _fbp_apply_lattice_effect(rig, select=False):
            result["repaired"] += 1
            plane = _fbp_plane(rig, repair=False)
            helper = _fbp_lattice_object(rig)
            modifier = _fbp_lattice_modifier(plane)

    if not _fbp_lattice_contract_is_valid(rig, plane, helper, modifier):
        result["valid"] = False
        result["issues"].append("Lattice cage or modifier binding is incomplete")
        return result

    if repair:
        try:
            if getattr(helper, "parent", None) is not rig:
                world_matrix = helper.matrix_world.copy()
                helper.parent = rig
                helper.matrix_world = world_matrix
                result["repaired"] += 1
            owner_name = str(getattr(rig, "name", "") or "")
            if str(helper.get(_FBP_LATTICE_OWNER_KEY, "") or "") != owner_name:
                helper[_FBP_LATTICE_OWNER_KEY] = owner_name
                result["repaired"] += 1
            helper_data = getattr(helper, "data", None)
            if helper_data is not None and int(getattr(helper_data, "points_w", 0) or 0) != 1:
                if _fbp_apply_lattice_effect(rig, select=False):
                    helper = _fbp_lattice_object(rig)
                    modifier = _fbp_lattice_modifier(plane)
                    result["repaired"] += 1
            if _fbp_stabilize_lattice_helper(helper):
                result["repaired"] += 1
            previous_detail = _fbp_lattice_detail_modifier(plane)
            synced_detail = _fbp_sync_lattice_detail_modifier(rig, plane, modifier)
            if previous_detail is not synced_detail:
                result["repaired"] += 1
            _fbp_configure_lattice_visibility(
                rig, plane, helper, modifier, synced_detail,
                context=getattr(bpy, "context", None),
            )
        except FBP_DATA_ERRORS as exc:
            result["warnings"].append(f"Lattice safe repair was incomplete: {exc}")

    try:
        if getattr(helper, "parent", None) is not rig:
            result["warnings"].append("Lattice cage is not parented to the layer rig")
        if str(helper.get(_FBP_LATTICE_OWNER_KEY, "") or "") != str(getattr(rig, "name", "") or ""):
            result["warnings"].append("Lattice cage owner metadata is stale")
        if tuple(bool(value) for value in getattr(helper, "lock_location", ())) != (True, True, True):
            result["warnings"].append("Lattice Object Mode location is not locked")
        if tuple(bool(value) for value in getattr(helper, "lock_rotation", ())) != (True, True, True):
            result["warnings"].append("Lattice Object Mode rotation is not locked")
        if tuple(bool(value) for value in getattr(helper, "lock_scale", ())) != (True, True, True):
            result["warnings"].append("Lattice Object Mode scale is not locked")
        helper_data = getattr(helper, "data", None)
        if helper_data is not None and int(getattr(helper_data, "points_w", 0) or 0) != 1:
            result["issues"].append("Lattice cage still uses overlapping depth layers instead of the planar contract")
        detail = _fbp_lattice_detail_modifier(plane)
        if detail is not None:
            modifiers = tuple(getattr(plane, "modifiers", ()) or ())
            if modifiers.index(detail) > modifiers.index(modifier):
                result["issues"].append("Lattice mesh detail modifier is evaluated after the Lattice")
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        result["warnings"].append("Lattice metadata could not be fully inspected")

    result["valid"] = not bool(result["issues"])
    return result


def _fbp_invalidate_live_lattice_cache():
    _FBP_LATTICE_LIVE_SCENE_CACHE.clear()


def _fbp_live_lattice_rigs(scene):
    """Return live Camera Flatten rigs through a persistent Scene index.

    The old 0.75-second expiry repeatedly rescanned every object even when a
    project contained only Freeform cages. Effect callbacks, object-count
    changes, load and undo already provide deterministic invalidation, so an
    empty result can safely remain cached and makes Freeform cost zero at idle.
    """
    if scene is None:
        return ()
    try:
        scene_key = fbp_obj_runtime_key(scene)
        object_count = len(scene.objects)
    except FBP_DATA_ERRORS:
        scene_key = 0
        object_count = -1
    cached = _FBP_LATTICE_LIVE_SCENE_CACHE.get(scene_key) if scene_key else None
    if cached is not None and int(cached.get("object_count", -2)) == object_count:
        try:
            resolved = tuple(
                scene.objects.get(name)
                for name in tuple(cached.get("rig_names", ()) or ())
            )
            if all(rig is not None for rig in resolved):
                return resolved
        except FBP_DATA_ERRORS:
            pass

    result = []
    try:
        objects = tuple(getattr(scene, "objects", ()) or ())
    except FBP_DATA_ERRORS:
        objects = ()
    for rig in objects:
        try:
            if not bool(getattr(rig, "is_fbp_control", False)):
                continue
            if not _fbp_lattice_live_enabled(rig):
                continue
            result.append(rig)
        except FBP_DATA_ERRORS:
            continue
    result = tuple(result)
    if scene_key:
        if len(_FBP_LATTICE_LIVE_SCENE_CACHE) >= 64 and scene_key not in _FBP_LATTICE_LIVE_SCENE_CACHE:
            _FBP_LATTICE_LIVE_SCENE_CACHE.clear()
        _FBP_LATTICE_LIVE_SCENE_CACHE[scene_key] = {
            "object_count": object_count,
            "rig_names": tuple(str(getattr(rig, "name", "") or "") for rig in result),
        }
    return result


def fbp_update_live_lattices(scene=None, *, force=False):
    """Update only live Camera Flatten cages.

    Freeform cages are fully native and require no Python transform polling.
    This prevents recursive depsgraph writes while reducing idle scene scans.
    """
    scene = scene or getattr(bpy.context, "scene", None)
    if scene is None or fbp_undo_guard_active():
        return 0
    updated = 0
    for rig in _fbp_live_lattice_rigs(scene):
        try:
            if not _fbp_lattice_live_enabled(rig):
                continue
            helper = _fbp_lattice_object(rig)
            if helper is None:
                if not _fbp_apply_lattice_effect(rig, select=False):
                    continue
                helper = _fbp_lattice_object(rig)
            updated += int(_fbp_apply_lattice_live(rig, scene=scene, force=force))
        except FBP_DATA_ERRORS:
            continue
    return updated


def schedule_live_lattice_updates(scene=None, *, force=False):
    """Defer live Camera Flatten writes outside depsgraph callbacks."""
    scene = scene or getattr(bpy.context, "scene", None)
    if scene is None:
        return False
    if not force and not _fbp_live_lattice_rigs(scene):
        return False
    scene_key = fbp_obj_runtime_key(scene)
    if scene_key is None:
        return False
    pending_key = (scene_key, bool(force))
    _FBP_LATTICE_LAST_ACTIVITY[scene_key] = time.monotonic()
    if pending_key in _FBP_LATTICE_UPDATE_PENDING:
        return False
    _FBP_LATTICE_UPDATE_PENDING.add(pending_key)

    def _run():
        # Debounce layer/camera motion before recalculating Camera Flatten.
        # Freeform point editing never enters this timer.
        elapsed = time.monotonic() - float(_FBP_LATTICE_LAST_ACTIVITY.get(scene_key, 0.0) or 0.0)
        if elapsed < 0.12:
            return max(0.02, 0.12 - elapsed)
        _FBP_LATTICE_UPDATE_PENDING.discard(pending_key)
        _FBP_LATTICE_LAST_ACTIVITY.pop(scene_key, None)
        active_scene = fbp_find_id_by_runtime_key(
            getattr(bpy.data, "scenes", ()), scene_key
        )
        if active_scene is not None:
            fbp_update_live_lattices(active_scene, force=force)
        return None

    try:
        from .safe_tasks import schedule_once
        return bool(schedule_once(
            f"lattice.update.{scene_key}.{int(bool(force))}",
            _run,
            first_interval=0.12,
        ))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        _FBP_LATTICE_UPDATE_PENDING.discard(pending_key)
        _FBP_LATTICE_LAST_ACTIVITY.pop(scene_key, None)
        return False


def update_lattice_effect_cb(rig, context=None):
    """Debounce structural Lattice updates triggered by slider drags.

    A single drag can emit many RNA updates. Rebuilding topology and subdivision
    for every sample made the sidebar feel sticky and could reset a cage several
    times before the mouse was released.
    """
    if fbp_is_silent_property_update(rig):
        return None
    if fbp_render_mutation_blocked() or not rig:
        return None
    try:
        enabled = _fbp_is_enabled(rig, FBP_EFFECT_LATTICE)
    except FBP_DATA_ERRORS:
        enabled = False
    if not enabled:
        return None

    _fbp_invalidate_live_lattice_cache()
    _FBP_LATTICE_REPAIR_ATTEMPTED.pop(_fbp_lattice_error_key(rig), None)
    rig_key = _fbp_lattice_runtime_key(rig)
    rig_name = str(getattr(rig, "name", "") or "")

    def _run():
        active_rig = fbp_find_id_by_runtime_key(bpy.data.objects, rig_key, rig_name)
        if active_rig is None or not _fbp_is_enabled(active_rig, FBP_EFFECT_LATTICE):
            return None
        # The transactional apply path already performs one forced Camera
        # Flatten when topology changed. Do not calculate the same cage twice.
        _fbp_apply_lattice_effect(active_rig, select=False)
        return None

    try:
        from .safe_tasks import schedule_once
        if schedule_once(
            f"lattice.property.{rig_key or rig_name}",
            _run,
            first_interval=0.06,
        ):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    if not fbp_undo_guard_active() and not fbp_render_mutation_blocked():
        _run()
    return None


def update_lattice_grid_preset_cb(rig, context=None):
    """Apply a named planar-grid preset without counting the corner points."""
    if fbp_is_silent_property_update(rig) or not rig:
        return None
    _fbp_apply_lattice_grid_settings(rig)
    return update_lattice_effect_cb(rig, context)


def update_lattice_custom_loops_cb(rig, context=None, axis="U"):
    """Synchronize linked custom loop counts and rebuild the planar cage once."""
    if fbp_is_silent_property_update(rig) or not rig:
        return None
    try:
        if bool(getattr(rig, "fbp_lattice_link_loops", True)):
            source_name = "fbp_lattice_custom_loops_v" if str(axis).upper() == "V" else "fbp_lattice_custom_loops_u"
            target_name = "fbp_lattice_custom_loops_u" if str(axis).upper() == "V" else "fbp_lattice_custom_loops_v"
            value = max(0, min(62, int(getattr(rig, source_name, 6) or 0)))
            if int(getattr(rig, target_name, value) or 0) != value:
                fbp_set_rna_property_silent(rig, target_name, value)
    except FBP_DATA_ERRORS:
        pass
    try:
        preset = str(getattr(rig, "fbp_lattice_grid_preset", "LOOPS_2") or "LOOPS_2").upper()
    except FBP_DATA_ERRORS:
        preset = "LOOPS_2"
    if preset != "CUSTOM":
        return None
    _fbp_apply_lattice_grid_settings(rig)
    return update_lattice_effect_cb(rig, context)


def update_lattice_loop_link_cb(rig, context=None):
    """When the chain is enabled, immediately make both custom axes equal."""
    if fbp_is_silent_property_update(rig) or not rig:
        return None
    try:
        linked = bool(getattr(rig, "fbp_lattice_link_loops", True))
    except FBP_DATA_ERRORS:
        linked = True
    if linked:
        try:
            value = max(0, min(62, int(getattr(rig, "fbp_lattice_custom_loops_u", 6) or 0)))
            fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_v", value)
        except FBP_DATA_ERRORS:
            pass
    try:
        custom = str(getattr(rig, "fbp_lattice_grid_preset", "LOOPS_2") or "LOOPS_2").upper() == "CUSTOM"
    except FBP_DATA_ERRORS:
        custom = False
    if custom:
        _fbp_apply_lattice_grid_settings(rig)
        return update_lattice_effect_cb(rig, context)
    return None


def update_lattice_mesh_detail_cb(rig, context=None):
    """Debounce only the optional Simple Subdivision modifier.

    Mesh density changes do not touch cage topology or control points, so they
    must not run the complete Lattice transaction.
    """
    if fbp_is_silent_property_update(rig) or fbp_render_mutation_blocked() or not rig:
        return None
    try:
        if not _fbp_is_enabled(rig, FBP_EFFECT_LATTICE):
            return None
    except FBP_DATA_ERRORS:
        return None
    rig_key = _fbp_lattice_runtime_key(rig)
    rig_name = str(getattr(rig, "name", "") or "")

    def _run():
        active_rig = fbp_find_id_by_runtime_key(bpy.data.objects, rig_key, rig_name)
        if active_rig is None or not _fbp_is_enabled(active_rig, FBP_EFFECT_LATTICE):
            return None
        plane = _fbp_plane(active_rig, repair=False)
        helper = _fbp_lattice_object(active_rig)
        modifier = _fbp_lattice_modifier(plane)
        if not _fbp_lattice_contract_is_valid(active_rig, plane, helper, modifier):
            _fbp_apply_lattice_effect(active_rig, select=False)
            return None
        detail = _fbp_sync_lattice_detail_modifier(active_rig, plane, modifier)
        _fbp_configure_lattice_visibility(
            active_rig, plane, helper, modifier, detail, context=getattr(bpy, "context", None)
        )
        return None

    try:
        from .safe_tasks import schedule_once
        schedule_once(
            f"lattice.mesh_detail.{rig_key or rig_name}",
            _run,
            first_interval=0.04,
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        _run()
    return None


def update_lattice_camera_settings_cb(rig, context=None):
    """Update mode/live/influence without rebuilding cage or mesh detail."""
    if fbp_is_silent_property_update(rig) or fbp_render_mutation_blocked() or not rig:
        return None
    try:
        if not _fbp_is_enabled(rig, FBP_EFFECT_LATTICE):
            return None
    except FBP_DATA_ERRORS:
        return None
    _fbp_invalidate_live_lattice_cache()
    rig_key = _fbp_lattice_runtime_key(rig)
    rig_name = str(getattr(rig, "name", "") or "")
    scene_name = str(getattr(getattr(context, "scene", None), "name", "") or "") if context else ""

    def _run():
        active_rig = fbp_find_id_by_runtime_key(bpy.data.objects, rig_key, rig_name)
        if active_rig is None or not _fbp_is_enabled(active_rig, FBP_EFFECT_LATTICE):
            return None
        plane = _fbp_plane(active_rig, repair=False)
        helper = _fbp_lattice_object(active_rig)
        modifier = _fbp_lattice_modifier(plane)
        if not _fbp_lattice_contract_is_valid(active_rig, plane, helper, modifier):
            _fbp_apply_lattice_effect(active_rig, select=False)
            return None
        mode = _fbp_lattice_mode(active_rig)
        try:
            helper[_FBP_LATTICE_MODE_KEY] = mode
        except FBP_DATA_ERRORS:
            pass
        if mode != "CORNER_PIN":
            # Leaving Corner Pin keeps the current shape and drops its handles.
            try:
                from .lattice_corner_pin import remove_handles
                remove_handles(active_rig, helper)
            except (ImportError,) + FBP_DATA_ERRORS:
                pass
        if mode == "CAMERA_FLATTEN":
            scenes = getattr(bpy.data, "scenes", None)
            scene = scenes.get(scene_name) if scene_name and scenes is not None else getattr(bpy.context, "scene", None)
            _fbp_apply_lattice_camera_flatten(active_rig, scene=scene, force=True)
        elif mode == "CORNER_PIN":
            _fbp_update_lattice_data(active_rig, helper)
            _fbp_apply_lattice_corner_pin(active_rig, force=True)
        else:
            cache_key = _fbp_lattice_runtime_key(active_rig)
            if cache_key is not None:
                _FBP_LATTICE_FLATTEN_CACHE.pop(cache_key, None)
            _fbp_stabilize_lattice_helper(helper)
        return None

    try:
        from .safe_tasks import schedule_once
        schedule_once(
            f"lattice.camera_settings.{rig_key or rig_name}",
            _run,
            first_interval=0.04,
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        _run()
    return None


def update_lattice_visibility_cb(rig, context=None):
    """Apply cage visibility immediately without rebuilding its topology."""
    if fbp_is_silent_property_update(rig) or not rig:
        return None
    plane = _fbp_plane(rig, repair=False)
    helper = _fbp_lattice_object(rig)
    modifier = _fbp_lattice_modifier(plane)
    if helper is not None and modifier is not None:
        _fbp_configure_lattice_visibility(
            rig,
            plane,
            helper,
            modifier,
            _fbp_lattice_detail_modifier(plane),
            context=context,
        )
    return None


def update_lattice_pins_cb(rig, context=None):
    """Rebuild puppet pin weights after a pin setting changed."""
    if fbp_is_silent_property_update(rig) or not rig:
        return None
    helper = _fbp_lattice_object(rig)
    plane = _fbp_plane(rig, repair=False)
    if helper is None or plane is None:
        return None
    try:
        from .lattice_pins import bind
        bind(rig, helper, plane, force=True)
    except (ImportError,) + FBP_DATA_ERRORS as exc:
        fbp_warn("Could not rebind the Lattice pins", exc)
    return None


def update_lattice_handle_size_cb(rig, context=None):
    """Resize the layer's handles; their shapes and transforms are untouched."""
    if fbp_is_silent_property_update(rig) or not rig:
        return None
    try:
        from .lattice_bones import restyle_handles
        restyle_handles(rig, _fbp_plane(rig, repair=False))
    except (ImportError,) + FBP_DATA_ERRORS as exc:
        fbp_warn("Could not resize the Lattice handles", exc)
    return None


def update_lattice_pin_stiffness_cb(pin, context=None):
    """Rebuild the weights of a pin's layer after its Stiff Area changed."""
    try:
        from .lattice_pins import pin_owner
        rig = pin_owner(pin)
    except (ImportError,) + FBP_DATA_ERRORS:
        rig = None
    if rig is not None:
        update_lattice_pins_cb(rig, context)
        # The pin's dashed circle shows its Stiff Area.
        update_lattice_handle_size_cb(rig, context)
    return None


def update_lattice_interpolation_cb(rig, context=None):
    """Update interpolation without rebuilding modifiers or resetting points."""
    if fbp_is_silent_property_update(rig) or not rig:
        return None
    try:
        if not _fbp_is_enabled(rig, FBP_EFFECT_LATTICE):
            return None
    except FBP_DATA_ERRORS:
        return None
    helper = _fbp_lattice_object(rig)
    if helper is None:
        # A missing cage still needs the normal transactional setup path.
        _fbp_apply_lattice_effect(rig, select=False)
        return None
    _fbp_update_lattice_data(rig, helper)
    try:
        helper.data.update_tag()
        helper.update_tag(refresh={'DATA'})
    except FBP_DATA_ERRORS:
        pass
    return None
