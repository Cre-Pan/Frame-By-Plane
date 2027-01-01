"""Alpha-aware private node-group copies and the materials owned by geometry effects.

Moved out of :mod:`geometry_nodes`, which re-exports every name defined here, so
``geometry_nodes.<name>`` keeps working for callers and tests. Helpers this
module still needs from :mod:`geometry_nodes` are imported from it; that module
imports this one after defining them.
"""

import bpy

from .effect_assets import (
    _fbp_effect_groups_by_asset,
    _fbp_reactivate_private_effect_group,
    _fbp_refresh_private_effect_group_identity,
    _fbp_remove_node_group,
    FBP_PRIVATE_EFFECT_OWNER_ID_KEY,
)
from .effect_modifier_inputs import (
    _fbp_effect_values_equal,
    _fbp_interface_input,
    _fbp_interface_inputs,
    _fbp_modifier_input_get,
    _fbp_node_socket,
    _fbp_set_attr_if_changed,
    _fbp_set_idprop_if_changed,
    _fbp_set_modifier_input,
    _fbp_set_socket_default_if_changed,
)
from .effect_schema import FBP_EFFECT_SCHEMA_VERSION
from .effects_registry import (
    FBP_EFFECT_CRYSTAL,
    FBP_EFFECT_CUTOUT_OUTLINE,
    fbp_effect_definition,
    FBP_EFFECT_FELT_FUZZ,
    FBP_EFFECT_FRAME_STACK,
    FBP_EFFECT_GLASS,
    FBP_EFFECT_KNIT_CROCHET,
    FBP_EFFECT_TEXT_MATRIX,
    FBP_EFFECT_THICKNESS,
    fbp_normalize_effect_id,
)
from .node_layout import organize_node_tree
from .runtime import FBP_DATA_ERRORS, fbp_remove_action_fcurves, fbp_undo_guard_active, fbp_warn

from .geometry_nodes import (  # defined before geometry_nodes imports this module
    _builtin_group_is_complete,
    _fbp_copy_shader_image_user,
    _fbp_copy_shader_instance_inputs,
    _fbp_copy_socket_default,
    _fbp_effect_ref,
    _fbp_effect_ref_effect_id,
    _fbp_effect_stack_owner_id,
    _fbp_effect_uses_multi_instances,
    _fbp_geometry_effect_id_for_modifier,
    _fbp_mixed_effect_tokens,
    _fbp_plane,
    _fbp_sync_private_offset_animation,
    FBP_ALPHA_MASK_PATCH_VERSION,
    FBP_FRAME_SYNC_GEOMETRY_EFFECT_IDS,
)


# ---------------------------------------------------------------------------
# Alpha-aware geometry group copies
# ---------------------------------------------------------------------------


def _fbp_add_interface_socket(node_group, name, socket_type, default, minimum=None, maximum=None):
    existing = _fbp_interface_input(node_group, name)
    if existing is not None:
        return existing
    interface_socket = node_group.interface.new_socket(
        name=name, in_out="INPUT", socket_type=socket_type
    )
    for attr, value in (
        ("default_value", default),
        ("min_value", minimum),
        ("max_value", maximum),
    ):
        if value is None:
            continue
        try:
            setattr(interface_socket, attr, value)
        except FBP_DATA_ERRORS:
            pass
    return interface_socket


def _fbp_patch_alpha_mask(node_group):
    if not node_group:
        return False
    try:
        effect_id = fbp_normalize_effect_id(node_group.get("fbp_effect_id", ""))
    except FBP_DATA_ERRORS:
        effect_id = ""
    if effect_id == FBP_EFFECT_FELT_FUZZ:
        # Its builder samples the alpha per strand and never cuts the plane.
        return True
    try:
        if int(node_group.get("fbp_alpha_mask_patch_version", 0) or 0) >= FBP_ALPHA_MASK_PATCH_VERSION:
            return True
    except FBP_DATA_ERRORS:
        pass

    _fbp_add_interface_socket(node_group, "Alpha Threshold", "NodeSocketFloat", 0.05, 0.0, 1.0)
    _fbp_add_interface_socket(
        node_group,
        "Alpha Resolution",
        "NodeSocketInt",
        4,
        0,
        6,
    )
    _fbp_add_interface_socket(node_group, "Use Alpha Mask", "NodeSocketBool", True)

    group_inputs = [
        node for node in node_group.nodes
        if getattr(node, "bl_idname", "") == "NodeGroupInput"
        and _fbp_node_socket(node.outputs, "Geometry") is not None
    ]
    if not group_inputs:
        return False

    outgoing_targets = []
    for input_node in group_inputs:
        geometry_output = _fbp_node_socket(input_node.outputs, "Geometry")
        for link in list(node_group.links):
            if link.from_socket != geometry_output:
                continue
            target_node = getattr(link, "to_node", None)
            try:
                preserve_original = bool(
                    target_node and target_node.get("fbp_preserve_unmasked_geometry", False)
                )
            except FBP_DATA_ERRORS:
                preserve_original = False
            if preserve_original:
                continue
            outgoing_targets.append(link.to_socket)
            node_group.links.remove(link)
    if not outgoing_targets:
        return False

    primary = group_inputs[0]
    nodes = node_group.nodes
    links = node_group.links

    subdivide = nodes.new("GeometryNodeSubdivideMesh")
    subdivide.name = "FBP Alpha Subdivide"
    subdivide.label = "Alpha Mask Resolution"
    subdivide.location = (-780, -520)

    named_uv = nodes.new("GeometryNodeInputNamedAttribute")
    named_uv.name = "FBP Alpha UV"
    named_uv.label = "UVMap"
    named_uv.location = (-780, -760)
    try:
        named_uv.data_type = "FLOAT_VECTOR"
    except (AttributeError, TypeError, ValueError):
        pass
    name_input = _fbp_node_socket(named_uv.inputs, "Name")
    if name_input:
        name_input.default_value = "UVMap"

    image_texture = nodes.new("GeometryNodeImageTexture")
    image_texture.name = "FBP Alpha Image Texture"
    image_texture.label = "Current FBP Image Alpha"
    image_texture.location = (-520, -720)
    image_texture["fbp_alpha_image_node"] = True
    try:
        image_texture.extension = "EXTEND"
        image_texture.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass

    compare = nodes.new("ShaderNodeMath")
    compare.name = "FBP Alpha Below Threshold"
    compare.label = "Transparent Pixels"
    compare.operation = "LESS_THAN"
    compare.location = (-260, -660)

    use_mask = nodes.new("FunctionNodeBooleanMath")
    use_mask.name = "FBP Use Alpha Mask"
    use_mask.label = "Use Alpha Mask"
    use_mask.operation = "AND"
    use_mask.location = (-40, -600)

    delete_geometry = nodes.new("GeometryNodeDeleteGeometry")
    delete_geometry.name = "FBP Delete Transparent Geometry"
    delete_geometry.label = "Delete Transparent Pixels"
    delete_geometry.location = (180, -500)
    try:
        delete_geometry.domain = "FACE"
    except (AttributeError, TypeError, ValueError):
        pass

    geometry_source = _fbp_node_socket(primary.outputs, "Geometry")
    resolution_source = _fbp_node_socket(primary.outputs, "Alpha Resolution")
    threshold_source = _fbp_node_socket(primary.outputs, "Alpha Threshold")
    use_source = _fbp_node_socket(primary.outputs, "Use Alpha Mask")

    links.new(geometry_source, _fbp_node_socket(subdivide.inputs, "Mesh", 0))
    if resolution_source:
        links.new(resolution_source, _fbp_node_socket(subdivide.inputs, "Level", 1))

    attribute_output = _fbp_node_socket(named_uv.outputs, "Attribute", 0)
    vector_input = _fbp_node_socket(image_texture.inputs, "Vector")
    if attribute_output and vector_input:
        links.new(attribute_output, vector_input)

    alpha_output = _fbp_node_socket(image_texture.outputs, "Alpha")
    if alpha_output:
        links.new(alpha_output, _fbp_node_socket(compare.inputs, "Value", 0))
    if threshold_source:
        links.new(threshold_source, _fbp_node_socket(compare.inputs, "Value", 1))
    links.new(_fbp_node_socket(compare.outputs, "Value", 0), _fbp_node_socket(use_mask.inputs, "Boolean", 0))
    if use_source:
        links.new(use_source, _fbp_node_socket(use_mask.inputs, "Boolean", 1))

    links.new(_fbp_node_socket(subdivide.outputs, "Mesh", 0), _fbp_node_socket(delete_geometry.inputs, "Geometry", 0))
    links.new(_fbp_node_socket(use_mask.outputs, "Boolean", 0), _fbp_node_socket(delete_geometry.inputs, "Selection", 1))
    masked_output = _fbp_node_socket(delete_geometry.outputs, "Geometry", 0)
    for target in outgoing_targets:
        links.new(masked_output, target)

    node_group["fbp_alpha_mask_patch_version"] = FBP_ALPHA_MASK_PATCH_VERSION
    return True


def _fbp_material_image_node(rig):
    plane = _fbp_plane(rig)
    if not plane or not getattr(plane, "data", None):
        return None, None
    try:
        materials = [mat for mat in plane.data.materials if mat and getattr(mat, "node_tree", None)]
    except FBP_DATA_ERRORS:
        materials = []
    for material in materials:
        node_tree = getattr(material, "node_tree", None)
        if not node_tree:
            continue
        for preferred_name in ("FBP_Native_Media_Texture", "FBP_AlphaHoldout_Texture"):
            preferred = node_tree.nodes.get(preferred_name)
            if preferred and getattr(preferred, "type", "") == "TEX_IMAGE" and getattr(preferred, "image", None):
                return material, preferred
        for node in node_tree.nodes:
            try:
                is_owned = bool(node.get("fbp_native_sequence_node", False)) or bool(
                    node.get("fbp_holdout_image_node", False)
                )
            except FBP_DATA_ERRORS:
                is_owned = False
            if is_owned and getattr(node, "type", "") == "TEX_IMAGE" and getattr(node, "image", None):
                return material, node
    return None, None


def _fbp_geometry_image_frame(src_user, scene_frame):
    """Return the 1-based sequence frame expected by Geometry Image Texture.

    Shader Image Texture timing is expressed as timeline frame plus
    ``ImageUser.frame_offset``. Geometry Nodes uses an explicit 1-based Frame
    input, so omitting the final +1 evaluates the first source frame as frame
    zero and returns transparent alpha.
    """
    if src_user is None:
        return 1
    try:
        return int(
            int(scene_frame)
            - int(getattr(src_user, "frame_start", 1) or 1)
            + int(getattr(src_user, "frame_offset", 0) or 0)
            + 1
        )
    except FBP_DATA_ERRORS:
        return 1


def _fbp_copy_image_user(src_owner, src_node, dst_owner, dst_node):
    """Initialize direct Geometry Image Texture timing from the material ImageUser.

    Geometry Nodes exposes an integer Frame input instead of an ImageUser.
    Frame by Plane updates that input from the frame-change handler; nested RNA
    drivers are removed once and are not rescanned on every material refresh.
    """
    del src_owner
    src_user = getattr(src_node, "image_user", None)
    frame_input = _fbp_node_socket(getattr(dst_node, "inputs", ()), "Frame")
    if src_user is None or frame_input is None or frame_input.is_linked:
        return False

    initialized = False
    try:
        initialized = bool(dst_owner.get("fbp_alpha_frame_direct", False))
    except FBP_DATA_ERRORS:
        pass
    if not initialized:
        try:
            dst_path = frame_input.path_from_id("default_value")
            animation_data = getattr(dst_owner, "animation_data", None)
            if animation_data:
                for curve in list(getattr(animation_data, "drivers", ()) or ()):
                    if curve.data_path == dst_path:
                        dst_owner.driver_remove(dst_path)
                        break
                fbp_remove_action_fcurves(dst_owner, dst_path)
            dst_owner["fbp_alpha_frame_direct"] = True
        except FBP_DATA_ERRORS:
            pass

    try:
        current_frame = int(getattr(getattr(bpy.context, "scene", None), "frame_current", 1))
        value = _fbp_geometry_image_frame(src_user, current_frame)
        if int(getattr(frame_input, "default_value", 0) or 0) == value:
            return False
        frame_input.default_value = value
        dst_owner.update_tag()
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_alpha_image_node(node_group):
    if not node_group:
        return None
    try:
        for name in ("FBP Alpha Image Texture", "Text Matrix Source Image"):
            node = node_group.nodes.get(name)
            if node and bool(node.get("fbp_alpha_image_node", False)):
                return node
        for node in node_group.nodes:
            if bool(node.get("fbp_alpha_image_node", False)):
                return node
    except FBP_DATA_ERRORS:
        pass
    return None


def _fbp_sync_geometry_plane_uv_sampling(node_group, source_node, *, exclude=None):
    """Mirror the plane image sampling contract to auxiliary Geometry Nodes images.

    Crystal's Influence Map is a separate image datablock, but it occupies the
    same UV space as the source plane. Crop is encoded in the plane UVMap and
    Extend is encoded by UV values outside 0..1 plus the image-node extension
    mode. Auxiliary maps must therefore use the source texture's interpolation
    and extension settings without inheriting its Image or ImageUser.
    """
    if not node_group or source_node is None:
        return False
    try:
        desired_interpolation = getattr(source_node, "interpolation", None)
        desired_extension = getattr(source_node, "extension", None)
    except FBP_DATA_ERRORS:
        return False
    changed = False
    try:
        nodes = tuple(node_group.nodes)
    except FBP_DATA_ERRORS:
        return False
    for node in nodes:
        try:
            if node is exclude or not bool(node.get("fbp_plane_uv_aux_image_node", False)):
                continue
            if desired_interpolation is not None and getattr(node, "interpolation", None) != desired_interpolation:
                node.interpolation = desired_interpolation
                changed = True
            if desired_extension is not None and getattr(node, "extension", None) != desired_extension:
                node.extension = desired_extension
                changed = True
        except FBP_DATA_ERRORS:
            continue
    return changed


