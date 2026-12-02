"""Programmatically generated shader groups for Frame by Plane effects.

These groups are generated from the current Python contracts instead of being
reused from node groups embedded by previous add-on releases.
"""

import math
from pathlib import Path

import bpy

from .runtime import FBP_DATA_ERRORS
from .effect_schema import FBP_EFFECT_SCHEMA_VERSION
from .node_sockets import node_input as _input, node_output as _output

from .matrix_presets import (
    ASCII_ATLAS_CELL_HEIGHT,
    ASCII_ATLAS_CELL_WIDTH,
    ASCII_ATLAS_COLUMNS,
    ASCII_ATLAS_REVISION,
    ASCII_ATLAS_VERSION,
    ASCII_PRESETS,
)


BUILTIN_EFFECT_IDS = {
    "UV_DISTORTION",
    "PIXELATE",
    "SWIRL",
    "BULGE_PINCH",
    "LENS_WARP",
    "WAVE_WARP",
    "RIPPLE_DISTORTION",
    "KALEIDOSCOPE",
    "HEX_PIXELATE",
    "MOSAIC_JITTER",
    "SLICE_SHIFT",
    "RECOLOR",
    "GRADIENT_MAP",
    "CHANNEL_MIXER",
    "DITHER",
    "BLOOM",
    "FILTER_PRESETS",
    "WHITE_BALANCE",
    "CURVES",
    "COLOR_ISOLATE",
    "REPLACE_COLOR",
    "GRADIENT_LIGHT",
    "RIM",
    "SHADOW",
    "DEPTH_BLUR",
    "GAUSSIAN_BLUR",
    "DIRECTIONAL_BLUR",
    "TRIANGLE_BLUR",
    "TILT_SHIFT",
    "UNSHARP_MASK",
    "EDGE_DETECT",
    "SMOOTH_TOON",
    "ADAPTIVE_THRESHOLD",
    "FALSE_COLOR",
    "CHROMATIC_ABERRATION",
    "INK",
    "EDGE_WORK",
    "PENCIL_SKETCH",
    "POSTER_EDGES",
    "CROSSHATCH",
    "EMBOSS",
    "ALPHA_MATTE",
    "LUMA_MATTE",
    "SQUARE_MASK",
    "CIRCLE_MASK",
    "TRIANGLE_MASK",
    "CLIPPING_MASK",
    "IMPORTED_MASK",
    "GP_MASK_SLOT_2",
    "GP_MASK_SLOT_3",
    "GP_MASK_SLOT_4",
    "LAYER_BLEND",
    "COLOR_MASK",
    "LUMINANCE_MASK",
    "CHANNEL_MASK",
    "GRADIENT_MASK",
    "NOISE_MASK",
    "VORONOI_MASK",
    "WAVE_MASK",
    "DIGITAL_NOISE",
    "CHROMA_KEY",
    "HALFTONE",
    "DOT_MATRIX",
    "RGB_PIXELS",
    "STAINED_GLASS",
    "ASCII_MATRIX",
    "ASCII",
    "TEXT_MATRIX",
    "WIND_BENDER",
    "CUTOUT_OUTLINE",
    "THICKNESS",
    "FIBER_TUFTS",
    "PAPER_SHARDS",
    "SPHERE_SCREEN",
    "IMAGE_RELIEF",
    "GLASS",
    "CRYSTAL",
    "SURFACE_CONFORM",
    "ACCORDION_FOLD",
    "SCULPT_WAVES",
    "KINETIC_TILES",
    "LAYERED_ECHO",
    "FRAME_STACK",
    "KNIT_CROCHET",
    "CAMERA_SCALE_LOCK",
    "MIRROR",
    "SOLARIZE",
    "TRITONE",
    "FILM_FADE",
    "OIL_PAINT",
    "RISO_PRINT",
    "EDGE_DISTANCE_MASK",
}


# Effects whose older saved groups computed a wrong result: effect id ->
# (asset id prefix, contract). Stale groups fail _builtin_group_is_complete and
# fbp_upgrade_stale_effect_groups swaps them when a file is opened.
_BUILTIN_EFFECT_CONTRACTS = {
    "HALFTONE": ("frame_by_plane.shader.halftone", 2),
    "SLICE_SHIFT": ("frame_by_plane.shader.slice_shift", 2),
    "PAPER_SHARDS": ("frame_by_plane.paper_shards", 2),
    "FIBER_TUFTS": ("frame_by_plane.fiber_tufts", 2),
    "CROSSHATCH": ("frame_by_plane.shader.crosshatch", 2),
    "FRAME_STACK": ("frame_by_plane.frame_stack", 5),
    "GLASS": ("frame_by_plane.broken_glass", 2),
    # Blurs sample a golden-angle (Vogel) spiral turned per pixel, so large
    # radii read as soft grain instead of ghost copies of the image.
    "GAUSSIAN_BLUR": ("frame_by_plane.shader.gaussian_blur", 3),
    "DIRECTIONAL_BLUR": ("frame_by_plane.shader.directional_blur", 3),
    "DEPTH_BLUR": ("frame_by_plane.shader.depth_blur", 3),
}

# Golden angle in radians: consecutive Vogel spiral taps turn by this much.
_BLUR_GOLDEN_ANGLE = 2.399963229728653
# Gaussian falloff for spiral taps: exp(-r^2 / (2 sigma^2)) with sigma 0.42 of
# the radius, the same edge weight (about 6%) as the earlier fixed grid.
_GAUSSIAN_SPIRAL_FALLOFF = -1.0 / (2.0 * 0.42 * 0.42)

# Positions per row of the Frame Stack timing table image.
FBP_FRAME_STACK_TABLE_WIDTH = 1024


def _socket(group, name, in_out, socket_type, *, default=None, minimum=None, maximum=None):
    socket = group.interface.new_socket(name=name, in_out=in_out, socket_type=socket_type)
    if default is not None:
        try:
            socket.default_value = default
        except (AttributeError, TypeError, ValueError):
            pass
    if minimum is not None:
        try:
            socket.min_value = minimum
        except (AttributeError, TypeError, ValueError):
            pass
    if maximum is not None:
        try:
            socket.max_value = maximum
        except (AttributeError, TypeError, ValueError):
            pass
    return socket


def _node(group, node_type, name, x, y):
    node = group.nodes.new(node_type)
    node.name = name
    node.label = name
    node.location = (x, y)
    return node


def _feed(group, socket, value):
    """Link ``value`` into ``socket`` when it is a socket, otherwise set it as the default."""
    if value is None:
        return
    if isinstance(value, bpy.types.NodeSocket):
        group.links.new(value, socket)
    else:
        socket.default_value = value


def _math(group, operation, name, x, y, value_1=None, value_2=None, value_3=None):
    """Math node; each value is a constant or a socket to link from."""
    node = _node(group, "ShaderNodeMath", name, x, y)
    node.operation = operation
    for index, value in enumerate((value_1, value_2, value_3)):
        _feed(group, node.inputs[index], value)
    return node


def _vector_math(group, operation, name, x, y, value_1=None, value_2=None, value_3=None, value_4=None):
    """Vector Math node; each value is a constant or a socket to link from."""
    node = _node(group, "ShaderNodeVectorMath", name, x, y)
    node.operation = operation
    for index, value in enumerate((value_1, value_2, value_3, value_4)):
        _feed(group, node.inputs[index], value)
    return node


def _mix_rgb(group, blend_type, name, x, y, fac=1.0, color_1=None, color_2=None):
    """Clamped MixRGB node; ``fac`` and the colors are constants or sockets."""
    node = _node(group, "ShaderNodeMixRGB", name, x, y)
    node.blend_type = blend_type
    node.inputs[0].default_value = 1.0
    _feed(group, node.inputs[0], fac)
    _feed(group, node.inputs[1], color_1)
    _feed(group, node.inputs[2], color_2)
    try:
        node.use_clamp = True
    except AttributeError:
        pass
    return node


def _group_io(group):
    inp = _node(group, "NodeGroupInput", "Group Input", -900, 0)
    out = _node(group, "NodeGroupOutput", "Group Output", 900, 0)
    return inp, out


def _build_aspect_remesh_nodes(group, geometry_socket, level_socket, *, prefix, x, y, triangulate=True):
    """Build an aspect-balanced planar grid and project it onto the input mesh.

    ``Subdivide Mesh`` creates the same number of cuts on both axes, so a wide
    image produces long rectangular faces. This helper keeps approximately the
    same vertex budget (``2 ** level`` squared), distributes it according to
    the plane aspect ratio, raycasts the source ``UVMap`` onto the new surface
    and optionally emits a Beauty-triangulated surface. Preserving the source
    UVs is essential for FBP Crop / Extend: values outside 0–1 must reach the
    image node unchanged so Edge, Repeat, Mirror and Transparent behave exactly
    like the original plane. A single raycast also preserves upstream planar
    deformation and holes instead of flattening the modifier stack.
    """
    links = group.links
    bounds = _node(group, "GeometryNodeBoundBox", f"{prefix} Remesh Bounds", x, y)
    size = _vector_math(group, "SUBTRACT", f"{prefix} Remesh Size", x + 220, y, bounds.outputs["Max"], bounds.outputs["Min"])
    size_components = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Remesh Dimensions", x + 440, y)
    safe_x = _math(group, "MAXIMUM", f"{prefix} Safe Remesh Width", x + 660, y + 80, value_1=size_components.outputs["X"], value_2=1.0e-6)
    safe_y = _math(group, "MAXIMUM", f"{prefix} Safe Remesh Height", x + 660, y - 80, value_1=size_components.outputs["Y"], value_2=1.0e-6)
    ratio = _math(group, "DIVIDE", f"{prefix} Remesh Aspect", x + 880, y, safe_x.outputs[0], safe_y.outputs[0])
    aspect_root = _math(group, "SQRT", f"{prefix} Remesh Aspect Root", x + 1100, y, ratio.outputs[0])
    links.new(geometry_socket, bounds.inputs["Geometry"])
    links.new(size.outputs[0], size_components.inputs[0])

    base_segments = _math(group, "POWER", f"{prefix} Remesh Base Segments", x + 880, y - 240, value_1=2.0, value_2=level_socket)
    segments_x = _math(group, "MULTIPLY", f"{prefix} Remesh Segments X", x + 1320, y + 80, base_segments.outputs[0], aspect_root.outputs[0])
    segments_y = _math(group, "DIVIDE", f"{prefix} Remesh Segments Y", x + 1320, y - 80, base_segments.outputs[0], aspect_root.outputs[0])
    round_x = _math(group, "ROUND", f"{prefix} Round Remesh X", x + 1540, y + 80, segments_x.outputs[0])
    round_y = _math(group, "ROUND", f"{prefix} Round Remesh Y", x + 1540, y - 80, segments_y.outputs[0])
    clamp_x_low = _math(group, "MAXIMUM", f"{prefix} Minimum Remesh X", x + 1760, y + 80, value_1=round_x.outputs[0], value_2=1.0)
    clamp_y_low = _math(group, "MAXIMUM", f"{prefix} Minimum Remesh Y", x + 1760, y - 80, value_1=round_y.outputs[0], value_2=1.0)
    clamp_x = _math(group, "MINIMUM", f"{prefix} Maximum Remesh X", x + 1980, y + 80, value_1=clamp_x_low.outputs[0], value_2=512.0)
    clamp_y = _math(group, "MINIMUM", f"{prefix} Maximum Remesh Y", x + 1980, y - 80, value_1=clamp_y_low.outputs[0], value_2=512.0)
    vertices_x = _math(group, "ADD", f"{prefix} Remesh Vertices X", x + 2200, y + 80, value_1=clamp_x.outputs[0], value_2=1.0)
    vertices_y = _math(group, "ADD", f"{prefix} Remesh Vertices Y", x + 2200, y - 80, value_1=clamp_y.outputs[0], value_2=1.0)

    # Keep boundary rays microscopically inside the source polygon. Exact-edge
    # ray tests can drop one complete row on some GPU/CPU geometry backends.
    grid_size_x = _math(group, "MULTIPLY", f"{prefix} Remesh Grid Width", x + 2200, y + 220, value_1=safe_x.outputs[0], value_2=0.999999)
    grid_size_y = _math(group, "MULTIPLY", f"{prefix} Remesh Grid Height", x + 2200, y - 220, value_1=safe_y.outputs[0], value_2=0.999999)
    grid = _node(group, "GeometryNodeMeshGrid", f"{prefix} Aspect Grid", x + 2440, y)
    links.new(grid_size_x.outputs[0], grid.inputs["Size X"])
    links.new(grid_size_y.outputs[0], grid.inputs["Size Y"])
    links.new(vertices_x.outputs[0], grid.inputs["Vertices X"])
    links.new(vertices_y.outputs[0], grid.inputs["Vertices Y"])

    center_sum = _vector_math(group, "ADD", f"{prefix} Remesh Center Sum", x + 660, y + 320, bounds.outputs["Max"], bounds.outputs["Min"])
    center = _vector_math(group, "SCALE", f"{prefix} Remesh Center", x + 880, y + 320, center_sum.outputs[0])
    center.inputs["Scale"].default_value = 0.5
    center_components = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Remesh Center Components", x + 1100, y + 320)
    max_components = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Remesh Maximum", x + 880, y + 500)
    min_components = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Remesh Minimum", x + 880, y + 640)
    max_dimension = _math(group, "MAXIMUM", f"{prefix} Remesh Maximum Dimension", x + 1100, y + 560, safe_x.outputs[0], safe_y.outputs[0])
    margin_scale = _math(group, "MULTIPLY", f"{prefix} Remesh Ray Margin", x + 1320, y + 560, value_1=max_dimension.outputs[0], value_2=0.001)
    margin = _math(group, "MAXIMUM", f"{prefix} Safe Remesh Ray Margin", x + 1540, y + 560, value_1=margin_scale.outputs[0], value_2=1.0e-4)
    start_z = _math(group, "ADD", f"{prefix} Remesh Ray Start", x + 1760, y + 500, max_components.outputs["Z"], margin.outputs[0])
    depth = _math(group, "SUBTRACT", f"{prefix} Remesh Depth", x + 1320, y + 700, max_components.outputs["Z"], min_components.outputs["Z"])
    double_margin = _math(group, "MULTIPLY", f"{prefix} Remesh Double Margin", x + 1760, y + 700, value_1=margin.outputs[0], value_2=2.0)
    ray_length = _math(group, "ADD", f"{prefix} Remesh Ray Length", x + 1980, y + 640, depth.outputs[0], double_margin.outputs[0])
    translation = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Remesh Ray Origin", x + 2200, y + 420)
    links.new(center.outputs[0], center_components.inputs[0])
    links.new(bounds.outputs["Max"], max_components.inputs[0])
    links.new(bounds.outputs["Min"], min_components.inputs[0])
    links.new(center_components.outputs["X"], translation.inputs["X"])
    links.new(center_components.outputs["Y"], translation.inputs["Y"])
    links.new(start_z.outputs[0], translation.inputs["Z"])

    transform = _node(group, "GeometryNodeTransform", f"{prefix} Position Aspect Grid", x + 2660, y)
    links.new(grid.outputs["Mesh"], transform.inputs["Geometry"])
    links.new(translation.outputs[0], transform.inputs["Translation"])
    return _project_planar_mesh(
        group, transform.outputs["Geometry"], geometry_socket, ray_length.outputs[0],
        prefix=prefix, x=x, y=y, triangulate=triangulate,
    )


def _project_planar_mesh(group, mesh_socket, geometry_socket, ray_length_socket, *, prefix, x, y, triangulate=False):
    """Drop a generated planar mesh onto the source and give it its UVs and materials.

    ``mesh_socket`` must lie just above the source in local Z. Each vertex is
    raycast straight down: hits take the source position and ``UVMap``, misses
    (holes, Crop) are removed, and every face points back at the source
    material slot it lies on.
    """
    links = group.links
    position = _node(group, "GeometryNodeInputPosition", f"{prefix} Remesh Source Position", x + 2660, y - 220)
    source_uv = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} Source UVMap", x + 2660, y - 420)
    source_uv.data_type = "FLOAT_VECTOR"
    source_uv.inputs["Name"].default_value = "UVMap"
    raycast = _node(group, "GeometryNodeRaycast", f"{prefix} Project Aspect Grid", x + 2880, y - 160)
    try:
        raycast.data_type = "FLOAT_VECTOR"
        raycast.mapping = "INTERPOLATED"
    except (AttributeError, TypeError, ValueError):
        pass
    raycast.inputs["Ray Direction"].default_value = (0.0, 0.0, -1.0)
    links.new(geometry_socket, raycast.inputs["Target Geometry"])
    links.new(position.outputs["Position"], raycast.inputs["Source Position"])
    links.new(ray_length_socket, raycast.inputs["Ray Length"])
    sampled_attribute = _input(raycast, "Attribute")
    if sampled_attribute is not None:
        links.new(source_uv.outputs["Attribute"], sampled_attribute)

    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", f"{prefix} Store Remesh UVMap", x + 3100, y)
    # Blender recognizes a CORNER/FLOAT2 named attribute as an actual UV layer;
    # FLOAT_VECTOR would create a generic 3D attribute invisible to materials.
    store_uv.data_type = "FLOAT2"
    store_uv.domain = "CORNER"
    store_uv.inputs["Name"].default_value = "UVMap"
    links.new(mesh_socket, store_uv.inputs["Geometry"])
    links.new(_output(raycast, "Attribute"), store_uv.inputs["Value"])

    hit_name = "fbp_internal_remesh_hit"
    store_hit = _node(group, "GeometryNodeStoreNamedAttribute", f"{prefix} Store Remesh Hits", x + 3320, y)
    store_hit.data_type = "BOOLEAN"
    store_hit.domain = "POINT"
    store_hit.inputs["Name"].default_value = hit_name
    links.new(store_uv.outputs["Geometry"], store_hit.inputs["Geometry"])
    links.new(raycast.outputs["Is Hit"], store_hit.inputs["Value"])
    hit_attribute = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} Remesh Hit Attribute", x + 3320, y - 220)
    hit_attribute.data_type = "BOOLEAN"
    hit_attribute.inputs["Name"].default_value = hit_name
    project = _node(group, "GeometryNodeSetPosition", f"{prefix} Project Remesh", x + 3320, y)
    links.new(store_hit.outputs["Geometry"], project.inputs["Geometry"])
    links.new(hit_attribute.outputs["Attribute"], project.inputs["Selection"])
    links.new(raycast.outputs["Hit Position"], project.inputs["Position"])
    missed = _node(group, "FunctionNodeBooleanMath", f"{prefix} Missed Remesh Rays", x + 3320, y - 220)
    missed.operation = "NOT"
    links.new(hit_attribute.outputs["Attribute"], missed.inputs[0])
    delete = _node(group, "GeometryNodeDeleteGeometry", f"{prefix} Trim Remesh", x + 3540, y)
    delete.domain = "POINT"
    links.new(project.outputs["Geometry"], delete.inputs["Geometry"])
    links.new(missed.outputs[0], delete.inputs["Selection"])

    final_socket = delete.outputs["Geometry"]
    if triangulate:
        triangles = _node(group, "GeometryNodeTriangulate", f"{prefix} Triangulated Remesh", x + 3760, y)
        triangles.inputs["Quad Method"].default_value = "Beauty"
        links.new(final_socket, triangles.inputs["Mesh"])
        final_socket = triangles.outputs["Mesh"]

    # Generated meshes have no material table of their own. Join the source for
    # one topology step, mark only generated faces, then delete the originals.
    # Blender keeps the source material slots on the surviving remesh without a
    # public Material socket on every effect. Join appends the generated mesh's
    # empty slot after the source slots, so each generated face is pointed back
    # at the source slot it lies on; otherwise it renders with no material.
    material_name = "fbp_internal_remesh_material"
    source_material = _node(group, "GeometryNodeInputMaterialIndex", f"{prefix} Source Material Index", x + 3760, y - 420)
    sample_material = _node(group, "GeometryNodeSampleNearestSurface", f"{prefix} Sample Source Material", x + 3980, y - 420)
    sample_material.data_type = "INT"
    links.new(geometry_socket, sample_material.inputs["Mesh"])
    links.new(source_material.outputs[0], _input(sample_material, "Value"))
    store_material = _node(group, "GeometryNodeStoreNamedAttribute", f"{prefix} Store Remesh Material", x + 3980, y + 220)
    store_material.data_type = "INT"
    store_material.domain = "FACE"
    store_material.inputs["Name"].default_value = material_name
    links.new(final_socket, store_material.inputs["Geometry"])
    links.new(_output(sample_material, "Value"), store_material.inputs["Value"])
    marker_name = "fbp_internal_remesh_generated"
    mark_generated = _node(group, "GeometryNodeStoreNamedAttribute", f"{prefix} Mark Remesh Faces", x + 3980, y)
    mark_generated.data_type = "BOOLEAN"
    mark_generated.domain = "FACE"
    mark_generated.inputs["Name"].default_value = marker_name
    mark_generated.inputs["Value"].default_value = True
    links.new(store_material.outputs["Geometry"], mark_generated.inputs["Geometry"])
    join_materials = _node(group, "GeometryNodeJoinGeometry", f"{prefix} Preserve Remesh Materials", x + 4200, y)
    # The last link is joined first, so the source slots keep their indices.
    links.new(mark_generated.outputs["Geometry"], join_materials.inputs["Geometry"])
    links.new(geometry_socket, join_materials.inputs["Geometry"])
    generated = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} Generated Remesh Faces", x + 4200, y - 220)
    generated.data_type = "BOOLEAN"
    generated.inputs["Name"].default_value = marker_name
    original = _node(group, "FunctionNodeBooleanMath", f"{prefix} Original Remesh Faces", x + 4420, y - 220)
    original.operation = "NOT"
    links.new(generated.outputs["Attribute"], original.inputs[0])
    delete_original = _node(group, "GeometryNodeDeleteGeometry", f"{prefix} Keep Remesh Only", x + 4420, y)
    delete_original.domain = "FACE"
    links.new(join_materials.outputs["Geometry"], delete_original.inputs["Geometry"])
    links.new(original.outputs[0], delete_original.inputs["Selection"])
    remesh_material = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} Remesh Material Attribute", x + 4420, y - 420)
    remesh_material.data_type = "INT"
    remesh_material.inputs["Name"].default_value = material_name
    set_material = _node(group, "GeometryNodeSetMaterialIndex", f"{prefix} Restore Remesh Material", x + 4640, y - 220)
    links.new(delete_original.outputs["Geometry"], set_material.inputs["Geometry"])
    links.new(remesh_material.outputs["Attribute"], set_material.inputs["Material Index"])
    remove_material = _node(group, "GeometryNodeRemoveAttribute", f"{prefix} Clean Remesh Material", x + 4640, y + 220)
    remove_material.inputs["Name"].default_value = material_name
    links.new(set_material.outputs["Geometry"], remove_material.inputs["Geometry"])
    remove_marker = _node(group, "GeometryNodeRemoveAttribute", f"{prefix} Clean Remesh Marker", x + 4640, y)
    remove_marker.inputs["Name"].default_value = marker_name
    links.new(remove_material.outputs["Geometry"], remove_marker.inputs["Geometry"])
    remove_hit = _node(group, "GeometryNodeRemoveAttribute", f"{prefix} Clean Remesh Hit Attribute", x + 4860, y)
    remove_hit.inputs["Name"].default_value = hit_name
    links.new(remove_marker.outputs["Geometry"], remove_hit.inputs["Geometry"])
    return remove_hit.outputs["Geometry"]


def _aspect_remesh_group():
    """Return the one shared aspect-remesh implementation used by all effects."""
    name = "FBP_GN_Aspect_Remesh_6222"
    existing = bpy.data.node_groups.get(name)
    if existing is not None and int(existing.get("fbp_internal_aspect_remesh_version", 0) or 0) >= 3:
        return existing
    if existing is not None and getattr(existing, "library", None) is None:
        # Version 2 left remeshed faces on an empty material slot, so they
        # rendered white. Rebuild it in place so every effect using it updates.
        # The interface is unchanged and kept, so links into it stay intact.
        group = existing
        group.nodes.clear()
    else:
        group = bpy.data.node_groups.new(name, "GeometryNodeTree")
        _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
        _socket(group, "Level", "INPUT", "NodeSocketInt", default=4, minimum=0, maximum=8)
        _socket(group, "Triangulate", "INPUT", "NodeSocketBool", default=True)
        _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    group.use_fake_user = True
    group["fbp_internal_aspect_remesh_version"] = 3
    inp, out = _group_io(group)
    quads = _build_aspect_remesh_nodes(
        group, inp.outputs["Geometry"], inp.outputs["Level"],
        prefix="Adaptive Plane", x=-4600, y=500, triangulate=False,
    )
    triangles = _node(group, "GeometryNodeTriangulate", "Aspect Triangulated Remesh", -400, 500)
    triangles.inputs["Quad Method"].default_value = "Beauty"
    group.links.new(quads, triangles.inputs["Mesh"])
    output_switch = _node(group, "GeometryNodeSwitch", "Aspect Remesh Topology", -140, 500)
    output_switch.input_type = "GEOMETRY"
    group.links.new(inp.outputs["Triangulate"], output_switch.inputs["Switch"])
    group.links.new(quads, output_switch.inputs["False"])
    group.links.new(triangles.outputs["Mesh"], output_switch.inputs["True"])
    group.links.new(output_switch.outputs["Output"], out.inputs["Geometry"])
    return group


def fbp_upgrade_aspect_remesh_group():
    """Rebuild a saved older shared remesh group so its effects render the image."""
    if bpy.data.node_groups.get("FBP_GN_Aspect_Remesh_6222") is None:
        return False
    _aspect_remesh_group()
    return True


def fbp_upgrade_stale_effect_groups(definitions, asset_dir):
    """Swap saved groups whose effect contract is out of date.

    Materials and modifiers keep pointing at the group saved in the file, so a
    fixed builder alone would only reach layers where the effect is added
    again. Shared groups are replaced by the fresh build; each per-layer private
    copy gets its own fresh copy that keeps the layer's tags and images. Groups
    the artist opened for editing are left alone.
    """
    upgraded = 0
    for effect_id, (asset_prefix, _contract) in _BUILTIN_EFFECT_CONTRACTS.items():
        definition = definitions.get(effect_id)
        if not definition:
            continue
        stale = []
        for group in tuple(bpy.data.node_groups):
            try:
                if (
                    getattr(group, "library", None) is None
                    and str(group.get("fbp_effect_asset_id", "") or "").startswith(asset_prefix)
                    and not bool(group.get("fbp_user_editable_effect_group", False))
                    and not _builtin_group_is_complete(group, definition)
                ):
                    stale.append(group)
            except FBP_DATA_ERRORS:
                continue
        if not stale:
            continue
        fresh = create_builtin_effect_group(effect_id, definition, asset_dir)
        if fresh is None or not _builtin_group_is_complete(fresh, definition):
            continue
        canonical_name = str(definition.get("canonical_name", "") or "")
        shared_used = False
        for group in stale:
            try:
                if bool(group.get("fbp_private_effect_group", False)):
                    replacement = _fresh_private_copy(fresh, group)
                else:
                    replacement = fresh
                    shared_used = True
                name = group.name
                group.user_remap(replacement)
                bpy.data.node_groups.remove(group)
                if replacement is not fresh:
                    replacement.name = name
                upgraded += 1
            except FBP_DATA_ERRORS:
                continue
        try:
            # Left unused, the fresh build keeps its fake user and serves as the
            # canonical group that later private copies start from.
            if shared_used:
                fresh.use_fake_user = False
            if canonical_name and fresh.name != canonical_name and bpy.data.node_groups.get(canonical_name) is None:
                fresh.name = canonical_name
        except FBP_DATA_ERRORS:
            pass
    return upgraded


def _fresh_private_copy(fresh, stale):
    """Copy a fresh build and carry over a private group's owner tags and images."""
    copy = fresh.copy()
    copy.use_fake_user = False
    for key in stale.keys():
        if key not in copy:
            copy[key] = stale[key]
    # The runtime writes the layer image into the group: the node's image in a
    # shader group, the Image and Frame sockets in a geometry group, together
    # with the sampling copied from the plane.
    for node in stale.nodes:
        target = copy.nodes.get(node.name)
        if target is None or target.bl_idname != node.bl_idname:
            continue
        if node.bl_idname not in {"ShaderNodeTexImage", "GeometryNodeImageTexture"}:
            continue
        for attribute in ("image", "interpolation", "extension", "projection"):
            if hasattr(node, attribute) and hasattr(target, attribute):
                try:
                    setattr(target, attribute, getattr(node, attribute))
                except FBP_DATA_ERRORS:
                    pass
        for socket in node.inputs:
            if socket.is_linked or socket.name not in {"Image", "Frame"}:
                continue
            target_socket = target.inputs.get(socket.name)
            if target_socket is not None and not target_socket.is_linked:
                try:
                    target_socket.default_value = socket.default_value
                except FBP_DATA_ERRORS:
                    pass
    return copy


def _aspect_remesh(group, geometry_socket, level_socket, *, prefix, x, y, triangulate=True):
    """Insert the compact shared remesh group and return its geometry output."""
    node = _node(group, "GeometryNodeGroup", f"{prefix} Aspect Remesh", x, y)
    node.node_tree = _aspect_remesh_group()
    node.inputs["Triangulate"].default_value = bool(triangulate)
    group.links.new(geometry_socket, node.inputs["Geometry"])
    group.links.new(level_socket, node.inputs["Level"])
    return node.outputs["Geometry"]


def _alpha_geometry_mask(group, group_input, *, prefix="Alpha", x=-1500, y=240, keep_partial=False):
    """Build the shared image-alpha to temporary mesh contract.

    The returned mesh is an aspect-balanced copy with transparent faces
    removed. The source geometry is never modified, so callers can join
    generated geometry back to the animated plane without replacing its
    material or topology.

    With ``keep_partial`` a face whose center is transparent survives while any
    of its corners is opaque. Scatter effects need this so the edge of the
    silhouette is not left empty; they then drop the stray points themselves
    with ``_drop_transparent_points``.
    """
    links = group.links
    remeshed = _aspect_remesh(
        group, group_input.outputs["Geometry"], group_input.outputs["Alpha Resolution"],
        prefix=f"{prefix} Alpha", x=x, y=y, triangulate=False,
    )
    named_uv = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} UVMap", x, y - 360)
    try:
        named_uv.data_type = "FLOAT_VECTOR"
    except (AttributeError, TypeError, ValueError):
        pass
    name_socket = _input(named_uv, "Name")
    if name_socket is not None:
        name_socket.default_value = "UVMap"

    image_texture = _node(group, "GeometryNodeImageTexture", f"{prefix} Image", x + 240, y - 400)
    image_texture["fbp_alpha_image_node"] = True
    try:
        image_texture.extension = "EXTEND"
        image_texture.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass

    transparent = _math(group, "LESS_THAN", f"{prefix} Transparent", x + 490, y - 360, _output(image_texture, "Alpha"), group_input.outputs["Alpha Threshold"])
    delete = _node(group, "GeometryNodeDeleteGeometry", f"{prefix} Delete Transparent", x + 740, y)
    try:
        delete.domain = "FACE"
    except (AttributeError, TypeError, ValueError):
        pass

    links.new(_output(named_uv, "Attribute", 0), _input(image_texture, "Vector"))
    links.new(remeshed, delete.inputs["Geometry"])
    if not keep_partial:
        links.new(transparent.outputs[0], delete.inputs["Selection"])
        return delete.outputs["Geometry"], image_texture
    corner_alpha = _node(group, "GeometryNodeFieldOnDomain", f"{prefix} Corner Alpha", x + 240, y - 600)
    try:
        corner_alpha.domain = "POINT"
        corner_alpha.data_type = "FLOAT"
    except (AttributeError, TypeError, ValueError):
        pass
    # Read on the face domain, the point value is the mean of the corners.
    corner_opaque = _math(group, "GREATER_THAN", f"{prefix} Any Corner Opaque", x + 490, y - 600, value_1=_output(corner_alpha, "Value"), value_2=0.0)
    keep_corner = _math(group, "SUBTRACT", f"{prefix} No Corner Opaque", x + 490, y - 760, value_1=1.0, value_2=corner_opaque.outputs[0])
    fully_transparent = _math(group, "MULTIPLY", f"{prefix} Fully Transparent Face", x + 740, y - 480, transparent.outputs[0], keep_corner.outputs[0])
    links.new(_output(image_texture, "Alpha"), _input(corner_alpha, "Value"))
    links.new(fully_transparent.outputs[0], delete.inputs["Selection"])
    return delete.outputs["Geometry"], image_texture


