"""Builders of the built-in color shader effects.

Moved out of builtin_effects.py unchanged. builtin_effects re-exports these
builders, reloads this module with itself and dispatches to them from
``create_builtin_effect_group``.
"""

import math

import bpy

from .builtin_effects import (
    ASCII_ATLAS_COLUMNS,
    ASCII_PRESETS,
    STAINED_GLASS_PALETTE,
    TERMINAL_ASCII_EDGE_COLUMNS,
    TERMINAL_ASCII_FILL_COLUMNS,
    _GAUSSIAN_SPIRAL_FALLOFF,
    _Graph,
    _blur_add_chain,
    _blur_dynamic_weight,
    _blur_pixel_angle,
    _blur_pixel_noise,
    _blur_sample,
    _blur_spiral_uv,
    _build_oil_paint_sector_stats,
    _build_oil_paint_sector_uvs,
    _cell_distance,
    _configure_effect_color_ramp,
    _controlled_luminance,
    _debug_color,
    _finish_alpha_safe_blur,
    _float_style_select,
    _graded_luma_average,
    _graded_sample,
    _group_io,
    _input,
    _internal_helper_group,
    _load_ascii_atlas,
    _load_terminal_ascii_assets,
    _local_luma_average,
    _luminance_controls,
    _math,
    _matrix_cell_coordinates,
    _matrix_source_sample,
    _mix_color,
    _mix_float,
    _mix_rgb,
    _node,
    _output,
    _perceptual_color_distance,
    _periodic_line,
    _rgb_pixel_stripe,
    _rim_image_sample,
    _shape_distance,
    _smooth_band,
    _smooth_quantized_color,
    _smooth_threshold,
    _sobel_gradient,
    _sobel_magnitude,
    _socket,
    _source_color_change,
    _source_image_node,
    _vector_math,
)


def _create_depth_blur(name):
    """Sixteen-tap alpha-safe disc blur with manual and camera-depth modes."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Manual Radius", "INPUT", "NodeSocketFloat", default=4.0, minimum=0.0, maximum=256.0)
    _socket(group, "Maximum Radius", "INPUT", "NodeSocketFloat", default=16.0, minimum=0.0, maximum=256.0)
    _socket(group, "Focus Distance", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.0, maximum=1000000.0)
    _socket(group, "Focus Range", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, maximum=1000000.0)
    _socket(group, "Falloff", "INPUT", "NodeSocketFloat", default=5.0, minimum=0.001, maximum=1000000.0)
    _socket(group, "Near Strength", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=2.0)
    _socket(group, "Far Strength", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=2.0)
    _socket(group, "Texel X", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Texel Y", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    camera = _node(group, "ShaderNodeCameraData", "Blur Camera Depth", -1500, 600)
    delta = _math(group, "SUBTRACT", "Depth Delta", -1300, 600, _output(camera, "View Z Depth", 1), inp.outputs["Focus Distance"])
    absolute = _math(group, "ABSOLUTE", "Absolute Depth Delta", -1120, 600, delta.outputs[0])
    outside = _math(group, "SUBTRACT", "Outside Focus Range", -940, 600, absolute.outputs[0], inp.outputs["Focus Range"])
    outside_zero = _math(group, "MAXIMUM", "Clamp Focus Range", -760, 600, value_1=outside.outputs[0], value_2=0.0)
    safe_falloff = _math(group, "MAXIMUM", "Safe Depth Falloff", -650, 690, value_1=inp.outputs["Falloff"], value_2=0.001)
    normalized = _math(group, "DIVIDE", "Depth Falloff", -580, 600, outside_zero.outputs[0], safe_falloff.outputs[0])
    normalized_clamp = _math(group, "MINIMUM", "Clamp Depth Blur", -400, 600, value_1=normalized.outputs[0], value_2=1.0)
    near_test = _math(group, "LESS_THAN", "Near Side", -940, 410, _output(camera, "View Z Depth", 1), inp.outputs["Focus Distance"])
    far_weight = _math(group, "SUBTRACT", "Far Side", -760, 410, value_1=1.0, value_2=near_test.outputs[0])
    near_amount = _math(group, "MULTIPLY", "Near Blur Strength", -580, 440, near_test.outputs[0], inp.outputs["Near Strength"])
    far_amount = _math(group, "MULTIPLY", "Far Blur Strength", -580, 330, far_weight.outputs[0], inp.outputs["Far Strength"])
    side_strength = _math(group, "ADD", "Depth Side Strength", -400, 390, near_amount.outputs[0], far_amount.outputs[0])
    depth_radius = _math(group, "MULTIPLY", "Depth Blur Radius", -220, 560, normalized_clamp.outputs[0], inp.outputs["Maximum Radius"])
    depth_side = _math(group, "MULTIPLY", "Depth Radius Side", -40, 560, depth_radius.outputs[0], side_strength.outputs[0])
    depth_limit = _math(group, "MINIMUM", "Limit Maximum Radius", 130, 500, depth_side.outputs[0], inp.outputs["Maximum Radius"])
    manual_weight = _math(group, "SUBTRACT", "Manual Blur Weight", 130, 670, value_1=1.0, value_2=inp.outputs["Mode"])
    manual_part = _math(group, "MULTIPLY", "Manual Blur Radius", 310, 670, inp.outputs["Manual Radius"], manual_weight.outputs[0])
    depth_part = _math(group, "MULTIPLY", "Depth Blur Selection", 310, 540, depth_limit.outputs[0], inp.outputs["Mode"])
    mode_mix = _math(group, "ADD", "Manual or Depth Radius", 500, 600, manual_part.outputs[0], depth_part.outputs[0])


    radius_x = _math(group, "MULTIPLY", "Blur Radius X", 680, 650, mode_mix.outputs[0], inp.outputs["Texel X"])
    radius_y = _math(group, "MULTIPLY", "Blur Radius Y", 680, 500, mode_mix.outputs[0], inp.outputs["Texel Y"])

    # Sixteen taps spread evenly over a disc on a golden-angle spiral, turned by
    # a different angle at every pixel. A fixed pattern repeated the image as
    # rings at large radii; the turning trades those rings for fine grain that
    # render samples average out, like a lens bokeh.
    radius_vector = _node(group, "ShaderNodeCombineXYZ", "Blur Radius Vector", 860, 580)
    links.new(radius_x.outputs[0], radius_vector.inputs["X"])
    links.new(radius_y.outputs[0], radius_vector.inputs["Y"])
    angle = _blur_pixel_angle(group, inp, "Depth Blur", 620, 820)
    tap_count = 16
    color_terms = []
    alpha_terms = []
    base_x = 620
    for index in range(tap_count):
        label = f"Tap {index + 1}"
        y = 520 - index * 170
        weight = 1.0
        uv = _blur_spiral_uv(group, inp, angle, radius_vector.outputs[0], index,
            ((index + 0.5) / tap_count) ** 0.5, f"Depth {label}", base_x, y)
        image = _node(group, "ShaderNodeTexImage", f"Depth Blur {label}", base_x + 560, y)
        image["fbp_matrix_source_image_node"] = True
        # Closest on purpose: see _blur_sample.
        image["fbp_source_interpolation"] = "Closest"
        try:
            image.interpolation = "Closest"
            image.extension = "EXTEND"
        except (AttributeError, TypeError, ValueError):
            pass
        premultiply = _vector_math(group, "SCALE", f"{label} Premultiply", base_x + 800, y + 35, image.outputs["Color"])
        weighted_color = _vector_math(group, "SCALE", f"{label} Color Weight", base_x + 1000, y + 35, premultiply.outputs[0])
        weighted_alpha = _math(group, "MULTIPLY", f"{label} Alpha Weight", base_x + 1000, y - 75, value_1=image.outputs["Alpha"], value_2=weight)
        links.new(uv, image.inputs["Vector"])
        links.new(image.outputs["Alpha"], _input(premultiply, "Scale", 3))
        _input(weighted_color, "Scale", 3).default_value = weight
        color_terms.append(weighted_color.outputs[0])
        alpha_terms.append(weighted_alpha.outputs[0])

    def add_chain(sockets, vector, prefix, x, y):
        current = sockets[0]
        for index, socket in enumerate(sockets[1:], 1):
            node = _vector_math(group, "ADD", f"{prefix} {index}", x + index * 150, y) if vector else _math(group, "ADD", f"{prefix} {index}", x + index * 150, y)
            links.new(current, node.inputs[0])
            links.new(socket, node.inputs[1])
            current = node.outputs[0]
        return current

    color_sum = add_chain(color_terms, True, "Blur Color Sum", 2250, 350)
    alpha_sum = add_chain(alpha_terms, False, "Blur Alpha Sum", 2250, -120)
    color_avg = _vector_math(group, "SCALE", "Blur Color Average", 3700, 350, color_sum)
    _input(color_avg, "Scale", 3).default_value = 1.0 / tap_count
    alpha_avg = _math(group, "MULTIPLY", "Blur Alpha Average", 3700, -120, value_1=alpha_sum, value_2=1.0 / tap_count)
    safe_alpha = _math(group, "MAXIMUM", "Safe Blur Alpha", 3890, -120, value_1=alpha_avg.outputs[0], value_2=0.0001)
    reciprocal = _math(group, "DIVIDE", "Unpremultiply Factor", 4070, -120, value_1=1.0, value_2=safe_alpha.outputs[0])
    unpremultiply = _vector_math(group, "SCALE", "Unpremultiplied Blur", 4250, 350, color_avg.outputs[0])
    valid_alpha = _math(group, "GREATER_THAN", "Valid Blur Alpha", 4250, 180, value_1=alpha_avg.outputs[0], value_2=0.0005)
    guarded_color = _mix_rgb(group, "MIX", "Guard Transparent Blur Color", 4430, 430, fac=valid_alpha.outputs[0], color_1=inp.outputs["Color In"], color_2=unpremultiply.outputs[0])
    radius_enabled = _math(group, "GREATER_THAN", "Blur Radius Enabled", 4070, 40, value_1=mode_mix.outputs[0], value_2=0.0001)
    image_blur_weight = _math(group, "MULTIPLY", "Blur Image Weight", 4250, 40, inp.outputs["Use Image Sample"], radius_enabled.outputs[0])
    fallback_weight = _math(group, "SUBTRACT", "Blur Fallback Weight", 4250, -120, value_1=1.0, value_2=image_blur_weight.outputs[0])
    color_mix = _mix_rgb(group, "MIX", "Blur Source Mix", 4680, 300, fac=image_blur_weight.outputs[0], color_1=inp.outputs["Color In"], color_2=guarded_color.outputs[0])
    image_alpha = _math(group, "MULTIPLY", "Blur Image Alpha", 4680, -60, alpha_avg.outputs[0], image_blur_weight.outputs[0])
    fallback_alpha = _math(group, "MULTIPLY", "Blur Fallback Alpha", 4680, -190, inp.outputs["Alpha In"], fallback_weight.outputs[0])
    alpha_out = _math(group, "ADD", "Blur Final Alpha", 4870, -120, image_alpha.outputs[0], fallback_alpha.outputs[0])

    links.new(reciprocal.outputs[0], _input(unpremultiply, "Scale", 3))
    links.new(color_mix.outputs[0], out.inputs["Color Out"])
    links.new(alpha_out.outputs[0], out.inputs["Alpha Out"])
    group["fbp_depth_blur_contract_version"] = 3
    group["fbp_effect_contract_version"] = 4
    return group


def _create_gaussian_blur(name):
    """Up-to-25-tap alpha-safe Gaussian blur on a per-pixel turned spiral."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Radius X", "INPUT", "NodeSocketFloat", default=4.0, minimum=0.0, maximum=256.0)
    _socket(group, "Radius Y", "INPUT", "NodeSocketFloat", default=4.0, minimum=0.0, maximum=256.0)
    _socket(group, "Samples", "INPUT", "NodeSocketInt", default=17, minimum=3, maximum=25)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Texel X", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Texel Y", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    radius_x = _math(group, "MULTIPLY", "Gaussian Radius X", -1150, 620, inp.outputs["Radius X"], inp.outputs["Texel X"])
    radius_y = _math(group, "MULTIPLY", "Gaussian Radius Y", -1150, 470, inp.outputs["Radius Y"], inp.outputs["Texel Y"])
    maximum_radius = _math(group, "MAXIMUM", "Gaussian Maximum Radius", -1150, 300, inp.outputs["Radius X"], inp.outputs["Radius Y"])
    enabled = _math(group, "GREATER_THAN", "Gaussian Radius Enabled", -950, 300, value_1=maximum_radius.outputs[0], value_2=0.0001)

    # Up to 25 taps on a golden-angle (Vogel) spiral that always fills the
    # whole radius: tap i sits at distance sqrt((i + 0.5) / Samples), so fewer
    # Samples thin the disc instead of shrinking it. The spiral turns by a
    # different angle at every pixel, which replaces the ghost copies a fixed
    # grid left at large radii with fine grain that render samples average.
    radius_vector = _node(group, "ShaderNodeCombineXYZ", "Gaussian Radius Vector", -950, 540)
    links.new(radius_x.outputs[0], radius_vector.inputs["X"])
    links.new(radius_y.outputs[0], radius_vector.inputs["Y"])
    safe_samples = _math(group, "MAXIMUM", "Gaussian Safe Samples", -1150, 800, value_1=inp.outputs["Samples"], value_2=1.0)
    per_sample = _math(group, "DIVIDE", "Gaussian Area Per Sample", -950, 800, value_1=1.0, value_2=safe_samples.outputs[0])
    angle = _blur_pixel_angle(group, inp, "Gaussian", -1150, 960)
    color_terms, alpha_terms, weight_terms = [], [], []
    for index in range(25):
        label = f"Tap {index + 1}"
        y = 610 - index * 150
        area = _math(group, "MULTIPLY", f"Gaussian {label} Area", -1300, y + 40, value_1=per_sample.outputs[0], value_2=float(index) + 0.5)
        distance = _math(group, "SQRT", f"Gaussian {label} Distance", -1300, y - 40, area.outputs[0])
        falloff = _math(group, "MULTIPLY", f"Gaussian {label} Falloff", -1500, y, value_1=area.outputs[0], value_2=_GAUSSIAN_SPIRAL_FALLOFF)
        static_weight = _math(group, "EXPONENT", f"Gaussian {label} Gaussian", -1500, y - 80, falloff.outputs[0])
        uv = _blur_spiral_uv(group, inp, angle, radius_vector.outputs[0], index, distance.outputs[0], f"Gaussian {label}", -760, y)
        weight = _blur_dynamic_weight(group, inp.outputs["Samples"], index, static_weight.outputs[0], "Gaussian", -1100, y)
        color, alpha = _blur_sample(group, inp, uv, weight, label, -170, y, "Gaussian Blur", "Closest")
        color_terms.append(color); alpha_terms.append(alpha); weight_terms.append(weight)

    total_weight = _blur_add_chain(group, weight_terms, vector=False, prefix="Gaussian Weight Sum", x=3800, y=-340)
    _finish_alpha_safe_blur(group, inp, out, color_terms, alpha_terms,
        total_weight=total_weight, enabled_socket=enabled.outputs[0], prefix="Gaussian Blur")
    group["fbp_blur_contract_version"] = 3
    group["fbp_effect_contract_version"] = 4
    group["fbp_blur_kind"] = "GAUSSIAN"
    return group


