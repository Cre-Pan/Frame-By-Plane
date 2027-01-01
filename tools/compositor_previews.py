"""Thumbnails for the compositor effects library.

Used by build_compositor_effects.py. Renders one sample picture (a striped
ball in front of a gray checker, in the spirit of the thumbnails of Blender's
own Essentials effects), runs every effect on it and stores the result as the
asset preview. Everything renders on the CPU, so no GPU context is needed.

Effects that do nothing at their start values (Hue & Saturation, Brightness &
Contrast, ...) and effects sized in pixels get the values in SETTINGS, only
for the thumbnail: the groups keep their own defaults.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


# The Asset Browser shows 96 px thumbnails, 192 on high-density screens. Blender
# allows 256, but the library (and every package) would be about 2 MB larger.
PREVIEW_SIZE = 192
# Effects run on a larger picture, scaled down for smooth dots and lines.
RENDER_SIZE = PREVIEW_SIZE * 3
SAMPLES = 64
BALL_LOCATION = (-0.12, 0.0, -0.22)

# The ball alone goes through these, because they follow the alpha edge. The
# ones set to True are then laid over the background.
CUTOUT = {"RIM": True, "SHADOW": True, "EDGE_DISTANCE_MASK": False}

# The stripes are too clean for brush strokes to show: add some speckle first.
TEXTURED = {"OIL_PAINT"}

# Linear colors of the stripes, as the camera sees them.
RED = (0.70, 0.035, 0.03, 1.0)
GREEN = (0.04, 0.52, 0.04, 1.0)

# Control values for the thumbnail. Pixel sizes refer to RENDER_SIZE.
SETTINGS = {
    "GRADIENT_LIGHT": {"Start Color": (1.6, 1.1, 0.5, 1.0), "End Color": (0.08, 0.12, 0.5, 1.0), "Length": 0.8},
    "CHANNEL_MASK": {"Channel": "Red", "Low": 0.25, "High": 0.5},
    "BLOOM": {"Threshold": 0.7, "Strength": 2.5, "Size": 0.7},
    "CHROMATIC_ABERRATION": {"Distance": 14.0},
    "VIGNETTE": {"Amount": 1.0, "Radius": 0.35, "Softness": 0.6},
    "LENS_WARP": {"Distortion": 0.6, "Dispersion": 0.08},
    "GRAIN": {"Amount": 1.0, "Size": 4.0, "Softness": 1.0},
    "DIGITAL_NOISE": {"Luminance": 0.3, "Color": 0.45, "Size": 5.0},
    "CRT_SCANLINES": {"Spacing": 26.0, "Intensity": 0.8},
    "FILM_FADE": {"Fade": 0.5, "Desaturation": 0.45},
    "TILT_SHIFT": {"Blur Size": 40.0, "Band": 0.08, "Transition": 0.25},
    "GAUSSIAN_BLUR": {"Size X": 28.0, "Size Y": 28.0},
    "DIRECTIONAL_BLUR": {"Distance": 0.1, "Angle": math.radians(35.0), "Samples": 64},
    "TRIANGLE_BLUR": {"Radius": 20.0},
    "UNSHARP_MASK": {"Amount": 2.5, "Radius": 7.0},
    "HUE_SATURATION": {"Hue": 0.3, "Saturation": 1.3},
    "WHITE_BALANCE": {"Temperature": 1.0},
    "BRIGHTNESS_CONTRAST": {"Brightness": 8.0, "Contrast": 45.0},
    "THRESHOLD": {"Threshold": 0.25},
    "CHANNEL_MIXER": {"Red": (0.0, 0.2, 1.0, 1.0), "Green": (1.0, 0.45, 0.0, 1.0), "Blue": (0.0, 0.6, 0.2, 1.0)},
    "COLOR_ISOLATE": {"Color": RED},
    "REPLACE_COLOR": {"Color": RED},
    "POSTERIZE": {"Steps": 4.0},
    "SMOOTH_TOON": {"Steps": 4.0},
    "SOLARIZE": {"Threshold": 0.3},
    "OIL_PAINT": {"Brush Size": 20.0},
    "EMBOSS": {"Distance": 4.0},
    "INK": {"Thickness": 2},
    "EDGE_DETECT": {"Threshold": 0.15},
    "PENCIL_SKETCH": {"Stroke Width": 20.0, "Darkness": 7.0},
    "EDGE_WORK": {"Fine": 2.0, "Broad": 16.0, "Sensitivity": 40.0},
    "ADAPTIVE_THRESHOLD": {"Radius": 30.0},
    "PAPER_FIBERS": {"Amount": 1.0, "Scale": 5.0},
    "UV_DISTORTION": {"Amount": 0.25, "Noise Scale": 4.0},
    "SWIRL": {"Radius": 0.95},
    "BULGE_PINCH": {"Strength": 1.0, "Radius": 1.8},
    "RIPPLE_DISTORTION": {"Amplitude": 0.05, "Wavelength": 0.3, "Radius": 4.0},
    "WAVE_WARP": {"Amplitude": 0.04, "Wavelength": 0.5},
    "SLICE_SHIFT": {"Slices": 9.0, "Shift": 0.14},
    "MOSAIC_JITTER": {"Cell Size": 42.0, "Jitter": 0.9},
    "RIM": {"Width": 14, "Softness": 2.0},
    "SHADOW": {"Distance": 50.0, "Softness": 20.0, "Color": (0.0, 0.0, 0.0, 0.9)},
    "GOBO_SHADOWS": {"Pattern": "Blinds", "Darkness": 0.85},
    "PIXELATE": {"Pixel Size": 32},
    "HEX_PIXELATE": {"Cell Size": 40.0},
    "RGB_PIXELS": {"Cell Size": 24.0, "Brightness": 3.0},
    "DITHER": {"Pixel Size": 8.0},
    "HALFTONE": {"Cell Size": 20.0, "Color Dots": True},
    "DOT_MATRIX": {"Cell Size": 28.0},
    "CROSSHATCH": {"Spacing": 15.0, "Keep Color": 0.6},
    "RISO_PRINT": {"Screen Size": 14.0, "Misregistration": 12.0, "Grain": 0.1},
    "COLOR_MASK": {"Key Color": GREEN, "Tolerance": 0.45},
    "LUMINANCE_MASK": {"Low": 0.3},
    "NOISE_MASK": {"Scale": 2.5},
    "VORONOI_MASK": {"Scale": 3.0},
    "WAVE_MASK": {"Scale": 1.2},
    "SQUARE_MASK": {"Size": (0.62, 0.62, 0.0), "Feather": 6.0},
    "CIRCLE_MASK": {"Size": (0.75, 0.75, 0.0), "Feather": 6.0},
    "EDGE_DISTANCE_MASK": {"Distance": 90.0},
}


# Depth effects run on the sample scene itself: the ball is 5 units away at its
# nearest point, the wall 8.
DEPTH_SETTINGS = {
    "DEPTH_FOG": {"Start": 5.0, "End": 8.0, "Max Fog": 0.95, "Density": 0.8},
    "DEPTH_BLUR": {"Focus Distance": 5.3, "Focus Range": 0.5, "Transition": 1.5, "Blur Size": 40.0},
}


def _add_surface(nodes, links, color_socket, *, roughness):
    shader = nodes.new("ShaderNodeBsdfPrincipled")
    shader.inputs["Roughness"].default_value = roughness
    links.new(color_socket, shader.inputs["Base Color"])
    links.new(shader.outputs[0], nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])


def _ball_material():
    material = bpy.data.materials.new("FBP Preview Ball")
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coords.outputs["Object"], split.inputs[0])

    def math_node(op, a, b):
        node = nodes.new("ShaderNodeMath")
        node.operation = op
        for index, value in enumerate((a, b)):
            if isinstance(value, bpy.types.NodeSocket):
                links.new(value, node.inputs[index])
            else:
                node.inputs[index].default_value = value
        return node.outputs[0]

    # Stripes lean and bend a little with the height.
    bend = math_node("MULTIPLY", math_node("SINE", math_node("MULTIPLY", split.outputs["Z"], 5.0), 0.0), 0.05)
    lean = math_node("MULTIPLY", split.outputs["Z"], -0.22)
    position = math_node("ADD", math_node("ADD", split.outputs["X"], bend), lean)
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    gray = (0.55, 0.55, 0.55, 1.0)
    stops = (
        (0.0, gray), (0.20, (0.02, 0.10, 0.75, 1.0)), (0.29, RED), (0.42, (0.65, 0.04, 0.38, 1.0)),
        (0.55, GREEN), (0.67, (0.06, 0.55, 0.62, 1.0)), (0.78, (0.78, 0.60, 0.04, 1.0)), (0.87, gray),
    )
    elements = ramp.color_ramp.elements
    while len(elements) > 1:
        elements.remove(elements[-1])
    for index, (stop, color) in enumerate(stops):
        element = elements[0] if index == 0 else elements.new(stop)
        element.position, element.color = stop, color
    links.new(math_node("ADD", math_node("MULTIPLY", position, 0.5), 0.5), ramp.inputs[0])
    _add_surface(nodes, links, ramp.outputs["Color"], roughness=0.35)
    return material


def _wall_material():
    material = bpy.data.materials.new("FBP Preview Wall")
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    coords = nodes.new("ShaderNodeTexCoord")
    checker = nodes.new("ShaderNodeTexChecker")
    checker.inputs["Scale"].default_value = 1.0
    checker.inputs["Color1"].default_value = (0.42, 0.42, 0.42, 1.0)
    checker.inputs["Color2"].default_value = (0.07, 0.07, 0.07, 1.0)
    offset = nodes.new("ShaderNodeVectorMath")
    offset.inputs[1].default_value = (0.35, 0.3, 0.5)
    links.new(coords.outputs["Object"], offset.inputs[0])
    links.new(offset.outputs[0], checker.inputs["Vector"])
    _add_surface(nodes, links, checker.outputs["Color"], roughness=0.8)
    return material


def _scene(name):
    scene = bpy.data.scenes.new(name)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.render.resolution_x = scene.render.resolution_y = RENDER_SIZE
    scene.render.resolution_percentage = 100
    scene.render.use_sequencer = False
    scene.render.compositor_device = "CPU"
    scene.render.dither_intensity = 0.0
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    camera = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    scene.collection.objects.link(camera)
    scene.camera = camera
    return scene


def _render(scene, path, file_format):
    settings = scene.render.image_settings
    settings.file_format = file_format
    settings.color_mode = "RGBA"
    # A 16-bit PNG, the default after an EXR, would be read back as linear.
    settings.color_depth = "32" if file_format == "OPEN_EXR" else "8"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=scene.name)


def _render_subject(folder: Path):
    """Render the sample picture: (ball and background, ball alone, background)."""
    scene = _scene("FBP Preview Subject")
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = False
    scene.cycles.seed = 0
    camera = scene.camera
    camera.location = (0.0, -6.0, 0.0)
    camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 2.0

    bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=64, radius=1.0)
    ball = bpy.context.object
    ball.name = "FBP Preview Ball"
    ball.data.polygons.foreach_set("use_smooth", [True] * len(ball.data.polygons))
    bpy.ops.mesh.primitive_plane_add(size=20.0)
    wall = bpy.context.object
    wall.name = "FBP Preview Wall"
    for item, material in ((ball, _ball_material()), (wall, _wall_material())):
        for collection in tuple(item.users_collection):
            collection.objects.unlink(item)
        scene.collection.objects.link(item)
        item.data.materials.append(material)
    ball.location = BALL_LOCATION
    wall.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    wall.location = (0.0, 2.0, 0.0)

    for location, energy, size in (((2.5, -4.0, 4.0), 420.0, 1.6), ((-4.0, -4.0, -1.0), 260.0, 4.0)):
        data = bpy.data.lights.new("FBP Preview Light", "AREA")
        data.energy, data.size = energy, size
        light = bpy.data.objects.new("FBP Preview Light", data)
        light.location = location
        light.rotation_euler = (-Vector(location)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(light)

    paths = []
    for name, show_ball, show_wall in (("full", True, True), ("ball", True, False), ("wall", False, True)):
        if not show_wall:
            # Whole ball inside the frame, for the effects that follow its edge.
            ball.scale, ball.location = (0.7, 0.7, 0.7), (0.0, 0.0, 0.0)
        ball.hide_render, wall.hide_render = not show_ball, not show_wall
        scene.render.film_transparent = not show_wall
        path = folder / f"{name}.exr"
        _render(scene, path, "OPEN_EXR")
        paths.append(path)
    return [bpy.data.images.load(str(path)) for path in paths]


def _textured(image):
    """Copy of an image with soft speckle, like paper or a photograph."""
    width, height = image.size
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, 4)
    block = 6
    speckle = np.random.default_rng(0).uniform(0.35, 1.9, (height // block, width // block, 1))
    pixels[..., :3] *= speckle.repeat(block, axis=0).repeat(block, axis=1)
    copy = bpy.data.images.new("FBP Preview Textured", width, height, alpha=True, float_buffer=True)
    copy.pixels.foreach_set(pixels.ravel())
    copy.update()
    return copy


def _downscale(image):
    """Average blocks of pixels, in linear light and with premultiplied alpha."""
    width, height = image.size
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, 4)
    rgb, alpha = pixels[..., :3], pixels[..., 3:]
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4) * alpha
    step = width // PREVIEW_SIZE
    packed = np.concatenate((linear, alpha), axis=2)
    small = packed.reshape(PREVIEW_SIZE, step, PREVIEW_SIZE, step, 4).mean(axis=(1, 3))
    alpha = small[..., 3:]
    linear = small[..., :3] / np.maximum(alpha, 1e-6)
    rgb = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * np.maximum(linear, 0.0) ** (1.0 / 2.4) - 0.055)
    return np.clip(np.concatenate((rgb, alpha), axis=2), 0.0, 1.0)


def _set_preview(tree, pixels):
    # Blender draws previews as premultiplied; straight alpha glows at soft edges.
    pixels = pixels.copy()
    pixels[..., :3] *= pixels[..., 3:]
    preview = tree.preview_ensure()
    preview.image_size = (PREVIEW_SIZE, PREVIEW_SIZE)
    preview.image_pixels_float = pixels.ravel().tolist()


def _store_preview(scene, tree, key, folder, export):
    """Render the scene's compositor result and keep it as the thumbnail of tree."""
    path = folder / f"{key}.png"
    _render(scene, path, "PNG")
    image = bpy.data.images.load(str(path))
    pixels = _downscale(image)
    bpy.data.images.remove(image)
    if export is not None:
        small = bpy.data.images.new(key, PREVIEW_SIZE, PREVIEW_SIZE, alpha=True)
        small.pixels.foreach_set(pixels.astype(np.float32).ravel())
        small.filepath_raw = str(export / f"{key}.png")
        small.file_format = "PNG"
        small.save()
    _set_preview(tree, pixels)


