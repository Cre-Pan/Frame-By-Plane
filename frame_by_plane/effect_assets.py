"""Bundled effect node groups: asset index, caching, library append and loading.

Moved out of :mod:`geometry_nodes`, which re-exports every name defined here, so
``geometry_nodes.<name>`` keeps working for callers and tests. Helpers this
module still needs from :mod:`geometry_nodes` are imported from it; that module
imports this one after defining them.
"""

import bpy
import json
import math
import time
import uuid
from pathlib import Path

from .custom_effects import find_custom_effect_group
from .effect_modifier_inputs import _fbp_node_socket
from .effect_schema import FBP_EFFECT_SCHEMA_VERSION
from .effects_registry import (
    fbp_effect_definition,
    FBP_EFFECT_FELT_FUZZ,
    FBP_EFFECT_GRAIN,
    FBP_EFFECT_INFINITE_ROTATION,
    FBP_EFFECT_MESH_WIGGLE,
    fbp_normalize_effect_id,
)
from .runtime import FBP_DATA_ERRORS, fbp_set_rna_property_silent, fbp_unique_token_hex, fbp_warn

from .geometry_nodes import (  # defined before geometry_nodes imports this module
    _builtin_group_is_complete,
    _FBP_CUSTOM_GEOMETRY_SOCKET_CACHE,
    _FBP_CUSTOM_SHADER_SOCKET_CACHE,
    _FBP_EFFECT_GROUP_ASSET_INDEX,
    _FBP_EFFECT_GROUP_CACHE,
    _FBP_EFFECT_GROUP_HEALTH_SIGNATURES,
    _fbp_effect_stack_owner_id,
    _FBP_INTERFACE_INPUT_CACHE,
    _FBP_MATRIX_IMAGE_NODE_CACHE,
    _fbp_plane,
    _FBP_PRIVATE_IMAGE_SOURCE_SYNC_CACHE,
    create_builtin_effect_group,
    fbp_geometry_nodes_library_path,
)


def _fbp_node_group_asset_id(node_group):
    try:
        return str(node_group.get("fbp_geometry_effect_id", "") or "") if node_group else ""
    except FBP_DATA_ERRORS:
        return ""


def _fbp_group_matches(node_group, effect_id):
    """Match only explicitly tagged Frame by Plane node groups."""
    if not node_group:
        return False
    effect_id = fbp_normalize_effect_id(effect_id)
    definition = fbp_effect_definition(effect_id)
    asset_id = str(definition.get("asset_id", "") or "")
    if not definition or not asset_id:
        return False
    try:
        tagged_effect = fbp_normalize_effect_id(node_group.get("fbp_effect_id", ""))
        tagged_asset = str(node_group.get("fbp_effect_asset_id", "") or "")
        geometry_asset = _fbp_node_group_asset_id(node_group)
        # Programmatically generated groups must match the exact current asset
        # revision. Reusing a stale generated group can preserve an invalid
        # socket layout and corrupt the active effect graph.
        if bool(definition.get("builtin", False)):
            return tagged_asset == asset_id or geometry_asset == asset_id
        return tagged_effect == effect_id or tagged_asset == asset_id or geometry_asset == asset_id
    except FBP_DATA_ERRORS:
        return False


def _fbp_group_declares_effect(node_group, effect_id):
    """Return True when a node group belongs to an effect, even if stale.

    Asset revisions are intentionally ignored here. This helper is used only
    to discover an existing modifier so the strict health check can replace
    its outdated node group without losing modifier order or animated inputs.
    """
    if not node_group:
        return False
    try:
        return (
            fbp_normalize_effect_id(node_group.get("fbp_effect_id", ""))
            == fbp_normalize_effect_id(effect_id)
        )
    except FBP_DATA_ERRORS:
        return False


def _fbp_effect_group_health_signature(node_group):
    """Return a cheap structural signature for a cached canonical node group."""
    if node_group is None:
        return None
    try:
        interface = getattr(node_group, "interface", None)
        interface_items = getattr(interface, "items_tree", ()) if interface else ()
        return (
            str(node_group.get("fbp_effect_asset_id", "") or ""),
            str(getattr(node_group, "bl_idname", "") or ""),
            len(getattr(node_group, "nodes", ()) or ()),
            len(interface_items or ()),
        )
    except FBP_DATA_ERRORS:
        return None


