"""Clipping and matte sources: camera matrix drivers and source visibility.

Moved out of :mod:`geometry_nodes`, which re-exports every name defined here, so
``geometry_nodes.<name>`` keeps working for callers and tests. Helpers this
module still needs from :mod:`geometry_nodes` are imported from it; that module
imports this one after defining them.
"""

import bpy
import math
from mathutils import Euler, Matrix, Vector

from .effect_modifier_inputs import _fbp_effect_values_equal, _fbp_node_socket
from .effects_registry import FBP_EFFECT_ALPHA_MATTE, FBP_EFFECT_LUMA_MATTE
from .runtime import (
    fbp_add_transform_driver_variable as _fbp_add_clipping_transform_variable,
    FBP_DATA_ERRORS,
    fbp_obj_runtime_key,
    fbp_warn,
)

from .geometry_nodes import (  # defined before geometry_nodes imports this module
    _fbp_runtime_effect_ids,
    fbp_effect_is_active,
)


def _fbp_mask_source_image_nodes(node_group):
    """Resolve live mask image nodes on demand.

    Do not cache ``ShaderNodeTexImage`` Python objects here. A private Clipping
    Mask group may be replaced with the same node count, making a length-based
    cache return wrappers for deleted nodes and causing an access violation.
    """
    if not node_group:
        return ()
    try:
        return tuple(
            node for node in node_group.nodes
            if bool(node.get("fbp_mask_source_image_node", False))
        )
    except FBP_DATA_ERRORS:
        return ()


def _fbp_mask_source_coord_nodes(node_group):
    """Return Texture Coordinate nodes bound to a track-matte source plane."""
    if not node_group:
        return ()
    try:
        return tuple(
            node for node in node_group.nodes
            if bool(node.get("fbp_mask_source_coord_node", False))
        )
    except FBP_DATA_ERRORS:
        return ()


def _fbp_mask_camera_coord_nodes(node_group):
    """Return live Texture Coordinate nodes bound to the active camera object."""
    if not node_group:
        return ()
    try:
        return tuple(
            node for node in node_group.nodes
            if bool(node.get("fbp_mask_camera_coord_node", False))
        )
    except FBP_DATA_ERRORS:
        return ()


def _fbp_source_plane_bounds(source_rig):
    """Return source plane, cropped local bounds and matching source-image UV."""
    try:
        plane = getattr(source_rig, "fbp_plane_target", None) if source_rig else None
        if not plane:
            return None, (-1.0, 1.0, -1.0, 1.0), (0.0, 1.0, 0.0, 1.0)

        points = []
        try:
            from .builder import fbp_plane_reference_bounds
            _source_bounds, cropped_bounds, _extended_bounds, uv_bounds = (
                fbp_plane_reference_bounds(source_rig)
            )
            min_x, max_x, min_y, max_y = tuple(float(v) for v in cropped_bounds)
            uv_min_x, uv_max_x, uv_min_y, uv_max_y = tuple(float(v) for v in uv_bounds)
            if abs(max_x - min_x) >= 1.0e-8 and abs(max_y - min_y) >= 1.0e-8:
                return (
                    plane,
                    (min_x, max_x, min_y, max_y),
                    (uv_min_x, uv_max_x, uv_min_y, uv_max_y),
                )
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass

        try:
            points.extend(
                (float(point[0]), float(point[1]))
                for point in tuple(getattr(plane, "bound_box", ()) or ())
                if len(point) >= 2
            )
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            points = []
        if not points:
            mesh = getattr(plane, "data", None)
            vertices = tuple(getattr(mesh, "vertices", ()) or ()) if mesh else ()
            points = [(float(vertex.co.x), float(vertex.co.y)) for vertex in vertices]
        if not points:
            return plane, (-1.0, 1.0, -1.0, 1.0), (0.0, 1.0, 0.0, 1.0)
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        if abs(max_x - min_x) < 1.0e-8:
            min_x, max_x = -1.0, 1.0
        if abs(max_y - min_y) < 1.0e-8:
            min_y, max_y = -1.0, 1.0
        return plane, (min_x, max_x, min_y, max_y), (0.0, 1.0, 0.0, 1.0)
    except FBP_DATA_ERRORS:
        return None, (-1.0, 1.0, -1.0, 1.0), (0.0, 1.0, 0.0, 1.0)


