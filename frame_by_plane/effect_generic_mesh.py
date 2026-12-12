"""Geometry effects on ordinary mesh objects (Object > Effects > Mesh).

Moved out of geometry_nodes.py unchanged, with the operators and the menu
that add, repair and remove these effects. geometry_nodes re-exports the
names for existing callers and reloads this module with itself.
"""

from array import array
import importlib
import math

import bpy
from bpy.props import StringProperty
from bpy.types import Menu, Operator

from .geometry_nodes import (
    FBP_3D_EFFECT_MENU_ORDER,
    FBP_DATA_ERRORS,
    FBP_EFFECT_LATTICE,
    FBP_EFFECT_MESH_WIGGLE,
    FBP_EFFECT_MOTION,
    _fbp_cast_effect_value,
    _fbp_effect_values_equal,
    _fbp_interface_inputs,
    _fbp_interface_socket_for_name,
    _fbp_load_effect_group,
    _fbp_modifier_input_get,
    _fbp_modifier_input_handle,
    _fbp_node_group_geometry_contract,
    _fbp_set_modifier_input,
    configure_layout,
    effect_icon_kwargs,
    fbp_effect_definition,
    fbp_feature_enabled,
    fbp_load_mesh_wiggle_group,
    fbp_normalize_effect_id,
    fbp_warn,
    mesh_modifier_metadata,
    remove_mesh_modifier,
    set_mesh_modifier_metadata,
)


def _fbp_selected_generic_mesh_targets(context):
    """Return selected editable, local non-FBP mesh objects."""
    objects = tuple(getattr(context, "selected_objects", ()) or ()) if context else ()
    result = []
    for obj in objects:
        try:
            if str(getattr(obj, "type", "") or "") != "MESH":
                continue
            if bool(getattr(obj, "is_fbp_control", False)) or bool(getattr(obj, "is_fbp_plane", False)):
                continue
            if getattr(obj, "library", None) is not None or getattr(obj, "override_library", None) is not None:
                continue
            if getattr(getattr(obj, "data", None), "library", None) is not None:
                continue
            result.append(obj)
        except FBP_DATA_ERRORS:
            continue
    return result


_FBP_GENERIC_MESH_EFFECT_IDS_CACHE = None
_FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE = None


def fbp_generic_mesh_effect_matrix():
    """Return a stable support matrix for every 3D menu effect."""
    global _FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE
    if _FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE is not None:
        return _FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE
    records = []
    for effect_id in FBP_3D_EFFECT_MENU_ORDER:
        definition = fbp_effect_definition(effect_id) or {}
        kind = str(definition.get("kind", "") or "")
        alpha_aware = bool(definition.get("alpha_aware", False))
        if kind != "GEOMETRY":
            supported = False
            reason = "Not a Geometry Nodes effect"
        elif effect_id == FBP_EFFECT_LATTICE:
            supported = False
            reason = "Uses an editable Frame By Plane lattice cage and ownership contract"
        elif effect_id == FBP_EFFECT_MOTION:
            supported = False
            reason = "Motion is a transform system, not a mesh modifier"
        elif alpha_aware:
            supported = False
            reason = "Requires Frame By Plane image alpha and media metadata"
        elif bool(definition.get("camera_aware", False) or definition.get("camera_dependent", False)
                  or definition.get("camera_contract")):
            supported = False
            reason = "Requires a Frame By Plane camera contract"
        else:
            supported = True
            reason = "Pure Geometry Nodes backend"
        records.append({
            "effect_id": str(effect_id),
            "label": str(definition.get("label", effect_id.replace("_", " ").title())),
            "supported": supported,
            "reason": reason,
            "alpha_aware": alpha_aware,
        })
    _FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE = tuple(records)
    return _FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE


def fbp_generic_mesh_effect_support(effect_id):
    normalized = fbp_normalize_effect_id(effect_id)
    return next((item for item in fbp_generic_mesh_effect_matrix() if item["effect_id"] == normalized), None)


def _fbp_generic_mesh_effect_ids():
    global _FBP_GENERIC_MESH_EFFECT_IDS_CACHE
    if _FBP_GENERIC_MESH_EFFECT_IDS_CACHE is None:
        _FBP_GENERIC_MESH_EFFECT_IDS_CACHE = tuple(
            item["effect_id"] for item in fbp_generic_mesh_effect_matrix() if item["supported"]
        )
    return _FBP_GENERIC_MESH_EFFECT_IDS_CACHE


