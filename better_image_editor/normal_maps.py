"""Normal Map panel: generated maps that follow their source, map tools and
the normal paint direction.

- **Generated maps** (Normal, Ambient Occlusion, Curvature, Roughness) are
  Non-Color images that remember their source image and settings
  (``Image.bie_map``). Changing a setting draws the map again; with **Live**
  on, the map is drawn again whenever its source changes, also while a stroke
  goes on (painting a grey height and watching the normal map follow it).
- **PBR Set** makes the four maps from one image and a material with them
  wired to a Principled BSDF.
- **Tools** work on normal maps already there: Flip Green (OpenGL and
  DirectX), Normalize and Blend Normal Map (Reoriented Normal Mapping).
- **Paint Direction** sets the brush color to the normal of a direction, to
  paint normals by hand.

Ideas from Materialize (map set from one photo), Laigter (live maps from a
sprite), Krita's tangent normal brush and Image Editor Plus, written again for
this add-on.
"""

from __future__ import annotations

import math
import time
import zlib

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup

from . import editing, image_filters, raster
from ._shared.errors import DATA_ERRORS
from ._shared.lazy_numpy import np
from ._shared.log import warn_once
from ._shared.registration import (
    append_handler_once, register_classes, remove_handlers_by_name, unregister_classes,
    unregister_type_properties,
)
from ._shared.tasks import cancel, schedule

MAP_KINDS = (
    ("NONE", "None", "Not a generated map"),
    ("NORMAL", "Normal", "Tangent space normals from the height"),
    ("AO", "Ambient Occlusion", "Dark in the hollows of the height"),
    ("CURVATURE", "Curvature", "White on ridges and edges, black in grooves, gray on flat areas"),
    ("ROUGHNESS", "Roughness", "Rough where the image is dark, smooth where it is bright"),
)
SUFFIXES = {"NORMAL": "_normal", "AO": "_ao", "CURVATURE": "_curvature", "ROUGHNESS": "_roughness"}
# Settings each kind uses, shown in the panel in this order.
KIND_SETTINGS = {
    "NORMAL": ("height_from", "strength", "smooth", "invert", "method", "convention", "tileable"),
    "AO": ("height_from", "strength", "radius", "smooth", "invert", "tileable"),
    "CURVATURE": ("height_from", "strength", "radius", "smooth", "invert", "tileable"),
    "ROUGHNESS": ("height_from", "strength", "level", "smooth", "invert"),
}
KIND_DEFAULTS = {
    "NORMAL": {"strength": 2.0},
    "AO": {"strength": 4.0, "radius": 16.0},
    "CURVATURE": {"strength": 4.0, "radius": 3.0},
    "ROUGHNESS": {"strength": 1.0, "level": 0.6},
}
WATCH_MIN, WATCH_MAX = 0.2, 2.0
PANEL_CATEGORY = "Layers"
_STATE = {"building": False, "interval": WATCH_MIN}
# Map image name -> checksum of the source pixels it was drawn from.
_DRAWN = {}


# -- generators ---------------------------------------------------------------------------


def blur(values, radius, wrap=False):
    """Gaussian-like blur of a 2D array; ``wrap`` reads across the edges."""
    if radius <= 0.0:
        return np.asarray(values, dtype=np.float32)
    values = np.asarray(values, dtype=np.float32)
    if not wrap:
        return image_filters.gaussian_blur(values[..., None], radius)[..., 0]
    pad = min(int(math.ceil(radius * 3.0)) + 2, max(values.shape))
    padded = np.pad(values, pad, mode="wrap")
    result = image_filters.gaussian_blur(padded[..., None], radius)[..., 0]
    return result[pad:pad + values.shape[0], pad:pad + values.shape[1]]


