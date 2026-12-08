"""Layer Styles: Outline and Drop Shadow that follow a layer.

Like Krita's layer styles (GPL): a style is a layer of its own placed right
below the layer it follows, drawn from that layer's shape (its alpha, with its
mask). It is drawn again whenever the composite is merged and the shape or the
settings changed, so painting the layer moves its outline and shadow with it.
The style layer has normal layer settings too (opacity, blend mode, visibility)
and is exported as pixels. Strokes on a style layer are replaced by the style.
"""

from __future__ import annotations

import zlib

import bpy
from bpy.props import EnumProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup

from . import editing, layers, layers_render as render, raster
from ._shared.lazy_numpy import np

KINDS = (
    ("NONE", "None", "A plain layer"),
    ("OUTLINE", "Outline", "A line of the given width around the shape of the layer"),
    ("SHADOW", "Drop Shadow", "The shape of the layer, moved and blurred, below it"),
)
MAX_SIZE = 200
# Image name -> the key of what was drawn last (source shape, settings, own pixels).
_DRAWN = {}


# -- pixels --------------------------------------------------------------------------------


def _window_max(values, length, axis):
    """Max of ``length`` values from each one onwards along ``axis`` (fewer at
    the end of the array), by doubling windows: a few passes for any length."""
    result = np.array(np.moveaxis(values, axis, 0), copy=True)
    span = 1
    while span * 2 <= length:
        np.maximum(result[:-span], result[span:], out=result[:-span])
        span *= 2
    rest = length - span
    if rest > 0:
        np.maximum(result[:-rest], result[rest:], out=result[:-rest])
    return np.moveaxis(result, 0, axis)


def _square_max(values, radius):
    """Max over the (2 radius + 1) square around each pixel, inside the image."""
    for axis in (0, 1):
        ahead = _window_max(values, radius + 1, axis)
        flipped = np.flip(values, axis)
        behind = np.flip(_window_max(flipped, radius + 1, axis), axis)
        values = np.maximum(ahead, behind)
    return values


def dilate(alpha, radius):
    """Grow ``alpha`` (h, w) by ``radius`` pixels, round-ish: an octagon, as if
    grown one pixel at a time with cross steps and, every other step, square
    steps (that reach the diagonals too).

    Growing is a max, so the order of the steps does not change the result:
    the square steps are done together, as a max over one square."""
    radius = int(radius)
    squares = radius // 2
    together = squares > 4  # a few square steps cost less one at a time
    result = np.array(alpha, dtype=np.float32, copy=True)
    for step in range(radius - squares if together else radius):
        grown = result.copy()
        np.maximum(grown[1:], result[:-1], out=grown[1:])
        np.maximum(grown[:-1], result[1:], out=grown[:-1])
        np.maximum(grown[:, 1:], result[:, :-1], out=grown[:, 1:])
        np.maximum(grown[:, :-1], result[:, 1:], out=grown[:, :-1])
        if not together and step % 2 == 1:
            np.maximum(grown[1:, 1:], result[:-1, :-1], out=grown[1:, 1:])
            np.maximum(grown[:-1, :-1], result[1:, 1:], out=grown[:-1, :-1])
            np.maximum(grown[1:, :-1], result[:-1, 1:], out=grown[1:, :-1])
            np.maximum(grown[:-1, 1:], result[1:, :-1], out=grown[:-1, 1:])
        result = grown
    if together:
        result = np.ascontiguousarray(_square_max(result, squares), dtype=np.float32)
    return result


def _box_blur_axis(values, radius, axis):
    if radius <= 0:
        return values
    pad = [(0, 0), (0, 0)]
    pad[axis] = (radius + 1, radius)
    padded = np.pad(values, pad, mode="constant")
    summed = raster.cumsum64(padded, axis)
    return (raster.window_sums(summed, radius, axis) / float(2 * radius + 1)).astype(np.float32)