def _fbp_invalidate_effect_group_asset_index():
    _FBP_EFFECT_GROUP_ASSET_INDEX["node_group_count"] = -1
    _FBP_EFFECT_GROUP_ASSET_INDEX["by_asset"] = {}
    _FBP_EFFECT_GROUP_ASSET_INDEX["miss_checked_at"] = {}


def _fbp_effect_groups_by_asset(asset_id):
    """Resolve canonical groups through a primitive asset-id index.

    The cache stores names rather than NodeTree wrappers. A same-count Undo or
    replacement can therefore be detected while resolving fresh datablocks,
    without dereferencing an object from the previous Blender Main generation.
    """
    asset_id = str(asset_id or "")
    try:
        node_groups = getattr(bpy.data, "node_groups", None)
        group_count = len(node_groups or ())
    except FBP_DATA_ERRORS:
        return ()

    def rebuild_names():
        rebuilt = {}
        try:
            for node_group in node_groups or ():
                if bool(node_group.get("fbp_private_effect_group", False)):
                    continue
                tagged_asset = str(node_group.get("fbp_effect_asset_id", "") or "")
                name = str(getattr(node_group, "name_full", getattr(node_group, "name", "")) or "")
                if tagged_asset and name:
                    rebuilt.setdefault(tagged_asset, []).append(name)
        except FBP_DATA_ERRORS:
            rebuilt = {}
        normalized = {key: tuple(value) for key, value in rebuilt.items()}
        _FBP_EFFECT_GROUP_ASSET_INDEX["node_group_count"] = group_count
        _FBP_EFFECT_GROUP_ASSET_INDEX["by_asset"] = normalized
        _FBP_EFFECT_GROUP_ASSET_INDEX["miss_checked_at"] = {}
        return normalized

    cached_count = int(_FBP_EFFECT_GROUP_ASSET_INDEX.get("node_group_count", -1) or -1)
    by_asset = _FBP_EFFECT_GROUP_ASSET_INDEX.get("by_asset", {})
    rebuilt_now = False
    if cached_count != group_count or not isinstance(by_asset, dict):
        by_asset = rebuild_names()
        rebuilt_now = True

    # A delete+create or Undo can replace one group with another while keeping
    # the collection count unchanged. Positive entries validate themselves by
    # name and asset tag below; absent assets need a short primitive miss TTL so
    # they can become visible without rescanning all node groups every draw.
    miss_checked_at = _FBP_EFFECT_GROUP_ASSET_INDEX.get("miss_checked_at", {})
    if not isinstance(miss_checked_at, dict):
        miss_checked_at = {}
        _FBP_EFFECT_GROUP_ASSET_INDEX["miss_checked_at"] = miss_checked_at
    if asset_id not in by_asset:
        now = time.monotonic()
        last_miss = float(miss_checked_at.get(asset_id, 0.0) or 0.0)
        if not rebuilt_now and (not last_miss or now - last_miss > 0.75):
            by_asset = rebuild_names()
            miss_checked_at = _FBP_EFFECT_GROUP_ASSET_INDEX.get("miss_checked_at", {})
        if asset_id not in by_asset and isinstance(miss_checked_at, dict):
            miss_checked_at[asset_id] = now

    def resolve(names):
        result = []
        stale = False
        for name in tuple(names or ()):
            try:
                node_group = node_groups.get(str(name))
                if node_group is None:
                    stale = True
                    continue
                if bool(node_group.get("fbp_private_effect_group", False)):
                    stale = True
                    continue
                if str(node_group.get("fbp_effect_asset_id", "") or "") != asset_id:
                    stale = True
                    continue
                result.append(node_group)
            except FBP_DATA_ERRORS:
                stale = True
        return tuple(result), stale

    groups, stale = resolve(by_asset.get(asset_id, ()))
    if stale:
        by_asset = rebuild_names()
        groups, _stale = resolve(by_asset.get(asset_id, ()))
    return groups