def ambient_occlusion(height, strength=4.0, radius=16.0, wrap=False):
    """1 where open, darker where the surface sits below its surroundings
    (three scales, like a cavity map)."""
    height = np.asarray(height, dtype=np.float32)
    occlusion = np.zeros_like(height)
    for scale in (0.25, 0.5, 1.0):
        occlusion += np.maximum(blur(height, max(0.5, radius * scale), wrap) - height, 0.0)
    return np.clip(1.0 - occlusion * np.float32(strength / 3.0 * 4.0), 0.0, 1.0).astype(np.float32)


def curvature(height, strength=4.0, radius=3.0, wrap=False):
    """0.5 on flat areas and slopes, brighter on ridges, darker in grooves."""
    height = np.asarray(height, dtype=np.float32)
    detail = height - blur(height, max(0.5, radius), wrap)
    return np.clip(0.5 + detail * np.float32(strength * 2.0), 0.0, 1.0).astype(np.float32)


def roughness(value, strength=1.0, level=0.6):
    """Roughness ``level`` at mid gray, rougher where darker."""
    value = np.asarray(value, dtype=np.float32)
    return np.clip(level + (0.5 - value) * np.float32(strength), 0.0, 1.0).astype(np.float32)


def generate(settings, source_pixels, source_image):
    """The map ``settings`` describe, from the raw pixels of its source, as
    values to store (height, width, 4), alpha 1."""
    display = image_filters._to_display(source_image, source_pixels)
    value = image_filters.height_from_pixels(display, settings.height_from)
    if settings.invert:
        value = 1.0 - value
    kind = settings.kind
    wrap = bool(settings.tileable) and kind != "ROUGHNESS"
    if settings.smooth > 0.0:
        value = blur(value, settings.smooth, wrap)
    result = np.ones(value.shape + (4,), dtype=np.float32)
    if kind == "NORMAL":
        result[..., :3] = image_filters.normal_map(
            value, settings.strength, sobel=settings.method == "SOBEL", wrap=wrap,
            directx=settings.convention == "DIRECTX",
        )
        return result
    if kind == "AO":
        gray = ambient_occlusion(value, settings.strength, settings.radius, wrap)
    elif kind == "CURVATURE":
        gray = curvature(value, settings.strength, settings.radius, wrap)
    else:
        gray = roughness(value, settings.strength, settings.level)
    result[..., :3] = gray[..., None]
    return result


# -- normal map tools ---------------------------------------------------------------------


def decode(pixels):
    """Unit vectors (h, w, 3) from normal map colors."""
    vectors = np.asarray(pixels[..., :3], dtype=np.float32) * 2.0 - 1.0
    length = np.linalg.norm(vectors, axis=-1, keepdims=True)
    flat = np.array((0.0, 0.0, 1.0), dtype=np.float32)
    return np.where(length > 1.0e-6, vectors / np.where(length > 1.0e-6, length, 1.0), flat).astype(np.float32)


def encode(vectors):
    return np.clip(np.asarray(vectors, dtype=np.float32) * 0.5 + 0.5, 0.0, 1.0)


def normalize(pixels):
    """Unit length normals pointing out of the surface (blue at least 0.5)."""
    vectors = decode(pixels)
    vectors[..., 2] = np.maximum(vectors[..., 2], 0.0)
    return encode(decode(encode(vectors)))


def blend_normals(base, detail, strength=1.0):
    """Reoriented Normal Mapping: the bumps of ``detail`` follow the slopes of
    ``base`` (both normal map colors); ``strength`` 0 keeps ``base``."""
    t = decode(base) + np.array((0.0, 0.0, 1.0), dtype=np.float32)
    flat = np.zeros_like(t)
    flat[..., 2] = 1.0
    detail_vectors = decode(detail)
    detail_vectors = flat * (1.0 - strength) + detail_vectors * strength
    u = detail_vectors * np.array((-1.0, -1.0, 1.0), dtype=np.float32)
    result = t * np.sum(t * u, axis=-1, keepdims=True) / np.maximum(t[..., 2:3], 1.0e-6) - u
    return encode(decode(encode(result)))


