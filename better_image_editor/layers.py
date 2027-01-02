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

import time
import uuid

import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Menu, Operator, Panel, PropertyGroup, UIList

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
# While a stroke goes on, the image (seen by materials and the 3D View) and the
# layer thumbnail are merged again this often.
LIVE_INTERVAL = 0.25
THUMBNAIL_SIZE = 96

_MSGBUS_OWNER = object()
_HANDLER = {"handle": None}
_STATE = {"painting": False, "syncing": False, "select_tool": None, "live_at": 0.0}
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
    """What the editors paint for ``document``: the active layer or its mask
    (nothing for a group)."""
    layer = active_layer(document)
    if layer is None or is_group(layer):
        return None
    if document.bie_edit_mask and layer.mask is not None:
        return layer.mask
    return layer.image


# -- groups -----------------------------------------------------------------------------
#
# A group is an item of the list with no image (``kind`` GROUP). Its layers
# follow it in the list and name it in ``parent`` (the group's ``uid``). Groups
# hold layers, not other groups.

is_group = render.is_group


def ensure_uid(layer):
    if not layer.uid:
        layer.uid = uuid.uuid4().hex[:12]
    return layer.uid


def group_of(document, layer):
    """Index of the group ``layer`` is in, else -1."""
    parent = str(layer.parent or "")
    if not parent or is_group(layer):
        return -1
    for index, item in enumerate(document.bie_layers):
        if is_group(item) and item.uid == parent:
            return index
    return -1


def group_end(document, index):
    """Index past the last layer of the group at ``index`` (``index + 1`` for a
    layer or an empty group)."""
    layers = document.bie_layers
    end = index + 1
    if not is_group(layers[index]):
        return end
    uid = layers[index].uid
    while end < len(layers) and not is_group(layers[end]) and layers[end].parent == uid:
        end += 1
    return end


def unit_start(document, index):
    """First index of what moves as one with the item at ``index`` seen from
    outside a group: the group's header for a layer in a group."""
    group = group_of(document, document.bie_layers[index])
    return group if group >= 0 else index


def _reorder(document, order):
    """Put the items in ``order`` (a list of their current indices)."""
    current = list(range(len(document.bie_layers)))
    for position, original in enumerate(order):
        where = current.index(original)
        if where != position:
            document.bie_layers.move(where, position)
            current.insert(position, current.pop(where))


def move_step(document, index, direction):
    """Move the item at ``index`` one step up (-1) or down (+1), into and out
    of groups. Returns its new index, or -1 when it cannot move."""
    layers = document.bie_layers
    count = len(layers)
    item = layers[index]
    if is_group(item):
        end = group_end(document, index)
        block = list(range(index, end))
        if direction < 0:
            if index == 0:
                return -1
            start = unit_start(document, index - 1)
            order = list(range(start)) + block + list(range(start, index)) + list(range(end, count))
            _reorder(document, order)
            return start
        if end >= count:
            return -1
        next_end = group_end(document, unit_start(document, end))
        order = list(range(index)) + list(range(end, next_end)) + block + list(range(next_end, count))
        _reorder(document, order)
        return index + (next_end - end)
    group = group_of(document, item)
    if direction < 0:
        if index == 0:
            return -1
        above = layers[index - 1]
        if group >= 0:
            if index - 1 == group:
                item.parent = ""  # out of the group, above it
                document.bie_layers.move(index, index - 1)
                return index - 1
            document.bie_layers.move(index, index - 1)
            return index - 1
        above_group = index - 1 if is_group(above) else group_of(document, above)
        if above_group >= 0:
            header = layers[above_group]
            if header.collapsed:
                document.bie_layers.move(index, above_group)  # over a closed group
                return above_group
            item.parent = ensure_uid(header)  # into the group, as its last layer
            return index
        document.bie_layers.move(index, index - 1)
        return index - 1
    if group >= 0:
        if index + 1 < count and not is_group(layers[index + 1]) and layers[index + 1].parent == item.parent:
            document.bie_layers.move(index, index + 1)
            return index + 1
        item.parent = ""  # out of the group, below it
        return index
    if index + 1 >= count:
        return -1
    below = layers[index + 1]
    if is_group(below):
        if below.collapsed:
            end = group_end(document, index + 1)
            document.bie_layers.move(index, end - 1)  # under a closed group
            return end - 1
        item.parent = ensure_uid(below)  # into the group, as its first layer
        document.bie_layers.move(index, index + 1)
        return index + 1
    document.bie_layers.move(index, index + 1)
    return index + 1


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


# Image session_uid (it survives a rename and Undo) -> pixels a locked layer keeps.
_FROZEN = {}


def is_locked(document, layer):
    """Whether ``layer`` is locked, itself or through its group."""
    if layer is None:
        return False
    if layer.locked:
        return True
    group = group_of(document, layer) if document is not None else -1
    return group >= 0 and bool(document.bie_layers[group].locked)


def _forget_frozen(document, layer):
    """Take new copies of ``layer`` (and of the layers in a group)."""
    for item in document.bie_layers:
        if item == layer or (is_group(layer) and item.parent and item.parent == layer.uid):
            for image in (item.image, item.mask):
                if image is not None:
                    _FROZEN.pop(image.session_uid, None)