def _fbp_generic_mesh_modifier_snapshot(modifier):
    """Capture one modifier using short-lived Python values for rollback."""
    if modifier is None:
        return None
    inputs = {}
    for item in modifier.node_group.interface.items_tree:
        if getattr(item, "item_type", "") != "SOCKET" or item.in_out != "INPUT":
            continue
        handle = _fbp_modifier_input_handle(modifier, item.identifier)
        if handle is None:
            continue
        values = {}
        for attr in ("type", "attribute_name", "value"):
            if not hasattr(handle, attr):
                continue
            value = getattr(handle, attr)
            if getattr(handle.bl_rna.properties.get(attr), "is_array", False):
                value = tuple(value)
            values[attr] = value
        inputs[item.identifier] = values
    state = {
        "name": str(getattr(modifier, "name", "") or ""),
        "node_group": getattr(modifier, "node_group", None),
        "inputs": inputs,
        "metadata": mesh_modifier_metadata(modifier),
    }
    for attr in ("show_viewport", "show_render", "show_in_editmode", "show_on_cage"):
        try:
            state[attr] = bool(getattr(modifier, attr))
        except FBP_DATA_ERRORS:
            pass
    return state


def _fbp_restore_generic_mesh_modifier(modifier, state):
    if modifier is None or not state:
        return False
    try:
        modifier.name = str(state.get("name", modifier.name) or modifier.name)
        modifier.node_group = state.get("node_group")
        for identifier, values in state.get("inputs", {}).items():
            handle = _fbp_modifier_input_handle(modifier, identifier)
            if handle is None:
                return False
            for attr, value in values.items():
                setattr(handle, attr, value)
        set_mesh_modifier_metadata(modifier, state.get("metadata", {}))
        for attr in ("show_viewport", "show_render", "show_in_editmode", "show_on_cage"):
            if attr in state:
                try:
                    setattr(modifier, attr, bool(state[attr]))
                except FBP_DATA_ERRORS:
                    pass
        return True
    except FBP_DATA_ERRORS:
        return False


_FBP_GENERIC_MESH_FULL_COORDINATE_SCAN_LIMIT = 5_000_000
_FBP_GENERIC_MESH_PYTHON_SCAN_LIMIT = 250_000
_FBP_GENERIC_MESH_FULL_TOPOLOGY_LIMIT = 100_000
_FBP_NUMPY_MODULE = None
_FBP_NUMPY_PROBED = False


def _fbp_optional_numpy():
    global _FBP_NUMPY_MODULE, _FBP_NUMPY_PROBED
    if not _FBP_NUMPY_PROBED:
        _FBP_NUMPY_PROBED = True
        try:
            _FBP_NUMPY_MODULE = importlib.import_module("numpy")
        except (ImportError, RuntimeError, TypeError, ValueError):
            _FBP_NUMPY_MODULE = None
    return _FBP_NUMPY_MODULE