def _fbp_clipping_camera_matrix(scene, source_plane):
    """Return camera-local -> source-plane-local affine coefficients.

    The shader intersects each camera ray with the actual source plane.  Passing
    the real transform avoids fitting errors and remains exact with parented or
    non-uniformly scaled planes. Evaluated matrices are copied immediately so no
    temporary RNA wrapper survives the synchronization call.
    """
    camera = getattr(scene, "camera", None) if scene else None
    if camera is None or source_plane is None:
        return None
    try:
        camera_matrix = camera.matrix_world.copy()
        source_matrix = source_plane.matrix_world.copy()
        try:
            depsgraph = bpy.context.evaluated_depsgraph_get()
            camera_matrix = camera.evaluated_get(depsgraph).matrix_world.copy()
            source_matrix = source_plane.evaluated_get(depsgraph).matrix_world.copy()
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
        camera_to_source = source_matrix.inverted_safe() @ camera_matrix
        coefficients = tuple(
            float(camera_to_source[row][column])
            for row in range(3)
            for column in range(4)
        )
        if not all(math.isfinite(value) for value in coefficients):
            return None
        try:
            camera_type = str(getattr(getattr(camera, "data", None), "type", "PERSP") or "PERSP").upper()
        except FBP_DATA_ERRORS:
            camera_type = "PERSP"
        # Orthographic rays are parallel to camera -Z. If that direction lies
        # in the source plane, there is no unique intersection and the shader
        # should fall back to the ordinary source-transform mode.
        if camera_type == "ORTHO" and abs(coefficients[10]) < 1.0e-8:
            return None
        return coefficients
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, ZeroDivisionError):
        return None



_FBP_CLIPPING_DRIVER_FUNCTION = "fbp_clipping_matrix_component_v1"
_FBP_CLIPPING_DRIVER_MARKER = "fbp_clip_matrix_driver"
_FBP_CLIPPING_DRIVER_SIGNATURE_KEY = "fbp_clipping_matrix_driver_signature"


def fbp_clipping_matrix_component_v1(
    row, column,
    cx, cy, cz, crx, cry, crz, csx, csy, csz,
    sx, sy, sz, srx, sry, srz, ssx, ssy, ssz,
):
    """Pure driver function for camera-local -> source-plane-local matrices.

    Only numeric transform variables are consumed. No RNA or datablock access is
    performed while Blender evaluates the driver, so camera animation cannot
    race Eevee material synchronization.
    """
    try:
        camera_matrix = Matrix.LocRotScale(
            Vector((float(cx), float(cy), float(cz))),
            Euler((float(crx), float(cry), float(crz)), "XYZ").to_quaternion(),
            Vector((
                float(csx) if abs(float(csx)) > 1.0e-12 else 1.0e-12,
                float(csy) if abs(float(csy)) > 1.0e-12 else 1.0e-12,
                float(csz) if abs(float(csz)) > 1.0e-12 else 1.0e-12,
            )),
        )
        source_matrix = Matrix.LocRotScale(
            Vector((float(sx), float(sy), float(sz))),
            Euler((float(srx), float(sry), float(srz)), "XYZ").to_quaternion(),
            Vector((
                float(ssx) if abs(float(ssx)) > 1.0e-12 else 1.0e-12,
                float(ssy) if abs(float(ssy)) > 1.0e-12 else 1.0e-12,
                float(ssz) if abs(float(ssz)) > 1.0e-12 else 1.0e-12,
            )),
        )
        matrix = source_matrix.inverted_safe() @ camera_matrix
        value = float(matrix[int(row)][int(column)])
        return value if math.isfinite(value) else 0.0
    except (IndexError, TypeError, ValueError, OverflowError):
        return 0.0