def _fbp_expose_source_frame(node_group, image_node):
    """Read the image frame of a layer's own group from a modifier input.

    Writing the frame on the node made Blender rebuild the whole node tree at
    every frame, which costs more than most of these effects. A modifier value
    only evaluates the geometry again.
    """
    frame_input = _fbp_node_socket(getattr(image_node, "inputs", ()), "Frame")
    if frame_input is None or frame_input.is_linked:
        return False
    try:
        if not bool(node_group.get("fbp_private_effect_group", False)) or bool(
            node_group.get("fbp_user_editable_effect_group", False)
        ):
            return False
        frame = int(frame_input.default_value)
        socket = _fbp_add_interface_socket(
            node_group, "Source Frame", "NodeSocketInt", frame, -1000000, 1000000
        )
        socket.hide_in_modifier = True
        source = node_group.nodes.new("NodeGroupInput")
        source.name = source.label = "FBP Source Frame"
        source.location = (image_node.location.x - 220, image_node.location.y - 260)
        for output in source.outputs:
            output.hide = output.name != "Source Frame"
        node_group.links.new(_fbp_node_socket(source.outputs, "Source Frame"), frame_input)
        return True
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not expose the image frame", exc)
        return False


def fbp_expose_saved_source_frames():
    """Give layers saved by an earlier version the same modifier input."""
    exposed = 0
    for node_group in tuple(bpy.data.node_groups):
        try:
            if node_group.bl_idname != "GeometryNodeTree" or node_group.library is not None:
                continue
        except FBP_DATA_ERRORS:
            continue
        image_node = _fbp_alpha_image_node(node_group)
        if image_node is not None and _fbp_expose_source_frame(node_group, image_node):
            exposed += 1
    return exposed


def _fbp_sync_geometry_alpha(rig, modifier):
    node_group = getattr(modifier, "node_group", None) if modifier else None
    if not node_group:
        return False
    image_node = _fbp_alpha_image_node(node_group)
    if not image_node:
        return False
    interface_inputs = _fbp_interface_inputs(node_group)
    source_material, source_node = _fbp_material_image_node(rig)
    source_image = getattr(source_node, "image", None) if source_node else None
    has_image = bool(source_image)
    changed = False
    try:
        image_input = _fbp_node_socket(image_node.inputs, "Image")
        if image_input is not None:
            if getattr(image_input, "default_value", None) is not source_image:
                image_input.default_value = source_image
                changed = True
        elif hasattr(image_node, "image") and getattr(image_node, "image", None) is not source_image:
            image_node.image = source_image
            changed = True
        if has_image:
            try:
                is_text_matrix = bool(image_node.get("fbp_text_matrix_image_node", False))
                interpolation = (
                    "Closest"
                    if is_text_matrix
                    else getattr(source_node, "interpolation", image_node.interpolation)
                )
                extension = (
                    "EXTEND"
                    if is_text_matrix
                    else getattr(source_node, "extension", image_node.extension)
                )
                if getattr(image_node, "interpolation", None) != interpolation:
                    image_node.interpolation = interpolation
                    changed = True
                if getattr(image_node, "extension", None) != extension:
                    image_node.extension = extension
                    changed = True
            except FBP_DATA_ERRORS:
                pass
            changed = _fbp_copy_image_user(
                source_material.node_tree, source_node, node_group, image_node
            ) or changed
            changed = _fbp_sync_geometry_plane_uv_sampling(
                node_group, source_node, exclude=image_node
            ) or changed
            if _fbp_expose_source_frame(node_group, image_node):
                interface_inputs = _fbp_interface_inputs(node_group)
                changed = True
            source_user = getattr(source_node, "image_user", None)
            if "Source Frame" in interface_inputs and source_user is not None:
                frame = (
                    _fbp_geometry_image_frame(
                        source_user,
                        int(getattr(getattr(bpy.context, "scene", None), "frame_current", 1)),
                    )
                    if str(getattr(source_image, "source", "") or "") in {"SEQUENCE", "MOVIE"}
                    else 1
                )
                changed = _fbp_set_modifier_input(
                    modifier, node_group, "Source Frame", frame, interface_inputs
                ) or changed
        if "Use Alpha Mask" in interface_inputs:
            changed = _fbp_set_modifier_input(
                modifier, node_group, "Use Alpha Mask", has_image, interface_inputs
            ) or changed
        if changed:
            try:
                node_group.update_tag()
            except FBP_DATA_ERRORS:
                pass
        return changed
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not synchronize geometry alpha image", exc)
        if "Use Alpha Mask" in interface_inputs:
            return _fbp_set_modifier_input(
                modifier, node_group, "Use Alpha Mask", False, interface_inputs
            )
        return False


def _fbp_sync_frame_stack_timing(rig, modifier, scene=None):
    """Point Frame Stack at the playback position (see ``frame_stack``)."""
    try:
        from .frame_stack import fbp_frame_stack_sync
        return bool(fbp_frame_stack_sync(rig, modifier, scene=scene))
    except (ImportError, *FBP_DATA_ERRORS) as exc:
        fbp_warn("Could not sync Frame Stack", exc)
        return False


def _fbp_frame_stack_modifiers(plane):
    try:
        return [
            modifier for modifier in plane.modifiers
            if getattr(modifier, "type", "") == "NODES"
            and _fbp_geometry_effect_id_for_modifier(modifier) == FBP_EFFECT_FRAME_STACK
        ]
    except FBP_DATA_ERRORS:
        return []


def fbp_sync_frame_stack_scene(scene):
    """Rebuild Frame Stack for every layer, e.g. after loading a file."""
    # Generated pixels are not saved: write every atlas again.
    try:
        from .frame_stack import fbp_frame_stack_reset
        fbp_frame_stack_reset()
    except ImportError:
        pass
    try:
        from .layers import iter_scene_fbp_rigs
        rigs = tuple(iter_scene_fbp_rigs(scene))
    except (ImportError, *FBP_DATA_ERRORS):
        return False
    synced = False
    for rig in rigs:
        plane = _fbp_plane(rig)
        if not plane:
            continue
        for modifier in _fbp_frame_stack_modifiers(plane):
            if _fbp_sync_frame_stack_timing(rig, modifier, scene=scene):
                synced = True
                try:
                    plane.update_tag()
                except FBP_DATA_ERRORS:
                    pass
    return synced


def _fbp_rig_for_plane(plane):
    """The rig whose plane is ``plane`` (its parent, else a scene scan)."""
    parent = getattr(plane, "parent", None)
    try:
        if parent is not None and getattr(parent, "fbp_plane_target", None) == plane:
            return parent
    except FBP_DATA_ERRORS:
        pass
    try:
        from .layers import iter_scene_fbp_rigs
        for rig in iter_scene_fbp_rigs(bpy.context.scene):
            if getattr(rig, "fbp_plane_target", None) == plane:
                return rig
    except (ImportError, *FBP_DATA_ERRORS):
        pass
    return None


@bpy.app.handlers.persistent
def fbp_frame_stack_depsgraph_update(scene, depsgraph=None):
    """Follow Frame Stack inputs edited in the Modifiers panel.

    Slices, Frame Step, Fixed Start, Start Frame, Detail and Show Plane
    decide which drawings the atlas needs (and Start Frame where a fixed
    stack starts), so a change there syncs the layer right away instead of at
    the next frame change. Everything else is read by the group itself.

    Persistent: without it Blender dropped the handler on the first file
    load, and Frame Stack stopped following the Modifiers panel until the
    add-on was re-enabled.
    """
    if fbp_undo_guard_active() or depsgraph is None:
        return
    try:
        updates = tuple(depsgraph.updates)
    except FBP_DATA_ERRORS:
        return
    try:
        from .frame_stack import fbp_frame_stack_inputs_changed
    except ImportError:
        return
    for update in updates:
        try:
            if not bool(getattr(update, "is_updated_geometry", False)):
                continue
            obj = getattr(update.id, "original", None)
            if not isinstance(obj, bpy.types.Object) or obj.type != "MESH":
                continue
            modifiers = _fbp_frame_stack_modifiers(obj)
            if not modifiers:
                continue
            rig = _fbp_rig_for_plane(obj)
        except FBP_DATA_ERRORS:
            continue
        if rig is None:
            continue
        for modifier in modifiers:
            if fbp_frame_stack_inputs_changed(modifier):
                if _fbp_sync_frame_stack_timing(rig, modifier, scene=scene):
                    try:
                        obj.update_tag()
                    except FBP_DATA_ERRORS:
                        pass


def _fbp_sync_geometry_alpha_frame_offset(rig, scene=None, effect_modifiers=None):
    """Keep image-aware Geometry Nodes bound to the current FBP source.

    Besides sequence timing, this also refreshes the image datablock itself.
    Text Matrix therefore follows material/image replacements and every frame of
    native image sequences instead of retaining the image that was active when
    the modifier was first created.
    """
    plane = _fbp_plane(rig)
    if not plane:
        return False

    _source_material, source_node = _fbp_material_image_node(rig)
    try:
        source_image = getattr(source_node, "image", None) if source_node else None
        source_kind = str(getattr(source_image, "source", "") or "")
        src_user = getattr(source_node, "image_user", None) if source_node else None
    except FBP_DATA_ERRORS:
        source_image = None
        source_kind = ""
        src_user = None

    if effect_modifiers is None:
        resolved_modifiers = []
        try:
            for modifier in plane.modifiers:
                if getattr(modifier, "type", "") != "NODES":
                    continue
                tagged = _fbp_geometry_effect_id_for_modifier(modifier)
                if tagged in FBP_FRAME_SYNC_GEOMETRY_EFFECT_IDS:
                    resolved_modifiers.append(modifier)
        except FBP_DATA_ERRORS:
            return False
    else:
        resolved_modifiers = list(effect_modifiers or ())
    if not resolved_modifiers:
        return False

    scene = scene or getattr(bpy.context, "scene", None)
    scene_frame = int(getattr(scene, "frame_current", 1))
    sequence_frame = (
        _fbp_geometry_image_frame(src_user, scene_frame)
        if source_kind in {"SEQUENCE", "MOVIE"} and src_user is not None
        else 1
    )
    synced = False
    plane_changed = False

    for modifier in resolved_modifiers:
        node_group = getattr(modifier, "node_group", None)
        image_node = _fbp_alpha_image_node(node_group) if node_group else None
        if image_node is None:
            continue
        interface_inputs = _fbp_interface_inputs(node_group)
        changed = False
        try:
            image_input = _fbp_node_socket(getattr(image_node, "inputs", ()), "Image")
            if image_input is not None:
                if getattr(image_input, "default_value", None) is not source_image:
                    image_input.default_value = source_image
                    changed = True
            elif hasattr(image_node, "image") and getattr(image_node, "image", None) is not source_image:
                image_node.image = source_image
                changed = True

            is_text_matrix = bool(image_node.get("fbp_text_matrix_image_node", False))
            if source_node is not None:
                interpolation = "Closest" if is_text_matrix else getattr(source_node, "interpolation", None)
                extension = "EXTEND" if is_text_matrix else getattr(source_node, "extension", None)
                if interpolation is not None and getattr(image_node, "interpolation", None) != interpolation:
                    image_node.interpolation = interpolation
                    changed = True
                if extension is not None and getattr(image_node, "extension", None) != extension:
                    image_node.extension = extension
                    changed = True
                changed = _fbp_sync_geometry_plane_uv_sampling(
                    node_group, source_node, exclude=image_node
                ) or changed

            frame_input = _fbp_node_socket(getattr(image_node, "inputs", ()), "Frame")
            if frame_input is not None and not frame_input.is_linked and int(getattr(frame_input, "default_value", 0) or 0) != sequence_frame:
                frame_input.default_value = sequence_frame
                changed = True
            # Values stored on the modifier do not touch the node tree: tagging it
            # too makes Blender rebuild the whole graph at every frame.
            group_changed = changed
            if "Source Frame" in interface_inputs:
                changed = _fbp_set_modifier_input(
                    modifier, node_group, "Source Frame", sequence_frame, interface_inputs,
                ) or changed
            if "Stack Position" in interface_inputs:
                # Frame Stack derives one frame per slice from the playback position.
                changed = _fbp_sync_frame_stack_timing(rig, modifier, scene=scene) or changed

            if "Use Alpha Mask" in interface_inputs:
                changed = _fbp_set_modifier_input(
                    modifier,
                    node_group,
                    "Use Alpha Mask",
                    bool(source_image),
                    interface_inputs,
                ) or changed

            if group_changed:
                node_group.update_tag()
            if changed:
                plane_changed = True
            synced = bool(source_image) or synced or changed
        except FBP_DATA_ERRORS:
            continue
    if plane_changed:
        try:
            plane.update_tag()
        except FBP_DATA_ERRORS:
            pass
    return synced

