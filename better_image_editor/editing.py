"""Shared ground of the Image Editor paint tools (shapes and pixel selection).

* The image being painted: the Image Editor's image in Paint mode, at the
  frame the editor shows (image sequences included: each frame is its own
  image on disk, saved with Image > Save Sequence).
* Pixel edits that Undo can take back. Blender keeps the pixels of a painted
  image in its own image undo steps, which only C operators can start;
  ``Image.pixels`` changes from Python are not recorded. An edit here is
  wrapped by two image steps from ``image.invert`` with every channel off,
  which changes no pixel: the first one stores the pixels as they were, the
  second the edited ones, so Ctrl+Z goes back to the first state.
* Mapping between region pixels and image pixels.
* One draw handler in the Image Editor for the tools' overlays.
"""

from __future__ import annotations

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, geometry

from . import raster
from ._shared.lazy_numpy import np  # NumPy loads on first use, not at Blender start
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once

# Image sources whose pixels can be painted and saved.
EDITABLE_SOURCES = frozenset({"FILE", "GENERATED", "SEQUENCE"})


# -- the image ---------------------------------------------------------------------


def paint_space(context):
    """The Image Editor of ``context`` when it is in Paint mode, else None."""
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", "") != "IMAGE_EDITOR":
        return None
    if getattr(space, "mode", "") != "PAINT":
        return None
    return space


def paint_image(context):
    """The image painted in the Image Editor of ``context``, or None."""
    space = paint_space(context)
    image = getattr(space, "image", None) if space is not None else None
    if image is None or image.source not in EDITABLE_SOURCES:
        return None
    try:
        width, height = image.size
    except DATA_ERRORS:
        return None
    if width <= 0 or height <= 0:
        return None
    return image


def image_key(context, image):
    """(name, frame): the selection and the floating pixels belong to one
    frame of one image. Single images use frame 0."""
    frame = 0
    if image.source == "SEQUENCE":
        space = paint_space(context)
        try:
            frame = int(space.image_user.frame_current) if space is not None else 0
        except DATA_ERRORS:
            frame = 0
    return (image.name, frame)


def premultiplied(image):
    """Whether the image keeps its colors multiplied by alpha (float images do)."""
    return bool(image.is_float) or image.alpha_mode == "PREMUL"


def encoding(image):
    """How the image's pixel values encode color: 'LINEAR', 'SRGB' or 'DATA'."""
    if image.is_float:
        return "LINEAR"
    settings = image.colorspace_settings
    if getattr(settings, "is_data", False):
        return "DATA"
    name = str(getattr(settings, "name", "") or "").lower()
    return "LINEAR" if "linear" in name else "SRGB"


def color_for_image(image, linear_rgb):
    """A scene linear color (brush colors are) in the image's own encoding."""
    rgb = tuple(float(c) for c in tuple(linear_rgb)[:3])
    if encoding(image) == "SRGB":
        return tuple(raster.linear_to_srgb(c) for c in rgb)
    return rgb


def brush_color(context, secondary=False):
    """The image paint brush color (scene linear), unified or the brush's own."""
    paint = context.tool_settings.image_paint
    unified = getattr(paint, "unified_paint_settings", None)
    brush = getattr(paint, "brush", None)
    name = "secondary_color" if secondary else "color"
    if unified is not None and (brush is None or unified.use_unified_color):
        return tuple(getattr(unified, name))
    if brush is not None:
        return tuple(getattr(brush, name))
    return (1.0, 1.0, 1.0) if not secondary else (0.0, 0.0, 0.0)


def color_owner(context):
    """The data block whose ``color`` the brush paints with (for the header)."""
    paint = context.tool_settings.image_paint
    unified = getattr(paint, "unified_paint_settings", None)
    brush = getattr(paint, "brush", None)
    if unified is not None and (brush is None or unified.use_unified_color):
        return unified
    return brush


def read_pixels(image):
    """The image's pixels as a float32 array (height, width, 4), rows bottom up."""
    width, height = image.size
    channels = int(image.channels)
    values = np.empty(width * height * channels, dtype=np.float32)
    image.pixels.foreach_get(values)
    values = values.reshape(height, width, channels)
    if channels == 4:
        return values
    rgba = np.ones((height, width, 4), dtype=np.float32)
    rgba[..., :min(channels, 3)] = values[..., :3]
    if channels < 3:
        rgba[..., 1] = rgba[..., 2] = rgba[..., 0]
    return rgba


def write_pixels(image, pixels):
    channels = int(image.channels)
    if channels != 4:
        pixels = pixels[..., :channels]
    image.pixels.foreach_set(np.ascontiguousarray(pixels, dtype=np.float32).ravel())


