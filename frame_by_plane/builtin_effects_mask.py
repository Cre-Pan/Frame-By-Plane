"""Builders of the built-in mask shader effects.

Moved out of builtin_effects.py unchanged. builtin_effects re-exports these
builders, reloads this module with itself and dispatches to them from
``create_builtin_effect_group``.
"""

import bpy

from .builtin_effects import (
    _border_distances,
    _border_sockets,
    _Graph,
    _build_edge_distance_ring_inside,
    _build_edge_distance_ring_uvs,
    _create_track_matte,
    _finish_generated_mask,
    _group_io,
    _input,
    _internal_helper_group,
    _key_color_distance,
    _math,
    _mix_rgb,
    _node,
    _output,
    _smooth_threshold,
    _socket,
    _vector_math,
)


def _create_alpha_matte(name):
    return _create_track_matte(name, luma=False)


def _create_clipping_mask(name):
    return _create_track_matte(name, luma=False, source_opacity=True)


def _create_imported_mask(name):
    """Create an alpha mask sampled from an imported full-canvas grayscale PNG."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Mask Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    image = _node(group, "ShaderNodeTexImage", "Imported Layer Mask", -780, 120)
    image["fbp_imported_mask_image_node"] = True
    try:
        image.interpolation = "Linear"
        image.extension = "CLIP"
    except (AttributeError, TypeError, ValueError):
        pass
    bw = _node(group, "ShaderNodeRGBToBW", "Imported Mask Value", -560, 120)
    available = _math(group, "MULTIPLY", "Available Imported Mask", -360, 120, bw.outputs[0], inp.outputs["Use Mask Sample"])
    missing = _math(group, "SUBTRACT", "Missing Imported Mask", -360, -40, value_1=1.0, value_2=inp.outputs["Use Mask Sample"])
    source = _math(group, "ADD", "Imported Mask or Pass Through", -160, 80, available.outputs[0], missing.outputs[0])
    inverse = _math(group, "SUBTRACT", "Imported Mask Inverse", 20, -20, value_1=1.0, value_2=source.outputs[0])
    normal_weight = _math(group, "SUBTRACT", "Imported Mask Normal Weight", 20, 150, value_1=1.0, value_2=inp.outputs["Invert"])
    normal_part = _math(group, "MULTIPLY", "Imported Mask Normal", 200, 150, source.outputs[0], normal_weight.outputs[0])
    inverse_part = _math(group, "MULTIPLY", "Imported Mask Inverted", 200, -20, inverse.outputs[0], inp.outputs["Invert"])
    selected = _math(group, "ADD", "Selected Imported Mask", 380, 70, normal_part.outputs[0], inverse_part.outputs[0])
    factor_part = _math(group, "MULTIPLY", "Imported Mask Factor", 560, 100, selected.outputs[0], inp.outputs["Factor"])
    original_weight = _math(group, "SUBTRACT", "Imported Mask Original Weight", 560, -40, value_1=1.0, value_2=inp.outputs["Factor"])
    effective = _math(group, "ADD", "Effective Imported Mask", 740, 50, factor_part.outputs[0], original_weight.outputs[0])
    result = _math(group, "MULTIPLY", "Imported Mask Alpha", 920, 50, inp.outputs["Alpha In"], effective.outputs[0])

    links.new(inp.outputs["UV Vector"], image.inputs["Vector"])
    links.new(image.outputs["Color"], bw.inputs[0])
    links.new(result.outputs[0], out.inputs["Alpha Out"])
    links.new(effective.outputs[0], out.inputs["Mask Out"])
    group["fbp_imported_mask_contract_version"] = 1
    return group


def _create_luma_matte(name):
    return _create_track_matte(name, luma=True)


def _create_object_shape_mask(name, *, shape="SQUARE"):
    """Create an editable mesh-driven Shape Mask sampled in helper local space."""
    shape = str(shape or "SQUARE").upper()
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Use Mask Object", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Shape Min X", "INPUT", "NodeSocketFloat", default=-1.1)
    _socket(group, "Shape Max X", "INPUT", "NodeSocketFloat", default=1.1)
    _socket(group, "Shape Min Y", "INPUT", "NodeSocketFloat", default=-1.1)
    _socket(group, "Shape Max Y", "INPUT", "NodeSocketFloat", default=1.1)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Feather", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    coords = _node(group, "ShaderNodeTexCoord", "Shape Mask Coordinates", -1280, 260)
    coords["fbp_object_mask_coord_node"] = True
    separate = _node(group, "ShaderNodeSeparateXYZ", "Shape Mask XY", -1060, 260)
    map_x = _node(group, "ShaderNodeMapRange", "Shape Mask X to UV", -840, 360)
    map_y = _node(group, "ShaderNodeMapRange", "Shape Mask Y to UV", -840, 120)
    for mapper in (map_x, map_y):
        mapper.interpolation_type = "LINEAR"
        mapper.clamp = False
        mapper.inputs["To Min"].default_value = 0.0
        mapper.inputs["To Max"].default_value = 1.0
    combine = _node(group, "ShaderNodeCombineXYZ", "Shape Mask UV", -580, 260)
    image = _node(group, "ShaderNodeTexImage", "Editable Shape Mask SDF", -350, 260)
    image["fbp_object_mask_image_node"] = True
    try:
        image.interpolation = "Linear"
        image.extension = "CLIP"
    except (AttributeError, TypeError, ValueError):
        pass

    links.new(coords.outputs["Object"], separate.inputs[0])
    links.new(separate.outputs["X"], map_x.inputs["Value"])
    links.new(inp.outputs["Shape Min X"], map_x.inputs["From Min"])
    links.new(inp.outputs["Shape Max X"], map_x.inputs["From Max"])
    links.new(separate.outputs["Y"], map_y.inputs["Value"])
    links.new(inp.outputs["Shape Min Y"], map_y.inputs["From Min"])
    links.new(inp.outputs["Shape Max Y"], map_y.inputs["From Max"])
    links.new(map_x.outputs["Result"], combine.inputs["X"])
    links.new(map_y.outputs["Result"], combine.inputs["Y"])
    links.new(combine.outputs[0], image.inputs["Vector"])

    # The SDF edge is encoded at 0.5. Feather must soften *inside* the
    # editable silhouette only. A symmetric 0.5 +/- Feather range leaks a
    # positive mask into the rectangular SDF atlas at high values, making the
    # image bounds visible. Map 0.5 -> 0.5 + width instead: pixels outside the
    # polygon remain exactly zero while the interior dissolves progressively.
    feather_width = _math(group, "MULTIPLY", "Shape Mask Feather Width", -100, 460, value_1=inp.outputs["Feather"], value_2=0.5)
    safe_width = _math(group, "MAXIMUM", "Safe Shape Mask Feather", 80, 460, value_1=feather_width.outputs[0], value_2=0.0005)
    upper = _math(group, "ADD", "Shape Mask Inner Feather Limit", 260, 420, value_1=0.5, value_2=safe_width.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", "Editable Shape Mask Feather", 480, 260)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["From Min"].default_value = 0.5
    ramp.inputs["To Min"].default_value = 0.0
    ramp.inputs["To Max"].default_value = 1.0
    links.new(image.outputs["Alpha"], ramp.inputs["Value"])
    links.new(upper.outputs[0], ramp.inputs["From Max"])

    inverse = _math(group, "SUBTRACT", "Inverted Shape Mask", 520, 40, value_1=1.0, value_2=ramp.outputs["Result"])
    normal_weight = _math(group, "SUBTRACT", "Normal Shape Mask Weight", 520, 250, value_1=1.0, value_2=inp.outputs["Invert"])
    normal = _math(group, "MULTIPLY", "Normal Shape Mask", 700, 250, ramp.outputs["Result"], normal_weight.outputs[0])
    inverted = _math(group, "MULTIPLY", "Inverse Shape Mask", 700, 40, inverse.outputs[0], inp.outputs["Invert"])
    selected = _math(group, "ADD", "Selected Shape Mask", 880, 150, normal.outputs[0], inverted.outputs[0])
    sampled = _math(group, "MULTIPLY", "Sampled Shape Mask", 1060, 150, selected.outputs[0], inp.outputs["Use Mask Object"])
    missing = _math(group, "SUBTRACT", "Missing Shape Mask Pass Through", 1060, 0, value_1=1.0, value_2=inp.outputs["Use Mask Object"])
    available = _math(group, "ADD", "Available Shape Mask", 1240, 100, sampled.outputs[0], missing.outputs[0])
    factor_part = _math(group, "MULTIPLY", "Shape Mask Factor", 1420, 150, available.outputs[0], inp.outputs["Factor"])
    original_part = _math(group, "SUBTRACT", "Original Shape Mask Weight", 1420, 0, value_1=1.0, value_2=inp.outputs["Factor"])
    effective = _math(group, "ADD", "Effective Shape Mask", 1600, 80, factor_part.outputs[0], original_part.outputs[0])
    result = _math(group, "MULTIPLY", "Shape Mask Alpha", 1780, 80, inp.outputs["Alpha In"], effective.outputs[0])


    debug = _mix_rgb(group, "MIX", "Shape Mask Debug Preview", 1960, 80, fac=inp.outputs["Debug Preview"], color_1=result.outputs[0], color_2=effective.outputs[0])
    links.new(debug.outputs[0], out.inputs["Alpha Out"])
    links.new(effective.outputs[0], out.inputs["Mask Out"])
    group["fbp_object_mask_contract_version"] = 4
    group["fbp_object_mask_shape"] = shape
    return group


def _create_color_mask(name):
    """Create the Color Key mask: an image-sampled color-range matte.

    Besides the matte it carries a color pass-through. When the key targets the
    whole layer, the color stage routes its final color through ``Color In``;
    Despill takes the key's hue out of the pixels close to the key color, so
    green or blue fringes do not survive along soft edges. Despill Reach
    widens that zone beyond the matte, into the edge pixels that stay.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Target Color", "INPUT", "NodeSocketColor", default=(0.0, 1.0, 0.0, 1.0))
    _socket(group, "Tolerance", "INPUT", "NodeSocketFloat", default=0.12, minimum=0.0, maximum=1.732)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Despill", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    # Added last: saved files match sockets by their creation number.
    _socket(group, "Light Variation", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Despill Reach", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    inp, out = _group_io(group)
    links = group.links

    image = _node(group, "ShaderNodeTexImage", "Color Mask Source", -2160, 170)
    image["fbp_matrix_source_image_node"] = True
    image["fbp_source_interpolation"] = "Linear"
    try:
        image.interpolation = "Linear"
        image.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass
    distance = _key_color_distance(
        group, image.outputs["Color"], inp.outputs["Target Color"],
        inp.outputs["Light Variation"], prefix="Color Key", x=-1800, y=160,
    )
    safe_softness = _math(group, "MAXIMUM", "Safe Color Softness", -500, -80, value_1=inp.outputs["Softness"], value_2=0.00001)
    upper = _math(group, "ADD", "Color Mask Outer Range", -280, -40, inp.outputs["Tolerance"], safe_softness.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", "Color Range Mask", -40, 150)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["To Min"].default_value = 1.0
    ramp.inputs["To Max"].default_value = 0.0

    links.new(inp.outputs["UV Vector"], image.inputs["Vector"])
    links.new(distance, ramp.inputs["Value"])
    links.new(inp.outputs["Tolerance"], ramp.inputs["From Min"])
    links.new(upper.outputs[0], ramp.inputs["From Max"])

    # Transparent PNG pixels often store black RGB. Without this alpha gate a
    # black Color Mask selects the entire transparent rectangle around artwork.
    # Keep the generated mask constrained to visible source pixels.
    source_alpha = _math(group, "MULTIPLY", "Color Mask Source Alpha", 150, -170, ramp.outputs["Result"], image.outputs["Alpha"])
    group["fbp_generated_mask_contract_version"] = 4
    group["fbp_effect_contract_version"] = 2
    _finish_generated_mask(
        group, inp, out, source_alpha.outputs[0], prefix="Color Mask",
        x=330, y=130, availability=inp.outputs["Use Image Sample"],
    )

    # Despill: push the incoming color away from the key's hue, where the
    # source is close to the key. Only the part of the color that leans toward
    # the key goes, so other hues and greys are untouched. The amount follows
    # the un-inverted key, so Invert never moves the spill.
    key_mean = _vector_math(group, "DOT_PRODUCT", "Color Key Mean", -500, 900, inp.outputs["Target Color"], (1 / 3, 1 / 3, 1 / 3))
    key_grey = _node(group, "ShaderNodeCombineXYZ", "Color Key Grey", -320, 900)
    for axis in "XYZ":
        links.new(key_mean.outputs["Value"], key_grey.inputs[axis])
    key_hue = _vector_math(group, "SUBTRACT", "Color Key Hue", -140, 900, inp.outputs["Target Color"], key_grey.outputs[0])
    hue_length = _vector_math(group, "LENGTH", "Color Key Hue Strength", 40, 980, key_hue.outputs[0])
    hue_axis = _vector_math(group, "NORMALIZE", "Color Key Hue Axis", 40, 820, key_hue.outputs[0])
    # White, grey and black keys have no hue to take out.
    hue_gate = _math(group, "MULTIPLY", "Color Key Has Hue", 220, 980, hue_length.outputs["Value"], 10.0)
    hue_gate.use_clamp = True

    reach = _math(group, "MULTIPLY", "Color Key Despill Reach", 220, 1140, hue_length.outputs["Value"], inp.outputs["Despill Reach"])
    spill_upper = _math(group, "MULTIPLY_ADD", "Color Key Spill Outer Range", 400, 1140, reach.outputs[0], 3.0, upper.outputs[0])
    spill_ramp = _node(group, "ShaderNodeMapRange", "Color Key Spill Range", 580, 1140)
    spill_ramp.interpolation_type = "SMOOTHERSTEP"
    spill_ramp.clamp = True
    spill_ramp.inputs["To Min"].default_value = 1.0
    spill_ramp.inputs["To Max"].default_value = 0.0
    links.new(distance, spill_ramp.inputs["Value"])
    links.new(inp.outputs["Tolerance"], spill_ramp.inputs["From Min"])
    links.new(spill_upper.outputs[0], spill_ramp.inputs["From Max"])

    spill = _math(group, "MULTIPLY", "Color Key Spill Zone", 760, 1060, spill_ramp.outputs["Result"], inp.outputs["Use Image Sample"])
    spill_hue = _math(group, "MULTIPLY", "Color Key Spill Hue", 940, 1060, spill.outputs[0], hue_gate.outputs[0])
    spill_factor = _math(group, "MULTIPLY", "Color Key Spill Factor", 1120, 1060, spill_hue.outputs[0], inp.outputs["Factor"])
    spill_amount = _math(group, "MULTIPLY", "Color Key Despill Amount", 1300, 1060, spill_factor.outputs[0], inp.outputs["Despill"])
    lean = _vector_math(group, "DOT_PRODUCT", "Color Key Spill Lean", 760, 820, inp.outputs["Color In"], hue_axis.outputs[0])
    lean_toward = _math(group, "MAXIMUM", "Color Key Spill Toward Key", 940, 820, lean.outputs["Value"], 0.0)
    take = _math(group, "MULTIPLY", "Color Key Spill Taken", 1480, 900, lean_toward.outputs[0], spill_amount.outputs[0])
    taken = _vector_math(group, "SCALE", "Color Key Spill Color", 1660, 820, hue_axis.outputs[0])
    links.new(take.outputs[0], taken.inputs["Scale"])
    despill = _vector_math(group, "SUBTRACT", "Color Key Despill", 1840, 700, inp.outputs["Color In"], taken.outputs[0])
    clean = _vector_math(group, "MAXIMUM", "Color Key Despill Floor", 2020, 700, despill.outputs[0], (0.0, 0.0, 0.0))
    links.new(clean.outputs[0], out.inputs["Color Out"])

    # Debug Preview 2 (Distance) shows the normalized color distance as alpha;
    # 0 and 1 keep the Final/Matte behavior shared by every generated mask.
    final_alpha = out.inputs["Alpha Out"].links[0].from_socket
    show_distance = _math(group, "GREATER_THAN", "Color Key Distance Preview Active", 1500, 340, value_1=inp.outputs["Debug Preview"], value_2=1.5)
    distance_norm = _math(group, "MULTIPLY", "Color Key Normalized Distance", 1500, 480, value_1=distance, value_2=0.577350269)
    distance_preview = _mix_rgb(group, "MIX", "Color Key Distance Preview", 1700, 380, fac=show_distance.outputs[0], color_1=final_alpha, color_2=distance_norm.outputs[0])
    links.new(distance_preview.outputs[0], out.inputs["Alpha Out"])
    return group


def _create_luminance_mask(name):
    """Create an alpha-safe luminance-range mask with normalized softness."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Minimum", "INPUT", "NodeSocketFloat", default=0.2, minimum=0.0, maximum=1.0)
    _socket(group, "Maximum", "INPUT", "NodeSocketFloat", default=0.8, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.1, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    image = _node(group, "ShaderNodeTexImage", "Luminance Mask Source", -1040, 180)
    image["fbp_matrix_source_image_node"] = True
    image["fbp_source_interpolation"] = "Linear"
    try:
        image.interpolation = "Linear"
        image.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass

    luminance = _node(group, "ShaderNodeRGBToBW", "Source Luminance", -820, 180)
    ordered_min = _math(group, "MINIMUM", "Ordered Luminance Minimum", -820, -80, inp.outputs["Minimum"], inp.outputs["Maximum"])
    ordered_max = _math(group, "MAXIMUM", "Ordered Luminance Maximum", -820, -210, inp.outputs["Minimum"], inp.outputs["Maximum"])
    span = _math(group, "SUBTRACT", "Luminance Selected Span", -600, -180, ordered_max.outputs[0], ordered_min.outputs[0])
    half_span = _math(group, "MULTIPLY", "Luminance Half Span", -420, -180, value_1=span.outputs[0], value_2=0.5)
    edge_width = _math(group, "MULTIPLY", "Luminance Soft Edge", -240, -180, half_span.outputs[0], inp.outputs["Softness"])
    safe_edge = _math(group, "MAXIMUM", "Safe Luminance Soft Edge", -60, -180, value_1=edge_width.outputs[0], value_2=0.00001)
    lower_end = _math(group, "ADD", "Luminance Lower Soft End", 120, -40, ordered_min.outputs[0], safe_edge.outputs[0])
    upper_start = _math(group, "SUBTRACT", "Luminance Upper Soft Start", 120, -230, ordered_max.outputs[0], safe_edge.outputs[0])

    lower = _node(group, "ShaderNodeMapRange", "Luminance Lower Range", 350, 210)
    lower.interpolation_type = "SMOOTHERSTEP"
    lower.clamp = True
    lower.inputs["To Min"].default_value = 0.0
    lower.inputs["To Max"].default_value = 1.0

    upper = _node(group, "ShaderNodeMapRange", "Luminance Upper Range", 350, -80)
    upper.interpolation_type = "SMOOTHERSTEP"
    upper.clamp = True
    upper.inputs["To Min"].default_value = 1.0
    upper.inputs["To Max"].default_value = 0.0

    band = _math(group, "MULTIPLY", "Luminance Range Mask", 600, 120, lower.outputs["Result"], upper.outputs["Result"])
    source_alpha = _math(group, "MULTIPLY", "Luminance Mask Source Alpha", 790, 120, band.outputs[0], image.outputs["Alpha"])

    links.new(inp.outputs["UV Vector"], image.inputs["Vector"])
    links.new(image.outputs["Color"], luminance.inputs["Color"])

    links.new(luminance.outputs["Val"], lower.inputs["Value"])
    links.new(ordered_min.outputs[0], lower.inputs["From Min"])
    links.new(lower_end.outputs[0], lower.inputs["From Max"])
    links.new(luminance.outputs["Val"], upper.inputs["Value"])
    links.new(upper_start.outputs[0], upper.inputs["From Min"])
    links.new(ordered_max.outputs[0], upper.inputs["From Max"])

    group["fbp_generated_mask_contract_version"] = 3
    return _finish_generated_mask(
        group, inp, out, source_alpha.outputs[0], prefix="Luminance Mask",
        x=980, y=120, availability=inp.outputs["Use Image Sample"],
    )


def _create_channel_mask(name):
    """Create an alpha-safe source-channel mask with normalized softness."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Channel", "INPUT", "NodeSocketFloat", default=4.0, minimum=0.0, maximum=4.0)
    _socket(group, "Minimum", "INPUT", "NodeSocketFloat", default=0.2, minimum=0.0, maximum=1.0)
    _socket(group, "Maximum", "INPUT", "NodeSocketFloat", default=0.8, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.1, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    image = _node(group, "ShaderNodeTexImage", "Channel Mask Source", -1340, 220)
    image["fbp_matrix_source_image_node"] = True
    image["fbp_source_interpolation"] = "Linear"
    try:
        image.interpolation = "Linear"
        image.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass

    separate = _node(group, "ShaderNodeSeparateXYZ", "Source RGB Channels", -1120, 320)
    luminance = _node(group, "ShaderNodeRGBToBW", "Source Luminance", -1120, 80)
    links.new(inp.outputs["UV Vector"], image.inputs["Vector"])
    links.new(image.outputs["Color"], separate.inputs[0])
    links.new(image.outputs["Color"], luminance.inputs["Color"])

    channel_sources = (
        separate.outputs["X"], separate.outputs["Y"], separate.outputs["Z"],
        image.outputs["Alpha"], luminance.outputs["Val"],
    )
    selected_parts = []
    alpha_selector = None
    for index, source in enumerate(channel_sources):
        selector = _math(group, "COMPARE", f"Select Channel {index}", -900, 400 - index * 120, inp.outputs["Channel"])
        selector.inputs[1].default_value = float(index)
        selector.inputs[2].default_value = 0.1
        part = _math(group, "MULTIPLY", f"Channel {index} Part", -680, 400 - index * 120, source, selector.outputs[0])
        selected_parts.append(part.outputs[0])
        if index == 3:
            alpha_selector = selector.outputs[0]

    sum_a = _math(group, "ADD", "Channel Sum A", -440, 300, selected_parts[0], selected_parts[1])
    sum_b = _math(group, "ADD", "Channel Sum B", -440, 100, selected_parts[2], selected_parts[3])
    sum_c = _math(group, "ADD", "Channel Sum C", -220, 220, sum_a.outputs[0], sum_b.outputs[0])
    selected = _math(group, "ADD", "Selected Channel", 0, 180, sum_c.outputs[0], selected_parts[4])

    ordered_min = _math(group, "MINIMUM", "Ordered Channel Minimum", 0, -40, inp.outputs["Minimum"], inp.outputs["Maximum"])
    ordered_max = _math(group, "MAXIMUM", "Ordered Channel Maximum", 0, -160, inp.outputs["Minimum"], inp.outputs["Maximum"])
    span = _math(group, "SUBTRACT", "Channel Selected Span", 220, -130, ordered_max.outputs[0], ordered_min.outputs[0])
    half_span = _math(group, "MULTIPLY", "Channel Half Span", 400, -130, value_1=span.outputs[0], value_2=0.5)
    edge_width = _math(group, "MULTIPLY", "Channel Soft Edge", 580, -130, half_span.outputs[0], inp.outputs["Softness"])
    safe_edge = _math(group, "MAXIMUM", "Safe Channel Soft Edge", 760, -130, value_1=edge_width.outputs[0], value_2=0.00001)
    lower_end = _math(group, "ADD", "Channel Lower Soft End", 940, -20, ordered_min.outputs[0], safe_edge.outputs[0])
    upper_start = _math(group, "SUBTRACT", "Channel Upper Soft Start", 940, -220, ordered_max.outputs[0], safe_edge.outputs[0])

    lower = _node(group, "ShaderNodeMapRange", "Channel Lower Range", 1160, 220)
    lower.interpolation_type = "SMOOTHERSTEP"
    lower.clamp = True
    lower.inputs["To Min"].default_value = 0.0
    lower.inputs["To Max"].default_value = 1.0
    upper = _node(group, "ShaderNodeMapRange", "Channel Upper Range", 1160, -40)
    upper.interpolation_type = "SMOOTHERSTEP"
    upper.clamp = True
    upper.inputs["To Min"].default_value = 1.0
    upper.inputs["To Max"].default_value = 0.0
    links.new(selected.outputs[0], lower.inputs["Value"])
    links.new(ordered_min.outputs[0], lower.inputs["From Min"])
    links.new(lower_end.outputs[0], lower.inputs["From Max"])
    links.new(selected.outputs[0], upper.inputs["Value"])
    links.new(upper_start.outputs[0], upper.inputs["From Min"])
    links.new(ordered_max.outputs[0], upper.inputs["From Max"])

    band = _math(group, "MULTIPLY", "Channel Range Mask", 1390, 120, lower.outputs["Result"], upper.outputs["Result"])

    non_alpha = _math(group, "SUBTRACT", "Non Alpha Channel", 1390, -180, value_1=1.0, value_2=alpha_selector)
    rgb_alpha = _math(group, "MULTIPLY", "RGB Channel Source Alpha", 1600, 60, band.outputs[0], image.outputs["Alpha"])
    alpha_part = _math(group, "MULTIPLY", "Alpha Channel Range", 1600, -100, band.outputs[0], alpha_selector)
    source_mask = _math(group, "ADD", "Channel Mask Source Alpha", 1810, 20, value_2=alpha_part.outputs[0])
    non_alpha_weighted = _math(group, "MULTIPLY", "Non Alpha Range", 1600, 180, rgb_alpha.outputs[0], non_alpha.outputs[0])
    links.new(non_alpha_weighted.outputs[0], source_mask.inputs[0])

    group["fbp_generated_mask_contract_version"] = 3
    return _finish_generated_mask(
        group, inp, out, source_mask.outputs[0], prefix="Channel Mask",
        x=1990, y=80, availability=inp.outputs["Use Image Sample"],
    )


def _create_gradient_mask(name):
    """Create a linear/radial UV-space mask with controller-aligned rotation."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Type", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Center X", "INPUT", "NodeSocketFloat", default=0.5, minimum=-10.0, maximum=10.0)
    _socket(group, "Center Y", "INPUT", "NodeSocketFloat", default=0.5, minimum=-10.0, maximum=10.0)
    _socket(group, "Scale", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Angle", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283185, maximum=6.283185)
    _socket(group, "Position", "INPUT", "NodeSocketFloat", default=0.5, minimum=-2.0, maximum=2.0)
    _socket(group, "Feather", "INPUT", "NodeSocketFloat", default=0.2, minimum=0.0, maximum=2.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Aspect Ratio", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    center = _node(group, "ShaderNodeCombineXYZ", "Gradient Center", -1020, 0)
    centered = _vector_math(group, "SUBTRACT", "Centered Gradient UV", -820, 150, inp.outputs["UV Vector"], center.outputs[0])
    scaled = _vector_math(group, "SCALE", "Scaled Gradient UV", -620, 150, centered.outputs[0])
    angle_sign = _math(group, "MULTIPLY", "Gradient Controller Angle", -620, -80, value_1=inp.outputs["Angle"], value_2=-1.0)
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Gradient", -400, 150)
    rotate.rotation_type = "Z_AXIS"
    rotate.invert = False
    rotate.inputs["Center"].default_value = (0.0, 0.0, 0.0)
    separate = _node(group, "ShaderNodeSeparateXYZ", "Gradient Axis", -180, 220)
    linear = _math(group, "ADD", "Linear Gradient Coordinate", 10, 260, value_1=separate.outputs["X"], value_2=0.5)
    radial_distance = _vector_math(group, "LENGTH", "Radial Gradient Distance", -180, -80)
    radial_scaled = _math(group, "MULTIPLY", "Normalized Radial Distance", 10, -80, value_1=radial_distance.outputs["Value"], value_2=2.0)
    radial = _math(group, "SUBTRACT", "Radial Gradient Coordinate", 190, -80, value_1=1.0, value_2=radial_scaled.outputs[0])
    linear_weight = _math(group, "SUBTRACT", "Linear Gradient Weight", 190, 260, value_1=1.0, value_2=inp.outputs["Type"])
    linear_part = _math(group, "MULTIPLY", "Linear Gradient", 370, 260, linear.outputs[0], linear_weight.outputs[0])
    radial_part = _math(group, "MULTIPLY", "Radial Gradient", 370, -80, radial.outputs[0], inp.outputs["Type"])
    selected = _math(group, "ADD", "Selected Gradient", 550, 100, linear_part.outputs[0], radial_part.outputs[0])
    half_feather = _math(group, "MULTIPLY", "Half Gradient Feather", 370, -250, value_1=inp.outputs["Feather"], value_2=0.5)
    lower = _math(group, "SUBTRACT", "Gradient Lower", 550, -240, inp.outputs["Position"], half_feather.outputs[0])
    upper = _math(group, "ADD", "Gradient Upper", 550, -360, inp.outputs["Position"], half_feather.outputs[0])
    epsilon_upper = _math(group, "ADD", "Gradient Minimum Width", 730, -430, value_1=lower.outputs[0], value_2=0.00001)
    safe_upper = _math(group, "MAXIMUM", "Safe Gradient Upper", 910, -360, upper.outputs[0], epsilon_upper.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", "Gradient Mask", 770, 100)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["To Min"].default_value = 0.0
    ramp.inputs["To Max"].default_value = 1.0

    links.new(inp.outputs["Center X"], center.inputs["X"])
    links.new(inp.outputs["Center Y"], center.inputs["Y"])
    links.new(inp.outputs["Scale"], _input(scaled, "Scale", 3))
    links.new(scaled.outputs[0], rotate.inputs["Vector"])
    links.new(angle_sign.outputs[0], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], separate.inputs[0])
    # Radial distance is measured in the plane's physical proportions so the
    # gradient stays circular on non-square images. The shorter side keeps its
    # UV scale: (max(A, 1), max(1 / A, 1)) with A = width / height.
    aspect_x = _math(group, "MAXIMUM", "Radial Aspect X", -620, -260, value_1=inp.outputs["Aspect Ratio"], value_2=1.0)
    inverse_aspect = _math(group, "DIVIDE", "Radial Inverse Aspect", -800, -360, value_1=1.0, value_2=inp.outputs["Aspect Ratio"])
    aspect_y = _math(group, "MAXIMUM", "Radial Aspect Y", -620, -360, value_1=inverse_aspect.outputs[0], value_2=1.0)
    aspect_vector = _node(group, "ShaderNodeCombineXYZ", "Radial Aspect", -420, -300)
    aspect_vector.inputs["Z"].default_value = 1.0
    physical = _vector_math(group, "MULTIPLY", "Radial Physical UV", -360, -80, scaled.outputs[0], aspect_vector.outputs[0])
    links.new(aspect_x.outputs[0], aspect_vector.inputs["X"])
    links.new(aspect_y.outputs[0], aspect_vector.inputs["Y"])
    links.new(physical.outputs[0], radial_distance.inputs[0])
    links.new(selected.outputs[0], ramp.inputs["Value"])
    links.new(lower.outputs[0], ramp.inputs["From Min"])
    links.new(safe_upper.outputs[0], ramp.inputs["From Max"])
    group["fbp_generated_mask_contract_version"] = 4
    return _finish_generated_mask(group, inp, out, ramp.outputs["Result"], prefix="Gradient Mask", x=1080, y=110)


def _create_voronoi_mask(name):
    """Create an animatable Voronoi texture-map mask in UV space."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for socket_name, default, minimum, maximum in (
        ("Alpha In", 1.0, 0.0, 1.0), ("Scale", 5.0, 0.001, 1000.0),
        ("Aspect Ratio", 1.0, 0.001, 1000.0),
        ("Angle", 0.7853981633974483, -6.283185, 6.283185), ("Randomness", 0.5, 0.0, 1.0),
        ("Threshold", 0.5, 0.0, 1.0), ("Softness", 0.5, 0.0, 1.0),
        ("Seed", 0.0, -1000000.0, 1000000.0), ("Factor", 1.0, 0.0, 1.0),
        ("Invert", 0.0, 0.0, 1.0), ("Debug Preview", 0.0, 0.0, 1.0),
    ):
        _socket(group, socket_name, "INPUT", "NodeSocketFloat", default=default, minimum=minimum, maximum=maximum)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    center = _node(group, "ShaderNodeCombineXYZ", "Voronoi Center", -850, -80)
    center.inputs["X"].default_value = 0.5
    center.inputs["Y"].default_value = 0.5
    centered = _vector_math(group, "SUBTRACT", "Centered Voronoi UV", -650, 150, inp.outputs["UV Vector"], center.outputs[0])
    separate_uv = _node(group, "ShaderNodeSeparateXYZ", "Voronoi Physical UV", -470, 280)
    aspect_x = _math(group, "MULTIPLY", "Voronoi Aspect X", -270, 360, separate_uv.outputs["X"], inp.outputs["Aspect Ratio"])
    isotropic_uv = _node(group, "ShaderNodeCombineXYZ", "Isotropic Voronoi UV", -70, 270)
    angle_sign = _math(group, "MULTIPLY", "Voronoi Angle", -270, -90, value_1=inp.outputs["Angle"], value_2=-1.0)
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Voronoi", 130, 180)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.0, 0.0, 0.0)
    voronoi = _node(group, "ShaderNodeTexVoronoi", "Voronoi Mask Texture", 370, 180)
    try:
        voronoi.voronoi_dimensions = "4D"
        voronoi.feature = "F1"
        voronoi.distance = "EUCLIDEAN"
    except (AttributeError, TypeError, ValueError):
        pass

    half_softness = _math(group, "MULTIPLY", "Half Voronoi Softness", 50, -130, value_1=inp.outputs["Softness"], value_2=0.5)
    lower = _math(group, "SUBTRACT", "Voronoi Mask Lower", 230, -80, inp.outputs["Threshold"], half_softness.outputs[0])
    upper = _math(group, "ADD", "Voronoi Mask Upper", 230, -210, inp.outputs["Threshold"], half_softness.outputs[0])
    epsilon_upper = _math(group, "ADD", "Voronoi Minimum Width", 410, -280, value_1=lower.outputs[0], value_2=0.00001)
    safe_upper = _math(group, "MAXIMUM", "Safe Voronoi Upper", 590, -210, upper.outputs[0], epsilon_upper.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", "Voronoi Threshold Mask", 480, 140)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["To Min"].default_value = 1.0
    ramp.inputs["To Max"].default_value = 0.0

    links.new(centered.outputs[0], separate_uv.inputs[0])
    links.new(aspect_x.outputs[0], isotropic_uv.inputs["X"])
    links.new(separate_uv.outputs["Y"], isotropic_uv.inputs["Y"])
    links.new(separate_uv.outputs["Z"], isotropic_uv.inputs["Z"])
    links.new(isotropic_uv.outputs[0], rotate.inputs["Vector"])
    links.new(angle_sign.outputs[0], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], voronoi.inputs["Vector"])
    for input_name, source_name in (("Scale", "Scale"), ("Randomness", "Randomness"), ("W", "Seed")):
        socket = _input(voronoi, input_name)
        if socket is not None:
            links.new(inp.outputs[source_name], socket)
    distance = _output(voronoi, "Distance", 0)
    links.new(distance, ramp.inputs["Value"])
    links.new(lower.outputs[0], ramp.inputs["From Min"])
    links.new(safe_upper.outputs[0], ramp.inputs["From Max"])
    group["fbp_generated_mask_contract_version"] = 4
    return _finish_generated_mask(group, inp, out, ramp.outputs["Result"], prefix="Voronoi Mask", x=780, y=130)


def _create_wave_mask(name):
    """Create an animatable Wave texture-map mask in UV space."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for socket_name, default, minimum, maximum in (
        ("Alpha In", 1.0, 0.0, 1.0), ("Scale", 2.0, 0.001, 1000.0),
        ("Aspect Ratio", 1.0, 0.001, 1000.0),
        ("Angle", 0.7853981633974483, -6.283185, 6.283185), ("Distortion", 10.0, 0.0, 100.0),
        ("Detail", 5.0, 0.0, 15.0), ("Detail Scale", 1.75, 0.0, 1000.0),
        ("Detail Roughness", 0.0, 0.0, 1.0), ("Phase", 3.0, -1000000.0, 1000000.0),
        ("Threshold", 0.5, 0.0, 1.0), ("Softness", 0.0, 0.0, 1.0),
        ("Factor", 1.0, 0.0, 1.0), ("Invert", 0.0, 0.0, 1.0),
        ("Debug Preview", 0.0, 0.0, 1.0),
    ):
        _socket(group, socket_name, "INPUT", "NodeSocketFloat", default=default, minimum=minimum, maximum=maximum)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    center = _node(group, "ShaderNodeCombineXYZ", "Wave Mask Center", -900, -80)
    center.inputs["X"].default_value = 0.5
    center.inputs["Y"].default_value = 0.5
    centered = _vector_math(group, "SUBTRACT", "Centered Wave UV", -700, 150, inp.outputs["UV Vector"], center.outputs[0])
    separate_uv = _node(group, "ShaderNodeSeparateXYZ", "Wave Physical UV", -520, 300)
    aspect_x = _math(group, "MULTIPLY", "Wave Aspect X", -320, 380, separate_uv.outputs["X"], inp.outputs["Aspect Ratio"])
    isotropic_uv = _node(group, "ShaderNodeCombineXYZ", "Isotropic Wave UV", -120, 290)
    angle_sign = _math(group, "MULTIPLY", "Wave Mask Angle", -320, -90, value_1=inp.outputs["Angle"], value_2=-1.0)
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Wave Mask", 80, 170)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.0, 0.0, 0.0)
    wave = _node(group, "ShaderNodeTexWave", "Wave Mask Texture", -230, 150)
    try:
        wave.wave_type = "BANDS"
        wave.bands_direction = "X"
        wave.wave_profile = "SIN"
    except (AttributeError, TypeError, ValueError):
        pass
    to_bw = _node(group, "ShaderNodeRGBToBW", "Wave Mask Value", 0, 170)

    half_softness = _math(group, "MULTIPLY", "Half Wave Softness", 0, -130, value_1=inp.outputs["Softness"], value_2=0.5)
    lower = _math(group, "SUBTRACT", "Wave Mask Lower", 180, -80, inp.outputs["Threshold"], half_softness.outputs[0])
    upper = _math(group, "ADD", "Wave Mask Upper", 180, -210, inp.outputs["Threshold"], half_softness.outputs[0])
    epsilon_upper = _math(group, "ADD", "Wave Minimum Width", 360, -280, value_1=lower.outputs[0], value_2=0.00001)
    safe_upper = _math(group, "MAXIMUM", "Safe Wave Upper", 540, -210, upper.outputs[0], epsilon_upper.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", "Wave Threshold Mask", 430, 140)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["To Min"].default_value = 0.0
    ramp.inputs["To Max"].default_value = 1.0

    links.new(centered.outputs[0], separate_uv.inputs[0])
    links.new(aspect_x.outputs[0], isotropic_uv.inputs["X"])
    links.new(separate_uv.outputs["Y"], isotropic_uv.inputs["Y"])
    links.new(separate_uv.outputs["Z"], isotropic_uv.inputs["Z"])
    links.new(isotropic_uv.outputs[0], rotate.inputs["Vector"])
    links.new(angle_sign.outputs[0], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], wave.inputs["Vector"])
    for input_name, source_name in (
        ("Scale", "Scale"), ("Distortion", "Distortion"), ("Detail", "Detail"),
        ("Detail Scale", "Detail Scale"), ("Detail Roughness", "Detail Roughness"),
        ("Phase Offset", "Phase"),
    ):
        socket = _input(wave, input_name)
        if socket is not None:
            links.new(inp.outputs[source_name], socket)
    color_output = _output(wave, "Color", 0)
    links.new(color_output, to_bw.inputs["Color"])
    links.new(to_bw.outputs["Val"], ramp.inputs["Value"])
    links.new(lower.outputs[0], ramp.inputs["From Min"])
    links.new(safe_upper.outputs[0], ramp.inputs["From Max"])
    group["fbp_generated_mask_contract_version"] = 4
    return _finish_generated_mask(group, inp, out, ramp.outputs["Result"], prefix="Wave Mask", x=730, y=130)


def _create_noise_mask(name):
    """Create an animatable UV-space procedural noise mask."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Scale", "INPUT", "NodeSocketFloat", default=11.34, minimum=0.001, maximum=1000.0)
    _socket(group, "Aspect Ratio", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Detail", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=15.0)
    _socket(group, "Roughness", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Threshold", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Seed", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1000000.0, maximum=1000000.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    center = _node(group, "ShaderNodeCombineXYZ", "Noise Mask Center", -1050, -120)
    center.inputs["X"].default_value = 0.5
    center.inputs["Y"].default_value = 0.5
    centered = _vector_math(group, "SUBTRACT", "Centered Noise UV", -850, 140, inp.outputs["UV Vector"], center.outputs[0])
    separate_uv = _node(group, "ShaderNodeSeparateXYZ", "Noise Physical UV", -650, 300)
    aspect_x = _math(group, "MULTIPLY", "Noise Aspect X", -450, 380, separate_uv.outputs["X"], inp.outputs["Aspect Ratio"])
    isotropic_uv = _node(group, "ShaderNodeCombineXYZ", "Isotropic Noise UV", -250, 290)
    noise = _node(group, "ShaderNodeTexNoise", "Noise Mask Texture", -20, 160)
    try:
        noise.noise_dimensions = "4D"
    except (AttributeError, TypeError, ValueError):
        pass
    half_softness = _math(group, "MULTIPLY", "Half Noise Softness", -120, -170, value_1=inp.outputs["Softness"], value_2=0.5)
    lower = _math(group, "SUBTRACT", "Noise Mask Lower", -170, -100, inp.outputs["Threshold"], half_softness.outputs[0])
    upper = _math(group, "ADD", "Noise Mask Upper", -170, -230, inp.outputs["Threshold"], half_softness.outputs[0])
    epsilon_upper = _math(group, "ADD", "Noise Minimum Width", 10, -300, value_1=lower.outputs[0], value_2=0.00001)
    safe_upper = _math(group, "MAXIMUM", "Safe Noise Upper", 190, -230, upper.outputs[0], epsilon_upper.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", "Noise Threshold Mask", 80, 140)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["To Min"].default_value = 0.0
    ramp.inputs["To Max"].default_value = 1.0

    links.new(centered.outputs[0], separate_uv.inputs[0])
    links.new(aspect_x.outputs[0], isotropic_uv.inputs["X"])
    links.new(separate_uv.outputs["Y"], isotropic_uv.inputs["Y"])
    links.new(separate_uv.outputs["Z"], isotropic_uv.inputs["Z"])
    vector_socket = _input(noise, "Vector")
    if vector_socket is not None:
        links.new(isotropic_uv.outputs[0], vector_socket)
    for input_name, source_name in (
        ("W", "Seed"), ("Scale", "Scale"),
        ("Detail", "Detail"), ("Roughness", "Roughness"),
    ):
        socket = _input(noise, input_name)
        if socket is not None:
            links.new(inp.outputs[source_name], socket)
    noise_factor = _output(noise, "Fac", 0)
    links.new(noise_factor, ramp.inputs["Value"])
    links.new(lower.outputs[0], ramp.inputs["From Min"])
    links.new(safe_upper.outputs[0], ramp.inputs["From Max"])
    group["fbp_generated_mask_contract_version"] = 2
    return _finish_generated_mask(group, inp, out, ramp.outputs["Result"], prefix="Noise Mask", x=330, y=130)


def _create_edge_distance_mask(name):
    """Mask by distance from the artwork's alpha edge, measured inward.

    Six rings of eight alpha samples (odd rings turned 22.5°, radii jittered
    per render sample) estimate how far the nearest transparent pixel is. The image border can count as an edge,
    so fully opaque pictures still get a frame-shaped falloff.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Distance", "INPUT", "NodeSocketFloat", default=32.0, minimum=1.0, maximum=1024.0)
    _socket(group, "Threshold", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Image Border", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Texel X", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Texel Y", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    _border_sockets(group)
    inp, out = _group_io(group)
    g = _Graph(group, "Edge Distance", x=-2400, y=1600, rows=40)
    uv = inp.outputs["UV Vector"]
    distance = inp.outputs["Distance"]
    rings = 6

    center_color, center_alpha = g.sample(uv, label="Center")
    # A per-sample random ring offset turns the six radius steps into fine
    # noise that render anti-aliasing averages away instead of visible terraces.
    x, y = g._place()
    jitter = _node(group, "ShaderNodeTexWhiteNoise", "Edge Distance Ring Jitter", x, y)
    jitter.noise_dimensions = "3D"
    group.links.new(g.vector("SCALE", uv, scale=4096.0, label="Jitter Coordinate"), jitter.inputs["Vector"])
    ring_uvs = {
        turned: _internal_helper_group(
            f"FBP_SH_Edge_Distance_Ring_UVs_{'Turned_' if turned else ''}811",
            lambda helper, turned=turned: _build_edge_distance_ring_uvs(helper, turned),
        )
        for turned in (False, True)
    }
    ring_inside = _internal_helper_group("FBP_SH_Edge_Distance_Ring_Inside_811", _build_edge_distance_ring_inside)
    inside_rings = []
    for ring in range(1, rings + 1):
        step = g.math("SUBTRACT", float(ring), jitter.outputs["Value"], label=f"Ring {ring} Step")
        radius = g.math("MULTIPLY", distance, g.math("MULTIPLY", step, 1.0 / rings), label=f"Ring {ring} Radius")
        x, y = g._place()
        uvs = _node(group, "ShaderNodeGroup", f"Edge Distance Ring {ring} UVs", x, y)
        uvs.node_tree = ring_uvs[bool(ring % 2)]
        group.links.new(uv, uvs.inputs["UV"])
        group.links.new(radius, uvs.inputs["Radius"])
        group.links.new(inp.outputs["Texel X"], uvs.inputs["Texel X"])
        group.links.new(inp.outputs["Texel Y"], uvs.inputs["Texel Y"])
        x, y = g._place()
        inside = _node(group, "ShaderNodeGroup", f"Edge Distance Ring {ring} Inside", x, y)
        inside.node_tree = ring_inside
        for sample in range(8):
            # Closest: the radii jump from pixel to pixel, see _blur_sample.
            _color, alpha = g.sample(uvs.outputs[f"UV {sample}"], label=f"Ring {ring} Sample", interpolation="Closest")
            group.links.new(alpha, inside.inputs[f"Alpha {sample}"])
        inside_rings.append(inside.outputs["Inside"])
    alpha_depth = g.math("MULTIPLY", g.math("MULTIPLY", g.total(inside_rings), 1.0 / rings), center_alpha, label="Alpha Depth")

    u, v = g.separate(uv, label="UV")
    side_x, side_y = _border_distances(group, inp, u, v, "Edge Distance", *g._place())
    border_x = g.math("DIVIDE", side_x, g.math("MAXIMUM", inp.outputs["Texel X"], 0.0000001), label="Border X Pixels")
    border_y = g.math("DIVIDE", side_y, g.math("MAXIMUM", inp.outputs["Texel Y"], 0.0000001), label="Border Y Pixels")
    border_depth = g.clamp01(g.math("DIVIDE", g.math("MINIMUM", border_x, border_y), distance), label="Border Depth")
    border_limit = g.math("ADD", border_depth, g.math("SUBTRACT", 1.0, inp.outputs["Image Border"]), label="Border Limit")
    depth = g.math("MINIMUM", alpha_depth, border_limit, label="Edge Depth")

    raw_mask = _smooth_threshold(group, depth, inp.outputs["Threshold"], inp.outputs["Softness"], "Edge Distance", g.x + 190 * (g.count // g.rows + 1), 200)
    group["fbp_generated_mask_contract_version"] = 1
    group["fbp_effect_contract_version"] = 3
    return _finish_generated_mask(
        group, inp, out, raw_mask, prefix="Edge Distance Mask",
        x=g.x + 190 * (g.count // g.rows + 6), y=160, availability=inp.outputs["Use Image Sample"],
    )