def _fbp_mesh_coordinate_scan(mesh, *, full_scan_limit=_FBP_GENERIC_MESH_FULL_COORDINATE_SCAN_LIMIT, sample_limit=8192):
    """Return a bounded primitive finite-coordinate audit for one Mesh.

    NumPy performs the ordinary full scan in native code.  If NumPy is not
    available, Python scans only moderate meshes completely and uses a
    deterministic stride for larger data instead of freezing Blender's UI.
    """
    result = {
        "vertices": 0, "checked_vertices": 0, "non_finite_vertices": 0,
        "complete": True, "mode": "EMPTY", "first_non_finite": -1,
    }
    if mesh is None:
        result.update({"complete": False, "mode": "UNAVAILABLE"})
        return result
    try:
        vertices = getattr(mesh, "vertices", ()) or ()
        count = len(vertices)
        result["vertices"] = int(count)
        if not count:
            return result
        full_scan_limit = max(0, int(full_scan_limit))
        if count <= full_scan_limit and hasattr(vertices, "foreach_get"):
            np = _fbp_optional_numpy()
            if np is not None:
                try:
                    coordinates = np.empty(count * 3, dtype=np.float32)
                    vertices.foreach_get("co", coordinates)
                    finite_rows = np.isfinite(coordinates.reshape((count, 3))).all(axis=1)
                    invalid_mask = ~finite_rows
                    invalid_count = int(np.count_nonzero(invalid_mask))
                    first_invalid = int(np.argmax(invalid_mask)) if invalid_count else -1
                    result.update({
                        "mode": "FULL_NUMPY",
                        "checked_vertices": int(count),
                        "non_finite_vertices": invalid_count,
                        "first_non_finite": first_invalid,
                    })
                    return result
                except (AttributeError, MemoryError, OverflowError, RuntimeError, TypeError, ValueError):
                    # Fall back to the bounded Python path instead of rejecting a
                    # valid mesh only because the optional acceleration failed.
                    pass
            if count <= _FBP_GENERIC_MESH_PYTHON_SCAN_LIMIT:
                coordinates = array("f", [0.0]) * (count * 3)
                vertices.foreach_get("co", coordinates)
                result.update({"mode": "FULL_PYTHON", "checked_vertices": int(count)})
                for index in range(count):
                    offset = index * 3
                    if not (
                        math.isfinite(float(coordinates[offset]))
                        and math.isfinite(float(coordinates[offset + 1]))
                        and math.isfinite(float(coordinates[offset + 2]))
                    ):
                        result["non_finite_vertices"] += 1
                        if result["first_non_finite"] < 0:
                            result["first_non_finite"] = int(index)
                return result

        step = max(1, int(math.ceil(count / max(1, int(sample_limit)))))
        result.update({"complete": step == 1, "mode": "FULL_PYTHON" if step == 1 else "STRIDED"})
        for index in range(0, count, step):
            result["checked_vertices"] += 1
            co = vertices[index].co
            if not all(math.isfinite(float(component)) for component in co):
                result["non_finite_vertices"] += 1
                if result["first_non_finite"] < 0:
                    result["first_non_finite"] = int(index)
        return result
    except (AttributeError, MemoryError, OverflowError, ReferenceError, RuntimeError, TypeError, ValueError):
        result.update({"complete": False, "mode": "FAILED"})
        return result