def _fbp_owned_geometry_group(rig, effect_id, source_group, current=None):
    from .effect_shader_routing import fbp_tidy_effect_group
    plane = _fbp_plane(rig)
    if not plane or not source_group:
        return None
    effect_id = fbp_normalize_effect_id(effect_id)
    definition = fbp_effect_definition(effect_id)
    asset_id = str(definition.get("asset_id", "") or "")
    canonical_source = source_group
    try:
        if bool(source_group.get("fbp_private_effect_group", False)):
            canonical_source = next(
                iter(_fbp_effect_groups_by_asset(asset_id)), source_group
            )
    except FBP_DATA_ERRORS:
        canonical_source = source_group
    owner = str(getattr(plane, "name", "") or "")
    owner_id = _fbp_effect_stack_owner_id(rig)
    desired_name = f"{canonical_source.name} • {owner}"

    def matches(candidate):
        if candidate is None:
            return False
        try:
            if not bool(candidate.get("fbp_private_effect_group", False)):
                return False
            stored_owner_id = str(
                candidate.get(FBP_PRIVATE_EFFECT_OWNER_ID_KEY, "") or ""
            )
            if stored_owner_id:
                if stored_owner_id != owner_id:
                    return False
            elif str(candidate.get("fbp_effect_owner", "") or "") != owner:
                return False
            tagged_effect = fbp_normalize_effect_id(
                candidate.get("fbp_effect_id", "")
            )
            tagged_asset = str(candidate.get("fbp_effect_asset_id", "") or "")
            current_match = tagged_effect == effect_id and tagged_asset == asset_id
            quarantined_recovery = bool(candidate.get("fbp_quarantined", False)) and str(
                getattr(candidate, "name", "") or ""
            ).startswith(desired_name)
            return bool(
                current_match
                or (
                    quarantined_recovery
                    and _builtin_group_is_complete(candidate, definition)
                )
            )
        except FBP_DATA_ERRORS:
            return False

    candidate = current if matches(current) else None
    if candidate is None:
        for item in tuple(bpy.data.node_groups):
            if matches(item):
                candidate = item
                break
    if candidate is not None:
        if bool(candidate.get("fbp_quarantined", False)):
            candidate = _fbp_reactivate_private_effect_group(
                candidate,
                effect_id=effect_id,
                asset_id=asset_id,
                owner=owner,
                owner_id=owner_id,
                owner_kind="GEOMETRY",
                desired_name=desired_name,
            )
        if candidate is not None:
            _fbp_refresh_private_effect_group_identity(
                candidate,
                owner=owner,
                owner_id=owner_id,
                owner_kind="GEOMETRY",
                desired_name=desired_name,
            )
            # Effects with their own alpha-geometry contract already build and
            # sample a dedicated cutout mesh. Applying the generic alpha patch
            # would insert a second mask in front of that graph.
            if (
                not bool(definition.get("alpha_aware"))
                or bool(definition.get("requires_alpha_geometry_contract"))
                or _fbp_patch_alpha_mask(candidate)
            ):
                return candidate

    try:
        node_group = canonical_source.copy()
        node_group.name = desired_name
        node_group.use_fake_user = False
        node_group["fbp_effect_id"] = effect_id
        node_group["fbp_effect_asset_id"] = asset_id
        node_group["fbp_effect_schema_version"] = FBP_EFFECT_SCHEMA_VERSION
        node_group["fbp_effect_owner"] = owner
        node_group[FBP_PRIVATE_EFFECT_OWNER_ID_KEY] = owner_id
        node_group["fbp_private_effect_group"] = True
        if (
            bool(definition.get("alpha_aware"))
            and not bool(definition.get("requires_alpha_geometry_contract"))
        ):
            if not _fbp_patch_alpha_mask(node_group):
                _fbp_remove_node_group(node_group)
                return None
        fbp_tidy_effect_group(node_group, effect_id)
        return node_group
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not create alpha-aware effect group", exc)
        return None

def _fbp_find_owned_effect_material(rig, effect_id, label=""):
    plane = _fbp_plane(rig)
    owner = str(getattr(plane, "name", "") or "")
    effect_id = fbp_normalize_effect_id(effect_id)
    role = str(label or "")

    # Current materials use a deterministic name. Resolve that directly before
    # falling back to a global scan, which is costly during animated effects.
    if role and owner:
        try:
            candidate = bpy.data.materials.get(f"FBP {role} • {owner}")
            if (
                candidate
                and candidate.get("fbp_effect_material_owner", "") == owner
                and fbp_normalize_effect_id(candidate.get("fbp_effect_material_id", "")) == effect_id
            ):
                return candidate
        except FBP_DATA_ERRORS:
            pass

    for material in bpy.data.materials:
        try:
            if (
                material.get("fbp_effect_material_owner", "") == owner
                and fbp_normalize_effect_id(material.get("fbp_effect_material_id", "")) == effect_id
                and (not role or str(material.get("fbp_effect_material_role", "") or "") == role)
            ):
                return material
        except FBP_DATA_ERRORS:
            continue
    return None


def _fbp_ensure_owned_effect_material(rig, effect_id, label, color):
    """Create one lightweight solid material owned by an effect on one plane."""
    plane = _fbp_plane(rig)
    if not plane:
        return None
    owner = str(getattr(plane, "name", "") or "")
    effect_id = fbp_normalize_effect_id(effect_id)
    material = _fbp_find_owned_effect_material(rig, effect_id, label)
    if material is None:
        try:
            material = bpy.data.materials.new(name=f"FBP {label} • {owner}")
            material.use_fake_user = False
            material["fbp_owned"] = True
            material["fbp_effect_material_owner"] = owner
            material["fbp_effect_material_id"] = effect_id
            material["fbp_effect_material_role"] = str(label or "")
        except FBP_DATA_ERRORS as exc:
            fbp_warn(f"Could not create {label} material", exc)
            return None

    try:
        color = tuple(color)
        if not _fbp_effect_values_equal(getattr(material, "diffuse_color", ()), color):
            material.diffuse_color = color
        node_tree = material.node_tree
        if not node_tree:
            node_tree = material.node_tree
        nodes = node_tree.nodes
        links = node_tree.links
        principled = next(
            (node for node in nodes if getattr(node, "type", "") == "BSDF_PRINCIPLED"),
            None,
        )
        output = next(
            (node for node in nodes if getattr(node, "type", "") == "OUTPUT_MATERIAL"),
            None,
        )
        if principled is None:
            principled = nodes.new("ShaderNodeBsdfPrincipled")
            principled.name = "FBP Effect Material"
        if output is None:
            output = nodes.new("ShaderNodeOutputMaterial")
        base_color = _fbp_node_socket(principled.inputs, "Base Color")
        roughness = _fbp_node_socket(principled.inputs, "Roughness")
        metallic = _fbp_node_socket(principled.inputs, "Metallic")
        if base_color is not None and not _fbp_effect_values_equal(base_color.default_value, color):
            base_color.default_value = color
        if roughness is not None and not _fbp_effect_values_equal(roughness.default_value, 0.8):
            roughness.default_value = 0.8
        if metallic is not None and not _fbp_effect_values_equal(metallic.default_value, 0.0):
            metallic.default_value = 0.0
        surface = _fbp_node_socket(output.inputs, "Surface")
        bsdf = _fbp_node_socket(principled.outputs, "BSDF")
        if surface is not None and bsdf is not None:
            linked = (
                len(surface.links) == 1
                and surface.links[0].from_socket == bsdf
            )
            if not linked:
                for link in list(surface.links):
                    links.remove(link)
                links.new(bsdf, surface)
        if material.get("fbp_effect_material_owner", "") != owner:
            material["fbp_effect_material_owner"] = owner
        if fbp_normalize_effect_id(material.get("fbp_effect_material_id", "")) != effect_id:
            material["fbp_effect_material_id"] = effect_id
        role = str(label or "")
        if str(material.get("fbp_effect_material_role", "") or "") != role:
            material["fbp_effect_material_role"] = role
        try:
            if material.surface_render_method != "DITHERED":
                material.surface_render_method = "DITHERED"
            if material.use_transparency_overlap:
                material.use_transparency_overlap = False
        except FBP_DATA_ERRORS:
            pass
    except FBP_DATA_ERRORS as exc:
        fbp_warn(f"Could not update {label} material", exc)
    return material


def _fbp_ensure_attribute_color_material(
    rig,
    effect_id,
    role,
    attribute_name,
    *,
    emission_strength=0.0,
):
    """Create one instancer-attribute material for sampled source-image color."""
    plane = _fbp_plane(rig)
    if not plane:
        return None
    owner = str(getattr(plane, "name", "") or "")
    effect_id = fbp_normalize_effect_id(effect_id)
    role = str(role or "Sampled Color")
    attribute_name = str(attribute_name or "fbp_source_color")
    material = _fbp_find_owned_effect_material(rig, effect_id, role)
    if material is None:
        try:
            material = bpy.data.materials.new(name=f"FBP {role} • {owner}")
            material.use_fake_user = False
        except FBP_DATA_ERRORS as exc:
            fbp_warn(f"Could not create {role} material", exc)
            return None

    try:
        _fbp_set_attr_if_changed(material, "diffuse_color", (1.0, 1.0, 1.0, 1.0))
        _fbp_set_idprop_if_changed(material, "fbp_owned", True)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_owner", owner)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_id", effect_id)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_role", role)
        _fbp_set_idprop_if_changed(material, "fbp_attribute_color_name", attribute_name)
        node_tree = material.node_tree
        nodes = node_tree.nodes
        links = node_tree.links
        attribute = nodes.get("FBP Sampled Instance Color")
        principled = nodes.get("FBP Sampled Color Surface")
        output = nodes.get("FBP Sampled Color Output")
        structure_version = int(material.get("fbp_attribute_material_version", 0) or 0)
        if structure_version != 1 or attribute is None or principled is None or output is None:
            nodes.clear()
            attribute = nodes.new("ShaderNodeAttribute")
            attribute.name = "FBP Sampled Instance Color"
            attribute.label = "Sampled Source Color"
            principled = nodes.new("ShaderNodeBsdfPrincipled")
            principled.name = "FBP Sampled Color Surface"
            output = nodes.new("ShaderNodeOutputMaterial")
            output.name = "FBP Sampled Color Output"
            attribute.location = (-420.0, 40.0)
            principled.location = (-140.0, 40.0)
            output.location = (160.0, 40.0)
            links.new(attribute.outputs["Color"], principled.inputs["Base Color"])
            emission_color = _fbp_node_socket(principled.inputs, "Emission Color")
            if emission_color is not None:
                links.new(attribute.outputs["Color"], emission_color)
            links.new(principled.outputs["BSDF"], output.inputs["Surface"])
            material["fbp_attribute_material_version"] = 1

        _fbp_set_attr_if_changed(attribute, "attribute_name", attribute_name)
        if hasattr(attribute, "attribute_type"):
            _fbp_set_attr_if_changed(attribute, "attribute_type", "INSTANCER")
        roughness = _fbp_node_socket(principled.inputs, "Roughness")
        metallic = _fbp_node_socket(principled.inputs, "Metallic")
        emission = _fbp_node_socket(principled.inputs, "Emission Strength")
        _fbp_set_socket_default_if_changed(roughness, 0.55)
        _fbp_set_socket_default_if_changed(metallic, 0.0)
        _fbp_set_socket_default_if_changed(
            emission, max(0.0, float(emission_strength or 0.0))
        )
        _fbp_set_attr_if_changed(material, "surface_render_method", "DITHERED")
        _fbp_set_attr_if_changed(material, "use_transparency_overlap", False)
    except FBP_DATA_ERRORS as exc:
        fbp_warn(f"Could not update {role} sampled-color material", exc)
    return material


def _fbp_ensure_frame_stack_material(rig):
    """Shadeless material for Frame Stack slices and outline (see ``frame_stack``)."""
    try:
        from .frame_stack import fbp_frame_stack_material
        return fbp_frame_stack_material(rig)
    except ImportError:
        return None


