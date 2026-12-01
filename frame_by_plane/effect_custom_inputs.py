"""Custom effect socket discovery and input syncing.

Moved out of :mod:`geometry_nodes`, which re-exports every name defined here, so
``geometry_nodes.<name>`` keeps working for callers and tests. Helpers this
module still needs from :mod:`geometry_nodes` are imported from it; that module
imports this one after defining them.
"""

import bpy
import json
import time

from .custom_effects import find_custom_effect_group
from .effect_modifier_inputs import (
    _fbp_effect_values_equal,
    _fbp_modifier_input_get,
    _fbp_modifier_input_has,
    _fbp_modifier_input_set,
    _fbp_node_group_cache_key,
)
from .effect_schema import effect_instance_id
from .effects_registry import fbp_effect_definition
from .runtime import FBP_DATA_ERRORS, fbp_find_id_by_runtime_key, fbp_obj_runtime_key

from .geometry_nodes import (  # defined before geometry_nodes imports this module
    _FBP_CUSTOM_GEOMETRY_INIT_PENDING,
    _FBP_CUSTOM_GEOMETRY_SOCKET_CACHE,
    _FBP_CUSTOM_SHADER_SOCKET_CACHE,
    _FBP_CUSTOM_SHADER_SYNC_CACHE_SECONDS,
    _FBP_CUSTOM_SHADER_SYNC_PENDING,
    _FBP_CUSTOM_SHADER_SYNC_STATE_CACHE,
    _FBP_CUSTOM_SOCKET_CACHE_SECONDS,
    _fbp_geometry_modifier_instance_id,
    fbp_find_effect_modifier,
)


def _fbp_custom_effect_reserved_socket_names(definition):
    return {
        str(definition.get(key, "") or "")
        for key in (
            "input_socket", "output_socket", "alpha_input_socket",
            "alpha_output_socket", "mask_output_socket", "uv_input_socket",
        )
        if str(definition.get(key, "") or "")
    }


def _fbp_runtime_rna_key(value):
    if value is None:
        return (0, "")
    try:
        return (
            int(fbp_obj_runtime_key(value) or 0),
            str(getattr(value, "name_full", getattr(value, "name", "")) or ""),
        )
    except FBP_DATA_ERRORS:
        return (0, "")


def _fbp_cache_custom_socket_descriptors(cache, key, value):
    if not key or not key[0]:
        return value
    if len(cache) >= 512 and key not in cache:
        for stale_key in tuple(cache)[:128]:
            cache.pop(stale_key, None)
    cache[key] = (time.monotonic(), value)
    return value


def _fbp_custom_geometry_value_sockets(node_group):
    """Return plain descriptors for editable custom Geometry Nodes inputs.

    The cache intentionally stores no RNA objects. Undo and file loading can
    replace every interface socket while a sidebar redraw is still queued.
    """
    from .effect_operators import _fbp_serialize_value
    interface = getattr(node_group, "interface", None) if node_group else None
    if interface is None:
        return []
    try:
        items = interface.items_tree
        item_count = len(items)
    except FBP_DATA_ERRORS:
        return []
    base_key = _fbp_node_group_cache_key(node_group)
    key = (base_key[0], base_key[1], item_count) if base_key else (0, "", item_count)
    cached = _FBP_CUSTOM_GEOMETRY_SOCKET_CACHE.get(key)
    if cached and time.monotonic() - float(cached[0]) <= _FBP_CUSTOM_SOCKET_CACHE_SECONDS:
        return cached[1]

    result = []
    for item in items:
        try:
            if getattr(item, "item_type", "") != "SOCKET":
                continue
            if getattr(item, "in_out", "") != "INPUT":
                continue
            if bool(getattr(item, "hide_in_modifier", False)):
                continue
            socket_type = str(
                getattr(item, "socket_type", "")
                or getattr(item, "bl_socket_idname", "")
                or ""
            )
            if socket_type in {"NodeSocketGeometry", "NodeSocketShader", "NodeSocketVirtual"}:
                continue
            name = str(getattr(item, "name", "") or "")
            identifier = str(getattr(item, "identifier", "") or "")
            if not name or not identifier:
                continue
            default_value = _fbp_serialize_value(getattr(item, "default_value", None))
            result.append((name, identifier, default_value))
        except FBP_DATA_ERRORS:
            continue
    return _fbp_cache_custom_socket_descriptors(
        _FBP_CUSTOM_GEOMETRY_SOCKET_CACHE, key, result
    )