def refresh_frozen(document):
    for layer in document.bie_layers:
        for image in (layer.image, layer.mask):
            if image is None:
                continue
            if is_locked(document, layer):
                if image.session_uid not in _FROZEN:
                    try:
                        _FROZEN[image.session_uid] = np.array(editing.read_pixels(image), copy=True)
                    except (*DATA_ERRORS, MemoryError) as exc:
                        warn_once("image_layers.freeze", "Could not lock a layer", exc)
            else:
                _FROZEN.pop(image.session_uid, None)


def restore_frozen(image):
    """Take back a stroke on a locked layer."""
    frozen = _FROZEN.get(getattr(image, "session_uid", None))
    if frozen is None:
        return False
    try:
        pixels = editing.read_pixels(image)
        if pixels.shape != frozen.shape or np.array_equal(pixels, frozen):
            return False
        editing.write_pixels(image, frozen)
        image.update()
    except (*DATA_ERRORS, MemoryError) as exc:
        warn_once("image_layers.unfreeze", "Could not keep a locked layer", exc)
        return False
    return True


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


def _set_preview(image, straight, opaque=False):
    try:
        preview = image.preview_ensure()
        height, width = straight.shape[:2]
        values = np.clip(straight, 0.0, 1.0)
        if opaque:
            # Layer thumbnails show their colors without the alpha.
            values = np.array(values, dtype=np.float32, copy=True)
            values[..., 3] = 1.0
        flat = np.ascontiguousarray(values, dtype=np.float32).ravel()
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


# Callables ``hook(document)`` run before every merge (Layer Styles redraw
# their layers from the layers they follow).
BEFORE_COMPOSITE = []


def update_document(document, thumbnails=True):
    """Write the composite of the visible layers into ``document``."""
    if not has_layers(document) or not supports_layers(document):
        return False
    for hook in tuple(BEFORE_COMPOSITE):
        try:
            hook(document)
        except (*DATA_ERRORS, MemoryError) as exc:
            warn_once("image_layers.before_composite", "Could not update a layer style", exc)
    try:
        result = composite_pixels(document)
        # The thumbnail first: the composite is then written without a copy.
        small = render.unpremultiply(np.array(_downscale(result), dtype=np.float32, copy=True)) if thumbnails else None
        render.write_premultiplied(document, result, copy=False)
        document.update()
        if thumbnails:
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


def text_protected(document, layer):
    """A text layer's pixels come from its text (its mask can be painted)."""
    return layer is not None and layer.is_text and not document.bie_edit_mask


def _tell(message):
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None or bpy.app.background:
        return

    def draw(menu, _context):
        menu.layout.label(text=message)

    try:
        wm.popup_menu(draw, title="Layers", icon="INFO")
    except (*DATA_ERRORS, TypeError):
        pass


def stroke_ended():
    """A stroke or a pixel tool ended: lock alpha, then merge again."""
    for document in shown_documents():
        layer = active_layer(document)
        if is_locked(document, layer):
            if restore_frozen(painted_image(document)):
                _tell("The layer is locked: unlock it to paint")
        elif text_protected(document, layer):
            before = np.array(editing.read_pixels(layer.image), copy=True) if _usable(layer, document) else None
            update_text_layer(document, layer)
            if before is not None and not np.array_equal(before, editing.read_pixels(layer.image)):
                _tell("Text layers cannot be painted: Rasterize Text first")
        elif layer is not None and layer.lock_alpha and layer.image is not None and not document.bie_edit_mask:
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
    shown. The image itself stays in memory without users: Undo brings its layer
    back with its pixels (a deleted image would come back black, its pixels
    lost), and the file does not keep it when saved."""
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
            old = image.name
            image.name = f"{document.name} · {self.name}{suffix}"
            lock = _LOCKS.pop(old, None)
            render.forget_lock(old)
            if lock is not None:
                lock.key = image.name
                _LOCKS[image.name] = lock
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


def update_text_layer(document, layer):
    """Draw a text layer's text into its image again."""
    if not layer.is_text or not _usable(layer, document):
        return False
    if bpy.app.background:
        warn_once("image_layers.text_background", "Text layers are drawn on the GPU: not without a window")
        return False
    try:
        pixels = render.render_text(
            tuple(document.size), layer.text, font_path=layer.text_font, text_size=layer.text_size,
            color=tuple(layer.text_color), center=(layer.text_x, layer.text_y),
            align=layer.text_align, line_spacing=layer.line_spacing,
        )
        render.write_premultiplied(layer.image, pixels)
        layer.image.update()
    except (*DATA_ERRORS, MemoryError, Exception) as exc:  # noqa: BLE001 - GPU errors are plain Exception
        warn_once("image_layers.text", "Could not draw the text layer", exc)
        return False
    return True


def _on_text_changed(self, _context):
    if _STATE["syncing"]:
        return
    document = _owner_document(self)
    if document is None:
        return
    if update_text_layer(document, self):
        update_document(document, thumbnails=False)
        update_thumbnail(self.image)


def _on_locked_changed(self, _context):
    document = _owner_document(self)
    if document is None:
        return
    _forget_frozen(document, self)
    refresh_frozen(document)
    redraw_editors()