def _fbp_invalidate_node_group_caches(node_group):
    """Forget cached RNA references before a node-group datablock is removed."""
    if node_group is None:
        return
    try:
        pointer = int(node_group.as_pointer())
    except FBP_DATA_ERRORS:
        pointer = None
    if pointer is not None:
        _FBP_EFFECT_GROUP_HEALTH_SIGNATURES.pop(pointer, None)
        for cache in (
            _FBP_INTERFACE_INPUT_CACHE,
            _FBP_MATRIX_IMAGE_NODE_CACHE,
            _FBP_PRIVATE_IMAGE_SOURCE_SYNC_CACHE,
            _FBP_CUSTOM_GEOMETRY_SOCKET_CACHE,
        ):
            for key in tuple(cache):
                if isinstance(key, tuple) and key and key[0] == pointer:
                    cache.pop(key, None)
        for key in tuple(_FBP_CUSTOM_SHADER_SOCKET_CACHE):
            if isinstance(key, tuple) and len(key) > 2 and key[2] == pointer:
                _FBP_CUSTOM_SHADER_SOCKET_CACHE.pop(key, None)
    try:
        node_group_name = str(getattr(node_group, "name_full", getattr(node_group, "name", "")) or "")
    except FBP_DATA_ERRORS:
        node_group_name = ""
    for effect_id, cached_name in list(_FBP_EFFECT_GROUP_CACHE.items()):
        if node_group_name and str(cached_name or "") == node_group_name:
            _FBP_EFFECT_GROUP_CACHE.pop(effect_id, None)
    _fbp_invalidate_effect_group_asset_index()


FBP_PRIVATE_EFFECT_OWNER_ID_KEY = "fbp_effect_private_owner_id"
FBP_PRIVATE_MATERIAL_OWNER_ID_KEY = "fbp_effect_private_material_owner_id"


def _fbp_private_material_owner_id(rig, material):
    """Return a rename-safe identity for one material inside an effect stack."""
    if material is None:
        return ""
    try:
        material_id = str(material.get(FBP_PRIVATE_MATERIAL_OWNER_ID_KEY, "") or "")
    except FBP_DATA_ERRORS:
        return ""
    if not material_id:
        material_id = fbp_unique_token_hex()
        try:
            material[FBP_PRIVATE_MATERIAL_OWNER_ID_KEY] = material_id
        except FBP_DATA_ERRORS:
            return ""

    # Blender copies ID properties with duplicated materials. Repair collisions
    # only inside this rig's small material set; the stack UUID handles copies
    # belonging to other rigs without a project-wide scan.
    plane = _fbp_plane(rig)
    try:
        materials = tuple(getattr(getattr(plane, "data", None), "materials", ()) or ())
    except FBP_DATA_ERRORS:
        materials = ()
    for candidate in materials:
        if candidate is None or candidate is material:
            continue
        try:
            if str(candidate.get(FBP_PRIVATE_MATERIAL_OWNER_ID_KEY, "") or "") == material_id:
                material_id = fbp_unique_token_hex()
                material[FBP_PRIVATE_MATERIAL_OWNER_ID_KEY] = material_id
                break
        except FBP_DATA_ERRORS:
            continue
    stack_id = _fbp_effect_stack_owner_id(rig)
    return f"{stack_id}:{material_id}" if stack_id else material_id


