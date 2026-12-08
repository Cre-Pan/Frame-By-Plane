"""Filters and color adjustments for the Image Editor, and Transform Layer.

Filters: Blur, Sharpen, Add Noise, Pixelate, Make Seamless and Normal Map
(a normal map from the image used as a height map). Adjustments:
Brightness/Contrast, Hue/Saturation/Value, Levels, Color Curves (Blender's
curve editor) and Invert. They change the
image the editor paints (with layers: the active layer, or its mask), only
inside the pixel selection when there is one, and each is one Ctrl+Z (see
``editing.PixelEdit``). They work in the display encoding with straight
colors, blurring premultiplied colors so transparent edges do not darken.

Transform Layer selects the layer's pixels and picks Select Box, whose gizmo
moves, scales and rotates them.

Ideas from Image Editor Plus (filters, Make Seamless, Normal Map, layer
transform) and Image Editor Master (color adjustments), written again for
this add-on.
"""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from bpy.types import Menu, Operator

from . import editing, raster
from ._shared.errors import DATA_ERRORS
from ._shared.lazy_numpy import np
from ._shared.log import warn_once
from ._shared.registration import register_classes, unregister_classes

EDITABLE_SOURCES = frozenset({"FILE", "GENERATED", "SEQUENCE"})


# -- the image to change -------------------------------------------------------------


def target_image(context):
    """The image the filters change: the editor's image, or for an image with
    layers the active layer (or its mask)."""
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", "") != "IMAGE_EDITOR":
        return None
    image = getattr(space, "image", None)
    if image is None or image.source not in EDITABLE_SOURCES:
        return None
    try:
        from . import layers

        document = layers.document_for(image)
        if document is not None:
            layer = layers.active_layer(document)
            if layers.is_locked(document, layer) or layers.text_protected(document, layer):
                return None  # a locked layer, or a text layer
        if layers.has_layers(image):
            image = layers.painted_image(image)
    except ImportError:
        pass
    if image is None:
        return None  # a layer group: nothing to paint
    try:
        width, height = image.size
    except DATA_ERRORS:
        return None
    return image if width > 0 and height > 0 else None


def _selection_mask(context, image):
    try:
        from . import selection
    except ImportError:
        return None
    state = selection.selection(context, image)
    return selection.selection_mask(state) if state is not None else None


def _to_display(image, pixels):
    """Straight colors in the display encoding.

    While a dialog previews, its pixels before the filter are the same at
    every change of a setting: they are converted once (read only)."""
    cached = _PREVIEW.get("display")
    if cached is not None and pixels is _PREVIEW.get("raw") and _PREVIEW.get("image") == image.name:
        return cached
    result = np.array(pixels, dtype=np.float32, copy=True)
    if editing.premultiplied(image):
        raster.unpremultiply(result)
    if editing.encoding(image) == "LINEAR":
        result[..., :3] = raster.linear_to_srgb_array(result[..., :3])
    if pixels is _PREVIEW.get("raw") and _PREVIEW.get("image") == image.name:
        result.setflags(write=False)
        _PREVIEW["display"] = result
    return result


def _from_display(image, pixels):
    result = np.array(pixels, dtype=np.float32, copy=True)
    if editing.encoding(image) == "LINEAR":
        result[..., :3] = raster.srgb_to_linear_array(result[..., :3])
    if editing.premultiplied(image):
        result[..., :3] *= result[..., 3:4]
    return result


# The filter dialog open now, with the pixels it started from: the image shows
# the result while its settings change, and gets them back on Cancel.
_PREVIEW = {}
PREVIEW_INTERVAL = 0.12


def _signature(operator):
    # Only the filter's own settings: the Operator's ``bl_*`` attributes are
    # RNA properties too, and reading ``bl_cursor_pending`` logs a warning on
    # every preview tick.
    settings = operator.properties
    values = []
    for prop in settings.bl_rna.properties:
        if prop.identifier == "rna_type":
            continue
        value = getattr(settings, prop.identifier)
        try:
            value = tuple(value)
        except TypeError:
            pass
        values.append(value)
    extra = getattr(operator, "preview_signature", None)
    if extra is not None:
        values.append(extra())
    return tuple(values)


def _write_preview(image, raw):
    editing.write_pixels(image, raw)
    image.update()
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        for area in window.screen.areas:
            if area.type in {"IMAGE_EDITOR", "VIEW_3D"}:
                area.tag_redraw()