def _on_collapsed_changed(self, _context):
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
    locked: BoolProperty(
        name="Lock", description="Protect the layer (or the group's layers) from changes: strokes on it are taken back",
        default=False, update=_on_locked_changed,
    )
    # Groups
    kind: EnumProperty(
        name="Kind", items=(("LAYER", "Layer", "A layer with its own pixels"), ("GROUP", "Group", "A folder of layers")),
        default="LAYER",
    )
    uid: StringProperty(name="Identifier", default="")
    parent: StringProperty(name="Group", description="The group the layer is in", default="")
    collapsed: BoolProperty(name="Collapsed", description="Hide the layers of the group in the list", default=False, update=_on_collapsed_changed)
    # Text layers
    is_text: BoolProperty(name="Text Layer", description="The layer's pixels are drawn from its text", default=False)
    text: StringProperty(name="Text", description="The text of the layer. Type \\n for a new line", default="Text", update=_on_text_changed)
    text_size: IntProperty(name="Size", description="Height of the letters in pixels", min=1, soft_max=1000, default=64, subtype="PIXEL", update=_on_text_changed)
    text_color: FloatVectorProperty(
        name="Color", subtype="COLOR_GAMMA", size=4, min=0.0, max=1.0, default=(0.0, 0.0, 0.0, 1.0), update=_on_text_changed,
    )
    text_font: StringProperty(name="Font", description="Font file (empty: Blender's font)", subtype="FILE_PATH", default="", update=_on_text_changed)
    text_x: FloatProperty(name="X", description="Center of the text, from the left edge", min=-1.0, max=2.0, soft_min=0.0, soft_max=1.0, default=0.5, subtype="FACTOR", update=_on_text_changed)
    text_y: FloatProperty(name="Y", description="Center of the text, from the bottom edge", min=-1.0, max=2.0, soft_min=0.0, soft_max=1.0, default=0.5, subtype="FACTOR", update=_on_text_changed)
    text_align: EnumProperty(
        name="Align", items=(("LEFT", "Left", "", "ALIGN_LEFT", 0), ("CENTER", "Center", "", "ALIGN_CENTER", 1), ("RIGHT", "Right", "", "ALIGN_RIGHT", 2)),
        default="CENTER", update=_on_text_changed,
    )
    line_spacing: FloatProperty(name="Line Spacing", min=0.5, max=4.0, default=1.2, update=_on_text_changed)


# -- creating layers --------------------------------------------------------------------


TEXT_PROPERTIES = ("is_text", "text", "text_size", "text_color", "text_font", "text_x", "text_y", "text_align", "line_spacing")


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
    layer.uid = uuid.uuid4().hex[:12]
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
        background = _insert_layer(document, image, "Background", 0)
        background.locked = True  # paint on the layers above it
        document.bie_layers_index = 0
        document.bie_edit_mask = False
    finally:
        _STATE["syncing"] = False


def add_layer(document, label="Layer"):
    """A transparent layer above the active one: inside the active group, as
    its first layer, or in the group of the active layer."""
    if not has_layers(document):
        start_document(document)
    index = int(document.bie_layers_index)
    current = document.bie_layers[index]
    parent = ""
    if is_group(current):
        parent = ensure_uid(current)
        index += 1
    elif group_of(document, current) >= 0:
        parent = current.parent
    label = _unique_label(document, label)
    image = _new_layer_image(document, label)
    _STATE["syncing"] = True
    try:
        layer = _insert_layer(document, image, label, index)
        layer.parent = parent
        if parent:
            document.bie_layers[group_of(document, layer)].collapsed = False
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


def select_layer_pixels(image):
    """Select the pixels of the layer ``image`` (its alpha bounds), so the
    selection gizmo moves, scales and rotates them. False when it is empty."""
    from . import raster, selection

    try:
        pixels = editing.read_pixels(image)
    except (*DATA_ERRORS, MemoryError):
        return False
    box = raster.mask_box(pixels[..., 3] > 1.0e-4)
    if box is None:
        return False
    x0, y0, x1, y1 = box
    selection.set_selection(image, [("ADD", selection.box_polygon((float(x0), float(y0)), (float(x1), float(y1))))])
    return True


def _select_tool_layer():
    """(tool, layer image) when an editor paints a layer with a select tool."""
    from . import selection

    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        try:
            tool = window.workspace.tools.from_space_image_mode("PAINT", create=False)
        except (*DATA_ERRORS, TypeError):
            continue
        idname = getattr(tool, "idname", "")
        if idname not in selection.SELECT_TOOL_IDS:
            continue
        for area in tuple(getattr(window.screen, "areas", ()) or ()):
            if area.type != "IMAGE_EDITOR":
                continue
            space = area.spaces.active
            image = getattr(space, "image", None)
            if space.mode != "PAINT" or image is None or has_layers(image):
                continue
            document, _index, is_mask = find_owner(image)
            if document is not None and not is_mask:
                return idname, image, area
    return None


def _follow_select_tool():
    """Picking a select tool (or another layer while one is picked) shows the
    gizmo of the active layer: its pixels get selected, unless something is."""
    from . import selection

    found = _select_tool_layer()
    key = (found[0], found[1].name) if found else None
    if key == _STATE["select_tool"]:
        return
    _STATE["select_tool"] = key
    if found is None:
        return
    _idname, image, area = found
    if selection.selection(None, image) is not None:
        return
    if select_layer_pixels(image):
        area.tag_redraw()


def _live_update():
    """Merge again while painting, so the image and the thumbnail follow the stroke."""
    now = time.monotonic()
    if now - _STATE["live_at"] < LIVE_INTERVAL:
        return
    _STATE["live_at"] = now
    for document in shown_documents():
        layer = active_layer(document)
        if layer is None or is_locked(document, layer) or text_protected(document, layer):
            continue
        update_document(document, thumbnails=False)
        update_thumbnail(painted_image(document))