def register_clipping_matrix_driver_namespace():
    try:
        bpy.app.driver_namespace[_FBP_CLIPPING_DRIVER_FUNCTION] = (
            fbp_clipping_matrix_component_v1
        )
        return True
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def unregister_clipping_matrix_driver_namespace():
    try:
        current = bpy.app.driver_namespace.get(_FBP_CLIPPING_DRIVER_FUNCTION)
        if current is fbp_clipping_matrix_component_v1:
            bpy.app.driver_namespace.pop(_FBP_CLIPPING_DRIVER_FUNCTION, None)
        return True
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def fbp_clipping_drivers_follow_other_camera(scene):
    """Return whether a Clipping Mask driver reads a camera other than the active one.

    Append copies the source file's camera along with a clipped layer, and the
    layer's drivers keep reading that copy. This read-only scan lets load code
    request a rebind only when one is needed.
    """
    if scene is None:
        return False
    camera = getattr(scene, "camera", None)
    owners = {}
    try:
        for obj in tuple(scene.objects):
            for slot in tuple(getattr(obj, "material_slots", ()) or ()):
                tree = getattr(getattr(slot, "material", None), "node_tree", None)
                if tree is not None:
                    owners[tree.as_pointer()] = tree
    except FBP_DATA_ERRORS:
        return False
    owners = tuple(owners.values())
    for owner in owners:
        try:
            curves = tuple(
                getattr(getattr(owner, "animation_data", None), "drivers", ()) or ()
            )
        except FBP_DATA_ERRORS:
            continue
        for curve in curves:
            if not _fbp_clipping_driver_owned(curve):
                continue
            try:
                for variable in tuple(curve.driver.variables):
                    if not str(variable.name or "").startswith(_FBP_CLIPPING_DRIVER_MARKER):
                        continue
                    target = variable.targets[0].id if variable.targets else None
                    if target is not camera:
                        return True
            except FBP_DATA_ERRORS:
                continue
    return False


def _fbp_clipping_driver_curve(node_tree, data_path):
    try:
        return next(
            (
                curve for curve in tuple(
                    getattr(getattr(node_tree, "animation_data", None), "drivers", ()) or ()
                )
                if str(getattr(curve, "data_path", "") or "") == str(data_path)
            ),
            None,
        )
    except FBP_DATA_ERRORS:
        return None


def _fbp_clipping_driver_owned(curve):
    try:
        driver = getattr(curve, "driver", None)
        if driver is None:
            return False
        if str(getattr(driver, "expression", "") or "").startswith(
            f"{_FBP_CLIPPING_DRIVER_FUNCTION}("
        ):
            return True
        return any(
            str(getattr(variable, "name", "") or "").startswith(
                _FBP_CLIPPING_DRIVER_MARKER
            )
            for variable in tuple(getattr(driver, "variables", ()) or ())
        )
    except FBP_DATA_ERRORS:
        return False


def _fbp_remove_clipping_matrix_drivers(node):
    node_tree = getattr(node, "id_data", None) if node else None
    if node_tree is None:
        return False
    changed = False
    for row in range(3):
        for column in range(4):
            socket = _fbp_node_socket(
                getattr(node, "inputs", ()), f"Camera To Source M{row}{column}"
            )
            if socket is None:
                continue
            try:
                data_path = socket.path_from_id("default_value")
            except FBP_DATA_ERRORS:
                continue
            curve = _fbp_clipping_driver_curve(node_tree, data_path)
            if curve is None or not _fbp_clipping_driver_owned(curve):
                continue
            try:
                node_tree.driver_remove(data_path)
                changed = True
            except FBP_DATA_ERRORS:
                pass
    try:
        if _FBP_CLIPPING_DRIVER_SIGNATURE_KEY in node:
            del node[_FBP_CLIPPING_DRIVER_SIGNATURE_KEY]
            changed = True
    except FBP_DATA_ERRORS:
        pass
    return changed