def fbp_generic_mesh_topology_profile(obj, *, sample_limit=8192):
    """Return a primitive topology profile for a Generic Mesh target.

    This is diagnostic rather than restrictive: open and non-manifold meshes
    remain valid targets, but their topology class is recorded for reports and
    regression tests. Non-finite source coordinates are always rejected.
    """
    profile = {
        "valid_target": False,
        "classification": "INVALID",
        "vertices": 0,
        "edges": 0,
        "polygons": 0,
        "materials": 0,
        "boundary_edges": 0,
        "non_manifold_edges": 0,
        "loose_edges": 0,
        "sampled_vertices": 0,
        "non_finite_vertices": 0,
        "coordinate_scan_complete": False,
        "coordinate_scan_mode": "UNAVAILABLE",
        "first_non_finite_vertex": -1,
        "topology_scan_complete": False,
        "topology_scan_mode": "UNAVAILABLE",
        "sampled_edges": 0,
        "sampled_polygons": 0,
    }
    if obj is None or str(getattr(obj, "type", "") or "") != "MESH":
        return profile
    try:
        mesh = getattr(obj, "data", None)
        if mesh is None:
            return profile
        vertices = getattr(mesh, "vertices", ()) or ()
        edges = getattr(mesh, "edges", ()) or ()
        polygons = getattr(mesh, "polygons", ()) or ()
        vertex_count = len(vertices)
        edge_count = len(edges)
        polygon_count = len(polygons)
        profile.update({
            "valid_target": True,
            "vertices": vertex_count,
            "edges": edge_count,
            "polygons": polygon_count,
            "materials": len(getattr(mesh, "materials", ()) or ()),
        })
        coordinate_scan = _fbp_mesh_coordinate_scan(mesh, sample_limit=sample_limit)
        profile["sampled_vertices"] = int(coordinate_scan.get("checked_vertices", 0) or 0)
        profile["non_finite_vertices"] = int(coordinate_scan.get("non_finite_vertices", 0) or 0)
        profile["coordinate_scan_complete"] = bool(coordinate_scan.get("complete", False))
        profile["coordinate_scan_mode"] = str(coordinate_scan.get("mode", "UNAVAILABLE") or "UNAVAILABLE")
        profile["first_non_finite_vertex"] = int(coordinate_scan.get("first_non_finite", -1))

        topology_size = int(edge_count) + int(polygon_count)
        if topology_size > _FBP_GENERIC_MESH_FULL_TOPOLOGY_LIMIT:
            profile["topology_scan_complete"] = False
            profile["topology_scan_mode"] = "BOUNDED"
            profile["classification"] = (
                "NON_FINITE" if profile["non_finite_vertices"] else
                "WIRE" if polygon_count == 0 and edge_count else
                "POINTS" if polygon_count == 0 and vertex_count else
                "EMPTY" if not vertex_count else
                "LARGE_SURFACE"
            )
            return profile
        profile["topology_scan_complete"] = True
        profile["topology_scan_mode"] = "FULL"
        profile["sampled_edges"] = int(edge_count)
        profile["sampled_polygons"] = int(polygon_count)

        face_use = {}
        for polygon in polygons:
            polygon_vertices = tuple(int(index) for index in polygon.vertices)
            if len(polygon_vertices) < 2:
                continue
            for index, vertex in enumerate(polygon_vertices):
                other = polygon_vertices[(index + 1) % len(polygon_vertices)]
                key = (vertex, other) if vertex <= other else (other, vertex)
                face_use[key] = face_use.get(key, 0) + 1

        edge_keys = set()
        for edge in edges:
            try:
                a, b = (int(value) for value in edge.vertices)
            except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
                continue
            edge_keys.add((a, b) if a <= b else (b, a))
        profile["loose_edges"] = sum(1 for key in edge_keys if face_use.get(key, 0) == 0)
        profile["boundary_edges"] = sum(1 for count in face_use.values() if count == 1)
        profile["non_manifold_edges"] = sum(1 for count in face_use.values() if count > 2)

        if profile["non_finite_vertices"]:
            profile["classification"] = "NON_FINITE"
        elif polygon_count == 0:
            profile["classification"] = "WIRE" if edge_count else "POINTS" if vertex_count else "EMPTY"
        elif profile["non_manifold_edges"]:
            profile["classification"] = "NON_MANIFOLD"
        elif profile["boundary_edges"]:
            profile["classification"] = "OPEN_SURFACE"
        elif profile["loose_edges"]:
            profile["classification"] = "LOOSE_GEOMETRY"
        else:
            profile["classification"] = "CLOSED_MANIFOLD"
    except FBP_DATA_ERRORS:
        profile["valid_target"] = False
        profile["classification"] = "UNREADABLE"
    return profile


def fbp_generic_mesh_preflight(obj):
    """Validate ownership and source geometry before adding a modifier."""
    if obj is None or str(getattr(obj, "type", "") or "") != "MESH":
        return False, "Target is not a Mesh object", fbp_generic_mesh_topology_profile(obj)
    try:
        data = getattr(obj, "data", None)
        if getattr(obj, "library", None) is not None or getattr(data, "library", None) is not None:
            return False, "Linked mesh data cannot be modified", fbp_generic_mesh_topology_profile(obj)
        if getattr(obj, "override_library", None) is not None:
            return False, "Library Override objects are not Generic Mesh targets", fbp_generic_mesh_topology_profile(obj)
    except FBP_DATA_ERRORS:
        return False, "Target ownership could not be resolved", fbp_generic_mesh_topology_profile(obj)
    profile = fbp_generic_mesh_topology_profile(obj)
    if not profile.get("valid_target", False):
        return False, "Mesh data is unavailable", profile
    if int(profile.get("non_finite_vertices", 0) or 0):
        return False, "Source mesh contains non-finite vertex coordinates", profile
    return True, str(profile.get("classification", "MESH") or "MESH"), profile