def end_preview(restore):
    """Close the preview; ``restore`` puts the pixels back as they were."""
    state = dict(_PREVIEW)
    _PREVIEW.clear()
    image = bpy.data.images.get(state.get("image", ""))
    if restore and image is not None and state.get("raw") is not None:
        try:
            if tuple(image.size) == state["size"]:
                _write_preview(image, state["raw"])
                editing.pixels_changed(image)
        except DATA_ERRORS:
            pass


def _preview_tick():
    operator = _PREVIEW.get("operator")
    if operator is None:
        return None
    try:
        signature = _signature(operator)
    except ReferenceError:
        end_preview(True)  # the dialog was cancelled
        return None
    if signature != _PREVIEW.get("signature"):
        _PREVIEW["signature"] = signature
        image = bpy.data.images.get(_PREVIEW["image"])
        if image is None or tuple(image.size) != _PREVIEW["size"]:
            end_preview(False)
            return None
        try:
            result = operator.result(image, _PREVIEW["raw"])
            _write_preview(image, result)
        except (*DATA_ERRORS, MemoryError, ValueError) as exc:
            warn_once("image_filters.preview", "Could not preview the filter", exc)
    return PREVIEW_INTERVAL


class _PixelOperator:
    """Run ``self.process(pixels)`` on straight display colors of the target.

    The dialog previews the result in the image while its settings change."""

    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return target_image(context) is not None

    def invoke(self, context, _event):
        image = target_image(context)
        space = context.space_data
        if space.image != image:
            space.image = image
        end_preview(True)
        _PREVIEW.update(
            operator=self, image=image.name, size=tuple(image.size),
            raw=np.array(editing.read_pixels(image), copy=True), signature=None,
        )
        # One preview timer: it ends by itself when the dialog closes, so one
        # left from a dialog closed a moment ago serves this dialog too.
        if not bpy.app.timers.is_registered(_preview_tick):
            bpy.app.timers.register(_preview_tick, first_interval=0.05)
        return context.window_manager.invoke_props_dialog(self)

    def cancel(self, _context):
        if _PREVIEW.get("operator") is self:
            end_preview(True)

    def result(self, image, raw):
        """The pixels ``raw`` of ``image`` after the filter, inside the selection."""
        before = _to_display(image, raw)
        after = self.process(np.array(before, copy=True))
        after[..., 3] = np.clip(after[..., 3], 0.0, 1.0)
        mask = _selection_mask(None, image)
        if mask is not None:
            weight = mask[..., None]
            after = before * (1.0 - weight) + after * weight
        return _from_display(image, after)

    def execute(self, context):
        image = target_image(context)
        if _PREVIEW.get("image") == getattr(image, "name", None):
            end_preview(True)  # Undo goes back to the pixels before the preview
        else:
            end_preview(False)
        space = context.space_data
        if space.image != image:
            # Undo steps are stored for the editor's image: show the layer.
            space.image = image
        edit = editing.PixelEdit(context, image)
        if not edit.begin():
            self.report({"WARNING"}, "Could not store the image for Undo")
            return {"CANCELLED"}
        edit.pixels = self.result(image, edit.pixels)
        edit.commit()
        image.update()
        return {"FINISHED"}

    def process(self, pixels):
        return pixels


# -- filters --------------------------------------------------------------------------


def _box_blur_axis(values, radius, axis):
    """Box blur of ``values`` along ``axis`` (edges clamped)."""
    if radius < 1:
        return values
    pad = [(0, 0)] * values.ndim
    pad[axis] = (radius + 1, radius)
    padded = np.pad(values, pad, mode="edge")
    total = raster.cumsum64(padded, axis)
    return (raster.window_sums(total, radius, axis) / (2 * radius + 1)).astype(np.float32)


def gaussian_blur(values, radius):
    """Three box blurs: close to a Gaussian of ``radius`` pixels."""
    if radius <= 0.0:
        return values
    # Box radius for three passes with a standard deviation of radius / 2.
    sigma = max(0.5, float(radius) / 2.0)
    box = max(1, int(round((np.sqrt(12.0 * sigma * sigma / 3.0 + 1.0) - 1.0) / 2.0)))
    result = values
    for _ in range(3):
        result = _box_blur_axis(result, box, 0)
        result = _box_blur_axis(result, box, 1)
    return result