def _fbp_custom_shader_socket_descriptors(node, definition):
    """Return cached plain descriptors for editable custom shader inputs."""
    reserved = _fbp_custom_effect_reserved_socket_names(definition)
    try:
        input_count = len(node.inputs)
    except FBP_DATA_ERRORS:
        return []
    node_key = _fbp_runtime_rna_key(node)
    group_key = _fbp_node_group_cache_key(getattr(node, "node_tree", None))
    key = (
        node_key[0], node_key[1],
        group_key[0] if group_key else 0,
        group_key[1] if group_key else "",
        input_count,
        tuple(sorted(reserved)),
    )
    cached = _FBP_CUSTOM_SHADER_SOCKET_CACHE.get(key)
    if cached and time.monotonic() - float(cached[0]) <= _FBP_CUSTOM_SOCKET_CACHE_SECONDS:
        return cached[1]

    result = []
    for socket in getattr(node, "inputs", ()):
        try:
            name = str(getattr(socket, "name", "") or "")
            identifier = str(getattr(socket, "identifier", "") or name)
            if not name or name in reserved:
                continue
            if bool(getattr(socket, "hide_value", False)):
                continue
            if not bool(getattr(socket, "enabled", True)):
                continue
            if bool(getattr(socket, "is_linked", False)):
                continue
            if not hasattr(socket, "default_value"):
                continue
            result.append((name, identifier))
        except FBP_DATA_ERRORS:
            continue
    return _fbp_cache_custom_socket_descriptors(
        _FBP_CUSTOM_SHADER_SOCKET_CACHE, key, result
    )


def _fbp_custom_shader_value_sockets(node, definition):
    """Resolve fresh shader socket RNA from cached string descriptors."""
    descriptors = _fbp_custom_shader_socket_descriptors(node, definition)
    if not descriptors:
        return []
    live = {}
    try:
        for socket in node.inputs:
            identifier = str(getattr(socket, "identifier", "") or getattr(socket, "name", "") or "")
            if identifier:
                live[identifier] = socket
    except FBP_DATA_ERRORS:
        return []
    return [
        (name, identifier, live[identifier])
        for name, identifier in descriptors
        if identifier in live
    ]


def _fbp_capture_custom_effect_inputs(rig, effect_id):
    from .effect_operators import _fbp_deserialize_value, _fbp_serialize_value
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    definition = fbp_effect_definition(effect_id)
    if not bool(definition.get("custom", False)):
        return {}
    if definition.get("kind") == "GEOMETRY":
        modifier = fbp_find_effect_modifier(rig, effect_id)
        node_group = getattr(modifier, "node_group", None) if modifier else None
        if not modifier or not node_group:
            return {}
        values = {}
        for _name, identifier, default_serialized in _fbp_custom_geometry_value_sockets(node_group):
            try:
                default = _fbp_deserialize_value(default_serialized)
                values[identifier] = _fbp_serialize_value(
                    _fbp_modifier_input_get(modifier, identifier, default)
                )
            except FBP_DATA_ERRORS:
                continue
        return {"kind": "GEOMETRY", "values": values}

    nodes = _fbp_find_shader_effect_nodes_for_rig(rig, effect_id)
    node = nodes[0] if nodes else None
    if node is None:
        return {}
    values = {}
    for _name, identifier, socket in _fbp_custom_shader_value_sockets(
        node, definition
    ):
        try:
            values[identifier] = _fbp_serialize_value(socket.default_value)
        except FBP_DATA_ERRORS:
            continue
    return {"kind": "SHADER", "values": values}