def fbp_validate_generic_mesh_object(obj, *, depsgraph=None, sample_limit=2048):
    """Evaluate a Generic Mesh result and reject invalid/non-finite geometry.

    The returned tuple contains only primitives and is safe for reports. Empty
    geometry is allowed because some artistic effects can intentionally remove
    all points; evaluation failures and NaN/Inf positions are not.
    """
    if obj is None or str(getattr(obj, "type", "") or "") != "MESH":
        return (False, "Target is not a Mesh object")
    evaluated = None
    mesh = None
    try:
        if depsgraph is None:
            depsgraph = bpy.context.evaluated_depsgraph_get()
        try:
            depsgraph.update()
        except FBP_DATA_ERRORS:
            pass
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        if mesh is None:
            return (False, "Evaluated modifier stack returned no mesh")
        vertices = getattr(mesh, "vertices", ())
        count = len(vertices)
        scan = _fbp_mesh_coordinate_scan(mesh, sample_limit=sample_limit)
        if int(scan.get("non_finite_vertices", 0) or 0):
            return (False, f"Non-finite evaluated vertex coordinate at index {int(scan.get('first_non_finite', -1))}")
        if str(scan.get("mode", "")) == "FAILED":
            return (False, "Evaluated mesh coordinates could not be validated")
        topology = fbp_generic_mesh_topology_profile(obj)
        coverage = "full" if bool(scan.get("complete", False)) else f"sampled {int(scan.get('checked_vertices', 0) or 0)}"
        return (
            True,
            f"Evaluated {count} vertices ({coverage}) · {topology.get('classification', 'MESH')}",
        )
    except Exception as exc:
        return (False, f"Evaluation failed: {type(exc).__name__}: {exc}")
    finally:
        if evaluated is not None and mesh is not None:
            try:
                evaluated.to_mesh_clear()
            except FBP_DATA_ERRORS:
                pass


def fbp_generic_mesh_duplicate_effects(obj):
    """Return duplicate FBP-owned Generic Mesh effect counts by effect id."""
    counts = {}
    if obj is None or str(getattr(obj, "type", "") or "") != "MESH":
        return {}
    try:
        modifiers = tuple(getattr(obj, "modifiers", ()) or ())
    except FBP_DATA_ERRORS:
        return {}
    for modifier in modifiers:
        try:
            if not mesh_modifier_metadata(modifier).get("fbp_generic_mesh_effect", False):
                continue
            effect_id = fbp_normalize_effect_id(mesh_modifier_metadata(modifier).get("fbp_effect_id", ""))
            if effect_id:
                counts[effect_id] = counts.get(effect_id, 0) + 1
        except FBP_DATA_ERRORS:
            continue
    return {effect_id: count for effect_id, count in counts.items() if count > 1}


def fbp_repair_generic_mesh_duplicates(obj):
    """Keep the first owned instance of each effect and remove later duplicates."""
    if obj is None or str(getattr(obj, "type", "") or "") != "MESH":
        return 0
    seen = set()
    duplicates = []
    try:
        modifiers = tuple(getattr(obj, "modifiers", ()) or ())
    except FBP_DATA_ERRORS:
        return 0
    for modifier in modifiers:
        try:
            if not mesh_modifier_metadata(modifier).get("fbp_generic_mesh_effect", False):
                continue
            effect_id = fbp_normalize_effect_id(mesh_modifier_metadata(modifier).get("fbp_effect_id", ""))
            if not effect_id:
                continue
            if effect_id in seen:
                duplicates.append(modifier)
            else:
                seen.add(effect_id)
        except FBP_DATA_ERRORS:
            continue
    removed = 0
    for modifier in reversed(duplicates):
        try:
            remove_mesh_modifier(modifier)
            removed += 1
        except FBP_DATA_ERRORS:
            continue
    return removed


def _fbp_generic_mesh_owned_effect_modifiers(obj, effect_id):
    """Return short-lived owned modifiers for one normalized effect id."""
    effect_id = fbp_normalize_effect_id(effect_id)
    if obj is None or not effect_id:
        return ()
    found = []
    try:
        modifiers = tuple(getattr(obj, "modifiers", ()) or ())
    except FBP_DATA_ERRORS:
        return ()
    for index, modifier in enumerate(modifiers):
        try:
            if getattr(modifier, "type", "") != "NODES":
                continue
            if not mesh_modifier_metadata(modifier).get("fbp_generic_mesh_effect", False):
                continue
            if fbp_normalize_effect_id(mesh_modifier_metadata(modifier).get("fbp_effect_id", "")) != effect_id:
                continue
            found.append((int(index), modifier))
        except FBP_DATA_ERRORS:
            continue
    return tuple(found)


def _fbp_generic_mesh_effect_state(obj, effect_id):
    """Capture every owned instance so a multi-object operation can roll back."""
    snapshots = []
    for index, modifier in _fbp_generic_mesh_owned_effect_modifiers(obj, effect_id):
        state = _fbp_generic_mesh_modifier_snapshot(modifier)
        if state is not None:
            state["index"] = int(index)
            snapshots.append(state)
    return tuple(snapshots)