def _fbp_clipping_matrix_driver_signature(camera, source_plane):
    def _identity(obj):
        try:
            return f"{getattr(obj, 'name_full', obj.name)}:{int(obj.as_pointer())}"
        except FBP_DATA_ERRORS:
            return ""
    return f"v1|{_identity(camera)}|{_identity(source_plane)}"


def fbp_bind_clipping_camera_matrix_drivers(node, camera, source_plane):
    """Bind Clipping Mask camera coefficients to depsgraph-native drivers."""
    if node is None or camera is None or source_plane is None:
        return False
    node_tree = getattr(node, "id_data", None)
    if node_tree is None or not register_clipping_matrix_driver_namespace():
        return False
    signature = _fbp_clipping_matrix_driver_signature(camera, source_plane)
    try:
        current_signature = str(
            node.get(_FBP_CLIPPING_DRIVER_SIGNATURE_KEY, "") or ""
        )
    except FBP_DATA_ERRORS:
        current_signature = ""
    paths = []
    complete = True
    for row in range(3):
        for column in range(4):
            socket = _fbp_node_socket(
                getattr(node, "inputs", ()), f"Camera To Source M{row}{column}"
            )
            if socket is None:
                complete = False
                continue
            try:
                data_path = socket.path_from_id("default_value")
            except FBP_DATA_ERRORS:
                complete = False
                continue
            paths.append((row, column, data_path))
            curve = _fbp_clipping_driver_curve(node_tree, data_path)
            if curve is None or not _fbp_clipping_driver_owned(curve):
                complete = False
    if current_signature == signature and complete and len(paths) == 12:
        return True

    # These sockets are private FBP implementation inputs. Replace only drivers
    # previously owned by FBP; an unexpected user driver aborts the repair.
    for _row, _column, data_path in paths:
        curve = _fbp_clipping_driver_curve(node_tree, data_path)
        if curve is not None and not _fbp_clipping_driver_owned(curve):
            return False
    _fbp_remove_clipping_matrix_drivers(node)

    specs = (
        ("cx", camera, "LOC_X"), ("cy", camera, "LOC_Y"), ("cz", camera, "LOC_Z"),
        ("crx", camera, "ROT_X"), ("cry", camera, "ROT_Y"), ("crz", camera, "ROT_Z"),
        ("csx", camera, "SCALE_X"), ("csy", camera, "SCALE_Y"), ("csz", camera, "SCALE_Z"),
        ("sx", source_plane, "LOC_X"), ("sy", source_plane, "LOC_Y"), ("sz", source_plane, "LOC_Z"),
        ("srx", source_plane, "ROT_X"), ("sry", source_plane, "ROT_Y"), ("srz", source_plane, "ROT_Z"),
        ("ssx", source_plane, "SCALE_X"), ("ssy", source_plane, "SCALE_Y"), ("ssz", source_plane, "SCALE_Z"),
    )
    created_paths = []
    try:
        for row, column, data_path in paths:
            curve = node_tree.driver_add(data_path)
            created_paths.append(data_path)
            driver = curve.driver
            driver.type = "SCRIPTED"
            while driver.variables:
                driver.variables.remove(driver.variables[0])
            for index, spec in enumerate(specs):
                name = spec[0]
                variable = _fbp_add_clipping_transform_variable(
                    driver, name, spec[1], spec[2]
                )
                if index == 0:
                    variable.name = f"{_FBP_CLIPPING_DRIVER_MARKER}_{name}"
            # Keep the marker variable usable in the expression under its
            # actual name and pass the remaining variables normally.
            expression_names = [f"{_FBP_CLIPPING_DRIVER_MARKER}_cx"] + [
                spec[0] for spec in specs[1:]
            ]
            driver.expression = (
                f"{_FBP_CLIPPING_DRIVER_FUNCTION}({row},{column},"
                + ",".join(expression_names)
                + ")"
            )
        node[_FBP_CLIPPING_DRIVER_SIGNATURE_KEY] = signature
        node_tree.update_tag()
        return True
    except FBP_DATA_ERRORS as exc:
        for data_path in created_paths:
            try:
                node_tree.driver_remove(data_path)
            except FBP_DATA_ERRORS:
                pass
        try:
            node.pop(_FBP_CLIPPING_DRIVER_SIGNATURE_KEY, None)
        except FBP_DATA_ERRORS:
            pass
        fbp_warn("Could not create native Clipping Mask camera drivers", exc)
        return False


