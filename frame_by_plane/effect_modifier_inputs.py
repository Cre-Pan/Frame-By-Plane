"""Node group interface lookups and Geometry Nodes modifier input helpers.

Moved out of :mod:`geometry_nodes`, which re-exports every name defined here, so
``geometry_nodes.<name>`` keeps working for callers and tests. Helpers this
module still needs from :mod:`geometry_nodes` are imported from it; that module
imports this one after defining them.
"""

import math
import time

from .effects_registry import fbp_effect_definition
from .runtime import FBP_DATA_ERRORS, fbp_obj_runtime_key, fbp_warn

from .geometry_nodes import (  # defined before geometry_nodes imports this module
    _FBP_INTERFACE_INPUT_CACHE,
    _FBP_INTERFACE_INPUT_CACHE_SECONDS,
)


def _fbp_node_group_cache_key(node_group):
    """Return a Blender 5.2 session-identity key for a node group."""
    if node_group is None:
        return None
    try:
        return (
            fbp_obj_runtime_key(node_group),
            str(getattr(node_group, "name_full", getattr(node_group, "name", "")) or ""),
        )
    except FBP_DATA_ERRORS:
        return None


def _fbp_interface_inputs(node_group):
    """Return ``display name -> identifier`` descriptors for GN inputs.

    Blender RNA wrappers become invalid when Undo or file loading replaces Main.
    Cache plain strings only; this preserves the O(1) modifier hot path without
    retaining references to NodeTreeInterfaceSocket objects across history.
    """
    interface = getattr(node_group, "interface", None) if node_group else None
    if not interface:
        return {}
    try:
        cache_key = _fbp_node_group_cache_key(node_group)
        if cache_key is None:
            return {}
        items = interface.items_tree
        signature = (len(items),)
        cached = _FBP_INTERFACE_INPUT_CACHE.get(cache_key)
        if (
            cached
            and cached[0] == signature
            and time.monotonic() - float(cached[1]) <= _FBP_INTERFACE_INPUT_CACHE_SECONDS
        ):
            return cached[2]
        result = {}
        ambiguous_names = set()
        for item in items:
            if (
                getattr(item, "item_type", "") != "SOCKET"
                or getattr(item, "in_out", "") != "INPUT"
            ):
                continue
            name = str(getattr(item, "name", "") or "")
            identifier = str(getattr(item, "identifier", "") or "")
            if not name or not identifier or name in ambiguous_names:
                continue
            previous = result.get(name)
            if previous is not None and previous != identifier:
                result.pop(name, None)
                ambiguous_names.add(name)
                continue
            result[name] = identifier
        if len(_FBP_INTERFACE_INPUT_CACHE) >= 512 and cache_key not in _FBP_INTERFACE_INPUT_CACHE:
            _FBP_INTERFACE_INPUT_CACHE.clear()
        _FBP_INTERFACE_INPUT_CACHE[cache_key] = (signature, time.monotonic(), result)
        return result
    except FBP_DATA_ERRORS:
        return {}


def _fbp_node_group_geometry_contract(node_group):
    """Return primitive geometry input/output availability for a live node group.

    This is intentionally not cached: the check runs only while an operator is
    applying a Generic Mesh effect, and retaining interface socket RNA wrappers
    across Undo, file-load or extension reload would be unsafe.
    """
    has_input = False
    has_output = False
    if node_group is None:
        return has_input, has_output
    try:
        for item in node_group.interface.items_tree:
            if getattr(item, "item_type", "") != "SOCKET":
                continue
            if str(getattr(item, "socket_type", "") or "") != "NodeSocketGeometry":
                continue
            direction = str(getattr(item, "in_out", "") or "")
            has_input = has_input or direction == "INPUT"
            has_output = has_output or direction == "OUTPUT"
            if has_input and has_output:
                break
    except FBP_DATA_ERRORS:
        return False, False
    return has_input, has_output


def _fbp_interface_input_identifier(node_group, socket_name):
    inputs = _fbp_interface_inputs(node_group)
    return str(_fbp_interface_socket_for_name(inputs, socket_name) or "")