def _fbp_restore_generic_mesh_effect_state(obj, effect_id, snapshots):
    """Restore one effect exactly enough for an immediate transaction rollback."""
    if obj is None:
        return False
    effect_id = fbp_normalize_effect_id(effect_id)
    try:
        for _index, modifier in reversed(_fbp_generic_mesh_owned_effect_modifiers(obj, effect_id)):
            remove_mesh_modifier(modifier)
        for state in tuple(snapshots or ()):
            modifier = obj.modifiers.new(
                name=str(state.get("name", "Frame By Plane Mesh Effect") or "Frame By Plane Mesh Effect"),
                type="NODES",
            )
            if not _fbp_restore_generic_mesh_modifier(modifier, state):
                return False
            try:
                current_index = tuple(obj.modifiers).index(modifier)
                desired_index = max(0, min(int(state.get("index", current_index)), len(obj.modifiers) - 1))
                if current_index != desired_index and hasattr(obj.modifiers, "move"):
                    obj.modifiers.move(current_index, desired_index)
            except FBP_DATA_ERRORS:
                pass
        return True
    except FBP_DATA_ERRORS:
        return False


def fbp_apply_geometry_effect_to_mesh_object(obj, effect_id, *, scene=None):
    if not fbp_feature_enabled(scene, "generic_mesh_effects"):
        return False
    effect_id = fbp_normalize_effect_id(effect_id)
    definition = fbp_effect_definition(effect_id)
    if not obj or str(getattr(obj, "type", "") or "") != "MESH":
        return False
    if not definition or definition.get("kind") != "GEOMETRY":
        return False
    if effect_id not in _fbp_generic_mesh_effect_ids():
        return False
    preflight_ok, preflight_reason, topology = fbp_generic_mesh_preflight(obj)
    if not preflight_ok:
        fbp_warn(
            f"Generic Mesh preflight rejected {effect_id}",
            RuntimeError(preflight_reason),
        )
        return False
    source_group = fbp_load_mesh_wiggle_group() if effect_id == FBP_EFFECT_MESH_WIGGLE else _fbp_load_effect_group(effect_id)
    if not source_group:
        return False
    try:
        interface_inputs = _fbp_interface_inputs(source_group)
        has_geometry_input, has_geometry_output = _fbp_node_group_geometry_contract(source_group)
        if not has_geometry_input or not has_geometry_output:
            fbp_warn(
                f"Generic Mesh effect {effect_id} does not expose a complete geometry input/output contract"
            )
            return False
    except FBP_DATA_ERRORS:
        return False
    modifier_name = str(definition.get("modifier_name", definition.get("label", effect_id)))
    modifier = None
    created_modifier = False
    previous_modifier_state = None
    try:
        # Reuse only modifiers explicitly owned by Frame By Plane. An artist may
        # already use the same bundled node group manually; adopting and tagging
        # that modifier would make Remove FBP Mesh Effects delete artist work.
        for candidate in obj.modifiers:
            if getattr(candidate, "type", "") != "NODES":
                continue
            try:
                owned = bool(mesh_modifier_metadata(candidate).get("fbp_generic_mesh_effect", False))
                candidate_effect_id = fbp_normalize_effect_id(
                    mesh_modifier_metadata(candidate).get("fbp_effect_id", "")
                )
            except FBP_DATA_ERRORS:
                owned = False
                candidate_effect_id = ""
            if owned and candidate_effect_id == effect_id:
                modifier = candidate
                previous_modifier_state = _fbp_generic_mesh_modifier_snapshot(candidate)
                break
        if modifier is None:
            modifier = obj.modifiers.new(name=modifier_name, type="NODES")
            created_modifier = True
        modifier.name = modifier_name
        modifier.node_group = source_group
        set_mesh_modifier_metadata(modifier, {
            "fbp_generic_mesh_effect": True,
            "fbp_effect_id": str(effect_id),
            "fbp_effect_schema": 1,
            "fbp_input_topology": str(topology.get("classification", "MESH") or "MESH"),
            "fbp_input_vertices": int(topology.get("vertices", 0) or 0),
            "fbp_input_edges": int(topology.get("edges", 0) or 0),
            "fbp_input_polygons": int(topology.get("polygons", 0) or 0),
        })
        for prop_name, socket_name in (definition.get("property_map", {}) or {}).items():
            if not hasattr(obj, prop_name):
                continue
            value = _fbp_cast_effect_value(prop_name, getattr(obj, prop_name))
            _fbp_set_modifier_input(modifier, source_group, socket_name, value, interface_inputs)
            identifier = _fbp_interface_socket_for_name(interface_inputs, socket_name)
            if not _fbp_effect_values_equal(_fbp_modifier_input_get(modifier, identifier), value):
                raise RuntimeError(f"Generic Mesh input {socket_name} did not retain its requested value")
        valid, reason = fbp_validate_generic_mesh_object(obj)
        if not valid:
            if created_modifier:
                try:
                    remove_mesh_modifier(modifier)
                except FBP_DATA_ERRORS:
                    pass
            else:
                _fbp_restore_generic_mesh_modifier(modifier, previous_modifier_state)
            fbp_warn(
                f"Generic Mesh effect {definition.get('label', effect_id)} failed validation",
                RuntimeError(reason),
            )
            return False
        return True
    except FBP_DATA_ERRORS as exc:
        if created_modifier and modifier is not None:
            try:
                remove_mesh_modifier(modifier)
            except FBP_DATA_ERRORS:
                pass
        elif modifier is not None and previous_modifier_state is not None:
            _fbp_restore_generic_mesh_modifier(modifier, previous_modifier_state)
        fbp_warn(f"Could not add {definition.get('label', effect_id)} to mesh object", exc)
        return False