def _fbp_custom_shader_nodes_need_sync(nodes, definition, master_state=None):
    """Return whether material instances differ from the master group node."""
    from .effect_operators import _fbp_deserialize_value, _fbp_serialize_value
    nodes = list(nodes or ())
    if len(nodes) < 2:
        return False
    values = dict((master_state or {}).get("values", {}) or {})
    if not values:
        for _name, identifier, socket in _fbp_custom_shader_value_sockets(
            nodes[0], definition
        ):
            try:
                values[identifier] = _fbp_serialize_value(socket.default_value)
            except FBP_DATA_ERRORS:
                continue
    if not values:
        return False
    for node in nodes[1:]:
        sockets = {
            identifier: socket
            for _name, identifier, socket
            in _fbp_custom_shader_value_sockets(node, definition)
        }
        for identifier, serialized in values.items():
            socket = sockets.get(identifier)
            if socket is None:
                continue
            value = _fbp_deserialize_value(serialized)
            if isinstance(value, list):
                value = tuple(value)
            try:
                if not _fbp_effect_values_equal(socket.default_value, value):
                    return True
            except FBP_DATA_ERRORS:
                continue
    return False


def _fbp_custom_shader_topology_signature(nodes):
    return tuple(_fbp_runtime_rna_key(node) for node in tuple(nodes or ()))


