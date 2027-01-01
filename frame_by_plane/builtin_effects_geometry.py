"""Builders of the built-in Geometry Nodes effects (mesh, fibers, shards, glass...).

Moved out of builtin_effects.py unchanged. builtin_effects re-exports these
builders, reloads this module with itself and dispatches to them from
``create_builtin_effect_group``.
"""

import math

import bpy

from .adaptive_subdivision import budget_level, face_estimate
from .builtin_effects import (
    FBP_FRAME_STACK_RUNTIME_INPUTS,
    FBP_FRAME_STACK_TABLE_WIDTH,
    _alpha_geometry_mask,
    _alpha_geometry_pixel_grid,
    _aspect_corrected_texture_coordinates,
    _aspect_remesh,
    _configure_voronoi,
    _drop_transparent_points,
    _frame_stack_opacity,
    _frame_stack_position,
    _frame_stack_socket_subtype,
    _frame_stack_transform,
    _group_io,
    _image_depth_metric,
    _input,
    _instanced_effect_density,
    _instanced_effect_variation,
    _keep_crystal_material,
    _mark_pieces,
    _math,
    _node,
    _normalized_plane_position,
    _output,
    _plane_and_pieces,
    _project_planar_mesh,
    _random_range,
    _select_float_style,
    _socket,
    _surface_below,
    _vector_math,
)