def _watch():
    """Write the composite when a stroke (or a pixel tool) ends."""
    try:
        painting = _painting()
        if _STATE["painting"] and not painting:
            stroke_ended()
        elif painting:
            _live_update()
        _STATE["painting"] = painting
        if not painting:
            _follow_select_tool()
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
    _FROZEN.clear()
    for document in _all_documents():
        refresh_locks(document)
        refresh_frozen(document)
        update_document(document, thumbnails=False)
        update_all_thumbnails(document)
    return None


@persistent
def bie_image_layers_load_post(*_args):
    _LOCKS.clear()
    # Their GPU textures too: kept by image name, they would stay in video
    # memory until an image of the same name locked its alpha again.
    render.forget_all_locks()
    _subscribe()
    schedule("image_layers.prime", _prime_spaces, first_interval=0.2)
    schedule("image_layers.load", _update_all, first_interval=0.3)


def _after_undo():
    # Undo changes pixels and locks: what locked layers keep is what is there now.
    _FROZEN.clear()
    for document in _all_documents():
        refresh_frozen(document)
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
    """Delete the active layer, or the active group and its layers. Removing the last layer keeps the image as it is now"""

    bl_idname = "bie.image_layer_remove"
    bl_label = "Remove Layer"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document) and not is_locked(document, active_layer(document))

    def execute(self, context):
        _space, document = _context_document(context)
        index = int(document.bie_layers_index)
        end = group_end(document, index)
        images = []
        for layer in document.bie_layers[index:end]:
            images.extend(image for image in (layer.image, layer.mask) if image is not None)
        _STATE["syncing"] = True
        try:
            for position in reversed(range(index, end)):
                document.bie_layers.remove(position)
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


def move_layer(document, index, direction):
    """Move the item at ``index`` one step up (-1) or down (+1), into and out
    of groups, and keep it active."""
    if not 0 <= index < len(document.bie_layers):
        return False
    _STATE["syncing"] = True
    try:
        target = move_step(document, index, direction)
        if target >= 0:
            document.bie_layers_index = target
    finally:
        _STATE["syncing"] = False
    return target >= 0


