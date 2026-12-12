"""Compositor graph validation: artist-graph snapshots, the composite validator and the safe repair operator.

Moved out of compositor_sets.py unchanged. compositor_sets re-exports these
names for existing callers and reloads this module with itself.
"""

import math
import os

import bpy
from bpy.types import Operator

from .compositor_sets import (
    FBP_DATA_ERRORS,
    FBP_DATA_IO_ERRORS,
    ROLE_OUTPUT,
    ROLE_SET,
    ROLE_STACK,
    _FBP_CompositorPreviewPoll,
    _FBP_NODE_ROLE_BY_IDNAME,
    _derived_set_graph,
    _node_role_without_idprops,
    _normalize_layer_set_contract,
    _output_add_socket,
    _output_root,
    _repair_output_pass_ids,
    _repair_stack_row_ids,
    _resolve_all_set_rows,
    _root_tree,
    _row_socket_linked,
    _set_compositor_runtime_status,
    _stack_input_socket,
    _sync_rows,
    _unique_dynamic_title,
    call_service,
    directed_cycles,
    fbp_ensure_scene_copy_independence,
    fbp_refresh_source_registry,
    fbp_scene_compositor_tree,
    fbp_set_scene_compositor_tree,
    fbp_sync_layer_set_nodes,
    fbp_warn,
    nearest_existing_parent,
    normalized_destination,
    output_format_issues,
    path_component_issues,
    primary_shortcut_label,
    safe_path_component,
    split_path_components,
)


def _node_cycle_graph(tree):
    """Build a primitive graph while tolerating a node removed mid-scan."""
    graph = {}
    try:
        nodes = tuple(getattr(tree, "nodes", ()) or ())
        links = tuple(getattr(tree, "links", ()) or ())
    except FBP_DATA_ERRORS:
        return graph
    for node in nodes:
        try:
            graph.setdefault(int(node.as_pointer()), [])
        except FBP_DATA_ERRORS:
            continue
    for link in links:
        try:
            source = int(link.from_node.as_pointer())
            target = int(link.to_node.as_pointer())
        except FBP_DATA_ERRORS:
            continue
        graph.setdefault(source, []).append(target)
        graph.setdefault(target, [])
    return {node: tuple(sorted(targets)) for node, targets in graph.items()}


def _append_path_issues(errors, warnings, label, value, *, required=False):
    components = split_path_components(value)
    if required and not components:
        errors.append(f"Empty {label}")
        return
    for component in components:
        issues = path_component_issues(component)
        if "reserved-name" in issues:
            errors.append(f"Reserved system name in {label}: {component}")
        elif issues:
            warnings.append(f"Unsafe path component in {label}: {component}")


def _active_group_output(tree):
    try:
        nodes = tuple(getattr(tree, "nodes", ()) or ())
    except FBP_DATA_ERRORS:
        return None
    for node in nodes:
        try:
            if (
                node.bl_idname == 'NodeGroupOutput'
                and node.is_active_output
                and node.inputs.get("Image") is not None
            ):
                return node
        except FBP_DATA_ERRORS:
            continue
    return None


def _upstream_contains_role(input_socket, role):
    pending = [link.from_node for link in tuple(input_socket.links)]
    visited = set()
    while pending and len(visited) < 256:
        node = pending.pop()
        pointer = int(node.as_pointer())
        if pointer in visited:
            continue
        visited.add(pointer)
        if _node_role_without_idprops(node) == role:
            return True
        for candidate in node.inputs:
            pending.extend(link.from_node for link in tuple(candidate.links))
    return False


def _remove_duplicate_state_items(collection, identity_attr):
    """Remove only empty/duplicate persistent state rows after node sync."""
    seen = set()
    remove = []
    for index, item in enumerate(collection):
        value = str(getattr(item, identity_attr, "") or "")
        if not value or value in seen:
            remove.append(index)
        else:
            seen.add(value)
    for index in reversed(remove):
        collection.remove(index)
    return len(remove)


def _fbp_snapshot_error(errors, path, reason):
    if errors is None:
        return
    try:
        errors.append(f"{str(path or 'snapshot')}:{str(reason or 'unreadable')}")
    except (AttributeError, RuntimeError, TypeError, ValueError):
        pass


def _fbp_compositor_socket_snapshot(node, socket, *, is_output, errors=None, path="socket"):
    """Return a stable primitive socket identity for graph preservation checks.

    Snapshot failures are reported to the caller so Safe Repair can fail closed
    instead of silently comparing an incomplete artist graph.
    """
    try:
        sockets = tuple(getattr(node, "outputs" if is_output else "inputs", ()) or ())
        index = next((i for i, candidate in enumerate(sockets) if candidate == socket), -1)
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_snapshot_error(errors, path, f"collection:{type(exc).__name__}")
        index = -1
    try:
        identifier = str(getattr(socket, "identifier", "") or "")
        name = str(getattr(socket, "name", "") or "")
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_snapshot_error(errors, path, f"identity:{type(exc).__name__}")
        identifier = name = ""
    if index < 0:
        _fbp_snapshot_error(errors, path, "index-missing")
    return ("OUT" if is_output else "IN", identifier, name, int(index))


_FBP_SNAPSHOT_UNSUPPORTED = object()


_FBP_NODE_SNAPSHOT_SKIP = frozenset({
    "rna_type", "name", "label", "location", "width", "height", "dimensions",
    "select", "parent", "inputs", "outputs", "internal_links", "color",
    "use_custom_color", "mute", "hide", "show_options", "show_preview",
    "show_texture", "bl_idname", "bl_label", "bl_description", "type",
})