def _fbp_camera_projection_signature(scene, source_plane, coefficients):
    camera = getattr(scene, "camera", None) if scene else None
    if camera is None or coefficients is None:
        return (None,)
    try:
        camera_data = getattr(camera, "data", None)
        return (
            fbp_obj_runtime_key(camera),
            tuple(round(float(value), 8) for row in camera.matrix_world for value in row),
            str(getattr(camera_data, "type", "") or ""),
            round(float(getattr(camera_data, "lens", 0.0)), 6),
            round(float(getattr(camera_data, "ortho_scale", 0.0)), 6),
            round(float(getattr(camera_data, "shift_x", 0.0)), 6),
            round(float(getattr(camera_data, "shift_y", 0.0)), 6),
            tuple(round(float(value), 9) for value in coefficients),
            fbp_obj_runtime_key(source_plane),
        )
    except FBP_DATA_ERRORS:
        return (None,)


def _fbp_objects_share_scene(first, second, scene=None):
    """Return whether two object datablocks are linked to the same live Scene."""
    if not first or not second:
        return False
    try:
        if scene is not None:
            return (
                scene.objects.get(first.name) is first
                and scene.objects.get(second.name) is second
            )
        first_scenes = tuple(getattr(first, "users_scene", ()) or ())
        second_scenes = tuple(getattr(second, "users_scene", ()) or ())
        if first_scenes and second_scenes:
            first_keys = {int(item.as_pointer()) for item in first_scenes}
            return any(int(item.as_pointer()) in first_keys for item in second_scenes)
    except FBP_DATA_ERRORS:
        return False
    # Temporarily unlinked objects can occur during import/Undo. Do not reject
    # them solely because Blender has not populated users_scene yet.
    return True

def _fbp_matte_visibility_request_for_source(source_rig, scene=None):
    """Return the least restrictive active display request for one matte source."""
    if not source_rig:
        return "NORMAL"
    try:
        from .layers import iter_scene_fbp_rigs
        scene = scene or getattr(bpy.context, "scene", None)
        rigs = iter_scene_fbp_rigs(scene) if scene is not None else ()
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        rigs = ()
    requests = []
    contracts = (
        (FBP_EFFECT_ALPHA_MATTE, "fbp_alpha_matte_source", "fbp_alpha_matte_source_display"),
        (FBP_EFFECT_LUMA_MATTE, "fbp_luma_matte_source", "fbp_luma_matte_source_display"),
    )
    for target in rigs or ():
        for effect_id, source_prop, display_prop in contracts:
            try:
                # The pointer is a cheap read; the effect is searched in nodes.
                if getattr(target, source_prop, None) is not source_rig:
                    continue
                if not fbp_effect_is_active(target, effect_id):
                    continue
                if not _fbp_objects_share_scene(target, source_rig, scene=scene):
                    continue
                requests.append(str(getattr(target, display_prop, "GUIDE") or "GUIDE").upper())
            except FBP_DATA_ERRORS:
                continue
    if "NORMAL" in requests:
        return "NORMAL"
    if "GUIDE" in requests:
        return "GUIDE"
    if "HIDDEN" in requests:
        return "HIDDEN"
    return "NORMAL"