class BIE_OT_ImageLayerMove(_ExistingLayerOperator, Operator):
    """Move the active layer up or down in the stack, into and out of groups"""

    bl_idname = "bie.image_layer_move"
    bl_label = "Move Layer"

    direction: EnumProperty(items=(("UP", "Up", ""), ("DOWN", "Down", "")), name="Direction")

    def execute(self, context):
        _space, document = _context_document(context)
        index = int(document.bie_layers_index)
        if not move_layer(document, index, -1 if self.direction == "UP" else 1):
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
        self._original = [(ensure_uid(layer), layer.parent) for layer in document.bie_layers]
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
                # Up the screen = up the stack.
                if not move_layer(document, index, -1 if delta > 0 else 1):
                    self._anchor = int(event.mouse_y)
                    break
                self._moved = True
                self._anchor += self._step if delta > 0 else -self._step
                delta = int(event.mouse_y) - self._anchor
            redraw_editors()
            return {"RUNNING_MODAL"}
        if event.type in {"ESC", "RIGHTMOUSE"}:
            # Back to the order the drag started from.
            _STATE["syncing"] = True
            try:
                for position, (uid, parent) in enumerate(self._original):
                    current = next((i for i, layer in enumerate(document.bie_layers) if layer.uid == uid), -1)
                    if current >= 0 and current != position:
                        document.bie_layers.move(current, position)
                    if current >= 0:
                        document.bie_layers[position].parent = parent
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
        if properties.index >= len(document.bie_layers) - 1 or is_group(document.bie_layers[properties.index]):
            return "Clipping Mask: there is no layer below to clip on"
        layer = document.bie_layers[properties.index]
        below = document.bie_layers[properties.index + 1]
        state = "on" if layer.clipping else "off"
        return f"Clipping Mask ({state}): clip \"{layer.name}\" on \"{below.name}\""

    def execute(self, context):
        _space, document = _context_document(context)
        if not 0 <= self.index < len(document.bie_layers) - 1 or is_group(document.bie_layers[self.index]):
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
            for name in ("opacity", "visible", "blend_mode", "clipping", "lock_alpha", "use_mask", "parent", *TEXT_PROPERTIES):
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
        if not has_layers(document):
            return False
        index = int(document.bie_layers_index)
        if index >= len(document.bie_layers) - 1:
            return False
        upper, lower = document.bie_layers[index], document.bie_layers[index + 1]
        if is_locked(document, upper) or is_locked(document, lower):
            return False
        # Within one level: two layers of the same group, or two outside groups.
        return not is_group(upper) and not is_group(lower) and group_of(document, upper) == group_of(document, lower)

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
        lower.is_text = False  # its pixels are not only its text any more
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

    index: IntProperty(name="Layer", default=-1, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        return has_layers(document)

    def execute(self, context):
        _space, document = _context_document(context)
        if 0 <= self.index < len(document.bie_layers):
            set_active(document, self.index)
        layer = active_layer(document)
        if layer is None or layer.mask is not None or is_group(layer):
            return {"CANCELLED"}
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


class BIE_OT_ImageLayerGroupAdd(_ExistingLayerOperator, Operator):
    """Put the active layer in a new group. With a group, or a layer in a group, active: add an empty group above it"""

    bl_idname = "bie.image_layer_group_add"
    bl_label = "Add Group"

    def execute(self, context):
        _space, document = _context_document(context)
        index = int(document.bie_layers_index)
        current = document.bie_layers[index]
        wrap = not is_group(current) and group_of(document, current) < 0
        index = unit_start(document, index)
        label = _unique_label(document, "Group")
        _STATE["syncing"] = True
        try:
            group = document.bie_layers.add()
            group.kind = "GROUP"
            group.name = label
            uid = ensure_uid(group)
            document.bie_layers.move(len(document.bie_layers) - 1, index)
            if wrap:
                document.bie_layers[index + 1].parent = uid
            document.bie_layers_index = index
            document.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
        update_document(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerUngroup(_ExistingLayerOperator, Operator):
    """Take the layers out of the active group and delete the group"""

    bl_idname = "bie.image_layer_ungroup"
    bl_label = "Ungroup"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        return layer is not None and (is_group(layer) or group_of(document, layer) >= 0)

    def execute(self, context):
        _space, document = _context_document(context)
        index = unit_start(document, int(document.bie_layers_index))
        end = group_end(document, index)
        _STATE["syncing"] = True
        try:
            for layer in document.bie_layers[index + 1:end]:
                layer.parent = ""
            document.bie_layers.remove(index)
            document.bie_layers_index = min(index, len(document.bie_layers) - 1)
        finally:
            _STATE["syncing"] = False
        update_document(document)
        show_active_layer(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerGroupToggle(_ExistingLayerOperator, Operator):
    """Open or close the group in the list"""

    bl_idname = "bie.image_layer_group_toggle"
    bl_label = "Open or Close Group"
    bl_options = {"REGISTER", "INTERNAL"}

    index: IntProperty(name="Group", default=-1, options={"SKIP_SAVE"})

    def execute(self, context):
        _space, document = _context_document(context)
        if not 0 <= self.index < len(document.bie_layers) or not is_group(document.bie_layers[self.index]):
            return {"CANCELLED"}
        group = document.bie_layers[self.index]
        group.collapsed = not group.collapsed
        active = int(document.bie_layers_index)
        if group.collapsed and self.index < active < group_end(document, self.index):
            set_active(document, self.index)  # the active layer is hidden: pick the group
        return {"FINISHED"}


class BIE_OT_ImageLayerTextAdd(_LayerOperator, Operator):
    """Add a text layer above the active one and type its text on the image: its text, font, size, color and place stay editable"""

    bl_idname = "bie.image_layer_text_add"
    bl_label = "Add Text Layer"

    text: StringProperty(name="Text", default="Text", options={"SKIP_SAVE"})

    def execute(self, context):
        space, document = _context_document(context)
        layer = add_layer(document, "Text")
        _STATE["syncing"] = True
        try:
            layer.is_text = True
            layer.text = self.text
            layer.text_size = max(8, int(document.size[1]) // 8)
        finally:
            _STATE["syncing"] = False
        layer = active_layer(document)
        if not update_text_layer(document, layer):
            self.report({"WARNING"}, "Could not draw the text")
        update_document(document)
        update_all_thumbnails(document)
        show_active_layer(document)
        if space.image == document and space.mode == "PAINT":
            space.image = painted_image(document)
        return {"FINISHED"}

    def invoke(self, context, _event):
        self.text = ""
        result = self.execute(context)
        if "FINISHED" in result:
            bpy.ops.bie.image_layer_text_type("INVOKE_DEFAULT")
        return result


TYPING_HINT = "Type the text  ·  Shift+Enter: new line  ·  Click the image: move it there  ·  Enter: done  ·  Esc: cancel"


class BIE_OT_ImageLayerTextType(_ExistingLayerOperator, Operator):
    """Type the text of the text layer on the image. Shift+Enter starts a new line, a click on the image moves the text there, Enter is done, Esc cancels"""

    bl_idname = "bie.image_layer_text_type"
    bl_label = "Type Text"
    bl_options = {"REGISTER", "UNDO", "BLOCKING"}

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        return layer is not None and layer.is_text and not is_locked(document, layer)

    def invoke(self, context, _event):
        _space, document = _context_document(context)
        layer = active_layer(document)
        self._document_name = document.name
        self._uid = ensure_uid(layer)
        self._original = (layer.text, layer.text_x, layer.text_y)
        self._text = layer.text
        context.window_manager.modal_handler_add(self)
        try:
            context.workspace.status_text_set(TYPING_HINT)
        except DATA_ERRORS:
            pass
        self._draw()
        return {"RUNNING_MODAL"}

    def _layer(self):
        document = bpy.data.images.get(self._document_name)
        if document is None:
            return None, None
        for layer in document.bie_layers:
            if layer.uid == self._uid:
                return document, layer
        return document, None

    def _draw(self, caret=True):
        document, layer = self._layer()
        if layer is None:
            return
        _STATE["syncing"] = True
        try:
            # A caret at the end while typing.
            layer.text = self._text + ("|" if caret else "")
        finally:
            _STATE["syncing"] = False
        if update_text_layer(document, layer):
            update_document(document, thumbnails=False)

    def _finish(self, context, keep):
        try:
            context.workspace.status_text_set(None)
        except DATA_ERRORS:
            pass
        _document, layer = self._layer()
        if layer is None:
            return {"CANCELLED"}
        if not keep:
            _STATE["syncing"] = True
            try:
                layer.text, layer.text_x, layer.text_y = self._original
            finally:
                _STATE["syncing"] = False
            self._text = self._original[0]
        self._draw(caret=False)
        update_thumbnail(layer.image)
        return {"FINISHED"} if keep else {"CANCELLED"}

    def _place(self, context, event):
        """Move the text to a click on the image; False when the click is elsewhere."""
        document, layer = self._layer()
        for area in context.window.screen.areas:
            if area.type != "IMAGE_EDITOR":
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if region is None:
                continue
            x, y = event.mouse_x - region.x, event.mouse_y - region.y
            if not (0 <= x < region.width and 0 <= y < region.height):
                continue
            if document_for(area.spaces.active.image) != document:
                return False
            mapping = editing.ViewMapping(region, document)
            px, py = mapping.to_pixel(x, y)
            _STATE["syncing"] = True
            try:
                layer.text_x = px / max(1, mapping.width)
                layer.text_y = py / max(1, mapping.height)
            finally:
                _STATE["syncing"] = False
            return True
        return False

    def modal(self, context, event):
        _document, layer = self._layer()
        if layer is None:
            return self._finish(context, False)
        if event.type == "ESC" and event.value == "PRESS":
            return self._finish(context, False)
        if event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            if event.shift:
                self._text += "\\n"
                self._draw()
                return {"RUNNING_MODAL"}
            return self._finish(context, True)
        if event.type == "BACK_SPACE" and event.value == "PRESS":
            if self._text.endswith("\\n"):
                self._text = self._text[:-2]
            else:
                self._text = self._text[:-1]
            self._draw()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            if self._place(context, event):
                self._draw()
                return {"RUNNING_MODAL"}
            return self._finish(context, True)
        if event.type == "RIGHTMOUSE" and event.value == "PRESS":
            return self._finish(context, True)
        if event.value == "PRESS" and event.unicode and not (event.ctrl or event.alt or event.oskey) and event.unicode.isprintable():
            self._text += event.unicode
            self._draw()
            return {"RUNNING_MODAL"}
        if event.type in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "TRACKPADPAN", "TRACKPADZOOM", "MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            return {"PASS_THROUGH"}  # pan and zoom while typing
        return {"RUNNING_MODAL"}


_IMAGE_ITEMS = []


def _importable_images(_self, context):
    _space, document = _context_document(context)
    taken = {document.name} if document is not None else set()
    if document is not None:
        for layer in document.bie_layers:
            taken.update(image.name for image in (layer.image, layer.mask) if image is not None)
    items = []
    for image in bpy.data.images:
        if image.name in taken or image.type in {"RENDER_RESULT", "COMPOSITING"}:
            continue
        items.append((image.name, image.name, image.filepath or "", "IMAGE_DATA", len(items)))
    _IMAGE_ITEMS[:] = items or [("", "No other images", "", "INFO", 0)]  # Blender needs the strings kept alive
    return _IMAGE_ITEMS


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".webp", ".bmp", ".tga", ".psd", ".hdr")


def import_image_layer(document, source, placement):
    """A new layer above the active one with the pixels of ``source``."""
    straight = render.read_straight(source)
    pixels = render.place_image(straight, tuple(document.size), placement)
    label = source.name
    if label.lower().endswith(IMAGE_SUFFIXES):
        label = label.rsplit(".", 1)[0]
    layer = add_layer(document, label)
    render.write_straight(layer.image, pixels)
    layer.image.update()
    update_document(document)
    update_all_thumbnails(document)
    show_active_layer(document)
    return layer


class _ImportLayerOperator(_LayerOperator):
    placement: EnumProperty(name="Placement", items=render.PLACEMENTS, default="FIT")

    def _import(self, context, source):
        space, document = _context_document(context)
        try:
            width, height = source.size
            if width <= 0 or height <= 0:
                raise RuntimeError("no pixels")
            import_image_layer(document, source, self.placement)
        except (*DATA_ERRORS, MemoryError) as exc:
            self.report({"ERROR"}, f"Could not read the image: {exc}")
            return {"CANCELLED"}
        if space.image == document and space.mode == "PAINT":
            space.image = painted_image(document)
        return {"FINISHED"}


class BIE_OT_ImageLayerFromImage(_ImportLayerOperator, Operator):
    """Add an image or texture already in the file as a new layer"""

    bl_idname = "bie.image_layer_from_image"
    bl_label = "Image as Layer"
    bl_property = "image"

    image: EnumProperty(name="Image", items=_importable_images)

    def invoke(self, context, _event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        source = bpy.data.images.get(self.image)
        if source is None:
            self.report({"WARNING"}, "Pick an image")
            return {"CANCELLED"}
        return self._import(context, source)


class BIE_OT_ImageLayerFromFile(_ImportLayerOperator, Operator):
    """Open an image file as a new layer"""

    bl_idname = "bie.image_layer_from_file"
    bl_label = "Open Image as Layer"

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_image: BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})
    filter_folder: BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, _event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        before = set(bpy.data.images)
        try:
            source = bpy.data.images.load(self.filepath, check_existing=True)
        except (RuntimeError, OSError) as exc:
            self.report({"ERROR"}, f"Could not open the image: {exc}")
            return {"CANCELLED"}
        result = self._import(context, source)
        if source not in before and source.users == 0:
            bpy.data.images.remove(source)  # only its pixels were needed
        return result


class BIE_OT_ImageLayerRasterize(_ExistingLayerOperator, Operator):
    """Keep the text layer's pixels and paint on them: the text is not editable any more"""

    bl_idname = "bie.image_layer_rasterize"
    bl_label = "Rasterize Text"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        return layer is not None and layer.is_text

    def execute(self, context):
        _space, document = _context_document(context)
        active_layer(document).is_text = False
        return {"FINISHED"}


class BIE_OT_ImageLayerGroupMerge(_ExistingLayerOperator, Operator):
    """Merge the layers of the active group into one layer, with the group's blend mode, opacity and visibility"""

    bl_idname = "bie.image_layer_group_merge"
    bl_label = "Merge Group"

    @classmethod
    def poll(cls, context):
        _space, document = _context_document(context)
        layer = active_layer(document)
        return layer is not None and (is_group(layer) or group_of(document, layer) >= 0) and not is_locked(document, layer)

    def execute(self, context):
        _space, document = _context_document(context)
        index = unit_start(document, int(document.bie_layers_index))
        end = group_end(document, index)
        group = document.bie_layers[index]
        width, height = (int(v) for v in document.size)
        children = [(child, None) for child in reversed(document.bie_layers[index + 1:end])]
        steps = render._layer_steps(children, (width, height), lock_for)
        merged = render._cpu_merge(steps, (height, width, 4))
        label = group.name
        settings = {name: getattr(group, name) for name in ("blend_mode", "opacity", "visible")}
        images = []
        for child in document.bie_layers[index + 1:end]:
            images.extend(image for image in (child.image, child.mask) if image is not None)
        image = _new_layer_image(document, label)
        render.write_premultiplied(image, merged)
        image.update()
        _STATE["syncing"] = True
        try:
            for position in reversed(range(index, end)):
                document.bie_layers.remove(position)
            layer = _insert_layer(document, image, label, index)
            for name, value in settings.items():
                setattr(layer, name, value)
            document.bie_layers_index = index
            document.bie_edit_mask = False
        finally:
            _STATE["syncing"] = False
        update_document(document)
        for old in images:
            _retire_image(old, image)
        update_all_thumbnails(document)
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
    """The layers, left: grip, group arrow, thumbnail (or folder), mask, Clipping
    Mask, name; right: Lock Alpha, visibility, Lock."""

    bl_idname = "BIE_UL_image_layers"

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        closed = {item.uid for item in items if is_group(item) and item.collapsed and item.uid}
        flags = []
        name_filter = self.filter_name.lower()
        for item in items:
            shown = not (not is_group(item) and item.parent and item.parent in closed)
            if shown and name_filter:
                shown = name_filter in item.name.lower()
                if self.use_filter_invert:
                    shown = not shown
            flags.append(self.bitflag_filter_item if shown else 0)
        return flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        document = data
        group = is_group(item)
        locked = is_locked(document, item)
        row = layout.row(align=True)

        # Left: everything a lock disables.
        left = row.row(align=True)
        left.alignment = "LEFT"
        left.enabled = not locked
        left.operator(BIE_OT_ImageLayerDrag.bl_idname, text="", icon="GRIP_V", emboss=False).index = index
        if not group and item.parent and group_of(document, item) >= 0:
            left.separator(factor=2.0)  # a layer of a group
        if group:
            left.operator(
                BIE_OT_ImageLayerGroupToggle.bl_idname, text="", emboss=False,
                icon="RIGHTARROW_THIN" if item.collapsed else "DOWNARROW_HLT",
            ).index = index
            left.label(text="", icon="FILE_FOLDER")
        else:
            left.label(text="", icon="BLANK1")
            self._draw_thumbnails(left, document, item, index)
            clip = left.row(align=True)
            clip.enabled = index < len(document.bie_layers) - 1 and not locked
            clip.operator(
                BIE_OT_ImageLayerClipping.bl_idname, text="", emboss=False,
                **clipping_mask_icon_kwargs(bool(item.clipping)),
            ).index = index
        name = left.row(align=True)
        name.alignment = "LEFT"
        name.active = bool(item.visible)
        name.prop(item, "name", text="", emboss=False)

        # Right: Lock Alpha, visibility, Lock.
        right = row.row(align=True)
        right.alignment = "RIGHT"
        tools = right.row(align=True)
        tools.enabled = not locked
        if group:
            tools.label(text="", icon="BLANK1")
        else:
            tools.prop(item, "lock_alpha", text="", emboss=False, icon="TEXTURE" if item.lock_alpha else "IMAGE_ALPHA")
        tools.prop(item, "visible", text="", emboss=False, icon="HIDE_OFF" if item.visible else "HIDE_ON")
        right.prop(item, "locked", text="", emboss=False, icon="LOCKED" if item.locked else "UNLOCKED")

    @staticmethod
    def _draw_thumbnails(layout, document, item, index):
        editing_mask = bool(document.bie_edit_mask) and index == document.bie_layers_index
        thumb = layout.row(align=True)
        thumb.active = bool(item.visible)
        if item.image is not None:
            thumb.operator(
                BIE_OT_ImageLayerEdit.bl_idname, text="", icon_value=layout.icon(item.image),
                emboss=not editing_mask and index == document.bie_layers_index and item.mask is not None,
            ).index = index
        else:
            thumb.label(text="", icon="ERROR")
        mask = layout.row(align=True)
        if item.mask is not None:
            mask.active = bool(item.use_mask)
            op = mask.operator(BIE_OT_ImageLayerEdit.bl_idname, text="", icon_value=layout.icon(item.mask), emboss=editing_mask)
            op.index = index
            op.mask = True
        else:
            mask.active = False
            mask.operator(BIE_OT_ImageLayerMaskAdd.bl_idname, text="", icon="CLIPUV_HLT", emboss=False).index = index


class BIE_MT_image_layer_specials(Menu):
    """Everything else for the layers"""

    bl_idname = "BIE_MT_image_layer_specials"
    bl_label = "Layer Settings"

    def draw(self, context):
        layout = self.layout
        _space, document = _context_document(context)
        layer = active_layer(document)
        layout.operator(BIE_OT_ImageLayerMergeDown.bl_idname, icon="AREA_JOIN_DOWN")
        if layer is not None and layer.is_text:
            layout.operator(BIE_OT_ImageLayerRasterize.bl_idname, icon="OUTPUT")
        layout.operator(BIE_OT_ImageLayerGroupMerge.bl_idname, icon="OUTPUT")
        layout.operator(BIE_OT_ImageLayersFlatten.bl_idname, icon="OUTPUT")
        layout.separator()
        layout.operator_context = "INVOKE_DEFAULT"
        layout.operator(BIE_OT_ImageLayerFromFile.bl_idname, icon="FILE_NEW")
        layout.operator(BIE_OT_ImageLayerFromImage.bl_idname, text="Image of the File as Layer")
        layout.operator(BIE_OT_ImageLayerTextType.bl_idname)
        layout.separator()
        from .image_filters import BIE_OT_ImageTransformLayer
        layout.operator(BIE_OT_ImageTransformLayer.bl_idname, icon="ORIENTATION_GLOBAL")
        layout.operator(BIE_OT_ImageLayerDuplicate.bl_idname)
        layout.operator(BIE_OT_ImageLayerMove.bl_idname, text="Move Up").direction = "UP"
        layout.operator(BIE_OT_ImageLayerMove.bl_idname, text="Move Down").direction = "DOWN"
        layout.operator(BIE_OT_ImageLayerUngroup.bl_idname)
        if layer is None or is_group(layer):
            return
        layout.separator()
        if layer.mask is None:
            layout.operator(BIE_OT_ImageLayerMaskAdd.bl_idname)
        else:
            layout.prop(layer, "use_mask")
            layout.prop(document, "bie_edit_mask")
            layout.operator(BIE_OT_ImageLayerMaskRemove.bl_idname, text="Apply Mask").apply = True
            layout.operator(BIE_OT_ImageLayerMaskRemove.bl_idname, text="Delete Mask").apply = False
        layout.separator()
        layout.prop(layer, "lock_alpha")
        layout.prop(layer, "clipping")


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
        if not has_layers(document):
            # Two short lines, so neither is cut in a narrow sidebar.
            col = box.column(align=True)
            col.label(text="No layers yet", icon="INFO")
            hint = col.row()
            hint.active = False
            hint.label(text="+ keeps this image as Background", icon="BLANK1")

        layer = active_layer(document)
        if layer is not None:
            column = layout.column(align=True)
            column.enabled = not is_locked(document, layer)
            column.prop(layer, "blend_mode", text="")
            column.prop(layer, "opacity", slider=True)

        row = layout.row()
        row.template_list(
            BIE_UL_image_layers.bl_idname, "", document, "bie_layers", document, "bie_layers_index",
            rows=8, sort_lock=True,
        )
        column = row.column()
        column.menu(BIE_MT_image_layer_specials.bl_idname, text="", icon="COLLAPSEMENU")
        add = column.column(align=True)
        add.operator(BIE_OT_ImageLayerAdd.bl_idname, text="", icon="ADD")
        add.operator_context = "INVOKE_DEFAULT"
        add.operator(BIE_OT_ImageLayerTextAdd.bl_idname, text="", icon="SMALL_CAPS")
        add.operator(BIE_OT_ImageLayerFromImage.bl_idname, text="", icon="APPEND_BLEND")
        column.operator(BIE_OT_ImageLayerGroupAdd.bl_idname, text="", icon="NEWFOLDER")
        column.operator(BIE_OT_ImageLayerRemove.bl_idname, text="", icon="TRASH")

        if layer is not None and layer.is_text and not is_locked(document, layer):
            self.draw_text(layout, layer)

    @staticmethod
    def draw_text(layout, layer):
        box = layout.box()
        row = box.row(align=True)
        row.prop(layer, "text", text="", icon="SMALL_CAPS")
        row.operator(BIE_OT_ImageLayerTextType.bl_idname, text="", icon="GREASEPENCIL")
        row = box.row(align=True)
        row.prop(layer, "text_size")
        row.prop(layer, "text_color", text="")
        box.prop(layer, "text_font", text="", icon="FILE_FONT")
        row = box.row(align=True)
        row.prop(layer, "text_x", slider=True)
        row.prop(layer, "text_y", slider=True)
        row = box.row(align=True)
        row.prop(layer, "text_align", expand=True)
        box.prop(layer, "line_spacing")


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
    BIE_OT_ImageLayerGroupAdd,
    BIE_OT_ImageLayerUngroup,
    BIE_OT_ImageLayerGroupToggle,
    BIE_OT_ImageLayerTextAdd,
    BIE_OT_ImageLayerTextType,
    BIE_OT_ImageLayerFromImage,
    BIE_OT_ImageLayerFromFile,
    BIE_OT_ImageLayerRasterize,
    BIE_OT_ImageLayersFlatten,
    BIE_OT_ImageLayersShowComposite,
    BIE_OT_ImageLayersPaint,
    BIE_OT_ImageLayerGroupMerge,
    BIE_UL_image_layers,
    BIE_MT_image_layer_specials,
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
    _FROZEN.clear()
    _OPENED_SPACES.clear()
    unregister_type_properties(bpy.types.Image, _PROPERTIES)
    unregister_classes(classes)