def _fbp_ensure_knit_crochet_material(rig):
    """Wool material for Knit & Crochet, driven by per-stitch attributes.

    ``fbp_yarn_color`` is the sampled stitch colour and ``fbp_yarn_shading``
    carries Fuzz (sheen) and Self Light, so the material never needs a
    rebuild. Self Light is an emission lit by a fixed key direction, which
    keeps the twisted plies readable in unlit Frame By Plane scenes.
    """
    plane = _fbp_plane(rig)
    if not plane:
        return None
    owner = str(getattr(plane, "name", "") or "")
    role = "Knit & Crochet"
    material = _fbp_find_owned_effect_material(rig, FBP_EFFECT_KNIT_CROCHET, role)
    if material is None:
        try:
            material = bpy.data.materials.new(name=f"FBP {role} • {owner}")
            material.use_fake_user = False
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not create Knit & Crochet material", exc)
            return None
    try:
        _fbp_set_idprop_if_changed(material, "fbp_owned", True)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_owner", owner)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_id", FBP_EFFECT_KNIT_CROCHET)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_role", role)
        if int(material.get("fbp_yarn_material_version", 0) or 0) != 1:
            node_tree = material.node_tree
            nodes = node_tree.nodes
            links = node_tree.links
            nodes.clear()
            color = nodes.new("ShaderNodeAttribute")
            color.attribute_type = "INSTANCER"
            color.attribute_name = "fbp_yarn_color"
            color.location = (-900.0, 300.0)
            shading = nodes.new("ShaderNodeAttribute")
            shading.attribute_type = "INSTANCER"
            shading.attribute_name = "fbp_yarn_shading"
            shading.location = (-900.0, 0.0)
            split = nodes.new("ShaderNodeSeparateXYZ")
            split.location = (-680.0, 0.0)
            links.new(shading.outputs["Vector"], split.inputs[0])
            noise = nodes.new("ShaderNodeTexNoise")
            noise.location = (-900.0, -300.0)
            noise.inputs["Scale"].default_value = 600.0
            noise.inputs["Detail"].default_value = 4.0
            bump = nodes.new("ShaderNodeBump")
            bump.location = (-680.0, -300.0)
            bump.inputs["Strength"].default_value = 0.25
            links.new(noise.outputs["Fac"], bump.inputs["Height"])
            principled = nodes.new("ShaderNodeBsdfPrincipled")
            principled.location = (-420.0, 300.0)
            principled.inputs["Roughness"].default_value = 0.9
            principled.inputs["Sheen Roughness"].default_value = 0.45
            links.new(color.outputs["Color"], principled.inputs["Base Color"])
            links.new(split.outputs["X"], principled.inputs["Sheen Weight"])
            links.new(bump.outputs["Normal"], principled.inputs["Normal"])
            key = nodes.new("ShaderNodeVectorMath")
            key.operation = "DOT_PRODUCT"
            key.location = (-420.0, -200.0)
            key.inputs[1].default_value = (-0.35, 0.55, 0.76)
            links.new(bump.outputs["Normal"], key.inputs[0])
            lit = nodes.new("ShaderNodeMapRange")
            lit.location = (-200.0, -200.0)
            lit.inputs["From Min"].default_value = -0.2
            lit.inputs["To Min"].default_value = 0.25
            links.new(key.outputs["Value"], lit.inputs["Value"])
            lit_color = nodes.new("ShaderNodeVectorMath")
            lit_color.operation = "SCALE"
            lit_color.location = (20.0, -100.0)
            links.new(color.outputs["Color"], lit_color.inputs[0])
            links.new(lit.outputs["Result"], lit_color.inputs["Scale"])
            emission = nodes.new("ShaderNodeEmission")
            emission.location = (240.0, -100.0)
            links.new(lit_color.outputs["Vector"], emission.inputs["Color"])
            links.new(split.outputs["Y"], emission.inputs["Strength"])
            add = nodes.new("ShaderNodeAddShader")
            add.location = (460.0, 100.0)
            links.new(principled.outputs["BSDF"], add.inputs[0])
            links.new(emission.outputs["Emission"], add.inputs[1])
            output = nodes.new("ShaderNodeOutputMaterial")
            output.location = (680.0, 100.0)
            links.new(add.outputs["Shader"], output.inputs["Surface"])
            material["fbp_yarn_material_version"] = 1
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update Knit & Crochet material", exc)
    return material


def _fbp_sync_volume_output(node_tree, volume_node, output_node, enabled):
    """Connect volume shading only while it can contribute to the render."""
    if node_tree is None or volume_node is None or output_node is None:
        return False
    volume_input = _fbp_node_socket(output_node.inputs, "Volume")
    volume_output = _fbp_node_socket(volume_node.outputs, "Volume")
    if volume_input is None or volume_output is None:
        return False
    expected = None
    changed = False
    for link in tuple(volume_input.links):
        if bool(enabled) and link.from_socket == volume_output and expected is None:
            expected = link
            continue
        try:
            node_tree.links.remove(link)
            changed = True
        except FBP_DATA_ERRORS:
            pass
    if bool(enabled) and expected is None:
        try:
            node_tree.links.new(volume_output, volume_input)
            changed = True
        except FBP_DATA_ERRORS:
            pass
    return changed


def _fbp_ensure_glass_material(rig):
    """Create and synchronize the Broken Glass refractive material."""
    plane = _fbp_plane(rig)
    if not plane:
        return None
    owner = str(getattr(plane, "name", "") or "")
    role = "Broken Glass"
    material = _fbp_find_owned_effect_material(rig, FBP_EFFECT_GLASS, role)
    if material is None:
        # Reuse the material created by 6.10's former Glass effect so upgrading
        # a file does not leave a detached owned material behind.
        material = _fbp_find_owned_effect_material(rig, FBP_EFFECT_GLASS, "Glass")
        if material is not None:
            try:
                material["fbp_effect_material_role"] = role
                material.name = f"FBP {role} • {owner}"
            except FBP_DATA_ERRORS:
                pass
    if material is None:
        try:
            material = bpy.data.materials.new(name=f"FBP {role} • {owner}")
            material.use_fake_user = False
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not create Broken Glass material", exc)
            return None

    try:
        _fbp_set_idprop_if_changed(material, "fbp_owned", True)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_owner", owner)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_id", FBP_EFFECT_GLASS)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_role", role)
        node_tree = material.node_tree
        nodes = node_tree.nodes
        links = node_tree.links
        required = (
            "FBP Glass Source Color", "FBP Glass Alpha", "FBP Glass Height",
            "FBP Glass Normal", "FBP Glass Tint",
            "FBP Glass Source Mix", "FBP Glass Edge Fresnel", "FBP Glass Edge Facing Invert",
            "FBP Glass Edge Tint Strength", "FBP Glass Edge Tint Mix",
            "FBP Glass Normal Map", "FBP Glass Bump",
            "FBP Glass Normal Select", "FBP Glass Volume Absorption",
            "FBP Glass Surface", "FBP Glass Transparent", "FBP Glass Alpha Mix",
            "FBP Glass Output",
        )
        structure_version = int(material.get("fbp_glass_material_version", 0) or 0)
        if structure_version != 6 or any(nodes.get(name) is None for name in required):
            nodes.clear()
            source_color = nodes.new("ShaderNodeAttribute")
            source_color.name = "FBP Glass Source Color"
            source_color.attribute_name = "fbp_glass_color"
            alpha = nodes.new("ShaderNodeAttribute")
            alpha.name = "FBP Glass Alpha"
            alpha.attribute_name = "fbp_glass_alpha"
            height = nodes.new("ShaderNodeAttribute")
            height.name = "FBP Glass Height"
            height.attribute_name = "fbp_glass_height"
            normal = nodes.new("ShaderNodeAttribute")
            normal.name = "FBP Glass Normal"
            normal.attribute_name = "fbp_glass_normal"
            tint = nodes.new("ShaderNodeRGB")
            tint.name = "FBP Glass Tint"
            source_mix = nodes.new("ShaderNodeMixRGB")
            source_mix.name = "FBP Glass Source Mix"
            source_mix.blend_type = "MIX"
            edge_fresnel = nodes.new("ShaderNodeLayerWeight")
            edge_fresnel.name = "FBP Glass Edge Fresnel"
            edge_inverse = nodes.new("ShaderNodeMath")
            edge_inverse.name = "FBP Glass Edge Facing Invert"
            edge_inverse.operation = "SUBTRACT"
            edge_inverse.inputs[0].default_value = 1.0
            edge_strength = nodes.new("ShaderNodeMath")
            edge_strength.name = "FBP Glass Edge Tint Strength"
            edge_strength.operation = "MULTIPLY"
            edge_mix = nodes.new("ShaderNodeMixRGB")
            edge_mix.name = "FBP Glass Edge Tint Mix"
            edge_mix.blend_type = "MIX"
            normal_map = nodes.new("ShaderNodeNormalMap")
            normal_map.name = "FBP Glass Normal Map"
            normal_map.space = "TANGENT"
            bump = nodes.new("ShaderNodeBump")
            bump.name = "FBP Glass Bump"
            normal_select = nodes.new("ShaderNodeMixRGB")
            normal_select.name = "FBP Glass Normal Select"
            normal_select.blend_type = "MIX"
            # Principled transmission is shared by Eevee and Cycles in Blender
            # 5.2. It gives Broken Glass a useful real-time preview while Cycles
            # remains available for physically accurate background refraction.
            glass = nodes.new("ShaderNodeBsdfPrincipled")
            glass.name = "FBP Glass Surface"
            glass.inputs["Transmission Weight"].default_value = 1.0
            glass.inputs["Thin Wall"].default_value = False
            absorption = nodes.new("ShaderNodeVolumeAbsorption")
            absorption.name = "FBP Glass Volume Absorption"
            transparent = nodes.new("ShaderNodeBsdfTransparent")
            transparent.name = "FBP Glass Transparent"
            mix = nodes.new("ShaderNodeMixShader")
            mix.name = "FBP Glass Alpha Mix"
            output = nodes.new("ShaderNodeOutputMaterial")
            output.name = "FBP Glass Output"

            source_color.location = (-900.0, 300.0)
            alpha.location = (-650.0, -520.0)
            height.location = (-900.0, -120.0)
            normal.location = (-900.0, 40.0)
            tint.location = (-900.0, 520.0)
            source_mix.location = (-380.0, 360.0)
            edge_fresnel.location = (-380.0, 600.0)
            edge_inverse.location = (-160.0, 600.0)
            edge_strength.location = (40.0, 600.0)
            edge_mix.location = (260.0, 440.0)
            normal_map.location = (-620.0, 20.0)
            bump.location = (-360.0, -80.0)
            normal_select.location = (-80.0, 20.0)
            glass.location = (520.0, 260.0)
            absorption.location = (520.0, -40.0)
            transparent.location = (520.0, -240.0)
            mix.location = (760.0, 160.0)
            output.location = (1020.0, 160.0)

            links.new(tint.outputs["Color"], source_mix.inputs[1])
            # Source Color = 1 must mean the unmodified source, not source ×
            # Tint. The old multiply made Tint permanently visible at 100%.
            links.new(source_color.outputs["Color"], source_mix.inputs[2])
            links.new(edge_fresnel.outputs["Facing"], edge_inverse.inputs[1])
            links.new(edge_inverse.outputs[0], edge_strength.inputs[0])
            links.new(edge_strength.outputs[0], edge_mix.inputs[0])
            links.new(source_mix.outputs["Color"], edge_mix.inputs[1])
            links.new(tint.outputs["Color"], edge_mix.inputs[2])
            links.new(edge_mix.outputs["Color"], glass.inputs["Base Color"])
            links.new(normal.outputs["Color"], normal_map.inputs["Color"])
            links.new(height.outputs["Fac"], bump.inputs["Height"])
            links.new(bump.outputs["Normal"], normal_select.inputs[1])
            links.new(normal_map.outputs["Normal"], normal_select.inputs[2])
            links.new(normal_select.outputs["Color"], glass.inputs["Normal"])
            links.new(tint.outputs["Color"], absorption.inputs["Color"])
            links.new(alpha.outputs["Fac"], mix.inputs[0])
            links.new(transparent.outputs["BSDF"], mix.inputs[1])
            links.new(glass.outputs["BSDF"], mix.inputs[2])
            links.new(mix.outputs["Shader"], output.inputs["Surface"])
            links.new(absorption.outputs["Volume"], output.inputs["Volume"])
            material["fbp_glass_material_version"] = 6
            organize_node_tree(node_tree)

        tint = tuple(getattr(rig, "fbp_glass_tint", (0.72, 0.92, 1.0, 1.0)))
        source_factor = max(0.0, min(1.0, float(getattr(rig, "fbp_glass_source_color", 0.35) or 0.0)))
        tint_weight = 1.0 - source_factor
        roughness = max(0.0, min(1.0, float(getattr(rig, "fbp_glass_roughness", 0.12) or 0.0)))
        ior = max(1.0, float(getattr(rig, "fbp_glass_ior", 1.45) or 1.45))
        edge_tint = max(0.0, min(1.0, float(getattr(rig, "fbp_glass_edge_tint", 0.55) or 0.0)))
        absorption_density = max(0.0, float(getattr(rig, "fbp_glass_absorption", 0.35) or 0.0))
        tint_node = nodes.get("FBP Glass Tint")
        source_mix = nodes.get("FBP Glass Source Mix")
        normal_map = nodes.get("FBP Glass Normal Map")
        bump = nodes.get("FBP Glass Bump")
        normal_select = nodes.get("FBP Glass Normal Select")
        edge_strength = nodes.get("FBP Glass Edge Tint Strength")
        absorption = nodes.get("FBP Glass Volume Absorption")
        glass = nodes.get("FBP Glass Surface")
        _fbp_set_socket_default_if_changed(tint_node.outputs["Color"], tint)
        _fbp_set_socket_default_if_changed(source_mix.inputs[0], source_factor)
        _fbp_set_socket_default_if_changed(normal_map.inputs["Strength"], 0.0)
        _fbp_set_socket_default_if_changed(normal_select.inputs[0], 0.0)
        # Shards are flat triangles, so there is no crack height to bump.
        _fbp_set_socket_default_if_changed(bump.inputs["Strength"], 0.0)
        _fbp_set_socket_default_if_changed(bump.inputs["Distance"], 0.1)
        _fbp_set_socket_default_if_changed(edge_strength.inputs[1], edge_tint * tint_weight)
        # At Source Color 100%, Tint is absent from both the surface and the
        # volume. Otherwise absorption would keep a residual color cast.
        _fbp_set_socket_default_if_changed(absorption.inputs["Density"], absorption_density * tint_weight)
        _fbp_set_socket_default_if_changed(glass.inputs["Roughness"], roughness)
        _fbp_set_socket_default_if_changed(glass.inputs["IOR"], ior)
        glass_thickness = max(
            0.0, float(getattr(rig, "fbp_glass_thickness", 0.0) or 0.0)
        )
        _fbp_sync_volume_output(
            node_tree,
            absorption,
            nodes.get("FBP Glass Output"),
            absorption_density * tint_weight > 1.0e-6 and glass_thickness > 1.0e-6,
        )
        _fbp_set_attr_if_changed(
            material,
            "diffuse_color",
            tuple(
                (float(tint[index]) * tint_weight) + source_factor
                for index in range(3)
            ) + ((float(tint[3]) * tint_weight) + source_factor,),
        )
        _fbp_set_attr_if_changed(material, "surface_render_method", "DITHERED")
        _fbp_set_attr_if_changed(material, "use_transparency_overlap", False)
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update Broken Glass material", exc)
    return material