def direction_color(angle, tilt):
    """The normal map color of a surface tilted by ``tilt`` towards ``angle``
    (0: right, counterclockwise, radians), OpenGL green."""
    sin_tilt = math.sin(tilt)
    vector = (math.cos(angle) * sin_tilt, math.sin(angle) * sin_tilt, math.cos(tilt))
    return tuple(max(0.0, min(1.0, c * 0.5 + 0.5)) for c in vector)


# -- generated maps -----------------------------------------------------------------------


def _on_setting_changed(self, _context):
    if _STATE["building"]:
        return
    image = self.id_data
    if self.kind != "NONE" and self.source is not None:
        _DRAWN.pop(image.name, None)
        try:
            refresh(image)
        except (*DATA_ERRORS, MemoryError, ValueError) as exc:
            warn_once("normal_maps.refresh", "Could not draw the map again", exc)


def _on_live_changed(self, context):
    _on_setting_changed(self, context)
    if self.live:
        _wake()


class BIE_MapSettings(PropertyGroup):
    kind: EnumProperty(name="Map", items=MAP_KINDS, default="NONE")
    source: PointerProperty(
        name="Source", type=bpy.types.Image, description="The image this map is drawn from", update=_on_setting_changed,
    )
    live: BoolProperty(
        name="Live", description="Draw the map again whenever its source changes, also while you paint it",
        default=True, update=_on_live_changed,
    )
    height_from: EnumProperty(name="Height From", items=image_filters.NORMAL_SOURCES, default="LUMINANCE", update=_on_setting_changed)
    strength: FloatProperty(name="Strength", default=2.0, min=0.0, soft_max=20.0, max=200.0, update=_on_setting_changed)
    radius: FloatProperty(
        name="Radius", description="Size of the hollows or edges it looks for, in pixels",
        default=16.0, min=0.5, soft_max=64.0, max=512.0, update=_on_setting_changed,
    )
    smooth: FloatProperty(
        name="Smooth", description="Blur the source first, in pixels: less noise, softer result",
        default=0.0, min=0.0, soft_max=16.0, max=128.0, update=_on_setting_changed,
    )
    level: FloatProperty(
        name="Level", description="Roughness of mid gray", default=0.6, min=0.0, max=1.0, subtype="FACTOR",
        update=_on_setting_changed,
    )
    invert: BoolProperty(name="Invert", description="Read dark as high (or as smooth for Roughness)", default=False, update=_on_setting_changed)
    method: EnumProperty(
        name="Method",
        items=(
            ("SOBEL", "Sobel", "Smoothed slopes from 3x3 pixels: cleaner on photos and painted textures"),
            ("SIMPLE", "Simple", "Slopes from the next pixels only: sharpest, for pixel art"),
        ),
        default="SOBEL", update=_on_setting_changed,
    )
    convention: EnumProperty(
        name="Format",
        items=(
            ("OPENGL", "OpenGL", "Green points up (Blender, Godot, Unity)"),
            ("DIRECTX", "DirectX", "Green points down (Unreal, Substance in DirectX mode)"),
        ),
        default="OPENGL", update=_on_setting_changed,
    )
    tileable: BoolProperty(
        name="Tileable", description="Read across the edges, so a seamless texture gives a seamless map",
        default=False, update=_on_setting_changed,
    )


def is_map(image):
    try:
        return image is not None and image.bie_map.kind != "NONE"
    except (AttributeError, ReferenceError):
        return False


def _redraw():
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        for area in window.screen.areas:
            if area.type in {"IMAGE_EDITOR", "VIEW_3D", "NODE_EDITOR"}:
                area.tag_redraw()


def refresh(image, raw=None):
    """Draw the map ``image`` again from its source (``raw``: its pixels, if read)."""
    settings = image.bie_map
    source = settings.source
    if settings.kind == "NONE" or source is None:
        return False
    width, height = (int(v) for v in source.size)
    if width <= 0 or height <= 0:
        return False
    if raw is None:
        raw = editing.read_pixels(source)
    if tuple(image.size) != (width, height):
        image.scale(width, height)
    editing.write_pixels(image, generate(settings, raw, source))
    image.update()
    _DRAWN[image.name] = zlib.crc32(np.ascontiguousarray(raw))
    _redraw()
    return True


