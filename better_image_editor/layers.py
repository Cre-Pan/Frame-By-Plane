"""Paint layers for the Image Editor.

An image becomes a *document* when it gets its first layer. Each layer is an
image of its own, the same size as the document, listed on the document
(``Image.bie_layers``, top layer first), with a blend mode, opacity, an
optional mask (a grayscale image: white shows, black hides), Clipping Mask and
Lock Alpha. The document itself always holds the composite of the visible
layers (see ``layers_render``), so materials, the compositor and Image > Save
keep using it as before and see the sum of the visible layers.

* The Image Editor paints the active layer, or its mask while Edit Mask is on:
  picking a layer shows its image in the editors that show the document or one
  of its layers. An editor that switches to Paint on the document itself moves
  to the active layer, so a stroke never lands on the composite (it is
  rewritten from the layers).
* While a layer or a mask is shown, a draw handler merges the stack on the GPU
  and draws it over the editor, so a stroke shows live in the composite.
* The composite pixels are written when a stroke or a pixel tool ends (seen
  through ``Window.modal_operators``: Blender has no stroke handler), when a
  layer changes, on Undo and Redo and before the file is saved.
* Lock Alpha: the alpha a layer had before a stroke is put back when the
  stroke ends, and the editor already shows it that way while painting.
* Layer and mask images live in the .blend: they are packed when it is saved.

Image sequences, movies, tiled (UDIM) images and render results have no layers.
"""

from __future__ import annotations

import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup, UIList

from . import editing, layers_render as render
from ._shared.errors import DATA_ERRORS
from ._shared.icons import icon_kwargs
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
PAINTING_PREFIXES = ("PAINT_OT_", "BIE_OT_IMAGE_SHAPE", "BIE_OT_IMAGE_SELECT")
WATCH_INTERVAL = 0.12
THUMBNAIL_SIZE = 96

_MSGBUS_OWNER = object()
_HANDLER = {"handle": None}
_STATE = {"painting": False, "syncing": False}
# Image Editor spaces whose sidebar was already opened on the Layers tab.
_OPENED_SPACES = set()
# Image name -> Lock: the alpha a Lock Alpha layer keeps.
_LOCKS = {}


def clipping_mask_icon_kwargs(active=False):
    """The Clipping Mask icon of Frame By Plane's layer list."""
    if active:
        return icon_kwargs("clipping_mask_on", "CLIPUV_HLT")
    return icon_kwargs("clipping_mask_off", "CLIPUV_DEHLT")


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


def find_owner(image):
    """(document, index, is_mask) of a layer or mask image, else (None, -1, False)."""
    if image is None:
        return None, -1, False
    for candidate in bpy.data.images:
        try:
            layers = candidate.bie_layers
        except DATA_ERRORS:
            continue
        for index, layer in enumerate(layers):
            if layer.image == image:
                return candidate, index, False
            if layer.mask is not None and layer.mask == image:
                return candidate, index, True
    return None, -1, False


def document_for(image):
    """The document ``image`` belongs to: itself when it has layers, the
    document listing it as a layer or a mask, else None."""
    if image is None:
        return None
    if has_layers(image):
        return image
    return find_owner(image)[0]


def active_layer(document):
    if not has_layers(document):
        return None
    index = max(0, min(int(document.bie_layers_index), len(document.bie_layers) - 1))
    return document.bie_layers[index]


def painted_image(document):
    """What the editors paint for ``document``: the active layer or its mask."""
    layer = active_layer(document)
    if layer is None:
        return None
    if document.bie_edit_mask and layer.mask is not None:
        return layer.mask
    return layer.image


def _usable(layer, document):
    image = getattr(layer, "image", None)
    if image is None:
        return False
    try:
        return tuple(image.size) == tuple(document.size)
    except DATA_ERRORS:
        return False


# -- Lock Alpha -------------------------------------------------------------------------


class Lock:
    __slots__ = ("key", "array")

    def __init__(self, key, array):
        self.key = key
        self.array = array


def snapshot_lock(image):
    """Remember the alpha of ``image`` as it is now."""
    try:
        alpha = np.array(editing.read_pixels(image)[..., 3], dtype=np.float32, copy=True)
    except (*DATA_ERRORS, MemoryError) as exc:
        warn_once("image_layers.lock", "Could not read the alpha to lock", exc)
        return None
    render.forget_lock(image.name)
    lock = _LOCKS[image.name] = Lock(image.name, alpha)
    return lock