# Value node in the Crystal material: (rig property, default, minimum).
CRYSTAL_LENS_CONTROLS = {
    "FBP Crystal Lens Stretch": ("fbp_crystal_lens_stretch", 0.8, -0.9),
    "FBP Crystal Lens Wave": ("fbp_crystal_lens_wave", 0.3, 0.0),
    "FBP Crystal Lens Facets": ("fbp_crystal_lens_facets", 0.08, 0.0),
    "FBP Crystal Lens Facet Size": ("fbp_crystal_lens_facet_size", 0.3, 0.001),
    "FBP Crystal Lens Edge": ("fbp_crystal_lens_edge", 0.3, -10.0),
    "FBP Crystal Lens Distance": ("fbp_crystal_lens_distance", 0.5, 0.001),
    "FBP Crystal Lens Roughness": ("fbp_crystal_roughness", 0.1, 0.0),
    "FBP Crystal Lens IOR": ("fbp_crystal_ior", 1.47, 1.0),
}
# Index of refraction of the lens itself. Far below 1, every bend needs only a
# slight tilt from the view direction; a strong tilt against the relief would be
# "corrected" by Cycles and scatter the image. The visible IOR only drives the
# strength of the reflections.
CRYSTAL_LENS_IOR = 0.25


def _fbp_build_crystal_lens(node_tree, color):
    """Bend what is behind the crystal by an amount the artist chooses.

    Real refraction follows every bump of the relief and turns a character into
    confetti. Here the shift of the image is built first, in the plane of the
    crystal: a stretch along the long axis, waves, facet jumps and a pull at the
    bevel. The refraction normal is then solved for the ray that lands there on
    a plane ``Distance`` behind: Snell's law gives ``normal ~ ior * T - I``.
    Reflections keep the relief normal, so the surface still sparkles.
    """
    nodes, links = node_tree.nodes, node_tree.links
    place = [0]

    def new(node_type, label):
        node = nodes.new(node_type)
        node.label = label
        node.location = (-2600.0 + 200.0 * (place[0] % 13), -500.0 - 220.0 * (place[0] // 13))
        place[0] += 1
        return node

    def feed(socket, value):
        if isinstance(value, bpy.types.NodeSocket):
            links.new(value, socket)
        else:
            socket.default_value = value

    def math(operation, label, *values):
        node = new("ShaderNodeMath", label)
        node.operation = operation
        for socket, value in zip(node.inputs, values):
            feed(socket, value)
        return node.outputs[0]

    def vector(operation, label, first, second=None, *, scale=None):
        node = new("ShaderNodeVectorMath", label)
        node.operation = operation
        feed(node.inputs[0], first)
        if second is not None:
            feed(node.inputs[1], second)
        if scale is not None:
            feed(node.inputs["Scale"], scale)
        return node.outputs["Value" if operation == "DOT_PRODUCT" else "Vector"]

    def attribute(name, label):
        node = new("ShaderNodeAttribute", label)
        node.attribute_name = name
        return node.outputs["Vector"]

    control = {}
    for name, (_prop, default, _minimum) in CRYSTAL_LENS_CONTROLS.items():
        node = new("ShaderNodeValue", name.removeprefix("FBP Crystal "))
        node.name = name
        node.outputs[0].default_value = default
        control[name.removeprefix("FBP Crystal Lens ")] = node.outputs[0]

    lens_position = attribute("fbp_crystal_local", "Crystal Local")
    local = vector("MULTIPLY", "Local Position", lens_position, (1.0, 1.0, 0.0))
    axis = attribute("fbp_crystal_axis", "Crystal Axis")
    across = vector("CROSS_PRODUCT", "Short Axis", (0.0, 0.0, 1.0), axis)
    along_position = vector("DOT_PRODUCT", "Along", local, axis)
    across_position = vector("DOT_PRODUCT", "Across", local, across)

    # Squash and stretch: longer one way, thinner the other.
    amount = math("ADD", "Stretch Factor", control["Stretch"], 1.0)
    along_shift = math("MULTIPLY", "Stretch Shift", along_position, math("SUBTRACT", "Stretch Lookup", math("DIVIDE", "Stretch Inverse", 1.0, amount), 1.0))
    across_shift = math("MULTIPLY", "Squash Shift", across_position, math("SUBTRACT", "Squash Lookup", math("POWER", "Squash Root", amount, 0.5), 1.0))

    # Waves run along the crystal and sway the image across it.
    wave_position = new("ShaderNodeCombineXYZ", "Wave Position")
    links.new(math("MULTIPLY", "Wave Length", along_position, 3.0), wave_position.inputs["X"])
    links.new(across_position, wave_position.inputs["Y"])
    noise = new("ShaderNodeTexNoise", "Wave")
    noise.inputs["Scale"].default_value = 1.0
    noise.inputs["Detail"].default_value = 0.0
    links.new(wave_position.outputs[0], noise.inputs["Vector"])
    wave = vector("SUBTRACT", "Centred Wave", noise.outputs["Color"], (0.5, 0.5, 0.5))
    wave_parts = new("ShaderNodeSeparateXYZ", "Wave Parts")
    links.new(wave, wave_parts.inputs[0])
    along_shift = math("MULTIPLY_ADD", "Along Shift", wave_parts.outputs["Y"], control["Wave"], along_shift)
    across_wave = math("MULTIPLY", "Sway", control["Wave"], 2.0)
    across_shift = math("MULTIPLY_ADD", "Across Shift", wave_parts.outputs["X"], across_wave, across_shift)

    # Every facet shows its own displaced piece of the image.
    cells = new("ShaderNodeTexVoronoi", "Facets")
    cells.voronoi_dimensions = "2D"
    links.new(local, cells.inputs["Vector"])
    links.new(math("DIVIDE", "Facet Frequency", 1.0, control["Facet Size"]), cells.inputs["Scale"])
    facet = vector("SCALE", "Facet Shift", vector("SUBTRACT", "Centred Facet", cells.outputs["Color"], (0.5, 0.5, 0.5)), scale=control["Facets"])
    edge = vector("SCALE", "Edge Shift", attribute("fbp_crystal_edge", "Crystal Edge"), scale=math("MULTIPLY", "Edge Amount", control["Edge"], -0.5))

    shift = vector("ADD", "Stretch and Squash", vector("SCALE", "Along Vector", axis, scale=along_shift), vector("SCALE", "Across Vector", across, scale=across_shift))
    shift = vector("ADD", "With Edge", vector("ADD", "With Facets", shift, facet), edge)
    shift = vector("MULTIPLY", "Flat Shift", shift, (1.0, 1.0, 0.0))

    def to_world(kind, label, value):
        node = new("ShaderNodeVectorTransform", label)
        node.vector_type = kind
        node.convert_from, node.convert_to = "OBJECT", "WORLD"
        # By name: Blender 5.3.0 lists another socket before Vector.
        feed(node.inputs["Vector"], value)
        return node.outputs[0]

    shift = to_world("VECTOR", "World Shift", shift)
    plane_normal = vector("NORMALIZE", "Plane Normal", to_world("NORMAL", "World Plane Normal", (0.0, 0.0, 1.0)))
    geometry = new("ShaderNodeNewGeometry", "Surface")
    view = vector("SCALE", "View Ray", geometry.outputs["Incoming"], scale=-1.0)
    facing = math("MAXIMUM", "Safe Facing", math("ABSOLUTE", "Facing", vector("DOT_PRODUCT", "View Facing", view, plane_normal)), 0.05)
    # Bumps start closer to the camera: count their height, or each would aim
    # at a slightly different spot.
    height = vector("DOT_PRODUCT", "Relief Height", to_world("VECTOR", "World Relief", vector("MULTIPLY", "Relief", lens_position, (0.0, 0.0, 1.0))), plane_normal)
    travel = math("MAXIMUM", "Safe Distance", math("ADD", "Distance From Relief", control["Distance"], height), 0.001)
    reach = vector("SCALE", "Straight Ray", view, scale=math("DIVIDE", "Ray Length", travel, facing))
    target = vector("NORMALIZE", "Bent Ray", vector("ADD", "Bent Target", reach, shift))
    lens_normal = vector("NORMALIZE", "Lens Normal", vector("SUBTRACT", "Snell Normal", vector("SCALE", "Ray Inside", target, scale=CRYSTAL_LENS_IOR), view))

    refraction = new("ShaderNodeBsdfRefraction", "Bent Image")
    links.new(color, refraction.inputs["Color"])
    links.new(math("MULTIPLY", "Image Roughness", control["Roughness"], 0.25), refraction.inputs["Roughness"])
    refraction.inputs["IOR"].default_value = CRYSTAL_LENS_IOR
    links.new(lens_normal, refraction.inputs["Normal"])
    gloss = new("ShaderNodeBsdfAnisotropic", "Sparkle")
    links.new(control["Roughness"], gloss.inputs["Roughness"])
    fresnel = new("ShaderNodeFresnel", "Reflection Strength")
    links.new(control["IOR"], fresnel.inputs["IOR"])
    front = new("ShaderNodeMixShader", "Front Surface")
    links.new(fresnel.outputs[0], front.inputs[0])
    links.new(refraction.outputs[0], front.inputs[1])
    links.new(gloss.outputs[0], front.inputs[2])
    # The ray is aimed once, where it enters: another bump of the relief, its
    # back or the back of a closed volume lets it through unchanged.
    path = new("ShaderNodeLightPath", "Ray")
    passed = math("MAXIMUM", "Already Bent", geometry.outputs["Backfacing"], path.outputs["Transmission Depth"])
    clear = new("ShaderNodeBsdfTransparent", "Back Surface")
    lens = new("ShaderNodeMixShader", "Lens")
    # A bend that would leave through the same side of a steep slope has nowhere
    # to go and would render black.
    escape = vector("DOT_PRODUCT", "Ray Against Surface", target, geometry.outputs["True Normal"])
    passed = math("MAXIMUM", "No Way Through", passed, math("GREATER_THAN", "Ray Escapes", escape, -0.02))
    links.new(math("MINIMUM", "Pass Through", passed, 1.0), lens.inputs[0])
    links.new(front.outputs[0], lens.inputs[1])
    links.new(clear.outputs[0], lens.inputs[2])
    return lens.outputs[0]


def _fbp_sync_crystal_eevee_lens(material, enabled):
    """Let Eevee trace the bent ray once; Cycles ignores both settings.

    Without a thickness Eevee guesses one from the object and bends the ray a
    second time where it leaves, which undoes the aim of the lens.
    """
    _fbp_set_attr_if_changed(material, "use_raytrace_refraction", enabled)
    nodes = material.node_tree.nodes
    thickness = nodes["FBP Crystal Output"].inputs.get("Thickness")
    if thickness is None or bool(thickness.is_linked) == enabled:
        return
    if enabled:
        material.node_tree.links.new(nodes["FBP Crystal Lens Thickness"].outputs[0], thickness)
    else:
        for link in tuple(thickness.links):
            material.node_tree.links.remove(link)


def _fbp_ensure_crystal_material(rig):
    """Create one source-colored refractive Crystal material per layer."""
    plane = _fbp_plane(rig)
    if not plane:
        return None
    owner = str(getattr(plane, "name", "") or "")
    role = "Crystal"
    material = _fbp_find_owned_effect_material(rig, FBP_EFFECT_CRYSTAL, role)
    if material is None:
        try:
            material = bpy.data.materials.new(name=f"FBP {role} • {owner}")
            material.use_fake_user = False
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not create Crystal material", exc)
            return None

    try:
        _fbp_set_idprop_if_changed(material, "fbp_owned", True)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_owner", owner)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_id", FBP_EFFECT_CRYSTAL)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_role", role)
        node_tree = material.node_tree
        nodes = node_tree.nodes
        links = node_tree.links
        required = (
            "FBP Crystal Source Color",
            "FBP Crystal Pattern", "FBP Crystal Influence", "FBP Crystal Tint",
            "FBP Crystal Source Mix",
            "FBP Crystal Distortion Mask", "FBP Crystal Bump",
            "FBP Crystal Opaque Surface", "FBP Crystal Surface",
            "FBP Crystal Surface Mix", "FBP Crystal Absorption", "FBP Crystal Output",
            "FBP Crystal Lens Switch", "FBP Crystal Lens Thickness", *CRYSTAL_LENS_CONTROLS,
        )
        if (
            int(material.get("fbp_crystal_material_version", 0) or 0) != 7
            or any(nodes.get(name) is None for name in required)
        ):
            nodes.clear()
            source_color = nodes.new("ShaderNodeAttribute")
            source_color.name = "FBP Crystal Source Color"
            source_color.attribute_name = "fbp_crystal_color"
            pattern = nodes.new("ShaderNodeAttribute")
            pattern.name = "FBP Crystal Pattern"
            pattern.attribute_name = "fbp_crystal_pattern"
            influence = nodes.new("ShaderNodeAttribute")
            influence.name = "FBP Crystal Influence"
            influence.attribute_name = "fbp_crystal_influence"
            tint = nodes.new("ShaderNodeRGB")
            tint.name = "FBP Crystal Tint"
            source_mix = nodes.new("ShaderNodeMixRGB")
            source_mix.name = "FBP Crystal Source Mix"
            source_mix.blend_type = "MIX"
            distortion_mask = nodes.new("ShaderNodeMath")
            distortion_mask.name = "FBP Crystal Distortion Mask"
            distortion_mask.operation = "MULTIPLY"
            bump = nodes.new("ShaderNodeBump")
            bump.name = "FBP Crystal Bump"
            opaque = nodes.new("ShaderNodeBsdfPrincipled")
            opaque.name = "FBP Crystal Opaque Surface"
            opaque.inputs["Roughness"].default_value = 0.45
            glass = nodes.new("ShaderNodeBsdfPrincipled")
            glass.name = "FBP Crystal Surface"
            glass.inputs["Transmission Weight"].default_value = 1.0
            glass.inputs["Thin Wall"].default_value = False
            surface_mix = nodes.new("ShaderNodeMixShader")
            surface_mix.name = "FBP Crystal Surface Mix"
            absorption = nodes.new("ShaderNodeVolumeAbsorption")
            absorption.name = "FBP Crystal Absorption"
            output = nodes.new("ShaderNodeOutputMaterial")
            output.name = "FBP Crystal Output"

            source_color.location = (-760.0, 260.0)
            pattern.location = (-760.0, 40.0)
            influence.location = (-760.0, -180.0)
            tint.location = (-760.0, 480.0)
            source_mix.location = (-260.0, 360.0)
            distortion_mask.location = (-500.0, -120.0)
            bump.location = (-240.0, 20.0)
            opaque.location = (20.0, 480.0)
            glass.location = (20.0, 220.0)
            surface_mix.location = (280.0, 340.0)
            absorption.location = (20.0, -40.0)
            output.location = (540.0, 260.0)

            links.new(tint.outputs["Color"], source_mix.inputs[1])
            links.new(source_color.outputs["Color"], source_mix.inputs[2])
            links.new(source_mix.outputs["Color"], glass.inputs["Base Color"])
            links.new(source_color.outputs["Color"], opaque.inputs["Base Color"])
            links.new(pattern.outputs["Fac"], bump.inputs["Height"])
            links.new(influence.outputs["Fac"], distortion_mask.inputs[0])
            links.new(distortion_mask.outputs[0], bump.inputs["Strength"])
            links.new(bump.outputs["Normal"], glass.inputs["Normal"])
            links.new(tint.outputs["Color"], absorption.inputs["Color"])
            links.new(influence.outputs["Fac"], surface_mix.inputs[0])
            links.new(opaque.outputs["BSDF"], surface_mix.inputs[1])
            lens_switch = nodes.new("ShaderNodeMixShader")
            lens_switch.name = "FBP Crystal Lens Switch"
            lens_switch.location = (150.0, 120.0)
            lens_switch.inputs[0].default_value = 0.0
            thin = nodes.new("ShaderNodeValue")
            thin.name = "FBP Crystal Lens Thickness"
            thin.location = (280.0, 40.0)
            thin.outputs[0].default_value = 0.0
            links.new(glass.outputs["BSDF"], lens_switch.inputs[1])
            links.new(
                _fbp_build_crystal_lens(node_tree, source_mix.outputs["Color"]),
                lens_switch.inputs[2],
            )
            links.new(lens_switch.outputs["Shader"], surface_mix.inputs[2])
            links.new(surface_mix.outputs["Shader"], output.inputs["Surface"])
            links.new(absorption.outputs["Volume"], output.inputs["Volume"])
            material["fbp_crystal_material_version"] = 7
            organize_node_tree(node_tree)

        tint_value = tuple(getattr(rig, "fbp_crystal_tint", (0.48, 0.82, 1.0, 1.0)))
        _fbp_set_socket_default_if_changed(nodes["FBP Crystal Tint"].outputs["Color"], tint_value)
        source_factor = max(
            0.0, min(1.0, float(getattr(rig, "fbp_crystal_source_color", 0.4) or 0.0))
        )
        tint_weight = 1.0 - source_factor
        _fbp_set_socket_default_if_changed(nodes["FBP Crystal Source Mix"].inputs[0], source_factor)
        bump = nodes["FBP Crystal Bump"]
        _fbp_set_socket_default_if_changed(
            nodes["FBP Crystal Distortion Mask"].inputs[1],
            max(0.0, float(getattr(rig, "fbp_crystal_distortion", 0.8) or 0.0)),
        )
        _fbp_set_socket_default_if_changed(bump.inputs["Distance"], 0.1)
        glass = nodes["FBP Crystal Surface"]
        _fbp_set_socket_default_if_changed(
            glass.inputs["Roughness"],
            max(0.0, min(1.0, float(getattr(rig, "fbp_crystal_roughness", 0.1) or 0.0))),
        )
        _fbp_set_socket_default_if_changed(
            glass.inputs["IOR"],
            max(1.0, float(getattr(rig, "fbp_crystal_ior", 1.47) or 1.47)),
        )
        _fbp_set_socket_default_if_changed(
            nodes["FBP Crystal Lens Switch"].inputs[0],
            1.0 if bool(getattr(rig, "fbp_crystal_lens", False)) else 0.0,
        )
        _fbp_sync_crystal_eevee_lens(material, bool(getattr(rig, "fbp_crystal_lens", False)))
        for node_name, (prop_name, default, minimum) in CRYSTAL_LENS_CONTROLS.items():
            value = getattr(rig, prop_name, default)
            _fbp_set_socket_default_if_changed(
                nodes[node_name].outputs[0],
                max(minimum, float(default if value is None else value)),
            )
        # Thin Wall is an artistic choice: Blender 5.2's implementation changes
        # image distortion substantially, so never infer it from mesh thickness.
        # Volume absorption still requires an explicitly thick shell.
        crystal_thickness = max(
            0.0, float(getattr(rig, "fbp_crystal_thickness", 0.0) or 0.0)
        )
        _fbp_set_socket_default_if_changed(
            glass.inputs["Thin Wall"],
            bool(getattr(rig, "fbp_crystal_thin_wall", False)),
        )
        absorption_density = max(
            0.0, float(getattr(rig, "fbp_crystal_absorption", 0.7) or 0.0)
        ) * tint_weight if crystal_thickness > 1.0e-6 else 0.0
        absorption = nodes["FBP Crystal Absorption"]
        _fbp_set_socket_default_if_changed(absorption.inputs["Density"], absorption_density)
        _fbp_sync_volume_output(
            node_tree,
            absorption,
            nodes.get("FBP Crystal Output"),
            absorption_density > 1.0e-6 and crystal_thickness > 1.0e-6,
        )
        _fbp_set_attr_if_changed(
            material,
            "diffuse_color",
            tuple(
                (float(tint_value[index]) * tint_weight) + source_factor
                for index in range(3)
            ) + ((float(tint_value[3]) * tint_weight) + source_factor,),
        )
        _fbp_set_attr_if_changed(material, "surface_render_method", "DITHERED")
        _fbp_set_attr_if_changed(material, "use_transparency_overlap", False)
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update Crystal material", exc)
    return material


def _fbp_ensure_text_matrix_material(rig, color):
    """Return one lightweight per-cell-color material for Text Matrix.

    Geometry Nodes stores ``fbp_text_matrix_color`` on the instancing points.
    The shader reads it from the instancer while glyphs remain instances, and
    from geometry after Realize Instances transfers the attribute to the mesh.
    Emission preserves sampled RGB without one material per glyph or light tint.
    """
    plane = _fbp_plane(rig)
    if not plane:
        return None
    owner = str(getattr(plane, "name", "") or "")
    role = "Text Matrix Text"
    material = _fbp_find_owned_effect_material(rig, FBP_EFFECT_TEXT_MATRIX, role)
    if material is None:
        try:
            material = bpy.data.materials.new(name=f"FBP {role} • {owner}")
            material.use_fake_user = False
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not create Text Matrix material", exc)
            return None

    try:
        color = tuple(color)
        _fbp_set_attr_if_changed(material, "diffuse_color", color)
        _fbp_set_idprop_if_changed(material, "fbp_owned", True)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_owner", owner)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_id", FBP_EFFECT_TEXT_MATRIX)
        _fbp_set_idprop_if_changed(material, "fbp_effect_material_role", role)
        _fbp_set_idprop_if_changed(material, "fbp_text_matrix_color_attribute", "fbp_text_matrix_color")

        node_tree = material.node_tree
        nodes = node_tree.nodes
        links = node_tree.links
        structure_version = int(material.get("fbp_text_matrix_material_version", 0) or 0)
        attribute = nodes.get("FBP Text Matrix Color")
        emission = nodes.get("FBP Text Matrix Emission")
        output = nodes.get("FBP Text Matrix Output")
        color_linked = bool(
            attribute is not None
            and emission is not None
            and any(link.from_node == attribute and link.to_node == emission for link in links)
        )
        surface_linked = bool(
            emission is not None
            and output is not None
            and any(link.from_node == emission and link.to_node == output for link in links)
        )
        if (
            structure_version != 3
            or attribute is None
            or emission is None
            or output is None
            or not color_linked
            or not surface_linked
        ):
            nodes.clear()
            attribute = nodes.new("ShaderNodeAttribute")
            attribute.name = "FBP Text Matrix Color"
            attribute.label = "Per-cell Source Color"
            emission = nodes.new("ShaderNodeEmission")
            emission.name = "FBP Text Matrix Emission"
            emission.label = "Unlit Glyph Color"
            output = nodes.new("ShaderNodeOutputMaterial")
            output.name = "FBP Text Matrix Output"
            attribute.location = (-420.0, 40.0)
            emission.location = (-160.0, 40.0)
            output.location = (100.0, 40.0)
            links.new(attribute.outputs["Color"], emission.inputs["Color"])
            links.new(emission.outputs["Emission"], output.inputs["Surface"])
            material["fbp_text_matrix_material_version"] = 3

        _fbp_set_attr_if_changed(attribute, "attribute_name", "fbp_text_matrix_color")
        attribute_type = (
            "GEOMETRY"
            if bool(getattr(rig, "fbp_text_matrix_realize", False))
            else "INSTANCER"
        )
        _fbp_set_idprop_if_changed(material, "fbp_text_matrix_attribute_type", attribute_type)
        if hasattr(attribute, "attribute_type"):
            _fbp_set_attr_if_changed(attribute, "attribute_type", attribute_type)
        color_input = _fbp_node_socket(emission.inputs, "Color")
        strength_input = _fbp_node_socket(emission.inputs, "Strength")
        _fbp_set_socket_default_if_changed(color_input, color)
        _fbp_set_socket_default_if_changed(strength_input, 1.0)
        _fbp_set_attr_if_changed(material, "surface_render_method", "DITHERED")
        _fbp_set_attr_if_changed(material, "use_transparency_overlap", False)
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not configure Text Matrix source-color material", exc)
    return material


