"""Generate the Frame By Plane 2D compositor effects library (.blend + catalogs).

Runs inside Blender 5.3 or newer in background mode, without the add-on. It
rebuilds the Frame By Plane image effects (Turbulence, Halftone, Riso Print,
Swirl, Ink, ...) as compositor node groups that need no render passes, so the
same group works three ways:

* as a Scene Effect in the 5.3 Compositor stack (Add Scene Effect);
* as a strip modifier in the Video Sequencer (Add Modifier);
* as a group node in any compositor tree.

The groups are marked as assets in catalogs that match the ones of Blender's
own Essentials library (Camera & Lens Effects, Creative, Mask), plus new ones
for the Frame By Plane families (Blur & Sharpen, Color, Distort, Light,
Pixel & Print). The add-on registers the output folder as an asset library,
so Blender lists the effects inside its own menus.

Usage:
    blender -b --factory-startup --python-exit-code 1 \\
        --python tools/build_compositor_effects.py -- [--output DIR] [--export-previews DIR]

Every asset gets a thumbnail of the effect on a sample picture, rendered by
compositor_previews.py; --export-previews also saves them as PNG files.

Every effect has Image in, Factor, its own controls and Image out. Mask
effects make the image transparent outside the mask and also output it.

Depth Fog and Depth Blur come from build_compositor_library.py. They read the
Depth pass of the scene, so they are Scene Effects and group nodes only, never
strip modifiers, and the add-on binds them to the scene once they are added.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import uuid
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_compositor_library as depth_library  # noqa: E402
from build_compositor_library import Graph, socket  # noqa: E402
from compositor_previews import add_depth_previews, add_previews  # noqa: E402


LIBRARY_VERSION = 1
LIBRARY_FOLDER = "compositor_effects"
LIBRARY_FILENAME = "fbp_compositor_effects.blend"
INDEX_FILENAME = "fbp_compositor_effects_index.json"
CATALOG_FILENAME = "blender_assets.cats.txt"
CATALOG_NAMESPACE = uuid.UUID("5f0b2a8e-7c1d-4e6a-9b3f-0fb9a11e0003")

# Blender drops the top-level "Compositing" when it builds the Add Scene
# Effect and Add Modifier menus. Catalogs that already exist in Essentials
# reuse its UUIDs, so both libraries share one folder.
CATALOGS = {
    "Compositing": "a9683cf8-6e3d-4d54-9621-689ef9ecc214",
    "Compositing/Camera & Lens Effects": "81249800-1dfd-4eec-9257-20019aa3ef5d",
    "Compositing/Creative": "679c9c61-2227-41c9-b483-0112dcd65b71",
    "Compositing/Mask": "daa42d0b-0cfc-4e0e-87ea-a826249b5830",
    "Compositing/Utilities": "d45c1e49-afbc-446f-a4c8-b07c95404d1f",
    "Compositing/Blur & Sharpen": None,
    "Compositing/Color": None,
    "Compositing/Distort": None,
    "Compositing/Light": None,
    "Compositing/Pixel & Print": None,
}

CAMERA = "Camera & Lens Effects"
BLUR = "Blur & Sharpen"
COLOR = "Color"
CREATIVE = "Creative"
DISTORT = "Distort"
LIGHT = "Light"
PIXEL = "Pixel & Print"
MASK = "Mask"

TAU = math.tau


def catalog_uuid(path: str) -> str:
    known = CATALOGS.get(path)
    return known or str(uuid.uuid5(CATALOG_NAMESPACE, path))


# ---------------------------------------------------------------------------
# Graph helpers for image effects
# ---------------------------------------------------------------------------


class FX(Graph):
    """Graph with the image helpers every effect uses."""

    def __init__(self, tree, image):
        super().__init__(tree)
        self.image = image
        self._coords = None
        self._dims = None
        self._frame = None

    # -- values --------------------------------------------------------------

    def m(self, op, a=None, b=None, c=None, *, clamp=False):
        node = self.node("ShaderNodeMath", operation=op, use_clamp=clamp)
        for index, value in enumerate((a, b, c)):
            self.feed(node.inputs[index], value)
        return node.outputs[0]

    def v(self, op, a=None, b=None, *, scale=None):
        node = self.node("ShaderNodeVectorMath", operation=op)
        for index, value in enumerate((a, b)):
            self.feed(node.inputs[index], value)
        if scale is not None:
            self.feed(node.inputs["Scale"], scale)
        if op in {"LENGTH", "DOT_PRODUCT", "DISTANCE"}:
            return node.outputs["Value"]
        return node.outputs["Vector"]

    def xyz(self, x=0.0, y=0.0, z=0.0):
        node = self.node("ShaderNodeCombineXYZ")
        for index, value in enumerate((x, y, z)):
            self.feed(node.inputs[index], value)
        return node.outputs[0]

    def sxyz(self, vector):
        node = self.node("ShaderNodeSeparateXYZ")
        self.feed(node.inputs[0], vector)
        return node.outputs["X"], node.outputs["Y"], node.outputs["Z"]

    def rgba(self, r, g, b, a=1.0):
        node = self.node("CompositorNodeCombineColor")
        for index, value in enumerate((r, g, b, a)):
            self.feed(node.inputs[index], value)
        return node.outputs[0]

    def srgba(self, image):
        node = self.node("CompositorNodeSeparateColor")
        self.feed(node.inputs[0], image)
        return node.outputs["Red"], node.outputs["Green"], node.outputs["Blue"], node.outputs["Alpha"]

    def gray(self, value):
        return self.rgba(value, value, value, 1.0)

    def luma(self, image):
        node = self.node("CompositorNodeRGBToBW")
        self.feed(node.inputs[0], image)
        return node.outputs[0]

    def mix(self, factor, a, b, blend="MIX"):
        node = self.node("ShaderNodeMix", data_type="RGBA", blend_type=blend, clamp_factor=True)
        self.feed(node.inputs[0], factor)
        self.feed(node.inputs[6], a)
        self.feed(node.inputs[7], b)
        return node.outputs[2]

    def mixf(self, factor, a, b):
        node = self.node("ShaderNodeMix", data_type="FLOAT", clamp_factor=True)
        self.feed(node.inputs[0], factor)
        self.feed(node.inputs[2], a)
        self.feed(node.inputs[3], b)
        return node.outputs[0]

    def mixv(self, factor, a, b):
        node = self.node("ShaderNodeMix", data_type="VECTOR", clamp_factor=True)
        self.feed(node.inputs[0], factor)
        self.feed(node.inputs[4], a)
        self.feed(node.inputs[5], b)
        return node.outputs[1]

    def remap(self, value, from_min, from_max, to_min=0.0, to_max=1.0, *, clamp=True):
        node = self.node("ShaderNodeMapRange", clamp=clamp)
        self.feed(node.inputs["Value"], value)
        self.feed(node.inputs["From Min"], from_min)
        self.feed(node.inputs["From Max"], from_max)
        self.feed(node.inputs["To Min"], to_min)
        self.feed(node.inputs["To Max"], to_max)
        return node.outputs["Result"]

    def band(self, value, edge, softness):
        """Smooth 0 -> 1 step centred on edge, softness wide."""
        half = self.m("MAXIMUM", self.m("MULTIPLY", softness, 0.5), 0.0005)
        return self.smooth(value, self.m("SUBTRACT", edge, half), self.m("ADD", edge, half))

    def switch_color(self, condition, false_value, true_value):
        return self.switch("RGBA", condition, false_value, true_value)

    def menu(self, data_type, menu_socket, items):
        node = self.node("GeometryNodeMenuSwitch", data_type=data_type)
        node.enum_items.clear()
        for name, _value in items:
            node.enum_items.new(name)
        self.feed(node.inputs["Menu"], menu_socket)
        for name, value in items:
            self.feed(node.inputs[name], value)
        return node.outputs[0]

    def ramp(self, factor, stops):
        node = self.node("ShaderNodeValToRGB")
        elements = node.color_ramp.elements
        while len(elements) > 1:
            elements.remove(elements[-1])
        for index, (position, color) in enumerate(stops):
            element = elements[0] if index == 0 else elements.new(position)
            element.position = position
            element.color = color
        self.feed(node.inputs["Factor"], factor)
        return node.outputs["Color"]

    # -- image ---------------------------------------------------------------

    def coords(self):
        if self._coords is None:
            self._coords = self.node("CompositorNodeImageCoordinates", label="Coordinates")
            self.feed(self._coords.inputs["Image"], self.image)
        return self._coords

    def uv(self):
        return self.coords().outputs["Normalized"]

    def uniform(self):
        return self.coords().outputs["Uniform"]

    def pixel(self):
        return self.coords().outputs["Pixel"]

    def dims(self):
        """Image size in pixels as a vector (width, height, 0)."""
        if self._dims is None:
            info = self.node("CompositorNodeImageInfo", label="Image Info")
            self.feed(info.inputs["Image"], self.image)
            x, y, _z = self.sxyz(info.outputs["Dimensions"])
            self._dims = self.xyz(self.m("MAXIMUM", x, 1.0), self.m("MAXIMUM", y, 1.0), 1.0)
        return self._dims

    def aspect_scale(self):
        """Multiply a Uniform offset by this to get a Normalized offset."""
        width, height, _z = self.sxyz(self.dims())
        return self.xyz(0.5, self.m("MULTIPLY", 0.5, self.m("DIVIDE", width, height)), 0.0)

    def to_uniform(self, normalized):
        """Normalized (0..1) position -> Uniform position (aspect-correct)."""
        return self.v("DIVIDE", self.v("SUBTRACT", normalized, (0.5, 0.5, 0.0)), self.aspect_scale())

    def to_normalized(self, uniform):
        return self.v("ADD", self.v("MULTIPLY", uniform, self.aspect_scale()), (0.5, 0.5, 0.0))

    def frame(self):
        if self._frame is None:
            self._frame = self.node("CompositorNodeSceneTime", label="Scene Time").outputs["Frame"]
        return self._frame

    def held_time(self, step, speed, seed=0.0, animated=None):
        """floor(frame / step) * speed + seed, like the FBP Evolution controls."""
        held = self.m("FLOOR", self.m("DIVIDE", self.frame(), self.m("MAXIMUM", step, 1.0)))
        time = self.m("MULTIPLY", held, speed)
        if animated is not None:
            time = self.switch("FLOAT", animated, 0.0, time)
        return self.m("ADD", time, seed)

    def sample(self, uv, *, image=None, interpolation="Bilinear", extension="Extend"):
        x, y, _z = self.sxyz(uv)
        node = self.node("CompositorNodeMapUV", label="Sample")
        self.feed(node.inputs["Image"], image if image is not None else self.image)
        self.feed(node.inputs["UV"], self.xyz(x, y, 1.0))
        node.inputs["Interpolation"].default_value = interpolation
        node.inputs["Extension X"].default_value = extension
        node.inputs["Extension Y"].default_value = extension
        return node.outputs["Image"]

    def translate(self, image, x, y, extension="Extend"):
        node = self.node("CompositorNodeTranslate")
        self.feed(node.inputs["Image"], image)
        self.feed(node.inputs["X"], x)
        self.feed(node.inputs["Y"], y)
        node.inputs["Extension X"].default_value = extension
        node.inputs["Extension Y"].default_value = extension
        return node.outputs[0]

    def blur(self, image, size_x, size_y=None, kind="Gaussian"):
        node = self.node("CompositorNodeBlur")
        self.feed(node.inputs["Image"], image)
        self.feed(node.inputs["Size"], self.xyz(size_x, size_x if size_y is None else size_y, 0.0))
        node.inputs["Type"].default_value = kind
        return node.outputs[0]

    def filter(self, image, kind, factor=1.0):
        node = self.node("CompositorNodeFilter")
        self.feed(node.inputs["Image"], image)
        self.feed(node.inputs["Factor"], factor)
        node.inputs["Type"].default_value = kind
        return node.outputs[0]

    def set_alpha(self, image, alpha, mode="Replace Alpha"):
        node = self.node("CompositorNodeSetAlpha")
        self.feed(node.inputs["Image"], image)
        self.feed(node.inputs["Alpha"], alpha)
        node.inputs["Type"].default_value = mode
        return node.outputs[0]

    def alpha(self, image=None):
        return self.srgba(image if image is not None else self.image)[3]

    def edges(self, image, kind="Sobel"):
        """Edge strength 0..1 of an image."""
        return self.m("MINIMUM", self.luma(self.filter(image, kind)), 1.0)

    def white_noise(self, vector, w=0.0, *, color=False):
        node = self.node("ShaderNodeTexWhiteNoise", noise_dimensions="4D")
        self.feed(node.inputs["Vector"], vector)
        self.feed(node.inputs["W"], w)
        return node.outputs["Color" if color else "Value"]

    def rotate2d(self, vector, angle, center=(0.0, 0.0, 0.0)):
        node = self.node("ShaderNodeVectorRotate", rotation_type="Z_AXIS")
        self.feed(node.inputs["Vector"], vector)
        self.feed(node.inputs["Center"], center)
        self.feed(node.inputs["Angle"], angle)
        return node.outputs[0]

    def cells(self, cell_size, angle=0.0):
        """Rotated pixel grid: (local position in cell -0.5..0.5, cell centre uv)."""
        pixel = self.pixel()
        rotated = self.rotate2d(pixel, self.m("MULTIPLY", angle, -1.0))
        size = self.m("MAXIMUM", cell_size, 1.0)
        scaled = self.v("SCALE", rotated, scale=self.m("DIVIDE", 1.0, size))
        cell = self.v("FLOOR", scaled)
        local = self.v("SUBTRACT", self.v("SUBTRACT", scaled, cell), (0.5, 0.5, 0.0))
        centre_rotated = self.v("SCALE", self.v("ADD", cell, (0.5, 0.5, 0.0)), scale=size)
        centre_pixel = self.rotate2d(centre_rotated, angle)
        centre_uv = self.v("DIVIDE", centre_pixel, self.dims())
        return local, centre_uv, cell


# ---------------------------------------------------------------------------
# Effect registry
# ---------------------------------------------------------------------------

F = "NodeSocketFloat"
I = "NodeSocketInt"
C = "NodeSocketColor"
V = "NodeSocketVector"
B = "NodeSocketBool"
M = "NodeSocketMenu"


def fac(default, minimum=0.0, maximum=1.0, **extra):
    return dict(default=default, minimum=minimum, maximum=maximum, subtype="FACTOR", **extra)


def num(default, minimum=None, maximum=None, **extra):
    return dict(default=default, minimum=minimum, maximum=maximum, **extra)


EFFECTS = []

# Effects whose name matches, or is close to, one of Blender's own Scene
# Effects (Bloom, Chromatic Aberration, Vignette, Film Grain, Dithering,
# Rim 2D). They get " (custom)" at the end so both can be told apart in the
# Add Scene Effect / Add Modifier menus and in search.
CUSTOM_SUFFIX = " (custom)"
NAMES_LIKE_BLENDER = {"BLOOM", "CHROMATIC_ABERRATION", "VIGNETTE", "GRAIN", "DITHER", "RIM"}


def effect(key, name, catalog, description, controls=(), *, keep_alpha=True, mask=False,
           menus=None, factor=True):
    """Register a builder: build(g, o) -> processed Image (or Mask for mask effects)."""
    if key in NAMES_LIKE_BLENDER:
        name += CUSTOM_SUFFIX

    def decorate(build):
        EFFECTS.append(dict(
            key=key, name=name, label=name, catalog=catalog, description=description,
            controls=controls, build=build, keep_alpha=keep_alpha, mask=mask,
            menus=dict(menus or {}), factor=factor,
        ))
        return build
    return decorate


def build_effect(spec):
    tree = bpy.data.node_groups.new(spec["name"], "CompositorNodeTree")
    socket(tree, "Image", "INPUT", C, default=(1.0, 1.0, 1.0, 1.0))
    if spec["factor"] and not spec["mask"]:
        socket(tree, "Factor", "INPUT", F, **fac(1.0), description="Blend between the original and the effect")
    for control in spec["controls"]:
        name, socket_type, options = control[0], control[1], dict(control[2]) if len(control) > 2 else {}
        description = options.pop("description", "")
        socket(tree, name, "INPUT", socket_type, description=description, **options)
    if spec["mask"]:
        socket(tree, "Invert", "INPUT", B, default=False)
        socket(tree, "Show Mask", "INPUT", B, default=False,
               description="Show the mask in black and white while you set it up")
    socket(tree, "Image", "OUTPUT", C)
    if spec["mask"]:
        socket(tree, "Mask", "OUTPUT", F)

    group_in = tree.nodes.new("NodeGroupInput")
    group_in.location = (-1200, 0)
    group_out = tree.nodes.new("NodeGroupOutput")
    group_out.location = (2400, 0)
    o = group_in.outputs
    g = FX(tree, o["Image"])
    result = spec["build"](g, o)

    if spec["mask"]:
        mask = g.m("MINIMUM", g.m("MAXIMUM", result, 0.0), 1.0)
        mask = g.switch("FLOAT", o["Invert"], mask, g.m("SUBTRACT", 1.0, mask))
        masked = g.set_alpha(o["Image"], g.m("MULTIPLY", g.alpha(), mask))
        shown = g.switch_color(o["Show Mask"], masked, g.gray(mask))
        g.link(shown, group_out.inputs["Image"])
        g.link(mask, group_out.inputs["Mask"])
    else:
        if spec["keep_alpha"]:
            result = g.set_alpha(result, g.alpha())
        if spec["factor"]:
            colour = g.mix(o["Factor"], o["Image"], result)
            alpha = g.mixf(o["Factor"], g.alpha(), g.alpha(result))
            result = g.set_alpha(colour, alpha)
        g.link(result, group_out.inputs["Image"])

    for socket_name, value in spec["menus"].items():
        tree.interface.items_tree[socket_name].default_value = value

    tree.is_strip_modifier = True
    tree.allow_usage_in_scene_compositor_effect = True
    return tree


def tag(tree, spec):
    tree["fbp_owned"] = True
    tree["fbp_compositor_effect_id"] = spec["key"]
    tree["fbp_compositor_effect_version"] = LIBRARY_VERSION
    tree["fbp_role"] = "mask" if spec["mask"] else "effect"
    tree.asset_mark()
    data = tree.asset_data
    data.catalog_id = catalog_uuid(f"Compositing/{spec['catalog']}")
    data.description = spec["description"]
    data.author = "Frame By Plane"
    data.license = "GPL-3.0-or-later"
    for word in ("Frame By Plane", spec["catalog"], "Mask" if spec["mask"] else "Effect"):
        data.tags.new(word, skip_if_exists=True)


# ---------------------------------------------------------------------------
# Camera & Lens Effects
# ---------------------------------------------------------------------------


@effect("BLOOM", "Bloom", CAMERA, "Soft glow around the highlights, with threshold, size and tint", (
    ("Threshold", F, num(0.8, 0.0, 100.0, description="Brightness above which pixels glow")),
    ("Strength", F, num(1.0, 0.0, 10.0)),
    ("Size", F, fac(0.5)),
    ("Tint", C, dict(default=(1.0, 0.95, 0.85, 1.0))),
    ("Saturation", F, num(1.0, 0.0, 2.0)),
))
def fx_bloom(g, o):
    node = g.node("CompositorNodeGlare")
    g.feed(node.inputs["Image"], o["Image"])
    node.inputs["Type"].default_value = "Bloom"
    for name in ("Threshold", "Strength", "Size", "Tint", "Saturation"):
        g.feed(node.inputs[name], o[name])
    return node.outputs["Image"]


@effect("CHROMATIC_ABERRATION", "Chromatic Aberration", CAMERA,
        "Red and blue channels pushed in opposite directions for lens-style color fringing", (
            ("Distance", F, num(4.0, 0.0, 200.0, description="Channel offset in pixels")),
            ("Angle", F, num(0.0, subtype="ANGLE")),
        ), keep_alpha=False)
def fx_chromatic(g, o):
    dx = g.m("MULTIPLY", o["Distance"], g.m("COSINE", o["Angle"]))
    dy = g.m("MULTIPLY", o["Distance"], g.m("SINE", o["Angle"]))
    red = g.srgba(g.translate(o["Image"], dx, dy))
    blue = g.srgba(g.translate(o["Image"], g.m("MULTIPLY", dx, -1.0), g.m("MULTIPLY", dy, -1.0)))
    _r, green, _b, alpha = g.srgba(o["Image"])
    alpha = g.m("MAXIMUM", alpha, g.m("MAXIMUM", red[3], blue[3]))
    return g.rgba(red[0], green, blue[2], alpha)


@effect("VIGNETTE", "Vignette", CAMERA, "Darken the image edges with an adjustable vignette", (
    ("Amount", F, fac(0.7)),
    ("Radius", F, num(0.45, 0.0, 3.0)),
    ("Softness", F, num(0.9, 0.0, 3.0)),
    ("Roundness", F, fac(1.0, description="1 is a circle, 0 follows the frame shape")),
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
    ("Color", C, dict(default=(0.0, 0.0, 0.0, 1.0))),
))
def fx_vignette(g, o):
    offset = g.v("SUBTRACT", g.uv(), o["Center"])
    offset_round = g.v("DIVIDE", offset, g.aspect_scale())
    frame_shape = g.v("SCALE", offset, scale=2.0)
    shape = g.mixv(o["Roundness"], frame_shape, offset_round)
    distance = g.v("LENGTH", shape)
    edge = g.smooth(distance, o["Radius"], g.m("ADD", o["Radius"], o["Softness"]))
    return g.mix(g.m("MULTIPLY", edge, o["Amount"]), o["Image"], o["Color"])


@effect("LENS_WARP", "Lens Warp", CAMERA, "Barrel or pincushion lens distortion with optional dispersion", (
    ("Distortion", F, num(0.08, -0.999, 1.0, description="Positive is barrel, negative is pincushion")),
    ("Dispersion", F, fac(0.0)),
    ("Fit", B, dict(default=False, description="Scale the image so no empty borders show")),
), keep_alpha=False)
def fx_lens_warp(g, o):
    node = g.node("CompositorNodeLensdist")
    g.feed(node.inputs["Image"], o["Image"])
    g.feed(node.inputs["Distortion"], o["Distortion"])
    g.feed(node.inputs["Dispersion"], o["Dispersion"])
    g.feed(node.inputs["Fit"], o["Fit"])
    return node.outputs[0]


def _grain(g, o, size, seed, animated):
    scaled = g.v("SCALE", g.pixel(), scale=g.m("DIVIDE", 1.0, g.m("MAXIMUM", size, 0.25)))
    time = g.held_time(1.0, 1.0, seed, animated)
    return scaled, time


@effect("GRAIN", "Grain", CAMERA, "Soft monochrome film grain, stronger in the midtones", (
    ("Amount", F, fac(0.12)),
    ("Size", F, num(1.5, 0.25, 20.0, description="Grain size in pixels")),
    ("Softness", F, num(0.6, 0.0, 10.0)),
    ("Animated", B, dict(default=True)),
    ("Seed", F, num(0.0)),
))
def fx_grain(g, o):
    position, time = _grain(g, o, o["Size"], o["Seed"], o["Animated"])
    noise = g.white_noise(g.v("FLOOR", position), time)
    grain = g.blur(g.gray(noise), o["Softness"])
    signed = g.m("SUBTRACT", g.luma(grain), 0.5)
    luma = g.luma(o["Image"])
    midtones = g.m("SUBTRACT", 1.0, g.m("ABSOLUTE", g.m("SUBTRACT", g.m("MULTIPLY", luma, 2.0), 1.0)))
    strength = g.m("MULTIPLY", g.m("MULTIPLY", signed, o["Amount"]), g.m("ADD", 0.4, g.m("MULTIPLY", midtones, 0.6)))
    return g.mix(1.0, o["Image"], g.gray(g.m("ADD", strength, 1.0)), blend="MULTIPLY")


@effect("DIGITAL_NOISE", "Digital Noise", CAMERA, "High-ISO sensor noise with separate luminance and color grain", (
    ("Luminance", F, fac(0.12)),
    ("Color", F, fac(0.08)),
    ("Size", F, num(1.0, 0.25, 20.0, description="Noise size in pixels")),
    ("Animated", B, dict(default=True)),
    ("Seed", F, num(0.0)),
))
def fx_digital_noise(g, o):
    position, time = _grain(g, o, o["Size"], o["Seed"], o["Animated"])
    cell = g.v("FLOOR", position)
    mono = g.m("SUBTRACT", g.white_noise(cell, time), 0.5)
    chroma = g.v("SUBTRACT", g.white_noise(cell, g.m("ADD", time, 17.0), color=True), (0.5, 0.5, 0.5))
    offset = g.v("ADD", g.xyz(*(g.m("MULTIPLY", mono, o["Luminance"]),) * 3),
                 g.v("SCALE", chroma, scale=o["Color"]))
    return g.v("ADD", o["Image"], offset)


@effect("CRT_SCANLINES", "Scan-lines", CAMERA, "CRT-style horizontal scanlines that can roll over time", (
    ("Spacing", F, num(4.0, 1.0, 200.0, description="Distance between lines in pixels")),
    ("Intensity", F, fac(0.35)),
    ("Sharpness", F, fac(0.5)),
    ("Speed", F, num(0.0, -50.0, 50.0, description="Pixels the lines roll per frame")),
))
def fx_scanlines(g, o):
    _x, y, _z = g.sxyz(g.pixel())
    moving = g.m("ADD", y, g.m("MULTIPLY", g.frame(), o["Speed"]))
    phase = g.m("DIVIDE", g.m("MULTIPLY", moving, TAU), g.m("MAXIMUM", o["Spacing"], 1.0))
    wave = g.m("ADD", 0.5, g.m("MULTIPLY", g.m("SINE", phase), 0.5))
    exponent = g.m("ADD", 1.0, g.m("MULTIPLY", o["Sharpness"], 6.0))
    lines = g.m("POWER", wave, exponent)
    shade = g.m("SUBTRACT", 1.0, g.m("MULTIPLY", g.m("SUBTRACT", 1.0, lines), o["Intensity"]))
    return g.mix(1.0, o["Image"], g.gray(shade), blend="MULTIPLY")


@effect("FILM_FADE", "Film Fade", CAMERA, "Faded film look: lifted blacks, tint, desaturation and lower contrast", (
    ("Fade", F, fac(0.25)),
    ("Desaturation", F, fac(0.3)),
    ("Fade Color", C, dict(default=(0.32, 0.28, 0.24, 1.0))),
    ("Highlight Roll-off", F, fac(0.15)),
))
def fx_film_fade(g, o):
    desat = g.mix(o["Desaturation"], o["Image"], g.gray(g.luma(o["Image"])))
    lifted = g.mix(o["Fade"], desat, o["Fade Color"], blend="LIGHTEN")
    lifted = g.mix(g.m("MULTIPLY", o["Fade"], 0.5), lifted, o["Fade Color"], blend="SCREEN")
    gain = g.m("SUBTRACT", 1.0, g.m("MULTIPLY", o["Highlight Roll-off"], 0.5))
    return g.v("SCALE", lifted, scale=gain)


@effect("TILT_SHIFT", "Tilt Shift", CAMERA, "Keep a focus band sharp and blur progressively above and below it", (
    ("Blur Size", F, num(16.0, 0.0, 512.0, description="Largest blur in pixels")),
    ("Center", F, fac(0.5, description="Height of the focus band")),
    ("Band", F, num(0.12, 0.0, 1.0)),
    ("Transition", F, num(0.3, 0.001, 2.0)),
    ("Angle", F, num(0.0, subtype="ANGLE")),
), keep_alpha=False)
def fx_tilt_shift(g, o):
    centred = g.v("SUBTRACT", g.uv(), g.xyz(0.5, o["Center"], 0.0))
    rotated = g.rotate2d(centred, g.m("MULTIPLY", o["Angle"], -1.0))
    _x, y, _z = g.sxyz(rotated)
    away = g.m("SUBTRACT", g.m("ABSOLUTE", y), o["Band"])
    amount = g.m("DIVIDE", g.m("MAXIMUM", away, 0.0), o["Transition"], clamp=True)
    blurred = g.blur(o["Image"], o["Blur Size"])
    colour = g.mix(amount, o["Image"], blurred)
    return g.set_alpha(colour, g.mixf(amount, g.alpha(), g.alpha(blurred)))


# ---------------------------------------------------------------------------
# Blur & Sharpen
# ---------------------------------------------------------------------------


@effect("GAUSSIAN_BLUR", "Gaussian Blur", BLUR, "Gaussian blur with independent horizontal and vertical size", (
    ("Size X", F, num(8.0, 0.0, 1024.0, description="Blur radius in pixels")),
    ("Size Y", F, num(8.0, 0.0, 1024.0)),
), keep_alpha=False)
def fx_gaussian_blur(g, o):
    return g.blur(o["Image"], o["Size X"], o["Size Y"])


@effect("DIRECTIONAL_BLUR", "Directional Blur", BLUR, "Motion-style blur along an angle, with optional spin and zoom", (
    ("Distance", F, num(0.05, -1.0, 1.0, description="Blur length as a fraction of the image")),
    ("Angle", F, num(0.0, subtype="ANGLE")),
    ("Spin", F, num(0.0, -TAU, TAU, subtype="ANGLE")),
    ("Zoom", F, num(0.0, -1.0, 1.0)),
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
    ("Samples", I, num(16, 1, 256)),
), keep_alpha=False)
def fx_directional_blur(g, o):
    node = g.node("CompositorNodeDBlur")
    g.feed(node.inputs["Image"], o["Image"])
    g.feed(node.inputs["Samples"], o["Samples"])
    g.feed(node.inputs["Center"], o["Center"])
    g.feed(node.inputs["Rotation"], o["Spin"])
    g.feed(node.inputs["Scale"], g.m("ADD", 1.0, o["Zoom"]))
    g.feed(node.inputs["Amount"], o["Distance"])
    g.feed(node.inputs["Direction"], o["Angle"])
    return node.outputs[0]


@effect("TRIANGLE_BLUR", "Triangle Blur", BLUR, "Fast triangular (tent) blur", (
    ("Radius", F, num(6.0, 0.0, 1024.0, description="Blur radius in pixels")),
), keep_alpha=False)
def fx_triangle_blur(g, o):
    return g.blur(o["Image"], o["Radius"], kind="Tent")


@effect("UNSHARP_MASK", "Sharpness", BLUR, "Sharpen detail by subtracting a small blur from the image", (
    ("Amount", F, num(1.0, 0.0, 10.0)),
    ("Radius", F, num(2.0, 0.0, 100.0, description="Detail size in pixels")),
    ("Threshold", F, fac(0.0, description="Ignore differences smaller than this")),
))
def fx_sharpness(g, o):
    blurred = g.blur(o["Image"], o["Radius"])
    detail = g.v("SUBTRACT", o["Image"], blurred)
    keep = g.smooth(g.v("LENGTH", detail), o["Threshold"], g.m("ADD", o["Threshold"], 0.02))
    return g.v("ADD", o["Image"], g.v("SCALE", detail, scale=g.m("MULTIPLY", o["Amount"], keep)))


# ---------------------------------------------------------------------------
# Color
# ---------------------------------------------------------------------------


@effect("HUE_SATURATION", "Hue & Saturation", COLOR, "Shift hue and adjust saturation and value", (
    ("Hue", F, num(0.0, -0.5, 0.5, description="Hue shift around the color wheel")),
    ("Saturation", F, num(1.0, 0.0, 2.0)),
    ("Value", F, num(1.0, 0.0, 2.0)),
))
def fx_hue_saturation(g, o):
    node = g.node("CompositorNodeHueSat")
    g.feed(node.inputs["Image"], o["Image"])
    g.feed(node.inputs["Hue"], g.m("ADD", o["Hue"], 0.5))
    g.feed(node.inputs["Saturation"], o["Saturation"])
    g.feed(node.inputs["Value"], o["Value"])
    return node.outputs[0]


@effect("WHITE_BALANCE", "White Balance", COLOR, "Warm or cool the image and correct green or magenta tint, keeping brightness", (
    ("Temperature", F, num(0.0, -1.0, 1.0, description="Negative is cooler, positive is warmer")),
    ("Tint", F, num(0.0, -1.0, 1.0, description="Negative is greener, positive is more magenta")),
))
def fx_white_balance(g, o):
    t = g.m("MULTIPLY", o["Temperature"], 0.3)
    tint = g.m("MULTIPLY", o["Tint"], 0.25)
    gains = g.xyz(g.m("ADD", 1.0, t), g.m("SUBTRACT", 1.0, tint), g.m("SUBTRACT", 1.0, t))
    balanced = g.v("MULTIPLY", o["Image"], gains)
    before = g.m("MAXIMUM", g.luma(o["Image"]), 0.0001)
    after = g.m("MAXIMUM", g.luma(g.set_alpha(balanced, 1.0)), 0.0001)
    return g.v("SCALE", balanced, scale=g.m("DIVIDE", before, after))


@effect("BRIGHTNESS_CONTRAST", "Brightness & Contrast", COLOR, "Adjust brightness and contrast", (
    ("Brightness", F, num(0.0, -100.0, 100.0)),
    ("Contrast", F, num(0.0, -100.0, 100.0)),
))
def fx_brightness_contrast(g, o):
    node = g.node("CompositorNodeBrightContrast")
    g.feed(node.inputs["Image"], o["Image"])
    g.feed(node.inputs["Brightness"], o["Brightness"])
    g.feed(node.inputs["Contrast"], o["Contrast"])
    return node.outputs[0]


@effect("INVERT", "Invert", COLOR, "Invert the colors; Factor gives a partial inversion")
def fx_invert(g, o):
    node = g.node("CompositorNodeInvert")
    g.feed(node.inputs["Color"], o["Image"])
    return node.outputs[0]


@effect("THRESHOLD", "Threshold", COLOR, "Hard or soft black-and-white threshold on luminance", (
    ("Threshold", F, fac(0.5)),
    ("Softness", F, fac(0.02)),
    ("Dark", C, dict(default=(0.0, 0.0, 0.0, 1.0))),
    ("Light", C, dict(default=(1.0, 1.0, 1.0, 1.0))),
))
def fx_threshold(g, o):
    level = g.band(g.luma(o["Image"]), o["Threshold"], o["Softness"])
    return g.mix(level, o["Dark"], o["Light"])


@effect("SOLID_MASK", "Tint", COLOR, "Tint the image with a color, multiplied or as a flat recolor", (
    ("Color", C, dict(default=(1.0, 0.55, 0.3, 1.0))),
    ("Mode", M),
), menus={"Mode": "Multiply"})
def fx_tint(g, o):
    multiply = g.mix(1.0, o["Image"], o["Color"], blend="MULTIPLY")
    colour = g.mix(1.0, o["Image"], o["Color"], blend="COLOR")
    flat = g.v("SCALE", o["Color"], scale=g.luma(o["Image"]))
    return g.menu("RGBA", o["Mode"], (("Multiply", multiply), ("Color", colour), ("Flat", flat)))


@effect("DUOTONE", "Duotone", COLOR, "Map shadows and highlights to two colors", (
    ("Shadows", C, dict(default=(0.08, 0.05, 0.25, 1.0))),
    ("Highlights", C, dict(default=(1.0, 0.75, 0.35, 1.0))),
    ("Contrast", F, num(1.0, 0.1, 4.0)),
))
def fx_duotone(g, o):
    luma = g.luma(o["Image"])
    curved = g.remap(g.m("ADD", g.m("MULTIPLY", g.m("SUBTRACT", luma, 0.5), o["Contrast"]), 0.5), 0.0, 1.0)
    return g.mix(curved, o["Shadows"], o["Highlights"])


@effect("TRITONE", "Tritone", COLOR, "Map luminance across shadow, midtone and highlight colors", (
    ("Shadows", C, dict(default=(0.05, 0.05, 0.15, 1.0))),
    ("Midtones", C, dict(default=(0.75, 0.25, 0.35, 1.0))),
    ("Highlights", C, dict(default=(1.0, 0.92, 0.7, 1.0))),
    ("Balance", F, fac(0.5, description="Luminance of the midtone color")),
))
def fx_tritone(g, o):
    luma = g.luma(o["Image"])
    low = g.mix(g.remap(luma, 0.0, o["Balance"]), o["Shadows"], o["Midtones"])
    return g.mix(g.remap(luma, o["Balance"], 1.0), low, o["Highlights"])


@effect("FALSE_COLOR", "False Color", COLOR, "Heat-map view of luminance, from blue shadows to red highlights", (
    ("Exposure", F, num(0.0, -10.0, 10.0)),
))
def fx_false_color(g, o):
    luma = g.m("MULTIPLY", g.luma(o["Image"]), g.m("POWER", 2.0, o["Exposure"]))
    return g.ramp(luma, (
        (0.0, (0.05, 0.0, 0.25, 1.0)), (0.2, (0.0, 0.2, 1.0, 1.0)), (0.4, (0.0, 0.85, 0.6, 1.0)),
        (0.6, (0.6, 1.0, 0.0, 1.0)), (0.8, (1.0, 0.5, 0.0, 1.0)), (1.0, (1.0, 0.0, 0.05, 1.0)),
    ))


@effect("CHANNEL_MIXER", "Channel Mixer", COLOR, "Send each RGB channel to an output color, for false color and grading", (
    ("Red", C, dict(default=(1.0, 0.0, 0.0, 1.0), description="Color the red channel becomes")),
    ("Green", C, dict(default=(0.0, 1.0, 0.0, 1.0))),
    ("Blue", C, dict(default=(0.0, 0.0, 1.0, 1.0))),
))
def fx_channel_mixer(g, o):
    r, gr, b, _a = g.srgba(o["Image"])
    total = g.v("ADD", g.v("SCALE", o["Red"], scale=r), g.v("SCALE", o["Green"], scale=gr))
    return g.v("ADD", total, g.v("SCALE", o["Blue"], scale=b))


def _color_distance_mask(g, o, key, tolerance, softness):
    distance = g.v("DISTANCE", g.set_alpha(o["Image"], 1.0), g.set_alpha(key, 1.0))
    return g.m("SUBTRACT", 1.0, g.smooth(distance, tolerance, g.m("ADD", tolerance, g.m("MAXIMUM", softness, 0.001))))


@effect("COLOR_ISOLATE", "Color Isolate", COLOR, "Keep a picked color range and turn the rest gray", (
    ("Color", C, dict(default=(0.85, 0.1, 0.1, 1.0))),
    ("Tolerance", F, fac(0.25)),
    ("Softness", F, fac(0.15)),
    ("Remaining Saturation", F, fac(0.0)),
))
def fx_color_isolate(g, o):
    keep = _color_distance_mask(g, o, o["Color"], o["Tolerance"], o["Softness"])
    gray = g.mix(o["Remaining Saturation"], g.gray(g.luma(o["Image"])), o["Image"])
    return g.mix(keep, gray, o["Image"])


@effect("REPLACE_COLOR", "Replace Color", COLOR, "Recolor a picked color range into a new color, keeping shading", (
    ("Color", C, dict(default=(0.85, 0.1, 0.1, 1.0), description="Color to replace")),
    ("New Color", C, dict(default=(0.1, 0.35, 0.9, 1.0))),
    ("Tolerance", F, fac(0.25)),
    ("Softness", F, fac(0.15)),
))
def fx_replace_color(g, o):
    keep = _color_distance_mask(g, o, o["Color"], o["Tolerance"], o["Softness"])
    ratio = g.m("DIVIDE", g.luma(o["Image"]), g.m("MAXIMUM", g.luma(o["Color"]), 0.001))
    shaded = g.v("SCALE", o["New Color"], scale=g.m("MINIMUM", ratio, 4.0))
    return g.mix(keep, o["Image"], shaded)


@effect("FILTER_PRESETS", "Filter Presets", COLOR, "Quick looks: Sepia, Warm, Cool, Noir, Vintage", (
    ("Look", M),
    ("Intensity", F, fac(1.0)),
), menus={"Look": "Sepia"})
def fx_filter_presets(g, o):
    image = o["Image"]
    luma = g.luma(image)
    sepia = g.v("SCALE", g.xyz(1.07, 0.82, 0.57), scale=luma)
    warm = g.v("MULTIPLY", image, (1.12, 1.0, 0.82))
    cool = g.v("MULTIPLY", image, (0.85, 0.98, 1.15))
    contrasted = g.remap(luma, 0.12, 0.88)
    noir = g.gray(g.m("MULTIPLY", contrasted, contrasted))
    vintage = g.v("ADD", g.v("SCALE", g.mix(0.4, image, g.gray(luma)), scale=0.85), (0.08, 0.06, 0.02))
    look = g.menu("RGBA", o["Look"], (
        ("Sepia", sepia), ("Warm", warm), ("Cool", cool), ("Noir", noir), ("Vintage", vintage),
    ))
    return g.mix(o["Intensity"], image, look)


# ---------------------------------------------------------------------------
# Creative
# ---------------------------------------------------------------------------


@effect("POSTERIZE", "Posterize", CREATIVE, "Reduce the number of color levels for a graphic look", (
    ("Steps", F, num(6.0, 2.0, 1024.0)),
))
def fx_posterize(g, o):
    node = g.node("CompositorNodePosterize")
    g.feed(node.inputs["Image"], o["Image"])
    g.feed(node.inputs["Steps"], o["Steps"])
    return node.outputs[0]


def _soft_bands(g, colour, steps, softness):
    scaled = g.v("SCALE", colour, scale=steps)
    base = g.v("FLOOR", scaled)
    fraction = g.v("SUBTRACT", scaled, base)
    x, y, z = g.sxyz(fraction)
    soft = [g.band(channel, 0.5, softness) for channel in (x, y, z)]
    stepped = g.v("ADD", base, g.xyz(*soft))
    return g.v("SCALE", stepped, scale=g.m("DIVIDE", 1.0, steps))


@effect("SMOOTH_TOON", "Smooth Toon", CREATIVE, "Cel-shaded tonal bands with softened transitions", (
    ("Steps", F, num(5.0, 1.0, 64.0)),
    ("Softness", F, fac(0.25)),
    ("Smooth Input", F, num(2.0, 0.0, 50.0, description="Pre-blur in pixels to simplify shapes")),
))
def fx_smooth_toon(g, o):
    smooth = g.blur(o["Image"], o["Smooth Input"])
    return _soft_bands(g, smooth, o["Steps"], o["Softness"])


@effect("SOLARIZE", "Solarize", CREATIVE, "Invert the highlights above a luminance threshold", (
    ("Threshold", F, fac(0.5)),
    ("Softness", F, fac(0.1)),
))
def fx_solarize(g, o):
    amount = g.band(g.luma(o["Image"]), o["Threshold"], o["Softness"])
    inverted = g.v("SUBTRACT", (1.0, 1.0, 1.0), o["Image"])
    return g.mix(amount, o["Image"], inverted)


@effect("OIL_PAINT", "Oil Paint", CREATIVE, "Brush-stroke patches that follow the image structure (Kuwahara)", (
    ("Brush Size", F, num(6.0, 0.0, 100.0)),
    ("Sharpness", F, fac(0.6)),
    ("Eccentricity", F, num(1.0, 0.0, 2.0)),
))
def fx_oil_paint(g, o):
    node = g.node("CompositorNodeKuwahara")
    g.feed(node.inputs["Image"], o["Image"])
    g.feed(node.inputs["Size"], o["Brush Size"])
    g.feed(node.inputs["Sharpness"], o["Sharpness"])
    g.feed(node.inputs["Eccentricity"], o["Eccentricity"])
    node.inputs["Type"].default_value = "Anisotropic"
    return node.outputs[0]


@effect("EMBOSS", "Emboss", CREATIVE, "Raised or engraved relief from opposite image samples", (
    ("Angle", F, num(math.radians(135.0), subtype="ANGLE")),
    ("Distance", F, num(2.0, 0.0, 50.0, description="Sample distance in pixels")),
    ("Strength", F, num(3.0, 0.0, 20.0)),
    ("Keep Color", F, fac(0.0)),
))
def fx_emboss(g, o):
    dx = g.m("MULTIPLY", o["Distance"], g.m("COSINE", o["Angle"]))
    dy = g.m("MULTIPLY", o["Distance"], g.m("SINE", o["Angle"]))
    ahead = g.luma(g.translate(o["Image"], dx, dy))
    behind = g.luma(g.translate(o["Image"], g.m("MULTIPLY", dx, -1.0), g.m("MULTIPLY", dy, -1.0)))
    relief = g.m("ADD", 0.5, g.m("MULTIPLY", g.m("SUBTRACT", ahead, behind), o["Strength"]), clamp=True)
    gray = g.gray(relief)
    coloured = g.mix(1.0, o["Image"], gray, blend="OVERLAY")
    return g.mix(o["Keep Color"], gray, coloured)


def _lines(g, image, threshold, softness, thickness=None):
    lines = g.band(g.edges(image), threshold, softness)
    if thickness is not None:
        node = g.node("CompositorNodeDilateErode")
        g.feed(node.inputs["Mask"], lines)
        g.feed(node.inputs["Size"], thickness)
        node.inputs["Type"].default_value = "Distance"
        lines = node.outputs[0]
    return lines


@effect("EDGE_DETECT", "Edge Detect", CREATIVE, "Sobel edges as lines over a background color or the image", (
    ("Threshold", F, fac(0.2)),
    ("Softness", F, fac(0.15)),
    ("Line Color", C, dict(default=(1.0, 1.0, 1.0, 1.0))),
    ("Background", C, dict(default=(0.0, 0.0, 0.0, 1.0))),
    ("Show Image", F, fac(0.0, description="Mix the image into the background")),
))
def fx_edge_detect(g, o):
    lines = _lines(g, o["Image"], o["Threshold"], o["Softness"])
    background = g.mix(o["Show Image"], o["Background"], o["Image"])
    return g.mix(lines, background, o["Line Color"])


@effect("INK", "Ink", CREATIVE, "Ink outlines over paper, optionally keeping part of the colors", (
    ("Ink", C, dict(default=(0.05, 0.05, 0.08, 1.0))),
    ("Paper", C, dict(default=(0.96, 0.94, 0.88, 1.0))),
    ("Keep Color", F, fac(0.35)),
    ("Threshold", F, fac(0.15)),
    ("Softness", F, fac(0.1)),
    ("Thickness", I, num(0, -8, 8)),
))
def fx_ink(g, o):
    lines = _lines(g, o["Image"], o["Threshold"], o["Softness"], o["Thickness"])
    base = g.mix(o["Keep Color"], o["Paper"], g.mix(1.0, o["Paper"], o["Image"], blend="MULTIPLY"))
    return g.mix(lines, base, o["Ink"])


@effect("PENCIL_SKETCH", "Pencil Sketch", CREATIVE, "Graphite sketch from local contrast (color dodge)", (
    ("Stroke Width", F, num(6.0, 0.5, 100.0, description="Blur radius in pixels")),
    ("Darkness", F, num(1.5, 0.1, 8.0)),
    ("Graphite", C, dict(default=(0.12, 0.12, 0.14, 1.0))),
    ("Paper", C, dict(default=(0.97, 0.96, 0.92, 1.0))),
))
def fx_pencil_sketch(g, o):
    luma = g.luma(o["Image"])
    inverted_blur = g.luma(g.blur(g.gray(g.m("SUBTRACT", 1.0, luma)), o["Stroke Width"]))
    dodge = g.m("DIVIDE", luma, g.m("MAXIMUM", g.m("SUBTRACT", 1.0, inverted_blur), 0.01), clamp=True)
    tone = g.m("POWER", dodge, o["Darkness"])
    return g.mix(tone, o["Graphite"], o["Paper"])


@effect("EDGE_WORK", "Edge Work", CREATIVE, "Broad illustrated edges from the difference of two blurs", (
    ("Fine", F, num(1.0, 0.0, 50.0, description="Small blur in pixels")),
    ("Broad", F, num(4.0, 0.0, 100.0, description="Large blur in pixels")),
    ("Sensitivity", F, num(12.0, 0.0, 100.0)),
    ("Line Color", C, dict(default=(0.05, 0.04, 0.04, 1.0))),
))
def fx_edge_work(g, o):
    fine = g.luma(g.blur(o["Image"], o["Fine"]))
    broad = g.luma(g.blur(o["Image"], o["Broad"]))
    lines = g.m("MULTIPLY", g.m("SUBTRACT", broad, fine), o["Sensitivity"], clamp=True)
    return g.mix(lines, o["Image"], o["Line Color"])


@effect("POSTER_EDGES", "Poster Edges", CREATIVE, "Posterized color with dark outlines, like a printed poster", (
    ("Steps", F, num(5.0, 2.0, 64.0)),
    ("Edge Threshold", F, fac(0.2)),
    ("Edge Softness", F, fac(0.1)),
    ("Edge Color", C, dict(default=(0.02, 0.02, 0.02, 1.0))),
))
def fx_poster_edges(g, o):
    poster = g.node("CompositorNodePosterize")
    g.feed(poster.inputs["Image"], o["Image"])
    g.feed(poster.inputs["Steps"], o["Steps"])
    lines = _lines(g, o["Image"], o["Edge Threshold"], o["Edge Softness"])
    return g.mix(lines, poster.outputs[0], o["Edge Color"])


@effect("ADAPTIVE_THRESHOLD", "Adaptive Threshold", CREATIVE, "Black and white by comparing each pixel to its neighborhood", (
    ("Radius", F, num(8.0, 1.0, 200.0, description="Neighborhood size in pixels")),
    ("Offset", F, num(0.02, -1.0, 1.0)),
    ("Softness", F, fac(0.02)),
    ("Invert", B, dict(default=False)),
))
def fx_adaptive_threshold(g, o):
    luma = g.luma(o["Image"])
    local = g.luma(g.blur(g.gray(luma), o["Radius"]))
    level = g.band(g.m("SUBTRACT", luma, local), g.m("MULTIPLY", o["Offset"], -1.0), o["Softness"])
    level = g.switch("FLOAT", o["Invert"], level, g.m("SUBTRACT", 1.0, level))
    return g.gray(level)


@effect("PAPER_FIBERS", "Paper Fibers", CREATIVE, "Overlay procedural paper fibers and texture", (
    ("Amount", F, fac(0.35)),
    ("Scale", F, num(40.0, 1.0, 1000.0)),
    ("Fiber Length", F, num(6.0, 1.0, 50.0)),
    ("Paper Color", C, dict(default=(0.95, 0.92, 0.85, 1.0))),
    ("Seed", F, num(0.0)),
))
def fx_paper_fibers(g, o):
    stretched = g.v("MULTIPLY", g.uniform(), g.xyz(1.0, o["Fiber Length"], 1.0))
    noise = g.node("ShaderNodeTexNoise", noise_dimensions="3D")
    g.feed(noise.inputs["Vector"], g.v("ADD", stretched, g.xyz(o["Seed"], 0.0, 0.0)))
    g.feed(noise.inputs["Scale"], o["Scale"])
    noise.inputs["Detail"].default_value = 6.0
    fibers = g.remap(noise.outputs["Factor"], 0.3, 0.7, 0.85, 1.05)
    texture = g.v("SCALE", o["Paper Color"], scale=fibers)
    papered = g.mix(1.0, o["Image"], texture, blend="MULTIPLY")
    return g.mix(o["Amount"], o["Image"], papered)


# ---------------------------------------------------------------------------
# Distort
# ---------------------------------------------------------------------------


@effect("UV_DISTORTION", "Turbulence", DISTORT, "Boiling distortion from 4D noise, evolving in steps like hand-drawn animation", (
    ("Amount", F, num(0.01, -1.0, 1.0, description="Distortion strength")),
    ("Noise Scale", F, num(10.0, 0.001, 1000.0, description="High is a fine boil, low is a wide warp")),
    ("Detail", F, num(2.0, 0.0, 15.0)),
    ("Roughness", F, fac(0.55)),
    ("Step", I, num(2, 1, 48, description="Frames each turbulence pose is held (1 = every frame)")),
    ("Speed", F, num(0.2, -100.0, 100.0, description="How much the noise evolves at each step")),
    ("Seed", F, num(0.0, -10000.0, 10000.0, description="Change it for a different turbulence on each strip")),
), keep_alpha=False)
def fx_turbulence(g, o):
    evolution = g.held_time(o["Step"], o["Speed"], o["Seed"])
    noise = g.node("ShaderNodeTexNoise", noise_dimensions="4D")
    g.feed(noise.inputs["Vector"], g.uv())
    g.feed(noise.inputs["W"], evolution)
    g.feed(noise.inputs["Scale"], o["Noise Scale"])
    g.feed(noise.inputs["Detail"], o["Detail"])
    g.feed(noise.inputs["Roughness"], o["Roughness"])
    offset = g.v("SCALE", g.v("SUBTRACT", noise.outputs["Color"], (0.5, 0.5, 0.5)), scale=o["Amount"])
    return g.sample(g.v("ADD", g.uv(), offset))


def _polar_warp(g, o, warp):
    """Sample the image at centre + warp(offset in uniform space)."""
    centre = g.to_uniform(o["Center"])
    offset = g.v("SUBTRACT", g.uniform(), centre)
    radius = g.m("MAXIMUM", o["Radius"], 0.0001)
    distance = g.v("LENGTH", offset)
    falloff = g.m("SUBTRACT", 1.0, g.m("DIVIDE", distance, radius), clamp=True)
    warped = warp(offset, distance, falloff)
    return g.sample(g.to_normalized(g.v("ADD", centre, warped)))


@effect("SWIRL", "Swirl", DISTORT, "Twist the image around a center", (
    ("Angle", F, num(math.radians(180.0), subtype="ANGLE")),
    ("Radius", F, num(0.6, 0.0, 4.0)),
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
), keep_alpha=False)
def fx_swirl(g, o):
    def warp(offset, _distance, falloff):
        angle = g.m("MULTIPLY", o["Angle"], g.m("MULTIPLY", falloff, falloff))
        return g.rotate2d(offset, angle)
    return _polar_warp(g, o, warp)


@effect("BULGE_PINCH", "Inflate & Pinch", DISTORT, "Local bulge (positive) or pinch (negative) around a center", (
    ("Strength", F, num(0.5, -1.0, 1.0)),
    ("Radius", F, num(0.5, 0.0, 4.0)),
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
), keep_alpha=False)
def fx_bulge_pinch(g, o):
    def warp(offset, _distance, falloff):
        amount = g.m("SUBTRACT", 1.0, g.m("MULTIPLY", o["Strength"], g.m("MULTIPLY", falloff, falloff)))
        return g.v("SCALE", offset, scale=amount)
    return _polar_warp(g, o, warp)


@effect("RIPPLE_DISTORTION", "Ripple", DISTORT, "Concentric animated ripples around a center", (
    ("Amplitude", F, num(0.01, 0.0, 0.5)),
    ("Wavelength", F, num(0.08, 0.001, 2.0)),
    ("Speed", F, num(0.05, -10.0, 10.0, description="Phase change per frame, in waves")),
    ("Radius", F, num(1.2, 0.0, 4.0)),
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
), keep_alpha=False)
def fx_ripple(g, o):
    def warp(offset, distance, falloff):
        phase = g.m("SUBTRACT", g.m("DIVIDE", distance, o["Wavelength"]), g.m("MULTIPLY", g.frame(), o["Speed"]))
        push = g.m("MULTIPLY", g.m("MULTIPLY", g.m("SINE", g.m("MULTIPLY", phase, TAU)), o["Amplitude"]), falloff)
        direction = g.v("NORMALIZE", offset)
        return g.v("ADD", offset, g.v("SCALE", direction, scale=push))
    return _polar_warp(g, o, warp)


@effect("WAVE_WARP", "Wave Warp", DISTORT, "Directional sine wave displacement that can travel over time", (
    ("Amplitude", F, num(0.01, 0.0, 0.5)),
    ("Wavelength", F, num(0.15, 0.001, 4.0)),
    ("Angle", F, num(0.0, subtype="ANGLE")),
    ("Speed", F, num(0.02, -10.0, 10.0, description="Phase change per frame, in waves")),
), keep_alpha=False)
def fx_wave_warp(g, o):
    rotated = g.rotate2d(g.uniform(), g.m("MULTIPLY", o["Angle"], -1.0))
    _x, y, _z = g.sxyz(rotated)
    phase = g.m("SUBTRACT", g.m("DIVIDE", y, o["Wavelength"]), g.m("MULTIPLY", g.frame(), o["Speed"]))
    shift = g.m("MULTIPLY", g.m("SINE", g.m("MULTIPLY", phase, TAU)), o["Amplitude"])
    displaced = g.v("ADD", rotated, g.xyz(shift, 0.0, 0.0))
    return g.sample(g.to_normalized(g.rotate2d(displaced, o["Angle"])))


@effect("KALEIDOSCOPE", "Kaleidoscope", DISTORT, "Fold the image into mirrored radial segments", (
    ("Segments", I, num(6, 2, 64)),
    ("Rotation", F, num(0.0, subtype="ANGLE")),
    ("Zoom", F, num(1.0, 0.05, 20.0)),
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
), keep_alpha=False)
def fx_kaleidoscope(g, o):
    centre = g.to_uniform(o["Center"])
    offset = g.v("SCALE", g.v("SUBTRACT", g.uniform(), centre), scale=g.m("DIVIDE", 1.0, o["Zoom"]))
    x, y, _z = g.sxyz(offset)
    radius = g.v("LENGTH", offset)
    angle = g.m("ADD", g.m("ARCTAN2", y, x), o["Rotation"])
    segment = g.m("DIVIDE", TAU, g.m("MAXIMUM", o["Segments"], 2.0))
    folded = g.m("ABSOLUTE", g.m("SUBTRACT", g.m("FLOORED_MODULO", angle, segment), g.m("MULTIPLY", segment, 0.5)))
    folded = g.m("SUBTRACT", folded, o["Rotation"])
    position = g.xyz(g.m("MULTIPLY", radius, g.m("COSINE", folded)), g.m("MULTIPLY", radius, g.m("SINE", folded)))
    return g.sample(g.to_normalized(g.v("ADD", centre, position)), extension="Repeat")


@effect("SLICE_SHIFT", "Slice Shift", DISTORT, "Cut the image into angled bands and shift each one, for glitch looks", (
    ("Slices", F, num(12.0, 1.0, 500.0)),
    ("Shift", F, num(0.04, -1.0, 1.0)),
    ("Angle", F, num(0.0, subtype="ANGLE")),
    ("Step", I, num(3, 1, 48, description="Frames each glitch pose is held")),
    ("Animated", B, dict(default=True)),
    ("Seed", F, num(0.0)),
), keep_alpha=False)
def fx_slice_shift(g, o):
    rotated = g.rotate2d(g.uniform(), g.m("MULTIPLY", o["Angle"], -1.0))
    _x, y, _z = g.sxyz(rotated)
    index = g.m("FLOOR", g.m("MULTIPLY", y, o["Slices"]))
    time = g.held_time(o["Step"], 1.0, o["Seed"], o["Animated"])
    random = g.m("SUBTRACT", g.white_noise(g.xyz(index, 0.0, 0.0), time), 0.5)
    shifted = g.v("ADD", rotated, g.xyz(g.m("MULTIPLY", random, g.m("MULTIPLY", o["Shift"], 2.0)), 0.0, 0.0))
    return g.sample(g.to_normalized(g.rotate2d(shifted, o["Angle"])))


@effect("MOSAIC_JITTER", "Mosaic Jitter", DISTORT, "Break the image into cells and offset each sample randomly", (
    ("Cell Size", F, num(16.0, 1.0, 512.0, description="Cell size in pixels")),
    ("Jitter", F, num(0.5, 0.0, 8.0, description="Random offset in cells")),
    ("Step", I, num(2, 1, 48)),
    ("Animated", B, dict(default=True)),
    ("Seed", F, num(0.0)),
), keep_alpha=False)
def fx_mosaic_jitter(g, o):
    _local, centre, cell = g.cells(o["Cell Size"])
    time = g.held_time(o["Step"], 1.0, o["Seed"], o["Animated"])
    random = g.v("SUBTRACT", g.white_noise(cell, time, color=True), (0.5, 0.5, 0.5))
    pixels = g.v("SCALE", random, scale=g.m("MULTIPLY", o["Jitter"], o["Cell Size"]))
    jitter = g.v("DIVIDE", g.v("MULTIPLY", pixels, (1.0, 1.0, 0.0)), g.dims())
    return g.sample(g.v("ADD", centre, jitter), interpolation="Nearest")


# ---------------------------------------------------------------------------
# Light
# ---------------------------------------------------------------------------


@effect("GRADIENT_LIGHT", "Gradient Light", LIGHT, "Light the image with a directional two-color gradient", (
    ("Start Color", C, dict(default=(1.0, 0.92, 0.75, 1.0))),
    ("End Color", C, dict(default=(0.25, 0.3, 0.55, 1.0))),
    ("Angle", F, num(math.radians(-90.0), subtype="ANGLE")),
    ("Offset", F, num(0.0, -1.0, 1.0)),
    ("Length", F, num(1.0, 0.01, 4.0)),
    ("Blend", M),
), menus={"Blend": "Multiply"})
def fx_gradient_light(g, o):
    direction = g.xyz(g.m("COSINE", o["Angle"]), g.m("SINE", o["Angle"]), 0.0)
    along = g.v("DOT_PRODUCT", g.v("SUBTRACT", g.uv(), (0.5, 0.5, 0.0)), direction)
    t = g.remap(g.m("SUBTRACT", along, o["Offset"]), g.m("MULTIPLY", o["Length"], -0.5), g.m("MULTIPLY", o["Length"], 0.5))
    light = g.mix(t, o["Start Color"], o["End Color"])
    return g.menu("RGBA", o["Blend"], (
        ("Multiply", g.mix(1.0, o["Image"], light, blend="MULTIPLY")),
        ("Overlay", g.mix(1.0, o["Image"], light, blend="OVERLAY")),
        ("Screen", g.mix(1.0, o["Image"], light, blend="SCREEN")),
        ("Soft Light", g.mix(1.0, o["Image"], light, blend="SOFT_LIGHT")),
    ))


@effect("RIM", "Rim", LIGHT, "Colored rim along the alpha edge: inner, outer or both", (
    ("Color", C, dict(default=(1.0, 0.85, 0.3, 1.0))),
    ("Width", I, num(4, 1, 200, description="Rim width in pixels")),
    ("Softness", F, num(1.0, 0.0, 50.0)),
    ("Side", M),
), menus={"Side": "Outer"}, keep_alpha=False)
def fx_rim(g, o):
    alpha = g.alpha()
    def dilate(size):
        node = g.node("CompositorNodeDilateErode")
        g.feed(node.inputs["Mask"], alpha)
        g.feed(node.inputs["Size"], size)
        node.inputs["Type"].default_value = "Distance"
        return node.outputs[0]
    grown = dilate(o["Width"])
    shrunk = dilate(g.m("MULTIPLY", o["Width"], -1.0))
    outer = g.m("SUBTRACT", grown, alpha, clamp=True)
    inner = g.m("SUBTRACT", alpha, shrunk, clamp=True)
    rim = g.menu("FLOAT", o["Side"], (("Outer", outer), ("Inner", inner), ("Both", g.m("ADD", outer, inner, clamp=True))))
    rim = g.luma(g.blur(g.gray(rim), o["Softness"]))
    _r, _g, _b, colour_alpha = g.srgba(o["Color"])
    rim = g.m("MULTIPLY", rim, colour_alpha)
    rim_layer = g.set_alpha(g.set_alpha(o["Color"], 1.0), rim, "Apply Mask")
    over = g.node("CompositorNodeAlphaOver")
    g.feed(over.inputs["Background"], o["Image"])
    g.feed(over.inputs["Foreground"], rim_layer)
    return over.outputs[0]


@effect("SHADOW", "Shadow", LIGHT, "Soft offset drop shadow behind the image's alpha", (
    ("Color", C, dict(default=(0.0, 0.0, 0.0, 0.65))),
    ("Distance", F, num(12.0, 0.0, 2000.0, description="Offset in pixels")),
    ("Angle", F, num(math.radians(-45.0), subtype="ANGLE")),
    ("Softness", F, num(8.0, 0.0, 500.0, description="Blur in pixels")),
), keep_alpha=False)
def fx_shadow(g, o):
    dx = g.m("MULTIPLY", o["Distance"], g.m("COSINE", o["Angle"]))
    dy = g.m("MULTIPLY", o["Distance"], g.m("SINE", o["Angle"]))
    moved = g.translate(g.gray(g.alpha()), dx, dy, extension="Clip")
    soft = g.luma(g.blur(moved, o["Softness"]))
    _r, _g, _b, colour_alpha = g.srgba(o["Color"])
    shadow = g.set_alpha(g.set_alpha(o["Color"], 1.0), g.m("MULTIPLY", soft, colour_alpha), "Apply Mask")
    over = g.node("CompositorNodeAlphaOver")
    g.feed(over.inputs["Background"], shadow)
    g.feed(over.inputs["Foreground"], o["Image"])
    return over.outputs[0]


@effect("GOBO_SHADOWS", "Gobo Shadows", LIGHT, "Projected shadow patterns: leaves, blinds or window grid", (
    ("Pattern", M),
    ("Scale", F, num(4.0, 0.1, 100.0)),
    ("Angle", F, num(math.radians(20.0), subtype="ANGLE")),
    ("Softness", F, fac(0.3)),
    ("Darkness", F, fac(0.6)),
    ("Shadow Color", C, dict(default=(0.12, 0.12, 0.25, 1.0))),
    ("Speed", F, num(0.0, -10.0, 10.0, description="Pattern drift per frame")),
), menus={"Pattern": "Leaves"})
def fx_gobo(g, o):
    position = g.rotate2d(g.uniform(), o["Angle"])
    position = g.v("ADD", position, g.xyz(g.m("MULTIPLY", g.frame(), g.m("MULTIPLY", o["Speed"], 0.01)), 0.0, 0.0))
    scaled = g.v("SCALE", position, scale=o["Scale"])
    noise = g.node("ShaderNodeTexNoise", noise_dimensions="3D")
    g.feed(noise.inputs["Vector"], scaled)
    noise.inputs["Scale"].default_value = 1.5
    noise.inputs["Detail"].default_value = 4.0
    leaves = noise.outputs["Factor"]
    x, y, _z = g.sxyz(scaled)
    blinds = g.m("ADD", 0.5, g.m("MULTIPLY", g.m("SINE", g.m("MULTIPLY", y, TAU)), 0.5))
    window = g.m("MINIMUM", blinds, g.m("ADD", 0.5, g.m("MULTIPLY", g.m("SINE", g.m("MULTIPLY", x, TAU)), 0.5)))
    pattern = g.menu("FLOAT", o["Pattern"], (("Leaves", leaves), ("Blinds", blinds), ("Window", window)))
    light = g.band(pattern, 0.5, g.m("MAXIMUM", o["Softness"], 0.01))
    shade = g.m("MULTIPLY", g.m("SUBTRACT", 1.0, light), o["Darkness"])
    shadowed = g.mix(1.0, o["Image"], o["Shadow Color"], blend="MULTIPLY")
    return g.mix(shade, o["Image"], shadowed)


# ---------------------------------------------------------------------------
# Pixel & Print
# ---------------------------------------------------------------------------


@effect("PIXELATE", "Pixelate", PIXEL, "Square pixel blocks", (
    ("Pixel Size", I, num(8, 1, 512)),
), keep_alpha=False)
def fx_pixelate(g, o):
    node = g.node("CompositorNodePixelate")
    g.feed(node.inputs["Color"], o["Image"])
    g.feed(node.inputs["Size"], o["Pixel Size"])
    return node.outputs[0]


@effect("HEX_PIXELATE", "Hexagonal Pixelate", PIXEL, "Pixelate on a staggered hexagonal grid", (
    ("Cell Size", F, num(14.0, 2.0, 512.0, description="Hexagon width in pixels")),
    ("Rotation", F, num(0.0, subtype="ANGLE")),
), keep_alpha=False)
def fx_hex_pixelate(g, o):
    pixel = g.rotate2d(g.pixel(), g.m("MULTIPLY", o["Rotation"], -1.0))
    size = o["Cell Size"]
    spacing = g.xyz(size, g.m("MULTIPLY", size, math.sqrt(3.0)), 1.0)
    half = g.v("SCALE", spacing, scale=0.5)

    def nearest(offset):
        shifted = g.v("SUBTRACT", pixel, offset)
        local = g.v("SUBTRACT", g.v("SUBTRACT", shifted, g.v("MULTIPLY", g.v("FLOOR", g.v("DIVIDE", shifted, spacing)), spacing)), half)
        return local, g.v("LENGTH", g.v("MULTIPLY", local, (1.0, 1.0, 0.0)))

    local_a, dist_a = nearest((0.0, 0.0, 0.0))
    local_b, dist_b = nearest(half)
    use_b = g.m("LESS_THAN", dist_b, dist_a)
    local = g.mixv(use_b, local_a, local_b)
    centre = g.rotate2d(g.v("SUBTRACT", pixel, g.v("MULTIPLY", local, (1.0, 1.0, 0.0))), o["Rotation"])
    return g.sample(g.v("DIVIDE", centre, g.dims()), interpolation="Nearest")


@effect("RGB_PIXELS", "RGB Pixels", PIXEL, "Pixel-art mosaic shown through red, green and blue sub-pixels", (
    ("Cell Size", F, num(9.0, 3.0, 256.0, description="Pixel size on screen")),
    ("Gap", F, fac(0.15)),
    ("Brightness", F, num(1.6, 0.0, 4.0)),
))
def fx_rgb_pixels(g, o):
    local, centre, _cell = g.cells(o["Cell Size"])
    colour = g.sample(centre, interpolation="Nearest")
    x, y, _z = g.sxyz(g.v("ADD", local, (0.5, 0.5, 0.0)))
    sub = g.m("FLOOR", g.m("MULTIPLY", x, 3.0))
    gap = g.m("MULTIPLY", o["Gap"], 0.5)
    inside_y = g.m("MULTIPLY", g.m("GREATER_THAN", y, gap), g.m("LESS_THAN", y, g.m("SUBTRACT", 1.0, gap)))
    sub_x = g.m("FRACT", g.m("MULTIPLY", x, 3.0))
    inside_x = g.m("MULTIPLY", g.m("GREATER_THAN", sub_x, gap), g.m("LESS_THAN", sub_x, g.m("SUBTRACT", 1.0, gap)))
    lit = g.m("MULTIPLY", g.m("MULTIPLY", inside_x, inside_y), o["Brightness"])
    mask = g.xyz(
        g.m("MULTIPLY", g.m("COMPARE", sub, 0.0, 0.5), lit),
        g.m("MULTIPLY", g.m("COMPARE", sub, 1.0, 0.5), lit),
        g.m("MULTIPLY", g.m("COMPARE", sub, 2.0, 0.5), lit),
    )
    return g.v("MULTIPLY", colour, mask)


def _bayer2(g, x, y):
    return g.m("FLOORED_MODULO", g.m("ADD", g.m("MULTIPLY", x, 2.0), g.m("MULTIPLY", y, 3.0)), 4.0)


@effect("DITHER", "Dither", PIXEL, "Ordered (Bayer) or noise dithering with a limited number of levels", (
    ("Pattern", M),
    ("Levels", F, num(2.0, 2.0, 64.0, description="Levels per channel")),
    ("Pixel Size", F, num(2.0, 1.0, 64.0)),
    ("Monochrome", B, dict(default=False)),
    ("Spread", F, fac(1.0)),
), menus={"Pattern": "Bayer"})
def fx_dither(g, o):
    scaled = g.v("FLOOR", g.v("SCALE", g.pixel(), scale=g.m("DIVIDE", 1.0, g.m("MAXIMUM", o["Pixel Size"], 1.0))))
    x, y, _z = g.sxyz(scaled)
    x0, y0 = g.m("FLOORED_MODULO", x, 2.0), g.m("FLOORED_MODULO", y, 2.0)
    x1 = g.m("FLOORED_MODULO", g.m("FLOOR", g.m("DIVIDE", x, 2.0)), 2.0)
    y1 = g.m("FLOORED_MODULO", g.m("FLOOR", g.m("DIVIDE", y, 2.0)), 2.0)
    bayer = g.m("ADD", g.m("MULTIPLY", _bayer2(g, x0, y0), 4.0), _bayer2(g, x1, y1))
    bayer = g.m("DIVIDE", g.m("ADD", bayer, 0.5), 16.0)
    noise = g.white_noise(scaled, 0.0)
    threshold = g.menu("FLOAT", o["Pattern"], (("Bayer", bayer), ("Noise", noise)))
    threshold = g.m("ADD", 0.5, g.m("MULTIPLY", g.m("SUBTRACT", threshold, 0.5), o["Spread"]))
    pixelated = g.sample(g.v("DIVIDE", g.v("SCALE", g.v("ADD", scaled, (0.5, 0.5, 0.0)),
                                                scale=g.m("MAXIMUM", o["Pixel Size"], 1.0)), g.dims()),
                         interpolation="Nearest")
    source = g.switch_color(o["Monochrome"], pixelated, g.gray(g.luma(pixelated)))
    steps = g.m("SUBTRACT", g.m("MAXIMUM", o["Levels"], 2.0), 1.0)
    quantised = g.v("FLOOR", g.v("ADD", g.v("SCALE", source, scale=steps), g.xyz(threshold, threshold, threshold)))
    return g.v("SCALE", quantised, scale=g.m("DIVIDE", 1.0, steps))


def _dots(g, o, cell_size, angle):
    local, centre, _cell = g.cells(cell_size, angle)
    colour = g.sample(centre, interpolation="Nearest")
    distance = g.m("MULTIPLY", g.v("LENGTH", g.v("MULTIPLY", local, (1.0, 1.0, 0.0))), 2.0)
    return colour, distance


@effect("HALFTONE", "Halftone", PIXEL, "Printed-dot pattern: dot size follows the darkness of the image", (
    ("Cell Size", F, num(10.0, 2.0, 512.0, description="Dot spacing in pixels")),
    ("Angle", F, num(math.radians(45.0), subtype="ANGLE")),
    ("Ink", C, dict(default=(0.05, 0.05, 0.08, 1.0))),
    ("Paper", C, dict(default=(0.97, 0.95, 0.9, 1.0))),
    ("Color Dots", B, dict(default=False, description="Print each dot with the image color")),
    ("Softness", F, fac(0.1)),
))
def fx_halftone(g, o):
    colour, distance = _dots(g, o, o["Cell Size"], o["Angle"])
    darkness = g.m("SUBTRACT", 1.0, g.luma(colour))
    radius = g.m("SQRT", g.m("MAXIMUM", darkness, 0.0))
    softness = g.m("ADD", g.m("MULTIPLY", o["Softness"], 0.5), 0.02)
    dot = g.m("SUBTRACT", 1.0, g.smooth(distance, g.m("SUBTRACT", radius, softness), g.m("ADD", radius, softness)))
    ink = g.switch_color(o["Color Dots"], o["Ink"], colour)
    return g.mix(dot, o["Paper"], ink)


@effect("DOT_MATRIX", "Dot Matrix", PIXEL, "LED-style dots: size and brightness follow the image", (
    ("Cell Size", F, num(10.0, 2.0, 512.0)),
    ("Dot Size", F, fac(0.9)),
    ("Size From Brightness", F, fac(0.7)),
    ("Background", C, dict(default=(0.02, 0.02, 0.02, 1.0))),
))
def fx_dot_matrix(g, o):
    colour, distance = _dots(g, o, o["Cell Size"], 0.0)
    brightness = g.m("MINIMUM", g.luma(colour), 1.0)
    radius = g.m("MULTIPLY", o["Dot Size"], g.mixf(o["Size From Brightness"], 1.0, g.m("SQRT", brightness)))
    dot = g.m("SUBTRACT", 1.0, g.smooth(distance, g.m("SUBTRACT", radius, 0.08), radius))
    return g.mix(dot, o["Background"], colour)


@effect("CROSSHATCH", "Crosshatch", PIXEL, "Pen hatching in up to four directions for the darker tones", (
    ("Spacing", F, num(8.0, 2.0, 200.0, description="Line spacing in pixels")),
    ("Line Width", F, fac(0.18)),
    ("Ink", C, dict(default=(0.08, 0.07, 0.1, 1.0))),
    ("Paper", C, dict(default=(0.97, 0.95, 0.9, 1.0))),
    ("Keep Color", F, fac(0.0)),
))
def fx_crosshatch(g, o):
    luma = g.luma(o["Image"])
    ink = 0.0
    for angle, level in ((45.0, 0.8), (-45.0, 0.6), (0.0, 0.4), (90.0, 0.22)):
        rotated = g.rotate2d(g.pixel(), math.radians(angle))
        _x, y, _z = g.sxyz(rotated)
        stripe = g.m("FRACT", g.m("DIVIDE", y, o["Spacing"]))
        line = g.m("LESS_THAN", stripe, o["Line Width"])
        active = g.m("LESS_THAN", luma, level)
        ink = g.m("MAXIMUM", ink, g.m("MULTIPLY", line, active))
    paper = g.mix(o["Keep Color"], o["Paper"], g.mix(1.0, o["Paper"], o["Image"], blend="MULTIPLY"))
    return g.mix(ink, paper, o["Ink"])


@effect("RISO_PRINT", "Riso Print", PIXEL, "Two spot inks on paper, slightly out of register, with rotated screens", (
    ("Ink 1", C, dict(default=(0.95, 0.25, 0.55, 1.0))),
    ("Ink 2", C, dict(default=(0.1, 0.35, 0.75, 1.0))),
    ("Paper", C, dict(default=(0.97, 0.95, 0.9, 1.0))),
    ("Screen Size", F, num(6.0, 2.0, 100.0, description="Halftone cell in pixels")),
    ("Misregistration", F, num(3.0, 0.0, 50.0, description="Ink offset in pixels")),
    ("Grain", F, fac(0.25)),
))
def fx_riso(g, o):
    luma = g.luma(o["Image"])
    r, gr, b, _a = g.srgba(o["Image"])
    # Ink 1 carries the warm/red part, ink 2 the cool/dark part.
    ink1_amount = g.m("MULTIPLY", g.m("SUBTRACT", 1.0, gr), 0.9, clamp=True)
    ink2_amount = g.m("MULTIPLY", g.m("SUBTRACT", 1.0, g.m("MAXIMUM", r, luma)), 1.1, clamp=True)
    def screen(amount, angle, shift):
        moved = g.translate(g.gray(amount), shift, g.m("MULTIPLY", shift, 0.5))
        local, _centre, _cell = g.cells(o["Screen Size"], math.radians(angle))
        distance = g.m("MULTIPLY", g.v("LENGTH", g.v("MULTIPLY", local, (1.0, 1.0, 0.0))), 2.0)
        radius = g.m("SQRT", g.luma(moved))
        return g.m("SUBTRACT", 1.0, g.smooth(distance, g.m("SUBTRACT", radius, 0.15), radius))
    noise = g.white_noise(g.pixel(), 3.0)
    grain = g.m("SUBTRACT", 1.0, g.m("MULTIPLY", noise, o["Grain"]))
    dot1 = g.m("MULTIPLY", screen(ink1_amount, 15.0, o["Misregistration"]), grain)
    dot2 = g.m("MULTIPLY", screen(ink2_amount, 75.0, g.m("MULTIPLY", o["Misregistration"], -1.0)), grain)
    print1 = g.mix(dot1, o["Paper"], g.mix(1.0, o["Paper"], o["Ink 1"], blend="MULTIPLY"))
    return g.mix(dot2, print1, g.mix(1.0, print1, o["Ink 2"], blend="MULTIPLY"))


# ---------------------------------------------------------------------------
# Masks
# ---------------------------------------------------------------------------


@effect("LUMINANCE_MASK", "Luminance Mask", MASK, "Keep a luminance range, with soft edges", (
    ("Low", F, fac(0.25)),
    ("High", F, fac(1.0)),
    ("Softness", F, fac(0.1)),
), mask=True)
def mask_luminance(g, o):
    luma = g.luma(o["Image"])
    above = g.band(luma, o["Low"], o["Softness"])
    below = g.m("SUBTRACT", 1.0, g.band(luma, o["High"], o["Softness"]))
    return g.m("MULTIPLY", above, g.switch("FLOAT", g.m("GREATER_THAN", o["High"], 0.999), below, 1.0))


@effect("CHANNEL_MASK", "Channel Mask", MASK, "Mask from the red, green, blue, alpha or luminance channel", (
    ("Channel", M),
    ("Low", F, fac(0.0)),
    ("High", F, fac(1.0)),
), mask=True, menus={"Channel": "Luminance"})
def mask_channel(g, o):
    r, gr, b, a = g.srgba(o["Image"])
    value = g.menu("FLOAT", o["Channel"], (
        ("Luminance", g.luma(o["Image"])), ("Red", r), ("Green", gr), ("Blue", b), ("Alpha", a),
    ))
    return g.remap(value, o["Low"], o["High"])


@effect("COLOR_MASK", "Color Key", MASK, "Remove pixels close to a key color, with despill for green and blue screens", (
    ("Key Color", C, dict(default=(0.05, 0.55, 0.05, 1.0))),
    ("Tolerance", F, fac(0.3)),
    ("Softness", F, fac(0.15)),
    ("Despill", F, fac(1.0)),
), mask=True)
def mask_color_key(g, o):
    return g.m("SUBTRACT", 1.0, _color_distance_mask(g, o, o["Key Color"], o["Tolerance"], o["Softness"]))


def _despill(g, o, image):
    r, gr, b, a = g.srgba(image)
    kr, kg, kb, _ka = g.srgba(o["Key Color"])
    green_key = g.m("GREATER_THAN", kg, g.m("MAXIMUM", kr, kb))
    limit_g = g.m("MAXIMUM", r, b)
    limit_b = g.m("MAXIMUM", r, gr)
    new_g = g.mixf(g.m("MULTIPLY", green_key, o["Despill"]), gr, g.m("MINIMUM", gr, limit_g))
    blue_key = g.m("SUBTRACT", 1.0, green_key)
    new_b = g.mixf(g.m("MULTIPLY", blue_key, o["Despill"]), b, g.m("MINIMUM", b, limit_b))
    return g.rgba(r, new_g, new_b, a)


@effect("GRADIENT_MASK", "Gradient Mask", MASK, "Linear or radial procedural mask", (
    ("Shape", M),
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
    ("Angle", F, num(0.0, subtype="ANGLE")),
    ("Size", F, num(0.3, 0.0, 4.0)),
    ("Softness", F, num(0.4, 0.0, 4.0)),
), mask=True, menus={"Shape": "Linear"})
def mask_gradient(g, o):
    offset = g.v("SUBTRACT", g.uniform(), g.to_uniform(o["Center"]))
    _x, y, _z = g.sxyz(g.rotate2d(offset, g.m("MULTIPLY", o["Angle"], -1.0)))
    linear = g.m("SUBTRACT", 1.0, g.smooth(y, g.m("MULTIPLY", o["Softness"], -0.5), g.m("MULTIPLY", o["Softness"], 0.5)))
    radial = g.m("SUBTRACT", 1.0, g.smooth(g.v("LENGTH", offset), o["Size"], g.m("ADD", o["Size"], o["Softness"])))
    return g.menu("FLOAT", o["Shape"], (("Linear", linear), ("Radial", radial)))


def _procedural_mask(g, o, value):
    return g.band(value, o["Threshold"], o["Softness"])


@effect("NOISE_MASK", "Noise Mask", MASK, "Animatable procedural noise mask", (
    ("Scale", F, num(4.0, 0.01, 1000.0)),
    ("Detail", F, num(3.0, 0.0, 15.0)),
    ("Threshold", F, fac(0.5)),
    ("Softness", F, fac(0.2)),
    ("Evolution", F, num(0.0, description="Animate this to make the noise boil")),
), mask=True)
def mask_noise(g, o):
    node = g.node("ShaderNodeTexNoise", noise_dimensions="4D")
    g.feed(node.inputs["Vector"], g.uniform())
    g.feed(node.inputs["W"], o["Evolution"])
    g.feed(node.inputs["Scale"], o["Scale"])
    g.feed(node.inputs["Detail"], o["Detail"])
    return _procedural_mask(g, o, node.outputs["Factor"])


@effect("VORONOI_MASK", "Voronoi Mask", MASK, "Cellular mask from a Voronoi texture", (
    ("Scale", F, num(6.0, 0.01, 1000.0)),
    ("Randomness", F, fac(1.0)),
    ("Threshold", F, fac(0.35)),
    ("Softness", F, fac(0.1)),
    ("Evolution", F, num(0.0)),
), mask=True)
def mask_voronoi(g, o):
    node = g.node("ShaderNodeTexVoronoi", voronoi_dimensions="4D", feature="DISTANCE_TO_EDGE")
    g.feed(node.inputs["Vector"], g.uniform())
    g.feed(node.inputs["W"], o["Evolution"])
    g.feed(node.inputs["Scale"], o["Scale"])
    g.feed(node.inputs["Randomness"], o["Randomness"])
    return _procedural_mask(g, o, g.m("MULTIPLY", node.outputs["Distance"], 4.0))


@effect("WAVE_MASK", "Wave Mask", MASK, "Animatable stripes or rings", (
    ("Type", M),
    ("Scale", F, num(6.0, 0.01, 1000.0)),
    ("Angle", F, num(0.0, subtype="ANGLE")),
    ("Distortion", F, num(0.0, 0.0, 50.0)),
    ("Phase", F, num(0.0, description="Animate this to move the waves")),
    ("Threshold", F, fac(0.5)),
    ("Softness", F, fac(0.2)),
), mask=True, menus={"Type": "Bands"})
def mask_wave(g, o):
    position = g.rotate2d(g.uniform(), o["Angle"])
    results = []
    for wave_type in ("BANDS", "RINGS"):
        node = g.node("ShaderNodeTexWave", wave_type=wave_type, bands_direction="X", rings_direction="SPHERICAL")
        g.feed(node.inputs["Vector"], position)
        g.feed(node.inputs["Scale"], o["Scale"])
        g.feed(node.inputs["Distortion"], o["Distortion"])
        g.feed(node.inputs["Phase Offset"], o["Phase"])
        results.append(node.outputs["Factor"])
    value = g.menu("FLOAT", o["Type"], (("Bands", results[0]), ("Rings", results[1])))
    return _procedural_mask(g, o, value)


def _shape_mask(g, o, node_type):
    node = g.node(node_type)
    node.inputs["Mask"].default_value = 0.0
    g.feed(node.inputs["Position"], o["Center"])
    g.feed(node.inputs["Size"], o["Size"])
    g.feed(node.inputs["Rotation"], o["Rotation"])
    return g.luma(g.blur(g.gray(node.outputs[0]), o["Feather"]))


SHAPE_CONTROLS = (
    ("Center", V, dict(default=(0.5, 0.5, 0.0))),
    ("Size", V, dict(default=(0.5, 0.5, 0.0))),
    ("Rotation", F, num(0.0, subtype="ANGLE")),
    ("Feather", F, num(4.0, 0.0, 500.0, description="Edge blur in pixels")),
)


@effect("SQUARE_MASK", "Square Mask", MASK, "Rectangle mask with position, size, rotation and feather", SHAPE_CONTROLS, mask=True)
def mask_square(g, o):
    return _shape_mask(g, o, "CompositorNodeBoxMask")


@effect("CIRCLE_MASK", "Circle Mask", MASK, "Ellipse mask with position, size, rotation and feather", SHAPE_CONTROLS, mask=True)
def mask_circle(g, o):
    return _shape_mask(g, o, "CompositorNodeEllipseMask")


@effect("EDGE_DISTANCE_MASK", "Edge Distance Mask", MASK, "Ramp from the artwork's transparent edge inward, for rims and inner glows", (
    ("Distance", F, num(20.0, 0.0, 2000.0, description="Ramp width in pixels")),
    ("Offset", F, num(0.0, -500.0, 500.0, description="Move the ramp in (positive) or out (negative)")),
), mask=True)
def mask_edge_distance(g, o):
    inside = g.m("GREATER_THAN", g.alpha(), 0.5)
    node = g.node("CompositorNodeMaskToSDF")
    g.feed(node.inputs["Mask"], inside)
    depth = g.m("SUBTRACT", g.m("MULTIPLY", node.outputs["SDF"], -1.0), o["Offset"])
    ramp = g.m("DIVIDE", depth, g.m("MAXIMUM", o["Distance"], 0.001), clamp=True)
    return g.m("SUBTRACT", 1.0, ramp)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def build_all():
    trees = []
    for spec in EFFECTS:
        tree = build_effect(spec)
        if spec["key"] == "COLOR_MASK":
            _apply_despill(tree)
        tag(tree, spec)
        trees.append((spec, tree))
    return trees


def build_depth_effects():
    """Depth Fog and Depth Blur, the same groups as in the depth library."""
    scene = bpy.context.scene
    view_layer = scene.view_layers[0]
    view_layer.use_pass_z = True
    depth_library.build_mask_core().asset_clear()
    trees = []
    for builder in (depth_library.build_depth_blur, depth_library.build_depth_fog):
        tree = builder(scene, view_layer)
        tree.asset_data.catalog_id = catalog_uuid(f"Compositing/{CAMERA}")
        trees.append(tree)
    return trees


def _apply_despill(tree):
    """Insert the despill step between the source and the alpha mask."""
    nodes = tree.nodes
    set_alpha = next(node for node in nodes if node.bl_idname == "CompositorNodeSetAlpha"
                     and node.inputs["Image"].is_linked
                     and node.inputs["Image"].links[0].from_node.bl_idname == "NodeGroupInput")
    group_in = next(node for node in nodes if node.bl_idname == "NodeGroupInput")
    g = FX(tree, group_in.outputs["Image"])
    clean = _despill(g, group_in.outputs, group_in.outputs["Image"])
    tree.links.new(clean, set_alpha.inputs["Image"])


def write_catalogs(folder: Path, used):
    lines = [
        "# This is an Asset Catalog Definition file for Blender.",
        "# Generated by tools/build_compositor_effects.py; do not edit by hand.",
        "VERSION 1",
        "",
    ]
    paths = {"Compositing"} | {f"Compositing/{catalog}" for catalog in used}
    for path in sorted(paths):
        lines.append(f"{catalog_uuid(path)}:{path}:{path.replace('/', '-')}")
    (folder / CATALOG_FILENAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--export-previews", type=Path, default=None)
    return parser.parse_args(argv)


def main() -> int:
    if bpy.app.version < (5, 3, 0):
        print("The compositor effects library needs Blender 5.3 or newer (Scene Effects and strip modifiers)")
        return 1
    args = parse_args()
    default = Path(__file__).resolve().parents[1] / "frame_by_plane" / "assets" / LIBRARY_FOLDER
    output = (args.output or default).resolve()
    output.mkdir(parents=True, exist_ok=True)
    for stale in output.glob("*.blend*"):
        stale.unlink()

    built = build_all()
    depth_trees = build_depth_effects()
    add_previews(built, args.export_previews)
    add_depth_previews(depth_trees, args.export_previews)
    path = output / LIBRARY_FILENAME
    bpy.data.libraries.write(str(path), {tree for _spec, tree in built} | set(depth_trees), fake_user=True, compress=True)
    index = {
        "version": LIBRARY_VERSION,
        "blender": bpy.app.version_string,
        "file": LIBRARY_FILENAME,
        "categories": [CAMERA, BLUR, COLOR, CREATIVE, DISTORT, LIGHT, PIXEL, MASK],
        "groups": {
            spec["key"]: {
                "name": tree.name,
                "label": spec["label"],
                "role": tree["fbp_role"],
                "catalog": spec["catalog"],
                "description": spec["description"],
            }
            for spec, tree in built
        },
        # Kept apart: these need the scene's Depth pass.
        "depth_groups": {
            tree["fbp_compositor_library_id"]: {
                "name": tree.name,
                "catalog": CAMERA,
                "description": tree.asset_data.description,
            }
            for tree in depth_trees
        },
    }
    (output / INDEX_FILENAME).write_text(json.dumps(index, indent=1, sort_keys=True), encoding="utf-8")
    write_catalogs(output, {spec["catalog"] for spec, _tree in built})
    print(f"FBP compositor effects: {len(built) + len(depth_trees)} groups, {path.stat().st_size} bytes -> {path}")
    return 0


if __name__ == "__main__":
    code = main()
    if code:
        sys.exit(code)