def lock_for(image):
    lock = _LOCKS.get(image.name)
    if lock is None or lock.array.shape != (int(image.size[1]), int(image.size[0])):
        lock = snapshot_lock(image)
    return lock


def restore_lock(image):
    """Put back the locked alpha after a stroke."""
    lock = _LOCKS.get(image.name)
    if lock is None:
        return
    try:
        pixels = editing.read_pixels(image)
        if pixels.shape[:2] != lock.array.shape:
            return
        if np.array_equal(pixels[..., 3], lock.array):
            return
        pixels[..., 3] = lock.array
        editing.write_pixels(image, pixels)
        image.update()
    except (*DATA_ERRORS, MemoryError) as exc:
        warn_once("image_layers.lock_restore", "Could not keep the locked alpha", exc)


def refresh_locks(document):
    for layer in document.bie_layers:
        if layer.lock_alpha and layer.image is not None:
            snapshot_lock(layer.image)
        elif layer.image is not None:
            _LOCKS.pop(layer.image.name, None)
            render.forget_lock(layer.image.name)


# -- composite --------------------------------------------------------------------------


def _use_gpu():
    return not bpy.app.background


def composite_pixels(document):
    """The composite of ``document``'s visible layers, premultiplied and in the
    display encoding, as a NumPy array (h, w, 4)."""
    if _use_gpu():
        try:
            texture = render.gpu_composite(document, lock_for)
            if texture is not None:
                return render.read_texture(texture)
        except Exception as exc:  # noqa: BLE001 - GPU errors are plain Exception
            warn_once("image_layers.gpu", "Could not merge the layers on the GPU; using the CPU", exc)
    return render.cpu_composite(document, lock_for)


def _set_preview(image, straight):
    try:
        preview = image.preview_ensure()
        height, width = straight.shape[:2]
        flat = np.ascontiguousarray(np.clip(straight, 0.0, 1.0), dtype=np.float32).ravel()
        preview.image_size = (width, height)
        preview.image_pixels_float.foreach_set(flat)
        preview.icon_size = (width, height)
        preview.icon_pixels_float.foreach_set(flat)
    except DATA_ERRORS as exc:
        warn_once("image_layers.thumbnail", "Could not update a layer thumbnail", exc)