def _fbp_material_is_owned(material):
    try:
        return bool(material and material.get("fbp_owned", False))
    except FBP_DATA_ERRORS:
        return False


def _fbp_plane_source_material(rig):
    """Return the exact FBP-owned material evaluated by the animated mesh."""
    plane = _fbp_plane(rig)
    mesh = getattr(plane, "data", None) if plane else None
    materials = getattr(mesh, "materials", None) if mesh else None
    if not materials:
        return None

    try:
        if mesh.polygons:
            index = int(getattr(mesh.polygons[0], "material_index", 0) or 0)
            if 0 <= index < len(materials):
                material = materials[index]
                if _fbp_material_is_owned(material):
                    return material
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, IndexError):
        pass

    try:
        for material in materials:
            if _fbp_material_is_owned(material):
                return material
    except FBP_DATA_ERRORS:
        pass
    return None


def _fbp_geometry_composite_shader_tokens(rig, boundary_token):
    """Shader instances below one 3D row, in their mixed-stack order."""
    order = _fbp_mixed_effect_tokens(rig)
    if boundary_token not in order:
        return ()
    below = order[order.index(boundary_token) + 1:]
    # The Effect Stack is a conventional layer stack: evaluation starts at
    # the bottom and climbs upward.
    return tuple(
        token
        for token in reversed(below)
        if fbp_effect_definition(
            _fbp_effect_ref_effect_id(token)
        ).get("kind") == "SHADER"
    )


def _fbp_paired_sockets(source_sockets, target_sockets):
    """Yield ``(target, source)`` socket pairs that carry a default value.

    A node copy has the same sockets in the same order, so they pair by
    index. Name lookup is only the fallback: Math and Mix nodes repeat socket
    names (both Math operands are "Value"), and matching by name copied the
    first operand into the second.
    """
    try:
        source_list = tuple(source_sockets)
        target_list = tuple(target_sockets)
    except FBP_DATA_ERRORS:
        return
    same_layout = len(source_list) == len(target_list)
    for index, target in enumerate(target_list):
        if not hasattr(target, "default_value"):
            continue
        source = source_list[index] if same_layout else None
        if source is None or getattr(source, "identifier", None) != getattr(target, "identifier", None):
            source = _fbp_node_socket(source_sockets, str(getattr(target, "name", "") or ""))
        if source is None or not hasattr(source, "default_value"):
            continue
        yield target, source


# (owner id, boundary token) -> material name. Each hit is re-validated, so a
# stale entry (rename, Undo, file load) only costs one fallback scan.
_FBP_COMPOSITE_MATERIAL_INDEX = {}


def _fbp_composite_material_matches(material, owner_id, boundary_token):
    try:
        return (
            str(material.get("fbp_effect_composite_owner_id", "") or "") == owner_id
            and str(material.get("fbp_effect_composite_boundary", "") or "")
            == boundary_token
            and not bool(material.get("fbp_orphan_candidate", False))
        )
    except FBP_DATA_ERRORS:
        return False