def push_image_step(context):
    """An image undo step that changes no pixel (see the module notes).

    Also makes the image load the frame the editor shows, so ``Image.pixels``
    reads and writes that frame."""
    try:
        result = bpy.ops.image.invert(
            "EXEC_DEFAULT", invert_r=False, invert_g=False, invert_b=False, invert_a=False,
        )
    except RuntimeError as exc:
        warn_once("image_editing.undo", "Could not store the image for Undo", exc)
        return False
    return "FINISHED" in result


class PixelEdit:
    """One undoable change of the painted image's pixels.

    ``begin`` stores the image for Undo and reads its pixels; change
    ``pixels`` in place, then ``commit`` writes them and stores the result.
    """

    def __init__(self, context, image):
        self.context = context
        self.image = image
        self.premultiplied = premultiplied(image)
        self.pixels = None

    def begin(self):
        if not push_image_step(self.context):
            return False
        self.pixels = read_pixels(self.image)
        return True

    def commit(self):
        write_pixels(self.image, self.pixels)
        push_image_step(self.context)
        tag_redraw(self.context)
        pixels_changed(self.image)

    def restore(self, original, box):
        """Put back ``original`` pixels inside ``box`` (cancel a live change)."""
        x0, y0, x1, y1 = box
        self.pixels[y0:y1, x0:x1] = original
        write_pixels(self.image, self.pixels)
        tag_redraw(self.context)


_PIXEL_LISTENERS = []


def add_pixels_listener(callback):
    """Call ``callback(image)`` after a tool here changed an image's pixels
    (the paint layers merge their composite again)."""
    if callback not in _PIXEL_LISTENERS:
        _PIXEL_LISTENERS.append(callback)


def remove_pixels_listener(callback):
    while callback in _PIXEL_LISTENERS:
        _PIXEL_LISTENERS.remove(callback)


def pixels_changed(image):
    for callback in tuple(_PIXEL_LISTENERS):
        try:
            callback(image)
        except (*DATA_ERRORS, MemoryError) as exc:
            warn_once("image_editing.pixels_listener", "Could not follow a pixel change", exc)


def tag_redraw(context):
    area = getattr(context, "area", None)
    if area is not None:
        area.tag_redraw()


# -- normalized colors (for pixels moved between images) ---------------------------


