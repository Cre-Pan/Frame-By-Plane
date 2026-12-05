"""Generate the Frame By Plane compositor asset library (.blend + catalogs).

Runs inside Blender 5.3 or newer in background mode, without the add-on. It
builds depth-aware compositor node groups that work both as Scene Effects in
the 5.3 Compositor stack and as group nodes in any compositor tree, marks them
as assets and writes them, with their catalog file and an index, to
``frame_by_plane/assets/compositor_library``.

Usage:
    blender -b --factory-startup --python-exit-code 1 \\
        --python tools/build_compositor_library.py -- [--output DIR]

Every effect shares one layout: Image in, its own controls, Factor, and a
closed "Mask" panel. The mask can be Everywhere, Depth Range, Radial, Linear
or Luminance, can be inverted, and "Show Mask" displays it for setup. Depth
comes from a Render Layers node named ``FBP Render Layers`` inside each group;
the library stores it unbound and the add-on binds it to the scene and view
layer (and enables the Z pass) when it adds the effect.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import uuid
from pathlib import Path

import bpy


LIBRARY_VERSION = 1
LIBRARY_FOLDER = "compositor_library"
LIBRARY_FILENAME = "fbp_compositor.blend"
INDEX_FILENAME = "fbp_compositor_index.json"
CATALOG_FILENAME = "blender_assets.cats.txt"
CATALOG_NAMESPACE = uuid.UUID("5f0b2a8e-7c1d-4e6a-9b3f-0fb9a11e0002")
RENDER_LAYERS_NODE = "FBP Render Layers"

# Top-level "Compositing" is skipped by Blender when it builds menus, so the
# effects show up as Frame by Plane > Effects in Add Scene Effect.
CATALOG_EFFECTS = "Compositing/Frame by Plane/Effects"
CATALOG_MASKS = "Compositing/Frame by Plane/Masks"

MASK_ITEMS = ("Everywhere", "Depth Range", "Radial", "Linear", "Luminance")


# ---------------------------------------------------------------------------
# Small graph helpers
# ---------------------------------------------------------------------------


class Graph:
    def __init__(self, tree):
        self.tree = tree
        self.nodes = tree.nodes
        self.links = tree.links
        self.x = 0

    def node(self, idname, *, label="", location=None, **props):
        node = self.nodes.new(idname)
        if label:
            node.label = label
            node.name = label
        for key, value in props.items():
            setattr(node, key, value)
        if location is not None:
            node.location = location
        else:
            node.location = (self.x, 0)
            self.x += 200
        return node

    def link(self, socket_from, socket_to):
        self.links.new(socket_from, socket_to)

    def math(self, operation, a=None, b=None, *, label="", clamp=False):
        node = self.node("ShaderNodeMath", label=label, operation=operation, use_clamp=clamp)
        for index, value in enumerate((a, b)):
            self.feed(node.inputs[index], value)
        return node.outputs[0]

    def vmath(self, operation, a=None, b=None, *, label=""):
        node = self.node("ShaderNodeVectorMath", label=label, operation=operation)
        for index, value in enumerate((a, b)):
            self.feed(node.inputs[index], value)
        out = node.outputs.get("Value") if operation in {"LENGTH", "DOT_PRODUCT", "DISTANCE"} else node.outputs[0]
        return out

    def smooth(self, value, low, high, *, label=""):
        node = self.node("ShaderNodeMapRange", label=label, interpolation_type="SMOOTHSTEP", clamp=True)
        self.feed(node.inputs["Value"], value)
        self.feed(node.inputs["From Min"], low)
        self.feed(node.inputs["From Max"], high)
        node.inputs["To Min"].default_value = 0.0
        node.inputs["To Max"].default_value = 1.0
        return node.outputs["Result"]

    def mix_color(self, factor, a, b, *, label=""):
        node = self.node("ShaderNodeMix", label=label, data_type="RGBA", clamp_factor=True)
        self.feed(node.inputs[0], factor)
        self.feed(node.inputs[6], a)
        self.feed(node.inputs[7], b)
        return node.outputs[2]

    def switch(self, data_type, condition, false_value, true_value, *, label=""):
        node = self.node("GeometryNodeSwitch", label=label, input_type=data_type)
        self.feed(node.inputs[0], condition)
        self.feed(node.inputs[1], false_value)
        self.feed(node.inputs[2], true_value)
        return node.outputs[0]

    def feed(self, socket, value):
        if value is None:
            return
        if hasattr(value, "is_output") and value.is_output:
            self.link(value, socket)
        else:
            socket.default_value = value


def socket(tree, name, in_out, socket_type, *, default=None, minimum=None, maximum=None,
           subtype=None, parent=None, description=""):
    item = tree.interface.new_socket(name, in_out=in_out, socket_type=socket_type, parent=parent)
    if description:
        item.description = description
    if subtype and hasattr(item, "subtype"):
        item.subtype = subtype
    if default is not None and hasattr(item, "default_value"):
        item.default_value = default
    if minimum is not None and hasattr(item, "min_value"):
        item.min_value = minimum
    if maximum is not None and hasattr(item, "max_value"):
        item.max_value = maximum
    return item


def group_io(graph):
    group_in = graph.node("NodeGroupInput", location=(-900, 0))
    group_out = graph.node("NodeGroupOutput", location=(1400, 0))
    return group_in, group_out


def tag(tree, key, role, description, catalog):
    tree["fbp_owned"] = True
    tree["fbp_compositor_library_id"] = key
    tree["fbp_compositor_library_version"] = LIBRARY_VERSION
    tree["fbp_role"] = role
    tree.asset_mark()
    data = tree.asset_data
    data.catalog_id = catalog_uuid(catalog)
    data.description = description
    data.author = "Frame By Plane"
    data.license = "GPL-3.0-or-later"
    for word in ("Frame By Plane", "Depth" if "depth" in description.lower() else "", role.title()):
        if word:
            data.tags.new(word, skip_if_exists=True)


def catalog_uuid(path: str) -> str:
    return str(uuid.uuid5(CATALOG_NAMESPACE, path))


# ---------------------------------------------------------------------------
# Shared core groups
# ---------------------------------------------------------------------------


def build_mask_core():
    """FBP Mask: Depth Range, Radial, Linear or Luminance mask from inputs."""
    tree = bpy.data.node_groups.new("FBP Mask", "CompositorNodeTree")
    socket(tree, "Image", "INPUT", "NodeSocketColor", default=(1, 1, 1, 1))
    socket(tree, "Depth", "INPUT", "NodeSocketFloat", default=0.0,
           description="Camera distance in Blender units, from the Depth pass")
    socket(tree, "Type", "INPUT", "NodeSocketMenu")
    socket(tree, "Near", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, subtype="DISTANCE")
    socket(tree, "Far", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.0, subtype="DISTANCE")
    socket(tree, "Depth Falloff", "INPUT", "NodeSocketFloat", default=2.0, minimum=0.0, subtype="DISTANCE")
    socket(tree, "Center", "INPUT", "NodeSocketVector", default=(0.0, 0.0, 0.0))
    socket(tree, "Size", "INPUT", "NodeSocketFloat", default=0.35, minimum=0.0)
    socket(tree, "Softness", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0)
    socket(tree, "Angle", "INPUT", "NodeSocketFloat", default=0.0, subtype="ANGLE")
    socket(tree, "Low", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, maximum=1.0, subtype="FACTOR")
    socket(tree, "High", "INPUT", "NodeSocketFloat", default=0.75, minimum=0.0, maximum=1.0, subtype="FACTOR")
    socket(tree, "Invert", "INPUT", "NodeSocketBool", default=False)
    socket(tree, "Mask", "OUTPUT", "NodeSocketFloat")

    g = Graph(tree)
    gi, go = group_io(g)
    o = gi.outputs

    # Depth range: 1 between Near and Far, smooth falloff outside.
    near_in = g.smooth(o["Depth"], g.math("SUBTRACT", o["Near"], o["Depth Falloff"]), o["Near"], label="Near Edge")
    far_out = g.smooth(o["Depth"], o["Far"], g.math("ADD", o["Far"], o["Depth Falloff"]), label="Far Edge")
    depth_mask = g.math("MULTIPLY", near_in, g.math("SUBTRACT", 1.0, far_out), label="Depth Range")

    coords = g.node("CompositorNodeImageCoordinates", label="Coordinates")
    g.link(o["Image"], coords.inputs["Image"])
    offset = g.vmath("SUBTRACT", coords.outputs["Uniform"], o["Center"], label="Offset")

    # Radial: 1 inside Size, fading out over Softness.
    distance = g.vmath("LENGTH", offset, label="Distance")
    radial = g.math("SUBTRACT", 1.0, g.smooth(distance, o["Size"], g.math("ADD", o["Size"], o["Softness"])), label="Radial")

    # Linear: a band of half-width Size across the frame, rotated by Angle.
    sep = g.node("ShaderNodeSeparateXYZ", label="Split Offset")
    g.link(offset, sep.inputs[0])
    along = g.math(
        "ADD",
        g.math("MULTIPLY", sep.outputs["X"], g.math("SINE", o["Angle"])),
        g.math("MULTIPLY", sep.outputs["Y"], g.math("COSINE", o["Angle"])),
        label="Across Band",
    )
    band = g.math("ABSOLUTE", along)
    linear = g.math("SUBTRACT", 1.0, g.smooth(band, o["Size"], g.math("ADD", o["Size"], o["Softness"])), label="Linear")

    # Luminance between Low and High.
    luma = g.node("CompositorNodeRGBToBW", label="Luminance")
    g.link(o["Image"], luma.inputs[0])
    luminance = g.smooth(luma.outputs[0], o["Low"], o["High"], label="Luminance Mask")

    menu = g.node("GeometryNodeMenuSwitch", label="Mask Type", data_type="FLOAT")
    menu.enum_items.clear()
    for name in MASK_ITEMS:
        menu.enum_items.new(name)
    g.link(o["Type"], menu.inputs["Menu"])
    values = {"Everywhere": 1.0, "Depth Range": depth_mask, "Radial": radial, "Linear": linear, "Luminance": luminance}
    for name in MASK_ITEMS:
        g.feed(menu.inputs[name], values[name])

    inverted = g.math("SUBTRACT", 1.0, menu.outputs[0])
    result = g.switch("FLOAT", o["Invert"], menu.outputs[0], inverted, label="Invert")
    g.link(result, go.inputs["Mask"])
    tree.interface.items_tree["Type"].default_value = "Everywhere"
    tag(tree, "MASK", "mask", "Depth Range, Radial, Linear or Luminance mask with softness and invert", CATALOG_MASKS)
    return tree


def build_scene_depth(scene, view_layer):
    """FBP Scene Depth: the Depth pass, plus 0..1 between Near and Far."""
    tree = bpy.data.node_groups.new("FBP Scene Depth", "CompositorNodeTree")
    socket(tree, "Near", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, subtype="DISTANCE")
    socket(tree, "Far", "INPUT", "NodeSocketFloat", default=20.0, minimum=0.0, subtype="DISTANCE")
    socket(tree, "Depth", "OUTPUT", "NodeSocketFloat")
    socket(tree, "Normalized", "OUTPUT", "NodeSocketFloat")
    g = Graph(tree)
    gi, go = group_io(g)
    depth = render_layers_depth(g, scene, view_layer)
    node = g.node("ShaderNodeMapRange", label="Normalize", clamp=True)
    g.link(depth, node.inputs["Value"])
    g.link(gi.outputs["Near"], node.inputs["From Min"])
    g.link(gi.outputs["Far"], node.inputs["From Max"])
    g.link(depth, go.inputs["Depth"])
    g.link(node.outputs["Result"], go.inputs["Normalized"])
    tag(tree, "SCENE_DEPTH", "utility", "Scene depth pass in Blender units and normalized between Near and Far", CATALOG_MASKS)
    return tree


def render_layers_depth(g, scene, view_layer):
    rl = g.node("CompositorNodeRLayers", label=RENDER_LAYERS_NODE, location=(-900, -500))
    rl.scene = scene
    rl.layer = view_layer.name
    return rl.outputs["Depth"]


# ---------------------------------------------------------------------------
# Effects
# ---------------------------------------------------------------------------


def effect_shell(name, key, description, controls, scene, view_layer, mask_type="Everywhere"):
    """Create an effect wrapper and return (tree, graph, inputs, image, depth, finish)."""
    tree = bpy.data.node_groups.new(name, "CompositorNodeTree")
    socket(tree, "Image", "INPUT", "NodeSocketColor", default=(0, 0, 0, 1))
    for spec in controls:
        socket(tree, spec[0], "INPUT", spec[1], **spec[2])
    socket(tree, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0, subtype="FACTOR")
    panel = tree.interface.new_panel("Mask", default_closed=True)
    socket(tree, "Mask Type", "INPUT", "NodeSocketMenu", parent=panel)
    socket(tree, "Near", "INPUT", "NodeSocketFloat", default=0.0, minimum=0.0, subtype="DISTANCE", parent=panel)
    socket(tree, "Far", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.0, subtype="DISTANCE", parent=panel)
    socket(tree, "Depth Falloff", "INPUT", "NodeSocketFloat", default=2.0, minimum=0.0, subtype="DISTANCE", parent=panel)
    socket(tree, "Center", "INPUT", "NodeSocketVector", default=(0.0, 0.0, 0.0), parent=panel)
    socket(tree, "Size", "INPUT", "NodeSocketFloat", default=0.35, minimum=0.0, parent=panel)
    socket(tree, "Softness", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, parent=panel)
    socket(tree, "Angle", "INPUT", "NodeSocketFloat", default=0.0, subtype="ANGLE", parent=panel)
    socket(tree, "Low", "INPUT", "NodeSocketFloat", default=0.25, minimum=0.0, maximum=1.0, subtype="FACTOR", parent=panel)
    socket(tree, "High", "INPUT", "NodeSocketFloat", default=0.75, minimum=0.0, maximum=1.0, subtype="FACTOR", parent=panel)
    socket(tree, "Invert Mask", "INPUT", "NodeSocketBool", default=False, parent=panel)
    socket(tree, "Show Mask", "INPUT", "NodeSocketBool", default=False, parent=panel)
    socket(tree, "Image", "OUTPUT", "NodeSocketColor")
    socket(tree, "Mask", "OUTPUT", "NodeSocketFloat")

    g = Graph(tree)
    gi, go = group_io(g)
    depth = render_layers_depth(g, scene, view_layer)
    o = gi.outputs

    def finish(processed):
        mask_node = g.node("CompositorNodeGroup", label="Mask", location=(800, -400))
        mask_node.node_tree = bpy.data.node_groups["FBP Mask"]
        g.link(o["Image"], mask_node.inputs["Image"])
        g.link(depth, mask_node.inputs["Depth"])
        g.link(o["Mask Type"], mask_node.inputs["Type"])
        for source, target in (
            ("Near", "Near"), ("Far", "Far"), ("Depth Falloff", "Depth Falloff"),
            ("Center", "Center"), ("Size", "Size"), ("Softness", "Softness"),
            ("Angle", "Angle"), ("Low", "Low"), ("High", "High"), ("Invert Mask", "Invert"),
        ):
            g.link(o[source], mask_node.inputs[target])
        mask = mask_node.outputs["Mask"]
        amount = g.math("MULTIPLY", mask, o["Factor"], label="Amount", clamp=True)
        mixed = g.mix_color(amount, o["Image"], processed, label="Apply")
        show = g.node("CompositorNodeCombineColor", label="Mask View")
        for index in range(3):
            g.link(mask, show.inputs[index])
        show.inputs[3].default_value = 1.0
        result = g.switch("RGBA", o["Show Mask"], mixed, show.outputs[0], label="Show Mask")
        g.link(result, go.inputs["Image"])
        g.link(mask, go.inputs["Mask"])
        tree.interface.items_tree["Mask Type"].default_value = mask_type
        if hasattr(tree, "allow_usage_in_scene_compositor_effect"):
            tree.allow_usage_in_scene_compositor_effect = True
        tag(tree, key, "effect", description, CATALOG_EFFECTS)
        return tree

    return tree, g, o, depth, finish


def keep_alpha(g, image, color):
    """Return color with the alpha of image."""
    sep = g.node("CompositorNodeSeparateColor", label="Source Alpha")
    g.link(image, sep.inputs[0])
    node = g.node("CompositorNodeSetAlpha", label="Keep Alpha")
    node.inputs["Type"].default_value = "Replace Alpha"
    g.feed(node.inputs["Image"], color)
    g.link(sep.outputs["Alpha"], node.inputs["Alpha"])
    return node.outputs[0]


def build_depth_blur(scene, view_layer):
    _, g, o, depth, finish = effect_shell(
        "FBP Depth Blur", "DEPTH_BLUR",
        "Depth of field from the Depth pass: sharp around Focus Distance, blurred before and after",
        (
            ("Focus Distance", "NodeSocketFloat", dict(default=8.0, minimum=0.0, subtype="DISTANCE")),
            ("Focus Range", "NodeSocketFloat", dict(default=1.0, minimum=0.0, subtype="DISTANCE")),
            ("Transition", "NodeSocketFloat", dict(default=6.0, minimum=0.001, subtype="DISTANCE")),
            ("Blur Size", "NodeSocketFloat", dict(default=24.0, minimum=0.0, maximum=512.0)),
            ("Blades", "NodeSocketInt", dict(default=6, minimum=0, maximum=16)),
        ),
        scene, view_layer,
    )
    away = g.math("SUBTRACT", g.math("ABSOLUTE", g.math("SUBTRACT", depth, o["Focus Distance"])), o["Focus Range"])
    amount = g.math("DIVIDE", away, o["Transition"], clamp=True, label="Blur Amount")
    bokeh = g.node("CompositorNodeBokehImage", label="Bokeh")
    blades = bokeh.inputs.get("Flaps")
    if blades is not None:
        g.link(o["Blades"], blades)
    blur = g.node("CompositorNodeBokehBlur", label="Bokeh Blur")
    g.link(o["Image"], blur.inputs["Image"])
    g.link(bokeh.outputs[0], blur.inputs["Bokeh"])
    g.link(o["Blur Size"], blur.inputs["Size"])
    g.link(amount, blur.inputs["Mask"])
    return finish(blur.outputs[0])


def build_depth_fog(scene, view_layer):
    _, g, o, depth, finish = effect_shell(
        "FBP Depth Fog", "DEPTH_FOG",
        "Atmospheric depth: fade distant planes toward a fog color and desaturate them",
        (
            ("Fog Color", "NodeSocketColor", dict(default=(0.62, 0.70, 0.82, 1.0))),
            ("Start", "NodeSocketFloat", dict(default=4.0, minimum=0.0, subtype="DISTANCE")),
            ("End", "NodeSocketFloat", dict(default=40.0, minimum=0.0, subtype="DISTANCE")),
            ("Density", "NodeSocketFloat", dict(default=1.0, minimum=0.05, maximum=8.0)),
            ("Max Fog", "NodeSocketFloat", dict(default=0.85, minimum=0.0, maximum=1.0, subtype="FACTOR")),
            ("Desaturate", "NodeSocketFloat", dict(default=0.4, minimum=0.0, maximum=1.0, subtype="FACTOR")),
        ),
        scene, view_layer,
    )
    span = g.node("ShaderNodeMapRange", label="Fog Span", clamp=True)
    g.link(depth, span.inputs["Value"])
    g.link(o["Start"], span.inputs["From Min"])
    g.link(o["End"], span.inputs["From Max"])
    fog = g.math("MULTIPLY", g.math("POWER", span.outputs["Result"], o["Density"]), o["Max Fog"], label="Fog")
    gray = g.node("CompositorNodeRGBToBW", label="Gray")
    g.link(o["Image"], gray.inputs[0])
    desat = g.mix_color(g.math("MULTIPLY", fog, o["Desaturate"]), o["Image"], gray.outputs[0], label="Desaturate")
    fogged = g.mix_color(fog, desat, o["Fog Color"], label="Fog Mix")
    return finish(keep_alpha(g, o["Image"], fogged))


def build_depth_outline(scene, view_layer):
    _, g, o, depth, finish = effect_shell(
        "FBP Depth Outline", "DEPTH_OUTLINE",
        "Ink lines where depth jumps between planes, plus optional color edges",
        (
            ("Line Color", "NodeSocketColor", dict(default=(0.02, 0.02, 0.03, 1.0))),
            ("Depth Sensitivity", "NodeSocketFloat", dict(default=1.0, minimum=0.0, maximum=20.0)),
            ("Color Edges", "NodeSocketFloat", dict(default=0.0, minimum=0.0, maximum=1.0, subtype="FACTOR")),
            ("Threshold", "NodeSocketFloat", dict(default=0.15, minimum=0.0, maximum=1.0, subtype="FACTOR")),
            ("Thickness", "NodeSocketInt", dict(default=1, minimum=0, maximum=16)),
        ),
        scene, view_layer,
    )
    # Log depth keeps far planes from producing huge Sobel responses.
    log_depth = g.math("LOGARITHM", g.math("ADD", depth, 1.0), math.e, label="Log Depth")
    scaled = g.math("MULTIPLY", log_depth, o["Depth Sensitivity"])
    depth_rgb = g.node("CompositorNodeCombineColor", label="Depth Image")
    for index in range(3):
        g.link(scaled, depth_rgb.inputs[index])
    depth_edges = g.node("CompositorNodeFilter", label="Depth Edges")
    g.link(depth_rgb.outputs[0], depth_edges.inputs["Image"])
    depth_edges.inputs["Type"].default_value = "Sobel"
    color_edges = g.node("CompositorNodeFilter", label="Color Edges")
    g.link(o["Image"], color_edges.inputs["Image"])
    color_edges.inputs["Type"].default_value = "Sobel"
    depth_bw = g.node("CompositorNodeRGBToBW", label="Depth Edge Strength")
    g.link(depth_edges.outputs[0], depth_bw.inputs[0])
    color_bw = g.node("CompositorNodeRGBToBW", label="Color Edge Strength")
    g.link(color_edges.outputs[0], color_bw.inputs[0])
    edges = g.math("MAXIMUM", depth_bw.outputs[0], g.math("MULTIPLY", color_bw.outputs[0], o["Color Edges"]))
    lines = g.smooth(edges, o["Threshold"], g.math("ADD", o["Threshold"], 0.05), label="Lines")
    dilate = g.node("CompositorNodeDilateErode", label="Thickness")
    g.link(lines, dilate.inputs["Mask"])
    g.link(o["Thickness"], dilate.inputs["Size"])
    inked = g.mix_color(dilate.outputs[0], o["Image"], o["Line Color"], label="Ink")
    return finish(keep_alpha(g, o["Image"], inked))


def build_blur(scene, view_layer):
    _, g, o, _depth, finish = effect_shell(
        "FBP Masked Blur", "MASKED_BLUR",
        "Gaussian blur limited by the mask: Linear and inverted gives tilt-shift, Depth Range blurs one depth band",
        (("Blur Size", "NodeSocketFloat", dict(default=12.0, minimum=0.0, maximum=512.0)),),
        scene, view_layer, mask_type="Linear",
    )
    size = g.node("ShaderNodeCombineXYZ", label="Blur Size XY")
    g.link(o["Blur Size"], size.inputs[0])
    g.link(o["Blur Size"], size.inputs[1])
    blur = g.node("CompositorNodeBlur", label="Blur")
    g.link(o["Image"], blur.inputs["Image"])
    g.link(size.outputs[0], blur.inputs["Size"])
    blur.inputs["Type"].default_value = "Gaussian"
    tree = finish(blur.outputs[0])
    tree.interface.items_tree["Invert Mask"].default_value = True
    return tree


def build_painterly(scene, view_layer):
    _, g, o, _depth, finish = effect_shell(
        "FBP Painterly", "PAINTERLY",
        "Painted look with the Kuwahara filter, optionally only on a depth band or region",
        (
            ("Brush Size", "NodeSocketFloat", dict(default=6.0, minimum=0.0, maximum=100.0)),
            ("Sharpness", "NodeSocketFloat", dict(default=0.5, minimum=0.0, maximum=1.0, subtype="FACTOR")),
            ("Eccentricity", "NodeSocketFloat", dict(default=1.0, minimum=0.0, maximum=2.0)),
        ),
        scene, view_layer,
    )
    node = g.node("CompositorNodeKuwahara", label="Kuwahara")
    g.link(o["Image"], node.inputs["Image"])
    g.link(o["Brush Size"], node.inputs["Size"])
    g.link(o["Sharpness"], node.inputs["Sharpness"])
    g.link(o["Eccentricity"], node.inputs["Eccentricity"])
    node.inputs["Type"].default_value = "Anisotropic"
    return finish(node.outputs[0])


def build_posterize(scene, view_layer):
    _, g, o, _depth, finish = effect_shell(
        "FBP Posterize", "POSTERIZE",
        "Flat color bands like cel shading or print, optionally limited by the mask",
        (("Steps", "NodeSocketFloat", dict(default=6.0, minimum=2.0, maximum=1024.0)),),
        scene, view_layer,
    )
    node = g.node("CompositorNodePosterize", label="Posterize")
    g.link(o["Image"], node.inputs["Image"])
    g.link(o["Steps"], node.inputs["Steps"])
    return finish(node.outputs[0])


def build_pixelate(scene, view_layer):
    _, g, o, _depth, finish = effect_shell(
        "FBP Pixelate", "PIXELATE",
        "Pixel-art blocks, optionally only on a depth band or region",
        (("Pixel Size", "NodeSocketInt", dict(default=8, minimum=1, maximum=256)),),
        scene, view_layer,
    )
    node = g.node("CompositorNodePixelate", label="Pixelate")
    g.link(o["Image"], node.inputs["Color"])
    g.link(o["Pixel Size"], node.inputs["Size"])
    return finish(node.outputs[0])


def build_grade(scene, view_layer):
    _, g, o, _depth, finish = effect_shell(
        "FBP Masked Grade", "MASKED_GRADE",
        "Hue, saturation, brightness and tint inside the mask, for example only on the background planes",
        (
            ("Hue", "NodeSocketFloat", dict(default=0.5, minimum=0.0, maximum=1.0, subtype="FACTOR")),
            ("Saturation", "NodeSocketFloat", dict(default=1.0, minimum=0.0, maximum=2.0)),
            ("Brightness", "NodeSocketFloat", dict(default=1.0, minimum=0.0, maximum=2.0)),
            ("Tint", "NodeSocketColor", dict(default=(1.0, 0.82, 0.62, 1.0))),
            ("Tint Amount", "NodeSocketFloat", dict(default=0.0, minimum=0.0, maximum=1.0, subtype="FACTOR")),
        ),
        scene, view_layer, mask_type="Depth Range",
    )
    hsv = g.node("CompositorNodeHueSat", label="Hue Saturation Value")
    g.link(o["Image"], hsv.inputs["Image"])
    g.link(o["Hue"], hsv.inputs["Hue"])
    g.link(o["Saturation"], hsv.inputs["Saturation"])
    g.link(o["Brightness"], hsv.inputs["Value"])
    tint = g.node("ShaderNodeMix", label="Tint", data_type="RGBA", blend_type="MULTIPLY", clamp_factor=True)
    g.link(o["Tint Amount"], tint.inputs[0])
    g.link(hsv.outputs[0], tint.inputs[6])
    g.link(o["Tint"], tint.inputs[7])
    tree = finish(keep_alpha(g, o["Image"], tint.outputs[2]))
    # Visible by default: cooler, less saturated planes from 10 units away.
    items = tree.interface.items_tree
    items["Saturation"].default_value = 0.6
    items["Tint"].default_value = (0.70, 0.80, 1.0, 1.0)
    items["Tint Amount"].default_value = 0.35
    items["Near"].default_value = 10.0
    items["Far"].default_value = 10000.0
    return tree


EFFECT_BUILDERS = (
    build_depth_blur,
    build_depth_fog,
    build_depth_outline,
    build_blur,
    build_grade,
    build_painterly,
    build_posterize,
    build_pixelate,
)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def write_catalogs(folder: Path):
    lines = [
        "# This is an Asset Catalog Definition file for Blender.",
        "# Generated by tools/build_compositor_library.py; do not edit by hand.",
        "VERSION 1",
        "",
    ]
    seen = set()
    for path in sorted((CATALOG_EFFECTS, CATALOG_MASKS)):
        parts = path.split("/")
        for depth in range(1, len(parts) + 1):
            sub = "/".join(parts[:depth])
            if sub not in seen:
                seen.add(sub)
                lines.append(f"{catalog_uuid(sub)}:{sub}:{sub.replace('/', '-')}")
    (folder / CATALOG_FILENAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    return parser.parse_args(argv)


def main() -> int:
    if bpy.app.version < (5, 3, 0):
        print("The compositor library needs Blender 5.3 or newer (Scene Effects stack)")
        return 1
    args = parse_args()
    output = (args.output or Path(__file__).resolve().parents[1] / "frame_by_plane" / "assets" / LIBRARY_FOLDER).resolve()
    output.mkdir(parents=True, exist_ok=True)

    scene = bpy.context.scene
    view_layer = scene.view_layers[0]
    view_layer.use_pass_z = True

    trees = [build_mask_core(), build_scene_depth(scene, view_layer)]
    trees += [builder(scene, view_layer) for builder in EFFECT_BUILDERS]

    # Store Render Layers unbound: binding happens per scene in the add-on.
    for tree in trees:
        node = tree.nodes.get(RENDER_LAYERS_NODE)
        if node is not None:
            node.scene = None

    path = output / LIBRARY_FILENAME
    bpy.data.libraries.write(str(path), set(trees), fake_user=True, compress=True)
    index = {
        "version": LIBRARY_VERSION,
        "blender": bpy.app.version_string,
        "file": LIBRARY_FILENAME,
        "groups": {
            tree["fbp_compositor_library_id"]: {
                "name": tree.name,
                "role": tree["fbp_role"],
                "description": tree.asset_data.description,
            }
            for tree in trees
        },
    }
    (output / INDEX_FILENAME).write_text(json.dumps(index, indent=1, sort_keys=True), encoding="utf-8")
    write_catalogs(output)
    print(f"FBP compositor library: {len(trees)} groups, {path.stat().st_size} bytes -> {path}")
    return 0


if __name__ == "__main__":
    code = main()
    if code:
        sys.exit(code)