def blur_straight(pixels, radius):
    premultiplied = np.array(pixels, dtype=np.float32, copy=True)
    premultiplied[..., :3] *= premultiplied[..., 3:4]
    return raster.unpremultiply(gaussian_blur(premultiplied, radius))


class BIE_OT_ImageFilterBlur(_PixelOperator, Operator):
    """Blur the image (or the selected pixels)"""

    bl_idname = "bie.image_filter_blur"
    bl_label = "Blur"

    radius: FloatProperty(name="Radius", description="Blur radius in pixels", default=4.0, min=0.0, soft_max=64.0, max=512.0)

    def process(self, pixels):
        return blur_straight(pixels, self.radius)


class BIE_OT_ImageFilterSharpen(_PixelOperator, Operator):
    """Sharpen the image (unsharp mask)"""

    bl_idname = "bie.image_filter_sharpen"
    bl_label = "Sharpen"

    amount: FloatProperty(name="Amount", default=0.8, min=0.0, soft_max=3.0, max=10.0)
    radius: FloatProperty(name="Radius", description="Size of the details to sharpen, in pixels", default=1.5, min=0.1, soft_max=16.0, max=128.0)

    def process(self, pixels):
        blurred = blur_straight(pixels, self.radius)
        pixels[..., :3] = np.clip(pixels[..., :3] + (pixels[..., :3] - blurred[..., :3]) * self.amount, 0.0, 1.0)
        return pixels


class BIE_OT_ImageFilterNoise(_PixelOperator, Operator):
    """Add noise to the colors"""

    bl_idname = "bie.image_filter_noise"
    bl_label = "Add Noise"

    amount: FloatProperty(name="Amount", default=0.1, min=0.0, max=1.0, subtype="FACTOR")
    monochrome: BoolProperty(name="Monochrome", description="The same noise on red, green and blue", default=True)
    seed: IntProperty(name="Seed", default=0, min=0)

    def process(self, pixels):
        generator = np.random.default_rng(self.seed)
        height, width = pixels.shape[:2]
        shape = (height, width, 1) if self.monochrome else (height, width, 3)
        noise = generator.uniform(-1.0, 1.0, size=shape).astype(np.float32) * np.float32(self.amount)
        pixels[..., :3] = np.clip(pixels[..., :3] + noise, 0.0, 1.0)
        return pixels