def _unique_name(name):
    if name not in bpy.data.images:
        return name
    index = 1
    while f"{name}.{index:03d}" in bpy.data.images:
        index += 1
    return f"{name}.{index:03d}"


def map_name(source, kind):
    stem, dot, extension = source.name.rpartition(".")
    if not dot or extension.lower() not in image_filters.IMAGE_EXTENSIONS:
        stem = source.name
    return _unique_name(stem + SUFFIXES[kind])


def create_map(source, kind, live=True, **settings):
    """A new packed Non-Color image with the ``kind`` map of ``source``."""
    width, height = (int(v) for v in source.size)
    image = bpy.data.images.new(map_name(source, kind), width, height, alpha=False, float_buffer=False)
    image.colorspace_settings.is_data = True
    values = dict(KIND_DEFAULTS.get(kind, {}))
    values.update(settings)
    _STATE["building"] = True
    try:
        image.bie_map.kind = kind
        image.bie_map.source = source
        for name, value in values.items():
            setattr(image.bie_map, name, value)
        image.bie_map.live = live
    finally:
        _STATE["building"] = False
    refresh(image)
    try:
        image.pack()  # kept in the .blend without a file on disk
    except RuntimeError as exc:
        warn_once("normal_maps.pack", "Could not keep the map in the file", exc)
    if live:
        _wake()
    return image


def _shown_sources():
    """Images shown in an Image Editor, with the documents they belong to."""
    shown = set()
    try:
        from . import layers
    except ImportError:
        layers = None
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        for area in window.screen.areas:
            if area.type != "IMAGE_EDITOR":
                continue
            image = getattr(area.spaces.active, "image", None)
            if image is None:
                continue
            shown.add(image.name)
            if layers is not None:
                document = layers.document_for(image)
                if document is not None:
                    shown.add(document.name)
    return shown


def follow_sources(force=False):
    """Draw again the live maps whose source changed. Returns the seconds spent."""
    started = time.perf_counter()
    shown = None
    cache = {}
    for image in tuple(bpy.data.images):
        if not is_map(image):
            continue
        settings = image.bie_map
        source = settings.source
        if not settings.live or source is None:
            continue
        if not force:
            if shown is None:
                shown = _shown_sources()
            # Only a source in an editor is being painted; others change
            # through Undo or a script, and are checked once they are shown.
            if source.name not in shown and image.name in _DRAWN:
                continue
        try:
            raw = cache.get(source.name)
            if raw is None:
                raw = cache[source.name] = editing.read_pixels(source)
            if zlib.crc32(raw) != _DRAWN.get(image.name):
                refresh(image, raw)
        except (*DATA_ERRORS, MemoryError, ValueError) as exc:
            warn_once("normal_maps.follow." + image.name, "Could not follow the source of a map", exc)
    return time.perf_counter() - started


def _has_live_maps():
    return any(is_map(image) and image.bie_map.live and image.bie_map.source is not None for image in bpy.data.images)


def _watch():
    if not _has_live_maps():
        return 1.0
    spent = follow_sources()
    # Big images cost more to read and draw: look less often, never more than
    # about a quarter of the time.
    _STATE["interval"] = min(WATCH_MAX, max(WATCH_MIN, spent * 4.0))
    return _STATE["interval"]


def _wake():
    if not bpy.app.background:
        schedule("normal_maps.watch", _watch, first_interval=0.05, persistent=True)


def _on_pixels_changed(_image):
    _wake()


@persistent
def bie_normal_maps_load_post(*_args):
    _DRAWN.clear()
    _wake()


