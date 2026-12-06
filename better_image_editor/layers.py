"""Paint layers for the Image Editor.

An image becomes a *document* when it gets its first layer. Each layer is an
image of its own, the same size as the document, listed on the document
(``Image.bie_layers``, top layer first). The document itself always holds the
composite: the visible layers merged from the bottom up with their opacity
("over", straight alpha). Materials, the compositor and Image > Save keep
using the document as before and see the sum of the visible layers.

* The Image Editor paints the active layer: picking a layer shows its image
  in the editors that show the document or one of its layers. An editor that
  switches to Paint on the document itself moves to the active layer, so a
  stroke never lands on the composite (it is rewritten from the layers).
* While a layer is shown, a draw handler paints the whole stack over the
  editor (checkerboard, then every visible layer through its own GPU texture),
  so the other layers stay visible and a stroke shows live in the composite.
* The composite pixels are written when a stroke or a pixel tool ends, when a
  layer changes (visibility, opacity, order, add, remove, merge), on Undo and
  Redo and before the file is saved. The layers below and above the active
  one are kept merged in memory, so a stroke only merges three images.
* Layer images live in the .blend: they are packed when the file is saved.

Image sequences, movies, tiled (UDIM) images and render results have no layers.
"""

from __future__ import annotations

import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup, UIList
from gpu_extras.batch import batch_for_shader

from . import editing, raster
from ._shared.errors import DATA_ERRORS
from ._shared.lazy_numpy import np
from ._shared.log import warn_once
from ._shared.prefs import get_addon_preferences
from ._shared.registration import (
    append_handler_once, register_classes, remove_handlers_by_name, unregister_classes,
    unregister_type_properties,
)
from ._shared.tasks import cancel, schedule

LAYER_SOURCES = frozenset({"FILE", "GENERATED"})
PANEL_CATEGORY = "Layers"
# Modal operators that change the pixels of the painted image: their end
# writes the composite again.
PAINTING_PREFIXES = ("PAINT_OT_", "BIE_OT_")
WATCH_INTERVAL = 0.12
THUMBNAIL_SIZE = 96

_MSGBUS_OWNER = object()
_HANDLER = {"handle": None}
_SHADER = {"shader": None, "failed": False}
# Document name -> {"key": stack signature, "below": array, "above": array}
_CACHE = {}
_STATE = {"painting": False, "syncing": False}
# Image Editor spaces whose sidebar was already opened on the Layers tab.
_OPENED_SPACES = set()


# -- documents and layers ------------------------------------------------------------


def supports_layers(image):
    """Whether ``image`` can hold paint layers."""
    if image is None:
        return False
    try:
        if image.source not in LAYER_SOURCES or image.type in {"RENDER_RESULT", "COMPOSITING", "MULTILAYER"}:
            return False
        if len(getattr(image, "tiles", ())) > 1:
            return False
        width, height = image.size
    except DATA_ERRORS:
        return False
    return width > 0 and height > 0


def has_layers(image):
    try:
        return image is not None and len(image.bie_layers) > 0
    except DATA_ERRORS:
        return False


def document_for(image):
    """The document ``image`` belongs to: itself when it has layers, the
    document listing it when it is a layer, else None."""
    if image is None:
        return None
    if has_layers(image):
        return image
    for candidate in bpy.data.images:
        try:
            layers = candidate.bie_layers
        except DATA_ERRORS:
            continue
        for layer in layers:
            if layer.image == image:
                return candidate
    return None


def active_layer(document):
    if not has_layers(document):
        return None
    index = max(0, min(int(document.bie_layers_index), len(document.bie_layers) - 1))
    return document.bie_layers[index]


def _usable(layer, document):
    image = getattr(layer, "image", None)
    if image is None:
        return False
    try:
        return tuple(image.size) == tuple(document.size)
    except DATA_ERRORS:
        return False


# -- pixels: "work" values are premultiplied, in the display encoding (sRGB) ----------