def _fbp_interface_input(node_group, socket_name):
    """Resolve a live interface socket only for operations that need its RNA."""
    identifier = _fbp_interface_input_identifier(node_group, socket_name)
    if not identifier:
        return None
    try:
        for item in node_group.interface.items_tree:
            if (
                getattr(item, "item_type", "") == "SOCKET"
                and getattr(item, "in_out", "") == "INPUT"
                and str(getattr(item, "identifier", "") or "") == identifier
            ):
                return item
    except FBP_DATA_ERRORS:
        pass
    return None


def _fbp_node_socket(sockets, socket_name, fallback_index=None):
    # Blender nodes often expose several sockets with the same display name
    # (for example both Math operands are named ``Value``).  An explicit
    # index must therefore win over name lookup; otherwise ``sockets.get``
    # silently returns the first socket and later links replace each other.
    if fallback_index is not None:
        try:
            return sockets[fallback_index]
        except (AttributeError, IndexError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
    try:
        found = sockets.get(socket_name)
        if found is not None:
            return found
    except FBP_DATA_ERRORS:
        pass
    try:
        for item in sockets:
            if getattr(item, "name", "") == socket_name:
                return item
    except FBP_DATA_ERRORS:
        pass
    return None


def _fbp_effect_values_equal(current, value, tolerance=1e-6):
    """Compare socket values without dirtying Blender data for no-op writes."""
    if current is value:
        return True
    try:
        if isinstance(current, (int, float, bool)) and isinstance(value, (int, float, bool)):
            return abs(float(current) - float(value)) <= tolerance
    except (TypeError, ValueError, OverflowError):
        pass
    if not isinstance(current, (str, bytes)) and not isinstance(value, (str, bytes)):
        try:
            current_values = tuple(current)
            value_values = tuple(value)
            if len(current_values) == len(value_values):
                return all(
                    abs(float(a) - float(b)) <= tolerance
                    for a, b in zip(current_values, value_values, strict=True)
                )
        except (TypeError, ValueError, OverflowError):
            pass
    try:
        return bool(current == value)
    except FBP_DATA_ERRORS:
        return False


def _fbp_set_attr_if_changed(owner, attribute, value, *, tolerance=1e-6):
    """Assign one RNA property only when its effective value changed.

    Blender 5.2 material, node and modifier setters tag the owning ID for
    evaluation. Repeating an identical assignment can therefore restart Cycles
    synchronization even though the rendered result is unchanged.
    """
    if owner is None:
        return False
    try:
        if _fbp_effect_values_equal(getattr(owner, attribute), value, tolerance):
            return False
        setattr(owner, attribute, value)
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_set_socket_default_if_changed(socket, value, *, tolerance=1e-6):
    if socket is None:
        return False
    return _fbp_set_attr_if_changed(
        socket, "default_value", value, tolerance=tolerance
    )


def _fbp_set_idprop_if_changed(owner, key, value, *, tolerance=1e-6):
    if owner is None:
        return False
    try:
        current = owner.get(key, None)
        if current is not None and _fbp_effect_values_equal(current, value, tolerance):
            return False
        owner[key] = value
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_normalized_socket_label(value):
    try:
        return "".join(ch for ch in str(value or "").lower() if ch.isalnum())
    except (TypeError, ValueError):
        return ""


def _fbp_interface_socket_for_name(inputs, socket_name):
    """Resolve a Geometry Nodes modifier input socket with tolerant aliases.

    Bundled and user-saved node groups occasionally rename public sockets from
    labels like "Base Seed" to "Seed". Exact lookup remains the fast path,
    but this fallback prevents UI sliders from becoming visually dead after a
    node-group contract rename.
    """
    name = str(socket_name or "")
    if not inputs:
        return None
    exact = inputs.get(name)
    if exact is not None:
        return exact
    aliases = []
    stripped = name.strip()
    if stripped.lower().startswith("base "):
        aliases.append(stripped[5:].strip())
    elif stripped.lower() == "seed":
        # Saved 7.1 files may still expose the former Felt Fuzz label.
        aliases.append("Base Seed")
    if stripped.lower().endswith(" seed"):
        aliases.append("Seed")
    if stripped.lower() in {"base w", "animate w"}:
        aliases.append("W")
    for alias in aliases:
        found = inputs.get(alias)
        if found is not None:
            return found
    target_norms = [_fbp_normalized_socket_label(name)] + [
        _fbp_normalized_socket_label(alias) for alias in aliases
    ]
    normalized_matches = set()
    for item_name, item in inputs.items():
        item_norm = _fbp_normalized_socket_label(item_name)
        if item_norm and item_norm in target_norms:
            normalized_matches.add(item)
    return next(iter(normalized_matches)) if len(normalized_matches) == 1 else None


def _fbp_set_modifier_input(modifier, node_group, socket_name, value, interface_inputs=None):
    inputs = (
        interface_inputs
        if interface_inputs is not None
        else _fbp_interface_inputs(node_group)
    )
    identifier = str(_fbp_interface_socket_for_name(inputs, socket_name) or "")
    if not identifier:
        return False
    try:
        return _fbp_modifier_input_set(modifier, identifier, value)
    except FBP_DATA_ERRORS as exc:
        fbp_warn(f"Could not set effect input {socket_name}", exc)
        return False


def _fbp_modifier_input_handle(modifier, identifier):
    """Return the 5.2 dynamic RNA object for one GN interface input."""
    if not modifier or not identifier:
        return None
    try:
        inputs = getattr(getattr(modifier, "properties", None), "inputs", None)
        return getattr(inputs, str(identifier), None) if inputs is not None else None
    except FBP_DATA_ERRORS:
        return None


def _fbp_modifier_input_has(modifier, identifier):
    return _fbp_modifier_input_handle(modifier, identifier) is not None


def _fbp_modifier_input_is_visible(modifier, identifier):
    """Return visibility of a Blender 5.2 generated GN input when exposed.

    ``NodesModifier.is_input_visible`` is not part of Blender 5.2. The input
    itself is generated under ``modifier.properties.inputs``. Some generated
    PropertyGroup builds expose ``is_property_hidden``; otherwise presence is
    the only stable non-destructive signal.
    """
    handle = _fbp_modifier_input_handle(modifier, identifier)
    if handle is None:
        return False
    try:
        hidden = getattr(handle, "is_property_hidden", None)
        if callable(hidden):
            return not bool(hidden("value"))
    except FBP_DATA_ERRORS:
        pass
    return True


def _fbp_modifier_input_is_used(modifier, identifier):
    """Blender 5.2 has no public per-input ``is_input_used`` modifier method."""
    return _fbp_modifier_input_handle(modifier, identifier) is not None

def _fbp_modifier_input_get(modifier, identifier, default=None):
    handle = _fbp_modifier_input_handle(modifier, identifier)
    if handle is not None and hasattr(handle, "value"):
        try:
            return handle.value
        except FBP_DATA_ERRORS:
            return default
    return default


def fbp_modifier_input_get(modifier, identifier, default=None):
    """Public read-only bridge for diagnostics and extension integrations."""
    return _fbp_modifier_input_get(modifier, identifier, default)


def fbp_node_group_interface_52_issues(node_group):
    """Audit the RNA identifier contract introduced for node interfaces in 5.2."""
    if node_group is None:
        return ("Missing node group",)
    issues = []
    seen = set()
    input_labels = set()
    try:
        items = node_group.interface.items_tree
    except FBP_DATA_ERRORS:
        return ("Node-group interface is unavailable",)
    for item in items:
        try:
            if getattr(item, "item_type", "") != "SOCKET":
                continue
            identifier = str(getattr(item, "identifier", "") or "")
            label = str(getattr(item, "name", "") or "<unnamed>")
            if getattr(item, "in_out", "") == "INPUT":
                if label in input_labels:
                    issues.append(
                        f"Input label '{label}' is duplicated and cannot be resolved safely"
                    )
                input_labels.add(label)
            if not identifier:
                issues.append(f"Socket '{label}' has no RNA identifier")
                continue
            if not identifier.isascii() or not identifier.isidentifier():
                issues.append(f"Socket '{label}' has invalid RNA identifier '{identifier}'")
            if identifier in seen:
                issues.append(f"Socket identifier '{identifier}' is duplicated")
            seen.add(identifier)
        except FBP_DATA_ERRORS:
            continue
    return tuple(dict.fromkeys(issues))


def fbp_geometry_modifier_52_issues(modifier, effect_id=""):
    """Return non-destructive Blender 5.2 contract issues for one GN effect."""
    if modifier is None or getattr(modifier, "type", "") != "NODES":
        return ("Geometry Nodes modifier is missing",)
    node_group = getattr(modifier, "node_group", None)
    issues = list(fbp_node_group_interface_52_issues(node_group))
    try:
        dynamic_inputs = getattr(getattr(modifier, "properties", None), "inputs", None)
    except FBP_DATA_ERRORS:
        dynamic_inputs = None
    if dynamic_inputs is None:
        issues.append("Blender 5.2 generated modifier input RNA is unavailable")
        return tuple(dict.fromkeys(issues))
    definition = fbp_effect_definition(effect_id) if effect_id else {}
    descriptors = _fbp_interface_inputs(node_group)
    public_socket_names = tuple((definition.get("property_map", {}) or {}).values())
    duplicate_names = sorted({name for name in public_socket_names if public_socket_names.count(name) > 1})
    for socket_name in duplicate_names:
        issues.append(f"Public input label '{socket_name}' is mapped by multiple properties")
    for socket_name in public_socket_names:
        identifier = str(_fbp_interface_socket_for_name(descriptors, socket_name) or "")
        if not identifier:
            issues.append(f"Public input '{socket_name}' is missing from the node group")
            continue
        handle = _fbp_modifier_input_handle(modifier, identifier)
        if handle is None:
            issues.append(f"Generated RNA input '{identifier}' is unavailable")
            continue
        try:
            value = handle.value
        except FBP_DATA_ERRORS:
            issues.append(f"Generated RNA input '{identifier}' cannot be read")
            continue
        if isinstance(value, float) and not math.isfinite(value):
            issues.append(f"Generated RNA input '{identifier}' contains a non-finite value")
    return tuple(dict.fromkeys(issues))


def fbp_geometry_modifier_52_warnings(modifier):
    """Return Blender 5.2 Geometry Nodes evaluation messages.

    ``NodesModifier.node_warnings`` is runtime evaluation output, not a stable
    node-group contract. Keep it separate from :func:`fbp_geometry_modifier_52_issues`
    so Project Health can report the native severity without suggesting a
    destructive rebuild for informational messages.
    """
    if modifier is None or getattr(modifier, "type", "") != "NODES":
        return ()
    try:
        warnings = tuple(getattr(modifier, "node_warnings", ()) or ())
    except FBP_DATA_ERRORS:
        return ()
    result = []
    seen = set()
    for warning in warnings:
        try:
            message = str(getattr(warning, "message", "") or "").strip()
            warning_type = str(getattr(warning, "type", "WARNING") or "WARNING").upper()
        except FBP_DATA_ERRORS:
            continue
        if not message:
            continue
        item = (warning_type, message)
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return tuple(result)


def _fbp_modifier_input_set(modifier, identifier, value):
    """Set one Geometry Nodes input through Blender 5.2 dynamic RNA."""
    handle = _fbp_modifier_input_handle(modifier, identifier)
    if handle is not None and hasattr(handle, "value"):
        current = handle.value
        if _fbp_effect_values_equal(current, value):
            return False
        handle.value = value
        from .effect_ui import _FBP_EFFECT_NATIVE_VISIBILITY_CACHE
        _FBP_EFFECT_NATIVE_VISIBILITY_CACHE.clear()
        return True
    return False


def _fbp_modifier_input_unset(modifier, identifier):
    """Blender 5.2 inputs are intrinsic RNA values and cannot be deleted."""
    del modifier, identifier
    return False