def to_straight_linear(image, pixels):
    """Pixels of ``image`` as straight alpha, scene linear colors."""
    result = np.array(pixels, dtype=np.float32, copy=True)
    if premultiplied(image):
        alpha = result[..., 3:4]
        result[..., :3] = np.where(alpha > 1.0e-6, result[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
    if encoding(image) == "SRGB":
        result[..., :3] = raster.srgb_to_linear_array(result[..., :3])
    return result


def from_straight_linear(image, pixels):
    """Inverse of ``to_straight_linear`` for ``image``."""
    result = np.array(pixels, dtype=np.float32, copy=True)
    if encoding(image) == "SRGB":
        result[..., :3] = raster.linear_to_srgb_array(result[..., :3])
    if premultiplied(image):
        result[..., :3] *= result[..., 3:4]
    return result


def display_pixels(straight_linear, mask=None):
    """Straight sRGB pixels for drawing an overlay texture."""
    result = np.array(straight_linear, dtype=np.float32, copy=True)
    result[..., :3] = np.clip(raster.linear_to_srgb_array(result[..., :3]), 0.0, 1.0)
    if mask is not None:
        result[..., 3] *= mask
    return result


# -- region and image pixels --------------------------------------------------------


class ViewMapping:
    """Region pixels <-> image pixels (y up, (0, 0) the image's lower left corner)."""

    def __init__(self, region, image):
        width, height = image.size
        self.width, self.height = int(width), int(height)
        view = region.view2d
        u0, v0 = view.region_to_view(0.0, 0.0)
        u1, v1 = view.region_to_view(1000.0, 1000.0)
        du, dv = (u1 - u0) or 1.0e-9, (v1 - v0) or 1.0e-9
        # Region pixels per image pixel.
        self.scale_x = 1000.0 / (du * self.width)
        self.scale_y = 1000.0 / (dv * self.height)
        self.origin = (-u0 * self.width * self.scale_x, -v0 * self.height * self.scale_y)

    @property
    def scale(self):
        return (abs(self.scale_x) + abs(self.scale_y)) / 2.0

    def to_pixel(self, x, y):
        return ((x - self.origin[0]) / self.scale_x, (y - self.origin[1]) / self.scale_y)

    def to_region(self, x, y):
        return (self.origin[0] + x * self.scale_x, self.origin[1] + y * self.scale_y)


def event_pixel(mapping, event):
    return mapping.to_pixel(float(event.mouse_region_x), float(event.mouse_region_y))


# -- overlay drawing ----------------------------------------------------------------

_OVERLAYS = []
_HANDLER = {"handle": None}


def add_overlay(callback):
    if callback not in _OVERLAYS:
        _OVERLAYS.append(callback)


def remove_overlay(callback):
    while callback in _OVERLAYS:
        _OVERLAYS.remove(callback)


def _draw_overlays():
    if not _OVERLAYS:
        return
    context = bpy.context
    if paint_image(context) is None:
        return
    for callback in tuple(_OVERLAYS):
        try:
            callback(context)
        except (*DATA_ERRORS, ValueError, TypeError) as exc:
            warn_once("image_editing.overlay." + getattr(callback, "__name__", "?"), "Could not draw an Image Editor overlay", exc)


def draw_lines(coords, color, width=1.0, closed=False):
    """A line through region points (``closed``: back to the first)."""
    if len(coords) < 2:
        return
    points = [tuple(c) for c in coords]
    if closed:
        points.append(points[0])
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    batch = batch_for_shader(shader, "LINE_STRIP", {"pos": points})
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", float(width))
    shader.uniform_float("color", tuple(color))
    gpu.state.blend_set("ALPHA")
    batch.draw(shader)
    gpu.state.blend_set("NONE")


def draw_segments(pairs, color, width=1.0):
    """Separate segments: ``pairs`` is a flat list a0, b0, a1, b1..."""
    if len(pairs) < 2:
        return
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    batch = batch_for_shader(shader, "LINES", {"pos": [tuple(p) for p in pairs]})
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", float(width))
    shader.uniform_float("color", tuple(color))
    gpu.state.blend_set("ALPHA")
    batch.draw(shader)
    gpu.state.blend_set("NONE")


def draw_dashed(coords, closed=False, dash=5.0):
    """Black and white dashes ("marching ants") along region points."""
    if len(coords) < 2:
        return
    points = [tuple(c) for c in coords]
    if closed:
        points.append(points[0])
    draw_lines(points, (0.0, 0.0, 0.0, 0.9), 1.0)
    pairs = []
    travelled = 0.0
    for a, b in zip(points, points[1:]):
        length = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
        if length <= 1.0e-6:
            continue
        position = 0.0
        while position < length:
            phase = (travelled + position) % (2.0 * dash)
            step = min(dash - phase if phase < dash else 2.0 * dash - phase, length - position)
            if phase < dash:
                t0, t1 = position / length, (position + step) / length
                pairs.append((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0))
                pairs.append((a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1))
            position += max(step, 1.0e-3)
        travelled += length
    draw_segments(pairs, (1.0, 1.0, 1.0, 0.95), 1.0)


def draw_fill(polygons, color):
    """Filled region polygons (even-odd is not kept: holes are filled)."""
    triangles = []
    for polygon in polygons:
        if len(polygon) < 3:
            continue
        loop = [Vector((p[0], p[1], 0.0)) for p in polygon]
        try:
            for tri in geometry.tessellate_polygon([loop]):
                triangles.extend((loop[i].x, loop[i].y) for i in tri)
        except (ValueError, TypeError):
            continue
    if not triangles:
        return
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": triangles})
    shader.uniform_float("color", tuple(color))
    gpu.state.blend_set("ALPHA")
    batch.draw(shader)
    gpu.state.blend_set("NONE")


def make_texture(rgba):
    """GPU texture from straight sRGB pixels (h, w, 4)."""
    height, width = rgba.shape[:2]
    data = np.ascontiguousarray(rgba, dtype=np.float32).ravel()
    buffer = gpu.types.Buffer("FLOAT", data.size, data)
    return gpu.types.GPUTexture((width, height), format="RGBA16F", data=buffer)


def draw_texture(texture, corners):
    """``texture`` on the region quad ``corners`` (lower left, lower right,
    upper right, upper left)."""
    shader = gpu.shader.from_builtin("IMAGE")
    batch = batch_for_shader(
        shader, "TRI_FAN", {"pos": [tuple(c) for c in corners], "texCoord": ((0, 0), (1, 0), (1, 1), (0, 1))},
    )
    shader.uniform_sampler("image", texture)
    gpu.state.blend_set("ALPHA")
    batch.draw(shader)
    gpu.state.blend_set("NONE")


def register():
    if bpy.app.background or _HANDLER["handle"] is not None:
        return
    _HANDLER["handle"] = bpy.types.SpaceImageEditor.draw_handler_add(_draw_overlays, (), "WINDOW", "POST_PIXEL")


def unregister():
    handle = _HANDLER["handle"]
    _HANDLER["handle"] = None
    if handle is not None:
        try:
            bpy.types.SpaceImageEditor.draw_handler_remove(handle, "WINDOW")
        except (ValueError, RuntimeError):
            pass
    _OVERLAYS.clear()
    _PIXEL_LISTENERS.clear()