def fbp_apply_geometry_effect_to_mesh_objects(objects, effect_id, *, scene=None):
    """Apply one Generic Mesh effect atomically to a set of objects.

    A multi-selection operation must not leave half of the selection modified
    when evaluation fails on a later object. All previous objects are restored
    to their exact FBP-owned modifier state before the failure is reported.
    """
    effect_id = fbp_normalize_effect_id(effect_id)
    targets = []
    seen = set()
    for obj in tuple(objects or ()):
        try:
            pointer = int(obj.as_pointer())
        except FBP_DATA_ERRORS:
            pointer = id(obj)
        if pointer in seen:
            continue
        seen.add(pointer)
        targets.append(obj)
    if not targets or not effect_id:
        return 0, "No valid mesh targets"

    states = tuple((obj, _fbp_generic_mesh_effect_state(obj, effect_id)) for obj in targets)
    changed = 0
    for obj in targets:
        if fbp_apply_geometry_effect_to_mesh_object(obj, effect_id, scene=scene):
            changed += 1
            continue
        rollback_failures = []
        for rollback_obj, snapshots in states:
            if not _fbp_restore_generic_mesh_effect_state(rollback_obj, effect_id, snapshots):
                try:
                    rollback_failures.append(str(getattr(rollback_obj, "name", "Mesh") or "Mesh"))
                except FBP_DATA_ERRORS:
                    rollback_failures.append("Mesh")
        try:
            failed_name = str(getattr(obj, "name", "Mesh") or "Mesh")
        except FBP_DATA_ERRORS:
            failed_name = "Mesh"
        detail = f"Validation failed on {failed_name}; all selected objects were rolled back"
        if rollback_failures:
            detail += f"; rollback incomplete for {', '.join(rollback_failures)}"
        return 0, detail
    return changed, ""