def _fbp_refresh_private_effect_group_identity(
    node_group, *, owner, owner_id, owner_kind="", desired_name=""
):
    """Refresh managed display metadata without invalidating a live group."""
    if node_group is None:
        return False
    try:
        node_group[FBP_PRIVATE_EFFECT_OWNER_ID_KEY] = str(owner_id or "")
        if owner_kind == "GEOMETRY":
            node_group["fbp_effect_owner"] = str(owner or "")
        else:
            node_group["fbp_effect_private_owner"] = str(owner or "")
            node_group["fbp_effect_private_owner_kind"] = str(owner_kind or "")
            node_group["fbp_effect_material_owner"] = str(owner or "")
        if desired_name and str(node_group.name or "") != str(desired_name):
            node_group.name = str(desired_name)
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_remove_node_group(node_group):
    """Quarantine an invalid generated group instead of freeing its ID.

    Blender 5.2 Undo can still reference zero-user IDs from a previous history
    state. Private per-layer groups retain their ownership/effect metadata so a
    later re-add can safely reuse the same ID instead of leaking one copy per
    add/remove cycle. Canonical groups still clear their public asset identity.
    """
    _fbp_invalidate_node_group_caches(node_group)
    if node_group is None:
        return False
    try:
        is_private = bool(node_group.get("fbp_private_effect_group", False))
        node_group["fbp_orphan_candidate"] = True
        node_group["fbp_quarantined"] = True
        if not is_private:
            node_group["fbp_effect_asset_id"] = ""
            node_group["fbp_effect_id"] = ""
            node_group["fbp_geometry_effect_id"] = ""
            node_group["fbp_shader_effect_id"] = ""
        node_group.use_fake_user = False
        if " • Orphan" not in str(node_group.name or ""):
            node_group.name = f"{node_group.name} • Orphan"
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_reactivate_private_effect_group(
    node_group,
    *,
    effect_id,
    asset_id,
    owner,
    owner_id="",
    owner_kind="",
    desired_name="",
):
    """Re-adopt one zero-user private group retired by effect removal."""
    if node_group is None:
        return None
    try:
        if not bool(node_group.get("fbp_private_effect_group", False)):
            return None
        if int(getattr(node_group, "users", 0) or 0) != 0:
            return None
        node_group["fbp_effect_id"] = fbp_normalize_effect_id(effect_id)
        node_group["fbp_effect_asset_id"] = str(asset_id or "")
        node_group["fbp_effect_schema_version"] = FBP_EFFECT_SCHEMA_VERSION
        node_group["fbp_orphan_candidate"] = False
        node_group["fbp_quarantined"] = False
        _fbp_refresh_private_effect_group_identity(
            node_group,
            owner=owner,
            owner_id=owner_id,
            owner_kind=owner_kind,
            desired_name=desired_name,
        )
        node_group.use_fake_user = False
        return node_group
    except FBP_DATA_ERRORS:
        return None


def _fbp_cached_effect_group(effect_id, asset_id):
    """Return a live canonical effect group without rescanning bpy.data."""
    name = str(_FBP_EFFECT_GROUP_CACHE.get(str(effect_id or ""), "") or "")
    if not name:
        return None
    try:
        cached = bpy.data.node_groups.get(name)
        if cached is None:
            raise ReferenceError
        if bool(cached.get("fbp_private_effect_group", False)):
            raise ReferenceError
        if str(cached.get("fbp_effect_asset_id", "") or "") != str(asset_id or ""):
            raise ReferenceError
        pointer = int(cached.as_pointer())
        current_signature = _fbp_effect_group_health_signature(cached)
        expected_signature = _FBP_EFFECT_GROUP_HEALTH_SIGNATURES.get(pointer)
        if expected_signature is not None and current_signature != expected_signature:
            raise ReferenceError
        if expected_signature is None and current_signature is not None:
            _FBP_EFFECT_GROUP_HEALTH_SIGNATURES[pointer] = current_signature
        return cached
    except FBP_DATA_ERRORS:
        _FBP_EFFECT_GROUP_CACHE.pop(str(effect_id or ""), None)
        return None


def _fbp_store_effect_group_cache(effect_id, node_group):
    from .effect_shader_routing import fbp_tidy_effect_group
    if node_group is None:
        _FBP_EFFECT_GROUP_CACHE.pop(str(effect_id or ""), None)
        return None
    # Lay the group out before its health signature is taken: frames count
    # as nodes there. Already tidy groups return after one property read.
    fbp_tidy_effect_group(node_group, effect_id)
    _FBP_EFFECT_GROUP_CACHE[str(effect_id or "")] = str(getattr(node_group, "name_full", getattr(node_group, "name", "")) or "")
    try:
        pointer = int(node_group.as_pointer())
        signature = _fbp_effect_group_health_signature(node_group)
        if signature is not None:
            _FBP_EFFECT_GROUP_HEALTH_SIGNATURES[pointer] = signature
    except FBP_DATA_ERRORS:
        pass
    return node_group


FBP_EFFECTS_LIBRARY_FOLDER = "effects_library"
FBP_EFFECTS_LIBRARY_INDEX = "fbp_effects_index.json"
_FBP_EFFECTS_LIBRARY_INDEX_CACHE = {"key": None, "groups": {}}


def fbp_effects_library_folder():
    """Generated plane-effects asset library (tools/build_effects_library.py)."""
    return Path(__file__).resolve().parent / "assets" / FBP_EFFECTS_LIBRARY_FOLDER