def blur(alpha, radius):
    """Soft edge: three box blurs, close to a Gaussian of ``radius`` pixels."""
    radius = int(radius)
    if radius <= 0:
        return alpha
    step = max(1, radius // 2)
    result = alpha
    for _ in range(3):
        result = _box_blur_axis(_box_blur_axis(result, step, 0), step, 1)
    return result


def shift(alpha, dx, dy):
    """Move ``alpha`` (rows bottom up) right by dx and up by dy, empty where it came from."""
    height, width = alpha.shape
    result = np.zeros_like(alpha)
    if abs(dx) >= width or abs(dy) >= height:
        return result
    src_x = slice(max(0, -dx), width - max(0, dx))
    dst_x = slice(max(0, dx), width - max(0, -dx))
    src_y = slice(max(0, -dy), height - max(0, dy))
    dst_y = slice(max(0, dy), height - max(0, -dy))
    result[dst_y, dst_x] = alpha[src_y, src_x]
    return result


def style_pixels(source_alpha, style):
    """Straight pixels (h, w, 4) of ``style`` for a layer shaped like ``source_alpha``."""
    if style.kind == "OUTLINE":
        alpha = dilate(source_alpha, min(MAX_SIZE, style.size))
    else:
        alpha = blur(shift(source_alpha, int(style.offset_x), int(style.offset_y)), style.softness)
    color = tuple(style.color)
    pixels = np.empty(alpha.shape + (4,), dtype=np.float32)
    pixels[..., 0], pixels[..., 1], pixels[..., 2] = color[0], color[1], color[2]
    pixels[..., 3] = np.clip(alpha, 0.0, 1.0) * float(color[3])
    return pixels


# -- following the source layer -----------------------------------------------------------


def source_of(document, style_layer):
    uid = style_layer.image.bie_style.source if style_layer.image is not None else ""
    if not uid:
        return None
    return next((item for item in document.bie_layers if item.uid == uid and not layers.is_group(item)), None)


def _shape(document, source):
    size = (int(document.size[0]), int(document.size[1]))
    # Only the alpha: the colors would be converted for nothing.
    alpha = np.ascontiguousarray(editing.read_pixels(source.image)[..., 3])
    mask = render.layer_mask(source, size)
    if mask is not None:
        alpha = alpha * render.mask_values(mask)
    return alpha


def _settings(style):
    return (style.kind, int(style.size), tuple(round(c, 5) for c in style.color), int(style.offset_x), int(style.offset_y), int(style.softness))


def _crc(array):
    # zlib reads the array's memory as it is: no copy into a bytes object.
    return zlib.crc32(np.ascontiguousarray(array))


def style_layers(document):
    for item in document.bie_layers:
        image = item.image
        if image is not None and not layers.is_group(item) and image.bie_style.kind != "NONE":
            yield item


def refresh(document, force=False):
    """Draw again every style layer of ``document`` whose source or settings changed."""
    if not layers.has_layers(document):
        return 0
    drawn = 0
    # This runs before every merge (a slider dragged on any layer): read each
    # source once, however many styles follow it, and compare the stored
    # pixels as they are (a stroke on a style layer changes them too).
    shapes = {}
    for item in style_layers(document):
        source = source_of(document, item)
        if source is None or source.image is None:
            continue
        style = item.image.bie_style
        found = shapes.get(source.uid)
        if found is None:
            shape = _shape(document, source)
            found = shapes[source.uid] = (shape, _crc(shape))
        shape, shape_crc = found
        key = (shape_crc, _settings(style), _crc(editing.read_pixels(item.image)))
        if not force and _DRAWN.get(item.image.name) == key:
            continue
        pixels = style_pixels(shape, style)
        render.write_straight(item.image, pixels)
        item.image.update()
        _DRAWN[item.image.name] = (key[0], key[1], _crc(editing.read_pixels(item.image)))
        drawn += 1
    return drawn


def _on_style_changed(self, context):
    image = self.id_data
    document = layers.document_for(image)
    if document is not None:
        layers.update_document(document, thumbnails=False)
        layers.update_thumbnail(image)


class BIE_LayerStyle(PropertyGroup):
    kind: EnumProperty(name="Style", items=KINDS, default="NONE")
    source: StringProperty(name="Follows", description="The layer this style is drawn from", default="")
    size: IntProperty(
        name="Width", description="Width of the outline, in image pixels", min=1, max=MAX_SIZE, default=4,
        subtype="PIXEL", update=_on_style_changed,
    )
    color: FloatVectorProperty(
        name="Color", subtype="COLOR_GAMMA", size=4, min=0.0, max=1.0, default=(0.0, 0.0, 0.0, 1.0),
        update=_on_style_changed,
    )
    offset_x: IntProperty(name="X", description="Shadow offset to the right, in image pixels", default=6, subtype="PIXEL", update=_on_style_changed)
    offset_y: IntProperty(name="Y", description="Shadow offset upwards, in image pixels", default=-6, subtype="PIXEL", update=_on_style_changed)
    softness: IntProperty(
        name="Softness", description="Blur of the shadow edge, in image pixels", min=0, max=MAX_SIZE, default=6,
        subtype="PIXEL", update=_on_style_changed,
    )


# -- operators and panel --------------------------------------------------------------------


def _active_plain_layer(document):
    layer = layers.active_layer(document)
    if layer is None or layers.is_group(layer) or layer.image is None or layer.image.bie_style.kind != "NONE":
        return None
    return layer


def add_style(document, source_index, kind):
    """A style layer right below the layer at ``source_index``. Returns it."""
    source = document.bie_layers[source_index]
    uid = layers.ensure_uid(source)
    label = layers._unique_label(document, f"{source.name} {'Outline' if kind == 'OUTLINE' else 'Shadow'}")
    image = layers._new_layer_image(document, label)
    image.bie_style.kind = kind
    image.bie_style.source = uid
    if kind == "SHADOW":
        image.bie_style.color = (0.0, 0.0, 0.0, 0.6)
    parent = source.parent
    # An outline goes right below its layer, a shadow below the layer's other styles.
    index = source_index + 1
    if kind == "SHADOW":
        while index < len(document.bie_layers):
            below = document.bie_layers[index]
            if below.image is None or below.image.bie_style.source != uid:
                break
            index += 1
    layers._STATE["syncing"] = True
    try:
        item = layers._insert_layer(document, image, label, index)
        item.parent = parent
        document.bie_layers_index = source_index
    finally:
        layers._STATE["syncing"] = False
    refresh(document, force=True)
    return document.bie_layers[index]


class BIE_OT_ImageLayerStyleAdd(Operator):
    """Add an outline or a drop shadow that follows the shape of the active layer, as a layer below it"""

    bl_idname = "bie.image_layer_style_add"
    bl_label = "Add Layer Style"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(name="Style", items=KINDS[1:], default="OUTLINE")

    @classmethod
    def description(cls, _context, properties):
        if properties.kind == "SHADOW":
            return "Add a drop shadow that follows the shape of the active layer, as a layer below it"
        return "Add an outline that follows the shape of the active layer, as a layer below it"

    @classmethod
    def poll(cls, context):
        _space, document = layers._context_document(context)
        return layers.has_layers(document) and _active_plain_layer(document) is not None

    def execute(self, context):
        _space, document = layers._context_document(context)
        add_style(document, int(document.bie_layers_index), self.kind)
        layers.update_document(document)
        layers.update_all_thumbnails(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerStyleRemove(Operator):
    """Delete this style layer"""

    bl_idname = "bie.image_layer_style_remove"
    bl_label = "Remove Layer Style"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="Layer", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        _space, document = layers._context_document(context)
        return layers.has_layers(document)

    def execute(self, context):
        _space, document = layers._context_document(context)
        index = document.bie_layers.find(self.name)
        if index < 0 or document.bie_layers[index].image is None or document.bie_layers[index].image.bie_style.kind == "NONE":
            return {"CANCELLED"}
        active = document.bie_layers[int(document.bie_layers_index)]
        active_name = active.name if active != document.bie_layers[index] else None
        document.bie_layers_index = index
        bpy.ops.bie.image_layer_remove()
        if active_name is not None:
            found = document.bie_layers.find(active_name)
            if found >= 0:
                layers.set_active(document, found)
        return {"FINISHED"}


def _draw_style(layout, item):
    style = item.image.bie_style
    box = layout.box()
    row = box.row(align=True)
    row.label(text=item.name, icon="MOD_OUTLINE" if style.kind == "OUTLINE" else "LIGHT_SUN")
    row.prop(item, "visible", text="", icon="HIDE_OFF" if item.visible else "HIDE_ON", emboss=False)
    op = row.operator(BIE_OT_ImageLayerStyleRemove.bl_idname, text="", icon="X", emboss=False)
    op.name = item.name
    col = box.column(align=True)
    col.use_property_split = True
    col.use_property_decorate = False
    col.prop(style, "color")
    if style.kind == "OUTLINE":
        col.prop(style, "size")
    else:
        col.prop(style, "offset_x", text="Offset X")
        col.prop(style, "offset_y", text="Y")
        col.prop(style, "softness")
    col.prop(item, "opacity", slider=True)


class BIE_PT_image_layer_style(Panel):
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = layers.PANEL_CATEGORY
    bl_label = "Layer Style"
    bl_parent_id = "BIE_PT_image_layers"

    @classmethod
    def poll(cls, context):
        _space, document = layers._context_document(context)
        return layers.has_layers(document)

    def draw(self, context):
        layout = self.layout
        _space, document = layers._context_document(context)
        active = layers.active_layer(document)
        if active is None or layers.is_group(active) or active.image is None:
            layout.label(text="Pick a layer to give it an outline or a shadow", icon="INFO")
            return
        if active.image.bie_style.kind != "NONE":
            _draw_style(layout, active)
            source = source_of(document, active)
            layout.label(text=f"Follows {source.name}" if source is not None else "Its layer was deleted", icon="LINKED")
            return
        row = layout.row(align=True)
        row.operator(BIE_OT_ImageLayerStyleAdd.bl_idname, text="Outline", icon="MOD_OUTLINE").kind = "OUTLINE"
        row.operator(BIE_OT_ImageLayerStyleAdd.bl_idname, text="Drop Shadow", icon="LIGHT_SUN").kind = "SHADOW"
        uid = active.uid
        for item in style_layers(document):
            if uid and item.image.bie_style.source == uid:
                _draw_style(layout, item)


_CLASSES = (BIE_LayerStyle, BIE_OT_ImageLayerStyleAdd, BIE_OT_ImageLayerStyleRemove, BIE_PT_image_layer_style)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Image.bie_style = PointerProperty(type=BIE_LayerStyle)
    if refresh not in layers.BEFORE_COMPOSITE:
        layers.BEFORE_COMPOSITE.append(refresh)


def unregister():
    while refresh in layers.BEFORE_COMPOSITE:
        layers.BEFORE_COMPOSITE.remove(refresh)
    _DRAWN.clear()
    try:
        del bpy.types.Image.bie_style
    except AttributeError:
        pass
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