class FBP_OT_AddGenericMeshEffect(Operator):
    bl_idname = "fbp.add_generic_mesh_effect"
    bl_label = "Add Frame By Plane Mesh Effect"
    bl_description = "Apply a Frame By Plane mesh/Geometry Nodes effect to ordinary selected mesh objects"
    bl_options = {"REGISTER", "UNDO"}

    effect_id: StringProperty(description="Frame By Plane mesh effect id", default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return bool(
            fbp_feature_enabled(getattr(context, "scene", None), "generic_mesh_effects")
            and _fbp_selected_generic_mesh_targets(context)
        )

    def execute(self, context):
        if not fbp_feature_enabled(getattr(context, "scene", None), "generic_mesh_effects"):
            self.report({"WARNING"}, "Enable Generic Mesh Preview in Frame By Plane Preferences")
            return {"CANCELLED"}
        effect_id = fbp_normalize_effect_id(self.effect_id)
        definition = fbp_effect_definition(effect_id)
        support = fbp_generic_mesh_effect_support(effect_id)
        if not support or not support["supported"]:
            reason = support["reason"] if support else "Unknown effect"
            self.report({"ERROR"}, f"Generic Mesh unsupported: {reason}")
            return {"CANCELLED"}
        changed, failure = fbp_apply_geometry_effect_to_mesh_objects(
            _fbp_selected_generic_mesh_targets(context), effect_id, scene=context.scene
        )
        if not changed:
            self.report({"ERROR"}, failure or "Could not apply mesh effect to selected objects")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Applied {definition.get('label', effect_id)} to {changed} object(s)")
        return {"FINISHED"}


class FBP_OT_RepairGenericMeshDuplicates(Operator):
    bl_idname = "fbp.repair_generic_mesh_duplicates"
    bl_label = "Repair Duplicate Frame By Plane Mesh Effects"
    bl_description = "Keep the first Frame By Plane instance of each Generic Mesh effect and remove only later FBP-owned duplicates"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(_fbp_selected_generic_mesh_targets(context))

    def execute(self, context):
        removed = sum(
            fbp_repair_generic_mesh_duplicates(obj)
            for obj in _fbp_selected_generic_mesh_targets(context)
        )
        if not removed:
            self.report({"INFO"}, "No duplicate Frame By Plane mesh effects found")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Removed {removed} duplicate Generic Mesh effect(s)")
        return {"FINISHED"}


class FBP_OT_RemoveGenericMeshEffects(Operator):
    bl_idname = "fbp.remove_generic_mesh_effects"
    bl_label = "Remove Frame By Plane Mesh Effects"
    bl_description = "Remove only Frame By Plane generic-mesh Geometry Nodes modifiers from selected objects"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(_fbp_selected_generic_mesh_targets(context))

    def execute(self, context):
        removed = 0
        for obj in _fbp_selected_generic_mesh_targets(context):
            try:
                for modifier in tuple(obj.modifiers):
                    if mesh_modifier_metadata(modifier).get("fbp_generic_mesh_effect", False):
                        remove_mesh_modifier(modifier)
                        removed += 1
            except FBP_DATA_ERRORS:
                continue
        if not removed:
            self.report({"INFO"}, "No Frame By Plane generic mesh effects found")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Removed {removed} generic mesh effect(s)")
        return {"FINISHED"}


class FBP_MT_GenericMeshEffects(Menu):
    bl_idname = "FBP_MT_generic_mesh_effects"
    bl_label = "Frame By Plane Mesh Effects"
    bl_options = {"SEARCH_ON_KEY_PRESS"}

    def draw(self, context):
        layout = configure_layout(self.layout)
        scope = layout.row(align=True)
        scope.alert = True
        scope.label(text="Generic Mesh Effects · Preview", icon="INFO")
        scope.operator("fbp.copy_preview_diagnostics", text="Copy Diagnostics", icon="COPYDOWN")
        layout.label(text="Outside the Frame By Plane 9 LTS stability promise")
        if not fbp_feature_enabled(getattr(context, "scene", None), "generic_mesh_effects"):
            layout.label(text="Generic Mesh Preview is disabled", icon="INFO")
            return
        if not _fbp_selected_generic_mesh_targets(context):
            layout.label(text="Select a non-FBP Mesh object", icon="MESH_DATA")
            return
        actions = layout.row(align=True)
        actions.operator("fbp.remove_generic_mesh_effects", text="Remove", icon="X")
        actions.operator("fbp.repair_generic_mesh_duplicates", text="Repair", icon="TOOL_SETTINGS")
        layout.separator()
        for effect_id in _fbp_generic_mesh_effect_ids():
            definition = fbp_effect_definition(effect_id)
            op = layout.operator(
                FBP_OT_AddGenericMeshEffect.bl_idname,
                text=str(definition.get("label", effect_id)),
                **effect_icon_kwargs(effect_id, definition.get("icon", "MODIFIER")),
            )
            op.effect_id = effect_id


def fbp_clear_generic_mesh_caches():
    """Forget the cached mesh effect matrix (called by fbp_clear_effect_runtime_caches)."""
    global _FBP_GENERIC_MESH_EFFECT_IDS_CACHE
    global _FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE
    _FBP_GENERIC_MESH_EFFECT_IDS_CACHE = None
    _FBP_GENERIC_MESH_EFFECT_MATRIX_CACHE = None