def _fbp_find_composite_material(owner_id, boundary_token):
    """The live composite material for one stack boundary, or ``None``.

    Frame changes refresh every composite of every layer, so scanning all of
    ``bpy.data.materials`` per boundary grew with the square of the layer
    count. A small name index answers the common case directly.
    """
    key = (str(owner_id or ""), str(boundary_token or ""))
    name = _FBP_COMPOSITE_MATERIAL_INDEX.get(key)
    if name:
        material = bpy.data.materials.get(name)
        if material is not None and _fbp_composite_material_matches(material, *key):
            return material
        _FBP_COMPOSITE_MATERIAL_INDEX.pop(key, None)
    for material in tuple(bpy.data.materials):
        if _fbp_composite_material_matches(material, *key):
            if len(_FBP_COMPOSITE_MATERIAL_INDEX) > 4096:
                _FBP_COMPOSITE_MATERIAL_INDEX.clear()
            try:
                _FBP_COMPOSITE_MATERIAL_INDEX[key] = str(material.name)
            except FBP_DATA_ERRORS:
                pass
            return material
    return None


# Bump when the wiring below changes: saved composites are then built again.
_FBP_OWN_SURFACE_VERSION = 3


def _fbp_plane_uv_mapping(rig):
    """``(scale, offset)`` from the plane's local X/Y position to its UVs."""
    plane = _fbp_plane(rig)
    try:
        mesh = plane.data
        uvs = mesh.uv_layers.active.uv
        corners = [
            (tuple(mesh.vertices[loop.vertex_index].co), tuple(uvs[loop.index].vector))
            for loop in mesh.loops
        ]
        scale, offset = [], []
        for axis in (0, 1):
            low = min(corners, key=lambda item: item[0][axis])
            high = max(corners, key=lambda item: item[0][axis])
            span = high[0][axis] - low[0][axis]
            factor = (high[1][axis] - low[1][axis]) / span if abs(span) > 1.0e-9 else 0.0
            scale.append(round(factor, 6))
            offset.append(round(low[1][axis] - low[0][axis] * factor, 6))
        return tuple(scale), tuple(offset)
    except (*FBP_DATA_ERRORS, IndexError, ValueError):
        return (1.0, 1.0), (0.5, 0.5)


def _fbp_own_surface(rig, effect_id, socket_name):
    """Describe where image effects enter one generated material.

    ``color``: attribute with the piece's color, empty for a single picked
    color. ``uv``: attribute with the place on the drawing the piece stands
    for, empty to work it out from the position. ``solid``: the color was
    picked by the artist, so only the effects above touch it. ``current``: the
    piece shows the drawing of the current frame, so effects that read the
    layer image again can act on it.
    """
    definition = fbp_effect_definition(effect_id)
    surface = {"color": "", "uv": "", "uv_type": "GEOMETRY", "solid": False, "current": True, "slices": False}
    if socket_name == str(definition.get("attribute_material_socket", "") or ""):
        surface.update(
            color=str(definition.get("attribute_material_name", "") or "fbp_source_color"),
            uv=str(definition.get("attribute_material_uv_name", "") or ""),
            uv_type="INSTANCER",
        )
    elif effect_id == FBP_EFFECT_TEXT_MATRIX and socket_name == "Text Material":
        solid = not bool(getattr(rig, "fbp_text_matrix_use_source_color", True))
        surface.update(
            color="fbp_text_matrix_color",
            uv="fbp_text_matrix_uv",
            uv_type="GEOMETRY" if bool(getattr(rig, "fbp_text_matrix_realize", False)) else "INSTANCER",
            solid=solid,
            current=not solid,
        )
    elif effect_id == FBP_EFFECT_KNIT_CROCHET:
        surface.update(color="fbp_yarn_color", uv="fbp_yarn_uv", uv_type="INSTANCER")
    elif effect_id == FBP_EFFECT_GLASS:
        surface.update(color="fbp_glass_color", uv="UVMap")
    elif effect_id == FBP_EFFECT_CRYSTAL:
        surface.update(color="fbp_crystal_color", uv="UVMap")
    elif effect_id == FBP_EFFECT_FRAME_STACK:
        # Slices carry their own earlier frame, sampled per pixel.
        surface.update(current=False, slices=True)
    elif (effect_id, socket_name) in {
        (FBP_EFFECT_TEXT_MATRIX, "Background Material"),
        (FBP_EFFECT_CUTOUT_OUTLINE, "Outline Material"),
        (FBP_EFFECT_THICKNESS, "Side Material"),
    }:
        surface.update(solid=True, current=False, mapping=_fbp_plane_uv_mapping(rig))
    else:
        return None
    return surface


def _fbp_group_reads_layer_image(node_group):
    try:
        return any(bool(node.get("fbp_matrix_source_image_node", False)) for node in node_group.nodes)
    except FBP_DATA_ERRORS:
        return False


def _fbp_own_surface_shader_tokens(rig, boundary_token, surface):
    """Image effects one generated piece shows, bottom row first.

    The rows below and above both count: a stage further up only repaints the
    drawing, so the piece has to bring the rows above along.
    """
    from .effect_shader_routing import _fbp_shader_effect_nodes, _fbp_shader_node_token
    order = _fbp_mixed_effect_tokens(rig)
    if boundary_token not in order:
        return ()
    row = order.index(boundary_token)
    groups = None
    result = []
    for index in reversed(range(len(order))):
        definition = fbp_effect_definition(_fbp_effect_ref_effect_id(order[index]))
        if definition.get("kind") != "SHADER":
            continue
        if surface["solid"] and index > row and definition.get("stage") != "MASK":
            continue
        if not surface["current"]:
            if groups is None:
                groups = {
                    _fbp_shader_node_token(node): node.node_tree
                    for node in _fbp_shader_effect_nodes(_fbp_plane_source_material(rig))
                }
            if _fbp_group_reads_layer_image(groups.get(order[index])):
                continue
        result.append(order[index])
    return tuple(result)


def _fbp_wire_own_surface(material, source, surface, tokens):
    """Open a generated material where the UV, Color and Mask stages plug in.

    Named pass-through nodes mark the plugs (``_fbp_own_surface_node`` finds
    them); everything else of the material, shading included, is untouched.
    Returns the socket with the unmodified layer UV.
    """
    from .effect_shader_routing import _fbp_shader_image_node
    nodes, links = material.node_tree.nodes, material.node_tree.links
    definitions = [fbp_effect_definition(_fbp_effect_ref_effect_id(token)) for token in tokens]

    def add(kind, name, location, operation=""):
        node = nodes.new(kind)
        node.name = f"FBP Own Surface {name}"
        node.label = name
        node.location = location
        if operation:
            node.operation = operation
        return node

    def open_link(socket, kind, name, location):
        """Split every link leaving ``socket`` with an In and an Out node."""
        targets = [link.to_socket for link in socket.links]
        entry = add(kind, f"{name} In", location, "ADD")
        leave = add(kind, f"{name} Out", (location[0] + 220.0, location[1]), "ADD")
        for node in (entry, leave):
            node.inputs[1].default_value = (0.0, 0.0, 0.0) if kind == "ShaderNodeVectorMath" else 0.0
        links.new(socket, entry.inputs[0])
        links.new(entry.outputs[0], leave.inputs[0])
        for target in targets:
            links.new(leave.outputs[0], target)
        return entry

    # Frame Stack samples its atlas: the plugs are the ends of that sampling.
    stack = nodes.get("UV Parts") if surface["slices"] else None
    # A stored color belongs to the undistorted place on the drawing: effects
    # that move pixels need the drawing itself, its transparent areas included.
    source_image = (
        _fbp_shader_image_node(source)
        if stack is None and not surface["solid"]
        and any(definition.get("stage") == "UV" for definition in definitions)
        else None
    )
    attribute = next(
        (
            node for node in nodes
            if node.bl_idname == "ShaderNodeAttribute"
            and surface["color"] and node.attribute_name == surface["color"]
        ),
        None,
    )
    if stack is not None:
        color = nodes["Emission"].inputs["Color"].links[0].from_socket
    elif attribute is not None:
        color = attribute.outputs["Color"]
    else:
        solid = add("ShaderNodeRGB", "Solid", (-900.0, 300.0))
        color = solid.outputs[0]
        shader = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
        links.new(color, shader.inputs["Base Color"])
    color_in = open_link(color, "ShaderNodeVectorMath", "Color", (-700.0, 620.0))

    if stack is not None:
        alpha = nodes["Over"].inputs["Fac"].links[0].from_socket
        open_link(alpha, "ShaderNodeMath", "Alpha", (-700.0, -760.0))
    elif source_image is not None or any(
        definition.get("stage") == "MASK" or definition.get("alpha_output_socket")
        for definition in definitions
    ):
        output = next(node for node in nodes if node.type == "OUTPUT_MATERIAL")
        surface_link = output.inputs["Surface"].links[0].from_socket
        opaque = add("ShaderNodeValue", "Opaque", (-900.0, -760.0))
        opaque.outputs[0].default_value = 1.0
        transparent = add("ShaderNodeBsdfTransparent", "Transparent", (output.location.x, -300.0))
        mix = add("ShaderNodeMixShader", "Alpha Mix", (output.location.x, 320.0))
        links.new(transparent.outputs[0], mix.inputs[1])
        links.new(surface_link, mix.inputs[2])
        links.new(opaque.outputs[0], mix.inputs["Fac"])
        links.new(mix.outputs[0], output.inputs["Surface"])
        alpha_in = open_link(opaque.outputs[0], "ShaderNodeMath", "Alpha", (-700.0, -760.0))

    uv_out = add("ShaderNodeVectorMath", "UV Out", (-900.0, -360.0), "ADD")
    uv_out.inputs[1].default_value = (0.0, 0.0, 0.0)
    if stack is not None:
        uv = stack.inputs[0].links[0].from_socket
    elif surface["uv"]:
        uv_node = add("ShaderNodeAttribute", "UV", (-1300.0, -360.0))
        uv_node.attribute_name = surface["uv"]
        uv_node.attribute_type = surface["uv_type"]
        uv = uv_node.outputs["Vector"]
    else:
        # Outlines and side walls have no UV map: the position on the plane
        # gives the same coordinates.
        position = add("ShaderNodeTexCoord", "Position", (-1500.0, -360.0))
        place = add("ShaderNodeVectorMath", "UV From Position", (-1300.0, -360.0), "MULTIPLY_ADD")
        scale, offset = surface["mapping"]
        place.inputs[1].default_value = (*scale, 0.0)
        place.inputs[2].default_value = (*offset, 0.0)
        links.new(position.outputs["Object"], place.inputs[0])
        uv = place.outputs[0]
    links.new(uv, uv_out.inputs[0])

    if stack is not None:
        links.new(uv_out.outputs[0], stack.inputs[0])
    elif source_image is not None:
        image = nodes.new("ShaderNodeTexImage")
        image.name = "FBP Effect Boundary Source Image"
        image.label = "Layer Image"
        image.location = (-700.0, 120.0)
        image["fbp_native_sequence_node"] = True
        image.interpolation = source_image.interpolation
        image.extension = source_image.extension
        image.projection = source_image.projection
        links.new(uv_out.outputs[0], image.inputs["Vector"])
        links.new(image.outputs["Color"], color_in.inputs[0])
        links.new(image.outputs["Alpha"], alpha_in.inputs[0])
    return uv