def _fbp_effects_library_file(canonical_name):
    """Return the library .blend holding one canonical group, or None."""
    folder = fbp_effects_library_folder()
    index_path = folder / FBP_EFFECTS_LIBRARY_INDEX
    try:
        stat = index_path.stat()
    except OSError:
        return None
    key = (str(index_path), stat.st_mtime_ns, stat.st_size)
    if _FBP_EFFECTS_LIBRARY_INDEX_CACHE["key"] != key:
        groups = {}
        try:
            payload = json.loads(index_path.read_text(encoding="utf-8"))
            if int(payload.get("version", 0)) == 1:
                groups = {str(k): str(v) for k, v in dict(payload.get("groups", {})).items()}
        except (OSError, TypeError, ValueError, AttributeError) as exc:
            fbp_warn(f"Could not read {index_path.name}", exc)
        _FBP_EFFECTS_LIBRARY_INDEX_CACHE["key"] = key
        _FBP_EFFECTS_LIBRARY_INDEX_CACHE["groups"] = groups
    filename = _FBP_EFFECTS_LIBRARY_INDEX_CACHE["groups"].get(canonical_name)
    if not filename or Path(filename).name != filename:
        return None
    path = folder / filename
    return path if path.is_file() else None


def _fbp_append_effect_group_from_library(
    effect_id, definition, canonical_name, source_names, asset_id, *, warn=True,
    library_path=None,
):
    """Append one canonical effect group from the bundled asset library."""
    library_path = Path(library_path) if library_path else fbp_geometry_nodes_library_path()
    if not library_path.is_file():
        if warn:
            fbp_warn(f"Effect library not found: {library_path}")
        return None

    candidates = tuple(
        dict.fromkeys(
            name for name in (canonical_name, *tuple(source_names or ())) if name
        )
    )
    loaded = []
    try:
        with bpy.data.libraries.load(str(library_path), link=False) as (data_from, data_to):
            available = set(getattr(data_from, "node_groups", []) or [])
            source_name = next((name for name in candidates if name in available), None)
            if source_name is None:
                if warn:
                    raise RuntimeError(
                        f"The bundled .blend does not contain {definition.get('label', effect_id)}"
                    )
                return None
            data_to.node_groups = [source_name]
            loaded = data_to.node_groups
    except (OSError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        if warn:
            fbp_warn(f"Could not append {definition.get('label', effect_id)}", exc)
        return None

    node_group = loaded[0] if loaded else None
    if not node_group:
        return None
    try:
        # Library groups are assets there; in the user's file they are not.
        if getattr(node_group, "asset_data", None) is not None:
            node_group.asset_clear()
    except FBP_DATA_ERRORS:
        pass
    try:
        if canonical_name:
            node_group.name = canonical_name
        node_group.use_fake_user = False
        node_group["fbp_effect_id"] = effect_id
        node_group["fbp_effect_asset_id"] = asset_id
        node_group["fbp_effect_schema_version"] = FBP_EFFECT_SCHEMA_VERSION
        if definition.get("kind") == "GEOMETRY":
            node_group["fbp_geometry_effect_id"] = asset_id
        else:
            node_group["fbp_shader_effect_id"] = asset_id
    except FBP_DATA_ERRORS as exc:
        if warn:
            fbp_warn("Could not tag appended effect group", exc)
    return node_group


def _fbp_patch_grain_clamp(node_group):
    """Keep bundled Grain from writing negative colors.

    The bundled group adds centered noise (-0.18..0.18) without clamping, so
    dark pixels became negative emission. Every built-in color effect clamps
    its mix, and Grain now does the same.
    """
    try:
        node = node_group.nodes.get("Add Grain")
        if node is not None and getattr(node, "bl_idname", "") == "ShaderNodeMix" and not node.clamp_result:
            node.clamp_result = True
    except FBP_DATA_ERRORS:
        pass
    return node_group


def _fbp_patch_infinite_rotation_scale(node_group):
    """Turn Infinite Rotation as a rigid card under non-uniform scale.

    The bundled group rotates the plane in object space. A layer whose rig
    (or the plane itself) is stretched on one axis then turns a stretched
    plane, so the stretch follows the rotation and the drawing shears. The
    patch scales the geometry into world proportions, rotates it, then undoes
    the scale: the object's own scale is applied again after the rotation and
    the drawing keeps its proportions at every angle. Idempotent.
    """
    if node_group is None:
        return node_group
    try:
        nodes = node_group.nodes
        links = node_group.links
        if nodes.get("FBP Rigid Scale In") is not None:
            return node_group
        rotate = nodes.get("Rotate Geometry")
        if rotate is None or getattr(rotate, "bl_idname", "") != "GeometryNodeTransform":
            return node_group
        geometry_in = _fbp_node_socket(rotate.inputs, "Geometry", 0)
        if geometry_in is None or not geometry_in.is_linked:
            return node_group
        source_socket = geometry_in.links[0].from_socket
        rotate_out = _fbp_node_socket(rotate.outputs, "Geometry", 0)
        targets = [link.to_socket for link in tuple(rotate_out.links)] if rotate_out is not None else []
        x, y = float(rotate.location.x), float(rotate.location.y)

        self_object = nodes.new("GeometryNodeSelfObject")
        self_object.name = "FBP Rigid Self"
        self_object.location = (x - 520.0, y - 260.0)
        info = nodes.new("GeometryNodeObjectInfo")
        info.name = "FBP Rigid Object Info"
        info.transform_space = "ORIGINAL"
        info.location = (x - 340.0, y - 260.0)
        inverse = nodes.new("ShaderNodeVectorMath")
        inverse.name = "FBP Rigid Inverse Scale"
        inverse.operation = "DIVIDE"
        inverse.inputs[0].default_value = (1.0, 1.0, 1.0)
        inverse.location = (x + 40.0, y - 260.0)
        scale_in = nodes.new("GeometryNodeTransform")
        scale_in.name = "FBP Rigid Scale In"
        scale_in.location = (x - 200.0, y)
        scale_out = nodes.new("GeometryNodeTransform")
        scale_out.name = "FBP Rigid Scale Out"
        scale_out.location = (x + 220.0, y)

        links.new(self_object.outputs[0], _fbp_node_socket(info.inputs, "Object", 0))
        scale_socket = info.outputs.get("Scale")
        links.new(scale_socket, _fbp_node_socket(scale_in.inputs, "Scale"))
        links.new(scale_socket, inverse.inputs[1])
        links.new(inverse.outputs[0], _fbp_node_socket(scale_out.inputs, "Scale"))
        links.new(source_socket, _fbp_node_socket(scale_in.inputs, "Geometry", 0))
        links.new(_fbp_node_socket(scale_in.outputs, "Geometry", 0), geometry_in)
        links.new(rotate_out, _fbp_node_socket(scale_out.inputs, "Geometry", 0))
        for socket in targets:
            links.new(_fbp_node_socket(scale_out.outputs, "Geometry", 0), socket)
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not keep Infinite Rotation rigid under non-uniform scale", exc)
    return node_group


def _fbp_prepare_canonical_effect_group(effect_id, node_group):
    """Upgrade bundled contracts once, before per-rig private copies exist."""
    if node_group is None:
        return None
    from .effect_materials import _fbp_patch_alpha_mask

    if effect_id == FBP_EFFECT_FELT_FUZZ and not _fbp_patch_alpha_mask(node_group):
        return None
    if effect_id == FBP_EFFECT_GRAIN:
        _fbp_patch_grain_clamp(node_group)
    if effect_id == FBP_EFFECT_INFINITE_ROTATION:
        _fbp_patch_infinite_rotation_scale(node_group)
    return node_group


def _fbp_append_builtin_from_effects_library(effect_id, definition, canonical_name, asset_id):
    """Append a group from the generated library, or None to use its source.

    The library is optional. A group is accepted only when its tagged asset
    revision is the one the registry expects and it passes the same complete
    contract as a freshly built group; anything else falls back to the
    Python builder, so a stale library can never replace a newer builder.
    """
    library_path = _fbp_effects_library_file(canonical_name) if canonical_name else None
    if library_path is None:
        return None
    try:
        if bpy.data.node_groups.get(canonical_name) is not None:
            # A same-named group exists but was rejected above; let the
            # builder resolve the name clash as it always did.
            return None
    except FBP_DATA_ERRORS:
        return None
    node_group = None
    try:
        with bpy.data.libraries.load(str(library_path), link=False) as (data_from, data_to):
            if canonical_name not in set(getattr(data_from, "node_groups", []) or []):
                return None
            data_to.node_groups = [canonical_name]
        loaded = data_to.node_groups
        node_group = loaded[0] if loaded else None
    except (OSError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn(f"Could not read {library_path.name}", exc)
        return None
    if node_group is None:
        return None
    try:
        library_asset = str(node_group.get("fbp_effect_asset_id", "") or "")
    except FBP_DATA_ERRORS:
        library_asset = ""
    accepted = library_asset == asset_id and _builtin_group_is_complete(node_group, definition)
    if accepted:
        accepted = _fbp_prepare_canonical_effect_group(effect_id, node_group) is not None
    if not accepted:
        try:
            node_group.use_fake_user = False
            if int(getattr(node_group, "users", 0) or 0) == 0:
                _fbp_remove_node_group(node_group)
        except FBP_DATA_ERRORS:
            pass
        return None
    try:
        if getattr(node_group, "asset_data", None) is not None:
            node_group.asset_clear()
        node_group.use_fake_user = False
        node_group["fbp_effect_id"] = effect_id
        node_group["fbp_effect_schema_version"] = FBP_EFFECT_SCHEMA_VERSION
    except FBP_DATA_ERRORS:
        pass
    return node_group


def _fbp_load_effect_group(effect_id):
    effect_id = fbp_normalize_effect_id(effect_id)
    definition = fbp_effect_definition(effect_id)
    if not definition:
        return None

    asset_id = str(definition.get("asset_id", "") or "")
    if bool(definition.get("custom", False)):
        if bool(definition.get("custom_invalid", False)):
            return None
        node_group = find_custom_effect_group(effect_id)
        if node_group is None:
            return None
        try:
            node_group.use_fake_user = True
            node_group["fbp_effect_id"] = effect_id
            node_group["fbp_effect_asset_id"] = asset_id
            node_group["fbp_effect_schema_version"] = FBP_EFFECT_SCHEMA_VERSION
            if definition.get("kind") == "GEOMETRY":
                node_group["fbp_geometry_effect_id"] = asset_id
            else:
                node_group["fbp_shader_effect_id"] = asset_id
        except FBP_DATA_ERRORS:
            return None
        return _fbp_store_effect_group_cache(effect_id, node_group)

    canonical_name = str(definition.get("canonical_name", "") or "")
    source_names = tuple(definition.get("source_names", ()))

    cached = _fbp_cached_effect_group(effect_id, asset_id)
    if cached is not None:
        prepared = _fbp_prepare_canonical_effect_group(effect_id, cached)
        if prepared is not None:
            return prepared
        _FBP_EFFECT_GROUP_CACHE.pop(effect_id, None)

    candidates = []
    # Exact-name lookup is O(1); the shared asset index handles renamed groups
    # and recovered files without repeating a full node-group scan per effect.
    try:
        exact = bpy.data.node_groups.get(canonical_name) if canonical_name else None
    except FBP_DATA_ERRORS:
        exact = None
    if exact is not None:
        try:
            if (
                not bool(exact.get("fbp_private_effect_group", False))
                and str(exact.get("fbp_effect_asset_id", "") or "") == asset_id
            ):
                candidates.append((0, exact))
        except FBP_DATA_ERRORS:
            pass
    for node_group in _fbp_effect_groups_by_asset(asset_id):
        if node_group is exact:
            continue
        priority = 0 if getattr(node_group, "name", "") == canonical_name else 1
        candidates.append((priority, node_group))

    if candidates:
        node_group = min(candidates, key=lambda item: item[0])[1]
        unprepared_group = node_group
        node_group = _fbp_prepare_canonical_effect_group(effect_id, node_group)
        if node_group is None:
            try:
                if int(getattr(unprepared_group, "users", 0) or 0) == 0:
                    _fbp_remove_node_group(unprepared_group)
            except FBP_DATA_ERRORS:
                pass
        if bool(definition.get("builtin", False)) and not _builtin_group_is_complete(node_group, definition):
            try:
                if int(getattr(node_group, "users", 0) or 0) == 0:
                    _fbp_remove_node_group(node_group)
            except FBP_DATA_ERRORS:
                pass
            node_group = None
        if node_group is not None:
            try:
                node_group.use_fake_user = False
                node_group["fbp_effect_id"] = effect_id
                node_group["fbp_effect_asset_id"] = asset_id
                node_group["fbp_effect_schema_version"] = FBP_EFFECT_SCHEMA_VERSION
                if definition.get("kind") == "GEOMETRY":
                    node_group["fbp_geometry_effect_id"] = asset_id
                else:
                    node_group["fbp_shader_effect_id"] = asset_id
            except FBP_DATA_ERRORS:
                pass
            return _fbp_store_effect_group_cache(effect_id, node_group)

    # The generated library reads faster than the hand-made one (small files)
    # and its groups are already prepared. Anything unexpected in it falls
    # through to the original source below.
    node_group = _fbp_append_builtin_from_effects_library(
        effect_id, definition, canonical_name, asset_id
    )
    if node_group is not None:
        return _fbp_store_effect_group_cache(effect_id, node_group)

    if bool(definition.get("prebundled", False)):
        node_group = _fbp_append_effect_group_from_library(
            effect_id, definition, canonical_name, source_names, asset_id, warn=False
        )
        node_group = _fbp_prepare_canonical_effect_group(effect_id, node_group)
        if node_group is not None:
            if _builtin_group_is_complete(node_group, definition):
                return _fbp_store_effect_group_cache(effect_id, node_group)
            try:
                node_group.use_fake_user = False
                if int(getattr(node_group, "users", 0) or 0) == 0:
                    _fbp_remove_node_group(node_group)
            except FBP_DATA_ERRORS:
                pass

    if bool(definition.get("builtin", False)):
        try:
            node_group = create_builtin_effect_group(
                effect_id,
                definition,
                Path(__file__).resolve().parent / "assets",
            )
        except FBP_DATA_ERRORS as exc:
            fbp_warn(f"Could not build {definition.get('label', effect_id)} effect", exc)
            node_group = None
        if node_group:
            try:
                node_group.use_fake_user = False
            except FBP_DATA_ERRORS:
                pass
            return _fbp_store_effect_group_cache(effect_id, node_group)

    node_group = _fbp_append_effect_group_from_library(
        effect_id, definition, canonical_name, source_names, asset_id, warn=True
    )
    node_group = _fbp_prepare_canonical_effect_group(effect_id, node_group)
    return _fbp_store_effect_group_cache(effect_id, node_group) if node_group else None


# ---------------------------------------------------------------------------
# Mesh Wiggle effect loading
# ---------------------------------------------------------------------------


def fbp_load_mesh_wiggle_group():
    return _fbp_load_effect_group(FBP_EFFECT_MESH_WIGGLE)


def fbp_assign_mesh_wiggle_layer_seed(rig, *, force=False):
    if not rig:
        return 0
    try:
        current = int(getattr(rig, "fbp_mesh_wiggle_layer_seed", 0) or 0)
    except FBP_DATA_ERRORS:
        current = 0
    if force or current <= 0:
        current = int(uuid.uuid4().int % 2147483646) + 1
        fbp_set_rna_property_silent(rig, "fbp_mesh_wiggle_layer_seed", current)
    return current


def fbp_mesh_wiggle_effective_w(rig, scene=None):
    try:
        phase = float(getattr(rig, "fbp_mesh_wiggle_w", 0.0) or 0.0)
        seed = int(getattr(rig, "fbp_mesh_wiggle_seed", 0) or 0)
        unique = bool(getattr(rig, "fbp_mesh_wiggle_unique_seed", False))
        speed = float(getattr(rig, "fbp_mesh_wiggle_speed", 0.0) or 0.0)
        hold = max(1, int(getattr(rig, "fbp_mesh_wiggle_hold", 1) or 1))
    except FBP_DATA_ERRORS:
        return 0.0
    value = phase + (float(seed) * 13.731)
    if unique:
        layer_seed = fbp_assign_mesh_wiggle_layer_seed(rig)
        value += float(layer_seed % 1000003) * 0.017
    if abs(speed) > 1e-9:
        try:
            scene = scene or getattr(bpy.context, "scene", None)
            frame = int(getattr(scene, "frame_current", 1) or 1)
            start = int(getattr(scene, "frame_start", 1) or 1)
            held_frame = start + (math.floor((frame - start) / hold) * hold)
            value += float(held_frame - start) * speed * 0.1
        except FBP_DATA_ERRORS:
            pass
    return value