def fbp_apply_matte_source_visibility(source_rig, scene=None, *, restore_normal=True, mode=None):
    """Apply Guide/Hidden display without changing the source layer's eye property."""
    if not source_rig:
        return False
    plane = getattr(source_rig, "fbp_plane_target", None)
    if not plane:
        return False
    mode = str(mode or _fbp_matte_visibility_request_for_source(source_rig, scene=scene) or "NORMAL").upper()
    if mode == "NORMAL":
        if not restore_normal:
            return False
        try:
            visible = bool(getattr(source_rig, "fbp_is_visible", True))
            viewport_hidden = not visible
            render_hidden = not visible
        except FBP_DATA_ERRORS:
            return False
    elif mode == "GUIDE":
        viewport_hidden = False
        render_hidden = True
    else:
        viewport_hidden = True
        render_hidden = True
    changed = False
    try:
        if bool(getattr(plane, "hide_viewport", False)) != viewport_hidden:
            plane.hide_viewport = viewport_hidden
            changed = True
        if bool(getattr(plane, "hide_render", False)) != render_hidden:
            plane.hide_render = render_hidden
            changed = True
    except FBP_DATA_ERRORS:
        return False
    return changed


def fbp_sync_matte_source_visibility(scene=None):
    """Reconcile source visibility in one O(layers) pass after structural changes."""
    try:
        from .layers import iter_scene_fbp_rigs
        scene = scene or getattr(bpy.context, "scene", None)
        rigs = tuple(iter_scene_fbp_rigs(scene)) if scene is not None else ()
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        rigs = ()
    priority = {"HIDDEN": 1, "GUIDE": 2, "NORMAL": 3}
    requests = {}
    contracts = (
        (FBP_EFFECT_ALPHA_MATTE, "fbp_alpha_matte_source", "fbp_alpha_matte_source_display"),
        (FBP_EFFECT_LUMA_MATTE, "fbp_luma_matte_source", "fbp_luma_matte_source_display"),
    )
    for target in rigs:
        # Resolve the complete active stack once per rig. The runtime cache is
        # authoritative after external node edits and avoids two independent
        # material traversals for Alpha and Luma Matte checks.
        active_effect_ids = set(_fbp_runtime_effect_ids(target))
        for effect_id, source_prop, display_prop in contracts:
            try:
                if effect_id not in active_effect_ids:
                    continue
                source = getattr(target, source_prop, None)
                if (
                    not source
                    or source is target
                    or not bool(getattr(source, "is_fbp_control", False))
                    or bool(getattr(source, "fbp_is_color_plane", False))
                    or not _fbp_objects_share_scene(target, source, scene=scene)
                ):
                    continue
                mode = str(getattr(target, display_prop, "GUIDE") or "GUIDE").upper()
                key = fbp_obj_runtime_key(source)
                current = requests.get(key)
                if current is None or priority.get(mode, 2) > priority.get(current[1], 2):
                    requests[key] = (source, mode)
            except FBP_DATA_ERRORS:
                continue
    changed = False
    for rig in rigs:
        key = fbp_obj_runtime_key(rig)
        requested = requests.get(key)
        mode = requested[1] if requested else "NORMAL"
        changed = fbp_apply_matte_source_visibility(
            rig, scene=scene, mode=mode
        ) or changed
    return changed


def _fbp_scene_for_mask_rig(rig):
    """Resolve the scene that owns a mask rig without assuming active context."""
    try:
        scenes = tuple(getattr(rig, "users_scene", ()) or ()) if rig else ()
        if scenes:
            active = getattr(bpy.context, "scene", None)
            if active in scenes:
                return active
            return scenes[0]
    except FBP_DATA_ERRORS:
        pass
    return getattr(bpy.context, "scene", None)


def _fbp_set_group_input_value(node, socket_name, value):
    socket = _fbp_node_socket(getattr(node, "inputs", ()), socket_name)
    if socket is None:
        return False
    try:
        current = getattr(socket, "default_value", None)
        if _fbp_effect_values_equal(current, value):
            return False
        socket.default_value = value
        return True
    except FBP_DATA_ERRORS:
        return False
