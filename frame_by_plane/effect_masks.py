"""Mask, layer-blend and object-mask source syncing for shader effects.

Moved out of :mod:`geometry_nodes`, which re-exports every name defined here, so
``geometry_nodes.<name>`` keeps working for callers and tests. Helpers this
module still needs from :mod:`geometry_nodes` are imported from it; that module
imports this one after defining them.
"""

import bpy
import os
import time

from .effect_clipping import (
    _fbp_camera_projection_signature,
    _fbp_clipping_camera_matrix,
    _fbp_mask_camera_coord_nodes,
    _fbp_mask_source_coord_nodes,
    _fbp_mask_source_image_nodes,
    _fbp_objects_share_scene,
    _fbp_remove_clipping_matrix_drivers,
    _fbp_scene_for_mask_rig,
    _fbp_set_group_input_value,
    _fbp_source_plane_bounds,
    fbp_bind_clipping_camera_matrix_drivers,
)
from .effect_materials import _fbp_material_image_node
from .effect_modifier_inputs import (
    _fbp_effect_values_equal,
    _fbp_node_group_cache_key,
    _fbp_node_socket,
)
from .effects_registry import (
    FBP_EFFECT_ALPHA_MATTE,
    FBP_EFFECT_CIRCLE_MASK,
    FBP_EFFECT_CLIPPING_MASK,
    FBP_EFFECT_COLOR_MASK,
    fbp_effect_definition,
    FBP_EFFECT_IMPORTED_MASK,
    FBP_EFFECT_LAYER_BLEND,
    FBP_EFFECT_LUMA_MATTE,
    FBP_EFFECT_PIXELATE,
    FBP_EFFECT_SQUARE_MASK,
    FBP_EFFECT_TRIANGLE_MASK,
)
from .runtime import FBP_DATA_ERRORS, fbp_obj_runtime_key, fbp_set_rna_property_silent

from .geometry_nodes import (  # defined before geometry_nodes imports this module
    _fbp_copy_shader_image_user,
    _FBP_IMPORTED_MASK_SYNC_CACHE,
    _FBP_MASK_SOURCE_SYNC_CACHE,
    _FBP_RELATION_SYNC_PENDING,
    _fbp_sync_clipping_source_effect_inputs,
    fbp_apply_shader_effect,
    fbp_effect_is_active,
    fbp_effect_mask_raw_target_ref,
)


def _fbp_source_color_key_state(source_rig):
    """Return the source layer's Color Key as clipping-source key inputs.

    The clipping group keys the source with Chroma Key semantics: it removes
    pixels within ``tolerance +/- softness`` of the color unless inverted.
    Color Key ramps from ``tolerance`` to ``tolerance + softness`` and keeps
    the matched pixels unless inverted, so both are converted here. Returns
    ``None`` when no Layer-targeted Color Key is active.
    """
    if (
        source_rig is None
        or not fbp_effect_is_active(source_rig, FBP_EFFECT_COLOR_MASK)
        or fbp_effect_mask_raw_target_ref(source_rig, FBP_EFFECT_COLOR_MASK) not in {"", "LAYER"}
    ):
        return None
    try:
        color = tuple(float(v) for v in getattr(source_rig, "fbp_color_mask_color", (0.0, 1.0, 0.0, 1.0)))
        if len(color) == 3:
            color = (*color, 1.0)
        color = tuple(round(v, 6) for v in color[:4])
        tolerance = float(getattr(source_rig, "fbp_color_mask_tolerance", 0.12))
        softness = max(0.0, float(getattr(source_rig, "fbp_color_mask_softness", 0.08)))
        invert = bool(getattr(source_rig, "fbp_color_mask_invert", False))
        variation = float(getattr(source_rig, "fbp_color_mask_light_variation", 0.0))
    except FBP_DATA_ERRORS:
        return None
    half = softness * 0.5
    return (
        color,
        round(tolerance + half, 6),
        round(half, 6),
        0.0 if invert else 1.0,
        round(variation, 6),
    )


def _fbp_layer_blend_procedural_rgba(source_rig, scene=None):
    """Return the current flat Color Plane RGBA, or ``None`` if spatial.

    Transparent logical frames are valid sources with alpha zero. Gradient and
    Holdout frames return ``None`` because collapsing them to one color would
    make blend modes visually incorrect.
    """
    if not source_rig or not bool(getattr(source_rig, "fbp_is_color_plane", False)):
        return None
    plane = getattr(source_rig, "fbp_plane_target", None)
    mesh = getattr(plane, "data", None) if plane else None
    materials = getattr(mesh, "materials", None) if mesh else None
    if not materials or len(materials) == 0:
        return None
    try:
        from .core import fbp_sequence_index_at_frame
        from .layers import (
            fbp_procedural_kind_for_item,
            fbp_procedural_kind_from_material,
        )
        from .materials import fbp_material_color_value

        rows = getattr(source_rig, "fbp_images", ()) or ()
        if len(rows):
            scene = scene or _fbp_scene_for_mask_rig(source_rig)
            index = fbp_sequence_index_at_frame(
                source_rig, getattr(scene, "frame_current", 1) if scene else 1
            )
            if index < 0:
                return (0.0, 0.0, 0.0, 0.0)
            index = max(0, min(int(index), len(materials) - 1))
            item = rows[index] if index < len(rows) else None
            if fbp_procedural_kind_for_item(source_rig, index, "SOLID") != "SOLID":
                return None
            if item is not None and bool(getattr(item, "is_empty", False)):
                return (0.0, 0.0, 0.0, 0.0)
        else:
            index = 0
            if fbp_procedural_kind_from_material(
                materials[index],
                getattr(source_rig, "fbp_color_plane_mode", "SOLID"),
            ) != "SOLID":
                return None
        return tuple(
            float(value)
            for value in fbp_material_color_value(
                materials[index],
                tuple(getattr(source_rig, "fbp_color_plane_color", (1.0, 1.0, 1.0, 1.0))),
            )[:4]
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, IndexError):
        return None