@persistent
def bie_normal_maps_save_pre(*_args):
    for image in bpy.data.images:
        if not is_map(image):
            continue
        try:
            if image.packed_file is None or image.is_dirty:
                image.pack()
        except DATA_ERRORS as exc:
            warn_once("normal_maps.pack." + image.name, "Could not keep a map in the file", exc)


@persistent
def bie_normal_maps_undo(*_args):
    _wake()


# -- operators ----------------------------------------------------------------------------


def _space_image(context):
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", "") != "IMAGE_EDITOR":
        return None
    return getattr(space, "image", None)


def source_image(context):
    """The image to make maps from: the shown image, or its document's
    composite when the editor shows a layer."""
    image = _space_image(context)
    if image is None or image.source not in image_filters.EDITABLE_SOURCES:
        return None
    try:
        from . import layers

        document = layers.document_for(image)
        if document is not None:
            image = document
    except ImportError:
        pass
    try:
        width, height = image.size
    except DATA_ERRORS:
        return None
    return image if width > 0 and height > 0 else None


class BIE_OT_NormalMapRefresh(Operator):
    """Draw the map again from its source now"""

    bl_idname = "bie.normal_map_refresh"
    bl_label = "Update Map"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        image = _space_image(context)
        return is_map(image) and image.bie_map.source is not None

    def execute(self, context):
        refresh(_space_image(context))
        return {"FINISHED"}


class BIE_OT_NormalMapPBRSet(Operator):
    """Make Normal, Ambient Occlusion, Curvature and Roughness maps from the image, and a material that uses them"""

    bl_idname = "bie.normal_map_pbr_set"
    bl_label = "PBR Set"
    bl_options = {"REGISTER", "UNDO"}

    height_from: EnumProperty(name="Height From", items=image_filters.NORMAL_SOURCES, default="LUMINANCE")
    invert: BoolProperty(name="Invert Height", description="Black is high and white is low", default=False)
    normal_strength: FloatProperty(name="Normal Strength", default=2.0, min=0.0, soft_max=20.0, max=200.0)
    smooth: FloatProperty(name="Smooth", description="Blur the height first, in pixels", default=1.0, min=0.0, soft_max=16.0, max=128.0)
    tileable: BoolProperty(name="Tileable", description="Read across the edges, for seamless textures", default=False)
    live: BoolProperty(name="Live", description="The maps follow the image when you paint it", default=False)
    material: BoolProperty(name="Material", description="Make a material with the image and the maps wired to a Principled BSDF", default=True)
    assign: BoolProperty(name="Assign to Active Object", description="Put the material on the active mesh object", default=False)

    @classmethod
    def poll(cls, context):
        return source_image(context) is not None

    def invoke(self, context, _event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        for name in ("height_from", "invert", "normal_strength", "smooth", "tileable", "live", "material"):
            layout.prop(self, name)
        row = layout.row()
        row.enabled = self.material
        row.prop(self, "assign")

    def execute(self, context):
        source = source_image(context)
        common = {"height_from": self.height_from, "invert": self.invert, "smooth": self.smooth, "tileable": self.tileable}
        maps = {
            "NORMAL": create_map(source, "NORMAL", self.live, strength=self.normal_strength, **common),
            "AO": create_map(source, "AO", self.live, **common),
            "CURVATURE": create_map(source, "CURVATURE", self.live, **common),
            "ROUGHNESS": create_map(
                source, "ROUGHNESS", self.live, height_from=self.height_from, smooth=self.smooth,
            ),
        }
        if self.material:
            material = pbr_material(source, maps)
            obj = context.active_object if self.assign else None
            if obj is not None and obj.type == "MESH":
                if obj.data.materials:
                    obj.active_material = material
                else:
                    obj.data.materials.append(material)
            self.report({"INFO"}, f"PBR set: {material.name}")
        context.space_data.image = maps["NORMAL"]
        return {"FINISHED"}


def _socket(sockets, *names):
    for name in names:
        socket = sockets.get(name)
        if socket is not None:
            return socket
    return None


def pbr_material(source, maps):
    """A material with ``source`` as color (times the AO), and the roughness
    and normal maps; the curvature map is there to mix wear and dirt."""
    stem = maps["NORMAL"].name
    stem = stem[: -len(SUFFIXES["NORMAL"])] if stem.endswith(SUFFIXES["NORMAL"]) else source.name
    material = bpy.data.materials.new(stem + "_PBR")
    material.use_nodes = True
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None) or nodes.new("ShaderNodeBsdfPrincipled")

    def texture(image, label, y):
        node = nodes.new("ShaderNodeTexImage")
        node.image = image
        node.label = label
        node.location = (-700.0, y)
        return node

    color = texture(source, "Color", 300.0)
    ao = texture(maps["AO"], "Ambient Occlusion", 20.0)
    rough = texture(maps["ROUGHNESS"], "Roughness", -260.0)
    normal = texture(maps["NORMAL"], "Normal", -540.0)
    curve = texture(maps["CURVATURE"], "Curvature (mix wear and dirt)", -820.0)
    curve.hide = True
    multiply = nodes.new("ShaderNodeMix")
    multiply.data_type = "RGBA"
    multiply.blend_type = "MULTIPLY"
    multiply.label = "Color x AO"
    multiply.location = (-350.0, 200.0)
    _socket(multiply.inputs, "Factor_Float", "Factor").default_value = 1.0
    links.new(color.outputs["Color"], multiply.inputs["A_Color"] if "A_Color" in multiply.inputs else multiply.inputs[6])
    links.new(ao.outputs["Color"], multiply.inputs["B_Color"] if "B_Color" in multiply.inputs else multiply.inputs[7])
    result = multiply.outputs["Result_Color"] if "Result_Color" in multiply.outputs else multiply.outputs[2]
    links.new(result, bsdf.inputs["Base Color"])
    links.new(rough.outputs["Color"], bsdf.inputs["Roughness"])
    normal_node = nodes.new("ShaderNodeNormalMap")
    normal_node.location = (-350.0, -480.0)
    links.new(normal.outputs["Color"], normal_node.inputs["Color"])
    links.new(normal_node.outputs["Normal"], bsdf.inputs["Normal"])
    return material