def _downscale(straight):
    height, width = straight.shape[:2]
    step = max(1, int(max(width, height) // THUMBNAIL_SIZE))
    return straight[::step, ::step]


def update_thumbnail(image):
    """Blender does not refresh an image's preview after a stroke: draw it again."""
    if image is None:
        return
    try:
        if _use_gpu():
            _set_preview(image, render.image_thumbnail(image, THUMBNAIL_SIZE))
        else:
            _set_preview(image, _downscale(render.read_straight(image)))
    except Exception as exc:  # noqa: BLE001 - GPU errors are plain Exception
        warn_once("image_layers.thumbnail", "Could not update a layer thumbnail", exc)


def update_document(document, thumbnails=True):
    """Write the composite of the visible layers into ``document``."""
    if not has_layers(document) or not supports_layers(document):
        return False
    try:
        result = composite_pixels(document)
        render.write_premultiplied(document, result)
        document.update()
        if thumbnails:
            small = np.array(_downscale(result), dtype=np.float32, copy=True)
            alpha = small[..., 3:4]
            small[..., :3] = np.where(alpha > 1.0e-6, small[..., :3] / np.where(alpha > 1.0e-6, alpha, 1.0), 0.0)
            _set_preview(document, small)
            layer = active_layer(document)
            if layer is not None:
                update_thumbnail(layer.image)
                if layer.mask is not None:
                    update_thumbnail(layer.mask)
    except (*DATA_ERRORS, MemoryError) as exc:
        warn_once("image_layers.composite", "Could not merge the visible layers", exc)
        return False
    redraw_editors()
    return True


def update_all_thumbnails(document):
    for layer in document.bie_layers:
        update_thumbnail(layer.image)
        if layer.mask is not None:
            update_thumbnail(layer.mask)


def redraw_editors():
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


def stroke_ended():
    """A stroke or a pixel tool ended: lock alpha, then merge again."""
    for document in shown_documents():
        layer = active_layer(document)
        if layer is not None and layer.lock_alpha and layer.image is not None and not document.bie_edit_mask:
            restore_lock(layer.image)
        update_document(document)


def show_active_layer(document):
    """Show what is painted (active layer or its mask) in every editor showing
    ``document`` or one of its layers or masks."""
    target = painted_image(document)
    if target is None:
        return
    _STATE["syncing"] = True
    try:
        for area, space in image_spaces():
            image = getattr(space, "image", None)
            if image is None or image == target:
                continue
            if image == document and space.mode != "PAINT":
                continue  # an editor viewing the composite keeps it
            if document_for(image) == document:
                space.image = target
                area.tag_redraw()
    finally:
        _STATE["syncing"] = False


def _retire_image(image, replacement):
    """Show ``replacement`` where ``image`` (a layer or mask just taken out) was
    shown, then delete ``image`` when nothing else uses it."""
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
    _LOCKS.pop(image.name, None)
    render.forget_lock(image.name)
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
    if _STATE["syncing"]:
        return
    document = _owner_document(self)
    if document is not None:
        update_document(document, thumbnails=False)


def _on_lock_changed(self, _context):
    if self.image is None:
        return
    if self.lock_alpha:
        snapshot_lock(self.image)
    else:
        _LOCKS.pop(self.image.name, None)
        render.forget_lock(self.image.name)


def _on_name_changed(self, _context):
    document = _owner_document(self)
    if document is None:
        return
    for image, suffix in ((self.image, ""), (self.mask, " Mask")):
        if image is None:
            continue
        try:
            image.name = f"{document.name} · {self.name}{suffix}"
        except DATA_ERRORS:
            pass


def _on_active_changed(self, _context):
    if _STATE["syncing"]:
        return
    layer = active_layer(self)
    if layer is not None and layer.mask is None and self.bie_edit_mask:
        _STATE["syncing"] = True
        try:
            self.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
    if layer is not None and layer.lock_alpha and layer.image is not None:
        snapshot_lock(layer.image)
    show_active_layer(self)
    redraw_editors()


def _on_edit_mask_changed(self, _context):
    if _STATE["syncing"]:
        return
    show_active_layer(self)
    redraw_editors()


class BIE_ImageLayer(PropertyGroup):
    name: StringProperty(name="Name", default="Layer", update=_on_name_changed)
    image: PointerProperty(name="Image", type=bpy.types.Image)
    mask: PointerProperty(
        name="Mask", type=bpy.types.Image,
        description="Grayscale image: white shows the layer, black hides it",
    )
    visible: BoolProperty(name="Visible", description="Show the layer in the composite", default=True, update=_on_layer_changed)
    opacity: FloatProperty(
        name="Opacity", min=0.0, max=1.0, default=1.0, subtype="FACTOR", update=_on_layer_changed,
    )
    blend_mode: EnumProperty(
        name="Blend", description="How the layer mixes with the layers below",
        items=render.BLEND_MODES, default="NORMAL", update=_on_layer_changed,
    )
    clipping: BoolProperty(
        name="Clipping Mask",
        description="Show the layer only where the layer below it has pixels",
        default=False, update=_on_layer_changed,
    )
    lock_alpha: BoolProperty(
        name="Lock Alpha",
        description="Paint only where the layer already has pixels: strokes keep its transparency",
        default=False, update=_on_lock_changed,
    )
    use_mask: BoolProperty(name="Use Mask", description="Hide parts of the layer with its mask", default=True, update=_on_layer_changed)


# -- creating layers --------------------------------------------------------------------


def _new_layer_image(document, label, *, mask=False):
    width, height = int(document.size[0]), int(document.size[1])
    image = bpy.data.images.new(
        f"{document.name} · {label}", width, height,
        alpha=not mask, float_buffer=bool(document.is_float) and not mask,
    )
    image.alpha_mode = "STRAIGHT"
    try:
        if mask or editing.encoding(document) == "DATA":
            image.colorspace_settings.is_data = True
    except DATA_ERRORS:
        pass
    value = 1.0 if mask else 0.0
    image.pixels.foreach_set(np.full(width * height * 4, value, dtype=np.float32))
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
    layer.image = image
    layer.name = label
    last = len(document.bie_layers) - 1
    document.bie_layers.move(last, index)
    return document.bie_layers[index]


def start_document(document):
    """Give ``document`` its first layer: "Background", a copy of its pixels."""
    image = _new_layer_image(document, "Background")
    render.write_straight(image, render.read_straight(document))
    image.update()
    _STATE["syncing"] = True
    try:
        _insert_layer(document, image, "Background", 0)
        document.bie_layers_index = 0
        document.bie_edit_mask = False
    finally:
        _STATE["syncing"] = False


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
        document.bie_edit_mask = False
    finally:
        _STATE["syncing"] = False
    return document.bie_layers[index]


def set_active(document, index, *, mask=False):
    _STATE["syncing"] = True
    try:
        document.bie_layers_index = index
        document.bie_edit_mask = bool(mask and document.bie_layers[index].mask is not None)
    finally:
        _STATE["syncing"] = False
    layer = document.bie_layers[index]
    if layer.lock_alpha and layer.image is not None:
        snapshot_lock(layer.image)
    show_active_layer(document)
    redraw_editors()


# -- drawing the stack over the editor ------------------------------------------------


def _draw_stack():
    context = bpy.context
    space = getattr(context, "space_data", None)
    region = getattr(context, "region", None)
    image = getattr(space, "image", None)
    if image is None or region is None or has_layers(image):
        return  # nothing, or the document shows its own composite
    document = document_for(image)
    if document is None or tuple(image.size) != tuple(document.size):
        return
    viewport = gpu.state.viewport_get()
    try:
        texture = render.gpu_composite(document, lock_for)
        # Binding the merge buffers can leave their viewport behind.
        gpu.state.viewport_set(*viewport)
        mapping = editing.ViewMapping(region, document)
        width, height = mapping.width, mapping.height
        corners = [mapping.to_region(0, 0), mapping.to_region(width, 0), mapping.to_region(width, height), mapping.to_region(0, height)]
        render.draw_composite(texture, corners)
    except Exception as exc:  # noqa: BLE001 - GPU errors are plain Exception
        warn_once("image_layers.draw", "Could not draw the image layers", exc)


# -- watching strokes, editors and files ------------------------------------------------


def _painting():
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        try:
            operators = window.modal_operators
        except DATA_ERRORS:
            continue
        for operator in operators:
            if str(getattr(operator, "bl_idname", "")).upper().startswith(PAINTING_PREFIXES):
                return True
    return False


def _watch():
    """Write the composite when a stroke (or a pixel tool) ends."""
    try:
        painting = _painting()
        if _STATE["painting"] and not painting:
            stroke_ended()
        _STATE["painting"] = painting
    except DATA_ERRORS as exc:
        warn_once("image_layers.watch", "Could not follow the painting in the Image Editor", exc)
    return WATCH_INTERVAL


def _on_pixels_changed(image):
    if _STATE["painting"]:
        return  # the end of the modal tool merges
    document = document_for(image)
    if document is not None and document != image:
        stroke_ended()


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
    """Keep Paint off the composite, follow layers and masks picked from the
    image browser and open the Layers tab when an editor starts painting."""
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
            target = painted_image(image)
            if painting and target is not None:
                _STATE["syncing"] = True
                try:
                    space.image = target
                finally:
                    _STATE["syncing"] = False
            continue
        document, index, is_mask = find_owner(image)
        if document is None:
            continue
        if index != document.bie_layers_index or bool(is_mask) != bool(document.bie_edit_mask):
            set_active(document, index, mask=is_mask)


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
        refresh_locks(document)
        update_document(document, thumbnails=False)
        update_all_thumbnails(document)
    return None


@persistent
def bie_image_layers_load_post(*_args):
    _LOCKS.clear()
    _subscribe()
    schedule("image_layers.prime", _prime_spaces, first_interval=0.2)
    schedule("image_layers.load", _update_all, first_interval=0.3)


def _after_undo():
    for document in shown_documents():
        refresh_locks(document)
        update_document(document)
    return None


@persistent
def bie_image_layers_undo(*_args):
    schedule("image_layers.undo", _after_undo, first_interval=0.05)


@persistent
def bie_image_layers_save_pre(*_args):
    """Merge the composites and pack the layer and mask images into the .blend."""
    for document in _all_documents():
        update_document(document, thumbnails=False)
        for layer in document.bie_layers:
            for image in (layer.image, layer.mask):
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


class _ExistingLayerOperator(_LayerOperator):
    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document)


class BIE_OT_ImageLayerAdd(_LayerOperator, Operator):
    """Add a transparent layer above the active one. The first layer of an image also keeps its pixels as the Background layer"""

    bl_idname = "bie.image_layer_add"
    bl_label = "Add Layer"

    def execute(self, context):
        space, document = _context_document(context)
        add_layer(document)
        update_document(document)
        update_all_thumbnails(document)
        show_active_layer(document)
        if space.image == document and space.mode == "PAINT":
            space.image = painted_image(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerRemove(_ExistingLayerOperator, Operator):
    """Delete the active layer. Removing the last layer keeps the image as it is now"""

    bl_idname = "bie.image_layer_remove"
    bl_label = "Remove Layer"

    def execute(self, context):
        _space, document = _context_document(context)
        index = int(document.bie_layers_index)
        layer = document.bie_layers[index]
        images = (layer.image, layer.mask)
        _STATE["syncing"] = True
        try:
            document.bie_layers.remove(index)
            document.bie_layers_index = max(0, min(index, len(document.bie_layers) - 1))
            document.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
        replacement = painted_image(document) if has_layers(document) else document
        if has_layers(document):
            update_document(document)
        for image in images:
            _retire_image(image, replacement)
        show_active_layer(document)
        redraw_editors()
        return {"FINISHED"}


def move_layer(document, index, target):
    if not (0 <= index < len(document.bie_layers) and 0 <= target < len(document.bie_layers)) or index == target:
        return False
    _STATE["syncing"] = True
    try:
        document.bie_layers.move(index, target)
        document.bie_layers_index = target
    finally:
        _STATE["syncing"] = False
    return True


class BIE_OT_ImageLayerMove(_ExistingLayerOperator, Operator):
    """Move the active layer up or down in the stack"""

    bl_idname = "bie.image_layer_move"
    bl_label = "Move Layer"

    direction: EnumProperty(items=(("UP", "Up", ""), ("DOWN", "Down", "")), name="Direction")

    def execute(self, context):
        _space, document = _context_document(context)
        index = int(document.bie_layers_index)
        if not move_layer(document, index, index - 1 if self.direction == "UP" else index + 1):
            return {"CANCELLED"}
        update_document(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerDrag(_ExistingLayerOperator, Operator):
    """Drag to move the layer in the list"""

    bl_idname = "bie.image_layer_drag"
    bl_label = "Drag Layer"
    bl_options = {"REGISTER", "UNDO", "INTERNAL", "BLOCKING"}

    index: IntProperty(name="Layer", default=-1, options={"SKIP_SAVE"})

    def invoke(self, context, event):
        _space, document = _context_document(context)
        if document is None or not 0 <= self.index < len(document.bie_layers):
            return {"CANCELLED"}
        self._document_name = document.name
        self._original = [layer.image.name if layer.image else "" for layer in document.bie_layers]
        self._original_index = int(document.bie_layers_index)
        self._anchor = int(event.mouse_y)
        try:
            ui_scale = float(context.preferences.system.ui_scale)
        except DATA_ERRORS:
            ui_scale = 1.0
        self._step = max(8, int(round(20.0 * ui_scale)))
        self._moved = False
        if self.index != document.bie_layers_index:
            set_active(document, self.index)
        context.window.cursor_modal_set("SCROLL_Y")
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _document(self):
        return bpy.data.images.get(self._document_name)

    def _finish(self, context):
        context.window.cursor_modal_restore()
        document = self._document()
        if document is not None:
            update_document(document)
        redraw_editors()

    def modal(self, context, event):
        document = self._document()
        if document is None:
            context.window.cursor_modal_restore()
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE":
            delta = int(event.mouse_y) - self._anchor
            while abs(delta) >= self._step:
                index = int(document.bie_layers_index)
                target = index - 1 if delta > 0 else index + 1  # up the screen = up the stack
                if not move_layer(document, index, target):
                    self._anchor = int(event.mouse_y)
                    break
                self._moved = True
                self._anchor += self._step if delta > 0 else -self._step
                delta = int(event.mouse_y) - self._anchor
            redraw_editors()
            return {"RUNNING_MODAL"}
        if event.type in {"ESC", "RIGHTMOUSE"}:
            # Back to the order the drag started from.
            for position, name in enumerate(self._original):
                current = next((i for i, layer in enumerate(document.bie_layers) if layer.image and layer.image.name == name), -1)
                if current >= 0 and current != position:
                    _STATE["syncing"] = True
                    try:
                        document.bie_layers.move(current, position)
                    finally:
                        _STATE["syncing"] = False
            _STATE["syncing"] = True
            try:
                document.bie_layers_index = self._original_index
            finally:
                _STATE["syncing"] = False
            self._finish(context)
            return {"CANCELLED"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            self._finish(context)
            return {"FINISHED"} if self._moved else {"CANCELLED"}
        return {"RUNNING_MODAL"}


class BIE_OT_ImageLayerEdit(_ExistingLayerOperator, Operator):
    """Paint this layer, or its mask"""

    bl_idname = "bie.image_layer_edit"
    bl_label = "Edit Layer"
    bl_options = {"REGISTER", "INTERNAL"}

    index: IntProperty(name="Layer", default=-1, options={"SKIP_SAVE"})
    mask: BoolProperty(name="Mask", default=False, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        if properties.mask:
            return "Paint the mask of this layer: white shows the layer, black hides it"
        return "Paint this layer"

    def execute(self, context):
        _space, document = _context_document(context)
        if not 0 <= self.index < len(document.bie_layers):
            return {"CANCELLED"}
        set_active(document, self.index, mask=self.mask)
        return {"FINISHED"}


class BIE_OT_ImageLayerClipping(_ExistingLayerOperator, Operator):
    """Clipping Mask: show the layer only where the layer below it has pixels"""

    bl_idname = "bie.image_layer_clipping"
    bl_label = "Clipping Mask"

    index: IntProperty(name="Layer", default=-1, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        _space, document = _context_document(context)
        if document is None or not 0 <= properties.index < len(document.bie_layers):
            return cls.__doc__
        if properties.index >= len(document.bie_layers) - 1:
            return "Clipping Mask: there is no layer below to clip on"
        layer = document.bie_layers[properties.index]
        below = document.bie_layers[properties.index + 1]
        state = "on" if layer.clipping else "off"
        return f"Clipping Mask ({state}): clip \"{layer.name}\" on \"{below.name}\""

    def execute(self, context):
        _space, document = _context_document(context)
        if not 0 <= self.index < len(document.bie_layers) - 1:
            self.report({"WARNING"}, "There is no layer below to clip on")
            return {"CANCELLED"}
        layer = document.bie_layers[self.index]
        layer.clipping = not layer.clipping
        return {"FINISHED"}


class BIE_OT_ImageLayerDuplicate(_ExistingLayerOperator, Operator):
    """Copy the active layer (and its mask) above it"""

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
        image = source.image.copy()
        image.name = f"{document.name} · {label}"
        mask = None
        if source.mask is not None:
            mask = source.mask.copy()
            mask.name = f"{document.name} · {label} Mask"
        index = int(document.bie_layers_index)
        _STATE["syncing"] = True
        try:
            layer = _insert_layer(document, image, label, index)
            for name in ("opacity", "visible", "blend_mode", "clipping", "lock_alpha", "use_mask"):
                setattr(layer, name, getattr(source, name))
            layer.mask = mask
            document.bie_layers_index = index
            document.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
        if layer.lock_alpha:
            snapshot_lock(layer.image)
        update_document(document)
        update_all_thumbnails(document)
        show_active_layer(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerMergeDown(_ExistingLayerOperator, Operator):
    """Merge the active layer into the layer below it, with its blend mode, opacity, mask and clipping"""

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
        size = tuple(document.size)
        # The layer below keeps its own blend mode, opacity and mask; the
        # active layer is merged into its pixels the way it shows on it.
        below = render.read_straight(lower.image)
        result = np.array(below, dtype=np.float32, copy=True)
        result[..., :3] *= result[..., 3:4]
        if upper.visible:
            source = render.read_straight(upper.image)
            alpha = source[..., 3] * np.float32(upper.opacity)
            upper_mask = render.layer_mask(upper, size)
            if upper_mask is not None:
                alpha = alpha * render.mask_values(upper_mask)
            if upper.clipping:
                alpha = alpha * below[..., 3]
            render.merge_step(result, source, alpha, upper.blend_mode)
        render.write_premultiplied(lower.image, result)
        lower.image.update()
        images = (upper.image, upper.mask)
        _STATE["syncing"] = True
        try:
            document.bie_layers.remove(index)
            document.bie_layers_index = index
            document.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
        merged = document.bie_layers[index]
        if merged.lock_alpha:
            snapshot_lock(merged.image)
        update_document(document)
        for image in images:
            _retire_image(image, merged.image)
        show_active_layer(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerMaskAdd(_ExistingLayerOperator, Operator):
    """Add a white mask to the active layer and paint it: black hides the layer, white shows it"""

    bl_idname = "bie.image_layer_mask_add"
    bl_label = "Add Mask"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        return layer is not None and layer.mask is None

    def execute(self, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        _STATE["syncing"] = True
        try:
            layer.mask = _new_layer_image(document, f"{layer.name} Mask", mask=True)
            layer.use_mask = True
        finally:
            _STATE["syncing"] = False
        set_active(document, int(document.bie_layers_index), mask=True)
        update_document(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerMaskRemove(_ExistingLayerOperator, Operator):
    """Delete the mask of the active layer"""

    bl_idname = "bie.image_layer_mask_remove"
    bl_label = "Delete Mask"

    apply: BoolProperty(name="Apply", description="Keep the mask's effect in the layer's pixels", default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        return layer is not None and layer.mask is not None

    def execute(self, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        mask = layer.mask
        if self.apply and layer.use_mask and _usable(layer, document) and tuple(mask.size) == tuple(document.size):
            pixels = editing.read_pixels(layer.image)
            pixels[..., 3] *= render.mask_values(mask)
            editing.write_pixels(layer.image, pixels)
            layer.image.update()
        _STATE["syncing"] = True
        try:
            layer.mask = None
            document.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
        if layer.lock_alpha:
            snapshot_lock(layer.image)
        update_document(document)
        _retire_image(mask, layer.image)
        show_active_layer(document)
        return {"FINISHED"}


class BIE_OT_ImageLayersFlatten(_ExistingLayerOperator, Operator):
    """Keep the visible layers merged in the image and delete the layers"""

    bl_idname = "bie.image_layers_flatten"
    bl_label = "Flatten Image"

    def execute(self, context):
        _space, document = _context_document(context)
        update_document(document, thumbnails=False)
        images = []
        for layer in document.bie_layers:
            images.extend(image for image in (layer.image, layer.mask) if image is not None)
        _STATE["syncing"] = True
        try:
            document.bie_layers.clear()
            document.bie_layers_index = 0
            document.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
        for image in images:
            _retire_image(image, document)
        redraw_editors()
        return {"FINISHED"}


class BIE_OT_ImageLayersShowComposite(_ExistingLayerOperator, Operator):
    """Show the merged image (the sum of the visible layers) in this editor, in View mode. Pick a layer to paint again"""

    bl_idname = "bie.image_layers_show_composite"
    bl_label = "Show Composite"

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


class BIE_OT_ImageLayersPaint(_ExistingLayerOperator, Operator):
    """Paint the active layer in this editor"""

    bl_idname = "bie.image_layers_paint"
    bl_label = "Paint Layer"

    def execute(self, context):
        space, document = _context_document(context)
        _STATE["syncing"] = True
        try:
            space.image = painted_image(document)
            space.mode = "PAINT"
        finally:
            _STATE["syncing"] = False
        return {"FINISHED"}


# -- interface --------------------------------------------------------------------------


class BIE_UL_image_layers(UIList):
    """The layers in the style of Frame By Plane's layer list: grip, Clipping
    Mask, thumbnail, name, mask, blend badge, Lock Alpha and visibility."""

    bl_idname = "BIE_UL_image_layers"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        document = data
        editing_mask = bool(document.bie_edit_mask) and index == document.bie_layers_index
        row = layout.row(align=True)

        left = row.row(align=True)
        left.operator(BIE_OT_ImageLayerDrag.bl_idname, text="", icon="GRIP_V", emboss=False).index = index
        clip = left.row(align=True)
        clip.enabled = index < len(document.bie_layers) - 1
        clip.operator(
            BIE_OT_ImageLayerClipping.bl_idname, text="", emboss=False,
            **clipping_mask_icon_kwargs(bool(item.clipping)),
        ).index = index

        image = item.image
        thumb = left.row(align=True)
        thumb.active = bool(item.visible)
        if image is not None:
            op = thumb.operator(
                BIE_OT_ImageLayerEdit.bl_idname, text="", icon_value=layout.icon(image),
                emboss=not editing_mask and index == document.bie_layers_index and item.mask is not None,
            )
            op.index = index
        else:
            thumb.label(text="", icon="ERROR")

        name = row.row(align=True)
        name.active = bool(item.visible)
        name.prop(item, "name", text="", emboss=False)

        right = row.row(align=True)
        right.alignment = "RIGHT"
        if item.mask is not None:
            mask_cell = right.row(align=True)
            mask_cell.active = bool(item.use_mask)
            op = mask_cell.operator(
                BIE_OT_ImageLayerEdit.bl_idname, text="", icon_value=layout.icon(item.mask), emboss=editing_mask,
            )
            op.index = index
            op.mask = True
        badge = render.BLEND_SHORT.get(item.blend_mode)
        if badge or item.opacity < 1.0:
            info = right.row(align=True)
            info.active = bool(item.visible)
            text = " ".join(part for part in (badge, f"{round(item.opacity * 100)}%" if item.opacity < 1.0 else "") if part)
            info.label(text=text)
        right.prop(
            item, "lock_alpha", text="", emboss=False,
            icon="TEXTURE" if item.lock_alpha else "IMAGE_ALPHA",
        )
        right.prop(item, "visible", text="", emboss=False, icon="HIDE_OFF" if item.visible else "HIDE_ON")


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
        if has_layers(document):
            if space.image == document:
                row.operator(BIE_OT_ImageLayersPaint.bl_idname, text="", icon="BRUSH_DATA")
            else:
                row.operator(BIE_OT_ImageLayersShowComposite.bl_idname, text="", icon="IMAGE_RGB_ALPHA")
        sub = box.row()
        sub.scale_y = 0.8
        if has_layers(document):
            sub.label(text="Composite of the visible layers")
        else:
            sub.label(text="No layers yet: + keeps this image as Background")

        layer = active_layer(document)
        if layer is not None:
            column = layout.column(align=True)
            column.prop(layer, "blend_mode", text="")
            column.prop(layer, "opacity", slider=True)

        row = layout.row()
        row.template_list(
            BIE_UL_image_layers.bl_idname, "", document, "bie_layers", document, "bie_layers_index",
            rows=6, sort_lock=True,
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

        if layer is None:
            return
        if not _usable(layer, document):
            layout.label(text="This layer is not the size of the image", icon="ERROR")
        row = layout.row(align=True)
        row.prop(layer, "lock_alpha", toggle=True, icon="TEXTURE")
        clip = row.row(align=True)
        clip.enabled = int(document.bie_layers_index) < len(document.bie_layers) - 1
        clip.prop(layer, "clipping", toggle=True, **clipping_mask_icon_kwargs(bool(layer.clipping)))

        box = layout.box()
        if layer.mask is None:
            box.operator(BIE_OT_ImageLayerMaskAdd.bl_idname, icon="MOD_MASK")
        else:
            row = box.row(align=True)
            row.prop(layer, "use_mask", text="Mask", toggle=True, icon="MOD_MASK")
            row.prop(document, "bie_edit_mask", text="Edit", toggle=True, icon="BRUSH_DATA")
            row = box.row(align=True)
            row.operator(BIE_OT_ImageLayerMaskRemove.bl_idname, text="Apply", icon="CHECKMARK").apply = True
            row.operator(BIE_OT_ImageLayerMaskRemove.bl_idname, text="Delete", icon="TRASH").apply = False
        layout.operator(BIE_OT_ImageLayersFlatten.bl_idname, icon="IMAGE_DATA")


class BIE_PT_image_layer_tools(Panel):
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = PANEL_CATEGORY
    bl_label = "Filters and Adjustments"
    bl_order = 1

    @classmethod
    def poll(cls, context):
        return getattr(context.space_data, "type", "") == "IMAGE_EDITOR" and getattr(context.space_data, "image", None) is not None

    def draw(self, context):
        from . import image_filters

        image_filters.draw_panel_buttons(self.layout)


classes = (
    BIE_ImageLayer,
    BIE_OT_ImageLayerAdd,
    BIE_OT_ImageLayerRemove,
    BIE_OT_ImageLayerMove,
    BIE_OT_ImageLayerDrag,
    BIE_OT_ImageLayerEdit,
    BIE_OT_ImageLayerClipping,
    BIE_OT_ImageLayerDuplicate,
    BIE_OT_ImageLayerMergeDown,
    BIE_OT_ImageLayerMaskAdd,
    BIE_OT_ImageLayerMaskRemove,
    BIE_OT_ImageLayersFlatten,
    BIE_OT_ImageLayersShowComposite,
    BIE_OT_ImageLayersPaint,
    BIE_UL_image_layers,
    BIE_PT_image_layers,
    BIE_PT_image_layer_tools,
)

_PROPERTIES = ("bie_layers", "bie_layers_index", "bie_edit_mask")


def register():
    register_classes(classes)
    bpy.types.Image.bie_layers = CollectionProperty(type=BIE_ImageLayer)
    bpy.types.Image.bie_layers_index = IntProperty(name="Active Layer", min=0, default=0, update=_on_active_changed)
    bpy.types.Image.bie_edit_mask = BoolProperty(
        name="Edit Mask", description="Paint the mask of the active layer instead of its pixels",
        default=False, update=_on_edit_mask_changed,
    )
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
    render.free()
    for handlers, callback in (
        (bpy.app.handlers.load_post, bie_image_layers_load_post),
        (bpy.app.handlers.save_pre, bie_image_layers_save_pre),
        (bpy.app.handlers.undo_post, bie_image_layers_undo),
        (bpy.app.handlers.redo_post, bie_image_layers_undo),
    ):
        remove_handlers_by_name(handlers, callback.__name__)
    editing.remove_pixels_listener(_on_pixels_changed)
    _LOCKS.clear()
    _OPENED_SPACES.clear()
    unregister_type_properties(bpy.types.Image, _PROPERTIES)
    unregister_classes(classes)