def add_depth_previews(trees, export: Path | None = None):
    """Thumbnails of the groups that read the Depth pass, then left unbound.

    Runs after add_previews, which leaves the sample scene in the file.
    """
    scene = bpy.data.scenes["FBP Preview Subject"]
    ball, wall = (scene.objects[name] for name in ("FBP Preview Ball", "FBP Preview Wall"))
    ball.scale, ball.location = (1.0, 1.0, 1.0), BALL_LOCATION
    ball.hide_render = wall.hide_render = False
    scene.render.film_transparent = False
    view_layer = scene.view_layers[0]
    view_layer.use_pass_z = True
    with tempfile.TemporaryDirectory(prefix="fbp_previews_") as temp:
        for tree in trees:
            key = tree["fbp_compositor_library_id"]
            depth = tree.nodes["FBP Render Layers"]
            depth.scene, depth.layer = scene, view_layer.name
            comp = bpy.data.node_groups.new("FBP Preview", "CompositorNodeTree")
            comp.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
            scene.compositing_node_group = comp
            source = comp.nodes.new("CompositorNodeRLayers")
            source.scene, source.layer = scene, view_layer.name
            group = comp.nodes.new("CompositorNodeGroup")
            group.node_tree = tree
            for name, value in DEPTH_SETTINGS[key].items():
                group.inputs[name].default_value = value
            comp.links.new(source.outputs["Image"], group.inputs["Image"])
            comp.links.new(group.outputs["Image"], comp.nodes.new("NodeGroupOutput").inputs["Image"])
            _store_preview(scene, tree, key, Path(temp), export)
            scene.compositing_node_group = None
            bpy.data.node_groups.remove(comp)
            depth.scene = None