class BIE_OT_ImageFilterPixelate(_PixelOperator, Operator):
    """Turn the image into blocks of one color (mosaic)"""

    bl_idname = "bie.image_filter_pixelate"
    bl_label = "Pixelate"

    size: IntProperty(name="Block Size", description="Size of the blocks in pixels", default=8, min=2, soft_max=64, max=1024)

    def process(self, pixels):
        size = int(self.size)
        height, width = pixels.shape[:2]
        rows, columns = -(-height // size), -(-width // size)
        padded = np.pad(pixels, ((0, rows * size - height), (0, columns * size - width), (0, 0)), mode="edge")
        premultiplied = np.array(padded, copy=True)
        premultiplied[..., :3] *= premultiplied[..., 3:4]
        blocks = premultiplied.reshape(rows, size, columns, size, 4).mean(axis=(1, 3))
        alpha = blocks[..., 3:4]
        blocks[..., :3] = np.where(alpha > 1.0e-6, blocks[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
        result = np.repeat(np.repeat(blocks, size, axis=0), size, axis=1)
        return np.ascontiguousarray(result[:height, :width], dtype=np.float32)


class BIE_OT_ImageFilterSeamless(_PixelOperator, Operator):
    """Make the image tile without visible seams: its edges blend into a copy moved by half the image"""

    bl_idname = "bie.image_filter_seamless"
    bl_label = "Make Seamless"

    blend: FloatProperty(
        name="Blend", description="How far from the edges the blending reaches", default=0.25, min=0.02, max=0.5, subtype="FACTOR",
    )

    def process(self, pixels):
        height, width = pixels.shape[:2]
        moved = np.roll(pixels, (height // 2, width // 2), axis=(0, 1))
        ys = np.minimum(np.arange(height), height - 1 - np.arange(height)) / max(1.0, height * self.blend)
        xs = np.minimum(np.arange(width), width - 1 - np.arange(width)) / max(1.0, width * self.blend)
        inside = np.minimum(np.clip(ys, 0.0, 1.0)[:, None], np.clip(xs, 0.0, 1.0)[None, :])
        weight = (1.0 - inside * inside * (3.0 - 2.0 * inside)).astype(np.float32)[..., None]
        return pixels * (1.0 - weight) + moved * weight


# -- normal map -----------------------------------------------------------------------


NORMAL_SOURCES = (
    ("LUMINANCE", "Luminance", "Height from the brightness of the colors"),
    ("AVERAGE", "Average", "Height from the average of red, green and blue"),
    ("RED", "Red", "Height from the red channel"),
    ("GREEN", "Green", "Height from the green channel"),
    ("BLUE", "Blue", "Height from the blue channel"),
    ("ALPHA", "Alpha", "Height from the alpha channel"),
)
LUMINANCE_WEIGHTS = (0.2126, 0.7152, 0.0722)
IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "tga", "tif", "tiff", "exr", "webp", "bmp"})


def height_from_pixels(pixels, source):
    """A height map (height, width) from straight display colors."""
    if source == "AVERAGE":
        return pixels[..., :3].mean(axis=-1).astype(np.float32)
    if source in {"RED", "GREEN", "BLUE", "ALPHA"}:
        return np.array(pixels[..., ("RED", "GREEN", "BLUE", "ALPHA").index(source)], dtype=np.float32)
    weights = np.asarray(LUMINANCE_WEIGHTS, dtype=np.float32)
    return (pixels[..., :3] @ weights).astype(np.float32)


def normal_map(height, strength=2.0, sobel=True, wrap=False, directx=False):
    """Tangent space normals encoded as colors (rows bottom up, like Blender).

    Red points right, green up (OpenGL; DirectX flips green) and blue out of
    the surface: flat areas are (0.5, 0.5, 1.0). White is high, black low.
    ``wrap`` reads across the edges, for textures that tile.
    """
    padded = np.pad(np.asarray(height, dtype=np.float32), 1, mode="wrap" if wrap else "edge")
    rows, columns = height.shape

    def at(dy, dx):
        return padded[1 + dy:1 + dy + rows, 1 + dx:1 + dx + columns]
    if sobel:
        # Sobel: central differences smoothed across, less noisy on photos.
        dx = ((at(-1, 1) + 2.0 * at(0, 1) + at(1, 1)) - (at(-1, -1) + 2.0 * at(0, -1) + at(1, -1))) / 8.0
        dy = ((at(1, -1) + 2.0 * at(1, 0) + at(1, 1)) - (at(-1, -1) + 2.0 * at(-1, 0) + at(-1, 1))) / 8.0
    else:
        dx = (at(0, 1) - at(0, -1)) / 2.0
        dy = (at(1, 0) - at(-1, 0)) / 2.0
    # Strength 1 is a slope of 45 degrees for a step from black to white
    # across 4 pixels; most textures want 1-10.
    scale = np.float32(strength * 4.0)
    nx, ny = -dx * scale, -dy * scale
    nz = np.ones_like(nx)
    length = np.sqrt(nx * nx + ny * ny + 1.0)
    if directx:
        ny = -ny
    return (np.stack((nx, ny, nz), axis=-1) / length[..., None] * 0.5 + 0.5).astype(np.float32)


def _unique_image_name(name):
    if name not in bpy.data.images:
        return name
    index = 1
    while f"{name}.{index:03d}" in bpy.data.images:
        index += 1
    return f"{name}.{index:03d}"


class BIE_OT_ImageFilterNormalMap(_PixelOperator, Operator):
    """Generate a normal map from the image used as a height map (white high, black low)"""

    bl_idname = "bie.image_filter_normal_map"
    bl_label = "Normal Map"

    source: EnumProperty(name="Height From", items=NORMAL_SOURCES, default="LUMINANCE")
    strength: FloatProperty(
        name="Strength", description="How steep the bumps are", default=2.0, min=0.0, soft_max=20.0, max=200.0,
    )
    detail: FloatProperty(
        name="Smooth", description="Blur the height first, in pixels: less noise, softer bumps",
        default=0.0, min=0.0, soft_max=16.0, max=128.0,
    )
    invert: BoolProperty(name="Invert Height", description="Black is high and white is low", default=False)
    method: EnumProperty(
        name="Method",
        items=(
            ("SOBEL", "Sobel", "Smoothed slopes from 3x3 pixels: cleaner on photos and painted textures"),
            ("SIMPLE", "Simple", "Slopes from the next pixels only: sharpest, for pixel art"),
        ),
        default="SOBEL",
    )
    convention: EnumProperty(
        name="Format",
        items=(
            ("OPENGL", "OpenGL", "Green points up (Blender, Godot, Unity)"),
            ("DIRECTX", "DirectX", "Green points down (Unreal, Substance in DirectX mode)"),
        ),
        default="OPENGL",
    )
    tileable: BoolProperty(
        name="Tileable", description="Read across the edges, so a seamless texture gives a seamless normal map",
        default=False,
    )
    new_image: BoolProperty(
        name="New Image", description="Write the normal map into a new Non-Color image and keep this one",
        default=True,
    )

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "source")
        layout.prop(self, "strength")
        layout.prop(self, "detail")
        layout.prop(self, "invert")
        layout.prop(self, "method")
        layout.prop(self, "convention", expand=True)
        layout.prop(self, "tileable")
        layout.prop(self, "new_image")

    def normals(self, image, raw):
        """The normal map of ``raw`` as values to store, (height, width, 3)."""
        display = _to_display(image, raw)
        height = height_from_pixels(display, self.source)
        if self.invert:
            height = 1.0 - height
        if self.detail > 0.0:
            height = gaussian_blur(height[..., None], self.detail)[..., 0]
        return normal_map(
            height, self.strength, sobel=self.method == "SOBEL", wrap=self.tileable,
            directx=self.convention == "DIRECTX",
        )

    def result(self, image, raw):
        # Normals are data: they go into the pixels as they are, without the
        # color conversion of the other filters.
        result = np.array(raw, dtype=np.float32, copy=True)
        normals = self.normals(image, raw)
        if editing.premultiplied(image):
            normals = normals * result[..., 3:4]
        mask = None if self.new_image else _selection_mask(None, image)
        if mask is not None:
            weight = mask[..., None]
            normals = result[..., :3] * (1.0 - weight) + normals * weight
        result[..., :3] = normals
        return result

    def execute(self, context):
        if not self.new_image:
            return _PixelOperator.execute(self, context)
        image = target_image(context)
        if _PREVIEW.get("image") == getattr(image, "name", None):
            end_preview(True)
        else:
            end_preview(False)
        width, height = image.size
        base = getattr(context.space_data, "image", None) or image
        stem, dot, extension = base.name.rpartition(".")
        if not dot or extension.lower() not in IMAGE_EXTENSIONS:
            stem = base.name
        name = _unique_image_name(stem + "_normal")
        normals = self.normals(image, editing.read_pixels(image))
        output = bpy.data.images.new(name, int(width), int(height), alpha=False, float_buffer=False)
        output.colorspace_settings.is_data = True
        pixels = np.ones((int(height), int(width), 4), dtype=np.float32)
        pixels[..., :3] = normals
        editing.write_pixels(output, pixels)
        output.update()
        try:
            output.pack()  # kept in the .blend without a file on disk
        except RuntimeError as exc:
            warn_once("image_filters.normal_pack", "Could not pack the normal map", exc)
        context.space_data.image = output
        self.report({"INFO"}, f"Normal map: {output.name}")
        return {"FINISHED"}


# -- adjustments ----------------------------------------------------------------------


def rgb_to_hsv(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    # The same values as max/min over the last axis, many times faster.
    value = np.maximum(np.maximum(r, g), b)
    low = np.minimum(np.minimum(r, g), b)
    delta = value - low
    saturation = np.where(value > 1.0e-6, delta / np.where(value > 1.0e-6, value, 1.0), 0.0)
    safe = np.where(delta > 1.0e-6, delta, 1.0)
    hue = np.where(value == r, (g - b) / safe, np.where(value == g, 2.0 + (b - r) / safe, 4.0 + (r - g) / safe))
    hue = np.where(delta > 1.0e-6, (hue / 6.0) % 1.0, 0.0)
    return hue, saturation, value


def hsv_to_rgb(hue, saturation, value):
    h6 = (hue % 1.0) * 6.0
    sector = np.floor(h6).astype(np.int32) % 6
    f = h6 - np.floor(h6)
    p = value * (1.0 - saturation)
    q = value * (1.0 - saturation * f)
    t = value * (1.0 - saturation * (1.0 - f))
    choices_r = (value, q, p, p, t, value)
    choices_g = (t, value, value, q, p, p)
    choices_b = (p, p, t, value, value, q)
    r = np.choose(sector, choices_r)
    g = np.choose(sector, choices_g)
    b = np.choose(sector, choices_b)
    return np.stack((r, g, b), axis=-1).astype(np.float32)


class BIE_OT_ImageAdjustBrightnessContrast(_PixelOperator, Operator):
    """Change brightness and contrast"""

    bl_idname = "bie.image_adjust_brightness_contrast"
    bl_label = "Brightness/Contrast"

    brightness: FloatProperty(name="Brightness", default=0.0, min=-1.0, max=1.0, subtype="FACTOR")
    contrast: FloatProperty(name="Contrast", default=0.0, min=-1.0, max=1.0, subtype="FACTOR")

    def process(self, pixels):
        rgb = pixels[..., :3] + np.float32(self.brightness)
        factor = np.float32((1.0 + self.contrast) / max(1.0e-3, 1.0 - self.contrast)) if self.contrast > 0 else np.float32(1.0 + self.contrast)
        pixels[..., :3] = np.clip((rgb - 0.5) * factor + 0.5, 0.0, 1.0)
        return pixels


class BIE_OT_ImageAdjustHSV(_PixelOperator, Operator):
    """Shift the hue and change saturation and value"""

    bl_idname = "bie.image_adjust_hsv"
    bl_label = "Hue/Saturation/Value"

    hue: FloatProperty(name="Hue", description="Hue shift: 0.5 is no change", default=0.5, min=0.0, max=1.0, subtype="FACTOR")
    saturation: FloatProperty(name="Saturation", default=1.0, min=0.0, soft_max=2.0, max=4.0)
    value: FloatProperty(name="Value", default=1.0, min=0.0, soft_max=2.0, max=4.0)

    def process(self, pixels):
        hue, saturation, value = rgb_to_hsv(np.clip(pixels[..., :3], 0.0, 1.0))
        hue = hue + np.float32(self.hue - 0.5)
        saturation = np.clip(saturation * np.float32(self.saturation), 0.0, 1.0)
        value = np.clip(value * np.float32(self.value), 0.0, 1.0)
        pixels[..., :3] = hsv_to_rgb(hue, saturation, value)
        return pixels


class BIE_OT_ImageAdjustLevels(_PixelOperator, Operator):
    """Levels: set the black point, white point and midtones"""

    bl_idname = "bie.image_adjust_levels"
    bl_label = "Levels"

    channel: EnumProperty(
        name="Channel",
        items=(("RGB", "RGB", ""), ("R", "Red", ""), ("G", "Green", ""), ("B", "Blue", ""), ("A", "Alpha", "")),
        default="RGB",
    )
    in_black: FloatProperty(name="Input Black", default=0.0, min=0.0, max=1.0, subtype="FACTOR")
    in_white: FloatProperty(name="Input White", default=1.0, min=0.0, max=1.0, subtype="FACTOR")
    gamma: FloatProperty(name="Midtones", description="Gamma: above 1 lightens the midtones", default=1.0, min=0.1, max=10.0)
    out_black: FloatProperty(name="Output Black", default=0.0, min=0.0, max=1.0, subtype="FACTOR")
    out_white: FloatProperty(name="Output White", default=1.0, min=0.0, max=1.0, subtype="FACTOR")

    def process(self, pixels):
        channels = {"RGB": slice(0, 3), "R": slice(0, 1), "G": slice(1, 2), "B": slice(2, 3), "A": slice(3, 4)}[self.channel]
        values = pixels[..., channels]
        span = max(1.0e-4, self.in_white - self.in_black)
        values = np.clip((values - self.in_black) / span, 0.0, 1.0) ** np.float32(1.0 / self.gamma)
        pixels[..., channels] = self.out_black + values * (self.out_white - self.out_black)
        return pixels


class BIE_OT_ImageAdjustInvert(_PixelOperator, Operator):
    """Invert the colors (the alpha stays)"""

    bl_idname = "bie.image_adjust_invert"
    bl_label = "Invert Colors"

    def invoke(self, context, _event):
        return self.execute(context)

    def process(self, pixels):
        pixels[..., :3] = 1.0 - np.clip(pixels[..., :3], 0.0, 1.0)
        return pixels


class BIE_OT_ImageAdjustDesaturate(_PixelOperator, Operator):
    """Turn the colors gray (luminance)"""

    bl_idname = "bie.image_adjust_desaturate"
    bl_label = "Desaturate"

    def invoke(self, context, _event):
        return self.execute(context)

    def process(self, pixels):
        gray = pixels[..., 0] * 0.2126 + pixels[..., 1] * 0.7152 + pixels[..., 2] * 0.0722
        pixels[..., :3] = gray[..., None]
        return pixels


# -- Color Curves ------------------------------------------------------------------------
#
# Blender's curve editor needs a CurveMapping stored in the file: it is the one
# of an RGB Curves node, in a hidden node group kept with a fake user.

CURVES_GROUP = ".BIE Color Curves"
CURVES_NODE = "Curves"
CURVE_SAMPLES = 1024


def curves_node(create=False):
    group = bpy.data.node_groups.get(CURVES_GROUP)
    if group is None:
        if not create:
            return None
        group = bpy.data.node_groups.new(CURVES_GROUP, "ShaderNodeTree")
        group.use_fake_user = True
    node = group.nodes.get(CURVES_NODE)
    if node is None:
        if not create:
            return None
        node = group.nodes.new("ShaderNodeRGBCurve")
        node.name = CURVES_NODE
    return node


def curve_tables(mapping, samples=CURVE_SAMPLES):
    """Lookup tables (R, G, B, combined) of ``mapping`` over 0..1."""
    mapping.initialize()
    positions = np.linspace(0.0, 1.0, samples, dtype=np.float32)
    return [
        np.array([mapping.evaluate(curve, float(x)) for x in positions], dtype=np.float32)
        for curve in mapping.curves[:4]
    ], positions


def apply_curves(pixels, mapping):
    """``mapping`` on straight display colors: the combined curve, then each channel's."""
    tables, positions = curve_tables(mapping)
    for channel in range(3):
        values = np.clip(pixels[..., channel], 0.0, 1.0)
        values = np.interp(values, positions, tables[3])
        pixels[..., channel] = np.interp(np.clip(values, 0.0, 1.0), positions, tables[channel])
    return pixels


def reset_curves(node):
    mapping = node.mapping
    for curve in mapping.curves:
        points = curve.points
        while len(points) > 2:
            points.remove(points[1])
        points[0].location = (0.0, 0.0)
        points[1].location = (1.0, 1.0)
    mapping.update()


class BIE_OT_ImageAdjustCurves(_PixelOperator, Operator):
    """Color Curves: change the tones of the colors with curves (all channels, red, green, blue)"""

    bl_idname = "bie.image_adjust_curves"
    bl_label = "Color Curves"

    def invoke(self, context, _event):
        curves_node(create=True)
        return context.window_manager.invoke_props_dialog(self, width=320)

    def draw(self, _context):
        node = curves_node()
        if node is None:
            return
        layout = self.layout
        layout.template_curve_mapping(node, "mapping", type="COLOR")
        layout.operator(BIE_OT_ImageCurvesReset.bl_idname, icon="LOOP_BACK")

    def preview_signature(self):
        node = curves_node()
        if node is None:
            return None
        return tuple(tuple(tuple(point.location) for point in curve.points) for curve in node.mapping.curves)

    def process(self, pixels):
        node = curves_node(create=True)
        return apply_curves(pixels, node.mapping)


class BIE_OT_ImageCurvesReset(Operator):
    """Put the color curves back to straight lines"""

    bl_idname = "bie.image_curves_reset"
    bl_label = "Reset Curves"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, _context):
        node = curves_node(create=True)
        reset_curves(node)
        return {"FINISHED"}


# -- Transform Layer ----------------------------------------------------------------------


class BIE_OT_ImageTransformLayer(Operator):
    """Select the pixels of the layer (or image) and show the gizmo to move, scale and rotate them"""

    bl_idname = "bie.image_transform_layer"
    bl_label = "Transform"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return target_image(context) is not None

    def execute(self, context):
        from . import selection

        image = target_image(context)
        space = context.space_data
        if space.image != image:
            space.image = image
        if space.mode != "PAINT":
            space.mode = "PAINT"
        pixels = editing.read_pixels(image)
        box = raster.mask_box(pixels[..., 3] > 1.0e-4)
        if box is None:
            self.report({"INFO"}, "The layer is empty")
            return {"CANCELLED"}
        x0, y0, x1, y1 = box
        selection.set_selection(image, [("ADD", selection.box_polygon((float(x0), float(y0)), (float(x1), float(y1))))])
        try:
            bpy.ops.wm.tool_set_by_id(name=selection.SELECT_TOOL_IDS[0], space_type="IMAGE_EDITOR")
        except RuntimeError as exc:
            self.report({"WARNING"}, f"Could not pick Select Box: {exc}")
        editing.tag_redraw(context)
        return {"FINISHED"}


# -- menus ------------------------------------------------------------------------------


class BIE_MT_image_filters(Menu):
    bl_idname = "BIE_MT_image_filters"
    bl_label = "Filters"

    def draw(self, _context):
        layout = self.layout
        layout.operator_context = "INVOKE_DEFAULT"
        layout.operator(BIE_OT_ImageFilterBlur.bl_idname, icon="SMOOTHCURVE")
        layout.operator(BIE_OT_ImageFilterSharpen.bl_idname, icon="SHARPCURVE")
        layout.operator(BIE_OT_ImageFilterNoise.bl_idname, icon="RNDCURVE")
        layout.operator(BIE_OT_ImageFilterPixelate.bl_idname, icon="MESH_GRID")
        layout.operator(BIE_OT_ImageFilterSeamless.bl_idname, icon="TEXTURE")
        layout.separator()
        layout.operator(BIE_OT_ImageFilterNormalMap.bl_idname, icon="NORMALS_FACE")


class BIE_MT_image_adjustments(Menu):
    bl_idname = "BIE_MT_image_adjustments"
    bl_label = "Adjustments"

    def draw(self, _context):
        layout = self.layout
        layout.operator_context = "INVOKE_DEFAULT"
        layout.operator(BIE_OT_ImageAdjustBrightnessContrast.bl_idname, icon="LIGHT_SUN")
        layout.operator(BIE_OT_ImageAdjustHSV.bl_idname, icon="COLOR")
        layout.operator(BIE_OT_ImageAdjustLevels.bl_idname, icon="SEQ_HISTOGRAM")
        layout.operator(BIE_OT_ImageAdjustCurves.bl_idname, icon="FCURVE")
        layout.separator()
        layout.operator(BIE_OT_ImageAdjustInvert.bl_idname, icon="IMAGE_ZDEPTH")
        layout.operator(BIE_OT_ImageAdjustDesaturate.bl_idname, icon="IMAGE_RGB")


def draw_image_menu(self, _context):
    layout = self.layout
    layout.separator()
    layout.menu(BIE_MT_image_filters.bl_idname)
    layout.menu(BIE_MT_image_adjustments.bl_idname)
    layout.operator_context = "INVOKE_DEFAULT"
    layout.operator(BIE_OT_ImageTransformLayer.bl_idname, icon="ORIENTATION_GLOBAL")


def draw_panel_buttons(layout):
    """Filters and Adjustments menus, for the Layers tab. Curves is in
    Adjustments; Transform is a layer operation, in the layer list's menu and
    in Image."""
    row = layout.row(align=True)
    row.menu(BIE_MT_image_filters.bl_idname, icon="MODIFIER")
    row.menu(BIE_MT_image_adjustments.bl_idname, icon="COLOR")


classes = (
    BIE_OT_ImageFilterBlur,
    BIE_OT_ImageFilterSharpen,
    BIE_OT_ImageFilterNoise,
    BIE_OT_ImageFilterPixelate,
    BIE_OT_ImageFilterSeamless,
    BIE_OT_ImageFilterNormalMap,
    BIE_OT_ImageAdjustBrightnessContrast,
    BIE_OT_ImageAdjustHSV,
    BIE_OT_ImageAdjustLevels,
    BIE_OT_ImageAdjustInvert,
    BIE_OT_ImageAdjustDesaturate,
    BIE_OT_ImageAdjustCurves,
    BIE_OT_ImageCurvesReset,
    BIE_OT_ImageTransformLayer,
    BIE_MT_image_filters,
    BIE_MT_image_adjustments,
)


def register():
    register_classes(classes)
    bpy.types.IMAGE_MT_image.append(draw_image_menu)


def unregister():
    try:
        bpy.types.IMAGE_MT_image.remove(draw_image_menu)
    except (AttributeError, ValueError):
        pass
    unregister_classes(classes)
