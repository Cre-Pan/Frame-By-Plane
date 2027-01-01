"""Programmatically generated shader groups for Frame by Plane effects.

These groups are generated from the current Python contracts instead of being
reused from node groups embedded by previous add-on releases.
"""

import importlib
import math
import sys
from pathlib import Path

import bpy

from .runtime import FBP_DATA_ERRORS
from .effect_schema import FBP_BORDER_SOCKETS, FBP_EFFECT_SCHEMA_VERSION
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
    "FELT_FUZZ",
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
    # The picture border moves with the strips Extend adds (_border_sockets).
    "EDGE_DISTANCE_MASK": ("frame_by_plane.shader.edge_distance_mask", 3),
    "STAINED_GLASS": ("frame_by_plane.shader.stained_glass", 2),
    "HALFTONE": ("frame_by_plane.shader.halftone", 2),
    "SLICE_SHIFT": ("frame_by_plane.shader.slice_shift", 2),
    "PAPER_SHARDS": ("frame_by_plane.paper_shards", 3),
    # Strands are ribbons bent once and instanced instead of one tube each, and
    # every strand is tested against the image alpha.
    "FELT_FUZZ": ("frame_by_plane.felt_fuzz", 3),
    "FIBER_TUFTS": ("frame_by_plane.fiber_tufts", 3),
    "CROSSHATCH": ("frame_by_plane.shader.crosshatch", 2),
    "FRAME_STACK": ("frame_by_plane.frame_stack", 8),
    "GLASS": ("frame_by_plane.broken_glass", 3),
    # Tiles at rest stay flat and the back can be closed.
    "KINETIC_TILES": ("frame_by_plane.kinetic_tiles", 4),
    # Copies scaled down to nothing are left out.
    "LAYERED_ECHO": ("frame_by_plane.array", 2),
    # The silhouette follows the alpha contour, the edge width no longer
    # depends on the grid density and the densest settings have a face budget.
    "CRYSTAL": ("frame_by_plane.crystal", 4),
    # Projects along the layer's depth axis, stays above convex targets and
    # fades out towards Max Distance.
    "SURFACE_CONFORM": ("frame_by_plane.surface_conform", 3),
    # They follow the surface the effects below leave, and hand on the pieces
    # those effects added (_plane_and_pieces).
    "TEXT_MATRIX": ("frame_by_plane.text_matrix", 2),
    "SPHERE_SCREEN": ("frame_by_plane.image_solids", 2),
    "KNIT_CROCHET": ("frame_by_plane.knit_crochet", 2),
    # The outline is marked as a piece added to the plane.
    "CUTOUT_OUTLINE": ("frame_by_plane.cutout_outline", 2),
    # Blurs sample a golden-angle (Vogel) spiral turned per pixel, so large
    # radii read as soft grain instead of ghost copies of the image.
    "GAUSSIAN_BLUR": ("frame_by_plane.shader.gaussian_blur", 5),
    "DIRECTIONAL_BLUR": ("frame_by_plane.shader.directional_blur", 5),
    "DEPTH_BLUR": ("frame_by_plane.shader.depth_blur", 5),
    # Neighbor samples of the layer image are corrected by what the effects
    # evaluated before did to the current pixel (_source_color_change).
    "UNSHARP_MASK": ("frame_by_plane.shader.unsharp_mask", 2),
    "ADAPTIVE_THRESHOLD": ("frame_by_plane.shader.adaptive_threshold", 2),
    "PENCIL_SKETCH": ("frame_by_plane.shader.pencil_sketch", 2),
    "CHROMATIC_ABERRATION": ("frame_by_plane.shader.chromatic_aberration", 2),
    "RISO_PRINT": ("frame_by_plane.shader.riso_print", 2),
    "OIL_PAINT": ("frame_by_plane.shader.oil_paint", 2),
    # Light Variation, and a despill that only takes out the key's hue.
    "COLOR_MASK": ("frame_by_plane.shader.color_mask", 2),
    "CLIPPING_MASK": ("frame_by_plane.shader.clipping_mask", 2),
    # Bloom samples the highlights around each pixel and adds its own alpha; the
    # halo also reaches the strips Extend adds.
    "BLOOM": ("frame_by_plane.shader.bloom", 4),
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
    if existing is not None and int(existing.get("fbp_internal_aspect_remesh_version", 0) or 0) >= 4:
        return existing
    if existing is not None and getattr(existing, "library", None) is None:
        # Version 2 left remeshed faces on an empty material slot, so they
        # rendered white; version 3 returned nothing for copies made by Array.
        # Rebuild it in place so every effect using it updates.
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
    group["fbp_internal_aspect_remesh_version"] = 4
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
    # Copies (an Array evaluated earlier) have no mesh of their own to project
    # on. Hand them on as they are: an empty result would hide the whole layer.
    source_size = _node(group, "GeometryNodeAttributeDomainSize", "Aspect Remesh Source Size", -400, 760)
    has_mesh = _math(group, "GREATER_THAN", "Aspect Remesh Source Has Mesh", -140, 760, value_1=_output(source_size, "Face Count", 2), value_2=0.0)
    source_switch = _node(group, "GeometryNodeSwitch", "Aspect Remesh Source", 120, 500)
    source_switch.input_type = "GEOMETRY"
    group.links.new(inp.outputs["Geometry"], source_size.inputs["Geometry"])
    group.links.new(has_mesh.outputs[0], source_switch.inputs["Switch"])
    group.links.new(inp.outputs["Geometry"], source_switch.inputs["False"])
    group.links.new(output_switch.outputs["Output"], source_switch.inputs["True"])
    group.links.new(source_switch.outputs["Output"], out.inputs["Geometry"])
    return group