def _fbp_sync_layer_blend_source(rig, node):
    """Bind Layer Blend through its compact image-or-RGBA v2 contract."""
    node_group = getattr(node, "node_tree", None) if node else None
    image_nodes = _fbp_mask_source_image_nodes(node_group)
    if not node_group or not image_nodes:
        return False, False
    try:
        source_rig = getattr(rig, "fbp_layer_blend_source", None)
    except FBP_DATA_ERRORS:
        source_rig = None
    if (
        source_rig is rig
        or not _fbp_objects_share_scene(rig, source_rig)
        or not bool(getattr(source_rig, "is_fbp_control", False))
    ):
        source_rig = None

    scene = _fbp_scene_for_mask_rig(rig)
    procedural_rgba = None
    source_material = None
    source_node = None
    source_image = None
    if source_rig is not None and bool(getattr(source_rig, "fbp_is_color_plane", False)):
        procedural_rgba = _fbp_layer_blend_procedural_rgba(source_rig, scene)
        try:
            source_plane = getattr(source_rig, "fbp_plane_target", None)
            source_mesh = getattr(source_plane, "data", None) if source_plane else None
            materials = getattr(source_mesh, "materials", None) if source_mesh else None
            if materials and len(materials):
                from .core import fbp_sequence_index_at_frame
                index = (
                    fbp_sequence_index_at_frame(source_rig, getattr(scene, "frame_current", 1))
                    if len(getattr(source_rig, "fbp_images", ()) or ())
                    else 0
                )
                if index >= 0:
                    source_material = materials[max(0, min(int(index), len(materials) - 1))]
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, IndexError):
            source_material = None
    elif source_rig is not None:
        try:
            from .layers import fbp_layer_has_sampleable_image
            if fbp_layer_has_sampleable_image(source_rig):
                source_material, source_node = _fbp_material_image_node(source_rig)
                source_image = getattr(source_node, "image", None) if source_node else None
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            source_material = source_node = source_image = None

    valid_source = bool(procedural_rgba is not None or source_image is not None)
    try:
        source_opacity = max(
            0.0, min(1.0, float(getattr(source_rig, "fbp_opacity", 1.0)))
        ) if source_rig is not None else 1.0
        if source_rig is not None and not bool(getattr(source_rig, "fbp_is_visible", True)):
            source_opacity = 0.0
    except FBP_DATA_ERRORS:
        source_opacity = 1.0

    desired_interpolation = "Linear"
    desired_extension = "CLIP"
    if source_node is not None:
        try:
            desired_interpolation = str(getattr(source_node, "interpolation", "Linear") or "Linear")
            desired_extension = str(getattr(source_node, "extension", "CLIP") or "CLIP").upper()
        except FBP_DATA_ERRORS:
            desired_interpolation, desired_extension = "Linear", "CLIP"
    if desired_extension not in {"REPEAT", "EXTEND", "CLIP", "MIRROR"}:
        desired_extension = "CLIP"
    rgba = tuple(procedural_rgba or (0.0, 0.0, 0.0, 0.0))
    source_user_signature = ()
    if source_node is not None:
        try:
            source_user = getattr(source_node, "image_user", None)
            source_user_signature = tuple(
                getattr(source_user, attr, None)
                for attr in (
                    "frame_duration",
                    "frame_start",
                    "frame_offset",
                    "use_cyclic",
                    "use_auto_refresh",
                )
            )
        except FBP_DATA_ERRORS:
            source_user_signature = ()
    try:
        group_key = _fbp_node_group_cache_key(node_group)
        signature = (
            "LAYER_BLEND_V2",
            fbp_obj_runtime_key(source_rig) if source_rig else None,
            fbp_obj_runtime_key(source_material) if source_material else None,
            fbp_obj_runtime_key(source_image) if source_image else None,
            source_user_signature,
            tuple(round(float(value), 7) for value in rgba),
            round(float(source_opacity), 6),
            desired_interpolation,
            desired_extension,
        )
    except FBP_DATA_ERRORS:
        group_key = None
        signature = (
            "LAYER_BLEND_V2", None, None, None, source_user_signature, rgba,
            round(float(source_opacity), 6), desired_interpolation, desired_extension,
        )
    if group_key is not None and _FBP_MASK_SOURCE_SYNC_CACHE.get(group_key) == signature:
        return valid_source, False

    changed = False
    for image_node in image_nodes:
        try:
            if getattr(image_node, "image", None) is not source_image:
                image_node.image = source_image
                changed = True
            if source_node is not None:
                changed = _fbp_copy_shader_image_user(source_node, image_node) or changed
            if image_node.interpolation != desired_interpolation:
                image_node.interpolation = desired_interpolation
                changed = True
            if image_node.extension != desired_extension:
                image_node.extension = desired_extension
                changed = True
        except FBP_DATA_ERRORS:
            continue
    changed = _fbp_set_group_input_value(node, "Source Color", rgba) or changed
    changed = _fbp_set_group_input_value(node, "Source Alpha", rgba[3]) or changed
    changed = _fbp_set_group_input_value(
        node, "Use Procedural Source", 1.0 if procedural_rgba is not None else 0.0
    ) or changed
    changed = _fbp_set_group_input_value(node, "Source Opacity", source_opacity) or changed
    changed = _fbp_set_group_input_value(
        node, "Use Source Sample", 1.0 if valid_source else 0.0
    ) or changed
    if group_key is not None:
        if len(_FBP_MASK_SOURCE_SYNC_CACHE) >= 256 and group_key not in _FBP_MASK_SOURCE_SYNC_CACHE:
            _FBP_MASK_SOURCE_SYNC_CACHE.clear()
        _FBP_MASK_SOURCE_SYNC_CACHE[group_key] = signature
    if changed:
        try:
            node_group.update_tag()
        except FBP_DATA_ERRORS:
            pass
    return valid_source, changed