class _NormalPixelOperator:
    """Change the normal map the editor paints, as data (no color conversion),
    inside the selection, as one Ctrl+Z."""

    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return image_filters.target_image(context) is not None

    def apply(self, raw):
        return raw

    def execute(self, context):
        image = image_filters.target_image(context)
        space = context.space_data
        if space.image != image:
            space.image = image
        edit = editing.PixelEdit(context, image)
        if not edit.begin():
            self.report({"WARNING"}, "Could not store the image for Undo")
            return {"CANCELLED"}
        before = np.array(edit.pixels, dtype=np.float32, copy=True)
        after = np.array(before, copy=True)
        rgb = self.apply(before)
        if rgb is None:
            return {"CANCELLED"}
        after[..., :3] = rgb
        mask = image_filters._selection_mask(None, image)
        if mask is not None:
            weight = mask[..., None]
            after[..., :3] = before[..., :3] * (1.0 - weight) + after[..., :3] * weight
        edit.pixels = after
        edit.commit()
        image.update()
        return {"FINISHED"}


class BIE_OT_NormalMapFlipGreen(_NormalPixelOperator, Operator):
    """Turn an OpenGL normal map into a DirectX one, and back (inverts green)"""

    bl_idname = "bie.normal_map_flip_green"
    bl_label = "Flip Green (OpenGL / DirectX)"

    def apply(self, raw):
        rgb = np.array(raw[..., :3], copy=True)
        rgb[..., 1] = 1.0 - rgb[..., 1]
        return rgb


class BIE_OT_NormalMapNormalize(_NormalPixelOperator, Operator):
    """Make every normal one unit long and pointing out, after painting, blurring or scaling a normal map"""

    bl_idname = "bie.normal_map_normalize"
    bl_label = "Normalize"

    def apply(self, raw):
        return normalize(raw)