def fbp_upgrade_aspect_remesh_group():
    """Rebuild a saved older shared remesh group so its effects render the image."""
    if bpy.data.node_groups.get("FBP_GN_Aspect_Remesh_6222") is None:
        return False
    _aspect_remesh_group()
    return True


def fbp_upgrade_stale_effect_groups(definitions, asset_dir, upgraded_ids=None):
    """Swap saved groups whose effect contract is out of date.

    Materials and modifiers keep pointing at the group saved in the file, so a
    fixed builder alone would only reach layers where the effect is added
    again. Shared groups are replaced by the fresh build; each per-layer private
    copy gets its own fresh copy that keeps the layer's tags and images. Groups
    the artist opened for editing are left alone. ``upgraded_ids``, when given,
    is a set that receives the ids of the effects that were swapped.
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
                if upgraded_ids is not None:
                    upgraded_ids.add(effect_id)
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


# Set on the faces an effect adds beside the plane as real mesh (outline, fuzz).
# Instances need no mark: the plane itself is never an instance.
FBP_PIECE_ATTRIBUTE = "fbp_piece"


def _mark_pieces(group, geometry_socket, *, prefix, x, y):
    """Mark generated faces, so the effects above do not take them for the plane."""
    mark = _node(group, "GeometryNodeStoreNamedAttribute", f"{prefix} Mark Pieces", x, y)
    mark.data_type = "BOOLEAN"
    mark.domain = "FACE"
    mark.inputs["Name"].default_value = FBP_PIECE_ATTRIBUTE
    mark.inputs["Value"].default_value = True
    group.links.new(geometry_socket, mark.inputs["Geometry"])
    return mark.outputs["Geometry"]


def _plane_and_pieces(group, geometry_socket, *, prefix, x, y):
    """Split the input into the layer's surface and what effects below added to it.

    Effects that replace the surface work on the first and hand on the second.
    Measured together, the pieces would shift and stretch the image.
    """
    links = group.links
    components = _node(group, "GeometryNodeSeparateComponents", f"{prefix} Input Parts", x, y)
    piece = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} Is Piece", x, y - 220)
    piece.data_type = "BOOLEAN"
    piece.inputs["Name"].default_value = FBP_PIECE_ATTRIBUTE
    split = _node(group, "GeometryNodeSeparateGeometry", f"{prefix} Plane Surface", x + 220, y)
    split.domain = "FACE"
    pieces = _node(group, "GeometryNodeJoinGeometry", f"{prefix} Pieces Below", x + 440, y - 120)
    links.new(geometry_socket, components.inputs[0])
    links.new(components.outputs["Mesh"], split.inputs["Geometry"])
    links.new(piece.outputs["Attribute"], split.inputs["Selection"])
    links.new(split.outputs["Selection"], pieces.inputs["Geometry"])
    links.new(components.outputs["Instances"], pieces.inputs["Geometry"])
    return split.outputs["Inverted"], pieces.outputs["Geometry"]


def _surface_below(group, plane_socket, bounds, *, prefix, x, y):
    """Look straight down at the plane from each point.

    Returns ``(hit, uv, rise)``: whether there is surface under the point, its
    ``UVMap`` and how far to move the point along Z to lie on it. Reading the
    UVs there, instead of from the position in the bounds, keeps the image in
    place on a folded, cut, cropped or broken plane.
    """
    links = group.links
    position = _node(group, "GeometryNodeInputPosition", f"{prefix} Ray Point", x, y)
    parts = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Ray Point Parts", x + 200, y)
    upper = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Ray Upper Bound", x, y - 180)
    lower = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Ray Lower Bound", x, y - 340)
    start_z = _math(group, "ADD", f"{prefix} Ray Start Height", x + 200, y - 180, value_1=upper.outputs["Z"], value_2=0.01)
    depth = _math(group, "SUBTRACT", f"{prefix} Ray Depth", x + 200, y - 340, upper.outputs["Z"], lower.outputs["Z"])
    length = _math(group, "ADD", f"{prefix} Ray Length", x + 400, y - 340, value_1=depth.outputs[0], value_2=0.02)
    start = _node(group, "ShaderNodeCombineXYZ", f"{prefix} Ray Start", x + 400, y)
    uv = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} Surface UVMap", x + 400, y + 180)
    uv.data_type = "FLOAT_VECTOR"
    uv.inputs["Name"].default_value = "UVMap"
    ray = _node(group, "GeometryNodeRaycast", f"{prefix} Surface Below", x + 620, y)
    ray.data_type = "FLOAT_VECTOR"
    ray.inputs["Ray Direction"].default_value = (0.0, 0.0, -1.0)
    hit = _node(group, "ShaderNodeSeparateXYZ", f"{prefix} Surface Point", x + 840, y - 160)
    rise = _math(group, "SUBTRACT", f"{prefix} Surface Rise", x + 1040, y - 160, hit.outputs["Z"], parts.outputs["Z"])
    found = _math(group, "MULTIPLY", f"{prefix} Surface Rise If Found", x + 1240, y - 160, rise.outputs[0], ray.outputs["Is Hit"])
    links.new(position.outputs["Position"], parts.inputs[0])
    links.new(bounds.outputs["Max"], upper.inputs[0])
    links.new(bounds.outputs["Min"], lower.inputs[0])
    links.new(parts.outputs["X"], start.inputs["X"])
    links.new(parts.outputs["Y"], start.inputs["Y"])
    links.new(start_z.outputs[0], start.inputs["Z"])
    links.new(plane_socket, ray.inputs["Target Geometry"])
    links.new(uv.outputs["Attribute"], _input(ray, "Attribute"))
    links.new(start.outputs[0], ray.inputs["Source Position"])
    links.new(length.outputs[0], ray.inputs["Ray Length"])
    links.new(ray.outputs["Hit Position"], hit.inputs[0])
    return ray.outputs["Is Hit"], _output(ray, "Attribute"), found.outputs[0]


_CRYSTAL_MATERIAL_ATTRIBUTES = (
    ("fbp_crystal_color", "FLOAT_COLOR"),
    ("fbp_crystal_influence", "FLOAT"),
    ("fbp_crystal_pattern", "FLOAT"),
    ("fbp_crystal_depth", "FLOAT"),
    ("fbp_crystal_local", "FLOAT_VECTOR"),
    ("fbp_crystal_axis", "FLOAT_VECTOR"),
    ("fbp_crystal_edge", "FLOAT_VECTOR"),
)


def _keep_crystal_material(group, mesh_socket, source_socket, *, prefix, x, y):
    """Copy what the Crystal material reads from a crystal below onto a rebuilt mesh.

    The rebuilt faces keep the Crystal material but not its attributes, and it
    renders black without them. Without a crystal below nothing is added.
    """
    links = group.links
    geometry = mesh_socket
    reads = []
    for index, (name, data_type) in enumerate(_CRYSTAL_MATERIAL_ATTRIBUTES):
        value = _node(group, "GeometryNodeInputNamedAttribute", f"{prefix} {name}", x, y - 180 * index)
        value.data_type = data_type
        value.inputs["Name"].default_value = name
        reads.append(value)
        sample = _node(group, "GeometryNodeSampleNearestSurface", f"{prefix} Sample {name}", x + 220, y - 180 * index)
        sample.data_type = data_type
        store = _node(group, "GeometryNodeStoreNamedAttribute", f"{prefix} Store {name}", x + 440 + 200 * index, y)
        store.data_type = data_type
        store.domain = "POINT"
        store.inputs["Name"].default_value = name
        links.new(source_socket, sample.inputs["Mesh"])
        links.new(value.outputs["Attribute"], sample.inputs["Value"])
        links.new(geometry, store.inputs["Geometry"])
        links.new(sample.outputs["Value"], store.inputs["Value"])
        geometry = store.outputs["Geometry"]
    has_crystal = _node(group, "GeometryNodeSampleIndex", f"{prefix} Has Crystal", x, y + 220)
    has_crystal.data_type = "BOOLEAN"
    links.new(source_socket, has_crystal.inputs["Geometry"])
    links.new(reads[0].outputs["Exists"], has_crystal.inputs["Value"])
    switch = _node(group, "GeometryNodeSwitch", f"{prefix} Keep Crystal", x + 2000, y)
    switch.input_type = "GEOMETRY"
    links.new(has_crystal.outputs["Value"], switch.inputs["Switch"])
    links.new(mesh_socket, switch.inputs["False"])
    links.new(geometry, switch.inputs["True"])
    return switch.outputs["Output"]


def _alpha_geometry_mask(
    group, group_input, *, prefix="Alpha", x=-1500, y=240, keep_partial=False, scatter=False,
):
    """Build the shared image-alpha to temporary mesh contract.

    The returned mesh is an aspect-balanced copy with transparent faces
    removed. The source geometry is never modified, so callers can join
    generated geometry back to the animated plane without replacing its
    material or topology.

    With ``keep_partial`` a face whose center is transparent survives while any
    of its corners is opaque. Scatter effects need this so the edge of the
    silhouette is not left empty; they then drop the stray points themselves
    with ``_drop_transparent_points``.

    ``scatter`` reads a surface already shaped by an effect below as it is: the
    coarse copy would miss the shards of Broken Glass and float off a wave.
    """
    links = group.links
    plane = None
    if scatter:
        plane, _pieces = _plane_and_pieces(group, group_input.outputs["Geometry"], prefix=prefix, x=x - 700, y=y)
    remeshed = _aspect_remesh(
        group, plane or group_input.outputs["Geometry"], group_input.outputs["Alpha Resolution"],
        prefix=f"{prefix} Alpha", x=x, y=y, triangulate=False,
    )
    if scatter:
        size = _node(group, "GeometryNodeAttributeDomainSize", f"{prefix} Surface Size", x, y + 220)
        shaped = _math(group, "GREATER_THAN", f"{prefix} Surface Is Shaped", x + 200, y + 220, value_1=_output(size, "Face Count", 2), value_2=1.0)
        choose = _node(group, "GeometryNodeSwitch", f"{prefix} Surface To Cover", x + 400, y + 120)
        choose.input_type = "GEOMETRY"
        links.new(plane, size.inputs["Geometry"])
        links.new(shaped.outputs[0], choose.inputs["Switch"])
        links.new(remeshed, choose.inputs["False"])
        links.new(plane, choose.inputs["True"])
        remeshed = choose.outputs["Output"]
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



def _blur_sample(group, inp, uv_socket, weight, label, x, y, prefix, interpolation="Linear"):
    """Create one premultiplied image sample used by an alpha-safe blur.

    ``weight`` can be a numeric constant or a node socket. Socket weights let
    Samples disable taps without rebuilding the material node tree.

    Taps that move at random from pixel to pixel need ``Closest``: with Linear,
    EEVEE reads the jump between neighbors as a huge footprint and picks a tiny
    mipmap, so thin lines vanish from the blur.
    """
    links = group.links
    image = _node(group, "ShaderNodeTexImage", f"{prefix} {label}", x, y)
    image["fbp_matrix_source_image_node"] = True
    image["fbp_source_interpolation"] = interpolation
    try:
        image.interpolation = interpolation
        image.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass
    weighted_alpha = _math(group, "MULTIPLY", f"{label} Alpha Weight", x + 220, y - 75, image.outputs["Alpha"])
    weighted_color = _vector_math(group, "SCALE", f"{label} Color Weight", x + 430, y + 35, image.outputs["Color"])
    links.new(uv_socket, image.inputs["Vector"])
    links.new(weighted_alpha.outputs[0], _input(weighted_color, "Scale", 3))
    if isinstance(weight, (int, float)):
        weighted_alpha.inputs[1].default_value = float(weight)
    else:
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


def _blur_spiral_axes(group, angle, radius_x, radius_y, prefix, x, y):
    """Return the two axes of a blur spiral turned by the per-pixel ``angle``.

    Turning the axes once replaces a rotation for every tap: a tap in direction
    theta is ``cos(theta)`` steps along the first and ``sin(theta)`` along the
    second. Both are already in UV units.
    """
    links = group.links
    cosine = _math(group, "COSINE", f"{prefix} Spiral Cosine", x, y, angle).outputs[0]
    sine = _math(group, "SINE", f"{prefix} Spiral Sine", x, y - 160, angle).outputs[0]
    axes = []
    for name, u_factor, v_factor, flip, dy in (
        ("Along", cosine, sine, 1.0, 0), ("Across", sine, cosine, -1.0, -320),
    ):
        u = _math(group, "MULTIPLY", f"{prefix} {name} X", x + 180, y + dy, u_factor, radius_x).outputs[0]
        v = _math(group, "MULTIPLY", f"{prefix} {name} Y", x + 180, y + dy - 160, v_factor, radius_y).outputs[0]
        if flip < 0.0:
            u = _math(group, "MULTIPLY", f"{prefix} {name} X Turned", x + 360, y + dy, value_1=u, value_2=flip).outputs[0]
        axis = _node(group, "ShaderNodeCombineXYZ", f"{prefix} {name} Axis", x + 540, y + dy)
        links.new(u, axis.inputs["X"])
        links.new(v, axis.inputs["Y"])
        axes.append(axis.outputs[0])
    return axes


def _blur_spiral_uv(group, inp, axes, index, distance, prefix, x, y):
    """UV of golden-angle spiral tap ``index`` at ``distance`` (0..1 or socket)."""
    theta = float(index) * _BLUR_GOLDEN_ANGLE
    uv = inp.outputs["UV Vector"]
    if isinstance(distance, (int, float)):
        for name, axis, share, dx in (("Along", axes[0], math.cos(theta), 0), ("UV", axes[1], math.sin(theta), 180)):
            step = _vector_math(group, "MULTIPLY_ADD", f"{prefix} {name}", x + dx, y, axis)
            step.inputs[1].default_value = (share * distance,) * 3
            group.links.new(uv, step.inputs[2])
            uv = step.outputs[0]
        return uv
    along = _vector_math(group, "SCALE", f"{prefix} Along", x, y, axes[0])
    _input(along, "Scale", 3).default_value = math.cos(theta)
    direction = _vector_math(group, "MULTIPLY_ADD", f"{prefix} Direction", x + 180, y, axes[1])
    direction.inputs[1].default_value = (math.sin(theta),) * 3
    group.links.new(along.outputs[0], direction.inputs[2])
    scaled = _vector_math(group, "SCALE", f"{prefix} Distance", x + 360, y, direction.outputs[0])
    group.links.new(distance, _input(scaled, "Scale", 3))
    return _vector_math(group, "ADD", f"{prefix} UV", x + 540, y, scaled.outputs[0], uv).outputs[0]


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



def _key_color_distance(group, color, key, variation, *, prefix, x, y):
    """Distance of ``color`` from ``key``; returns the value socket.

    Light Variation first brings a darker or lighter shade of the key (a
    shadow on a green screen) to the key's own brightness, within a limit, so
    black lines never match. At zero this is the plain RGB distance.
    """
    key_dot = _vector_math(group, "DOT_PRODUCT", f"{prefix} Key Brightness", x, y, key, key)
    color_dot = _vector_math(group, "DOT_PRODUCT", f"{prefix} Color Brightness", x, y - 160, color, key)
    # The small offset keeps a black key at plain distance.
    key_safe = _math(group, "ADD", f"{prefix} Safe Key Brightness", x + 180, y, key_dot.outputs["Value"], 1.0e-4)
    color_safe = _math(group, "ADD", f"{prefix} Safe Color Brightness", x + 180, y - 160, color_dot.outputs["Value"], 1.0e-4)
    shade = _math(group, "DIVIDE", f"{prefix} Shade", x + 360, y - 80, color_safe.outputs[0], key_safe.outputs[0])
    darkest = _math(group, "MULTIPLY_ADD", f"{prefix} Darkest Shade", x + 360, y - 260, variation, -0.75, 1.0)
    lightest = _math(group, "ADD", f"{prefix} Lightest Shade", x + 360, y - 420, variation, 1.0)
    above = _math(group, "MAXIMUM", f"{prefix} Shade Above Darkest", x + 540, y - 80, shade.outputs[0], darkest.outputs[0])
    limited = _math(group, "MINIMUM", f"{prefix} Limited Shade", x + 720, y - 80, above.outputs[0], lightest.outputs[0])
    gain = _math(group, "DIVIDE", f"{prefix} Shade Gain", x + 900, y - 80, 1.0, limited.outputs[0])
    even = _vector_math(group, "SCALE", f"{prefix} Even Light", x + 1080, y, color)
    group.links.new(gain.outputs[0], even.inputs["Scale"])
    distance = _vector_math(group, "DISTANCE", f"{prefix} Distance", x + 1260, y, even.outputs[0], key)
    return _output(distance, "Value", 1)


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
    if source_opacity:
        # Added last: saved files match sockets by their creation number.
        _socket(group, "Source Key Light Variation", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, maximum=1.0)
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
        ck_distance = _key_color_distance(
            group, image.outputs["Color"], inp.outputs["Source Key Color"],
            inp.outputs["Source Key Light Variation"], prefix="Source Chroma", x=-2300, y=-900,
        )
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
        links.new(ck_distance, ck_range.inputs["Value"])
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
    group["fbp_track_matte_contract_version"] = 11 if source_opacity else 10
    if source_opacity:
        group["fbp_effect_contract_version"] = 2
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



def _source_image_node(group, name, x, y, interpolation="Linear"):
    node = _node(group, "ShaderNodeTexImage", name, x, y)
    node["fbp_matrix_source_image_node"] = True
    node["fbp_source_interpolation"] = interpolation
    try:
        node.interpolation = interpolation; node.extension = "EXTEND"
    except (AttributeError, TypeError, ValueError):
        pass
    return node



def _source_center_color(group, inp, prefix, x, y):
    """Sample the layer image at the current pixel, before any color effect."""
    image = _source_image_node(group, f"{prefix} Center Sample", x, y)
    group.links.new(inp.outputs["UV Vector"], image.inputs["Vector"])
    return image.outputs["Color"]


def _source_color_change(group, inp, prefix, x, y):
    """Return Color In minus the layer image at the same pixel.

    Neighbor samples come from the layer image, so they miss the color effects
    evaluated before this one. Adding this difference brings them to the same
    grade as the pixel being shaded; it is zero without earlier effects.
    """
    center = _source_center_color(group, inp, prefix, x, y)
    return _vector_math(
        group, "SUBTRACT", f"{prefix} Earlier Effects", x + 240, y,
        inp.outputs["Color In"], center,
    ).outputs[0]


def _graded_sample(group, color_socket, change_socket, prefix, x, y):
    """Add the earlier color effects to one neighbor sample, without overshoot."""
    graded = _vector_math(group, "ADD", f"{prefix} Graded", x, y, color_socket, change_socket)
    low = _vector_math(group, "MAXIMUM", f"{prefix} Graded Low", x + 190, y, graded.outputs[0])
    low.inputs[1].default_value = (0.0, 0.0, 0.0)
    # Above 1 only where the image itself is (HDR).
    limit = _vector_math(group, "MAXIMUM", f"{prefix} Graded Limit", x + 190, y - 120, color_socket)
    limit.inputs[1].default_value = (1.0, 1.0, 1.0)
    return _vector_math(group, "MINIMUM", f"{prefix} Graded High", x + 380, y, low.outputs[0], limit.outputs[0]).outputs[0]


def _graded_luma_average(group, inp, average_socket, prefix, x, y):
    """Shift a neighborhood luminance average by the earlier color effects."""
    center = _node(group, "ShaderNodeRGBToBW", f"{prefix} Center Luminance", x + 240, y)
    current = _node(group, "ShaderNodeRGBToBW", f"{prefix} Input Luminance", x + 240, y - 120)
    group.links.new(_source_center_color(group, inp, prefix, x, y), center.inputs[0])
    group.links.new(inp.outputs["Color In"], current.inputs[0])
    change = _math(group, "SUBTRACT", f"{prefix} Earlier Effects", x + 430, y, current.outputs[0], center.outputs[0])
    return _math(group, "ADD", f"{prefix} Graded Average", x + 620, y, average_socket, change.outputs[0]).outputs[0]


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



def _border_sockets(group):
    """Add the UV position of the four layer borders, 0 and 1 without Extend.

    The add-on moves them to the outer edge of the strips Extend adds
    (``_fbp_sync_extend_border_inputs``). Call it after every other socket:
    saved files match sockets by their creation number.
    """
    for name, default in FBP_BORDER_SOCKETS:
        _socket(group, name, "INPUT", "NodeSocketFloat", default=default)


def _border_distances(group, inp, x_socket, y_socket, prefix, x, y):
    """Return the UV distance to the nearest vertical and horizontal border."""
    result = []
    for index, (axis, socket, low, high) in enumerate((
        ("X", x_socket, "Border Left", "Border Right"),
        ("Y", y_socket, "Border Bottom", "Border Top"),
    )):
        row = y - index * 180
        from_low = _math(group, "SUBTRACT", f"{prefix} {low} Distance", x, row, socket, inp.outputs[low])
        from_high = _math(group, "SUBTRACT", f"{prefix} {high} Distance", x, row - 80, inp.outputs[high], socket)
        nearest = _math(group, "MINIMUM", f"{prefix} {axis} Border Distance", x + 170, row, from_low.outputs[0], from_high.outputs[0])
        result.append(nearest.outputs[0])
    return result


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



def _random_range(node, low, high):
    """Set the active Min/Max pair of a Random Value node for its data type."""
    mins = [s for s in node.inputs if s.name == "Min" and s.enabled]
    maxs = [s for s in node.inputs if s.name == "Max" and s.enabled]
    mins[0].default_value = low
    maxs[0].default_value = high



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

    def vector(self, operation, a, b=None, scale=None, label="", third=None):
        x, y = self._place()
        node = _vector_math(self.group, operation, f"{self.prefix} {label or operation.title()} {self.count}", x, y)
        self._feed(node.inputs[0], a)
        self._feed(node.inputs[1], b)
        self._feed(node.inputs[2], third)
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

    def sample(self, uv, label="Sample", interpolation="Linear"):
        x, y = self._place()
        node = _source_image_node(
            self.group, f"{self.prefix} {label} {self.count}", x, y, interpolation
        )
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
    reach = g.vector("SCALE", texel, scale=inp.outputs["Radius"], label="Reach")
    for sample in range(8):
        angle = math.radians(sample * 45.0 + (22.5 if turned else 0.0))
        group.links.new(
            g.vector("MULTIPLY_ADD", reach, (math.cos(angle), math.sin(angle), 0.0), third=inp.outputs["UV"], label="Sample UV"),
            out.inputs[f"UV {sample}"],
        )
    out.location = (g.x + 190 * (g.count // g.rows + 1), 0)


def _build_edge_distance_ring_inside(group):
    """How much of one ring lies inside the artwork, from its eight alphas."""
    for sample in range(8):
        _socket(group, f"Alpha {sample}", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Inside", "OUTPUT", "NodeSocketFloat")
    inp, out = _group_io(group)
    g = _Graph(group, "Ring", x=-600, y=700, rows=16)
    outside = g.math("SUBTRACT", 8.0, g.total([inp.outputs[f"Alpha {sample}"] for sample in range(8)]), label="Outside")
    # About a third of the ring outside counts as fully crossing the edge;
    # partial counts keep the falloff smooth between rings.
    crossing = g.clamp01(g.math("MULTIPLY", outside, 0.4), label="Crossing")
    group.links.new(g.math("SUBTRACT", 1.0, crossing, label="Inside"), out.inputs["Inside"])
    out.location = (g.x + 190 * (g.count // g.rows + 1), 0)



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
        "frame_by_plane.shader.color_mask": 4,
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
        "FELT_FUZZ": lambda: _create_felt_fuzz(canonical_name),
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


# The effect builders live in builtin_effects_geometry, _color, _mask and _uv;
# re-exported here (create_builtin_effect_group dispatches to them) and
# reloaded with this module.

if f"{__package__}.builtin_effects_uv" in sys.modules:
    importlib.reload(sys.modules[f"{__package__}.builtin_effects_uv"])
from .builtin_effects_uv import (  # noqa: E402
    _create_bulge_pinch,
    _create_hex_pixelate,
    _create_kaleidoscope,
    _create_lens_warp,
    _create_mosaic_jitter,
    _create_pixelate,
    _create_ripple_distortion,
    _create_slice_shift,
    _create_swirl,
    _create_uv_distortion,
    _create_wave_warp,
)


if f"{__package__}.builtin_effects_color" in sys.modules:
    importlib.reload(sys.modules[f"{__package__}.builtin_effects_color"])
from .builtin_effects_color import (  # noqa: E402
    _create_adaptive_threshold,
    _create_ascii_matrix,
    _create_bloom,
    _create_channel_mixer,
    _create_chromatic_aberration,
    _create_color_isolate,
    _create_crosshatch,
    _create_curves,
    _create_depth_blur,
    _create_digital_noise,
    _create_directional_blur,
    _create_dither,
    _create_dot_matrix,
    _create_edge_detect,
    _create_edge_work,
    _create_emboss,
    _create_false_color,
    _create_film_fade,
    _create_filter_presets,
    _create_gaussian_blur,
    _create_gradient_light,
    _create_gradient_map,
    _create_halftone,
    _create_ink,
    _create_layer_blend,
    _create_oil_paint,
    _create_pencil_sketch,
    _create_poster_edges,
    _create_recolor,
    _create_replace_color,
    _create_rgb_pixels,
    _create_rim,
    _create_riso_print,
    _create_shadow,
    _create_smooth_toon,
    _create_solarize,
    _create_stained_glass,
    _create_terminal_ascii,
    _create_tilt_shift,
    _create_triangle_blur,
    _create_tritone,
    _create_unsharp_mask,
    _create_white_balance,
)


if f"{__package__}.builtin_effects_mask" in sys.modules:
    importlib.reload(sys.modules[f"{__package__}.builtin_effects_mask"])
from .builtin_effects_mask import (  # noqa: E402
    _create_alpha_matte,
    _create_channel_mask,
    _create_clipping_mask,
    _create_color_mask,
    _create_edge_distance_mask,
    _create_gradient_mask,
    _create_imported_mask,
    _create_luma_matte,
    _create_luminance_mask,
    _create_noise_mask,
    _create_object_shape_mask,
    _create_voronoi_mask,
    _create_wave_mask,
)


if f"{__package__}.builtin_effects_geometry" in sys.modules:
    importlib.reload(sys.modules[f"{__package__}.builtin_effects_geometry"])
from .builtin_effects_geometry import (  # noqa: E402
    _create_accordion_fold,
    _create_camera_scale_lock,
    _create_crystal,
    _create_cutout_outline,
    _create_extrude,
    _create_felt_fuzz,
    _create_fiber_tufts,
    _create_frame_stack,
    _create_glass,
    _create_image_relief,
    _create_kinetic_tiles,
    _create_knit_crochet,
    _create_layered_echo,
    _create_mirror,
    _create_paper_shards,
    _create_sculpt_waves,
    _create_sphere_screen,
    _create_surface_conform,
    _create_text_matrix,
    _create_wind_bender,
)