def _tag(group, effect_id, definition):
    group.use_fake_user = True
    group["fbp_effect_id"] = effect_id
    group["fbp_effect_asset_id"] = str(definition.get("asset_id", "") or "")
    if str(definition.get("kind", "")) == "GEOMETRY":
        group["fbp_geometry_effect_id"] = str(definition.get("asset_id", "") or "")
    else:
        group["fbp_shader_effect_id"] = str(definition.get("asset_id", "") or "")
    group["fbp_builtin_effect"] = True
    group["fbp_builtin_effect_version"] = 13
    group["fbp_effect_schema_version"] = FBP_EFFECT_SCHEMA_VERSION
    return group


def _uv_mix(group, original, warped, factor, *, prefix, x=1100, y=0):
    """Blend two UV vectors without relying on color-only mix nodes."""
    delta = _vector_math(group, "SUBTRACT", f"{prefix} Delta", x, y, warped, original)
    scale = _vector_math(group, "SCALE", f"{prefix} Factor", x + 190, y, delta.outputs[0])
    result = _vector_math(group, "ADD", f"{prefix} Result", x + 380, y, original, scale.outputs[0])
    group.links.new(factor, _input(scale, "Scale", 3))
    return result.outputs[0]


def _uv_center_vector(group, inp, *, prefix, x=-1100, y=0):
    center = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Center", x, y)
    group.links.new(inp.outputs["Center X"], center.inputs["X"])
    group.links.new(inp.outputs["Center Y"], center.inputs["Y"])
    return center.outputs[0]


def _create_uv_distortion(name):
    """Procedural 4D turbulence that separates pattern evolution from strength."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector", default=(0.0, 0.0, 0.0))
    _socket(group, "Noise Scale", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Distortion Amount", "INPUT", "NodeSocketFloat", default=0.05, minimum=-10.0, maximum=10.0)
    _socket(group, "Evolution", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10000.0, maximum=10000.0)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    noise = _node(group, "ShaderNodeTexNoise", "Turbulence Field", -620, 80)
    noise.noise_dimensions = '4D'
    detail = _input(noise, "Detail", 3)
    roughness = _input(noise, "Roughness", 4)
    if detail is not None:
        detail.default_value = 2.0
    if roughness is not None:
        roughness.default_value = 0.55

    centered = _vector_math(group, "SUBTRACT", "Center Turbulence", -350, 80, noise.outputs["Color"])
    centered.inputs[1].default_value = (0.5, 0.5, 0.5)
    scaled = _vector_math(group, "SCALE", "Scale Turbulence", -110, 80, centered.outputs[0])
    warped = _vector_math(group, "ADD", "Distorted UV", 150, 80, inp.outputs["Vector"], scaled.outputs[0])

    links.new(inp.outputs["Vector"], noise.inputs["Vector"])
    links.new(inp.outputs["Noise Scale"], noise.inputs["Scale"])
    links.new(inp.outputs["Evolution"], noise.inputs["W"])
    links.new(inp.outputs["Distortion Amount"], _input(scaled, "Scale", 3))
    links.new(warped.outputs[0], out.inputs["Vector Out"])
    group["fbp_uv_distortion_contract_version"] = 1
    return group


def _create_pixelate(name):
    """Aspect-aware rectangular pixel grid with rotatable sampling cells."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector", default=(0.0, 0.0, 0.0))
    _socket(group, "Pixels X", "INPUT", "NodeSocketFloat", default=64.0, minimum=1.0, maximum=8192.0)
    _socket(group, "Pixels Y", "INPUT", "NodeSocketFloat", default=36.0, minimum=1.0, maximum=8192.0)
    _socket(group, "Rotation", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283185307, maximum=6.283185307)
    _socket(group, "Offset X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Offset Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    offset = _node(group, "ShaderNodeCombineXYZ", "Pixel Grid Offset", -980, 230)
    shifted = _vector_math(group, "ADD", "Offset Pixel Grid", -790, 120, inp.outputs["Vector"], offset.outputs[0])
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Pixel Grid", -590, 120)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    separate = _node(group, "ShaderNodeSeparateXYZ", "Separate Pixel UV", -390, 120)

    x_mul = _math(group, "MULTIPLY", "X Cells", -180, 250, separate.outputs["X"], inp.outputs["Pixels X"])
    x_floor = _math(group, "FLOOR", "X Floor", 0, 250, x_mul.outputs[0])
    x_half = _math(group, "ADD", "X Center", 180, 250, value_1=x_floor.outputs[0], value_2=0.5)
    x_div = _math(group, "DIVIDE", "X Normalize", 360, 250, x_half.outputs[0], inp.outputs["Pixels X"])
    y_mul = _math(group, "MULTIPLY", "Y Cells", -180, -20, separate.outputs["Y"], inp.outputs["Pixels Y"])
    y_floor = _math(group, "FLOOR", "Y Floor", 0, -20, y_mul.outputs[0])
    y_half = _math(group, "ADD", "Y Center", 180, -20, value_1=y_floor.outputs[0], value_2=0.5)
    y_div = _math(group, "DIVIDE", "Y Normalize", 360, -20, y_half.outputs[0], inp.outputs["Pixels Y"])
    combine = _node(group, "ShaderNodeCombineXYZ", "Pixelated UV", 560, 120)
    inverse_angle = _math(group, "MULTIPLY", "Inverse Pixel Rotation", 360, -210, value_1=inp.outputs["Rotation"], value_2=-1.0)
    unrotate = _node(group, "ShaderNodeVectorRotate", "Restore Pixel Grid Rotation", 760, 120)
    unrotate.rotation_type = "Z_AXIS"
    unrotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    subtract_offset = _vector_math(group, "SUBTRACT", "Restore Pixel Grid Offset", 970, 120, unrotate.outputs["Vector"], offset.outputs[0])

    links.new(inp.outputs["Offset X"], offset.inputs["X"])
    links.new(inp.outputs["Offset Y"], offset.inputs["Y"])
    links.new(shifted.outputs[0], rotate.inputs["Vector"])
    links.new(inp.outputs["Rotation"], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], separate.inputs[0])
    links.new(x_div.outputs[0], combine.inputs["X"]); links.new(y_div.outputs[0], combine.inputs["Y"])
    links.new(separate.outputs["Z"], combine.inputs["Z"])
    links.new(combine.outputs[0], unrotate.inputs["Vector"]); links.new(inverse_angle.outputs[0], unrotate.inputs["Angle"])
    links.new(subtract_offset.outputs[0], out.inputs["Vector Out"])
    group["fbp_pixelate_contract_version"] = 2
    return group


def _create_swirl(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Center X", "INPUT", "NodeSocketFloat", default=0.5, minimum=-2.0, maximum=3.0)
    _socket(group, "Center Y", "INPUT", "NodeSocketFloat", default=0.5, minimum=-2.0, maximum=3.0)
    _socket(group, "Radius", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.001, maximum=4.0)
    _socket(group, "Angle", "INPUT", "NodeSocketFloat", default=3.141592654, minimum=-25.13274123, maximum=25.13274123)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group); links = group.links
    center = _uv_center_vector(group, inp, prefix="Swirl", x=-1260, y=80)
    centered = _vector_math(group, "SUBTRACT", "Swirl Centered UV", -1060, 80, inp.outputs["Vector"], center)
    sep = _node(group, "ShaderNodeSeparateXYZ", "Swirl Coordinates", -860, 80)
    x2 = _math(group, "MULTIPLY", "Swirl X Squared", -650, 250, sep.outputs["X"], sep.outputs["X"]); y2 = _math(group, "MULTIPLY", "Swirl Y Squared", -650, 100, sep.outputs["Y"], sep.outputs["Y"])
    r2 = _math(group, "ADD", "Swirl Radius Squared", -470, 180, x2.outputs[0], y2.outputs[0]); radius = _math(group, "SQRT", "Swirl Radius", -290, 180, r2.outputs[0])
    safe_radius = _math(group, "MAXIMUM", "Safe Swirl Radius", -470, -20, value_1=inp.outputs["Radius"], value_2=0.0001)
    normalized = _math(group, "DIVIDE", "Normalized Swirl Radius", -100, 180, radius.outputs[0], safe_radius.outputs[0])
    inv = _math(group, "SUBTRACT", "Swirl Falloff", 80, 180, value_1=1.0, value_2=normalized.outputs[0]); clamp = _math(group, "MAXIMUM", "Clamp Swirl Falloff", 260, 180, value_1=inv.outputs[0], value_2=0.0)
    falloff = _math(group, "MULTIPLY", "Smooth Swirl Falloff", 440, 180, clamp.outputs[0], clamp.outputs[0]); theta = _math(group, "MULTIPLY", "Swirl Angle", 620, 180, falloff.outputs[0], inp.outputs["Angle"])
    cosine = _math(group, "COSINE", "Swirl Cosine", 800, 260, theta.outputs[0]); sine = _math(group, "SINE", "Swirl Sine", 800, 100, theta.outputs[0])
    xcos = _math(group, "MULTIPLY", "Swirl X Cos", 980, 320, sep.outputs["X"], cosine.outputs[0]); ysin = _math(group, "MULTIPLY", "Swirl Y Sin", 980, 210, sep.outputs["Y"], sine.outputs[0]); xr = _math(group, "SUBTRACT", "Swirl X", 1160, 280, xcos.outputs[0], ysin.outputs[0])
    xsin = _math(group, "MULTIPLY", "Swirl X Sin", 980, 80, sep.outputs["X"], sine.outputs[0]); ycos = _math(group, "MULTIPLY", "Swirl Y Cos", 980, -30, sep.outputs["Y"], cosine.outputs[0]); yr = _math(group, "ADD", "Swirl Y", 1160, 30, xsin.outputs[0], ycos.outputs[0])
    combine = _node(group, "ShaderNodeCombineXYZ", "Swirled Coordinates", 1340, 150); warped = _vector_math(group, "ADD", "Swirl Restore Center", 1530, 150, combine.outputs[0], center)
    links.new(centered.outputs[0], sep.inputs[0])
    links.new(xr.outputs[0], combine.inputs["X"]); links.new(yr.outputs[0], combine.inputs["Y"])
    result = _uv_mix(group, inp.outputs["Vector"], warped.outputs[0], inp.outputs["Factor"], prefix="Swirl", x=1720, y=150)
    links.new(result, out.inputs["Vector Out"])
    return group