def _create_directional_blur(name):
    """Up-to-25-tap alpha-safe directional blur centered on the source pixel."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Angle", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283185307, maximum=6.283185307)
    _socket(group, "Distance", "INPUT", "NodeSocketFloat", default=12.0, minimum=0.0, maximum=512.0)
    _socket(group, "Samples", "INPUT", "NodeSocketInt", default=17, minimum=3, maximum=25)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Texel X", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Texel Y", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    cosine = _math(group, "COSINE", "Directional Blur Cosine", -1250, 620, inp.outputs["Angle"])
    sine = _math(group, "SINE", "Directional Blur Sine", -1250, 470, inp.outputs["Angle"])
    distance_x = _math(group, "MULTIPLY", "Directional Distance X", -1050, 620, cosine.outputs[0], inp.outputs["Distance"])
    distance_y = _math(group, "MULTIPLY", "Directional Distance Y", -1050, 470, sine.outputs[0], inp.outputs["Distance"])
    texel_x = _math(group, "MULTIPLY", "Directional Texel X", -850, 620, distance_x.outputs[0], inp.outputs["Texel X"])
    texel_y = _math(group, "MULTIPLY", "Directional Texel Y", -850, 470, distance_y.outputs[0], inp.outputs["Texel Y"])
    enabled = _math(group, "GREATER_THAN", "Directional Distance Enabled", -850, 300, value_1=inp.outputs["Distance"], value_2=0.0001)

    # Taps alternate forward and back from the center and always span the
    # whole Distance: with Samples taps the step is 1 / (Samples - 1), so fewer
    # Samples no longer shorten the streak. The whole row slides by a random
    # fraction of one step at every pixel, which turns the stripes a fixed
    # row left at long distances into grain that render samples average.
    direction = _node(group, "ShaderNodeCombineXYZ", "Directional Vector", -650, 760)
    links.new(texel_x.outputs[0], direction.inputs["X"])
    links.new(texel_y.outputs[0], direction.inputs["Y"])
    steps = _math(group, "SUBTRACT", "Directional Steps", -1250, 800, value_1=inp.outputs["Samples"], value_2=1.0)
    safe_steps = _math(group, "MAXIMUM", "Directional Safe Steps", -1050, 800, value_1=steps.outputs[0], value_2=1.0)
    step = _math(group, "DIVIDE", "Directional Step", -850, 800, value_1=1.0, value_2=safe_steps.outputs[0])
    noise = _blur_pixel_noise(group, inp, "Directional", -1250, 960)
    centered = _math(group, "SUBTRACT", "Directional Pixel Slide", -1050, 960, value_1=noise, value_2=0.5)
    slide = _math(group, "MULTIPLY", "Directional Slide Step", -850, 960, value_1=centered.outputs[0], value_2=step.outputs[0])
    color_terms, alpha_terms, weight_terms = [], [], []
    for index in range(25):
        pair = (index + 1) // 2
        sign = 0.0 if index == 0 else (1.0 if index % 2 else -1.0)
        label = "Center" if index == 0 else f"{'Forward' if sign > 0 else 'Back'} {pair}"
        y = 610 - index * 150
        span = _math(group, "MULTIPLY", f"{label} Direction Span", -1450, y + 40, value_1=step.outputs[0], value_2=float(pair))
        position = _math(group, "MULTIPLY_ADD", f"{label} Direction Position", -650, y + 40, span.outputs[0], sign, slide.outputs[0])
        # Tent weight: 1 at the center down to about 8% at the streak ends.
        static_weight = _math(group, "MULTIPLY_ADD", f"{label} Direction Tent", -1450, y - 60, span.outputs[0], -1.846, 1.0)
        offset = _vector_math(group, "SCALE", f"{label} Direction Offset", -470, y, direction.outputs[0])
        links.new(position.outputs[0], _input(offset, "Scale", 3))
        uv = _vector_math(group, "ADD", f"{label} Direction UV", -280, y, inp.outputs["UV Vector"], offset.outputs[0])
        weight = _blur_dynamic_weight(group, inp.outputs["Samples"], index, static_weight.outputs[0], "Directional", -1200, y)
        color, alpha = _blur_sample(group, inp, uv.outputs[0], weight, label, -60, y, "Directional Blur", "Closest")
        color_terms.append(color); alpha_terms.append(alpha); weight_terms.append(weight)

    total_weight = _blur_add_chain(group, weight_terms, vector=False, prefix="Directional Weight Sum", x=3800, y=-340)
    _finish_alpha_safe_blur(group, inp, out, color_terms, alpha_terms,
        total_weight=total_weight, enabled_socket=enabled.outputs[0], prefix="Directional Blur")
    group["fbp_blur_contract_version"] = 3
    group["fbp_effect_contract_version"] = 4
    group["fbp_blur_kind"] = "DIRECTIONAL"
    return group


def _create_layer_blend(name):
    """Create a pairwise layer blend from an image or flat procedural RGBA."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Source Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Source Color", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 0.0))
    _socket(group, "Source Alpha", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Use Procedural Source", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Source Opacity", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Use Hard Light", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    image = _node(group, "ShaderNodeTexImage", "Layer Below Image", -720, 80)
    image["fbp_mask_source_image_node"] = True
    try:
        image.interpolation = "Linear"
        image.extension = "CLIP"
    except (AttributeError, TypeError, ValueError):
        pass
    source_selector = _mix_rgb(group, "MIX", "Layer Below Source Selector", -520, 230, fac=inp.outputs["Use Procedural Source"], color_1=image.outputs["Color"], color_2=inp.outputs["Source Color"])
    normal = _mix_rgb(group, "MULTIPLY", "Imported Blend Mode", -420, 150, color_1=source_selector.outputs[0], color_2=inp.outputs["Color In"])
    normal["fbp_layer_blend_mix_node"] = True
    hard = _mix_rgb(group, "OVERLAY", "Hard Light", -420, -80, color_1=inp.outputs["Color In"], color_2=source_selector.outputs[0])
    selector = _mix_rgb(group, "MIX", "Blend Mode Selector", -160, 80, fac=inp.outputs["Use Hard Light"], color_1=normal.outputs[0], color_2=hard.outputs[0])
    inverse_procedural = _math(group, "SUBTRACT", "Use Image Source", -500, -260, value_2=inp.outputs["Use Procedural Source"])
    image_available = _math(group, "MULTIPLY", "Image Source Alpha", -300, -250, image.outputs["Alpha"], inverse_procedural.outputs[0])
    procedural_available = _math(group, "MULTIPLY", "Procedural Source Alpha", -300, -330, inp.outputs["Source Alpha"], inp.outputs["Use Procedural Source"])
    availability = _math(group, "ADD", "Blend Source Alpha", -110, -280, image_available.outputs[0], procedural_available.outputs[0])
    opacity = _math(group, "MULTIPLY", "Blend Source Opacity", 70, -230, availability.outputs[0], inp.outputs["Source Opacity"])
    effective = _math(group, "MULTIPLY", "Blend Source Availability", 250, -180, opacity.outputs[0], inp.outputs["Use Source Sample"])
    effective_factor = _math(group, "MULTIPLY", "Layer Blend Factor", 430, -100, effective.outputs[0], inp.outputs["Factor"])
    final = _mix_rgb(group, "MIX", "Layer Blend Result", 240, 80, fac=effective_factor.outputs[0], color_1=inp.outputs["Color In"], color_2=selector.outputs[0])
    try:
        source_selector.inputs[0].default_value = 0.0
        normal.inputs[0].default_value = 1.0
        hard.inputs[0].default_value = 1.0
        inverse_procedural.inputs[0].default_value = 1.0
    except (AttributeError, IndexError, TypeError, ValueError):
        pass

    links.new(inp.outputs["UV Vector"], image.inputs["Vector"])
    # Photoshop Hard Light is Overlay with the foreground/background roles swapped.
    links.new(final.outputs[0], out.inputs["Color Out"])
    group["fbp_layer_blend_contract_version"] = 2
    return group


def _create_white_balance(name):
    """Apply artist-friendly temperature and green/magenta tint correction."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Temperature", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Tint", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    temp_r = _math(group, "MULTIPLY", "Warm Red", -700, 300, value_1=inp.outputs["Temperature"], value_2=0.30)
    tint_r = _math(group, "MULTIPLY", "Tint Red", -700, 180, value_1=inp.outputs["Tint"], value_2=0.15)
    red_sum = _math(group, "ADD", "Red Balance", -500, 260, temp_r.outputs[0], tint_r.outputs[0])
    red = _math(group, "ADD", "Red Multiplier", -300, 260, value_1=1.0, value_2=red_sum.outputs[0])
    tint_g = _math(group, "MULTIPLY", "Tint Green", -700, 20, value_1=inp.outputs["Tint"], value_2=-0.25)
    green = _math(group, "ADD", "Green Multiplier", -300, 20, value_1=1.0, value_2=tint_g.outputs[0])
    temp_b = _math(group, "MULTIPLY", "Cool Blue", -700, -160, value_1=inp.outputs["Temperature"], value_2=-0.30)
    tint_b = _math(group, "MULTIPLY", "Tint Blue", -700, -280, value_1=inp.outputs["Tint"], value_2=0.15)
    blue_sum = _math(group, "ADD", "Blue Balance", -500, -220, temp_b.outputs[0], tint_b.outputs[0])
    blue = _math(group, "ADD", "Blue Multiplier", -300, -220, value_1=1.0, value_2=blue_sum.outputs[0])
    balance = _node(group, "ShaderNodeCombineColor", "White Balance Multipliers", -80, 80)
    try:
        balance.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    corrected = _mix_rgb(group, "MULTIPLY", "White Balanced Color", 160, 100, fac=1.0, color_1=inp.outputs["Color In"], color_2=balance.outputs[0])
    result = _mix_rgb(group, "MIX", "White Balance Factor", 400, 100, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=corrected.outputs[0])

    links.new(red.outputs[0], balance.inputs[0]); links.new(green.outputs[0], balance.inputs[1]); links.new(blue.outputs[0], balance.inputs[2])
    links.new(result.outputs[0], out.inputs["Color Out"])
    group["fbp_white_balance_version"] = 1
    return group


def _create_curves(name):
    """Expose Blender's native RGB Curves widget inside a private effect group."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links
    curves = _node(group, "ShaderNodeRGBCurve", "Frame By Plane Curves", -220, 120)
    curves["fbp_effect_curve_mapping"] = True
    curves["fbp_effect_curve_role"] = "COLOR_CURVES"
    try:
        curves.mapping.initialize()
        curves.mapping.update()
    except (AttributeError, RuntimeError, TypeError, ValueError):
        pass
    mix = _mix_rgb(group, "MIX", "Curves Factor", 120, 120, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=curves.outputs["Color"])
    links.new(inp.outputs["Color In"], curves.inputs["Color"])
    links.new(mix.outputs[0], out.inputs["Color Out"])
    group["fbp_curve_mapping_contract_version"] = 1
    return group


def _create_color_isolate(name):
    """Preserve a perceptual HSV color range while desaturating the rest."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Target Color", "INPUT", "NodeSocketColor", default=(1.0, 0.0, 0.0, 1.0))
    _socket(group, "Tolerance", "INPUT", "NodeSocketFloat", default=0.15, minimum=0.0, maximum=1.0)
    _socket(group, "Falloff", "INPUT", "NodeSocketFloat", default=0.10, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    distance = _perceptual_color_distance(
        group, inp.outputs["Color In"], inp.outputs["Target Color"], distance_name="Color Isolate Distance"
    )

    upper = _math(group, "ADD", "Color Isolate Outer Range", 540, -80, inp.outputs["Tolerance"], inp.outputs["Falloff"])
    transition = _node(group, "ShaderNodeMapRange", "Color Isolate Transition", 760, 150)
    transition.interpolation_type = "SMOOTHERSTEP"
    transition.clamp = True
    transition.inputs["To Min"].default_value = 1.0
    transition.inputs["To Max"].default_value = 0.0
    links.new(distance.outputs[0], transition.inputs["Value"])
    links.new(inp.outputs["Tolerance"], transition.inputs["From Min"]); links.new(upper.outputs[0], transition.inputs["From Max"])

    gray_value = _node(group, "ShaderNodeRGBToBW", "Color Isolate Grayscale", 540, -260)
    gray = _node(group, "ShaderNodeCombineColor", "Color Isolate Gray Color", 760, -260)
    try:
        gray.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    isolated = _mix_rgb(group, "MIX", "Color Isolate Mask", 980, 100, fac=transition.outputs["Result"], color_1=gray.outputs[0], color_2=inp.outputs["Color In"])
    result = _mix_rgb(group, "MIX", "Color Isolate Factor", 1200, 100, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=isolated.outputs[0])
    links.new(inp.outputs["Color In"], gray_value.inputs[0])
    for index in range(3):
        links.new(gray_value.outputs[0], gray.inputs[index])
    links.new(result.outputs[0], out.inputs["Color Out"])
    group["fbp_color_isolate_version"] = 2
    return group


def _create_replace_color(name):
    """Recolor one picked color range into another, like a selective recolor.

    The selection reuses Color Isolate's perceptual distance: Tolerance is the
    fully replaced range and Softness the feathered edge around it. Preserve
    Shading moves the selected pixels by the source-to-target HSV offset, so
    highlights, shadows and texture survive; at zero they become the flat
    target color.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Source Color", "INPUT", "NodeSocketColor", default=(1.0, 0.0, 0.0, 1.0))
    _socket(group, "Target Color", "INPUT", "NodeSocketColor", default=(0.0, 0.35, 1.0, 1.0))
    _socket(group, "Tolerance", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Preserve Shading", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    # Compare in a display-like (gamma 2.2) space: linear RGB squeezes the
    # reds, oranges and yellows together and Tolerance would feel uneven.
    pixel_display = _node(group, "ShaderNodeGamma", "Replace Color Pixel Display", -1340, 250)
    source_display = _node(group, "ShaderNodeGamma", "Replace Color Source Display", -1340, 20)
    for gamma, socket in ((pixel_display, inp.outputs["Color In"]), (source_display, inp.outputs["Source Color"])):
        gamma.inputs["Gamma"].default_value = 1.0 / 2.2
        links.new(socket, gamma.inputs["Color"])
    distance = _perceptual_color_distance(
        group, pixel_display.outputs[0], source_display.outputs[0], distance_name="Replace Color Distance",
        saturation_weight=0.25, value_weight=0.03,
    )
    safe_softness = _math(group, "MAXIMUM", "Replace Color Safe Softness", 540, -260, value_1=inp.outputs["Softness"], value_2=0.00001)
    upper = _math(group, "ADD", "Replace Color Outer Range", 540, -80, inp.outputs["Tolerance"], safe_softness.outputs[0])
    selection = _node(group, "ShaderNodeMapRange", "Replace Color Selection", 760, 150)
    selection.interpolation_type = "SMOOTHERSTEP"
    selection.clamp = True
    selection.inputs["To Min"].default_value = 1.0
    selection.inputs["To Max"].default_value = 0.0
    links.new(distance.outputs[0], selection.inputs["Value"])
    links.new(inp.outputs["Tolerance"], selection.inputs["From Min"]); links.new(upper.outputs[0], selection.inputs["From Max"])

    # Shaded result: pixel HSV + (target HSV - source HSV). Hue wraps around
    # the wheel; saturation and value clamp, so dark or pale pixels inside the
    # selection keep their relative shading instead of going flat.
    pixel_hsv = _node(group, "ShaderNodeSeparateColor", "Replace Color Pixel HSV", -1120, -420)
    source_hsv = _node(group, "ShaderNodeSeparateColor", "Replace Color Source HSV", -1120, -640)
    target_hsv = _node(group, "ShaderNodeSeparateColor", "Replace Color Target HSV", -1120, -860)
    shaded = _node(group, "ShaderNodeCombineColor", "Replace Color Shaded", 540, -560)
    try:
        pixel_hsv.mode = source_hsv.mode = target_hsv.mode = shaded.mode = "HSV"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(inp.outputs["Color In"], pixel_hsv.inputs[0])
    links.new(inp.outputs["Source Color"], source_hsv.inputs[0])
    links.new(inp.outputs["Target Color"], target_hsv.inputs[0])
    for index, channel in enumerate(("Hue", "Saturation", "Value")):
        y = -420 - index * 180
        offset = _math(group, "SUBTRACT", f"Replace Color {channel} Offset", -860, y, target_hsv.outputs[index], source_hsv.outputs[index])
        moved = _math(group, "ADD", f"Replace Color Shifted {channel}", -620, y, pixel_hsv.outputs[index], offset.outputs[0])
        if channel == "Hue":
            wrapped = _math(group, "FRACT", "Replace Color Wrapped Hue", -380, y)
        else:
            wrapped = _math(group, "ADD", f"Replace Color Clamped {channel}", -380, y, value_2=0.0)
            wrapped.use_clamp = True
        links.new(moved.outputs[0], wrapped.inputs[0])
        links.new(wrapped.outputs[0], shaded.inputs[index])

    replacement = _mix_rgb(group, "MIX", "Replace Color Preserve Shading", 760, -420, fac=inp.outputs["Preserve Shading"], color_1=inp.outputs["Target Color"], color_2=shaded.outputs[0])

    amount = _math(group, "MULTIPLY", "Replace Color Amount", 980, 150, selection.outputs["Result"], inp.outputs["Factor"])
    result = _mix_rgb(group, "MIX", "Replace Color Result", 1200, 100, fac=amount.outputs[0], color_1=inp.outputs["Color In"], color_2=replacement.outputs[0])

    # Debug Preview 1 (Selection) shows the weighted selection in grey.
    selection_grey = _node(group, "ShaderNodeCombineColor", "Replace Color Selection Grey", 1200, -120)
    try:
        selection_grey.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    for index in range(3):
        links.new(amount.outputs[0], selection_grey.inputs[index])
    show_selection = _math(group, "GREATER_THAN", "Replace Color Debug Active", 1200, 300, value_1=inp.outputs["Debug Preview"], value_2=0.5)
    preview = _mix_rgb(group, "MIX", "Replace Color Debug Preview", 1420, 100, fac=show_selection.outputs[0], color_1=result.outputs[0], color_2=selection_grey.outputs[0])
    links.new(preview.outputs[0], out.inputs["Color Out"])
    group["fbp_replace_color_version"] = 1
    return group


def _create_recolor(name):
    """Map source luminance through a user-editable native Color Ramp."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    luma = _node(group, "ShaderNodeRGBToBW", "Recolor Luminance", -520, 120)
    ramp = _configure_effect_color_ramp(
        _node(group, "ShaderNodeValToRGB", "Recolor Ramp", -260, 120),
        "RECOLOR",
        ((0.0, (0.02, 0.02, 0.02, 1.0)), (1.0, (1.0, 1.0, 1.0, 1.0))),
    )
    mix = _mix_rgb(group, "MIX", "Recolor Mix", 180, 100, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=ramp.outputs["Color"])
    links.new(inp.outputs["Color In"], luma.inputs[0])
    links.new(luma.outputs[0], ramp.inputs["Fac"])
    links.new(mix.outputs[0], out.inputs["Color Out"])
    group["fbp_color_ramp_contract_version"] = 1
    return group


def _create_gradient_map(name):
    """Figma-inspired Gradient Map: luminance through an editable ramp."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links
    luma = _node(group, "ShaderNodeRGBToBW", "Gradient Map Luminance", -520, 120)
    ramp = _configure_effect_color_ramp(
        _node(group, "ShaderNodeValToRGB", "Gradient Map Ramp", -260, 120),
        "GRADIENT_MAP",
        ((0.0, (0.02, 0.03, 0.08, 1.0)), (0.52, (0.58, 0.12, 0.78, 1.0)), (1.0, (1.0, 0.88, 0.24, 1.0))),
    )
    mix = _mix_rgb(group, "MIX", "Gradient Map Mix", 180, 100, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=ramp.outputs["Color"])
    links.new(inp.outputs["Color In"], luma.inputs[0])
    links.new(luma.outputs[0], ramp.inputs["Fac"])
    links.new(mix.outputs[0], out.inputs["Color Out"])
    group["fbp_color_ramp_contract_version"] = 1
    return group


def _create_channel_mixer(name):
    """Lightweight RGB channel gain mixer for grading and false-color looks."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Red", "INPUT", "NodeSocketFloat", default=1.0, minimum=-2.0, maximum=2.0)
    _socket(group, "Green", "INPUT", "NodeSocketFloat", default=1.0, minimum=-2.0, maximum=2.0)
    _socket(group, "Blue", "INPUT", "NodeSocketFloat", default=1.0, minimum=-2.0, maximum=2.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links
    split = _node(group, "ShaderNodeSeparateColor", "Source RGB", -520, 120)
    combine = _node(group, "ShaderNodeCombineColor", "Mixed RGB", 140, 120)
    try:
        split.mode = 'RGB'
        combine.mode = 'RGB'
    except (AttributeError, TypeError, ValueError):
        pass
    red = _math(group, "MULTIPLY", "Red Gain", -250, 260, _output(split, "Red", 0), inp.outputs["Red"])
    green = _math(group, "MULTIPLY", "Green Gain", -250, 120, _output(split, "Green", 1), inp.outputs["Green"])
    blue = _math(group, "MULTIPLY", "Blue Gain", -250, -20, _output(split, "Blue", 2), inp.outputs["Blue"])
    mix = _mix_rgb(group, "MIX", "Channel Mixer Factor", 430, 120, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=combine.outputs[0])
    links.new(inp.outputs["Color In"], split.inputs[0])
    links.new(red.outputs[0], _input(combine, "Red", 0))
    links.new(green.outputs[0], _input(combine, "Green", 1))
    links.new(blue.outputs[0], _input(combine, "Blue", 2))
    links.new(mix.outputs[0], out.inputs["Color Out"])
    return group


def _create_dither(name):
    """True ordered dithering.

    This version intentionally removes the previous symbol/halftone approach.
    It performs the classic ordered-dither operation in shader math:

        adjusted luminance -> ink density -> compare against a threshold matrix

    The pattern is a binary pixel grid.  Bayer modes use fixed threshold
    matrices; Noise uses stable per-cell white noise; Threshold is the plain
    one-bit fallback; Line Screen is kept as a practical screen-style option.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Style", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=4.0)
    _socket(group, "Size", "INPUT", "NodeSocketFloat", default=3.0, minimum=1.0, maximum=512.0)
    _socket(group, "Texel X", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.000001, maximum=1.0)
    _socket(group, "Texel Y", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.000001, maximum=1.0)
    _socket(group, "Brightness", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=8.0)
    _socket(group, "Contrast", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=8.0)
    _socket(group, "Mono", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Mono Color", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 1.0))
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    def _bayer2_value(x_bit, y_bit, label, x, y):
        """Return the exact 2x2 Bayer index: 2*x + 3*y - 4*x*y."""
        x_term = _math(group, "MULTIPLY", f"{label} X", x, y + 100, value_1=x_bit, value_2=2.0)
        y_term = _math(group, "MULTIPLY", f"{label} Y", x, y - 20, value_1=y_bit, value_2=3.0)
        xy = _math(group, "MULTIPLY", f"{label} XY", x, y - 140, x_bit, y_bit)
        xy_term = _math(group, "MULTIPLY", f"{label} XY Correction", x + 200, y - 140, value_1=xy.outputs[0], value_2=4.0)
        base = _math(group, "ADD", f"{label} Base", x + 200, y + 40, x_term.outputs[0], y_term.outputs[0])
        value = _math(group, "SUBTRACT", f"{label} Index", x + 400, y + 40, base.outputs[0], xy_term.outputs[0])
        return value.outputs[0]

    def _threshold_mask(density_sock, threshold_sock, name, x, y):
        node = _math(group, "GREATER_THAN", name, x, y, density_sock, threshold_sock)
        return node.outputs[0]

    def _const(value, name, x, y):
        node = _math(group, "ADD", name, x, y, value_1=0.0, value_2=float(value))
        return node.outputs[0]

    # --- Source tone: luminance to ink density --------------------------
    luma = _node(group, "ShaderNodeRGBToBW", "Dither Luminance", -1760, 520)
    bright = _math(group, "MULTIPLY", "Dither Brightness", -1540, 520, luma.outputs[0], inp.outputs["Brightness"])
    center = _math(group, "SUBTRACT", "Dither Center", -1320, 520, value_1=bright.outputs[0], value_2=0.5)
    contrast = _math(group, "MULTIPLY", "Dither Contrast", -1100, 520, center.outputs[0], inp.outputs["Contrast"])
    restore = _math(group, "ADD", "Dither Restore", -880, 520, value_1=contrast.outputs[0], value_2=0.5)
    clamp_low = _math(group, "MAXIMUM", "Dither Clamp Low", -660, 520, value_1=restore.outputs[0], value_2=0.0)
    tone = _math(group, "MINIMUM", "Dither Clamp High", -440, 520, value_1=clamp_low.outputs[0], value_2=1.0)
    density = _math(group, "SUBTRACT", "Dither Ink Density", -220, 520, value_1=1.0, value_2=tone.outputs[0])

    links.new(inp.outputs["Color In"], luma.inputs[0])

    # --- Pixel coordinate grid -----------------------------------------
    # The previous Dither grid used a fixed 0..1 UV scale.  On non-square or
    # resized planes this made each dither cell stretch with the object, and on
    # some procedural materials the external UV socket could be missing, making
    # one huge cell cover the whole plane.  Use the material UV coordinates and
    # source texel size instead: floor(U * image_width / Pixel Size).  This
    # keeps the Bayer pixels square in image space and independent from the
    # physical plane size.
    texcoord = _node(group, "ShaderNodeTexCoord", "Dither Stable UV", -1980, -40)
    separate = _node(group, "ShaderNodeSeparateXYZ", "Dither UV", -1760, -40)
    safe_size = _math(group, "MAXIMUM", "Dither Safe Size", -1540, -40, value_1=inp.outputs["Size"], value_2=1.0)
    safe_texel_x = _math(group, "MAXIMUM", "Dither Safe Texel X", -1540, -220, value_1=inp.outputs["Texel X"], value_2=0.000001)
    safe_texel_y = _math(group, "MAXIMUM", "Dither Safe Texel Y", -1540, -380, value_1=inp.outputs["Texel Y"], value_2=0.000001)
    source_width = _math(group, "DIVIDE", "Dither Source Width", -1320, -220, value_1=1.0, value_2=safe_texel_x.outputs[0])
    source_height = _math(group, "DIVIDE", "Dither Source Height", -1320, -380, value_1=1.0, value_2=safe_texel_y.outputs[0])
    cells_x = _math(group, "DIVIDE", "Dither Cells X", -1100, 80, source_width.outputs[0], safe_size.outputs[0])
    cells_y = _math(group, "DIVIDE", "Dither Cells Y", -1100, -160, source_height.outputs[0], safe_size.outputs[0])
    scaled_x = _math(group, "MULTIPLY", "Dither Pixel X Scaled", -880, 80, separate.outputs["X"], cells_x.outputs[0])
    scaled_y = _math(group, "MULTIPLY", "Dither Pixel Y Scaled", -880, -160, separate.outputs["Y"], cells_y.outputs[0])
    cell_x = _math(group, "FLOOR", "Dither Pixel X", -660, 80, scaled_x.outputs[0])
    cell_y = _math(group, "FLOOR", "Dither Pixel Y", -660, -160, scaled_y.outputs[0])

    links.new(texcoord.outputs["UV"], separate.inputs[0])

    # Compute Bayer indices arithmetically instead of evaluating one compare,
    # gate and weighted sum for every matrix cell. The recursive identity is:
    # B4(x,y) = 4*B2(x mod 2,y mod 2) + B2(floor(x/2),floor(y/2)).
    # This preserves the exact matrix while cutting dozens of per-pixel nodes.
    x4 = _math(group, "MODULO", "Dither X4", -440, 220, value_1=cell_x.outputs[0], value_2=4.0)
    y4 = _math(group, "MODULO", "Dither Y4", -440, 40, value_1=cell_y.outputs[0], value_2=4.0)
    x2 = _math(group, "MODULO", "Dither X2", -220, 220, value_1=x4.outputs[0], value_2=2.0)
    y2 = _math(group, "MODULO", "Dither Y2", -220, 40, value_1=y4.outputs[0], value_2=2.0)
    x_high_div = _math(group, "DIVIDE", "Dither X High / 2", -220, -160, value_1=x4.outputs[0], value_2=2.0)
    y_high_div = _math(group, "DIVIDE", "Dither Y High / 2", -220, -340, value_1=y4.outputs[0], value_2=2.0)
    x_high = _math(group, "FLOOR", "Dither X High", 0, -160, x_high_div.outputs[0])
    y_high = _math(group, "FLOOR", "Dither Y High", 0, -340, y_high_div.outputs[0])

    bayer_low = _bayer2_value(x2.outputs[0], y2.outputs[0], "Bayer Low Bits", 320, 260)
    bayer_high = _bayer2_value(x_high.outputs[0], y_high.outputs[0], "Bayer High Bits", 320, -180)
    low_scaled = _math(group, "MULTIPLY", "Bayer4 Low Scaled", 920, 260, value_1=bayer_low, value_2=4.0)
    bayer4_index = _math(group, "ADD", "Bayer4 Index", 1140, 260, low_scaled.outputs[0], bayer_high)
    bayer4_half = _math(group, "ADD", "Bayer4 Half Step", 1360, 260, value_1=bayer4_index.outputs[0], value_2=0.5)
    bayer4_normalized = _math(group, "DIVIDE", "Bayer4 Threshold", 1580, 260, value_1=bayer4_half.outputs[0], value_2=16.0)
    bayer4_mask = _threshold_mask(density.outputs[0], bayer4_normalized.outputs[0], "Bayer 4x4 Mask", 2460, 360)

    bayer2_half = _math(group, "ADD", "Bayer2 Half Step", 1140, -80, value_1=bayer_low, value_2=0.5)
    bayer2_normalized = _math(group, "DIVIDE", "Bayer2 Threshold", 1360, -80, value_1=bayer2_half.outputs[0], value_2=4.0)
    bayer2_mask = _threshold_mask(density.outputs[0], bayer2_normalized.outputs[0], "Bayer 2x2 Mask", 2460, -80)

    # Stable per-cell stochastic dithering.  This is not error diffusion, but
    # it is a real threshold comparison rather than decorative symbol output.
    cell_vec = _node(group, "ShaderNodeCombineXYZ", "Dither Cell Vector", 1560, -360)
    noise = _node(group, "ShaderNodeTexWhiteNoise", "Dither Noise Threshold", 1780, -360)
    try:
        noise.noise_dimensions = "3D"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(cell_x.outputs[0], cell_vec.inputs["X"])
    links.new(cell_y.outputs[0], cell_vec.inputs["Y"])
    links.new(inp.outputs["Size"], cell_vec.inputs["Z"])
    links.new(cell_vec.outputs[0], noise.inputs["Vector"])
    noise_mask = _threshold_mask(density.outputs[0], _output(noise, "Value", 1), "Noise Dither Mask", 2460, -360)

    threshold_value = _const(0.5, "Plain Threshold Value", 1780, -560)
    plain_mask = _threshold_mask(density.outputs[0], threshold_value, "Plain Threshold Mask", 2460, -560)

    # Line screen: threshold against local fractional Y inside the dither pixel.
    local_y = _math(group, "FRACT", "Line Screen Local Y", 1780, -760, scaled_y.outputs[0])
    line_mask = _threshold_mask(density.outputs[0], local_y.outputs[0], "Line Screen Mask", 2460, -760)

    selected_mask = bayer4_mask
    selected_mask = _float_style_select(group, links, selected_mask, bayer2_mask, inp.outputs["Style"], 1, x=2700, y=260, label="Dither Style")
    selected_mask = _float_style_select(group, links, selected_mask, noise_mask, inp.outputs["Style"], 2, x=2700, y=60, label="Dither Style")
    selected_mask = _float_style_select(group, links, selected_mask, plain_mask, inp.outputs["Style"], 3, x=2700, y=-140, label="Dither Style")
    selected_mask = _float_style_select(group, links, selected_mask, line_mask, inp.outputs["Style"], 4, x=2700, y=-340, label="Dither Style")

    # --- Output ----------------------------------------------------------
    paper = _node(group, "ShaderNodeRGB", "Dither Paper White", 3360, -180)
    try:
        paper.outputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
    except (AttributeError, TypeError, ValueError):
        pass
    ink_color = _mix_rgb(group, "MIX", "Dither Ink Color", 3360, 120, fac=inp.outputs["Mono"], color_1=inp.outputs["Color In"], color_2=inp.outputs["Mono Color"])
    dithered = _mix_rgb(group, "MIX", "Dithered Output", 3600, 60, fac=selected_mask, color_1=paper.outputs[0], color_2=ink_color.outputs[0])
    final = _mix_rgb(group, "MIX", "Dither Factor", 3840, 60, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=dithered.outputs[0])

    links.new(final.outputs[0], out.inputs["Color Out"])
    group["fbp_dither_contract_version"] = 11
    return group


# Average light a highlight leaves around it, scaled so that Intensity 1 reads as
# a clear halo around a small light.
BLOOM_HALO_GAIN = 3.0


def _create_bloom(name):
    """Alpha-safe glow of the source highlights that spreads past the silhouette.

    Up to 25 taps on a per-pixel turned spiral gather the highlights around
    each pixel. The halo is added on top of ``Color In``, so the color effects
    evaluated before Bloom stay visible; only the halo reads the source image.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Threshold", "INPUT", "NodeSocketFloat", default=0.72, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.18, minimum=0.001, maximum=1.0)
    _socket(group, "Size", "INPUT", "NodeSocketFloat", default=0.2, minimum=0.0, maximum=1.0)
    _socket(group, "Intensity", "INPUT", "NodeSocketFloat", default=0.65, minimum=0.0, maximum=4.0)
    _socket(group, "Glow Color", "INPUT", "NodeSocketColor", default=(1.0, 0.95, 0.85, 1.0))
    _socket(group, "Samples", "INPUT", "NodeSocketInt", default=17, minimum=3, maximum=25)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Texel X", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Texel Y", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    # Threshold and Softness are picked on the brightness the eye sees, while
    # the samples are linear: convert the two ends of the ramp once.
    high = _math(group, "ADD", "Bloom Highlight End", -2300, 1100, inp.outputs["Threshold"], inp.outputs["Softness"])
    high_limit = _math(group, "MINIMUM", "Bloom Highlight End Limit", -2120, 1100, value_1=high.outputs[0], value_2=1.0)
    low_limit = _math(group, "MINIMUM", "Bloom Highlight Start", -2120, 1240, value_1=inp.outputs["Threshold"], value_2=0.98)
    high_linear = _math(group, "POWER", "Bloom Linear End", -1940, 1100, value_1=high_limit.outputs[0], value_2=2.2).outputs[0]
    low_linear = _math(group, "POWER", "Bloom Linear Start", -1940, 1240, value_1=low_limit.outputs[0], value_2=2.2).outputs[0]

    def highlight(color, label, x, y):
        luma = _node(group, "ShaderNodeRGBToBW", f"{label} Luminance", x, y)
        ramp = _node(group, "ShaderNodeMapRange", f"{label} Highlight", x + 170, y)
        ramp.interpolation_type = "SMOOTHSTEP"
        links.new(color, luma.inputs[0])
        links.new(luma.outputs[0], ramp.inputs["Value"])
        links.new(low_linear, ramp.inputs["From Min"])
        links.new(high_linear, ramp.inputs["From Max"])
        return ramp.outputs["Result"]

    # Size is a share of the image height, so the same value looks the same on
    # a small sketch and on a 4K scan.
    image_aspect = _math(group, "DIVIDE", "Bloom Image Aspect", -2300, 700, inp.outputs["Texel Y"], inp.outputs["Texel X"])
    size_x = _math(group, "DIVIDE", "Bloom Size X", -2120, 700, inp.outputs["Size"], image_aspect.outputs[0])
    radius_vector = _node(group, "ShaderNodeCombineXYZ", "Bloom Radius Vector", -1940, 700)
    links.new(size_x.outputs[0], radius_vector.inputs["X"])
    links.new(inp.outputs["Size"], radius_vector.inputs["Y"])
    safe_samples = _math(group, "MAXIMUM", "Bloom Safe Samples", -2300, 880, value_1=inp.outputs["Samples"], value_2=1.0)
    step = _math(group, "DIVIDE", "Bloom Step", -2120, 880, value_1=1.0, value_2=safe_samples.outputs[0]).outputs[0]
    noise = _node(group, "ShaderNodeTexWhiteNoise", "Bloom Pixel Noise", -2300, 500)
    noise.noise_dimensions = "3D"
    links.new(inp.outputs["UV Vector"], noise.inputs["Vector"])
    channels = _node(group, "ShaderNodeSeparateColor", "Bloom Pixel Noise Channels", -2120, 500)
    links.new(noise.outputs["Color"], channels.inputs[0])
    angle = _math(group, "MULTIPLY", "Bloom Pixel Turn", -1940, 500, value_1=channels.outputs[0], value_2=6.283185307179586).outputs[0]
    slide = channels.outputs[1]

    # Distances grow linearly, so the taps crowd around the center: a bright
    # core with a long tail. Each tap slides inside its own ring at every pixel.
    color_terms, weight_terms = [], []
    for index in range(25):
        label = f"Tap {index + 1}"
        y = 610 - index * 190
        ring = _math(group, "ADD", f"Bloom {label} Ring", -1700, y, value_1=slide, value_2=float(index))
        distance = _math(group, "MULTIPLY", f"Bloom {label} Distance", -1530, y, ring.outputs[0], step)
        # (1 - distance squared) squared: the halo ends without a visible rim.
        square = _math(group, "MULTIPLY", f"Bloom {label} Distance Squared", -1360, y - 90, distance.outputs[0], distance.outputs[0])
        falloff = _math(group, "SUBTRACT", f"Bloom {label} Falloff", -1190, y - 90, value_1=1.0, value_2=square.outputs[0])
        smooth = _math(group, "MULTIPLY", f"Bloom {label} Smooth Falloff", -1020, y - 90, falloff.outputs[0], falloff.outputs[0])
        weight = _blur_dynamic_weight(group, inp.outputs["Samples"], index, smooth.outputs[0], "Bloom", -850, y - 90)
        uv = _blur_spiral_uv(group, inp, angle, radius_vector.outputs[0], index, distance.outputs[0], f"Bloom {label}", -1190, y)
        image = _source_image_node(group, f"Bloom {label}", -620, y)
        # Nothing shines in from outside the picture.
        image["fbp_source_extension"] = "CLIP"
        image.extension = "CLIP"
        # Linear would use mipmaps on the GPU, and the turned taps pick the
        # smallest ones: small highlights would fade away before Threshold.
        image["fbp_source_interpolation"] = "Closest"
        image.interpolation = "Closest"
        links.new(uv, image.inputs["Vector"])
        light = _math(group, "MULTIPLY", f"{label} Light", 60, y - 60, highlight(image.outputs["Color"], f"Bloom {label}", -330, y - 60), image.outputs["Alpha"])
        lit = _vector_math(group, "SCALE", f"{label} Lit Color", 230, y, image.outputs["Color"])
        links.new(light.outputs[0], _input(lit, "Scale", 3))
        weighted = _vector_math(group, "SCALE", f"{label} Color Weight", 400, y, lit.outputs[0])
        links.new(weight, _input(weighted, "Scale", 3))
        color_terms.append(weighted.outputs[0])
        weight_terms.append(weight)
    color_sum = _blur_add_chain(group, color_terms, vector=True, prefix="Bloom Color Sum", x=620, y=350)
    weight_sum = _blur_add_chain(group, weight_terms, vector=False, prefix="Bloom Weight Sum", x=620, y=-340)

    x = 4400
    strength = _math(group, "MULTIPLY", "Bloom Strength", x, -500, inp.outputs["Intensity"], inp.outputs["Factor"])
    gain = _math(group, "MULTIPLY", "Bloom Gain", x + 170, -500, value_1=strength.outputs[0], value_2=BLOOM_HALO_GAIN)
    safe_weight = _math(group, "MAXIMUM", "Safe Bloom Weight", x, -340, value_1=weight_sum, value_2=0.0001)
    normalize = _math(group, "DIVIDE", "Bloom Normalization", x + 340, -340, gain.outputs[0], safe_weight.outputs[0])
    sampled = _vector_math(group, "SCALE", "Bloom Sampled Glow", x + 510, 350, color_sum)
    links.new(normalize.outputs[0], _input(sampled, "Scale", 3))
    # Color and gradient planes have no image to sample: their own bright
    # areas glow in place.
    local_light = _math(group, "MULTIPLY", "Bloom Local Light", x + 340, 120, highlight(inp.outputs["Color In"], "Bloom Local", x, 120), strength.outputs[0])
    local = _vector_math(group, "SCALE", "Bloom Local Glow", x + 510, 120, inp.outputs["Color In"])
    links.new(local_light.outputs[0], _input(local, "Scale", 3))
    source = _mix_rgb(group, "MIX", "Bloom Glow Source", x + 700, 250, fac=inp.outputs["Use Image Sample"], color_1=local.outputs[0], color_2=sampled.outputs[0])
    source.use_clamp = False
    glow = _vector_math(group, "MULTIPLY", "Bloom Tinted Glow", x + 880, 250, source.outputs[0], inp.outputs["Glow Color"]).outputs[0]

    # The layer ends at the picture border: fade the halo out before it, or a
    # drawing close to the border would show a straight cut.
    border = _node(group, "ShaderNodeSeparateXYZ", "Bloom Border Coordinates", x, -900)
    links.new(inp.outputs["UV Vector"], border.inputs[0])
    sides = []
    for axis, offset in (("X", 0), ("Y", -180)):
        centered = _math(group, "SUBTRACT", f"Bloom Border Center {axis}", x + 170, -900 + offset, value_1=border.outputs[axis], value_2=0.5)
        absolute = _math(group, "ABSOLUTE", f"Bloom Border Offset {axis}", x + 340, -900 + offset, centered.outputs[0])
        sides.append(_math(group, "SUBTRACT", f"Bloom Border Distance {axis}", x + 510, -900 + offset, value_1=0.5, value_2=absolute.outputs[0]).outputs[0])
    side_x = _math(group, "MULTIPLY", "Bloom Border Distance X Scaled", x + 680, -900, sides[0], image_aspect.outputs[0])
    nearest = _math(group, "MINIMUM", "Bloom Nearest Border", x + 850, -980, side_x.outputs[0], sides[1])
    fade_width = _math(group, "MULTIPLY_ADD", "Bloom Border Fade Width", x + 680, -1160, inp.outputs["Size"], 0.5, 0.0001)
    fade = _node(group, "ShaderNodeMapRange", "Bloom Border Fade", x + 1020, -980)
    fade.interpolation_type = "SMOOTHSTEP"
    links.new(nearest.outputs[0], fade.inputs["Value"])
    links.new(fade_width.outputs[0], fade.inputs["From Max"])

    # Lay the glow over the premultiplied layer: it adds light on the drawing
    # and brings its own coverage where the layer is transparent.
    alpha_in = inp.outputs["Alpha In"]
    glow_channels = _node(group, "ShaderNodeSeparateXYZ", "Bloom Glow Channels", x + 1060, -120)
    links.new(glow, glow_channels.inputs[0])
    peak_rg = _math(group, "MAXIMUM", "Bloom Peak Red Green", x + 1230, -120, glow_channels.outputs[0], glow_channels.outputs[1])
    peak = _math(group, "MAXIMUM", "Bloom Peak", x + 1400, -120, peak_rg.outputs[0], glow_channels.outputs[2])
    coverage = _math(group, "MINIMUM", "Bloom Coverage", x + 1570, -120, value_1=peak.outputs[0], value_2=1.0)
    empty = _math(group, "SUBTRACT", "Bloom Empty Area", x + 1060, -400, value_1=1.0, value_2=alpha_in)
    halo_area = _math(group, "MULTIPLY", "Bloom Halo Area", x + 1230, -400, empty.outputs[0], fade.outputs["Result"])
    alpha_out = _math(group, "MULTIPLY_ADD", "Bloom Final Alpha", x + 1740, -200, halo_area.outputs[0], coverage.outputs[0], alpha_in)
    glow_area = _math(group, "ADD", "Bloom Glow Area", x + 1400, -400, halo_area.outputs[0], alpha_in)
    layer = _vector_math(group, "SCALE", "Bloom Premultiplied Layer", x + 1570, 350, inp.outputs["Color In"])
    links.new(alpha_in, _input(layer, "Scale", 3))
    placed = _vector_math(group, "SCALE", "Bloom Placed Glow", x + 1570, 200, glow)
    links.new(glow_area.outputs[0], _input(placed, "Scale", 3))
    total = _vector_math(group, "ADD", "Bloom Light Sum", x + 1740, 300, layer.outputs[0], placed.outputs[0])
    safe_alpha = _math(group, "MAXIMUM", "Safe Bloom Alpha", x + 1910, -100, value_1=alpha_out.outputs[0], value_2=0.00001)
    reciprocal = _math(group, "DIVIDE", "Bloom Unpremultiply Factor", x + 2080, -100, value_1=1.0, value_2=safe_alpha.outputs[0])
    straight = _vector_math(group, "SCALE", "Bloom Straight Color", x + 2250, 300, total.outputs[0])
    links.new(reciprocal.outputs[0], _input(straight, "Scale", 3))
    visible = _math(group, "GREATER_THAN", "Visible Bloom Alpha", x + 2080, 80, value_1=alpha_out.outputs[0], value_2=0.00001)
    final = _mix_rgb(group, "MIX", "Bloom Output", x + 2430, 300, fac=visible.outputs[0], color_1=inp.outputs["Color In"], color_2=straight.outputs[0])

    links.new(final.outputs[0], out.inputs["Color Out"])
    links.new(alpha_out.outputs[0], out.inputs["Alpha Out"])
    group["fbp_effect_contract_version"] = 2
    return group


def _create_filter_presets(name):
    """Figma-inspired quick filter stack: sepia, warm, cool and noir."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Sepia", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Warm", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Cool", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Noir", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    luma = _node(group, "ShaderNodeRGBToBW", "Filter Luminance", -900, 160)
    gray = _node(group, "ShaderNodeCombineColor", "Filter Grayscale", -700, 160)
    sepia_tone = _mix_rgb(group, "MULTIPLY", "Filter Sepia Tone", -470, 160, color_1=gray.outputs[0])
    sepia_tone.inputs[2].default_value = (1.22, 0.94, 0.62, 1.0)
    sepia_mix = _mix_rgb(group, "MIX", "Sepia Amount", -220, 160, fac=inp.outputs["Sepia"], color_1=inp.outputs["Color In"], color_2=sepia_tone.outputs[0])
    warm_mix = _mix_rgb(group, "SCREEN", "Warm Amount", 20, 160, fac=inp.outputs["Warm"], color_1=sepia_mix.outputs[0])
    warm_mix.inputs[2].default_value = (1.0, 0.46, 0.10, 1.0)
    cool_mix = _mix_rgb(group, "SCREEN", "Cool Amount", 260, 160, fac=inp.outputs["Cool"], color_1=warm_mix.outputs[0])
    cool_mix.inputs[2].default_value = (0.18, 0.46, 1.0, 1.0)

    noir_center = _math(group, "SUBTRACT", "Noir Center", -470, -120, value_1=luma.outputs[0], value_2=0.5)
    noir_contrast = _math(group, "MULTIPLY", "Noir Contrast", -270, -120, value_1=noir_center.outputs[0], value_2=1.75)
    noir_restore = _math(group, "ADD", "Noir Restore", -70, -120, value_1=noir_contrast.outputs[0], value_2=0.5)
    noir_low = _math(group, "MAXIMUM", "Noir Min", 130, -120, value_1=noir_restore.outputs[0], value_2=0.0)
    noir_clamp = _math(group, "MINIMUM", "Noir Max", 330, -120, value_1=noir_low.outputs[0], value_2=1.0)
    noir_color = _node(group, "ShaderNodeCombineColor", "Noir Color", 530, -120)
    noir_mix = _mix_rgb(group, "MIX", "Noir Amount", 620, 160, fac=inp.outputs["Noir"], color_1=cool_mix.outputs[0], color_2=noir_color.outputs[0])
    final = _mix_rgb(group, "MIX", "Filter Presets Factor", 860, 160, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=noir_mix.outputs[0])

    try:
        gray.mode = 'RGB'
        noir_color.mode = 'RGB'
    except (AttributeError, TypeError, ValueError):
        pass

    links.new(inp.outputs["Color In"], luma.inputs[0])
    for channel in ("Red", "Green", "Blue"):
        if channel in gray.inputs:
            links.new(luma.outputs[0], gray.inputs[channel])
        if channel in noir_color.inputs:
            links.new(noir_clamp.outputs[0], noir_color.inputs[channel])

    links.new(final.outputs[0], out.inputs["Color Out"])
    return group


def _create_solarize(name):
    """Invert highlights above a luminance threshold with a soft transition."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Threshold", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=1.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    luma = _node(group, "ShaderNodeRGBToBW", "Solarize Luminance", -680, 180)
    delta = _math(group, "SUBTRACT", "Luminance Above Threshold", -470, 180, luma.outputs[0], inp.outputs["Threshold"])
    safe_softness = _math(group, "MAXIMUM", "Safe Solarize Softness", -470, -40, value_1=inp.outputs["Softness"], value_2=0.00001)
    normalize = _math(group, "DIVIDE", "Solarize Transition", -250, 180, delta.outputs[0], safe_softness.outputs[0])
    center = _math(group, "ADD", "Centered Solarize Transition", -50, 180, value_1=normalize.outputs[0], value_2=0.5)
    clamp_low = _math(group, "MAXIMUM", "Solarize Mask Minimum", 140, 180, value_1=center.outputs[0], value_2=0.0)
    clamp = _math(group, "MINIMUM", "Solarize Mask", 320, 180, value_1=clamp_low.outputs[0], value_2=1.0)
    invert = _node(group, "ShaderNodeInvert", "Solarized Color", -50, -80)
    amount = _math(group, "MULTIPLY", "Solarize Amount", 340, 180, clamp.outputs[0], inp.outputs["Factor"])
    mix = _mix_rgb(group, "MIX", "Solarize Mix", 560, 80, fac=amount.outputs[0], color_1=inp.outputs["Color In"], color_2=invert.outputs[0])

    links.new(inp.outputs["Color In"], luma.inputs[0])
    links.new(inp.outputs["Color In"], invert.inputs[1])
    links.new(mix.outputs[0], out.inputs["Color Out"])
    return group


def _create_tritone(name):
    """Map source luminance to editable shadow, midtone and highlight colors."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Shadows Tone", "INPUT", "NodeSocketColor", default=(0.02, 0.03, 0.08, 1.0))
    _socket(group, "Midtones Tone", "INPUT", "NodeSocketColor", default=(0.55, 0.20, 0.22, 1.0))
    _socket(group, "Highlights Tone", "INPUT", "NodeSocketColor", default=(1.0, 0.86, 0.55, 1.0))
    _socket(group, "Midpoint", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.01, maximum=0.99)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    luma = _node(group, "ShaderNodeRGBToBW", "Tritone Luminance", -760, 170)
    safe_mid = _math(group, "MAXIMUM", "Safe Tritone Midpoint", -560, 40, value_1=inp.outputs["Midpoint"], value_2=0.00001)
    inverse_mid = _math(group, "SUBTRACT", "Highlight Range", -560, -120, value_1=1.0, value_2=inp.outputs["Midpoint"])
    safe_inverse = _math(group, "MAXIMUM", "Safe Highlight Range", -360, -120, value_1=inverse_mid.outputs[0], value_2=0.00001)
    low_t = _math(group, "DIVIDE", "Shadow to Midtone", -350, 200, luma.outputs[0], safe_mid.outputs[0])
    low_clamp_min = _math(group, "MAXIMUM", "Shadow Midtone Clamp Minimum", -150, 200, value_1=low_t.outputs[0], value_2=0.0)
    low_clamp = _math(group, "MINIMUM", "Shadow Midtone Clamp", 40, 200, value_1=low_clamp_min.outputs[0], value_2=1.0)
    high_delta = _math(group, "SUBTRACT", "Luminance Above Midpoint", -360, 40, luma.outputs[0], inp.outputs["Midpoint"])
    high_t = _math(group, "DIVIDE", "Midtone to Highlight", -150, 40, high_delta.outputs[0], safe_inverse.outputs[0])
    high_clamp_min = _math(group, "MAXIMUM", "Midtone Highlight Clamp Minimum", 40, 40, value_1=high_t.outputs[0], value_2=0.0)
    high_clamp = _math(group, "MINIMUM", "Midtone Highlight Clamp", 230, 40, value_1=high_clamp_min.outputs[0], value_2=1.0)
    lower_mix = _mix_rgb(group, "MIX", "Shadow Midtone Mix", 60, 250, fac=low_clamp.outputs[0], color_1=inp.outputs["Shadows Tone"], color_2=inp.outputs["Midtones Tone"])
    upper_mix = _mix_rgb(group, "MIX", "Midtone Highlight Mix", 260, 80, fac=high_clamp.outputs[0], color_1=inp.outputs["Midtones Tone"], color_2=inp.outputs["Highlights Tone"])
    select_upper = _math(group, "GREATER_THAN", "Select Highlight Range", 60, -100, luma.outputs[0], inp.outputs["Midpoint"])
    tritone = _mix_rgb(group, "MIX", "Tritone Range Mix", 470, 190, fac=select_upper.outputs[0], color_1=lower_mix.outputs[0], color_2=upper_mix.outputs[0])
    result = _mix_rgb(group, "MIX", "Tritone Factor", 700, 140, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=tritone.outputs[0])

    links.new(inp.outputs["Color In"], luma.inputs[0])
    links.new(result.outputs[0], out.inputs["Color Out"])
    return group


def _create_film_fade(name):
    """Create a light faded-film grade without requiring compositor nodes."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Fade Color", "INPUT", "NodeSocketColor", default=(0.72, 0.48, 0.28, 1.0))
    _socket(group, "Amount", "INPUT", "NodeSocketFloat", default=0.35, minimum=0.0, maximum=1.0)
    _socket(group, "Desaturation", "INPUT", "NodeSocketFloat", default=0.45, minimum=0.0, maximum=1.0)
    _socket(group, "Contrast Loss", "INPUT", "NodeSocketFloat", default=0.30, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    luma = _node(group, "ShaderNodeRGBToBW", "Film Fade Luminance", -700, 120)
    desat_amount = _math(group, "MULTIPLY", "Film Fade Desaturation", -500, 260, inp.outputs["Amount"], inp.outputs["Desaturation"])
    desaturate = _mix_rgb(group, "MIX", "Film Fade Desaturate", -260, 170, fac=desat_amount.outputs[0], color_1=inp.outputs["Color In"], color_2=luma.outputs[0])
    contrast_amount = _math(group, "MULTIPLY", "Film Fade Contrast Loss", -260, -40, inp.outputs["Amount"], inp.outputs["Contrast Loss"])
    reduce_contrast = _mix_rgb(group, "MIX", "Film Fade Lift", 0, 130, fac=contrast_amount.outputs[0], color_1=desaturate.outputs[0])
    reduce_contrast.inputs[2].default_value = (0.5, 0.5, 0.5, 1.0)
    tint_amount = _math(group, "MULTIPLY", "Film Fade Tint Amount", 0, -80, value_1=inp.outputs["Amount"], value_2=0.55)
    tint = _mix_rgb(group, "SCREEN", "Film Fade Tint", 250, 130, fac=tint_amount.outputs[0], color_1=reduce_contrast.outputs[0], color_2=inp.outputs["Fade Color"])
    final = _mix_rgb(group, "MIX", "Film Fade Amount", 500, 130, fac=inp.outputs["Amount"], color_1=inp.outputs["Color In"], color_2=tint.outputs[0])

    links.new(inp.outputs["Color In"], luma.inputs[0])
    links.new(final.outputs[0], out.inputs["Color Out"])
    return group


def _create_triangle_blur(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n,t,d,mi,ma in (("Color In","NodeSocketColor",(0.5,0.5,0.5,1),None,None),("Alpha In","NodeSocketFloat",1,0,1),("UV Vector","NodeSocketVector",None,None,None),("Use Image Sample","NodeSocketFloat",0,0,1),("Radius","NodeSocketFloat",8,0,512),("Samples","NodeSocketInt",17,3,25),("Factor","NodeSocketFloat",1,0,1),("Texel X","NodeSocketFloat",.001,0,1),("Texel Y","NodeSocketFloat",.001,0,1)):
        _socket(group,n,"INPUT",t,default=d,minimum=mi,maximum=ma)
    _socket(group,"Color Out","OUTPUT","NodeSocketColor"); _socket(group,"Alpha Out","OUTPUT","NodeSocketFloat")
    inp,out=_group_io(group); links=group.links
    rx=_math(group,"MULTIPLY","Triangle Radius X",-1100,500, inp.outputs["Radius"], inp.outputs["Texel X"]); ry=_math(group,"MULTIPLY","Triangle Radius Y",-1100,360, inp.outputs["Radius"], inp.outputs["Texel Y"])
    enabled=_math(group,"GREATER_THAN","Triangle Enabled",-900,220,value_1=inp.outputs["Radius"],value_2=.0001)
    positions=[(0,0,1),(0.2,0,.8),(-.2,0,.8),(0,.2,.8),(0,-.2,.8),(.4,0,.6),(-.4,0,.6),(0,.4,.6),(0,-.4,.6),(.6,0,.4),(-.6,0,.4),(0,.6,.4),(0,-.6,.4),(.8,0,.2),(-.8,0,.2),(0,.8,.2),(0,-.8,.2),(1,0,.08),(-1,0,.08),(0,1,.08),(0,-1,.08)]
    cs=[]; al=[]; ws=[]
    for i,(ox,oy,w) in enumerate(positions):
        y=620-i*145; sx=_math(group,"MULTIPLY",f"Triangle X {i}",-730,y+30,value_1=rx.outputs[0],value_2=ox); sy=_math(group,"MULTIPLY",f"Triangle Y {i}",-730,y-30,value_1=ry.outputs[0],value_2=oy); comb=_node(group,"ShaderNodeCombineXYZ",f"Triangle Offset {i}",-550,y); uv=_vector_math(group,"ADD",f"Triangle UV {i}",-360,y, inp.outputs["UV Vector"], comb.outputs[0]); wt=_blur_dynamic_weight(group,inp.outputs["Samples"],i,w,"Triangle",-1100,y)
        links.new(sx.outputs[0],comb.inputs["X"]); links.new(sy.outputs[0],comb.inputs["Y"]); c,a=_blur_sample(group,inp,uv.outputs[0],wt,str(i),-150,y,"Triangle Blur"); cs.append(c); al.append(a); ws.append(wt)
    total=_blur_add_chain(group,ws,vector=False,prefix="Triangle Weight",x=3500,y=-320); _finish_alpha_safe_blur(group,inp,out,cs,al,total_weight=total,enabled_socket=enabled.outputs[0],prefix="Triangle Blur")
    return group


def _create_tilt_shift(name):
    """Create an alpha-safe Tilt Shift blur with a rotatable focus band."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for socket_name, socket_type, default, minimum, maximum in (
        ("Color In", "NodeSocketColor", (0.5, 0.5, 0.5, 1.0), None, None),
        ("Alpha In", "NodeSocketFloat", 1.0, 0.0, 1.0),
        ("UV Vector", "NodeSocketVector", None, None, None),
        ("Use Image Sample", "NodeSocketFloat", 0.0, 0.0, 1.0),
        ("Focus Position", "NodeSocketFloat", 0.5, -1.0, 2.0),
        ("Focus Width", "NodeSocketFloat", 0.25, 0.001, 2.0),
        ("Focus Angle", "NodeSocketFloat", 0.0, -6.283185307, 6.283185307),
        ("Blur Radius", "NodeSocketFloat", 16.0, 0.0, 512.0),
        ("Factor", "NodeSocketFloat", 1.0, 0.0, 1.0),
        ("Texel X", "NodeSocketFloat", 0.001, 0.0, 1.0),
        ("Texel Y", "NodeSocketFloat", 0.001, 0.0, 1.0),
    ):
        _socket(group, socket_name, "INPUT", socket_type, default=default, minimum=minimum, maximum=maximum)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    # Project centered UV coordinates onto the normal of the focus band.
    separate = _node(group, "ShaderNodeSeparateXYZ", "Tilt UV", -1450, 560)
    centered_x = _math(group, "SUBTRACT", "Tilt Centered X", -1260, 650, value_1=separate.outputs["X"], value_2=0.5)
    centered_y = _math(group, "SUBTRACT", "Tilt Centered Y", -1260, 500, value_1=separate.outputs["Y"], value_2=0.5)
    sine = _math(group, "SINE", "Tilt Angle Sine", -1260, 300, inp.outputs["Focus Angle"])
    cosine = _math(group, "COSINE", "Tilt Angle Cosine", -1260, 180, inp.outputs["Focus Angle"])
    negative_sine = _math(group, "MULTIPLY", "Tilt Normal X", -1070, 300, value_1=sine.outputs[0], value_2=-1.0)
    projected_x = _math(group, "MULTIPLY", "Tilt Project X", -880, 650, centered_x.outputs[0], negative_sine.outputs[0])
    projected_y = _math(group, "MULTIPLY", "Tilt Project Y", -880, 500, centered_y.outputs[0], cosine.outputs[0])
    projected = _math(group, "ADD", "Tilt Projected Coordinate", -690, 570, projected_x.outputs[0], projected_y.outputs[0])
    projected_centered = _math(group, "ADD", "Tilt Projected UV", -510, 570, value_1=projected.outputs[0], value_2=0.5)
    delta = _math(group, "SUBTRACT", "Tilt Distance", -330, 570, projected_centered.outputs[0], inp.outputs["Focus Position"])
    absolute = _math(group, "ABSOLUTE", "Tilt Absolute", -150, 570, delta.outputs[0])
    half = _math(group, "MULTIPLY", "Tilt Half Width", -330, 390, value_1=inp.outputs["Focus Width"], value_2=0.5)
    outside = _math(group, "SUBTRACT", "Tilt Outside", 30, 570, absolute.outputs[0], half.outputs[0])
    normalized = _math(group, "DIVIDE", "Tilt Normalized", 210, 570, outside.outputs[0], half.outputs[0])
    clamp_high = _math(group, "MINIMUM", "Tilt Clamp High", 390, 570, value_1=normalized.outputs[0], value_2=1.0)
    clamp_low = _math(group, "MAXIMUM", "Tilt Clamp Low", 570, 570, value_1=clamp_high.outputs[0], value_2=0.0)

    links.new(inp.outputs["UV Vector"], separate.inputs[0])

    radius = _math(group, "MULTIPLY", "Tilt Radius", 760, 570, inp.outputs["Blur Radius"], clamp_low.outputs[0])
    enabled = _math(group, "GREATER_THAN", "Tilt Enabled", 950, 570, value_1=radius.outputs[0], value_2=0.0001)

    color_samples = []
    alpha_samples = []
    weights = []
    taps = [0.0, -1.0, -0.8, -0.6, -0.4, -0.2, 0.2, 0.4, 0.6, 0.8, 1.0, -0.3, 0.3]
    for index, tap_value in enumerate(taps):
        y = 430 - index * 150
        tap = _math(group, "MULTIPLY", f"Tilt Tap {index}", 1120, y, value_1=radius.outputs[0], value_2=tap_value)
        x_pixels = _math(group, "MULTIPLY", f"Tilt X Pixels {index}", 1300, y + 35, tap.outputs[0], inp.outputs["Texel X"])
        y_pixels = _math(group, "MULTIPLY", f"Tilt Y Pixels {index}", 1300, y - 35, tap.outputs[0], inp.outputs["Texel Y"])
        x_normal = _math(group, "MULTIPLY", f"Tilt X Normal {index}", 1480, y + 35, x_pixels.outputs[0], negative_sine.outputs[0])
        y_normal = _math(group, "MULTIPLY", f"Tilt Y Normal {index}", 1480, y - 35, y_pixels.outputs[0], cosine.outputs[0])
        offset = _node(group, "ShaderNodeCombineXYZ", f"Tilt Offset {index}", 1660, y)
        uv = _vector_math(group, "ADD", f"Tilt UV {index}", 1840, y, inp.outputs["UV Vector"], offset.outputs[0])
        links.new(x_normal.outputs[0], offset.inputs["X"])
        links.new(y_normal.outputs[0], offset.inputs["Y"])
        weight = max(0.1, 1.0 - abs(tap_value))
        color, alpha = _blur_sample(group, inp, uv.outputs[0], weight, str(index), 2020, y, "Tilt Shift")
        color_samples.append(color)
        alpha_samples.append(alpha)
        weights.append(weight)

    _finish_alpha_safe_blur(
        group, inp, out,
        color_samples, alpha_samples,
        total_weight=sum(weights),
        enabled_socket=enabled.outputs[0],
        prefix="Tilt Shift",
    )
    return group


def _create_unsharp_mask(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Radius", "NodeSocketFloat", 1, 0, 32), ("Amount", "NodeSocketFloat", 1, 0, 4), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    average_luma = _local_luma_average(group, inp, inp.outputs["Radius"], "Unsharp", -1500, 420)
    average_luma = _graded_luma_average(group, inp, average_luma, "Unsharp", 400, -900)
    source_luma = _node(group, "ShaderNodeRGBToBW", "Unsharp Source Luminance", 1450, 300)
    detail = _math(group, "SUBTRACT", "Unsharp Luminance Detail", 1650, 300, source_luma.outputs[0], average_luma)
    scaled = _math(group, "MULTIPLY", "Unsharp Detail Amount", 1840, 300, detail.outputs[0], inp.outputs["Amount"])
    detail_color = _node(group, "ShaderNodeCombineColor", "Unsharp Detail Color", 2040, 300)
    result = _vector_math(group, "ADD", "Unsharp Result", 2240, 300, inp.outputs["Color In"], detail_color.outputs[0])
    mix = _mix_rgb(group, "MIX", "Unsharp Factor", 2440, 300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=result.outputs[0])
    try:
        detail_color.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(inp.outputs["Color In"], source_luma.inputs[0])
    for index in range(3):
        links.new(scaled.outputs[0], detail_color.inputs[index])
    links.new(mix.outputs[0], out.inputs["Color Out"])
    group["fbp_effect_contract_version"] = 2
    return group


def _create_edge_detect(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Width", "NodeSocketFloat", 1, 0, 32), ("Strength", "NodeSocketFloat", 2, 0, 10), ("Threshold", "NodeSocketFloat", .05, 0, 1), ("Softness", "NodeSocketFloat", .04, 0, 1), ("Edge Color", "NodeSocketColor", (0,0,0,1), None, None), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    magnitude = _sobel_magnitude(group, inp, inp.outputs["Width"], "Edge Detect", -1650, 500)
    strength = _math(group, "MULTIPLY", "Edge Detect Strength", 1400, 350, magnitude, inp.outputs["Strength"])
    amount = _math(group, "MULTIPLY", "Edge Detect Factor", 2700, 350, value_2=inp.outputs["Factor"])
    mix = _mix_rgb(group, "MIX", "Edge Detect Color Mix", 2900, 350, fac=amount.outputs[0], color_1=inp.outputs["Color In"], color_2=inp.outputs["Edge Color"])
    mask = _smooth_threshold(group, strength.outputs[0], inp.outputs["Threshold"], inp.outputs["Softness"], "Edge Detect", 1600, 350)
    links.new(mask, amount.inputs[0])
    links.new(mix.outputs[0], out.inputs["Color Out"])
    return group


def _create_smooth_toon(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(.5,.5,.5,1))
    _socket(group, "Levels", "INPUT", "NodeSocketFloat", default=6, minimum=2, maximum=64)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=.15, minimum=0, maximum=1)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1, minimum=0, maximum=1)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    toon = _smooth_quantized_color(group, inp.outputs["Color In"], inp.outputs["Levels"], inp.outputs["Softness"], "Smooth Toon", -1050, 200)
    mix = _mix_rgb(group, "MIX", "Smooth Toon Factor", 900, 200, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=toon)
    links.new(mix.outputs[0], out.inputs["Color Out"])
    return group


def _create_adaptive_threshold(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Radius", "NodeSocketFloat", 4, 0, 64), ("Offset", "NodeSocketFloat", 0, -1, 1), ("Softness", "NodeSocketFloat", .05, 0, 1), ("Invert", "NodeSocketFloat", 0, 0, 1), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    average = _local_luma_average(group, inp, inp.outputs["Radius"], "Adaptive Threshold", -1500, 420)
    average = _graded_luma_average(group, inp, average, "Adaptive Threshold", 400, -900)
    source = _node(group, "ShaderNodeRGBToBW", "Adaptive Source Luminance", 1450, 360)
    cutoff = _math(group, "ADD", "Adaptive Cutoff", 1650, 160, average, inp.outputs["Offset"])
    delta = _math(group, "SUBTRACT", "Adaptive Delta", 1840, 360, source.outputs[0], cutoff.outputs[0])
    zero = _node(group, "ShaderNodeValue", "Adaptive Zero Threshold", 1840, 120); zero.outputs[0].default_value = 0.0
    mask = _smooth_threshold(group, delta.outputs[0], zero.outputs[0], inp.outputs["Softness"], "Adaptive", 2040, 360)
    invert = _node(group, "ShaderNodeInvert", "Adaptive Invert", 3200, 240)
    invert_mix = _mix_rgb(group, "MIX", "Adaptive Invert Mix", 3400, 300, fac=inp.outputs["Invert"], color_1=mask, color_2=invert.outputs[0])
    bw = _node(group, "ShaderNodeCombineColor", "Adaptive Black White", 3600, 300)
    final = _mix_rgb(group, "MIX", "Adaptive Factor", 3800, 300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=bw.outputs[0])
    try:
        bw.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(inp.outputs["Color In"], source.inputs[0])
    links.new(mask, invert.inputs[1])
    for index in range(3): links.new(invert_mix.outputs[0], bw.inputs[index])
    links.new(final.outputs[0], out.inputs["Color Out"])
    group["fbp_effect_contract_version"] = 2
    return group


def _create_ink(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Width", "NodeSocketFloat", 1, 0, 32), ("Threshold", "NodeSocketFloat", .045, 0, 1), ("Softness", "NodeSocketFloat", .05, 0, 1), ("Strength", "NodeSocketFloat", 2.5, 0, 16), ("Ink Color", "NodeSocketColor", (.015,.01,.008,1), None, None), ("Paper Color", "NodeSocketColor", (.94,.90,.80,1), None, None), ("Preserve Color", "NodeSocketFloat", .2, 0, 1), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    magnitude = _sobel_magnitude(group, inp, inp.outputs["Width"], "Ink", -1650, 500)
    strength = _math(group, "MULTIPLY", "Ink Strength", 1400, 360, magnitude, inp.outputs["Strength"])
    base = _mix_rgb(group, "MIX", "Ink Paper Base", 1400, 80, fac=inp.outputs["Preserve Color"], color_1=inp.outputs["Paper Color"], color_2=inp.outputs["Color In"])
    ink_mix = _mix_rgb(group, "MIX", "Ink Lines", 2800, 300, color_1=base.outputs[0], color_2=inp.outputs["Ink Color"])
    final = _mix_rgb(group, "MIX", "Ink Factor", 3000, 300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=ink_mix.outputs[0])
    mask = _smooth_threshold(group, strength.outputs[0], inp.outputs["Threshold"], inp.outputs["Softness"], "Ink", 1600, 360)
    links.new(mask, ink_mix.inputs[0])
    links.new(final.outputs[0], out.inputs["Color Out"])
    return group


def _create_edge_work(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Radius", "NodeSocketFloat", 1.5, 0, 64), ("Thickness", "NodeSocketFloat", 4, 0, 128), ("Strength", "NodeSocketFloat", 5, 0, 32), ("Threshold", "NodeSocketFloat", .025, 0, 1), ("Softness", "NodeSocketFloat", .06, 0, 1), ("Edge Color", "NodeSocketColor", (.02,.015,.01,1), None, None), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    outer_radius = _math(group, "ADD", "Edge Work Outer Radius", -1600, -850, inp.outputs["Radius"], inp.outputs["Thickness"])
    inner = _local_luma_average(group, inp, inp.outputs["Radius"], "Edge Work Inner", -1500, 650)
    outer = _local_luma_average(group, inp, outer_radius.outputs[0], "Edge Work Outer", -1500, -900)
    difference = _math(group, "SUBTRACT", "Edge Work Difference", 1500, 260, inner, outer)
    absolute = _math(group, "ABSOLUTE", "Edge Work Absolute", 1690, 260, difference.outputs[0])
    strength = _math(group, "MULTIPLY", "Edge Work Strength", 1880, 260, absolute.outputs[0], inp.outputs["Strength"])
    amount = _math(group, "MULTIPLY", "Edge Work Factor", 3150, 260, value_2=inp.outputs["Factor"])
    mix = _mix_rgb(group, "MIX", "Edge Work Color", 3350, 260, fac=amount.outputs[0], color_1=inp.outputs["Color In"], color_2=inp.outputs["Edge Color"])
    mask = _smooth_threshold(group, strength.outputs[0], inp.outputs["Threshold"], inp.outputs["Softness"], "Edge Work", 2070, 260)
    links.new(mask, amount.inputs[0])
    links.new(mix.outputs[0], out.inputs["Color Out"])
    return group


def _create_pencil_sketch(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Radius", "NodeSocketFloat", 6, 0, 128), ("Contrast", "NodeSocketFloat", 1.6, 0, 8), ("Graphite Color", "NodeSocketColor", (.03,.025,.02,1), None, None), ("Paper Color", "NodeSocketColor", (.96,.93,.84,1), None, None), ("Color Amount", "NodeSocketFloat", 0, 0, 1), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    average = _local_luma_average(group, inp, inp.outputs["Radius"], "Pencil", -1500, 420)
    average = _graded_luma_average(group, inp, average, "Pencil", 400, -900)
    source = _node(group, "ShaderNodeRGBToBW", "Pencil Source Luminance", 1450, 360)
    safe_average = _math(group, "MAXIMUM", "Pencil Safe Average", 1650, 160, value_1=average, value_2=0.00001)
    divide = _math(group, "DIVIDE", "Pencil Color Dodge", 1840, 360, source.outputs[0], safe_average.outputs[0])
    clamp = _math(group, "MINIMUM", "Pencil Clamp", 2030, 360, value_1=divide.outputs[0], value_2=1.0)
    darkness = _math(group, "SUBTRACT", "Pencil Darkness", 2220, 360, value_1=1.0, value_2=clamp.outputs[0])
    contrast = _math(group, "MULTIPLY", "Pencil Contrast", 2410, 360, darkness.outputs[0], inp.outputs["Contrast"])
    dark_clamp = _math(group, "MINIMUM", "Pencil Dark Clamp", 2600, 360, value_1=contrast.outputs[0], value_2=1.0)
    sketch = _math(group, "SUBTRACT", "Pencil Sketch Value", 2790, 360, value_1=1.0, value_2=dark_clamp.outputs[0])
    sketch_color = _node(group, "ShaderNodeCombineColor", "Pencil Sketch Grayscale", 2980, 80)
    tone = _mix_rgb(group, "MIX", "Pencil Tone Map", 3180, 420, fac=sketch.outputs[0], color_1=inp.outputs["Graphite Color"], color_2=inp.outputs["Paper Color"])
    colorized = _mix_rgb(group, "MULTIPLY", "Pencil Source Color", 3180, 160, fac=1.0, color_1=inp.outputs["Color In"], color_2=sketch_color.outputs[0])
    color_mix = _mix_rgb(group, "MIX", "Pencil Color Amount", 3400, 340, fac=inp.outputs["Color Amount"], color_1=tone.outputs[0], color_2=colorized.outputs[0])
    final = _mix_rgb(group, "MIX", "Pencil Factor", 3620, 340, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=color_mix.outputs[0])
    try:
        sketch_color.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(inp.outputs["Color In"], source.inputs[0])
    for index in range(3):
        links.new(sketch.outputs[0], sketch_color.inputs[index])
    links.new(final.outputs[0], out.inputs["Color Out"])
    group["fbp_effect_contract_version"] = 2
    return group


def _create_poster_edges(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Levels", "NodeSocketFloat", 5, 2, 64), ("Band Softness", "NodeSocketFloat", .08, 0, 1), ("Edge Width", "NodeSocketFloat", 1, 0, 32), ("Edge Strength", "NodeSocketFloat", 2.8, 0, 16), ("Edge Threshold", "NodeSocketFloat", .045, 0, 1), ("Edge Color", "NodeSocketColor", (.01,.008,.006,1), None, None), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    poster = _smooth_quantized_color(group, inp.outputs["Color In"], inp.outputs["Levels"], inp.outputs["Band Softness"], "Poster Edges", -1650, 1000)
    magnitude = _sobel_magnitude(group, inp, inp.outputs["Edge Width"], "Poster Edges", -1650, -300)
    strength = _math(group, "MULTIPLY", "Poster Edge Strength", 1400, -220, magnitude, inp.outputs["Edge Strength"])
    zero_soft = _node(group, "ShaderNodeValue", "Poster Edge Softness", 1400, -420); zero_soft.outputs[0].default_value = 0.035
    edge_mix = _mix_rgb(group, "MIX", "Poster Edge Color", 2800, 300, color_1=poster, color_2=inp.outputs["Edge Color"])
    final = _mix_rgb(group, "MIX", "Poster Edges Factor", 3020, 300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=edge_mix.outputs[0])
    mask = _smooth_threshold(group, strength.outputs[0], inp.outputs["Edge Threshold"], zero_soft.outputs[0], "Poster Edges", 1600, -220)
    links.new(mask, edge_mix.inputs[0])
    links.new(final.outputs[0], out.inputs["Color Out"])
    return group


def _create_crosshatch(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Scale", "NodeSocketFloat", 72, 1, 2000), ("Rotation", "NodeSocketFloat", 0, -6.283, 6.283), ("Line Width", "NodeSocketFloat", .10, .001, .49), ("Levels", "NodeSocketInt", 4, 1, 4), ("Ink Color", "NodeSocketColor", (.02,.015,.01,1), None, None), ("Paper Color", "NodeSocketColor", (.95,.91,.80,1), None, None), ("Preserve Color", "NodeSocketFloat", .10, 0, 1), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    centered = _vector_math(group, "SUBTRACT", "Crosshatch Center UV", -1200, 420, inp.outputs["UV Vector"]); centered.inputs[1].default_value = (0.5,0.5,0.0)
    separate = _node(group, "ShaderNodeSeparateXYZ", "Crosshatch Source Axes", -1020, 420)
    aspect = _math(group, "DIVIDE", "Crosshatch Aspect", -1020, 120, inp.outputs["Texel Y"], inp.outputs["Texel X"])
    x_aspect = _math(group, "MULTIPLY", "Crosshatch Aspect X", -820, 500, separate.outputs["X"], aspect.outputs[0])
    combine = _node(group, "ShaderNodeCombineXYZ", "Crosshatch Aspect UV", -620, 420)
    rotate = _node(group, "ShaderNodeVectorRotate", "Crosshatch Rotation", -420, 420); rotate.rotation_type = "Z_AXIS"; rotate.inputs["Center"].default_value = (0,0,0)
    axes = _node(group, "ShaderNodeSeparateXYZ", "Crosshatch Axes", -220, 420)
    diag_a = _math(group, "ADD", "Crosshatch Diagonal A", -20, 300, axes.outputs["X"], axes.outputs["Y"])
    diag_b = _math(group, "SUBTRACT", "Crosshatch Diagonal B", -20, 150, axes.outputs["X"], axes.outputs["Y"])
    luma = _node(group, "ShaderNodeRGBToBW", "Crosshatch Luminance", -220, 20)
    darkness = _math(group, "SUBTRACT", "Crosshatch Darkness", -20, 20, value_1=1.0, value_2=luma.outputs[0])
    links.new(centered.outputs[0], separate.inputs[0])
    links.new(x_aspect.outputs[0], combine.inputs["X"]); links.new(separate.outputs["Y"], combine.inputs["Y"])
    links.new(combine.outputs[0], rotate.inputs["Vector"]); links.new(inp.outputs["Rotation"], rotate.inputs["Angle"]); links.new(rotate.outputs["Vector"], axes.inputs[0])
    links.new(inp.outputs["Color In"], luma.inputs[0])
    # x + y grows sqrt(2) times faster across a diagonal line than x across a
    # vertical one, which packed the diagonal hatches tighter and thinner.
    diag_a_unit = _math(group, "MULTIPLY", "Crosshatch Diagonal A Spacing", 100, 300, value_1=diag_a.outputs[0], value_2=0.70710678)
    diag_b_unit = _math(group, "MULTIPLY", "Crosshatch Diagonal B Spacing", 100, 150, value_1=diag_b.outputs[0], value_2=0.70710678)
    # One source pixel measured in line periods. After the aspect correction
    # both axes are in units of the image height, so Texel Y is that pixel.
    pixel_period = _math(group, "MULTIPLY", "Crosshatch Pixel Period", -20, 760, inp.outputs["Scale"], inp.outputs["Texel Y"])
    pixel_edge = _math(group, "MAXIMUM", "Crosshatch Edge Width", 160, 760, value_1=pixel_period.outputs[0], value_2=1.0e-4)
    coordinates = (axes.outputs["X"], axes.outputs["Y"], diag_a_unit.outputs[0], diag_b_unit.outputs[0])
    thresholds = (0.18, 0.38, 0.58, 0.76)
    active_lines = []
    for index, (coordinate, threshold) in enumerate(zip(coordinates, thresholds, strict=False), 1):
        line = _periodic_line(group, coordinate, inp.outputs["Scale"], inp.outputs["Line Width"], f"Crosshatch {index}", 180, 620 - index * 160, edge_socket=pixel_edge.outputs[0])
        dark_test = _math(group, "GREATER_THAN", f"Crosshatch Darkness Level {index}", 1100, 620 - index * 160, value_1=darkness.outputs[0], value_2=threshold)
        level_test = _math(group, "GREATER_THAN", f"Crosshatch Enabled Level {index}", 1100, 540 - index * 160, value_1=inp.outputs["Levels"], value_2=(index - 0.5))
        active = _math(group, "MULTIPLY", f"Crosshatch Active {index}", 1300, 600 - index * 160, line, dark_test.outputs[0])
        active_level = _math(group, "MULTIPLY", f"Crosshatch Active Level {index}", 1490, 600 - index * 160, active.outputs[0], level_test.outputs[0])
        active_lines.append(active_level.outputs[0])
    hatch = active_lines[0]
    for index, socket in enumerate(active_lines[1:], 2):
        maximum = _math(group, "MAXIMUM", f"Crosshatch Combine {index}", 1700 + index * 150, 300, hatch, socket)
        hatch = maximum.outputs[0]
    base = _mix_rgb(group, "MIX", "Crosshatch Paper Base", 2450, 180, fac=inp.outputs["Preserve Color"], color_1=inp.outputs["Paper Color"], color_2=inp.outputs["Color In"])
    ink = _mix_rgb(group, "MIX", "Crosshatch Ink", 2650, 300, fac=hatch, color_1=base.outputs[0], color_2=inp.outputs["Ink Color"])
    final = _mix_rgb(group, "MIX", "Crosshatch Factor", 2860, 300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=ink.outputs[0])
    links.new(final.outputs[0], out.inputs["Color Out"])
    group["fbp_effect_contract_version"] = 2
    return group


def _create_emboss(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Angle", "NodeSocketFloat", .785398, -6.283, 6.283), ("Distance", "NodeSocketFloat", 2, 0, 128), ("Strength", "NodeSocketFloat", 2, -8, 8), ("Bias", "NodeSocketFloat", .5, 0, 1), ("Color Amount", "NodeSocketFloat", 0, 0, 1), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    cosine = _math(group, "COSINE", "Emboss Cosine", -1100, 500, inp.outputs["Angle"]); sine = _math(group, "SINE", "Emboss Sine", -1100, 350, inp.outputs["Angle"])
    dx = _math(group, "MULTIPLY", "Emboss Direction X", -900, 500, cosine.outputs[0], inp.outputs["Distance"]); dy = _math(group, "MULTIPLY", "Emboss Direction Y", -900, 350, sine.outputs[0], inp.outputs["Distance"])
    tx = _math(group, "MULTIPLY", "Emboss Texel X", -700, 500, dx.outputs[0], inp.outputs["Texel X"]); ty = _math(group, "MULTIPLY", "Emboss Texel Y", -700, 350, dy.outputs[0], inp.outputs["Texel Y"])
    offset = _node(group, "ShaderNodeCombineXYZ", "Emboss Offset", -500, 420)
    uv_plus = _vector_math(group, "ADD", "Emboss Positive UV", -300, 500, inp.outputs["UV Vector"], offset.outputs[0]); uv_minus = _vector_math(group, "SUBTRACT", "Emboss Negative UV", -300, 280, inp.outputs["UV Vector"], offset.outputs[0])
    image_plus = _source_image_node(group, "Emboss Positive Sample", -100, 500); image_minus = _source_image_node(group, "Emboss Negative Sample", -100, 280)
    luma_plus = _node(group, "ShaderNodeRGBToBW", "Emboss Positive Luminance", 100, 500); luma_minus = _node(group, "ShaderNodeRGBToBW", "Emboss Negative Luminance", 100, 280)
    difference = _math(group, "SUBTRACT", "Emboss Difference", 300, 400, luma_plus.outputs[0], luma_minus.outputs[0]); strength = _math(group, "MULTIPLY", "Emboss Strength", 500, 400, difference.outputs[0], inp.outputs["Strength"]); bias = _math(group, "ADD", "Emboss Bias", 700, 400, strength.outputs[0], inp.outputs["Bias"])
    minimum = _math(group, "MAXIMUM", "Emboss Minimum", 900, 400, value_1=bias.outputs[0], value_2=0); maximum = _math(group, "MINIMUM", "Emboss Maximum", 1080, 400, value_1=minimum.outputs[0], value_2=1)
    grayscale = _node(group, "ShaderNodeCombineColor", "Emboss Grayscale", 1260, 400)
    colorized = _mix_rgb(group, "MULTIPLY", "Emboss Colorized", 1450, 220, fac=1.0, color_1=inp.outputs["Color In"], color_2=grayscale.outputs[0])
    color_mix = _mix_rgb(group, "MIX", "Emboss Color Amount", 1660, 360, fac=inp.outputs["Color Amount"], color_1=grayscale.outputs[0], color_2=colorized.outputs[0])
    final = _mix_rgb(group, "MIX", "Emboss Factor", 1870, 360, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=color_mix.outputs[0])
    try: grayscale.mode = "RGB"
    except (AttributeError, TypeError, ValueError): pass
    links.new(tx.outputs[0], offset.inputs["X"]); links.new(ty.outputs[0], offset.inputs["Y"])
    links.new(uv_plus.outputs[0], image_plus.inputs["Vector"]); links.new(uv_minus.outputs[0], image_minus.inputs["Vector"])
    links.new(image_plus.outputs["Color"], luma_plus.inputs[0]); links.new(image_minus.outputs["Color"], luma_minus.inputs[0])
    for index in range(3): links.new(maximum.outputs[0], grayscale.inputs[index])
    links.new(final.outputs[0], out.inputs["Color Out"])
    return group


def _create_false_color(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree"); _socket(group,"Color In","INPUT","NodeSocketColor",default=(.5,.5,.5,1)); _socket(group,"Dark Color","INPUT","NodeSocketColor",default=(0,.05,.3,1)); _socket(group,"Light Color","INPUT","NodeSocketColor",default=(1,.65,.05,1)); _socket(group,"Factor","INPUT","NodeSocketFloat",default=1,minimum=0,maximum=1); _socket(group,"Color Out","OUTPUT","NodeSocketColor"); inp,out=_group_io(group); links=group.links; l=_node(group,"ShaderNodeRGBToBW","False Color Luma",-400,150); mapc=_mix_rgb(group,"MIX","False Color Map",-100,150, fac=l.outputs[0], color_1=inp.outputs["Dark Color"], color_2=inp.outputs["Light Color"]); mix=_mix_rgb(group,"MIX","False Color Factor",180,150, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=mapc.outputs[0]); links.new(inp.outputs["Color In"],l.inputs[0]); links.new(mix.outputs[0],out.inputs["Color Out"]); return group


def _create_chromatic_aberration(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree")
    for n,t,d,mi,ma in (("Color In","NodeSocketColor",(.5,.5,.5,1),None,None),("UV Vector","NodeSocketVector",None,None,None),("Distance","NodeSocketFloat",3,0,128),("Angle","NodeSocketFloat",0,-6.283,6.283),("Factor","NodeSocketFloat",1,0,1),("Texel X","NodeSocketFloat",.001,0,1),("Texel Y","NodeSocketFloat",.001,0,1)):_socket(group,n,"INPUT",t,default=d,minimum=mi,maximum=ma)
    _socket(group,"Color Out","OUTPUT","NodeSocketColor");inp,out=_group_io(group);links=group.links;cos=_math(group,"COSINE","CA Cos",-900,400, inp.outputs["Angle"]);sin=_math(group,"SINE","CA Sin",-900,250, inp.outputs["Angle"]);dx=_math(group,"MULTIPLY","CA DX",-720,400, cos.outputs[0], inp.outputs["Distance"]);dy=_math(group,"MULTIPLY","CA DY",-720,250, sin.outputs[0], inp.outputs["Distance"]);tx=_math(group,"MULTIPLY","CA TX",-540,400, dx.outputs[0], inp.outputs["Texel X"]);ty=_math(group,"MULTIPLY","CA TY",-540,250, dy.outputs[0], inp.outputs["Texel Y"]);off=_node(group,"ShaderNodeCombineXYZ","CA Offset",-360,320);uvr=_vector_math(group,"ADD","CA Red UV",-180,420, inp.outputs["UV Vector"], off.outputs[0]);uvb=_vector_math(group,"SUBTRACT","CA Blue UV",-180,180, inp.outputs["UV Vector"], off.outputs[0]);red=_source_image_node(group,"CA Red",20,420);blue=_source_image_node(group,"CA Blue",20,180);sr=_node(group,"ShaderNodeSeparateColor","CA Red Split",220,420);ss=_node(group,"ShaderNodeSeparateColor","CA Source Split",220,300);sb=_node(group,"ShaderNodeSeparateColor","CA Blue Split",220,180);comb=_node(group,"ShaderNodeCombineColor","CA Combine",440,300);mix=_mix_rgb(group,"MIX","CA Factor",660,300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=comb.outputs[0])
    change = _source_color_change(group, inp, "CA", -200, -60)
    graded_red = _graded_sample(group, red.outputs["Color"], change, "CA Red", 220, 620)
    graded_blue = _graded_sample(group, blue.outputs["Color"], change, "CA Blue", 220, 20)
    for n in (sr, ss, sb, comb):
        try:
            n.mode = 'RGB'
        except (AttributeError, TypeError, ValueError):
            pass
    links.new(tx.outputs[0],off.inputs["X"]); links.new(ty.outputs[0],off.inputs["Y"]); links.new(uvr.outputs[0],red.inputs["Vector"]); links.new(uvb.outputs[0],blue.inputs["Vector"]); links.new(graded_red,sr.inputs[0]); links.new(inp.outputs["Color In"],ss.inputs[0]); links.new(graded_blue,sb.inputs[0]); links.new(sr.outputs["Red"],comb.inputs[0]); links.new(ss.outputs["Green"],comb.inputs[1]); links.new(sb.outputs["Blue"],comb.inputs[2]); links.new(mix.outputs[0],out.inputs["Color Out"])
    group["fbp_effect_contract_version"] = 2
    return group


def _create_gradient_light(name):
    """Multiply the source by a directional user-editable Color Ramp."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Center X", "INPUT", "NodeSocketFloat", default=0.5, minimum=-2.0, maximum=3.0)
    _socket(group, "Center Y", "INPUT", "NodeSocketFloat", default=0.5, minimum=-2.0, maximum=3.0)
    _socket(group, "Light Angle", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283185, maximum=6.283185)
    _socket(group, "Light Position", "INPUT", "NodeSocketFloat", default=0.0, minimum=-2.0, maximum=2.0)
    _socket(group, "Strength", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    center_vector = _node(group, "ShaderNodeCombineXYZ", "Gradient Light Center", -900, -80)
    center = _vector_math(group, "SUBTRACT", "Centered Light UV", -700, 120, inp.outputs["UV Vector"], center_vector.outputs[0])
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Gradient Light", -480, 120)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.0, 0.0, 0.0)
    separate = _node(group, "ShaderNodeSeparateXYZ", "Gradient Light Axis", -250, 120)
    normalize = _math(group, "ADD", "Gradient Light Position", -50, 120, value_1=separate.outputs["X"], value_2=0.5)
    position = _math(group, "SUBTRACT", "Gradient Light Offset", 130, 120, normalize.outputs[0], inp.outputs["Light Position"])
    ramp = _configure_effect_color_ramp(
        _node(group, "ShaderNodeValToRGB", "Gradient Light Ramp", 340, 120),
        "GRADIENT_LIGHT",
        ((0.0, (0.04, 0.05, 0.08, 1.0)), (1.0, (1.0, 1.0, 1.0, 1.0))),
    )
    multiply = _mix_rgb(group, "MULTIPLY", "Gradient Light Multiply", 610, 130, color_1=inp.outputs["Color In"], color_2=ramp.outputs["Color"])
    result = _mix_rgb(group, "MIX", "Gradient Light Strength", 850, 130, fac=inp.outputs["Strength"], color_1=inp.outputs["Color In"], color_2=multiply.outputs[0])

    links.new(inp.outputs["Center X"], center_vector.inputs["X"])
    links.new(inp.outputs["Center Y"], center_vector.inputs["Y"])
    links.new(center.outputs[0], rotate.inputs["Vector"])
    links.new(inp.outputs["Light Angle"], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], separate.inputs[0])
    links.new(position.outputs[0], ramp.inputs["Fac"])
    links.new(result.outputs[0], out.inputs["Color Out"])
    links.new(inp.outputs["Alpha In"], out.inputs["Alpha Out"])
    group["fbp_color_ramp_contract_version"] = 1
    return group


def _create_rim(name):
    """Create a Grease-Pencil-like inner/outer rim with editable blending.

    Two spatial alpha kernels provide an actual feather radius. The signed
    selection control grows or shrinks the band, while straight-alpha
    compositing lets Outer and Both modes expand the silhouette cleanly.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Blend Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=7.0)
    _socket(group, "Width", "INPUT", "NodeSocketFloat", default=0.012, minimum=0.00001, maximum=0.5)
    _socket(group, "Expand / Shrink", "INPUT", "NodeSocketFloat", default=0.0, minimum=-0.5, maximum=0.5)
    _socket(group, "Offset X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Offset Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Rotation", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283185307, maximum=6.283185307)
    _socket(group, "Blur", "INPUT", "NodeSocketFloat", default=0.015, minimum=0.0, maximum=0.5)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Intensity", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=2.0)
    _socket(group, "Rim Color", "INPUT", "NodeSocketColor", default=(1.0, 0.35, 0.05, 1.0))
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    # Rotate the controller offset in plane-local space. The controller itself
    # is parented to the plane, so its local Z rotation follows any rig/plane
    # orientation without introducing world-space assumptions.
    cosine = _math(group, "COSINE", "Rim Rotation Cosine", -1900, 820, inp.outputs["Rotation"])
    sine = _math(group, "SINE", "Rim Rotation Sine", -1900, 680, inp.outputs["Rotation"])
    x_cos = _math(group, "MULTIPLY", "Rim X Cos", -1710, 860, inp.outputs["Offset X"], cosine.outputs[0])
    y_sin = _math(group, "MULTIPLY", "Rim Y Sin", -1710, 750, inp.outputs["Offset Y"], sine.outputs[0])
    x_sin = _math(group, "MULTIPLY", "Rim X Sin", -1710, 630, inp.outputs["Offset X"], sine.outputs[0])
    y_cos = _math(group, "MULTIPLY", "Rim Y Cos", -1710, 520, inp.outputs["Offset Y"], cosine.outputs[0])
    rotated_x = _math(group, "SUBTRACT", "Rim Rotated X", -1510, 820, x_cos.outputs[0], y_sin.outputs[0])
    rotated_y = _math(group, "ADD", "Rim Rotated Y", -1510, 600, x_sin.outputs[0], y_cos.outputs[0])
    negative_x = _math(group, "MULTIPLY", "Rim Negative X", -1320, 820, value_1=rotated_x.outputs[0], value_2=-1.0)
    negative_y = _math(group, "MULTIPLY", "Rim Negative Y", -1320, 600, value_1=rotated_y.outputs[0], value_2=-1.0)
    spatial_offset = _node(group, "ShaderNodeCombineXYZ", "Rim Spatial Offset", -1130, 710)
    shifted_uv = _vector_math(group, "ADD", "Rim Shifted UV", -930, 710, inp.outputs["UV Vector"], spatial_offset.outputs[0])
    links.new(negative_x.outputs[0], spatial_offset.inputs["X"])
    links.new(negative_y.outputs[0], spatial_offset.inputs["Y"])

    expanded_width = _math(group, "ADD", "Rim Expanded Selection", -1120, 450, inp.outputs["Width"], inp.outputs["Expand / Shrink"])
    safe_width = _math(group, "MAXIMUM", "Rim Safe Width", -930, 450, value_1=expanded_width.outputs[0], value_2=0.00001)
    soft_radius = _math(group, "ADD", "Rim Soft Radius", -740, 450, safe_width.outputs[0], inp.outputs["Blur"])
    safe_soft_radius = _math(group, "MAXIMUM", "Rim Safe Soft Radius", -550, 450, value_1=soft_radius.outputs[0], value_2=0.00001)
    blur_low = _math(group, "MAXIMUM", "Rim Feather Clamp Low", -170, 450, value_1=inp.outputs["Softness"], value_2=0.0)
    blur_factor = _math(group, "MINIMUM", "Rim Feather Factor", 20, 450, value_1=blur_low.outputs[0], value_2=1.0)
    inverse_blur = _math(group, "SUBTRACT", "Rim Sharp Weight", 210, 450, value_1=1.0, value_2=blur_factor.outputs[0])
    # Blur controls the second spatial radius; Softness controls how strongly
    # that genuinely blurred radius is mixed in. This behaves like a drawing
    # effect instead of the previous coupled ratio/exponent response.

    def build_image_kernel(radius_socket, prefix, x, y):
        diagonal = _math(group, "MULTIPLY", f"{prefix} Diagonal Radius", x, y - 30, value_1=radius_socket, value_2=0.70710678118)
        negative_radius = _math(group, "MULTIPLY", f"{prefix} Negative Radius", x, y - 140, value_1=radius_socket, value_2=-1.0)
        negative_diagonal = _math(group, "MULTIPLY", f"{prefix} Negative Diagonal", x + 190, y - 140, value_1=diagonal.outputs[0], value_2=-1.0)
        specs = (
            (None, None, "Center", 4.0),
            (radius_socket, None, "Right", 2.0),
            (negative_radius.outputs[0], None, "Left", 2.0),
            (None, radius_socket, "Up", 2.0),
            (None, negative_radius.outputs[0], "Down", 2.0),
            (diagonal.outputs[0], diagonal.outputs[0], "Up Right", 1.0),
            (negative_diagonal.outputs[0], diagonal.outputs[0], "Up Left", 1.0),
            (diagonal.outputs[0], negative_diagonal.outputs[0], "Down Right", 1.0),
            (negative_diagonal.outputs[0], negative_diagonal.outputs[0], "Down Left", 1.0),
        )
        weighted_samples = []
        for index, (x_socket, y_socket, label, weight) in enumerate(specs):
            row_y = y + 250 - index * 115
            combine = _node(group, "ShaderNodeCombineXYZ", f"{prefix} {label} Offset", x + 380, row_y)
            if x_socket is not None:
                links.new(x_socket, combine.inputs["X"])
            if y_socket is not None:
                links.new(y_socket, combine.inputs["Y"])
            alpha_sample = _rim_image_sample(
                group, shifted_uv.outputs[0], combine.outputs[0],
                f"{prefix} {label}", x + 570, row_y,
            )
            if weight != 1.0:
                weighted = _math(group, "MULTIPLY", f"{prefix} {label} Weight", x + 980, row_y, value_1=alpha_sample, value_2=weight)
                weighted_samples.append(weighted.outputs[0])
            else:
                weighted_samples.append(alpha_sample)
        total = weighted_samples[0]
        for index, sample in enumerate(weighted_samples[1:], 1):
            add = _math(group, "ADD", f"{prefix} Sample Sum {index}", x + 1180 + index * 120, y, total, sample)
            total = add.outputs[0]
        average = _math(group, "MULTIPLY", f"{prefix} Gaussian Alpha", x + 2250, y, value_1=total, value_2=(1.0 / 16.0))
        return average.outputs[0]

    sharp_image_alpha = build_image_kernel(safe_width.outputs[0], "Rim Sharp", -120, 1150)
    soft_image_alpha = build_image_kernel(safe_soft_radius.outputs[0], "Rim Blur", -120, -100)
    sharp_image_weight = _math(group, "MULTIPLY", "Rim Sharp Image Weight", 2550, 780, sharp_image_alpha, inverse_blur.outputs[0])
    soft_image_weight = _math(group, "MULTIPLY", "Rim Soft Image Weight", 2550, 620, soft_image_alpha, blur_factor.outputs[0])
    blended_image_alpha = _math(group, "ADD", "Rim Blended Image Alpha", 2740, 700, sharp_image_weight.outputs[0], soft_image_weight.outputs[0])

    # Procedural Color/Gradient planes do not expose an image texture. Recreate
    # the same two-radius contract from the shifted UV distance to the border.
    uv_axes = _node(group, "ShaderNodeSeparateXYZ", "Rim UV Axes", 2550, 250)
    inv_x = _math(group, "SUBTRACT", "Rim Inverse X", 2740, 300, value_1=1.0, value_2=uv_axes.outputs["X"])
    inv_y = _math(group, "SUBTRACT", "Rim Inverse Y", 2740, 160, value_1=1.0, value_2=uv_axes.outputs["Y"])
    min_x = _math(group, "MINIMUM", "Rim X Border Distance", 2930, 300, uv_axes.outputs["X"], inv_x.outputs[0])
    min_y = _math(group, "MINIMUM", "Rim Y Border Distance", 2930, 160, uv_axes.outputs["Y"], inv_y.outputs[0])
    border_distance = _math(group, "MINIMUM", "Rim Border Distance", 3120, 230, min_x.outputs[0], min_y.outputs[0])
    links.new(shifted_uv.outputs[0], uv_axes.inputs[0])

    def build_procedural_alpha(radius_socket, prefix, x, y):
        normalized = _math(group, "DIVIDE", f"{prefix} Normalize", x, y, border_distance.outputs[0], radius_socket)
        half_range = _math(group, "MULTIPLY", f"{prefix} Half Range", x + 190, y, value_1=normalized.outputs[0], value_2=0.5)
        centered = _math(group, "ADD", f"{prefix} Centered Edge", x + 380, y, value_1=half_range.outputs[0], value_2=0.5)
        clamp_low = _math(group, "MAXIMUM", f"{prefix} Clamp Low", x + 570, y, value_1=centered.outputs[0], value_2=0.0)
        clamp_high = _math(group, "MINIMUM", f"{prefix} Alpha", x + 760, y, value_1=clamp_low.outputs[0], value_2=1.0)
        return clamp_high.outputs[0]

    sharp_procedural = build_procedural_alpha(safe_width.outputs[0], "Rim Sharp Procedural", 3310, 310)
    soft_procedural = build_procedural_alpha(safe_soft_radius.outputs[0], "Rim Soft Procedural", 3310, 120)
    sharp_proc_weight = _math(group, "MULTIPLY", "Rim Sharp Procedural Weight", 3890, 310, sharp_procedural, inverse_blur.outputs[0])
    soft_proc_weight = _math(group, "MULTIPLY", "Rim Soft Procedural Weight", 3890, 120, soft_procedural, blur_factor.outputs[0])
    blended_procedural = _math(group, "ADD", "Rim Blended Procedural Alpha", 4080, 220, sharp_proc_weight.outputs[0], soft_proc_weight.outputs[0])

    image_weight = _math(group, "MULTIPLY", "Rim Image Source Weight", 4260, 700, blended_image_alpha.outputs[0], inp.outputs["Use Image Sample"])
    inverse_use = _math(group, "SUBTRACT", "Rim Procedural Source Weight", 4260, 500, value_1=1.0, value_2=inp.outputs["Use Image Sample"])
    procedural_weight = _math(group, "MULTIPLY", "Rim Procedural Weighted", 4450, 500, blended_procedural.outputs[0], inverse_use.outputs[0])
    sampled_alpha = _math(group, "ADD", "Rim Selected Alpha", 4640, 620, image_weight.outputs[0], procedural_weight.outputs[0])

    # Build both sides of the edge. Mode 0 is Inner, 1 is Outer and 2 keeps
    # both, matching the familiar Grease Pencil Rim workflow.
    inner_difference = _math(group, "SUBTRACT", "Rim Inner Difference", 4830, 700, inp.outputs["Alpha In"], sampled_alpha.outputs[0])
    inner_positive = _math(group, "MAXIMUM", "Rim Inner Positive", 5020, 700, value_1=inner_difference.outputs[0], value_2=0.0)
    inner_mask = _math(group, "MULTIPLY", "Rim Inner Mask", 5210, 700, inner_positive.outputs[0], inp.outputs["Alpha In"])
    outer_difference = _math(group, "SUBTRACT", "Rim Outer Difference", 4830, 500, sampled_alpha.outputs[0], inp.outputs["Alpha In"])
    outer_positive = _math(group, "MAXIMUM", "Rim Outer Positive", 5020, 500, value_1=outer_difference.outputs[0], value_2=0.0)
    inverse_alpha = _math(group, "SUBTRACT", "Rim Outside Source", 5020, 320, value_1=1.0, value_2=inp.outputs["Alpha In"])
    outer_mask = _math(group, "MULTIPLY", "Rim Outer Mask", 5210, 500, outer_positive.outputs[0], inverse_alpha.outputs[0])

    outer_active = _math(group, "GREATER_THAN", "Rim Outer Or Both", 5400, 380, value_1=inp.outputs["Mode"], value_2=0.5)
    both_active = _math(group, "GREATER_THAN", "Rim Both", 5400, 250, value_1=inp.outputs["Mode"], value_2=1.5)
    outer_only = _math(group, "SUBTRACT", "Rim Outer Only", 5590, 310, outer_active.outputs[0], both_active.outputs[0])
    inner_active = _math(group, "SUBTRACT", "Rim Inner Active", 5780, 310, value_1=1.0, value_2=outer_only.outputs[0])
    selected_inner = _math(group, "MULTIPLY", "Rim Selected Inner", 5590, 700, inner_mask.outputs[0], inner_active.outputs[0])
    selected_outer = _math(group, "MULTIPLY", "Rim Selected Outer", 5590, 500, outer_mask.outputs[0], outer_active.outputs[0])
    inner_strength = _math(group, "MULTIPLY", "Rim Inner Intensity", 5780, 700, selected_inner.outputs[0], inp.outputs["Intensity"])
    outer_strength = _math(group, "MULTIPLY", "Rim Outer Intensity", 5780, 500, selected_outer.outputs[0], inp.outputs["Intensity"])
    inner_clamp = _math(group, "MINIMUM", "Rim Inner Clamp", 5970, 700, value_1=inner_strength.outputs[0], value_2=1.0)
    outer_clamp = _math(group, "MINIMUM", "Rim Outer Clamp", 5970, 500, value_1=outer_strength.outputs[0], value_2=1.0)

    # Editable per-effect blend modes, deliberately matching Shadow and the
    # compact choices artists already know from Grease Pencil effects.
    blend_specs = (
        ("NORMAL", None), ("MULTIPLY", "MULTIPLY"), ("SCREEN", "SCREEN"),
        ("OVERLAY", "OVERLAY"), ("SOFT_LIGHT", "SOFT_LIGHT"),
        ("HARD_LIGHT", "HARD_LIGHT"), ("ADD", "ADD"),
        ("DIFFERENCE", "DIFFERENCE"),
    )
    blend_outputs = [inp.outputs["Rim Color"]]
    for index, (label, blend_type) in enumerate(blend_specs[1:], 1):
        y = 1180 - index * 120
        if blend_type == "HARD_LIGHT":
            branch = _mix_rgb(group, "OVERLAY", "Rim Hard Light", 5700, y, color_1=inp.outputs["Rim Color"], color_2=inp.outputs["Color In"])
        else:
            branch = _mix_rgb(group, blend_type, f"Rim {label.title().replace('_', ' ')}", 5700, y, color_1=inp.outputs["Color In"], color_2=inp.outputs["Rim Color"])
        blend_outputs.append(branch.outputs[0])

    selected_blend = blend_outputs[0]
    for index, branch in enumerate(blend_outputs[1:], 1):
        threshold = _math(group, "GREATER_THAN", f"Rim Blend Select {index}", 5980 + index * 95, 1180 - index * 85, value_1=inp.outputs["Blend Mode"], value_2=index - 0.5)
        selector = _mix_rgb(group, "MIX", f"Rim Blend Result {index}", 6170 + index * 145, 1080 - index * 70, fac=threshold.outputs[0], color_1=selected_blend, color_2=branch)
        selected_blend = selector.outputs[0]

    inner_color = _mix_rgb(group, "MIX", "Apply Inner Rim", 7350, 700, fac=inner_clamp.outputs[0], color_1=inp.outputs["Color In"], color_2=selected_blend)

    # Outer/Both modes enlarge alpha using straight-alpha source-over. This
    # avoids colored transparent texels and keeps antialiased edges stable.
    outer_effect_color = _mix_rgb(group, "MIX", "Rim Outer Edge Blend", 7160, 940, fac=inp.outputs["Alpha In"], color_1=inp.outputs["Rim Color"], color_2=selected_blend)
    outer_contribution = _math(group, "MINIMUM", "Rim Outer Contribution", 7350, 430, outer_clamp.outputs[0], inverse_alpha.outputs[0])
    expanded_alpha = _math(group, "ADD", "Rim Expanded Alpha", 7540, 430, inp.outputs["Alpha In"], outer_contribution.outputs[0])
    safe_alpha = _math(group, "MAXIMUM", "Rim Safe Expanded Alpha", 7730, 430, value_1=expanded_alpha.outputs[0], value_2=0.000001)

    source_premult = _mix_rgb(group, "MULTIPLY", "Rim Source Premultiplied", 7540, 820, color_1=inner_color.outputs[0], color_2=inp.outputs["Alpha In"])
    outer_premult = _mix_rgb(group, "MULTIPLY", "Rim Outer Premultiplied", 7540, 660, color_1=outer_effect_color.outputs[0], color_2=outer_contribution.outputs[0])
    premult_sum = _mix_rgb(group, "ADD", "Rim Premultiplied Sum", 7770, 750, color_1=source_premult.outputs[0], color_2=outer_premult.outputs[0])
    straight_color = _mix_rgb(group, "DIVIDE", "Rim Straight Color", 8000, 750, color_1=premult_sum.outputs[0], color_2=safe_alpha.outputs[0])
    links.new(straight_color.outputs[0], out.inputs["Color Out"])
    links.new(expanded_alpha.outputs[0], out.inputs["Alpha Out"])
    group["fbp_rim_contract_version"] = 6
    return group


def _create_shadow(name):
    """Create an alpha-aware inner/outer shadow with straight-alpha compositing.

    Outer shadows are composited as a real source-over operation instead of
    mixing hidden RGB values from transparent texels. This avoids pale fringes,
    dark seams and opacity-dependent color shifts around antialiased edges.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Blend Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=7.0)
    _socket(group, "Offset X", "INPUT", "NodeSocketFloat", default=0.025, minimum=-1.0, maximum=1.0)
    _socket(group, "Offset Y", "INPUT", "NodeSocketFloat", default=-0.025, minimum=-1.0, maximum=1.0)
    _socket(group, "Blur", "INPUT", "NodeSocketFloat", default=0.02, minimum=0.0, maximum=0.5)
    _socket(group, "Opacity", "INPUT", "NodeSocketFloat", default=0.65, minimum=0.0, maximum=1.0)
    _socket(group, "Shadow Color", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 1.0))
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    # Positive Position values move the visible shadow in the same direction,
    # therefore the source alpha is sampled from the inverse UV direction.
    neg_x = _math(group, "MULTIPLY", "Shadow Negative X", -1850, 720, value_1=inp.outputs["Offset X"], value_2=-1.0)
    neg_y = _math(group, "MULTIPLY", "Shadow Negative Y", -1850, 590, value_1=inp.outputs["Offset Y"], value_2=-1.0)
    base_offset = _node(group, "ShaderNodeCombineXYZ", "Shadow Position", -1650, 660)
    shifted_uv = _vector_math(group, "ADD", "Shadow Shifted UV", -1450, 660, inp.outputs["UV Vector"], base_offset.outputs[0])
    links.new(neg_x.outputs[0], base_offset.inputs["X"])
    links.new(neg_y.outputs[0], base_offset.inputs["Y"])

    # Nine-tap Gaussian-like kernel. It is deliberately fixed-size so slider
    # edits stay cheap and animated image sequences do not allocate runtime data.
    safe_blur = _math(group, "MAXIMUM", "Shadow Safe Blur", -1450, 390, value_1=inp.outputs["Blur"], value_2=0.000001)
    diagonal = _math(group, "MULTIPLY", "Shadow Diagonal Radius", -1260, 390, value_1=safe_blur.outputs[0], value_2=0.70710678118)
    negative = _math(group, "MULTIPLY", "Shadow Negative Radius", -1260, 270, value_1=safe_blur.outputs[0], value_2=-1.0)
    negative_diagonal = _math(group, "MULTIPLY", "Shadow Negative Diagonal", -1070, 270, value_1=diagonal.outputs[0], value_2=-1.0)

    specs = (
        (None, None, "Center", 4.0),
        (safe_blur.outputs[0], None, "Right", 2.0),
        (negative.outputs[0], None, "Left", 2.0),
        (None, safe_blur.outputs[0], "Up", 2.0),
        (None, negative.outputs[0], "Down", 2.0),
        (diagonal.outputs[0], diagonal.outputs[0], "Up Right", 1.0),
        (negative_diagonal.outputs[0], diagonal.outputs[0], "Up Left", 1.0),
        (diagonal.outputs[0], negative_diagonal.outputs[0], "Down Right", 1.0),
        (negative_diagonal.outputs[0], negative_diagonal.outputs[0], "Down Left", 1.0),
    )
    weighted_samples = []
    for index, (x_socket, y_socket, label, weight) in enumerate(specs):
        y = 1220 - index * 135
        offset = _node(group, "ShaderNodeCombineXYZ", f"Shadow {label} Offset", -1020, y)
        if x_socket is not None:
            links.new(x_socket, offset.inputs["X"])
        if y_socket is not None:
            links.new(y_socket, offset.inputs["Y"])
        alpha = _rim_image_sample(group, shifted_uv.outputs[0], offset.outputs[0], f"Shadow {label}", -820, y)
        if weight != 1.0:
            weighted = _math(group, "MULTIPLY", f"Shadow {label} Weight", -390, y, value_1=alpha, value_2=weight)
            weighted_samples.append(weighted.outputs[0])
        else:
            weighted_samples.append(alpha)
    total = weighted_samples[0]
    for index, sample in enumerate(weighted_samples[1:], 1):
        add = _math(group, "ADD", f"Shadow Sample Sum {index}", 20 + index * 125, 850, total, sample)
        total = add.outputs[0]
    image_alpha = _math(group, "MULTIPLY", "Shadow Gaussian Alpha", 1120, 850, value_1=total, value_2=1.0 / 16.0)

    # Color and Gradient planes have no private image sample. Reconstruct their
    # rectangular alpha from UVs so Inner Shadow remains useful and deterministic.
    axes = _node(group, "ShaderNodeSeparateXYZ", "Shadow Procedural UV", 500, 470)
    inv_x = _math(group, "SUBTRACT", "Shadow Procedural Inverse X", 690, 540, value_1=1.0, value_2=axes.outputs["X"])
    inv_y = _math(group, "SUBTRACT", "Shadow Procedural Inverse Y", 690, 400, value_1=1.0, value_2=axes.outputs["Y"])
    min_x = _math(group, "MINIMUM", "Shadow Procedural X Distance", 880, 540, axes.outputs["X"], inv_x.outputs[0])
    min_y = _math(group, "MINIMUM", "Shadow Procedural Y Distance", 880, 400, axes.outputs["Y"], inv_y.outputs[0])
    edge = _math(group, "MINIMUM", "Shadow Procedural Edge Distance", 1070, 470, min_x.outputs[0], min_y.outputs[0])
    normalized = _math(group, "DIVIDE", "Shadow Procedural Soft Edge", 1260, 470, edge.outputs[0], safe_blur.outputs[0])
    clamp_low = _math(group, "MAXIMUM", "Shadow Procedural Clamp Low", 1450, 470, value_1=normalized.outputs[0], value_2=0.0)
    proc_alpha = _math(group, "MINIMUM", "Shadow Procedural Alpha", 1640, 470, value_1=clamp_low.outputs[0], value_2=1.0)
    links.new(shifted_uv.outputs[0], axes.inputs[0])

    image_weight = _math(group, "MULTIPLY", "Shadow Image Weight", 1840, 790, image_alpha.outputs[0], inp.outputs["Use Image Sample"])
    inverse_use = _math(group, "SUBTRACT", "Shadow Procedural Weight", 1840, 600, value_1=1.0, value_2=inp.outputs["Use Image Sample"])
    proc_weight = _math(group, "MULTIPLY", "Shadow Procedural Weighted", 2030, 600, proc_alpha.outputs[0], inverse_use.outputs[0])
    sampled = _math(group, "ADD", "Shadow Selected Alpha", 2220, 720, image_weight.outputs[0], proc_weight.outputs[0])

    # Outer is the positive alpha expansion only. Subtracting the current alpha
    # prevents the previous A*(1-A) edge halo and keeps zero-offset shadows clean.
    outer_difference = _math(group, "SUBTRACT", "Shadow Outer Difference", 2410, 860, sampled.outputs[0], inp.outputs["Alpha In"])
    outer = _math(group, "MAXIMUM", "Shadow Outer Mask", 2600, 860, value_1=outer_difference.outputs[0], value_2=0.0)
    inv_sampled = _math(group, "SUBTRACT", "Shadow Inside Gap", 2410, 650, value_1=1.0, value_2=sampled.outputs[0])
    inner = _math(group, "MULTIPLY", "Shadow Inner Mask", 2600, 650, inp.outputs["Alpha In"], inv_sampled.outputs[0])
    inv_mode = _math(group, "SUBTRACT", "Shadow Outer Mode Weight", 2600, 430, value_1=1.0, value_2=inp.outputs["Mode"])
    outer_mode = _math(group, "MULTIPLY", "Shadow Outer Selected", 2790, 850, outer.outputs[0], inv_mode.outputs[0])
    inner_mode = _math(group, "MULTIPLY", "Shadow Inner Selected", 2790, 650, inner.outputs[0], inp.outputs["Mode"])
    selected_mask = _math(group, "ADD", "Shadow Selected Mask", 2980, 760, outer_mode.outputs[0], inner_mode.outputs[0])
    opacity = _math(group, "MULTIPLY", "Shadow Opacity", 3170, 760, selected_mask.outputs[0], inp.outputs["Opacity"])
    clamp_mask = _math(group, "MINIMUM", "Shadow Mask Clamp", 3360, 760, value_1=opacity.outputs[0], value_2=1.0)

    # Build the editable effect blend. Blend Mode combines the shadow color with
    # this layer only; scene/background layer blending remains a separate feature.
    blend_specs = (
        ("NORMAL", None),
        ("MULTIPLY", "MULTIPLY"),
        ("SCREEN", "SCREEN"),
        ("OVERLAY", "OVERLAY"),
        ("SOFT_LIGHT", "SOFT_LIGHT"),
        ("HARD_LIGHT", "HARD_LIGHT"),
        ("ADD", "ADD"),
        ("DIFFERENCE", "DIFFERENCE"),
    )
    blend_outputs = [inp.outputs["Shadow Color"]]
    for index, (label, blend_type) in enumerate(blend_specs[1:], 1):
        y = 1150 - index * 125
        if blend_type == "HARD_LIGHT":
            node = _mix_rgb(group, "OVERLAY", "Shadow Hard Light", 2450, y, color_1=inp.outputs["Shadow Color"], color_2=inp.outputs["Color In"])
        else:
            node = _mix_rgb(group, blend_type, f"Shadow {label.title().replace('_', ' ')}", 2450, y, color_1=inp.outputs["Color In"], color_2=inp.outputs["Shadow Color"])
        blend_outputs.append(node.outputs[0])

    selected_blend = blend_outputs[0]
    for index, branch in enumerate(blend_outputs[1:], 1):
        threshold = _math(group, "GREATER_THAN", f"Shadow Blend Select {index}", 2730 + index * 95, 1180 - index * 90, value_1=inp.outputs["Blend Mode"], value_2=index - 0.5)
        selector = _mix_rgb(group, "MIX", f"Shadow Blend Result {index}", 2920 + index * 150, 1080 - index * 75, fac=threshold.outputs[0], color_1=selected_blend, color_2=branch)
        selected_blend = selector.outputs[0]

    # Inner shadow stays inside the original alpha and simply blends color.
    inner_color = _mix_rgb(group, "MIX", "Apply Inner Shadow", 4050, 780, fac=clamp_mask.outputs[0], color_1=inp.outputs["Color In"], color_2=selected_blend)

    # Outer shadow is a straight-alpha source-over composite. The shadow color
    # remains stable as opacity falls instead of being mixed toward hidden RGB.
    outer_effect_color = _mix_rgb(group, "MIX", "Outer Shadow Edge Blend", 3860, 1040, fac=inp.outputs["Alpha In"], color_1=inp.outputs["Shadow Color"], color_2=selected_blend)

    inverse_alpha = _math(group, "SUBTRACT", "Shadow Remaining Transparency", 3550, 560, value_1=1.0, value_2=inp.outputs["Alpha In"])
    shadow_contribution = _math(group, "MULTIPLY", "Shadow Outer Contribution", 3740, 560, clamp_mask.outputs[0], inverse_alpha.outputs[0])
    outer_alpha = _math(group, "ADD", "Shadow Outer Alpha", 3930, 560, inp.outputs["Alpha In"], shadow_contribution.outputs[0])
    safe_outer_alpha = _math(group, "MAXIMUM", "Shadow Safe Outer Alpha", 4120, 560, value_1=outer_alpha.outputs[0], value_2=0.000001)

    source_premult = _mix_rgb(group, "MULTIPLY", "Shadow Source Premultiplied", 4240, 1010, color_1=inp.outputs["Color In"], color_2=inp.outputs["Alpha In"])
    shadow_premult = _mix_rgb(group, "MULTIPLY", "Shadow Color Premultiplied", 4240, 850, color_1=outer_effect_color.outputs[0], color_2=shadow_contribution.outputs[0])
    premult_sum = _mix_rgb(group, "ADD", "Shadow Premultiplied Sum", 4470, 930, color_1=source_premult.outputs[0], color_2=shadow_premult.outputs[0])
    straight_outer = _mix_rgb(group, "DIVIDE", "Shadow Straight Color", 4700, 930, color_1=premult_sum.outputs[0], color_2=safe_outer_alpha.outputs[0])

    final_color = _mix_rgb(group, "MIX", "Shadow Inner Outer Color", 4950, 850, fac=inp.outputs["Mode"], color_1=straight_outer.outputs[0], color_2=inner_color.outputs[0])
    links.new(final_color.outputs[0], out.inputs["Color Out"])

    inner_alpha = _math(group, "MULTIPLY", "Shadow Inner Alpha Selected", 4310, 430, inp.outputs["Alpha In"], inp.outputs["Mode"])
    outer_alpha_selected = _math(group, "MULTIPLY", "Shadow Outer Alpha Selected", 4310, 300, outer_alpha.outputs[0], inv_mode.outputs[0])
    alpha_out = _math(group, "ADD", "Shadow Final Alpha", 4500, 360, inner_alpha.outputs[0], outer_alpha_selected.outputs[0])
    alpha_clamp = _math(group, "MINIMUM", "Shadow Final Alpha Clamp", 4690, 360, value_1=alpha_out.outputs[0], value_2=1.0)
    links.new(alpha_clamp.outputs[0], out.inputs["Alpha Out"])

    group["fbp_shadow_contract_version"] = 2
    return group


def _create_digital_noise(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Luminance Noise", "INPUT", "NodeSocketFloat", default=0.12, minimum=0.0, maximum=1.0)
    _socket(group, "Chroma Noise", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=1.0)
    _socket(group, "Noise Scale", "INPUT", "NodeSocketFloat", default=500.0, minimum=1.0, maximum=10000.0)
    _socket(group, "Shadow Bias", "INPUT", "NodeSocketFloat", default=0.65, minimum=0.0, maximum=2.0)
    _socket(group, "Animate (W)", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10000.0, maximum=10000.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    luma = _node(group, "ShaderNodeRGBToBW", "Source Luminance", -680, 280)
    inverse_luma = _math(group, "SUBTRACT", "Shadow Amount", -500, 280, value_1=1.0, value_2=luma.outputs[0])
    shadow_mul = _math(group, "MULTIPLY", "Shadow Bias", -320, 280, inverse_luma.outputs[0], inp.outputs["Shadow Bias"])
    shadow_add = _math(group, "ADD", "Shadow Gain", -140, 280, value_1=shadow_mul.outputs[0], value_2=1.0)

    noise_l = _node(group, "ShaderNodeTexNoise", "Luminance Noise", -620, 40)
    noise_l.noise_dimensions = "4D"
    noise_l.inputs["Detail"].default_value = 2.0
    noise_l.inputs["Roughness"].default_value = 0.65
    centered_l = _math(group, "SUBTRACT", "Center Luminance", -380, 40, value_1=noise_l.outputs["Fac"], value_2=0.5)
    amount_l = _math(group, "MULTIPLY", "Luminance Amount", -200, 40, centered_l.outputs[0], inp.outputs["Luminance Noise"])
    shadowed_l = _math(group, "MULTIPLY", "Shadow Weighted Luminance", -20, 40, amount_l.outputs[0], shadow_add.outputs[0])
    add_luma = _mix_rgb(group, "ADD", "Add Luminance Noise", 180, 100, color_1=inp.outputs["Color In"], color_2=shadowed_l.outputs[0])

    noise_c = _node(group, "ShaderNodeTexNoise", "Chromatic Noise", -620, -260)
    noise_c.noise_dimensions = "4D"
    noise_c.inputs["Detail"].default_value = 1.0
    noise_c.inputs["Roughness"].default_value = 0.55
    noise_w_offset = _math(group, "ADD", "Chroma Seed Offset", -800, -360, value_1=inp.outputs["Animate (W)"], value_2=19.37)
    center_color = _vector_math(group, "SUBTRACT", "Center Chroma", -360, -260, noise_c.outputs["Color"])
    center_color.inputs[1].default_value = (0.5, 0.5, 0.5)
    scale_color = _vector_math(group, "SCALE", "Chroma Amount", -120, -260, center_color.outputs[0])
    add_chroma = _mix_rgb(group, "ADD", "Add Chroma Noise", 420, 20, color_1=add_luma.outputs[0], color_2=scale_color.outputs[0])

    links.new(inp.outputs["Color In"], luma.inputs[0])

    for noise in (noise_l, noise_c):
        links.new(inp.outputs["UV Vector"], noise.inputs["Vector"])
        links.new(inp.outputs["Noise Scale"], noise.inputs["Scale"])
    links.new(inp.outputs["Animate (W)"], noise_l.inputs["W"])
    links.new(noise_w_offset.outputs[0], noise_c.inputs["W"])


    links.new(inp.outputs["Chroma Noise"], _input(scale_color, "Scale", 3))
    links.new(add_chroma.outputs[0], out.inputs["Color Out"])
    return group


def _create_halftone(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Cell Scale", "INPUT", "NodeSocketFloat", default=80.0, minimum=1.0, maximum=2000.0)
    _socket(group, "Aspect Ratio", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Pattern", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=3.0)
    _socket(group, "Dot Size", "INPUT", "NodeSocketFloat", default=0.9, minimum=0.0, maximum=1.5)
    _socket(group, "Dot Scale", "INPUT", "NodeSocketFloat", default=0.82, minimum=0.0, maximum=3.0)
    _socket(group, "Blend", "INPUT", "NodeSocketFloat", default=0.65, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.44, minimum=0.0, maximum=1.0)
    _socket(group, "Rotation", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283, maximum=6.283)
    _socket(group, "Contrast", "INPUT", "NodeSocketFloat", default=1.4, minimum=0.0, maximum=8.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Shape", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=3.0)
    _socket(group, "Use Source Color", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Foreground", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 1.0))
    _socket(group, "Background", "INPUT", "NodeSocketColor", default=(1.0, 1.0, 1.0, 1.0))
    _socket(group, "Transparent Background", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Center X", "INPUT", "NodeSocketFloat", default=0.5, minimum=-10.0, maximum=10.0)
    _socket(group, "Center Y", "INPUT", "NodeSocketFloat", default=0.5, minimum=-10.0, maximum=10.0)
    _socket(group, "Clip to Alpha", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    luminance = _luminance_controls(group, inp, -1150, 480)
    _circle, _scaled, centered = _cell_distance(
        group, inp, "Cell Scale", x=-1120, y=-300, rotation_socket="Rotation",
        center_x_socket="Center X", center_y_socket="Center Y",
    )
    distance = _shape_distance(group, centered, inp.outputs["Shape"], x=140, y=-260, prefix="Halftone")
    inverse_luma = _math(group, "SUBTRACT", "Ink Amount", 200, 430, value_1=1.0, value_2=luminance)
    scaled_luma = _math(group, "MULTIPLY", "Halftone Dot Growth", 380, 430, inverse_luma.outputs[0], inp.outputs["Dot Scale"])
    diameter = _math(group, "MULTIPLY", "Halftone Diameter", 560, 430, scaled_luma.outputs[0], inp.outputs["Dot Size"])
    radius = _math(group, "MULTIPLY", "Halftone Radius", 740, 430, value_1=diameter.outputs[0], value_2=0.5)
    soft_base = _math(group, "MULTIPLY", "Halftone Softness Amount", 560, 260, value_1=inp.outputs["Softness"], value_2=0.12)
    blended_weight = _math(group, "MULTIPLY", "Halftone Blend Weight", 650, 310, inp.outputs["Pattern"], inp.outputs["Blend"])
    blended_soft = _math(group, "MULTIPLY", "Halftone Blended Softness", 740, 260, soft_base.outputs[0], blended_weight.outputs[0])
    dot_soft_weight = _math(group, "SUBTRACT", "Halftone Dot Pattern Weight", 740, 120, value_1=1.0, value_2=inp.outputs["Pattern"])
    dot_soft = _math(group, "MULTIPLY", "Halftone Dot Softness", 920, 120, value_1=dot_soft_weight.outputs[0], value_2=0.018)
    soft_edge_mix = _math(group, "ADD", "Halftone Softness Mix", 1060, 260, blended_soft.outputs[0], dot_soft.outputs[0])
    edge = _math(group, "ADD", "Halftone Soft Edge", 1240, 350, radius.outputs[0], soft_edge_mix.outputs[0])
    mask = _node(group, "ShaderNodeMapRange", "Halftone Mask", 760, 120)
    mask.interpolation_type = "SMOOTHERSTEP"
    mask.clamp = True
    mask.inputs["To Min"].default_value = 1.0
    mask.inputs["To Max"].default_value = 0.0
    color_source_mode = _math(group, "LESS_THAN", "Halftone Source Color Mode", 1000, 620, value_1=inp.outputs["Color Mode"], value_2=1.5)
    bw_dark_mode = _math(group, "GREATER_THAN", "Halftone BW Dark Mode", 1000, 480, value_1=inp.outputs["Color Mode"], value_2=2.5)
    bw_ink = _mix_rgb(group, "MIX", "Halftone BW Ink", 1190, 560, fac=bw_dark_mode.outputs[0])
    bw_paper = _mix_rgb(group, "MIX", "Halftone BW Paper", 1190, 400, fac=bw_dark_mode.outputs[0])
    ink = _mix_rgb(group, "MIX", "Halftone Ink Color", 1390, 560, fac=color_source_mode.outputs[0], color_1=bw_ink.outputs[0])
    paper = _mix_rgb(group, "MIX", "Halftone Paper Color", 1390, 400, fac=color_source_mode.outputs[0], color_1=bw_paper.outputs[0], color_2=inp.outputs["Background"])
    result = _mix_rgb(group, "MIX", "Halftone Output", 1620, 350, fac=mask.outputs["Result"], color_1=paper.outputs[0], color_2=ink.outputs[0])
    alpha_mask = _math(group, "MULTIPLY", "Halftone Ink Alpha", 1620, 60, mask.outputs["Result"], inp.outputs["Alpha In"])
    clip_alpha_part = _math(group, "MULTIPLY", "Halftone Clipped Alpha", 1620, -120, inp.outputs["Alpha In"], inp.outputs["Clip to Alpha"])
    no_clip_weight = _math(group, "SUBTRACT", "Halftone No Clip Weight", 1620, -220, value_1=1.0, value_2=inp.outputs["Clip to Alpha"])
    effective_alpha = _math(group, "ADD", "Halftone Effective Alpha", 1800, -140, clip_alpha_part.outputs[0], no_clip_weight.outputs[0])
    opaque_weight = _math(group, "SUBTRACT", "Halftone Opaque Background", 1620, -260, value_1=1.0, value_2=inp.outputs["Transparent Background"])
    bg_alpha = _math(group, "MULTIPLY", "Halftone Background Alpha", 1800, -260, effective_alpha.outputs[0], opaque_weight.outputs[0])
    fg_alpha = _math(group, "MULTIPLY", "Halftone Transparent Alpha", 1800, 60, alpha_mask.outputs[0], inp.outputs["Transparent Background"])
    final_alpha = _math(group, "ADD", "Halftone Alpha", 1980, 0, bg_alpha.outputs[0], fg_alpha.outputs[0])

    links.new(distance, mask.inputs["Value"])
    links.new(radius.outputs[0], mask.inputs["From Min"])
    links.new(edge.outputs[0], mask.inputs["From Max"])
    bw_ink.inputs[1].default_value = (0.0, 0.0, 0.0, 1.0)
    bw_ink.inputs[2].default_value = (1.0, 1.0, 1.0, 1.0)
    bw_paper.inputs[1].default_value = (1.0, 1.0, 1.0, 1.0)
    bw_paper.inputs[2].default_value = (0.0, 0.0, 0.0, 1.0)
    # Color Mode picks source-color inks (CMYK/RGB) or fixed BW inks, and Use
    # Source Color swaps the source for the custom Ink Color. Both inputs were
    # left unlinked before contract 2, so every mode looked the same.
    source_ink = _mix_rgb(group, "MIX", "Halftone Source or Custom Ink", 1190, 720, fac=inp.outputs["Use Source Color"], color_1=inp.outputs["Foreground"], color_2=inp.outputs["Color In"])
    links.new(source_ink.outputs[0], ink.inputs[2])
    debug_color = _debug_color(group, result.outputs[0], luminance, mask.outputs["Result"], inp.outputs["Debug Mode"], x=1450, y=420, prefix="Halftone")
    links.new(debug_color, out.inputs["Color Out"])

    debug_active = _math(group, "GREATER_THAN", "Halftone Debug Active", 1630, -150, value_1=inp.outputs["Debug Mode"], value_2=0.5)
    debug_alpha = _mix_rgb(group, "MIX", "Halftone Debug Alpha", 1810, -40, fac=debug_active.outputs[0], color_1=final_alpha.outputs[0])
    debug_alpha.inputs[2].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(debug_alpha.outputs[0], out.inputs["Alpha Out"])
    group["fbp_effect_contract_version"] = 2
    return group


def _create_dot_matrix(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Cell Scale", "INPUT", "NodeSocketFloat", default=64.0, minimum=1.0, maximum=2000.0)
    _socket(group, "Aspect Ratio", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Dot Size", "INPUT", "NodeSocketFloat", default=0.85, minimum=0.0, maximum=1.5)
    _socket(group, "Spacing", "INPUT", "NodeSocketFloat", default=0.10, minimum=0.0, maximum=0.95)
    _socket(group, "Contrast", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=8.0)
    _socket(group, "Brightness Response", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.1, maximum=8.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Random Size", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Random Brightness", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Seed", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Glow", "INPUT", "NodeSocketFloat", default=0.035, minimum=0.0, maximum=0.5)
    _socket(group, "Use Source Color", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Foreground", "INPUT", "NodeSocketColor", default=(1.0, 0.35, 0.05, 1.0))
    _socket(group, "Background", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 1.0))
    _socket(group, "Transparent Background", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Shape", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=3.0)
    _socket(group, "Minimum Size", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.5)
    _socket(group, "Maximum Size", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.5)
    _socket(group, "Dead Pixels", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Flicker", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    grid = _matrix_cell_coordinates(group, inp, x=-2100, y=-260)
    _image, source_color, source_alpha = _matrix_source_sample(
        group, inp, grid["center_uv"], x=-500, y=-80, label="Dot Matrix"
    )
    luminance = _controlled_luminance(
        group, source_color, inp.outputs["Contrast"], inp.outputs["Invert"], x=-180, y=580
    )
    response_luminance = _math(group, "POWER", "Dot Brightness Response", 20, 580, luminance, inp.outputs["Brightness Response"])

    local_center = _vector_math(group, "SUBTRACT", "Dot Local Center", 0, -250, grid["local_uv"])
    local_center.inputs[1].default_value = (0.5, 0.5, 0.0)
    shape_distance = _shape_distance(
        group, local_center.outputs[0], inp.outputs["Shape"], x=180, y=-250, prefix="Dot Matrix"
    )

    size_noise = _node(group, "ShaderNodeTexWhiteNoise", "Dot Size Variation", 0, -650)
    size_noise.noise_dimensions = "4D"
    size_center = _math(group, "SUBTRACT", "Dot Size Center", 200, -650, value_1=size_noise.outputs["Value"], value_2=0.5)
    size_full = _math(group, "MULTIPLY", "Dot Size Full Range", 380, -650, value_1=size_center.outputs[0], value_2=2.0)
    size_amount = _math(group, "MULTIPLY", "Dot Size Random Amount", 560, -650, size_full.outputs[0], inp.outputs["Random Size"])
    size_factor = _math(group, "ADD", "Dot Size Random Factor", 740, -650, value_1=size_amount.outputs[0], value_2=1.0)

    brightness_seed = _math(group, "ADD", "Dot Brightness Seed", 0, -830, value_1=inp.outputs["Seed"], value_2=37.0)
    brightness_noise = _node(group, "ShaderNodeTexWhiteNoise", "Dot Brightness Variation", 200, -830)
    brightness_noise.noise_dimensions = "4D"
    brightness_center = _math(group, "SUBTRACT", "Dot Brightness Center", 400, -830, value_1=brightness_noise.outputs["Value"], value_2=0.5)
    brightness_full = _math(group, "MULTIPLY", "Dot Brightness Full Range", 580, -830, value_1=brightness_center.outputs[0], value_2=2.0)
    brightness_amount = _math(group, "MULTIPLY", "Dot Brightness Amount", 760, -830, brightness_full.outputs[0], inp.outputs["Random Brightness"])

    flicker_seed = _math(group, "ADD", "Dot Flicker Seed", 0, -1010, value_1=inp.outputs["Seed"], value_2=211.0)
    flicker_noise = _node(group, "ShaderNodeTexWhiteNoise", "Dot Flicker Noise", 200, -1010)
    flicker_noise.noise_dimensions = "4D"
    flicker_center = _math(group, "SUBTRACT", "Dot Flicker Center", 400, -1010, value_1=flicker_noise.outputs["Value"], value_2=0.5)
    flicker_full = _math(group, "MULTIPLY", "Dot Flicker Full Range", 580, -1010, value_1=flicker_center.outputs[0], value_2=2.0)
    flicker_amount = _math(group, "MULTIPLY", "Dot Flicker Amount", 760, -1010, flicker_full.outputs[0], inp.outputs["Flicker"])
    brightness_combined = _math(group, "ADD", "Dot Brightness And Flicker", 940, -900, brightness_amount.outputs[0], flicker_amount.outputs[0])
    brightness_factor = _math(group, "ADD", "Dot Brightness Factor", 1120, -900, value_1=brightness_combined.outputs[0], value_2=1.0)
    brightness_low = _math(group, "MAXIMUM", "Dot Brightness Minimum", 1300, -900, value_1=brightness_factor.outputs[0], value_2=0.0)
    brightness_high = _math(group, "MINIMUM", "Dot Brightness Maximum", 1480, -900, value_1=brightness_low.outputs[0], value_2=2.0)

    dead_seed = _math(group, "ADD", "Dead Pixel Seed", 0, -1190, value_1=inp.outputs["Seed"], value_2=101.0)
    dead_noise = _node(group, "ShaderNodeTexWhiteNoise", "Dead Pixel Noise", 200, -1190)
    dead_noise.noise_dimensions = "4D"
    alive = _math(group, "GREATER_THAN", "Live Dot", 400, -1190, dead_noise.outputs["Value"], inp.outputs["Dead Pixels"])

    max_minus_min = _math(group, "SUBTRACT", "Dot Size Range", 680, 460, inp.outputs["Maximum Size"], inp.outputs["Minimum Size"])
    luma_range = _math(group, "MULTIPLY", "Image Dot Size Range", 860, 460, response_luminance.outputs[0], max_minus_min.outputs[0])
    image_diameter = _math(group, "ADD", "Image Driven Dot Diameter", 1040, 460, inp.outputs["Minimum Size"], luma_range.outputs[0])
    spacing = _math(group, "SUBTRACT", "Dot Available Cell", 1040, 320, value_1=1.0, value_2=inp.outputs["Spacing"])
    base_scale = _math(group, "MULTIPLY", "Dot Base Scale", 1220, 400, inp.outputs["Dot Size"], spacing.outputs[0])
    varied_size = _math(group, "MULTIPLY", "Dot Varied Diameter", 1400, 400, image_diameter.outputs[0], base_scale.outputs[0])
    alive_size = _math(group, "MULTIPLY", "Dot Live Diameter", 1580, 400, varied_size.outputs[0], size_factor.outputs[0])
    radius = _math(group, "MULTIPLY", "Dot Radius", 1760, 400, value_2=0.5)
    safe_glow = _math(group, "MAXIMUM", "Safe Dot Glow", 1760, 250, value_1=inp.outputs["Glow"], value_2=0.0001)
    edge = _math(group, "ADD", "Dot Soft Edge", 1940, 330, radius.outputs[0], safe_glow.outputs[0])
    mask = _node(group, "ShaderNodeMapRange", "Dot Matrix Mask", 1950, 80)
    mask.interpolation_type = "SMOOTHERSTEP"
    mask.clamp = True
    mask.inputs["To Min"].default_value = 1.0
    mask.inputs["To Max"].default_value = 0.0

    foreground_luma = _mix_rgb(group, "MULTIPLY", "Dot Luminance Color", 1540, 650, color_1=inp.outputs["Foreground"], color_2=response_luminance.outputs[0])
    foreground_luma.inputs[0].default_value = 1.0
    source_mode = _mix_rgb(group, "MIX", "Dot Color Mode", 1780, 650, fac=inp.outputs["Use Source Color"], color_1=foreground_luma.outputs[0], color_2=source_color)
    varied_color = _mix_rgb(group, "MULTIPLY", "Dot Animated Brightness", 2020, 650, color_1=source_mode.outputs[0], color_2=brightness_high.outputs[0])
    varied_color.inputs[0].default_value = 1.0
    final = _mix_rgb(group, "MIX", "Dot Matrix Output", 2260, 500, fac=mask.outputs["Result"], color_1=inp.outputs["Background"], color_2=varied_color.outputs[0])

    glyph_alpha = _math(group, "MULTIPLY", "Dot Alpha", 2260, 0, mask.outputs["Result"], source_alpha)
    opaque_weight = _math(group, "SUBTRACT", "Dot Opaque Background", 2260, -150, value_1=1.0, value_2=inp.outputs["Transparent Background"])
    background_alpha = _math(group, "MULTIPLY", "Dot Background Alpha", 2440, -150, source_alpha, opaque_weight.outputs[0])
    transparent_alpha = _math(group, "MULTIPLY", "Dot Transparent Alpha", 2440, 0, glyph_alpha.outputs[0], inp.outputs["Transparent Background"])
    final_alpha = _math(group, "ADD", "Dot Matrix Alpha", 2620, -70, background_alpha.outputs[0], transparent_alpha.outputs[0])

    links.new(grid["cell_id"], size_noise.inputs["Vector"])
    links.new(inp.outputs["Seed"], size_noise.inputs["W"])

    links.new(grid["cell_id"], brightness_noise.inputs["Vector"])
    links.new(brightness_seed.outputs[0], brightness_noise.inputs["W"])

    links.new(grid["cell_id"], flicker_noise.inputs["Vector"])
    links.new(flicker_seed.outputs[0], flicker_noise.inputs["W"])

    links.new(grid["cell_id"], dead_noise.inputs["Vector"])
    links.new(dead_seed.outputs[0], dead_noise.inputs["W"])

    # Dead pixels are applied to radius so their mask is guaranteed to disappear.
    dead_size = _math(group, "MULTIPLY", "Dot Dead Pixel Mask", 1580, 260, alive_size.outputs[0], alive.outputs[0])
    links.new(dead_size.outputs[0], radius.inputs[0])
    links.new(shape_distance, mask.inputs["Value"])
    links.new(radius.outputs[0], mask.inputs["From Min"])
    links.new(edge.outputs[0], mask.inputs["From Max"])

    debug_color = _debug_color(group, final.outputs[0], response_luminance.outputs[0], mask.outputs["Result"], inp.outputs["Debug Mode"], x=2470, y=520, prefix="Dot Matrix")
    links.new(debug_color, out.inputs["Color Out"])

    debug_active = _math(group, "GREATER_THAN", "Dot Debug Active", 2800, -150, value_1=inp.outputs["Debug Mode"], value_2=0.5)
    debug_alpha = _mix_rgb(group, "MIX", "Dot Debug Alpha", 2980, -60, fac=debug_active.outputs[0], color_1=final_alpha.outputs[0])
    debug_alpha.inputs[2].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(debug_alpha.outputs[0], out.inputs["Alpha Out"])
    return group


def _create_rgb_pixels(name):
    """Pixel-art RGB mosaic: each cell shows its source color through R/G/B stripes.

    Mirrors the classic shader recipe (source sampled at cell centers, a single
    CRT pixel tiled over the cells, channels multiplied R*R, G*G, B*B, then an
    Emission boost) with a procedural CRT pixel so no extra image is needed.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Cell Scale", "INPUT", "NodeSocketFloat", default=48.0, minimum=1.0, maximum=2000.0)
    _socket(group, "Aspect Ratio", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Strength", "INPUT", "NodeSocketFloat", default=2.0, minimum=0.0, maximum=20.0)
    _socket(group, "RGB Mask", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Stripe Width", "INPUT", "NodeSocketFloat", default=0.8, minimum=0.05, maximum=1.0)
    _socket(group, "Row Gap", "INPUT", "NodeSocketFloat", default=0.15, minimum=0.0, maximum=0.9)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    grid = _matrix_cell_coordinates(group, inp, x=-2100, y=-260)
    _image, source_color, source_alpha = _matrix_source_sample(
        group, inp, grid["center_uv"], x=-500, y=300, label="RGB Pixels"
    )

    local = _node(group, "ShaderNodeSeparateXYZ", "RGB Pixel Local UV", -420, -400)
    links.new(grid["local_uv"], local.inputs[0])

    # Each stripe covers one third of the cell; Stripe Width shrinks it to open
    # dark gaps between sub-pixels, Softness blurs its edges.
    half_width = _math(group, "MULTIPLY", "RGB Pixel Stripe Half Width", -420, -620, value_1=inp.outputs["Stripe Width"], value_2=1.0 / 6.0)
    soft_scale = _math(group, "MULTIPLY", "RGB Pixel Stripe Softness", -420, -780, value_1=inp.outputs["Softness"], value_2=1.0 / 6.0)
    safe_soft = _math(group, "MAXIMUM", "RGB Pixel Safe Softness", -240, -780, value_1=soft_scale.outputs[0], value_2=0.0005)

    red = _rgb_pixel_stripe(group, local.outputs["X"], 1.0 / 6.0, half_width.outputs[0], safe_soft.outputs[0], label="RGB Pixel Red", x=0, y=-300)
    green = _rgb_pixel_stripe(group, local.outputs["X"], 0.5, half_width.outputs[0], safe_soft.outputs[0], label="RGB Pixel Green", x=0, y=-560)
    blue = _rgb_pixel_stripe(group, local.outputs["X"], 5.0 / 6.0, half_width.outputs[0], safe_soft.outputs[0], label="RGB Pixel Blue", x=0, y=-820)

    # Dark horizontal gap between rows of cells, like the scan gap of a CRT pixel.
    row_center = _math(group, "SUBTRACT", "RGB Pixel Row Offset", 0, -1080, value_1=local.outputs["Y"], value_2=0.5)
    row_distance = _math(group, "ABSOLUTE", "RGB Pixel Row Distance", 180, -1080, row_center.outputs[0])
    row_half = _math(group, "SUBTRACT", "RGB Pixel Row Half Height", 0, -1240, value_1=1.0, value_2=inp.outputs["Row Gap"])
    row_half_scale = _math(group, "MULTIPLY", "RGB Pixel Row Half Scale", 180, -1240, value_1=row_half.outputs[0], value_2=0.5)
    row_low = _math(group, "SUBTRACT", "RGB Pixel Row Inner Edge", 360, -1240, row_half_scale.outputs[0], safe_soft.outputs[0])
    row_high = _math(group, "ADD", "RGB Pixel Row Outer Edge", 540, -1240, row_half_scale.outputs[0], safe_soft.outputs[0])
    row = _node(group, "ShaderNodeMapRange", "RGB Pixel Row", 720, -1080)
    row.interpolation_type = "SMOOTHSTEP"
    row.clamp = True
    row.inputs["To Min"].default_value = 1.0
    row.inputs["To Max"].default_value = 0.0
    links.new(row_distance.outputs[0], row.inputs["Value"])
    links.new(row_low.outputs[0], row.inputs["From Min"])
    links.new(row_high.outputs[0], row.inputs["From Max"])

    # The CRT pixel: (R, G, B) stripes masked by the row gap.
    crt_pixel = _node(group, "ShaderNodeCombineColor", "CRT Pixel", 900, -560)
    crt_pixel.mode = "RGB"
    links.new(red, crt_pixel.inputs["Red"])
    links.new(green, crt_pixel.inputs["Green"])
    links.new(blue, crt_pixel.inputs["Blue"])
    crt_rows = _vector_math(group, "SCALE", "CRT Pixel Rows", 1100, -560, crt_pixel.outputs["Color"])
    links.new(row.outputs["Result"], _input(crt_rows, "Scale", 3))

    # RGB Mask fades between a plain pixel grid (1, 1, 1) and the CRT pixel.
    mask_delta = _vector_math(group, "SUBTRACT", "RGB Mask Delta", 1300, -560, crt_rows.outputs[0])
    mask_delta.inputs[1].default_value = (1.0, 1.0, 1.0)
    mask_amount = _vector_math(group, "SCALE", "RGB Mask Amount", 1480, -560, mask_delta.outputs[0])
    mask = _vector_math(group, "ADD", "RGB Mask", 1660, -560, mask_amount.outputs[0])
    mask.inputs[1].default_value = (1.0, 1.0, 1.0)
    links.new(inp.outputs["RGB Mask"], _input(mask_amount, "Scale", 3))

    # Separate Color x2 -> Multiply R*R, G*G, B*B -> Combine Color, as in the recipe.
    source_split = _node(group, "ShaderNodeSeparateColor", "Source Channels", 1300, 300)
    source_split.mode = "RGB"
    mask_split = _node(group, "ShaderNodeSeparateColor", "CRT Pixel Channels", 1860, -560)
    mask_split.mode = "RGB"
    links.new(source_color, source_split.inputs["Color"])
    links.new(mask.outputs[0], mask_split.inputs["Color"])
    combine = _node(group, "ShaderNodeCombineColor", "RGB Pixels Color", 2300, 100)
    combine.mode = "RGB"
    for index, channel in enumerate(("Red", "Green", "Blue")):
        product = _math(group, "MULTIPLY", f"{channel} x {channel}", 2060, 260 - index * 160, source_split.outputs[channel], mask_split.outputs[channel])
        product.use_clamp = False
        links.new(product.outputs[0], combine.inputs[channel])

    luminance = _node(group, "ShaderNodeRGBToBW", "RGB Pixels Luminance", 2300, 400)
    links.new(source_color, luminance.inputs[0])
    mask_luma = _node(group, "ShaderNodeRGBToBW", "RGB Pixels Mask View", 2060, -560)
    links.new(mask.outputs[0], mask_luma.inputs[0])
    # Debug previews mix clamped colors, so the Emission-style Strength boost is
    # applied after them and only to the final view.
    debug_color = _debug_color(
        group, combine.outputs["Color"], luminance.outputs[0], mask_luma.outputs[0],
        inp.outputs["Debug Mode"], x=2500, y=200, prefix="RGB Pixels",
    )
    debug_active = _math(group, "GREATER_THAN", "RGB Pixels Debug Active", 2500, -100, value_1=inp.outputs["Debug Mode"], value_2=0.5)
    strength = _node(group, "ShaderNodeMix", "RGB Pixels Effective Strength", 2700, -100)
    strength.data_type = "FLOAT"
    links.new(debug_active.outputs[0], strength.inputs["Factor"])
    links.new(inp.outputs["Strength"], strength.inputs[2])
    strength.inputs[3].default_value = 1.0
    boosted = _vector_math(group, "SCALE", "RGB Pixels Strength", 3100, 200, debug_color)
    links.new(strength.outputs[0], _input(boosted, "Scale", 3))
    links.new(boosted.outputs[0], out.inputs["Color Out"])
    links.new(source_alpha, out.inputs["Alpha Out"])
    group["fbp_rgb_pixels_version"] = 1
    return group


def _create_stained_glass(name):
    """Church stained-glass window that follows the shapes of the image.

    Built only from shader nodes:

    * Pieces: the image is posterized (Color Levels, in a gamma-like space), so
      every area of similar colour becomes one flat piece of glass. Colours can
      be made richer and snapped to a palette of traditional glass colours.
    * Lead: a ring of taps around each point (3 rings x 8 directions) reads the
      posterized image; where a neighbour belongs to another piece the point is
      lead. The nearest differing ring gives the distance to the colour border,
      so the came is centred on the border, has a rounded highlight and a
      darker glass rim around it. Lead Width sets its thickness (it can be
      exaggerated); noise wobbles the sampling point and varies the width, so
      the stroke looks hand-made.
    * Islands: optional Voronoi cuts split the pieces into smaller pieces with
      thinner lead, wobbled by turbulence.
    * Glass: cloudy thickness, drawn streaks, per-piece variation, bubbles,
      scratches, darker edges next to the lead, optional refraction of the
      picture and a backlight with falloff.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    sockets = (
        ("Color In", "NodeSocketColor", (0.5, 0.5, 0.5, 1.0), None, None),
        ("Alpha In", "NodeSocketFloat", 1.0, 0.0, 1.0),
        ("UV Vector", "NodeSocketVector", None, None, None),
        ("Use Image Sample", "NodeSocketFloat", 0.0, 0.0, 1.0),
        ("Aspect Ratio", "NodeSocketFloat", 1.0, 0.001, 1000.0),
        ("Color Levels", "NodeSocketFloat", 4.0, 2.0, 32.0),
        ("Color Richness", "NodeSocketFloat", 1.5, 0.0, 3.0),
        ("Palette Mix", "NodeSocketFloat", 0.0, 0.0, 1.0),
        ("Lead Width", "NodeSocketFloat", 0.012, 0.0, 0.2),
        ("Line Wobble", "NodeSocketFloat", 1.0, 0.0, 4.0),
        ("Wobble Scale", "NodeSocketFloat", 12.0, 0.1, 200.0),
        ("Width Variation", "NodeSocketFloat", 0.3, 0.0, 1.0),
        ("Lead Color", "NodeSocketColor", (0.004, 0.004, 0.005, 1.0), None, None),
        ("Lead Shine", "NodeSocketFloat", 0.3, 0.0, 1.0),
        ("Window Frame", "NodeSocketFloat", 1.0, 0.0, 1.0),
        ("Split Pieces", "NodeSocketFloat", 0.0, 0.0, 1.0),
        ("Pieces Across", "NodeSocketFloat", 10.0, 1.0, 500.0),
        ("Irregularity", "NodeSocketFloat", 0.9, 0.0, 1.0),
        ("Turbulence", "NodeSocketFloat", 0.25, 0.0, 3.0),
        ("Split Lead Width", "NodeSocketFloat", 0.05, 0.0, 0.5),
        ("Glass Texture", "NodeSocketFloat", 0.35, 0.0, 1.0),
        ("Streaks", "NodeSocketFloat", 0.3, 0.0, 1.0),
        ("Bubbles", "NodeSocketFloat", 0.2, 0.0, 1.0),
        ("Bubble Scale", "NodeSocketFloat", 60.0, 1.0, 1000.0),
        ("Scratches", "NodeSocketFloat", 0.25, 0.0, 1.0),
        ("Pane Variation", "NodeSocketFloat", 0.25, 0.0, 1.0),
        ("Edge Darkening", "NodeSocketFloat", 0.4, 0.0, 1.0),
        ("Image Detail", "NodeSocketFloat", 0.0, 0.0, 1.0),
        ("Refraction", "NodeSocketFloat", 0.015, 0.0, 0.2),
        ("Light Strength", "NodeSocketFloat", 1.3, 0.0, 20.0),
        ("Light Center X", "NodeSocketFloat", 0.5, -2.0, 3.0),
        ("Light Center Y", "NodeSocketFloat", 0.8, -2.0, 3.0),
        ("Light Falloff", "NodeSocketFloat", 0.35, 0.0, 1.0),
        ("Seed", "NodeSocketFloat", 0.0, -100000.0, 100000.0),
    )
    for socket_name, socket_type, default, minimum, maximum in sockets:
        _socket(group, socket_name, "INPUT", socket_type, default=default, minimum=minimum, maximum=maximum)
    for index, color in enumerate(STAINED_GLASS_PALETTE, start=1):
        _socket(group, f"Palette {index}", "INPUT", "NodeSocketColor", default=color)
    _socket(group, "Debug Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    inp.location = (-4200, 0)
    out.location = (5200, 0)
    links = group.links
    I = inp.outputs

    uv = _node(group, "ShaderNodeSeparateXYZ", "Glass UV", -4000, 0)
    links.new(I["UV Vector"], uv.inputs[0])
    seed_shift = _node(group, "ShaderNodeCombineXYZ", "Seed Shift", -4000, -300)
    seed_x = _math(group, "MULTIPLY", "Seed Shift X", -4180, -260, value_1=I["Seed"], value_2=17.31)
    seed_y = _math(group, "MULTIPLY", "Seed Shift Y", -4180, -420, value_1=I["Seed"], value_2=-9.73)
    links.new(seed_x.outputs[0], seed_shift.inputs["X"]); links.new(seed_y.outputs[0], seed_shift.inputs["Y"])
    # Physical space: x across the plane width, y scaled by the aspect so
    # noise and circles are round on the plane.
    inv_aspect = _math(group, "DIVIDE", "Inverse Aspect", -4000, -520, value_1=1.0, value_2=I["Aspect Ratio"])
    phys_y = _math(group, "MULTIPLY", "Physical Y", -3820, -120, uv.outputs["Y"], inv_aspect.outputs[0])
    phys = _node(group, "ShaderNodeCombineXYZ", "Physical Space", -3640, 0)
    links.new(uv.outputs["X"], phys.inputs["X"]); links.new(phys_y.outputs[0], phys.inputs["Y"])
    seeded = _vector_math(group, "ADD", "Seeded Space", -3460, 0, phys.outputs[0], seed_shift.outputs[0])

    # --- Stroke randomization: wobble of the sampling point and width noise.
    wobble_noise = _node(group, "ShaderNodeTexNoise", "Line Wobble Noise", -3280, 300)
    wobble_noise.noise_dimensions = "3D"
    wobble_noise.inputs["Detail"].default_value = 2.0
    links.new(seeded.outputs[0], wobble_noise.inputs["Vector"])
    links.new(I["Wobble Scale"], wobble_noise.inputs["Scale"])
    wobble_c = _vector_math(group, "SUBTRACT", "Wobble Center", -3100, 300, wobble_noise.outputs["Color"])
    wobble_c.inputs[1].default_value = (0.5, 0.5, 0.5)
    half = _math(group, "MULTIPLY", "Lead Half Width", -3280, -700, value_1=I["Lead Width"], value_2=0.5)
    wobble_amp = _math(group, "MULTIPLY", "Wobble Distance", -3100, 100, half.outputs[0], I["Line Wobble"])
    wobble_vec = _vector_math(group, "SCALE", "Wobble Offset", -2920, 300, wobble_c.outputs[0])
    links.new(wobble_amp.outputs[0], _input(wobble_vec, "Scale", 3))
    wobble_flat = _vector_math(group, "MULTIPLY", "Wobble UV Offset", -2740, 300, wobble_vec.outputs[0])
    wobble_uv_scale = _node(group, "ShaderNodeCombineXYZ", "Wobble UV Scale", -2920, 120)
    wobble_uv_scale.inputs["X"].default_value = 1.0
    links.new(I["Aspect Ratio"], wobble_uv_scale.inputs["Y"])
    links.new(wobble_uv_scale.outputs[0], wobble_flat.inputs[1])
    base_uv = _vector_math(group, "ADD", "Wobbled UV", -2560, 200, I["UV Vector"], wobble_flat.outputs[0])

    width_noise = _node(group, "ShaderNodeTexNoise", "Width Noise", -3280, -900)
    width_noise.noise_dimensions = "3D"
    links.new(seeded.outputs[0], width_noise.inputs["Vector"])
    width_scale = _math(group, "MULTIPLY", "Width Noise Scale", -3460, -960, value_1=I["Wobble Scale"], value_2=0.6)
    links.new(width_scale.outputs[0], width_noise.inputs["Scale"])
    width_c = _math(group, "SUBTRACT", "Width Noise Center", -3100, -900, value_1=width_noise.outputs["Fac"], value_2=0.5)
    width_v = _math(group, "MULTIPLY", "Width Noise Amount", -2920, -900, width_c.outputs[0], I["Width Variation"])
    width_f = _math(group, "MULTIPLY_ADD", "Width Factor", -2740, -900, width_v.outputs[0])
    width_f.inputs[1].default_value = 2.0
    width_f.inputs[2].default_value = 1.0
    width_pos = _math(group, "MAXIMUM", "Width Factor Positive", -2560, -900, value_1=width_f.outputs[0], value_2=0.15)
    reach = _math(group, "MULTIPLY", "Lead Reach", -2380, -800, half.outputs[0], width_pos.outputs[0])
    reach_y = _math(group, "MULTIPLY", "Lead Reach V", -2200, -900, reach.outputs[0], I["Aspect Ratio"])
    reach_vec = _node(group, "ShaderNodeCombineXYZ", "Lead Reach UV", -2020, -820)
    links.new(reach.outputs[0], reach_vec.inputs["X"]); links.new(reach_y.outputs[0], reach_vec.inputs["Y"])

    # --- Posterized class of a colour: snap(sqrt(c) + 0.5 / L, 1 / L).
    inc = _math(group, "DIVIDE", "Level Step", -2380, -1200, value_1=1.0)
    levels_safe = _math(group, "MAXIMUM", "Levels Safe", -2560, -1200, value_1=I["Color Levels"], value_2=1.0)
    links.new(levels_safe.outputs[0], inc.inputs[1])
    half_inc = _math(group, "MULTIPLY", "Half Level Step", -2200, -1260, value_1=inc.outputs[0], value_2=0.5)
    inc_vec = _node(group, "ShaderNodeCombineXYZ", "Level Step Vector", -2020, -1200)
    half_vec = _node(group, "ShaderNodeCombineXYZ", "Half Step Vector", -2020, -1360)
    for axis in ("X", "Y", "Z"):
        links.new(inc.outputs[0], inc_vec.inputs[axis])
        links.new(half_inc.outputs[0], half_vec.inputs[axis])

    def classify(color_socket, label, x, y):
        root = _vector_math(group, "POWER", f"{label} Perceived", x, y, color_socket)
        root.inputs[1].default_value = (0.5, 0.5, 0.5)
        shifted = _vector_math(group, "ADD", f"{label} Round", x + 180, y, root.outputs[0], half_vec.outputs[0])
        snapped = _vector_math(group, "SNAP", f"{label} Class", x + 360, y, shifted.outputs[0], inc_vec.outputs[0])
        return snapped.outputs[0]

    def tap_image(uv_socket, label, x, y):
        image = _node(group, "ShaderNodeTexImage", f"{label} Sample", x, y)
        image["fbp_matrix_source_image_node"] = True
        try:
            # Linear keeps the colour borders, and so the lead, smooth.
            image.interpolation = "Linear"
            image.extension = "EXTEND"
        except (AttributeError, TypeError, ValueError):
            pass
        links.new(uv_socket, image.inputs["Vector"])
        return image

    _center_image, center_color, center_alpha = _matrix_source_sample(
        group, inp, base_uv.outputs[0], x=-1800, y=600, label="Glass Piece"
    )
    center_class = classify(center_color, "Piece", -1500, 600)

    no_image = _math(group, "SUBTRACT", "No Image", -1800, -1500, value_1=1.0, value_2=I["Use Image Sample"])

    # --- Neighbour rings: nearest ring (in half-widths) that sees another piece.
    nearest = None
    ring_factors = (0.5, 1.0, 1.5)
    tap = 0
    for ring, factor in enumerate(ring_factors):
        for direction in range(8):
            angle = (direction + 0.5 * ring) * math.pi / 4.0
            ox, oy = math.cos(angle) * factor, math.sin(angle) * factor
            x = -1600 + tap * 120
            y = -400 - (tap % 4) * 40
            offset = _vector_math(group, "MULTIPLY", f"Tap {tap} Offset", x, y - 200, reach_vec.outputs[0])
            offset.inputs[1].default_value = (ox, oy, 0.0)
            tap_uv = _vector_math(group, "ADD", f"Tap {tap} UV", x, y - 360, base_uv.outputs[0], offset.outputs[0])
            image = tap_image(tap_uv.outputs[0], f"Tap {tap}", x, y - 520)
            tap_class = classify(image.outputs["Color"], f"Tap {tap}", x, y - 800)
            diff = _vector_math(group, "DISTANCE", f"Tap {tap} Difference", x, y - 960, tap_class, center_class)
            same = _math(group, "LESS_THAN", f"Tap {tap} Same Piece", x, y - 1120, value_1=_output(diff, "Value", 1), value_2=0.01)
            same_gated = _math(group, "MAXIMUM", f"Tap {tap} Gated", x, y - 1280, same.outputs[0], no_image.outputs[0])
            candidate = _math(group, "MULTIPLY_ADD", f"Tap {tap} Border Distance", x, y - 1440, same_gated.outputs[0])
            candidate.inputs[1].default_value = 100.0
            candidate.inputs[2].default_value = factor
            if nearest is None:
                nearest = candidate.outputs[0]
            else:
                closer = _math(group, "MINIMUM", f"Tap {tap} Nearest Border", x, y - 1600, nearest, candidate.outputs[0])
                nearest = closer.outputs[0]
            tap += 1

    # Window frame: distance to the plane border in half-widths.
    ux_inv = _math(group, "SUBTRACT", "Frame Right", 1400, -1700, value_1=1.0, value_2=uv.outputs["X"])
    uy_inv = _math(group, "SUBTRACT", "Frame Top", 1400, -1860, value_1=1.0, value_2=uv.outputs["Y"])
    fx = _math(group, "MINIMUM", "Frame X", 1580, -1700, uv.outputs["X"], ux_inv.outputs[0])
    fy = _math(group, "MINIMUM", "Frame Y", 1580, -1860, uv.outputs["Y"], uy_inv.outputs[0])
    fy_phys = _math(group, "MULTIPLY", "Frame Y Physical", 1760, -1860, fy.outputs[0], inv_aspect.outputs[0])
    frame = _math(group, "MINIMUM", "Frame Distance", 1940, -1780, fx.outputs[0], fy_phys.outputs[0])
    safe_half = _math(group, "MAXIMUM", "Safe Half Width", 1940, -1960, value_1=half.outputs[0], value_2=0.00001)
    frame_units = _math(group, "DIVIDE", "Frame Half Widths", 2120, -1780, frame.outputs[0], safe_half.outputs[0])
    with_frame = _math(group, "MINIMUM", "Border With Frame", 2300, -1600, nearest, frame_units.outputs[0])
    border = _mix_float(group, "Border Distance", 2480, -1500)
    links.new(I["Window Frame"], border.inputs["Factor"])
    links.new(nearest, border.inputs[2]); links.new(with_frame.outputs[0], border.inputs[3])
    border_d = border.outputs[0]
    # No lead at all when Lead Width is zero.
    has_lead = _math(group, "GREATER_THAN", "Has Lead", 2300, -2000, value_1=I["Lead Width"], value_2=0.0)
    main_lead_raw = _smooth_band(group, border_d, 0.95, 1.1, "Main Lead", 2660, -1500, invert=True)
    main_lead = _math(group, "MULTIPLY", "Main Lead Mask", 2840, -1500, main_lead_raw, has_lead.outputs[0])
    main_profile = _math(group, "SUBTRACT", "Main Lead Profile", 2660, -1700, value_1=1.15, value_2=border_d)
    main_profile.use_clamp = True
    # The outer ring (1.5 half-widths) darkens the glass next to the lead.
    # Border distances are discrete, so the rim is kept gentle (half strength)
    # to avoid a hard grey band around thick leads.
    main_near_raw = _smooth_band(group, border_d, 1.1, 1.6, "Main Glass Rim", 2660, -1900)
    main_near = _math(group, "MULTIPLY_ADD", "Main Glass Rim Gentle", 2840, -1900, main_near_raw)
    main_near.inputs[1].default_value = 0.5
    main_near.inputs[2].default_value = 0.5

    # --- Islands: Voronoi cuts inside the pieces, thinner lead.
    pane = _vector_math(group, "SCALE", "Island Space", -3280, -1600, seeded.outputs[0])
    links.new(I["Pieces Across"], _input(pane, "Scale", 3))
    turb = _node(group, "ShaderNodeTexNoise", "Island Turbulence", -3100, -1700)
    turb.noise_dimensions = "3D"
    turb.inputs["Scale"].default_value = 0.6
    turb.inputs["Detail"].default_value = 1.0
    links.new(pane.outputs[0], turb.inputs["Vector"])
    turb_c = _vector_math(group, "SUBTRACT", "Island Turbulence Center", -2920, -1700, turb.outputs["Color"])
    turb_c.inputs[1].default_value = (0.5, 0.5, 0.5)
    turb_a = _vector_math(group, "SCALE", "Island Turbulence Amount", -2740, -1700, turb_c.outputs[0])
    links.new(I["Turbulence"], _input(turb_a, "Scale", 3))
    turb_flat = _vector_math(group, "MULTIPLY", "Island Turbulence Flat", -2560, -1700, turb_a.outputs[0])
    turb_flat.inputs[1].default_value = (1.0, 1.0, 0.0)
    island_space = _vector_math(group, "ADD", "Warped Island Space", -2380, -1600, pane.outputs[0], turb_flat.outputs[0])
    cells = _node(group, "ShaderNodeTexVoronoi", "Glass Islands", -2200, -1500)
    cells.voronoi_dimensions = "2D"
    cells.inputs["Scale"].default_value = 1.0
    links.new(island_space.outputs[0], cells.inputs["Vector"])
    links.new(I["Irregularity"], cells.inputs["Randomness"])
    cuts = _node(group, "ShaderNodeTexVoronoi", "Island Cuts", -2200, -1800)
    cuts.voronoi_dimensions = "2D"
    cuts.feature = "DISTANCE_TO_EDGE"
    cuts.inputs["Scale"].default_value = 1.0
    links.new(island_space.outputs[0], cuts.inputs["Vector"])
    links.new(I["Irregularity"], cuts.inputs["Randomness"])
    split_half = _math(group, "MULTIPLY", "Split Lead Half", 2300, -2300, value_1=I["Split Lead Width"], value_2=0.5)
    split_soft = _math(group, "MINIMUM", "Split Lead Softness", 2480, -2460, value_1=split_half.outputs[0], value_2=0.015)
    split_soft_safe = _math(group, "MAXIMUM", "Split Lead Safe Softness", 2660, -2460, value_1=split_soft.outputs[0], value_2=0.0001)
    split_in = _math(group, "SUBTRACT", "Split Lead Inner", 2840, -2300)
    split_out = _math(group, "ADD", "Split Lead Outer", 2840, -2460)
    for node in (split_in, split_out):
        links.new(split_half.outputs[0], node.inputs[0]); links.new(split_soft_safe.outputs[0], node.inputs[1])
    split_raw = _smooth_band(group, cuts.outputs["Distance"], split_in.outputs[0], split_out.outputs[0], "Split Lead", 3020, -2300, invert=True)
    split_lead = _math(group, "MULTIPLY", "Split Lead Mask", 3200, -2300, split_raw, I["Split Pieces"])
    split_profile_d = _math(group, "DIVIDE", "Split Lead Profile", 3020, -2500, cuts.outputs["Distance"])
    split_half_safe = _math(group, "MAXIMUM", "Split Half Safe", 2840, -2620, value_1=split_half.outputs[0], value_2=0.0001)
    links.new(split_half_safe.outputs[0], split_profile_d.inputs[1])
    split_profile = _math(group, "SUBTRACT", "Split Lead Round", 3200, -2500, value_1=1.0, value_2=split_profile_d.outputs[0])
    split_profile.use_clamp = True
    split_rim_end = _math(group, "ADD", "Split Rim End", 3020, -2700, value_1=split_half.outputs[0], value_2=0.12)
    split_near_raw = _smooth_band(group, cuts.outputs["Distance"], split_half.outputs[0], split_rim_end.outputs[0], "Split Glass Rim", 3200, -2700)
    split_near = _mix_float(group, "Split Rim Enabled", 3380, -2700)
    links.new(I["Split Pieces"], split_near.inputs["Factor"])
    split_near.inputs[2].default_value = 1.0
    links.new(split_near_raw, split_near.inputs[3])

    lead_mask = _math(group, "MAXIMUM", "Lead Mask", 3560, -1600, main_lead.outputs[0], split_lead.outputs[0])
    split_prof_on = _math(group, "MULTIPLY", "Split Profile On", 3380, -2500, split_profile.outputs[0], split_lead.outputs[0])
    profile = _math(group, "MAXIMUM", "Lead Profile", 3560, -1800, main_profile.outputs[0], split_prof_on.outputs[0])
    rim = _math(group, "MINIMUM", "Glass Rim", 3560, -2000, main_near.outputs[0], split_near.outputs[0])

    # --- Piece colour: posterized class, richer, optional palette.
    piece_color = _vector_math(group, "MULTIPLY", "Piece Color", -1000, 800, center_class, center_class)
    detail_mix = _mix_color(group, "Piece With Detail", -800, 800)
    links.new(I["Image Detail"], detail_mix.inputs["Factor"])
    links.new(piece_color.outputs[0], detail_mix.inputs[6])
    refr = _vector_math(group, "SCALE", "Refraction Offset", -1200, 1100, turb_c.outputs[0])
    links.new(I["Refraction"], _input(refr, "Scale", 3))
    refr_uv = _vector_math(group, "ADD", "Refracted UV", -1020, 1100, I["UV Vector"], refr.outputs[0])
    _detail_image, detail_color, _detail_alpha = _matrix_source_sample(
        group, inp, refr_uv.outputs[0], x=-1000, y=1300, label="Glass Detail"
    )
    links.new(detail_color, detail_mix.inputs[7])
    rich = _node(group, "ShaderNodeHueSaturation", "Glass Color Richness", -600, 800)
    rich.inputs["Hue"].default_value = 0.5
    rich.inputs["Value"].default_value = 1.0
    rich.inputs["Fac"].default_value = 1.0
    links.new(I["Color Richness"], rich.inputs["Saturation"])
    links.new(detail_mix.outputs[2], rich.inputs["Color"])

    def perceptual(socket, label, x, y):
        node = _vector_math(group, "POWER", label, x, y, socket)
        node.inputs[1].default_value = (0.5, 0.5, 0.5)
        return node.outputs[0]

    pane_seen = perceptual(rich.outputs["Color"], "Piece Perceived", -400, 1000)
    best_color = None
    best_dist = None
    for index in range(1, len(STAINED_GLASS_PALETTE) + 1):
        x = -400 + index * 200
        palette_seen = perceptual(I[f"Palette {index}"], f"Palette {index} Perceived", x, 1160)
        dist = _vector_math(group, "DISTANCE", f"Palette {index} Distance", x, 1300, pane_seen, palette_seen)
        dist_out = _output(dist, "Value", 1)
        if best_color is None:
            best_color, best_dist = I[f"Palette {index}"], dist_out
            continue
        closer = _math(group, "LESS_THAN", f"Palette {index} Closer", x, 1460, dist_out, best_dist)
        pick = _mix_color(group, f"Palette {index} Pick", x, 1620)
        links.new(closer.outputs[0], pick.inputs["Factor"])
        links.new(best_color, pick.inputs[6]); links.new(I[f"Palette {index}"], pick.inputs[7])
        near = _math(group, "MINIMUM", f"Palette {index} Nearest", x, 1780, dist_out, best_dist)
        best_color, best_dist = pick.outputs[2], near.outputs[0]
    palette_mix = _mix_color(group, "Palette Mix", 1100, 900)
    links.new(I["Palette Mix"], palette_mix.inputs["Factor"])
    links.new(rich.outputs["Color"], palette_mix.inputs[6]); links.new(best_color, palette_mix.inputs[7])
    glass_base = palette_mix.outputs[2]

    # --- Glass body.
    def centered_noise(vector, label, scale, detail, amount_socket, x, y, *, roughness=0.5):
        noise = _node(group, "ShaderNodeTexNoise", label, x, y)
        noise.noise_dimensions = "3D"
        noise.inputs["Scale"].default_value = scale
        noise.inputs["Detail"].default_value = detail
        noise.inputs["Roughness"].default_value = roughness
        links.new(vector, noise.inputs["Vector"])
        centre = _math(group, "SUBTRACT", f"{label} Center", x + 180, y, value_1=noise.outputs["Fac"], value_2=0.5)
        amount = _math(group, "MULTIPLY", f"{label} Amount", x + 360, y, centre.outputs[0], amount_socket)
        return amount.outputs[0]

    cloud = centered_noise(seeded.outputs[0], "Glass Thickness", 9.0, 6.0, I["Glass Texture"], 600, 300, roughness=0.6)
    streak_space = _vector_math(group, "MULTIPLY", "Streak Space", 600, 120, seeded.outputs[0])
    streak_space.inputs[1].default_value = (40.0, 4.0, 1.0)
    streak = centered_noise(streak_space.outputs[0], "Glass Streaks", 1.5, 2.0, I["Streaks"], 780, 120)

    # Per-piece variation: one random value per piece (class colour + island).
    piece_id = _vector_math(group, "ADD", "Piece ID", 600, -100, center_class)
    island_id = _vector_math(group, "SCALE", "Island ID", 420, -160, cells.outputs["Color"])
    links.new(I["Split Pieces"], _input(island_id, "Scale", 3))
    links.new(island_id.outputs[0], piece_id.inputs[1])
    piece_rand = _node(group, "ShaderNodeTexWhiteNoise", "Piece Random", 780, -100)
    piece_rand.noise_dimensions = "4D"
    links.new(piece_id.outputs[0], piece_rand.inputs["Vector"]); links.new(I["Seed"], piece_rand.inputs["W"])
    piece_c = _math(group, "SUBTRACT", "Piece Variation Center", 960, -100, value_1=piece_rand.outputs["Value"], value_2=0.5)
    piece_a = _math(group, "MULTIPLY", "Piece Variation Amount", 1140, -100, piece_c.outputs[0], I["Pane Variation"])

    # Bubbles: small round seeds trapped in the glass, bright rim.
    bubble_space = _vector_math(group, "SCALE", "Bubble Space", 600, -400, seeded.outputs[0])
    links.new(I["Bubble Scale"], _input(bubble_space, "Scale", 3))
    bubbles = _node(group, "ShaderNodeTexVoronoi", "Bubble Cells", 780, -400)
    bubbles.voronoi_dimensions = "2D"
    bubbles.inputs["Scale"].default_value = 1.0
    links.new(bubble_space.outputs[0], bubbles.inputs["Vector"])
    bubble_rand = _node(group, "ShaderNodeSeparateColor", "Bubble Random", 960, -400)
    links.new(bubbles.outputs["Color"], bubble_rand.inputs["Color"])
    bubble_on = _math(group, "LESS_THAN", "Bubble Present", 1140, -360, bubble_rand.outputs["Red"], I["Bubbles"])
    bubble_r = _math(group, "MULTIPLY_ADD", "Bubble Radius", 1140, -520, bubble_rand.outputs["Green"])
    bubble_r.inputs[1].default_value = 0.22
    bubble_r.inputs[2].default_value = 0.06
    bubble_rel = _math(group, "DIVIDE", "Bubble Relative", 1320, -440, bubbles.outputs["Distance"], bubble_r.outputs[0])
    bubble_ring = _node(group, "ShaderNodeMapRange", "Bubble Rim", 1500, -440)
    bubble_ring.interpolation_type = "SMOOTHSTEP"
    bubble_ring.clamp = True
    bubble_ring.inputs["From Min"].default_value = 0.65
    bubble_ring.inputs["From Max"].default_value = 1.0
    bubble_ring.inputs["To Min"].default_value = 0.15
    bubble_ring.inputs["To Max"].default_value = 1.0
    links.new(bubble_rel.outputs[0], bubble_ring.inputs["Value"])
    bubble_inside = _math(group, "LESS_THAN", "Bubble Inside", 1500, -620, value_1=bubble_rel.outputs[0], value_2=1.0)
    bubble_light = _math(group, "MULTIPLY", "Bubble Light", 1680, -480, bubble_ring.outputs["Result"], bubble_inside.outputs[0])
    bubble_amount = _math(group, "MULTIPLY", "Bubble Amount", 1860, -480, value_1=bubble_light.outputs[0], value_2=0.7)
    bubble_final = _math(group, "MULTIPLY", "Bubbles Visible", 2040, -440, bubble_amount.outputs[0], bubble_on.outputs[0])

    # Scratches: thin bright hairlines in two directions, only in patches.
    scratch_terms = []
    for index, angle in enumerate((0.55, -1.05)):
        rot = _node(group, "ShaderNodeVectorRotate", f"Scratch {index + 1} Direction", 600, -800 - index * 300)
        rot.rotation_type = "Z_AXIS"
        rot.inputs["Angle"].default_value = angle
        links.new(seeded.outputs[0], rot.inputs["Vector"])
        stretch = _vector_math(group, "MULTIPLY", f"Scratch {index + 1} Stretch", 780, -800 - index * 300, rot.outputs["Vector"])
        stretch.inputs[1].default_value = (2.0, 260.0, 1.0)
        lines = _node(group, "ShaderNodeTexNoise", f"Scratch {index + 1} Lines", 960, -800 - index * 300)
        lines.noise_dimensions = "3D"
        lines.inputs["Scale"].default_value = 1.0
        lines.inputs["Detail"].default_value = 0.0
        links.new(stretch.outputs[0], lines.inputs["Vector"])
        off = _math(group, "SUBTRACT", f"Scratch {index + 1} Offset", 1140, -800 - index * 300, value_1=lines.outputs["Fac"], value_2=0.5)
        absolute = _math(group, "ABSOLUTE", f"Scratch {index + 1} Distance", 1320, -800 - index * 300, off.outputs[0])
        line = _smooth_band(group, absolute.outputs[0], 0.0, 0.012, f"Scratch {index + 1} Line", 1500, -800 - index * 300, invert=True)
        patch = _node(group, "ShaderNodeTexNoise", f"Scratch {index + 1} Patches", 1140, -950 - index * 300)
        patch.noise_dimensions = "3D"
        patch.inputs["Scale"].default_value = 3.0 + index
        links.new(rot.outputs["Vector"], patch.inputs["Vector"])
        patch_mask = _smooth_band(group, patch.outputs["Fac"], 0.55, 0.7, f"Scratch {index + 1} Patch Mask", 1320, -950 - index * 300)
        term = _math(group, "MULTIPLY", f"Scratch {index + 1}", 1680, -850 - index * 300, line, patch_mask)
        scratch_terms.append(term.outputs[0])
    scratch_both = _math(group, "MAXIMUM", "Scratches Combined", 1860, -950, scratch_terms[0], scratch_terms[1])
    scratch = _math(group, "MULTIPLY", "Scratches Visible", 2040, -950, scratch_both.outputs[0], I["Scratches"])

    body_1 = _math(group, "ADD", "Glass Body A", 1500, 200, cloud, streak)
    body_2 = _math(group, "ADD", "Glass Body B", 1680, 100, body_1.outputs[0], piece_a.outputs[0])
    body_3 = _math(group, "ADD", "Glass Body C", 2220, 0, body_2.outputs[0], bubble_final.outputs[0])
    body = _math(group, "ADD", "Glass Body", 2400, 0, value_1=body_3.outputs[0], value_2=1.0)
    body_pos = _math(group, "MAXIMUM", "Glass Body Positive", 2580, 0, value_1=body.outputs[0], value_2=0.0)

    shade_floor = _math(group, "SUBTRACT", "Edge Shade Floor", 3740, -2100, value_1=1.0, value_2=I["Edge Darkening"])
    edge_shade = _mix_float(group, "Edge Darkening Mix", 3920, -2000)
    links.new(rim.outputs[0], edge_shade.inputs["Factor"])
    links.new(shade_floor.outputs[0], edge_shade.inputs[2])
    edge_shade.inputs[3].default_value = 1.0

    light_center = _node(group, "ShaderNodeCombineXYZ", "Light Center", 2400, -1100)
    links.new(I["Light Center X"], light_center.inputs["X"]); links.new(I["Light Center Y"], light_center.inputs["Y"])
    light_dist = _vector_math(group, "DISTANCE", "Light Distance", 2580, -1100, I["UV Vector"], light_center.outputs[0])
    light_fall = _math(group, "MULTIPLY", "Light Falloff Amount", 2760, -1100, _output(light_dist, "Value", 1), I["Light Falloff"])
    light_keep = _math(group, "SUBTRACT", "Light Reach", 2940, -1100, value_1=1.0, value_2=light_fall.outputs[0])
    light_pos = _math(group, "MAXIMUM", "Light Reach Positive", 3120, -1100, value_1=light_keep.outputs[0], value_2=0.05)
    light = _math(group, "MULTIPLY", "Backlight", 3300, -1100, light_pos.outputs[0], I["Light Strength"])

    gain_1 = _math(group, "MULTIPLY", "Glass Gain A", 4100, -300, body_pos.outputs[0], edge_shade.outputs[0])
    gain = _math(group, "MULTIPLY", "Glass Gain", 4280, -300, gain_1.outputs[0], light.outputs[0])
    lit_glass = _vector_math(group, "SCALE", "Lit Glass", 4460, 300, glass_base)
    links.new(gain.outputs[0], _input(lit_glass, "Scale", 3))
    # Scratches catch the light whatever the glass colour.
    scratch_light = _math(group, "MULTIPLY", "Scratch Light", 4460, 100, scratch.outputs[0], light.outputs[0])
    scratch_level = _math(group, "MULTIPLY", "Scratch Level", 4640, 100, value_1=scratch_light.outputs[0], value_2=0.35)
    scratch_vec = _node(group, "ShaderNodeCombineXYZ", "Scratch Color", 4820, 100)
    for axis in ("X", "Y", "Z"):
        links.new(scratch_level.outputs[0], scratch_vec.inputs[axis])
    scratched = _vector_math(group, "ADD", "Scratched Glass", 4820, 300, lit_glass.outputs[0], scratch_vec.outputs[0])

    # Lead colour with a rounded highlight.
    shine = _math(group, "POWER", "Lead Highlight Shape", 3740, -1800, value_1=profile.outputs[0], value_2=2.0)
    shine_amt = _math(group, "MULTIPLY", "Lead Highlight", 3920, -1800, shine.outputs[0], I["Lead Shine"])
    shine_lvl = _math(group, "MULTIPLY", "Lead Highlight Level", 4100, -1800, value_1=shine_amt.outputs[0], value_2=0.06)
    shine_vec = _node(group, "ShaderNodeCombineXYZ", "Lead Highlight Color", 4280, -1800)
    for axis in ("X", "Y", "Z"):
        links.new(shine_lvl.outputs[0], shine_vec.inputs[axis])
    lead_color = _vector_math(group, "ADD", "Lead Metal", 4460, -1700, I["Lead Color"], shine_vec.outputs[0])

    window = _mix_color(group, "Stained Glass Window", 5000, 200)
    links.new(lead_mask.outputs[0], window.inputs["Factor"])
    links.new(scratched.outputs[0], window.inputs[6]); links.new(lead_color.outputs[0], window.inputs[7])

    is_pieces = _math(group, "COMPARE", "Debug Pieces", 5000, -200, value_2=1.0)
    is_lead = _math(group, "COMPARE", "Debug Lead", 5000, -360, value_2=2.0)
    for compare in (is_pieces, is_lead):
        eps = _input(compare, "Epsilon", 2)
        if eps is not None:
            eps.default_value = 0.1
        links.new(I["Debug Mode"], compare.inputs[0])
    show_pieces = _mix_color(group, "Debug Piece View", 5200, 100)
    links.new(is_pieces.outputs[0], show_pieces.inputs["Factor"])
    links.new(window.outputs[2], show_pieces.inputs[6]); links.new(glass_base, show_pieces.inputs[7])
    lead_view = _node(group, "ShaderNodeCombineXYZ", "Lead Mask View", 5200, -360)
    for axis in ("X", "Y", "Z"):
        links.new(lead_mask.outputs[0], lead_view.inputs[axis])
    show_lead = _mix_color(group, "Debug Lead View", 5380, 0)
    links.new(is_lead.outputs[0], show_lead.inputs["Factor"])
    links.new(show_pieces.outputs[2], show_lead.inputs[6]); links.new(lead_view.outputs[0], show_lead.inputs[7])
    out.location = (5600, 0)
    links.new(show_lead.outputs[2], out.inputs["Color Out"])
    links.new(center_alpha, out.inputs["Alpha Out"])
    group["fbp_stained_glass_version"] = 2
    return group


def _create_ascii_matrix(name, asset_dir):
    """Create the raster Textellation shader.

    Preset rows are light-to-dense. Source luminance is therefore converted to
    glyph density before indexing the atlas: white selects the lightest glyph,
    black selects the densest one. Partial source alpha is composited over white
    for character selection, while output opacity remains binary except for the
    antialiased glyph edge itself.
    """
    atlas_image = _load_ascii_atlas(asset_dir)
    if atlas_image is None:
        raise RuntimeError("Textellation glyph atlas is missing or invalid")
    atlas_rows = max(1, len(ASCII_PRESETS))
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Cell Scale", "INPUT", "NodeSocketFloat", default=48.0, minimum=1.0, maximum=1000.0)
    _socket(group, "Aspect Ratio", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Contrast", "INPUT", "NodeSocketFloat", default=1.3, minimum=0.0, maximum=8.0)
    _socket(group, "Gamma", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.05, maximum=5.0)
    _socket(group, "Glyph Scale", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.25, maximum=2.5)
    _socket(group, "Glyph Width", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.25, maximum=2.5)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Use Source Color", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Foreground", "INPUT", "NodeSocketColor", default=(0.1, 1.0, 0.2, 1.0))
    _socket(group, "Background", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 1.0))
    _socket(group, "Transparent Background", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Variation", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Seed", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Charset Row", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=float(atlas_rows - 1))
    _socket(group, "Character Count", "INPUT", "NodeSocketFloat", default=float(ASCII_ATLAS_COLUMNS), minimum=2.0, maximum=float(ASCII_ATLAS_COLUMNS))
    _socket(group, "Edge Boost", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Dither", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    grid = _matrix_cell_coordinates(group, inp, x=-2400, y=-260)
    _source_image, source_color, source_alpha = _matrix_source_sample(
        group, inp, grid["center_uv"], x=-760, y=-120, label="Textellation"
    )

    alpha_low = _math(group, "MAXIMUM", "Textellation Alpha Minimum", -520, 520, value_1=source_alpha, value_2=0.0)
    alpha_high = _math(group, "MINIMUM", "Textellation Alpha Maximum", -340, 520, value_1=alpha_low.outputs[0], value_2=1.0)
    alpha_aware_color = _mix_rgb(group, "MIX", "Textellation Alpha Over White", -120, 520, fac=alpha_high.outputs[0], color_2=source_color)
    alpha_aware_color.inputs[1].default_value = (1.0, 1.0, 1.0, 1.0)

    base_luminance = _controlled_luminance(
        group, alpha_aware_color.outputs[0], inp.outputs["Contrast"], inp.outputs["Invert"], x=80, y=650
    )
    tone_luminance = _math(group, "POWER", "Textellation Gamma", 1180, 650, base_luminance, inp.outputs["Gamma"])

    # Sample one neighbouring cell in each axis. Alpha is composited over white
    # here too, so edges against transparency are interpreted as light rather
    # than as black RGB hidden under a low alpha value.
    center_sep = _node(group, "ShaderNodeSeparateXYZ", "Textellation Center UV", -360, 120)
    inv_columns = _math(group, "DIVIDE", "Textellation U Step", -160, 200, value_1=1.0, value_2=grid["columns"])
    inv_rows = _math(group, "DIVIDE", "Textellation V Step", -160, 40, value_1=1.0, value_2=grid["rows"])
    right_u = _math(group, "ADD", "Textellation Right U", 40, 200, center_sep.outputs["X"], inv_columns.outputs[0])
    upper_v = _math(group, "ADD", "Textellation Upper V", 40, 40, center_sep.outputs["Y"], inv_rows.outputs[0])
    right_uv = _node(group, "ShaderNodeCombineXYZ", "Textellation Right UV", 240, 170)
    upper_uv = _node(group, "ShaderNodeCombineXYZ", "Textellation Upper UV", 240, 10)
    links.new(grid["center_uv"], center_sep.inputs[0])
    links.new(right_u.outputs[0], right_uv.inputs["X"])
    links.new(center_sep.outputs["Y"], right_uv.inputs["Y"])
    links.new(center_sep.outputs["X"], upper_uv.inputs["X"])
    links.new(upper_v.outputs[0], upper_uv.inputs["Y"])

    def neighbor_sample(label, uv_socket, x, y):
        image = _node(group, "ShaderNodeTexImage", f"Textellation {label} Image", x, y)
        image["fbp_matrix_source_image_node"] = True
        image.interpolation = "Closest"
        image.extension = "EXTEND"
        color = _mix_rgb(group, "MIX", f"Textellation {label} Source", x + 210, y + 50, fac=inp.outputs["Use Image Sample"], color_1=inp.outputs["Color In"], color_2=image.outputs["Color"])
        fallback_weight = _math(group, "SUBTRACT", f"Textellation {label} Fallback Weight", x + 200, y - 100, value_1=1.0, value_2=inp.outputs["Use Image Sample"])
        image_alpha = _math(group, "MULTIPLY", f"Textellation {label} Image Alpha", x + 390, y - 80, image.outputs["Alpha"], inp.outputs["Use Image Sample"])
        fallback_alpha = _math(group, "MULTIPLY", f"Textellation {label} Fallback Alpha", x + 390, y - 190, inp.outputs["Alpha In"], fallback_weight.outputs[0])
        alpha = _math(group, "ADD", f"Textellation {label} Alpha", x + 570, y - 130, image_alpha.outputs[0], fallback_alpha.outputs[0])
        alpha_min = _math(group, "MAXIMUM", f"Textellation {label} Alpha Minimum", x + 750, y - 130, value_1=alpha.outputs[0], value_2=0.0)
        alpha_max = _math(group, "MINIMUM", f"Textellation {label} Alpha Maximum", x + 930, y - 130, value_1=alpha_min.outputs[0], value_2=1.0)
        over_white = _mix_rgb(group, "MIX", f"Textellation {label} Alpha Over White", x + 750, y + 50, fac=alpha_max.outputs[0], color_2=color.outputs[0])
        over_white.inputs[1].default_value = (1.0, 1.0, 1.0, 1.0)
        bw = _node(group, "ShaderNodeRGBToBW", f"Textellation {label} Luminance", x + 960, y + 50)
        links.new(uv_socket, image.inputs["Vector"])
        links.new(over_white.outputs[0], bw.inputs[0])
        return bw.outputs[0]

    right_luma = neighbor_sample("Right", right_uv.outputs[0], 420, 150)
    upper_luma = neighbor_sample("Upper", upper_uv.outputs[0], 420, -250)
    center_bw = _node(group, "ShaderNodeRGBToBW", "Textellation Center Raw Luminance", 1180, 430)
    diff_right = _math(group, "SUBTRACT", "Textellation Horizontal Difference", 1380, 230, center_bw.outputs[0], right_luma)
    abs_right = _math(group, "ABSOLUTE", "Textellation Horizontal Edge", 1560, 230, diff_right.outputs[0])
    diff_upper = _math(group, "SUBTRACT", "Textellation Vertical Difference", 1380, 60, center_bw.outputs[0], upper_luma)
    abs_upper = _math(group, "ABSOLUTE", "Textellation Vertical Edge", 1560, 60, diff_upper.outputs[0])
    edge_sum = _math(group, "ADD", "Textellation Edge Strength", 1740, 150, abs_right.outputs[0], abs_upper.outputs[0])
    edge_amount = _math(group, "MULTIPLY", "Textellation Edge Boost", 1920, 150, edge_sum.outputs[0], inp.outputs["Edge Boost"])
    source_density = _math(group, "SUBTRACT", "Textellation Source Density", 1920, 500, value_1=1.0, value_2=tone_luminance.outputs[0])
    boosted_density = _math(group, "ADD", "Textellation Boosted Density", 2100, 430, source_density.outputs[0], edge_amount.outputs[0])
    density_low = _math(group, "MAXIMUM", "Textellation Density Minimum", 2280, 430, value_1=boosted_density.outputs[0], value_2=0.0)
    density_high = _math(group, "MINIMUM", "Textellation Density Maximum", 2460, 430, value_1=density_low.outputs[0], value_2=1.0)
    links.new(alpha_aware_color.outputs[0], center_bw.inputs[0])

    random = _node(group, "ShaderNodeTexWhiteNoise", "Textellation Cell Variation", 1500, -610)
    random.noise_dimensions = "4D"
    random_center = _math(group, "SUBTRACT", "Textellation Center Variation", 1700, -610, value_1=random.outputs["Value"], value_2=0.5)
    random_full = _math(group, "MULTIPLY", "Textellation Full Variation", 1880, -610, value_1=random_center.outputs[0], value_2=2.0)
    variation_amount = _math(group, "MULTIPLY", "Textellation Variation Amount", 2060, -610, random_full.outputs[0], inp.outputs["Variation"])

    dither_seed = _math(group, "ADD", "Textellation Dither Seed", 1500, -780, value_1=inp.outputs["Seed"], value_2=509.0)
    dither_noise = _node(group, "ShaderNodeTexWhiteNoise", "Textellation Dither Pattern", 1700, -780)
    dither_noise.noise_dimensions = "4D"
    dither_center = _math(group, "SUBTRACT", "Textellation Center Dither", 1900, -780, value_1=dither_noise.outputs["Value"], value_2=0.5)
    dither_amount = _math(group, "MULTIPLY", "Textellation Dither Amount", 2080, -780, dither_center.outputs[0], inp.outputs["Dither"])
    dither_scaled = _math(group, "DIVIDE", "Textellation Dither Per Level", 2260, -780, dither_amount.outputs[0])
    dithered_density = _math(group, "ADD", "Textellation Dithered Density", 2640, 360, density_high.outputs[0], dither_scaled.outputs[0])
    dither_low = _math(group, "MAXIMUM", "Textellation Dither Minimum", 2820, 360, value_1=dithered_density.outputs[0], value_2=0.0)
    dither_high = _math(group, "MINIMUM", "Textellation Dither Maximum", 3000, 360, value_1=dither_low.outputs[0], value_2=1.0)

    count_minus = _math(group, "SUBTRACT", "Character Levels", 2460, 180, value_1=inp.outputs["Character Count"], value_2=1.0)
    safe_levels = _math(group, "MAXIMUM", "Safe Character Levels", 2640, 180, value_1=count_minus.outputs[0], value_2=1.0)
    variation_half_count = _math(group, "MULTIPLY", "Textellation Half Active Range", 2240, -610, value_1=count_minus.outputs[0], value_2=0.5)
    variation_cap = _math(group, "MINIMUM", "Textellation Variation Cap", 2420, -610, value_1=variation_half_count.outputs[0], value_2=4.0)
    variation_levels = _math(group, "MULTIPLY", "Textellation Variation Levels", 2600, -610, variation_amount.outputs[0], variation_cap.outputs[0])
    scaled_density = _math(group, "MULTIPLY", "Character Level Scale", 3180, 360, dither_high.outputs[0], count_minus.outputs[0])
    rounded = _math(group, "ROUND", "Character Level", 3360, 360, scaled_density.outputs[0])
    normalize = _math(group, "DIVIDE", "Character Level Normalize", 3540, 360, rounded.outputs[0], safe_levels.outputs[0])
    atlas_scale = _math(group, "MULTIPLY", "Atlas Character Index", 3720, 360, value_1=normalize.outputs[0], value_2=float(ASCII_ATLAS_COLUMNS - 1))
    with_variation = _math(group, "ADD", "Varied Character Index", 3900, 310, atlas_scale.outputs[0], variation_levels.outputs[0])
    clamp_low = _math(group, "MAXIMUM", "Character Clamp Low", 4080, 310, value_1=with_variation.outputs[0], value_2=0.0)
    clamp_high = _math(group, "MINIMUM", "Character Clamp High", 4260, 310, value_1=clamp_low.outputs[0], value_2=float(ASCII_ATLAS_COLUMNS - 1))
    index_round = _math(group, "ROUND", "Final Character Index", 4440, 310, clamp_high.outputs[0])
    index_debug = _math(group, "DIVIDE", "Normalized Character Index", 4620, 250, value_1=index_round.outputs[0], value_2=float(max(1, ASCII_ATLAS_COLUMNS - 1)))

    links.new(grid["cell_id"], random.inputs["Vector"])
    links.new(inp.outputs["Seed"], random.inputs["W"])
    links.new(grid["cell_id"], dither_noise.inputs["Vector"])
    links.new(dither_seed.outputs[0], dither_noise.inputs["W"])
    links.new(safe_levels.outputs[0], dither_scaled.inputs[1])

    local_sep = _node(group, "ShaderNodeSeparateXYZ", "Textellation Local Coordinates", 4480, 20)
    local_x_center = _math(group, "SUBTRACT", "Textellation Glyph X Center", 4660, -220, value_1=local_sep.outputs["X"], value_2=0.5)
    local_x_width = _math(group, "DIVIDE", "Textellation Glyph Width", 4840, -220, local_x_center.outputs[0], inp.outputs["Glyph Width"])
    local_x_scale = _math(group, "DIVIDE", "Textellation Glyph X Scale", 5020, -220, local_x_width.outputs[0], inp.outputs["Glyph Scale"])
    local_x_final = _math(group, "ADD", "Textellation Glyph X", 5200, -220, value_1=local_x_scale.outputs[0], value_2=0.5)
    local_y_center = _math(group, "SUBTRACT", "Textellation Glyph Y Center", 4660, -380, value_1=local_sep.outputs["Y"], value_2=0.5)
    local_y_scale = _math(group, "DIVIDE", "Textellation Glyph Y Scale", 4840, -380, local_y_center.outputs[0], inp.outputs["Glyph Scale"])
    local_y_final = _math(group, "ADD", "Textellation Glyph Y", 5020, -380, value_1=local_y_scale.outputs[0], value_2=0.5)
    atlas_x_add = _math(group, "ADD", "Atlas X Cell", 4660, 150, index_round.outputs[0], local_x_final.outputs[0])
    atlas_x = _math(group, "DIVIDE", "Atlas X", 4840, 150, value_1=atlas_x_add.outputs[0], value_2=float(ASCII_ATLAS_COLUMNS))
    row_flip = _math(group, "SUBTRACT", "Atlas Row Flip", 4480, -70, value_1=float(atlas_rows - 1), value_2=inp.outputs["Charset Row"])
    atlas_y_add = _math(group, "ADD", "Atlas Y Cell", 4660, -70, row_flip.outputs[0], local_y_final.outputs[0])
    atlas_y = _math(group, "DIVIDE", "Atlas Y", 4840, -70, value_1=atlas_y_add.outputs[0], value_2=float(atlas_rows))
    atlas_vector = _node(group, "ShaderNodeCombineXYZ", "Atlas UV", 5020, 70)
    atlas = _node(group, "ShaderNodeTexImage", "Textellation Glyph Atlas", 5200, 70)
    atlas["fbp_ascii_atlas_node"] = True
    atlas.interpolation = "Closest"
    atlas.extension = "CLIP"
    atlas.image = atlas_image
    links.new(grid["local_uv"], local_sep.inputs[0])
    links.new(atlas_x.outputs[0], atlas_vector.inputs["X"])
    links.new(atlas_y.outputs[0], atlas_vector.inputs["Y"])
    links.new(atlas_vector.outputs[0], atlas.inputs["Vector"])

    foreground = _mix_rgb(group, "MIX", "Textellation Foreground", 5200, 430, fac=inp.outputs["Use Source Color"], color_1=inp.outputs["Foreground"], color_2=source_color)
    final = _mix_rgb(group, "MIX", "Textellation Output", 5440, 330, fac=atlas.outputs["Alpha"], color_1=inp.outputs["Background"], color_2=foreground.outputs[0])
    source_visible = _math(group, "GREATER_THAN", "Textellation Visible Source", 5200, -140, value_1=source_alpha, value_2=0.0)
    glyph_visible = _math(group, "MULTIPLY", "Textellation Visible Glyph", 5440, 20, atlas.outputs["Alpha"], source_visible.outputs[0])
    final_alpha = _mix_rgb(group, "MIX", "Textellation Final Alpha", 5620, -50, fac=inp.outputs["Transparent Background"], color_1=source_visible.outputs[0], color_2=glyph_visible.outputs[0])
    # Font color deliberately uses the original straight source RGB. Alpha only
    # affects luminance selection and visibility, never darkens the glyph color.
    debug_color = _debug_color(
        group,
        final.outputs[0],
        tone_luminance.outputs[0],
        index_debug.outputs[0],
        inp.outputs["Debug Mode"],
        x=5620,
        y=430,
        prefix="Textellation",
    )
    links.new(debug_color, out.inputs["Color Out"])
    # False = opaque cell background, True = only the glyph. Both branches use
    # a binary source-presence mask; partial alpha is not emitted as opacity.
    debug_active = _math(group, "GREATER_THAN", "Textellation Debug Active", 5800, -180, value_1=inp.outputs["Debug Mode"], value_2=0.5)
    debug_alpha = _mix_rgb(group, "MIX", "Textellation Debug Alpha", 5980, -50, fac=debug_active.outputs[0], color_1=final_alpha.outputs[0])
    debug_alpha.inputs[2].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(debug_alpha.outputs[0], out.inputs["Alpha Out"])
    return group


def _create_terminal_ascii(name, asset_dir):
    """Create terminal-style fill and directional-edge ASCII for FBP planes.

    The 8x8 glyph atlases originate from Blender-Image-To-ASCII by J. M Areeb
    Uzair (MIT). The compositor concept is adapted here to an image-aware shader
    group so it works directly on static and animated Frame By Plane materials.
    """
    fill_image, edge_image = _load_terminal_ascii_assets(asset_dir)
    if fill_image is None or edge_image is None:
        raise RuntimeError("Ascii fill or edge glyph atlas is missing or invalid")

    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Image Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Cell Scale", "INPUT", "NodeSocketFloat", default=64.0, minimum=1.0, maximum=1000.0)
    _socket(group, "Aspect Ratio", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Contrast", "INPUT", "NodeSocketFloat", default=1.25, minimum=0.0, maximum=8.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Fill Strength", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=4.0)
    _socket(group, "Fill Threshold", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=0.95)
    _socket(group, "Use Edges", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Edge Strength", "INPUT", "NodeSocketFloat", default=4.0, minimum=0.0, maximum=32.0)
    _socket(group, "Edge Threshold", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=1.0)
    _socket(group, "Edge Mix", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Use Source Color", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Foreground", "INPUT", "NodeSocketColor", default=(0.42, 1.0, 0.42, 1.0))
    _socket(group, "Background", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 1.0))
    _socket(group, "Transparent Background", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Seed", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Debug Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    grid = _matrix_cell_coordinates(group, inp, x=-2500, y=-260)
    _center_image, center_color, center_alpha = _matrix_source_sample(
        group, inp, grid["center_uv"], x=-850, y=-120, label="Ascii"
    )

    alpha_low = _math(group, "MAXIMUM", "Ascii Alpha Minimum", -610, 560, value_1=center_alpha, value_2=0.0)
    alpha_high = _math(group, "MINIMUM", "Ascii Alpha Maximum", -430, 560, value_1=alpha_low.outputs[0], value_2=1.0)
    over_white = _mix_rgb(group, "MIX", "Ascii Alpha Over White", -230, 560, fac=alpha_high.outputs[0], color_2=center_color)
    over_white.inputs[1].default_value = (1.0, 1.0, 1.0, 1.0)

    luminance = _controlled_luminance(
        group, over_white.outputs[0], inp.outputs["Contrast"], inp.outputs["Invert"], x=0, y=680
    )
    density = _math(group, "SUBTRACT", "Ascii Fill Density", 1540, 680, value_1=1.0, value_2=luminance)
    thresholded = _math(group, "SUBTRACT", "Ascii Fill Threshold", 1720, 680, density.outputs[0], inp.outputs["Fill Threshold"])
    threshold_room = _math(group, "SUBTRACT", "Ascii Fill Threshold Range", 1720, 530, value_1=1.0, value_2=inp.outputs["Fill Threshold"])
    safe_room = _math(group, "MAXIMUM", "Ascii Safe Fill Range", 1900, 530, value_1=threshold_room.outputs[0], value_2=0.001)
    normalized_fill = _math(group, "DIVIDE", "Ascii Normalized Fill", 1900, 680, thresholded.outputs[0], safe_room.outputs[0])
    fill_scaled = _math(group, "MULTIPLY", "Ascii Fill Strength", 2080, 680, normalized_fill.outputs[0], inp.outputs["Fill Strength"])
    fill_low = _math(group, "MAXIMUM", "Ascii Fill Minimum", 2260, 680, value_1=fill_scaled.outputs[0], value_2=0.0)
    fill_high = _math(group, "MINIMUM", "Ascii Fill Maximum", 2440, 680, value_1=fill_low.outputs[0], value_2=1.0)
    fill_index_scale = _math(group, "MULTIPLY", "Ascii Fill Index Scale", 2620, 680, value_1=fill_high.outputs[0], value_2=float(TERMINAL_ASCII_FILL_COLUMNS - 1))
    fill_index = _math(group, "ROUND", "Ascii Fill Index", 2800, 680, fill_index_scale.outputs[0])

    # Evolution is dormant at Seed 0, preserving the original 5.3.0 look.
    # A non-zero manual or generated seed selects a deterministic neighboring
    # glyph per cell. The stepped Evolution system updates only this socket.
    seed_abs = _math(group, "ABSOLUTE", "Ascii Seed Absolute", 2600, 930, inp.outputs["Seed"])
    seed_active = _math(group, "GREATER_THAN", "Ascii Seed Active", 2780, 930, value_1=seed_abs.outputs[0], value_2=0.0001)
    fill_seed_noise = _node(group, "ShaderNodeTexWhiteNoise", "Ascii Evolution Noise", 2780, 1090)
    fill_seed_noise.noise_dimensions = "4D"
    fill_seed_center = _math(group, "SUBTRACT", "Ascii Evolution Center", 2980, 1090, value_1=fill_seed_noise.outputs["Value"], value_2=0.5)
    fill_seed_range = _math(group, "MULTIPLY", "Ascii Evolution Range", 3160, 1090, value_1=fill_seed_center.outputs[0], value_2=2.0)
    fill_seed_step = _math(group, "ROUND", "Ascii Evolution Glyph Step", 3340, 1090, fill_seed_range.outputs[0])
    fill_seed_enabled = _math(group, "MULTIPLY", "Ascii Evolution Enabled", 3520, 1090, fill_seed_step.outputs[0], seed_active.outputs[0])
    fill_index_varied = _math(group, "ADD", "Ascii Evolved Fill Index", 2980, 680, fill_index.outputs[0], fill_seed_enabled.outputs[0])
    fill_index_low = _math(group, "MAXIMUM", "Ascii Evolved Fill Minimum", 3160, 680, value_1=fill_index_varied.outputs[0], value_2=0.0)
    fill_index_high = _math(group, "MINIMUM", "Ascii Evolved Fill Maximum", 3340, 680, value_1=fill_index_low.outputs[0], value_2=float(TERMINAL_ASCII_FILL_COLUMNS - 1))
    fill_index_final = _math(group, "ROUND", "Ascii Final Fill Index", 3520, 680, fill_index_high.outputs[0])

    links.new(grid["cell_id"], fill_seed_noise.inputs["Vector"])
    links.new(inp.outputs["Seed"], fill_seed_noise.inputs["W"])


    center_sep = _node(group, "ShaderNodeSeparateXYZ", "Ascii Center UV", -380, 170)
    inv_columns = _math(group, "DIVIDE", "Ascii U Step", -180, 250, value_1=1.0, value_2=grid["columns"])
    inv_rows = _math(group, "DIVIDE", "Ascii V Step", -180, 90, value_1=1.0, value_2=grid["rows"])
    right_u = _math(group, "ADD", "Ascii Right U", 20, 250, center_sep.outputs["X"], inv_columns.outputs[0])
    upper_v = _math(group, "ADD", "Ascii Upper V", 20, 90, center_sep.outputs["Y"], inv_rows.outputs[0])
    right_uv = _node(group, "ShaderNodeCombineXYZ", "Ascii Right UV", 220, 220)
    upper_uv = _node(group, "ShaderNodeCombineXYZ", "Ascii Upper UV", 220, 60)
    links.new(grid["center_uv"], center_sep.inputs[0])
    links.new(right_u.outputs[0], right_uv.inputs["X"])
    links.new(center_sep.outputs["Y"], right_uv.inputs["Y"])
    links.new(center_sep.outputs["X"], upper_uv.inputs["X"])
    links.new(upper_v.outputs[0], upper_uv.inputs["Y"])

    def neighbor_luminance(label, uv_socket, x, y):
        image = _node(group, "ShaderNodeTexImage", f"Ascii {label} Image", x, y)
        image["fbp_matrix_source_image_node"] = True
        image.interpolation = "Closest"
        image.extension = "EXTEND"
        color = _mix_rgb(group, "MIX", f"Ascii {label} Source", x + 210, y + 50, fac=inp.outputs["Use Image Sample"], color_1=inp.outputs["Color In"], color_2=image.outputs["Color"])
        fallback_weight = _math(group, "SUBTRACT", f"Ascii {label} Fallback Weight", x + 200, y - 100, value_1=1.0, value_2=inp.outputs["Use Image Sample"])
        image_alpha = _math(group, "MULTIPLY", f"Ascii {label} Image Alpha", x + 390, y - 80, image.outputs["Alpha"], inp.outputs["Use Image Sample"])
        fallback_alpha = _math(group, "MULTIPLY", f"Ascii {label} Fallback Alpha", x + 390, y - 190, inp.outputs["Alpha In"], fallback_weight.outputs[0])
        alpha = _math(group, "ADD", f"Ascii {label} Alpha", x + 570, y - 130, image_alpha.outputs[0], fallback_alpha.outputs[0])
        alpha_min = _math(group, "MAXIMUM", f"Ascii {label} Alpha Min", x + 750, y - 130, value_1=alpha.outputs[0], value_2=0.0)
        alpha_max = _math(group, "MINIMUM", f"Ascii {label} Alpha Max", x + 930, y - 130, value_1=alpha_min.outputs[0], value_2=1.0)
        white = _mix_rgb(group, "MIX", f"Ascii {label} Over White", x + 750, y + 50, fac=alpha_max.outputs[0], color_2=color.outputs[0])
        white.inputs[1].default_value = (1.0, 1.0, 1.0, 1.0)
        bw = _node(group, "ShaderNodeRGBToBW", f"Ascii {label} Luminance", x + 960, y + 50)
        links.new(uv_socket, image.inputs["Vector"])
        links.new(white.outputs[0], bw.inputs[0])
        return bw.outputs[0]

    right_luma = neighbor_luminance("Right", right_uv.outputs[0], 410, 170)
    upper_luma = neighbor_luminance("Upper", upper_uv.outputs[0], 410, -250)
    center_bw = _node(group, "ShaderNodeRGBToBW", "Ascii Center Raw Luminance", 1190, 400)
    dx = _math(group, "SUBTRACT", "Ascii Horizontal Gradient", 1390, 260, center_bw.outputs[0], right_luma)
    dy = _math(group, "SUBTRACT", "Ascii Vertical Gradient", 1390, 80, center_bw.outputs[0], upper_luma)
    abs_dx = _math(group, "ABSOLUTE", "Ascii Abs Horizontal", 1570, 260, dx.outputs[0])
    abs_dy = _math(group, "ABSOLUTE", "Ascii Abs Vertical", 1570, 80, dy.outputs[0])
    edge_sum = _math(group, "ADD", "Ascii Edge Magnitude", 1750, 170, abs_dx.outputs[0], abs_dy.outputs[0])
    edge_scaled = _math(group, "MULTIPLY", "Ascii Edge Strength", 1930, 170, edge_sum.outputs[0], inp.outputs["Edge Strength"])
    edge_present = _math(group, "GREATER_THAN", "Ascii Edge Threshold", 2110, 170, edge_scaled.outputs[0], inp.outputs["Edge Threshold"])
    edge_enabled = _math(group, "MULTIPLY", "Ascii Edge Enabled", 2290, 170, edge_present.outputs[0], inp.outputs["Use Edges"])
    edge_mix = _math(group, "MULTIPLY", "Ascii Edge Mix", 2470, 170, edge_enabled.outputs[0], inp.outputs["Edge Mix"])
    links.new(over_white.outputs[0], center_bw.inputs[0])

    max_grad = _math(group, "MAXIMUM", "Ascii Max Gradient", 1750, -60, abs_dx.outputs[0], abs_dy.outputs[0])
    min_grad = _math(group, "MINIMUM", "Ascii Min Gradient", 1750, -210, abs_dx.outputs[0], abs_dy.outputs[0])
    safe_max = _math(group, "MAXIMUM", "Ascii Safe Max Gradient", 1930, -60, value_1=max_grad.outputs[0], value_2=0.00001)
    diagonal_ratio = _math(group, "DIVIDE", "Ascii Diagonal Ratio", 2110, -110, min_grad.outputs[0], safe_max.outputs[0])
    diagonal = _math(group, "GREATER_THAN", "Ascii Is Diagonal", 2290, -110, value_1=diagonal_ratio.outputs[0], value_2=0.45)
    vertical = _math(group, "GREATER_THAN", "Ascii Vertical Edge", 1930, -260, abs_dx.outputs[0], abs_dy.outputs[0])
    axis_index = _math(group, "MULTIPLY", "Ascii Axis Glyph Index", 2110, -260, value_1=vertical.outputs[0], value_2=2.0)
    gradient_product = _math(group, "MULTIPLY", "Ascii Gradient Sign", 1930, -410, dx.outputs[0], dy.outputs[0])
    positive_diagonal = _math(group, "GREATER_THAN", "Ascii Positive Diagonal", 2110, -410, value_1=gradient_product.outputs[0], value_2=0.0)
    diagonal_double = _math(group, "MULTIPLY", "Ascii Diagonal Double", 2290, -410, value_1=positive_diagonal.outputs[0], value_2=2.0)
    diagonal_index = _math(group, "ADD", "Ascii Diagonal Glyph Index", 2470, -410, value_1=diagonal_double.outputs[0], value_2=1.0)
    non_diagonal = _math(group, "SUBTRACT", "Ascii Non Diagonal", 2470, -110, value_1=1.0, value_2=diagonal.outputs[0])
    axis_part = _math(group, "MULTIPLY", "Ascii Axis Glyph Part", 2650, -260, axis_index.outputs[0], non_diagonal.outputs[0])
    diagonal_part = _math(group, "MULTIPLY", "Ascii Diagonal Glyph Part", 2650, -410, diagonal_index.outputs[0], diagonal.outputs[0])
    edge_index = _math(group, "ADD", "Ascii Edge Glyph Index", 2830, -330, axis_part.outputs[0], diagonal_part.outputs[0])

    local_sep = _node(group, "ShaderNodeSeparateXYZ", "Ascii Local Coordinates", 3000, 400)
    fill_x_add = _math(group, "ADD", "Ascii Fill X Cell", 3180, 620, fill_index_final.outputs[0], local_sep.outputs["X"])
    fill_x = _math(group, "DIVIDE", "Ascii Fill Atlas X", 3360, 620, value_1=fill_x_add.outputs[0], value_2=float(TERMINAL_ASCII_FILL_COLUMNS))
    fill_vector = _node(group, "ShaderNodeCombineXYZ", "Ascii Fill UV", 3540, 570)
    fill_atlas = _node(group, "ShaderNodeTexImage", "Ascii Fill Atlas", 3720, 570)
    fill_atlas["fbp_terminal_ascii_fill_node"] = True
    fill_atlas.interpolation = "Closest"
    fill_atlas.extension = "CLIP"
    fill_atlas.image = fill_image
    fill_bw = _node(group, "ShaderNodeRGBToBW", "Ascii Fill Glyph Mask", 3920, 570)
    fill_binary = _math(group, "GREATER_THAN", "Ascii Crisp Fill Glyph", 4100, 570, value_1=fill_bw.outputs[0], value_2=0.15)

    edge_x_add = _math(group, "ADD", "Ascii Edge X Cell", 3180, 260, edge_index.outputs[0], local_sep.outputs["X"])
    edge_x = _math(group, "DIVIDE", "Ascii Edge Atlas X", 3360, 260, value_1=edge_x_add.outputs[0], value_2=float(TERMINAL_ASCII_EDGE_COLUMNS))
    edge_vector = _node(group, "ShaderNodeCombineXYZ", "Ascii Edge UV", 3540, 210)
    edge_atlas = _node(group, "ShaderNodeTexImage", "Ascii Edge Atlas", 3720, 210)
    edge_atlas["fbp_terminal_ascii_edge_node"] = True
    edge_atlas.interpolation = "Closest"
    edge_atlas.extension = "CLIP"
    edge_atlas.image = edge_image
    edge_bw = _node(group, "ShaderNodeRGBToBW", "Ascii Edge Glyph Mask", 3920, 210)
    edge_binary = _math(group, "GREATER_THAN", "Ascii Crisp Edge Glyph", 4100, 210, value_1=edge_bw.outputs[0], value_2=0.15)

    links.new(grid["local_uv"], local_sep.inputs[0])
    links.new(fill_x.outputs[0], fill_vector.inputs["X"])
    links.new(local_sep.outputs["Y"], fill_vector.inputs["Y"])
    links.new(fill_vector.outputs[0], fill_atlas.inputs["Vector"])
    links.new(fill_atlas.outputs["Color"], fill_bw.inputs[0])

    links.new(edge_x.outputs[0], edge_vector.inputs["X"])
    links.new(local_sep.outputs["Y"], edge_vector.inputs["Y"])
    links.new(edge_vector.outputs[0], edge_atlas.inputs["Vector"])
    links.new(edge_atlas.outputs["Color"], edge_bw.inputs[0])

    inverse_edge_mix = _math(group, "SUBTRACT", "Ascii Fill Mix Weight", 4280, 420, value_1=1.0, value_2=edge_mix.outputs[0])
    fill_part = _math(group, "MULTIPLY", "Ascii Fill Glyph Part", 4460, 510, fill_binary.outputs[0], inverse_edge_mix.outputs[0])
    edge_part = _math(group, "MULTIPLY", "Ascii Edge Glyph Part", 4460, 310, edge_binary.outputs[0], edge_mix.outputs[0])
    glyph_mask = _math(group, "ADD", "Ascii Glyph Mask", 4640, 410, fill_part.outputs[0], edge_part.outputs[0])

    foreground = _mix_rgb(group, "MIX", "Ascii Foreground", 4820, 610, fac=inp.outputs["Use Source Color"], color_1=inp.outputs["Foreground"], color_2=center_color)
    final = _mix_rgb(group, "MIX", "Ascii Output", 5040, 500, fac=glyph_mask.outputs[0], color_1=inp.outputs["Background"], color_2=foreground.outputs[0])

    debug_color = _debug_color(
        group, final.outputs[0], luminance, edge_mix.outputs[0], inp.outputs["Debug Mode"],
        x=5260, y=500, prefix="Ascii"
    )
    links.new(debug_color, out.inputs["Color Out"])

    opaque_weight = _math(group, "SUBTRACT", "Ascii Opaque Background Weight", 4820, 90, value_1=1.0, value_2=inp.outputs["Transparent Background"])
    background_alpha = _math(group, "MULTIPLY", "Ascii Background Alpha", 5000, 40, center_alpha, opaque_weight.outputs[0])
    glyph_alpha = _math(group, "MULTIPLY", "Ascii Glyph Source Alpha", 5000, -100, glyph_mask.outputs[0], center_alpha)
    transparent_alpha = _math(group, "MULTIPLY", "Ascii Transparent Glyph Alpha", 5180, -100, glyph_alpha.outputs[0], inp.outputs["Transparent Background"])
    final_alpha = _math(group, "ADD", "Ascii Final Alpha", 5360, -30, background_alpha.outputs[0], transparent_alpha.outputs[0])

    debug_active = _math(group, "GREATER_THAN", "Ascii Debug Active", 5540, -100, value_1=inp.outputs["Debug Mode"], value_2=0.5)
    debug_alpha = _mix_rgb(group, "MIX", "Ascii Debug Alpha", 5720, -30, fac=debug_active.outputs[0], color_1=final_alpha.outputs[0])
    debug_alpha.inputs[2].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(debug_alpha.outputs[0], out.inputs["Alpha Out"])
    return group


def _create_oil_paint(name):
    """Anisotropic Kuwahara: four elongated sectors, the calmest one wins.

    The kernel turns along the local edge (Sobel gradient) and stretches with
    edge strength, so strokes follow contours. Sector means are alpha-weighted
    so transparent pixels never darken the paint, and the sector blend uses
    exp(-Sharpness·(σ − σmin)) to stay smooth instead of a hard argmin.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (
        ("Color In", "NodeSocketColor", (.5, .5, .5, 1), None, None),
        ("UV Vector", "NodeSocketVector", None, None, None),
        ("Radius", "NodeSocketFloat", 6, 0, 64),
        ("Sharpness", "NodeSocketFloat", 8, 0, 32),
        ("Anisotropy", "NodeSocketFloat", 1, 0, 4),
        ("Factor", "NodeSocketFloat", 1, 0, 1),
        ("Texel X", "NodeSocketFloat", .001, 0, 1),
        ("Texel Y", "NodeSocketFloat", .001, 0, 1),
    ):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links
    g = _Graph(group, "Oil Paint", x=1300, y=1600, rows=30)
    radius = inp.outputs["Radius"]
    uv = inp.outputs["UV Vector"]

    # Edge direction and strength measured at half the brush radius.
    sobel_radius = g.math("MAXIMUM", g.math("MULTIPLY", radius, 0.5), 1.0, label="Sobel Radius")
    gx, gy = _sobel_gradient(group, inp, sobel_radius, "Oil Paint Edge", -1500, 1600)
    tangent = g.vector("NORMALIZE", g.combine(g.math("SUBTRACT", 0.00001, gy), gx), label="Edge Tangent")
    tx, ty = g.separate(tangent, label="Tangent")
    normal = g.combine(g.math("MULTIPLY", ty, -1.0), tx, label="Edge Normal")
    magnitude = g.math("SQRT", g.math("ADD", g.math("MULTIPLY", gx, gx), g.math("MULTIPLY", gy, gy)), label="Edge Magnitude")
    strength = g.clamp01(g.math("MULTIPLY", magnitude, 4.0), label="Edge Strength")
    stretch = g.math("ADD", g.math("MULTIPLY", strength, inp.outputs["Anisotropy"]), 1.0, label="Stretch")
    root = g.math("SQRT", stretch, label="Stretch Root")
    along = g.math("MULTIPLY", radius, root, label="Along Radius")
    across = g.math("DIVIDE", radius, root, label="Across Radius")
    axis_u = g.texel_offset(inp, g.vector("SCALE", tangent, scale=along), label="Axis Along")
    axis_v = g.texel_offset(inp, g.vector("SCALE", normal, scale=across), label="Axis Across")
    # The repeated per-sector math lives in two small shared helper groups.
    # Only the image samples stay in this graph (the runtime points them at the
    # layer image), which keeps first use fast; see _internal_helper_group.
    sector_uvs = _internal_helper_group("FBP_SH_Oil_Paint_Sector_UVs_810", _build_oil_paint_sector_uvs)
    sector_stats = _internal_helper_group("FBP_SH_Oil_Paint_Sector_Stats_810", _build_oil_paint_sector_stats)
    axes_u = {1: axis_u, -1: g.vector("SCALE", axis_u, scale=-1.0, label="Axis Along Reversed")}
    axes_v = {1: axis_v, -1: g.vector("SCALE", axis_v, scale=-1.0, label="Axis Across Reversed")}
    center_color, center_alpha = g.sample(uv, label="Center")
    sectors = []
    for index, (su, sv) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        x, y = g._place()
        uvs = _node(group, "ShaderNodeGroup", f"Oil Paint Sector {index} UVs", x, y)
        uvs.node_tree = sector_uvs
        links.new(uv, uvs.inputs["UV"])
        links.new(axes_u[su], uvs.inputs["Along"])
        links.new(axes_v[sv], uvs.inputs["Across"])
        x, y = g._place()
        stats = _node(group, "ShaderNodeGroup", f"Oil Paint Sector {index} Stats", x, y)
        stats.node_tree = sector_stats
        links.new(center_color, stats.inputs["Color 0"])
        links.new(center_alpha, stats.inputs["Alpha 0"])
        for term in range(1, 10):
            # Brush axes turn from pixel to pixel: see _blur_sample.
            color, alpha = g.sample(uvs.outputs[f"UV {term}"], label="Sector", interpolation="Closest")
            links.new(color, stats.inputs[f"Color {term}"])
            links.new(alpha, stats.inputs[f"Alpha {term}"])
        sectors.append((stats.outputs["Mean"], stats.outputs["Deviation"]))

    lowest = g.total([sector[1] for sector in sectors], operation="MINIMUM")
    weight_scale = g.math("MULTIPLY", inp.outputs["Sharpness"], -16.0, label="Weight Scale")
    weights = [
        g.math("EXPONENT", g.math("MULTIPLY", g.math("SUBTRACT", deviation, lowest), weight_scale), label="Sector Weight")
        for _mean, deviation in sectors
    ]
    blended = g.total([g.vector("SCALE", mean, scale=weight) for (mean, _d), weight in zip(sectors, weights)], vector=True)
    painted = g.vector("SCALE", blended, scale=g.math("DIVIDE", 1.0, g.total(weights)), label="Painted")

    mix = _mix_rgb(group, "MIX", "Oil Paint Factor", g.x + 190 * (g.count // g.rows + 2), 300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=painted)
    links.new(mix.outputs[0], out.inputs["Color Out"])
    out.location = (mix.location[0] + 240, 300)
    group["fbp_effect_contract_version"] = 2
    return group


def _create_riso_print(name):
    """Riso print: up to three spot inks, misregistered, screened and grainy.

    Each ink samples the source at its own pixel offset, takes its share of the
    color's absorbance (1 − color) from a least-squares split over the ink
    absorbances (1 − ink), optionally turns it into rotated halftone dots, and
    overprints on the paper by multiplying. Drift Angle turns the direction the
    drums slip, Print Rotation turns the whole screen, and Seed reshuffles the
    grain, each ink's screen phase and the size jitter of the dots.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (
        ("Color In", "NodeSocketColor", (.5, .5, .5, 1), None, None),
        ("UV Vector", "NodeSocketVector", None, None, None),
        ("Ink 1", "NodeSocketColor", (1.0, 0.27, 0.55, 1.0), None, None),
        ("Ink 2", "NodeSocketColor", (0.0, 0.47, 0.75, 1.0), None, None),
        ("Ink 3", "NodeSocketColor", (1.0, 0.9, 0.0, 1.0), None, None),
        ("Use Ink 3", "NodeSocketFloat", 0, 0, 1),
        ("Paper", "NodeSocketColor", (0.96, 0.94, 0.89, 1.0), None, None),
        ("Misregistration", "NodeSocketFloat", 4, 0, 256),
        ("Halftone", "NodeSocketFloat", .6, 0, 1),
        ("Dot Size", "NodeSocketFloat", 6, 1, 256),
        ("Grain", "NodeSocketFloat", .35, 0, 1),
        ("Drift Angle", "NodeSocketFloat", 0, None, None),
        ("Print Rotation", "NodeSocketFloat", 0, None, None),
        ("Seed", "NodeSocketFloat", 0, 0, 1000),
        ("Factor", "NodeSocketFloat", 1, 0, 1),
        ("Texel X", "NodeSocketFloat", .001, 0, 1),
        ("Texel Y", "NodeSocketFloat", .001, 0, 1),
    ):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links
    g = _Graph(group, "Riso", x=-700, y=1400, rows=28)
    uv = inp.outputs["UV Vector"]
    u, v = g.separate(uv, label="UV")
    source_x = g.math("DIVIDE", u, g.math("MAXIMUM", inp.outputs["Texel X"], 0.0000001), label="Pixel X")
    source_y = g.math("DIVIDE", v, g.math("MAXIMUM", inp.outputs["Texel Y"], 0.0000001), label="Pixel Y")
    # Print Rotation turns the screen and the grain together, in source pixels.
    cos_p = g.math("COSINE", inp.outputs["Print Rotation"], label="Print Cos")
    sin_p = g.math("SINE", inp.outputs["Print Rotation"], label="Print Sin")
    pixel_x = g.math("SUBTRACT", g.math("MULTIPLY", source_x, cos_p), g.math("MULTIPLY", source_y, sin_p), label="Print X")
    pixel_y = g.math("ADD", g.math("MULTIPLY", source_x, sin_p), g.math("MULTIPLY", source_y, cos_p), label="Print Y")

    # Ink absorbances and the pieces of the least-squares separation: two inks
    # solve the 2×2 normal equations, three inks solve the 3×3 system exactly
    # (Cramer's rule). Use Ink 3 blends between the two answers.
    white = (1.0, 1.0, 1.0)
    absorb = [g.vector("SUBTRACT", white, inp.outputs[f"Ink {k}"], label=f"Ink {k} Absorbance") for k in (1, 2, 3)]
    g11 = g.vector("DOT_PRODUCT", absorb[0], absorb[0])
    g22 = g.vector("DOT_PRODUCT", absorb[1], absorb[1])
    g12 = g.vector("DOT_PRODUCT", absorb[0], absorb[1])
    det2 = g.math("ADD", g.math("SUBTRACT", g.math("MULTIPLY", g11, g22), g.math("MULTIPLY", g12, g12)), 0.0001, label="Two Ink Determinant")
    cross23 = g.vector("CROSS_PRODUCT", absorb[1], absorb[2])
    cross31 = g.vector("CROSS_PRODUCT", absorb[2], absorb[0])
    cross12 = g.vector("CROSS_PRODUCT", absorb[0], absorb[1])
    det3 = g.vector("DOT_PRODUCT", absorb[0], cross23)
    det3 = g.math("ADD", det3, g.math("MULTIPLY", g.math("SIGN", det3), 0.001), label="Three Ink Determinant")

    def separate_inks(need, index):
        b1 = g.vector("DOT_PRODUCT", need, absorb[0])
        b2 = g.vector("DOT_PRODUCT", need, absorb[1])
        if index == 0:
            two = g.math("DIVIDE", g.math("SUBTRACT", g.math("MULTIPLY", g22, b1), g.math("MULTIPLY", g12, b2)), det2)
            three = g.math("DIVIDE", g.vector("DOT_PRODUCT", need, cross23), det3)
        elif index == 1:
            two = g.math("DIVIDE", g.math("SUBTRACT", g.math("MULTIPLY", g11, b2), g.math("MULTIPLY", g12, b1)), det2)
            three = g.math("DIVIDE", g.vector("DOT_PRODUCT", need, cross31), det3)
        else:
            two = 0.0
            three = g.math("DIVIDE", g.vector("DOT_PRODUCT", need, cross12), det3)
        blended = g.math("ADD", g.math("MULTIPLY", g.math("SUBTRACT", three, two), inp.outputs["Use Ink 3"]), two, label=f"Ink {index + 1} Separation")
        return g.clamp01(blended, label=f"Ink {index + 1} Density")

    change = _source_color_change(group, inp, "Riso", -700, 1600)
    layers = []
    for index, (ink_name, drift, screen) in enumerate((
        ("Ink 1", 0.3, 15.0), ("Ink 2", 2.4, 75.0), ("Ink 3", 4.4, 45.0),
    )):
        angle = g.math("ADD", inp.outputs["Drift Angle"], drift, label=f"{ink_name} Drift")
        direction = g.combine(g.math("COSINE", angle), g.math("SINE", angle), label=f"{ink_name} Direction")
        shift = g.texel_offset(inp, g.vector("SCALE", direction, scale=inp.outputs["Misregistration"]), label=f"{ink_name} Shift")
        color, alpha = g.sample(g.vector("ADD", uv, shift), label=f"{ink_name} Source")
        color = _graded_sample(group, color, change, f"Riso {ink_name}", *g._place())
        need = g.vector("SUBTRACT", white, color, label=f"{ink_name} Need")
        density = g.math("MULTIPLY", separate_inks(need, index), alpha, label=f"{ink_name} Visible")

        # Rotated screen in source pixels; dot area follows density.
        cos_s, sin_s = math.cos(math.radians(screen)), math.sin(math.radians(screen))
        rx = g.math("SUBTRACT", g.math("MULTIPLY", pixel_x, cos_s), g.math("MULTIPLY", pixel_y, sin_s), label=f"{ink_name} Screen X")
        ry = g.math("ADD", g.math("MULTIPLY", pixel_x, sin_s), g.math("MULTIPLY", pixel_y, cos_s), label=f"{ink_name} Screen Y")
        cell = g.vector("DIVIDE", g.combine(rx, ry), g.combine(inp.outputs["Dot Size"], inp.outputs["Dot Size"], 1.0), label=f"{ink_name} Cell")
        # Seed moves each ink's screen phase and jitters every dot's size.
        x, y = g._place()
        phase = _node(group, "ShaderNodeTexWhiteNoise", f"Riso {ink_name} Screen Phase", x, y)
        phase.noise_dimensions = "4D"
        phase.inputs["Vector"].default_value = (float(index + 1), 0.0, 0.0)
        links.new(inp.outputs["Seed"], phase.inputs["W"])
        cell = g.vector("ADD", cell, g.vector("MULTIPLY", phase.outputs["Color"], (1.0, 1.0, 0.0)), label=f"{ink_name} Phased Cell")
        local = g.vector("SUBTRACT", g.vector("FRACTION", cell), (0.5, 0.5, 0.0), label=f"{ink_name} Local")
        distance = g.vector("LENGTH", local, label=f"{ink_name} Dot Distance")
        x, y = g._place()
        jitter = _node(group, "ShaderNodeTexWhiteNoise", f"Riso {ink_name} Dot Jitter", x, y)
        jitter.noise_dimensions = "4D"
        links.new(g.vector("FLOOR", cell), jitter.inputs["Vector"])
        links.new(g.math("ADD", inp.outputs["Seed"], 31.0 * index + 5.0), jitter.inputs["W"])
        dot_scale = g.math("ADD", g.math("MULTIPLY", jitter.outputs["Value"], 0.3), 0.85, label=f"{ink_name} Dot Jitter Scale")
        dot_radius = g.math("MULTIPLY", g.math("MULTIPLY", g.math("SQRT", density), 0.7071), dot_scale, label=f"{ink_name} Dot Radius")
        dot = g.clamp01(g.math("ADD", g.math("MULTIPLY", g.math("SUBTRACT", dot_radius, distance), 12.0), 0.5), label=f"{ink_name} Dot")
        dot = g.math("MULTIPLY", dot, g.clamp01(g.math("MULTIPLY", density, 20.0)), label=f"{ink_name} Dot Gate")
        screened = g.math("ADD", density, g.math("MULTIPLY", g.math("SUBTRACT", dot, density), inp.outputs["Halftone"]), label=f"{ink_name} Screened")

        # Mottled ink: clumps a few pixels wide where the drum left less ink.
        x, y = g._place()
        noise = _node(group, "ShaderNodeTexNoise", f"Riso {ink_name} Grain", x, y)
        noise.noise_dimensions = "4D"
        links.new(g.combine(pixel_x, pixel_y), noise.inputs["Vector"])
        links.new(g.math("ADD", inp.outputs["Seed"], 17.0 * index), noise.inputs["W"])
        noise.inputs["Scale"].default_value = 0.18
        noise.inputs["Detail"].default_value = 3.0
        speckle = g.clamp01(g.math("MULTIPLY", g.math("SUBTRACT", noise.outputs["Fac"], 0.45), 4.0), label=f"{ink_name} Speckle")
        keep = g.math("SUBTRACT", 1.0, g.math("MULTIPLY", speckle, inp.outputs["Grain"]), label=f"{ink_name} Keep")
        coverage = g.math("MULTIPLY", screened, keep, label=f"{ink_name} Coverage")
        if index == 2:
            coverage = g.math("MULTIPLY", coverage, inp.outputs["Use Ink 3"], label="Ink 3 Enabled")
        layers.append(g.vector("SUBTRACT", white, g.vector("SCALE", absorb[index], scale=coverage), label=f"{ink_name} Layer"))

    printed = g.total([inp.outputs["Paper"], *layers], operation="MULTIPLY", vector=True)
    mix = _mix_rgb(group, "MIX", "Riso Factor", g.x + 190 * (g.count // g.rows + 2), 300, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=printed)
    links.new(mix.outputs[0], out.inputs["Color Out"])
    out.location = (mix.location[0] + 240, 300)
    group["fbp_effect_contract_version"] = 2
    return group