def _read_work(image):
    pixels = editing.read_pixels(image)
    alpha = pixels[..., 3:4]
    if editing.premultiplied(image):
        pixels[..., :3] = np.where(alpha > 1.0e-6, pixels[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
    if editing.encoding(image) == "LINEAR":
        pixels[..., :3] = raster.linear_to_srgb_array(pixels[..., :3])
    pixels[..., :3] *= alpha
    return pixels


def _write_work(image, work):
    pixels = np.array(work, dtype=np.float32, copy=True)
    alpha = pixels[..., 3:4]
    if not editing.premultiplied(image):
        pixels[..., :3] = np.where(alpha > 1.0e-6, pixels[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
        if editing.encoding(image) == "LINEAR":
            pixels[..., :3] = raster.srgb_to_linear_array(pixels[..., :3])
    elif editing.encoding(image) == "LINEAR":
        straight = np.where(alpha > 1.0e-6, pixels[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
        pixels[..., :3] = raster.srgb_to_linear_array(straight) * alpha
    editing.write_pixels(image, pixels)


def _over(target, source, opacity=1.0):
    """Premultiplied ``source`` over ``target`` in place."""
    if opacity < 1.0:
        source = source * np.float32(opacity)
    target *= 1.0 - source[..., 3:4]
    target += source


def _merge(layers, document):
    """Premultiplied merge of ``layers`` (top first), or None when empty."""
    result = None
    for layer in reversed(layers):
        if not layer.visible or layer.opacity <= 0.0 or not _usable(layer, document):
            continue
        pixels = _read_work(layer.image)
        _set_thumbnail(layer.image, pixels)
        if result is None:
            if layer.opacity < 1.0:
                pixels *= np.float32(layer.opacity)
            result = pixels
        else:
            _over(result, pixels, layer.opacity)
    return result


def _signature(document):
    return (
        tuple(document.size),
        int(document.bie_layers_index),
        tuple(
            (layer.image.name if layer.image else "", bool(layer.visible), round(float(layer.opacity), 5))
            for layer in document.bie_layers
        ),
    )


def invalidate(document=None):
    if document is None:
        _CACHE.clear()
    else:
        _CACHE.pop(document.name, None)


def composite(document):
    """The composite of ``document``'s visible layers (premultiplied work values)."""
    layers = list(document.bie_layers)
    index = max(0, min(int(document.bie_layers_index), len(layers) - 1))
    key = _signature(document)
    cached = _CACHE.get(document.name)
    if cached is None or cached["key"] != key:
        cached = {"key": key, "below": _merge(layers[index + 1:], document), "above": _merge(layers[:index], document)}
        _CACHE[document.name] = cached
    width, height = document.size
    result = np.zeros((int(height), int(width), 4), dtype=np.float32)
    if cached["below"] is not None:
        result += cached["below"]
    active = layers[index]
    if active.visible and active.opacity > 0.0 and _usable(active, document):
        _over(result, _read_work(active.image), active.opacity)
    if cached["above"] is not None:
        _over(result, cached["above"])
    return result


def _set_thumbnail(image, work):
    """Write a small preview from premultiplied work values, so the list shows
    the layer as it is now (Blender does not refresh it after a stroke)."""
    try:
        preview = image.preview_ensure()
        height, width = work.shape[:2]
        step = max(1, int(max(width, height) // THUMBNAIL_SIZE))
        small = np.array(work[::step, ::step], dtype=np.float32, copy=True)
        alpha = small[..., 3:4]
        small[..., :3] = np.where(alpha > 1.0e-6, small[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
        small = np.clip(small, 0.0, 1.0)
        h, w = small.shape[:2]
        flat = np.ascontiguousarray(small).ravel()
        preview.image_size = (w, h)
        preview.image_pixels_float.foreach_set(flat)
        preview.icon_size = (w, h)
        preview.icon_pixels_float.foreach_set(flat)
    except DATA_ERRORS as exc:
        warn_once("image_layers.thumbnail", "Could not update a layer thumbnail", exc)


def update_document(document, thumbnails=True):
    """Write the composite of the visible layers into ``document``."""
    if not has_layers(document) or not supports_layers(document):
        return False
    try:
        result = composite(document)
        _write_work(document, result)
        document.update()
        if thumbnails:
            _set_thumbnail(document, result)
            layer = active_layer(document)
            if layer is not None and _usable(layer, document):
                _set_thumbnail(layer.image, _read_work(layer.image))
    except (*DATA_ERRORS, MemoryError) as exc:
        warn_once("image_layers.composite", "Could not merge the visible layers", exc)
        return False
    editing_redraw()
    return True


def editing_redraw():
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        for area in tuple(getattr(window.screen, "areas", ()) or ()):
            if area.type in {"IMAGE_EDITOR", "VIEW_3D", "NODE_EDITOR"}:
                area.tag_redraw()


def image_spaces():
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        screen = getattr(window, "screen", None)
        for area in tuple(getattr(screen, "areas", ()) or ()):
            if area.type == "IMAGE_EDITOR":
                yield area, area.spaces.active


def shown_documents():
    documents = {}
    for _area, space in image_spaces():
        document = document_for(getattr(space, "image", None))
        if document is not None:
            documents[document.name] = document
    return list(documents.values())


def update_shown_documents():
    for document in shown_documents():
        update_document(document)


def show_active_layer(document):
    """Show the active layer in every editor showing ``document`` or its layers."""
    layer = active_layer(document)
    if layer is None or layer.image is None:
        return
    _STATE["syncing"] = True
    try:
        for area, space in image_spaces():
            image = getattr(space, "image", None)
            if image is None or image == layer.image:
                continue
            if image == document and space.mode != "PAINT":
                continue  # an editor viewing the composite keeps it
            if document_for(image) == document:
                space.image = layer.image
                area.tag_redraw()
    finally:
        _STATE["syncing"] = False


def _retire_image(image, replacement):
    """Show ``replacement`` where ``image`` (a layer just taken out) was shown,
    then delete ``image`` when nothing else uses it."""
    if image is None:
        return
    _STATE["syncing"] = True
    try:
        for area, space in image_spaces():
            if space.image == image:
                space.image = replacement
                area.tag_redraw()
    finally:
        _STATE["syncing"] = False
    try:
        # Editors keep an extra user on the images they showed: only data
        # blocks other than screens keep the image.
        users = bpy.data.user_map(subset=[image]).get(image, set())
        if not any(not isinstance(user, bpy.types.Screen) for user in users):
            bpy.data.images.remove(image)
    except DATA_ERRORS as exc:
        warn_once("image_layers.remove", "Could not delete a layer image", exc)


# -- property callbacks -----------------------------------------------------------------


def _owner_document(layer):
    image = getattr(layer, "id_data", None)
    return image if isinstance(image, bpy.types.Image) else None


def _on_layer_changed(self, _context):
    document = _owner_document(self)
    if document is not None:
        update_document(document)


def _on_name_changed(self, _context):
    document = _owner_document(self)
    if document is not None and self.image is not None:
        try:
            self.image.name = f"{document.name} \u00b7 {self.name}"
        except DATA_ERRORS:
            pass


def _on_active_changed(self, _context):
    if _STATE["syncing"]:
        return
    update_document(self)
    show_active_layer(self)


class BIE_ImageLayer(PropertyGroup):
    name: StringProperty(name="Name", default="Layer", update=_on_name_changed)
    image: PointerProperty(name="Image", type=bpy.types.Image)
    visible: BoolProperty(name="Visible", default=True, update=_on_layer_changed)
    opacity: FloatProperty(
        name="Opacity", min=0.0, max=1.0, default=1.0, subtype="FACTOR", update=_on_layer_changed,
    )


# -- creating layers --------------------------------------------------------------------


def _new_layer_image(document, label):
    image = bpy.data.images.new(
        f"{document.name} · {label}", int(document.size[0]), int(document.size[1]),
        alpha=True, float_buffer=bool(document.is_float),
    )
    image.alpha_mode = "STRAIGHT"
    try:
        if editing.encoding(document) == "DATA":
            image.colorspace_settings.is_data = True
    except DATA_ERRORS:
        pass
    image.pixels.foreach_set(np.zeros(int(document.size[0]) * int(document.size[1]) * 4, dtype=np.float32))
    image.update()
    return image


def _unique_label(document, base):
    names = {layer.name for layer in document.bie_layers}
    if base not in names:
        return base
    number = 1
    while f"{base} {number}" in names:
        number += 1
    return f"{base} {number}"


def _insert_layer(document, image, label, index):
    layer = document.bie_layers.add()
    layer.name = label
    layer.image = image
    last = len(document.bie_layers) - 1
    document.bie_layers.move(last, index)
    return document.bie_layers[index]


def start_document(document):
    """Give ``document`` its first layer: "Background", a copy of its pixels."""
    image = _new_layer_image(document, "Background")
    _write_work(image, _read_work(document))
    image.update()
    _STATE["syncing"] = True
    try:
        _insert_layer(document, image, "Background", 0)
        document.bie_layers_index = 0
    finally:
        _STATE["syncing"] = False
    invalidate(document)


def add_layer(document, label="Layer"):
    if not has_layers(document):
        start_document(document)
    index = int(document.bie_layers_index)
    label = _unique_label(document, label)
    image = _new_layer_image(document, label)
    _STATE["syncing"] = True
    try:
        _insert_layer(document, image, label, index)
        document.bie_layers_index = index
    finally:
        _STATE["syncing"] = False
    invalidate(document)
    return document.bie_layers[index]


# -- drawing the stack over the editor ------------------------------------------------


_VERTEX = """
void main()
{
    uv = texCoord;
    gl_Position = mvp * vec4(pos, 0.0, 1.0);
}
"""

_FRAGMENT = """
vec3 to_srgb(vec3 c)
{
    c = max(c, vec3(0.0));
    return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}

void main()
{
    if (mode == 0) {
        vec2 cell = floor(gl_FragCoord.xy / 8.0);
        float k = mod(cell.x + cell.y, 2.0);
        fragColor = vec4(vec3(mix(0.2, 0.28, k)), 1.0);
        return;
    }
    vec4 texel = texture(image, uv);
    vec3 rgb = (mode == 2) ? to_srgb(texel.rgb) : texel.rgb;
    float alpha = clamp(texel.a, 0.0, 1.0) * opacity;
    fragColor = vec4(rgb * alpha, alpha);
}
"""


def _shader():
    if _SHADER["shader"] is not None or _SHADER["failed"]:
        return _SHADER["shader"]
    try:
        interface = gpu.types.GPUStageInterfaceInfo("bie_layers_interface")
        interface.smooth("VEC2", "uv")
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant("MAT4", "mvp")
        info.push_constant("FLOAT", "opacity")
        info.push_constant("INT", "mode")
        info.sampler(0, "FLOAT_2D", "image")
        info.vertex_in(0, "VEC2", "pos")
        info.vertex_in(1, "VEC2", "texCoord")
        info.vertex_out(interface)
        info.fragment_out(0, "VEC4", "fragColor")
        info.vertex_source(_VERTEX)
        info.fragment_source(_FRAGMENT)
        _SHADER["shader"] = gpu.shader.create_from_info(info)
    except Exception as exc:  # shader compilers raise plain Exception
        _SHADER["failed"] = True
        warn_once("image_layers.shader", "Could not build the layer shader", exc)
    return _SHADER["shader"]


def _texture_mode(image, texture):
    if editing.encoding(image) == "DATA":
        return 1
    return 2 if str(texture.format) in {"SRGB8_A8", "RGBA16F", "RGBA32F"} else 1


def _draw_stack():
    context = bpy.context
    space = getattr(context, "space_data", None)
    region = getattr(context, "region", None)
    image = getattr(space, "image", None)
    if image is None or region is None or has_layers(image):
        return  # the document shows its own composite
    document = document_for(image)
    if document is None or tuple(image.size) != tuple(document.size):
        return
    shader = _shader()
    if shader is None:
        return
    try:
        mapping = editing.ViewMapping(region, document)
        width, height = mapping.width, mapping.height
        corners = [mapping.to_region(0, 0), mapping.to_region(width, 0), mapping.to_region(width, height), mapping.to_region(0, height)]
        batch = batch_for_shader(shader, "TRI_FAN", {"pos": corners, "texCoord": ((0, 0), (1, 0), (1, 1), (0, 1))})
        mvp = gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix()
        shader.bind()
        shader.uniform_float("mvp", mvp)
        shader.uniform_float("opacity", 1.0)
        shader.uniform_int("mode", 0)
        gpu.state.blend_set("NONE")
        batch.draw(shader)
        gpu.state.blend_set("ALPHA_PREMULT")
        for layer in reversed(document.bie_layers):
            if not layer.visible or layer.opacity <= 0.0 or not _usable(layer, document):
                continue
            texture = gpu.texture.from_image(layer.image)
            shader.bind()
            shader.uniform_float("mvp", mvp)
            shader.uniform_sampler("image", texture)
            shader.uniform_float("opacity", float(layer.opacity))
            shader.uniform_int("mode", _texture_mode(layer.image, texture))
            batch.draw(shader)
    except (*DATA_ERRORS, Exception) as exc:  # noqa: B014 - GPU errors are plain Exception
        warn_once("image_layers.draw", "Could not draw the image layers", exc)
    finally:
        gpu.state.blend_set("NONE")


# -- watching strokes, editors and files ------------------------------------------------


def _painting():
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        try:
            operators = window.modal_operators
        except DATA_ERRORS:
            continue
        for operator in operators:
            if str(getattr(operator, "bl_idname", "")).startswith(PAINTING_PREFIXES):
                return True
    return False


def _watch():
    """Write the composite when a stroke (or a pixel tool) ends."""
    try:
        painting = _painting()
        if _STATE["painting"] and not painting:
            update_shown_documents()
        _STATE["painting"] = painting
    except DATA_ERRORS as exc:
        warn_once("image_layers.watch", "Could not follow the painting in the Image Editor", exc)
    return WATCH_INTERVAL


def _on_pixels_changed(image):
    document = document_for(image)
    if document is not None and document != image:
        update_document(document)


def open_layers_tab(area, space):
    """Open the sidebar of an Image Editor on the Layers tab, once per editor."""
    pointer = space.as_pointer()
    if pointer in _OPENED_SPACES:
        return
    _OPENED_SPACES.add(pointer)
    try:
        space.show_region_ui = True
    except DATA_ERRORS as exc:
        warn_once("image_layers.sidebar", "Could not open the sidebar", exc)
        return
    area.tag_redraw()
    # The tab can be picked once the sidebar has drawn its tabs.
    tries = [0]

    def pick_tab():
        try:
            region = next((r for r in area.regions if r.type == "UI"), None)
            if region is None:
                return None
            region.active_panel_category = PANEL_CATEGORY
            area.tag_redraw()
            return None
        except (AttributeError, ReferenceError, RuntimeError):
            tries[0] += 1
            return 0.1 if tries[0] < 10 else None

    schedule(f"image_layers.tab.{pointer}", pick_tab, first_interval=0.1)


def _show_layers_enabled():
    preferences = get_addon_preferences()
    return bool(getattr(preferences, "image_editor_layers_tab", True)) if preferences is not None else True


def _on_space_changed():
    """Keep Paint off the composite, follow layers picked from the image
    browser and open the Layers tab when an editor starts painting."""
    if _STATE["syncing"]:
        return
    for area, space in image_spaces():
        image = getattr(space, "image", None)
        painting = getattr(space, "mode", "") == "PAINT"
        if painting and _show_layers_enabled():
            open_layers_tab(area, space)
        if image is None:
            continue
        if has_layers(image):
            if painting:
                layer = active_layer(image)
                if layer is not None and layer.image is not None:
                    _STATE["syncing"] = True
                    try:
                        space.image = layer.image
                    finally:
                        _STATE["syncing"] = False
            continue
        document = document_for(image)
        if document is None:
            continue
        for index, layer in enumerate(document.bie_layers):
            if layer.image == image and index != document.bie_layers_index:
                _STATE["syncing"] = True
                try:
                    document.bie_layers_index = index
                finally:
                    _STATE["syncing"] = False
                update_document(document)
                break


def _subscribe():
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    for name in ("image", "mode"):
        bpy.msgbus.subscribe_rna(
            key=(bpy.types.SpaceImageEditor, name), owner=_MSGBUS_OWNER, args=(), notify=_on_space_changed,
        )


def _prime_spaces():
    """Editors already painting when a file opens keep their layout."""
    _OPENED_SPACES.clear()
    for _area, space in image_spaces():
        if getattr(space, "mode", "") == "PAINT":
            _OPENED_SPACES.add(space.as_pointer())
    return None


def _all_documents():
    return [image for image in bpy.data.images if has_layers(image)]


def _update_all():
    for document in _all_documents():
        update_document(document)
    return None


@persistent
def bie_image_layers_load_post(*_args):
    invalidate()
    _subscribe()
    schedule("image_layers.prime", _prime_spaces, first_interval=0.2)
    schedule("image_layers.load", _update_all, first_interval=0.3)


@persistent
def bie_image_layers_undo(*_args):
    invalidate()
    schedule("image_layers.undo", update_shown_documents, first_interval=0.05)


@persistent
def bie_image_layers_save_pre(*_args):
    """Merge the composites and pack the layer images into the .blend."""
    for document in _all_documents():
        update_document(document, thumbnails=False)
        for layer in document.bie_layers:
            image = layer.image
            if image is None:
                continue
            try:
                if image.packed_file is None or image.is_dirty:
                    image.pack()
            except DATA_ERRORS as exc:
                warn_once("image_layers.pack." + image.name, "Could not keep a layer image in the file", exc)


# -- operators --------------------------------------------------------------------------


def _context_document(context):
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", "") != "IMAGE_EDITOR":
        return None, None
    image = getattr(space, "image", None)
    document = document_for(image)
    if document is None and supports_layers(image):
        document = image
    return space, document


class _LayerOperator:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return document is not None and supports_layers(document)


class BIE_OT_ImageLayerAdd(_LayerOperator, Operator):
    """Add a transparent layer above the active one. The first layer of an image also keeps its pixels as the Background layer"""

    bl_idname = "bie.image_layer_add"
    bl_label = "Add Layer"

    def execute(self, context):
        space, document = _context_document(context)
        add_layer(document)
        update_document(document)
        show_active_layer(document)
        if space.image == document and space.mode == "PAINT":
            space.image = active_layer(document).image
        return {"FINISHED"}


class BIE_OT_ImageLayerRemove(_LayerOperator, Operator):
    """Delete the active layer. Removing the last layer keeps the image as it is now"""

    bl_idname = "bie.image_layer_remove"
    bl_label = "Remove Layer"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document)

    def execute(self, context):
        space, document = _context_document(context)
        index = int(document.bie_layers_index)
        layer = document.bie_layers[index]
        image = layer.image
        _STATE["syncing"] = True
        try:
            document.bie_layers.remove(index)
            document.bie_layers_index = max(0, min(index, len(document.bie_layers) - 1))
        finally:
            _STATE["syncing"] = False
        invalidate(document)
        if has_layers(document):
            update_document(document)
            _retire_image(image, active_layer(document).image)
        else:
            _retire_image(image, document)
        editing_redraw()
        return {"FINISHED"}


class BIE_OT_ImageLayerMove(_LayerOperator, Operator):
    """Move the active layer up or down in the stack"""

    bl_idname = "bie.image_layer_move"
    bl_label = "Move Layer"

    direction: EnumProperty(items=(("UP", "Up", ""), ("DOWN", "Down", "")), name="Direction")

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document) and len(document.bie_layers) > 1

    def execute(self, context):
        _space, document = _context_document(context)
        index = int(document.bie_layers_index)
        target = index - 1 if self.direction == "UP" else index + 1
        if not 0 <= target < len(document.bie_layers):
            return {"CANCELLED"}
        _STATE["syncing"] = True
        try:
            document.bie_layers.move(index, target)
            document.bie_layers_index = target
        finally:
            _STATE["syncing"] = False
        invalidate(document)
        update_document(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerDuplicate(_LayerOperator, Operator):
    """Copy the active layer above it"""

    bl_idname = "bie.image_layer_duplicate"
    bl_label = "Duplicate Layer"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        return layer is not None and _usable(layer, document)

    def execute(self, context):
        _space, document = _context_document(context)
        source = active_layer(document)
        label = _unique_label(document, source.name)
        image = _new_layer_image(document, label)
        _write_work(image, _read_work(source.image))
        image.update()
        index = int(document.bie_layers_index)
        _STATE["syncing"] = True
        try:
            layer = _insert_layer(document, image, label, index)
            layer.opacity = source.opacity
            layer.visible = source.visible
            document.bie_layers_index = index
        finally:
            _STATE["syncing"] = False
        invalidate(document)
        update_document(document)
        show_active_layer(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerMergeDown(_LayerOperator, Operator):
    """Merge the active layer into the layer below it, with its opacity"""

    bl_idname = "bie.image_layer_merge_down"
    bl_label = "Merge Down"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document) and int(document.bie_layers_index) < len(document.bie_layers) - 1

    def execute(self, context):
        _space, document = _context_document(context)
        index = int(document.bie_layers_index)
        upper, lower = document.bie_layers[index], document.bie_layers[index + 1]
        if not (_usable(upper, document) and _usable(lower, document)):
            self.report({"WARNING"}, "The layers have different sizes")
            return {"CANCELLED"}
        merged = _read_work(lower.image)
        if upper.visible:
            _over(merged, _read_work(upper.image), upper.opacity)
        _write_work(lower.image, merged)
        lower.image.update()
        image = upper.image
        _STATE["syncing"] = True
        try:
            document.bie_layers.remove(index)
            document.bie_layers_index = index
        finally:
            _STATE["syncing"] = False
        invalidate(document)
        update_document(document)
        _retire_image(image, document.bie_layers[index].image)
        show_active_layer(document)
        return {"FINISHED"}


class BIE_OT_ImageLayersFlatten(_LayerOperator, Operator):
    """Keep the visible layers merged in the image and delete the layers"""

    bl_idname = "bie.image_layers_flatten"
    bl_label = "Flatten Image"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document)

    def execute(self, context):
        _space, document = _context_document(context)
        update_document(document, thumbnails=False)
        images = [layer.image for layer in document.bie_layers if layer.image is not None]
        _STATE["syncing"] = True
        try:
            document.bie_layers.clear()
            document.bie_layers_index = 0
        finally:
            _STATE["syncing"] = False
        invalidate(document)
        for image in images:
            _retire_image(image, document)
        editing_redraw()
        return {"FINISHED"}


class BIE_OT_ImageLayersShowComposite(_LayerOperator, Operator):
    """Show the merged image (the sum of the visible layers) in this editor, in View mode. Pick a layer to paint again"""

    bl_idname = "bie.image_layers_show_composite"
    bl_label = "Show Composite"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document)

    def execute(self, context):
        space, document = _context_document(context)
        update_document(document)
        _STATE["syncing"] = True
        try:
            space.mode = "VIEW"
            space.image = document
        finally:
            _STATE["syncing"] = False
        return {"FINISHED"}


class BIE_OT_ImageLayersPaint(_LayerOperator, Operator):
    """Paint the active layer in this editor"""

    bl_idname = "bie.image_layers_paint"
    bl_label = "Paint Layer"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return active_layer(document) is not None

    def execute(self, context):
        space, document = _context_document(context)
        _STATE["syncing"] = True
        try:
            space.image = active_layer(document).image
            space.mode = "PAINT"
        finally:
            _STATE["syncing"] = False
        return {"FINISHED"}


# -- interface --------------------------------------------------------------------------


class BIE_UL_image_layers(UIList):
    bl_idname = "BIE_UL_image_layers"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        image = item.image
        if image is not None:
            row.label(text="", icon_value=layout.icon(image))
        else:
            row.label(text="", icon="ERROR")
        row.prop(item, "name", text="", emboss=False)
        if item.opacity < 1.0:
            sub = row.row()
            sub.active = item.visible
            sub.label(text=f"{round(item.opacity * 100)}%")
        row.prop(item, "visible", text="", emboss=False, icon="HIDE_OFF" if item.visible else "HIDE_ON")


class BIE_PT_image_layers(Panel):
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = PANEL_CATEGORY
    bl_label = "Layers"
    bl_order = 0

    @classmethod
    def poll(cls, context):
        return getattr(context.space_data, "type", "") == "IMAGE_EDITOR"

    def draw(self, context):
        layout = self.layout
        space = context.space_data
        image = getattr(space, "image", None)
        document = document_for(image)
        if document is None and supports_layers(image):
            document = image
        if document is None:
            if image is None:
                layout.label(text="Open or create an image to paint layers", icon="INFO")
                layout.template_ID(space, "image", new="image.new", open="image.open")
            else:
                layout.label(text="This image cannot have layers", icon="INFO")
                layout.label(text="Single images only (no sequences, movies or tiles)")
            return

        # The composite: the image itself, sum of the visible layers.
        box = layout.box()
        row = box.row(align=True)
        row.label(text="", icon_value=layout.icon(document))
        row.label(text=document.name)
        showing_composite = space.image == document
        if has_layers(document):
            if showing_composite:
                row.operator(BIE_OT_ImageLayersPaint.bl_idname, text="", icon="BRUSH_DATA")
            else:
                row.operator(BIE_OT_ImageLayersShowComposite.bl_idname, text="", icon="IMAGE_RGB_ALPHA")
        sub = box.row()
        sub.scale_y = 0.8
        sub.label(text="Composite of the visible layers" if has_layers(document) else "No layers yet: + keeps this image as Background")

        row = layout.row()
        row.template_list(
            BIE_UL_image_layers.bl_idname, "", document, "bie_layers", document, "bie_layers_index",
            rows=5, sort_lock=True,
        )
        column = row.column(align=True)
        column.operator(BIE_OT_ImageLayerAdd.bl_idname, text="", icon="ADD")
        column.operator(BIE_OT_ImageLayerRemove.bl_idname, text="", icon="REMOVE")
        column.separator()
        column.operator(BIE_OT_ImageLayerDuplicate.bl_idname, text="", icon="DUPLICATE")
        column.operator(BIE_OT_ImageLayerMergeDown.bl_idname, text="", icon="TRIA_DOWN_BAR")
        column.separator()
        column.operator(BIE_OT_ImageLayerMove.bl_idname, text="", icon="TRIA_UP").direction = "UP"
        column.operator(BIE_OT_ImageLayerMove.bl_idname, text="", icon="TRIA_DOWN").direction = "DOWN"

        layer = active_layer(document)
        if layer is not None:
            layout.prop(layer, "opacity", slider=True)
            if not _usable(layer, document):
                layout.label(text="This layer is not the size of the image", icon="ERROR")
            layout.operator(BIE_OT_ImageLayersFlatten.bl_idname, icon="IMAGE_DATA")


classes = (
    BIE_ImageLayer,
    BIE_OT_ImageLayerAdd,
    BIE_OT_ImageLayerRemove,
    BIE_OT_ImageLayerMove,
    BIE_OT_ImageLayerDuplicate,
    BIE_OT_ImageLayerMergeDown,
    BIE_OT_ImageLayersFlatten,
    BIE_OT_ImageLayersShowComposite,
    BIE_OT_ImageLayersPaint,
    BIE_UL_image_layers,
    BIE_PT_image_layers,
)

_PROPERTIES = ("bie_layers", "bie_layers_index")


def register():
    register_classes(classes)
    bpy.types.Image.bie_layers = CollectionProperty(type=BIE_ImageLayer)
    bpy.types.Image.bie_layers_index = IntProperty(name="Active Layer", min=0, default=0, update=_on_active_changed)
    editing.add_pixels_listener(_on_pixels_changed)
    append_handler_once(bpy.app.handlers.load_post, bie_image_layers_load_post)
    append_handler_once(bpy.app.handlers.save_pre, bie_image_layers_save_pre)
    append_handler_once(bpy.app.handlers.undo_post, bie_image_layers_undo)
    append_handler_once(bpy.app.handlers.redo_post, bie_image_layers_undo)
    if bpy.app.background:
        return
    _subscribe()
    if _HANDLER["handle"] is None:
        # Registered before the tools' overlays, so selections and shapes draw on top.
        _HANDLER["handle"] = bpy.types.SpaceImageEditor.draw_handler_add(_draw_stack, (), "WINDOW", "POST_PIXEL")
    schedule("image_layers.watch", _watch, first_interval=WATCH_INTERVAL, persistent=True)
    schedule("image_layers.prime", _prime_spaces, first_interval=0.2)


def unregister():
    cancel("image_layers.watch")
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    handle = _HANDLER["handle"]
    _HANDLER["handle"] = None
    if handle is not None:
        try:
            bpy.types.SpaceImageEditor.draw_handler_remove(handle, "WINDOW")
        except (ValueError, RuntimeError):
            pass
    _SHADER["shader"] = None
    _SHADER["failed"] = False
    for handlers, callback in (
        (bpy.app.handlers.load_post, bie_image_layers_load_post),
        (bpy.app.handlers.save_pre, bie_image_layers_save_pre),
        (bpy.app.handlers.undo_post, bie_image_layers_undo),
        (bpy.app.handlers.redo_post, bie_image_layers_undo),
    ):
        remove_handlers_by_name(handlers, callback.__name__)
    editing.remove_pixels_listener(_on_pixels_changed)
    invalidate()
    _OPENED_SPACES.clear()
    unregister_type_properties(bpy.types.Image, _PROPERTIES)
    unregister_classes(classes)