def add_previews(built, export: Path | None = None):
    """Give every (spec, tree) of the library a thumbnail of its effect."""
    unknown = set(SETTINGS) - {spec["key"] for spec, _tree in built}
    if unknown:
        raise KeyError(f"Preview settings for unknown effects: {sorted(unknown)}")
    if export is not None:
        export.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fbp_previews_") as temp:
        folder = Path(temp)
        full, ball, wall = _render_subject(folder)
        textured = _textured(full)
        scene = _scene("FBP Preview Effects")
        scene.cycles.samples = 1
        scene.frame_set(1)
        # Nothing to trace: the picture comes from the image node.
        scene.render.film_transparent = True
        for spec, tree in built:
            key = spec["key"]
            comp = bpy.data.node_groups.new("FBP Preview", "CompositorNodeTree")
            comp.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
            scene.compositing_node_group = comp
            source = comp.nodes.new("CompositorNodeImage")
            source.image = ball if key in CUTOUT else textured if key in TEXTURED else full
            group = comp.nodes.new("CompositorNodeGroup")
            group.node_tree = tree
            for name, value in SETTINGS.get(key, {}).items():
                group.inputs[name].default_value = value
            comp.links.new(source.outputs["Image"], group.inputs["Image"])
            result = group.outputs["Image"]
            if CUTOUT.get(key):
                back = comp.nodes.new("CompositorNodeImage")
                back.image = wall
                over = comp.nodes.new("CompositorNodeAlphaOver")
                comp.links.new(back.outputs["Image"], over.inputs["Background"])
                comp.links.new(result, over.inputs["Foreground"])
                result = over.outputs[0]
            comp.links.new(result, comp.nodes.new("NodeGroupOutput").inputs["Image"])

            _store_preview(scene, tree, key, folder, export)
            scene.compositing_node_group = None
            bpy.data.node_groups.remove(comp)