def _fbp_sync_own_surface(material, base, source):
    """Mirror the live picked color and layer image into a generated material."""
    from .effect_shader_routing import _fbp_shader_image_node
    nodes = material.node_tree.nodes
    solid = nodes.get("FBP Own Surface Solid")
    if solid is not None:
        shader = next((node for node in base.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
        if shader is not None:
            _fbp_set_socket_default_if_changed(
                solid.outputs[0], tuple(shader.inputs["Base Color"].default_value)
            )
    image = nodes.get("FBP Effect Boundary Source Image")
    source_image = _fbp_shader_image_node(source)
    if image is None or source_image is None:
        return
    _fbp_set_attr_if_changed(image, "image", source_image.image)
    # The sequence timing is a curve on the layer material: copy it, so the
    # piece follows playback and renders without a refresh on every frame.
    _fbp_sync_private_offset_animation(source_image, material.node_tree, [image])
    _fbp_copy_shader_image_user(source_image, image)


def _fbp_geometry_composite_material(
    rig,
    effect_id,
    instance_id="",
    *,
    boundary_token_override="",
    desired_shader_tokens=None,
    base_material_override=None,
    surface=None,
):
    """Build the cumulative material consumed at one Mesh-effect boundary.

    ``surface`` describes a generated piece that keeps its own shading (see
    ``_fbp_own_surface``); without it the layer material is copied.
    """
    from .effect_shader_routing import _fbp_rebuild_shader_stage, _fbp_set_shader_stage_order, _fbp_shader_effect_id, _fbp_shader_effect_nodes, _fbp_shader_image_node, _fbp_shader_node_token
    source = _fbp_plane_source_material(rig)
    if source is None:
        return None
    base = base_material_override or source
    if getattr(base, "node_tree", None) is None:
        return None
    effect_id = fbp_normalize_effect_id(effect_id)
    instance_id = (
        str(instance_id or "") if _fbp_effect_uses_multi_instances(effect_id) else ""
    )
    boundary_token = str(boundary_token_override or "") or _fbp_effect_ref(
        effect_id, instance_id
    )
    desired = (
        tuple(desired_shader_tokens)
        if desired_shader_tokens is not None
        else _fbp_geometry_composite_shader_tokens(rig, boundary_token)
    )
    owner_id = _fbp_effect_stack_owner_id(rig, ensure=True)
    signature = repr(
        (
            str(getattr(source, "name_full", getattr(source, "name", "")) or ""),
            str(getattr(base, "name_full", getattr(base, "name", "")) or ""),
            desired,
            _FBP_OWN_SURFACE_VERSION if surface else 0,
            tuple(sorted(surface.items())) if surface else (),
        )
    )
    existing = _fbp_find_composite_material(owner_id, boundary_token)

    if existing is not None:
        try:
            topology_matches = (
                str(existing.get("fbp_effect_composite_signature", "") or "")
                == signature
            )
        except FBP_DATA_ERRORS:
            topology_matches = False
        if topology_matches:
            # A Material copy owns its node instances. Mirror the live base
            # source (image frame, procedural colors, mappings and ramps)
            # before syncing the effect-group inputs.
            base_by_name = {
                str(getattr(node, "name", "") or ""): node
                for node in getattr(base.node_tree, "nodes", ())
            }
            for node in getattr(existing.node_tree, "nodes", ()):
                source_node = base_by_name.get(
                    str(getattr(node, "name", "") or "")
                )
                if (
                    source_node is None
                    or getattr(source_node, "bl_idname", "")
                    != getattr(node, "bl_idname", "")
                    # Effect group nodes are synced below, by stack token.
                    or _fbp_shader_effect_id(node)
                ):
                    continue
                try:
                    if hasattr(node, "image"):
                        _fbp_set_attr_if_changed(node, "image", source_node.image)
                        _fbp_set_attr_if_changed(node, "interpolation", source_node.interpolation)
                    for target_socket, source_socket in _fbp_paired_sockets(
                        getattr(source_node, "inputs", ()), getattr(node, "inputs", ())
                    ):
                        _fbp_copy_socket_default(source_socket, target_socket)
                    for target_socket, source_socket in _fbp_paired_sockets(
                        getattr(source_node, "outputs", ()), getattr(node, "outputs", ())
                    ):
                        _fbp_copy_socket_default(source_socket, target_socket)
                    source_ramp = getattr(source_node, "color_ramp", None)
                    target_ramp = getattr(node, "color_ramp", None)
                    if source_ramp is not None and target_ramp is not None:
                        while len(target_ramp.elements) < len(source_ramp.elements):
                            target_ramp.elements.new(0.5)
                        while len(target_ramp.elements) > len(source_ramp.elements):
                            target_ramp.elements.remove(target_ramp.elements[-1])
                        for source_element, target_element in zip(
                            source_ramp.elements, target_ramp.elements
                        ):
                            if target_element.position != source_element.position:
                                target_element.position = source_element.position
                            color = tuple(source_element.color)
                            if tuple(target_element.color) != color:
                                target_element.color = color
                        if target_ramp.interpolation != source_ramp.interpolation:
                            target_ramp.interpolation = source_ramp.interpolation
                except FBP_DATA_ERRORS:
                    continue
            source_nodes = {
                _fbp_shader_node_token(node): node
                for node in _fbp_shader_effect_nodes(source)
                if _fbp_shader_node_token(node)
            }
            mask_mute_changed = False
            for node in _fbp_shader_effect_nodes(existing):
                source_node = source_nodes.get(_fbp_shader_node_token(node))
                if source_node is None:
                    continue
                _fbp_copy_shader_instance_inputs(source_node, node)
                try:
                    if node.mute != bool(source_node.mute):
                        node.mute = bool(source_node.mute)
                        if fbp_effect_definition(_fbp_shader_effect_id(node)).get("stage") == "MASK":
                            mask_mute_changed = True
                except FBP_DATA_ERRORS:
                    pass
            if mask_mute_changed:
                # Hidden masks must leave the copied Mask Stack, as on the plane.
                _fbp_rebuild_shader_stage(existing, "MASK")
            _fbp_sync_own_surface(existing, base, source)
            return existing

    try:
        composite = base.copy()
        composite.name = (
            f"FBP Composite \u2022 {getattr(rig, 'name', 'Layer')} \u2022 "
            f"{fbp_effect_definition(effect_id).get('label', effect_id) or boundary_token}"
        )
        composite.use_fake_user = False
        composite["fbp_owned"] = True
        composite["fbp_effect_composite_owner_id"] = owner_id
        composite["fbp_effect_composite_boundary"] = boundary_token
        composite["fbp_effect_composite_signature"] = signature
        composite["fbp_effect_composite_source"] = str(
            getattr(source, "name_full", getattr(source, "name", "")) or ""
        )
        composite["fbp_effect_composite_base"] = str(
            getattr(base, "name_full", getattr(base, "name", "")) or ""
        )
        composite["fbp_effect_rig_owner"] = str(
            getattr(rig, "name", "") or ""
        )
        # A copied effect-owned base is a derived boundary material, not the
        # canonical owned material found and edited by its effect controls.
        for key in (
            "fbp_effect_material_owner",
            "fbp_effect_material_id",
            "fbp_effect_material_role",
        ):
            try:
                if key in composite:
                    del composite[key]
            except FBP_DATA_ERRORS:
                pass
        desired_set = set(desired)
        for node in list(_fbp_shader_effect_nodes(composite)):
            node_effect_id = _fbp_shader_effect_id(node)
            node_token = (
                _fbp_shader_node_token(node)
                if _fbp_effect_uses_multi_instances(node_effect_id)
                else node_effect_id
            )
            if node_token not in desired_set:
                composite.node_tree.nodes.remove(node)
        existing_tokens = {
            _fbp_shader_node_token(node)
            for node in _fbp_shader_effect_nodes(composite)
            if _fbp_shader_node_token(node)
        }
        source_nodes = {
            _fbp_shader_node_token(node): node
            for node in _fbp_shader_effect_nodes(source)
            if _fbp_shader_node_token(node)
        }
        for token in desired:
            if token in existing_tokens:
                continue
            source_node = source_nodes.get(token)
            if source_node is None:
                continue
            try:
                node = composite.node_tree.nodes.new("ShaderNodeGroup")
                node.node_tree = source_node.node_tree
                node.name = str(getattr(source_node, "name", "") or token)
                node.label = str(getattr(source_node, "label", "") or "")
                for key in source_node.keys():
                    node[key] = source_node[key]
                _fbp_copy_shader_instance_inputs(source_node, node)
                node.mute = bool(getattr(source_node, "mute", False))
                existing_tokens.add(token)
            except FBP_DATA_ERRORS:
                continue
        boundary_uv_source = None
        if surface:
            composite["fbp_own_surface"] = True
            boundary_uv_source = _fbp_wire_own_surface(
                composite, source, surface, desired
            )
            _fbp_sync_own_surface(composite, base, source)

        for stage in ("UV", "COLOR", "MASK"):
            stage_order = [
                token
                for token in desired
                if str(
                    fbp_effect_definition(
                        _fbp_effect_ref_effect_id(token)
                    ).get("stage", "")
                ) == stage
            ]
            _fbp_set_shader_stage_order(composite, stage, stage_order)
            _fbp_rebuild_shader_stage(
                composite,
                stage,
                source_override=(
                    boundary_uv_source if stage == "UV" else None
                ),
            )
        if existing is not None:
            existing["fbp_orphan_candidate"] = True
            existing["fbp_effect_composite_owner_id"] = ""
            existing["fbp_effect_composite_boundary"] = ""
        return composite
    except FBP_DATA_ERRORS as exc:
        fbp_warn(
            "Could not build the mixed-stack material composite",
            exc,
            event="effects.composite_material",
        )
        return source


def _fbp_geometry_material_bases(rig, effect_id):
    """Return native material sockets generated or replaced by a Mesh effect."""
    effect_id = fbp_normalize_effect_id(effect_id)
    definition = fbp_effect_definition(effect_id)
    result = []

    source_socket = str(definition.get("source_material_socket", "") or "")
    if source_socket:
        result.append((source_socket, _fbp_plane_source_material(rig)))

    attribute_socket = str(
        definition.get("attribute_material_socket", "") or ""
    )
    if attribute_socket:
        emission_property = str(
            definition.get("attribute_material_emission_property", "") or ""
        )
        emission_strength = (
            float(getattr(rig, emission_property, 0.0) or 0.0)
            if emission_property else 0.0
        )
        result.append((
            attribute_socket,
            _fbp_ensure_attribute_color_material(
                rig,
                effect_id,
                str(
                    definition.get(
                        "attribute_material_role",
                        definition.get("label", effect_id),
                    ) or effect_id
                ),
                str(
                    definition.get(
                        "attribute_material_name", "fbp_source_color"
                    ) or "fbp_source_color"
                ),
                emission_strength=emission_strength,
            ),
        ))

    if effect_id == FBP_EFFECT_TEXT_MATRIX:
        result.extend((
            (
                "Text Material",
                _fbp_ensure_text_matrix_material(
                    rig,
                    tuple(getattr(
                        rig,
                        "fbp_text_matrix_text_color",
                        (0.1, 1.0, 0.2, 1.0),
                    )),
                ),
            ),
            (
                "Background Material",
                _fbp_ensure_owned_effect_material(
                    rig,
                    effect_id,
                    "Text Matrix Background",
                    tuple(getattr(
                        rig,
                        "fbp_text_matrix_background_color",
                        (0.0, 0.0, 0.0, 1.0),
                    )),
                ),
            ),
        ))
    elif effect_id == FBP_EFFECT_FRAME_STACK:
        result.append(("Stack Material", _fbp_ensure_frame_stack_material(rig)))
    elif effect_id == FBP_EFFECT_KNIT_CROCHET:
        result.append(("Yarn Material", _fbp_ensure_knit_crochet_material(rig)))
    elif effect_id == FBP_EFFECT_GLASS:
        result.append(("Glass Material", _fbp_ensure_glass_material(rig)))
    elif effect_id == FBP_EFFECT_CRYSTAL:
        result.append(("Crystal Material", _fbp_ensure_crystal_material(rig)))
    elif effect_id == FBP_EFFECT_CUTOUT_OUTLINE:
        result.append((
            "Outline Material",
            _fbp_ensure_owned_effect_material(
                rig,
                effect_id,
                "Cutout Outline",
                tuple(getattr(rig, "fbp_cutout_outline_color", (0.02, 0.02, 0.02, 1.0))),
            ),
        ))
    elif (
        effect_id == FBP_EFFECT_THICKNESS
        and not bool(getattr(rig, "fbp_thickness_use_plane_colors", False))
        and getattr(rig, "fbp_thickness_side_material", None) is None
    ):
        # A side material the artist made is theirs: it is never copied.
        result.append((
            "Side Material",
            _fbp_ensure_owned_effect_material(
                rig,
                effect_id,
                "Extrude",
                tuple(getattr(rig, "fbp_thickness_side_color", (0.18, 0.12, 0.08, 1.0))),
            ),
        ))

    deduplicated = []
    seen = set()
    for socket_name, material in result:
        if not socket_name or material is None or socket_name in seen:
            continue
        seen.add(socket_name)
        deduplicated.append((socket_name, material))
    return tuple(deduplicated)


def _fbp_apply_geometry_material_composites(
    rig,
    modifier,
    effect_id,
    instance_id="",
):
    """Feed every generated-material socket the complete stack result below."""
    node_group = getattr(modifier, "node_group", None)
    if node_group is None:
        return False
    effect_id = fbp_normalize_effect_id(effect_id)
    instance_id = (
        str(instance_id or "")
        if _fbp_effect_uses_multi_instances(effect_id)
        else ""
    )
    boundary = _fbp_effect_ref(effect_id, instance_id)
    below = _fbp_geometry_composite_shader_tokens(rig, boundary)
    changed = False
    interface_inputs = _fbp_interface_inputs(node_group)
    for socket_name, base_material in _fbp_geometry_material_bases(
        rig, effect_id
    ):
        material = base_material
        surface = _fbp_own_surface(rig, effect_id, socket_name)
        desired = (
            _fbp_own_surface_shader_tokens(rig, boundary, surface) if surface else below
        )
        if desired:
            material = _fbp_geometry_composite_material(
                rig,
                effect_id,
                instance_id,
                boundary_token_override=(
                    f"{boundary}::MATERIAL::{socket_name}"
                ),
                desired_shader_tokens=desired,
                base_material_override=base_material,
                surface=surface,
            )
        if material is None:
            continue
        changed = _fbp_set_modifier_input(
            modifier,
            node_group,
            socket_name,
            material,
            interface_inputs,
        ) or changed
    return changed


_FBP_OWN_SURFACE_SOCKETS = {
    FBP_EFFECT_TEXT_MATRIX: ("Text Material", "Background Material"),
    FBP_EFFECT_KNIT_CROCHET: ("Yarn Material",),
    FBP_EFFECT_FRAME_STACK: ("Stack Material",),
    FBP_EFFECT_GLASS: ("Glass Material",),
    FBP_EFFECT_CRYSTAL: ("Crystal Material",),
    FBP_EFFECT_CUTOUT_OUTLINE: ("Outline Material",),
    FBP_EFFECT_THICKNESS: ("Side Material",),
}


def _fbp_own_surface_materials(rig):
    """Materials of the pieces the layer's mesh effects generate."""
    plane = _fbp_plane(rig, repair=False)
    source = _fbp_plane_source_material(rig)
    result = []
    for modifier in tuple(getattr(plane, "modifiers", ()) or ()):
        effect_id = _fbp_geometry_effect_id_for_modifier(modifier)
        node_group = getattr(modifier, "node_group", None)
        if not effect_id or node_group is None:
            continue
        attribute_socket = str(
            fbp_effect_definition(effect_id).get("attribute_material_socket", "") or ""
        )
        sockets = _FBP_OWN_SURFACE_SOCKETS.get(effect_id, ()) + (
            (attribute_socket,) if attribute_socket else ()
        )
        interface_inputs = _fbp_interface_inputs(node_group) if sockets else {}
        for socket_name in sockets:
            material = _fbp_modifier_input_get(modifier, interface_inputs.get(socket_name, ""))
            if material is not None and material != source and material not in result:
                result.append(material)
    return tuple(result)