def fbp_refresh_layer_blend_dependents(source_rig, scene=None):
    """Refresh only Layer Blend nodes that directly reference ``source_rig``."""
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    if source_rig is None:
        return 0
    try:
        from .layers import (
            get_primary_fbp_collection,
            iter_fbp_rigs_in_collection,
            iter_scene_fbp_rigs,
        )
        scene = scene or _fbp_scene_for_mask_rig(source_rig)
        collection = get_primary_fbp_collection(source_rig)
        candidates = (
            tuple(iter_fbp_rigs_in_collection(collection, recursive=False))
            if collection is not None
            else tuple(iter_scene_fbp_rigs(scene))
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return 0
    changed_count = 0
    for target in candidates:
        try:
            if getattr(target, "fbp_layer_blend_source", None) is not source_rig:
                continue
            for node in _fbp_find_shader_effect_nodes_for_rig(
                target, FBP_EFFECT_LAYER_BLEND
            ):
                _has_source, changed = _fbp_sync_layer_blend_source(target, node)
                changed_count += int(bool(changed))
        except FBP_DATA_ERRORS:
            continue
    return changed_count


def _fbp_sync_mask_source(rig, effect_id, node):
    """Bind a track-matte node group to another FBP layer's source media."""
    from .effect_shader_routing import _fbp_pixelate_grid
    if effect_id == FBP_EFFECT_LAYER_BLEND:
        return _fbp_sync_layer_blend_source(rig, node)
    definition = fbp_effect_definition(effect_id)
    prop_name = str(definition.get("mask_source_property", "") or "")
    node_group = getattr(node, "node_tree", None) if node else None
    image_nodes = _fbp_mask_source_image_nodes(node_group)
    coord_nodes = _fbp_mask_source_coord_nodes(node_group)
    camera_coord_nodes = _fbp_mask_camera_coord_nodes(node_group)
    if not prop_name or not image_nodes:
        return False, False
    try:
        source_rig = getattr(rig, prop_name, None)
    except FBP_DATA_ERRORS:
        source_rig = None
    luma_external = False
    external_path = ""
    external_image = None
    if effect_id == FBP_EFFECT_LUMA_MATTE:
        try:
            luma_external = str(getattr(rig, "fbp_luma_matte_source_type", "FBP_SEQUENCE") or "FBP_SEQUENCE").upper() == "FILE"
            raw_path = str(getattr(rig, "fbp_luma_matte_path", "") or "")
            external_path = bpy.path.abspath(raw_path) if raw_path else ""
            external_path = os.path.normcase(os.path.realpath(external_path)) if external_path else ""
            external_image = getattr(rig, "fbp_luma_matte_image", None)
        except (AttributeError, OSError, ReferenceError, RuntimeError, TypeError, ValueError):
            luma_external = False
            external_path = ""
            external_image = None
        if luma_external:
            source_rig = None
            if external_path and os.path.isfile(external_path):
                try:
                    current_path = ""
                    if external_image is not None:
                        current_path = bpy.path.abspath(str(getattr(external_image, "filepath", "") or ""))
                        current_path = os.path.normcase(os.path.realpath(current_path)) if current_path else ""
                    if external_image is None or current_path != external_path:
                        external_image = bpy.data.images.load(external_path, check_existing=True)
                        fbp_set_rna_property_silent(rig, "fbp_luma_matte_image", external_image)
                except (OSError, ReferenceError, RuntimeError, TypeError, ValueError):
                    external_image = None
            else:
                external_image = None
    try:
        from .grease_pencil_bridge import is_gp_drawing_canvas, refresh_gp_mask
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        is_gp_drawing_canvas = lambda _obj: False
        refresh_gp_mask = None

    source_is_gp = bool(source_rig and is_gp_drawing_canvas(source_rig))
    if source_rig is rig or not _fbp_objects_share_scene(rig, source_rig) or not source_is_gp and (
        not bool(getattr(source_rig, "is_fbp_control", False))
        or bool(getattr(source_rig, "fbp_is_color_plane", False))
    ):
        source_rig = None
        source_is_gp = False

    if luma_external:
        _source_material, source_node = None, None
        source_image = external_image
    elif source_is_gp and source_rig is not None:
        _source_material, source_node = None, None
        source_image = getattr(source_rig, "fbp_gp_mask_image", None)
        if callable(refresh_gp_mask):
            try:
                source_image, _changed = refresh_gp_mask(source_rig, force=False, scene=_fbp_scene_for_mask_rig(rig))
            except FBP_DATA_ERRORS:
                source_image = getattr(source_rig, "fbp_gp_mask_image", None)
    else:
        _source_material, source_node = _fbp_material_image_node(source_rig) if source_rig else (None, None)
        source_image = getattr(source_node, "image", None) if source_node else None
    source_user = None
    try:
        if source_node is not None and str(getattr(source_image, "source", "") or "").upper() in {"SEQUENCE", "MOVIE"}:
            source_user = getattr(source_node, "image_user", None)
        elif luma_external and source_image is not None and image_nodes:
            source_user = getattr(image_nodes[0], "image_user", None)
    except FBP_DATA_ERRORS:
        source_user = None
    # Track mattes sample the source image in a private shader group. Crop and
    # Extend are encoded by UVs outside 0..1 plus the source Image Texture's
    # extension mode, so the private sampler must mirror that contract. External
    # Luma files and generated GP masks remain clipped because they have no FBP
    # plane border mode of their own.
    desired_interpolation = "Linear"
    desired_extension = "CLIP"
    if source_node is not None and source_image is not None:
        try:
            desired_interpolation = str(getattr(source_node, "interpolation", "Linear") or "Linear")
        except FBP_DATA_ERRORS:
            desired_interpolation = "Linear"
        try:
            desired_extension = str(getattr(source_node, "extension", "CLIP") or "CLIP").upper()
        except FBP_DATA_ERRORS:
            desired_extension = "CLIP"
    if desired_extension not in {"REPEAT", "EXTEND", "CLIP", "MIRROR"}:
        desired_extension = "CLIP"
    try:
        if source_is_gp and source_rig is not None:
            source_opacity = max(0.0, min(1.0, float(getattr(source_rig, "fbp_gp_canvas_opacity", 1.0))))
        else:
            source_opacity = (
                max(0.0, min(1.0, float(getattr(source_rig, "fbp_opacity", 1.0))))
                if source_rig else 1.0
            )
        if effect_id == FBP_EFFECT_CLIPPING_MASK and source_rig is not None:
            # A clipped layer follows the visible base, including Eye/Solo.
            # Keep the source bound and drive its alpha to zero rather than
            # treating a hidden source as missing (missing sources pass through).
            if source_is_gp:
                source_visible = bool(getattr(source_rig, "fbp_gp_canvas_visible", True)) and not bool(source_rig.hide_get())
            else:
                source_visible = bool(getattr(source_rig, "fbp_is_visible", True))
            source_opacity *= 1.0 if source_visible else 0.0
    except FBP_DATA_ERRORS:
        source_opacity = 1.0
    if source_is_gp and source_rig is not None:
        source_plane = source_rig
        source_bounds = (-1.0, 1.0, -1.0, 1.0)
        source_uv_bounds = (0.0, 1.0, 0.0, 1.0)
    else:
        source_plane, source_bounds, source_uv_bounds = _fbp_source_plane_bounds(source_rig)
    scene = _fbp_scene_for_mask_rig(rig)
    camera = getattr(scene, "camera", None) if scene is not None else None
    camera_requested = bool(
        effect_id == FBP_EFFECT_CLIPPING_MASK
        and getattr(rig, "fbp_clipping_mask_use_camera_projection", True)
    )
    camera_driver_bound = bool(
        camera_requested
        and camera is not None
        and source_plane is not None
        and fbp_bind_clipping_camera_matrix_drivers(node, camera, source_plane)
    )
    if not camera_driver_bound:
        _fbp_remove_clipping_matrix_drivers(node)
    camera_coefficients = (
        _fbp_clipping_camera_matrix(scene, source_plane)
        if camera_requested and source_plane is not None and not camera_driver_bound
        else None
    )
    camera_enabled = bool(
        camera_requested and (camera_driver_bound or camera_coefficients is not None)
    )
    try:
        camera_type = str(
            getattr(getattr(camera, "data", None), "type", "PERSP") or "PERSP"
        ).upper()
    except FBP_DATA_ERRORS:
        camera_type = "PERSP"
    camera_projection_signature = (
        "DRIVER_V1",
        fbp_obj_runtime_key(camera) if camera is not None else None,
        fbp_obj_runtime_key(source_plane) if source_plane is not None else None,
        camera_type,
    ) if camera_driver_bound else _fbp_camera_projection_signature(
        scene, source_plane, camera_coefficients
    )

    user_signature = []
    try:
        source_kind = str(getattr(source_image, "source", "") or "").upper()
    except FBP_DATA_ERRORS:
        source_kind = ""
    if source_kind in {"SEQUENCE", "MOVIE"} and source_user is not None:
        for attr in ("frame_duration", "frame_start", "frame_offset", "use_cyclic", "use_auto_refresh"):
            try:
                user_signature.append(getattr(source_user, attr))
            except FBP_DATA_ERRORS:
                user_signature.append(None)
    source_effect_signature = ()
    if effect_id == FBP_EFFECT_CLIPPING_MASK and source_rig is not None and not source_is_gp:
        effect_values = []
        try:
            effect_values.append((FBP_EFFECT_PIXELATE, bool(fbp_effect_is_active(source_rig, FBP_EFFECT_PIXELATE))))
            effective_pixel_x, effective_pixel_y, effective_pixel_mode = _fbp_pixelate_grid(
                source_rig
            )
            effect_values.extend((
                ("fbp_pixelate_effective_x", int(effective_pixel_x)),
                ("fbp_pixelate_effective_y", int(effective_pixel_y)),
                ("fbp_pixelate_grid_mode", str(effective_pixel_mode)),
            ))
            effect_values.extend(
                (attr, round(float(getattr(source_rig, attr, 0.0)), 6))
                for attr in (
                    "fbp_pixelate_size", "fbp_pixelate_stretch",
                    "fbp_pixelate_resolution", "fbp_pixelate_height", "fbp_pixelate_rotation",
                    "fbp_pixelate_offset_x", "fbp_pixelate_offset_y",
                )
            )
            effect_values.append((FBP_EFFECT_COLOR_MASK, _fbp_source_color_key_state(source_rig)))
        except FBP_DATA_ERRORS:
            effect_values = []
        except Exception:
            effect_values = []
        source_effect_signature = tuple(effect_values)
    try:
        group_key = _fbp_node_group_cache_key(node_group)
        signature = (
            "FILE" if luma_external else "FBP_SEQUENCE",
            external_path if luma_external else "",
            fbp_obj_runtime_key(source_rig) if source_rig else None,
            fbp_obj_runtime_key(source_image) if source_image else None,
            tuple(user_signature),
            fbp_obj_runtime_key(source_plane) if source_plane else None,
            tuple(round(float(value), 9) for value in source_bounds),
            tuple(round(float(value), 9) for value in source_uv_bounds),
            desired_interpolation,
            desired_extension,
            bool(camera_enabled),
            camera_projection_signature,
            round(float(source_opacity), 6),
            source_effect_signature,
        )
    except FBP_DATA_ERRORS:
        group_key = None
        signature = (
            "FILE" if luma_external else "FBP_SEQUENCE",
            external_path if luma_external else "",
            None, None, tuple(user_signature), None,
            tuple(source_bounds), tuple(source_uv_bounds),
            desired_interpolation, desired_extension,
            bool(camera_enabled), camera_projection_signature, round(float(source_opacity), 6),
            source_effect_signature,
        )
    cached = _FBP_MASK_SOURCE_SYNC_CACHE.get(group_key) if group_key is not None else None
    if cached == signature:
        return bool(source_image), False
    changed = False
    for image_node in image_nodes:
        try:
            if getattr(image_node, "image", None) is not source_image:
                image_node.image = source_image
                changed = True
            if source_node is not None:
                changed = _fbp_copy_shader_image_user(source_node, image_node) or changed
            elif luma_external and source_image is not None:
                image_user = getattr(image_node, "image_user", None)
                if image_user is not None:
                    try:
                        duration = max(1, int(getattr(source_image, "frame_duration", 1) or 1))
                        if int(getattr(image_user, "frame_duration", 1) or 1) != duration:
                            image_user.frame_duration = duration
                            changed = True
                        if not bool(getattr(image_user, "use_auto_refresh", False)):
                            image_user.use_auto_refresh = True
                            changed = True
                    except FBP_DATA_ERRORS:
                        pass
            if image_node.interpolation != desired_interpolation:
                image_node.interpolation = desired_interpolation
                changed = True
            if image_node.extension != desired_extension:
                image_node.extension = desired_extension
                changed = True
        except FBP_DATA_ERRORS:
            continue
    for coord_node in coord_nodes:
        try:
            if getattr(coord_node, "object", None) is not source_plane:
                coord_node.object = source_plane
                changed = True
        except FBP_DATA_ERRORS:
            continue
    for camera_coord_node in camera_coord_nodes:
        try:
            if getattr(camera_coord_node, "object", None) is not camera:
                camera_coord_node.object = camera
                changed = True
        except FBP_DATA_ERRORS:
            continue
    for socket_name, value in zip(
        (
            "Source Min X", "Source Max X", "Source Min Y", "Source Max Y",
            "Source UV Min X", "Source UV Max X", "Source UV Min Y", "Source UV Max Y",
        ),
        tuple(source_bounds) + tuple(source_uv_bounds),
        strict=True,
    ):
        socket = _fbp_node_socket(getattr(node, "inputs", ()), socket_name)
        if socket is not None and not _fbp_effect_values_equal(
            getattr(socket, "default_value", None), value
        ):
            try:
                socket.default_value = float(value)
                changed = True
            except FBP_DATA_ERRORS:
                pass
    camera_perspective_socket = _fbp_node_socket(
        getattr(node, "inputs", ()), "Camera Perspective"
    )
    if camera_perspective_socket is not None:
        camera_is_perspective = 0.0 if camera_type == "ORTHO" else 1.0
        if not _fbp_effect_values_equal(
            getattr(camera_perspective_socket, "default_value", None), camera_is_perspective
        ):
            try:
                camera_perspective_socket.default_value = camera_is_perspective
                changed = True
            except FBP_DATA_ERRORS:
                pass

    camera_projection_socket = _fbp_node_socket(
        getattr(node, "inputs", ()), "Use Camera Projection"
    )
    if camera_projection_socket is not None:
        desired_camera = 1.0 if camera_enabled else 0.0
        if not _fbp_effect_values_equal(
            getattr(camera_projection_socket, "default_value", None), desired_camera
        ):
            try:
                camera_projection_socket.default_value = desired_camera
                changed = True
            except FBP_DATA_ERRORS:
                pass
    if camera_coefficients is not None and not camera_driver_bound:
        for coefficient_name, value in zip(
            tuple(f"M{row}{column}" for row in range(3) for column in range(4)),
            camera_coefficients,
            strict=True,
        ):
            socket = _fbp_node_socket(
                getattr(node, "inputs", ()), f"Camera To Source {coefficient_name}"
            )
            if socket is not None and not _fbp_effect_values_equal(
                getattr(socket, "default_value", None), value
            ):
                try:
                    socket.default_value = float(value)
                    changed = True
                except FBP_DATA_ERRORS:
                    pass

    if effect_id == FBP_EFFECT_CLIPPING_MASK and source_rig is not None and not source_is_gp:
        changed = _fbp_sync_clipping_source_effect_inputs(rig, source_rig, node) or changed

    source_opacity_socket = _fbp_node_socket(getattr(node, "inputs", ()), "Source Opacity")
    if source_opacity_socket is not None and not _fbp_effect_values_equal(
        getattr(source_opacity_socket, "default_value", None), source_opacity
    ):
        try:
            source_opacity_socket.default_value = float(source_opacity)
            changed = True
        except FBP_DATA_ERRORS:
            pass

    use_socket_name = str(definition.get("mask_use_socket", "Use Mask Sample") or "Use Mask Sample")
    use_mask = _fbp_node_socket(getattr(node, "inputs", ()), use_socket_name)
    desired = 1.0 if source_image is not None else 0.0
    if use_mask is not None and not _fbp_effect_values_equal(
        getattr(use_mask, "default_value", None), desired
    ):
        try:
            use_mask.default_value = desired
            changed = True
        except FBP_DATA_ERRORS:
            pass
    if group_key is not None:
        if len(_FBP_MASK_SOURCE_SYNC_CACHE) >= 256 and group_key not in _FBP_MASK_SOURCE_SYNC_CACHE:
            _FBP_MASK_SOURCE_SYNC_CACHE.clear()
        _FBP_MASK_SOURCE_SYNC_CACHE[group_key] = signature
    if changed and node_group:
        try:
            node_group.update_tag()
        except FBP_DATA_ERRORS:
            pass
    return bool(source_image), changed


def _fbp_imported_mask_image_nodes(node_group):
    if not node_group:
        return ()
    try:
        return tuple(
            node for node in node_group.nodes
            if bool(node.get("fbp_imported_mask_image_node", False))
        )
    except FBP_DATA_ERRORS:
        return ()


def _fbp_sync_imported_mask_image(rig, node, effect_id=FBP_EFFECT_IMPORTED_MASK):
    """Bind either a file-backed or generated in-memory raster mask image."""
    node_group = getattr(node, "node_tree", None) if node else None
    image_nodes = _fbp_imported_mask_image_nodes(node_group)
    if not image_nodes:
        return False, False

    definition = fbp_effect_definition(effect_id) or {}
    prefix = str(definition.get("imported_mask_prefix", "fbp_imported_mask") or "fbp_imported_mask")
    try:
        source_type = str(getattr(rig, f"{prefix}_source_type", "FILE") or "FILE").upper()
        pointer_image = getattr(rig, f"{prefix}_image", None)
    except FBP_DATA_ERRORS:
        source_type = "FILE"
        pointer_image = None

    image = pointer_image if pointer_image is not None else None
    path = ""
    if image is None or source_type == "FILE":
        try:
            raw_path = str(getattr(rig, f"{prefix}_path", "") or "")
            path = bpy.path.abspath(raw_path) if raw_path else ""
            path = os.path.normcase(os.path.realpath(path)) if path else ""
        except (AttributeError, OSError, TypeError, ValueError):
            path = ""
        image = None
        if path and os.path.isfile(path):
            try:
                image = bpy.data.images.load(path, check_existing=True)
            except (OSError, RuntimeError, ValueError):
                image = None
    try:
        if image is not None and str(image.colorspace_settings.name or "") != "Non-Color":
            # Assigning a colorspace can reset generated image pixel buffers in
            # Blender. Grease Pencil masks are already created as Non-Color, so
            # avoid touching the setting on every structural synchronization.
            image.colorspace_settings.name = "Non-Color"
    except FBP_DATA_ERRORS:
        pass

    # Linear sampling with CLIP blends the border texels with transparent
    # black, which leaves a thin unmasked line where a Grease Pencil stroke
    # runs past the image edge. Generated GP rasters cover the whole image, so
    # their edge texels can be extended instead.
    try:
        extension = "EXTEND" if image is not None and "fbp_gp_mask_bounds" in image else "CLIP"
    except FBP_DATA_ERRORS:
        extension = "CLIP"
    try:
        group_key = _fbp_node_group_cache_key(node_group)
        signature = (
            extension,
            source_type,
            path,
            fbp_obj_runtime_key(image) if image else None,
            tuple(int(value) for value in image.size[:2]) if image else (),
            int(image.get("fbp_gp_mask_frame", -1)) if image else -1,
        )
    except FBP_DATA_ERRORS:
        group_key = None
        signature = (extension, source_type, path, None, (), -1)
    if group_key is not None and _FBP_IMPORTED_MASK_SYNC_CACHE.get(group_key) == signature:
        return bool(image), False

    changed = False
    for image_node in image_nodes:
        try:
            if getattr(image_node, "image", None) is not image:
                image_node.image = image
                changed = True
            if image_node.interpolation != "Linear":
                image_node.interpolation = "Linear"
                changed = True
            if image_node.extension != extension:
                image_node.extension = extension
                changed = True
        except FBP_DATA_ERRORS:
            continue
    use_sample = _fbp_node_socket(getattr(node, "inputs", ()), "Use Mask Sample")
    desired = 1.0 if image is not None else 0.0
    if use_sample is not None and not _fbp_effect_values_equal(
        getattr(use_sample, "default_value", None), desired
    ):
        try:
            use_sample.default_value = desired
            changed = True
        except FBP_DATA_ERRORS:
            pass
    if group_key is not None:
        if len(_FBP_IMPORTED_MASK_SYNC_CACHE) >= 256 and group_key not in _FBP_IMPORTED_MASK_SYNC_CACHE:
            _FBP_IMPORTED_MASK_SYNC_CACHE.clear()
        _FBP_IMPORTED_MASK_SYNC_CACHE[group_key] = signature
    if changed and node_group:
        try:
            node_group.update_tag()
        except FBP_DATA_ERRORS:
            pass
    return bool(image), changed


_FBP_LAYER_BLEND_NODE_TYPES = {
    "MULTIPLY": "MULTIPLY",
    "SCREEN": "SCREEN",
    "OVERLAY": "OVERLAY",
    "DARKEN": "DARKEN",
    "LIGHTEN": "LIGHTEN",
    "COLOR_DODGE": "DODGE",
    "DODGE": "DODGE",
    "COLOR_BURN": "BURN",
    "BURN": "BURN",
    "SOFT_LIGHT": "SOFT_LIGHT",
    "DIFFERENCE": "DIFFERENCE",
    "EXCLUSION": "EXCLUSION",
    "ADD": "ADD",
    "LINEAR_DODGE": "ADD",
    "SUBTRACT": "SUBTRACT",
    "DIVIDE": "DIVIDE",
    "HUE": "HUE",
    "SATURATION": "SATURATION",
    "COLOR": "COLOR",
    "LUMINOSITY": "VALUE",
    "VALUE": "VALUE",
    "LINEAR_LIGHT": "LINEAR_LIGHT",
}


def _fbp_sync_layer_blend_mode(rig, node):
    node_group = getattr(node, "node_tree", None) if node else None
    if not node_group:
        return False
    try:
        mode = str(getattr(rig, "fbp_layer_blend_mode", "MULTIPLY") or "MULTIPLY").upper()
    except FBP_DATA_ERRORS:
        mode = "MULTIPLY"
    hard_light = mode == "HARD_LIGHT"
    blend_type = _FBP_LAYER_BLEND_NODE_TYPES.get(mode, "MULTIPLY")
    changed = False
    try:
        for internal in node_group.nodes:
            if not bool(internal.get("fbp_layer_blend_mix_node", False)):
                continue
            if getattr(internal, "blend_type", None) != blend_type:
                internal.blend_type = blend_type
                changed = True
    except FBP_DATA_ERRORS:
        pass
    hard_socket = _fbp_node_socket(getattr(node, "inputs", ()), "Use Hard Light")
    desired = 1.0 if hard_light else 0.0
    if hard_socket is not None and not _fbp_effect_values_equal(getattr(hard_socket, "default_value", None), desired):
        try:
            hard_socket.default_value = desired
            changed = True
        except FBP_DATA_ERRORS:
            pass
    if changed:
        try:
            node_group.update_tag()
        except FBP_DATA_ERRORS:
            pass
    return changed


def _fbp_object_mask_coord_nodes(node_group):
    if not node_group:
        return ()
    try:
        return tuple(
            node for node in node_group.nodes
            if bool(node.get("fbp_object_mask_coord_node", False))
        )
    except FBP_DATA_ERRORS:
        return ()


def _fbp_object_mask_image_nodes(node_group):
    if not node_group:
        return ()
    try:
        return tuple(
            node for node in node_group.nodes
            if bool(node.get("fbp_object_mask_image_node", False))
        )
    except FBP_DATA_ERRORS:
        return ()


def _fbp_sync_object_mask_helper(rig, effect_id, node, *, create=True):
    definition = fbp_effect_definition(effect_id)
    if not bool(definition.get("object_mask_aware", False)):
        return False, False
    shape = str(definition.get("object_mask_shape", "SQUARE") or "SQUARE")
    pointer_prop = str(definition.get("object_mask_pointer_property", "") or "")
    mask_image = None
    bounds = (-1.0, 1.0, -1.0, 1.0)
    try:
        from .object_masks import (
            ensure_object_mask_helper,
            ensure_object_mask_image,
            find_object_mask_helper,
            object_mask_image_bounds,
        )
        helper = (
            ensure_object_mask_helper(rig, shape, context=bpy.context, select=False)
            if create else find_object_mask_helper(rig, shape)
        )
        if helper:
            mask_image, bounds, _geometry_changed = ensure_object_mask_image(helper, force=False)
            bounds = object_mask_image_bounds(helper, fallback=bounds)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        helper = getattr(rig, pointer_prop, None) if pointer_prop else None
    node_group = getattr(node, "node_tree", None) if node else None
    changed = False
    valid = bool(helper and mask_image and node_group)
    for coord in _fbp_object_mask_coord_nodes(node_group):
        try:
            if getattr(coord, "object", None) is not helper:
                coord.object = helper
                changed = True
        except FBP_DATA_ERRORS:
            continue
    for image_node in _fbp_object_mask_image_nodes(node_group):
        try:
            if getattr(image_node, "image", None) is not mask_image:
                image_node.image = mask_image
                changed = True
        except FBP_DATA_ERRORS:
            continue
    for socket_name, value in (
        ("Shape Min X", bounds[0]), ("Shape Max X", bounds[1]),
        ("Shape Min Y", bounds[2]), ("Shape Max Y", bounds[3]),
    ):
        socket = _fbp_node_socket(getattr(node, "inputs", ()), socket_name)
        if socket is None or _fbp_effect_values_equal(getattr(socket, "default_value", None), value):
            continue
        try:
            socket.default_value = float(value)
            changed = True
        except FBP_DATA_ERRORS:
            pass
    use_socket = _fbp_node_socket(getattr(node, "inputs", ()), "Use Mask Object")
    desired = 1.0 if valid else 0.0
    if use_socket is not None and not _fbp_effect_values_equal(getattr(use_socket, "default_value", None), desired):
        try:
            use_socket.default_value = desired
            changed = True
        except FBP_DATA_ERRORS:
            pass
    if changed and node_group:
        try:
            node_group.update_tag()
        except FBP_DATA_ERRORS:
            pass
        # New SDF image or bounds: the Solid view cut samples them too.
        try:
            from .solid_mask_view import fbp_solid_mask_schedule
            fbp_solid_mask_schedule(rig)
        except (ImportError, *FBP_DATA_ERRORS):
            pass
    return valid, changed


def fbp_refresh_object_mask_binding(rig, effect_id):
    """Refresh only the shader bindings for one edited Shape Mask."""
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    changed = False
    for node in _fbp_find_shader_effect_nodes_for_rig(rig, effect_id):
        _valid, node_changed = _fbp_sync_object_mask_helper(rig, effect_id, node, create=False)
        changed = node_changed or changed
    return changed


def fbp_object_mask_binding_issues(
    rig, effect_id, *, helper=None, mask_image=None, bounds=None
):
    """Return structural binding problems for one active editable Shape Mask.

    Supplying the helper/image contract keeps audit-only callers read-only.
    Interactive callers may omit them and use the normal discovery path.
    """
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    definition = fbp_effect_definition(effect_id)
    if not bool(definition.get("object_mask_aware", False)):
        return ()
    shape = str(definition.get("object_mask_shape", "SQUARE") or "SQUARE")
    if bounds is None:
        try:
            from .object_masks import (
                find_object_mask_helper,
                object_mask_image,
                object_mask_image_bounds,
            )
            if helper is None:
                helper = find_object_mask_helper(rig, shape)
            if mask_image is None and helper is not None:
                mask_image = object_mask_image(helper)
            bounds = (
                object_mask_image_bounds(helper)
                if helper else (-1.0, 1.0, -1.0, 1.0)
            )
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            helper = None
            mask_image = None
            bounds = (-1.0, 1.0, -1.0, 1.0)
    else:
        bounds = tuple(bounds)

    issues = []
    nodes = tuple(_fbp_find_shader_effect_nodes_for_rig(rig, effect_id))
    if not nodes:
        return ("active Shape Mask shader node is missing",)
    for index, node in enumerate(nodes, start=1):
        node_group = getattr(node, "node_tree", None)
        prefix = f"Shape Mask node {index}" if len(nodes) > 1 else "Shape Mask node"
        if node_group is None:
            issues.append(f"{prefix} has no node group")
            continue
        coord_nodes = _fbp_object_mask_coord_nodes(node_group)
        image_nodes = _fbp_object_mask_image_nodes(node_group)
        if not coord_nodes:
            issues.append(f"{prefix} has no tagged object-coordinate node")
        elif any(getattr(coord, "object", None) is not helper for coord in coord_nodes):
            issues.append(f"{prefix} is bound to the wrong helper object")
        if not image_nodes:
            issues.append(f"{prefix} has no tagged SDF image node")
        elif any(getattr(image_node, "image", None) is not mask_image for image_node in image_nodes):
            issues.append(f"{prefix} is bound to the wrong SDF image")
        use_socket = _fbp_node_socket(getattr(node, "inputs", ()), "Use Mask Object")
        expected_use = 1.0 if helper is not None and mask_image is not None else 0.0
        if use_socket is None:
            issues.append(f"{prefix} has no Use Mask Object input")
        elif not _fbp_effect_values_equal(
            getattr(use_socket, "default_value", None), expected_use
        ):
            issues.append(f"{prefix} has an invalid Use Mask Object state")
        for socket_name, expected in zip(
            ("Shape Min X", "Shape Max X", "Shape Min Y", "Shape Max Y"),
            bounds,
            strict=True,
        ):
            socket = _fbp_node_socket(getattr(node, "inputs", ()), socket_name)
            if socket is None:
                issues.append(f"{prefix} has no {socket_name} input")
            elif not _fbp_effect_values_equal(
                getattr(socket, "default_value", None), float(expected)
            ):
                issues.append(f"{prefix} has stale {socket_name} bounds")
    return tuple(issues)


def fbp_sync_object_mask_bindings(scene=None):
    """Repair active Shape Mask bindings after helper deletion or file load."""
    try:
        from .layers import iter_scene_fbp_rigs
        scene = scene or getattr(bpy.context, "scene", None)
        rigs = tuple(iter_scene_fbp_rigs(scene)) if scene is not None else ()
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False
    changed = False
    for rig in rigs:
        for effect_id in (
            FBP_EFFECT_SQUARE_MASK,
            FBP_EFFECT_CIRCLE_MASK,
            FBP_EFFECT_TRIANGLE_MASK,
        ):
            if not fbp_effect_is_active(rig, effect_id):
                continue
            changed = fbp_refresh_object_mask_binding(rig, effect_id) or changed
    # Blender 5.2 Undo may still reference zero-user Image IDs from an older
    # material state. Never delete generated mask images from this automatic
    # timer-driven repair; mark them for explicit Orphan Purge instead.
    try:
        for image in tuple(bpy.data.images):
            if (
                int(getattr(image, "users", 0) or 0) == 0
                and bool(image.get("fbp_is_object_mask_image", False))
            ):
                image["fbp_orphan_candidate"] = True
    except FBP_DATA_ERRORS:
        pass
    return changed


def fbp_schedule_object_mask_binding_sync(scene=None):
    """Coalesce helper deletion/link changes into one safe binding repair."""
    try:
        from .safe_tasks import schedule_once
        scene_name = str(getattr(scene, "name", "") or "")

        def _sync():
            scenes = getattr(bpy.data, "scenes", None)
            target_scene = scenes.get(scene_name) if scene_name and scenes is not None else getattr(bpy.context, "scene", None)
            fbp_sync_object_mask_bindings(target_scene)

        schedule_once("fbp.sync_object_mask_bindings", _sync, first_interval=0.03)
        return True
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return fbp_sync_object_mask_bindings(scene)


def fbp_sync_clipping_masks(context=None, *, collections=None):
    """Bind active Clipping Masks to the physical layer directly below them.

    ``collections`` limits reorder-driven updates to the affected collection(s),
    avoiding a complete scene-wide shader scan after every Up, Down or Reverse
    action. Load, delete and repair paths continue to call the full-scene mode.
    """
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    context = context or bpy.context
    scene = getattr(context, "scene", None)
    if scene is None:
        return False
    try:
        from .layers import (
            fbp_clipping_source_map,
            fbp_immediate_layer_below_map,
            get_primary_fbp_collection,
            iter_fbp_rigs_in_collection,
            iter_scene_fbp_rigs,
        )
        if collections is None:
            collection_scope = None
        else:
            unique_collections = []
            seen_collections = set()
            for collection in tuple(collections or ()):
                if collection is None:
                    continue
                try:
                    collection_key = int(collection.as_pointer())
                except FBP_DATA_ERRORS:
                    continue
                if collection_key in seen_collections:
                    continue
                seen_collections.add(collection_key)
                unique_collections.append(collection)
            collection_scope = tuple(unique_collections)
        if collection_scope is None:
            # Full refreshes follow structural changes such as Append, which
            # adds layers before the Layer list mirror knows about them.
            rigs = tuple(iter_scene_fbp_rigs(scene, fallback=True))
        else:
            scoped_rigs = []
            seen_rigs = set()
            for collection in collection_scope:
                for rig in iter_fbp_rigs_in_collection(collection, recursive=False):
                    try:
                        key = int(rig.as_pointer())
                    except FBP_DATA_ERRORS:
                        continue
                    if key in seen_rigs or get_primary_fbp_collection(rig) != collection:
                        continue
                    seen_rigs.add(key)
                    scoped_rigs.append(rig)
            rigs = tuple(scoped_rigs)
        if collection_scope is not None and not collection_scope:
            return False

        active_rigs = []
        relation_effects = (
            (FBP_EFFECT_CLIPPING_MASK, "fbp_clipping_mask_source"),
            (FBP_EFFECT_LAYER_BLEND, "fbp_layer_blend_source"),
        )
        for rig in rigs:
            has_relation_effect = False
            for relation_effect_id, _source_property in relation_effects:
                definition = fbp_effect_definition(relation_effect_id)
                enabled_key = str(definition.get("enabled_key", "") or "")
                try:
                    enabled_hint = bool(enabled_key and rig.get(enabled_key, False))
                except FBP_DATA_ERRORS:
                    enabled_hint = False
                runtime_active = fbp_effect_is_active(rig, relation_effect_id)
                if runtime_active and enabled_key and not enabled_hint:
                    # Quarantined private groups can survive while their persistent
                    # enabled hint is missing. Repair the hint before resolving
                    # stacked clipping chains, whose source map intentionally
                    # avoids expensive shader scans.
                    try:
                        rig[enabled_key] = True
                        enabled_hint = True
                    except FBP_DATA_ERRORS:
                        pass
                elif enabled_hint and not runtime_active:
                    # A stored enabled flag with a missing node is a recoverable
                    # partial rebuild, not a disabled effect. Restore the small
                    # relation group now while running in the deferred safe task.
                    try:
                        fbp_apply_shader_effect(
                            rig, relation_effect_id, rebuild=True, sync_items=False
                        )
                        runtime_active = fbp_effect_is_active(rig, relation_effect_id)
                    except FBP_DATA_ERRORS:
                        runtime_active = False
                if enabled_hint or runtime_active:
                    has_relation_effect = True
                else:
                    try:
                        if getattr(rig, _source_property, None) is not None:
                            has_relation_effect = True
                    except FBP_DATA_ERRORS:
                        pass
            if has_relation_effect:
                active_rigs.append(rig)
        if not active_rigs:
            return False
        clipping_source_map = fbp_clipping_source_map(
            context,
            rigs=rigs,
            collections=collection_scope,
        )
        blend_source_map = fbp_immediate_layer_below_map(
            context,
            rigs=rigs,
            collections=collection_scope,
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False
    changed = False
    relation_effects = (
        (FBP_EFFECT_CLIPPING_MASK, "fbp_clipping_mask_source"),
        (FBP_EFFECT_LAYER_BLEND, "fbp_layer_blend_source"),
    )
    for rig in active_rigs:
        for relation_effect_id, source_property in relation_effects:
            source = (
                clipping_source_map.get(rig)
                if relation_effect_id == FBP_EFFECT_CLIPPING_MASK
                else blend_source_map.get(rig)
            )
            if not fbp_effect_is_active(rig, relation_effect_id):
                # Disabled relations must not retain an apparently live source
                # pointer. Clearing it also prevents stale source references from
                # being serialized and later mistaken for an active chain.
                try:
                    if getattr(rig, source_property, None) is not None:
                        changed = bool(
                            fbp_set_rna_property_silent(rig, source_property, None)
                        ) or changed
                except FBP_DATA_ERRORS:
                    pass
                continue
            try:
                current_source = getattr(rig, source_property, None)
                pointer_changed = bool(
                    current_source is not source
                    and fbp_set_rna_property_silent(rig, source_property, source)
                )
            except FBP_DATA_ERRORS:
                pointer_changed = False
            if pointer_changed:
                changed = True
            relation_nodes = list(
                _fbp_find_shader_effect_nodes_for_rig(rig, relation_effect_id)
            )
            if relation_effect_id == FBP_EFFECT_CLIPPING_MASK:
                needs_rebuild = not relation_nodes
                if not needs_rebuild:
                    for relation_node in relation_nodes:
                        try:
                            relation_group = getattr(relation_node, "node_tree", None)
                            required_contract = int(
                                fbp_effect_definition(FBP_EFFECT_CLIPPING_MASK).get(
                                    "track_matte_contract_version", 10
                                ) or 10
                            )
                            if int(relation_group.get("fbp_track_matte_contract_version", 0) or 0) < required_contract:
                                needs_rebuild = True
                                break
                        except FBP_DATA_ERRORS:
                            needs_rebuild = True
                            break
                if needs_rebuild:
                    fbp_apply_shader_effect(
                        rig,
                        relation_effect_id,
                        rebuild=True,
                        sync_items=False,
                    )
                    relation_nodes = list(
                        _fbp_find_shader_effect_nodes_for_rig(rig, relation_effect_id)
                    )
                    changed = True
            for node in relation_nodes:
                _has_source, node_changed = _fbp_sync_mask_source(rig, relation_effect_id, node)
                if relation_effect_id == FBP_EFFECT_LAYER_BLEND:
                    node_changed = _fbp_sync_layer_blend_mode(rig, node) or node_changed
                changed = node_changed or changed
    return changed


def fbp_layer_relation_status(rig, effect_id):
    """Return a read-only health summary for Layer Blend or Clipping Mask.

    The draw path deliberately avoids rebuilding data or resolving the complete
    collection order. It only validates the persistent relation contract that
    should already have been produced by the deferred synchronizer.
    """
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    effect_id = str(effect_id or "").upper()
    if effect_id not in {FBP_EFFECT_CLIPPING_MASK, FBP_EFFECT_LAYER_BLEND}:
        return "UNSUPPORTED", "Unsupported layer relation", "ERROR"
    if rig is None:
        return "INVALID_TARGET", "Layer is no longer available", "ERROR"

    definition = fbp_effect_definition(effect_id)
    enabled_key = str(definition.get("enabled_key", "") or "")
    source_property = str(definition.get("mask_source_property", "") or "")
    try:
        enabled_hint = bool(enabled_key and rig.get(enabled_key, False))
    except FBP_DATA_ERRORS:
        enabled_hint = False
    try:
        runtime_active = bool(fbp_effect_is_active(rig, effect_id))
    except FBP_DATA_ERRORS:
        runtime_active = False
    if not enabled_hint and not runtime_active:
        return "DISABLED", "Relation is disabled", "HIDE_ON"

    try:
        source = getattr(rig, source_property, None) if source_property else None
    except FBP_DATA_ERRORS:
        source = None
    if source is None:
        return "MISSING_SOURCE", "Source layer is missing or still pending", "ERROR"
    if source is rig:
        return "SELF_SOURCE", "Layer cannot use itself as the relation source", "ERROR"

    try:
        from .layers import (
            fbp_layer_has_sampleable_image,
            fbp_layer_is_blend_source,
            get_primary_fbp_collection,
            is_fbp_layer_object,
        )
        try:
            from .grease_pencil_bridge import is_gp_drawing_canvas
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            is_gp_drawing_canvas = lambda _obj: False
        if not (is_fbp_layer_object(source) or is_gp_drawing_canvas(source)):
            return "INVALID_SOURCE", "Source is not a Frame By Plane layer or Drawing Plane", "ERROR"
        target_collection = get_primary_fbp_collection(rig)
        source_collection = get_primary_fbp_collection(source)
        if target_collection is None or source_collection is None or target_collection is not source_collection:
            return "WRONG_COLLECTION", "Source no longer belongs to the same layer collection", "ERROR"
        source_is_valid = (
            fbp_layer_is_blend_source(source)
            if effect_id == FBP_EFFECT_LAYER_BLEND
            else fbp_layer_has_sampleable_image(source)
        )
        if not source_is_valid:
            message = (
                "Layer Blend needs an Image or flat Color frame below"
                if effect_id == FBP_EFFECT_LAYER_BLEND
                else "Source layer has no sampleable image alpha"
            )
            return "UNSAMPLEABLE", message, "ERROR"
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return "INVALID_SOURCE", "Source layer could not be validated", "ERROR"

    nodes = tuple(_fbp_find_shader_effect_nodes_for_rig(rig, effect_id))
    if not nodes:
        return "MISSING_NODE", "Relation shader node is missing", "ERROR"
    if effect_id == FBP_EFFECT_CLIPPING_MASK:
        required_contract = int(definition.get("track_matte_contract_version", 0) or 0)
        for node in nodes:
            try:
                group = getattr(node, "node_tree", None)
                current_contract = int(group.get("fbp_track_matte_contract_version", 0) or 0) if group else 0
                if group is None or current_contract < required_contract:
                    return "OUTDATED_NODE", "Clipping shader contract needs repair", "FILE_REFRESH"
            except FBP_DATA_ERRORS:
                return "OUTDATED_NODE", "Clipping shader contract needs repair", "FILE_REFRESH"
    elif effect_id == FBP_EFFECT_LAYER_BLEND:
        required_contract = int(
            definition.get("layer_blend_contract_version", 2) or 2
        )
        for node in nodes:
            try:
                group = getattr(node, "node_tree", None)
                current_contract = int(
                    group.get("fbp_layer_blend_contract_version", 0) or 0
                ) if group else 0
                if group is None or current_contract < required_contract:
                    return "OUTDATED_NODE", "Layer Blend shader contract needs repair", "FILE_REFRESH"
            except FBP_DATA_ERRORS:
                return "OUTDATED_NODE", "Layer Blend shader contract needs repair", "FILE_REFRESH"

    source_name = str(getattr(source, "name", "Source Layer") or "Source Layer")
    return "OK", f"Relation ready — source: {source_name}", "CHECKMARK"

def fbp_schedule_clipping_mask_sync(
    scene=None, *, collections=None, camera_change=False
):
    """Coalesce Layer Blend and Clipping Mask source refreshes safely.

    Calls that know which collection changed merge into one scoped refresh.
    Passing ``collections=None`` requests a full active-scene refresh for
    discrete structural or active-camera changes. Continuous camera transforms
    are evaluated by native drivers and must not call this material rebinder.
    Pending scopes are stored separately per Scene so rapid edits in two scenes
    cannot silently replace one another.
    """
    try:
        from .safe_tasks import schedule_once
        scene = scene or getattr(bpy.context, "scene", None)
        scene_name = str(getattr(scene, "name", "") or "")
        scene_runtime_key = fbp_obj_runtime_key(scene)
        pending_key = f"{scene_name}:{scene_runtime_key}" if scene_runtime_key is not None else (scene_name or "__ACTIVE_SCENE__")

        record = _FBP_RELATION_SYNC_PENDING.get(pending_key)
        if not isinstance(record, dict):
            record = {"full": False, "collections": set(), "not_before": 0.0}
            _FBP_RELATION_SYNC_PENDING[pending_key] = record
        if camera_change:
            # Camera transforms can emit dozens of depsgraph updates while the
            # user drags keyframes. Drivers already update projection matrices;
            # this delayed pass is needed only if physical layer order changes.
            record["not_before"] = max(
                float(record.get("not_before", 0.0) or 0.0),
                time.monotonic() + 0.35,
            )
        if collections is None:
            record["full"] = True
            record["collections"] = set()
        elif not bool(record.get("full", False)):
            names = record.setdefault("collections", set())
            if not isinstance(names, set):
                names = set()
                record["collections"] = names
            for collection in tuple(collections or ()):
                try:
                    name = str(getattr(collection, "name", "") or "")
                except FBP_DATA_ERRORS:
                    name = ""
                if name:
                    names.add(name)

        def _sync():
            requested = _FBP_RELATION_SYNC_PENDING.get(pending_key)
            if not isinstance(requested, dict):
                return None
            try:
                remaining = float(requested.get("not_before", 0.0) or 0.0) - time.monotonic()
            except (TypeError, ValueError):
                remaining = 0.0
            if remaining > 0.0:
                return max(0.03, min(0.25, remaining))
            requested = _FBP_RELATION_SYNC_PENDING.pop(pending_key, None)
            if not isinstance(requested, dict):
                return None
            scenes = getattr(bpy.data, "scenes", None)
            target_scene = (
                scenes.get(scene_name)
                if scene_name and scenes is not None else getattr(bpy.context, "scene", None)
            )
            if target_scene is None and scene_runtime_key is not None:
                try:
                    target_scene = next(
                        candidate for candidate in tuple(scenes or ())
                        if fbp_obj_runtime_key(candidate) == scene_runtime_key
                    )
                except (StopIteration, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
                    target_scene = None
            context = bpy.context
            if target_scene is None or getattr(context, "scene", None) is not target_scene:
                return None
            if bool(requested.get("full", False)):
                fbp_sync_clipping_masks(context)
                return None
            requested_names = requested.get("collections", set())
            if not isinstance(requested_names, (set, tuple, list)):
                requested_names = ()
            resolved = tuple(
                collection
                for name in sorted(requested_names)
                for collection in (bpy.data.collections.get(name),)
                if collection is not None
            )
            if resolved:
                fbp_sync_clipping_masks(context, collections=resolved)
            elif requested_names:
                # A collection may have been renamed between the depsgraph
                # update and this safe timer. Fall back to a full refresh rather
                # than leaving one relation bound to a stale source.
                fbp_sync_clipping_masks(context)
            return None

        task_name = f"fbp.sync_layer_relations:{pending_key}"
        schedule_once(
            task_name,
            _sync,
            first_interval=0.12 if camera_change else 0.03,
        )
        return True
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        # Never fall back to material mutation from a depsgraph/message-bus call.
        return False


def fbp_sync_mattes_for_source_bounds(source_rig, scene=None):
    """Refresh track-matte bounds and source image sampling after Crop/Extend."""
    from .effect_shader_routing import _fbp_find_shader_effect_nodes_for_rig
    if not source_rig:
        return False
    try:
        from .layers import iter_scene_fbp_rigs
        scene = scene or getattr(bpy.context, "scene", None)
        rigs = tuple(iter_scene_fbp_rigs(scene)) if scene is not None else ()
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        rigs = ()
    changed = False
    contracts = (
        (FBP_EFFECT_ALPHA_MATTE, "fbp_alpha_matte_source"),
        (FBP_EFFECT_LUMA_MATTE, "fbp_luma_matte_source"),
        (FBP_EFFECT_CLIPPING_MASK, "fbp_clipping_mask_source"),
    )
    for target in rigs:
        for effect_id, source_prop in contracts:
            try:
                if getattr(target, source_prop, None) is not source_rig:
                    continue
                # Even when source-transform mapping is disabled, the private
                # matte image node must follow the source Image Texture's Extend
                # mode. Changed-only synchronization keeps Crop slider updates
                # cheap while ensuring Repeat/Mirror/Edge/Transparent propagate.
                for node in _fbp_find_shader_effect_nodes_for_rig(target, effect_id):
                    _has_source, node_changed = _fbp_sync_mask_source(target, effect_id, node)
                    changed = node_changed or changed
            except FBP_DATA_ERRORS:
                continue
    return changed