def _create_text_matrix(name):
    """Create real vector text sampled from image-cell centers.

    Luminance mapping matches Textellation: white selects light/blank glyphs,
    black selects dense glyphs. Partial alpha is composited over white for
    character selection, but cells remain fully visible above Alpha Threshold.
    Source RGB can be stored as a named point attribute and read by the owned
    Text Matrix material, preserving per-cell image color.
    """
    glyph_count = 16
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Columns", "INPUT", "NodeSocketInt", default=48, minimum=2, maximum=512)
    _socket(group, "Rows", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=512)
    _socket(group, "Character Count", "INPUT", "NodeSocketInt", default=16, minimum=2, maximum=glyph_count)
    _socket(group, "Character Aspect", "INPUT", "NodeSocketFloat", default=0.60, minimum=0.1, maximum=2.0)
    _socket(group, "Glyph Scale", "INPUT", "NodeSocketFloat", default=0.88, minimum=0.05, maximum=2.0)
    _socket(group, "Contrast", "INPUT", "NodeSocketFloat", default=1.3, minimum=0.0, maximum=8.0)
    _socket(group, "Invert", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Variation", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Seed", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Use Source Color", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Text Color", "INPUT", "NodeSocketColor", default=(0.1, 1.0, 0.2, 1.0))
    _socket(group, "Transparent Background", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Realize Text", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Depth Offset", "INPUT", "NodeSocketFloat", default=0.001, minimum=-1.0, maximum=1.0)
    _socket(group, "Font", "INPUT", "NodeSocketFont")
    _socket(group, "Text Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Background Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    plane, pieces = _plane_and_pieces(group, inp.outputs["Geometry"], prefix="Text Matrix", x=-2400, y=460)
    bbox = _node(group, "GeometryNodeBoundBox", "Source Bounds", -1700, 460)
    size = _vector_math(group, "SUBTRACT", "Plane Size", -1500, 460, bbox.outputs["Max"], bbox.outputs["Min"])
    center_add = _vector_math(group, "ADD", "Bounds Sum", -1500, 270, bbox.outputs["Max"], bbox.outputs["Min"])
    center = _vector_math(group, "SCALE", "Bounds Center", -1300, 270, center_add.outputs[0])
    center.inputs[3].default_value = 0.5
    separate_size = _node(group, "ShaderNodeSeparateXYZ", "Separate Plane Size", -1300, 460)
    width_safe = _math(group, "MAXIMUM", "Safe Width", -1100, 600, value_1=separate_size.outputs["X"], value_2=0.0001)
    height_safe = _math(group, "MAXIMUM", "Safe Height", -1100, 450, value_1=separate_size.outputs["Y"], value_2=0.0001)
    height_ratio = _math(group, "DIVIDE", "Height Width Ratio", -920, 460, height_safe.outputs[0], width_safe.outputs[0])
    rows_base = _math(group, "MULTIPLY", "Rows From Columns", -740, 460, height_ratio.outputs[0], inp.outputs["Columns"])
    rows_aspect = _math(group, "MULTIPLY", "Rows Character Aspect", -560, 460, rows_base.outputs[0], inp.outputs["Character Aspect"])
    rows_round = _math(group, "ROUND", "Rounded Auto Rows", -380, 460, rows_aspect.outputs[0])
    auto_rows = _math(group, "MAXIMUM", "Minimum Auto Rows", -200, 500, value_1=rows_round.outputs[0], value_2=2.0)
    manual_rows = _math(group, "MAXIMUM", "Minimum Manual Rows", -200, 350, value_1=inp.outputs["Rows"], value_2=2.0)
    manual_rows_enabled = _math(group, "GREATER_THAN", "Use Manual Rows", -20, 350, value_1=inp.outputs["Rows"], value_2=0.5)
    rows = _node(group, "GeometryNodeSwitch", "Text Matrix Rows", 160, 420)
    rows.input_type = "FLOAT"
    cell_width = _math(group, "DIVIDE", "Cell Width", -920, 700, width_safe.outputs[0], inp.outputs["Columns"])
    cell_height = _math(group, "DIVIDE", "Cell Height", 360, 500, height_safe.outputs[0], rows.outputs["Output"])
    grid_x = _math(group, "SUBTRACT", "Inset Grid Width", -740, 700, width_safe.outputs[0], cell_width.outputs[0])
    grid_y = _math(group, "SUBTRACT", "Inset Grid Height", 540, 500, height_safe.outputs[0], cell_height.outputs[0])

    grid = _node(group, "GeometryNodeMeshGrid", "Character Grid", 720, 500)
    transform_grid = _node(group, "GeometryNodeTransform", "Center Character Grid", 930, 500)
    mesh_points = _node(group, "GeometryNodeMeshToPoints", "Character Points", 1120, 470)
    offset = _node(group, "ShaderNodeCombineXYZ", "Text Depth Offset", 1130, 230)
    set_position = _node(group, "GeometryNodeSetPosition", "Offset Text Points", 1530, 470)

    # Each character reads the image where it stands on the surface.
    on_surface, center_uv, rise = _surface_below(group, plane, bbox, prefix="Text Matrix", x=420, y=-260)
    text_depth = _math(group, "ADD", "Text Depth On Surface", 950, 230, rise, inp.outputs["Depth Offset"])

    image = _node(group, "GeometryNodeImageTexture", "Text Matrix Source Image", 1660, 90)
    image["fbp_alpha_image_node"] = True
    image["fbp_text_matrix_image_node"] = True
    try:
        image.extension = "EXTEND"
        image.interpolation = "Closest"
    except (AttributeError, TypeError, ValueError):
        pass

    raw_luma = _vector_math(group, "DOT_PRODUCT", "Image Luminance", 1880, 70, image.outputs["Color"])
    raw_luma.inputs[1].default_value = (0.2126, 0.7152, 0.0722)
    alpha_low = _math(group, "MAXIMUM", "Source Alpha Minimum", 1880, -100, value_1=image.outputs["Alpha"], value_2=0.0)
    alpha_high = _math(group, "MINIMUM", "Source Alpha Maximum", 2060, -100, value_1=alpha_low.outputs[0], value_2=1.0)
    luma_opaque = _math(group, "MULTIPLY", "Opaque Luminance", 2080, 70, raw_luma.outputs["Value"], alpha_high.outputs[0])
    transparent_weight = _math(group, "SUBTRACT", "Transparent Is White", 2240, -100, value_1=1.0, value_2=alpha_high.outputs[0])
    alpha_aware_luma = _math(group, "ADD", "Alpha Aware Luminance", 2260, 70, luma_opaque.outputs[0], transparent_weight.outputs[0])
    luma_center = _math(group, "SUBTRACT", "Luminance Center", 2440, 70, value_1=alpha_aware_luma.outputs[0], value_2=0.5)
    luma_contrast = _math(group, "MULTIPLY", "Luminance Contrast", 2620, 70, luma_center.outputs[0], inp.outputs["Contrast"])
    luma_restore = _math(group, "ADD", "Luminance Restore", 2800, 70, value_1=luma_contrast.outputs[0], value_2=0.5)
    luma_floor = _math(group, "MAXIMUM", "Luminance Low", 2980, 70, value_1=luma_restore.outputs[0], value_2=0.0)
    luma_clamp = _math(group, "MINIMUM", "Luminance High", 3160, 70, value_1=luma_floor.outputs[0], value_2=1.0)
    luma_inverse = _math(group, "SUBTRACT", "Inverted Luminance", 3160, -80, value_1=1.0, value_2=luma_clamp.outputs[0])
    luma_switch = _node(group, "GeometryNodeSwitch", "Invert Luminance", 3350, 50)
    luma_switch.input_type = "FLOAT"
    density = _math(group, "SUBTRACT", "Glyph Density", 3550, 50, value_1=1.0, value_2=luma_switch.outputs["Output"])

    white_noise = _node(group, "ShaderNodeTexWhiteNoise", "Character Variation", 2600, -260)
    white_noise.noise_dimensions = "4D"
    noise_center = _math(group, "SUBTRACT", "Centered Character Variation", 2800, -260, value_1=white_noise.outputs["Value"], value_2=0.5)
    noise_amount = _math(group, "MULTIPLY", "Character Variation Amount", 2980, -260, noise_center.outputs[0], inp.outputs["Variation"])
    varied_density = _math(group, "ADD", "Varied Glyph Density", 3730, -70, density.outputs[0], noise_amount.outputs[0])
    varied_low = _math(group, "MAXIMUM", "Varied Low", 3910, -70, value_1=varied_density.outputs[0], value_2=0.0)
    varied_high = _math(group, "MINIMUM", "Varied High", 4090, -70, value_1=varied_low.outputs[0], value_2=1.0)
    levels = _math(group, "SUBTRACT", "Glyph Levels", 3730, 130, value_1=inp.outputs["Character Count"], value_2=1.0)
    glyph_float = _math(group, "MULTIPLY", "Glyph Level Float", 4270, 30, varied_high.outputs[0], levels.outputs[0])
    glyph_index = _math(group, "ROUND", "Glyph Index", 4450, 30, glyph_float.outputs[0])
    alpha_visible = _math(group, "GREATER_THAN", "Visible Source Alpha", 2240, -180, image.outputs["Alpha"], inp.outputs["Alpha Threshold"])

    alpha_visible = _math(group, "MULTIPLY", "Visible On Surface", 2420, -180, alpha_visible.outputs[0], on_surface)

    color_switch = _node(group, "GeometryNodeSwitch", "Text Matrix Source Color", 2450, -430)
    color_switch.input_type = "RGBA"
    store_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Text Matrix Color", 1740, 470)
    store_color.data_type = "FLOAT_COLOR"
    store_color.domain = "POINT"
    store_color.inputs["Name"].default_value = "fbp_text_matrix_color"
    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Text Matrix UV", 1950, 470)
    store_uv.data_type = "FLOAT_VECTOR"
    store_uv.domain = "POINT"
    store_uv.inputs["Name"].default_value = "fbp_text_matrix_uv"

    text_scale = _math(group, "MULTIPLY", "Text Scale", 20, 650, cell_width.outputs[0], inp.outputs["Glyph Scale"])
    scale_vector = _node(group, "ShaderNodeCombineXYZ", "Glyph Scale Vector", 220, 700)

    links.new(plane, bbox.inputs["Geometry"])
    links.new(size.outputs[0], separate_size.inputs[0])
    links.new(manual_rows_enabled.outputs[0], rows.inputs["Switch"])
    links.new(auto_rows.outputs[0], rows.inputs["False"])
    links.new(manual_rows.outputs[0], rows.inputs["True"])
    links.new(grid_x.outputs[0], grid.inputs["Size X"])
    links.new(grid_y.outputs[0], grid.inputs["Size Y"])
    links.new(inp.outputs["Columns"], grid.inputs["Vertices X"])
    links.new(rows.outputs["Output"], grid.inputs["Vertices Y"])
    links.new(grid.outputs["Mesh"], transform_grid.inputs["Geometry"])
    links.new(center.outputs[0], transform_grid.inputs["Translation"])

    links.new(center_uv, image.inputs["Vector"])
    links.new(transform_grid.outputs["Geometry"], mesh_points.inputs["Mesh"])
    links.new(mesh_points.outputs["Points"], set_position.inputs["Geometry"])
    links.new(text_depth.outputs[0], offset.inputs["Z"])
    links.new(offset.outputs[0], set_position.inputs["Offset"])

    links.new(inp.outputs["Invert"], luma_switch.inputs["Switch"])
    links.new(luma_clamp.outputs[0], luma_switch.inputs["False"])
    links.new(luma_inverse.outputs[0], luma_switch.inputs["True"])
    links.new(center_uv, white_noise.inputs["Vector"])
    links.new(inp.outputs["Seed"], white_noise.inputs["W"])

    links.new(inp.outputs["Use Source Color"], color_switch.inputs["Switch"])
    links.new(inp.outputs["Text Color"], color_switch.inputs["False"])
    links.new(image.outputs["Color"], color_switch.inputs["True"])
    links.new(set_position.outputs["Geometry"], store_color.inputs["Geometry"])
    links.new(color_switch.outputs["Output"], store_color.inputs["Value"])
    links.new(store_color.outputs["Geometry"], store_uv.inputs["Geometry"])
    links.new(center_uv, store_uv.inputs["Value"])

    # Character Aspect controls the row count, so the physical cell width is
    # the stable scale reference. Scaling from cell height makes wide planes
    # produce glyphs several columns wide and causes heavy overlap.
    for axis in ("X", "Y", "Z"):
        links.new(text_scale.outputs[0], scale_vector.inputs[axis])

    # Use one instance branch per glyph. This is slightly larger than an
    # indexed instance library, but it is robust across Blender field contexts:
    # each branch receives an explicit density comparison and blank glyphs
    # naturally produce no geometry without shifting later character slots.
    character_instances = _node(group, "GeometryNodeJoinGeometry", "Character Instances", 5880, 380)
    for index in range(glyph_count):
        y = 1080 - index * 190
        string = _node(group, "GeometryNodeStringToCurves", f"Glyph {index:02d}", 4540, y)
        string["fbp_text_matrix_glyph_index"] = index
        string.inputs["String"].default_value = "@" if index >= glyph_count // 2 else "."
        string.inputs["Size"].default_value = 1.0
        string.inputs["Align X"].default_value = "Center"
        string.inputs["Align Y"].default_value = "Middle"
        string.inputs["Pivot Point"].default_value = "Midpoint"
        links.new(inp.outputs["Font"], string.inputs["Font"])

        realize_glyph = _node(group, "GeometryNodeRealizeInstances", f"Realize Glyph {index:02d}", 4760, y)
        fill = _node(group, "GeometryNodeFillCurve", f"Fill Glyph {index:02d}", 4960, y)
        material = _node(group, "GeometryNodeSetMaterial", f"Text Material {index:02d}", 5140, y)
        compare = _math(group, "COMPARE", f"Select Glyph {index:02d}", 5340, y - 10, glyph_index.outputs[0])
        compare.inputs[1].default_value = float(index)
        epsilon = _input(compare, "Epsilon", 2)
        if epsilon is not None:
            epsilon.default_value = 0.1
        visible = _math(group, "MULTIPLY", f"Visible Glyph {index:02d}", 5520, y - 10, compare.outputs[0], alpha_visible.outputs[0])
        instance = _node(group, "GeometryNodeInstanceOnPoints", f"Instance Glyph {index:02d}", 5700, y)

        links.new(string.outputs["Curve Instances"], realize_glyph.inputs["Geometry"])
        links.new(realize_glyph.outputs["Geometry"], fill.inputs["Curve"])
        links.new(fill.outputs["Mesh"], material.inputs["Geometry"])
        links.new(inp.outputs["Text Material"], material.inputs["Material"])
        links.new(store_uv.outputs["Geometry"], instance.inputs["Points"])
        links.new(visible.outputs[0], instance.inputs["Selection"])
        links.new(material.outputs["Geometry"], instance.inputs["Instance"])
        links.new(scale_vector.outputs[0], instance.inputs["Scale"])
        links.new(instance.outputs["Instances"], character_instances.inputs["Geometry"])

    realize = _node(group, "GeometryNodeRealizeInstances", "Realize Text Matrix", 5980, 300)
    realize_switch = _node(group, "GeometryNodeSwitch", "Realize Text", 6200, 420)
    realize_switch.input_type = "GEOMETRY"
    links.new(character_instances.outputs["Geometry"], realize.inputs["Geometry"])
    links.new(inp.outputs["Realize Text"], realize_switch.inputs["Switch"])
    links.new(character_instances.outputs["Geometry"], realize_switch.inputs["False"])
    links.new(realize.outputs["Geometry"], realize_switch.inputs["True"])

    background_material = _node(group, "GeometryNodeSetMaterial", "Text Matrix Background", 5760, -980)
    background_switch = _node(group, "GeometryNodeSwitch", "Transparent Background", 6010, -980)
    background_switch.input_type = "GEOMETRY"
    join_output = _node(group, "GeometryNodeJoinGeometry", "Text Matrix Output", 6460, 260)
    links.new(plane, background_material.inputs["Geometry"])
    links.new(inp.outputs["Background Material"], background_material.inputs["Material"])
    links.new(inp.outputs["Transparent Background"], background_switch.inputs["Switch"])
    links.new(background_material.outputs["Geometry"], background_switch.inputs["False"])
    links.new(realize_switch.outputs["Output"], join_output.inputs["Geometry"])
    links.new(background_switch.outputs["Output"], join_output.inputs["Geometry"])
    links.new(pieces, join_output.inputs["Geometry"])
    links.new(join_output.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_text_matrix_uv_version"] = 3
    group["fbp_text_matrix_rows_version"] = 1
    group["fbp_effect_contract_version"] = 2
    return group


def _create_felt_fuzz(name):
    """Curled felt strands over the opaque pixels, joined to the untouched plane.

    A strand is bent once and instanced: the curl phase that varies over the
    surface is only a turn around the strand's own axis. Thin strands are flat
    ribbons (4 triangles at the default subdivisions, where a tube takes 12)
    in a few twisted variants, so none of the fuzz vanishes edge-on.
    """
    twists = 8
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    # Same order as the group of earlier versions: a saved modifier finds its
    # inputs, and their keyframes, by position.
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Render Density", "INPUT", "NodeSocketFloat", default=50000.0, minimum=0.0, maximum=3000000.0)
    _socket(group, "Viewport %", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Fuzz Length", "INPUT", "NodeSocketFloat", default=0.04, minimum=0.0, maximum=10.0)
    _socket(group, "Subdivisions", "INPUT", "NodeSocketInt", default=3, minimum=2, maximum=64)
    _socket(group, "Fuzz Radius", "INPUT", "NodeSocketFloat", default=0.0005, minimum=0.00001, maximum=1.0)
    _socket(group, "Curl Amount", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=600.0)
    _socket(group, "Seed", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2147483647)
    _socket(group, "Fuzz Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Resolution", "INPUT", "NodeSocketInt", default=5, minimum=0, maximum=6)
    _socket(group, "Use Alpha Mask", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Spread", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.570796)
    inp, out = _group_io(group)
    links = group.links

    # Sampling grid. It is never rendered; a plane an earlier effect already
    # subdivided only gets the missing levels.
    subdivide = _node(group, "GeometryNodeSubdivideMesh", "Fuzz Sampling Grid", -2000, 700)
    # Fuzz grows on the plane, not on the outline or the earlier frames beside it.
    plane, _pieces = _plane_and_pieces(group, inp.outputs["Geometry"], prefix="Fuzz", x=-3000, y=700)
    links.new(plane, subdivide.inputs["Mesh"])
    links.new(inp.outputs["Alpha Resolution"], subdivide.inputs["Level"])
    from .adaptive_subdivision import patch_adaptive_subdivision
    patch_adaptive_subdivision(group)

    named_uv = _node(group, "GeometryNodeInputNamedAttribute", "Fuzz UVMap", -2400, 200)
    named_uv.data_type = "FLOAT_VECTOR"
    named_uv.inputs["Name"].default_value = "UVMap"
    image_texture = _node(group, "GeometryNodeImageTexture", "FBP Alpha Image Texture", -2200, 200)
    image_texture["fbp_alpha_image_node"] = True
    image_texture.extension = "EXTEND"
    image_texture.interpolation = "Linear"
    links.new(_output(named_uv, "Attribute", 0), _input(image_texture, "Vector"))
    opaque = _math(group, "GREATER_THAN", "Fuzz Opaque Pixel", -1960, 200, _output(image_texture, "Alpha"), inp.outputs["Alpha Threshold"])
    mask_off = _math(group, "SUBTRACT", "Fuzz Mask Off", -1960, 20, value_1=1.0, value_2=inp.outputs["Use Alpha Mask"])
    visible = _math(group, "MAXIMUM", "Fuzz Visible", -1780, 200, opaque.outputs[0], mask_off.outputs[0])

    # Read on a face, a point value is the mean of the corners. Passing the
    # mask through faces and points again grows it by one ring, so lines
    # thinner than a cell are not skipped.
    source = visible.outputs[0]
    on_domain = {}
    for label, domain in (("Corner", "POINT"), ("Face", "FACE"), ("Grown", "POINT")):
        node = _node(group, "GeometryNodeFieldOnDomain", f"Fuzz {label} Mask", -1600 + 180 * len(on_domain), 200)
        node.data_type = "FLOAT"
        node.domain = domain
        links.new(source, _input(node, "Value"))
        source = on_domain[label] = _output(node, "Value")
    near_opaque = _math(group, "GREATER_THAN", "Fuzz Near Opaque", -1040, 200, value_1=source, value_2=0.0)

    face_area = _node(group, "GeometryNodeInputMeshFaceArea", "Fuzz Face Area", -1600, -40)
    opaque_area = _math(group, "MULTIPLY", "Fuzz Opaque Face Area", -1240, -40, face_area.outputs[0], on_domain["Corner"])
    # Thin or tiny shapes can measure almost nothing; the floor bounds how many
    # points are scattered only to be dropped.
    floor_area = _math(group, "MULTIPLY", "Fuzz Near Face Area", -1240, -200, face_area.outputs[0], near_opaque.outputs[0])
    totals = []
    for label, field, y in (("Opaque", opaque_area, 480), ("Near", floor_area, 160)):
        total = _node(group, "GeometryNodeAttributeStatistic", f"Fuzz {label} Area", -860, y)
        total.data_type = "FLOAT"
        total.domain = "FACE"
        links.new(subdivide.outputs["Mesh"], total.inputs["Geometry"])
        links.new(field.outputs[0], _input(total, "Attribute"))
        totals.append(_output(total, "Sum"))
    least_area = _math(group, "MULTIPLY", "Fuzz Least Area", -660, 160, value_1=totals[1], value_2=0.1)
    area = _math(group, "MAXIMUM", "Fuzz Area", -480, 400, totals[0], least_area.outputs[0])
    safe_area = _math(group, "MAXIMUM", "Fuzz Safe Area", -300, 400, value_1=area.outputs[0], value_2=1e-9)
    strand_count = _instanced_effect_density(group, inp, prefix="Fuzz", x=-720, y=960)
    density = _math(group, "DIVIDE", "Fuzz Count To Density", -120, 500, strand_count, safe_area.outputs[0])

    distribute = _node(group, "GeometryNodeDistributePointsOnFaces", "Distribute Fibers", 80, 700)
    distribute.distribute_method = "RANDOM"
    links.new(subdivide.outputs["Mesh"], distribute.inputs["Mesh"])
    links.new(near_opaque.outputs[0], distribute.inputs["Selection"])
    links.new(density.outputs[0], distribute.inputs["Density"])
    links.new(inp.outputs["Seed"], distribute.inputs["Seed"])
    hidden = _math(group, "SUBTRACT", "Fuzz Hidden", 80, 400, value_1=1.0, value_2=visible.outputs[0])
    strands = _node(group, "GeometryNodeDeleteGeometry", "Drop Transparent Strands", 300, 700)
    strands.domain = "POINT"
    links.new(distribute.outputs["Points"], strands.inputs["Geometry"])
    links.new(hidden.outputs[0], strands.inputs["Selection"])

    # One strand, bent into a helix that opens from the root.
    end = _node(group, "ShaderNodeCombineXYZ", "Fiber Length", -2000, -500)
    links.new(inp.outputs["Fuzz Length"], end.inputs["Z"])
    line = _node(group, "GeometryNodeCurvePrimitiveLine", "Fiber Line", -1800, -500)
    links.new(end.outputs[0], line.inputs["End"])
    resample = _node(group, "GeometryNodeResampleCurve", "Fiber Subdivisions", -1600, -500)
    links.new(line.outputs["Curve"], resample.inputs["Curve"])
    links.new(inp.outputs["Subdivisions"], resample.inputs["Count"])
    spline = _node(group, "GeometryNodeSplineParameter", "Root to Tip", -2200, -760)
    factor = _output(spline, "Factor")
    turns = _math(group, "MULTIPLY", "Curl Angle", -2000, -760, factor, inp.outputs["Curl Amount"])
    angle = _math(group, "MULTIPLY", "Turns to Radians", -1820, -760, value_1=turns.outputs[0], value_2=math.tau)
    curl_limit = _math(group, "MINIMUM", "Curl Radius Limit", -2200, -960, value_1=inp.outputs["Curl Amount"], value_2=1.0)
    length_radius = _math(group, "MULTIPLY", "Length Radius", -2200, -1120, value_1=inp.outputs["Fuzz Length"], value_2=0.18)
    curl_radius = _math(group, "MULTIPLY", "Curl Radius", -2000, -1000, length_radius.outputs[0], curl_limit.outputs[0])
    opening = _math(group, "MULTIPLY", "Anchor Root", -1820, -960, curl_radius.outputs[0], factor)
    offset = _node(group, "ShaderNodeCombineXYZ", "Helix Offset", -1260, -800)
    for axis, operation, y in (("X", "COSINE", -700), ("Y", "SINE", -880)):
        wave = _math(group, operation, f"Curl {axis}", -1640, y, angle.outputs[0])
        scaled = _math(group, "MULTIPLY", f"{axis} Offset", -1450, y, wave.outputs[0], opening.outputs[0])
        links.new(scaled.outputs[0], offset.inputs[axis])
    curl = _node(group, "GeometryNodeSetPosition", "Curl Fibers", -1060, -500)
    links.new(resample.outputs["Curve"], curl.inputs["Geometry"])
    links.new(offset.outputs[0], curl.inputs["Offset"])

    variants = _node(group, "GeometryNodeDuplicateElements", "Fiber Twist Variants", -860, -500)
    variants.domain = "SPLINE"
    variants.inputs["Amount"].default_value = twists
    links.new(curl.outputs["Geometry"], variants.inputs["Geometry"])
    twist = _math(group, "MULTIPLY", "Fiber Twist", -860, -720, value_1=_output(variants, "Duplicate Index"), value_2=math.pi / twists)
    tilt = _node(group, "GeometryNodeSetCurveTilt", "Twist Fibers", -660, -500)
    links.new(variants.outputs["Geometry"], tilt.inputs["Curve"])
    links.new(twist.outputs[0], tilt.inputs["Tilt"])
    split = _node(group, "GeometryNodeSplitToInstances", "Split Fiber Variants", -460, -500)
    split.domain = "CURVE"
    index = _node(group, "GeometryNodeInputIndex", "Fiber Variant Index", -660, -720)
    links.new(tilt.outputs["Curve"], _input(split, "Geometry"))
    links.new(index.outputs[0], split.inputs["Group ID"])

    # The ribbon is as wide as the tube looks on average. Yarn-like strands
    # keep the tube, because there a flat shape would show.
    half_width = _math(group, "MULTIPLY", "Ribbon Half Width", -1060, -1000, value_1=inp.outputs["Fuzz Radius"], value_2=1.3)
    other_side = _math(group, "MULTIPLY", "Ribbon Other Side", -880, -1100, value_1=half_width.outputs[0], value_2=-1.0)
    ribbon = _node(group, "GeometryNodeCurvePrimitiveLine", "Ribbon Profile", -480, -1000)
    for socket_name, side, y in (("Start", half_width, -960), ("End", other_side, -1100)):
        point = _node(group, "ShaderNodeCombineXYZ", f"Ribbon {socket_name}", -680, y)
        links.new(side.outputs[0], point.inputs["X"])
        links.new(point.outputs[0], ribbon.inputs[socket_name])
    tube = _node(group, "GeometryNodeCurvePrimitiveCircle", "Fiber Profile", -480, -1240)
    tube.inputs["Resolution"].default_value = 3
    links.new(inp.outputs["Fuzz Radius"], tube.inputs["Radius"])
    is_yarn = _math(group, "GREATER_THAN", "Fiber Is Yarn", -480, -820, value_1=inp.outputs["Fuzz Radius"], value_2=0.002)
    profile = _node(group, "GeometryNodeSwitch", "Ribbon or Tube", -260, -900)
    profile.input_type = "GEOMETRY"
    links.new(is_yarn.outputs[0], profile.inputs["Switch"])
    links.new(ribbon.outputs["Curve"], profile.inputs["False"])
    links.new(tube.outputs["Curve"], profile.inputs["True"])
    strand_mesh = _node(group, "GeometryNodeCurveToMesh", "Fiber Mesh", -60, -500)
    links.new(split.outputs["Instances"], strand_mesh.inputs["Curve"])
    links.new(profile.outputs["Output"], strand_mesh.inputs["Profile Curve"])
    material = _node(group, "GeometryNodeSetMaterial", "Plane Material on Fuzz", 140, -500)
    links.new(strand_mesh.outputs["Mesh"], material.inputs["Geometry"])
    links.new(inp.outputs["Fuzz Material"], material.inputs["Material"])

    # Neighbouring strands curl alike: the phase is a smooth noise.
    noise = _node(group, "ShaderNodeTexNoise", "Random Curl Phase", 80, 180)
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value = 11.0
    noise.inputs["Detail"].default_value = 0.0
    noise.inputs["Roughness"].default_value = 0.0
    position = _node(group, "GeometryNodeInputPosition", "Fiber Position", -120, 180)
    links.new(position.outputs[0], noise.inputs["Vector"])
    links.new(inp.outputs["Seed"], noise.inputs["W"])
    phase = _math(group, "MULTIPLY", "Phase to Radians", 280, 180, value_1=noise.outputs[0], value_2=math.tau)
    phase_euler = _node(group, "ShaderNodeCombineXYZ", "Curl Phase Euler", 460, 180)
    links.new(phase.outputs[0], phase_euler.inputs["Z"])

    minus_spread = _math(group, "MULTIPLY", "Fuzz Opposite Spread", 80, -80, value_1=inp.outputs["Spread"], value_2=-1.0)
    lean = _node(group, "FunctionNodeRandomValue", "Fuzz Lean", 460, -60)
    lean.data_type = "FLOAT_VECTOR"
    for socket_name, side, y in (("Min", minus_spread.outputs[0], -60), ("Max", inp.outputs["Spread"], -220)):
        bound = _node(group, "ShaderNodeCombineXYZ", f"Fuzz Lean {socket_name}", 280, y)
        links.new(side, bound.inputs["X"])
        links.new(side, bound.inputs["Y"])
        links.new(bound.outputs[0], _input(lean, socket_name))
    links.new(inp.outputs["Seed"], _input(lean, "Seed"))
    rotation = distribute.outputs["Rotation"]
    for label, euler, y in (("Lean", _output(lean, "Value"), -60), ("Curl Phase", phase_euler.outputs[0], 180)):
        turn = _node(group, "FunctionNodeEulerToRotation", f"Fuzz {label} Rotation", 660, y)
        links.new(euler, turn.inputs["Euler"])
        rotate = _node(group, "FunctionNodeRotateRotation", f"Apply Fuzz {label}", 860, y)
        rotate.rotation_space = "LOCAL"
        links.new(rotation, rotate.inputs["Rotation"])
        links.new(turn.outputs[0], rotate.inputs["Rotate By"])
        rotation = rotate.outputs[0]

    variant = _node(group, "FunctionNodeRandomValue", "Fiber Variant", 660, -260)
    variant.data_type = "INT"
    _input(variant, "Min").default_value = 0
    _input(variant, "Max").default_value = twists - 1
    links.new(inp.outputs["Seed"], _input(variant, "Seed"))
    instance = _node(group, "GeometryNodeInstanceOnPoints", "Instance Fibers", 1080, 700)
    instance.inputs["Pick Instance"].default_value = True
    links.new(strands.outputs["Geometry"], instance.inputs["Points"])
    links.new(material.outputs["Geometry"], instance.inputs["Instance"])
    links.new(_output(variant, "Value"), instance.inputs["Instance Index"])
    links.new(rotation, instance.inputs["Rotation"])
    # Realized on purpose: the strands read the plane material through their own
    # UVMap, and full-size renders trace one mesh faster than many instances.
    realize = _node(group, "GeometryNodeRealizeInstances", "Realize Fibers", 1280, 700)
    links.new(instance.outputs["Instances"], realize.inputs["Geometry"])

    join = _node(group, "GeometryNodeJoinGeometry", "Join Base and Fuzz", 1480, 700)
    join["fbp_preserve_unmasked_geometry"] = True
    links.new(inp.outputs["Geometry"], join.inputs["Geometry"])
    links.new(_mark_pieces(group, realize.outputs["Geometry"], prefix="Fuzz", x=1380, y=520), join.inputs["Geometry"])
    links.new(join.outputs["Geometry"], out.inputs["Geometry"])
    # The strands carry the mask, so the generic alpha patch has nothing to add.
    from .geometry_nodes import FBP_ALPHA_MASK_PATCH_VERSION
    group["fbp_alpha_mask_patch_version"] = FBP_ALPHA_MASK_PATCH_VERSION
    group["fbp_effect_contract_version"] = 3
    return group


def _create_fiber_tufts(name):
    """Alpha-aware bent fibers using one shared, unrealized mesh instance."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Render Density", "INPUT", "NodeSocketFloat", default=12000.0, minimum=0.0, maximum=3000000.0)
    _socket(group, "Viewport %", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Length", "INPUT", "NodeSocketFloat", default=0.035, minimum=0.0, maximum=10.0)
    _socket(group, "Luminance Length", "INPUT", "NodeSocketFloat", default=0.5, minimum=-1.0, maximum=1.0)
    _socket(group, "Radius", "INPUT", "NodeSocketFloat", default=0.0007, minimum=0.00001, maximum=1.0)
    _socket(group, "Segments", "INPUT", "NodeSocketInt", default=4, minimum=2, maximum=32)
    _socket(group, "Bend", "INPUT", "NodeSocketFloat", default=0.008, minimum=-1.0, maximum=1.0)
    _socket(group, "Randomness", "INPUT", "NodeSocketFloat", default=0.35, minimum=0.0, maximum=1.0)
    _socket(group, "Seed", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2147483647)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Resolution", "INPUT", "NodeSocketInt", default=2, minimum=0, maximum=6)
    _socket(group, "Fiber Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    masked_geometry, image_texture = _alpha_geometry_mask(
        group, inp, prefix="Fiber Source", x=-1980, y=620, keep_partial=True, scatter=True,
    )
    density = _instanced_effect_density(group, inp, prefix="Fiber", x=-1580, y=620)
    distribute = _node(group, "GeometryNodeDistributePointsOnFaces", "Distribute Fiber Tufts", -1120, 500)
    distribute.distribute_method = "RANDOM"
    links.new(masked_geometry, distribute.inputs["Mesh"])
    links.new(density, distribute.inputs["Density"])
    links.new(inp.outputs["Seed"], distribute.inputs["Seed"])
    fiber_points = _drop_transparent_points(
        group, inp, distribute.outputs["Points"], image_texture, prefix="Fiber", x=-1120, y=760
    )
    store_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Fiber Source Color", -880, 500)
    store_color.data_type = "FLOAT_COLOR"
    store_color.domain = "POINT"
    store_color.inputs["Name"].default_value = "fbp_fiber_color"
    links.new(fiber_points, store_color.inputs["Geometry"])
    links.new(image_texture.outputs["Color"], store_color.inputs["Value"])
    source_uv = _node(group, "GeometryNodeInputNamedAttribute", "Fiber Source UV", -880, 300)
    source_uv.data_type = "FLOAT_VECTOR"
    source_uv.inputs["Name"].default_value = "UVMap"
    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Fiber Source UV", -650, 500)
    store_uv.data_type = "FLOAT_VECTOR"
    store_uv.domain = "POINT"
    store_uv.inputs["Name"].default_value = "fbp_fiber_uv"
    links.new(store_color.outputs["Geometry"], store_uv.inputs["Geometry"])
    links.new(source_uv.outputs["Attribute"], store_uv.inputs["Value"])

    end = _node(group, "ShaderNodeCombineXYZ", "Fiber End", -1360, 80)
    links.new(inp.outputs["Length"], end.inputs["Z"])
    line = _node(group, "GeometryNodeCurvePrimitiveLine", "Fiber Line", -1120, 120)
    try:
        line.mode = "POINTS"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(end.outputs[0], line.inputs["End"])
    resample = _node(group, "GeometryNodeResampleCurve", "Fiber Segments", -880, 120)
    links.new(line.outputs["Curve"], resample.inputs["Curve"])
    links.new(inp.outputs["Segments"], resample.inputs["Count"])

    spline = _node(group, "GeometryNodeSplineParameter", "Fiber Parameter", -880, -160)
    inverse = _math(group, "SUBTRACT", "Fiber Inverse Parameter", -650, -220, value_1=1.0, value_2=spline.outputs["Factor"])
    bow = _math(group, "MULTIPLY", "Fiber Bow", -430, -150, spline.outputs["Factor"], inverse.outputs[0])
    bow_peak = _math(group, "MULTIPLY", "Fiber Bow Peak", -210, -150, value_1=bow.outputs[0], value_2=4.0)
    bow_amount = _math(group, "MULTIPLY", "Fiber Bend Amount", 10, -150, bow_peak.outputs[0], inp.outputs["Bend"])
    offset = _node(group, "ShaderNodeCombineXYZ", "Fiber Bend Offset", 230, -150)
    set_position = _node(group, "GeometryNodeSetPosition", "Bend Fiber", 450, 120)
    links.new(bow_amount.outputs[0], offset.inputs["X"])
    links.new(resample.outputs["Curve"], set_position.inputs["Geometry"])
    links.new(offset.outputs[0], set_position.inputs["Offset"])

    profile = _node(group, "GeometryNodeCurvePrimitiveCircle", "Fiber Profile", 210, -430)
    profile.inputs["Resolution"].default_value = 4
    links.new(inp.outputs["Radius"], profile.inputs["Radius"])
    curve_mesh = _node(group, "GeometryNodeCurveToMesh", "Fiber Mesh", 690, 120)
    links.new(set_position.outputs["Geometry"], curve_mesh.inputs["Curve"])
    links.new(profile.outputs["Curve"], curve_mesh.inputs["Profile Curve"])
    material = _node(group, "GeometryNodeSetMaterial", "Fiber Material", 910, 120)
    links.new(curve_mesh.outputs["Mesh"], material.inputs["Geometry"])
    links.new(inp.outputs["Fiber Material"], material.inputs["Material"])

    tilt = _math(group, "MULTIPLY", "Fiber Random Tilt", -880, -510, value_1=inp.outputs["Randomness"], value_2=0.85)
    rotation, scale = _instanced_effect_variation(
        group, inp.outputs["Seed"], inp.outputs["Randomness"], tilt.outputs[0],
        prefix="Fiber", x=-650, y=-590,
    )
    fiber_luminance = _vector_math(group, "DOT_PRODUCT", "Fiber Source Luminance", 690, -520, image_texture.outputs["Color"])
    fiber_luminance.inputs[1].default_value = (0.2126, 0.7152, 0.0722)
    centered_luminance = _math(group, "SUBTRACT", "Centered Fiber Luminance", 900, -520, value_1=fiber_luminance.outputs["Value"], value_2=0.5)
    signed_luminance = _math(group, "MULTIPLY", "Signed Fiber Luminance", 1110, -520, value_1=centered_luminance.outputs[0], value_2=2.0)
    luminance_response = _math(group, "MULTIPLY", "Fiber Luminance Response", 1320, -520, signed_luminance.outputs[0], inp.outputs["Luminance Length"])
    length_scale = _math(group, "ADD", "Fiber Length Scale", 1530, -520, value_1=luminance_response.outputs[0], value_2=1.0)
    safe_length_scale = _math(group, "MAXIMUM", "Safe Fiber Length Scale", 1740, -520, value_1=length_scale.outputs[0], value_2=0.05)
    length_vector = _node(group, "ShaderNodeCombineXYZ", "Fiber Length Vector", 1950, -520)
    length_vector.inputs["X"].default_value = 1.0
    length_vector.inputs["Y"].default_value = 1.0
    final_scale = _vector_math(group, "MULTIPLY", "Fiber Image Driven Scale", 2160, -430, scale, length_vector.outputs[0])
    links.new(safe_length_scale.outputs[0], length_vector.inputs["Z"])
    instance = _node(group, "GeometryNodeInstanceOnPoints", "Instance Fiber Tufts", 1140, 420)
    links.new(store_uv.outputs["Geometry"], instance.inputs["Points"])
    links.new(material.outputs["Geometry"], instance.inputs["Instance"])
    links.new(distribute.outputs["Rotation"], instance.inputs["Rotation"])
    links.new(final_scale.outputs[0], instance.inputs["Scale"])
    rotate = _node(group, "GeometryNodeRotateInstances", "Vary Fiber Tufts", 1370, 420)
    rotate.inputs["Local Space"].default_value = True
    links.new(instance.outputs["Instances"], rotate.inputs["Instances"])
    links.new(rotation, rotate.inputs["Rotation"])

    join = _node(group, "GeometryNodeJoinGeometry", "Join Plane and Fiber Tufts", 1610, 420)
    join["fbp_preserve_unmasked_geometry"] = True
    links.new(inp.outputs["Geometry"], join.inputs["Geometry"])
    links.new(rotate.outputs["Instances"], join.inputs["Geometry"])
    links.new(join.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_instancing_contract_version"] = 4
    group["fbp_alpha_geometry_contract_version"] = 2
    group["fbp_effect_contract_version"] = 3
    return group


def _create_paper_shards(name):
    """Alpha-aware paper chips using one shared, unrealized cube instance."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Render Density", "INPUT", "NodeSocketFloat", default=1800.0, minimum=0.0, maximum=1000000.0)
    _socket(group, "Viewport %", "INPUT", "NodeSocketFloat", default=0.15, minimum=0.0, maximum=1.0)
    _socket(group, "Shard Size", "INPUT", "NodeSocketFloat", default=0.025, minimum=0.0001, maximum=10.0)
    _socket(group, "Aspect", "INPUT", "NodeSocketFloat", default=1.8, minimum=0.05, maximum=100.0)
    _socket(group, "Thickness", "INPUT", "NodeSocketFloat", default=0.001, minimum=0.00001, maximum=2.0)
    _socket(group, "Lift", "INPUT", "NodeSocketFloat", default=0.002, minimum=-1.0, maximum=10.0)
    _socket(group, "Luminance Lift", "INPUT", "NodeSocketFloat", default=0.01, minimum=-10.0, maximum=10.0)
    _socket(group, "Tilt", "INPUT", "NodeSocketFloat", default=0.35, minimum=0.0, maximum=3.141592654)
    _socket(group, "Scale Randomness", "INPUT", "NodeSocketFloat", default=0.4, minimum=0.0, maximum=0.95)
    _socket(group, "Seed", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2147483647)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Resolution", "INPUT", "NodeSocketInt", default=2, minimum=0, maximum=6)
    _socket(group, "Shard Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    masked_geometry, image_texture = _alpha_geometry_mask(
        group, inp, prefix="Shard Source", x=-1920, y=620, keep_partial=True, scatter=True,
    )
    density = _instanced_effect_density(group, inp, prefix="Shards", x=-1500, y=600)
    distribute = _node(group, "GeometryNodeDistributePointsOnFaces", "Distribute Paper Shards", -1040, 500)
    distribute.distribute_method = "RANDOM"
    links.new(masked_geometry, distribute.inputs["Mesh"])
    links.new(density, distribute.inputs["Density"])
    links.new(inp.outputs["Seed"], distribute.inputs["Seed"])
    shard_points = _drop_transparent_points(
        group, inp, distribute.outputs["Points"], image_texture, prefix="Shards", x=-1040, y=760
    )
    store_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Shard Source Color", -800, 500)
    store_color.data_type = "FLOAT_COLOR"
    store_color.domain = "POINT"
    store_color.inputs["Name"].default_value = "fbp_shard_color"
    links.new(shard_points, store_color.inputs["Geometry"])
    links.new(image_texture.outputs["Color"], store_color.inputs["Value"])
    source_uv = _node(group, "GeometryNodeInputNamedAttribute", "Shard Source UV", -800, 300)
    source_uv.data_type = "FLOAT_VECTOR"
    source_uv.inputs["Name"].default_value = "UVMap"
    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Shard Source UV", -580, 500)
    store_uv.data_type = "FLOAT_VECTOR"
    store_uv.domain = "POINT"
    store_uv.inputs["Name"].default_value = "fbp_shard_uv"
    links.new(store_color.outputs["Geometry"], store_uv.inputs["Geometry"])
    links.new(source_uv.outputs["Attribute"], store_uv.inputs["Value"])

    shard_length = _math(group, "MULTIPLY", "Shard Length", -1260, 80, inp.outputs["Shard Size"], inp.outputs["Aspect"])
    size = _node(group, "ShaderNodeCombineXYZ", "Paper Shard Size", -1020, 80)
    links.new(inp.outputs["Shard Size"], size.inputs["X"])
    links.new(shard_length.outputs[0], size.inputs["Y"])
    links.new(inp.outputs["Thickness"], size.inputs["Z"])
    cube = _node(group, "GeometryNodeMeshCube", "Paper Shard", -780, 80)
    links.new(size.outputs[0], cube.inputs["Size"])

    half_thickness = _math(group, "MULTIPLY", "Half Shard Thickness", -1020, -180, value_1=inp.outputs["Thickness"], value_2=0.5)
    shard_offset = _math(group, "ADD", "Shard Surface Offset", -780, -180, half_thickness.outputs[0], inp.outputs["Lift"])
    translation = _node(group, "ShaderNodeCombineXYZ", "Shard Lift", -560, -180)
    transform = _node(group, "GeometryNodeTransform", "Lift Paper Shard", -540, 80)
    links.new(shard_offset.outputs[0], translation.inputs["Z"])
    links.new(cube.outputs["Mesh"], transform.inputs["Geometry"])
    links.new(translation.outputs[0], transform.inputs["Translation"])
    material = _node(group, "GeometryNodeSetMaterial", "Shard Material", -300, 80)
    links.new(transform.outputs["Geometry"], material.inputs["Geometry"])
    links.new(inp.outputs["Shard Material"], material.inputs["Material"])

    rotation, scale = _instanced_effect_variation(
        group, inp.outputs["Seed"], inp.outputs["Scale Randomness"], inp.outputs["Tilt"],
        prefix="Shards", x=-620, y=-520,
    )
    instance = _node(group, "GeometryNodeInstanceOnPoints", "Instance Paper Shards", 260, 430)
    links.new(store_uv.outputs["Geometry"], instance.inputs["Points"])
    links.new(material.outputs["Geometry"], instance.inputs["Instance"])
    links.new(distribute.outputs["Rotation"], instance.inputs["Rotation"])
    links.new(scale, instance.inputs["Scale"])
    rotate = _node(group, "GeometryNodeRotateInstances", "Vary Paper Shards", 500, 430)
    rotate.inputs["Local Space"].default_value = True
    links.new(instance.outputs["Instances"], rotate.inputs["Instances"])
    links.new(rotation, rotate.inputs["Rotation"])

    shard_luminance = _vector_math(group, "DOT_PRODUCT", "Shard Source Luminance", -80, -360, image_texture.outputs["Color"])
    shard_luminance.inputs[1].default_value = (0.2126, 0.7152, 0.0722)
    centered_luminance = _math(group, "SUBTRACT", "Centered Shard Luminance", 140, -360, value_1=shard_luminance.outputs["Value"], value_2=0.5)
    signed_luminance = _math(group, "MULTIPLY", "Signed Shard Luminance", 360, -360, value_1=centered_luminance.outputs[0], value_2=2.0)
    image_lift = _math(group, "MULTIPLY", "Shard Image Lift", 580, -360, signed_luminance.outputs[0], inp.outputs["Luminance Lift"])
    # Map the signed lift onto 0..|Luminance Lift|. Centering it on the plane
    # sank every chip darker than about 40% luminance below the opaque plane,
    # so dark areas showed no shards at all. Positive values now raise light
    # chips and negative values raise dark chips; none goes below the base.
    lift_range = _math(group, "ABSOLUTE", "Shard Image Lift Range", 580, -520, inp.outputs["Luminance Lift"])
    lift_from_base = _math(group, "ADD", "Shard Image Lift From Base", 700, -440, image_lift.outputs[0], lift_range.outputs[0])
    lift_half = _math(group, "MULTIPLY", "Shard Image Lift Above Plane", 820, -440, value_1=lift_from_base.outputs[0], value_2=0.5)
    lift_vector = _node(group, "ShaderNodeCombineXYZ", "Shard Image Lift Vector", 1000, -360)
    translate = _node(group, "GeometryNodeTranslateInstances", "Lift Shards From Image", 740, 430)
    links.new(lift_half.outputs[0], lift_vector.inputs["Z"])
    links.new(rotate.outputs["Instances"], translate.inputs["Instances"])
    links.new(lift_vector.outputs[0], translate.inputs["Translation"])

    join = _node(group, "GeometryNodeJoinGeometry", "Join Plane and Paper Shards", 1000, 430)
    join["fbp_preserve_unmasked_geometry"] = True
    links.new(inp.outputs["Geometry"], join.inputs["Geometry"])
    links.new(translate.outputs["Instances"], join.inputs["Geometry"])
    links.new(join.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_instancing_contract_version"] = 4
    group["fbp_alpha_geometry_contract_version"] = 2
    group["fbp_effect_contract_version"] = 3
    return group


def _create_sphere_screen(name):
    """Sample an image onto an efficient matrix of selectable solid instances."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Viewport Columns", "INPUT", "NodeSocketInt", default=24, minimum=2, maximum=512)
    _socket(group, "Viewport Rows", "INPUT", "NodeSocketInt", default=14, minimum=2, maximum=512)
    _socket(group, "Render Columns", "INPUT", "NodeSocketInt", default=64, minimum=2, maximum=1024)
    _socket(group, "Render Rows", "INPUT", "NodeSocketInt", default=36, minimum=2, maximum=1024)
    _socket(group, "Shape", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=3)
    _socket(group, "Solid Scale", "INPUT", "NodeSocketFloat", default=0.82, minimum=0.01, maximum=4.0)
    _socket(group, "Luminance Size", "INPUT", "NodeSocketFloat", default=0.5, minimum=-1.0, maximum=1.0)
    _socket(group, "Sphere Detail", "INPUT", "NodeSocketInt", default=1, minimum=1, maximum=5)
    _socket(group, "Depth", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0)
    _socket(group, "Depth Mode", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=3)
    _socket(group, "Depth Image", "INPUT", "NodeSocketImage")
    _socket(group, "Flicker", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Show Source", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Solid Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    is_viewport = _node(group, "GeometryNodeIsViewport", "Image Solids Is Viewport", -1900, 780)
    columns = _node(group, "GeometryNodeSwitch", "Image Solids Columns", -1680, 820)
    rows = _node(group, "GeometryNodeSwitch", "Image Solids Rows", -1680, 640)
    for switch in (columns, rows):
        switch.input_type = "INT"
        links.new(is_viewport.outputs["Is Viewport"], switch.inputs["Switch"])
    links.new(inp.outputs["Render Columns"], columns.inputs["False"])
    links.new(inp.outputs["Viewport Columns"], columns.inputs["True"])
    links.new(inp.outputs["Render Rows"], rows.inputs["False"])
    links.new(inp.outputs["Viewport Rows"], rows.inputs["True"])

    plane, pieces = _plane_and_pieces(group, inp.outputs["Geometry"], prefix="Image Solids", x=-2600, y=360)
    bbox = _node(group, "GeometryNodeBoundBox", "Image Solids Bounds", -1900, 360)
    size = _vector_math(group, "SUBTRACT", "Image Solids Size", -1680, 380, bbox.outputs["Max"], bbox.outputs["Min"])
    center_add = _vector_math(group, "ADD", "Image Solids Center Sum", -1680, 220, bbox.outputs["Max"], bbox.outputs["Min"])
    center = _vector_math(group, "SCALE", "Image Solids Center", -1460, 220, center_add.outputs[0])
    center.inputs[3].default_value = 0.5
    separate_size = _node(group, "ShaderNodeSeparateXYZ", "Image Solids Size Components", -1460, 420)
    safe_width = _math(group, "MAXIMUM", "Image Solids Safe Width", -1240, 500, value_1=separate_size.outputs["X"], value_2=0.0001)
    safe_height = _math(group, "MAXIMUM", "Image Solids Safe Height", -1240, 340, value_1=separate_size.outputs["Y"], value_2=0.0001)
    cell_width = _math(group, "DIVIDE", "Image Solids Cell Width", -1020, 500, safe_width.outputs[0], columns.outputs["Output"])
    cell_height = _math(group, "DIVIDE", "Image Solids Cell Height", -1020, 340, safe_height.outputs[0], rows.outputs["Output"])
    grid_width = _math(group, "SUBTRACT", "Image Solids Grid Width", -800, 500, safe_width.outputs[0], cell_width.outputs[0])
    grid_height = _math(group, "SUBTRACT", "Image Solids Grid Height", -800, 340, safe_height.outputs[0], cell_height.outputs[0])
    grid = _node(group, "GeometryNodeMeshGrid", "Image Solids Grid", -560, 420)
    transform_grid = _node(group, "GeometryNodeTransform", "Center Image Solids Grid", -320, 420)
    points = _node(group, "GeometryNodeMeshToPoints", "Image Solids Points", -80, 420)
    links.new(plane, bbox.inputs["Geometry"])
    links.new(size.outputs[0], separate_size.inputs[0])
    links.new(grid_width.outputs[0], grid.inputs["Size X"])
    links.new(grid_height.outputs[0], grid.inputs["Size Y"])
    links.new(columns.outputs["Output"], grid.inputs["Vertices X"])
    links.new(rows.outputs["Output"], grid.inputs["Vertices Y"])
    links.new(grid.outputs["Mesh"], transform_grid.inputs["Geometry"])
    links.new(center.outputs[0], transform_grid.inputs["Translation"])
    links.new(transform_grid.outputs["Geometry"], points.inputs["Mesh"])

    # Each solid reads the image where it stands on the surface.
    on_surface, uv, rise = _surface_below(group, plane, bbox, prefix="Image Solids", x=-200, y=-60)

    image = _node(group, "GeometryNodeImageTexture", "Image Solids Source Image", 1080, 20)
    image["fbp_alpha_image_node"] = True
    try:
        image.extension = "EXTEND"
        image.interpolation = "Closest"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(uv, image.inputs["Vector"])
    depth_image = _node(group, "GeometryNodeImageTexture", "Image Solids Custom Depth", 1080, -220)
    try:
        depth_image.extension = "EXTEND"
        depth_image.interpolation = "Linear"
        depth_image.image_user.use_auto_refresh = True
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(inp.outputs["Depth Image"], depth_image.inputs["Image"])
    links.new(uv, depth_image.inputs["Vector"])
    visible = _math(group, "GREATER_THAN", "Image Solids Visible", 1300, -120, image.outputs["Alpha"], inp.outputs["Alpha Threshold"])
    visible = _math(group, "MULTIPLY", "Image Solids On Surface", 1510, -120, visible.outputs[0], on_surface)

    depth_metric, source_luminance = _image_depth_metric(
        group, image.outputs["Color"], depth_image.outputs["Color"], inp.outputs["Depth Mode"],
        prefix="Image Solids", x=1300, y=40,
    )
    depth = _math(group, "MULTIPLY", "Image Solids Depth", 1510, 160, depth_metric, inp.outputs["Depth"])
    depth = _math(group, "ADD", "Image Solids Depth On Surface", 1620, 260, depth.outputs[0], rise)
    depth_offset = _node(group, "ShaderNodeCombineXYZ", "Image Solids Depth Offset", 1720, 160)
    set_position = _node(group, "GeometryNodeSetPosition", "Image Solids Relief", 1940, 420)
    links.new(depth.outputs[0], depth_offset.inputs["Z"])
    links.new(points.outputs["Points"], set_position.inputs["Geometry"])
    links.new(depth_offset.outputs[0], set_position.inputs["Offset"])

    noise = _node(group, "ShaderNodeTexWhiteNoise", "Image Solids Flicker", 1300, -360)
    noise.noise_dimensions = "4D"
    noise_center = _math(group, "SUBTRACT", "Centered Solid Flicker", 1510, -360, value_1=noise.outputs["Value"], value_2=0.5)
    noise_double = _math(group, "MULTIPLY", "Full Solid Flicker", 1720, -360, value_1=noise_center.outputs[0], value_2=2.0)
    noise_amount = _math(group, "MULTIPLY", "Solid Flicker Amount", 1930, -360, noise_double.outputs[0], inp.outputs["Flicker"])
    brightness = _math(group, "ADD", "Solid Flicker Brightness", 2140, -360, value_1=noise_amount.outputs[0], value_2=1.0)
    color_scale = _vector_math(group, "SCALE", "Image Solids Animated Color", 2350, -100, value_1=image.outputs["Color"], value_4=brightness.outputs[0])
    links.new(uv, noise.inputs["Vector"])
    links.new(inp.outputs["Phase"], noise.inputs["W"])

    store_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Image Solids Color", 2180, 420)
    store_color.data_type = "FLOAT_COLOR"
    store_color.domain = "POINT"
    store_color.inputs["Name"].default_value = "fbp_sphere_screen_color"
    links.new(set_position.outputs["Geometry"], store_color.inputs["Geometry"])
    links.new(color_scale.outputs[0], store_color.inputs["Value"])
    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Image Solids UV", 2390, 420)
    store_uv.data_type = "FLOAT_VECTOR"
    store_uv.domain = "POINT"
    store_uv.inputs["Name"].default_value = "fbp_sphere_screen_uv"
    links.new(store_color.outputs["Geometry"], store_uv.inputs["Geometry"])
    links.new(uv, store_uv.inputs["Value"])

    cell_size = _math(group, "MINIMUM", "Image Solids Cell Size", -560, 100, cell_width.outputs[0], cell_height.outputs[0])
    radius_half = _math(group, "MULTIPLY", "Image Solids Half Cell", -340, 100, value_1=cell_size.outputs[0], value_2=0.5)
    radius = _math(group, "MULTIPLY", "Image Solids Radius", -120, 100, radius_half.outputs[0], inp.outputs["Solid Scale"])
    sphere = _node(group, "GeometryNodeMeshIcoSphere", "Image Solid Sphere", 120, 160)
    links.new(radius.outputs[0], sphere.inputs["Radius"])
    links.new(inp.outputs["Sphere Detail"], sphere.inputs["Subdivisions"])
    diameter = _math(group, "MULTIPLY", "Image Solid Diameter", 120, -20, value_1=radius.outputs[0], value_2=2.0)
    solid_size = _node(group, "ShaderNodeCombineXYZ", "Image Solid Size", 340, -20)
    cube = _node(group, "GeometryNodeMeshCube", "Image Solid Cube", 560, 20)
    cylinder = _node(group, "GeometryNodeMeshCylinder", "Image Solid Cylinder", 560, -160)
    cone = _node(group, "GeometryNodeMeshCone", "Image Solid Cone", 560, -360)
    cylinder.inputs["Vertices"].default_value = 12
    cylinder.inputs["Side Segments"].default_value = 1
    cylinder.inputs["Fill Segments"].default_value = 1
    cone.inputs["Vertices"].default_value = 12
    cone.inputs["Side Segments"].default_value = 1
    cone.inputs["Fill Segments"].default_value = 1
    cone.inputs["Radius Top"].default_value = 0.0
    for axis in ("X", "Y", "Z"):
        links.new(diameter.outputs[0], solid_size.inputs[axis])
    links.new(solid_size.outputs[0], cube.inputs["Size"])
    links.new(radius.outputs[0], cylinder.inputs["Radius"])
    links.new(diameter.outputs[0], cylinder.inputs["Depth"])
    links.new(radius.outputs[0], cone.inputs["Radius Bottom"])
    links.new(diameter.outputs[0], cone.inputs["Depth"])
    selected_geometry = sphere.outputs["Mesh"]
    for shape_index, candidate, label in (
        (1, cube.outputs["Mesh"], "Cube"),
        (2, cylinder.outputs["Mesh"], "Cylinder"),
        (3, cone.outputs["Mesh"], "Cone"),
    ):
        is_shape = _math(group, "COMPARE", f"Image Solids Select {label}", 800, 160 - shape_index * 160, inp.outputs["Shape"])
        is_shape.inputs[1].default_value = float(shape_index)
        epsilon = _input(is_shape, "Epsilon", 2)
        if epsilon is not None:
            epsilon.default_value = 0.1
        switch = _node(group, "GeometryNodeSwitch", f"Image Solids {label}", 1020, 160 - shape_index * 120)
        switch.input_type = "GEOMETRY"
        links.new(is_shape.outputs[0], switch.inputs["Switch"])
        links.new(selected_geometry, switch.inputs["False"])
        links.new(candidate, switch.inputs["True"])
        selected_geometry = switch.outputs["Output"]
    material = _node(group, "GeometryNodeSetMaterial", "Image Solids Material", 1260, 100)
    links.new(selected_geometry, material.inputs["Geometry"])
    links.new(inp.outputs["Solid Material"], material.inputs["Material"])
    instance = _node(group, "GeometryNodeInstanceOnPoints", "Instance Image Solids", 2580, 420)
    links.new(store_uv.outputs["Geometry"], instance.inputs["Points"])
    links.new(visible.outputs[0], instance.inputs["Selection"])
    links.new(material.outputs["Geometry"], instance.inputs["Instance"])
    centered_size_luminance = _math(group, "SUBTRACT", "Centered Solid Size Luminance", 2140, -540, value_1=source_luminance, value_2=0.5)
    signed_size_luminance = _math(group, "MULTIPLY", "Signed Solid Size Luminance", 2350, -540, value_1=centered_size_luminance.outputs[0], value_2=2.0)
    size_response = _math(group, "MULTIPLY", "Solid Luminance Size Response", 2560, -540, signed_size_luminance.outputs[0], inp.outputs["Luminance Size"])
    size_factor = _math(group, "ADD", "Solid Luminance Size", 2770, -540, value_1=size_response.outputs[0], value_2=1.0)
    safe_size = _math(group, "MAXIMUM", "Safe Solid Luminance Size", 2980, -540, value_1=size_factor.outputs[0], value_2=0.05)
    size_vector = _node(group, "ShaderNodeCombineXYZ", "Solid Luminance Scale", 3190, -540)
    for axis in ("X", "Y", "Z"):
        links.new(safe_size.outputs[0], size_vector.inputs[axis])
    links.new(size_vector.outputs[0], instance.inputs["Scale"])

    source_switch = _node(group, "GeometryNodeSwitch", "Show Image Solids Source", 2580, 160)
    source_switch.input_type = "GEOMETRY"
    links.new(inp.outputs["Show Source"], source_switch.inputs["Switch"])
    links.new(plane, source_switch.inputs["True"])
    join = _node(group, "GeometryNodeJoinGeometry", "Image Solids Output", 2820, 380)
    links.new(source_switch.outputs["Output"], join.inputs["Geometry"])
    links.new(instance.outputs["Instances"], join.inputs["Geometry"])
    links.new(pieces, join.inputs["Geometry"])
    links.new(join.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_instancing_contract_version"] = 1
    group["fbp_effect_contract_version"] = 2
    group["fbp_image_geometry_contract_version"] = 1
    return group


def _create_image_relief(name):
    """Displace the UV-preserving source mesh from image-derived depth."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=5, minimum=0, maximum=8)
    _socket(group, "Depth", "INPUT", "NodeSocketFloat", default=0.12, minimum=-10.0, maximum=10.0)
    _socket(group, "Midlevel", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Depth Mode", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=3)
    _socket(group, "Depth Image", "INPUT", "NodeSocketImage")
    _socket(group, "Smooth", "INPUT", "NodeSocketFloat", default=0.35, minimum=0.0, maximum=1.0)
    _socket(group, "Smooth Iterations", "INPUT", "NodeSocketInt", default=4, minimum=0, maximum=64)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    remeshed = _aspect_remesh(
        group, inp.outputs["Geometry"], inp.outputs["Subdivision"],
        prefix="Image Relief", x=-4600, y=620, triangulate=True,
    )
    named_uv = _node(group, "GeometryNodeInputNamedAttribute", "Image Relief UVMap", -1280, -40)
    named_uv.data_type = "FLOAT_VECTOR"
    named_uv.inputs["Name"].default_value = "UVMap"
    image = _node(group, "GeometryNodeImageTexture", "Image Relief Source", -1040, -20)
    image["fbp_alpha_image_node"] = True
    custom = _node(group, "GeometryNodeImageTexture", "Image Relief Custom Depth", -1040, -260)
    try:
        image.extension = "EXTEND"
        image.interpolation = "Linear"
        custom.extension = "EXTEND"
        custom.interpolation = "Linear"
        custom.image_user.use_auto_refresh = True
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(named_uv.outputs["Attribute"], image.inputs["Vector"])
    links.new(named_uv.outputs["Attribute"], custom.inputs["Vector"])
    links.new(inp.outputs["Depth Image"], custom.inputs["Image"])

    depth_metric, _source_luminance = _image_depth_metric(
        group, image.outputs["Color"], custom.outputs["Color"], inp.outputs["Depth Mode"],
        prefix="Image Relief", x=-760, y=-40,
    )
    blur = _node(group, "GeometryNodeBlurAttribute", "Smooth Image Relief Depth", 80, -40)
    blur.data_type = "FLOAT"
    inverse_smooth = _math(group, "SUBTRACT", "Image Relief Original Weight", 80, -280, value_1=1.0, value_2=inp.outputs["Smooth"])
    original_depth = _math(group, "MULTIPLY", "Image Relief Original Depth", 300, -180, depth_metric, inverse_smooth.outputs[0])
    blurred_depth = _math(group, "MULTIPLY", "Image Relief Smoothed Depth", 300, -40, blur.outputs["Value"], inp.outputs["Smooth"])
    blended_depth = _math(group, "ADD", "Image Relief Blended Depth", 520, -100, original_depth.outputs[0], blurred_depth.outputs[0])
    smooth_enabled = _math(group, "GREATER_THAN", "Image Relief Smooth Enabled", 520, -300, value_1=inp.outputs["Smooth"], value_2=0.000001)
    iterations_enabled = _math(group, "GREATER_THAN", "Image Relief Smooth Iterations Enabled", 520, -420, value_1=inp.outputs["Smooth Iterations"], value_2=0.5)
    smooth_active = _math(group, "MULTIPLY", "Image Relief Smoothing Active", 740, -360, smooth_enabled.outputs[0], iterations_enabled.outputs[0])
    smooth_switch = _node(group, "GeometryNodeSwitch", "Image Relief Smoothed Depth Switch", 740, -140)
    smooth_switch.input_type = "FLOAT"
    centered = _math(group, "SUBTRACT", "Image Relief Midlevel", 520, -20, smooth_switch.outputs["Output"], inp.outputs["Midlevel"])
    displacement = _math(group, "MULTIPLY", "Image Relief Depth", 740, -20, centered.outputs[0], inp.outputs["Depth"])
    offset = _node(group, "ShaderNodeCombineXYZ", "Image Relief Offset", 960, -20)
    visible = _math(group, "GREATER_THAN", "Image Relief Alpha", 740, -220, image.outputs["Alpha"], inp.outputs["Alpha Threshold"])
    set_position = _node(group, "GeometryNodeSetPosition", "Displace Image Relief", 1180, 340)
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Image Relief Shading", 1400, 340)
    links.new(depth_metric, blur.inputs["Value"])
    links.new(inp.outputs["Smooth Iterations"], blur.inputs["Iterations"])
    links.new(smooth_active.outputs[0], smooth_switch.inputs["Switch"])
    links.new(depth_metric, smooth_switch.inputs["False"])
    links.new(blended_depth.outputs[0], smooth_switch.inputs["True"])
    links.new(displacement.outputs[0], offset.inputs["Z"])
    links.new(remeshed, set_position.inputs["Geometry"])
    links.new(visible.outputs[0], set_position.inputs["Selection"])
    links.new(offset.outputs[0], set_position.inputs["Offset"])
    links.new(set_position.outputs["Geometry"], smooth.inputs["Mesh"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Mesh"], out.inputs["Geometry"])
    group["fbp_image_relief_contract_version"] = 3
    group["fbp_image_geometry_contract_version"] = 1
    return group


def _create_glass(name):
    """Split the plane into triangles that break apart with one Shatter slider.

    Shards lays a jittered triangle grid over the plane; Impact lays rings and
    spokes around the impact point, with the outer ring on the plane border so
    the triangles always tile the whole image. The triangles are raycast onto
    the source for their UVs and material, so they keep showing the image and
    every image effect below. Shatter then opens the pieces in order, from the
    impact point outwards (Spread 1) or at random (Spread 0).
    """
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Pattern", "INPUT", "NodeSocketInt", default=1, minimum=0, maximum=1)
    _socket(group, "Pieces", "INPUT", "NodeSocketInt", default=12, minimum=2, maximum=128)
    _socket(group, "Irregularity", "INPUT", "NodeSocketFloat", default=0.75, minimum=0.0, maximum=1.0)
    _socket(group, "Shatter", "INPUT", "NodeSocketFloat", default=0.45, minimum=0.0, maximum=1.0)
    _socket(group, "Impact X", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Impact Y", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Spread", "INPUT", "NodeSocketFloat", default=0.75, minimum=0.0, maximum=1.0)
    _socket(group, "Gap", "INPUT", "NodeSocketFloat", default=0.12, minimum=0.0, maximum=0.9)
    _socket(group, "Explode", "INPUT", "NodeSocketFloat", default=0.15, minimum=0.0, maximum=10.0)
    _socket(group, "Depth", "INPUT", "NodeSocketFloat", default=0.2, minimum=-10.0, maximum=10.0)
    _socket(group, "Fall", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0)
    _socket(group, "Spin", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, maximum=10.0)
    _socket(group, "Thickness", "INPUT", "NodeSocketFloat", default=0.01, minimum=0.0, maximum=10.0)
    _socket(group, "Seed", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.02, minimum=0.0, maximum=1.0)
    _socket(group, "Glass Surface", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Glass Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    def op(operation, label, x, y, a=None, b=None, c=None, value_1=None, value_2=None, value_3=None):
        node = _math(group, operation, f"Broken Glass {label}", x, y, value_1=value_1, value_2=value_2)
        if value_3 is not None:
            node.inputs[2].default_value = value_3
        for slot, socket in enumerate((a, b, c)):
            if socket is not None:
                links.new(socket, node.inputs[slot])
        return node.outputs[0]

    def vmath(operation, label, x, y, a=None, b=None, scale=None):
        node = _vector_math(group, operation, f"Broken Glass {label}", x, y)
        if a is not None:
            links.new(a, node.inputs[0])
        if b is not None:
            links.new(b, node.inputs[1])
        if scale is not None:
            links.new(scale, node.inputs["Scale"])
        return node.outputs["Value" if operation == "LENGTH" else "Vector"]

    def combine(label, x, y, cx=None, cy=None, cz=None):
        node = _node(group, "ShaderNodeCombineXYZ", f"Broken Glass {label}", x, y)
        for axis, socket in (("X", cx), ("Y", cy), ("Z", cz)):
            if socket is not None:
                links.new(socket, node.inputs[axis])
        return node.outputs[0]

    def separate(label, x, y, vector):
        node = _node(group, "ShaderNodeSeparateXYZ", f"Broken Glass {label}", x, y)
        links.new(vector, node.inputs[0])
        return node.outputs

    def switch(input_type, label, x, y, condition, false, true):
        node = _node(group, "GeometryNodeSwitch", f"Broken Glass {label}", x, y)
        node.input_type = input_type
        links.new(condition, node.inputs["Switch"])
        links.new(false, node.inputs["False"])
        links.new(true, node.inputs["True"])
        return node.outputs["Output"]

    def random_vector(label, x, y, identifier, seed, minimum=(0.0, 0.0, 0.0), maximum=(1.0, 1.0, 1.0)):
        node = _node(group, "FunctionNodeRandomValue", f"Broken Glass {label}", x, y)
        node.data_type = "FLOAT_VECTOR"
        _input(node, "Min", 0).default_value = minimum
        _input(node, "Max", 1).default_value = maximum
        links.new(identifier, _input(node, "ID", 7))
        links.new(seed, _input(node, "Seed", 8))
        return _output(node, "Value", 0)

    def on_domain(domain, data_type, label, x, y, value):
        node = _node(group, "GeometryNodeFieldOnDomain", f"Broken Glass {label}", x, y)
        node.domain = domain
        node.data_type = data_type
        links.new(value, _input(node, "Value"))
        return _output(node, "Value")

    def store(data_type, domain, attribute, label, x, y, geometry, value):
        node = _node(group, "GeometryNodeStoreNamedAttribute", f"Broken Glass {label}", x, y)
        node.data_type = data_type
        node.domain = domain
        node.inputs["Name"].default_value = attribute
        links.new(geometry, node.inputs["Geometry"])
        links.new(value, node.inputs["Value"])
        return node.outputs["Geometry"]

    def named(data_type, attribute, label, x, y):
        node = _node(group, "GeometryNodeInputNamedAttribute", f"Broken Glass {label}", x, y)
        node.data_type = data_type
        node.inputs["Name"].default_value = attribute
        return node.outputs["Attribute"]

    # Plane frame: bounds, impact point and the distance to its farthest corner.
    bounds = _node(group, "GeometryNodeBoundBox", "Broken Glass Plane Bounds", -5200, 600)
    links.new(inp.outputs["Geometry"], bounds.inputs["Geometry"])
    lower = separate("Plane Minimum", -4980, 700, bounds.outputs["Min"])
    upper = separate("Plane Maximum", -4980, 500, bounds.outputs["Max"])
    width = op("MAXIMUM", "Plane Width", -4760, 760, op("SUBTRACT", "Raw Width", -4980, 900, upper["X"], lower["X"]), value_2=1.0e-6)
    height = op("MAXIMUM", "Plane Height", -4760, 600, op("SUBTRACT", "Raw Height", -4980, 300, upper["Y"], lower["Y"]), value_2=1.0e-6)
    margin = op(
        "MAXIMUM", "Ray Margin", -4540, 360,
        op("MULTIPLY", "Ray Margin Scale", -4760, 360, op("MAXIMUM", "Long Side", -4980, 360, width, height), value_2=0.001),
        value_2=1.0e-4,
    )
    ray_start = op("ADD", "Ray Start", -4320, 420, upper["Z"], margin)
    ray_length = op(
        "ADD", "Ray Length", -4100, 360,
        op("SUBTRACT", "Plane Depth", -4320, 300, upper["Z"], lower["Z"]),
        op("MULTIPLY", "Double Ray Margin", -4320, 200, margin, value_2=2.0),
    )
    impact_x = op("MULTIPLY_ADD", "Impact Plane X", -4760, 1000, width, inp.outputs["Impact X"], lower["X"])
    impact_y = op("MULTIPLY_ADD", "Impact Plane Y", -4760, 900, height, inp.outputs["Impact Y"], lower["Y"])
    impact = combine("Impact Point", -4540, 960, impact_x, impact_y, lower["Z"])
    reach = vmath(
        "LENGTH", "Farthest Corner", -4100, 1000,
        vmath(
            "MAXIMUM", "Corner Reach", -4320, 1120,
            vmath("SUBTRACT", "Reach To Minimum", -4540, 1200, impact, bounds.outputs["Min"]),
            vmath("SUBTRACT", "Reach To Maximum", -4540, 1100, bounds.outputs["Max"], impact),
        ),
    )
    reach = op("MAXIMUM", "Safe Reach", -3880, 1000, reach, value_2=1.0e-6)
    pieces = op("MAXIMUM", "Safe Pieces", -4760, 1300, inp.outputs["Pieces"], value_2=2.0)
    irregular = op("MULTIPLY", "Jitter Amount", -4760, 1420, inp.outputs["Irregularity"], value_2=0.8)
    position = _node(group, "GeometryNodeInputPosition", "Broken Glass Position", -4320, 1500).outputs["Position"]
    index = _node(group, "GeometryNodeInputIndex", "Broken Glass Index", -4320, 1600).outputs["Index"]

    # Shards: a jittered grid of square-ish cells; border vertices only slide
    # along the border, so the triangles still cover the whole plane.
    cell = op("DIVIDE", "Grid Cell", -4100, 1800, op("MAXIMUM", "Grid Long Side", -4320, 1800, width, height), pieces)
    columns = op("MAXIMUM", "Grid Columns", -3660, 1880, op("ROUND", "Round Columns", -3880, 1880, op("DIVIDE", "Raw Columns", -4100, 1950, width, cell)), value_2=1.0)
    rows = op("MAXIMUM", "Grid Rows", -3660, 1720, op("ROUND", "Round Rows", -3880, 1720, op("DIVIDE", "Raw Rows", -4100, 1650, height, cell)), value_2=1.0)
    grid = _node(group, "GeometryNodeMeshGrid", "Broken Glass Shard Grid", -3440, 1800)
    links.new(width, grid.inputs["Size X"])
    links.new(height, grid.inputs["Size Y"])
    links.new(op("ADD", "Grid Vertices X", -3440, 2000, columns, value_2=1.0), grid.inputs["Vertices X"])
    links.new(op("ADD", "Grid Vertices Y", -3440, 1600, rows, value_2=1.0), grid.inputs["Vertices Y"])
    grid_x, grid_y = separate("Grid Position", -3440, 1400, position)[:2]
    edge_tolerance = op("MULTIPLY", "Border Tolerance", -3220, 1300, cell, value_2=0.01)
    border_margin = op("MULTIPLY", "Border Margin", -3220, 1000, edge_tolerance, value_2=-1.0)
    free_x = op(
        "LESS_THAN", "Free X", -3000, 1450,
        op("ABSOLUTE", "Grid Distance X", -3220, 1500, grid_x),
        op("MULTIPLY_ADD", "Inner Half Width", -3220, 1400, width, None, border_margin, value_2=0.5),
    )
    free_y = op(
        "LESS_THAN", "Free Y", -3000, 1250,
        op("ABSOLUTE", "Grid Distance Y", -3220, 1200, grid_y),
        op("MULTIPLY_ADD", "Inner Half Height", -3220, 1100, height, None, border_margin, value_2=0.5),
    )
    grid_jitter = random_vector(
        "Grid Jitter", -3000, 1650, index, inp.outputs["Seed"],
        minimum=(-0.5, -0.5, 0.0), maximum=(0.5, 0.5, 0.0),
    )
    jitter_x, jitter_y = separate("Grid Jitter Components", -2780, 1650, grid_jitter)[:2]
    grid_offset_x = op("MULTIPLY", "Grid Offset X", -2340, 1500, op("MULTIPLY", "Grid Jitter X", -2560, 1550, jitter_x, op("DIVIDE", "Cell Width", -2780, 1450, width, columns)), free_x)
    grid_offset_y = op("MULTIPLY", "Grid Offset Y", -2340, 1300, op("MULTIPLY", "Grid Jitter Y", -2560, 1350, jitter_y, op("DIVIDE", "Cell Height", -2780, 1250, height, rows)), free_y)
    centre_x = op("MULTIPLY", "Plane Center X", -3660, 1100, op("ADD", "Plane Span X", -3880, 1100, lower["X"], upper["X"]), value_2=0.5)
    centre_y = op("MULTIPLY", "Plane Center Y", -3660, 1000, op("ADD", "Plane Span Y", -3880, 1000, lower["Y"], upper["Y"]), value_2=0.5)
    grid_position = combine(
        "Shard Grid Position", -1900, 1500,
        op("MULTIPLY_ADD", "Shard X", -2120, 1560, grid_offset_x, irregular, op("ADD", "Grid Center X", -2340, 1700, grid_x, centre_x)),
        op("MULTIPLY_ADD", "Shard Y", -2120, 1400, grid_offset_y, irregular, op("ADD", "Grid Center Y", -2340, 1150, grid_y, centre_y)),
        ray_start,
    )
    place_grid = _node(group, "GeometryNodeSetPosition", "Broken Glass Place Shard Grid", -1680, 1800)
    links.new(grid.outputs["Mesh"], place_grid.inputs["Geometry"])
    links.new(grid_position, place_grid.inputs["Position"])
    grid_triangles = _node(group, "GeometryNodeTriangulate", "Broken Glass Shard Triangles", -1460, 1800)
    grid_triangles.inputs["Quad Method"].default_value = "Shortest Diagonal"
    links.new(place_grid.outputs["Geometry"], grid_triangles.inputs["Mesh"])

    # Impact: spokes are spread over the border side by side, so the four
    # corners are always spoke ends and the outer ring is the plane outline.
    ring_count = op("MAXIMUM", "Ring Count", -3880, 2600, op("ROUND", "Round Rings", -4100, 2600, op("MULTIPLY", "Raw Rings", -4320, 2600, pieces, value_2=0.5)), value_2=2.0)
    spoke_target = op("MAXIMUM", "Spoke Target", -4100, 2400, op("MULTIPLY", "Raw Spokes", -4320, 2400, pieces, value_2=1.6), value_2=8.0)
    perimeter = op("MULTIPLY", "Half Perimeter", -4100, 2200, op("ADD", "Perimeter Sides", -4320, 2200, width, height), value_2=2.0)
    side_x = op("MAXIMUM", "Spokes Along X", -3660, 2400, op("ROUND", "Round Spokes X", -3880, 2400, op("DIVIDE", "Raw Spokes X", -3880, 2300, op("MULTIPLY", "Spoke Share X", -4100, 2300, spoke_target, width), perimeter)), value_2=1.0)
    side_y = op("MAXIMUM", "Spokes Along Y", -3660, 2200, op("ROUND", "Round Spokes Y", -3880, 2200, op("DIVIDE", "Raw Spokes Y", -3880, 2100, op("MULTIPLY", "Spoke Share Y", -4100, 2100, spoke_target, height), perimeter)), value_2=1.0)
    end_bottom = side_x
    end_right = op("ADD", "Right Side End", -3440, 2300, side_x, side_y)
    end_top = op("ADD", "Top Side End", -3220, 2300, end_right, side_x)
    spokes = op("ADD", "Spoke Count", -3000, 2300, end_top, side_y)
    radial = _node(group, "GeometryNodeMeshGrid", "Broken Glass Impact Grid", -3000, 2600)
    radial.inputs["Size X"].default_value = 1.0
    radial.inputs["Size Y"].default_value = 1.0
    links.new(op("ADD", "Impact Vertices X", -3220, 2650, spokes, value_2=1.0), radial.inputs["Vertices X"])
    links.new(op("ADD", "Impact Vertices Y", -3220, 2550, ring_count, value_2=1.0), radial.inputs["Vertices Y"])
    radial_u, radial_v = separate("Impact Grid Position", -3000, 2900, position)[:2]
    # The grid spans -0.5..0.5: u * count + count / 2 is the spoke or ring index.
    spoke = op(
        "MODULO", "Spoke Index", -2560, 3000,
        op("ROUND", "Round Spoke", -2780, 3000, op("MULTIPLY_ADD", "Spoke Coordinate", -3000, 3050, radial_u, spokes, op("MULTIPLY", "Half Spokes", -3220, 3150, spokes, value_2=0.5))),
        spokes,
    )
    ring = op(
        "ROUND", "Ring Index", -2560, 2850,
        op("MULTIPLY_ADD", "Ring Coordinate", -2780, 2850, radial_v, ring_count, op("MULTIPLY", "Half Rings", -3000, 2750, ring_count, value_2=0.5)),
    )
    # The seam column repeats spoke 0, so it gets the same ID and jitter.
    radial_id = op("MULTIPLY_ADD", "Impact Vertex ID", -2340, 2950, ring, None, spoke, value_2=1024.0)
    radial_jitter = random_vector(
        "Impact Jitter", -2120, 3100, radial_id, inp.outputs["Seed"],
        minimum=(-0.5, -0.5, 0.0), maximum=(0.5, 0.5, 0.0),
    )
    radial_jitter_x, radial_jitter_y = separate("Impact Jitter Components", -1900, 3100, radial_jitter)[:2]
    inner_ring = op(
        "MULTIPLY", "Inner Ring", -2120, 2800,
        op("GREATER_THAN", "Past Impact", -2340, 2800, ring, value_2=0.5),
        op("LESS_THAN", "Before Border", -2340, 2700, ring, op("SUBTRACT", "Last Inner Ring", -2560, 2650, ring_count, value_2=0.5)),
    )
    ring_jitter = op("MULTIPLY", "Ring Jitter", -1680, 3000, op("MULTIPLY", "Inner Jitter", -1900, 2900, inner_ring, irregular), radial_jitter_y)
    spoke_jitter = op("MULTIPLY", "Spoke Jitter", -1680, 3200, op("MULTIPLY", "Spoke Jitter Amount", -1900, 3000, inner_ring, irregular), radial_jitter_x)
    spoke_t = op("FLOORED_MODULO", "Spoke Position", -1460, 3200, op("ADD", "Jittered Spoke", -1460, 3300, spoke, spoke_jitter), spokes)
    ring_t = op(
        "ADD", "Jittered Ring", -1460, 2900,
        op("POWER", "Ring Spacing", -1680, 2800, op("DIVIDE", "Ring Fraction", -1900, 2800, ring, ring_count), value_2=1.35),
        op("DIVIDE", "Ring Jitter Scale", -1460, 2800, ring_jitter, ring_count),
    )
    # Border point for spoke position t, walking counter-clockwise from the
    # lower-left corner: bottom, right, top, left.
    border_bottom = combine("Border Bottom", -1240, 3500, op("MULTIPLY_ADD", "Bottom X", -1460, 3500, op("DIVIDE", "Bottom Fraction", -1680, 3500, spoke_t, side_x), width, lower["X"]), lower["Y"])
    border_right = combine("Border Right", -1240, 3350, upper["X"], op("MULTIPLY_ADD", "Right Y", -1460, 3350, op("DIVIDE", "Right Fraction", -1680, 3350, op("SUBTRACT", "Right Step", -1900, 3350, spoke_t, end_bottom), side_y), height, lower["Y"]))
    border_top = combine("Border Top", -1240, 3200, op("SUBTRACT", "Top X", -1460, 3200, upper["X"], op("MULTIPLY", "Top Run", -1680, 3200, op("DIVIDE", "Top Fraction", -1900, 3200, op("SUBTRACT", "Top Step", -2120, 3200, spoke_t, end_right), side_x), width)), upper["Y"])
    border_left = combine("Border Left", -1240, 3050, lower["X"], op("SUBTRACT", "Left Y", -1460, 3050, upper["Y"], op("MULTIPLY", "Left Run", -1680, 3050, op("DIVIDE", "Left Fraction", -1900, 3050, op("SUBTRACT", "Left Step", -2120, 3050, spoke_t, end_top), side_y), height)))
    border = switch(
        "VECTOR", "Border Point", -800, 3300,
        op("LESS_THAN", "On Bottom", -1020, 3500, spoke_t, end_bottom),
        switch(
            "VECTOR", "Border Point Upper", -1020, 3300,
            op("LESS_THAN", "On Right", -1240, 2900, spoke_t, end_right),
            switch("VECTOR", "Border Point Top Or Left", -1020, 3100, op("LESS_THAN", "On Top", -1240, 2800, spoke_t, end_top), border_left, border_top),
            border_right,
        ),
        border_bottom,
    )
    impact_plane = combine("Impact On Plane", -1020, 2700, impact_x, impact_y)
    radial_point = vmath(
        "ADD", "Impact Ring Point", -580, 3000, impact_plane,
        vmath("SCALE", "Impact Ring Offset", -800, 3000, vmath("SUBTRACT", "Impact To Border", -1020, 3000, border, impact_plane), scale=ring_t),
    )
    radial_xy = separate("Impact Ring Components", -360, 3000, radial_point)
    place_radial = _node(group, "GeometryNodeSetPosition", "Broken Glass Place Impact Grid", -140, 2600)
    links.new(radial.outputs["Mesh"], place_radial.inputs["Geometry"])
    links.new(combine("Impact Grid Point", -140, 2900, radial_xy["X"], radial_xy["Y"], ray_start), place_radial.inputs["Position"])
    radial_triangles = _node(group, "GeometryNodeTriangulate", "Broken Glass Impact Triangles", 80, 2600)
    radial_triangles.inputs["Quad Method"].default_value = "Beauty"
    links.new(place_radial.outputs["Geometry"], radial_triangles.inputs["Mesh"])

    use_impact = op("GREATER_THAN", "Use Impact Pattern", 80, 2200, inp.outputs["Pattern"], value_2=0.5)
    pattern = switch("GEOMETRY", "Pattern", 300, 1800, use_impact, grid_triangles.outputs["Mesh"], radial_triangles.outputs["Mesh"])
    projected = _project_planar_mesh(
        group, pattern, inp.outputs["Geometry"], ray_length,
        prefix="Broken Glass", x=-2140, y=600, triangulate=False,
    )
    projected = _keep_crystal_material(group, projected, inp.outputs["Geometry"], prefix="Broken Glass", x=500, y=-900)

    # The impact point collapses its first ring into zero-area triangles.
    area = _node(group, "GeometryNodeInputMeshFaceArea", "Broken Glass Face Area", 2800, 300)
    degenerate = op("LESS_THAN", "Degenerate Faces", 3020, 300, area.outputs["Area"], op("MULTIPLY", "Area Floor", 2800, 150, width, op("MULTIPLY", "Area Floor Scale", 2580, 150, height, value_2=1.0e-7)))
    drop_degenerate = _node(group, "GeometryNodeDeleteGeometry", "Broken Glass Drop Degenerate Faces", 3020, 600)
    drop_degenerate.domain = "FACE"
    links.new(projected, drop_degenerate.inputs["Geometry"])
    links.new(degenerate, drop_degenerate.inputs["Selection"])
    split = _node(group, "GeometryNodeSplitEdges", "Broken Glass Split Pieces", 3240, 600)
    links.new(drop_degenerate.outputs["Geometry"], split.inputs["Mesh"])

    # A piece is removed only when its centre and all its corners are clear.
    uv = named("FLOAT_VECTOR", "UVMap", "UVMap", 3240, 200)
    source = _node(group, "GeometryNodeImageTexture", "Broken Glass Source Image", 3460, 200)
    source["fbp_alpha_image_node"] = True
    try:
        source.extension = "EXTEND"
        source.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(uv, source.inputs["Vector"])
    clear = op("LESS_THAN", "Clear Alpha", 3680, 200, source.outputs["Alpha"], inp.outputs["Alpha Threshold"])
    clear_piece = _node(group, "FunctionNodeBooleanMath", "Broken Glass Clear Piece", 4120, 300)
    clear_piece.operation = "AND"
    links.new(on_domain("POINT", "BOOLEAN", "Clear Corners", 3900, 300, clear), clear_piece.inputs[0])
    links.new(on_domain("FACE", "BOOLEAN", "Clear Centre", 3900, 150, clear), clear_piece.inputs[1])
    drop_clear = _node(group, "GeometryNodeDeleteGeometry", "Broken Glass Drop Clear Pieces", 4120, 600)
    drop_clear.domain = "FACE"
    links.new(split.outputs["Mesh"], drop_clear.inputs["Geometry"])
    links.new(clear_piece.outputs[0], drop_clear.inputs["Selection"])
    geometry = store("FLOAT_COLOR", "POINT", "fbp_glass_color", "Store Glass Color", 4340, 600, drop_clear.outputs["Geometry"], source.outputs["Color"])
    geometry = store("FLOAT", "POINT", "fbp_glass_alpha", "Store Glass Alpha", 4560, 600, geometry, source.outputs["Alpha"])

    # Every corner of a piece carries the piece centre and its random draw,
    # so thickness walls added next move together with their face.
    face_index = on_domain("FACE", "INT", "Piece Index", 4560, 200, index)
    geometry = store("FLOAT_VECTOR", "POINT", "fbp_glass_piece_center", "Store Piece Center", 4780, 600, geometry, on_domain("FACE", "FLOAT_VECTOR", "Piece Center", 4560, 350, position))
    geometry = store("FLOAT_VECTOR", "POINT", "fbp_glass_piece_random", "Store Piece Random", 5000, 600, geometry, random_vector("Piece Random", 4780, 200, face_index, inp.outputs["Seed"]))
    geometry = store("FLOAT_VECTOR", "POINT", "fbp_glass_piece_spin", "Store Piece Spin", 5220, 600, geometry, random_vector(
        "Piece Spin", 5000, 200, op("ADD", "Spin ID", 4780, 50, face_index, value_2=1000003.0), inp.outputs["Seed"],
        minimum=(-1.0, -1.0, -1.0), maximum=(1.0, 1.0, 1.0),
    ))
    thickness = _node(group, "GeometryNodeExtrudeMesh", "Broken Glass Thickness", 5440, 760)
    thickness.mode = "FACES"
    links.new(geometry, thickness.inputs["Mesh"])
    links.new(combine("Thickness Offset", 5220, 900, cz=inp.outputs["Thickness"]), thickness.inputs["Offset"])
    back = _node(group, "GeometryNodeFlipFaces", "Broken Glass Back Faces", 5440, 500)
    links.new(geometry, back.inputs["Mesh"])
    # The extrusion moves the faces forward; the source copy, flipped, closes
    # the back so each piece is a solid prism.
    solid = _node(group, "GeometryNodeJoinGeometry", "Broken Glass Solid Pieces", 5660, 700)
    links.new(back.outputs["Mesh"], solid.inputs["Geometry"])
    links.new(thickness.outputs["Mesh"], solid.inputs["Geometry"])
    thick = op("GREATER_THAN", "Has Thickness", 5440, 1000, inp.outputs["Thickness"], value_2=1.0e-6)
    geometry = switch("GEOMETRY", "Thickness Bypass", 5880, 600, thick, geometry, solid.outputs["Geometry"])

    # Shatter: each piece opens over a 35% window that starts later the farther
    # it is from the impact point (Spread) or the higher its random draw.
    center = named("FLOAT_VECTOR", "fbp_glass_piece_center", "Piece Center Attribute", 5660, 0)
    draw = separate("Piece Random Components", 5880, -200, named("FLOAT_VECTOR", "fbp_glass_piece_random", "Piece Random Attribute", 5660, -200))
    spin = named("FLOAT_VECTOR", "fbp_glass_piece_spin", "Piece Spin Attribute", 5660, -400)
    from_impact = vmath("SUBTRACT", "From Impact", 5880, 100, center, impact_plane)
    from_impact_xy = separate("From Impact Components", 6100, 100, from_impact)
    flat_from_impact = combine("Flat From Impact", 6320, 100, from_impact_xy["X"], from_impact_xy["Y"])
    distance = op("MINIMUM", "Impact Distance", 6760, 100, op("DIVIDE", "Relative Distance", 6540, 100, vmath("LENGTH", "Distance To Impact", 6320, 250, flat_from_impact), reach), value_2=1.0)
    order = _node(group, "ShaderNodeMix", "Broken Glass Break Order", 6980, 0)
    order.data_type = "FLOAT"
    links.new(inp.outputs["Spread"], _input(order, "Factor", 0))
    links.new(draw["X"], _input(order, "A", 2))
    links.new(distance, _input(order, "B", 3))
    start = op("MULTIPLY", "Break Start", 7200, 0, _output(order, "Result", 0), value_2=0.65)
    progress = _node(group, "ShaderNodeMapRange", "Broken Glass Piece Progress", 7420, 0)
    progress.interpolation_type = "SMOOTHSTEP"
    progress.clamp = True
    links.new(inp.outputs["Shatter"], progress.inputs["Value"])
    links.new(start, progress.inputs["From Min"])
    links.new(op("ADD", "Break End", 7200, -150, start, value_2=0.35), progress.inputs["From Max"])
    progress = progress.outputs["Result"]

    shrink = op("SUBTRACT", "Piece Scale", 7640, 300, None, op("MULTIPLY", "Piece Gap", 7420, 300, inp.outputs["Gap"], progress), value_1=1.0)
    scaled = vmath("ADD", "Scaled Point", 8080, 400, center, vmath("SCALE", "Scaled Offset", 7860, 400, vmath("SUBTRACT", "Point From Center", 7640, 450, position, center), scale=shrink))
    rotate = _node(group, "ShaderNodeVectorRotate", "Broken Glass Spin Piece", 8300, 400)
    rotate.rotation_type = "EULER_XYZ"
    links.new(scaled, rotate.inputs["Vector"])
    links.new(center, rotate.inputs["Center"])
    links.new(vmath("SCALE", "Piece Rotation", 8080, 200, spin, scale=op("MULTIPLY", "Spin Angle", 7860, 200, op("MULTIPLY", "Spin Radians", 7640, 150, inp.outputs["Spin"], value_2=3.14159265), progress)), rotate.inputs["Rotation"])

    direction = vmath("NORMALIZE", "Explode Direction", 6760, -300, vmath("ADD", "Safe Direction", 6540, -300, flat_from_impact, vmath("SCALE", "Direction Nudge", 6320, -400, spin, scale=op("MULTIPLY", "Nudge Size", 6100, -500, reach, value_2=1.0e-3))))
    explode = op("MULTIPLY", "Explode Distance", 7640, -300, op("MULTIPLY", "Explode Reach", 7420, -300, inp.outputs["Explode"], reach), op("MULTIPLY_ADD", "Explode Variation", 7420, -450, draw["Y"], value_2=0.6, value_3=0.4))
    depth = op("MULTIPLY", "Depth Distance", 7640, -600, op("MULTIPLY", "Depth Reach", 7420, -600, inp.outputs["Depth"], reach), op("MULTIPLY_ADD", "Depth Variation", 7420, -750, draw["Z"], value_2=0.7, value_3=0.3))
    fall = op(
        "MULTIPLY", "Fall Distance", 7640, -900,
        op("MULTIPLY", "Fall Reach", 7420, -900, inp.outputs["Fall"], height),
        op("MULTIPLY_ADD", "Fall Variation", 7420, -1050, draw["X"], value_2=0.5, value_3=0.5),
    )
    progress_squared = op("MULTIPLY", "Fall Progress", 7860, -900, progress, progress)
    travel = vmath(
        "ADD", "Piece Travel", 8300, -300,
        vmath("SCALE", "Explode Offset", 8080, -300, direction, scale=op("MULTIPLY", "Explode Progress", 7860, -300, explode, progress)),
        combine(
            "Lift And Fall", 8080, -600,
            cy=op("MULTIPLY", "Fall Offset", 8080, -900, fall, op("MULTIPLY", "Fall Down", 7860, -1050, progress_squared, value_2=-1.0)),
            cz=op("MULTIPLY", "Depth Offset", 7860, -600, depth, progress),
        ),
    )
    moved = _node(group, "GeometryNodeSetPosition", "Broken Glass Break Pieces", 8520, 600)
    links.new(geometry, moved.inputs["Geometry"])
    links.new(vmath("ADD", "Broken Point", 8520, 300, rotate.outputs["Vector"], travel), moved.inputs["Position"])
    geometry = moved.outputs["Geometry"]
    for attribute in ("fbp_glass_piece_center", "fbp_glass_piece_random", "fbp_glass_piece_spin"):
        remove = _node(group, "GeometryNodeRemoveAttribute", f"Broken Glass Clean {attribute}", 8740, 600)
        remove.inputs["Name"].default_value = attribute
        links.new(geometry, remove.inputs["Geometry"])
        geometry = remove.outputs["Geometry"]

    flat = _node(group, "GeometryNodeSetShadeSmooth", "Broken Glass Flat Shading", 8960, 600)
    flat.inputs["Shade Smooth"].default_value = False
    links.new(geometry, flat.inputs["Mesh"])
    glass = _node(group, "GeometryNodeSetMaterial", "Broken Glass Material", 9180, 400)
    links.new(flat.outputs["Mesh"], glass.inputs["Geometry"])
    links.new(inp.outputs["Glass Material"], glass.inputs["Material"])
    result = switch("GEOMETRY", "Surface", 9400, 600, inp.outputs["Glass Surface"], flat.outputs["Mesh"], glass.outputs["Geometry"])
    links.new(result, out.inputs["Geometry"])
    group["fbp_glass_contract_version"] = 7
    group["fbp_effect_contract_version"] = 3
    group["fbp_image_geometry_contract_version"] = 1
    return group


# Bisection steps of the Crystal silhouette: 6 leave 1/128 of a grid cell.
CRYSTAL_CUT_STEPS = 6
# Front faces of the densest Crystal: 4 ** 10.
CRYSTAL_FACE_BUDGET = 1048576
# Faces that Frame Stack copies in full; heavier slices stay instances.
FRAME_STACK_FACE_BUDGET = 262144
# Edge Width passes to plane units: the bevel the default viewport quality drew
# when the width was still measured in grid cells.
CRYSTAL_EDGE_WIDTH = 0.02


def _create_crystal(name):
    """Create rounded alpha-depth crystal geometry with procedural structure."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=4, minimum=0, maximum=8)
    _socket(group, "Silhouette Detail", "INPUT", "NodeSocketInt", default=2, minimum=0, maximum=4)
    _socket(group, "Depth", "INPUT", "NodeSocketFloat", default=0.14, minimum=-10.0, maximum=10.0)
    _socket(group, "Thickness", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=10.0)
    _socket(group, "Roundness", "INPUT", "NodeSocketFloat", default=0.8, minimum=0.0, maximum=1.0)
    _socket(group, "Edge Pinning", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Blur Iterations", "INPUT", "NodeSocketInt", default=4, minimum=0, maximum=32)
    _socket(group, "Use Influence Map", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Influence Map", "INPUT", "NodeSocketImage")
    _socket(group, "Invert Influence", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Influence Strength", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Texture Type", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=3)
    _socket(group, "Pattern Mode", "INPUT", "NodeSocketInt", default=1, minimum=0, maximum=2)
    _socket(group, "Pattern Scale", "INPUT", "NodeSocketFloat", default=8.0, minimum=0.01, maximum=10000.0)
    _socket(group, "Correct Aspect", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Texture Scale X", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.01, maximum=10000.0)
    _socket(group, "Texture Scale Y", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.01, maximum=10000.0)
    _socket(group, "Pattern Detail", "INPUT", "NodeSocketFloat", default=4.0, minimum=0.0, maximum=64.0)
    _socket(group, "Pattern Strength", "INPUT", "NodeSocketFloat", default=0.035, minimum=-10.0, maximum=10.0)
    _socket(group, "Cell Randomness", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Cell Seed", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2147483647)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Surface Subdivision", "INPUT", "NodeSocketInt", default=1, minimum=0, maximum=2)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Crystal Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links
    internal = "fbp_internal_crystal_"
    uv_name, cut_name = f"{internal}uv", f"{internal}cut"

    def store(data_type, name, label, x, y, geometry, value, selection=None):
        node = _node(group, "GeometryNodeStoreNamedAttribute", label, x, y)
        node.data_type = data_type
        node.domain = "POINT"
        node.inputs["Name"].default_value = name
        links.new(geometry, node.inputs["Geometry"])
        links.new(value, node.inputs["Value"])
        if selection is not None:
            links.new(selection, node.inputs["Selection"])
        return node.outputs["Geometry"]

    def named(data_type, name, label, x, y):
        node = _node(group, "GeometryNodeInputNamedAttribute", label, x, y)
        node.data_type = data_type
        node.inputs["Name"].default_value = name
        return node.outputs["Attribute"]

    def boolean(operation, label, x, y, *values):
        node = _node(group, "FunctionNodeBooleanMath", label, x, y)
        node.operation = operation
        for index, value in enumerate(values):
            links.new(value, node.inputs[index])
        return node.outputs[0]

    def delete(domain, label, x, y, geometry, selection):
        node = _node(group, "GeometryNodeDeleteGeometry", label, x, y)
        node.domain = domain
        links.new(geometry, node.inputs["Geometry"])
        links.new(selection, node.inputs["Selection"])
        return node.outputs["Geometry"]

    def subdivide(label, x, y, mesh, level):
        node = _node(group, "GeometryNodeSubdivideMesh", label, x, y)
        links.new(mesh, node.inputs["Mesh"])
        links.new(level, node.inputs["Level"])
        return node.outputs["Mesh"]

    def blur_field(data_type, label, x, y, value, iterations, weight=None):
        node = _node(group, "GeometryNodeBlurAttribute", label, x, y)
        node.data_type = data_type
        links.new(value, node.inputs["Value"])
        node.inputs["Iterations"].default_value = iterations
        if weight is not None:
            links.new(weight, node.inputs["Weight"])
        return node.outputs["Value"]

    # The grid is refined to the requested density in two steps. Faces with no
    # painted corner are dropped as soon as the grid is fine enough to see thin
    # strokes (level 8), so a very dense setting never multiplies the
    # transparent canvas.
    coarse_offset = _math(group, "SUBTRACT", "Crystal Coarse Offset", -5060, 420, value_1=inp.outputs["Subdivision"], value_2=1.0)
    coarse_level = _math(group, "MAXIMUM", "Crystal Coarse Level", -4840, 420, value_1=coarse_offset.outputs[0], value_2=0.0)
    coarse_mesh = _aspect_remesh(
        group, inp.outputs["Geometry"], coarse_level.outputs[0],
        # Quads subdivide evenly; aspect balancing avoids stretched cells.
        prefix="Crystal", x=-4600, y=720, triangulate=False,
    )
    # One per-vertex copy of the UVs. The silhouette cut moves it together with
    # the vertices, and the source image is always read through it.
    plane_uv = named("FLOAT_VECTOR", "UVMap", "Crystal Plane UVMap", -4600, 300)
    coarse_mesh = store("FLOAT_VECTOR", uv_name, "Store Crystal UV", -4380, 540, coarse_mesh, plane_uv)
    crystal_uv = named("FLOAT_VECTOR", uv_name, "Crystal UV", -1900, 100)
    source = _node(group, "GeometryNodeImageTexture", "Crystal Source Image", -1660, 140)
    source["fbp_alpha_image_node"] = True
    source["fbp_plane_uv_source_image_node"] = True
    try:
        source.extension = "EXTEND"
        source.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(crystal_uv, source.inputs["Vector"])

    # Optional painted influence. White receives Crystal geometry and optics;
    # black keeps an opaque copy of the source image at the original plane.
    # The explicit switch guarantees full Crystal coverage when no influence
    # map is requested, independent of an unassigned Image socket evaluation.
    influence_image = _node(group, "GeometryNodeImageTexture", "Crystal Influence Map", -1660, -60)
    influence_image["fbp_plane_uv_aux_image_node"] = True
    try:
        influence_image.extension = "EXTEND"
        influence_image.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass
    influence_luma = _vector_math(group, "DOT_PRODUCT", "Crystal Influence Luminance", -1420, -40, influence_image.outputs["Color"])
    influence_luma.inputs[1].default_value = (0.2126, 0.7152, 0.0722)
    influence_with_alpha = _math(group, "MULTIPLY", "Crystal Influence With Alpha", -1180, -40, influence_luma.outputs["Value"], influence_image.outputs["Alpha"])
    influence_low = _math(group, "MAXIMUM", "Crystal Influence Minimum", -940, -40, value_1=influence_with_alpha.outputs[0], value_2=0.0)
    influence_high = _math(group, "MINIMUM", "Crystal Influence Maximum", -700, -40, value_1=influence_low.outputs[0], value_2=1.0)
    influence_inverse = _math(group, "SUBTRACT", "Crystal Inverted Influence", -700, -160, value_1=1.0, value_2=influence_high.outputs[0])
    influence_invert = _node(group, "GeometryNodeSwitch", "Crystal Invert Influence", -460, -40)
    influence_invert.input_type = "FLOAT"
    influence_use = _node(group, "GeometryNodeSwitch", "Crystal Use Influence Map", -220, -40)
    influence_use.input_type = "FLOAT"
    influence_use.inputs["False"].default_value = 1.0
    influence_missing = _math(group, "SUBTRACT", "Crystal Missing Influence", 20, -40, value_1=1.0, value_2=influence_use.outputs["Output"])
    influence_weighted = _math(group, "MULTIPLY", "Crystal Influence Strength", 260, -40, influence_missing.outputs[0], inp.outputs["Influence Strength"])
    effective_influence = _math(group, "SUBTRACT", "Crystal Effective Influence", 500, -40, value_1=1.0, value_2=influence_weighted.outputs[0])
    links.new(inp.outputs["Influence Map"], influence_image.inputs["Image"])
    links.new(crystal_uv, influence_image.inputs["Vector"])
    links.new(inp.outputs["Invert Influence"], influence_invert.inputs["Switch"])
    links.new(influence_high.outputs[0], influence_invert.inputs["False"])
    links.new(influence_inverse.outputs[0], influence_invert.inputs["True"])
    links.new(inp.outputs["Use Influence Map"], influence_use.inputs["Switch"])
    links.new(influence_invert.outputs["Output"], influence_use.inputs["True"])

    alpha_visible = _math(group, "GREATER_THAN", "Crystal Exact Alpha Cutoff", -1420, 120, source.outputs["Alpha"], inp.outputs["Alpha Threshold"]).outputs[0]
    outside = boolean("NOT", "Crystal Outside Alpha", -1200, 120, alpha_visible)

    has_detail = _math(group, "GREATER_THAN", "Crystal Has Edge Detail", -4600, 260, value_1=inp.outputs["Subdivision"], value_2=0.0)
    silhouette_level = _math(group, "ADD", "Crystal Silhouette Detail Level", -4380, 260, has_detail.outputs[0], inp.outputs["Silhouette Detail"])
    # Surface Subdivision refines the grid before it is shaped. It costs a
    # tenth of a Subdivision Surface on the finished relief, and the new
    # vertices sample the image, contour and pattern instead of averaging them.
    detail_level = _math(group, "ADD", "Crystal Surface Detail Level", -4380, 400, silhouette_level.outputs[0], inp.outputs["Surface Subdivision"])
    scan_room = _math(group, "SUBTRACT", "Crystal Scan Level Room", -4380, 100, value_1=8.0, value_2=coarse_level.outputs[0])
    scan_level = _math(group, "MINIMUM", "Crystal Scan Level", -4160, 180, detail_level.outputs[0], scan_room.outputs[0])
    dense_level = _math(group, "SUBTRACT", "Crystal Dense Level", -3940, 180, detail_level.outputs[0], scan_level.outputs[0])
    scanned = subdivide("Refine Crystal Scan Grid", -3940, 540, coarse_mesh, scan_level.outputs[0])
    # The flag is stored per vertex first: read straight from the image, the
    # face selection would test only the centre of each cell.
    scanned = store("BOOLEAN", cut_name, "Mark Transparent Crystal Canvas", -3720, 700, scanned, outside)
    is_cut = named("BOOLEAN", cut_name, "Crystal Cut Vertices", -3280, 300)
    visible_cells = delete("FACE", "Cull Transparent Crystal Canvas", -3720, 540, scanned, is_cut)
    # Each level makes the painted region four times denser. Two past the scan
    # (1024 cells across the canvas) are always allowed; more only while the
    # painted region is small enough for the budget.
    _sample, painted_cells = face_estimate(group, visible_cells, "Crystal Painted", -5060, 1100)
    room = budget_level(group, painted_cells, CRYSTAL_FACE_BUDGET, "Crystal Painted", -3900, 1100, minimum=2.0)
    dense_within = _math(group, "MINIMUM", "Crystal Dense Level Within Budget", -3720, 180, dense_level.outputs[0], room)
    dense = subdivide("Refine Crystal Alpha Region", -3500, 540, visible_cells, dense_within.outputs[0])
    dense = store("BOOLEAN", cut_name, "Mark Crystal Cut Vertices", -3280, 540, dense, outside)
    silhouette = delete("FACE", "Cut Crystal Silhouette", -3060, 540, dense, is_cut)

    # Faces kept on the border still have corners outside the drawing. Slide
    # each of them toward its painted neighbours and stop where the image alpha
    # crosses the cutoff, so the silhouette follows the drawn contour instead
    # of the steps of the grid.
    position = _node(group, "GeometryNodeInputPosition", "Crystal Position", -3280, -60).outputs[0]
    painted = boolean("NOT", "Crystal Painted Vertices", -3060, 300, is_cut)
    nearby = blur_field("FLOAT", "Crystal Painted Neighbours", -2840, 300, painted, 1)
    nearby_wide = blur_field("FLOAT", "Crystal Painted Diagonal Neighbours", -2840, 140, painted, 2)
    has_nearby = _math(group, "GREATER_THAN", "Crystal Has Painted Neighbour", -2620, 300, value_1=nearby, value_2=1.0e-6).outputs[0]

    def painted_target(label, y, value):
        masked = _vector_math(group, "SCALE", f"{label} Painted", -2840, y, value)
        links.new(painted, masked.inputs["Scale"])
        sides = []
        for offset, passes, weight in ((0, 1, nearby), (-160, 2, nearby_wide)):
            total = blur_field("FLOAT_VECTOR", f"{label} Sum {passes}", -2620, y + offset, masked.outputs[0], passes)
            inverse = _math(group, "DIVIDE", f"{label} Weight {passes}", -2620, y + offset - 80, value_1=1.0, value_2=weight)
            mean = _vector_math(group, "SCALE", f"{label} Mean {passes}", -2400, y + offset, total)
            links.new(inverse.outputs[0], mean.inputs["Scale"])
            sides.append(mean.outputs[0])
        switch = _node(group, "GeometryNodeSwitch", f"{label} Target", -2180, y)
        switch.input_type = "VECTOR"
        links.new(has_nearby, switch.inputs["Switch"])
        links.new(sides[0], switch.inputs["True"])
        links.new(sides[1], switch.inputs["False"])
        return switch.outputs["Output"]

    uv_from_name, uv_to_name = f"{internal}uv_from", f"{internal}uv_to"
    position_to_name, slide_name = f"{internal}position_to", f"{internal}slide"
    geometry = store("FLOAT_VECTOR", uv_to_name, "Store Crystal Cut UV Target", -2180, 540, silhouette, painted_target("Crystal Cut UV", -60, crystal_uv), is_cut)
    geometry = store("FLOAT_VECTOR", position_to_name, "Store Crystal Cut Target", -1960, 540, geometry, painted_target("Crystal Cut Position", -460, position), is_cut)
    geometry = store("FLOAT_VECTOR", uv_from_name, "Store Crystal Cut UV Start", -1740, 540, geometry, crystal_uv, is_cut)
    start_slide = _node(group, "ShaderNodeValue", "Crystal Cut Start", -1740, 300)
    start_slide.outputs[0].default_value = 0.5
    geometry = store("FLOAT", slide_name, "Store Crystal Cut Slide", -1520, 540, geometry, start_slide.outputs[0], is_cut)
    slide = named("FLOAT", slide_name, "Crystal Cut Slide", -1520, 300)

    def slid(label, x, y, start, end):
        node = _node(group, "ShaderNodeMix", label, x, y)
        node.data_type = "VECTOR"
        links.new(slide, node.inputs[0])
        links.new(start, node.inputs[4])
        links.new(end, node.inputs[5])
        return node.outputs[1]

    slid_uv = slid("Crystal Cut UV", -1300, 300, named("FLOAT_VECTOR", uv_from_name, "Crystal Cut UV Start", -1520, 160), named("FLOAT_VECTOR", uv_to_name, "Crystal Cut UV End", -1520, 20))
    geometry = store("FLOAT_VECTOR", uv_name, "Start Crystal Cut UV", -1300, 540, geometry, slid_uv, is_cut)
    # Bisection: every step halves the distance left to the contour.
    direction = _math(group, "MULTIPLY_ADD", "Crystal Cut Direction", -1080, 300, value_1=alpha_visible, value_2=-2.0, value_3=1.0)
    for step in range(CRYSTAL_CUT_STEPS):
        x = -1080 + step * 440
        moved = _math(group, "MULTIPLY_ADD", f"Crystal Cut Step {step + 1}", x, 400, value_1=direction.outputs[0], value_2=0.25 * 0.5 ** step, value_3=slide)
        geometry = store("FLOAT", slide_name, f"Slide Crystal Cut {step + 1}", x, 540, geometry, moved.outputs[0], is_cut)
        geometry = store("FLOAT_VECTOR", uv_name, f"Move Crystal Cut UV {step + 1}", x + 220, 540, geometry, slid_uv, is_cut)
    attach = _node(group, "GeometryNodeSetPosition", "Fit Crystal To Contour", 1560, 540)
    links.new(geometry, attach.inputs["Geometry"])
    links.new(is_cut, attach.inputs["Selection"])
    links.new(slid("Crystal Cut Position", 1340, 300, position, named("FLOAT_VECTOR", position_to_name, "Crystal Cut End", 1120, 200)), attach.inputs["Position"])
    geometry = attach.outputs["Geometry"]

    # Even out the cells squeezed by the cut; border vertices stay in place.
    face_count = _node(group, "GeometryNodeInputMeshEdgeNeighbors", "Crystal Edge Faces", 1340, 60)
    border_edge = _math(group, "LESS_THAN", "Crystal Border Edge", 1560, 60, value_1=face_count.outputs["Face Count"], value_2=1.5).outputs[0]

    def on_domain(domain, data_type, label, x, y, value):
        node = _node(group, "GeometryNodeFieldOnDomain", label, x, y)
        node.domain = domain
        node.data_type = data_type
        links.new(value, node.inputs["Value"])
        return node.outputs["Value"]

    border_vertex = on_domain("EDGE", "BOOLEAN", "Crystal Border Vertices", 1780, 60, border_edge)
    interior = boolean("NOT", "Crystal Interior Vertices", 2000, 60, border_vertex)
    relaxed_uv = blur_field("FLOAT_VECTOR", "Crystal Relaxed UV", 2220, 200, crystal_uv, 2, interior)
    relaxed_position = blur_field("FLOAT_VECTOR", "Crystal Relaxed Position", 2220, 20, position, 2, interior)
    target_name = f"{internal}relaxed"
    geometry = store("FLOAT_VECTOR", target_name, "Store Crystal Relaxed Position", 2220, 540, geometry, relaxed_position)
    geometry = store("FLOAT_VECTOR", uv_name, "Relax Crystal UV", 2440, 540, geometry, relaxed_uv)
    relax = _node(group, "GeometryNodeSetPosition", "Relax Crystal Cells", 2660, 540)
    links.new(geometry, relax.inputs["Geometry"])
    links.new(named("FLOAT_VECTOR", target_name, "Crystal Relaxed Target", 2440, 300), relax.inputs["Position"])
    remeshed = relax.outputs["Geometry"]

    # True distance from the cut contour (and from the border of a painted
    # influence map), so the edge profile has the same width at every quality.
    influence_visible = _math(group, "GREATER_THAN", "Crystal Influence Region", -1660, -360, value_1=effective_influence.outputs[0], value_2=1.0e-6).outputs[0]
    influence_edge = on_domain("EDGE", "FLOAT", "Crystal Influence Edge", 2660, -100, influence_visible)
    influence_crossing = boolean(
        "AND", "Crystal Influence Border", 3100, -100,
        _math(group, "GREATER_THAN", "Crystal Influence Edge Starts", 2880, -60, value_1=influence_edge, value_2=0.01).outputs[0],
        _math(group, "LESS_THAN", "Crystal Influence Edge Ends", 2880, -200, value_1=influence_edge, value_2=0.99).outputs[0],
    )
    contour = boolean("AND", "Crystal Contour Edge", 2880, 60, border_edge, is_cut)
    not_contour = boolean("NOT", "Crystal Inner Edge", 3320, 60, boolean("OR", "Crystal Profile Edge", 3100, 60, contour, influence_crossing))
    contour_edges = delete("EDGE", "Keep Crystal Contour", 3540, 300, remeshed, not_contour)
    proximity = _node(group, "GeometryNodeProximity", "Crystal Contour Distance", 3760, 300)
    proximity.target_element = "EDGES"
    links.new(contour_edges, proximity.inputs[0])
    plane_bounds = _node(group, "GeometryNodeBoundBox", "Crystal Plane Bounds", 2880, -400)
    links.new(inp.outputs["Geometry"], plane_bounds.inputs["Geometry"])
    plane_size = _node(group, "ShaderNodeSeparateXYZ", "Crystal Plane Size", 3320, -400)
    links.new(_vector_math(group, "SUBTRACT", "Crystal Plane Extent", 3100, -400, plane_bounds.outputs["Max"], plane_bounds.outputs["Min"]).outputs[0], plane_size.inputs[0])
    plane_area = _math(group, "MULTIPLY", "Crystal Plane Area", 3540, -400, plane_size.outputs["X"], plane_size.outputs["Y"])
    width_squared = _math(group, "MULTIPLY", "Crystal Edge Width Squared", 3760, -400, plane_area.outputs[0], inp.outputs["Blur Iterations"])
    width_root = _math(group, "SQRT", "Crystal Edge Width Root", 3980, -400, width_squared.outputs[0])
    edge_width = _math(group, "MULTIPLY_ADD", "Crystal Edge Width", 4200, -400, value_1=width_root.outputs[0], value_2=CRYSTAL_EDGE_WIDTH, value_3=1.0e-5)
    edge_ramp = _math(group, "DIVIDE", "Crystal Edge Ramp", 3980, 300, proximity.outputs["Distance"], edge_width.outputs[0])
    edge_ramp.use_clamp = True
    edge_ease = _math(group, "SUBTRACT", "Crystal Edge Ease", 4200, 200, value_1=2.0, value_2=edge_ramp.outputs[0])
    edge_eased = _math(group, "MULTIPLY", "Crystal Edge Eased", 4420, 300, edge_ramp.outputs[0], edge_ease.outputs[0])
    # An image that fills its plane has no contour: the whole slab is raised.
    edge_switch = _node(group, "GeometryNodeSwitch", "Crystal Edge Distance", 4640, 300)
    edge_switch.input_type = "FLOAT"
    edge_switch.inputs["False"].default_value = 1.0
    links.new(proximity.outputs["Is Valid"], edge_switch.inputs["Switch"])
    links.new(edge_eased.outputs[0], edge_switch.inputs["True"])
    edge_distance = edge_switch.outputs["Output"]
    maximum_roundness = _math(group, "POWER", "Crystal Maximum Roundness", -1180, -320, value_1=edge_distance, value_2=2.2)
    inverse_roundness = _math(group, "SUBTRACT", "Crystal Flat Weight", -940, -420, value_1=1.0, value_2=inp.outputs["Roundness"])
    flat_depth = _math(group, "MULTIPLY", "Crystal Flat Depth", -700, -360, value_2=inverse_roundness.outputs[0])
    curved_depth = _math(group, "MULTIPLY", "Crystal Curved Depth", -700, -220, maximum_roundness.outputs[0], inp.outputs["Roundness"])
    rounded_depth = _math(group, "ADD", "Crystal Rounded Depth", -460, -160, flat_depth.outputs[0], curved_depth.outputs[0])
    has_roundness = _math(group, "GREATER_THAN", "Crystal Has Roundness", -460, -360, value_1=inp.outputs["Roundness"], value_2=1.0e-6)
    roundness_switch = _node(group, "GeometryNodeSwitch", "Crystal Flat or Rounded", -220, -160)
    roundness_switch.input_type = "FLOAT"
    roundness_switch.inputs["False"].default_value = 1.0
    edge_missing = _math(group, "SUBTRACT", "Crystal Edge Missing", 20, -200, value_1=1.0, value_2=edge_distance)
    edge_pin_amount = _math(group, "MULTIPLY", "Crystal Edge Pin Amount", 260, -200, edge_missing.outputs[0], inp.outputs["Edge Pinning"])
    edge_pin_profile = _math(group, "SUBTRACT", "Crystal Edge Pin Profile", 500, -200, value_1=1.0, value_2=edge_pin_amount.outputs[0])
    body_profile = _math(group, "MINIMUM", "Crystal Attached Body Profile", 740, -160, roundness_switch.outputs["Output"], edge_pin_profile.outputs[0])
    body_influence = _math(group, "MULTIPLY", "Crystal Masked Body Profile", 980, -160, body_profile.outputs[0], effective_influence.outputs[0])
    flat_depth.inputs[0].default_value = 1.0
    links.new(has_roundness.outputs[0], roundness_switch.inputs["Switch"])
    links.new(rounded_depth.outputs[0], roundness_switch.inputs["True"])

    coordinate_scale = _aspect_corrected_texture_coordinates(
        group,
        inp.outputs["Geometry"],
        crystal_uv,
        inp.outputs["Correct Aspect"],
        inp.outputs["Pattern Scale"],
        inp.outputs["Texture Scale X"],
        inp.outputs["Texture Scale Y"],
        prefix="Crystal",
        result_name="Crystal Pattern Scale",
        x=-2980,
        y=-600,
    )
    phase_vector = _node(group, "ShaderNodeCombineXYZ", "Crystal Phase Vector", -1420, -820)
    phase_y = _math(group, "MULTIPLY", "Crystal Phase Y", -1660, -900, value_1=inp.outputs["Phase"], value_2=0.754877666)
    phase_z = _math(group, "MULTIPLY", "Crystal Phase Z", -1660, -1000, value_1=inp.outputs["Phase"], value_2=-0.569840291)
    shifted = _vector_math(group, "ADD", "Crystal Animated Coordinates", -1180, -620, coordinate_scale, phase_vector.outputs[0])
    links.new(inp.outputs["Phase"], phase_vector.inputs["X"])
    links.new(phase_y.outputs[0], phase_vector.inputs["Y"])
    links.new(phase_z.outputs[0], phase_vector.inputs["Z"])

    edge_voronoi = _configure_voronoi(
        _node(group, "ShaderNodeTexVoronoi", "Crystal Diamond Voronoi", -920, -620),
        "DISTANCE_TO_EDGE",
    )
    cell_voronoi = _configure_voronoi(
        _node(group, "ShaderNodeTexVoronoi", "Crystal Mineral Voronoi", -920, -840),
        "F1",
    )
    liquid_voronoi = _configure_voronoi(
        _node(group, "ShaderNodeTexVoronoi", "Crystal Liquid Voronoi", -920, -1060),
        "SMOOTH_F1",
    )
    links.new(shifted.outputs[0], edge_voronoi.inputs["Vector"])
    links.new(shifted.outputs[0], cell_voronoi.inputs["Vector"])
    links.new(shifted.outputs[0], liquid_voronoi.inputs["Vector"])

    diamond_detail = _math(group, "MULTIPLY", "Crystal Diamond Detail", -660, -620, edge_voronoi.outputs["Distance"], inp.outputs["Pattern Detail"])
    diamond = _math(group, "SUBTRACT", "Crystal Diamond Ridges", -420, -620, value_1=1.0, value_2=diamond_detail.outputs[0])
    diamond.use_clamp = True
    crystal_detail = _math(group, "MULTIPLY", "Crystal Mineral Detail", -660, -820, cell_voronoi.outputs["Distance"], inp.outputs["Pattern Detail"])
    crystal_wave = _math(group, "SINE", "Crystal Mineral Facets", -420, -820, crystal_detail.outputs[0])
    crystal_half = _math(group, "MULTIPLY", "Crystal Mineral Half", -180, -820, value_1=crystal_wave.outputs[0], value_2=0.5)
    crystal_pattern = _math(group, "ADD", "Crystal Mineral Pattern", 60, -820, value_1=crystal_half.outputs[0], value_2=0.5)
    liquid_detail = _math(group, "MULTIPLY", "Crystal Liquid Detail", -660, -1040, liquid_voronoi.outputs["Distance"], inp.outputs["Pattern Detail"])
    liquid_wave = _math(group, "SINE", "Crystal Liquid Flow", -420, -1040, liquid_detail.outputs[0])
    liquid_half = _math(group, "MULTIPLY", "Crystal Liquid Half", -180, -1040, value_1=liquid_wave.outputs[0], value_2=0.5)
    liquid_pattern = _math(group, "ADD", "Crystal Liquid Pattern", 60, -1040, value_1=liquid_half.outputs[0], value_2=0.5)
    voronoi_pattern = _select_float_style(
        group,
        inp.outputs["Pattern Mode"],
        (diamond.outputs[0], crystal_pattern.outputs[0], liquid_pattern.outputs[0]),
        prefix="Crystal Pattern Mode",
        x=420,
        y=-760,
    )

    # Keep the established Voronoi shaping modes, but let artists replace the
    # generator entirely without editing the node group. All generators share
    # the aspect-correct coordinates and Phase animation contract.
    noise_texture = _node(group, "ShaderNodeTexNoise", "Crystal Fractal Noise", -660, -1260)
    noise_texture.noise_dimensions = "4D"
    noise_texture.inputs["Scale"].default_value = 1.0
    wave_texture = _node(group, "ShaderNodeTexWave", "Crystal Generated Bands", -420, -1260)
    wave_texture.wave_type = "RINGS"
    wave_texture.rings_direction = "Z"
    wave_texture.inputs["Scale"].default_value = 1.0
    wave_distortion = _math(group, "MULTIPLY", "Crystal Band Distortion", -660, -1420, value_1=inp.outputs["Pattern Detail"], value_2=0.15)
    brick_texture = _node(group, "ShaderNodeTexBrick", "Crystal Geometric Blocks", -180, -1260)
    brick_texture.inputs["Scale"].default_value = 1.0
    brick_texture.inputs["Mortar Size"].default_value = 0.08
    links.new(shifted.outputs[0], noise_texture.inputs["Vector"])
    links.new(inp.outputs["Phase"], noise_texture.inputs["W"])
    links.new(inp.outputs["Pattern Detail"], noise_texture.inputs["Detail"])
    links.new(shifted.outputs[0], wave_texture.inputs["Vector"])
    links.new(wave_distortion.outputs[0], wave_texture.inputs["Distortion"])
    links.new(shifted.outputs[0], brick_texture.inputs["Vector"])
    pattern = _select_float_style(
        group,
        inp.outputs["Texture Type"],
        (
            voronoi_pattern,
            _output(noise_texture, "Fac", 1),
            _output(wave_texture, "Fac", 1),
            _output(brick_texture, "Fac", 1),
        ),
        prefix="Crystal Texture Generator",
        x=540,
        y=-1140,
    )

    body_depth = _math(group, "MULTIPLY", "Crystal Alpha Body Depth", -660, -180, body_influence.outputs[0], inp.outputs["Depth"])
    pattern_centered = _math(group, "SUBTRACT", "Crystal Center Pattern", 820, -760, value_1=pattern, value_2=0.5)
    pattern_strength = _math(group, "MULTIPLY", "Crystal Pattern Height", 1060, -760, pattern_centered.outputs[0], inp.outputs["Pattern Strength"])
    pattern_profile = _math(group, "MULTIPLY", "Crystal Attached Pattern Profile", 1060, -600, edge_pin_profile.outputs[0], effective_influence.outputs[0])
    pattern_inside = _math(group, "MULTIPLY", "Crystal Pattern Inside Alpha", 1300, -760, pattern_strength.outputs[0], pattern_profile.outputs[0])
    total_depth = _math(group, "ADD", "Crystal Total Depth", 1540, -300, body_depth.outputs[0], pattern_inside.outputs[0])
    cell_randomizer = _node(group, "ShaderNodeTexWhiteNoise", "Crystal Cell Randomizer", 820, -980)
    cell_randomizer.noise_dimensions = "4D"
    random_center = _math(group, "SUBTRACT", "Crystal Center Cell Random", 1060, -980, value_1=_output(cell_randomizer, "Value", 1), value_2=0.5)
    random_double = _math(group, "MULTIPLY", "Crystal Signed Cell Random", 1300, -980, value_1=random_center.outputs[0], value_2=2.0)
    voronoi_generator = _math(group, "LESS_THAN", "Crystal Voronoi Random Gate", 1300, -1140, value_1=inp.outputs["Texture Type"], value_2=0.5)
    voronoi_randomness = _math(group, "MULTIPLY", "Crystal Voronoi Cell Randomness", 1540, -1140, inp.outputs["Cell Randomness"], voronoi_generator.outputs[0])
    random_amount = _math(group, "MULTIPLY", "Crystal Cell Random Amount", 1540, -980, random_double.outputs[0], voronoi_randomness.outputs[0])
    random_factor = _math(group, "ADD", "Crystal Cell Height Factor", 1760, -980, value_1=random_amount.outputs[0], value_2=1.0)
    randomized_depth = _math(group, "MULTIPLY", "Crystal Randomized Island Depth", 1780, -300, total_depth.outputs[0], random_factor.outputs[0])
    depth_vector = _node(group, "ShaderNodeCombineXYZ", "Crystal Depth Vector", 2000, -300)
    links.new(_output(cell_voronoi, "Color", 1), _input(cell_randomizer, "Vector", 0))
    links.new(inp.outputs["Cell Seed"], _input(cell_randomizer, "W", 1))
    links.new(randomized_depth.outputs[0], depth_vector.inputs["Z"])

    # The exact cutoff owns visibility. The edge-distance profile and painted
    # influence are stored independently; neither can reintroduce a
    # source-alpha opacity fade around the silhouette.
    geometry = store("FLOAT", "fbp_crystal_depth", "Store Crystal Alpha Depth", 4200, 540, remeshed, body_influence.outputs[0])
    geometry = store("FLOAT_COLOR", "fbp_crystal_color", "Store Crystal Source Color", 4420, 540, geometry, source.outputs["Color"])
    geometry = store("FLOAT", "fbp_crystal_influence", "Store Crystal Influence", 4640, 540, geometry, effective_influence.outputs[0])
    geometry = store("FLOAT", "fbp_crystal_pattern", "Store Crystal Pattern", 4860, 540, geometry, pattern)

    # Shape of each separate crystal, read by the Image Distortion of the
    # material: centre and long axis, from the mean and spread of its vertices.
    # They are measured here so the distortion controls never touch the mesh.
    island = _node(group, "GeometryNodeInputMeshIsland", "Crystal Island", 2660, -700).outputs["Island Index"]

    def island_total(data_type, label, x, y, value):
        node = _node(group, "GeometryNodeAccumulateField", label, x, y)
        node.data_type = data_type
        node.domain = "POINT"
        links.new(value, node.inputs[0])
        links.new(island, node.inputs["Group ID"])
        return node.outputs["Total"]

    one = _node(group, "ShaderNodeValue", "Crystal Vertex Weight", 2660, -860)
    one.outputs[0].default_value = 1.0
    per_vertex = _math(group, "DIVIDE", "Crystal Island Share", 3100, -860, value_1=1.0, value_2=island_total("FLOAT", "Crystal Island Size", 2880, -860, one.outputs[0])).outputs[0]
    center = _vector_math(group, "SCALE", "Crystal Island Centre", 3100, -700, island_total("FLOAT_VECTOR", "Crystal Island Sum", 2880, -700, position))
    links.new(per_vertex, center.inputs["Scale"])
    from_center = _vector_math(group, "SUBTRACT", "Crystal From Centre", 3320, -700, position, center.outputs[0]).outputs[0]
    local = _node(group, "ShaderNodeSeparateXYZ", "Crystal Local Position", 3540, -700)
    links.new(from_center, local.inputs[0])

    def spread(label, y, first, second):
        product = _math(group, "MULTIPLY", f"{label} Product", 3760, y, local.outputs[first], local.outputs[second])
        return island_total("FLOAT", label, 3980, y, product.outputs[0])

    spread_x = spread("Crystal Spread X", -700, "X", "X")
    spread_y = spread("Crystal Spread Y", -860, "Y", "Y")
    # Round shapes have no long axis: a slight preference for the vertical
    # keeps it from spinning when the drawing changes between frames.
    upright = _math(group, "MULTIPLY", "Crystal Upright Spread", 4200, -860, value_1=spread_y, value_2=1.15)
    difference = _math(group, "SUBTRACT", "Crystal Spread Difference", 4420, -700, spread_x, upright.outputs[0])
    shear = _math(group, "MULTIPLY", "Crystal Spread Shear", 4200, -1020, value_1=spread("Crystal Spread XY", -1020, "X", "Y"), value_2=2.0)
    double_angle = _math(group, "ARCTAN2", "Crystal Axis Double Angle", 4640, -860, shear.outputs[0], difference.outputs[0])
    angle = _math(group, "MULTIPLY", "Crystal Axis Angle", 4860, -860, value_1=double_angle.outputs[0], value_2=0.5)
    axis = _node(group, "ShaderNodeCombineXYZ", "Crystal Long Axis", 5300, -860)
    links.new(_math(group, "COSINE", "Crystal Axis X", 5080, -860, angle.outputs[0]).outputs[0], axis.inputs["X"])
    links.new(_math(group, "SINE", "Crystal Axis Y", 5080, -1020, angle.outputs[0]).outputs[0], axis.inputs["Y"])
    # Pull towards the nearest contour point, fading over the bevel.
    to_edge = _vector_math(group, "NORMALIZE", "Crystal Edge Direction", 4200, -200, _vector_math(group, "SUBTRACT", "Crystal To Edge", 3980, -200, proximity.outputs["Position"], position).outputs[0])
    edge_pull = _vector_math(group, "SCALE", "Crystal Edge Pull", 4640, -200, to_edge.outputs[0])
    links.new(_math(group, "SUBTRACT", "Crystal Bevel Weight", 4420, -200, value_1=1.0, value_2=edge_distance).outputs[0], edge_pull.inputs["Scale"])
    # Z holds the height of the relief, so every bump aims at the same plane.
    lens_local = _node(group, "ShaderNodeCombineXYZ", "Crystal Lens Position", 4640, 700)
    links.new(local.outputs["X"], lens_local.inputs["X"])
    links.new(local.outputs["Y"], lens_local.inputs["Y"])
    links.new(randomized_depth.outputs[0], lens_local.inputs["Z"])
    geometry = store("FLOAT_VECTOR", "fbp_crystal_local", "Store Crystal Local Position", 4860, 700, geometry, lens_local.outputs[0])
    geometry = store("FLOAT_VECTOR", "fbp_crystal_axis", "Store Crystal Long Axis", 4860, 860, geometry, axis.outputs[0])
    geometry = store("FLOAT_VECTOR", "fbp_crystal_edge", "Store Crystal Edge Pull", 4860, 1020, geometry, edge_pull.outputs[0])
    set_position = _node(group, "GeometryNodeSetPosition", "Shape Crystal From Alpha", 5080, 540)
    links.new(geometry, set_position.inputs["Geometry"])
    links.new(depth_vector.outputs[0], set_position.inputs["Offset"])
    shaped = set_position.outputs["Geometry"]

    back_amount = _math(group, "MULTIPLY", "Crystal Back Thickness", 320, 120, value_1=inp.outputs["Thickness"], value_2=-1.0)
    back_vector = _node(group, "ShaderNodeCombineXYZ", "Crystal Back Vector", 540, 120)
    extrude = _node(group, "GeometryNodeExtrudeMesh", "Close Crystal Volume", 340, 540)
    extrude.mode = "FACES"
    # The alpha silhouette is a single surface region. Per-face extrusion would
    # turn its subdivision grid into thousands of hidden cubes.
    individual = _input(extrude, "Individual")
    if individual is not None:
        individual.default_value = False
    # Keep the back shell at a uniform thickness.  Masking it to zero would
    # collapse the two caps onto each other in black influence-map regions and
    # create coincident faces.  The influence map controls the front relief and
    # the optical material there; a requested closed volume remains watertight.
    links.new(back_amount.outputs[0], back_vector.inputs["Z"])
    links.new(shaped, extrude.inputs["Mesh"])
    links.new(back_vector.outputs[0], extrude.inputs["Offset"])

    # Preserve the original displaced alpha surface as the front cap. The
    # extrusion supplies only the opposite cap and silhouette walls. Pushed
    # backwards, both come out facing inwards: flipping them and welding the rim
    # makes a closed crystal volume that faces outwards everywhere.
    flip_back = _node(group, "GeometryNodeFlipFaces", "Orient Crystal Back", 600, 540)
    mark_side = _node(group, "GeometryNodeStoreNamedAttribute", "Mark Crystal Walls", 480, 700)
    mark_side.data_type = "BOOLEAN"
    mark_side.domain = "FACE"
    mark_side.inputs["Name"].default_value = f"{internal}wall"
    links.new(extrude.outputs["Mesh"], mark_side.inputs["Geometry"])
    links.new(extrude.outputs["Side"], mark_side.inputs["Value"])
    links.new(mark_side.outputs["Geometry"], flip_back.inputs["Mesh"])
    join_volume = _node(group, "GeometryNodeJoinGeometry", "Assemble Crystal Volume", 840, 540)
    links.new(shaped, join_volume.inputs["Geometry"])
    links.new(flip_back.outputs["Mesh"], join_volume.inputs["Geometry"])
    merge_rim = _node(group, "GeometryNodeMergeByDistance", "Weld Crystal Rim", 1080, 540)
    merge_rim.inputs["Distance"].default_value = 1.0e-6
    links.new(join_volume.outputs["Geometry"], merge_rim.inputs["Geometry"])
    # Only the two open rims can meet; searching every vertex was most of the
    # cost of a closed volume.
    links.new(border_vertex, merge_rim.inputs["Selection"])

    has_volume = _math(group, "GREATER_THAN", "Crystal Has Back Volume", 1080, 280, value_1=inp.outputs["Thickness"], value_2=1.0e-6)
    volume_switch = _node(group, "GeometryNodeSwitch", "Crystal Surface or Volume", 1320, 540)
    volume_switch.input_type = "GEOMETRY"
    links.new(has_volume.outputs[0], volume_switch.inputs["Switch"])
    links.new(shaped, volume_switch.inputs["False"])
    links.new(merge_rim.outputs["Geometry"], volume_switch.inputs["True"])

    material = _node(group, "GeometryNodeSetMaterial", "Crystal Material", 1800, 540)
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Crystal Smooth Shading", 2040, 540)
    geometry = volume_switch.outputs["Output"]
    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Crystal UVMap", 7660, 540)
    store_uv.data_type = "FLOAT2"
    store_uv.domain = "CORNER"
    store_uv.inputs["Name"].default_value = "UVMap"
    links.new(geometry, store_uv.inputs["Geometry"])
    links.new(crystal_uv, store_uv.inputs["Value"])
    clean = _node(group, "GeometryNodeRemoveAttribute", "Clean Crystal Attributes", 7880, 540)
    clean.inputs["Pattern Mode"].default_value = "Wildcard"
    clean.inputs["Name"].default_value = f"{internal}*"
    links.new(store_uv.outputs["Geometry"], material.inputs["Geometry"])
    links.new(inp.outputs["Crystal Material"], material.inputs["Material"])
    links.new(material.outputs["Geometry"], smooth.inputs["Mesh"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    # The walls of a closed volume meet both caps, and each other at corners,
    # with a crisp cut edge; smoothing across it would bend the reflections.
    wall_share = on_domain("EDGE", "FLOAT", "Crystal Wall Share", 7880, 200, named("BOOLEAN", f"{internal}wall", "Crystal Walls", 7660, 200))
    edge_angle = _node(group, "GeometryNodeInputMeshEdgeAngle", "Crystal Edge Angle", 7660, 60)
    corner = _math(group, "GREATER_THAN", "Crystal Wall Corner", 7880, 60, value_1=edge_angle.outputs["Unsigned Angle"], value_2=0.7)
    on_wall = _math(group, "GREATER_THAN", "Crystal Touches Wall", 8100, 200, value_1=wall_share, value_2=0.01)
    crisp = boolean("AND", "Crystal Crisp Edge", 8320, 200, on_wall.outputs[0], corner.outputs[0])
    crisp_edges = _node(group, "GeometryNodeSetShadeSmooth", "Crystal Crisp Cut", 8320, 540)
    crisp_edges.domain = "EDGE"
    crisp_edges.inputs["Shade Smooth"].default_value = False
    links.new(smooth.outputs["Mesh"], crisp_edges.inputs["Mesh"])
    links.new(crisp, crisp_edges.inputs["Selection"])
    links.new(crisp_edges.outputs["Mesh"], clean.inputs["Geometry"])
    links.new(clean.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_crystal_contract_version"] = 12
    group["fbp_effect_contract_version"] = 4
    group["fbp_image_geometry_contract_version"] = 2
    return group


def _surface_conform_projection(group, geometry, target, x, y):
    """Drop every point onto the target along the layer's own depth axis.

    The drawing keeps its proportions when seen from the front. A point takes
    the surface behind it, or the one in front of it when it is buried in the
    target; where the axis misses the target it takes the nearest point, so the
    sheet closes around the silhouette instead of tearing.
    """
    links = group.links
    position = _node(group, "GeometryNodeInputPosition", "Conform Ray Source", x, y - 200)
    rays = {}
    for label, direction, offset in (("Behind", -1.0, 0), ("Front", 1.0, -360)):
        ray = _node(group, "GeometryNodeRaycast", f"Conform Ray {label}", x + 220, y + offset)
        ray.inputs["Ray Direction"].default_value = (0.0, 0.0, direction)
        ray.inputs["Ray Length"].default_value = 100000.0
        links.new(target, ray.inputs["Target Geometry"])
        links.new(position.outputs["Position"], ray.inputs["Source Position"])
        rays[label] = ray
    behind, front = rays["Behind"], rays["Front"]
    nearest = _node(group, "GeometryNodeSampleNearestSurface", "Conform Ray Fallback", x + 220, y - 720)
    nearest.data_type = "FLOAT_VECTOR"
    links.new(target, nearest.inputs["Mesh"])
    links.new(position.outputs["Position"], _input(nearest, "Value"))
    links.new(position.outputs["Position"], nearest.inputs["Sample Position"])

    # Leaving the target through a face that looks forward: the point is inside.
    front_normal = _node(group, "ShaderNodeSeparateXYZ", "Conform Front Normal", x + 440, y - 360)
    links.new(front.outputs["Hit Normal"], front_normal.inputs[0])
    leaving = _math(group, "GREATER_THAN", "Conform Point Is Inside", x + 660, y - 360, value_1=front_normal.outputs["Z"], value_2=0.0)
    no_behind = _node(group, "FunctionNodeBooleanMath", "Conform Nothing Behind", x + 440, y - 160)
    no_behind.operation = "NOT"
    links.new(behind.outputs["Is Hit"], no_behind.inputs[0])
    prefer_front = _node(group, "FunctionNodeBooleanMath", "Conform Prefer Front", x + 880, y - 300)
    prefer_front.operation = "OR"
    links.new(leaving.outputs[0], prefer_front.inputs[0])
    links.new(no_behind.outputs[0], prefer_front.inputs[1])
    use_front = _node(group, "FunctionNodeBooleanMath", "Conform Use Front", x + 1100, y - 300)
    use_front.operation = "AND"
    links.new(front.outputs["Is Hit"], use_front.inputs[0])
    links.new(prefer_front.outputs[0], use_front.inputs[1])

    previous = _output(nearest, "Value")
    for label, condition, value, offset in (
        ("Behind Or Nearest", behind.outputs["Is Hit"], behind.outputs["Hit Position"], 1100),
        ("Projected Point", use_front.outputs[0], front.outputs["Hit Position"], 1320),
    ):
        switch = _node(group, "GeometryNodeSwitch", f"Conform {label}", x + offset, y)
        switch.input_type = "VECTOR"
        links.new(condition, switch.inputs["Switch"])
        links.new(previous, switch.inputs["False"])
        links.new(value, switch.inputs["True"])
        previous = switch.outputs["Output"]
    place = _node(group, "GeometryNodeSetPosition", "Project On Target", x + 1540, y + 120)
    links.new(geometry, place.inputs["Geometry"])
    links.new(previous, place.inputs["Position"])
    return place.outputs["Geometry"]


def _create_surface_conform(name):
    """Lay a subdivided plane on a target mesh, always just above its surface."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Target", "INPUT", "NodeSocketObject")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=5, minimum=0, maximum=8)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Offset", "INPUT", "NodeSocketFloat", default=0.002, minimum=-10.0, maximum=10.0)
    _socket(group, "Max Distance", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.0, maximum=100000.0)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Method", "INPUT", "NodeSocketInt", default=1, minimum=0, maximum=1)
    _socket(group, "Soft Limit", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, maximum=1.0)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    remeshed = _aspect_remesh(
        group, inp.outputs["Geometry"], inp.outputs["Subdivision"],
        prefix="Surface Conform", x=-3200, y=620, triangulate=True,
    )
    target = _node(group, "GeometryNodeObjectInfo", "Surface Conform Target", -3200, -80)
    target.transform_space = "RELATIVE"
    links.new(inp.outputs["Target"], target.inputs["Object"])
    # Targets built from instances have no faces of their own until realized.
    realize = _node(group, "GeometryNodeRealizeInstances", "Surface Conform Realize Target", -2980, -80)
    links.new(target.outputs["Geometry"], realize.inputs["Geometry"])
    surface = realize.outputs["Geometry"]
    target_size = _node(group, "GeometryNodeAttributeDomainSize", "Surface Conform Target Size", -2760, -260)
    links.new(surface, target_size.inputs["Geometry"])
    has_faces = _math(group, "GREATER_THAN", "Surface Conform Has Target Faces", -2540, -260, value_1=_output(target_size, "Face Count", 2), value_2=0.5)

    def capture(geometry, label, data_type, value, x, y):
        node = _node(group, "GeometryNodeCaptureAttribute", label, x, y)
        node.capture_items.new(data_type, "Value")
        node.domain = "POINT"
        links.new(geometry, node.inputs["Geometry"])
        links.new(value, node.inputs["Value"])
        return node.outputs["Geometry"], node.outputs["Value"]

    position = _node(group, "GeometryNodeInputPosition", "Surface Conform Position", -2760, 300)
    flat, source = capture(remeshed, "Surface Conform Flat Position", "VECTOR", position.outputs["Position"], -2540, 620)

    # 1. Put every point on the target. Only the chosen method is evaluated.
    # From a distance the closest points bunch up on the edges of a faceted
    # target and the drawing gets a ragged outline: even them out, then land
    # again from close by.
    even = _node(group, "GeometryNodeBlurAttribute", "Even Out Nearest Points", -1880, 300)
    even.data_type = "FLOAT_VECTOR"
    even.inputs["Iterations"].default_value = 6
    links.new(position.outputs["Position"], _input(even, "Value"))
    nearest_geometry = flat
    for label, sample_from, x in (
        ("Closest Target Position", position.outputs["Position"], -2320),
        ("Evened Target Position", _output(even, "Value"), -1660),
    ):
        nearest = _node(group, "GeometryNodeSampleNearestSurface", f"Sample {label}", x, 300)
        nearest.data_type = "FLOAT_VECTOR"
        links.new(surface, nearest.inputs["Mesh"])
        links.new(position.outputs["Position"], _input(nearest, "Value"))
        links.new(sample_from, nearest.inputs["Sample Position"])
        place = _node(group, "GeometryNodeSetPosition", f"Move To {label}", x + 220, 460)
        links.new(nearest_geometry, place.inputs["Geometry"])
        links.new(_output(nearest, "Value"), place.inputs["Position"])
        nearest_geometry = place.outputs["Geometry"]
    projected = _surface_conform_projection(group, flat, surface, -2320, -500)
    method = _node(group, "GeometryNodeSwitch", "Surface Conform Method", -560, 460)
    method.input_type = "GEOMETRY"
    links.new(inp.outputs["Method"], method.inputs["Switch"])
    links.new(nearest_geometry, method.inputs["False"])
    links.new(projected, method.inputs["True"])

    # 2. Read the surface there, then blend by Factor and by the distance.
    touching, landed = capture(method.outputs["Output"], "Surface Conform Landing Point", "VECTOR", position.outputs["Position"], -340, 460)
    normal = _node(group, "GeometryNodeInputNormal", "Surface Conform Normal", -560, 60)
    sample_normal = _node(group, "GeometryNodeSampleNearestSurface", "Sample Target Normal", -340, 200)
    sample_normal.data_type = "FLOAT_VECTOR"
    links.new(surface, sample_normal.inputs["Mesh"])
    links.new(normal.outputs["Normal"], _input(sample_normal, "Value"))
    links.new(position.outputs["Position"], sample_normal.inputs["Sample Position"])
    touching, target_normal = capture(touching, "Surface Conform Target Normal", "VECTOR", _output(sample_normal, "Value"), -120, 460)

    distance = _vector_math(group, "DISTANCE", "Surface Conform Distance", -120, 60, source, landed)
    within = _math(group, "LESS_THAN", "Surface Conform Within Distance", 100, -40, distance.outputs["Value"], inp.outputs["Max Distance"])
    hard_part = _math(group, "SUBTRACT", "Surface Conform Hard Part", -120, -140, value_1=1.0, value_2=inp.outputs["Soft Limit"])
    soft_start = _math(group, "MULTIPLY", "Surface Conform Soft Start", 100, -200, hard_part.outputs[0], inp.outputs["Max Distance"])
    fade = _node(group, "ShaderNodeMapRange", "Surface Conform Soft Limit", 320, 60)
    fade.interpolation_type = "SMOOTHSTEP"
    fade.inputs["To Min"].default_value = 1.0
    fade.inputs["To Max"].default_value = 0.0
    links.new(distance.outputs["Value"], fade.inputs["Value"])
    links.new(soft_start.outputs[0], fade.inputs["From Min"])
    links.new(inp.outputs["Max Distance"], fade.inputs["From Max"])
    limited = _math(group, "MULTIPLY", "Surface Conform Limit", 540, 0, fade.outputs["Result"], within.outputs[0])
    valid = _math(group, "MULTIPLY", "Surface Conform Valid", 760, 0, limited.outputs[0], has_faces.outputs[0])
    weight_field = _math(group, "MULTIPLY", "Surface Conform Influence", 980, 0, valid.outputs[0], inp.outputs["Factor"])
    touching, weight = capture(touching, "Surface Conform Weight", "FLOAT", weight_field.outputs[0], 1200, 460)
    delta = _vector_math(group, "SUBTRACT", "Surface Conform Delta", 1200, 200, landed, source)
    travel = _vector_math(group, "SCALE", "Surface Conform Travel", 1420, 200, value_1=delta.outputs[0], value_4=weight)
    blended = _vector_math(group, "ADD", "Surface Conform Blend", 1640, 200, source, travel.outputs[0])
    conform = _node(group, "GeometryNodeSetPosition", "Conform To Surface", 1860, 460)
    links.new(touching, conform.inputs["Geometry"])
    links.new(blended.outputs[0], conform.inputs["Position"])

    # 3. Lift along the target normal, on the side the layer faces. Between
    # its points a flat face cuts through a convex target, which would hide
    # ragged pieces of the drawing: measure how deep and add it to the Offset.
    facing = _vector_math(group, "DOT_PRODUCT", "Surface Conform Facing", 1860, 60, normal.outputs["Normal"], target_normal)
    flipped = _math(group, "LESS_THAN", "Surface Conform Flipped", 2080, 60, value_1=facing.outputs["Value"], value_2=0.0)
    side = _math(group, "MULTIPLY_ADD", "Surface Conform Side", 2300, 60, value_1=flipped.outputs[0], value_2=-2.0)
    side.inputs[2].default_value = 1.0
    outward = _vector_math(group, "SCALE", "Surface Conform Outward", 2520, 60, value_1=target_normal, value_4=side.outputs[0])
    below = _node(group, "GeometryNodeSampleNearestSurface", "Sample Target Under Faces", 1860, -240)
    below.data_type = "FLOAT_VECTOR"
    links.new(surface, below.inputs["Mesh"])
    links.new(position.outputs["Position"], _input(below, "Value"))
    links.new(position.outputs["Position"], below.inputs["Sample Position"])
    sunk = _vector_math(group, "SUBTRACT", "Surface Conform Sunk", 2080, -240, _output(below, "Value"), position.outputs["Position"])
    depth = _vector_math(group, "DOT_PRODUCT", "Surface Conform Depth", 2740, -240, sunk.outputs[0], outward.outputs[0])
    area = _node(group, "GeometryNodeInputMeshFaceArea", "Surface Conform Face Area", 2080, -480)
    face_size = _math(group, "SQRT", "Surface Conform Face Size", 2300, -480, area.outputs[0])
    most = _math(group, "MULTIPLY", "Surface Conform Most Lift", 2520, -480, value_1=face_size.outputs[0], value_2=0.5)
    capped = _math(group, "MINIMUM", "Surface Conform Capped Depth", 2960, -240, depth.outputs["Value"], most.outputs[0])
    positive = _math(group, "MAXIMUM", "Surface Conform Positive Depth", 3180, -240, value_1=capped.outputs[0], value_2=0.0)
    per_face = _node(group, "GeometryNodeFieldOnDomain", "Surface Conform Depth Per Face", 3400, -240)
    per_face.domain = "FACE"
    per_face.data_type = "FLOAT"
    # A face that folds over a sharp edge has corners with different normals, so
    # their mean is short: the edge sticks out more than its centre tells.
    agreement = _vector_math(group, "LENGTH", "Surface Conform Normal Agreement", 2740, -420, outward.outputs[0])
    bend = _math(group, "SUBTRACT", "Surface Conform Bend", 2960, -420, value_1=1.0, value_2=agreement.outputs["Value"])
    bend_gain = _math(group, "MULTIPLY_ADD", "Surface Conform Edge Clearance", 3180, -360, value_1=bend.outputs[0], value_2=25.0)
    bend_gain.inputs[2].default_value = 1.5
    cleared = _math(group, "MULTIPLY", "Surface Conform Cleared Depth", 3400, -60, positive.outputs[0], bend_gain.outputs[0])
    # A point reads the mean of its faces; through a fourth power that is
    # close to the deepest one, which matters along the target's sharp edges.
    fourth = _math(group, "POWER", "Surface Conform Depth Fourth Power", 3620, -60, value_1=cleared.outputs[0], value_2=4.0)
    links.new(fourth.outputs[0], _input(per_face, "Value"))
    deepest = _math(group, "POWER", "Surface Conform Deepest Face", 3620, -400, value_1=_output(per_face, "Value"), value_2=0.25)
    # Half way between the layer and the target there is nothing to clear.
    settled = _math(group, "POWER", "Surface Conform Settled", 3180, -480, value_1=weight, value_2=4.0)
    above = _math(group, "GREATER_THAN", "Surface Conform Offset Is Outward", 3180, -640, value_1=inp.outputs["Offset"], value_2=-1.0e-6)
    allowed = _math(group, "MULTIPLY", "Surface Conform Lift Allowed", 3400, -480, settled.outputs[0], above.outputs[0])
    lift = _math(group, "MULTIPLY", "Surface Conform Lift", 3840, -240, deepest.outputs[0], allowed.outputs[0])
    offset = _math(group, "MULTIPLY", "Surface Conform Weighted Offset", 3620, -60, inp.outputs["Offset"], weight)
    total = _math(group, "ADD", "Surface Conform Total Offset", 4060, -140, offset.outputs[0], lift.outputs[0])
    normal_offset = _vector_math(group, "SCALE", "Surface Conform Normal Offset", 4280, 60, value_1=outward.outputs[0], value_4=total.outputs[0])
    offset_position = _node(group, "GeometryNodeSetPosition", "Offset Conformed Surface", 4500, 460)
    links.new(conform.outputs["Geometry"], offset_position.inputs["Geometry"])
    links.new(normal_offset.outputs[0], offset_position.inputs["Offset"])

    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Smooth Conformed Surface", 4720, 460)
    links.new(offset_position.outputs["Geometry"], smooth.inputs["Geometry"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_surface_conform_contract_version"] = 3
    group["fbp_effect_contract_version"] = 3
    return group


def _create_accordion_fold(name):
    """Fold the source mesh with a UV-preserving triangular wave profile."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=5, minimum=0, maximum=8)
    _socket(group, "Folds", "INPUT", "NodeSocketInt", default=8, minimum=1, maximum=256)
    _socket(group, "Depth", "INPUT", "NodeSocketFloat", default=0.06, minimum=-10.0, maximum=10.0)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Vertical", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    remeshed = _aspect_remesh(
        group, inp.outputs["Geometry"], inp.outputs["Subdivision"],
        prefix="Accordion", x=-4600, y=660, triangulate=True,
    )
    bbox = _node(group, "GeometryNodeBoundBox", "Accordion Bounds", -1320, 40)
    size = _vector_math(group, "SUBTRACT", "Accordion Size", -1100, 40, bbox.outputs["Max"], bbox.outputs["Min"])
    separate_size = _node(group, "ShaderNodeSeparateXYZ", "Accordion Size Components", -880, 20)
    safe_x = _math(group, "MAXIMUM", "Accordion Safe Width", -660, 80, value_1=separate_size.outputs["X"], value_2=0.0001)
    safe_y = _math(group, "MAXIMUM", "Accordion Safe Height", -660, -80, value_1=separate_size.outputs["Y"], value_2=0.0001)
    links.new(inp.outputs["Geometry"], bbox.inputs["Geometry"])
    links.new(size.outputs[0], separate_size.inputs[0])

    position = _node(group, "GeometryNodeInputPosition", "Accordion Position", -880, -300)
    separate_position = _node(group, "ShaderNodeSeparateXYZ", "Accordion Position Components", -660, -300)
    coordinate = _node(group, "GeometryNodeSwitch", "Accordion Axis", -440, -220)
    coordinate.input_type = "FLOAT"
    dimension = _node(group, "GeometryNodeSwitch", "Accordion Dimension", -440, -20)
    dimension.input_type = "FLOAT"
    links.new(position.outputs["Position"], separate_position.inputs[0])
    links.new(inp.outputs["Vertical"], coordinate.inputs["Switch"])
    links.new(separate_position.outputs["X"], coordinate.inputs["False"])
    links.new(separate_position.outputs["Y"], coordinate.inputs["True"])
    links.new(inp.outputs["Vertical"], dimension.inputs["Switch"])
    links.new(safe_x.outputs[0], dimension.inputs["False"])
    links.new(safe_y.outputs[0], dimension.inputs["True"])

    normalized = _math(group, "DIVIDE", "Accordion Normalized Coordinate", -220, -180, coordinate.outputs["Output"], dimension.outputs["Output"])
    cycles = _math(group, "MULTIPLY", "Accordion Cycles", 0, -180, normalized.outputs[0], inp.outputs["Folds"])
    radians = _math(group, "MULTIPLY", "Accordion Radians", 220, -180, value_1=cycles.outputs[0], value_2=6.283185307)
    phase = _math(group, "ADD", "Accordion Animated Phase", 440, -180, radians.outputs[0], inp.outputs["Phase"])
    sine = _math(group, "SINE", "Accordion Sine", 660, -180, phase.outputs[0])
    triangle = _math(group, "ARCSINE", "Accordion Triangle Wave", 880, -180, sine.outputs[0])
    normalize_triangle = _math(group, "MULTIPLY", "Accordion Triangle Normalize", 1100, -180, value_1=triangle.outputs[0], value_2=0.636619772)
    amplitude = _math(group, "MULTIPLY", "Accordion Depth", 1320, -180, normalize_triangle.outputs[0], inp.outputs["Depth"])
    offset = _node(group, "ShaderNodeCombineXYZ", "Accordion Offset", 1540, -180)
    links.new(amplitude.outputs[0], offset.inputs["Z"])

    set_position = _node(group, "GeometryNodeSetPosition", "Fold Accordion", 1760, 360)
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Accordion Shading", 1980, 360)
    links.new(remeshed, set_position.inputs["Geometry"])
    links.new(offset.outputs[0], set_position.inputs["Offset"])
    links.new(set_position.outputs["Geometry"], smooth.inputs["Mesh"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Mesh"], out.inputs["Geometry"])
    group["fbp_accordion_fold_contract_version"] = 2
    return group


def _create_sculpt_waves(name):
    """Create three UV-preserving artistic displacement styles in one effect."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=5, minimum=0, maximum=8)
    _socket(group, "Style", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2)
    _socket(group, "Amplitude", "INPUT", "NodeSocketFloat", default=0.08, minimum=-10.0, maximum=10.0)
    _socket(group, "Frequency", "INPUT", "NodeSocketFloat", default=5.0, minimum=0.01, maximum=1000.0)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Edge Falloff", "INPUT", "NodeSocketFloat", default=0.35, minimum=0.0, maximum=1.0)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    remeshed = _aspect_remesh(
        group, inp.outputs["Geometry"], inp.outputs["Subdivision"],
        prefix="Sculpt Waves", x=-4600, y=680, triangulate=True,
    )
    normalized = _normalized_plane_position(
        group, remeshed, prefix="Sculpt Waves", x=-1800, y=-40
    )
    separate = _node(group, "ShaderNodeSeparateXYZ", "Sculpt Waves Coordinates", -520, 140)
    radial = _vector_math(group, "LENGTH", "Sculpt Waves Radius", -520, -80, normalized)
    links.new(normalized, separate.inputs[0])

    angular_scale = _math(group, "MULTIPLY", "Sculpt Waves Angular Frequency", -300, -260, value_1=inp.outputs["Frequency"], value_2=6.283185307)

    radial_argument = _math(group, "MULTIPLY", "Sculpt Waves Radial Argument", -80, -80, radial.outputs["Value"], angular_scale.outputs[0])
    radial_phase = _math(group, "ADD", "Sculpt Waves Radial Phase", 140, -80, radial_argument.outputs[0], inp.outputs["Phase"])
    radial_wave = _math(group, "SINE", "Sculpt Waves Radial", 360, -80, radial_phase.outputs[0])

    x_argument = _math(group, "MULTIPLY", "Sculpt Waves Moire X Argument", -80, 220, separate.outputs["X"], angular_scale.outputs[0])
    y_argument = _math(group, "MULTIPLY", "Sculpt Waves Moire Y Argument", -80, 380, separate.outputs["Y"], angular_scale.outputs[0])
    x_phase = _math(group, "ADD", "Sculpt Waves Moire X Phase", 140, 220, x_argument.outputs[0], inp.outputs["Phase"])
    y_phase = _math(group, "SUBTRACT", "Sculpt Waves Moire Y Phase", 140, 380, y_argument.outputs[0], inp.outputs["Phase"])
    x_sine = _math(group, "SINE", "Sculpt Waves Moire X", 360, 220, x_phase.outputs[0])
    y_sine = _math(group, "SINE", "Sculpt Waves Moire Y", 360, 380, y_phase.outputs[0])
    moire = _math(group, "MULTIPLY", "Sculpt Waves Moire", 580, 300, x_sine.outputs[0], y_sine.outputs[0])

    angle = _math(group, "ARCTAN2", "Sculpt Waves Spiral Angle", -80, -460, separate.outputs["Y"], separate.outputs["X"])
    arms = _math(group, "MULTIPLY", "Sculpt Waves Spiral Arms", 140, -460, value_1=angle.outputs[0], value_2=3.0)
    spiral_base = _math(group, "ADD", "Sculpt Waves Spiral Base", 360, -380, radial_argument.outputs[0], arms.outputs[0])
    spiral_phase = _math(group, "ADD", "Sculpt Waves Spiral Phase", 580, -380, spiral_base.outputs[0], inp.outputs["Phase"])
    spiral = _math(group, "SINE", "Sculpt Waves Spiral", 800, -380, spiral_phase.outputs[0])

    selected = _select_float_style(
        group,
        inp.outputs["Style"],
        (radial_wave.outputs[0], moire.outputs[0], spiral.outputs[0]),
        prefix="Sculpt Waves",
        x=800,
        y=180,
    )
    edge_distance = _math(group, "SUBTRACT", "Sculpt Waves Edge Distance", 580, -600, value_1=0.55, value_2=radial.outputs["Value"])
    edge_gain = _math(group, "MULTIPLY", "Sculpt Waves Edge Gain", 800, -600, value_1=edge_distance.outputs[0], value_2=8.0)
    edge_min = _math(group, "MAXIMUM", "Sculpt Waves Edge Minimum", 1020, -600, value_1=edge_gain.outputs[0], value_2=0.0)
    edge_fade = _math(group, "MINIMUM", "Sculpt Waves Edge Fade", 1240, -600, value_1=edge_min.outputs[0], value_2=1.0)
    inverse_falloff = _math(group, "SUBTRACT", "Sculpt Waves No Falloff", 1020, -760, value_1=1.0, value_2=inp.outputs["Edge Falloff"])
    weighted_fade = _math(group, "MULTIPLY", "Sculpt Waves Weighted Falloff", 1240, -760, edge_fade.outputs[0], inp.outputs["Edge Falloff"])
    falloff = _math(group, "ADD", "Sculpt Waves Falloff", 1460, -660, inverse_falloff.outputs[0], weighted_fade.outputs[0])
    displacement = _math(group, "MULTIPLY", "Sculpt Waves Shape", 1460, 80, selected)
    displacement_with_falloff = _math(group, "MULTIPLY", "Sculpt Waves Edge Shape", 1680, 80, displacement.outputs[0], falloff.outputs[0])
    amplitude = _math(group, "MULTIPLY", "Sculpt Waves Displacement", 1900, 80, displacement_with_falloff.outputs[0], inp.outputs["Amplitude"])
    offset = _node(group, "ShaderNodeCombineXYZ", "Sculpt Waves Offset", 2120, 80)
    set_position = _node(group, "GeometryNodeSetPosition", "Sculpt Waves Surface", 2340, 420)
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Smooth Sculpt Waves", 2560, 420)
    displacement.inputs[1].default_value = 1.0
    links.new(amplitude.outputs[0], offset.inputs["Z"])
    links.new(remeshed, set_position.inputs["Geometry"])
    links.new(offset.outputs[0], set_position.inputs["Offset"])
    links.new(set_position.outputs["Geometry"], smooth.inputs["Geometry"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_sculpt_waves_contract_version"] = 2
    return group


def _create_kinetic_tiles(name):
    """Split the source into UV-preserving tiles with three animated patterns."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=4, minimum=0, maximum=7)
    _socket(group, "Pattern", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2)
    _socket(group, "Gap", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=0.95)
    _socket(group, "Thickness", "INPUT", "NodeSocketFloat", default=0.02, minimum=-10.0, maximum=10.0)
    _socket(group, "Motion", "INPUT", "NodeSocketFloat", default=0.04, minimum=-10.0, maximum=10.0)
    _socket(group, "Frequency", "INPUT", "NodeSocketFloat", default=6.0, minimum=0.01, maximum=1000.0)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    # Created last: saved modifiers keep their values by socket identifier.
    _socket(group, "Close Back", "INPUT", "NodeSocketBool", default=False)
    inp, out = _group_io(group)
    links = group.links

    remeshed = _aspect_remesh(
        group, inp.outputs["Geometry"], inp.outputs["Subdivision"],
        prefix="Kinetic Tiles", x=-4600, y=680, triangulate=False,
    )
    remeshed = _keep_crystal_material(group, remeshed, inp.outputs["Geometry"], prefix="Kinetic Tiles", x=-4300, y=-700)
    split = _node(group, "GeometryNodeSplitEdges", "Split Kinetic Tiles", -1580, 420)
    scale = _node(group, "GeometryNodeScaleElements", "Kinetic Tiles Gap", -1360, 420)
    scale.domain = "FACE"
    tile_scale = _math(group, "SUBTRACT", "Kinetic Tiles Scale", -1580, 100, value_1=1.0, value_2=inp.outputs["Gap"])
    links.new(remeshed, split.inputs["Mesh"])
    links.new(split.outputs["Mesh"], scale.inputs["Geometry"])
    links.new(tile_scale.outputs[0], scale.inputs["Scale"])

    normalized = _normalized_plane_position(
        group, remeshed, prefix="Kinetic Tiles", x=-1800, y=-520
    )
    separate = _node(group, "ShaderNodeSeparateXYZ", "Kinetic Tiles Coordinates", -520, -320)
    radial = _vector_math(group, "LENGTH", "Kinetic Tiles Radius", -520, -500, normalized)
    angular_scale = _math(group, "MULTIPLY", "Kinetic Tiles Angular Frequency", -300, -680, value_1=inp.outputs["Frequency"], value_2=6.283185307)
    links.new(normalized, separate.inputs[0])

    diagonal_sum = _math(group, "ADD", "Kinetic Tiles Diagonal", -300, -240, separate.outputs["X"], separate.outputs["Y"])
    diagonal_argument = _math(group, "MULTIPLY", "Kinetic Tiles Wave Argument", -80, -240, diagonal_sum.outputs[0], angular_scale.outputs[0])
    diagonal_phase = _math(group, "ADD", "Kinetic Tiles Wave Phase", 140, -240, diagonal_argument.outputs[0], inp.outputs["Phase"])
    wave = _math(group, "SINE", "Kinetic Tiles Wave", 360, -240, diagonal_phase.outputs[0])

    checker_x_argument = _math(group, "MULTIPLY", "Kinetic Tiles Checker X Argument", -80, 40, separate.outputs["X"], angular_scale.outputs[0])
    checker_y_argument = _math(group, "MULTIPLY", "Kinetic Tiles Checker Y Argument", -80, 180, separate.outputs["Y"], angular_scale.outputs[0])
    checker_x_phase = _math(group, "ADD", "Kinetic Tiles Checker X Phase", 140, 40, checker_x_argument.outputs[0], inp.outputs["Phase"])
    checker_y_phase = _math(group, "ADD", "Kinetic Tiles Checker Y Phase", 140, 180, checker_y_argument.outputs[0], inp.outputs["Phase"])
    checker_x = _math(group, "SINE", "Kinetic Tiles Checker X", 360, 40, checker_x_phase.outputs[0])
    checker_y = _math(group, "SINE", "Kinetic Tiles Checker Y", 360, 180, checker_y_phase.outputs[0])
    checker = _math(group, "MULTIPLY", "Kinetic Tiles Checker", 580, 100, checker_x.outputs[0], checker_y.outputs[0])

    ripple_argument = _math(group, "MULTIPLY", "Kinetic Tiles Ripple Argument", -80, -500, radial.outputs["Value"], angular_scale.outputs[0])
    ripple_phase = _math(group, "SUBTRACT", "Kinetic Tiles Ripple Phase", 140, -500, ripple_argument.outputs[0], inp.outputs["Phase"])
    ripple = _math(group, "SINE", "Kinetic Tiles Ripple", 360, -500, ripple_phase.outputs[0])

    selected = _select_float_style(
        group,
        inp.outputs["Pattern"],
        (wave.outputs[0], checker.outputs[0], ripple.outputs[0]),
        prefix="Kinetic Tiles",
        x=800,
        y=-80,
    )
    absolute_motion = _math(group, "ABSOLUTE", "Kinetic Tiles Absolute Motion", 1020, -340, inp.outputs["Motion"])
    has_motion = _math(group, "GREATER_THAN", "Kinetic Tiles Motion Enabled", 1240, -340, value_1=absolute_motion.outputs[0], value_2=0.000001)
    pattern_switch = _node(group, "GeometryNodeSwitch", "Kinetic Tiles Animated Pattern", 1240, -220)
    pattern_switch.input_type = "FLOAT"
    motion = _math(group, "MULTIPLY", "Kinetic Tiles Motion", 1240, -180, pattern_switch.outputs["Output"], inp.outputs["Motion"])
    depth = _math(group, "ADD", "Kinetic Tiles Depth", 1460, -100, inp.outputs["Thickness"], motion.outputs[0])
    extrude = _node(group, "GeometryNodeExtrudeMesh", "Extrude Kinetic Tiles", 1680, 420)
    extrude.mode = "FACES"
    extrude.inputs["Individual"].default_value = True
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Smooth Kinetic Tiles", 1900, 420)
    links.new(has_motion.outputs[0], pattern_switch.inputs["Switch"])
    pattern_switch.inputs["False"].default_value = 0.0
    links.new(selected, pattern_switch.inputs["True"])
    links.new(scale.outputs["Geometry"], extrude.inputs["Mesh"])
    links.new(depth.outputs[0], extrude.inputs["Offset Scale"])
    # A tile with no depth stays one flat face instead of gaining four walls
    # of zero height.
    absolute_depth = _math(group, "ABSOLUTE", "Kinetic Tiles Absolute Depth", 1460, 60, depth.outputs[0])
    has_depth = _math(group, "GREATER_THAN", "Kinetic Tiles Has Depth", 1460, 220, value_1=absolute_depth.outputs[0], value_2=0.000001)
    links.new(has_depth.outputs[0], extrude.inputs["Selection"])

    # Extruding moves the face and leaves the tile open behind. The cap is the
    # original face, turned to look backwards. Tiles pushed back are already
    # closed there by the face itself.
    capped = _math(group, "GREATER_THAN", "Kinetic Tiles Needs Cap", 1460, 760, value_1=depth.outputs[0], value_2=0.000001)
    cap = _node(group, "GeometryNodeSeparateGeometry", "Kinetic Tiles Cap", 1680, 760)
    cap.domain = "FACE"
    flip = _node(group, "GeometryNodeFlipFaces", "Kinetic Tiles Cap Backwards", 1900, 760)
    join = _node(group, "GeometryNodeJoinGeometry", "Kinetic Tiles With Cap", 2120, 700)
    close = _node(group, "GeometryNodeSwitch", "Kinetic Tiles Close Back", 2340, 560)
    close.input_type = "GEOMETRY"
    smooth.location.x = 2560
    out.location.x = max(out.location.x, 2780)
    links.new(scale.outputs["Geometry"], cap.inputs["Geometry"])
    links.new(capped.outputs[0], cap.inputs["Selection"])
    links.new(cap.outputs["Selection"], flip.inputs["Mesh"])
    links.new(flip.outputs["Mesh"], join.inputs["Geometry"])
    links.new(extrude.outputs["Mesh"], join.inputs["Geometry"])
    links.new(inp.outputs["Close Back"], close.inputs["Switch"])
    links.new(extrude.outputs["Mesh"], close.inputs["False"])
    links.new(join.outputs["Geometry"], close.inputs["True"])
    links.new(close.outputs["Output"], smooth.inputs["Geometry"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_kinetic_tiles_contract_version"] = 3
    group["fbp_effect_contract_version"] = 4
    group["fbp_image_geometry_contract_version"] = 1
    return group


def _create_layered_echo(name):
    """Build a textured 3D array from shared, unrealized source instances."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Layers", "INPUT", "NodeSocketInt", default=16, minimum=1, maximum=512)
    _socket(group, "Offset X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0)
    _socket(group, "Offset Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0)
    _socket(group, "Spacing", "INPUT", "NodeSocketFloat", default=0.025, minimum=-10.0, maximum=10.0)
    _socket(group, "Scale Step", "INPUT", "NodeSocketFloat", default=-0.025, minimum=-10.0, maximum=10.0)
    _socket(group, "Rotation X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100.0, maximum=100.0)
    _socket(group, "Rotation Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100.0, maximum=100.0)
    _socket(group, "Twist", "INPUT", "NodeSocketFloat", default=0.08, minimum=-100.0, maximum=100.0)
    _socket(group, "Wave", "INPUT", "NodeSocketFloat", default=0.12, minimum=-6.283185307, maximum=6.283185307)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    offset = _node(group, "ShaderNodeCombineXYZ", "Array Layer Offset", -1100, 300)
    line = _node(group, "GeometryNodeMeshLine", "Array Layer Points", -880, 300)
    line.mode = "OFFSET"
    links.new(inp.outputs["Offset X"], offset.inputs["X"])
    links.new(inp.outputs["Offset Y"], offset.inputs["Y"])
    links.new(inp.outputs["Spacing"], offset.inputs["Z"])
    links.new(inp.outputs["Layers"], line.inputs["Count"])
    links.new(offset.outputs[0], line.inputs["Offset"])

    index = _node(group, "GeometryNodeInputIndex", "Array Layer Index", -880, -40)
    scale_delta = _math(group, "MULTIPLY", "Array Scale Delta", -660, 20, index.outputs["Index"], inp.outputs["Scale Step"])
    scale_value = _math(group, "ADD", "Array Scale", -440, 20, value_1=scale_delta.outputs[0], value_2=1.0)
    safe_scale = _math(group, "MAXIMUM", "Array Safe Scale", -220, 20, value_1=scale_value.outputs[0], value_2=0.01)
    scale_vector = _node(group, "ShaderNodeCombineXYZ", "Array Scale Vector", 0, 20)
    for axis in ("X", "Y", "Z"):
        links.new(safe_scale.outputs[0], scale_vector.inputs[axis])

    base_twist = _math(group, "MULTIPLY", "Array Base Twist", -660, -220, index.outputs["Index"], inp.outputs["Twist"])
    rotation_x = _math(group, "MULTIPLY", "Array Rotation X", -440, -80, index.outputs["Index"], inp.outputs["Rotation X"])
    rotation_y = _math(group, "MULTIPLY", "Array Rotation Y", -220, -80, index.outputs["Index"], inp.outputs["Rotation Y"])
    wave_position = _math(group, "MULTIPLY", "Array Wave Position", -660, -380, value_1=index.outputs["Index"], value_2=0.85)
    wave_phase = _math(group, "ADD", "Array Wave Phase", -440, -380, wave_position.outputs[0], inp.outputs["Phase"])
    wave_sine = _math(group, "SINE", "Array Wave Sine", -220, -380, wave_phase.outputs[0])
    wave_amount = _math(group, "MULTIPLY", "Array Wave Amount", 0, -380, wave_sine.outputs[0], inp.outputs["Wave"])
    angle = _math(group, "ADD", "Array Rotation Angle", 220, -260, base_twist.outputs[0], wave_amount.outputs[0])
    euler = _node(group, "ShaderNodeCombineXYZ", "Array Euler", 440, -260)
    rotation = _node(group, "FunctionNodeEulerToRotation", "Array Rotation", 660, -260)
    links.new(rotation_x.outputs[0], euler.inputs["X"])
    links.new(rotation_y.outputs[0], euler.inputs["Y"])
    links.new(angle.outputs[0], euler.inputs["Z"])
    links.new(euler.outputs[0], rotation.inputs["Euler"])

    instance = _node(group, "GeometryNodeInstanceOnPoints", "Instance Array", 900, 300)
    links.new(line.outputs["Mesh"], instance.inputs["Points"])
    links.new(inp.outputs["Geometry"], instance.inputs["Instance"])
    links.new(rotation.outputs["Rotation"], instance.inputs["Rotation"])
    links.new(scale_vector.outputs[0], instance.inputs["Scale"])
    # A negative Scale Step shrinks the copies to nothing. Leave those out:
    # clamped to a minimum size they drew a trail of dots behind the stack.
    visible = _math(group, "GREATER_THAN", "Array Visible Copy", -220, 180, value_1=scale_value.outputs[0], value_2=0.01)
    links.new(visible.outputs[0], instance.inputs["Selection"])
    links.new(instance.outputs["Instances"], out.inputs["Geometry"])
    group["fbp_instancing_contract_version"] = 1
    group["fbp_layered_echo_contract_version"] = 2
    group["fbp_effect_contract_version"] = 2
    return group


def _create_frame_stack(name):
    """Stack earlier frames of the plane's sequence or video in depth.

    Image sequences: every slice is one instance of the plane itself (no
    remesh, a handful of vertices). The runtime keeps small copies of the
    frames in an atlas image owned by the layer's Frame Stack material and
    writes a timing table, one pixel per playback position, holding the
    atlas cell of that position. Here each slice finds its position from
    Stack Position, Frame Step and the loop, reads its cell from the table
    and stores the cell rectangle; the material samples the atlas per pixel.
    Changing any visible input therefore only re-evaluates this cheap tree.

    Videos (and sequences without timing metadata) cannot be read by the
    runtime, so the Geometry Image Texture node samples one movie frame per
    slice on a grid of ``Detail`` and stores the colour per vertex.
    """
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    # Sockets are created in the order of the earlier builds, so the socket
    # identifiers of saved modifiers keep their values when a file upgrades,
    # and moved into display order afterwards.
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Slices", "INPUT", "NodeSocketInt", default=12, minimum=1, maximum=512)
    _socket(group, "Frame Step", "INPUT", "NodeSocketInt", default=2, minimum=-1000, maximum=1000)
    _socket(group, "Source Frame", "INPUT", "NodeSocketInt", default=1, minimum=-1000000, maximum=1000000)
    _socket(group, "Fixed Start", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Start Frame", "INPUT", "NodeSocketInt", default=1, minimum=-1000000, maximum=1000000)
    _socket(group, "Detail", "INPUT", "NodeSocketInt", default=5, minimum=0, maximum=8)
    _frame_stack_socket_subtype(
        _socket(group, "Offset X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0), "DISTANCE")
    _frame_stack_socket_subtype(
        _socket(group, "Offset Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0), "DISTANCE")
    _frame_stack_socket_subtype(
        _socket(group, "Spacing", "INPUT", "NodeSocketFloat", default=-0.04, minimum=-10.0, maximum=10.0), "DISTANCE")
    _socket(group, "Scale Step", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0)
    for label in ("Rotation X", "Rotation Y", "Twist"):
        _frame_stack_socket_subtype(
            _socket(group, label, "INPUT", "NodeSocketFloat", default=0.0, minimum=-100.0, maximum=100.0), "ANGLE")
    _socket(group, "Front Slices", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=512)
    for label, default in (("Front Opacity", 0.15), ("Back Opacity", 1.0), ("Depth Fade", 0.0)):
        _frame_stack_socket_subtype(
            _socket(group, label, "INPUT", "NodeSocketFloat", default=default, minimum=0.0, maximum=1.0), "FACTOR")
    _frame_stack_socket_subtype(
        _socket(group, "Luminance Opacity", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0), "FACTOR")
    _socket(group, "Show Plane", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Outline", "INPUT", "NodeSocketBool", default=False)
    _frame_stack_socket_subtype(
        _socket(group, "Outline Width", "INPUT", "NodeSocketFloat", default=0.004, minimum=0.00001, maximum=1.0), "DISTANCE")
    _socket(group, "Outline Color", "INPUT", "NodeSocketColor", default=(1.0, 1.0, 1.0, 1.0))
    _socket(group, "Glow", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Stack Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Stack Position", "INPUT", "NodeSocketInt", default=0, minimum=-1000000, maximum=1000000)
    _socket(group, "Cycle Length", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=1000000)
    _socket(group, "Loop", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Start Position", "INPUT", "NodeSocketInt", default=0, minimum=-1000000, maximum=1000000)
    _socket(group, "Use Atlas", "INPUT", "NodeSocketBool", default=False)
    for label in ("Atlas Columns", "Atlas Rows", "Atlas Width", "Atlas Height", "Cell Width", "Cell Height", "Table Rows"):
        _socket(group, label, "INPUT", "NodeSocketInt", default=1, minimum=1, maximum=65536)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    display_order = (
        "Geometry", "Slices", "Frame Step", "Fixed Start", "Start Frame", "Show Plane",
        "Spacing", "Offset X", "Offset Y", "Scale Step", "Rotation X", "Rotation Y", "Twist",
        "Glow", "Front Slices", "Front Opacity", "Back Opacity", "Depth Fade", "Luminance Opacity",
        "Outline", "Outline Width", "Outline Color", "Detail",
    )
    interface = group.interface
    for position, label in enumerate(display_order):
        item = next(
            (entry for entry in interface.items_tree
             if getattr(entry, "in_out", "") == "INPUT" and entry.name == label),
            None,
        )
        if item is None:
            continue
        current = [entry for entry in interface.items_tree if getattr(entry, "in_out", "") == "INPUT"]
        if current.index(item) != position:
            try:
                interface.move(item, item.position - (current.index(item) - position))
            except (AttributeError, RuntimeError, TypeError, ValueError):
                pass
    for item in group.interface.items_tree:
        if getattr(item, "in_out", "") == "INPUT" and item.name in FBP_FRAME_STACK_RUNTIME_INPUTS:
            try:
                item.hide_in_modifier = True
            except (AttributeError, TypeError, ValueError):
                pass
    inp, out = _group_io(group)
    inp.location = (-3200, 0)
    links = group.links

    # Slice 0 is the plane itself unless Show Plane is off.
    first_index = _node(group, "GeometryNodeSwitch", "Frame Stack First Index", -2900, -200)
    first_index.input_type = "INT"
    first_index.inputs["False"].default_value = 0
    first_index.inputs["True"].default_value = 1
    links.new(inp.outputs["Show Plane"], first_index.inputs["Switch"])
    count = _math(group, "SUBTRACT", "Frame Stack Count", -2680, -200, inp.outputs["Slices"], first_index.outputs["Output"])
    safe_count = _math(group, "MAXIMUM", "Frame Stack Safe Count", -2460, -200, value_1=count.outputs[0], value_2=0.0)
    last_index = _math(group, "SUBTRACT", "Frame Stack Last Index", -2680, -420, value_1=inp.outputs["Slices"], value_2=1.0)

    # ---- Atlas path: instances of the plane, one atlas cell each. ----
    ay = 2400
    proto = _node(group, "GeometryNodeGeometryToInstance", "Frame Stack Slice", -2460, ay)
    # Stitches have no UVs of their own, only the point of the plane they
    # show: kept on each copy, it tells the material where to read the frame.
    stitch_uv = _node(group, "GeometryNodeInputNamedAttribute", "Frame Stack Stitch UV", -2900, ay - 200)
    stitch_uv.data_type = "FLOAT_VECTOR"
    stitch_uv.inputs["Name"].default_value = "fbp_yarn_uv"
    store_stitch = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Stitch UV", -2680, ay)
    store_stitch.data_type = "FLOAT_VECTOR"
    store_stitch.domain = "INSTANCE"
    store_stitch.inputs["Name"].default_value = "fbp_frame_stack_uv"
    links.new(inp.outputs["Geometry"], store_stitch.inputs["Geometry"])
    links.new(stitch_uv.outputs["Exists"], store_stitch.inputs["Selection"])
    links.new(stitch_uv.outputs["Attribute"], store_stitch.inputs["Value"])
    links.new(store_stitch.outputs["Geometry"], proto.inputs["Geometry"])
    duplicates = _node(group, "GeometryNodeDuplicateElements", "Frame Stack Slices", -2240, ay)
    duplicates.domain = "INSTANCE"
    links.new(proto.outputs["Instances"], duplicates.inputs["Geometry"])
    links.new(safe_count.outputs[0], duplicates.inputs["Amount"])
    index = _math(group, "ADD", "Frame Stack Index", -2020, ay - 300, duplicates.outputs["Duplicate Index"], first_index.outputs["Output"])
    q, in_range = _frame_stack_position(group, inp, index.outputs[0], prefix="Frame Stack", x=-1800, y=ay - 300)

    # Timing table: one pixel per playback position, R = atlas cell, G = 1
    # once that cell holds the position's frame.
    table_width = float(FBP_FRAME_STACK_TABLE_WIDTH)
    column = _math(group, "FLOORED_MODULO", "Frame Stack Table Column", -400, ay - 300, value_1=q, value_2=table_width)
    table_u = _math(group, "MULTIPLY_ADD", "Frame Stack Table U", -180, ay - 300, column.outputs[0])
    table_u.inputs[1].default_value = 1.0 / table_width
    table_u.inputs[2].default_value = 0.5 / table_width
    row_raw = _math(group, "DIVIDE", "Frame Stack Table Row Raw", -400, ay - 500, value_1=q, value_2=table_width)
    row = _math(group, "FLOOR", "Frame Stack Table Row", -180, ay - 500, row_raw.outputs[0])
    row_center = _math(group, "ADD", "Frame Stack Table Row Center", 40, ay - 500, value_1=row.outputs[0], value_2=0.5)
    table_v = _math(group, "DIVIDE", "Frame Stack Table V", 260, ay - 500, row_center.outputs[0], inp.outputs["Table Rows"])
    table_uv = _node(group, "ShaderNodeCombineXYZ", "Frame Stack Table UV", 480, ay - 400)
    links.new(table_u.outputs[0], table_uv.inputs["X"])
    links.new(table_v.outputs[0], table_uv.inputs["Y"])
    table = _node(group, "GeometryNodeImageTexture", "Frame Stack Timing Table", 700, ay - 400)
    table["fbp_frame_stack_table_node"] = True
    try:
        table.extension = "EXTEND"
        table.interpolation = "Closest"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(table_uv.outputs[0], table.inputs["Vector"])
    channels = _node(group, "FunctionNodeSeparateColor", "Frame Stack Table Channels", 920, ay - 400)
    links.new(table.outputs["Color"], channels.inputs["Color"])
    ready = _math(group, "MULTIPLY", "Frame Stack Slice Ready", 1140, ay - 200, in_range, channels.outputs["Green"])
    hidden = _math(group, "LESS_THAN", "Frame Stack Slice Hidden", 1360, ay - 200, value_1=ready.outputs[0], value_2=0.5)

    # Cell rectangle in atlas UV: origin at the first texel centre, span
    # to the last one, so linear filtering never reads a neighbour.
    cell = _node(group, "FunctionNodeFloatToInt", "Frame Stack Cell", 1140, ay - 700)
    cell.rounding_mode = "ROUND"
    links.new(channels.outputs["Red"], cell.inputs[0])
    cell_column = _math(group, "FLOORED_MODULO", "Frame Stack Cell Column", 1360, ay - 600, cell.outputs[0], inp.outputs["Atlas Columns"])
    cell_row_raw = _math(group, "DIVIDE", "Frame Stack Cell Row Raw", 1360, ay - 800, cell.outputs[0], inp.outputs["Atlas Columns"])
    cell_row = _math(group, "FLOOR", "Frame Stack Cell Row", 1580, ay - 800, cell_row_raw.outputs[0])

    def cell_axis(cell_socket, size_socket, atlas_socket, label, y):
        start = _math(group, "MULTIPLY_ADD", f"Frame Stack Cell {label} Start", 1800, y, cell_socket, size_socket)
        start.inputs[2].default_value = 0.5
        origin = _math(group, "DIVIDE", f"Frame Stack Cell {label} Origin", 2020, y, start.outputs[0], atlas_socket)
        inner = _math(group, "SUBTRACT", f"Frame Stack Cell {label} Inner", 1800, y - 160, value_1=size_socket, value_2=1.0)
        span = _math(group, "DIVIDE", f"Frame Stack Cell {label} Span", 2020, y - 160, inner.outputs[0], atlas_socket)
        return origin.outputs[0], span.outputs[0]

    u0, du = cell_axis(cell_column.outputs[0], inp.outputs["Cell Width"], inp.outputs["Atlas Width"], "U", ay - 600)
    v0, dv = cell_axis(cell_row.outputs[0], inp.outputs["Cell Height"], inp.outputs["Atlas Height"], "V", ay - 1000)
    rect = _node(group, "FunctionNodeCombineColor", "Frame Stack Cell Rect", 2240, ay - 800)
    links.new(u0, rect.inputs["Red"])
    links.new(v0, rect.inputs["Green"])
    links.new(du, rect.inputs["Blue"])
    links.new(dv, rect.inputs["Alpha"])

    keep = _node(group, "GeometryNodeDeleteGeometry", "Frame Stack Drop Empty Slices", 1580, ay)
    keep.domain = "INSTANCE"
    links.new(duplicates.outputs["Geometry"], keep.inputs["Geometry"])
    links.new(hidden.outputs[0], keep.inputs["Selection"])
    store_rect = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Cell", 2460, ay)
    store_rect.data_type = "FLOAT_COLOR"
    store_rect.domain = "INSTANCE"
    store_rect.inputs["Name"].default_value = "fbp_frame_stack_cell"
    links.new(keep.outputs["Geometry"], store_rect.inputs["Geometry"])
    links.new(rect.outputs["Color"], store_rect.inputs["Value"])
    atlas_opacity = _frame_stack_opacity(
        group, inp, index.outputs[0], last_index.outputs[0], prefix="Frame Stack", x=1800, y=ay + 600,
    )
    store_opacity = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Opacity", 2680, ay)
    store_opacity.data_type = "FLOAT"
    store_opacity.domain = "INSTANCE"
    store_opacity.inputs["Name"].default_value = "fbp_frame_stack_alpha"
    # The material reads the cell from the mesh or from the instance, and the
    # alpha of a missing colour is 1: the cell height travels on its own.
    store_height = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Cell Height", 2570, ay - 200)
    store_height.data_type = "FLOAT"
    store_height.domain = "INSTANCE"
    store_height.inputs["Name"].default_value = "fbp_frame_stack_cell_height"
    links.new(store_rect.outputs["Geometry"], store_height.inputs["Geometry"])
    links.new(dv, store_height.inputs["Value"])
    links.new(store_height.outputs["Geometry"], store_opacity.inputs["Geometry"])
    links.new(atlas_opacity, store_opacity.inputs["Value"])
    a_translation, a_rotation, _a_scale, a_scale_vector = _frame_stack_transform(
        group, index.outputs[0], inp, prefix="Frame Stack Slice", x=1800, y=ay + 1200,
    )
    a_transform = _node(group, "FunctionNodeCombineTransform", "Frame Stack Slice Transform", 2680, ay + 1000)
    links.new(a_translation, a_transform.inputs["Translation"])
    links.new(a_rotation, a_transform.inputs["Rotation"])
    links.new(a_scale_vector, a_transform.inputs["Scale"])
    place = _node(group, "GeometryNodeSetInstanceTransform", "Place Frame Stack Slices", 2900, ay)
    links.new(store_opacity.outputs["Geometry"], place.inputs["Instances"])
    links.new(a_transform.outputs["Transform"], place.inputs["Transform"])
    realize = _node(group, "GeometryNodeRealizeInstances", "Realize Frame Stack Slices", 3120, ay)
    links.new(place.outputs["Instances"], realize.inputs["Geometry"])
    atlas_flag = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Atlas Flag", 3340, ay)
    atlas_flag.data_type = "FLOAT"
    atlas_flag.domain = "POINT"
    atlas_flag.inputs["Name"].default_value = "fbp_frame_stack_atlas"
    atlas_flag.inputs["Value"].default_value = 1.0
    # Every realized slice is a full copy of what reaches this effect. A plane
    # costs nothing, a knitted or Crystal mesh fills the memory: those slices
    # stay instances and the material reads the cell from the instance.
    _sample, input_faces = face_estimate(group, inp.outputs["Geometry"], "Frame Stack Input", 1600, ay + 2000)
    stack_faces = _math(group, "MULTIPLY", "Frame Stack Total Faces", 2900, ay + 1800, input_faces, safe_count.outputs[0])
    heavy = _math(group, "GREATER_THAN", "Frame Stack Is Heavy", 3120, ay + 1800, value_1=stack_faces.outputs[0], value_2=float(FRAME_STACK_FACE_BUDGET))
    slice_geometry = _node(group, "GeometryNodeSwitch", "Frame Stack Slice Copies", 3230, ay + 300)
    slice_geometry.input_type = "GEOMETRY"
    links.new(heavy.outputs[0], slice_geometry.inputs["Switch"])
    links.new(realize.outputs["Geometry"], slice_geometry.inputs["False"])
    links.new(place.outputs["Instances"], slice_geometry.inputs["True"])
    links.new(slice_geometry.outputs["Output"], atlas_flag.inputs["Geometry"])
    # The material reads the plane UV from its own attribute. UVMap itself is
    # pointed into the slice's atlas cell, so Solid view in Texture color mode,
    # which draws the active image through UVMap, shows each slice's drawing
    # instead of the whole atlas.
    slice_uv = _node(group, "GeometryNodeInputNamedAttribute", "Frame Stack Slice UV", 3340, ay - 400)
    slice_uv.data_type = "FLOAT_VECTOR"
    slice_uv.inputs["Name"].default_value = "UVMap"
    # Stitches have no UVMap. Copied in full, they carry the point they show.
    merged_uv = _node(group, "GeometryNodeInputNamedAttribute", "Frame Stack Copied Stitch UV", 3340, ay - 200)
    merged_uv.data_type = "FLOAT_VECTOR"
    merged_uv.inputs["Name"].default_value = "fbp_yarn_uv"
    shown_uv = _vector_math(group, "ADD", "Frame Stack Shown UV", 3450, ay - 300, slice_uv.outputs["Attribute"], merged_uv.outputs["Attribute"])
    keep_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Plane UV", 3560, ay)
    keep_uv.data_type = "FLOAT2"
    keep_uv.domain = "CORNER"
    keep_uv.inputs["Name"].default_value = "fbp_frame_stack_uv"
    links.new(atlas_flag.outputs["Geometry"], keep_uv.inputs["Geometry"])
    links.new(shown_uv.outputs["Vector"], keep_uv.inputs["Value"])
    cell = _node(group, "GeometryNodeInputNamedAttribute", "Frame Stack Slice Cell", 3340, ay - 600)
    cell.data_type = "FLOAT_COLOR"
    cell.inputs["Name"].default_value = "fbp_frame_stack_cell"
    cell_parts = _node(group, "FunctionNodeSeparateColor", "Frame Stack Slice Cell Parts", 3560, ay - 600)
    links.new(cell.outputs["Attribute"], cell_parts.inputs["Color"])
    cell_origin = _node(group, "ShaderNodeCombineXYZ", "Frame Stack Slice Cell Origin", 3780, ay - 500)
    links.new(cell_parts.outputs["Red"], cell_origin.inputs["X"])
    links.new(cell_parts.outputs["Green"], cell_origin.inputs["Y"])
    cell_size = _node(group, "ShaderNodeCombineXYZ", "Frame Stack Slice Cell Size", 3780, ay - 700)
    links.new(cell_parts.outputs["Blue"], cell_size.inputs["X"])
    links.new(cell_parts.outputs["Alpha"], cell_size.inputs["Y"])
    clamped_uv = _node(group, "ShaderNodeVectorMath", "Frame Stack Slice UV Clamp", 3560, ay - 400)
    clamped_uv.operation = "MAXIMUM"
    links.new(shown_uv.outputs["Vector"], clamped_uv.inputs[0])
    clamped_uv.inputs[1].default_value = (0.0, 0.0, 0.0)
    clamped_uv_top = _node(group, "ShaderNodeVectorMath", "Frame Stack Slice UV Clamp Top", 3780, ay - 300)
    clamped_uv_top.operation = "MINIMUM"
    links.new(clamped_uv.outputs["Vector"], clamped_uv_top.inputs[0])
    clamped_uv_top.inputs[1].default_value = (1.0, 1.0, 0.0)
    cell_uv = _node(group, "ShaderNodeVectorMath", "Frame Stack Slice Atlas UV", 4000, ay - 400)
    cell_uv.operation = "MULTIPLY_ADD"
    links.new(clamped_uv_top.outputs["Vector"], cell_uv.inputs[0])
    links.new(cell_size.outputs["Vector"], cell_uv.inputs[1])
    links.new(cell_origin.outputs["Vector"], cell_uv.inputs[2])
    atlas_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Atlas UVMap", 4220, ay)
    atlas_uv.data_type = "FLOAT2"
    atlas_uv.domain = "CORNER"
    atlas_uv.inputs["Name"].default_value = "UVMap"
    links.new(keep_uv.outputs["Geometry"], atlas_uv.inputs["Geometry"])
    links.new(cell_uv.outputs["Vector"], atlas_uv.inputs["Value"])
    slice_output = _node(group, "GeometryNodeSwitch", "Frame Stack Slice Output", 4440, ay)
    slice_output.input_type = "GEOMETRY"
    links.new(heavy.outputs[0], slice_output.inputs["Switch"])
    links.new(atlas_uv.outputs["Geometry"], slice_output.inputs["False"])
    links.new(keep_uv.outputs["Geometry"], slice_output.inputs["True"])
    atlas_slices = slice_output.outputs["Output"]

    # ---- Video path: one decoded movie frame per slice, per vertex. ----
    vy = -1200
    grid = _aspect_remesh(group, inp.outputs["Geometry"], inp.outputs["Detail"], prefix="Frame Stack", x=-2460, y=vy, triangulate=False)
    repeat_in = _node(group, "GeometryNodeRepeatInput", "Frame Stack Repeat", -2020, vy)
    repeat_out = _node(group, "GeometryNodeRepeatOutput", "Frame Stack Repeat End", 2900, vy)
    repeat_in.pair_with_output(repeat_out)
    links.new(safe_count.outputs[0], repeat_in.inputs["Iterations"])
    v_index = _math(group, "ADD", "Frame Stack Video Index", -1800, vy - 300, repeat_in.outputs["Iteration"], first_index.outputs["Output"])
    v_q, v_in_range = _frame_stack_position(group, inp, v_index.outputs[0], prefix="Frame Stack Video", x=-1580, y=vy - 300)
    v_frame_float = _math(group, "ADD", "Frame Stack Video Frame Number", 0, vy - 300, value_1=v_q, value_2=1.0)
    v_frame = _node(group, "FunctionNodeFloatToInt", "Frame Stack Video Frame", 220, vy - 300)
    v_frame.rounding_mode = "ROUND"
    links.new(v_frame_float.outputs[0], v_frame.inputs[0])
    uv = _node(group, "GeometryNodeInputNamedAttribute", "Frame Stack UVMap", 0, vy + 300)
    uv.data_type = "FLOAT_VECTOR"
    uv.inputs["Name"].default_value = "UVMap"
    image = _node(group, "GeometryNodeImageTexture", "Frame Stack Image", 440, vy + 200)
    image["fbp_alpha_image_node"] = True
    try:
        image.extension = "EXTEND"
        image.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(uv.outputs["Attribute"], image.inputs["Vector"])
    links.new(v_frame.outputs[0], image.inputs["Frame"])
    # Luminance key on the sampled colour (the atlas path keys in the material).
    luminance = _vector_math(group, "DOT_PRODUCT", "Frame Stack Video Luminance", 660, vy + 600, image.outputs["Color"])
    luminance.inputs[1].default_value = (0.2126, 0.7152, 0.0722)
    dark_key = _math(group, "SUBTRACT", "Frame Stack Video Dark Key", 880, vy + 700, value_1=1.0, value_2=luminance.outputs["Value"])
    bright = _math(group, "GREATER_THAN", "Frame Stack Video Bright Key", 880, vy + 900, value_1=inp.outputs["Luminance Opacity"], value_2=0.0)
    key = _node(group, "GeometryNodeSwitch", "Frame Stack Video Key", 1100, vy + 700)
    key.input_type = "FLOAT"
    links.new(bright.outputs[0], key.inputs["Switch"])
    links.new(dark_key.outputs[0], key.inputs["False"])
    links.new(luminance.outputs["Value"], key.inputs["True"])
    key_amount = _math(group, "ABSOLUTE", "Frame Stack Video Key Amount", 1100, vy + 900, inp.outputs["Luminance Opacity"])
    key_factor = _math(group, "MULTIPLY_ADD", "Frame Stack Video Key Factor", 1320, vy + 700, value_2=key_amount.outputs[0])
    key_offset = _math(group, "SUBTRACT", "Frame Stack Video Key Offset", 1320, vy + 900, value_1=key.outputs["Output"], value_2=1.0)
    links.new(key_offset.outputs[0], key_factor.inputs[0])
    key_factor.inputs[2].default_value = 1.0
    v_opacity = _frame_stack_opacity(
        group, inp, v_index.outputs[0], last_index.outputs[0], prefix="Frame Stack Video", x=660, y=vy - 900,
    )
    v_alpha = _math(group, "MULTIPLY", "Frame Stack Video Alpha", 1540, vy + 300, image.outputs["Alpha"], v_opacity)
    v_keyed = _math(group, "MULTIPLY", "Frame Stack Video Keyed Alpha", 1760, vy + 300, v_alpha.outputs[0], key_factor.outputs[0])
    v_keyed.use_clamp = True
    v_shown = _math(group, "MULTIPLY", "Frame Stack Video Shown Alpha", 1980, vy + 300, v_keyed.outputs[0], v_in_range)
    v_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Video Color", 1540, vy)
    v_color.data_type = "FLOAT_COLOR"
    v_color.domain = "POINT"
    v_color.inputs["Name"].default_value = "fbp_frame_stack_color"
    links.new(grid, v_color.inputs["Geometry"])
    links.new(image.outputs["Color"], v_color.inputs["Value"])
    v_store_alpha = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Video Alpha", 2200, vy)
    v_store_alpha.data_type = "FLOAT"
    v_store_alpha.domain = "POINT"
    v_store_alpha.inputs["Name"].default_value = "fbp_frame_stack_alpha"
    links.new(v_color.outputs["Geometry"], v_store_alpha.inputs["Geometry"])
    links.new(v_shown.outputs[0], v_store_alpha.inputs["Value"])
    v_translation, v_rotation, _v_scale, v_scale_vector = _frame_stack_transform(
        group, v_index.outputs[0], inp, prefix="Frame Stack Video Slice", x=1540, y=vy - 1500,
    )
    v_place = _node(group, "GeometryNodeTransform", "Place Frame Stack Video Slice", 2420, vy)
    links.new(v_store_alpha.outputs["Geometry"], v_place.inputs["Geometry"])
    links.new(v_translation, v_place.inputs["Translation"])
    links.new(v_rotation, v_place.inputs["Rotation"])
    links.new(v_scale_vector, v_place.inputs["Scale"])
    v_instance = _node(group, "GeometryNodeGeometryToInstance", "Frame Stack Video Slice Instance", 2640, vy + 200)
    links.new(v_place.outputs["Geometry"], v_instance.inputs["Geometry"])
    v_join = _node(group, "GeometryNodeJoinGeometry", "Join Frame Stack Video Slices", 2760, vy)
    links.new(v_instance.outputs["Instances"], v_join.inputs["Geometry"])
    links.new(repeat_in.outputs["Geometry"], v_join.inputs["Geometry"])
    links.new(v_join.outputs["Geometry"], repeat_out.inputs["Geometry"])
    v_realize = _node(group, "GeometryNodeRealizeInstances", "Realize Frame Stack Video Slices", 3120, vy)
    links.new(repeat_out.outputs["Geometry"], v_realize.inputs["Geometry"])

    # Only the selected path is evaluated (the Switch node is lazy).
    path = _node(group, "GeometryNodeSwitch", "Frame Stack Slice Path", 3560, 600)
    path.input_type = "GEOMETRY"
    links.new(inp.outputs["Use Atlas"], path.inputs["Switch"])
    links.new(v_realize.outputs["Geometry"], path.inputs["False"])
    links.new(atlas_slices, path.inputs["True"])
    glow = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Glow", 3780, 600)
    glow.data_type = "FLOAT"
    glow.domain = "POINT"
    glow.inputs["Name"].default_value = "fbp_frame_stack_glow"
    links.new(path.outputs["Output"], glow.inputs["Geometry"])
    links.new(inp.outputs["Glow"], glow.inputs["Value"])
    key_store = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Key", 4000, 600)
    key_store.data_type = "FLOAT"
    key_store.domain = "POINT"
    key_store.inputs["Name"].default_value = "fbp_frame_stack_key"
    links.new(glow.outputs["Geometry"], key_store.inputs["Geometry"])
    links.new(inp.outputs["Luminance Opacity"], key_store.inputs["Value"])
    slice_material = _node(group, "GeometryNodeSetMaterial", "Frame Stack Material", 4220, 600)
    links.new(key_store.outputs["Geometry"], slice_material.inputs["Geometry"])
    links.new(inp.outputs["Stack Material"], slice_material.inputs["Material"])

    # ---- Outline: the frame of slice 0 and of the last slice, and the
    # four corner lines through every slice. ----
    oy = -4200
    neighbors = _node(group, "GeometryNodeInputMeshEdgeNeighbors", "Frame Stack Edge Neighbors", -400, oy)
    boundary = _math(group, "LESS_THAN", "Frame Stack Boundary", -180, oy, value_1=neighbors.outputs["Face Count"], value_2=1.5)
    first_frame = _node(group, "GeometryNodeMeshToCurve", "Frame Stack First Frame", 40, oy)
    links.new(inp.outputs["Geometry"], first_frame.inputs["Mesh"])
    links.new(boundary.outputs[0], first_frame.inputs["Selection"])
    l_translation, l_rotation, _l_scale, l_scale_vector = _frame_stack_transform(
        group, last_index.outputs[0], inp, prefix="Frame Stack Last", x=-400, y=oy - 400,
    )
    last_frame = _node(group, "GeometryNodeTransform", "Frame Stack Last Frame Place", 480, oy)
    links.new(first_frame.outputs["Curve"], last_frame.inputs["Geometry"])
    links.new(l_translation, last_frame.inputs["Translation"])
    links.new(l_rotation, last_frame.inputs["Rotation"])
    links.new(l_scale_vector, last_frame.inputs["Scale"])
    emit_last = _math(group, "GREATER_THAN", "Frame Stack Emit Last Frame", 480, oy - 300, value_1=last_index.outputs[0], value_2=0.5)
    last_switch = _node(group, "GeometryNodeSwitch", "Frame Stack Last Frame", 700, oy)
    last_switch.input_type = "GEOMETRY"
    links.new(emit_last.outputs[0], last_switch.inputs["Switch"])
    links.new(last_frame.outputs["Geometry"], last_switch.inputs["True"])

    bounds = _node(group, "GeometryNodeBoundBox", "Frame Stack Bounds", -400, oy - 1200)
    links.new(inp.outputs["Geometry"], bounds.inputs["Geometry"])
    corner_count = _math(group, "MULTIPLY", "Frame Stack Corner Count", -400, oy - 1450, value_1=inp.outputs["Slices"], value_2=4.0)
    corner_points = _node(group, "GeometryNodePoints", "Frame Stack Corner Points", -180, oy - 1450)
    links.new(corner_count.outputs[0], corner_points.inputs["Count"])
    point_index = _node(group, "GeometryNodeInputIndex", "Frame Stack Corner Index", -400, oy - 1700)
    corner_id = _math(group, "FLOORED_MODULO", "Frame Stack Corner Id", -180, oy - 1700, value_1=point_index.outputs["Index"], value_2=4.0)
    corner_slice_raw = _math(group, "DIVIDE", "Frame Stack Corner Slice Raw", -180, oy - 1900, value_1=point_index.outputs["Index"], value_2=4.0)
    corner_slice = _math(group, "FLOOR", "Frame Stack Corner Slice", 40, oy - 1900, corner_slice_raw.outputs[0])
    use_max_x = _math(group, "COMPARE", "Frame Stack Corner Right", 40, oy - 1700, value_1=corner_id.outputs[0], value_2=1.5)
    use_max_x.inputs[2].default_value = 0.6
    use_max_y = _math(group, "GREATER_THAN", "Frame Stack Corner Top", 40, oy - 1550, value_1=corner_id.outputs[0], value_2=1.5)
    corner_x = _node(group, "GeometryNodeSwitch", "Frame Stack Corner X", 260, oy - 1700)
    corner_y = _node(group, "GeometryNodeSwitch", "Frame Stack Corner Y", 260, oy - 1550)
    corner_x.input_type = "VECTOR"
    corner_y.input_type = "VECTOR"
    links.new(use_max_x.outputs[0], corner_x.inputs["Switch"])
    links.new(bounds.outputs["Min"], corner_x.inputs["False"])
    links.new(bounds.outputs["Max"], corner_x.inputs["True"])
    links.new(use_max_y.outputs[0], corner_y.inputs["Switch"])
    links.new(bounds.outputs["Min"], corner_y.inputs["False"])
    links.new(bounds.outputs["Max"], corner_y.inputs["True"])
    split_x = _node(group, "ShaderNodeSeparateXYZ", "Frame Stack Corner X Parts", 480, oy - 1700)
    split_y = _node(group, "ShaderNodeSeparateXYZ", "Frame Stack Corner Y Parts", 480, oy - 1550)
    links.new(corner_x.outputs["Output"], split_x.inputs[0])
    links.new(corner_y.outputs["Output"], split_y.inputs[0])
    corner = _node(group, "ShaderNodeCombineXYZ", "Frame Stack Corner", 700, oy - 1600)
    links.new(split_x.outputs["X"], corner.inputs["X"])
    links.new(split_y.outputs["Y"], corner.inputs["Y"])
    links.new(split_x.outputs["Z"], corner.inputs["Z"])
    k_translation, k_rotation, k_scale, _k_scale_vector = _frame_stack_transform(
        group, corner_slice.outputs[0], inp, prefix="Frame Stack Corner", x=40, y=oy - 2400,
    )
    scaled_corner = _vector_math(group, "SCALE", "Frame Stack Scaled Corner", 920, oy - 1600, corner.outputs[0])
    links.new(k_scale, scaled_corner.inputs["Scale"])
    rotated_corner = _node(group, "FunctionNodeRotateVector", "Frame Stack Rotated Corner", 1140, oy - 1600)
    links.new(scaled_corner.outputs["Vector"], rotated_corner.inputs["Vector"])
    links.new(k_rotation, rotated_corner.inputs["Rotation"])
    placed_corner = _vector_math(group, "ADD", "Frame Stack Placed Corner", 1360, oy - 1600, rotated_corner.outputs[0], k_translation)
    corner_position = _node(group, "GeometryNodeSetPosition", "Frame Stack Corner Position", 1580, oy - 1450)
    links.new(corner_points.outputs["Points"], corner_position.inputs["Geometry"])
    links.new(placed_corner.outputs["Vector"], corner_position.inputs["Position"])
    corner_curves = _node(group, "GeometryNodePointsToCurves", "Frame Stack Corner Lines", 1800, oy - 1450)
    links.new(corner_position.outputs["Geometry"], corner_curves.inputs["Points"])
    links.new(corner_id.outputs[0], corner_curves.inputs["Curve Group ID"])
    links.new(corner_slice.outputs[0], corner_curves.inputs["Weight"])

    all_outline = _node(group, "GeometryNodeJoinGeometry", "Frame Stack Outline Curves", 2020, oy)
    links.new(last_switch.outputs["Output"], all_outline.inputs["Geometry"])
    links.new(first_frame.outputs["Curve"], all_outline.inputs["Geometry"])
    links.new(corner_curves.outputs["Curves"], all_outline.inputs["Geometry"])
    outline_radius = _math(group, "MULTIPLY", "Frame Stack Outline Radius", 2020, oy - 300, value_1=inp.outputs["Outline Width"], value_2=0.5)
    outline_profile = _node(group, "GeometryNodeCurvePrimitiveCircle", "Frame Stack Outline Profile", 2240, oy - 300)
    outline_profile.inputs["Resolution"].default_value = 6
    links.new(outline_radius.outputs[0], outline_profile.inputs["Radius"])
    outline_mesh = _node(group, "GeometryNodeCurveToMesh", "Frame Stack Outline Mesh", 2460, oy)
    links.new(all_outline.outputs["Geometry"], outline_mesh.inputs["Curve"])
    links.new(outline_profile.outputs["Curve"], outline_mesh.inputs["Profile Curve"])
    # The outline shares the slice material: opaque, never glowing.
    outline_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Outline Color", 2680, oy)
    outline_color.data_type = "FLOAT_COLOR"
    outline_color.domain = "POINT"
    outline_color.inputs["Name"].default_value = "fbp_frame_stack_color"
    links.new(outline_mesh.outputs["Mesh"], outline_color.inputs["Geometry"])
    links.new(inp.outputs["Outline Color"], outline_color.inputs["Value"])
    outline_alpha = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Outline Alpha", 2900, oy)
    outline_alpha.data_type = "FLOAT"
    outline_alpha.domain = "POINT"
    outline_alpha.inputs["Name"].default_value = "fbp_frame_stack_alpha"
    outline_alpha.inputs["Value"].default_value = 1.0
    links.new(outline_color.outputs["Geometry"], outline_alpha.inputs["Geometry"])
    outline_material = _node(group, "GeometryNodeSetMaterial", "Frame Stack Outline Material", 3120, oy)
    links.new(outline_alpha.outputs["Geometry"], outline_material.inputs["Geometry"])
    links.new(inp.outputs["Stack Material"], outline_material.inputs["Material"])
    outline_switch = _node(group, "GeometryNodeSwitch", "Frame Stack Show Outline", 3340, oy)
    outline_switch.input_type = "GEOMETRY"
    links.new(inp.outputs["Outline"], outline_switch.inputs["Switch"])
    links.new(outline_material.outputs["Geometry"], outline_switch.inputs["True"])

    plane_switch = _node(group, "GeometryNodeSwitch", "Frame Stack Show Plane", 3780, 1200)
    plane_switch.input_type = "GEOMETRY"
    links.new(inp.outputs["Show Plane"], plane_switch.inputs["Switch"])
    links.new(inp.outputs["Geometry"], plane_switch.inputs["True"])
    join = _node(group, "GeometryNodeJoinGeometry", "Join Frame Stack", 4460, 400)
    join["fbp_preserve_unmasked_geometry"] = True
    links.new(plane_switch.outputs["Output"], join.inputs["Geometry"])
    slices = _node(group, "GeometryNodeJoinGeometry", "Frame Stack Slices", 3780, 700)
    links.new(slice_material.outputs["Geometry"], slices.inputs["Geometry"])
    links.new(outline_switch.outputs["Output"], slices.inputs["Geometry"])
    links.new(_mark_pieces(group, slices.outputs["Geometry"], prefix="Frame Stack", x=4000, y=700), join.inputs["Geometry"])
    links.new(join.outputs["Geometry"], out.inputs["Geometry"])
    out.location = (4700, 400)
    group["fbp_hidden_inputs"] = list(FBP_FRAME_STACK_RUNTIME_INPUTS)
    group["fbp_frame_stack_contract_version"] = 6
    group["fbp_effect_contract_version"] = 8
    return group


def _create_knit_crochet(name):
    """Turn the plane into knitted or crocheted yarn coloured by the image.

    One stitch prototype (two V legs for knit, a head and two posts for
    crochet) is built from closed loops whose top dips behind the next row,
    swept with a twisted star profile so the plies show, and instanced on a
    stitch grid that follows the plane bounds. Every stitch samples the
    image colour and alpha at the nearest plane UV; transparent stitches are
    dropped.
    """
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Stitch Type", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=1)
    _socket(group, "Columns", "INPUT", "NodeSocketInt", default=40, minimum=2, maximum=1000)
    _socket(group, "Row Height", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.3, maximum=3.0)
    _socket(group, "Loop Width", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.3, maximum=2.0)
    _socket(group, "Thickness", "INPUT", "NodeSocketFloat", default=0.13, minimum=0.01, maximum=0.6)
    _socket(group, "Plies", "INPUT", "NodeSocketInt", default=3, minimum=2, maximum=8)
    _socket(group, "Twist", "INPUT", "NodeSocketFloat", default=1.5, minimum=-20.0, maximum=20.0)
    _socket(group, "Color Variation", "INPUT", "NodeSocketFloat", default=0.12, minimum=0.0, maximum=1.0)
    _socket(group, "Jitter", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, maximum=1.0)
    _socket(group, "Seed", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2147483647)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Fuzz", "INPUT", "NodeSocketFloat", default=0.6, minimum=0.0, maximum=1.0)
    _socket(group, "Self Light", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=4.0)
    _socket(group, "Show Plane", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Yarn Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    L = group.links.new
    X = -3000

    # Stitch size from the plane bounds.
    plane, pieces = _plane_and_pieces(group, inp.outputs["Geometry"], prefix="Yarn", x=X - 700, y=600)
    bounds = _node(group, "GeometryNodeBoundBox", "Yarn Bounds", X, 600)
    L(plane, bounds.inputs["Geometry"])
    size = _vector_math(group, "SUBTRACT", "Yarn Size", X + 220, 640)
    L(bounds.outputs["Max"], size.inputs[0]); L(bounds.outputs["Min"], size.inputs[1])
    center = _vector_math(group, "ADD", "Yarn Center Sum", X + 220, 480)
    L(bounds.outputs["Max"], center.inputs[0]); L(bounds.outputs["Min"], center.inputs[1])
    center_half = _vector_math(group, "SCALE", "Yarn Center", X + 440, 480)
    center_half.inputs["Scale"].default_value = 0.5
    L(center.outputs[0], center_half.inputs[0])
    size_xyz = _node(group, "ShaderNodeSeparateXYZ", "Yarn Size XYZ", X + 440, 660)
    L(size.outputs[0], size_xyz.inputs[0])
    stitch_w = _math(group, "DIVIDE", "Yarn Stitch Width", X + 660, 700)
    L(size_xyz.outputs["X"], stitch_w.inputs[0]); L(inp.outputs["Columns"], stitch_w.inputs[1])
    # Knit rows overlap (0.62 of the stitch width), crochet rows barely do.
    base_row = _node(group, "GeometryNodeSwitch", "Yarn Base Row", X + 660, 500)
    base_row.input_type = "FLOAT"
    base_row.inputs["False"].default_value = 0.62
    base_row.inputs["True"].default_value = 0.9
    is_crochet = _math(group, "GREATER_THAN", "Yarn Is Crochet", X + 440, 300, value_2=0.5)
    L(inp.outputs["Stitch Type"], is_crochet.inputs[0])
    L(is_crochet.outputs[0], base_row.inputs["Switch"])
    row_ratio = _math(group, "MULTIPLY", "Yarn Row Ratio", X + 880, 500)
    L(base_row.outputs["Output"], row_ratio.inputs[0]); L(inp.outputs["Row Height"], row_ratio.inputs[1])
    row_pitch = _math(group, "MULTIPLY", "Yarn Row Pitch", X + 1100, 600)
    L(stitch_w.outputs[0], row_pitch.inputs[0]); L(row_ratio.outputs[0], row_pitch.inputs[1])
    rows_raw = _math(group, "DIVIDE", "Yarn Rows Raw", X + 1100, 800)
    L(size_xyz.outputs["Y"], rows_raw.inputs[0]); L(row_pitch.outputs[0], rows_raw.inputs[1])
    rows = _math(group, "CEIL", "Yarn Rows", X + 1320, 800)
    L(rows_raw.outputs[0], rows.inputs[0])
    thickness = _math(group, "MULTIPLY", "Yarn Thickness", X + 880, 300)
    L(stitch_w.outputs[0], thickness.inputs[0]); L(inp.outputs["Thickness"], thickness.inputs[1])

    # Stitch centres.
    grid_w = _math(group, "MULTIPLY", "Yarn Grid Width", X + 1320, 1000)
    cols_minus = _math(group, "SUBTRACT", "Yarn Columns Minus One", X + 1100, 1000, value_2=1.0)
    L(inp.outputs["Columns"], cols_minus.inputs[0])
    L(cols_minus.outputs[0], grid_w.inputs[0]); L(stitch_w.outputs[0], grid_w.inputs[1])
    rows_minus = _math(group, "SUBTRACT", "Yarn Rows Minus One", X + 1540, 800, value_2=1.0)
    L(rows.outputs[0], rows_minus.inputs[0])
    grid_h = _math(group, "MULTIPLY", "Yarn Grid Height", X + 1760, 800)
    L(rows_minus.outputs[0], grid_h.inputs[0]); L(row_pitch.outputs[0], grid_h.inputs[1])
    grid = _node(group, "GeometryNodeMeshGrid", "Yarn Grid", X + 1980, 900)
    L(grid_w.outputs[0], grid.inputs["Size X"]); L(grid_h.outputs[0], grid.inputs["Size Y"])
    L(inp.outputs["Columns"], grid.inputs["Vertices X"]); L(rows.outputs[0], grid.inputs["Vertices Y"])
    points = _node(group, "GeometryNodeMeshToPoints", "Yarn Stitch Points", X + 2200, 900)
    L(grid.outputs["Mesh"], points.inputs["Mesh"])
    # Crochet rows are offset by half a stitch, like bricks.
    position = _node(group, "GeometryNodeInputPosition", "Yarn Point Position", X + 1980, 600)
    pos_xyz = _node(group, "ShaderNodeSeparateXYZ", "Yarn Point XYZ", X + 2200, 600)
    L(position.outputs[0], pos_xyz.inputs[0])
    row_index_raw = _math(group, "DIVIDE", "Yarn Row Position", X + 2420, 600)
    L(pos_xyz.outputs["Y"], row_index_raw.inputs[0]); L(row_pitch.outputs[0], row_index_raw.inputs[1])
    row_index = _math(group, "ROUND", "Yarn Row Index", X + 2640, 600)
    L(row_index_raw.outputs[0], row_index.inputs[0])
    row_odd = _math(group, "FLOORED_MODULO", "Yarn Odd Row", X + 2860, 600, value_2=2.0)
    L(row_index.outputs[0], row_odd.inputs[0])
    shift_amount = _math(group, "MULTIPLY", "Yarn Brick Shift", X + 3080, 600)
    L(row_odd.outputs[0], shift_amount.inputs[0]); L(is_crochet.outputs[0], shift_amount.inputs[1])
    shift = _math(group, "MULTIPLY", "Yarn Brick Offset", X + 3300, 600)
    L(shift_amount.outputs[0], shift.inputs[0])
    half_w = _math(group, "MULTIPLY", "Yarn Half Stitch", X + 3080, 400, value_2=0.5)
    L(stitch_w.outputs[0], half_w.inputs[0]); L(half_w.outputs[0], shift.inputs[1])
    lift = _math(group, "MULTIPLY", "Yarn Lift", X + 3080, 250, value_2=1.6)
    L(thickness.outputs[0], lift.inputs[0])
    base_offset = _node(group, "ShaderNodeCombineXYZ", "Yarn Point Offset", X + 3520, 600)
    L(shift.outputs[0], base_offset.inputs["X"])
    total_offset = _vector_math(group, "ADD", "Yarn Grid Placement", X + 3740, 600)
    L(base_offset.outputs[0], total_offset.inputs[0]); L(center_half.outputs[0], total_offset.inputs[1])
    place = _node(group, "GeometryNodeSetPosition", "Place Yarn Stitches", X + 3960, 900)
    L(points.outputs["Points"], place.inputs["Geometry"]); L(total_offset.outputs[0], place.inputs["Offset"])

    # Colour, alpha and height from the surface under each stitch. Stitches on
    # the rim stand just outside the plane, by half a stitch at most, and take
    # the nearest point; farther away there is a hole.
    on_surface, surface_uv, rise = _surface_below(group, plane, bounds, prefix="Yarn", x=X + 2600, y=1900)
    uv_attr = _node(group, "GeometryNodeInputNamedAttribute", "Yarn Plane UV", X + 3960, 1200)
    uv_attr.data_type = "FLOAT_VECTOR"; uv_attr.inputs["Name"].default_value = "UVMap"
    sample = _node(group, "GeometryNodeSampleNearestSurface", "Yarn Sample UV", X + 4180, 1200)
    sample.data_type = "FLOAT_VECTOR"
    L(plane, sample.inputs["Mesh"]); L(uv_attr.outputs["Attribute"], sample.inputs["Value"])
    nearest = _node(group, "GeometryNodeSampleNearestSurface", "Yarn Nearest Point", X + 3960, 1700)
    nearest.data_type = "FLOAT_VECTOR"
    L(plane, nearest.inputs["Mesh"]); L(position.outputs[0], nearest.inputs["Value"])
    nearest_xyz = _node(group, "ShaderNodeSeparateXYZ", "Yarn Nearest XYZ", X + 4180, 1700)
    L(nearest.outputs["Value"], nearest_xyz.inputs[0])
    gap_x = _math(group, "SUBTRACT", "Yarn Gap X", X + 4400, 1800)
    gap_y = _math(group, "SUBTRACT", "Yarn Gap Y", X + 4400, 1640)
    L(nearest_xyz.outputs["X"], gap_x.inputs[0]); L(pos_xyz.outputs["X"], gap_x.inputs[1])
    L(nearest_xyz.outputs["Y"], gap_y.inputs[0]); L(pos_xyz.outputs["Y"], gap_y.inputs[1])
    gap_v = _node(group, "ShaderNodeCombineXYZ", "Yarn Gap Vector", X + 4620, 1740)
    L(gap_x.outputs[0], gap_v.inputs["X"]); L(gap_y.outputs[0], gap_v.inputs["Y"])
    gap = _vector_math(group, "LENGTH", "Yarn Gap", X + 4840, 1800)
    L(gap_v.outputs[0], gap.inputs[0])
    rim = _math(group, "MULTIPLY", "Yarn Rim Width", X + 4840, 1960, value_2=0.6)
    L(stitch_w.outputs[0], rim.inputs[0])
    near = _math(group, "LESS_THAN", "Yarn Near Surface", X + 5060, 1800)
    L(gap.outputs["Value"], near.inputs[0]); L(rim.outputs[0], near.inputs[1])
    near_valid = _math(group, "MULTIPLY", "Yarn Near Valid Surface", X + 5280, 1800)
    L(near.outputs[0], near_valid.inputs[0]); L(nearest.outputs["Is Valid"], near_valid.inputs[1])
    attached = _math(group, "MAXIMUM", "Yarn On Surface", X + 5500, 1800)
    L(on_surface, attached.inputs[0]); L(near_valid.outputs[0], attached.inputs[1])
    nearest_rise = _math(group, "SUBTRACT", "Yarn Nearest Rise", X + 4400, 1480)
    L(nearest_xyz.outputs["Z"], nearest_rise.inputs[0]); L(pos_xyz.outputs["Z"], nearest_rise.inputs[1])
    pick_uv = _node(group, "GeometryNodeSwitch", "Yarn UV", X + 4290, 1200)
    pick_uv.input_type = "VECTOR"
    L(on_surface, pick_uv.inputs["Switch"]); L(sample.outputs["Value"], pick_uv.inputs["False"]); L(surface_uv, pick_uv.inputs["True"])
    pick_rise = _node(group, "GeometryNodeSwitch", "Yarn Rise", X + 4620, 1480)
    pick_rise.input_type = "FLOAT"
    L(on_surface, pick_rise.inputs["Switch"]); L(nearest_rise.outputs[0], pick_rise.inputs["False"]); L(rise, pick_rise.inputs["True"])
    rise_lift = _math(group, "ADD", "Yarn Lift On Surface", X + 4840, 1480)
    L(pick_rise.outputs["Output"], rise_lift.inputs[0]); L(lift.outputs[0], rise_lift.inputs[1])
    rise_v = _node(group, "ShaderNodeCombineXYZ", "Yarn Surface Offset", X + 5060, 1480)
    L(rise_lift.outputs[0], rise_v.inputs["Z"])
    image = _node(group, "GeometryNodeImageTexture", "Yarn Source Image", X + 4400, 1200)
    image["fbp_alpha_image_node"] = True
    image.extension = "EXTEND"; image.interpolation = "Linear"
    L(pick_uv.outputs["Output"], image.inputs["Vector"])
    transparent = _math(group, "LESS_THAN", "Yarn Transparent Stitch", X + 4620, 1100)
    L(image.outputs["Alpha"], transparent.inputs[0]); L(inp.outputs["Alpha Threshold"], transparent.inputs[1])
    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Yarn UV", X + 4400, 900)
    store_uv.data_type = "FLOAT_VECTOR"; store_uv.domain = "POINT"; store_uv.inputs["Name"].default_value = "fbp_yarn_uv"
    L(place.outputs["Geometry"], store_uv.inputs["Geometry"]); L(pick_uv.outputs["Output"], store_uv.inputs["Value"])
    random_color = _node(group, "FunctionNodeRandomValue", "Yarn Colour Random", X + 4620, 1400)
    random_color.data_type = "FLOAT"
    L(inp.outputs["Seed"], random_color.inputs["Seed"])
    centered = _math(group, "SUBTRACT", "Yarn Colour Offset", X + 4840, 1400, value_2=0.5)
    L(random_color.outputs[0], centered.inputs[0])
    shade = _math(group, "MULTIPLY", "Yarn Colour Shade", X + 5060, 1400)
    L(centered.outputs[0], shade.inputs[0]); L(inp.outputs["Color Variation"], shade.inputs[1])
    shade_factor = _math(group, "ADD", "Yarn Colour Factor", X + 5280, 1400, value_2=1.0)
    L(shade.outputs[0], shade_factor.inputs[0])
    # Blender samples premultiplied colour; edge stitches would turn dark.
    safe_alpha = _math(group, "MAXIMUM", "Yarn Safe Alpha", X + 4840, 1600, value_2=0.001)
    L(image.outputs["Alpha"], safe_alpha.inputs[0])
    unpremultiply = _math(group, "DIVIDE", "Yarn Straight Factor", X + 5060, 1600, value_1=1.0)
    L(safe_alpha.outputs[0], unpremultiply.inputs[1])
    straight_factor = _math(group, "MULTIPLY", "Yarn Colour Factor Total", X + 5280, 1600)
    L(unpremultiply.outputs[0], straight_factor.inputs[0]); L(shade_factor.outputs[0], straight_factor.inputs[1])
    varied = _vector_math(group, "SCALE", "Yarn Colour", X + 5500, 1300)
    L(image.outputs["Color"], varied.inputs[0]); L(straight_factor.outputs[0], varied.inputs["Scale"])
    store_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Yarn Colour", X + 5720, 900)
    store_color.data_type = "FLOAT_COLOR"; store_color.domain = "POINT"; store_color.inputs["Name"].default_value = "fbp_yarn_color"
    L(store_uv.outputs["Geometry"], store_color.inputs["Geometry"]); L(varied.outputs[0], store_color.inputs["Value"])
    store_shading = _node(group, "GeometryNodeStoreNamedAttribute", "Store Yarn Shading", X + 5940, 900)
    store_shading.data_type = "FLOAT_VECTOR"; store_shading.domain = "POINT"; store_shading.inputs["Name"].default_value = "fbp_yarn_shading"
    shading = _node(group, "ShaderNodeCombineXYZ", "Yarn Shading Values", X + 5720, 700)
    L(inp.outputs["Fuzz"], shading.inputs["X"]); L(inp.outputs["Self Light"], shading.inputs["Y"])
    L(store_color.outputs["Geometry"], store_shading.inputs["Geometry"]); L(shading.outputs[0], store_shading.inputs["Value"])
    drop = _node(group, "GeometryNodeDeleteGeometry", "Drop Transparent Stitches", X + 6160, 900)
    drop.domain = "POINT"
    off_surface = _math(group, "SUBTRACT", "Yarn Off Surface", X + 5720, 1800, value_1=1.0)
    L(attached.outputs[0], off_surface.inputs[1])
    dropped = _math(group, "MAXIMUM", "Yarn Dropped Stitch", X + 5940, 1100)
    L(transparent.outputs[0], dropped.inputs[0]); L(off_surface.outputs[0], dropped.inputs[1])
    L(store_shading.outputs["Geometry"], drop.inputs["Geometry"]); L(dropped.outputs[0], drop.inputs["Selection"])
    lay = _node(group, "GeometryNodeSetPosition", "Lay Stitches On Surface", X + 6490, 900)
    L(drop.outputs["Geometry"], lay.inputs["Geometry"]); L(rise_v.outputs[0], lay.inputs["Offset"])

    # One stitch prototype, built from closed loops.
    def loop(prefix, rx, ry, angle, ox, oy, x, y):
        circle = _node(group, "GeometryNodeCurvePrimitiveCircle", f"{prefix} Loop", x, y)
        circle.inputs["Resolution"].default_value = 18
        circle.inputs["Radius"].default_value = 1.0
        scale_v = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Loop Size", x, y - 200)
        sx = _math(group, "MULTIPLY", f"{prefix} Loop Width", x - 220, y - 160, value_2=rx)
        L(stitch_w.outputs[0], sx.inputs[0])
        sxw = _math(group, "MULTIPLY", f"{prefix} Loop Width Scale", x - 220, y - 300)
        L(sx.outputs[0], sxw.inputs[0]); L(inp.outputs["Loop Width"], sxw.inputs[1])
        sy = _math(group, "MULTIPLY", f"{prefix} Loop Height", x - 220, y - 440, value_2=ry)
        L(row_pitch.outputs[0], sy.inputs[0])
        L(sxw.outputs[0], scale_v.inputs["X"]); L(sy.outputs[0], scale_v.inputs["Y"])
        scale_v.inputs["Z"].default_value = 1.0
        offset_v = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Loop Offset", x + 220, y - 200)
        ox_s = _math(group, "MULTIPLY", f"{prefix} Loop Offset X", x, y - 400, value_2=ox)
        L(stitch_w.outputs[0], ox_s.inputs[0])
        oy_s = _math(group, "MULTIPLY", f"{prefix} Loop Offset Y", x, y - 540, value_2=oy)
        L(row_pitch.outputs[0], oy_s.inputs[0])
        L(ox_s.outputs[0], offset_v.inputs["X"]); L(oy_s.outputs[0], offset_v.inputs["Y"])
        transform = _node(group, "GeometryNodeTransform", f"{prefix} Loop Place", x + 440, y)
        L(circle.outputs["Curve"], transform.inputs["Geometry"])
        L(scale_v.outputs[0], transform.inputs["Scale"])
        rot = _node(group, "FunctionNodeEulerToRotation", f"{prefix} Loop Rotation", x + 220, y - 400)
        rot.inputs["Euler"].default_value = (0.0, 0.0, angle)
        L(rot.outputs[0], transform.inputs["Rotation"])
        L(offset_v.outputs[0], transform.inputs["Translation"])
        return transform.outputs["Geometry"]

    Y = -600
    knit_a = loop("Knit Left", 0.24, 0.95, 0.45, -0.2, 0.2, X + 600, Y)
    knit_b = loop("Knit Right", 0.24, 0.95, -0.45, 0.2, 0.2, X + 600, Y - 700)
    head = loop("Crochet Head", 0.5, 0.24, 0.0, 0.0, 0.32, X + 600, Y - 1400)
    post_a = loop("Crochet Post Left", 0.17, 0.55, 0.22, -0.18, -0.18, X + 600, Y - 2100)
    post_b = loop("Crochet Post Right", 0.17, 0.55, -0.22, 0.18, -0.18, X + 600, Y - 2800)
    knit = _node(group, "GeometryNodeJoinGeometry", "Knit Stitch", X + 1400, Y)
    L(knit_a, knit.inputs[0]); L(knit_b, knit.inputs[0])
    crochet = _node(group, "GeometryNodeJoinGeometry", "Crochet Stitch", X + 1400, Y - 1400)
    L(head, crochet.inputs[0]); L(post_a, crochet.inputs[0]); L(post_b, crochet.inputs[0])
    stitch = _node(group, "GeometryNodeSwitch", "Stitch Type Shape", X + 1620, Y - 700)
    stitch.input_type = "GEOMETRY"
    L(is_crochet.outputs[0], stitch.inputs["Switch"])
    L(knit.outputs[0], stitch.inputs["False"]); L(crochet.outputs[0], stitch.inputs["True"])
    # Interlock: the top of every loop goes behind, the bottom comes forward.
    spline = _node(group, "GeometryNodeSplineParameter", "Yarn Loop Parameter", X + 1620, Y - 1000)
    angle = _math(group, "MULTIPLY", "Yarn Loop Angle", X + 1840, Y - 1000, value_2=6.283185307)
    L(spline.outputs["Factor"], angle.inputs[0])
    sine = _math(group, "SINE", "Yarn Loop Depth Wave", X + 2060, Y - 1000)
    L(angle.outputs[0], sine.inputs[0])
    depth = _math(group, "MULTIPLY", "Yarn Loop Depth", X + 2280, Y - 1000)
    L(sine.outputs[0], depth.inputs[0])
    depth_amount = _math(group, "MULTIPLY", "Yarn Loop Depth Amount", X + 2060, Y - 1200, value_2=-0.9)
    L(thickness.outputs[0], depth_amount.inputs[0]); L(depth_amount.outputs[0], depth.inputs[1])
    depth_v = _node(group, "ShaderNodeCombineXYZ", "Yarn Loop Depth Offset", X + 2500, Y - 1000)
    L(depth.outputs[0], depth_v.inputs["Z"])
    interlock = _node(group, "GeometryNodeSetPosition", "Interlock Loops", X + 2720, Y - 700)
    L(stitch.outputs["Output"], interlock.inputs["Geometry"]); L(depth_v.outputs[0], interlock.inputs["Offset"])
    # Plies: twisted star profile.
    length = _node(group, "GeometryNodeSplineParameter", "Yarn Length", X + 2720, Y - 1300)
    twist_turns = _math(group, "DIVIDE", "Yarn Twist Per Length", X + 2940, Y - 1300)
    L(inp.outputs["Twist"], twist_turns.inputs[0]); L(stitch_w.outputs[0], twist_turns.inputs[1])
    tilt = _math(group, "MULTIPLY", "Yarn Twist Tilt", X + 3160, Y - 1300)
    L(length.outputs["Length"], tilt.inputs[0]); L(twist_turns.outputs[0], tilt.inputs[1])
    tilt_rad = _math(group, "MULTIPLY", "Yarn Twist Radians", X + 3380, Y - 1300, value_2=6.283185307)
    L(tilt.outputs[0], tilt_rad.inputs[0])
    set_tilt = _node(group, "GeometryNodeSetCurveTilt", "Twist Yarn", X + 3600, Y - 700)
    L(interlock.outputs["Geometry"], set_tilt.inputs["Curve"]); L(tilt_rad.outputs[0], set_tilt.inputs["Tilt"])
    inner = _math(group, "MULTIPLY", "Yarn Ply Inner", X + 3600, Y - 1100, value_2=0.62)
    L(thickness.outputs[0], inner.inputs[0])
    star = _node(group, "GeometryNodeCurveStar", "Yarn Ply Profile", X + 3820, Y - 1000)
    L(inp.outputs["Plies"], star.inputs["Points"]); L(thickness.outputs[0], star.inputs["Outer Radius"]); L(inner.outputs[0], star.inputs["Inner Radius"])
    smooth_profile = _node(group, "GeometryNodeResampleCurve", "Yarn Ply Smooth", X + 4040, Y - 1000)
    plies_count = _math(group, "MULTIPLY", "Yarn Ply Samples", X + 3820, Y - 1250, value_2=4.0)
    L(inp.outputs["Plies"], plies_count.inputs[0]); L(plies_count.outputs[0], smooth_profile.inputs["Count"])
    L(star.outputs["Curve"], smooth_profile.inputs["Curve"])
    to_mesh = _node(group, "GeometryNodeCurveToMesh", "Yarn Mesh", X + 4260, Y - 700)
    L(set_tilt.outputs["Curve"], to_mesh.inputs["Curve"]); L(smooth_profile.outputs["Curve"], to_mesh.inputs["Profile Curve"])
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Smooth Yarn", X + 4480, Y - 700)
    L(to_mesh.outputs["Mesh"], smooth.inputs["Geometry"])
    material = _node(group, "GeometryNodeSetMaterial", "Yarn Material", X + 4700, Y - 700)
    L(smooth.outputs["Geometry"], material.inputs["Geometry"]); L(inp.outputs["Yarn Material"], material.inputs["Material"])

    # Instance with a little hand-made irregularity.
    random_rot = _node(group, "FunctionNodeRandomValue", "Yarn Rotation Random", X + 5940, 400)
    random_rot.data_type = "FLOAT"
    _random_range(random_rot, -0.3, 0.3)
    L(inp.outputs["Seed"], random_rot.inputs["Seed"])
    rot_amount = _math(group, "MULTIPLY", "Yarn Rotation Jitter", X + 6160, 400)
    L(random_rot.outputs[0], rot_amount.inputs[0]); L(inp.outputs["Jitter"], rot_amount.inputs[1])
    rot_euler = _node(group, "ShaderNodeCombineXYZ", "Yarn Jitter Euler", X + 6380, 400)
    L(rot_amount.outputs[0], rot_euler.inputs["Z"])
    rot = _node(group, "FunctionNodeEulerToRotation", "Yarn Jitter Rotation", X + 6600, 400)
    L(rot_euler.outputs[0], rot.inputs["Euler"])
    random_scale = _node(group, "FunctionNodeRandomValue", "Yarn Scale Random", X + 5940, 200)
    random_scale.data_type = "FLOAT"
    _random_range(random_scale, -0.12, 0.12)
    seed_plus = _math(group, "ADD", "Yarn Scale Seed", X + 5720, 200, value_2=17.0)
    L(inp.outputs["Seed"], seed_plus.inputs[0]); L(seed_plus.outputs[0], random_scale.inputs["Seed"])
    scale_amount = _math(group, "MULTIPLY", "Yarn Scale Jitter", X + 6160, 200)
    L(random_scale.outputs[0], scale_amount.inputs[0]); L(inp.outputs["Jitter"], scale_amount.inputs[1])
    scale_value = _math(group, "ADD", "Yarn Scale", X + 6380, 200, value_2=1.0)
    L(scale_amount.outputs[0], scale_value.inputs[0])
    instance = _node(group, "GeometryNodeInstanceOnPoints", "Instance Stitches", X + 6820, 900)
    L(lay.outputs["Geometry"], instance.inputs["Points"]); L(material.outputs["Geometry"], instance.inputs["Instance"])
    L(rot.outputs[0], instance.inputs["Rotation"]); L(scale_value.outputs[0], instance.inputs["Scale"])

    plane_switch = _node(group, "GeometryNodeSwitch", "Yarn Show Plane", X + 6820, 1300)
    plane_switch.input_type = "GEOMETRY"
    L(inp.outputs["Show Plane"], plane_switch.inputs["Switch"]); L(plane, plane_switch.inputs["True"])
    join = _node(group, "GeometryNodeJoinGeometry", "Join Yarn", X + 7040, 900)
    join["fbp_preserve_unmasked_geometry"] = True
    L(plane_switch.outputs["Output"], join.inputs[0]); L(instance.outputs["Instances"], join.inputs[0])
    L(pieces, join.inputs[0])
    L(join.outputs[0], out.inputs["Geometry"])
    out.location = (X + 7260, 900)
    group["fbp_instancing_contract_version"] = 4
    group["fbp_effect_contract_version"] = 2
    return group


def _create_cutout_outline(name):
    """Generate an alpha-derived outline with a Blender-version-safe graph."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Alpha Resolution", "INPUT", "NodeSocketInt", default=4, minimum=0, maximum=8)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Outline Width", "INPUT", "NodeSocketFloat", default=0.012, minimum=0.00001, maximum=10.0)
    _socket(group, "Offset", "INPUT", "NodeSocketFloat", default=0.001, minimum=-10.0, maximum=10.0)
    _socket(group, "Show Image", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Wiggle Amount", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=10.0)
    _socket(group, "Wiggle Scale", "INPUT", "NodeSocketFloat", default=8.0, minimum=0.01, maximum=1000.0)
    _socket(group, "Wiggle Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Outline Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    def link(output_socket, input_socket):
        if output_socket is None or input_socket is None:
            return False
        try:
            links.new(output_socket, input_socket)
            return True
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return False

    masked_geometry, _image_texture = _alpha_geometry_mask(
        group, inp, prefix="Cutout Alpha", x=-1760, y=320
    )

    edge_neighbors = _node(
        group, "GeometryNodeInputMeshEdgeNeighbors", "Cutout Edge Neighbors", -760, -40
    )
    boundary = _math(
        group, "COMPARE", "Cutout Boundary Edges", -560, -20, value_2=1.0
    )
    try:
        if len(boundary.inputs) > 2:
            boundary.inputs[2].default_value = 0.1
    except (AttributeError, IndexError, TypeError, ValueError):
        pass
    mesh_to_curve = _node(
        group, "GeometryNodeMeshToCurve", "Cutout Boundary Curve", -340, 260
    )
    link(_output(edge_neighbors, "Face Count", 0), _input(boundary, "Value", 0))
    link(masked_geometry, _input(mesh_to_curve, "Mesh", 0))
    link(_output(boundary, "Value", 0), _input(mesh_to_curve, "Selection", 1))

    # Use two scalar noise samples instead of color-channel socket indexing.
    # This avoids socket-layout differences between Blender builds while still
    # producing independent X/Y displacement controlled by one Evolution phase.
    spline_parameter = _node(
        group, "GeometryNodeSplineParameter", "Cutout Spline Parameter", -340, -150
    )
    noise_vector = _node(
        group, "ShaderNodeCombineXYZ", "Cutout Wiggle Coordinate", -120, -210
    )
    noise_x = _node(group, "ShaderNodeTexNoise", "Cutout Wiggle X", 100, -150)
    noise_y = _node(group, "ShaderNodeTexNoise", "Cutout Wiggle Y", 100, -350)
    for noise in (noise_x, noise_y):
        try:
            noise.noise_dimensions = "4D"
        except (AttributeError, TypeError, ValueError):
            pass
    phase_y = _math(group, "ADD", "Cutout Wiggle Y Phase", -120, -430, value_2=17.0)
    center_x = _math(group, "SUBTRACT", "Center Cutout Wiggle X", 330, -130, value_2=0.5)
    center_y = _math(group, "SUBTRACT", "Center Cutout Wiggle Y", 330, -330, value_2=0.5)
    signed_x = _math(group, "MULTIPLY", "Signed Cutout Wiggle X", 520, -130, value_2=2.0)
    signed_y = _math(group, "MULTIPLY", "Signed Cutout Wiggle Y", 520, -330, value_2=2.0)
    amount_x = _math(group, "MULTIPLY", "Cutout Wiggle Amount X", 710, -130)
    amount_y = _math(group, "MULTIPLY", "Cutout Wiggle Amount Y", 710, -330)
    offset_xy = _node(group, "ShaderNodeCombineXYZ", "Cutout Wiggle Offset", 900, -220)
    wiggle = _node(group, "GeometryNodeSetPosition", "Wiggle Cutout Outline", 1090, 230)

    link(_output(spline_parameter, "Factor", 0), _input(noise_vector, "X", 0))
    for noise in (noise_x, noise_y):
        link(_output(noise_vector, "Vector", 0), _input(noise, "Vector", 0))
        link(inp.outputs.get("Wiggle Scale"), _input(noise, "Scale"))
    link(inp.outputs.get("Wiggle Phase"), _input(noise_x, "W"))
    link(inp.outputs.get("Wiggle Phase"), _input(phase_y, "Value", 0))
    link(_output(phase_y, "Value", 0), _input(noise_y, "W"))
    link(_output(noise_x, "Fac", 0), _input(center_x, "Value", 0))
    link(_output(noise_y, "Fac", 0), _input(center_y, "Value", 0))
    link(_output(center_x, "Value", 0), _input(signed_x, "Value", 0))
    link(_output(center_y, "Value", 0), _input(signed_y, "Value", 0))
    link(_output(signed_x, "Value", 0), _input(amount_x, "Value", 0))
    link(_output(signed_y, "Value", 0), _input(amount_y, "Value", 0))
    link(inp.outputs.get("Wiggle Amount"), _input(amount_x, "Value", 1))
    link(inp.outputs.get("Wiggle Amount"), _input(amount_y, "Value", 1))
    link(_output(amount_x, "Value", 0), _input(offset_xy, "X", 0))
    link(_output(amount_y, "Value", 0), _input(offset_xy, "Y", 1))
    link(_output(mesh_to_curve, "Curve", 0), _input(wiggle, "Geometry", 0))
    link(_output(offset_xy, "Vector", 0), _input(wiggle, "Offset"))

    profile = _node(
        group, "GeometryNodeCurvePrimitiveCircle", "Cutout Outline Profile", 760, -500
    )
    try:
        profile.mode = "RADIUS"
    except (AttributeError, TypeError, ValueError):
        pass
    resolution_input = _input(profile, "Resolution")
    if resolution_input is not None:
        try:
            resolution_input.default_value = 6
        except (AttributeError, TypeError, ValueError):
            pass
    curve_to_mesh = _node(
        group, "GeometryNodeCurveToMesh", "Cutout Outline Mesh", 1300, 220
    )
    set_material = _node(
        group, "GeometryNodeSetMaterial", "Cutout Outline Material", 1510, 220
    )
    z_offset = _node(
        group, "ShaderNodeCombineXYZ", "Cutout Outline Offset", 1510, -30
    )
    set_position = _node(
        group, "GeometryNodeSetPosition", "Offset Cutout Outline", 1720, 220
    )
    image_switch = _node(
        group, "GeometryNodeSwitch", "Show Source Image", 1720, 450
    )
    try:
        image_switch.input_type = "GEOMETRY"
    except (AttributeError, TypeError, ValueError):
        pass
    join = _node(group, "GeometryNodeJoinGeometry", "Join Plane and Outline", 1950, 310)

    link(_output(wiggle, "Geometry", 0), _input(curve_to_mesh, "Curve", 0))
    link(_output(profile, "Curve", 0), _input(curve_to_mesh, "Profile Curve", 1))
    link(inp.outputs.get("Outline Width"), _input(profile, "Radius"))
    link(_output(curve_to_mesh, "Mesh", 0), _input(set_material, "Geometry", 0))
    link(inp.outputs.get("Outline Material"), _input(set_material, "Material"))
    link(inp.outputs.get("Offset"), _input(z_offset, "Z", 2))
    link(_output(set_material, "Geometry", 0), _input(set_position, "Geometry", 0))
    link(_output(z_offset, "Vector", 0), _input(set_position, "Offset"))
    link(inp.outputs.get("Show Image"), _input(image_switch, "Switch"))
    link(inp.outputs.get("Geometry"), _input(image_switch, "True"))
    link(_output(image_switch, "Output", 0), _input(join, "Geometry", 0))
    link(_mark_pieces(group, _output(set_position, "Geometry", 0), prefix="Cutout", x=1840, y=60), _input(join, "Geometry", 0))
    link(_output(join, "Geometry", 0), out.inputs.get("Geometry"))

    group["fbp_quality_contract_version"] = 1
    group["fbp_alpha_geometry_contract_version"] = 2
    group["fbp_cutout_outline_version"] = 6
    group["fbp_effect_contract_version"] = 2
    return group


def _create_extrude(name):
    """Build a textured two-cap volume with alpha-derived side walls."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Pixels X", "INPUT", "NodeSocketInt", default=128, minimum=1, maximum=4096)
    _socket(group, "Pixels Y", "INPUT", "NodeSocketInt", default=128, minimum=1, maximum=4096)
    _socket(group, "Alpha Threshold", "INPUT", "NodeSocketFloat", default=0.05, minimum=0.0, maximum=1.0)
    _socket(group, "Use Alpha Mask", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Thickness", "INPUT", "NodeSocketFloat", default=0.04, minimum=0.0, maximum=10.0)
    _socket(group, "Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Array Count", "INPUT", "NodeSocketInt", default=12, minimum=2, maximum=128)
    _socket(group, "Direction", "INPUT", "NodeSocketFloat", default=-1.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Side Material", "INPUT", "NodeSocketMaterial")
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    # Build the alpha silhouette only for the walls. Front and back are copied
    # from the actual input plane so its native UV map, animated material and
    # previous geometry effects remain untouched.
    masked_geometry, _image_texture = _alpha_geometry_pixel_grid(
        group, inp, prefix="Extrude Alpha Pixels", x=-2300, y=260
    )
    alpha_size = _node(group, "GeometryNodeAttributeDomainSize", "Alpha Cutout Size", -1080, 40)
    alpha_has_faces = _math(group, "GREATER_THAN", "Alpha Cutout Has Faces", -860, 20, value_1=_output(alpha_size, "Face Count", 2), value_2=0.0)
    use_alpha_cutout = _node(group, "FunctionNodeBooleanMath", "Use Valid Alpha Cutout", -650, 60)
    try:
        use_alpha_cutout.operation = "AND"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(masked_geometry, alpha_size.inputs["Geometry"])
    links.new(inp.outputs["Use Alpha Mask"], use_alpha_cutout.inputs[0])
    links.new(alpha_has_faces.outputs[0], use_alpha_cutout.inputs[1])

    wall_source = _node(group, "GeometryNodeSwitch", "Wall Source", -430, 260)
    try:
        wall_source.input_type = "GEOMETRY"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(use_alpha_cutout.outputs[0], _input(wall_source, "Switch", 0))
    links.new(inp.outputs["Geometry"], _input(wall_source, "False", 1))
    links.new(masked_geometry, _input(wall_source, "True", 2))

    signed_thickness = _math(group, "MULTIPLY", "Signed Thickness", -650, -190, inp.outputs["Thickness"], inp.outputs["Direction"])
    offset = _node(group, "ShaderNodeCombineXYZ", "Extrusion Offset", -430, -190)
    links.new(signed_thickness.outputs[0], offset.inputs["Z"])

    # Move a real copy of the source plane for the opposite cap. This avoids
    # relying on generated-cap UV propagation, which made both textured caps
    # disappear on some Blender 5.2 configurations.
    move_back = _node(group, "GeometryNodeTransform", "Move Back Cap", -80, 520)
    links.new(inp.outputs["Geometry"], move_back.inputs["Geometry"])
    links.new(offset.outputs[0], move_back.inputs["Translation"])

    # Keep cap normals outward for both extrusion directions.
    direction_positive = _math(group, "GREATER_THAN", "Direction Is Positive", -200, -310, value_1=inp.outputs["Direction"], value_2=0.0)

    flip_front = _node(group, "GeometryNodeFlipFaces", "Flip Front Cap", 160, 680)
    flip_back = _node(group, "GeometryNodeFlipFaces", "Flip Back Cap", 160, 430)
    links.new(inp.outputs["Geometry"], flip_front.inputs["Mesh"])
    links.new(move_back.outputs["Geometry"], flip_back.inputs["Mesh"])

    front_switch = _node(group, "GeometryNodeSwitch", "Front Cap Direction", 400, 680)
    back_switch = _node(group, "GeometryNodeSwitch", "Back Cap Direction", 400, 430)
    for node in (front_switch, back_switch):
        try:
            node.input_type = "GEOMETRY"
        except (AttributeError, TypeError, ValueError):
            pass
    links.new(direction_positive.outputs[0], _input(front_switch, "Switch", 0))
    links.new(inp.outputs["Geometry"], _input(front_switch, "False", 1))
    links.new(flip_front.outputs["Mesh"], _input(front_switch, "True", 2))
    links.new(direction_positive.outputs[0], _input(back_switch, "Switch", 0))
    links.new(flip_back.outputs["Mesh"], _input(back_switch, "False", 1))
    links.new(move_back.outputs["Geometry"], _input(back_switch, "True", 2))

    # Extrude only to obtain boundary walls. The generated top and source faces
    # are discarded because the real plane copies above are more reliable and
    # retain the exact animated texture setup.
    extrude = _node(group, "GeometryNodeExtrudeMesh", "Extrude Side Walls", -80, 120)
    try:
        extrude.mode = "FACES"
    except (AttributeError, TypeError, ValueError):
        pass
    individual = _input(extrude, "Individual")
    if individual is not None:
        individual.default_value = False
    links.new(_output(wall_source, "Output", 0), extrude.inputs["Mesh"])
    links.new(offset.outputs[0], extrude.inputs["Offset"])

    separate_sides = _node(group, "GeometryNodeSeparateGeometry", "Keep Side Walls", 180, 110)
    try:
        separate_sides.domain = "FACE"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(extrude.outputs["Mesh"], separate_sides.inputs["Geometry"])
    links.new(extrude.outputs["Side"], separate_sides.inputs["Selection"])

    set_side_material = _node(group, "GeometryNodeSetMaterial", "Material on Sides", 420, 120)
    links.new(separate_sides.outputs["Selection"], set_side_material.inputs["Geometry"])
    links.new(inp.outputs["Side Material"], set_side_material.inputs["Material"])

    join_volume = _node(group, "GeometryNodeJoinGeometry", "Extrude Volume", 760, 420)
    links.new(_output(front_switch, "Output", 0), join_volume.inputs["Geometry"])
    links.new(_output(back_switch, "Output", 0), join_volume.inputs["Geometry"])
    links.new(set_side_material.outputs["Geometry"], join_volume.inputs["Geometry"])

    # Fake Array mode repeats the complete textured plane through the requested
    # depth. This is intentionally different from true side-wall extrusion and
    # is useful for graphic stacked-card or cel-layer thickness.
    safe_array_count = _math(group, "MAXIMUM", "Safe Extrude Array Count", 160, -520, value_1=inp.outputs["Array Count"], value_2=2.0)
    array_denominator = _math(group, "SUBTRACT", "Extrude Array Divisions", 340, -520, value_1=safe_array_count.outputs[0], value_2=1.0)
    array_spacing = _math(group, "DIVIDE", "Extrude Array Spacing", 520, -520, signed_thickness.outputs[0], array_denominator.outputs[0])
    array_offset = _node(group, "ShaderNodeCombineXYZ", "Extrude Array Offset", 700, -520)
    mesh_line = _node(group, "GeometryNodeMeshLine", "Extrude Array Points", 880, -420)
    try:
        mesh_line.mode = "OFFSET"
    except (AttributeError, TypeError, ValueError):
        pass
    geometry_instance = _node(group, "GeometryNodeGeometryToInstance", "Extrude Plane Instance", 880, -650)
    instance_on_points = _node(group, "GeometryNodeInstanceOnPoints", "Extrude Plane Array", 1120, -420)
    realize_array = _node(group, "GeometryNodeRealizeInstances", "Realize Extrude Array", 1360, -420)
    links.new(array_spacing.outputs[0], array_offset.inputs["Z"])
    links.new(safe_array_count.outputs[0], _input(mesh_line, "Count", 0))
    links.new(array_offset.outputs[0], _input(mesh_line, "Offset", 2))
    links.new(inp.outputs["Geometry"], geometry_instance.inputs["Geometry"])
    links.new(mesh_line.outputs["Mesh"], instance_on_points.inputs["Points"])
    links.new(geometry_instance.outputs["Instances"], instance_on_points.inputs["Instance"])
    links.new(instance_on_points.outputs["Instances"], realize_array.inputs["Geometry"])

    array_mode = _math(group, "GREATER_THAN", "Use Extrude Array", 1120, 40, value_1=inp.outputs["Mode"], value_2=0.5)
    mode_switch = _node(group, "GeometryNodeSwitch", "Extrude Method", 1360, 420)
    try:
        mode_switch.input_type = "GEOMETRY"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(array_mode.outputs[0], _input(mode_switch, "Switch", 0))
    links.new(join_volume.outputs["Geometry"], _input(mode_switch, "False", 1))
    links.new(realize_array.outputs["Geometry"], _input(mode_switch, "True", 2))

    # At zero effective depth, return the original input plane instead of two
    # coincident caps. This prevents z-fighting, doubled transparency and an
    # unnecessary side-wall branch when Thickness or animated Direction is zero.
    absolute_depth = _math(group, "ABSOLUTE", "Absolute Extrude Depth", 760, 80, signed_thickness.outputs[0])
    has_depth = _math(group, "GREATER_THAN", "Extrude Has Depth", 950, 80, value_1=absolute_depth.outputs[0], value_2=0.000001)
    output_switch = _node(group, "GeometryNodeSwitch", "Extrude Depth Bypass", 1120, 420)
    try:
        output_switch.input_type = "GEOMETRY"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(has_depth.outputs[0], _input(output_switch, "Switch", 0))
    links.new(inp.outputs["Geometry"], _input(output_switch, "False", 1))
    links.new(_output(mode_switch, "Output", 0), _input(output_switch, "True", 2))
    links.new(_output(output_switch, "Output", 0), out.inputs["Geometry"])

    group["fbp_quality_contract_version"] = 2
    group["fbp_alpha_geometry_contract_version"] = 3
    group["fbp_extrude_version"] = 9
    return group


def _create_wind_bender(name):
    """Create a pin-aware flag/paper deformation Geometry Nodes group."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=4, minimum=0, maximum=7)
    _socket(group, "Bend Amount", "INPUT", "NodeSocketFloat", default=0.5, minimum=-10.0, maximum=10.0)
    _socket(group, "Wind Speed", "INPUT", "NodeSocketFloat", default=2.0, minimum=-100.0, maximum=100.0)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Stepped", "INPUT", "NodeSocketInt", default=1, minimum=1, maximum=240)
    _socket(group, "Pin Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=5.0)
    _socket(group, "Pin Strength", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Pin Vertex Group", "INPUT", "NodeSocketString", default="")
    _socket(group, "Motion Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Ripple Direction", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Wave Count", "INPUT", "NodeSocketFloat", default=2.0, minimum=0.0, maximum=40.0)
    _socket(group, "Wave Amplitude", "INPUT", "NodeSocketFloat", default=0.12, minimum=0.0, maximum=10.0)
    _socket(group, "Wave Speed", "INPUT", "NodeSocketFloat", default=2.0, minimum=-100.0, maximum=100.0)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1000.0, maximum=1000.0)
    _socket(group, "Turbulence", "INPUT", "NodeSocketFloat", default=0.03, minimum=0.0, maximum=2.0)
    _socket(group, "Falloff", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.1, maximum=8.0)
    _socket(group, "Noise Scale", "INPUT", "NodeSocketFloat", default=3.0, minimum=0.01, maximum=100.0)
    _socket(group, "Gust Strength", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Direction Space", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Wind Direction", "INPUT", "NodeSocketVector", default=(1.0, 0.0, 0.0))
    _socket(group, "Preview Falloff", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Reverse Direction", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    subdivide = _node(group, "GeometryNodeSubdivideMesh", "Wind Subdivision", -1400, 320)
    bounds = _node(group, "GeometryNodeBoundBox", "Plane Bounds", -1200, 100)
    position = _node(group, "GeometryNodeInputPosition", "Position", -1200, -120)
    pos_xyz = _node(group, "ShaderNodeSeparateXYZ", "Position Axes", -1020, -120)
    min_xyz = _node(group, "ShaderNodeSeparateXYZ", "Minimum Axes", -1020, 80)
    max_xyz = _node(group, "ShaderNodeSeparateXYZ", "Maximum Axes", -1020, 250)
    links.new(inp.outputs["Geometry"], subdivide.inputs["Mesh"])
    links.new(inp.outputs["Subdivision"], subdivide.inputs["Level"])
    links.new(subdivide.outputs["Mesh"], bounds.inputs["Geometry"])
    links.new(position.outputs["Position"], pos_xyz.inputs[0])
    links.new(bounds.outputs["Min"], min_xyz.inputs[0])
    links.new(bounds.outputs["Max"], max_xyz.inputs[0])

    def normalized_axis(axis, y):
        size = _math(group, "SUBTRACT", f"{axis} Bounds Size", -820, y, max_xyz.outputs[axis], min_xyz.outputs[axis])
        safe_size = _math(group, "MAXIMUM", f"Safe {axis} Size", -650, y, value_1=size.outputs[0], value_2=0.000001)
        relative = _math(group, "SUBTRACT", f"{axis} From Minimum", -820, y - 90, pos_xyz.outputs[axis], min_xyz.outputs[axis])
        normalized = _math(group, "DIVIDE", f"Normalized {axis}", -470, y - 40, relative.outputs[0], safe_size.outputs[0])
        return normalized.outputs[0]

    norm_x = normalized_axis("X", 220)
    norm_y = normalized_axis("Y", -20)
    normalized_vector = _node(group, "ShaderNodeCombineXYZ", "Normalized Coordinates", -250, -120)
    links.new(norm_x, normalized_vector.inputs["X"])
    links.new(norm_y, normalized_vector.inputs["Y"])

    right_distance = _math(group, "SUBTRACT", "Distance From Right", -260, 250, value_1=1.0, value_2=norm_x)
    top_distance = _math(group, "SUBTRACT", "Distance From Top", -260, 40, value_1=1.0, value_2=norm_y)
    distances = (norm_x, right_distance.outputs[0], norm_y, top_distance.outputs[0])

    # Individual edge modes: Left, Right, Bottom and Top.
    weighted = []
    for index, distance in enumerate(distances):
        compare = _math(group, "COMPARE", f"Pin Edge {index}", -30, 390 - index * 105, inp.outputs["Pin Mode"])
        compare.inputs[1].default_value = float(index)
        epsilon = _input(compare, "Epsilon", 2)
        if epsilon is not None:
            epsilon.default_value = 0.1
        multiply = _math(group, "MULTIPLY", f"Pinned Edge Distance {index}", 150, 390 - index * 105, distance, compare.outputs[0])
        weighted.append(multiply.outputs[0])
    add_a = _math(group, "ADD", "Pinned Horizontal", 340, 310, weighted[0], weighted[1])
    add_b = _math(group, "ADD", "Pinned Vertical", 340, 80, weighted[2], weighted[3])
    individual_distance = _math(group, "ADD", "Selected Pinned Edge", 520, 195, add_a.outputs[0], add_b.outputs[0])
    individual_falloff = _math(group, "POWER", "Individual Pin Falloff", 700, 195, individual_distance.outputs[0], inp.outputs["Falloff"])

    # All Borders follows the actual evaluated bounds, so Crop and Extend are
    # naturally included without any separate UV assumptions.
    edge_x = _math(group, "MINIMUM", "Pin X Border Distance", 150, -130, norm_x, right_distance.outputs[0])
    edge_y = _math(group, "MINIMUM", "Pin Y Border Distance", 150, -250, norm_y, top_distance.outputs[0])
    all_distance = _math(group, "MINIMUM", "All Border Distance", 340, -190, edge_x.outputs[0], edge_y.outputs[0])
    all_falloff = _math(group, "POWER", "All Borders Falloff", 520, -190, all_distance.outputs[0], inp.outputs["Falloff"])

    named_group = _node(group, "GeometryNodeInputNamedAttribute", "Pinned Vertex Group", 150, -430)
    try:
        named_group.data_type = "FLOAT"
    except (AttributeError, TypeError, ValueError):
        pass
    vertex_free = _math(group, "SUBTRACT", "Vertex Group Free Weight", 360, -430, value_1=1.0, value_2=named_group.outputs["Attribute"])
    vertex_falloff = _math(group, "POWER", "Vertex Group Pin Falloff", 540, -430, vertex_free.outputs[0], inp.outputs["Falloff"])
    links.new(inp.outputs["Pin Vertex Group"], named_group.inputs["Name"])

    special_mode = _math(group, "GREATER_THAN", "Use All Or Vertex Pin", 710, -80, value_1=inp.outputs["Pin Mode"], value_2=3.5)
    vertex_mode = _math(group, "GREATER_THAN", "Use Vertex Group Pin", 710, -230, value_1=inp.outputs["Pin Mode"], value_2=4.5)
    all_or_vertex = _node(group, "GeometryNodeSwitch", "All Or Vertex Pin", 900, -250)
    selected_pin = _node(group, "GeometryNodeSwitch", "Selected Pin Mode", 1090, 30)
    for switch in (all_or_vertex, selected_pin):
        try:
            switch.input_type = "FLOAT"
        except (AttributeError, TypeError, ValueError):
            pass
    links.new(vertex_mode.outputs[0], all_or_vertex.inputs["Switch"])
    links.new(all_falloff.outputs[0], all_or_vertex.inputs["False"])
    links.new(vertex_falloff.outputs[0], all_or_vertex.inputs["True"])
    links.new(special_mode.outputs[0], selected_pin.inputs["Switch"])
    links.new(individual_falloff.outputs[0], selected_pin.inputs["False"])
    links.new(all_or_vertex.outputs["Output"], selected_pin.inputs["True"])

    strength_inverse = _math(group, "SUBTRACT", "Unpinned Strength", 1270, -80, value_1=1.0, value_2=inp.outputs["Pin Strength"])
    pinned_weight = _math(group, "MULTIPLY", "Pinned Surface Weight", 1270, 80, selected_pin.outputs["Output"], inp.outputs["Pin Strength"])
    free_weight = _math(group, "MULTIPLY", "Unpinned Surface Weight", 1450, -80, value_2=strength_inverse.outputs[0])
    shaped_falloff = _math(group, "ADD", "Final Pin Falloff", 1630, 30, pinned_weight.outputs[0], free_weight.outputs[0])
    free_weight.inputs[0].default_value = 1.0

    scene_time = _node(group, "GeometryNodeInputSceneTime", "Scene Time", -850, -420)
    safe_step = _math(group, "MAXIMUM", "Safe Step", -850, -540, value_1=inp.outputs["Stepped"], value_2=1.0)
    frame_div = _math(group, "DIVIDE", "Stepped Frame Divide", -650, -420, scene_time.outputs["Frame"], safe_step.outputs[0])
    frame_floor = _math(group, "FLOOR", "Stepped Frame Floor", -470, -420, frame_div.outputs[0])
    stepped_frame = _math(group, "MULTIPLY", "Stepped Frame", -290, -420, frame_floor.outputs[0], safe_step.outputs[0])
    time_scale = _math(group, "MULTIPLY", "Animation Time Scale", -110, -420, value_1=stepped_frame.outputs[0], value_2=0.1)

    sway_time = _math(group, "MULTIPLY", "Sway Time", 80, -430, time_scale.outputs[0], inp.outputs["Wind Speed"])
    sway_phase = _math(group, "ADD", "Sway Phase", 260, -430, sway_time.outputs[0], inp.outputs["Phase"])
    sway_sine = _math(group, "SINE", "Sway", 440, -430, sway_phase.outputs[0])
    sway_amount = _math(group, "MULTIPLY", "Sway Amount", 620, -430, sway_sine.outputs[0], inp.outputs["Bend Amount"])
    sway_falloff = _math(group, "MULTIPLY", "Sway Falloff", 800, -430, sway_amount.outputs[0], shaped_falloff.outputs[0])

    wave_position = _math(group, "MULTIPLY", "Wave Position", 720, -160, shaped_falloff.outputs[0], inp.outputs["Wave Count"])
    wave_cycles = _math(group, "MULTIPLY", "Wave Cycles", 900, -160, value_1=wave_position.outputs[0], value_2=6.283185307)
    wave_time = _math(group, "MULTIPLY", "Wave Time", 720, -280, time_scale.outputs[0], inp.outputs["Wave Speed"])
    wave_phase_a = _math(group, "ADD", "Wave Moving Phase", 1080, -220, wave_cycles.outputs[0], wave_time.outputs[0])
    wave_phase_b = _math(group, "ADD", "Wave User Phase", 1260, -220, wave_phase_a.outputs[0], inp.outputs["Phase"])
    wave_sine = _math(group, "SINE", "Flowing Wave", 1440, -220, wave_phase_b.outputs[0])
    wave_amount = _math(group, "MULTIPLY", "Wave Amount", 1620, -220, wave_sine.outputs[0], inp.outputs["Wave Amplitude"])
    wave_falloff = _math(group, "MULTIPLY", "Wave Falloff", 1800, -220, wave_amount.outputs[0], shaped_falloff.outputs[0])

    # Ripple is now a third behavior of Mesh Motion instead of a separate
    # add-menu effect. It shares quality, time and pinning with Sway and Flow.
    centered_x = _math(group, "SUBTRACT", "Motion Centered X", 920, 520, value_1=norm_x, value_2=0.5)
    centered_y = _math(group, "SUBTRACT", "Motion Centered Y", 920, 390, value_1=norm_y, value_2=0.5)
    radial_vec = _node(group, "ShaderNodeCombineXYZ", "Motion Radial Vector", 1100, 455)
    radial_coord = _vector_math(group, "LENGTH", "Motion Radial Coordinate", 1280, 455, radial_vec.outputs[0])
    use_y = _math(group, "GREATER_THAN", "Ripple Uses Y", 920, 690, value_1=inp.outputs["Ripple Direction"], value_2=0.5)
    xy_switch = _node(group, "GeometryNodeSwitch", "Ripple X or Y", 1100, 680)
    use_radial = _math(group, "GREATER_THAN", "Ripple Uses Radius", 1280, 620, value_1=inp.outputs["Ripple Direction"], value_2=1.5)
    ripple_coord = _node(group, "GeometryNodeSwitch", "Ripple Coordinate", 1460, 610)
    for switch in (xy_switch, ripple_coord):
        switch.input_type = "FLOAT"
    links.new(centered_x.outputs[0], radial_vec.inputs["X"]); links.new(centered_y.outputs[0], radial_vec.inputs["Y"])
    links.new(use_y.outputs[0], xy_switch.inputs["Switch"])
    links.new(norm_x, xy_switch.inputs["False"]); links.new(norm_y, xy_switch.inputs["True"])
    links.new(use_radial.outputs[0], ripple_coord.inputs["Switch"])
    links.new(xy_switch.outputs["Output"], ripple_coord.inputs["False"]); links.new(radial_coord.outputs["Value"], ripple_coord.inputs["True"])
    ripple_frequency = _math(group, "MULTIPLY", "Mesh Motion Ripple Frequency", 1640, 610, ripple_coord.outputs["Output"], inp.outputs["Wave Count"])
    ripple_cycles = _math(group, "MULTIPLY", "Mesh Motion Ripple Cycles", 1820, 610, value_1=ripple_frequency.outputs[0], value_2=6.283185307)
    ripple_time = _math(group, "MULTIPLY", "Mesh Motion Ripple Time", 1640, 480, time_scale.outputs[0], inp.outputs["Wave Speed"])
    ripple_phase_a = _math(group, "ADD", "Mesh Motion Ripple Moving Phase", 2000, 550, ripple_cycles.outputs[0], ripple_time.outputs[0])
    ripple_phase_b = _math(group, "ADD", "Mesh Motion Ripple User Phase", 2180, 550, ripple_phase_a.outputs[0], inp.outputs["Phase"])
    ripple_sine = _math(group, "SINE", "Mesh Motion Ripple", 2360, 550, ripple_phase_b.outputs[0])
    ripple_amount = _math(group, "MULTIPLY", "Mesh Motion Ripple Amount", 2540, 550, ripple_sine.outputs[0], inp.outputs["Wave Amplitude"])
    ripple_falloff = _math(group, "MULTIPLY", "Mesh Motion Ripple Pinning", 2720, 550, ripple_amount.outputs[0], shaped_falloff.outputs[0])

    use_flow = _math(group, "GREATER_THAN", "Use Flow Behavior", 1980, -500, value_1=inp.outputs["Motion Mode"], value_2=0.5)
    use_ripple = _math(group, "GREATER_THAN", "Use Ripple Behavior", 2180, -500, value_1=inp.outputs["Motion Mode"], value_2=1.5)
    sway_or_flow = _node(group, "GeometryNodeSwitch", "Sway Or Flow", 2180, -360)
    selected_motion = _node(group, "GeometryNodeSwitch", "Selected Mesh Motion", 2920, 120)
    for switch in (sway_or_flow, selected_motion):
        switch.input_type = "FLOAT"
    links.new(use_flow.outputs[0], sway_or_flow.inputs["Switch"])
    links.new(sway_falloff.outputs[0], sway_or_flow.inputs["False"]); links.new(wave_falloff.outputs[0], sway_or_flow.inputs["True"])
    links.new(use_ripple.outputs[0], selected_motion.inputs["Switch"])
    links.new(sway_or_flow.outputs["Output"], selected_motion.inputs["False"]); links.new(ripple_falloff.outputs[0], selected_motion.inputs["True"])

    gust_noise = _node(group, "ShaderNodeTexNoise", "Wind Gusts", 1900, -760)
    gust_noise.noise_dimensions = "4D"
    gust_noise.inputs["Scale"].default_value = 0.65
    gust_noise.inputs["Detail"].default_value = 1.0
    gust_time = _math(group, "MULTIPLY", "Wind Gust Time", 1720, -820, value_1=time_scale.outputs[0], value_2=0.37)
    gust_center = _math(group, "SUBTRACT", "Centered Wind Gust", 2100, -760, value_1=gust_noise.outputs["Fac"], value_2=0.5)
    gust_full = _math(group, "MULTIPLY", "Full Wind Gust", 2280, -760, value_1=gust_center.outputs[0], value_2=2.0)
    gust_amount = _math(group, "MULTIPLY", "Wind Gust Strength", 2460, -760, gust_full.outputs[0], inp.outputs["Gust Strength"])
    gust_factor = _math(group, "ADD", "Wind Gust Factor", 2640, -760, value_1=gust_amount.outputs[0], value_2=1.0)
    gust_motion = _math(group, "MULTIPLY", "Wind With Gusts", 2340, -360, selected_motion.outputs[0], gust_factor.outputs[0])
    links.new(normalized_vector.outputs[0], gust_noise.inputs["Vector"])
    links.new(gust_time.outputs[0], gust_noise.inputs["W"])

    noise = _node(group, "ShaderNodeTexNoise", "Wind Turbulence", 1400, -610)
    noise.noise_dimensions = "4D"
    noise.inputs["Detail"].default_value = 2.0
    noise_center = _math(group, "SUBTRACT", "Centered Turbulence", 1600, -610, value_1=noise.outputs["Fac"], value_2=0.5)
    noise_amount = _math(group, "MULTIPLY", "Turbulence Amount", 1780, -610, noise_center.outputs[0], inp.outputs["Turbulence"])
    noise_falloff = _math(group, "MULTIPLY", "Turbulence Falloff", 1960, -610, noise_amount.outputs[0], shaped_falloff.outputs[0])
    total_motion = _math(group, "ADD", "Wind Plus Turbulence", 2340, -410, gust_motion.outputs[0], noise_falloff.outputs[0])
    reverse_double = _math(group, "MULTIPLY", "Reverse Double", 2160, -650, value_1=inp.outputs["Reverse Direction"], value_2=2.0)
    reverse_sign = _math(group, "SUBTRACT", "Reverse Sign", 2340, -650, value_1=1.0, value_2=reverse_double.outputs[0])
    signed_motion = _math(group, "MULTIPLY", "Signed Wind", 2520, -420, total_motion.outputs[0], reverse_sign.outputs[0])
    preview_amount = _math(group, "MULTIPLY", "Falloff Preview Amount", 2520, -280, value_1=shaped_falloff.outputs[0], value_2=0.35)
    motion_switch = _node(group, "GeometryNodeSwitch", "Preview Pinned Falloff", 2700, -360)
    motion_switch.input_type = "FLOAT"
    normalize_direction = _vector_math(group, "NORMALIZE", "Normalized Wind Direction", 2700, -560, inp.outputs["Wind Direction"])
    local_offset = _vector_math(group, "SCALE", "Local Wind Offset", 2900, -460, value_1=normalize_direction.outputs[0], value_4=motion_switch.outputs["Output"])
    # Geometry node trees cannot contain ShaderNodeVectorTransform in Blender
    # 5.1.  Build the equivalent world-to-object direction conversion from the
    # modifier object's inverse transform matrix.
    self_object = _node(group, "GeometryNodeSelfObject", "Wind Modifier Object", 2700, -760)
    object_info = _node(group, "GeometryNodeObjectInfo", "Wind Object Transform", 2890, -760)
    inverse_transform = _node(group, "FunctionNodeInvertMatrix", "World To Object Transform", 3090, -760)
    world_transform = _node(group, "FunctionNodeTransformDirection", "World Wind To Object", 3290, -650)
    world_offset = _vector_math(group, "SCALE", "World Wind Offset", 3490, -600, value_1=world_transform.outputs["Direction"], value_4=motion_switch.outputs["Output"])
    direction_switch = _node(group, "GeometryNodeSwitch", "Wind Direction Space", 3690, -470)
    direction_switch.input_type = "VECTOR"
    set_position = _node(group, "GeometryNodeSetPosition", "Wind Deformation", 3890, 220)
    shade_smooth = _node(group, "GeometryNodeSetShadeSmooth", "Wind Shade Smooth", 4100, 220)
    links.new(normalized_vector.outputs[0], noise.inputs["Vector"])
    links.new(inp.outputs["Noise Scale"], noise.inputs["Scale"])
    links.new(time_scale.outputs[0], noise.inputs["W"])
    links.new(inp.outputs["Preview Falloff"], motion_switch.inputs["Switch"])
    links.new(signed_motion.outputs[0], motion_switch.inputs["False"])
    links.new(preview_amount.outputs[0], motion_switch.inputs["True"])
    links.new(self_object.outputs["Self Object"], object_info.inputs["Object"])
    links.new(object_info.outputs["Transform"], inverse_transform.inputs["Matrix"])
    links.new(inp.outputs["Wind Direction"], world_transform.inputs["Direction"])
    links.new(inverse_transform.outputs["Matrix"], world_transform.inputs["Transform"])
    links.new(inp.outputs["Direction Space"], direction_switch.inputs["Switch"])
    links.new(local_offset.outputs[0], direction_switch.inputs["False"])
    links.new(world_offset.outputs[0], direction_switch.inputs["True"])
    links.new(subdivide.outputs["Mesh"], set_position.inputs["Geometry"])
    links.new(direction_switch.outputs["Output"], set_position.inputs["Offset"])
    links.new(set_position.outputs["Geometry"], shade_smooth.inputs["Geometry"])
    links.new(inp.outputs["Shade Smooth"], shade_smooth.inputs["Shade Smooth"])
    links.new(shade_smooth.outputs["Geometry"], out.inputs["Geometry"])
    from .adaptive_subdivision import patch_adaptive_subdivision
    patch_adaptive_subdivision(group)
    return group


def _create_mirror(name):
    """Mirror plane geometry around its local origin without moving the rig pivot."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Mirror X", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Mirror Y", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    x_double = _math(group, "MULTIPLY", "Mirror X Double", -520, 140, value_1=inp.outputs["Mirror X"], value_2=2.0)
    x_sign = _math(group, "SUBTRACT", "Mirror X Sign", -300, 140, value_1=1.0, value_2=x_double.outputs[0])
    y_double = _math(group, "MULTIPLY", "Mirror Y Double", -520, -20, value_1=inp.outputs["Mirror Y"], value_2=2.0)
    y_sign = _math(group, "SUBTRACT", "Mirror Y Sign", -300, -20, value_1=1.0, value_2=y_double.outputs[0])
    scale = _node(group, "ShaderNodeCombineXYZ", "Mirror Scale", -80, 80)
    scale.inputs["Z"].default_value = 1.0
    transform = _node(group, "GeometryNodeTransform", "Mirror Geometry", 160, 80)

    links.new(x_sign.outputs[0], scale.inputs["X"])
    links.new(y_sign.outputs[0], scale.inputs["Y"])
    links.new(inp.outputs["Geometry"], transform.inputs["Geometry"])
    links.new(scale.outputs[0], transform.inputs["Scale"])
    links.new(transform.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_mirror_contract_version"] = 1
    return group


def _create_camera_scale_lock(name):
    """Keep a plane's apparent size stable as camera projection changes."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Camera", "INPUT", "NodeSocketObject")
    _socket(group, "Camera Lens", "INPUT", "NodeSocketFloat", default=50.0, minimum=0.1, maximum=10000.0)
    _socket(group, "Camera Sensor Width", "INPUT", "NodeSocketFloat", default=36.0, minimum=0.1, maximum=1000.0)
    _socket(group, "Camera Ortho Scale", "INPUT", "NodeSocketFloat", default=6.0, minimum=0.0001, maximum=100000.0)
    _socket(group, "Perspective", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Camera Shift X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0)
    _socket(group, "Camera Shift Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10.0, maximum=10.0)
    _socket(group, "Reference Distance", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.0001, maximum=1000000.0)
    _socket(group, "Reference Lens", "INPUT", "NodeSocketFloat", default=50.0, minimum=0.1, maximum=10000.0)
    _socket(group, "Reference Sensor Width", "INPUT", "NodeSocketFloat", default=36.0, minimum=0.1, maximum=1000.0)
    _socket(group, "Influence", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    camera_info = _node(group, "GeometryNodeObjectInfo", "Camera Transform", -760, 160)
    self_object = _node(group, "GeometryNodeSelfObject", "Effect Object", -760, -40)
    self_info = _node(group, "GeometryNodeObjectInfo", "Effect Object Transform", -560, -40)
    camera_vector = _vector_math(group, "SUBTRACT", "Camera to Plane", -360, 180, self_info.outputs["Location"], camera_info.outputs["Location"])
    camera_forward = _node(group, "ShaderNodeVectorRotate", "Camera Forward", -360, -20)
    camera_forward.rotation_type = "EULER_XYZ"
    camera_forward.invert = False
    camera_forward.inputs["Vector"].default_value = (0.0, 0.0, -1.0)
    camera_forward.inputs["Center"].default_value = (0.0, 0.0, 0.0)
    camera_depth = _vector_math(group, "DOT_PRODUCT", "Camera Space Depth", -160, 160, camera_vector.outputs[0], camera_forward.outputs["Vector"])
    safe_depth = _math(group, "MAXIMUM", "Safe Camera Depth", 20, 160, value_1=_output(camera_depth, "Value", 1), value_2=0.0001)
    safe_reference = _math(group, "MAXIMUM", "Safe Reference Depth", 20, -40, value_1=inp.outputs["Reference Distance"], value_2=0.0001)
    distance_ratio = _math(group, "DIVIDE", "Depth Ratio", 220, 160, safe_depth.outputs[0], safe_reference.outputs[0])
    safe_lens = _math(group, "MAXIMUM", "Safe Camera Lens", 40, 20, value_1=inp.outputs["Camera Lens"], value_2=0.001)
    lens_ratio = _math(group, "DIVIDE", "Lens Ratio", 220, 20, inp.outputs["Reference Lens"], safe_lens.outputs[0])
    safe_reference_sensor = _math(group, "MAXIMUM", "Safe Reference Sensor", 40, -140, value_1=inp.outputs["Reference Sensor Width"], value_2=0.001)
    sensor_ratio = _math(group, "DIVIDE", "Sensor Ratio", 220, -140, inp.outputs["Camera Sensor Width"], safe_reference_sensor.outputs[0])
    distance_lens = _math(group, "MULTIPLY", "Distance and Lens", 400, 120, distance_ratio.outputs[0], lens_ratio.outputs[0])
    projection_ratio = _math(group, "MULTIPLY", "Projection Ratio", 580, 120, distance_lens.outputs[0], sensor_ratio.outputs[0])
    ratio_delta = _math(group, "SUBTRACT", "Scale Delta", 760, 120, value_1=projection_ratio.outputs[0], value_2=1.0)
    influence = _math(group, "MULTIPLY", "Influence", 940, 120, ratio_delta.outputs[0], inp.outputs["Influence"])
    perspective = _math(group, "MULTIPLY", "Perspective Only", 1120, 120, influence.outputs[0], inp.outputs["Perspective"])
    factor = _math(group, "ADD", "Camera Scale Factor", 1300, 120, value_1=1.0, value_2=perspective.outputs[0])
    safe_factor = _math(group, "MAXIMUM", "Safe Camera Scale", 1480, 120, value_1=factor.outputs[0], value_2=0.001)
    scale = _node(group, "ShaderNodeCombineXYZ", "Camera Scale", 1660, 120)
    transform = _node(group, "GeometryNodeTransform", "Camera Scale Lock", 1850, 220)

    links.new(inp.outputs["Camera"], camera_info.inputs["Object"])
    links.new(self_object.outputs[0], self_info.inputs["Object"])
    links.new(camera_info.outputs["Rotation"], camera_forward.inputs["Rotation"])
    links.new(safe_factor.outputs[0], scale.inputs["X"])
    links.new(safe_factor.outputs[0], scale.inputs["Y"])
    scale.inputs["Z"].default_value = 1.0
    links.new(inp.outputs["Geometry"], transform.inputs["Geometry"])
    links.new(scale.outputs[0], transform.inputs["Scale"])
    links.new(transform.outputs["Geometry"], out.inputs["Geometry"])

    group["fbp_camera_contract_version"] = 2
    return group