class BIE_OT_NormalMapBlend(_NormalPixelOperator, Operator):
    """Add the bumps of another normal map on top of this one (Reoriented Normal Mapping)"""

    bl_idname = "bie.normal_map_blend"
    bl_label = "Blend Normal Map"

    detail: StringProperty(name="Detail", description="The normal map to add on top")
    strength: FloatProperty(name="Strength", default=1.0, min=0.0, max=1.0, subtype="FACTOR")

    def invoke(self, context, _event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop_search(self, "detail", bpy.data, "images")
        layout.prop(self, "strength")

    def apply(self, raw):
        detail = bpy.data.images.get(self.detail)
        if detail is None:
            self.report({"WARNING"}, "Pick the normal map to add")
            return None
        detail_pixels = editing.read_pixels(detail)
        height, width = raw.shape[:2]
        if detail_pixels.shape[:2] != (height, width):
            # Tile the detail over the image, pixel for pixel.
            rows = np.arange(height) % detail_pixels.shape[0]
            columns = np.arange(width) % detail_pixels.shape[1]
            detail_pixels = detail_pixels[rows][:, columns]
        return blend_normals(raw, detail_pixels, self.strength)


def _brush_target_encoding(context):
    image = image_filters.target_image(context) if context is not None else None
    return editing.encoding(image) if image is not None else "DATA"


def set_brush_direction(context):
    """Paint with the normal of the Paint Direction settings."""
    wm = context.window_manager
    color = direction_color(wm.bie_normal_angle, wm.bie_normal_tilt)
    if _brush_target_encoding(context) == "SRGB":
        # Blender turns brush colors (scene linear) into sRGB on such images.
        color = tuple(float(c) for c in raster.srgb_to_linear_array(np.asarray(color, dtype=np.float32)))
    owner = editing.color_owner(context)
    if owner is not None:
        owner.color = color[:3]


def _on_direction_changed(_self, context):
    try:
        set_brush_direction(context)
    except (*DATA_ERRORS, AttributeError) as exc:
        warn_once("normal_maps.brush", "Could not set the brush color", exc)


class BIE_OT_NormalMapBrushDirection(Operator):
    """Set the brush color to the normal of the Paint Direction"""

    bl_idname = "bie.normal_map_brush_direction"
    bl_label = "Paint This Direction"
    bl_options = {"REGISTER"}

    flat: BoolProperty(name="Flat", description="Paint flat normals (0.5, 0.5, 1)", default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return getattr(context, "tool_settings", None) is not None

    def execute(self, context):
        if self.flat:
            context.window_manager.bie_normal_tilt = 0.0
        set_brush_direction(context)
        return {"FINISHED"}


# -- panel --------------------------------------------------------------------------------


class BIE_PT_normal_map(Panel):
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = PANEL_CATEGORY
    bl_label = "Normal Map"
    bl_order = 2

    @classmethod
    def poll(cls, context):
        return getattr(context.space_data, "type", "") == "IMAGE_EDITOR" and _space_image(context) is not None

    def draw_header(self, _context):
        self.layout.label(icon="NORMALS_FACE")

    def draw(self, context):
        layout = self.layout
        image = _space_image(context)
        if is_map(image):
            settings = image.bie_map
            box = layout.box()
            row = box.row()
            row.label(text=settings.bl_rna.properties["kind"].enum_items[settings.kind].name, icon="IMAGE_DATA")
            row.prop(settings, "live", toggle=True, icon="REC" if settings.live else "PAUSE")
            box.prop(settings, "source")
            col = box.column()
            col.use_property_split = True
            col.use_property_decorate = False
            for name in KIND_SETTINGS.get(settings.kind, ()):
                if name == "convention":
                    col.row().prop(settings, name, expand=True)
                else:
                    col.prop(settings, name)
            box.operator(BIE_OT_NormalMapRefresh.bl_idname, icon="FILE_REFRESH")
        col = layout.column(align=True)
        col.operator_context = "INVOKE_DEFAULT"
        col.operator(image_filters.BIE_OT_ImageFilterNormalMap.bl_idname, text="Generate Normal Map", icon="NORMALS_FACE")
        col.operator(BIE_OT_NormalMapPBRSet.bl_idname, text="PBR Set", icon="MATERIAL")


class BIE_PT_normal_map_tools(Panel):
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = PANEL_CATEGORY
    bl_label = "Tools"
    bl_parent_id = "BIE_PT_normal_map"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, _context):
        col = self.layout.column(align=True)
        col.operator_context = "INVOKE_DEFAULT"
        col.operator(BIE_OT_NormalMapFlipGreen.bl_idname, icon="ARROW_LEFTRIGHT")
        col.operator(BIE_OT_NormalMapNormalize.bl_idname, icon="NORMALIZE_FCURVES")
        col.operator(BIE_OT_NormalMapBlend.bl_idname, icon="SELECT_EXTEND")


class BIE_PT_normal_map_brush(Panel):
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = PANEL_CATEGORY
    bl_label = "Paint Direction"
    bl_parent_id = "BIE_PT_normal_map"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        col = layout.column()
        col.use_property_split = True
        col.use_property_decorate = False
        col.prop(wm, "bie_normal_angle")
        col.prop(wm, "bie_normal_tilt")
        row = layout.row(align=True)
        owner = editing.color_owner(context)
        if owner is not None:
            row.prop(owner, "color", text="")
        row.operator(BIE_OT_NormalMapBrushDirection.bl_idname, text="Set", icon="BRUSH_DATA")
        row.operator(BIE_OT_NormalMapBrushDirection.bl_idname, text="Flat").flat = True


classes = (
    BIE_MapSettings,
    BIE_OT_NormalMapRefresh,
    BIE_OT_NormalMapPBRSet,
    BIE_OT_NormalMapFlipGreen,
    BIE_OT_NormalMapNormalize,
    BIE_OT_NormalMapBlend,
    BIE_OT_NormalMapBrushDirection,
    BIE_PT_normal_map,
    BIE_PT_normal_map_tools,
    BIE_PT_normal_map_brush,
)
_PROPERTIES = ("bie_map",)
_WM_PROPERTIES = ("bie_normal_angle", "bie_normal_tilt")
_HANDLERS = (
    ("load_post", "bie_normal_maps_load_post"),
    ("save_pre", "bie_normal_maps_save_pre"),
    ("undo_post", "bie_normal_maps_undo"),
    ("redo_post", "bie_normal_maps_undo"),
)


def register():
    register_classes(classes)
    bpy.types.Image.bie_map = PointerProperty(type=BIE_MapSettings)
    bpy.types.WindowManager.bie_normal_angle = FloatProperty(
        name="Direction", description="Where the surface faces: 0 right, 90 up", subtype="ANGLE",
        default=math.radians(90.0), update=_on_direction_changed,
    )
    bpy.types.WindowManager.bie_normal_tilt = FloatProperty(
        name="Tilt", description="How much the surface leans: 0 flat, 90 sideways", subtype="ANGLE",
        default=math.radians(45.0), min=0.0, max=math.radians(90.0), update=_on_direction_changed,
    )
    editing.add_pixels_listener(_on_pixels_changed)
    for name, callback in _HANDLERS:
        append_handler_once(getattr(bpy.app.handlers, name), globals()[callback])
    _wake()


def unregister():
    cancel("normal_maps.watch")
    for name, callback in _HANDLERS:
        remove_handlers_by_name(getattr(bpy.app.handlers, name), callback)
    editing.remove_pixels_listener(_on_pixels_changed)
    _DRAWN.clear()
    unregister_type_properties(bpy.types.WindowManager, _WM_PROPERTIES)
    unregister_type_properties(bpy.types.Image, _PROPERTIES)
    unregister_classes(classes)