def _fbp_snapshot_primitive(value, *, max_items=64):
    """Convert a short-lived RNA value into deterministic primitive data."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return ("FLOAT", "NAN")
        if math.isinf(value):
            return ("FLOAT", "INF" if value > 0.0 else "-INF")
        return float(value)
    if isinstance(value, set):
        converted = [_fbp_snapshot_primitive(item, max_items=max_items) for item in value]
        if any(item is _FBP_SNAPSHOT_UNSUPPORTED for item in converted):
            return _FBP_SNAPSHOT_UNSUPPORTED
        return tuple(sorted(converted, key=repr))
    # Blender 5.2 exposes vector/color socket defaults as ``bpy_prop_array``
    # and rotation defaults as mathutils values.  They are bounded primitive
    # sequences, but neither family is a Python tuple/list and several members
    # do not expose ``to_list``/``to_tuple``.  Convert only these known value
    # containers; arbitrary iterable RNA remains unsupported so Safe Repair
    # continues to fail closed on data it cannot prove is scalar.
    if type(value).__name__ in {
        "bpy_prop_array", "Color", "Euler", "Matrix", "Quaternion", "Vector",
    }:
        try:
            value = tuple(value)
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            return _FBP_SNAPSHOT_UNSUPPORTED
    if hasattr(value, "to_list"):
        try:
            value = value.to_list()
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            return _FBP_SNAPSHOT_UNSUPPORTED
    elif hasattr(value, "to_tuple"):
        try:
            value = value.to_tuple()
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            return _FBP_SNAPSHOT_UNSUPPORTED
    if isinstance(value, (tuple, list)):
        if len(value) > max(0, int(max_items)):
            return ("TRUNCATED", len(value))
        converted = tuple(_fbp_snapshot_primitive(item, max_items=max_items) for item in value)
        if any(item is _FBP_SNAPSHOT_UNSUPPORTED for item in converted):
            return _FBP_SNAPSHOT_UNSUPPORTED
        return converted
    return _FBP_SNAPSHOT_UNSUPPORTED


def _fbp_compositor_node_property_snapshot(node, *, errors=None, path="node"):
    """Capture editable scalar/enum node settings and artist custom properties.

    Every failed read is surfaced through ``errors``. Safe Repair uses this to
    reject an incomplete snapshot before mutating the compositor.
    """
    records = []
    try:
        properties = tuple(getattr(getattr(node, "bl_rna", None), "properties", ()) or ())
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_snapshot_error(errors, path, f"rna-properties:{type(exc).__name__}")
        properties = ()
    for index, prop in enumerate(properties):
        identifier = f"property[{index}]"
        try:
            identifier = str(getattr(prop, "identifier", "") or "")
            prop_type = str(getattr(prop, "type", "") or "")
            if (
                not identifier
                or identifier in _FBP_NODE_SNAPSHOT_SKIP
                or bool(getattr(prop, "is_readonly", False))
                or prop_type not in {"BOOLEAN", "INT", "FLOAT", "STRING", "ENUM"}
            ):
                continue
            value = _fbp_snapshot_primitive(getattr(node, identifier))
            if value is _FBP_SNAPSHOT_UNSUPPORTED:
                _fbp_snapshot_error(errors, path, f"property-unsupported:{identifier}")
            else:
                records.append((identifier, value))
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_snapshot_error(errors, path, f"property:{identifier}:{type(exc).__name__}")
    custom = []
    try:
        keys = tuple(node.keys())
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_snapshot_error(errors, path, f"custom-keys:{type(exc).__name__}")
        keys = ()
    for index, key in enumerate(keys):
        key_text = str(key)
        try:
            value = _fbp_snapshot_primitive(node[key])
            if value is _FBP_SNAPSHOT_UNSUPPORTED:
                _fbp_snapshot_error(errors, path, f"custom-unsupported:{key_text}")
            else:
                custom.append((key_text, value))
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_snapshot_error(errors, path, f"custom:{index}:{key_text}:{type(exc).__name__}")
    return (tuple(sorted(records, key=repr)), tuple(sorted(custom, key=repr)))


def _fbp_compositor_node_socket_values(node, *, errors=None, path="node"):
    records = []
    for is_output, attr in ((False, "inputs"), (True, "outputs")):
        try:
            sockets = tuple(getattr(node, attr, ()) or ())
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_snapshot_error(errors, path, f"{attr}:{type(exc).__name__}")
            sockets = ()
        for index, socket in enumerate(sockets):
            socket_path = f"{path}.{attr}[{index}]"
            try:
                if not hasattr(socket, "default_value"):
                    continue
                value = _fbp_snapshot_primitive(socket.default_value)
                if value is _FBP_SNAPSHOT_UNSUPPORTED:
                    _fbp_snapshot_error(errors, socket_path, "default-unsupported")
                    continue
                records.append((
                    "OUT" if is_output else "IN",
                    str(getattr(socket, "identifier", "") or ""),
                    str(getattr(socket, "name", "") or ""),
                    int(index),
                    value,
                ))
            except FBP_DATA_IO_ERRORS as exc:
                _fbp_snapshot_error(errors, socket_path, type(exc).__name__)
    return tuple(records)


def _fbp_compositor_group_tree_snapshot(
    tree,
    *,
    _visited=None,
    _depth=0,
    _errors=None,
    _path="group",
    max_nodes=512,
    max_links=2048,
):
    """Capture artist group internals without retaining NodeTree RNA wrappers.

    Nested failures and safety limits propagate to the root snapshot through
    ``_errors``. A Safe Repair operation therefore never treats a partial group
    snapshot as complete.
    """
    if tree is None:
        return ()
    if _visited is None:
        _visited = set()
    if _errors is None:
        _errors = []
    try:
        pointer = int(tree.as_pointer())
        name = str(getattr(tree, "name", "") or "")
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_snapshot_error(_errors, _path, f"identity:{type(exc).__name__}")
        return (("INVALID",), ())
    tree_path = f"{_path}[{name or pointer}]"
    if pointer in _visited:
        return (("CYCLE", name), ())
    if _depth >= 4:
        _fbp_snapshot_error(_errors, tree_path, "depth-limit")
        return (("DEPTH_LIMIT", name), ())
    visited = set(_visited)
    visited.add(pointer)
    try:
        nodes = tuple(getattr(tree, "nodes", ()) or ())
        links = tuple(getattr(tree, "links", ()) or ())
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_snapshot_error(_errors, tree_path, f"tree:{type(exc).__name__}")
        return (("UNREADABLE", name), ())
    if len(nodes) > int(max_nodes):
        _fbp_snapshot_error(_errors, tree_path, f"node-limit:{len(nodes)}")
        return (("NODE_LIMIT", name, len(nodes)), ())
    if len(links) > int(max_links):
        _fbp_snapshot_error(_errors, tree_path, f"link-limit:{len(links)}")
        return (("LINK_LIMIT", name, len(links)), ())
    node_records = []
    identity_by_pointer = {}
    for index, node in enumerate(nodes):
        node_path = f"{tree_path}.node[{index}]"
        try:
            identity = (str(getattr(node, "name", "") or ""), str(getattr(node, "bl_idname", "") or ""))
            identity_by_pointer[int(node.as_pointer())] = identity
            location = tuple(float(value) for value in getattr(node, "location", (0.0, 0.0)))
            nested_tree = getattr(node, "node_tree", None)
            nested = _fbp_compositor_group_tree_snapshot(
                nested_tree,
                _visited=visited,
                _depth=_depth + 1,
                _errors=_errors,
                _path=f"{node_path}.node_tree",
                max_nodes=max_nodes,
                max_links=max_links,
            ) if nested_tree is not None else ()
            node_records.append(identity + (
                str(getattr(node, "label", "") or ""),
                bool(getattr(node, "mute", False)),
                bool(getattr(node, "hide", False)),
                location,
                float(getattr(node, "width", 0.0) or 0.0),
                _fbp_compositor_node_property_snapshot(node, errors=_errors, path=node_path),
                _fbp_compositor_node_socket_values(node, errors=_errors, path=node_path),
                nested,
            ))
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_snapshot_error(_errors, node_path, type(exc).__name__)
    link_records = []
    for index, link in enumerate(links):
        link_path = f"{tree_path}.link[{index}]"
        try:
            from_node = link.from_node
            to_node = link.to_node
            link_records.append((
                identity_by_pointer.get(int(from_node.as_pointer()), ("", "")),
                _fbp_compositor_socket_snapshot(
                    from_node, link.from_socket, is_output=True,
                    errors=_errors, path=f"{link_path}.from",
                ),
                identity_by_pointer.get(int(to_node.as_pointer()), ("", "")),
                _fbp_compositor_socket_snapshot(
                    to_node, link.to_socket, is_output=False,
                    errors=_errors, path=f"{link_path}.to",
                ),
            ))
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_snapshot_error(_errors, link_path, type(exc).__name__)
    return (
        tuple(sorted(node_records, key=repr)),
        tuple(sorted(link_records, key=repr)),
    )


def _fbp_compositor_artist_group_snapshot(node, *, errors=None, path="node"):
    try:
        tree = getattr(node, "node_tree", None)
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_snapshot_error(errors, path, f"node-tree:{type(exc).__name__}")
        tree = None
    return _fbp_compositor_group_tree_snapshot(
        tree, _errors=errors, _path=f"{path}.node_tree"
    ) if tree is not None else ()


def fbp_compositor_artist_graph_snapshot(scene, *, max_nodes=2048, max_links=8192):
    """Snapshot artist nodes and links using primitives, failing closed.

    Safe Repair must not continue when Blender data becomes unreadable or when a
    pathological graph exceeds the bounded snapshot contract.  ``complete`` is
    therefore part of the result rather than silently omitting failed records.
    """
    tree = fbp_scene_compositor_tree(scene) if scene is not None else None
    if tree is None:
        return {"nodes": (), "links": (), "complete": True, "errors": ()}
    errors = []
    try:
        nodes = tuple(getattr(tree, "nodes", ()) or ())
        links = tuple(getattr(tree, "links", ()) or ())
    except FBP_DATA_IO_ERRORS as exc:
        return {"nodes": (), "links": (), "complete": False, "errors": (f"root:{type(exc).__name__}",)}
    if len(nodes) > int(max_nodes):
        errors.append(f"node-limit:{len(nodes)}")
    if len(links) > int(max_links):
        errors.append(f"link-limit:{len(links)}")
    if errors:
        return {"nodes": (), "links": (), "complete": False, "errors": tuple(errors)}

    artist_by_pointer = {}
    node_records = []
    for index, node in enumerate(nodes):
        try:
            if bool(node.get("fbp_owned", False)) or _node_role_without_idprops(node):
                continue
            pointer = int(node.as_pointer())
            identity = (str(getattr(node, "name", "") or ""), str(getattr(node, "bl_idname", "") or ""), pointer)
            parent = getattr(node, "parent", None)
            parent_identity = (
                str(getattr(parent, "name", "") or ""),
                str(getattr(parent, "bl_idname", "") or ""),
                int(parent.as_pointer()),
            ) if parent is not None else ("", "", 0)
            location = tuple(float(value) for value in getattr(node, "location", (0.0, 0.0)))
            color = tuple(float(value) for value in getattr(node, "color", (0.0, 0.0, 0.0)))
            record = identity + (
                str(getattr(node, "label", "") or ""), bool(getattr(node, "mute", False)),
                bool(getattr(node, "hide", False)), location, float(getattr(node, "width", 0.0) or 0.0),
                bool(getattr(node, "use_custom_color", False)), color, parent_identity,
                _fbp_compositor_node_property_snapshot(
                    node, errors=errors, path=f"root.node[{index}]"
                ),
                _fbp_compositor_node_socket_values(
                    node, errors=errors, path=f"root.node[{index}]"
                ),
                _fbp_compositor_artist_group_snapshot(
                    node, errors=errors, path=f"root.node[{index}]"
                ),
            )
            artist_by_pointer[pointer] = identity
            node_records.append(record)
        except FBP_DATA_IO_ERRORS as exc:
            errors.append(f"node:{index}:{type(exc).__name__}")

    def endpoint(node, path):
        try:
            pointer = int(node.as_pointer())
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_snapshot_error(errors, path, f"pointer:{type(exc).__name__}")
            pointer = 0
        artist = artist_by_pointer.get(pointer)
        if artist is not None:
            return ("ARTIST",) + artist
        try:
            return (
                "FBP", str(_node_role_without_idprops(node) or ""),
                str(node.get("fbp_uuid", "") or ""), str(getattr(node, "name", "") or ""),
                str(getattr(node, "bl_idname", "") or ""),
            )
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_snapshot_error(errors, path, f"identity:{type(exc).__name__}")
            return ("UNKNOWN", "", "", "", "")

    link_records = []
    for index, link in enumerate(links):
        try:
            from_node = link.from_node
            to_node = link.to_node
            from_pointer = int(from_node.as_pointer())
            to_pointer = int(to_node.as_pointer())
            if from_pointer not in artist_by_pointer and to_pointer not in artist_by_pointer:
                continue
            link_records.append((
                endpoint(from_node, f"root.link[{index}].from_node"),
                _fbp_compositor_socket_snapshot(
                    from_node, link.from_socket, is_output=True,
                    errors=errors, path=f"root.link[{index}].from",
                ),
                endpoint(to_node, f"root.link[{index}].to_node"),
                _fbp_compositor_socket_snapshot(
                    to_node, link.to_socket, is_output=False,
                    errors=errors, path=f"root.link[{index}].to",
                ),
            ))
        except FBP_DATA_IO_ERRORS as exc:
            errors.append(f"link:{index}:{type(exc).__name__}")
    return {
        "nodes": tuple(sorted(node_records)),
        "links": tuple(sorted(link_records, key=repr)),
        "complete": not errors,
        "errors": tuple(errors),
    }


def fbp_validate_composite(scene):
    errors, warnings, info = [], [], []
    sources = list(scene.fbp_compositor_sources)
    ids = [item.source_uuid for item in sources]
    if any(not value for value in ids):
        errors.append("Missing source UUID")
    if len(ids) != len(set(ids)):
        errors.append("Duplicate source UUID")

    set_ids = [item.set_uuid for item in scene.fbp_layer_sets]
    if any(not value for value in set_ids):
        errors.append("Missing Layer Set UUID")
    if len(set_ids) != len(set(set_ids)):
        errors.append("Duplicate Layer Set UUID")

    output_ids = [item.output_uuid for item in scene.fbp_output_configs]
    if any(not value for value in output_ids):
        errors.append("Missing FBP Output UUID")
    if len(output_ids) != len(set(output_ids)):
        errors.append("Duplicate FBP Output UUID")

    stack_ids = [item.stack_uuid for item in getattr(scene, 'fbp_over_stacks', ())]
    if any(not value for value in stack_ids):
        errors.append("Missing Composite Stack UUID")
    if len(stack_ids) != len(set(stack_ids)):
        errors.append("Duplicate Composite Stack UUID")

    pass_ids = [item.pass_uuid for config in scene.fbp_output_configs for item in config.passes]
    if any(not value for value in pass_ids):
        errors.append("Missing FBP Output pass UUID")
    if len(pass_ids) != len(set(pass_ids)):
        errors.append("Duplicate FBP Output pass UUID")

    _resolve_all_set_rows(scene)
    derived_graph = _derived_set_graph(scene)
    derived_cycles = directed_cycles(derived_graph)
    if derived_cycles:
        errors.append(f"Circular UUID Set dependency ({len(derived_cycles)})")
    known_set_ids = set(set_ids)
    for layer_set in scene.fbp_layer_sets:
        if layer_set.special != 'DERIVED':
            continue
        operands = (str(layer_set.operand_a_uuid or ""), str(layer_set.operand_b_uuid or ""))
        if not operands[0] or not operands[1]:
            warnings.append(f"UUID Set has an unset operand: {layer_set.name}")
        for side, operand_uuid in zip(('A', 'B'), operands, strict=False):
            if operand_uuid and operand_uuid not in known_set_ids:
                errors.append(f"Missing UUID Set operand {side}: {layer_set.name}")
            if operand_uuid == layer_set.set_uuid:
                errors.append(f"UUID Set references itself: {layer_set.name}")
        if operands[0] and operands[0] == operands[1]:
            warnings.append(f"UUID Set uses the same operand twice: {layer_set.name}")

    if any(not item.valid for item in sources):
        warnings.append("Missing sources")
    if any(row.missing for layer_set in scene.fbp_layer_sets for row in layer_set.rows):
        warnings.append("Layer Sets contain missing source rows")
    if any(not any(row.resolved_eye for row in layer_set.rows) for layer_set in scene.fbp_layer_sets):
        warnings.append("Empty Layer Set")
    if any(
        layer_set.membership_mode == 'EXCLUSIVE' and not str(layer_set.exclusive_group or "").strip()
        for layer_set in scene.fbp_layer_sets
    ):
        warnings.append("One Set Only is enabled without an Exclusive Group")
    if any(
        layer_set.rule_depth_enabled
        and not any(record.valid and record.depth_valid for record in sources)
        for layer_set in scene.fbp_layer_sets
    ):
        warnings.append("Depth rules have no camera-space source depth")

    root = _output_root(scene)
    existing_parent = nearest_existing_parent(root)
    if not existing_parent or not os.access(existing_parent, os.W_OK):
        errors.append("Output path is not writable")

    tree = fbp_scene_compositor_tree(scene)
    set_nodes = [node for node in (tree.nodes if tree else ()) if _node_role_without_idprops(node) == ROLE_SET]
    output_nodes = [node for node in (tree.nodes if tree else ()) if _node_role_without_idprops(node) == ROLE_OUTPUT]
    stack_nodes = [node for node in (tree.nodes if tree else ()) if _node_role_without_idprops(node) == ROLE_STACK]

    if tree is not None:
        cycles = directed_cycles(_node_cycle_graph(tree))
        if cycles:
            errors.append(f"Circular compositor dependency ({len(cycles)})")
        for node in tree.nodes:
            safe_role = _node_role_without_idprops(node)
            try:
                node_name = str(getattr(node, "name", "") or "")
                node_type = str(getattr(node, "bl_idname", "") or "")
            except FBP_DATA_ERRORS:
                continue
            technical_candidate = bool(
                safe_role
                or node_name.startswith("FBP ")
                or node_type in _FBP_NODE_ROLE_BY_IDNAME
            )
            if not technical_candidate:
                continue
            try:
                if not bool(node.get("fbp_owned", False)):
                    continue
                role = safe_role or str(node.get("fbp_role", "") or "")
                persistent_id = str(node.get("fbp_uuid", "") or "")
            except FBP_DATA_ERRORS:
                warnings.append(f"Technical node metadata is temporarily unavailable: {node_name}")
                continue
            if not role:
                warnings.append(f"Owned technical node has no role: {node_name}")
            if role not in {"legacy_source_frame", "set_viewer"} and not persistent_id:
                warnings.append(f"Owned technical node has no UUID: {node_name}")

        source_node = next(
            (node for node in tree.nodes if _node_role_without_idprops(node) in {"layers_package", "legacy_sources"}),
            None,
        )
        if any(source.valid for source in sources) and source_node is None:
            errors.append("FBP Layers node is missing")
        elif source_node is not None:
            if source_node.bl_idname != 'CompositorNodeGroup' or source_node.node_tree is None:
                errors.append(f"FBP Layers is not a standard {primary_shortcut_label('G')} node group")
            elif not bool(source_node.get('fbp_native_ctrl_g', False)):
                warnings.append(f"FBP Layers needs native {primary_shortcut_label('G')} conversion")
            elif not any(
                node.bl_idname == 'CompositorNodeRLayers'
                for node in source_node.node_tree.nodes
            ):
                errors.append("FBP Layers contains no Render Layers nodes")
            for source in sources:
                if source.valid and source.output_socket_name and source_node.outputs.get(source.output_socket_name) is None:
                    errors.append(f"Technical source socket is missing: {source.name}")

        root_render_layers = [
            node for node in tree.nodes
            if node.bl_idname == 'CompositorNodeRLayers' and str(getattr(node, 'name', '') or '').startswith('FBP ') and bool(node.get('fbp_owned', False))
        ]
        if root_render_layers:
            errors.append(f"FBP Render Layers remain in the root compositor ({len(root_render_layers)})")
        root_technical_frames = [
            node for node in tree.nodes
            if node.bl_idname == 'NodeFrame'
            and (
                _node_role_without_idprops(node) in {'legacy_source_frame', 'native_group_collector'}
                or node.name in {'FBP Internal Sources', 'FBP Technical Sources'}
            )
        ]
        if root_technical_frames:
            errors.append(f"FBP technical frames remain in the root compositor ({len(root_technical_frames)})")
        root_alpha_overs = [
            node for node in tree.nodes
            if node.bl_idname == 'CompositorNodeAlphaOver' and str(getattr(node, 'name', '') or '').startswith('FBP ') and bool(node.get('fbp_owned', False))
        ]
        if root_alpha_overs:
            errors.append(f"FBP Alpha Over nodes remain in the root compositor ({len(root_alpha_overs)})")

        default_exports = [node for node in output_nodes if bool(node.get('fbp_default_pipeline', False))]
        effects_nodes = [node for node in tree.nodes if _node_role_without_idprops(node) == 'effects_stage']
        layer_nodes = [node for node in tree.nodes if _node_role_without_idprops(node) in {'layers_package', 'legacy_sources'}]
        group_outputs = [
            node for node in tree.nodes
            if node.bl_idname == 'NodeGroupOutput' and bool(node.is_active_output)
        ]
        if bool(getattr(scene, 'fbp_compositor_enabled', False)):
            if len(layer_nodes) != 1:
                errors.append("Layers package is missing or duplicated")
            if len(effects_nodes) != 1:
                errors.append("Effects / Masks stage is missing or duplicated")
            if len(default_exports) != 1:
                errors.append("Export controller is missing or duplicated")
            if len(group_outputs) != 1 or group_outputs[0].inputs.get('Image') is None:
                errors.append("Group Output is missing or invalid")
            if len(layer_nodes) == len(effects_nodes) == len(default_exports) == len(group_outputs) == 1:
                layers_node = layer_nodes[0]
                effects_node = effects_nodes[0]
                export_node = default_exports[0]
                total_output = layers_node.outputs.get('TOT')
                mask_output = layers_node.outputs.get('MASK')
                effects_input = effects_node.inputs.get('Image')
                effects_mask = effects_node.inputs.get('Mask')
                beauty_input = export_node.inputs.get('Beauty')
                export_image = export_node.outputs.get('Image')
                group_input = group_outputs[0].inputs.get('Image')
                if total_output is None or mask_output is None:
                    errors.append("Layers package is missing TOT or MASK")
                if (
                    total_output is not None
                    and (
                        effects_input is None
                        or not effects_input.is_linked
                        or effects_input.links[0].from_socket != total_output
                    )
                ):
                    errors.append("TOT is not connected to Effects / Masks")
                if (
                    mask_output is not None
                    and (
                        effects_mask is None
                        or not effects_mask.is_linked
                        or effects_mask.links[0].from_socket != mask_output
                    )
                ):
                    errors.append("MASK is not connected to Effects / Masks")
                if beauty_input is None or not beauty_input.is_linked or beauty_input.links[0].from_node != effects_node:
                    errors.append("Effects to Export chain is disconnected")
                if (
                    export_image is None
                    or group_input is None
                    or not group_input.is_linked
                    or group_input.links[0].from_socket != export_image
                ):
                    errors.append("Export to Group Output chain is disconnected")

    for layer_set in scene.fbp_layer_sets:
        node = next((candidate for candidate in set_nodes if candidate.get("fbp_uuid", "") == layer_set.set_uuid), None)
        if node is None:
            errors.append(f"Missing Layer Set node: {layer_set.name}")
            continue
        if node.outputs.get("TOT") is None or node.outputs.get("MASK") is None:
            errors.append(f"Invalid fixed sockets: {layer_set.name}")
        identifiers = [socket.identifier for socket in node.outputs]
        if len(identifiers) != len(set(identifiers)):
            errors.append(f"Duplicate Layer Set socket identifiers: {layer_set.name}")

    for config in getattr(scene, 'fbp_over_stacks', ()):
        node = next((candidate for candidate in stack_nodes if str(candidate.get('fbp_uuid', '') or '') == str(config.stack_uuid or '')), None)
        if node is None:
            warnings.append(f"Orphan Composite Stack state: {config.name}")
            continue
        if node.outputs.get('Image') is None or node.outputs.get('Mask') is None:
            errors.append(f"Invalid Composite Stack outputs: {config.name}")
        identifiers = [str(row.input_identifier or '') for row in config.rows if str(row.input_identifier or '')]
        if len(identifiers) != len(set(identifiers)):
            errors.append(f"Duplicate Composite Stack input identifiers: {config.name}")
        if any(row.missing for row in config.rows):
            warnings.append(f"Composite Stack contains missing rows: {config.name}")
        placeholders = [row for row in config.rows if bool(getattr(row, 'is_placeholder', False))]
        if len(placeholders) != 1 or not bool(getattr(config.rows[-1], 'is_placeholder', False)):
            errors.append(f"Composite Stack Add input is missing or not last: {config.name}")
        if config.auto_expand and config.rows:
            last_socket = _stack_input_socket(node, config.rows[-1])
            if last_socket is not None and last_socket.is_linked:
                warnings.append(f"Composite Stack needs a trailing Add sync: {config.name}")

    node_set_ids = {str(node.get("fbp_uuid", "") or "") for node in set_nodes}
    node_output_ids = {str(node.get("fbp_uuid", "") or "") for node in output_nodes}
    if any(identifier not in set_ids for identifier in node_set_ids):
        warnings.append("Orphan Layer Set node state")
    if any(identifier not in output_ids for identifier in node_output_ids):
        warnings.append("Orphan FBP Output node state")

    for config in scene.fbp_output_configs:
        enabled = [item for item in config.passes if item.enabled]
        is_default_export = any(
            str(node.get('fbp_uuid', '') or '') == str(config.output_uuid or '')
            and bool(node.get('fbp_default_pipeline', False))
            for node in output_nodes
        )
        if not enabled and not config.save_beauty and not is_default_export:
            warnings.append(f"No active FBP Output pass: {config.name}")
        names = [str(item.alias or item.name or "").strip().casefold() for item in enabled]
        if any(not name for name in names):
            errors.append(f"Empty output name in {config.name}")
        if len(names) != len(set(names)):
            errors.append(f"Duplicate output name in {config.name}")
        destinations = [
            normalized_destination(item.subfolder, item.prefix or item.alias or item.name)
            for item in enabled
        ]
        if len(destinations) != len(set(destinations)):
            errors.append(f"Duplicate output destination in {config.name}")

        exr_names = [str(item.exr_pass_name or item.alias or item.name or "").strip().casefold() for item in enabled]
        if config.mode == 'MULTILAYER' and len(exr_names) != len(set(exr_names)):
            errors.append(f"Duplicate EXR pass name in {config.name}")
        if config.mode == 'MULTILAYER' and any(item.format_override for item in enabled):
            warnings.append(f"Per-pass format overrides are ignored by multilayer EXR: {config.name}")

        _append_path_issues(errors, warnings, f"output name in {config.name}", config.name, required=True)
        for item in enabled:
            _append_path_issues(errors, warnings, f"subfolder for {item.name}", item.subfolder)
            _append_path_issues(errors, warnings, f"filename for {item.name}", item.prefix or item.alias or item.name, required=True)
            if item.format_override and config.mode == 'SEPARATE':
                format_issues = output_format_issues(item.file_format, item.color_depth, item.color_mode)
                if format_issues:
                    errors.append(f"Incompatible format settings: {config.name} · {item.name}")

        node = next((candidate for candidate in output_nodes if candidate.get("fbp_uuid", "") == config.output_uuid), None)
        if node is None:
            errors.append(f"Missing FBP Output node: {config.name}")
            continue
        beauty = next((socket for socket in node.inputs if socket.identifier == config.beauty_identifier), None)
        if config.save_beauty and (beauty is None or not beauty.is_linked):
            warnings.append(f"Beauty is enabled but not linked: {config.name}")
        add_socket = _output_add_socket(node, config)
        if add_socket is None:
            errors.append(f"Export Add input is missing: {config.name}")
        elif node.inputs[-1] != add_socket:
            errors.append(f"Export Add input is not last: {config.name}")
        elif config.auto_expand and add_socket.is_linked:
            warnings.append(f"Export needs a trailing Add sync: {config.name}")
        identifiers = [str(item.input_identifier or '') for item in config.passes if str(item.input_identifier or '')]
        if len(identifiers) != len(set(identifiers)):
            errors.append(f"Duplicate Export input identifiers: {config.name}")
        for item in config.passes:
            socket = next((candidate for candidate in node.inputs if candidate.identifier == item.input_identifier), None)
            if item.enabled and (socket is None or not socket.is_linked):
                warnings.append(f"Enabled output is not linked: {item.name}")

    if tree is None:
        errors.append("No compositor node tree")
    else:
        group_output = _active_group_output(tree)
        if group_output is None or not group_output.inputs["Image"].is_linked:
            if output_nodes:
                errors.append("Beauty is not connected to the main Group Output")
            else:
                warnings.append("Main composite Image output is not linked")
        elif output_nodes and not _upstream_contains_role(group_output.inputs["Image"], ROLE_OUTPUT):
            warnings.append("Main Beauty chain bypasses FBP Output")

    if not scene.fbp_layer_sets:
        info.append("No Layer Set nodes")
    if not scene.fbp_output_configs:
        info.append("No FBP Output nodes")
    scene.fbp_composite_validation = (
        "Ready to Render" if not errors and not warnings
        else f"{len(errors)} Errors · {len(warnings)} Warnings"
    )
    scene.fbp_composite_validation_details = "\n".join(
        [
            *(f"ERROR: {item}" for item in errors),
            *(f"WARNING: {item}" for item in warnings),
            *(f"INFO: {item}" for item in info),
        ]
    )
    return errors, warnings, info


class FBP_OT_ValidateComposite(_FBP_CompositorPreviewPoll, Operator):
    bl_idname = "fbp.validate_composite"
    bl_label = "Validate Composite"

    def execute(self, context):
        try:
            errors, warnings, _ = fbp_validate_composite(context.scene)
        except FBP_DATA_IO_ERRORS as exc:
            _set_compositor_runtime_status(
                context.scene,
                "Composite validation failed safely · no nodes were changed",
            )
            fbp_warn("Composite validation failed safely", exc)
            self.report({'ERROR'}, "Validation stopped safely; use Safe Repair after saving")
            return {'CANCELLED'}
        self.report(
            {'ERROR'} if errors else {'WARNING'} if warnings else {'INFO'},
            context.scene.fbp_composite_validation,
        )
        return {'FINISHED'}


class _FBPCompositorSafeRepairRollback(RuntimeError):
    pass


def _fbp_clone_safe_repair_artist_groups(root, *, collector=None, max_groups=128, max_depth=8):
    """Deep-copy artist group trees referenced by a rollback root.

    ``NodeTree.copy()`` keeps nested group references shared. A Safe Repair
    rollback would therefore be unable to restore an accidental edit inside an
    artist group. Clone those trees recursively while preserving shared-group
    identity inside the backup graph.
    """
    if root is None:
        return ()
    clones = collector if collector is not None else []
    by_pointer = {}

    def clone_tree(original, depth):
        if original is None:
            return None
        try:
            pointer = int(original.as_pointer())
        except FBP_DATA_ERRORS as exc:
            raise RuntimeError("Artist group tree became unavailable during rollback backup") from exc
        existing = by_pointer.get(pointer)
        if existing is not None:
            return existing
        if depth > int(max_depth) or len(clones) >= int(max_groups):
            raise RuntimeError("Artist compositor group backup exceeded the safe recursion limit")
        duplicate = original.copy()
        duplicate.name = f"{getattr(original, 'name', 'Artist Group')} — Safe Repair Backup"
        duplicate["fbp_safe_repair_nested_backup"] = True
        by_pointer[pointer] = duplicate
        clones.append(duplicate)
        for node in tuple(getattr(duplicate, "nodes", ()) or ()):
            try:
                nested = getattr(node, "node_tree", None)
                if nested is not None:
                    node.node_tree = clone_tree(nested, depth + 1)
            except FBP_DATA_ERRORS as exc:
                raise RuntimeError("Could not clone a nested artist compositor group") from exc
        return duplicate

    for node in tuple(getattr(root, "nodes", ()) or ()):
        try:
            if bool(node.get("fbp_owned", False)) or _node_role_without_idprops(node):
                continue
            nested = getattr(node, "node_tree", None)
            if nested is not None:
                node.node_tree = clone_tree(nested, 1)
        except FBP_DATA_ERRORS as exc:
            raise RuntimeError("Could not inspect artist compositor groups for rollback") from exc
    return tuple(clones)


def _fbp_remove_orphan_safe_repair_groups(groups):
    pending = [group for group in tuple(groups or ()) if group is not None]
    removed = 0
    # Parent backups may own child backups. Repeated passes remove parents first
    # and then any children whose user count dropped to zero.
    for _pass in range(len(pending) + 1):
        changed = False
        for group in tuple(pending):
            try:
                if int(getattr(group, "users", 0) or 0) != 0:
                    continue
                bpy.data.node_groups.remove(group)
                pending.remove(group)
                removed += 1
                changed = True
            except FBP_DATA_ERRORS:
                pending.remove(group)
        if not changed:
            break
    return removed


def _fbp_safe_repair_backup(scene):
    """Copy the current root before Safe Repair mutates any compositor data."""
    if scene is None:
        return None
    # A duplicated Scene must not share the root while a transactional repair is
    # running, otherwise rollback of one Scene could leave the other modified.
    fbp_ensure_scene_copy_independence(scene)
    root = _root_tree(scene)
    backup = None
    nested_backups = []
    try:
        backup = root.copy()
        backup.name = f"{root.name} — Safe Repair Backup"
        backup["fbp_safe_repair_backup"] = True
        _fbp_clone_safe_repair_artist_groups(backup, collector=nested_backups)
        nested_backups = tuple(nested_backups)
    except Exception:
        if backup is not None:
            try:
                if int(getattr(backup, "users", 0) or 0) == 0:
                    bpy.data.node_groups.remove(backup)
            except FBP_DATA_ERRORS:
                pass
        _fbp_remove_orphan_safe_repair_groups(nested_backups)
        raise
    render = getattr(scene, "render", None)
    return {
        "root": root,
        "backup": backup,
        "nested_backups": nested_backups,
        "root_name": str(getattr(root, "name", "") or "FBP Compositor"),
        "use_compositing": bool(getattr(render, "use_compositing", False)) if render is not None else False,
    }


def _fbp_safe_repair_restore(scene, state):
    if scene is None or not state:
        return False
    backup = state.get("backup")
    failed_root = fbp_scene_compositor_tree(scene)
    if backup is None:
        return False
    render = getattr(scene, "render", None)
    try:
        fbp_set_scene_compositor_tree(scene, backup)
        if render is not None:
            render.use_compositing = bool(state.get("use_compositing", False))
        if failed_root is not None and failed_root is not backup and int(getattr(failed_root, "users", 0) or 0) == 0:
            try:
                bpy.data.node_groups.remove(failed_root)
            except FBP_DATA_ERRORS:
                pass
        try:
            backup.name = str(state.get("root_name", backup.name) or backup.name)
            if "fbp_safe_repair_backup" in backup:
                del backup["fbp_safe_repair_backup"]
            for nested in tuple(state.get("nested_backups", ()) or ()):
                if nested is not None and "fbp_safe_repair_nested_backup" in nested:
                    del nested["fbp_safe_repair_nested_backup"]
        except FBP_DATA_ERRORS:
            pass
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_safe_repair_discard(state):
    backup = state.get("backup") if state else None
    nested_backups = tuple(state.get("nested_backups", ()) or ()) if state else ()
    if backup is not None:
        try:
            if int(getattr(backup, "users", 0) or 0) == 0:
                bpy.data.node_groups.remove(backup)
        except FBP_DATA_ERRORS:
            pass
    _fbp_remove_orphan_safe_repair_groups(nested_backups)


class FBP_OT_RepairCompositeSafe(_FBP_CompositorPreviewPoll, Operator):
    bl_idname = "fbp.repair_composite_safe"
    bl_label = "Safe Repair Composite"
    bl_description = "Repair IDs, safe missing rows, technical nodes and an unlinked main output without replacing artist links"
    bl_options = {'UNDO'}

    def execute(self, context):
        scene = getattr(context, "scene", None)
        artist_graph_before = fbp_compositor_artist_graph_snapshot(scene)
        if not bool(artist_graph_before.get("complete", False)):
            self.report({"ERROR"}, "Safe Repair cancelled: artist compositor graph could not be read completely")
            return {"CANCELLED"}
        try:
            backup_state = _fbp_safe_repair_backup(scene)
        except Exception as exc:
            fbp_warn("Could not create the Safe Repair rollback copy", exc)
            self.report({'ERROR'}, "Safe Repair cancelled before changing the compositor")
            return {'CANCELLED'}
        try:
            result = self._execute_safe(context, artist_graph_before=artist_graph_before)
        except Exception as exc:
            restored = _fbp_safe_repair_restore(scene, backup_state)
            _set_compositor_runtime_status(
                scene,
                "Safe Repair rolled back" if restored else "Safe Repair stopped · use Undo",
            )
            fbp_warn("Safe compositor repair rolled back", exc)
            self.report(
                {'ERROR'},
                "Safe Repair detected an unsafe change and restored the previous compositor"
                if restored else "Safe Repair stopped; use Undo before continuing",
            )
            return {'CANCELLED'}
        _fbp_safe_repair_discard(backup_state)
        return result

    def _execute_safe(self, context, *, artist_graph_before):
        scene = context.scene
        tree = _root_tree(scene)
        fbp_sync_layer_set_nodes(scene, tree, sync_file_outputs=False)
        repaired_ids = sum((
            _remove_duplicate_state_items(scene.fbp_compositor_sources, "source_uuid"),
            _remove_duplicate_state_items(scene.fbp_layer_sets, "set_uuid"),
            _remove_duplicate_state_items(scene.fbp_output_configs, "output_uuid"),
            _remove_duplicate_state_items(scene.fbp_over_stacks, "stack_uuid"),
        ))
        fbp_refresh_source_registry(scene)
        removed = 0
        for layer_set in scene.fbp_layer_sets:
            _normalize_layer_set_contract(layer_set)
            _sync_rows(scene, layer_set)
            for index in reversed(range(len(layer_set.rows))):
                row = layer_set.rows[index]
                if row.missing and not row.pinned and not _row_socket_linked(scene, layer_set, row):
                    layer_set.rows.remove(index)
                    removed += 1

        used_pass_ids = set()
        for config in scene.fbp_output_configs:
            _repair_output_pass_ids(config, used_pass_ids)
            used_aliases = []
            used_exr_names = []
            used_destinations = set()
            for index, item in enumerate(config.passes, 1):
                item.name = str(item.name or f"Pass {index}")
                item.alias = _unique_dynamic_title(
                    str(item.alias or item.name),
                    used_aliases,
                    f"Pass {index}",
                )
                used_aliases.append(item.alias)
                item.subfolder = os.path.join(*(
                    safe_path_component(part, "Layer", 63)
                    for part in split_path_components(item.subfolder or "Layers")
                    if str(part or "").strip() not in {"", ".", ".."}
                )) or "Layers"
                item.prefix = safe_path_component(item.prefix or item.alias or item.name, f"pass_{index}", 63)
                destination = normalized_destination(item.subfolder, item.prefix)
                if destination in used_destinations:
                    item.prefix = _unique_dynamic_title(
                        item.prefix,
                        [value.rsplit('/', 1)[-1] for value in used_destinations],
                        f"pass_{index}",
                    )
                    destination = normalized_destination(item.subfolder, item.prefix)
                used_destinations.add(destination)
                item.exr_pass_name = _unique_dynamic_title(
                    safe_path_component(item.exr_pass_name or item.alias or item.name, f"Pass {index}", 63),
                    used_exr_names,
                    f"Pass {index}",
                )
                used_exr_names.append(item.exr_pass_name)

        stack_nodes = {
            str(node.get('fbp_uuid', '') or '')
            for node in tuple(getattr(tree, 'nodes', ()) or ()) if _node_role_without_idprops(node) == ROLE_STACK
        }
        for config in scene.fbp_over_stacks:
            repaired_ids += _repair_stack_row_ids(config)
        for index in reversed(range(len(scene.fbp_over_stacks))):
            config = scene.fbp_over_stacks[index]
            if config.stack_uuid not in stack_nodes and not config.is_default_pipeline:
                scene.fbp_over_stacks.remove(index)
                removed += 1

        if bool(getattr(scene, 'fbp_compositor_enabled', False)):
            try:
                call_service(
                    "compositor.sync",
                    scene,
                    context=context,
                    native_group=True,
                )
                tree = _root_tree(scene)
            except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
                fbp_warn("Clean compositor pipeline repair failed", exc)
        fbp_sync_layer_set_nodes(scene, tree, sync_file_outputs=True)
        group_output = _active_group_output(tree)
        output_nodes = [node for node in tuple(getattr(tree, "nodes", ()) or ()) if _node_role_without_idprops(node) == ROLE_OUTPUT]
        reconnected = False
        if group_output is not None and not group_output.inputs["Image"].is_linked:
            source = None
            if len(output_nodes) == 1 and output_nodes[0].outputs.get("Image") is not None:
                source = output_nodes[0].outputs["Image"]
            else:
                effects = next((node for node in tuple(getattr(tree, 'nodes', ()) or ()) if _node_role_without_idprops(node) == 'effects_stage'), None)
                source = effects.outputs.get('Image') if effects is not None else None
            if source is not None:
                tree.links.new(source, group_output.inputs["Image"])
                reconnected = True
        artist_graph_after = fbp_compositor_artist_graph_snapshot(scene)
        if not bool(artist_graph_after.get("complete", False)):
            raise _FBPCompositorSafeRepairRollback(
                "Artist compositor graph became unreadable during Safe Repair"
            )
        artist_graph_changed = artist_graph_before != artist_graph_after
        changed_artist_nodes = len(
            set(artist_graph_before.get("nodes", ()))
            ^ set(artist_graph_after.get("nodes", ()))
        )
        changed_artist_links = len(
            set(artist_graph_before.get("links", ()))
            ^ set(artist_graph_after.get("links", ()))
        )
        errors, warnings, _ = fbp_validate_composite(scene)
        if artist_graph_changed:
            raise _FBPCompositorSafeRepairRollback(
                f"Artist compositor graph changed: {changed_artist_nodes} node(s), "
                f"{changed_artist_links} link(s)"
            )
        self.report(
            {'ERROR'} if errors else {'WARNING'} if warnings else {'INFO'},
            f"Safe repair: {repaired_ids} state IDs · {removed} missing rows · main output {'reconnected' if reconnected else 'unchanged'}",
        )
        return {'FINISHED'}