def _fbp_json_state_signature(state):
    try:
        return json.dumps(state or {}, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return repr(state or {})


def _fbp_schedule_custom_shader_sync(rig, effect_id, nodes, definition):
    """Defer multi-material value propagation outside UI drawing.

    The master socket state is captured once per draw. A short-lived validated
    state cache avoids rescanning every secondary material while no value or
    node topology changed.
    """
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    nodes = list(nodes or ())
    state = _fbp_capture_custom_effect_inputs(rig, effect_id)
    if not state:
        return False
    rig_key = fbp_obj_runtime_key(rig)
    if rig_key is None:
        return False
    key = (rig_key, str(effect_id or ""))
    topology = _fbp_custom_shader_topology_signature(nodes)
    state_signature = _fbp_json_state_signature(state)
    cached = _FBP_CUSTOM_SHADER_SYNC_STATE_CACHE.get(key)
    if (
        cached
        and cached[0] == topology
        and cached[1] == state_signature
        and time.monotonic() - float(cached[2]) <= _FBP_CUSTOM_SHADER_SYNC_CACHE_SECONDS
    ):
        return False
    if not _fbp_custom_shader_nodes_need_sync(
        nodes, definition, master_state=state
    ):
        _FBP_CUSTOM_SHADER_SYNC_STATE_CACHE[key] = (
            topology, state_signature, time.monotonic()
        )
        return False

    rig_name = str(getattr(rig, "name", "") or "")
    try:
        expected_instance = str(effect_instance_id(nodes[0]) or "") if nodes else ""
    except FBP_DATA_ERRORS:
        expected_instance = ""
    if not expected_instance:
        return False
    _FBP_CUSTOM_SHADER_SYNC_PENDING[key] = (
        rig_name, expected_instance, state, topology, state_signature
    )

    def _sync_latest():
        payload = _FBP_CUSTOM_SHADER_SYNC_PENDING.pop(key, None)
        if not payload:
            return None
        (
            stored_name, stored_instance, latest_state,
            _stored_topology, latest_signature,
        ) = payload
        target_rig = fbp_find_id_by_runtime_key(
            bpy.data.objects, rig_key, stored_name
        )
        if target_rig is not None:
            current_nodes = _fbp_find_shader_effect_nodes_for_rig(target_rig, effect_id)
            try:
                current_instance = (
                    str(effect_instance_id(current_nodes[0]) or "")
                    if current_nodes else ""
                )
            except FBP_DATA_ERRORS:
                current_instance = ""
            if current_instance == stored_instance:
                _fbp_apply_custom_effect_inputs(
                    target_rig, effect_id, latest_state
                )
                _FBP_CUSTOM_SHADER_SYNC_STATE_CACHE[key] = (
                    _fbp_custom_shader_topology_signature(current_nodes),
                    latest_signature,
                    time.monotonic(),
                )
        return None

    try:
        from .safe_tasks import schedule_once
        return schedule_once(
            f"fbp_custom_shader_sync:{key[0]}:{key[1]}",
            _sync_latest,
            first_interval=0.03,
        )
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        _FBP_CUSTOM_SHADER_SYNC_PENDING.pop(key, None)
        return False


def _fbp_apply_custom_effect_inputs(rig, effect_id, state):
    from .effect_operators import _fbp_deserialize_value
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    definition = fbp_effect_definition(effect_id)
    values = dict((state or {}).get("values", {}) or {})
    if not bool(definition.get("custom", False)) or not values:
        return False
    changed = False
    if definition.get("kind") == "GEOMETRY":
        modifier = fbp_find_effect_modifier(rig, effect_id)
        node_group = getattr(modifier, "node_group", None) if modifier else None
        if not modifier or not node_group:
            return False
        by_identifier = {
            identifier
            for _name, identifier, _default
            in _fbp_custom_geometry_value_sockets(node_group)
        }
        for identifier, serialized in values.items():
            if identifier not in by_identifier:
                continue
            value = _fbp_deserialize_value(serialized)
            try:
                changed = _fbp_modifier_input_set(
                    modifier, identifier, value
                ) or changed
            except FBP_DATA_ERRORS:
                continue
        return changed

    for node in _fbp_find_shader_effect_nodes_for_rig(rig, effect_id):
        sockets = {
            identifier: socket
            for _name, identifier, socket
            in _fbp_custom_shader_value_sockets(node, definition)
        }
        for identifier, serialized in values.items():
            socket = sockets.get(identifier)
            if socket is None:
                continue
            value = _fbp_deserialize_value(serialized)
            try:
                if isinstance(value, list):
                    value = tuple(value)
                if _fbp_effect_values_equal(socket.default_value, value):
                    continue
                socket.default_value = value
                changed = True
            except FBP_DATA_ERRORS:
                continue
    return changed


def _fbp_reset_custom_effect_inputs(rig, effect_id):
    from .effect_operators import _fbp_deserialize_value
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    definition = fbp_effect_definition(effect_id)
    group = find_custom_effect_group(effect_id)
    if not bool(definition.get("custom", False)) or group is None:
        return False
    changed = False
    if definition.get("kind") == "GEOMETRY":
        modifier = fbp_find_effect_modifier(rig, effect_id)
        if modifier is None:
            return False
        for _name, identifier, default_serialized in _fbp_custom_geometry_value_sockets(group):
            try:
                value = _fbp_deserialize_value(default_serialized)
                if value is None or _fbp_effect_values_equal(
                    _fbp_modifier_input_get(modifier, identifier), value
                ):
                    continue
                changed = _fbp_modifier_input_set(
                    modifier, identifier, value
                ) or changed
            except FBP_DATA_ERRORS:
                continue
        return changed

    defaults = {
        str(getattr(item, "identifier", "") or getattr(item, "name", "") or ""):
            getattr(item, "default_value", None)
        for item in getattr(getattr(group, "interface", None), "items_tree", ())
        if getattr(item, "item_type", "") == "SOCKET"
        and getattr(item, "in_out", "") == "INPUT"
        and hasattr(item, "default_value")
    }
    for node in _fbp_find_shader_effect_nodes_for_rig(rig, effect_id):
        for _name, identifier, socket in _fbp_custom_shader_value_sockets(
            node, definition
        ):
            if identifier not in defaults or defaults[identifier] is None:
                continue
            value = defaults[identifier]
            try:
                if _fbp_effect_values_equal(socket.default_value, value):
                    continue
                socket.default_value = value
                changed = True
            except FBP_DATA_ERRORS:
                continue
    return changed


def _fbp_custom_geometry_missing_defaults(modifier, node_group):
    """Return serializable defaults that are not initialized on the modifier."""
    if not modifier or not node_group:
        return {}
    missing = {}
    for _name, identifier, default_serialized in _fbp_custom_geometry_value_sockets(node_group):
        try:
            if _fbp_modifier_input_has(modifier, identifier):
                continue
            if default_serialized is not None:
                missing[identifier] = default_serialized
        except FBP_DATA_ERRORS:
            continue
    return missing


def _fbp_initialize_custom_geometry_inputs(modifier, node_group):
    """Initialize missing custom GN inputs from their interface defaults.

    Call this only from operators, deferred safe tasks or other mutation-safe
    paths. UI draw callbacks must remain read-only.
    """
    from .effect_operators import _fbp_deserialize_value
    changed = False
    for identifier, serialized in _fbp_custom_geometry_missing_defaults(
        modifier, node_group
    ).items():
        try:
            changed = _fbp_modifier_input_set(
                modifier, identifier, _fbp_deserialize_value(serialized)
            ) or changed
        except FBP_DATA_ERRORS:
            continue
    return changed


def _fbp_schedule_custom_geometry_init(rig, effect_id, modifier, node_group):
    """Repair newly exposed GN sockets outside panel drawing and Undo teardown."""
    from .effect_operators import _fbp_deserialize_value
    defaults = _fbp_custom_geometry_missing_defaults(modifier, node_group)
    if not defaults:
        return False
    rig_key = fbp_obj_runtime_key(rig)
    if rig_key is None:
        return False
    rig_name = str(getattr(rig, "name", "") or "")
    try:
        expected_instance = _fbp_geometry_modifier_instance_id(
            rig, modifier, effect_id, ensure=False
        )
    except FBP_DATA_ERRORS:
        expected_instance = ""
    if not expected_instance:
        return False
    key = (rig_key, str(effect_id or ""))
    _FBP_CUSTOM_GEOMETRY_INIT_PENDING[key] = (
        rig_name, expected_instance, defaults
    )

    def _initialize_latest():
        payload = _FBP_CUSTOM_GEOMETRY_INIT_PENDING.pop(key, None)
        if not payload:
            return None
        stored_name, stored_instance, latest_defaults = payload
        target_rig = fbp_find_id_by_runtime_key(
            bpy.data.objects, rig_key, stored_name
        )
        target_modifier = (
            fbp_find_effect_modifier(target_rig, effect_id)
            if target_rig is not None else None
        )
        target_group = (
            getattr(target_modifier, "node_group", None)
            if target_modifier is not None else None
        )
        try:
            current_instance = _fbp_geometry_modifier_instance_id(
                target_rig, target_modifier, effect_id, ensure=False
            ) if target_modifier is not None else ""
        except FBP_DATA_ERRORS:
            current_instance = ""
        if (
            target_modifier is not None
            and target_group is not None
            and current_instance == stored_instance
        ):
            for identifier, serialized in latest_defaults.items():
                try:
                    if not _fbp_modifier_input_has(target_modifier, identifier):
                        _fbp_modifier_input_set(
                            target_modifier,
                            identifier,
                            _fbp_deserialize_value(serialized),
                        )
                except FBP_DATA_ERRORS:
                    continue
            try:
                from .core import fbp_tag_view3d_ui_redraw
                fbp_tag_view3d_ui_redraw()
            except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
                pass
        return None

    try:
        from .safe_tasks import schedule_once
        return schedule_once(
            f"fbp_custom_geometry_init:{key[0]}:{key[1]}",
            _initialize_latest,
            first_interval=0.03,
        )
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        _FBP_CUSTOM_GEOMETRY_INIT_PENDING.pop(key, None)
        return False