def _create_bulge_pinch(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Radius",.5,.001,4),("Strength",.5,-2,2),("Factor",1,0,1)):
        _socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector","INPUT","NodeSocketVector"); _socket(group,"Vector Out","OUTPUT","NodeSocketVector")
    inp,out=_group_io(group); links=group.links; center=_uv_center_vector(group,inp,prefix="Bulge",x=-1100,y=80)
    centered=_vector_math(group,"SUBTRACT","Bulge Centered UV",-900,80, inp.outputs["Vector"], center); length=_vector_math(group,"LENGTH","Bulge Radius",-700,80, centered.outputs[0])
    safe=_math(group,"MAXIMUM","Safe Bulge Radius",-700,-100,value_1=inp.outputs["Radius"],value_2=.0001); norm=_math(group,"DIVIDE","Bulge Normalized Radius",-500,80, length.outputs["Value"], safe.outputs[0])
    inv=_math(group,"SUBTRACT","Bulge Falloff",-320,80,value_1=1,value_2=norm.outputs[0]); clamp=_math(group,"MAXIMUM","Clamp Bulge Falloff",-140,80,value_1=inv.outputs[0],value_2=0)
    smooth=_math(group,"MULTIPLY","Smooth Bulge Falloff",40,80, clamp.outputs[0], clamp.outputs[0]); amount=_math(group,"MULTIPLY","Bulge Amount",220,80, smooth.outputs[0], inp.outputs["Strength"])
    scale=_math(group,"SUBTRACT","Bulge Scale",400,80,value_1=1,value_2=amount.outputs[0]); safe_scale=_math(group,"MAXIMUM","Safe Bulge Scale",580,80,value_1=scale.outputs[0],value_2=.001)
    scaled=_vector_math(group,"SCALE","Scale Bulge UV",760,80, centered.outputs[0]); warped=_vector_math(group,"ADD","Restore Bulge Center",950,80, scaled.outputs[0], center)
    links.new(safe_scale.outputs[0],_input(scaled,"Scale",3))
    result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Bulge Pinch",x=1140,y=80); links.new(result,out.inputs["Vector Out"]); return group


def _create_lens_warp(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Distortion",0,-4,4),("Zoom",1,.01,8),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector","INPUT","NodeSocketVector");_socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;center=_uv_center_vector(group,inp,prefix="Lens",x=-1050,y=80)
    centered=_vector_math(group,"SUBTRACT","Lens Centered UV",-850,80, inp.outputs["Vector"], center);sep=_node(group,"ShaderNodeSeparateXYZ","Lens Coordinates",-650,80)
    x2=_math(group,"MULTIPLY","Lens X Squared",-450,190, sep.outputs["X"], sep.outputs["X"]);y2=_math(group,"MULTIPLY","Lens Y Squared",-450,40, sep.outputs["Y"], sep.outputs["Y"]);r2=_math(group,"ADD","Lens Radius Squared",-270,120, x2.outputs[0], y2.outputs[0])
    distort=_math(group,"MULTIPLY","Lens Distortion Amount",-90,120, r2.outputs[0], inp.outputs["Distortion"]);scale=_math(group,"ADD","Lens Radial Scale",90,120,value_1=1,value_2=distort.outputs[0]);safezoom=_math(group,"MAXIMUM","Safe Lens Zoom",90,-40,value_1=inp.outputs["Zoom"],value_2=.001);finalscale=_math(group,"DIVIDE","Lens Scale and Zoom",270,120, scale.outputs[0], safezoom.outputs[0])
    scaled=_vector_math(group,"SCALE","Warp Lens UV",460,120, centered.outputs[0]);warped=_vector_math(group,"ADD","Restore Lens Center",650,120, scaled.outputs[0], center)
    links.new(centered.outputs[0],sep.inputs[0]); links.new(finalscale.outputs[0],_input(scaled,"Scale",3))
    result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Lens Warp",x=840,y=120);links.new(result,out.inputs["Vector Out"]);return group


def _create_wave_warp(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Amplitude",.025,-1,1),("Frequency",6,.01,256),("Phase",0,-1000,1000),("Speed",1,-20,20),("Angle",0,-6.283185307,6.283185307),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links
    centered=_vector_math(group,"SUBTRACT","Wave Centered UV",-1000,80, inp.outputs["Vector"]);centered.inputs[1].default_value=(.5,.5,0);rotate=_node(group,"ShaderNodeVectorRotate","Wave Direction",-800,80);rotate.rotation_type="Z_AXIS";sep=_node(group,"ShaderNodeSeparateXYZ","Wave Coordinates",-600,80)
    freq=_math(group,"MULTIPLY","Wave Frequency",-400,180, sep.outputs["X"], inp.outputs["Frequency"]);tau=_math(group,"MULTIPLY","Wave Tau",-220,180,value_1=freq.outputs[0],value_2=6.283185307);phase=_math(group,"ADD","Wave Phase",-40,180, tau.outputs[0], inp.outputs["Phase"]);sine=_math(group,"SINE","Wave Sine",140,180, phase.outputs[0]);amp=_math(group,"MULTIPLY","Wave Amplitude",320,180, sine.outputs[0], inp.outputs["Amplitude"]);yadd=_math(group,"ADD","Wave Y",500,40, sep.outputs["Y"], amp.outputs[0]);comb=_node(group,"ShaderNodeCombineXYZ","Wave Coordinates Out",680,80);inv=_math(group,"MULTIPLY","Inverse Wave Angle",500,-180,value_1=inp.outputs["Angle"],value_2=-1);unrotate=_node(group,"ShaderNodeVectorRotate","Restore Wave Direction",880,80);unrotate.rotation_type="Z_AXIS";restore=_vector_math(group,"ADD","Restore Wave Center",1080,80, unrotate.outputs["Vector"]);restore.inputs[1].default_value=(.5,.5,0)
    links.new(centered.outputs[0],rotate.inputs["Vector"]); links.new(inp.outputs["Angle"],rotate.inputs["Angle"]); links.new(rotate.outputs["Vector"],sep.inputs[0]); links.new(sep.outputs["X"],comb.inputs["X"]); links.new(yadd.outputs[0],comb.inputs["Y"]); links.new(sep.outputs["Z"],comb.inputs["Z"]); links.new(comb.outputs[0],unrotate.inputs["Vector"]); links.new(inv.outputs[0],unrotate.inputs["Angle"]); result=_uv_mix(group,inp.outputs["Vector"],restore.outputs[0],inp.outputs["Factor"],prefix="Wave Warp",x=1270,y=80); links.new(result,out.inputs["Vector Out"]); return group


def _create_ripple_distortion(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Amplitude",.02,-1,1),("Frequency",12,.01,512),("Phase",0,-1000,1000),("Speed",1,-20,20),("Radius",.75,.001,4),("Falloff",1,.05,8),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;center=_uv_center_vector(group,inp,prefix="Ripple",x=-1250,y=100);centered=_vector_math(group,"SUBTRACT","Ripple Centered UV",-1050,100, inp.outputs["Vector"], center);length=_vector_math(group,"LENGTH","Ripple Radius",-850,180, centered.outputs[0]);normal=_vector_math(group,"NORMALIZE","Ripple Direction",-850,20, centered.outputs[0])
    freq=_math(group,"MULTIPLY","Ripple Frequency",-650,220, length.outputs["Value"], inp.outputs["Frequency"]);tau=_math(group,"MULTIPLY","Ripple Tau",-470,220,value_1=freq.outputs[0],value_2=6.283185307);phase=_math(group,"ADD","Ripple Phase",-290,220, tau.outputs[0], inp.outputs["Phase"]);sine=_math(group,"SINE","Ripple Sine",-110,220, phase.outputs[0]);wave=_math(group,"MULTIPLY","Ripple Amplitude",70,220, sine.outputs[0], inp.outputs["Amplitude"])
    safe_radius=_math(group,"MAXIMUM","Safe Ripple Radius",-650,-100,value_1=inp.outputs["Radius"],value_2=.0001);normr=_math(group,"DIVIDE","Normalized Ripple Radius",-470,-100, length.outputs["Value"], safe_radius.outputs[0]);inv=_math(group,"SUBTRACT","Ripple Falloff",-290,-100,value_1=1,value_2=normr.outputs[0]);clamp=_math(group,"MAXIMUM","Clamp Ripple Falloff",-110,-100,value_1=inv.outputs[0],value_2=0);power=_math(group,"POWER","Ripple Falloff Power",70,-100, clamp.outputs[0], inp.outputs["Falloff"]);disp=_math(group,"MULTIPLY","Ripple Displacement",250,120, wave.outputs[0], power.outputs[0])
    offset=_vector_math(group,"SCALE","Ripple Offset",440,120, normal.outputs[0]);warpedc=_vector_math(group,"ADD","Ripple Warped Centered",630,120, centered.outputs[0], offset.outputs[0]);warped=_vector_math(group,"ADD","Restore Ripple Center",820,120, warpedc.outputs[0], center)
    links.new(disp.outputs[0],_input(offset,"Scale",3)); result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Ripple Distortion",x=1010,y=120); links.new(result,out.inputs["Vector Out"]); return group


def _create_kaleidoscope(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Segments",6,1,64),("Rotation",0,-6.283185307,6.283185307),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;center=_uv_center_vector(group,inp,prefix="Kaleidoscope",x=-1250,y=100);centered=_vector_math(group,"SUBTRACT","Kaleidoscope Centered UV",-1050,100, inp.outputs["Vector"], center);sep=_node(group,"ShaderNodeSeparateXYZ","Kaleidoscope Coordinates",-850,100)
    x2=_math(group,"MULTIPLY","Kaleidoscope X2",-650,250, sep.outputs["X"], sep.outputs["X"]);y2=_math(group,"MULTIPLY","Kaleidoscope Y2",-650,100, sep.outputs["Y"], sep.outputs["Y"]);r2=_math(group,"ADD","Kaleidoscope R2",-470,180, x2.outputs[0], y2.outputs[0]);radius=_math(group,"SQRT","Kaleidoscope Radius",-290,180, r2.outputs[0]);angle=_math(group,"ARCTAN2","Kaleidoscope Angle",-470,-20, sep.outputs["Y"], sep.outputs["X"]);rot=_math(group,"ADD","Kaleidoscope Rotation",-290,-20, angle.outputs[0], inp.outputs["Rotation"]);safe=_math(group,"MAXIMUM","Kaleidoscope Segments",-290,-180,value_1=inp.outputs["Segments"],value_2=1);sector=_math(group,"DIVIDE","Kaleidoscope Sector",-110,-100,value_1=6.283185307,value_2=safe.outputs[0]);mod=_math(group,"MODULO","Kaleidoscope Modulo",70,-20, rot.outputs[0], sector.outputs[0]);half=_math(group,"MULTIPLY","Kaleidoscope Half Sector",70,-150,value_1=sector.outputs[0],value_2=.5);centerangle=_math(group,"SUBTRACT","Kaleidoscope Center Angle",250,-20, mod.outputs[0], half.outputs[0]);fold=_math(group,"ABSOLUTE","Kaleidoscope Fold",430,-20, centerangle.outputs[0]);unrot=_math(group,"SUBTRACT","Kaleidoscope Unrotate",610,-20, fold.outputs[0], inp.outputs["Rotation"]);cos=_math(group,"COSINE","Kaleidoscope Cos",790,80, unrot.outputs[0]);sin=_math(group,"SINE","Kaleidoscope Sin",790,-80, unrot.outputs[0]);x=_math(group,"MULTIPLY","Kaleidoscope X",970,80, cos.outputs[0], radius.outputs[0]);y=_math(group,"MULTIPLY","Kaleidoscope Y",970,-80, sin.outputs[0], radius.outputs[0]);comb=_node(group,"ShaderNodeCombineXYZ","Kaleidoscope Folded UV",1150,20);warped=_vector_math(group,"ADD","Restore Kaleidoscope Center",1340,20, comb.outputs[0], center)
    links.new(centered.outputs[0],sep.inputs[0]); links.new(x.outputs[0],comb.inputs["X"]); links.new(y.outputs[0],comb.inputs["Y"]); result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Kaleidoscope",x=1530,y=20); links.new(result,out.inputs["Vector Out"]); return group


def _create_hex_pixelate(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Cells X",48,1,8192),("Cells Y",32,1,8192),("Rotation",0,-6.283185307,6.283185307),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;rotate=_node(group,"ShaderNodeVectorRotate","Rotate Hex Grid",-1050,100);rotate.rotation_type="Z_AXIS";rotate.inputs["Center"].default_value=(.5,.5,0);sep=_node(group,"ShaderNodeSeparateXYZ","Hex Grid Coordinates",-850,100)
    ys=_math(group,"MULTIPLY","Hex Row Scale",-650,-20, sep.outputs["Y"], inp.outputs["Cells Y"]);yf=_math(group,"FLOOR","Hex Row",-470,-20, ys.outputs[0]);parity=_math(group,"MODULO","Hex Row Parity",-290,-20,value_1=yf.outputs[0],value_2=2);stagger=_math(group,"MULTIPLY","Hex Row Stagger",-110,-20,value_1=parity.outputs[0],value_2=.5)
    xs=_math(group,"MULTIPLY","Hex Column Scale",-650,220, sep.outputs["X"], inp.outputs["Cells X"]);xshift=_math(group,"SUBTRACT","Hex Staggered Column",70,220, xs.outputs[0], stagger.outputs[0]);xf=_math(group,"FLOOR","Hex Column",250,220, xshift.outputs[0]);xhalf=_math(group,"ADD","Hex Column Center",430,220,value_1=xf.outputs[0],value_2=.5);xstagger=_math(group,"ADD","Hex Stagger Restore",610,220, xhalf.outputs[0], stagger.outputs[0]);xn=_math(group,"DIVIDE","Hex X Normalize",790,220, xstagger.outputs[0], inp.outputs["Cells X"])
    yhalf=_math(group,"ADD","Hex Row Center",-110,-140,value_1=yf.outputs[0],value_2=.5);yn=_math(group,"DIVIDE","Hex Y Normalize",70,-140, yhalf.outputs[0], inp.outputs["Cells Y"]);comb=_node(group,"ShaderNodeCombineXYZ","Hex Sample UV",970,80);inv=_math(group,"MULTIPLY","Inverse Hex Rotation",790,-120,value_1=inp.outputs["Rotation"],value_2=-1);unrotate=_node(group,"ShaderNodeVectorRotate","Restore Hex Rotation",1160,80);unrotate.rotation_type="Z_AXIS";unrotate.inputs["Center"].default_value=(.5,.5,0)
    links.new(inp.outputs["Vector"],rotate.inputs["Vector"]); links.new(inp.outputs["Rotation"],rotate.inputs["Angle"]); links.new(rotate.outputs["Vector"],sep.inputs[0]); links.new(xn.outputs[0],comb.inputs["X"]); links.new(yn.outputs[0],comb.inputs["Y"]); links.new(comb.outputs[0],unrotate.inputs["Vector"]); links.new(inv.outputs[0],unrotate.inputs["Angle"]); result=_uv_mix(group,inp.outputs["Vector"],unrotate.outputs["Vector"],inp.outputs["Factor"],prefix="Hex Pixelate",x=1350,y=80); links.new(result,out.inputs["Vector Out"]); return group


def _create_mosaic_jitter(name):
    """Rotatable block sampling with stable per-cell random offsets."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector")
    for socket_name, default, minimum, maximum in (
        ("Cells X", 32, 1, 8192), ("Cells Y", 18, 1, 8192),
        ("Rotation", 0.0, -6.283185307, 6.283185307),
        ("Jitter", 0.6, 0, 4), ("Offset X", 0.0, -2, 2),
        ("Offset Y", 0.0, -2, 2), ("Seed", 0, -100000, 100000),
        ("Factor", 1, 0, 1),
    ):
        _socket(group, socket_name, "INPUT", "NodeSocketFloat", default=default, minimum=minimum, maximum=maximum)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    offset = _node(group, "ShaderNodeCombineXYZ", "Mosaic Grid Offset", -1540, 120)
    shifted = _vector_math(group, "ADD", "Offset Mosaic Grid", -1360, 120, inp.outputs["Vector"], offset.outputs[0])
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Mosaic Grid", -1160, 120)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    coordinates = _node(group, "ShaderNodeSeparateXYZ", "Mosaic Coordinates", -960, 120)
    links.new(inp.outputs["Offset X"], offset.inputs["X"])
    links.new(inp.outputs["Offset Y"], offset.inputs["Y"])
    links.new(shifted.outputs[0], rotate.inputs["Vector"])
    links.new(inp.outputs["Rotation"], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], coordinates.inputs[0])

    xs = _math(group, "MULTIPLY", "Mosaic X Cells", -760, 250, coordinates.outputs["X"], inp.outputs["Cells X"])
    xf = _math(group, "FLOOR", "Mosaic X Cell", -580, 250, xs.outputs[0])
    xh = _math(group, "ADD", "Mosaic X Center", -400, 250, value_1=xf.outputs[0], value_2=0.5)
    xn = _math(group, "DIVIDE", "Mosaic X Normalize", -220, 250, xh.outputs[0], inp.outputs["Cells X"])
    ys = _math(group, "MULTIPLY", "Mosaic Y Cells", -760, 0, coordinates.outputs["Y"], inp.outputs["Cells Y"])
    yf = _math(group, "FLOOR", "Mosaic Y Cell", -580, 0, ys.outputs[0])
    yh = _math(group, "ADD", "Mosaic Y Center", -400, 0, value_1=yf.outputs[0], value_2=0.5)
    yn = _math(group, "DIVIDE", "Mosaic Y Normalize", -220, 0, yh.outputs[0], inp.outputs["Cells Y"])
    cell = _node(group, "ShaderNodeCombineXYZ", "Mosaic Cell ID", -220, -230)
    noise = _node(group, "ShaderNodeTexWhiteNoise", "Mosaic Random", 0, -190)
    try:
        noise.noise_dimensions = '3D'
    except (AttributeError, TypeError, ValueError):
        pass
    split = _node(group, "ShaderNodeSeparateColor", "Mosaic Random Channels", 200, -190)
    try:
        split.mode = 'RGB'
    except (AttributeError, TypeError, ValueError):
        pass
    rx = _math(group, "SUBTRACT", "Mosaic Random X", 400, -90, value_1=split.outputs[0], value_2=0.5)
    ry = _math(group, "SUBTRACT", "Mosaic Random Y", 400, -230, value_1=split.outputs[1], value_2=0.5)
    jx = _math(group, "MULTIPLY", "Mosaic Jitter X", 580, -90, rx.outputs[0], inp.outputs["Jitter"])
    jy = _math(group, "MULTIPLY", "Mosaic Jitter Y", 580, -230, ry.outputs[0], inp.outputs["Jitter"])
    jxcell = _math(group, "DIVIDE", "Mosaic X Cell Size", 760, -90, jx.outputs[0], inp.outputs["Cells X"])
    jycell = _math(group, "DIVIDE", "Mosaic Y Cell Size", 760, -230, jy.outputs[0], inp.outputs["Cells Y"])
    xo = _math(group, "ADD", "Mosaic Sample X", 940, 180, xn.outputs[0], jxcell.outputs[0])
    yo = _math(group, "ADD", "Mosaic Sample Y", 940, 0, yn.outputs[0], jycell.outputs[0])
    sample = _node(group, "ShaderNodeCombineXYZ", "Mosaic Rotated Sample UV", 1120, 100)
    inverse_angle = _math(group, "MULTIPLY", "Inverse Mosaic Rotation", 940, -330, value_1=inp.outputs["Rotation"], value_2=-1.0)
    unrotate = _node(group, "ShaderNodeVectorRotate", "Restore Mosaic Rotation", 1320, 100)
    unrotate.rotation_type = "Z_AXIS"
    unrotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    restore_offset = _vector_math(group, "SUBTRACT", "Restore Mosaic Grid Offset", 1520, 100, unrotate.outputs["Vector"], offset.outputs[0])

    links.new(xf.outputs[0], cell.inputs["X"]); links.new(yf.outputs[0], cell.inputs["Y"]); links.new(inp.outputs["Seed"], cell.inputs["Z"])
    links.new(cell.outputs[0], noise.inputs["Vector"]); links.new(noise.outputs["Color"], split.inputs[0])
    links.new(xo.outputs[0], sample.inputs["X"]); links.new(yo.outputs[0], sample.inputs["Y"])
    links.new(sample.outputs[0], unrotate.inputs["Vector"]); links.new(inverse_angle.outputs[0], unrotate.inputs["Angle"])
    result = _uv_mix(group, inp.outputs["Vector"], restore_offset.outputs[0], inp.outputs["Factor"], prefix="Mosaic Jitter", x=1710, y=100)
    links.new(result, out.inputs["Vector Out"])
    group["fbp_mosaic_jitter_version"] = 2
    return group


def _create_slice_shift(name):
    """Figma-inspired angled band shift with stable per-slice randomness."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector")
    for socket_name, default, minimum, maximum in (
        ("Angle", 0.0, -6.283185307, 6.283185307),
        ("Bands", 18.0, 1.0, 512.0),
        ("Shift", 0.08, -2.0, 2.0),
        ("Random", 0.0, 0.0, 2.0),
        ("Seed", 0.0, -100000.0, 100000.0),
        ("Factor", 1.0, 0.0, 1.0),
    ):
        _socket(group, socket_name, "INPUT", "NodeSocketFloat", default=default, minimum=minimum, maximum=maximum)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Slice Space", -1180, 120)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    sep = _node(group, "ShaderNodeSeparateXYZ", "Slice Coordinates", -980, 120)
    band_scaled = _math(group, "MULTIPLY", "Slice Band Scale", -760, -20, sep.outputs["Y"], inp.outputs["Bands"])
    band_index = _math(group, "FLOOR", "Slice Band Index", -560, -20, band_scaled.outputs[0])
    seed_vector = _node(group, "ShaderNodeCombineXYZ", "Slice Seed Vector", -360, -120)
    noise = _node(group, "ShaderNodeTexWhiteNoise", "Slice Band Noise", -160, -120)
    try:
        noise.noise_dimensions = '3D'
    except (AttributeError, TypeError, ValueError):
        pass
    random_center = _math(group, "SUBTRACT", "Centered Slice Random", 60, -120, value_1=noise.outputs["Value"], value_2=0.5)
    random_amount = _math(group, "MULTIPLY", "Slice Random Amount", 260, -120, random_center.outputs[0], inp.outputs["Random"])
    shift_total = _math(group, "ADD", "Slice Shift Total", 460, 120, value_2=random_amount.outputs[0])
    shifted_x = _math(group, "ADD", "Shifted Slice X", 660, 180, sep.outputs["X"], shift_total.outputs[0])
    shifted = _node(group, "ShaderNodeCombineXYZ", "Shifted Slice UV", 860, 120)
    inv_angle = _math(group, "MULTIPLY", "Inverse Slice Angle", 660, -80, value_1=inp.outputs["Angle"], value_2=-1.0)
    unrotate = _node(group, "ShaderNodeVectorRotate", "Restore Slice Space", 1060, 120)
    unrotate.rotation_type = "Z_AXIS"
    unrotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)

    links.new(inp.outputs["Vector"], rotate.inputs["Vector"])
    links.new(inp.outputs["Angle"], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], sep.inputs[0])
    links.new(band_index.outputs[0], seed_vector.inputs["X"])
    links.new(inp.outputs["Seed"], seed_vector.inputs["Y"])
    links.new(seed_vector.outputs[0], noise.inputs["Vector"])
    # Neighbouring bands move in opposite directions, so Bands cuts the image
    # into visible slices even with Random at zero. Before contract 2 every
    # band moved by the same Shift, which only slid the whole image sideways.
    band_parity = _math(group, "FLOORED_MODULO", "Slice Band Parity", -360, 40, value_1=band_index.outputs[0], value_2=2.0)
    band_sign = _math(group, "MULTIPLY_ADD", "Slice Band Direction", -160, 40, band_parity.outputs[0])
    band_sign.inputs[1].default_value = -2.0
    band_sign.inputs[2].default_value = 1.0
    signed_shift = _math(group, "MULTIPLY", "Signed Slice Shift", 60, 60, inp.outputs["Shift"], band_sign.outputs[0])
    links.new(signed_shift.outputs[0], shift_total.inputs[0])
    links.new(shifted_x.outputs[0], shifted.inputs["X"])
    links.new(sep.outputs["Y"], shifted.inputs["Y"])
    links.new(sep.outputs["Z"], shifted.inputs["Z"])
    links.new(shifted.outputs[0], unrotate.inputs["Vector"])
    links.new(inv_angle.outputs[0], unrotate.inputs["Angle"])
    result = _uv_mix(group, inp.outputs["Vector"], unrotate.outputs["Vector"], inp.outputs["Factor"], prefix="Slice Shift", x=1260, y=120)
    links.new(result, out.inputs["Vector Out"])
    group["fbp_effect_contract_version"] = 2
    return group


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
        image["fbp_source_interpolation"] = "Linear"
        try:
            image.interpolation = "Linear"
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
    group["fbp_effect_contract_version"] = 3
    return group


def _blur_sample(group, inp, uv_socket, weight, label, x, y, prefix):
    """Create one premultiplied image sample used by an alpha-safe blur.

    ``weight`` can be a numeric constant or a node socket. Socket weights let
    Samples disable taps without rebuilding the material node tree.
    """
    links = group.links
    image = _node(group, "ShaderNodeTexImage", f"{prefix} {label}", x, y)
    image["fbp_matrix_source_image_node"] = True
    image["fbp_source_interpolation"] = "Linear"
    try:
        image.interpolation = "Linear"
        image.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass
    premultiply = _vector_math(group, "SCALE", f"{label} Premultiply", x + 220, y + 35, image.outputs["Color"])
    weighted_color = _vector_math(group, "SCALE", f"{label} Color Weight", x + 430, y + 35, premultiply.outputs[0])
    weighted_alpha = _math(group, "MULTIPLY", f"{label} Alpha Weight", x + 430, y - 75, image.outputs["Alpha"])
    links.new(uv_socket, image.inputs["Vector"])
    links.new(image.outputs["Alpha"], _input(premultiply, "Scale", 3))
    if isinstance(weight, (int, float)):
        _input(weighted_color, "Scale", 3).default_value = float(weight)
        weighted_alpha.inputs[1].default_value = float(weight)
    else:
        links.new(weight, _input(weighted_color, "Scale", 3))
        links.new(weight, weighted_alpha.inputs[1])
    return weighted_color.outputs[0], weighted_alpha.outputs[0]


def _blur_add_chain(group, sockets, *, vector, prefix, x, y):
    current = sockets[0]
    for index, socket in enumerate(sockets[1:], 1):
        node = (
            _vector_math(group, "ADD", f"{prefix} {index}", x + index * 150, y)
            if vector else
            _math(group, "ADD", f"{prefix} {index}", x + index * 150, y)
        )
        group.links.new(current, node.inputs[0])
        group.links.new(socket, node.inputs[1])
        current = node.outputs[0]
    return current


def _blur_dynamic_weight(group, samples_socket, index, static_weight, prefix, x, y):
    """Return a tap weight enabled only when Samples includes this tap.

    ``static_weight`` is a constant or a socket. The gate feeds the weight
    directly so the Samples tap indexer can still find and mute the tap.
    """
    enabled = _math(group, "GREATER_THAN", f"{prefix} Tap {index + 1} Enabled", x, y, value_1=samples_socket, value_2=float(index) + 0.5)
    if not isinstance(static_weight, bpy.types.NodeSocket):
        static_weight = float(static_weight)
    weighted = _math(group, "MULTIPLY", f"{prefix} Tap {index + 1} Weight", x + 170, y, value_1=enabled.outputs[0], value_2=static_weight)
    return weighted.outputs[0]


def _blur_pixel_noise(group, inp, prefix, x, y):
    """Return a 0..1 value that changes from pixel to pixel but not over time.

    Hashing the source UV keeps the pattern pinned to the image, so a still
    frame does not shimmer during playback while render samples average it.
    """
    noise = _node(group, "ShaderNodeTexWhiteNoise", f"{prefix} Pixel Noise", x, y)
    try:
        noise.noise_dimensions = "3D"
    except (AttributeError, TypeError, ValueError):
        pass
    group.links.new(inp.outputs["UV Vector"], noise.inputs["Vector"])
    return _output(noise, "Value", 0)


def _blur_pixel_angle(group, inp, prefix, x, y):
    """Return a per-pixel turn, in radians, for a spiral of blur taps."""
    noise = _blur_pixel_noise(group, inp, prefix, x, y)
    return _math(group, "MULTIPLY", f"{prefix} Pixel Turn", x + 190, y, value_1=noise, value_2=6.283185307179586).outputs[0]


def _blur_spiral_uv(group, inp, angle, radius_vector, index, distance, prefix, x, y):
    """UV of golden-angle spiral tap ``index`` at ``distance`` (0..1 or socket).

    The tap direction is turned by the per-pixel ``angle``, scaled by
    ``distance`` and by ``radius_vector`` (radius in UV units per axis).
    """
    theta = float(index) * _BLUR_GOLDEN_ANGLE
    turn = _node(group, "ShaderNodeVectorRotate", f"{prefix} Direction", x, y)
    turn.rotation_type = "Z_AXIS"
    turn.inputs["Vector"].default_value = (math.cos(theta), math.sin(theta), 0.0)
    group.links.new(angle, turn.inputs["Angle"])
    scaled = _vector_math(group, "SCALE", f"{prefix} Distance", x + 180, y, turn.outputs["Vector"])
    _feed(group, _input(scaled, "Scale", 3), distance)
    uv = _vector_math(group, "MULTIPLY_ADD", f"{prefix} UV", x + 360, y, scaled.outputs[0], radius_vector, inp.outputs["UV Vector"])
    return uv.outputs[0]


def _finish_alpha_safe_blur(group, inp, out, color_terms, alpha_terms, *, total_weight, enabled_socket, prefix):
    """Average premultiplied samples, unpremultiply safely and blend with input."""
    links = group.links
    color_sum = _blur_add_chain(group, color_terms, vector=True, prefix=f"{prefix} Color Sum", x=3800, y=350)
    alpha_sum = _blur_add_chain(group, alpha_terms, vector=False, prefix=f"{prefix} Alpha Sum", x=3800, y=-120)
    safe_total = _math(group, "MAXIMUM", f"Safe {prefix} Sample Weight", 7550, -310, value_2=0.0001)
    normalize = _math(group, "DIVIDE", f"{prefix} Sample Normalization", 7730, -310, value_1=1.0, value_2=safe_total.outputs[0])
    if isinstance(total_weight, (int, float)):
        safe_total.inputs[0].default_value = float(total_weight)
    else:
        links.new(total_weight, safe_total.inputs[0])

    color_avg = _vector_math(group, "SCALE", f"{prefix} Color Average", 7900, 350, color_sum)
    alpha_avg = _math(group, "MULTIPLY", f"{prefix} Alpha Average", 7900, -120, alpha_sum, normalize.outputs[0])
    safe_alpha = _math(group, "MAXIMUM", f"Safe {prefix} Alpha", 8090, -120, value_1=alpha_avg.outputs[0], value_2=0.0001)
    reciprocal = _math(group, "DIVIDE", f"{prefix} Unpremultiply Factor", 8270, -120, value_1=1.0, value_2=safe_alpha.outputs[0])
    unpremultiply = _vector_math(group, "SCALE", f"Unpremultiplied {prefix}", 8450, 350, color_avg.outputs[0])
    valid_alpha = _math(group, "GREATER_THAN", f"Valid {prefix} Alpha", 8450, 180, value_1=alpha_avg.outputs[0], value_2=0.0005)
    guarded_color = _mix_rgb(group, "MIX", f"Guard Transparent {prefix}", 8630, 430, fac=valid_alpha.outputs[0], color_1=inp.outputs["Color In"], color_2=unpremultiply.outputs[0])
    image_weight = _math(group, "MULTIPLY", f"{prefix} Image Weight", 8270, 40, inp.outputs["Use Image Sample"], enabled_socket)
    effect_weight = _math(group, "MULTIPLY", f"{prefix} Effect Weight", 8450, 40, image_weight.outputs[0], inp.outputs["Factor"])
    fallback_weight = _math(group, "SUBTRACT", f"{prefix} Fallback Weight", 8450, -120, value_1=1.0, value_2=effect_weight.outputs[0])
    color_mix = _mix_rgb(group, "MIX", f"{prefix} Source Mix", 8870, 300, fac=effect_weight.outputs[0], color_1=inp.outputs["Color In"], color_2=guarded_color.outputs[0])
    image_alpha = _math(group, "MULTIPLY", f"{prefix} Image Alpha", 8870, -60, alpha_avg.outputs[0], effect_weight.outputs[0])
    fallback_alpha = _math(group, "MULTIPLY", f"{prefix} Fallback Alpha", 8870, -190, inp.outputs["Alpha In"], fallback_weight.outputs[0])
    alpha_out = _math(group, "ADD", f"{prefix} Final Alpha", 9060, -120, image_alpha.outputs[0], fallback_alpha.outputs[0])

    links.new(normalize.outputs[0], _input(color_avg, "Scale", 3))
    links.new(reciprocal.outputs[0], _input(unpremultiply, "Scale", 3))
    links.new(color_mix.outputs[0], out.inputs["Color Out"])
    links.new(alpha_out.outputs[0], out.inputs["Alpha Out"])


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
        color, alpha = _blur_sample(group, inp, uv, weight, label, -170, y, "Gaussian Blur")
        color_terms.append(color); alpha_terms.append(alpha); weight_terms.append(weight)

    total_weight = _blur_add_chain(group, weight_terms, vector=False, prefix="Gaussian Weight Sum", x=3800, y=-340)
    _finish_alpha_safe_blur(group, inp, out, color_terms, alpha_terms,
        total_weight=total_weight, enabled_socket=enabled.outputs[0], prefix="Gaussian Blur")
    group["fbp_blur_contract_version"] = 3
    group["fbp_effect_contract_version"] = 3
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
        color, alpha = _blur_sample(group, inp, uv.outputs[0], weight, label, -60, y, "Directional Blur")
        color_terms.append(color); alpha_terms.append(alpha); weight_terms.append(weight)

    total_weight = _blur_add_chain(group, weight_terms, vector=False, prefix="Directional Weight Sum", x=3800, y=-340)
    _finish_alpha_safe_blur(group, inp, out, color_terms, alpha_terms,
        total_weight=total_weight, enabled_socket=enabled.outputs[0], prefix="Directional Blur")
    group["fbp_blur_contract_version"] = 3
    group["fbp_effect_contract_version"] = 3
    group["fbp_blur_kind"] = "DIRECTIONAL"
    return group

def _create_track_matte(name, *, luma=False, source_opacity=False):
    """Create an alpha-only track matte sampled from another FBP source image.

    ``source_opacity`` is enabled for Clipping Mask so the sampled alpha follows
    the visible opacity of the base layer rather than only the raw file alpha.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "UV Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Use Mask Sample", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Use Source Transform", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    if source_opacity:
        _socket(group, "Use Camera Projection", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
        _socket(group, "Camera Perspective", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
        # Camera-local point -> source-plane-local point matrix.  Passing the
        # actual affine transform is more robust than reconstructing a 2D
        # homography from four corners, especially with parent scale, camera
        # animation and planes placed at different depths.
        for row in range(3):
            for column in range(4):
                default = 1.0 if row == column else 0.0
                _socket(group, f"Camera To Source M{row}{column}", "INPUT", "NodeSocketFloat", default=default)
        _socket(group, "Source Opacity", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
        # Plane-to-plane clipping should follow the source layer as artists see
        # it, not only the raw file alpha.  Keep this lightweight by mirroring
        # the most common alpha/UV-changing source effects inside the clipping
        # sampler.  Chroma Key updates the sampled alpha; Pixelate updates the
        # matte UV before the source is sampled.
        _socket(group, "Use Source Pixelate", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
        _socket(group, "Source Pixels X", "INPUT", "NodeSocketFloat", default=64.0, minimum=1.0, maximum=8192.0)
        _socket(group, "Source Pixels Y", "INPUT", "NodeSocketFloat", default=36.0, minimum=1.0, maximum=8192.0)
        _socket(group, "Source Pixel Rotation", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283185307, maximum=6.283185307)
        _socket(group, "Source Pixel Offset X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
        _socket(group, "Source Pixel Offset Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
        _socket(group, "Use Source Chroma Key", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
        _socket(group, "Source Key Color", "INPUT", "NodeSocketColor", default=(0.0, 1.0, 0.0, 1.0))
        _socket(group, "Source Key Tolerance", "INPUT", "NodeSocketFloat", default=0.20, minimum=0.0, maximum=1.732)
        _socket(group, "Source Key Softness", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=1.0)
        _socket(group, "Source Key Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Source Min X", "INPUT", "NodeSocketFloat", default=-1.0)
    _socket(group, "Source Max X", "INPUT", "NodeSocketFloat", default=1.0)
    _socket(group, "Source Min Y", "INPUT", "NodeSocketFloat", default=-1.0)
    _socket(group, "Source Max Y", "INPUT", "NodeSocketFloat", default=1.0)
    _socket(group, "Source UV Min X", "INPUT", "NodeSocketFloat", default=0.0)
    _socket(group, "Source UV Max X", "INPUT", "NodeSocketFloat", default=1.0)
    _socket(group, "Source UV Min Y", "INPUT", "NodeSocketFloat", default=0.0)
    _socket(group, "Source UV Max Y", "INPUT", "NodeSocketFloat", default=1.0)
    _socket(group, "UV Offset X", "INPUT", "NodeSocketFloat", default=0.0)
    _socket(group, "UV Offset Y", "INPUT", "NodeSocketFloat", default=0.0)
    _socket(group, "UV Scale X", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "UV Scale Y", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.001, maximum=1000.0)
    _socket(group, "UV Rotation", "INPUT", "NodeSocketFloat", default=0.0)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Preview", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    if luma:
        _socket(group, "Threshold", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
        _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.15, minimum=0.0, maximum=1.0)
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    _socket(group, "Mask Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    source_coords = _node(group, "ShaderNodeTexCoord", "Matte Source Coordinates", -1500, 480)
    source_coords["fbp_mask_source_coord_node"] = True
    separate = _node(group, "ShaderNodeSeparateXYZ", "Separate Source Coordinates", -1280, 480)
    map_x = _node(group, "ShaderNodeMapRange", "Map Source X", -1040, 520)
    map_y = _node(group, "ShaderNodeMapRange", "Map Source Y", -1040, 280)
    for mapper in (map_x, map_y):
        mapper.interpolation_type = "LINEAR"
        mapper.clamp = False
        mapper.inputs["To Min"].default_value = 0.0
        mapper.inputs["To Max"].default_value = 1.0
    combine = _node(group, "ShaderNodeCombineXYZ", "Source Transform UV", -780, 430)
    uv_mix = _mix_rgb(group, "MIX", "Matte Coordinate Mode", -540, 300, fac=inp.outputs["Use Source Transform"], color_1=inp.outputs["UV Vector"], color_2=combine.outputs[0])
    try:
        uv_mix.use_clamp = False
    except AttributeError:
        pass

    image = _node(group, "ShaderNodeTexImage", "Matte Source Image", -300, 180)
    image["fbp_mask_source_image_node"] = True
    try:
        image.interpolation = "Linear"
        image.extension = "CLIP"
    except (AttributeError, TypeError, ValueError):
        pass

    links.new(source_coords.outputs["Object"], separate.inputs[0])
    links.new(separate.outputs["X"], map_x.inputs["Value"])
    links.new(inp.outputs["Source Min X"], map_x.inputs["From Min"])
    links.new(inp.outputs["Source Max X"], map_x.inputs["From Max"])
    links.new(inp.outputs["Source UV Min X"], map_x.inputs["To Min"])
    links.new(inp.outputs["Source UV Max X"], map_x.inputs["To Max"])
    links.new(separate.outputs["Y"], map_y.inputs["Value"])
    links.new(inp.outputs["Source Min Y"], map_y.inputs["From Min"])
    links.new(inp.outputs["Source Max Y"], map_y.inputs["From Max"])
    links.new(inp.outputs["Source UV Min Y"], map_y.inputs["To Min"])
    links.new(inp.outputs["Source UV Max Y"], map_y.inputs["To Max"])
    links.new(map_x.outputs["Result"], combine.inputs["X"])
    links.new(map_y.outputs["Result"], combine.inputs["Y"])

    coordinate_output = uv_mix.outputs[0]
    if source_opacity:
        # Convert the shaded point to camera-local space, intersect the camera
        # ray with the real source plane, then transform that hit point into the
        # source plane's local XY coordinates.  This avoids the visible offset
        # caused by fitting a corner homography and remains exact with parented,
        # scaled or depth-separated planes.
        camera_coords = _node(group, "ShaderNodeTexCoord", "Clipping Camera Coordinates", -1580, -80)
        camera_coords["fbp_mask_camera_coord_node"] = True
        camera_sep = _node(group, "ShaderNodeSeparateXYZ", "Separate Camera Coordinates", -1380, -80)
        links.new(camera_coords.outputs["Object"], camera_sep.inputs[0])

        def _sum_three_terms(prefix, row, x, y):
            terms = []
            for column, socket in enumerate((camera_sep.outputs["X"], camera_sep.outputs["Y"], camera_sep.outputs["Z"])):
                term = _math(group, "MULTIPLY", f"{prefix} M{row}{column}", x, y - column * 70, socket, inp.outputs[f"Camera To Source M{row}{column}"])
                terms.append(term.outputs[0])
            first = _math(group, "ADD", f"{prefix} First Sum", x + 190, y - 35, terms[0], terms[1])
            total = _math(group, "ADD", f"{prefix} Total", x + 370, y - 55, first.outputs[0], terms[2])
            return total.outputs[0]

        # Perspective: P = t * camera_point, where source-local Z(P) = 0.
        perspective_denominator = _sum_three_terms("Perspective Plane Denominator", 2, -1160, -330)
        perspective_numerator = _math(group, "MULTIPLY", "Perspective Plane Numerator", -780, -370, value_1=inp.outputs["Camera To Source M23"], value_2=-1.0)
        perspective_t = _math(group, "DIVIDE", "Perspective Ray Distance", -600, -320, perspective_numerator.outputs[0], perspective_denominator)
        perspective_point = _node(group, "ShaderNodeVectorMath", "Perspective Source Plane Hit", -390, -280)
        perspective_point.operation = "SCALE"
        links.new(camera_coords.outputs["Object"], perspective_point.inputs[0])
        links.new(perspective_t.outputs[0], perspective_point.inputs["Scale"])

        # Orthographic: X/Y stay constant along the camera ray; solve only Z.
        ortho_x_term = _math(group, "MULTIPLY", "Ortho Plane X", -1160, -610, camera_sep.outputs["X"], inp.outputs["Camera To Source M20"])
        ortho_y_term = _math(group, "MULTIPLY", "Ortho Plane Y", -1160, -680, camera_sep.outputs["Y"], inp.outputs["Camera To Source M21"])
        ortho_xy = _math(group, "ADD", "Ortho Plane XY", -970, -640, ortho_x_term.outputs[0], ortho_y_term.outputs[0])
        ortho_offset = _math(group, "ADD", "Ortho Plane With Offset", -790, -640, ortho_xy.outputs[0], inp.outputs["Camera To Source M23"])
        ortho_negated = _math(group, "MULTIPLY", "Ortho Plane Negated", -610, -640, value_1=ortho_offset.outputs[0], value_2=-1.0)
        ortho_z = _math(group, "DIVIDE", "Orthographic Source Plane Z", -430, -640, ortho_negated.outputs[0], inp.outputs["Camera To Source M22"])
        ortho_point = _node(group, "ShaderNodeCombineXYZ", "Orthographic Source Plane Hit", -210, -610)
        links.new(camera_sep.outputs["X"], ortho_point.inputs["X"]); links.new(camera_sep.outputs["Y"], ortho_point.inputs["Y"]); links.new(ortho_z.outputs[0], ortho_point.inputs["Z"])

        ray_mode = _mix_rgb(group, "MIX", "Camera Ray Type", 0, -330, fac=inp.outputs["Camera Perspective"], color_1=ortho_point.outputs[0], color_2=perspective_point.outputs[0])
        try:
            ray_mode.use_clamp = False
        except AttributeError:
            pass
        hit_sep = _node(group, "ShaderNodeSeparateXYZ", "Separate Source Plane Hit", 190, -330)
        links.new(ray_mode.outputs[0], hit_sep.inputs[0])

        def _source_local_component(prefix, row, y):
            terms = []
            for column, socket in enumerate((hit_sep.outputs["X"], hit_sep.outputs["Y"], hit_sep.outputs["Z"])):
                term = _math(group, "MULTIPLY", f"{prefix} M{row}{column}", 390, y - column * 70, socket, inp.outputs[f"Camera To Source M{row}{column}"])
                terms.append(term.outputs[0])
            first = _math(group, "ADD", f"{prefix} First Sum", 580, y - 35, terms[0], terms[1])
            total = _math(group, "ADD", f"{prefix} Linear Sum", 760, y - 55, first.outputs[0], terms[2])
            translated = _math(group, "ADD", f"{prefix} With Translation", 940, y - 55, total.outputs[0], inp.outputs[f"Camera To Source M{row}3"])
            return translated.outputs[0]

        source_local_x = _source_local_component("Source Local X", 0, -180)
        source_local_y = _source_local_component("Source Local Y", 1, -500)
        camera_map_x = _node(group, "ShaderNodeMapRange", "Map Camera Source X", 1140, -210)
        camera_map_y = _node(group, "ShaderNodeMapRange", "Map Camera Source Y", 1140, -480)
        for mapper in (camera_map_x, camera_map_y):
            mapper.interpolation_type = "LINEAR"
            mapper.clamp = False
        links.new(source_local_x, camera_map_x.inputs["Value"]); links.new(inp.outputs["Source Min X"], camera_map_x.inputs["From Min"]); links.new(inp.outputs["Source Max X"], camera_map_x.inputs["From Max"]); links.new(inp.outputs["Source UV Min X"], camera_map_x.inputs["To Min"]); links.new(inp.outputs["Source UV Max X"], camera_map_x.inputs["To Max"])
        links.new(source_local_y, camera_map_y.inputs["Value"]); links.new(inp.outputs["Source Min Y"], camera_map_y.inputs["From Min"]); links.new(inp.outputs["Source Max Y"], camera_map_y.inputs["From Max"]); links.new(inp.outputs["Source UV Min Y"], camera_map_y.inputs["To Min"]); links.new(inp.outputs["Source UV Max Y"], camera_map_y.inputs["To Max"])
        camera_uv = _node(group, "ShaderNodeCombineXYZ", "Camera Projected UV", 1370, -330)
        links.new(camera_map_x.outputs["Result"], camera_uv.inputs["X"]); links.new(camera_map_y.outputs["Result"], camera_uv.inputs["Y"])

        camera_mix = _mix_rgb(group, "MIX", "Clipping Projection Mode", 1550, 180, fac=inp.outputs["Use Camera Projection"], color_1=uv_mix.outputs[0], color_2=camera_uv.outputs[0])
        try:
            camera_mix.use_clamp = False
        except AttributeError:
            pass
        coordinate_output = camera_mix.outputs[0]

    uv_sep = _node(group, "ShaderNodeSeparateXYZ", "Separate Matte UV", -340, 500)
    center_x = _math(group, "SUBTRACT", "Center Matte X", -140, 560, value_1=uv_sep.outputs["X"], value_2=0.5)
    center_y = _math(group, "SUBTRACT", "Center Matte Y", -140, 440, value_1=uv_sep.outputs["Y"], value_2=0.5)
    safe_scale_x = _math(group, "MAXIMUM", "Safe Matte Scale X", -340, 700, value_1=inp.outputs["UV Scale X"], value_2=0.001)
    safe_scale_y = _math(group, "MAXIMUM", "Safe Matte Scale Y", -340, 620, value_1=inp.outputs["UV Scale Y"], value_2=0.001)
    scaled_x = _math(group, "DIVIDE", "Scale Matte X", 40, 560, center_x.outputs[0], safe_scale_x.outputs[0])
    scaled_y = _math(group, "DIVIDE", "Scale Matte Y", 40, 440, center_y.outputs[0], safe_scale_y.outputs[0])
    cosine = _math(group, "COSINE", "Matte Rotation Cos", 40, 760, inp.outputs["UV Rotation"])
    sine = _math(group, "SINE", "Matte Rotation Sin", 40, 680, inp.outputs["UV Rotation"])
    x_cos = _math(group, "MULTIPLY", "Matte X Cos", 220, 600, scaled_x.outputs[0], cosine.outputs[0])
    y_sin = _math(group, "MULTIPLY", "Matte Y Sin", 220, 520, scaled_y.outputs[0], sine.outputs[0])
    rot_x = _math(group, "SUBTRACT", "Rotated Matte X", 400, 570, x_cos.outputs[0], y_sin.outputs[0])
    x_sin = _math(group, "MULTIPLY", "Matte X Sin", 220, 420, scaled_x.outputs[0], sine.outputs[0])
    y_cos = _math(group, "MULTIPLY", "Matte Y Cos", 220, 340, scaled_y.outputs[0], cosine.outputs[0])
    rot_y = _math(group, "ADD", "Rotated Matte Y", 400, 390, x_sin.outputs[0], y_cos.outputs[0])
    uncenter_x = _math(group, "ADD", "Uncenter Matte X", 580, 570, value_1=rot_x.outputs[0], value_2=0.5)
    uncenter_y = _math(group, "ADD", "Uncenter Matte Y", 580, 390, value_1=rot_y.outputs[0], value_2=0.5)
    offset_x = _math(group, "SUBTRACT", "Offset Matte X", 760, 570, uncenter_x.outputs[0], inp.outputs["UV Offset X"])
    offset_y = _math(group, "SUBTRACT", "Offset Matte Y", 760, 390, uncenter_y.outputs[0], inp.outputs["UV Offset Y"])
    uv_final = _node(group, "ShaderNodeCombineXYZ", "Transformed Matte UV", 940, 500)

    links.new(coordinate_output, uv_sep.inputs[0])
    links.new(offset_x.outputs[0], uv_final.inputs["X"])
    links.new(offset_y.outputs[0], uv_final.inputs["Y"])

    matte_uv = uv_final.outputs[0]
    if source_opacity:
        # Mirror the source layer Pixelate UV stage in the matte sampler.  This
        # makes clipping follow a pixelated source silhouette instead of the
        # unpixelated original alpha.
        px_offset = _node(group, "ShaderNodeCombineXYZ", "Source Pixel Offset", 1040, 770)
        px_shifted = _vector_math(group, "ADD", "Source Pixel Offset UV", 1210, 650, uv_final.outputs[0], px_offset.outputs[0])
        px_rotate = _node(group, "ShaderNodeVectorRotate", "Source Pixel Rotate", 1390, 650)
        px_rotate.rotation_type = "Z_AXIS"
        px_rotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
        px_sep = _node(group, "ShaderNodeSeparateXYZ", "Source Pixel Separate", 1570, 650)
        px_x_mul = _math(group, "MULTIPLY", "Source Pixel X Cells", 1750, 760, px_sep.outputs["X"], inp.outputs["Source Pixels X"])
        px_x_floor = _math(group, "FLOOR", "Source Pixel X Floor", 1930, 760, px_x_mul.outputs[0])
        px_x_half = _math(group, "ADD", "Source Pixel X Center", 2110, 760, value_1=px_x_floor.outputs[0], value_2=0.5)
        px_x_div = _math(group, "DIVIDE", "Source Pixel X Normalize", 2290, 760, px_x_half.outputs[0], inp.outputs["Source Pixels X"])
        px_y_mul = _math(group, "MULTIPLY", "Source Pixel Y Cells", 1750, 520, px_sep.outputs["Y"], inp.outputs["Source Pixels Y"])
        px_y_floor = _math(group, "FLOOR", "Source Pixel Y Floor", 1930, 520, px_y_mul.outputs[0])
        px_y_half = _math(group, "ADD", "Source Pixel Y Center", 2110, 520, value_1=px_y_floor.outputs[0], value_2=0.5)
        px_y_div = _math(group, "DIVIDE", "Source Pixel Y Normalize", 2290, 520, px_y_half.outputs[0], inp.outputs["Source Pixels Y"])
        px_combine = _node(group, "ShaderNodeCombineXYZ", "Source Pixel UV", 2470, 650)
        px_inverse = _math(group, "MULTIPLY", "Source Pixel Inverse Rotation", 2290, 400, value_1=inp.outputs["Source Pixel Rotation"], value_2=-1.0)
        px_unrotate = _node(group, "ShaderNodeVectorRotate", "Source Pixel Restore", 2650, 650)
        px_unrotate.rotation_type = "Z_AXIS"
        px_unrotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
        px_restore = _vector_math(group, "SUBTRACT", "Source Pixel Restore Offset", 2830, 650, px_unrotate.outputs["Vector"], px_offset.outputs[0])
        links.new(inp.outputs["Source Pixel Offset X"], px_offset.inputs["X"])
        links.new(inp.outputs["Source Pixel Offset Y"], px_offset.inputs["Y"])
        links.new(px_shifted.outputs[0], px_rotate.inputs["Vector"]); links.new(inp.outputs["Source Pixel Rotation"], px_rotate.inputs["Angle"])
        links.new(px_rotate.outputs["Vector"], px_sep.inputs[0])
        links.new(px_x_div.outputs[0], px_combine.inputs["X"]); links.new(px_y_div.outputs[0], px_combine.inputs["Y"]); links.new(px_sep.outputs["Z"], px_combine.inputs["Z"])
        links.new(px_combine.outputs[0], px_unrotate.inputs["Vector"]); links.new(px_inverse.outputs[0], px_unrotate.inputs["Angle"])
        matte_uv = _uv_mix(group, uv_final.outputs[0], px_restore.outputs[0], inp.outputs["Use Source Pixelate"], prefix="Source Pixelate Matte", x=3020, y=650)

    links.new(matte_uv, image.inputs["Vector"])

    if luma:
        bw = _node(group, "ShaderNodeRGBToBW", "Matte Luminance", -760, 260)
        luma_alpha = _math(group, "MULTIPLY", "Luminance Alpha", -580, 210, bw.outputs[0], image.outputs["Alpha"])
        links.new(image.outputs["Color"], bw.inputs[0])
        raw_source = luma_alpha.outputs[0]
    else:
        raw_source = image.outputs["Alpha"]

    if source_opacity:
        # Mirror Chroma Key's alpha stage from the source layer so clipping uses
        # keyed transparency immediately, without requiring a baked proxy.
        ck_distance = _vector_math(group, "DISTANCE", "Source Chroma Distance", -1040, -430, image.outputs["Color"], inp.outputs["Source Key Color"])
        ck_low = _math(group, "SUBTRACT", "Source Chroma Lower", -860, -560, inp.outputs["Source Key Tolerance"], inp.outputs["Source Key Softness"])
        ck_high = _math(group, "ADD", "Source Chroma Upper", -860, -660, inp.outputs["Source Key Tolerance"], inp.outputs["Source Key Softness"])
        ck_range = _node(group, "ShaderNodeMapRange", "Source Chroma Softness", -660, -500)
        ck_range.interpolation_type = "SMOOTHERSTEP"
        ck_range.inputs["To Min"].default_value = 0.0
        ck_range.inputs["To Max"].default_value = 1.0
        ck_inverse = _math(group, "SUBTRACT", "Source Chroma Inverse", -460, -610, value_1=1.0, value_2=ck_range.outputs["Result"])
        ck_normal_weight = _math(group, "SUBTRACT", "Source Chroma Normal Weight", -460, -450, value_1=1.0, value_2=inp.outputs["Source Key Invert"])
        ck_normal = _math(group, "MULTIPLY", "Source Chroma Normal", -260, -450, ck_range.outputs["Result"], ck_normal_weight.outputs[0])
        ck_inverted = _math(group, "MULTIPLY", "Source Chroma Inverted", -260, -610, ck_inverse.outputs[0], inp.outputs["Source Key Invert"])
        ck_mask = _math(group, "ADD", "Source Chroma Mask", -60, -520, ck_normal.outputs[0], ck_inverted.outputs[0])
        ck_keyed = _math(group, "MULTIPLY", "Source Chroma Keyed Alpha", 140, -520, raw_source, ck_mask.outputs[0])
        ck_delta = _math(group, "SUBTRACT", "Source Chroma Alpha Delta", 340, -520, ck_keyed.outputs[0], raw_source)
        ck_scaled = _math(group, "MULTIPLY", "Source Chroma Alpha Scale", 540, -520, ck_delta.outputs[0], inp.outputs["Use Source Chroma Key"])
        ck_mixed = _math(group, "ADD", "Source Chroma Alpha Result", 740, -520, raw_source, ck_scaled.outputs[0])
        links.new(_output(ck_distance, "Value", 1), ck_range.inputs["Value"])
        links.new(ck_low.outputs[0], ck_range.inputs["From Min"]); links.new(ck_high.outputs[0], ck_range.inputs["From Max"])
        raw_source = ck_mixed.outputs[0]

        visible_source = _math(group, "MULTIPLY", "Visible Source Alpha", -390, 40, raw_source, inp.outputs["Source Opacity"])
        raw_source = visible_source.outputs[0]

    if luma:
        low = _math(group, "SUBTRACT", "Luma Lower Bound", -580, 20, inp.outputs["Threshold"])
        safe_softness = _math(group, "MAXIMUM", "Safe Luma Softness", -760, -100, value_1=inp.outputs["Softness"], value_2=0.0001)
        high = _math(group, "ADD", "Luma Upper Bound", -400, 20, inp.outputs["Threshold"], safe_softness.outputs[0])
        ramp = _node(group, "ShaderNodeMapRange", "Luma Matte Transition", -190, 170)
        ramp.interpolation_type = "SMOOTHERSTEP"
        ramp.clamp = True
        ramp.inputs["To Min"].default_value = 0.0
        ramp.inputs["To Max"].default_value = 1.0
        links.new(safe_softness.outputs[0], low.inputs[1])
        links.new(raw_source, ramp.inputs["Value"])
        links.new(low.outputs[0], ramp.inputs["From Min"])
        links.new(high.outputs[0], ramp.inputs["From Max"])
        matte = ramp.outputs["Result"]
    else:
        matte = raw_source

    inverse = _math(group, "SUBTRACT", "Inverted Matte", 30, 40, value_1=1.0, value_2=matte)
    normal_weight = _math(group, "SUBTRACT", "Normal Matte Weight", 30, 190, value_1=1.0, value_2=inp.outputs["Invert"])
    normal_part = _math(group, "MULTIPLY", "Normal Matte", 210, 190, matte, normal_weight.outputs[0])
    inverse_part = _math(group, "MULTIPLY", "Inverse Matte", 210, 40, inverse.outputs[0], inp.outputs["Invert"])
    selected = _math(group, "ADD", "Selected Matte", 390, 120, normal_part.outputs[0], inverse_part.outputs[0])
    sampled = _math(group, "MULTIPLY", "Sampled Matte", 570, 120, selected.outputs[0], inp.outputs["Use Mask Sample"])
    missing = _math(group, "SUBTRACT", "Missing Source Pass Through", 570, -30, value_1=1.0, value_2=inp.outputs["Use Mask Sample"])
    available = _math(group, "ADD", "Available Matte", 750, 70, sampled.outputs[0], missing.outputs[0])
    factor_part = _math(group, "MULTIPLY", "Matte Factor", 930, 100, available.outputs[0], inp.outputs["Factor"])
    original_part = _math(group, "SUBTRACT", "Original Alpha Weight", 930, -50, value_1=1.0, value_2=inp.outputs["Factor"])
    effective = _math(group, "ADD", "Effective Matte", 1110, 40, factor_part.outputs[0], original_part.outputs[0])
    result = _math(group, "MULTIPLY", "Track Matte Alpha", 1290, 40, inp.outputs["Alpha In"], effective.outputs[0])


    # Diagnostic alpha previews. FINAL preserves the normal result, MATTE
    # exposes the effective post-invert/post-factor mask, and SOURCE shows the
    # unprocessed sampled alpha/luminance. Missing sources remain black in the
    # SOURCE preview instead of leaking the Image Texture fallback value.
    source_available = _math(group, "MULTIPLY", "Available Source Preview", 1110, -150, raw_source, inp.outputs["Use Mask Sample"])
    debug_matte = _math(group, "GREATER_THAN", "Preview Matte Mode", 1290, -160, value_1=inp.outputs["Debug Preview"], value_2=0.5)
    debug_source = _math(group, "GREATER_THAN", "Preview Source Mode", 1290, -250, value_1=inp.outputs["Debug Preview"], value_2=1.5)
    final_weight = _math(group, "SUBTRACT", "Final Preview Weight", 1470, 40, value_1=1.0, value_2=debug_matte.outputs[0])
    final_part = _math(group, "MULTIPLY", "Final Preview", 1650, 80, result.outputs[0], final_weight.outputs[0])
    matte_part = _math(group, "MULTIPLY", "Matte Preview", 1650, -20, effective.outputs[0], debug_matte.outputs[0])
    final_or_matte = _math(group, "ADD", "Final or Matte Preview", 1830, 30, final_part.outputs[0], matte_part.outputs[0])
    source_weight = _math(group, "SUBTRACT", "Non Source Preview Weight", 1830, -120, value_1=1.0, value_2=debug_source.outputs[0])
    normal_preview = _math(group, "MULTIPLY", "Normal Preview Output", 2010, 30, final_or_matte.outputs[0], source_weight.outputs[0])
    source_preview = _math(group, "MULTIPLY", "Source Preview Output", 2010, -100, source_available.outputs[0], debug_source.outputs[0])
    preview_output = _math(group, "ADD", "Track Matte Preview Output", 2190, 0, normal_preview.outputs[0], source_preview.outputs[0])

    links.new(preview_output.outputs[0], out.inputs["Alpha Out"])
    links.new(effective.outputs[0], out.inputs["Mask Out"])
    group["fbp_track_matte_contract_version"] = 10
    return group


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


def _finish_generated_mask(group, inp, out, raw_mask, *, prefix, x=780, y=160, availability=None):
    """Finish a scalar 0..1 mask with invert, factor, alpha and debug output."""
    links = group.links
    inverse = _math(group, "SUBTRACT", f"{prefix} Inverted", x, y - 130, value_1=1.0, value_2=raw_mask)
    normal_weight = _math(group, "SUBTRACT", f"{prefix} Normal Weight", x, y + 110, value_1=1.0, value_2=inp.outputs["Invert"])
    normal = _math(group, "MULTIPLY", f"{prefix} Normal", x + 180, y + 110, raw_mask, normal_weight.outputs[0])
    inverted = _math(group, "MULTIPLY", f"{prefix} Inverse", x + 180, y - 130, inverse.outputs[0], inp.outputs["Invert"])
    selected = _math(group, "ADD", f"{prefix} Selected", x + 360, y, normal.outputs[0], inverted.outputs[0])

    available_mask = selected.outputs[0]
    if availability is not None:
        sampled = _math(group, "MULTIPLY", f"{prefix} Available Sample", x + 540, y + 70, selected.outputs[0], availability)
        missing = _math(group, "SUBTRACT", f"{prefix} Missing Pass Through", x + 540, y - 80, value_1=1.0, value_2=availability)
        available = _math(group, "ADD", f"{prefix} Availability", x + 720, y, sampled.outputs[0], missing.outputs[0])
        available_mask = available.outputs[0]
        factor_x = x + 900
    else:
        factor_x = x + 540

    factor_part = _math(group, "MULTIPLY", f"{prefix} Factor", factor_x, y + 70, available_mask, inp.outputs["Factor"])
    original_part = _math(group, "SUBTRACT", f"{prefix} Original Weight", factor_x, y - 80, value_1=1.0, value_2=inp.outputs["Factor"])
    effective = _math(group, "ADD", f"{prefix} Effective", factor_x + 180, y, factor_part.outputs[0], original_part.outputs[0])
    result = _math(group, "MULTIPLY", f"{prefix} Alpha", factor_x + 360, y, inp.outputs["Alpha In"], effective.outputs[0])

    debug = _mix_rgb(group, "MIX", f"{prefix} Debug Preview", factor_x + 540, y, fac=inp.outputs["Debug Preview"], color_1=result.outputs[0], color_2=effective.outputs[0])
    links.new(debug.outputs[0], out.inputs["Alpha Out"])
    links.new(effective.outputs[0], out.inputs["Mask Out"])
    return group


def _create_color_mask(name):
    """Create the Color Key mask: an image-sampled color-range matte.

    Besides the matte it carries a color pass-through. When the key targets the
    whole layer, the color stage routes its final color through ``Color In``;
    Despill greys the pixels close to the key color (the old Chroma Key
    behavior) so green or blue fringes do not survive along soft edges.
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
    inp, out = _group_io(group)
    links = group.links

    image = _node(group, "ShaderNodeTexImage", "Color Mask Source", -760, 170)
    image["fbp_matrix_source_image_node"] = True
    image["fbp_source_interpolation"] = "Linear"
    try:
        image.interpolation = "Linear"
        image.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass
    distance = _vector_math(group, "DISTANCE", "Color Distance", -500, 160, image.outputs["Color"], inp.outputs["Target Color"])
    safe_softness = _math(group, "MAXIMUM", "Safe Color Softness", -500, -80, value_1=inp.outputs["Softness"], value_2=0.00001)
    upper = _math(group, "ADD", "Color Mask Outer Range", -280, -40, inp.outputs["Tolerance"], safe_softness.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", "Color Range Mask", -40, 150)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["To Min"].default_value = 1.0
    ramp.inputs["To Max"].default_value = 0.0

    links.new(inp.outputs["UV Vector"], image.inputs["Vector"])
    links.new(distance.outputs["Value"], ramp.inputs["Value"])
    links.new(inp.outputs["Tolerance"], ramp.inputs["From Min"])
    links.new(upper.outputs[0], ramp.inputs["From Max"])

    # Transparent PNG pixels often store black RGB. Without this alpha gate a
    # black Color Mask selects the entire transparent rectangle around artwork.
    # Keep the generated mask constrained to visible source pixels.
    source_alpha = _math(group, "MULTIPLY", "Color Mask Source Alpha", 150, -170, ramp.outputs["Result"], image.outputs["Alpha"])
    group["fbp_generated_mask_contract_version"] = 3
    _finish_generated_mask(
        group, inp, out, source_alpha.outputs[0], prefix="Color Mask",
        x=330, y=130, availability=inp.outputs["Use Image Sample"],
    )

    # Despill: grey the incoming color where the source is close to the key.
    # The amount follows the un-inverted key, so Invert never moves the spill.
    spill = _math(group, "MULTIPLY", "Color Key Spill Zone", 150, 520, source_alpha.outputs[0], inp.outputs["Use Image Sample"])
    spill_factor = _math(group, "MULTIPLY", "Color Key Spill Factor", 330, 520, spill.outputs[0], inp.outputs["Factor"])
    spill_amount = _math(group, "MULTIPLY", "Color Key Despill Amount", 510, 520, spill_factor.outputs[0], inp.outputs["Despill"])
    grey = _node(group, "ShaderNodeRGBToBW", "Color Key Despill Grey", 510, 700)
    despill = _mix_rgb(group, "MIX", "Color Key Despill", 720, 620, fac=spill_amount.outputs[0], color_1=inp.outputs["Color In"], color_2=grey.outputs[0])
    links.new(inp.outputs["Color In"], grey.inputs[0])
    links.new(despill.outputs[0], out.inputs["Color Out"])

    # Debug Preview 2 (Distance) shows the normalized color distance as alpha;
    # 0 and 1 keep the Final/Matte behavior shared by every generated mask.
    final_alpha = out.inputs["Alpha Out"].links[0].from_socket
    show_distance = _math(group, "GREATER_THAN", "Color Key Distance Preview Active", 1500, 340, value_1=inp.outputs["Debug Preview"], value_2=1.5)
    distance_norm = _math(group, "MULTIPLY", "Color Key Normalized Distance", 1500, 480, value_1=distance.outputs["Value"], value_2=0.577350269)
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


def _configure_effect_color_ramp(node, role, elements):
    """Configure and tag a native Color Ramp exposed by the Effects panel."""
    node["fbp_effect_color_ramp"] = True
    node["fbp_effect_ramp_role"] = str(role or "")
    ramp = node.color_ramp
    while len(ramp.elements) > 2:
        ramp.elements.remove(ramp.elements[-1])
    for index, (position, color) in enumerate(elements[:2]):
        element = ramp.elements[index]
        element.position = float(position)
        element.color = tuple(color)
    for position, color in elements[2:]:
        element = ramp.elements.new(float(position))
        element.color = tuple(color)
    try:
        ramp.interpolation = "LINEAR"
        ramp.color_mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    return node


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


def _perceptual_color_distance(group, color_socket, target_socket, *, distance_name, saturation_weight=0.35, value_weight=0.15):
    """Return an HSV color distance that follows hue for saturated targets.

    Hue dominates for colorful targets, so shading changes inside one hue
    still match; grey targets fall back to saturation and value. Color
    Isolate and Replace Color share it so their Tolerance feels the same;
    Replace Color lowers the value weight so shadows of the picked color
    stay selected.
    """
    links = group.links
    source_hsv = _node(group, "ShaderNodeSeparateColor", "Source HSV", -1120, 250)
    target_hsv = _node(group, "ShaderNodeSeparateColor", "Target HSV", -1120, 20)
    try:
        source_hsv.mode = target_hsv.mode = "HSV"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(color_socket, source_hsv.inputs[0])
    links.new(target_socket, target_hsv.inputs[0])

    hue_sub = _math(group, "SUBTRACT", "Hue Difference", -900, 330, source_hsv.outputs[0], target_hsv.outputs[0])
    hue_abs = _math(group, "ABSOLUTE", "Absolute Hue Difference", -720, 330, hue_sub.outputs[0])
    hue_wrap = _math(group, "SUBTRACT", "Wrapped Hue Difference", -540, 250, value_1=1.0, value_2=hue_abs.outputs[0])
    hue_min = _math(group, "MINIMUM", "Shortest Hue Distance", -360, 330, hue_abs.outputs[0], hue_wrap.outputs[0])
    hue_norm = _math(group, "MULTIPLY", "Normalized Hue Distance", -180, 330, value_1=hue_min.outputs[0], value_2=2.0)

    sat_sub = _math(group, "SUBTRACT", "Saturation Difference", -900, 120, source_hsv.outputs[1], target_hsv.outputs[1])
    sat_abs = _math(group, "ABSOLUTE", "Absolute Saturation Difference", -720, 120, sat_sub.outputs[0])
    sat_weight = _math(group, "MULTIPLY", "Weighted Saturation Difference", -540, 120, value_1=sat_abs.outputs[0], value_2=saturation_weight)
    value_sub = _math(group, "SUBTRACT", "Value Difference", -900, -40, source_hsv.outputs[2], target_hsv.outputs[2])
    value_abs = _math(group, "ABSOLUTE", "Absolute Value Difference", -720, -40, value_sub.outputs[0])
    value_weight = _math(group, "MULTIPLY", "Weighted Value Difference", -540, -40, value_1=value_abs.outputs[0], value_2=value_weight)

    chroma_sum = _math(group, "ADD", "Hue and Saturation Distance", 0, 250, hue_norm.outputs[0], sat_weight.outputs[0])
    chroma_metric = _math(group, "ADD", "Perceptual Chroma Distance", 180, 250, chroma_sum.outputs[0], value_weight.outputs[0])
    gray_sat = _math(group, "MULTIPLY", "Gray Saturation Distance", -360, -80, value_1=sat_abs.outputs[0], value_2=0.5)
    gray_val = _math(group, "MULTIPLY", "Gray Value Distance", -360, -180, value_1=value_abs.outputs[0], value_2=0.5)
    gray_metric = _math(group, "ADD", "Neutral Color Distance", -180, -120, gray_sat.outputs[0], gray_val.outputs[0])

    saturation_gate = _node(group, "ShaderNodeMapRange", "Target Saturation Gate", 0, -80)
    saturation_gate.clamp = True
    saturation_gate.interpolation_type = "SMOOTHERSTEP"
    saturation_gate.inputs["From Min"].default_value = 0.05
    saturation_gate.inputs["From Max"].default_value = 0.25
    saturation_gate.inputs["To Min"].default_value = 0.0
    saturation_gate.inputs["To Max"].default_value = 1.0
    inverse_gate = _math(group, "SUBTRACT", "Neutral Target Weight", 180, -80, value_1=1.0, value_2=saturation_gate.outputs["Result"])
    chroma_scaled = _math(group, "MULTIPLY", "Chroma Metric Weight", 360, 210, chroma_metric.outputs[0], saturation_gate.outputs["Result"])
    gray_scaled = _math(group, "MULTIPLY", "Neutral Metric Weight", 360, -80, gray_metric.outputs[0], inverse_gate.outputs[0])
    distance = _math(group, "ADD", distance_name, 540, 120, chroma_scaled.outputs[0], gray_scaled.outputs[0])
    links.new(target_hsv.outputs[1], saturation_gate.inputs["Value"])

    return distance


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


def _float_style_select(group, links, current_socket, candidate_socket, style_socket, index, *, x, y, label):
    """Return candidate when Style == index, otherwise current.

    Shader node groups do not expose a compact enum-switch node in every
    Blender build we support, so the dither graph uses a tiny math switch per
    pattern.  It is deterministic, cheap, and survives old saved files.
    """
    is_style = _math(group, "COMPARE", f"{label} Select {index}", x, y, style_socket)
    try:
        is_style.inputs[1].default_value = float(index)
        eps = _input(is_style, "Epsilon", 2)
        if eps is not None:
            eps.default_value = 0.1
    except (AttributeError, TypeError, ValueError):
        pass
    inverse = _math(group, "SUBTRACT", f"{label} Keep Previous {index}", x + 180, y, value_1=1.0, value_2=is_style.outputs[0])
    previous = _math(group, "MULTIPLY", f"{label} Previous Part {index}", x + 360, y + 60, current_socket, inverse.outputs[0])
    selected = _math(group, "MULTIPLY", f"{label} Candidate Part {index}", x + 360, y - 60, candidate_socket, is_style.outputs[0])
    combined = _math(group, "ADD", f"{label} Mixed {index}", x + 540, y, previous.outputs[0], selected.outputs[0])
    return combined.outputs[0]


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

def _create_bloom(name):
    """Lightweight highlight bloom/glow, designed to stay shader-only."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Threshold", "INPUT", "NodeSocketFloat", default=0.72, minimum=0.0, maximum=1.0)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.18, minimum=0.001, maximum=1.0)
    _socket(group, "Intensity", "INPUT", "NodeSocketFloat", default=0.65, minimum=0.0, maximum=4.0)
    _socket(group, "Glow Color", "INPUT", "NodeSocketColor", default=(1.0, 0.82, 0.48, 1.0))
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group)
    links = group.links

    luma = _node(group, "ShaderNodeRGBToBW", "Bloom Luminance", -720, 180)
    above = _math(group, "SUBTRACT", "Highlights Above Threshold", -520, 180, luma.outputs[0], inp.outputs["Threshold"])
    safe_soft = _math(group, "MAXIMUM", "Safe Bloom Softness", -520, -20, value_1=inp.outputs["Softness"], value_2=0.001)
    normalized = _math(group, "DIVIDE", "Bloom Region", -320, 180, above.outputs[0], safe_soft.outputs[0])
    clamp_low = _math(group, "MAXIMUM", "Bloom Region Minimum", -120, 180, value_1=normalized.outputs[0], value_2=0.0)
    clamp = _math(group, "MINIMUM", "Bloom Region Maximum", 80, 180, value_1=clamp_low.outputs[0], value_2=1.0)
    amount = _math(group, "MULTIPLY", "Bloom Amount", 280, 180, clamp.outputs[0], inp.outputs["Intensity"])
    glow = _mix_rgb(group, "ADD", "Bloom Glow", 500, 80, fac=amount.outputs[0], color_1=inp.outputs["Color In"], color_2=inp.outputs["Glow Color"])
    final = _mix_rgb(group, "MIX", "Bloom Factor", 720, 80, fac=inp.outputs["Factor"], color_1=inp.outputs["Color In"], color_2=glow.outputs[0])

    links.new(inp.outputs["Color In"], luma.inputs[0])
    links.new(final.outputs[0], out.inputs["Color Out"])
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


def _source_image_node(group, name, x, y):
    node = _node(group, "ShaderNodeTexImage", name, x, y)
    node["fbp_matrix_source_image_node"] = True
    node["fbp_source_interpolation"] = "Linear"
    try:
        node.interpolation = "Linear"; node.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass
    return node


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


def _sample_source_luma(group, inp, radius_socket, ox, oy, prefix, x, y):
    """Sample source-image luminance at an offset measured in source pixels."""
    links = group.links
    px = _math(group, "MULTIPLY", f"{prefix} Radius X", x, y + 45, value_1=radius_socket, value_2=float(ox))
    py = _math(group, "MULTIPLY", f"{prefix} Radius Y", x, y - 45, value_1=radius_socket, value_2=float(oy))
    tx = _math(group, "MULTIPLY", f"{prefix} Texel X", x + 180, y + 45, px.outputs[0], inp.outputs["Texel X"])
    ty = _math(group, "MULTIPLY", f"{prefix} Texel Y", x + 180, y - 45, py.outputs[0], inp.outputs["Texel Y"])
    offset = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Offset", x + 360, y)
    uv = _vector_math(group, "ADD", f"{prefix} UV", x + 540, y, inp.outputs["UV Vector"], offset.outputs[0])
    image = _source_image_node(group, f"{prefix} Sample", x + 720, y)
    luma = _node(group, "ShaderNodeRGBToBW", f"{prefix} Luminance", x + 910, y)
    links.new(tx.outputs[0], offset.inputs["X"])
    links.new(ty.outputs[0], offset.inputs["Y"])
    links.new(uv.outputs[0], image.inputs["Vector"])
    links.new(image.outputs["Color"], luma.inputs[0])
    return luma.outputs[0]


def _weighted_scalar_sum(group, terms, prefix, x, y):
    """Return a scalar socket containing a weighted sum of input sockets."""
    weighted = []
    for index, (socket, weight) in enumerate(terms):
        if float(weight) == 1.0:
            weighted.append(socket)
            continue
        node = _math(group, "MULTIPLY", f"{prefix} Weight {index}", x, y - index * 90, value_1=socket, value_2=float(weight))
        weighted.append(node.outputs[0])
    if not weighted:
        return None
    current = weighted[0]
    for index, socket in enumerate(weighted[1:], 1):
        add = _math(group, "ADD", f"{prefix} Sum {index}", x + 190 * index, y, current, socket)
        current = add.outputs[0]
    return current


def _local_luma_average(group, inp, radius_socket, prefix, x, y):
    """Weighted eight-neighbor luminance average (cardinals 2, diagonals 1)."""
    positions = (
        (-1, 1, 1), (0, 1, 2), (1, 1, 1),
        (-1, 0, 2), (1, 0, 2),
        (-1, -1, 1), (0, -1, 2), (1, -1, 1),
    )
    terms = []
    for index, (ox, oy, weight) in enumerate(positions):
        sample = _sample_source_luma(
            group, inp, radius_socket, ox, oy,
            f"{prefix} {index}", x, y - index * 155,
        )
        terms.append((sample, weight))
    total = _weighted_scalar_sum(group, terms, f"{prefix} Weighted", x + 1120, y)
    average = _math(group, "MULTIPLY", f"{prefix} Average", x + 2650, y, value_1=total, value_2=(1.0 / 12.0))
    return average.outputs[0]


def _sobel_magnitude(group, inp, radius_socket, prefix, x, y):
    """Build a true 3×3 Sobel magnitude from source-image luminance."""
    samples = {}
    positions = ((-1, 1), (0, 1), (1, 1), (-1, 0), (1, 0), (-1, -1), (0, -1), (1, -1))
    for index, (ox, oy) in enumerate(positions):
        samples[(ox, oy)] = _sample_source_luma(
            group, inp, radius_socket, ox, oy,
            f"{prefix} Sample {index}", x, y - index * 155,
        )
    gx = _weighted_scalar_sum(group, (
        (samples[(-1, 1)], -1), (samples[(-1, 0)], -2), (samples[(-1, -1)], -1),
        (samples[(1, 1)], 1), (samples[(1, 0)], 2), (samples[(1, -1)], 1),
    ), f"{prefix} Gx", x + 1120, y + 220)
    gy = _weighted_scalar_sum(group, (
        (samples[(-1, 1)], -1), (samples[(0, 1)], -2), (samples[(1, 1)], -1),
        (samples[(-1, -1)], 1), (samples[(0, -1)], 2), (samples[(1, -1)], 1),
    ), f"{prefix} Gy", x + 1120, y - 220)
    gx2 = _math(group, "MULTIPLY", f"{prefix} Gx Squared", x + 2450, y + 180, gx, gx)
    gy2 = _math(group, "MULTIPLY", f"{prefix} Gy Squared", x + 2450, y - 180, gy, gy)
    total = _math(group, "ADD", f"{prefix} Gradient Sum", x + 2650, y, gx2.outputs[0], gy2.outputs[0])
    magnitude = _math(group, "SQRT", f"{prefix} Magnitude", x + 2840, y, total.outputs[0])
    return magnitude.outputs[0]


def _smooth_threshold(group, value_socket, threshold_socket, softness_socket, prefix, x, y):
    """Convert a value to a smooth 0–1 mask around an editable threshold."""
    half = _math(group, "MULTIPLY", f"{prefix} Half Softness", x, y - 120, value_1=softness_socket, value_2=0.5)
    lower = _math(group, "SUBTRACT", f"{prefix} Lower", x + 190, y + 40, threshold_socket, half.outputs[0])
    upper = _math(group, "ADD", f"{prefix} Upper", x + 190, y - 80, threshold_socket, half.outputs[0])
    epsilon = _math(group, "ADD", f"{prefix} Minimum Width", x + 370, y - 170, value_1=lower.outputs[0], value_2=0.00001)
    safe_upper = _math(group, "MAXIMUM", f"{prefix} Safe Upper", x + 550, y - 80, upper.outputs[0], epsilon.outputs[0])
    ramp = _node(group, "ShaderNodeMapRange", f"{prefix} Smooth Threshold", x + 760, y)
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.clamp = True
    ramp.inputs["To Min"].default_value = 0.0
    ramp.inputs["To Max"].default_value = 1.0
    links = group.links
    links.new(value_socket, ramp.inputs["Value"])
    links.new(lower.outputs[0], ramp.inputs["From Min"])
    links.new(safe_upper.outputs[0], ramp.inputs["From Max"])
    return ramp.outputs["Result"]


def _smooth_quantized_color(group, color_socket, levels_socket, softness_socket, prefix, x, y):
    """Quantize RGB channels with true smooth transitions at band boundaries."""
    links = group.links
    separate = _node(group, "ShaderNodeSeparateColor", f"{prefix} Separate", x, y)
    try:
        separate.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(color_socket, separate.inputs[0])
    safe_levels = _math(group, "MAXIMUM", f"{prefix} Safe Levels", x, y - 260, value_1=levels_socket, value_2=2.0)
    intervals = _math(group, "SUBTRACT", f"{prefix} Intervals", x + 180, y - 260, value_1=safe_levels.outputs[0], value_2=1.0)
    results = []
    for index, channel in enumerate(("Red", "Green", "Blue")):
        cy = y + 260 - index * 210
        scaled = _math(group, "MULTIPLY", f"{prefix} {channel} Scaled", x + 200, cy, separate.outputs[channel], intervals.outputs[0])
        base = _math(group, "FLOOR", f"{prefix} {channel} Base", x + 390, cy + 55, scaled.outputs[0])
        fraction = _math(group, "FRACT", f"{prefix} {channel} Fraction", x + 390, cy - 55, scaled.outputs[0])
        half_soft = _math(group, "MULTIPLY", f"{prefix} {channel} Half Softness", x + 390, cy - 150, value_1=softness_socket, value_2=0.5)
        lower = _math(group, "SUBTRACT", f"{prefix} {channel} Lower", x + 580, cy - 100, value_1=0.5, value_2=half_soft.outputs[0])
        upper = _math(group, "ADD", f"{prefix} {channel} Upper", x + 580, cy - 190, value_1=0.5, value_2=half_soft.outputs[0])
        epsilon = _math(group, "ADD", f"{prefix} {channel} Epsilon", x + 760, cy - 250, value_1=lower.outputs[0], value_2=0.00001)
        safe_upper = _math(group, "MAXIMUM", f"{prefix} {channel} Safe Upper", x + 940, cy - 190, upper.outputs[0], epsilon.outputs[0])
        transition = _node(group, "ShaderNodeMapRange", f"{prefix} {channel} Transition", x + 1120, cy)
        transition.interpolation_type = "SMOOTHERSTEP"; transition.clamp = True
        transition.inputs["To Min"].default_value = 0.0; transition.inputs["To Max"].default_value = 1.0
        rounded = _math(group, "ADD", f"{prefix} {channel} Rounded", x + 1320, cy, base.outputs[0], transition.outputs["Result"])
        result = _math(group, "DIVIDE", f"{prefix} {channel} Quantized", x + 1510, cy, rounded.outputs[0], intervals.outputs[0])
        links.new(fraction.outputs[0], transition.inputs["Value"])
        links.new(lower.outputs[0], transition.inputs["From Min"]); links.new(safe_upper.outputs[0], transition.inputs["From Max"])
        results.append(result.outputs[0])
    combine = _node(group, "ShaderNodeCombineColor", f"{prefix} Combine", x + 1710, y)
    try:
        combine.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    for index, result in enumerate(results):
        links.new(result, combine.inputs[index])
    return combine.outputs[0]


def _create_unsharp_mask(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n, t, d, mi, ma in (("Color In", "NodeSocketColor", (.5,.5,.5,1), None, None), ("UV Vector", "NodeSocketVector", None, None, None), ("Radius", "NodeSocketFloat", 1, 0, 32), ("Amount", "NodeSocketFloat", 1, 0, 4), ("Factor", "NodeSocketFloat", 1, 0, 1), ("Texel X", "NodeSocketFloat", .001, 0, 1), ("Texel Y", "NodeSocketFloat", .001, 0, 1)):
        _socket(group, n, "INPUT", t, default=d, minimum=mi, maximum=ma)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    inp, out = _group_io(group); links = group.links
    average_luma = _local_luma_average(group, inp, inp.outputs["Radius"], "Unsharp", -1500, 420)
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


def _periodic_line(group, coordinate_socket, scale_socket, width_socket, prefix, x, y, edge_socket=None):
    scaled = _math(group, "MULTIPLY", f"{prefix} Scale", x, y, coordinate_socket, scale_socket)
    fraction = _math(group, "FRACT", f"{prefix} Fraction", x + 180, y, scaled.outputs[0])
    center = _math(group, "SUBTRACT", f"{prefix} Center", x + 360, y, value_1=fraction.outputs[0], value_2=0.5)
    absolute = _math(group, "ABSOLUTE", f"{prefix} Absolute", x + 540, y, center.outputs[0])
    if edge_socket is None:
        line = _math(group, "LESS_THAN", f"{prefix} Line", x + 720, y, absolute.outputs[0], width_socket)
        return line.outputs[0]
    # Soft edge one source pixel wide: (width - distance) / pixel + 0.5, clamped.
    inside = _math(group, "SUBTRACT", f"{prefix} Inside", x + 720, y, width_socket, absolute.outputs[0])
    soft = _math(group, "DIVIDE", f"{prefix} Soft Edge", x + 900, y, inside.outputs[0], edge_socket)
    line = _math(group, "ADD", f"{prefix} Line", x + 1080, y, value_1=soft.outputs[0], value_2=0.5)
    line.use_clamp = True
    return line.outputs[0]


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
    for n in (sr, ss, sb, comb):
        try:
            n.mode = 'RGB'
        except (AttributeError, TypeError, ValueError):
            pass
    links.new(tx.outputs[0],off.inputs["X"]); links.new(ty.outputs[0],off.inputs["Y"]); links.new(uvr.outputs[0],red.inputs["Vector"]); links.new(uvb.outputs[0],blue.inputs["Vector"]); links.new(red.outputs["Color"],sr.inputs[0]); links.new(inp.outputs["Color In"],ss.inputs[0]); links.new(blue.outputs["Color"],sb.inputs[0]); links.new(sr.outputs["Red"],comb.inputs[0]); links.new(ss.outputs["Green"],comb.inputs[1]); links.new(sb.outputs["Blue"],comb.inputs[2]); links.new(mix.outputs[0],out.inputs["Color Out"]); return group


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


def _rim_image_sample(group, uv_output, vector_offset, name, x, y):
    add = _vector_math(group, "ADD", f"{name} UV", x, y, uv_output, vector_offset)
    image = _node(group, "ShaderNodeTexImage", f"{name} Sample", x + 210, y)
    image["fbp_matrix_source_image_node"] = True
    image["fbp_source_interpolation"] = "Linear"
    # Rim samples must not extend edge pixels beyond the image domain. The
    # private-source synchronizer reads this explicit contract instead of
    # forcing EXTEND on every image-aware shader effect.
    image["fbp_source_extension"] = "CLIP"
    try:
        image.extension = "CLIP"
        image.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass
    group.links.new(add.outputs[0], image.inputs["Vector"])
    return image.outputs["Alpha"]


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


def _create_chroma_key(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Color In", "INPUT", "NodeSocketColor", default=(0.5, 0.5, 0.5, 1.0))
    _socket(group, "Alpha In", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Key Color", "INPUT", "NodeSocketColor", default=(0.0, 1.0, 0.0, 1.0))
    _socket(group, "Tolerance", "INPUT", "NodeSocketFloat", default=0.20, minimum=0.0, maximum=1.732)
    _socket(group, "Softness", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=1.0)
    _socket(group, "Despill", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.0, maximum=1.0)
    _socket(group, "Invert", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Debug Mode", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=2.0)
    _socket(group, "Color Out", "OUTPUT", "NodeSocketColor")
    _socket(group, "Alpha Out", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    links = group.links

    distance = _vector_math(group, "DISTANCE", "Color Distance", -620, 160, inp.outputs["Color In"], inp.outputs["Key Color"])
    low = _math(group, "SUBTRACT", "Key Lower Bound", -620, -20, inp.outputs["Tolerance"], inp.outputs["Softness"])
    high = _math(group, "ADD", "Key Upper Bound", -620, -130, inp.outputs["Tolerance"], inp.outputs["Softness"])
    map_range = _node(group, "ShaderNodeMapRange", "Key Softness", -360, 100)
    map_range.interpolation_type = "SMOOTHERSTEP"
    map_range.inputs["To Min"].default_value = 0.0
    map_range.inputs["To Max"].default_value = 1.0
    inverse = _math(group, "SUBTRACT", "Inverse Key", -140, -80, value_1=1.0, value_2=map_range.outputs["Result"])
    normal_weight = _math(group, "SUBTRACT", "Normal Weight", -140, 80, value_1=1.0, value_2=inp.outputs["Invert"])
    normal_part = _math(group, "MULTIPLY", "Normal Mask", 40, 80, map_range.outputs["Result"], normal_weight.outputs[0])
    inverse_part = _math(group, "MULTIPLY", "Inverted Mask", 40, -80, inverse.outputs[0], inp.outputs["Invert"])
    mask = _math(group, "ADD", "Final Key Mask", 220, 20, normal_part.outputs[0], inverse_part.outputs[0])
    alpha = _math(group, "MULTIPLY", "Keyed Alpha", 420, -80, inp.outputs["Alpha In"], mask.outputs[0])

    bw = _node(group, "ShaderNodeRGBToBW", "Despill Grey", -340, 330)
    despill_zone = _math(group, "SUBTRACT", "Despill Zone", -140, 250, value_1=1.0, value_2=mask.outputs[0])
    despill_fac = _math(group, "MULTIPLY", "Despill Strength", 40, 250, despill_zone.outputs[0], inp.outputs["Despill"])
    despill_mix = _mix_rgb(group, "MIX", "Despill", 260, 260, fac=despill_fac.outputs[0], color_1=inp.outputs["Color In"], color_2=bw.outputs[0])

    links.new(_output(distance, "Value", 1), map_range.inputs["Value"])
    links.new(low.outputs[0], map_range.inputs["From Min"])
    links.new(high.outputs[0], map_range.inputs["From Max"])

    links.new(inp.outputs["Color In"], bw.inputs[0])
    distance_norm = _math(group, "MULTIPLY", "Normalized Key Distance", 420, 390, value_1=_output(distance, "Value", 1), value_2=0.577350269)
    debug_color = _debug_color(group, despill_mix.outputs[0], mask.outputs[0], distance_norm.outputs[0], inp.outputs["Debug Mode"], x=620, y=300, prefix="Chroma Key")
    debug_active = _math(group, "GREATER_THAN", "Chroma Debug Active", 650, -150, value_1=inp.outputs["Debug Mode"], value_2=0.5)
    debug_alpha = _mix_rgb(group, "MIX", "Chroma Debug Alpha", 850, -100, fac=debug_active.outputs[0], color_1=alpha.outputs[0])
    debug_alpha.inputs[2].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(debug_color, out.inputs["Color Out"])
    links.new(debug_alpha.outputs[0], out.inputs["Alpha Out"])
    return group


def _luminance_controls(group, inp, x, y, *, contrast_name="Contrast", invert_name="Invert"):
    links = group.links
    bw = _node(group, "ShaderNodeRGBToBW", "Luminance", x, y)
    subtract = _math(group, "SUBTRACT", "Luminance Center", x + 170, y, value_1=bw.outputs[0], value_2=0.5)
    multiply = _math(group, "MULTIPLY", "Luminance Contrast", x + 340, y, subtract.outputs[0], inp.outputs[contrast_name])
    add = _math(group, "ADD", "Luminance Restore", x + 510, y, value_1=multiply.outputs[0], value_2=0.5)
    clamp = _math(group, "MINIMUM", "Clamp High", x + 680, y, value_1=add.outputs[0], value_2=1.0)
    clamp_low = _math(group, "MAXIMUM", "Clamp Low", x + 850, y, value_1=clamp.outputs[0], value_2=0.0)
    inverse = _math(group, "SUBTRACT", "Inverted Luminance", x + 680, y - 140, value_1=1.0, value_2=clamp_low.outputs[0])
    normal_weight = _math(group, "SUBTRACT", "Luminance Normal Weight", x + 850, y - 140, value_1=1.0, value_2=inp.outputs[invert_name])
    normal_part = _math(group, "MULTIPLY", "Luminance Normal", x + 1020, y, clamp_low.outputs[0], normal_weight.outputs[0])
    inverse_part = _math(group, "MULTIPLY", "Luminance Inverted", x + 1020, y - 140, inverse.outputs[0], inp.outputs[invert_name])
    final = _math(group, "ADD", "Final Luminance", x + 1190, y - 40, normal_part.outputs[0], inverse_part.outputs[0])

    links.new(inp.outputs["Color In"], bw.inputs[0])
    return final.outputs[0]


def _cell_distance(group, inp, scale_socket, x=-720, y=-180, rotation_socket=None, aspect_socket="Aspect Ratio", center_x_socket=None, center_y_socket=None):
    """Return circular cells in physical plane space, even after grid rotation.

    UV coordinates are first converted into width-relative plane coordinates.
    Rotation therefore happens before the grid is sampled and cannot stretch
    circles into ovals on non-square planes.
    """
    links = group.links
    separate = _node(group, "ShaderNodeSeparateXYZ", "Separate Grid UV", x, y)
    x_center = _math(group, "SUBTRACT", "Centered Grid X", x + 180, y + 100, value_1=separate.outputs["X"], value_2=0.5)
    y_center = _math(group, "SUBTRACT", "Centered Grid Y", x + 180, y - 80, value_1=separate.outputs["Y"], value_2=0.5)
    y_physical = _math(group, "DIVIDE", "Aspect Correct Grid Y", x + 360, y - 80, y_center.outputs[0])
    physical = _node(group, "ShaderNodeCombineXYZ", "Physical Grid Coordinates", x + 540, y)

    links.new(inp.outputs["UV Vector"], separate.inputs[0])
    if center_x_socket and center_x_socket in inp.outputs:
        links.new(inp.outputs[center_x_socket], x_center.inputs[1])
    if center_y_socket and center_y_socket in inp.outputs:
        links.new(inp.outputs[center_y_socket], y_center.inputs[1])
    if aspect_socket and aspect_socket in inp.outputs:
        links.new(inp.outputs[aspect_socket], y_physical.inputs[1])
    else:
        y_physical.inputs[1].default_value = 1.0
    links.new(x_center.outputs[0], physical.inputs["X"])
    links.new(y_physical.outputs[0], physical.inputs["Y"])

    vector = physical.outputs[0]
    next_x = x + 720
    if rotation_socket:
        rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Physical Grid", next_x, y)
        rotate.rotation_type = "Z_AXIS"
        rotate.invert = False
        rotate.inputs["Center"].default_value = (0.0, 0.0, 0.0)
        links.new(vector, rotate.inputs["Vector"])
        links.new(inp.outputs[rotation_socket], rotate.inputs["Angle"])
        vector = rotate.outputs["Vector"]
        next_x += 180

    rotated_separate = _node(group, "ShaderNodeSeparateXYZ", "Separate Rotated Grid", next_x, y)
    x_scaled = _math(group, "MULTIPLY", "Grid X Cells", next_x + 180, y + 80, rotated_separate.outputs["X"], inp.outputs[scale_socket])
    y_scaled = _math(group, "MULTIPLY", "Grid Y Cells", next_x + 180, y - 80, rotated_separate.outputs["Y"], inp.outputs[scale_socket])
    scaled = _node(group, "ShaderNodeCombineXYZ", "Scaled Grid", next_x + 360, y)
    fraction = _vector_math(group, "FRACTION", "Cell Coordinates", next_x + 540, y, scaled.outputs[0])
    centered = _vector_math(group, "SUBTRACT", "Cell Center", next_x + 720, y, fraction.outputs[0])
    centered.inputs[1].default_value = (0.5, 0.5, 0.0)
    distance = _vector_math(group, "LENGTH", "Cell Distance", next_x + 900, y, centered.outputs[0])

    links.new(vector, rotated_separate.inputs[0])
    links.new(x_scaled.outputs[0], scaled.inputs["X"])
    links.new(y_scaled.outputs[0], scaled.inputs["Y"])
    return _output(distance, "Value", 1), scaled.outputs[0], centered.outputs[0]


def _shape_distance(group, centered_socket, shape_socket, *, x, y, prefix="Cell"):
    """Select circle, square, diamond or line distance from centered cell coordinates."""
    links = group.links
    separate = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Shape Coordinates", x, y)
    abs_x = _math(group, "ABSOLUTE", f"{prefix} Abs X", x + 180, y + 90, separate.outputs["X"])
    abs_y = _math(group, "ABSOLUTE", f"{prefix} Abs Y", x + 180, y - 90, separate.outputs["Y"])
    square = _math(group, "MAXIMUM", f"{prefix} Square Distance", x + 360, y + 90, abs_x.outputs[0], abs_y.outputs[0])
    diamond_sum = _math(group, "ADD", f"{prefix} Diamond Sum", x + 360, y - 70, abs_x.outputs[0], abs_y.outputs[0])
    diamond = _math(group, "MULTIPLY", f"{prefix} Diamond Distance", x + 540, y - 70, value_1=diamond_sum.outputs[0], value_2=0.70710678)
    circle = _vector_math(group, "LENGTH", f"{prefix} Circle Distance", x + 360, y + 250, centered_socket)
    links.new(centered_socket, separate.inputs[0])

    candidates = (_output(circle, "Value", 1), square.outputs[0], diamond.outputs[0], abs_y.outputs[0])
    weighted = []
    for index, candidate in enumerate(candidates):
        compare = _math(group, "COMPARE", f"{prefix} Shape {index}", x + 720, y + 260 - index * 120, shape_socket)
        compare.inputs[1].default_value = float(index)
        eps = _input(compare, "Epsilon", 2)
        if eps is not None:
            eps.default_value = 0.1
        amount = _math(group, "MULTIPLY", f"{prefix} Shape Distance {index}", x + 900, y + 260 - index * 120, candidate, compare.outputs[0])
        weighted.append(amount.outputs[0])
    add_a = _math(group, "ADD", f"{prefix} Shape Pair A", x + 1080, y + 160, weighted[0], weighted[1])
    add_b = _math(group, "ADD", f"{prefix} Shape Pair B", x + 1080, y - 120, weighted[2], weighted[3])
    total = _math(group, "ADD", f"{prefix} Selected Shape", x + 1260, y + 20, add_a.outputs[0], add_b.outputs[0])
    return total.outputs[0]


def _debug_color(group, final_color, luminance, mask, debug_socket, *, x, y, prefix):
    """Return final/luminance/mask color selected by a numeric debug mode."""
    links = group.links
    is_luma = _math(group, "COMPARE", f"{prefix} Debug Luminance", x, y + 100)
    is_luma.inputs[1].default_value = 1.0
    is_mask = _math(group, "COMPARE", f"{prefix} Debug Mask", x, y - 80)
    is_mask.inputs[1].default_value = 2.0
    for compare in (is_luma, is_mask):
        eps = _input(compare, "Epsilon", 2)
        if eps is not None:
            eps.default_value = 0.1
        links.new(debug_socket, compare.inputs[0])
    luma_mix = _mix_rgb(group, "MIX", f"{prefix} Luminance Preview", x + 190, y + 80, fac=is_luma.outputs[0], color_1=final_color, color_2=luminance)
    mask_mix = _mix_rgb(group, "MIX", f"{prefix} Mask Preview", x + 390, y, fac=is_mask.outputs[0], color_1=luma_mix.outputs[0], color_2=mask)
    return mask_mix.outputs[0]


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


def _matrix_cell_coordinates(group, inp, *, x=-980, y=-180):
    """Return cell-center UV, local cell UV, ID and radial distance.

    The grid is aspect-corrected in physical plane space.  Sampling the source
    at cell centers keeps luminance, alpha and character choice constant inside
    each dot/glyph instead of changing across the cell.
    """
    links = group.links
    separate = _node(group, "ShaderNodeSeparateXYZ", "Matrix UV", x, y)
    columns = _math(group, "MAXIMUM", "Matrix Columns", x + 180, y + 100, value_1=inp.outputs["Cell Scale"], value_2=1.0)
    rows_div = _math(group, "DIVIDE", "Matrix Rows Ratio", x + 180, y - 90, inp.outputs["Cell Scale"], inp.outputs["Aspect Ratio"])
    rows = _math(group, "MAXIMUM", "Matrix Rows", x + 360, y - 90, value_1=rows_div.outputs[0], value_2=1.0)
    scaled_x = _math(group, "MULTIPLY", "Matrix X Cells", x + 360, y + 100, separate.outputs["X"], columns.outputs[0])
    scaled_y = _math(group, "MULTIPLY", "Matrix Y Cells", x + 540, y - 90, separate.outputs["Y"], rows.outputs[0])
    floor_x = _math(group, "FLOOR", "Matrix Cell X", x + 540, y + 100, scaled_x.outputs[0])
    floor_y = _math(group, "FLOOR", "Matrix Cell Y", x + 720, y - 90, scaled_y.outputs[0])
    local_x = _math(group, "FRACT", "Matrix Local X", x + 720, y + 100, scaled_x.outputs[0])
    local_y = _math(group, "FRACT", "Matrix Local Y", x + 900, y - 90, scaled_y.outputs[0])
    center_x_add = _math(group, "ADD", "Matrix Center X Cell", x + 900, y + 100, value_1=floor_x.outputs[0], value_2=0.5)
    center_y_add = _math(group, "ADD", "Matrix Center Y Cell", x + 1080, y - 90, value_1=floor_y.outputs[0], value_2=0.5)
    center_x = _math(group, "DIVIDE", "Matrix Center U", x + 1080, y + 100, center_x_add.outputs[0], columns.outputs[0])
    center_y = _math(group, "DIVIDE", "Matrix Center V", x + 1260, y - 90, center_y_add.outputs[0], rows.outputs[0])
    center_uv = _node(group, "ShaderNodeCombineXYZ", "Matrix Cell Center UV", x + 1440, y + 20)
    local_uv = _node(group, "ShaderNodeCombineXYZ", "Matrix Local UV", x + 1080, y - 250)
    cell_id = _node(group, "ShaderNodeCombineXYZ", "Matrix Cell ID", x + 900, y - 400)
    local_center = _vector_math(group, "SUBTRACT", "Matrix From Cell Center", x + 1260, y - 250, local_uv.outputs[0])
    local_center.inputs[1].default_value = (0.5, 0.5, 0.0)
    distance = _vector_math(group, "LENGTH", "Matrix Cell Distance", x + 1440, y - 250, local_center.outputs[0])

    links.new(inp.outputs["UV Vector"], separate.inputs[0])
    links.new(center_x.outputs[0], center_uv.inputs["X"])
    links.new(center_y.outputs[0], center_uv.inputs["Y"])
    links.new(local_x.outputs[0], local_uv.inputs["X"])
    links.new(local_y.outputs[0], local_uv.inputs["Y"])
    links.new(floor_x.outputs[0], cell_id.inputs["X"])
    links.new(floor_y.outputs[0], cell_id.inputs["Y"])
    return {
        "center_uv": center_uv.outputs[0],
        "local_uv": local_uv.outputs[0],
        "cell_id": cell_id.outputs[0],
        "distance": _output(distance, "Value", 1),
        "columns": columns.outputs[0],
        "rows": rows.outputs[0],
    }


def _controlled_luminance(group, color_socket, contrast_socket, invert_socket, *, x, y):
    """Return clamped luminance with contrast and optional inversion."""
    links = group.links
    bw = _node(group, "ShaderNodeRGBToBW", "Matrix Source Luminance", x, y)
    center = _math(group, "SUBTRACT", "Matrix Luminance Center", x + 180, y, value_1=bw.outputs[0], value_2=0.5)
    contrast = _math(group, "MULTIPLY", "Matrix Luminance Contrast", x + 360, y, center.outputs[0], contrast_socket)
    restore = _math(group, "ADD", "Matrix Luminance Restore", x + 540, y, value_1=contrast.outputs[0], value_2=0.5)
    low = _math(group, "MAXIMUM", "Matrix Luminance Low", x + 720, y, value_1=restore.outputs[0], value_2=0.0)
    high = _math(group, "MINIMUM", "Matrix Luminance High", x + 900, y, value_1=low.outputs[0], value_2=1.0)
    inverse = _math(group, "SUBTRACT", "Matrix Inverted Luminance", x + 900, y - 140, value_1=1.0, value_2=high.outputs[0])
    normal_weight = _math(group, "SUBTRACT", "Matrix Normal Weight", x + 1080, y - 140, value_1=1.0, value_2=invert_socket)
    normal = _math(group, "MULTIPLY", "Matrix Normal Luminance", x + 1260, y, high.outputs[0], normal_weight.outputs[0])
    inverted = _math(group, "MULTIPLY", "Matrix Inverted Part", x + 1260, y - 140, inverse.outputs[0], invert_socket)
    result = _math(group, "ADD", "Matrix Final Luminance", x + 1440, y - 50, normal.outputs[0], inverted.outputs[0])
    links.new(color_socket, bw.inputs[0])
    return result.outputs[0]


def _matrix_source_sample(group, inp, center_uv, *, x, y, label):
    """Sample an owned source image at the cell center with procedural fallback."""
    links = group.links
    image = _node(group, "ShaderNodeTexImage", f"{label} Source Image", x, y)
    image["fbp_matrix_source_image_node"] = True
    try:
        image.interpolation = "Closest"
        image.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass
    color = _mix_rgb(group, "MIX", f"{label} Source Color", x + 240, y + 80, fac=inp.outputs["Use Image Sample"], color_1=inp.outputs["Color In"], color_2=image.outputs["Color"])
    fallback_weight = _math(group, "SUBTRACT", f"{label} Fallback Weight", x + 220, y - 150, value_1=1.0, value_2=inp.outputs["Use Image Sample"])
    image_alpha = _math(group, "MULTIPLY", f"{label} Image Alpha", x + 420, y - 100, image.outputs["Alpha"], inp.outputs["Use Image Sample"])
    fallback_alpha = _math(group, "MULTIPLY", f"{label} Fallback Alpha", x + 420, y - 230, inp.outputs["Alpha In"], fallback_weight.outputs[0])
    alpha = _math(group, "ADD", f"{label} Source Alpha", x + 600, y - 160, image_alpha.outputs[0], fallback_alpha.outputs[0])
    links.new(center_uv, image.inputs["Vector"])
    return image, color.outputs[0], alpha.outputs[0]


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


def _rgb_pixel_stripe(group, local_x, center, half_width, softness, *, label, x, y):
    """Return a soft 0..1 bump around one RGB sub-pixel stripe of a cell."""
    links = group.links
    offset = _math(group, "SUBTRACT", f"{label} Stripe Offset", x, y, value_1=local_x, value_2=center)
    distance = _math(group, "ABSOLUTE", f"{label} Stripe Distance", x + 180, y, offset.outputs[0])
    edge_low = _math(group, "SUBTRACT", f"{label} Stripe Inner Edge", x + 180, y - 150, half_width, softness)
    edge_high = _math(group, "ADD", f"{label} Stripe Outer Edge", x + 360, y - 150, half_width, softness)
    stripe = _node(group, "ShaderNodeMapRange", f"{label} Stripe", x + 540, y)
    stripe.interpolation_type = "SMOOTHSTEP"
    stripe.clamp = True
    stripe.inputs["To Min"].default_value = 1.0
    stripe.inputs["To Max"].default_value = 0.0
    links.new(distance.outputs[0], stripe.inputs["Value"])
    links.new(edge_low.outputs[0], stripe.inputs["From Min"])
    links.new(edge_high.outputs[0], stripe.inputs["From Max"])
    return stripe.outputs["Result"]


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


STAINED_GLASS_PALETTE = (
    (0.02, 0.10, 0.55, 1.0),   # cobalt blue
    (0.55, 0.02, 0.04, 1.0),   # ruby red
    (0.02, 0.32, 0.10, 1.0),   # emerald green
    (0.90, 0.52, 0.04, 1.0),   # amber / silver-stain gold
    (0.25, 0.05, 0.40, 1.0),   # violet
    (0.85, 0.80, 0.62, 1.0),   # pale "white" glass
)


def _mix_color(group, name, x, y):
    """Unclamped colour mix (the glass is lit above 1.0 like an emitter)."""
    node = _node(group, "ShaderNodeMix", name, x, y)
    node.data_type = "RGBA"
    node.blend_type = "MIX"
    try:
        node.clamp_result = False
        node.clamp_factor = True
    except AttributeError:
        pass
    return node


def _mix_float(group, name, x, y):
    node = _node(group, "ShaderNodeMix", name, x, y)
    node.data_type = "FLOAT"
    return node


def _smooth_band(group, value, low, high, name, x, y, *, invert=False):
    """Smoothstep of ``value`` between two sockets/values (1 above when not inverted)."""
    node = _node(group, "ShaderNodeMapRange", name, x, y)
    node.interpolation_type = "SMOOTHSTEP"
    node.clamp = True
    node.inputs["To Min"].default_value = 1.0 if invert else 0.0
    node.inputs["To Max"].default_value = 0.0 if invert else 1.0
    group.links.new(value, node.inputs["Value"])
    for socket_name, item in (("From Min", low), ("From Max", high)):
        if isinstance(item, (int, float)):
            node.inputs[socket_name].default_value = float(item)
        else:
            group.links.new(item, node.inputs[socket_name])
    return node.outputs["Result"]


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

def _load_ascii_atlas(asset_dir):
    """Load the current atlas without reusing packed atlases from old releases."""
    path = Path(asset_dir) / "ascii_matrix_atlas.png"
    if not path.is_file():
        return None
    expected_size = (
        ASCII_ATLAS_COLUMNS * ASCII_ATLAS_CELL_WIDTH,
        len(ASCII_PRESETS) * ASCII_ATLAS_CELL_HEIGHT,
    )
    atlas_version = ASCII_ATLAS_VERSION
    atlas_revision = ASCII_ATLAS_REVISION

    # ``check_existing=True`` can return a packed image embedded by an older
    # add-on version even though the extension file on disk has changed. Prefer
    # the explicitly versioned datablock, otherwise force a fresh disk load.
    try:
        for candidate in bpy.data.images:
            try:
                if (
                    int(candidate.get("fbp_ascii_atlas_version", 0) or 0) == atlas_version
                    and str(candidate.get("fbp_ascii_atlas_revision", "") or "") == atlas_revision
                    and tuple(int(value) for value in candidate.size[:2]) == expected_size
                ):
                    return candidate
            except FBP_DATA_ERRORS:
                continue
    except FBP_DATA_ERRORS:
        pass

    try:
        image = bpy.data.images.load(str(path), check_existing=False)
        actual_size = tuple(int(value) for value in image.size[:2])
        if actual_size != expected_size:
            # Do not free image buffers here; Blender 5.2 can still have cache
            # users attached during UI updates/file replacement.
            try:
                image.use_fake_user = False
                image["fbp_invalid_asset"] = True
            except FBP_DATA_ERRORS:
                pass
            raise RuntimeError(
                f"Invalid Textellation atlas size {actual_size}; expected {expected_size}"
            )
        image.name = "FBP Textellation Atlas"
        image["fbp_ascii_atlas_version"] = atlas_version
        image["fbp_ascii_atlas_revision"] = atlas_revision
        image["fbp_ascii_atlas_layout"] = f"{ASCII_ATLAS_COLUMNS}x{len(ASCII_PRESETS)}"
        image.colorspace_settings.name = "Non-Color"
        image.alpha_mode = "STRAIGHT"
        image.use_fake_user = True
        try:
            if not image.packed_file:
                image.pack()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass
        try:
            for candidate in bpy.data.images:
                if candidate == image:
                    continue
                filepath = str(getattr(candidate, "filepath", "") or "")
                if (
                    Path(filepath).name == path.name
                    and (
                        int(candidate.get("fbp_ascii_atlas_version", 0) or 0) != atlas_version
                        or str(candidate.get("fbp_ascii_atlas_revision", "") or "") != atlas_revision
                    )
                ):
                    candidate.use_fake_user = False
        except FBP_DATA_ERRORS:
            pass
        return image
    except (RuntimeError, TypeError, ValueError):
        return None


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


TERMINAL_ASCII_FILL_SIZE = (80, 8)
TERMINAL_ASCII_EDGE_SIZE = (72, 8)
TERMINAL_ASCII_FILL_COLUMNS = 10
TERMINAL_ASCII_EDGE_COLUMNS = 9
TERMINAL_ASCII_ASSET_REVISION = "028c8bd7-87bd03d3"


def _load_terminal_ascii_asset(asset_dir, filename, datablock_name, expected_size, role):
    path = Path(asset_dir) / filename
    if not path.is_file():
        return None
    for candidate in tuple(bpy.data.images):
        try:
            if (
                str(candidate.get("fbp_terminal_ascii_revision", "") or "") == TERMINAL_ASCII_ASSET_REVISION
                and str(candidate.get("fbp_terminal_ascii_role", "") or "") == role
                and tuple(int(value) for value in candidate.size[:2]) == expected_size
            ):
                return candidate
        except FBP_DATA_ERRORS:
            continue
    try:
        image = bpy.data.images.load(str(path), check_existing=False)
        actual_size = tuple(int(value) for value in image.size[:2])
        if actual_size != expected_size:
            try:
                if image.users == 0:
                    bpy.data.images.remove(image)
            except FBP_DATA_ERRORS:
                pass
            return None
        image.name = datablock_name
        image["fbp_terminal_ascii_revision"] = TERMINAL_ASCII_ASSET_REVISION
        image["fbp_terminal_ascii_role"] = role
        try:
            image.colorspace_settings.name = "Non-Color"
        except FBP_DATA_ERRORS:
            pass
        return image
    except FBP_DATA_ERRORS:
        return None


def _load_terminal_ascii_assets(asset_dir):
    fill = _load_terminal_ascii_asset(
        asset_dir, "fillASCII.png", "FBP Ascii Fill Atlas",
        TERMINAL_ASCII_FILL_SIZE, "FILL",
    )
    edges = _load_terminal_ascii_asset(
        asset_dir, "edgesASCII.jpg", "FBP Ascii Edge Atlas",
        TERMINAL_ASCII_EDGE_SIZE, "EDGES",
    )
    return fill, edges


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

    # Derive UV coordinates from the actual point position rather than Grid point
    # indices. Mesh Grid does not promise the index traversal assumed by the old
    # implementation; on some Blender builds that transposed and scrambled the
    # sampled image. Position-normalized UVs remain stable for every grid order.
    position = _node(group, "GeometryNodeInputPosition", "Character Point Position", 1260, 80)
    separate_position = _node(group, "ShaderNodeSeparateXYZ", "Separate Point Position", 1440, 80)
    separate_min = _node(group, "ShaderNodeSeparateXYZ", "Separate Bounds Minimum", 1440, -120)
    u_offset = _math(group, "SUBTRACT", "Point U Offset", 1620, 120, separate_position.outputs["X"], separate_min.outputs["X"])
    v_offset = _math(group, "SUBTRACT", "Point V Offset", 1620, -20, separate_position.outputs["Y"], separate_min.outputs["Y"])
    normalized_u = _math(group, "DIVIDE", "Cell Center U", 1800, 120, u_offset.outputs[0], width_safe.outputs[0])
    normalized_v = _math(group, "DIVIDE", "Cell Center V", 1800, -20, v_offset.outputs[0], height_safe.outputs[0])
    u_low = _math(group, "MAXIMUM", "Clamp U Low", 1980, 120, value_1=normalized_u.outputs[0], value_2=0.0)
    v_low = _math(group, "MAXIMUM", "Clamp V Low", 1980, -20, value_1=normalized_v.outputs[0], value_2=0.0)
    u_high = _math(group, "MINIMUM", "Clamp U High", 2160, 120, value_1=u_low.outputs[0], value_2=1.0)
    v_high = _math(group, "MINIMUM", "Clamp V High", 2160, -20, value_1=v_low.outputs[0], value_2=1.0)
    center_uv = _node(group, "ShaderNodeCombineXYZ", "Cell Center UV", 2340, 60)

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

    links.new(inp.outputs["Geometry"], bbox.inputs["Geometry"])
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

    links.new(position.outputs["Position"], separate_position.inputs[0])
    links.new(bbox.outputs["Min"], separate_min.inputs[0])
    links.new(u_high.outputs[0], center_uv.inputs["X"])
    links.new(v_high.outputs[0], center_uv.inputs["Y"])

    links.new(center_uv.outputs[0], image.inputs["Vector"])
    links.new(transform_grid.outputs["Geometry"], mesh_points.inputs["Mesh"])
    links.new(mesh_points.outputs["Points"], set_position.inputs["Geometry"])
    links.new(inp.outputs["Depth Offset"], offset.inputs["Z"])
    links.new(offset.outputs[0], set_position.inputs["Offset"])

    links.new(inp.outputs["Invert"], luma_switch.inputs["Switch"])
    links.new(luma_clamp.outputs[0], luma_switch.inputs["False"])
    links.new(luma_inverse.outputs[0], luma_switch.inputs["True"])
    links.new(center_uv.outputs[0], white_noise.inputs["Vector"])
    links.new(inp.outputs["Seed"], white_noise.inputs["W"])

    links.new(inp.outputs["Use Source Color"], color_switch.inputs["Switch"])
    links.new(inp.outputs["Text Color"], color_switch.inputs["False"])
    links.new(image.outputs["Color"], color_switch.inputs["True"])
    links.new(set_position.outputs["Geometry"], store_color.inputs["Geometry"])
    links.new(color_switch.outputs["Output"], store_color.inputs["Value"])
    links.new(store_color.outputs["Geometry"], store_uv.inputs["Geometry"])
    links.new(center_uv.outputs[0], store_uv.inputs["Value"])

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
    links.new(inp.outputs["Geometry"], background_material.inputs["Geometry"])
    links.new(inp.outputs["Background Material"], background_material.inputs["Material"])
    links.new(inp.outputs["Transparent Background"], background_switch.inputs["Switch"])
    links.new(background_material.outputs["Geometry"], background_switch.inputs["False"])
    links.new(realize_switch.outputs["Output"], join_output.inputs["Geometry"])
    links.new(background_switch.outputs["Output"], join_output.inputs["Geometry"])
    links.new(join_output.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_text_matrix_uv_version"] = 3
    group["fbp_text_matrix_rows_version"] = 1
    return group


def _drop_transparent_points(group, inp, points_socket, image_texture, *, prefix, x, y):
    """Remove scattered points that landed on transparent pixels.

    The alpha mask keeps or drops whole remesh faces by their center sample, so
    a coarse face straddling the silhouette scatters instances over transparent
    pixels (sampled black) and leaves opaque pixels near the edge empty. Testing
    each point against the image makes the scatter follow the exact alpha.
    """
    links = group.links
    transparent = _math(group, "LESS_THAN", f"{prefix} Point On Transparent Pixel", x, y - 200, _output(image_texture, "Alpha"), inp.outputs["Alpha Threshold"])
    delete = _node(group, "GeometryNodeDeleteGeometry", f"{prefix} Drop Transparent Points", x + 220, y)
    try:
        delete.domain = "POINT"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(points_socket, delete.inputs["Geometry"])
    links.new(transparent.outputs[0], delete.inputs["Selection"])
    return delete.outputs["Geometry"]


def _instanced_effect_density(group, inp, *, prefix, x, y):
    """Select render or reduced viewport density without rebuilding geometry."""
    links = group.links
    viewport_density = _math(group, "MULTIPLY", f"{prefix} Viewport Density", x, y, inp.outputs["Render Density"], inp.outputs["Viewport %"])
    is_viewport = _node(group, "GeometryNodeIsViewport", f"{prefix} Is Viewport", x, y - 180)
    density_switch = _node(group, "GeometryNodeSwitch", f"{prefix} Density", x + 220, y)
    density_switch.input_type = "FLOAT"
    links.new(is_viewport.outputs["Is Viewport"], density_switch.inputs["Switch"])
    links.new(inp.outputs["Render Density"], density_switch.inputs["False"])
    links.new(viewport_density.outputs[0], density_switch.inputs["True"])
    return density_switch.outputs["Output"]


def _instanced_effect_variation(
    group,
    seed_socket,
    variation_socket,
    tilt_socket,
    *,
    prefix,
    x,
    y,
):
    """Return stable local rotation and uniform scale fields for instances."""
    links = group.links
    negative_tilt = _math(group, "MULTIPLY", f"{prefix} Negative Tilt", x, y + 250, value_1=tilt_socket, value_2=-1.0)
    rotation_min = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Rotation Min", x + 190, y + 260)
    rotation_max = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Rotation Max", x + 190, y + 100)
    rotation_min.inputs["Z"].default_value = -3.141592654
    rotation_max.inputs["Z"].default_value = 3.141592654
    links.new(negative_tilt.outputs[0], rotation_min.inputs["X"])
    links.new(negative_tilt.outputs[0], rotation_min.inputs["Y"])
    links.new(tilt_socket, rotation_max.inputs["X"])
    links.new(tilt_socket, rotation_max.inputs["Y"])

    random_rotation = _node(group, "FunctionNodeRandomValue", f"{prefix} Random Rotation", x + 410, y + 180)
    random_rotation.data_type = "FLOAT_VECTOR"
    links.new(rotation_min.outputs[0], _input(random_rotation, "Min", 0))
    links.new(rotation_max.outputs[0], _input(random_rotation, "Max", 1))
    links.new(seed_socket, _input(random_rotation, "Seed", 8))
    euler_rotation = _node(group, "FunctionNodeEulerToRotation", f"{prefix} Euler Rotation", x + 620, y + 180)
    links.new(_output(random_rotation, "Value", 0), euler_rotation.inputs["Euler"])

    scale_min = _math(group, "SUBTRACT", f"{prefix} Scale Min", x + 190, y - 80, value_1=1.0, value_2=variation_socket)
    scale_max = _math(group, "ADD", f"{prefix} Scale Max", x + 190, y - 220, value_1=1.0, value_2=variation_socket)
    random_scale = _node(group, "FunctionNodeRandomValue", f"{prefix} Random Scale", x + 410, y - 130)
    random_scale.data_type = "FLOAT"
    links.new(scale_min.outputs[0], _input(random_scale, "Min", 2))
    links.new(scale_max.outputs[0], _input(random_scale, "Max", 3))
    links.new(seed_socket, _input(random_scale, "Seed", 8))
    uniform_scale = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Uniform Scale", x + 620, y - 130)
    for axis in ("X", "Y", "Z"):
        # Blender 5.2 exposes the active Random Value output by name. Resolve
        # that socket directly so the generated group follows the current API.
        links.new(_output(random_scale, "Value", 0), uniform_scale.inputs[axis])
    return euler_rotation.outputs["Rotation"], uniform_scale.outputs[0]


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
        group, inp, prefix="Fiber Source", x=-1980, y=620, keep_partial=True,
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
    group["fbp_effect_contract_version"] = 2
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
        group, inp, prefix="Shard Source", x=-1920, y=620, keep_partial=True,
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
    group["fbp_effect_contract_version"] = 2
    return group


def _image_depth_metric(group, color_socket, custom_color_socket, mode_socket, *, prefix, x, y):
    """Return light, shadow, saturation or custom-map depth as one float field."""
    links = group.links
    luminance = _vector_math(group, "DOT_PRODUCT", f"{prefix} Luminance", x, y + 300, color_socket)
    luminance.inputs[1].default_value = (0.2126, 0.7152, 0.0722)
    shadows = _math(group, "SUBTRACT", f"{prefix} Shadow Depth", x + 220, y + 300, value_1=1.0, value_2=luminance.outputs["Value"])
    # Geometry node trees expose the function variant; ShaderNodeSeparateColor
    # is valid only in shader node trees in Blender 5.2.
    split = _node(group, "FunctionNodeSeparateColor", f"{prefix} RGB", x, y)
    try:
        split.mode = "RGB"
    except (AttributeError, TypeError, ValueError):
        pass
    max_rg = _math(group, "MAXIMUM", f"{prefix} Max RG", x + 220, y + 80, _output(split, "Red", 0), _output(split, "Green", 1))
    maximum = _math(group, "MAXIMUM", f"{prefix} Maximum", x + 440, y + 80, max_rg.outputs[0], _output(split, "Blue", 2))
    min_rg = _math(group, "MINIMUM", f"{prefix} Min RG", x + 220, y - 100, _output(split, "Red", 0), _output(split, "Green", 1))
    minimum = _math(group, "MINIMUM", f"{prefix} Minimum", x + 440, y - 100, min_rg.outputs[0], _output(split, "Blue", 2))
    saturation = _math(group, "SUBTRACT", f"{prefix} Saturation Depth", x + 660, y, maximum.outputs[0], minimum.outputs[0])
    custom_luminance = _vector_math(group, "DOT_PRODUCT", f"{prefix} Custom Depth", x, y - 300, custom_color_socket)
    custom_luminance.inputs[1].default_value = (0.2126, 0.7152, 0.0722)
    links.new(color_socket, split.inputs[0])
    selected = _select_float_style(
        group,
        mode_socket,
        (
            luminance.outputs["Value"],
            shadows.outputs[0],
            saturation.outputs[0],
            custom_luminance.outputs["Value"],
        ),
        prefix=f"{prefix} Depth Mode",
        x=x + 900,
        y=y,
    )
    return selected, luminance.outputs["Value"]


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
    links.new(inp.outputs["Geometry"], bbox.inputs["Geometry"])
    links.new(size.outputs[0], separate_size.inputs[0])
    links.new(grid_width.outputs[0], grid.inputs["Size X"])
    links.new(grid_height.outputs[0], grid.inputs["Size Y"])
    links.new(columns.outputs["Output"], grid.inputs["Vertices X"])
    links.new(rows.outputs["Output"], grid.inputs["Vertices Y"])
    links.new(grid.outputs["Mesh"], transform_grid.inputs["Geometry"])
    links.new(center.outputs[0], transform_grid.inputs["Translation"])
    links.new(transform_grid.outputs["Geometry"], points.inputs["Mesh"])

    position = _node(group, "GeometryNodeInputPosition", "Image Solids Point Position", 80, 40)
    separate_position = _node(group, "ShaderNodeSeparateXYZ", "Image Solids Position Components", 280, 40)
    separate_min = _node(group, "ShaderNodeSeparateXYZ", "Image Solids Bounds Minimum", 280, -140)
    u_offset = _math(group, "SUBTRACT", "Image Solids U Offset", 480, 80, separate_position.outputs["X"], separate_min.outputs["X"])
    v_offset = _math(group, "SUBTRACT", "Image Solids V Offset", 480, -60, separate_position.outputs["Y"], separate_min.outputs["Y"])
    u = _math(group, "DIVIDE", "Image Solids U", 680, 80, u_offset.outputs[0], safe_width.outputs[0])
    v = _math(group, "DIVIDE", "Image Solids V", 680, -60, v_offset.outputs[0], safe_height.outputs[0])
    uv = _node(group, "ShaderNodeCombineXYZ", "Image Solids UV", 880, 20)
    links.new(position.outputs["Position"], separate_position.inputs[0])
    links.new(bbox.outputs["Min"], separate_min.inputs[0])
    links.new(u.outputs[0], uv.inputs["X"])
    links.new(v.outputs[0], uv.inputs["Y"])

    image = _node(group, "GeometryNodeImageTexture", "Image Solids Source Image", 1080, 20)
    image["fbp_alpha_image_node"] = True
    try:
        image.extension = "EXTEND"
        image.interpolation = "Closest"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(uv.outputs[0], image.inputs["Vector"])
    depth_image = _node(group, "GeometryNodeImageTexture", "Image Solids Custom Depth", 1080, -220)
    try:
        depth_image.extension = "EXTEND"
        depth_image.interpolation = "Linear"
        depth_image.image_user.use_auto_refresh = True
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(inp.outputs["Depth Image"], depth_image.inputs["Image"])
    links.new(uv.outputs[0], depth_image.inputs["Vector"])
    visible = _math(group, "GREATER_THAN", "Image Solids Visible", 1300, -120, image.outputs["Alpha"], inp.outputs["Alpha Threshold"])

    depth_metric, source_luminance = _image_depth_metric(
        group, image.outputs["Color"], depth_image.outputs["Color"], inp.outputs["Depth Mode"],
        prefix="Image Solids", x=1300, y=40,
    )
    depth = _math(group, "MULTIPLY", "Image Solids Depth", 1510, 160, depth_metric, inp.outputs["Depth"])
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
    links.new(uv.outputs[0], noise.inputs["Vector"])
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
    links.new(uv.outputs[0], store_uv.inputs["Value"])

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
    links.new(inp.outputs["Geometry"], source_switch.inputs["True"])
    join = _node(group, "GeometryNodeJoinGeometry", "Image Solids Output", 2820, 380)
    links.new(source_switch.outputs["Output"], join.inputs["Geometry"])
    links.new(instance.outputs["Instances"], join.inputs["Geometry"])
    links.new(join.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_instancing_contract_version"] = 1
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


def _configure_voronoi(node, feature):
    """Configure a texture node defensively across supported Blender builds."""
    try:
        node.voronoi_dimensions = "3D"
        node.feature = feature
        node.distance = "EUCLIDEAN"
    except (AttributeError, TypeError, ValueError):
        pass
    return node


def _aspect_corrected_texture_coordinates(
    group,
    geometry_socket,
    uv_socket,
    correct_aspect_socket,
    overall_scale_socket,
    scale_x_socket,
    scale_y_socket,
    *,
    prefix,
    result_name,
    x,
    y,
):
    """Return UV coordinates with world-shape aspect correction and X/Y trim."""
    links = group.links
    bounds = _node(group, "GeometryNodeBoundBox", f"{prefix} Texture Bounds", x, y + 320)
    size = _vector_math(group, "SUBTRACT", f"{prefix} Texture Size", x + 220, y + 320, bounds.outputs["Max"], bounds.outputs["Min"])
    separate = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Texture Dimensions", x + 440, y + 320)
    safe_x = _math(group, "MAXIMUM", f"{prefix} Safe Texture Width", x + 660, y + 400, value_1=separate.outputs["X"], value_2=1.0e-6)
    safe_y = _math(group, "MAXIMUM", f"{prefix} Safe Texture Height", x + 660, y + 280, value_1=separate.outputs["Y"], value_2=1.0e-6)
    minimum = _math(group, "MINIMUM", f"{prefix} Texture Minimum Dimension", x + 880, y + 340, safe_x.outputs[0], safe_y.outputs[0])
    aspect_x = _math(group, "DIVIDE", f"{prefix} Texture Aspect X", x + 1100, y + 400, safe_x.outputs[0], minimum.outputs[0])
    aspect_y = _math(group, "DIVIDE", f"{prefix} Texture Aspect Y", x + 1100, y + 280, safe_y.outputs[0], minimum.outputs[0])
    auto_vector = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Automatic Texture Aspect", x + 1320, y + 360)
    auto_vector.inputs["Z"].default_value = 1.0
    aspect_switch = _node(group, "GeometryNodeSwitch", f"{prefix} Use Automatic Texture Aspect", x + 1540, y + 260)
    aspect_switch.input_type = "VECTOR"
    aspect_switch.inputs["False"].default_value = (1.0, 1.0, 1.0)
    manual_vector = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Manual Texture Scale", x + 1320, y + 80)
    manual_vector.inputs["Z"].default_value = 1.0
    combined = _vector_math(group, "MULTIPLY", f"{prefix} Texture Scale Vector", x + 1760, y + 180, aspect_switch.outputs["Output"], manual_vector.outputs[0])
    scaled_uv = _vector_math(group, "MULTIPLY", f"{prefix} Aspect Corrected UV", x + 1980, y, uv_socket, combined.outputs[0])
    overall = _vector_math(group, "SCALE", result_name, x + 2200, y, value_1=scaled_uv.outputs[0], value_4=overall_scale_socket)

    links.new(geometry_socket, bounds.inputs["Geometry"])
    links.new(size.outputs[0], separate.inputs[0])
    links.new(aspect_x.outputs[0], auto_vector.inputs["X"])
    links.new(aspect_y.outputs[0], auto_vector.inputs["Y"])
    links.new(correct_aspect_socket, aspect_switch.inputs["Switch"])
    links.new(auto_vector.outputs[0], aspect_switch.inputs["True"])
    links.new(scale_x_socket, manual_vector.inputs["X"])
    links.new(scale_y_socket, manual_vector.inputs["Y"])
    return overall.outputs[0]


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
    group["fbp_effect_contract_version"] = 2
    group["fbp_image_geometry_contract_version"] = 1
    return group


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

    # Build Crystal in two topology stages. The first stage is one level below
    # the requested quality and is cheap enough to classify the painted alpha.
    # Only the visible region plus its blur halo is refined back to the requested
    # edge density. Transparent canvas therefore stops multiplying the cost of
    # every downstream image, blur and Voronoi field.
    coarse_offset = _math(group, "SUBTRACT", "Crystal Coarse Offset", -5060, 420, value_1=inp.outputs["Subdivision"], value_2=1.0)
    coarse_level = _math(group, "MAXIMUM", "Crystal Coarse Level", -4840, 420, value_1=coarse_offset.outputs[0], value_2=0.0)
    coarse_mesh = _aspect_remesh(
        group, inp.outputs["Geometry"], coarse_level.outputs[0],
        # Catmull-Clark rounds an all-quad volume more evenly and with fewer
        # faces; aspect balancing solves the stretched-cell problem upstream.
        prefix="Crystal", x=-4600, y=720, triangulate=False,
    )
    named_uv = _node(group, "GeometryNodeInputNamedAttribute", "Crystal UVMap", -1900, 100)
    named_uv.data_type = "FLOAT_VECTOR"
    named_uv.inputs["Name"].default_value = "UVMap"
    source = _node(group, "GeometryNodeImageTexture", "Crystal Source Image", -1660, 140)
    source["fbp_alpha_image_node"] = True
    source["fbp_plane_uv_source_image_node"] = True
    try:
        source.extension = "EXTEND"
        source.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass
    links.new(named_uv.outputs["Attribute"], source.inputs["Vector"])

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
    links.new(named_uv.outputs["Attribute"], influence_image.inputs["Vector"])
    links.new(inp.outputs["Invert Influence"], influence_invert.inputs["Switch"])
    links.new(influence_high.outputs[0], influence_invert.inputs["False"])
    links.new(influence_inverse.outputs[0], influence_invert.inputs["True"])
    links.new(inp.outputs["Use Influence Map"], influence_use.inputs["Switch"])
    links.new(influence_invert.outputs["Output"], influence_use.inputs["True"])

    alpha_visible = _math(group, "GREATER_THAN", "Crystal Exact Alpha Cutoff", -1420, 120, source.outputs["Alpha"], inp.outputs["Alpha Threshold"])

    active_edge_profile = _math(group, "MAXIMUM", "Crystal Active Edge Profile", -2340, -220, inp.outputs["Roundness"], inp.outputs["Edge Pinning"])
    halo_roundness = _math(group, "MULTIPLY", "Crystal Active Halo Passes", -2120, -220, inp.outputs["Blur Iterations"], active_edge_profile.outputs[0])
    halo_iterations = _math(group, "ADD", "Crystal Edge Halo Passes", -1900, -220, value_1=halo_roundness.outputs[0], value_2=1.0)
    halo_blur = _node(group, "GeometryNodeBlurAttribute", "Crystal Alpha Edge Halo", -1660, -220)
    halo_blur.data_type = "FLOAT"
    try:
        halo_blur.domain = "POINT"
    except (AttributeError, TypeError, ValueError):
        pass
    outside_halo = _math(group, "LESS_THAN", "Crystal Outside Edge Halo", -1420, -220, value_1=halo_blur.outputs["Value"], value_2=1.0e-6)
    coarse_cut = _node(group, "GeometryNodeDeleteGeometry", "Cull Transparent Crystal Canvas", -1180, 500)
    coarse_cut.domain = "FACE"
    has_detail = _math(group, "GREATER_THAN", "Crystal Has Edge Detail", -1180, 260, value_1=inp.outputs["Subdivision"], value_2=0.0)
    silhouette_detail = _math(group, "ADD", "Crystal Silhouette Detail Level", -940, 260, has_detail.outputs[0], inp.outputs["Silhouette Detail"])
    adaptive_detail = _node(group, "GeometryNodeSubdivideMesh", "Refine Crystal Alpha Region", -940, 500)
    links.new(alpha_visible.outputs[0], halo_blur.inputs["Value"])
    links.new(halo_iterations.outputs[0], halo_blur.inputs["Iterations"])
    links.new(coarse_mesh, coarse_cut.inputs["Geometry"])
    links.new(outside_halo.outputs[0], coarse_cut.inputs["Selection"])
    links.new(coarse_cut.outputs["Geometry"], adaptive_detail.inputs["Mesh"])
    links.new(silhouette_detail.outputs[0], adaptive_detail.inputs["Level"])
    remeshed = adaptive_detail.outputs["Mesh"]

    influence_visible = _math(group, "GREATER_THAN", "Crystal Influence Region", -1660, -360, value_1=effective_influence.outputs[0], value_2=1.0e-6)
    exact_region = _math(group, "MULTIPLY", "Crystal Exact Effect Region", -1420, -360, alpha_visible.outputs[0], influence_visible.outputs[0])
    blur = _node(group, "GeometryNodeBlurAttribute", "Crystal Edge Distance Blur", -1420, -80)
    blur.data_type = "FLOAT"
    try:
        blur.domain = "POINT"
    except (AttributeError, TypeError, ValueError):
        pass
    distance_double = _math(group, "MULTIPLY", "Crystal Edge Distance Double", -1180, -80, value_1=blur.outputs["Value"], value_2=2.0)
    distance_center = _math(group, "SUBTRACT", "Crystal Edge Distance Center", -940, -80, value_1=distance_double.outputs[0], value_2=1.0)
    distance_low = _math(group, "MAXIMUM", "Crystal Edge Distance Minimum", -700, -80, value_1=distance_center.outputs[0], value_2=0.0)
    edge_distance = _math(group, "MINIMUM", "Crystal Edge Distance", -460, -80, value_1=distance_low.outputs[0], value_2=1.0)
    maximum_roundness = _math(group, "POWER", "Crystal Maximum Roundness", -1180, -320, value_1=edge_distance.outputs[0], value_2=2.2)
    inverse_roundness = _math(group, "SUBTRACT", "Crystal Flat Weight", -940, -420, value_1=1.0, value_2=inp.outputs["Roundness"])
    flat_depth = _math(group, "MULTIPLY", "Crystal Flat Depth", -700, -360, value_2=inverse_roundness.outputs[0])
    curved_depth = _math(group, "MULTIPLY", "Crystal Curved Depth", -700, -220, maximum_roundness.outputs[0], inp.outputs["Roundness"])
    rounded_depth = _math(group, "ADD", "Crystal Rounded Depth", -460, -160, flat_depth.outputs[0], curved_depth.outputs[0])
    has_roundness = _math(group, "GREATER_THAN", "Crystal Has Roundness", -460, -360, value_1=inp.outputs["Roundness"], value_2=1.0e-6)
    roundness_switch = _node(group, "GeometryNodeSwitch", "Crystal Flat or Rounded", -220, -160)
    roundness_switch.input_type = "FLOAT"
    roundness_switch.inputs["False"].default_value = 1.0
    edge_missing = _math(group, "SUBTRACT", "Crystal Edge Missing", 20, -200, value_1=1.0, value_2=edge_distance.outputs[0])
    edge_pin_amount = _math(group, "MULTIPLY", "Crystal Edge Pin Amount", 260, -200, edge_missing.outputs[0], inp.outputs["Edge Pinning"])
    edge_pin_profile = _math(group, "SUBTRACT", "Crystal Edge Pin Profile", 500, -200, value_1=1.0, value_2=edge_pin_amount.outputs[0])
    body_profile = _math(group, "MINIMUM", "Crystal Attached Body Profile", 740, -160, roundness_switch.outputs["Output"], edge_pin_profile.outputs[0])
    body_influence = _math(group, "MULTIPLY", "Crystal Masked Body Profile", 980, -160, body_profile.outputs[0], effective_influence.outputs[0])
    links.new(exact_region.outputs[0], blur.inputs["Value"])
    links.new(inp.outputs["Blur Iterations"], blur.inputs["Iterations"])
    flat_depth.inputs[0].default_value = 1.0
    links.new(has_roundness.outputs[0], roundness_switch.inputs["Switch"])
    links.new(rounded_depth.outputs[0], roundness_switch.inputs["True"])

    coordinate_scale = _aspect_corrected_texture_coordinates(
        group,
        inp.outputs["Geometry"],
        named_uv.outputs["Attribute"],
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

    store_color = _node(group, "GeometryNodeStoreNamedAttribute", "Store Crystal Source Color", -1180, 540)
    store_color.data_type = "FLOAT_COLOR"
    store_color.domain = "POINT"
    store_color.inputs["Name"].default_value = "fbp_crystal_color"
    store_depth = _node(group, "GeometryNodeStoreNamedAttribute", "Store Crystal Alpha Depth", -700, 540)
    store_depth.data_type = "FLOAT"
    store_depth.domain = "POINT"
    store_depth.inputs["Name"].default_value = "fbp_crystal_depth"
    store_influence = _node(group, "GeometryNodeStoreNamedAttribute", "Store Crystal Influence", -460, 540)
    store_influence.data_type = "FLOAT"
    store_influence.domain = "POINT"
    store_influence.inputs["Name"].default_value = "fbp_crystal_influence"
    store_pattern = _node(group, "GeometryNodeStoreNamedAttribute", "Store Crystal Pattern", -460, 540)
    store_pattern.data_type = "FLOAT"
    store_pattern.domain = "POINT"
    store_pattern.inputs["Name"].default_value = "fbp_crystal_pattern"
    links.new(remeshed, store_color.inputs["Geometry"])
    links.new(source.outputs["Color"], store_color.inputs["Value"])
    # The exact cutoff owns visibility. The AO-like edge-distance profile and
    # painted influence are stored independently; neither can reintroduce a
    # source-alpha opacity fade around the silhouette.
    links.new(store_color.outputs["Geometry"], store_depth.inputs["Geometry"])
    links.new(body_influence.outputs[0], store_depth.inputs["Value"])
    links.new(store_depth.outputs["Geometry"], store_influence.inputs["Geometry"])
    links.new(effective_influence.outputs[0], store_influence.inputs["Value"])
    links.new(store_influence.outputs["Geometry"], store_pattern.inputs["Geometry"])
    links.new(pattern, store_pattern.inputs["Value"])

    set_position = _node(group, "GeometryNodeSetPosition", "Shape Crystal From Alpha", -180, 540)
    transparent = _math(group, "LESS_THAN", "Crystal Outside Exact Alpha", 60, 160, value_1=alpha_visible.outputs[0], value_2=0.5)
    delete = _node(group, "GeometryNodeDeleteGeometry", "Cut Crystal Silhouette", 80, 540)
    delete.domain = "FACE"
    links.new(store_pattern.outputs["Geometry"], set_position.inputs["Geometry"])
    links.new(depth_vector.outputs[0], set_position.inputs["Offset"])
    links.new(set_position.outputs["Geometry"], delete.inputs["Geometry"])
    links.new(transparent.outputs[0], delete.inputs["Selection"])

    back_amount = _math(group, "MULTIPLY", "Crystal Back Thickness", 320, 120, value_1=inp.outputs["Thickness"], value_2=-1.0)
    back_vector = _node(group, "ShaderNodeCombineXYZ", "Crystal Back Vector", 540, 120)
    extrude = _node(group, "GeometryNodeExtrudeMesh", "Close Crystal Volume", 340, 540)
    extrude.mode = "FACES"
    # The alpha silhouette is a single surface region. Per-face extrusion would
    # turn its subdivision grid into thousands of hidden cubes before the
    # Subdivision Surface node, producing the reported tiled/faceted result.
    individual = _input(extrude, "Individual")
    if individual is not None:
        individual.default_value = False
    # Keep the back shell at a uniform thickness.  Masking it to zero would
    # collapse the two caps onto each other in black influence-map regions and
    # create coincident faces.  The influence map controls the front relief and
    # the optical material there; a requested closed volume remains watertight.
    links.new(back_amount.outputs[0], back_vector.inputs["Z"])
    links.new(delete.outputs["Geometry"], extrude.inputs["Mesh"])
    links.new(back_vector.outputs[0], extrude.inputs["Offset"])

    # Preserve the original displaced alpha surface as the front cap. The
    # extrusion supplies only the opposite cap and silhouette walls; flipping
    # its Top selection and welding the rim makes a clean closed crystal volume
    # before Catmull-Clark subdivision is evaluated.
    flip_back = _node(group, "GeometryNodeFlipFaces", "Orient Crystal Back Cap", 600, 540)
    links.new(extrude.outputs["Mesh"], flip_back.inputs["Mesh"])
    links.new(extrude.outputs["Top"], flip_back.inputs["Selection"])
    join_volume = _node(group, "GeometryNodeJoinGeometry", "Assemble Crystal Volume", 840, 540)
    links.new(delete.outputs["Geometry"], join_volume.inputs["Geometry"])
    links.new(flip_back.outputs["Mesh"], join_volume.inputs["Geometry"])
    merge_rim = _node(group, "GeometryNodeMergeByDistance", "Weld Crystal Rim", 1080, 540)
    merge_rim.inputs["Distance"].default_value = 1.0e-6
    links.new(join_volume.outputs["Geometry"], merge_rim.inputs["Geometry"])

    has_volume = _math(group, "GREATER_THAN", "Crystal Has Back Volume", 1080, 280, value_1=inp.outputs["Thickness"], value_2=1.0e-6)
    volume_switch = _node(group, "GeometryNodeSwitch", "Crystal Surface or Volume", 1320, 540)
    volume_switch.input_type = "GEOMETRY"
    links.new(has_volume.outputs[0], volume_switch.inputs["Switch"])
    links.new(delete.outputs["Geometry"], volume_switch.inputs["False"])
    links.new(merge_rim.outputs["Geometry"], volume_switch.inputs["True"])

    surface_subdivision = _node(group, "GeometryNodeSubdivisionSurface", "Round Crystal Surface", 1560, 540)
    links.new(volume_switch.outputs["Output"], surface_subdivision.inputs["Mesh"])
    links.new(inp.outputs["Surface Subdivision"], surface_subdivision.inputs["Level"])
    material = _node(group, "GeometryNodeSetMaterial", "Crystal Material", 1800, 540)
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Crystal Smooth Shading", 2040, 540)
    links.new(surface_subdivision.outputs["Mesh"], material.inputs["Geometry"])
    links.new(inp.outputs["Crystal Material"], material.inputs["Material"])
    links.new(material.outputs["Geometry"], smooth.inputs["Mesh"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Mesh"], out.inputs["Geometry"])
    group["fbp_crystal_contract_version"] = 10
    group["fbp_image_geometry_contract_version"] = 2
    return group


def _create_surface_conform(name):
    """Conform a subdivided plane to the nearest points of a target mesh."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Target", "INPUT", "NodeSocketObject")
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=3, minimum=0, maximum=8)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Offset", "INPUT", "NodeSocketFloat", default=0.002, minimum=-10.0, maximum=10.0)
    _socket(group, "Max Distance", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.0, maximum=100000.0)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=True)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    remeshed = _aspect_remesh(
        group, inp.outputs["Geometry"], inp.outputs["Subdivision"],
        prefix="Surface Conform", x=-4600, y=620, triangulate=True,
    )
    target = _node(group, "GeometryNodeObjectInfo", "Surface Conform Target", -1120, -80)
    try:
        target.transform_space = "RELATIVE"
    except (AttributeError, TypeError, ValueError):
        pass
    position = _node(group, "GeometryNodeInputPosition", "Surface Conform Source Position", -880, 40)
    sample_position = _node(group, "GeometryNodeSampleNearestSurface", "Sample Closest Target Position", -640, 80)
    sample_position.data_type = "FLOAT_VECTOR"
    target_size = _node(group, "GeometryNodeAttributeDomainSize", "Surface Conform Target Size", -640, -180)
    normal = _node(group, "GeometryNodeInputNormal", "Conformed Surface Normal", 900, -180)

    links.new(inp.outputs["Target"], target.inputs["Object"])
    links.new(target.outputs["Geometry"], sample_position.inputs["Mesh"])
    links.new(position.outputs["Position"], sample_position.inputs["Value"])
    links.new(position.outputs["Position"], sample_position.inputs["Sample Position"])
    links.new(target.outputs["Geometry"], target_size.inputs["Geometry"])

    delta = _vector_math(group, "SUBTRACT", "Surface Conform Delta", -400, 80, sample_position.outputs["Value"], position.outputs["Position"])
    influence = _vector_math(group, "SCALE", "Surface Conform Influence", -180, 80, value_1=delta.outputs[0], value_4=inp.outputs["Factor"])
    blended = _vector_math(group, "ADD", "Surface Conform Position", 40, 80, position.outputs["Position"], influence.outputs[0])
    distance = _vector_math(group, "DISTANCE", "Surface Conform Distance", -400, -180, sample_position.outputs["Value"], position.outputs["Position"])

    within_distance = _math(group, "LESS_THAN", "Surface Conform Within Distance", -180, -260, distance.outputs["Value"], inp.outputs["Max Distance"])
    has_target_faces = _math(group, "GREATER_THAN", "Surface Conform Has Target Faces", -180, -400, value_1=_output(target_size, "Face Count", 2), value_2=0.5)
    valid = _node(group, "FunctionNodeBooleanMath", "Surface Conform Valid", 40, -260)
    valid.operation = "AND"
    links.new(has_target_faces.outputs[0], valid.inputs[0])
    links.new(within_distance.outputs[0], valid.inputs[1])

    set_position = _node(group, "GeometryNodeSetPosition", "Conform To Surface", 280, 300)
    normal_offset = _vector_math(group, "SCALE", "Surface Conform Normal Offset", 500, -140, value_1=normal.outputs["Normal"], value_4=inp.outputs["Offset"])
    offset_position = _node(group, "GeometryNodeSetPosition", "Offset Conformed Surface", 720, 300)
    smooth = _node(group, "GeometryNodeSetShadeSmooth", "Smooth Conformed Surface", 960, 300)
    links.new(remeshed, set_position.inputs["Geometry"])
    links.new(valid.outputs[0], set_position.inputs["Selection"])
    links.new(blended.outputs[0], set_position.inputs["Position"])
    links.new(set_position.outputs["Geometry"], offset_position.inputs["Geometry"])
    links.new(valid.outputs[0], offset_position.inputs["Selection"])
    links.new(normal_offset.outputs[0], offset_position.inputs["Offset"])
    links.new(offset_position.outputs["Geometry"], smooth.inputs["Geometry"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_surface_conform_contract_version"] = 2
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


def _normalized_plane_position(group, geometry_socket, *, prefix, x, y):
    """Return aspect-preserving centered coordinates for a planar geometry field."""
    bounds = _node(group, "GeometryNodeBoundBox", f"{prefix} Bounds", x, y)
    size = _vector_math(group, "SUBTRACT", f"{prefix} Size", x + 200, y - 80, bounds.outputs["Max"], bounds.outputs["Min"])
    center_sum = _vector_math(group, "ADD", f"{prefix} Center Sum", x + 200, y + 80, bounds.outputs["Max"], bounds.outputs["Min"])
    center = _vector_math(group, "SCALE", f"{prefix} Center", x + 400, y + 80, center_sum.outputs[0])
    center.inputs["Scale"].default_value = 0.5
    position = _node(group, "GeometryNodeInputPosition", f"{prefix} Position", x + 200, y + 240)
    centered = _vector_math(group, "SUBTRACT", f"{prefix} Centered", x + 600, y + 180, position.outputs["Position"], center.outputs[0])
    diagonal = _vector_math(group, "LENGTH", f"{prefix} Diagonal", x + 400, y - 100, size.outputs[0])
    safe_diagonal = _math(group, "MAXIMUM", f"{prefix} Safe Diagonal", x + 600, y - 100, value_1=diagonal.outputs["Value"], value_2=0.0001)
    reciprocal = _math(group, "DIVIDE", f"{prefix} Normalize Scale", x + 800, y - 100, value_1=1.0, value_2=safe_diagonal.outputs[0])
    normalized = _vector_math(group, "SCALE", f"{prefix} Normalized Position", x + 1000, y + 160, centered.outputs[0])
    links = group.links
    links.new(geometry_socket, bounds.inputs["Geometry"])
    links.new(reciprocal.outputs[0], normalized.inputs["Scale"])
    return normalized.outputs["Vector"]


def _select_float_style(group, style_socket, candidates, *, prefix, x, y):
    """Select one float field with Blender's compact lazy index switch."""
    candidates = tuple(candidates or ())
    if not candidates:
        return None
    switch = _node(group, "GeometryNodeIndexSwitch", prefix, x, y)
    switch.data_type = "FLOAT"
    while len(switch.index_switch_items) < len(candidates):
        switch.index_switch_items.new()
    while len(switch.index_switch_items) > len(candidates):
        switch.index_switch_items.remove(switch.index_switch_items[-1])
    group.links.new(style_socket, switch.inputs[0])
    for index, candidate in enumerate(candidates, 1):
        group.links.new(candidate, switch.inputs[index])
    return switch.outputs[0]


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
    _socket(group, "Subdivision", "INPUT", "NodeSocketInt", default=3, minimum=0, maximum=7)
    _socket(group, "Pattern", "INPUT", "NodeSocketInt", default=0, minimum=0, maximum=2)
    _socket(group, "Gap", "INPUT", "NodeSocketFloat", default=0.08, minimum=0.0, maximum=0.95)
    _socket(group, "Thickness", "INPUT", "NodeSocketFloat", default=0.02, minimum=-10.0, maximum=10.0)
    _socket(group, "Motion", "INPUT", "NodeSocketFloat", default=0.04, minimum=-10.0, maximum=10.0)
    _socket(group, "Frequency", "INPUT", "NodeSocketFloat", default=6.0, minimum=0.01, maximum=1000.0)
    _socket(group, "Phase", "INPUT", "NodeSocketFloat", default=0.0, minimum=-100000.0, maximum=100000.0)
    _socket(group, "Shade Smooth", "INPUT", "NodeSocketBool", default=False)
    _socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    inp, out = _group_io(group)
    links = group.links

    remeshed = _aspect_remesh(
        group, inp.outputs["Geometry"], inp.outputs["Subdivision"],
        prefix="Kinetic Tiles", x=-4600, y=680, triangulate=False,
    )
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
    links.new(extrude.outputs["Mesh"], smooth.inputs["Geometry"])
    links.new(inp.outputs["Shade Smooth"], smooth.inputs["Shade Smooth"])
    links.new(smooth.outputs["Geometry"], out.inputs["Geometry"])
    group["fbp_kinetic_tiles_contract_version"] = 2
    group["fbp_image_geometry_contract_version"] = 1
    return group


def _create_layered_echo(name):
    """Build a textured 3D array from shared, unrealized source instances."""
    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _socket(group, "Layers", "INPUT", "NodeSocketInt", default=8, minimum=1, maximum=512)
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
    links.new(instance.outputs["Instances"], out.inputs["Geometry"])
    group["fbp_instancing_contract_version"] = 1
    group["fbp_layered_echo_contract_version"] = 1
    return group


def _frame_stack_transform(group, index_socket, inp, *, prefix, x, y):
    """Return translation, rotation and scale sockets for one stack index."""
    links = group.links
    offset = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Step Offset", x, y + 200)
    links.new(inp.outputs["Offset X"], offset.inputs["X"])
    links.new(inp.outputs["Offset Y"], offset.inputs["Y"])
    links.new(inp.outputs["Spacing"], offset.inputs["Z"])
    translation = _vector_math(group, "SCALE", f"{prefix} Translation", x + 220, y + 200, offset.outputs[0])
    links.new(index_socket, translation.inputs["Scale"])

    euler = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Step Euler", x, y)
    links.new(inp.outputs["Rotation X"], euler.inputs["X"])
    links.new(inp.outputs["Rotation Y"], euler.inputs["Y"])
    links.new(inp.outputs["Twist"], euler.inputs["Z"])
    scaled_euler = _vector_math(group, "SCALE", f"{prefix} Euler", x + 220, y, euler.outputs[0])
    links.new(index_socket, scaled_euler.inputs["Scale"])
    rotation = _node(group, "FunctionNodeEulerToRotation", f"{prefix} Rotation", x + 440, y)
    links.new(scaled_euler.outputs[0], rotation.inputs["Euler"])

    scale_delta = _math(group, "MULTIPLY", f"{prefix} Scale Delta", x, y - 200, index_socket, inp.outputs["Scale Step"])
    scale_value = _math(group, "ADD", f"{prefix} Scale", x + 220, y - 200, value_1=scale_delta.outputs[0], value_2=1.0)
    safe_scale = _math(group, "MAXIMUM", f"{prefix} Safe Scale", x + 440, y - 200, value_1=scale_value.outputs[0], value_2=0.01)
    scale = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Scale Vector", x + 660, y - 200)
    for axis in ("X", "Y", "Z"):
        links.new(safe_scale.outputs[0], scale.inputs[axis])
    return translation.outputs["Vector"], rotation.outputs["Rotation"], safe_scale.outputs[0], scale.outputs[0]


def _frame_stack_opacity(group, inp, index_socket, last_index_socket, *, prefix, x, y):
    """Front/back opacity times depth fade for slice ``index_socket``."""
    links = group.links
    is_front = _math(group, "LESS_THAN", f"{prefix} Is Front", x, y, index_socket, inp.outputs["Front Slices"])
    opacity = _node(group, "GeometryNodeSwitch", f"{prefix} Opacity", x + 220, y)
    opacity.input_type = "FLOAT"
    links.new(is_front.outputs[0], opacity.inputs["Switch"])
    links.new(inp.outputs["Back Opacity"], opacity.inputs["False"])
    links.new(inp.outputs["Front Opacity"], opacity.inputs["True"])
    span = _math(group, "MAXIMUM", f"{prefix} Depth Span", x, y - 200, value_1=last_index_socket, value_2=1.0)
    depth = _math(group, "DIVIDE", f"{prefix} Depth Position", x + 220, y - 200, index_socket, span.outputs[0])
    loss = _math(group, "MULTIPLY", f"{prefix} Depth Loss", x + 440, y - 200, depth.outputs[0], inp.outputs["Depth Fade"])
    keep = _math(group, "SUBTRACT", f"{prefix} Depth Keep", x + 660, y - 200, value_1=1.0, value_2=loss.outputs[0])
    result = _math(group, "MULTIPLY", f"{prefix} Slice Opacity", x + 880, y, opacity.outputs["Output"], keep.outputs[0])
    result.use_clamp = True
    return result.outputs[0]


def _frame_stack_position(group, inp, index_socket, *, prefix, x, y):
    """Playback position of slice ``index_socket`` and whether it exists.

    Fixed Start reads the position the runtime computed for Start Frame.
    Looping layers wrap around the cycle; otherwise a position before the
    first frame or past the last one stays empty.
    """
    links = group.links
    base = _node(group, "GeometryNodeSwitch", f"{prefix} Base Position", x, y)
    base.input_type = "INT"
    links.new(inp.outputs["Fixed Start"], base.inputs["Switch"])
    links.new(inp.outputs["Stack Position"], base.inputs["False"])
    links.new(inp.outputs["Start Position"], base.inputs["True"])
    delta = _math(group, "MULTIPLY", f"{prefix} Frame Delta", x, y - 200, index_socket, inp.outputs["Frame Step"])
    position = _math(group, "SUBTRACT", f"{prefix} Position", x + 220, y, base.outputs["Output"], delta.outputs[0])
    has_cycle = _math(group, "GREATER_THAN", f"{prefix} Has Cycle", x + 220, y - 400, value_1=inp.outputs["Cycle Length"], value_2=0.5)
    safe_cycle = _math(group, "MAXIMUM", f"{prefix} Safe Cycle", x + 220, y - 600, value_1=inp.outputs["Cycle Length"], value_2=1.0)
    wrapped = _math(group, "FLOORED_MODULO", f"{prefix} Wrapped", x + 440, y - 200, position.outputs[0], safe_cycle.outputs[0])
    wrap_on = _math(group, "MULTIPLY", f"{prefix} Wrap On", x + 440, y - 400, inp.outputs["Loop"], has_cycle.outputs[0])
    q = _node(group, "GeometryNodeSwitch", f"{prefix} Cycle Position", x + 660, y)
    q.input_type = "FLOAT"
    links.new(wrap_on.outputs[0], q.inputs["Switch"])
    links.new(position.outputs[0], q.inputs["False"])
    links.new(wrapped.outputs[0], q.inputs["True"])
    after_start = _math(group, "GREATER_THAN", f"{prefix} After Start", x + 880, y - 200, value_1=q.outputs["Output"], value_2=-0.5)
    before_end = _math(group, "LESS_THAN", f"{prefix} Before End", x + 880, y - 400, q.outputs["Output"], inp.outputs["Cycle Length"])
    open_end = _math(group, "SUBTRACT", f"{prefix} Open End", x + 880, y - 600, value_1=1.0, value_2=has_cycle.outputs[0])
    in_end = _math(group, "MAXIMUM", f"{prefix} In End", x + 1100, y - 400, before_end.outputs[0], open_end.outputs[0])
    in_range = _math(group, "MULTIPLY", f"{prefix} In Range", x + 1320, y - 300, after_start.outputs[0], in_end.outputs[0])
    return q.outputs["Output"], in_range.outputs[0]


def _frame_stack_socket_subtype(socket, subtype):
    try:
        socket.subtype = subtype
    except (AttributeError, TypeError, ValueError):
        pass


# Inputs the runtime writes on every sync. They are hidden from the
# Modifiers panel: the artist edits the inputs above them.
FBP_FRAME_STACK_RUNTIME_INPUTS = (
    "Stack Material", "Source Frame", "Stack Position", "Start Position",
    "Cycle Length", "Loop", "Use Atlas", "Atlas Columns", "Atlas Rows",
    "Atlas Width", "Atlas Height", "Cell Width", "Cell Height", "Table Rows",
)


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
    links.new(inp.outputs["Geometry"], proto.inputs["Geometry"])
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
    links.new(store_rect.outputs["Geometry"], store_opacity.inputs["Geometry"])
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
    links.new(realize.outputs["Geometry"], atlas_flag.inputs["Geometry"])
    # The material reads the plane UV from its own attribute. UVMap itself is
    # pointed into the slice's atlas cell, so Solid view in Texture color mode,
    # which draws the active image through UVMap, shows each slice's drawing
    # instead of the whole atlas.
    slice_uv = _node(group, "GeometryNodeInputNamedAttribute", "Frame Stack Slice UV", 3340, ay - 400)
    slice_uv.data_type = "FLOAT_VECTOR"
    slice_uv.inputs["Name"].default_value = "UVMap"
    keep_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Frame Stack Plane UV", 3560, ay)
    keep_uv.data_type = "FLOAT2"
    keep_uv.domain = "CORNER"
    keep_uv.inputs["Name"].default_value = "fbp_frame_stack_uv"
    links.new(atlas_flag.outputs["Geometry"], keep_uv.inputs["Geometry"])
    links.new(slice_uv.outputs["Attribute"], keep_uv.inputs["Value"])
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
    links.new(slice_uv.outputs["Attribute"], clamped_uv.inputs[0])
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
    atlas_slices = atlas_uv.outputs["Geometry"]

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
    links.new(slice_material.outputs["Geometry"], join.inputs["Geometry"])
    links.new(outline_switch.outputs["Output"], join.inputs["Geometry"])
    links.new(join.outputs["Geometry"], out.inputs["Geometry"])
    out.location = (4700, 400)
    group["fbp_hidden_inputs"] = list(FBP_FRAME_STACK_RUNTIME_INPUTS)
    group["fbp_frame_stack_contract_version"] = 5
    group["fbp_effect_contract_version"] = 5
    return group


def _random_range(node, low, high):
    """Set the active Min/Max pair of a Random Value node for its data type."""
    mins = [s for s in node.inputs if s.name == "Min" and s.enabled]
    maxs = [s for s in node.inputs if s.name == "Max" and s.enabled]
    mins[0].default_value = low
    maxs[0].default_value = high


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
    bounds = _node(group, "GeometryNodeBoundBox", "Yarn Bounds", X, 600)
    L(inp.outputs["Geometry"], bounds.inputs["Geometry"])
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
    L(shift.outputs[0], base_offset.inputs["X"]); L(lift.outputs[0], base_offset.inputs["Z"])
    total_offset = _vector_math(group, "ADD", "Yarn Grid Placement", X + 3740, 600)
    L(base_offset.outputs[0], total_offset.inputs[0]); L(center_half.outputs[0], total_offset.inputs[1])
    place = _node(group, "GeometryNodeSetPosition", "Place Yarn Stitches", X + 3960, 900)
    L(points.outputs["Points"], place.inputs["Geometry"]); L(total_offset.outputs[0], place.inputs["Offset"])

    # Colour and alpha from the plane: UV of the nearest plane point.
    uv_attr = _node(group, "GeometryNodeInputNamedAttribute", "Yarn Plane UV", X + 3960, 1200)
    uv_attr.data_type = "FLOAT_VECTOR"; uv_attr.inputs["Name"].default_value = "UVMap"
    sample = _node(group, "GeometryNodeSampleNearestSurface", "Yarn Sample UV", X + 4180, 1200)
    sample.data_type = "FLOAT_VECTOR"
    L(inp.outputs["Geometry"], sample.inputs["Mesh"]); L(uv_attr.outputs["Attribute"], sample.inputs["Value"])
    image = _node(group, "GeometryNodeImageTexture", "Yarn Source Image", X + 4400, 1200)
    image["fbp_alpha_image_node"] = True
    image.extension = "EXTEND"; image.interpolation = "Linear"
    L(sample.outputs["Value"], image.inputs["Vector"])
    transparent = _math(group, "LESS_THAN", "Yarn Transparent Stitch", X + 4620, 1100)
    L(image.outputs["Alpha"], transparent.inputs[0]); L(inp.outputs["Alpha Threshold"], transparent.inputs[1])
    store_uv = _node(group, "GeometryNodeStoreNamedAttribute", "Store Yarn UV", X + 4400, 900)
    store_uv.data_type = "FLOAT_VECTOR"; store_uv.domain = "POINT"; store_uv.inputs["Name"].default_value = "fbp_yarn_uv"
    L(place.outputs["Geometry"], store_uv.inputs["Geometry"]); L(sample.outputs["Value"], store_uv.inputs["Value"])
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
    L(store_shading.outputs["Geometry"], drop.inputs["Geometry"]); L(transparent.outputs[0], drop.inputs["Selection"])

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
    L(drop.outputs["Geometry"], instance.inputs["Points"]); L(material.outputs["Geometry"], instance.inputs["Instance"])
    L(rot.outputs[0], instance.inputs["Rotation"]); L(scale_value.outputs[0], instance.inputs["Scale"])

    plane_switch = _node(group, "GeometryNodeSwitch", "Yarn Show Plane", X + 6820, 1300)
    plane_switch.input_type = "GEOMETRY"
    L(inp.outputs["Show Plane"], plane_switch.inputs["Switch"]); L(inp.outputs["Geometry"], plane_switch.inputs["True"])
    join = _node(group, "GeometryNodeJoinGeometry", "Join Yarn", X + 7040, 900)
    join["fbp_preserve_unmasked_geometry"] = True
    L(plane_switch.outputs["Output"], join.inputs[0]); L(instance.outputs["Instances"], join.inputs[0])
    L(join.outputs[0], out.inputs["Geometry"])
    out.location = (X + 7260, 900)
    group["fbp_instancing_contract_version"] = 4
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
    link(_output(set_position, "Geometry", 0), _input(join, "Geometry", 0))
    link(_output(join, "Geometry", 0), out.inputs.get("Geometry"))

    group["fbp_quality_contract_version"] = 1
    group["fbp_alpha_geometry_contract_version"] = 2
    group["fbp_cutout_outline_version"] = 6
    return group


def _alpha_geometry_pixel_grid(group, group_input, *, prefix="Alpha Pixels", x=-1700, y=300):
    """Create an exact X-by-Y alpha sampling grid for pixel-defined cutouts."""
    links = group.links
    bounds = _node(group, "GeometryNodeBoundBox", f"{prefix} Bounds", x, y + 240)
    size = _vector_math(group, "SUBTRACT", f"{prefix} Size", x + 220, y + 240, bounds.outputs["Max"], bounds.outputs["Min"])
    size_xyz = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Size Axes", x + 430, y + 240)
    plus_x = _math(group, "ADD", f"{prefix} Vertices X", x + 220, y - 20, value_1=group_input.outputs["Pixels X"], value_2=1.0)
    plus_y = _math(group, "ADD", f"{prefix} Vertices Y", x + 220, y - 150, value_1=group_input.outputs["Pixels Y"], value_2=1.0)
    grid = _node(group, "GeometryNodeMeshGrid", f"{prefix} Grid", x + 650, y + 100)
    store_uv = _node(
        group,
        "GeometryNodeStoreNamedAttribute",
        f"{prefix} Store UVMap",
        x + 880,
        y + 150,
    )
    try:
        # Keep this as a real UV attribute. Using FLOAT_VECTOR changes the
        # existing plane UVMap from FLOAT2 to a generic 3D vector when the
        # branches are joined, so image materials sample the transparent edge.
        store_uv.data_type = "FLOAT2"
        store_uv.domain = "CORNER"
    except (AttributeError, TypeError, ValueError):
        pass
    uv_name = _input(store_uv, "Name")
    if uv_name is not None:
        uv_name.default_value = "UVMap"
    image_texture = _node(group, "GeometryNodeImageTexture", f"{prefix} Image", x + 880, y - 250)
    image_texture["fbp_alpha_image_node"] = True
    try:
        image_texture.extension = "EXTEND"
        image_texture.interpolation = "Linear"
    except (AttributeError, TypeError, ValueError):
        pass
    transparent = _math(group, "LESS_THAN", f"{prefix} Transparent", x + 1110, y - 170, image_texture.outputs["Alpha"], group_input.outputs["Alpha Threshold"])
    delete = _node(group, "GeometryNodeDeleteGeometry", f"{prefix} Delete Transparent", x + 1330, y + 80)
    try:
        delete.domain = "FACE"
    except (AttributeError, TypeError, ValueError):
        pass

    links.new(group_input.outputs["Geometry"], bounds.inputs["Geometry"])
    links.new(size.outputs[0], size_xyz.inputs[0])
    links.new(size_xyz.outputs["X"], grid.inputs["Size X"])
    links.new(size_xyz.outputs["Y"], grid.inputs["Size Y"])
    links.new(plus_x.outputs[0], grid.inputs["Vertices X"])
    links.new(plus_y.outputs[0], grid.inputs["Vertices Y"])
    links.new(grid.outputs["UV Map"], image_texture.inputs["Vector"])
    links.new(grid.outputs["Mesh"], store_uv.inputs["Geometry"])
    links.new(grid.outputs["UV Map"], store_uv.inputs["Value"])
    links.new(store_uv.outputs["Geometry"], delete.inputs["Geometry"])
    links.new(transparent.outputs[0], delete.inputs["Selection"])
    return delete.outputs["Geometry"], image_texture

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


class _Graph:
    """Small node-graph writer for the long sample-and-reduce effects below.

    Each call adds one node in a grid column and links any socket arguments;
    plain numbers become the input's default value.
    """

    def __init__(self, group, prefix, x=-1800, y=900, rows=24):
        self.group = group
        self.prefix = prefix
        self.x = x
        self.y = y
        self.rows = rows
        self.count = 0

    def _place(self):
        column, row = divmod(self.count, self.rows)
        self.count += 1
        return self.x + column * 190, self.y - row * 75

    def _feed(self, socket, value):
        if value is None:
            return
        if isinstance(value, (int, float)):
            socket.default_value = float(value)
        elif isinstance(value, tuple):
            socket.default_value = value
        else:
            self.group.links.new(value, socket)

    def math(self, operation, a, b=None, c=None, label=""):
        x, y = self._place()
        node = _math(self.group, operation, f"{self.prefix} {label or operation.title()} {self.count}", x, y)
        for index, value in enumerate((a, b, c)):
            self._feed(node.inputs[index], value)
        return node.outputs[0]

    def vector(self, operation, a, b=None, scale=None, label=""):
        x, y = self._place()
        node = _vector_math(self.group, operation, f"{self.prefix} {label or operation.title()} {self.count}", x, y)
        self._feed(node.inputs[0], a)
        self._feed(node.inputs[1], b)
        if scale is not None:
            self._feed(node.inputs["Scale"], scale)
        if operation in {"DOT_PRODUCT", "LENGTH", "DISTANCE"}:
            return node.outputs["Value"]
        return node.outputs["Vector"]

    def combine(self, x_value, y_value, z_value=0.0, label="Combine"):
        x, y = self._place()
        node = _node(self.group, "ShaderNodeCombineXYZ", f"{self.prefix} {label} {self.count}", x, y)
        for name, value in (("X", x_value), ("Y", y_value), ("Z", z_value)):
            self._feed(node.inputs[name], value)
        return node.outputs[0]

    def separate(self, vector, label="Separate"):
        x, y = self._place()
        node = _node(self.group, "ShaderNodeSeparateXYZ", f"{self.prefix} {label} {self.count}", x, y)
        self._feed(node.inputs[0], vector)
        return node.outputs["X"], node.outputs["Y"]

    def luma(self, color, label="Luminance"):
        x, y = self._place()
        node = _node(self.group, "ShaderNodeRGBToBW", f"{self.prefix} {label} {self.count}", x, y)
        self._feed(node.inputs[0], color)
        return node.outputs[0]

    def sample(self, uv, label="Sample"):
        x, y = self._place()
        node = _source_image_node(self.group, f"{self.prefix} {label} {self.count}", x, y)
        self._feed(node.inputs["Vector"], uv)
        return node.outputs["Color"], node.outputs["Alpha"]

    def clamp01(self, value, label="Clamp"):
        x, y = self._place()
        node = _math(self.group, "ADD", f"{self.prefix} {label} {self.count}", x, y, value_2=0.0)
        node.use_clamp = True
        self._feed(node.inputs[0], value)
        return node.outputs[0]

    def total(self, sockets, operation="ADD", vector=False):
        current = sockets[0]
        for socket in sockets[1:]:
            current = self.vector(operation, current, socket) if vector else self.math(operation, current, socket)
        return current

    def texel_offset(self, inp, pixel_vector, label="Texel Offset"):
        """Turn a source-pixel offset into a UV offset."""
        texel = self.combine(inp.outputs["Texel X"], inp.outputs["Texel Y"], 0.0, label="Texel")
        return self.vector("MULTIPLY", pixel_vector, texel, label=label)


def _sobel_gradient(group, inp, radius_socket, prefix, x, y):
    """Return the 3×3 Sobel luminance gradient (Gx, Gy) of the source image."""
    samples = {}
    positions = ((-1, 1), (0, 1), (1, 1), (-1, 0), (1, 0), (-1, -1), (0, -1), (1, -1))
    for index, (ox, oy) in enumerate(positions):
        samples[(ox, oy)] = _sample_source_luma(
            group, inp, radius_socket, ox, oy,
            f"{prefix} Sample {index}", x, y - index * 155,
        )
    gx = _weighted_scalar_sum(group, (
        (samples[(-1, 1)], -1), (samples[(-1, 0)], -2), (samples[(-1, -1)], -1),
        (samples[(1, 1)], 1), (samples[(1, 0)], 2), (samples[(1, -1)], 1),
    ), f"{prefix} Gx", x + 1120, y + 220)
    gy = _weighted_scalar_sum(group, (
        (samples[(-1, -1)], -1), (samples[(0, -1)], -2), (samples[(1, -1)], -1),
        (samples[(-1, 1)], 1), (samples[(0, 1)], 2), (samples[(1, 1)], 1),
    ), f"{prefix} Gy", x + 1120, y - 220)
    return gx, gy


_OIL_PAINT_STEPS = (1.0 / 3.0, 2.0 / 3.0, 1.0)


def _internal_helper_group(name, build):
    """Return a shared, image-free helper group used inside a large effect.

    Blender revalidates the whole node tree after every node, link or default
    value written from Python, so one 500-node graph took about two seconds to
    build on first use. Repeated math moved into a small helper is built once
    and instanced, which keeps first use fast; shaders inline groups, so the
    compiled result is unchanged. Helpers carry no image nodes and no fake user:
    they are shared by every layer and leave with the last effect that uses them.
    """
    existing = bpy.data.node_groups.get(name)
    if existing is not None:
        try:
            if getattr(existing, "library", None) is None and bool(existing.get("fbp_internal_helper_complete", False)):
                return existing
            if existing.users == 0:
                bpy.data.node_groups.remove(existing)
        except FBP_DATA_ERRORS:
            pass
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    try:
        build(group)
    except Exception:
        try:
            bpy.data.node_groups.remove(group)
        except FBP_DATA_ERRORS:
            pass
        raise
    group["fbp_internal_helper_complete"] = True
    return group


def _build_oil_paint_sector_uvs(group):
    """Nine sample positions of one Kuwahara sector from its two signed axes."""
    _socket(group, "UV", "INPUT", "NodeSocketVector")
    _socket(group, "Along", "INPUT", "NodeSocketVector")
    _socket(group, "Across", "INPUT", "NodeSocketVector")
    for term in range(1, 10):
        _socket(group, f"UV {term}", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    g = _Graph(group, "Sector", x=-600, y=600, rows=12)
    scaled_u = [g.vector("SCALE", inp.outputs["Along"], scale=f) for f in _OIL_PAINT_STEPS]
    scaled_v = [g.vector("SCALE", inp.outputs["Across"], scale=f) for f in _OIL_PAINT_STEPS]
    term = 1
    for pu in range(3):
        for pv in range(3):
            offset = g.vector("ADD", scaled_u[pu], scaled_v[pv], label="Sector Offset")
            group.links.new(g.vector("ADD", inp.outputs["UV"], offset, label="Sector UV"), out.inputs[f"UV {term}"])
            term += 1
    out.location = (g.x + 190 * (g.count // g.rows + 1), 0)


def _build_oil_paint_sector_stats(group):
    """Alpha-weighted mean color and luminance deviation of ten samples."""
    for term in range(10):
        _socket(group, f"Color {term}", "INPUT", "NodeSocketColor", default=(0.0, 0.0, 0.0, 1.0))
    for term in range(10):
        _socket(group, f"Alpha {term}", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
    _socket(group, "Mean", "OUTPUT", "NodeSocketVector")
    _socket(group, "Deviation", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    g = _Graph(group, "Sector", x=-600, y=900, rows=24)
    terms = []
    for term in range(10):
        alpha = inp.outputs[f"Alpha {term}"]
        premultiplied = g.vector("SCALE", inp.outputs[f"Color {term}"], scale=alpha, label="Premultiplied")
        luma = g.luma(premultiplied)
        terms.append((premultiplied, alpha, luma, g.math("MULTIPLY", luma, luma, label="Luma Squared")))
    color_sum = g.total([term[0] for term in terms], vector=True)
    alpha_sum = g.math("ADD", g.total([term[1] for term in terms]), 0.0001, label="Alpha Sum")
    mean = g.vector("SCALE", color_sum, scale=g.math("DIVIDE", 1.0, alpha_sum), label="Sector Mean")
    luma_mean = g.math("MULTIPLY", g.total([term[2] for term in terms]), 1.0 / len(terms), label="Luma Mean")
    luma2_mean = g.math("MULTIPLY", g.total([term[3] for term in terms]), 1.0 / len(terms), label="Luma2 Mean")
    variance = g.math("MAXIMUM", g.math("SUBTRACT", luma2_mean, g.math("MULTIPLY", luma_mean, luma_mean)), 0.0, label="Variance")
    group.links.new(mean, out.inputs["Mean"])
    group.links.new(g.math("SQRT", variance, label="Deviation"), out.inputs["Deviation"])
    out.location = (g.x + 190 * (g.count // g.rows + 1), 0)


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
            color, alpha = g.sample(uvs.outputs[f"UV {term}"], label="Sector")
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

    layers = []
    for index, (ink_name, drift, screen) in enumerate((
        ("Ink 1", 0.3, 15.0), ("Ink 2", 2.4, 75.0), ("Ink 3", 4.4, 45.0),
    )):
        angle = g.math("ADD", inp.outputs["Drift Angle"], drift, label=f"{ink_name} Drift")
        direction = g.combine(g.math("COSINE", angle), g.math("SINE", angle), label=f"{ink_name} Direction")
        shift = g.texel_offset(inp, g.vector("SCALE", direction, scale=inp.outputs["Misregistration"]), label=f"{ink_name} Shift")
        color, alpha = g.sample(g.vector("ADD", uv, shift), label=f"{ink_name} Source")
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
    return group


def _build_edge_distance_ring_uvs(group, turned):
    """Eight sample positions on one ring, every 45° (odd rings turned 22.5°)."""
    _socket(group, "UV", "INPUT", "NodeSocketVector")
    _socket(group, "Radius", "INPUT", "NodeSocketFloat", default=1.0)
    _socket(group, "Texel X", "INPUT", "NodeSocketFloat", default=0.001)
    _socket(group, "Texel Y", "INPUT", "NodeSocketFloat", default=0.001)
    for sample in range(8):
        _socket(group, f"UV {sample}", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    g = _Graph(group, "Ring", x=-600, y=700, rows=16)
    texel = g.combine(inp.outputs["Texel X"], inp.outputs["Texel Y"], 0.0, label="Texel")
    for sample in range(8):
        angle = math.radians(sample * 45.0 + (22.5 if turned else 0.0))
        pixel = g.vector("SCALE", g.combine(math.cos(angle), math.sin(angle)), scale=inp.outputs["Radius"], label="Reach")
        offset = g.vector("MULTIPLY", pixel, texel, label="Texel Offset")
        group.links.new(g.vector("ADD", inp.outputs["UV"], offset, label="Sample UV"), out.inputs[f"UV {sample}"])
    out.location = (g.x + 190 * (g.count // g.rows + 1), 0)


def _build_edge_distance_ring_inside(group):
    """How much of one ring lies inside the artwork, from its eight alphas."""
    for sample in range(8):
        _socket(group, f"Alpha {sample}", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Inside", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    g = _Graph(group, "Ring", x=-600, y=700, rows=16)
    outside = [g.math("SUBTRACT", 1.0, inp.outputs[f"Alpha {sample}"], label="Outside") for sample in range(8)]
    # About a third of the ring outside counts as fully crossing the edge;
    # partial counts keep the falloff smooth between rings.
    crossing = g.clamp01(g.math("MULTIPLY", g.total(outside), 0.4), label="Crossing")
    group.links.new(g.math("SUBTRACT", 1.0, crossing, label="Inside"), out.inputs["Inside"])
    out.location = (g.x + 190 * (g.count // g.rows + 1), 0)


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
            f"FBP_SH_Edge_Distance_Ring_UVs_{'Turned_' if turned else ''}810",
            lambda helper, turned=turned: _build_edge_distance_ring_uvs(helper, turned),
        )
        for turned in (False, True)
    }
    ring_inside = _internal_helper_group("FBP_SH_Edge_Distance_Ring_Inside_810", _build_edge_distance_ring_inside)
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
            _color, alpha = g.sample(uvs.outputs[f"UV {sample}"], label=f"Ring {ring} Sample")
            group.links.new(alpha, inside.inputs[f"Alpha {sample}"])
        inside_rings.append(inside.outputs["Inside"])
    alpha_depth = g.math("MULTIPLY", g.math("MULTIPLY", g.total(inside_rings), 1.0 / rings), center_alpha, label="Alpha Depth")

    u, v = g.separate(uv, label="UV")
    border_x = g.math("DIVIDE", g.math("MINIMUM", u, g.math("SUBTRACT", 1.0, u)), g.math("MAXIMUM", inp.outputs["Texel X"], 0.0000001), label="Border X Pixels")
    border_y = g.math("DIVIDE", g.math("MINIMUM", v, g.math("SUBTRACT", 1.0, v)), g.math("MAXIMUM", inp.outputs["Texel Y"], 0.0000001), label="Border Y Pixels")
    border_depth = g.clamp01(g.math("DIVIDE", g.math("MINIMUM", border_x, border_y), distance), label="Border Depth")
    border_limit = g.math("ADD", border_depth, g.math("SUBTRACT", 1.0, inp.outputs["Image Border"]), label="Border Limit")
    depth = g.math("MINIMUM", alpha_depth, border_limit, label="Edge Depth")

    raw_mask = _smooth_threshold(group, depth, inp.outputs["Threshold"], inp.outputs["Softness"], "Edge Distance", g.x + 190 * (g.count // g.rows + 1), 200)
    group["fbp_generated_mask_contract_version"] = 1
    return _finish_generated_mask(
        group, inp, out, raw_mask, prefix="Edge Distance Mask",
        x=g.x + 190 * (g.count // g.rows + 6), y=160, availability=inp.outputs["Use Image Sample"],
    )


def _interface_socket_names(group, in_out):
    """Return interface socket names without depending on one Blender API layout."""
    names = set()
    try:
        items = tuple(group.interface.items_tree)
    except FBP_DATA_ERRORS:
        items = ()
    for item in items:
        try:
            if getattr(item, "item_type", "") != "SOCKET":
                continue
            if getattr(item, "in_out", "") == in_out:
                names.add(str(getattr(item, "name", "") or ""))
        except FBP_DATA_ERRORS:
            continue
    return names


def _builtin_group_is_complete(group, definition):
    """Reject interrupted or stale generated groups before they enter a material."""
    if group is None:
        return False
    required_inputs = {str(definition.get("input_socket", "") or "")}
    required_outputs = {str(definition.get("output_socket", "") or "")}
    required_inputs.update(
        str(socket_name or "")
        for socket_name in dict(definition.get("property_map", {})).values()
    )
    required_inputs.update(
        str(socket_name or "") for socket_name in definition.get("required_input_sockets", ())
    )
    uv_input = str(definition.get("uv_input_socket", "") or "")
    alpha_input = str(definition.get("alpha_input_socket", "") or "")
    alpha_output = str(definition.get("alpha_output_socket", "") or "")
    mask_output = str(definition.get("mask_output_socket", "") or "")
    debug_input = str(definition.get("debug_socket", "") or "")
    if definition.get("camera_aware"):
        camera_contract = definition.get("camera_contract", {}) or {}
        for socket_key in (
            "object_socket", "lens_socket", "sensor_width_socket",
            "ortho_scale_socket", "perspective_socket",
            "shift_x_socket", "shift_y_socket",
        ):
            socket_name = str(camera_contract.get(socket_key, "") or "")
            if socket_name:
                required_inputs.add(socket_name)
    if debug_input:
        required_inputs.add(debug_input)
    if uv_input:
        required_inputs.add(uv_input)
    if alpha_input:
        required_inputs.add(alpha_input)
    if alpha_output:
        required_outputs.add(alpha_output)
    if mask_output:
        required_outputs.add(mask_output)
    if str(definition.get("kind", "") or "") == "GEOMETRY":
        required_inputs.add("Geometry")
        required_outputs.add("Geometry")
    required_inputs.discard("")
    required_outputs.discard("")
    input_names = _interface_socket_names(group, "INPUT")
    output_names = _interface_socket_names(group, "OUTPUT")
    if not (required_inputs.issubset(input_names) and required_outputs.issubset(output_names)):
        return False
    try:
        output_node = next(
            node for node in group.nodes
            if getattr(node, "type", "") == "GROUP_OUTPUT" and bool(getattr(node, "is_active_output", True))
        )
    except (StopIteration, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False
    for socket_name in required_outputs:
        socket = _input(output_node, socket_name)
        if socket is None or not bool(getattr(socket, "is_linked", False)):
            return False
    asset_id = str(definition.get("asset_id", "") or "")
    if asset_id.startswith(("frame_by_plane.fiber_tufts", "frame_by_plane.paper_shards")):
        try:
            if int(group.get("fbp_instancing_contract_version", 0) or 0) < 4:
                return False
        except FBP_DATA_ERRORS:
            return False
    if bool(definition.get("requires_alpha_geometry_contract")):
        try:
            if int(group.get("fbp_alpha_geometry_contract_version", 0) or 0) < 1:
                return False
            if not any(bool(node.get("fbp_alpha_image_node", False)) for node in group.nodes):
                return False
        except FBP_DATA_ERRORS:
            return False
    if bool(definition.get("mask_source_aware")):
        try:
            if not any(bool(node.get("fbp_mask_source_image_node", False)) for node in group.nodes):
                return False
        except FBP_DATA_ERRORS:
            return False
    if definition.get("layer_blend_contract_version"):
        try:
            required_contract = int(
                definition.get("layer_blend_contract_version", 2) or 2
            )
            if int(group.get("fbp_layer_blend_contract_version", 0) or 0) < required_contract:
                return False
        except FBP_DATA_ERRORS:
            return False
    if bool(definition.get("mask_source_transform_aware")):
        try:
            required_contract = max(
                5, int(definition.get("track_matte_contract_version", 5) or 5)
            )
            if int(group.get("fbp_track_matte_contract_version", 0) or 0) < required_contract:
                return False
            if not any(bool(node.get("fbp_mask_source_coord_node", False)) for node in group.nodes):
                return False
            if bool(definition.get("mask_camera_projection_aware")) and not any(
                bool(node.get("fbp_mask_camera_coord_node", False)) for node in group.nodes
            ):
                return False
        except FBP_DATA_ERRORS:
            return False
    if bool(definition.get("object_mask_aware")):
        try:
            if int(group.get("fbp_object_mask_contract_version", 0) or 0) < 4:
                return False
            if not any(bool(node.get("fbp_object_mask_coord_node", False)) for node in group.nodes):
                return False
            if not any(bool(node.get("fbp_object_mask_image_node", False)) for node in group.nodes):
                return False
        except FBP_DATA_ERRORS:
            return False
    if bool(definition.get("image_aware")):
        try:
            if str(definition.get("kind", "")) == "SHADER":
                if not any(bool(node.get("fbp_matrix_source_image_node", False)) for node in group.nodes):
                    return False
            elif not any(bool(node.get("fbp_alpha_image_node", False)) for node in group.nodes):
                return False
        except FBP_DATA_ERRORS:
            return False
    required_uv_store = str(
        definition.get("attribute_material_uv_store", "") or ""
    )
    if required_uv_store and group.nodes.get(required_uv_store) is None:
        return False
    generated_mask_contracts = {
        "frame_by_plane.shader.color_mask": 3,
        "frame_by_plane.shader.luminance_mask": 3,
        "frame_by_plane.shader.channel_mask": 3,
        "frame_by_plane.shader.gradient_mask": 4,
        "frame_by_plane.shader.noise_mask": 2,
        "frame_by_plane.shader.voronoi_mask": 4,
        "frame_by_plane.shader.wave_mask": 4,
        "frame_by_plane.shader.edge_distance_mask": 1,
    }
    definition_asset_id = str(definition.get("asset_id", "") or "")
    required_mask_contract = next(
        (version for prefix, version in generated_mask_contracts.items() if definition_asset_id.startswith(prefix)),
        0,
    )
    if required_mask_contract:
        try:
            if int(group.get("fbp_generated_mask_contract_version", 0) or 0) < required_mask_contract:
                return False
        except FBP_DATA_ERRORS:
            return False
    required_effect_contract = next(
        (
            version for prefix, version in _BUILTIN_EFFECT_CONTRACTS.values()
            if definition_asset_id.startswith(prefix)
        ),
        0,
    )
    if required_effect_contract:
        try:
            if int(group.get("fbp_effect_contract_version", 0) or 0) < required_effect_contract:
                return False
        except FBP_DATA_ERRORS:
            return False
    asset_id = str(definition.get("asset_id", "") or "")
    if asset_id.startswith("frame_by_plane.shader.textellation"):
        try:
            atlas_nodes = [node for node in group.nodes if bool(node.get("fbp_ascii_atlas_node", False))]
            if len(atlas_nodes) != 1:
                return False
            atlas_image = getattr(atlas_nodes[0], "image", None)
            if (
                atlas_image is None
                or int(atlas_image.get("fbp_ascii_atlas_version", 0) or 0) != ASCII_ATLAS_VERSION
                or str(atlas_image.get("fbp_ascii_atlas_revision", "") or "") != ASCII_ATLAS_REVISION
            ):
                return False
        except FBP_DATA_ERRORS:
            return False
    if asset_id.startswith("frame_by_plane.shader.ascii"):
        try:
            fill_nodes = [node for node in group.nodes if bool(node.get("fbp_terminal_ascii_fill_node", False))]
            edge_nodes = [node for node in group.nodes if bool(node.get("fbp_terminal_ascii_edge_node", False))]
            if len(fill_nodes) != 1 or len(edge_nodes) != 1:
                return False
            fill_image = getattr(fill_nodes[0], "image", None)
            edge_image = getattr(edge_nodes[0], "image", None)
            if (
                fill_image is None or edge_image is None
                or str(fill_image.get("fbp_terminal_ascii_revision", "") or "") != TERMINAL_ASCII_ASSET_REVISION
                or str(edge_image.get("fbp_terminal_ascii_revision", "") or "") != TERMINAL_ASCII_ASSET_REVISION
                or str(fill_image.get("fbp_terminal_ascii_role", "") or "") != "FILL"
                or str(edge_image.get("fbp_terminal_ascii_role", "") or "") != "EDGES"
            ):
                return False
        except FBP_DATA_ERRORS:
            return False
    if asset_id.startswith("frame_by_plane.text_matrix"):
        try:
            glyph_nodes = [node for node in group.nodes if int(node.get("fbp_text_matrix_glyph_index", -1)) >= 0]
            color_store = group.nodes.get("Store Text Matrix Color")
            uv_store = group.nodes.get("Store Text Matrix UV")
            if (
                len(glyph_nodes) != 16
                or color_store is None
                or uv_store is None
                or int(group.get("fbp_text_matrix_uv_version", 0) or 0) < 3
                or "Rows" not in input_names
            ):
                return False
        except FBP_DATA_ERRORS:
            return False
    return True


def create_builtin_effect_group(effect_id, definition, asset_dir):
    """Create or return a canonical built-in shader effect group."""
    if effect_id not in BUILTIN_EFFECT_IDS:
        return None
    canonical_name = str(definition.get("canonical_name", effect_id) or effect_id)
    existing = bpy.data.node_groups.get(canonical_name)
    if existing:
        try:
            same_asset = str(existing.get("fbp_effect_asset_id", "") or "") == str(definition.get("asset_id", "") or "")
        except (AttributeError, TypeError, ValueError):
            same_asset = False
        if same_asset and _builtin_group_is_complete(existing, definition):
            return existing
        try:
            if existing.users == 0:
                bpy.data.node_groups.remove(existing)
                existing = None
        except FBP_DATA_ERRORS:
            pass
        if existing is not None:
            canonical_name = canonical_name + " Rebuilt"

    builders = {
        "UV_DISTORTION": lambda: _create_uv_distortion(canonical_name),
        "PIXELATE": lambda: _create_pixelate(canonical_name),
        "SWIRL": lambda: _create_swirl(canonical_name),
        "BULGE_PINCH": lambda: _create_bulge_pinch(canonical_name),
        "LENS_WARP": lambda: _create_lens_warp(canonical_name),
        "WAVE_WARP": lambda: _create_wave_warp(canonical_name),
        "RIPPLE_DISTORTION": lambda: _create_ripple_distortion(canonical_name),
        "KALEIDOSCOPE": lambda: _create_kaleidoscope(canonical_name),
        "HEX_PIXELATE": lambda: _create_hex_pixelate(canonical_name),
        "MOSAIC_JITTER": lambda: _create_mosaic_jitter(canonical_name),
        "SLICE_SHIFT": lambda: _create_slice_shift(canonical_name),
        "RECOLOR": lambda: _create_recolor(canonical_name),
        "GRADIENT_MAP": lambda: _create_gradient_map(canonical_name),
        "CHANNEL_MIXER": lambda: _create_channel_mixer(canonical_name),
        "DITHER": lambda: _create_dither(canonical_name),
        "BLOOM": lambda: _create_bloom(canonical_name),
        "FILTER_PRESETS": lambda: _create_filter_presets(canonical_name),
        "WHITE_BALANCE": lambda: _create_white_balance(canonical_name),
        "CURVES": lambda: _create_curves(canonical_name),
        "COLOR_ISOLATE": lambda: _create_color_isolate(canonical_name),
        "REPLACE_COLOR": lambda: _create_replace_color(canonical_name),
        "GRADIENT_LIGHT": lambda: _create_gradient_light(canonical_name),
        "RIM": lambda: _create_rim(canonical_name),
        "SHADOW": lambda: _create_shadow(canonical_name),
        "DEPTH_BLUR": lambda: _create_depth_blur(canonical_name),
        "GAUSSIAN_BLUR": lambda: _create_gaussian_blur(canonical_name),
        "DIRECTIONAL_BLUR": lambda: _create_directional_blur(canonical_name),
        "TRIANGLE_BLUR": lambda: _create_triangle_blur(canonical_name),
        "TILT_SHIFT": lambda: _create_tilt_shift(canonical_name),
        "UNSHARP_MASK": lambda: _create_unsharp_mask(canonical_name),
        "EDGE_DETECT": lambda: _create_edge_detect(canonical_name),
        "SMOOTH_TOON": lambda: _create_smooth_toon(canonical_name),
        "ADAPTIVE_THRESHOLD": lambda: _create_adaptive_threshold(canonical_name),
        "FALSE_COLOR": lambda: _create_false_color(canonical_name),
        "CHROMATIC_ABERRATION": lambda: _create_chromatic_aberration(canonical_name),
        "INK": lambda: _create_ink(canonical_name),
        "EDGE_WORK": lambda: _create_edge_work(canonical_name),
        "PENCIL_SKETCH": lambda: _create_pencil_sketch(canonical_name),
        "POSTER_EDGES": lambda: _create_poster_edges(canonical_name),
        "CROSSHATCH": lambda: _create_crosshatch(canonical_name),
        "EMBOSS": lambda: _create_emboss(canonical_name),
        "ALPHA_MATTE": lambda: _create_alpha_matte(canonical_name),
        "LUMA_MATTE": lambda: _create_luma_matte(canonical_name),
        "CLIPPING_MASK": lambda: _create_clipping_mask(canonical_name),
        "IMPORTED_MASK": lambda: _create_imported_mask(canonical_name),
        "GP_MASK_SLOT_2": lambda: _create_imported_mask(canonical_name),
        "GP_MASK_SLOT_3": lambda: _create_imported_mask(canonical_name),
        "GP_MASK_SLOT_4": lambda: _create_imported_mask(canonical_name),
        "LAYER_BLEND": lambda: _create_layer_blend(canonical_name),
        "SQUARE_MASK": lambda: _create_object_shape_mask(canonical_name, shape="SQUARE"),
        "CIRCLE_MASK": lambda: _create_object_shape_mask(canonical_name, shape="CIRCLE"),
        "TRIANGLE_MASK": lambda: _create_object_shape_mask(canonical_name, shape="TRIANGLE"),
        "COLOR_MASK": lambda: _create_color_mask(canonical_name),
        "LUMINANCE_MASK": lambda: _create_luminance_mask(canonical_name),
        "EDGE_DISTANCE_MASK": lambda: _create_edge_distance_mask(canonical_name),
        "OIL_PAINT": lambda: _create_oil_paint(canonical_name),
        "RISO_PRINT": lambda: _create_riso_print(canonical_name),
        "CHANNEL_MASK": lambda: _create_channel_mask(canonical_name),
        "GRADIENT_MASK": lambda: _create_gradient_mask(canonical_name),
        "NOISE_MASK": lambda: _create_noise_mask(canonical_name),
        "VORONOI_MASK": lambda: _create_voronoi_mask(canonical_name),
        "WAVE_MASK": lambda: _create_wave_mask(canonical_name),
        "DIGITAL_NOISE": lambda: _create_digital_noise(canonical_name),
        "CHROMA_KEY": lambda: _create_chroma_key(canonical_name),
        "HALFTONE": lambda: _create_halftone(canonical_name),
        "DOT_MATRIX": lambda: _create_dot_matrix(canonical_name),
        "RGB_PIXELS": lambda: _create_rgb_pixels(canonical_name),
        "STAINED_GLASS": lambda: _create_stained_glass(canonical_name),
        "ASCII_MATRIX": lambda: _create_ascii_matrix(canonical_name, asset_dir),
        "ASCII": lambda: _create_terminal_ascii(canonical_name, asset_dir),
        "TEXT_MATRIX": lambda: _create_text_matrix(canonical_name),
        "WIND_BENDER": lambda: _create_wind_bender(canonical_name),
        "CUTOUT_OUTLINE": lambda: _create_cutout_outline(canonical_name),
        "THICKNESS": lambda: _create_extrude(canonical_name),
        "FIBER_TUFTS": lambda: _create_fiber_tufts(canonical_name),
        "PAPER_SHARDS": lambda: _create_paper_shards(canonical_name),
        "SPHERE_SCREEN": lambda: _create_sphere_screen(canonical_name),
        "IMAGE_RELIEF": lambda: _create_image_relief(canonical_name),
        "GLASS": lambda: _create_glass(canonical_name),
        "CRYSTAL": lambda: _create_crystal(canonical_name),
        "SURFACE_CONFORM": lambda: _create_surface_conform(canonical_name),
        "ACCORDION_FOLD": lambda: _create_accordion_fold(canonical_name),
        "SCULPT_WAVES": lambda: _create_sculpt_waves(canonical_name),
        "KINETIC_TILES": lambda: _create_kinetic_tiles(canonical_name),
        "LAYERED_ECHO": lambda: _create_layered_echo(canonical_name),
        "FRAME_STACK": lambda: _create_frame_stack(canonical_name),
        "KNIT_CROCHET": lambda: _create_knit_crochet(canonical_name),
        "CAMERA_SCALE_LOCK": lambda: _create_camera_scale_lock(canonical_name),
        "MIRROR": lambda: _create_mirror(canonical_name),
        "SOLARIZE": lambda: _create_solarize(canonical_name),
        "TRITONE": lambda: _create_tritone(canonical_name),
        "FILM_FADE": lambda: _create_film_fade(canonical_name),
    }
    builder = builders.get(effect_id)
    if builder is None:
        return None
    before = {group.as_pointer() for group in bpy.data.node_groups}
    try:
        group = builder()
        # Builders already assign stable editor coordinates. Re-parenting every
        # node into decorative frames is disproportionately expensive in Blender
        # 5.2 (nearly one second for large effects such as Rim) and has no
        # evaluation benefit, so generated groups keep the builder layout.
        if not _builtin_group_is_complete(group, definition):
            raise RuntimeError(f"Generated {effect_id} group has an incomplete interface")
        return _tag(group, effect_id, definition)
    except Exception:
        # A failed builder can leave a half-created node group in the .blend.
        # Remove only groups created during this attempt and never touch user data.
        for candidate in tuple(bpy.data.node_groups):
            try:
                if candidate.as_pointer() not in before and candidate.users == 0:
                    bpy.data.node_groups.remove(candidate)
            except FBP_DATA_ERRORS:
                continue
        raise
