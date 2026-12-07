"""Pixel selection for the Image Editor in Paint mode.

The Select Box, Select Ellipse and Select Lasso tools select pixels of the
painted image (drag: new selection, Shift: add, Ctrl: subtract, click:
deselect). The selection shows as marching ants with every tool and stays
when the frame changes, so pixels can be copied on one frame of a sequence
and pasted on another.

In Paint mode, with a selection:

* Ctrl+C copies the selected pixels (also to the system clipboard), Ctrl+X
  cuts them, Delete clears them.
* Ctrl+V pastes the copied pixels where they were copied from, floating:
  move the mouse to place them, click or Enter to confirm, Esc to cancel.
  Ctrl+Shift+V pastes the image on the system clipboard.
* Shift+D duplicates the selected pixels and G moves them, floating the
  same way.
* Ctrl+A selects all, Alt+A or Ctrl+D deselects, Ctrl+I inverts the
  selection. With a Select tool, X also clears the selected pixels.

With a Select tool the selection has a gizmo, as the Grease Pencil shape
gizmo: drag inside the selected pixels to move them, a square handle to
scale them (Shift: keep the proportions, Alt: from the center), the round
handle above to rotate them (Shift: 15 degree steps).

Every change of pixels is one Ctrl+Z (see ``image_editing``). The selection
itself is not part of Undo and is not saved in the .blend file.
"""

from __future__ import annotations

import math

import bpy
from bpy.props import EnumProperty
from bpy.types import Operator, WorkSpaceTool

from . import editing
from . import raster
from ._shared.lazy_numpy import np  # NumPy loads on first use, not at Blender start
from ._shared.registration import (
    append_handler_once,
    register_classes,
    remove_handlers_by_name,
    unregister_classes,
)
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once

_CLICK_PX = 3.0
_ELLIPSE_SEGMENTS = 128
_MOVE_EVENTS = frozenset({"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"})
_GIZMO_HIT_PX = 9.0
_GIZMO_HANDLE_PX = 4.0
_GIZMO_ROTATE_PX = 26.0
_ROTATE_SNAP = math.radians(15.0)
SELECT_TOOL_IDS = ("bie.image_select_box", "bie.image_select_ellipse", "bie.image_select_lasso")
HANDLE_ITEMS = tuple((name, name.title(), "") for name in ("MOVE", "ROTATE", "N", "S", "E", "W", "NE", "NW", "SE", "SW"))
_NUDGE = {"LEFT_ARROW": (-1, 0), "RIGHT_ARROW": (1, 0), "UP_ARROW": (0, 1), "DOWN_ARROW": (0, -1)}

SHAPE_ITEMS = (
    ("BOX", "Box", "Select a rectangle"),
    ("ELLIPSE", "Ellipse", "Select an ellipse"),
    ("LASSO", "Lasso", "Select a free hand area"),
)
MODE_ITEMS = (
    ("SET", "New", "Replace the selection"),
    ("ADD", "Add", "Add to the selection"),
    ("SUB", "Subtract", "Remove from the selection"),
)

# The selection: one image at a time, like a document in a paint program.
# ops: [("ADD" | "SUB", polygon in image pixels) | ("INV", None)].
_SELECTION = {}
# Copied pixels: straight alpha, scene linear (so they paste into any image).
_CLIPBOARD = {}
# The floating pixels being placed, for the overlay.
_FLOATING = {}
# The selection gesture being drawn, for the overlay.
_GESTURE = {}


# -- selection state --------------------------------------------------------------


def selection(context, image=None):
    """The selection of the painted image, or None."""
    image = image or editing.paint_image(context)
    if image is None or not _SELECTION.get("ops"):
        return None
    if _SELECTION.get("image") != image.name or tuple(_SELECTION.get("size", ())) != tuple(image.size):
        return None
    return _SELECTION


def clear_selection():
    _SELECTION.clear()


def set_selection(image, ops):
    _SELECTION.clear()
    if ops:
        _SELECTION.update(image=image.name, size=tuple(image.size), ops=list(ops), mask=None, box=None)


def selection_mask(state):
    """The selection as coverage (height, width), cached until it changes."""
    mask = state.get("mask")
    if mask is not None:
        return mask
    width, height = state["size"]
    mask = np.zeros((height, width), dtype=np.float32)
    for op, polygon in state["ops"]:
        if op == "INV":
            mask = 1.0 - mask
            continue
        box = raster.bounds([polygon], 1.0, width, height)
        if box is None:
            continue
        x0, y0, x1, y1 = box
        coverage = raster.fill_coverage([polygon], box)
        window = mask[y0:y1, x0:x1]
        if op == "SUB":
            window *= 1.0 - coverage
        else:
            np.maximum(window, coverage, out=window)
    state["mask"] = mask
    return mask


def selection_box(state):
    """Box (x0, y0, x1, y1) of the selected pixels, cached, or None."""
    if state.get("box") is None:
        state["box"] = raster.mask_box(selection_mask(state)) or ()
    return state["box"] or None


def _shifted(ops, dx, dy):
    return [(op, None if polygon is None else [(x + dx, y + dy) for x, y in polygon]) for op, polygon in ops]


def _flatten_ops(ops, size):
    """``ops`` with "INV" replaced by a frame around the image (so the
    selection can move: an inverted selection is the image minus holes)."""
    width, height = size
    result = []
    for op, polygon in ops:
        if op == "INV":
            # Not exact for overlapping steps, but keeps what is shown.
            frame = [(0.0, 0.0), (float(width), 0.0), (float(width), float(height)), (0.0, float(height))]
            result = [("ADD", frame)] + [("SUB" if o == "ADD" else "ADD", p) for o, p in result]
        else:
            result.append((op, polygon))
    return result


# -- gesture polygons ------------------------------------------------------------------


def box_polygon(a, b):
    """Rectangle on whole pixels between two image points."""
    x0, x1 = sorted((a[0], b[0]))
    y0, y1 = sorted((a[1], b[1]))
    x0, y0 = round(x0), round(y0)
    x1, y1 = max(round(x1), x0 + 1), max(round(y1), y0 + 1)
    return [(float(x0), float(y0)), (float(x1), float(y0)), (float(x1), float(y1)), (float(x0), float(y1))]


def ellipse_polygon(a, b, segments=_ELLIPSE_SEGMENTS):
    cx, cy = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    rx, ry = abs(b[0] - a[0]) / 2.0, abs(b[1] - a[1]) / 2.0
    return [
        (cx + rx * math.cos(2.0 * math.pi * k / segments), cy + ry * math.sin(2.0 * math.pi * k / segments))
        for k in range(segments)
    ]


# -- gizmo ------------------------------------------------------------------------------


def select_tool_active(context):
    try:
        tool = context.workspace.tools.from_space_image_mode("PAINT")
    except (AttributeError, RuntimeError, *DATA_ERRORS):
        return False
    return tool is not None and tool.idname in SELECT_TOOL_IDS


def gizmo_handles(box, mapping):
    """{handle: region point} of the selection gizmo around ``box``."""
    x0, y0, x1, y1 = box
    xm, ym = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    pixels = {
        "SW": (x0, y0), "S": (xm, y0), "SE": (x1, y0), "E": (x1, ym),
        "NE": (x1, y1), "N": (xm, y1), "NW": (x0, y1), "W": (x0, ym),
    }
    handles = {name: mapping.to_region(*point) for name, point in pixels.items()}
    top = handles["N"]
    up = 1.0 if mapping.scale_y > 0.0 else -1.0
    handles["ROTATE"] = (top[0], top[1] + _GIZMO_ROTATE_PX * up)
    return handles


def gizmo_hit(context, image, mouse, mapping):
    """The gizmo handle under ``mouse`` (region pixels), "MOVE" inside the
    selected pixels, or None."""
    state = selection(context, image)
    if state is None:
        return None
    box = selection_box(state)
    if box is None:
        return None
    best, best_distance = None, _GIZMO_HIT_PX
    for name, point in gizmo_handles(box, mapping).items():
        distance = math.hypot(point[0] - mouse[0], point[1] - mouse[1])
        if distance <= best_distance:
            best, best_distance = name, distance
    if best is not None:
        return best
    px, py = mapping.to_pixel(*mouse)
    width, height = state["size"]
    if 0.0 <= px < width and 0.0 <= py < height and selection_mask(state)[int(py), int(px)] > 0.5:
        return "MOVE"
    return None


def _draw_gizmo(box, mapping):
    handles = gizmo_handles(box, mapping)
    color = (1.0, 1.0, 1.0, 0.9)
    outline = [handles[name] for name in ("SW", "SE", "NE", "NW")]
    editing.draw_lines(outline, (0.2, 0.6, 1.0, 0.8), 1.0, closed=True)
    editing.draw_lines([handles["N"], handles["ROTATE"]], (0.2, 0.6, 1.0, 0.8), 1.0)
    size = _GIZMO_HANDLE_PX
    squares = []
    for name, (x, y) in handles.items():
        if name == "ROTATE":
            ring = [(x + size * 1.4 * math.cos(k * math.pi / 8.0), y + size * 1.4 * math.sin(k * math.pi / 8.0)) for k in range(16)]
            editing.draw_fill([ring], color)
            editing.draw_lines(ring, (0.0, 0.0, 0.0, 0.9), 1.0, closed=True)
            continue
        square = [(x - size, y - size), (x + size, y - size), (x + size, y + size), (x - size, y + size)]
        squares.append(square)
    editing.draw_fill(squares, color)
    for square in squares:
        editing.draw_lines(square, (0.0, 0.0, 0.0, 0.9), 1.0, closed=True)


# -- overlay ---------------------------------------------------------------------------


def _draw_overlay(context):
    image = editing.paint_image(context)
    if image is None:
        return
    mapping = editing.ViewMapping(context.region, image)
    floating = _FLOATING.get("operator")
    if floating is not None:
        try:
            floating.draw_floating(context, mapping)
        except ReferenceError:
            _FLOATING.clear()
        return
    state = selection(context, image)
    if state is not None:
        width, height = state["size"]
        for op, polygon in state["ops"]:
            if op == "INV":
                polygon = [(0.0, 0.0), (float(width), 0.0), (float(width), float(height)), (0.0, float(height))]
            editing.draw_dashed([mapping.to_region(x, y) for x, y in polygon], closed=True)
        box = selection_box(state)
        if box is not None and _GESTURE.get("operator") is None and select_tool_active(context):
            _draw_gizmo(box, mapping)
    gesture = _GESTURE.get("operator")
    if gesture is not None:
        try:
            gesture.draw_gesture(context, mapping)
        except ReferenceError:
            _GESTURE.clear()


# -- selecting ---------------------------------------------------------------------------


class BIE_OT_ImageSelect(Operator):
    """Select pixels: drag to select, Shift adds, Ctrl subtracts, click deselects"""

    bl_idname = "bie.image_select"
    bl_label = "Select Pixels"
    bl_options = {"BLOCKING"}

    shape: EnumProperty(name="Shape", items=SHAPE_ITEMS, default="BOX")
    mode: EnumProperty(name="Mode", items=MODE_ITEMS, default="SET")

    @classmethod
    def poll(cls, context):
        return editing.paint_image(context) is not None and context.region is not None and context.region.type == "WINDOW"

    def invoke(self, context, event):
        image = editing.paint_image(context)
        self._image_name = image.name
        self._mapping = editing.ViewMapping(context.region, image)
        mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        if self.mode == "SET":
            handle = gizmo_hit(context, image, mouse, self._mapping)
            if handle is not None:
                return bpy.ops.bie.image_selection_transform("INVOKE_DEFAULT", mode="GIZMO", handle=handle)
        self._start_region = mouse
        self._start = self._mapping.to_pixel(*mouse)
        self._end = self._start
        self._path = [self._start]
        self._moved = False
        _GESTURE["operator"] = self
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _polygon(self):
        if self.shape == "BOX":
            return box_polygon(self._start, self._end)
        if self.shape == "ELLIPSE":
            return ellipse_polygon(self._start, self._end)
        return list(self._path)

    def modal(self, context, event):
        if event.type in _MOVE_EVENTS:
            mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._end = self._mapping.to_pixel(*mouse)
            if self.shape == "LASSO":
                last = self._path[-1]
                if math.hypot(self._end[0] - last[0], self._end[1] - last[1]) * self._mapping.scale >= 2.0:
                    self._path.append(self._end)
            if math.hypot(mouse[0] - self._start_region[0], mouse[1] - self._start_region[1]) > _CLICK_PX:
                self._moved = True
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self._finish(context, {"CANCELLED"})
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            image = bpy.data.images.get(self._image_name)
            if image is None:
                return self._finish(context, {"CANCELLED"})
            if not self._moved:
                if self.mode == "SET":
                    clear_selection()
                return self._finish(context, {"FINISHED"})
            polygon = self._polygon()
            if len(polygon) < 3:
                return self._finish(context, {"CANCELLED"})
            state = selection(context, image)
            ops = [] if (state is None or self.mode == "SET") else list(state["ops"])
            if self.mode == "SUB" and not ops:
                return self._finish(context, {"CANCELLED"})
            ops.append(("SUB" if self.mode == "SUB" else "ADD", polygon))
            set_selection(image, ops)
            if raster.mask_box(selection_mask(_SELECTION)) is None:
                clear_selection()
            return self._finish(context, {"FINISHED"})
        return {"RUNNING_MODAL"}

    def _finish(self, context, result):
        if _GESTURE.get("operator") is self:
            _GESTURE.clear()
        editing.tag_redraw(context)
        return result

    def draw_gesture(self, context, mapping):
        if not self._moved:
            return
        polygon = self._polygon()
        editing.draw_dashed([mapping.to_region(x, y) for x, y in polygon], closed=True)


class BIE_OT_ImageSelectAll(Operator):
    """Select all pixels, none, or invert the selection"""

    bl_idname = "bie.image_select_all"
    bl_label = "Select All Pixels"
    bl_options = {"REGISTER"}

    action: EnumProperty(
        name="Action",
        items=(
            ("SELECT", "Select All", "Select every pixel of the image"),
            ("DESELECT", "Deselect", "Remove the selection"),
            ("INVERT", "Invert", "Select the pixels that are not selected, and the other way round"),
        ),
        default="SELECT",
    )

    @classmethod
    def poll(cls, context):
        return editing.paint_image(context) is not None

    @classmethod
    def description(cls, _context, properties):
        return {
            "SELECT": "Select every pixel of the image",
            "DESELECT": "Remove the pixel selection",
            "INVERT": "Invert the pixel selection",
        }.get(properties.action, "")

    def execute(self, context):
        image = editing.paint_image(context)
        state = selection(context, image)
        width, height = image.size
        if self.action == "SELECT":
            set_selection(image, [("ADD", box_polygon((0.0, 0.0), (float(width), float(height))))])
        elif self.action == "DESELECT":
            if state is None:
                return {"PASS_THROUGH"}
            clear_selection()
        else:
            ops = list(state["ops"]) if state is not None else []
            ops.append(("INV", None))
            set_selection(image, ops)
            if raster.mask_box(selection_mask(_SELECTION)) is None:
                clear_selection()
        editing.tag_redraw(context)
        return {"FINISHED"}


# -- copy, cut, delete -------------------------------------------------------------------


def _selected_pixels(context, image, pixels=None):
    """(box, straight linear pixels, mask) of the selection, or None."""
    state = selection(context, image)
    if state is None:
        return None
    mask = selection_mask(state)
    box = raster.mask_box(mask)
    if box is None:
        return None
    x0, y0, x1, y1 = box
    if pixels is None:
        pixels = editing.read_pixels(image)
    crop = editing.to_straight_linear(image, pixels[y0:y1, x0:x1])
    return box, crop, np.array(mask[y0:y1, x0:x1], copy=True)


def _copy_to_system_clipboard(context, crop, mask):
    """Puts the copied pixels on the system clipboard (best effort)."""
    height, width = crop.shape[:2]
    temporary = None
    try:
        temporary = bpy.data.images.new("FBP Clipboard", width, height, alpha=True)
        rgba = editing.display_pixels(crop, mask)
        temporary.pixels.foreach_set(np.ascontiguousarray(rgba, dtype=np.float32).ravel())
        with context.temp_override(edit_image=temporary):
            bpy.ops.image.clipboard_copy()
    except (RuntimeError, *DATA_ERRORS) as exc:
        warn_once("image_selection.system_clipboard", "Could not copy the pixels to the system clipboard", exc)
    finally:
        if temporary is not None:
            try:
                bpy.data.images.remove(temporary)
            except (RuntimeError, *DATA_ERRORS):
                pass


def copy_selection(context, image, pixels=None, system=True):
    found = _selected_pixels(context, image, pixels)
    if found is None:
        return False
    box, crop, mask = found
    state = selection(context, image)
    _CLIPBOARD.clear()
    _CLIPBOARD.update(
        pixels=crop, mask=mask, origin=(box[0], box[1]),
        ops=_shifted(_flatten_ops(state["ops"], state["size"]), -box[0], -box[1]),
    )
    if system:
        _copy_to_system_clipboard(context, crop, mask)
    return True


def delete_selection(context, image):
    state = selection(context, image)
    if state is None:
        return False
    mask = selection_mask(state)
    box = raster.mask_box(mask)
    if box is None:
        return False
    edit = editing.PixelEdit(context, image)
    if not edit.begin():
        return False
    x0, y0, x1, y1 = box
    raster.clear(edit.pixels, mask[y0:y1, x0:x1], box, edit.premultiplied)
    edit.commit()
    return True


def _has_selection(context):
    return selection(context) is not None


class BIE_OT_ImageSelectionCopy(Operator):
    """Copy the selected pixels (also to the system clipboard)"""

    bl_idname = "bie.image_selection_copy"
    bl_label = "Copy Pixels"

    @classmethod
    def poll(cls, context):
        return _has_selection(context)

    def execute(self, context):
        image = editing.paint_image(context)
        # Load the frame the editor shows before reading it.
        if not copy_selection(context, image):
            return {"CANCELLED"}
        self.report({"INFO"}, "Pixels copied")
        return {"FINISHED"}


class BIE_OT_ImageSelectionCut(Operator):
    """Copy the selected pixels and clear them"""

    bl_idname = "bie.image_selection_cut"
    bl_label = "Cut Pixels"

    @classmethod
    def poll(cls, context):
        return _has_selection(context)

    def execute(self, context):
        image = editing.paint_image(context)
        if not copy_selection(context, image):
            return {"CANCELLED"}
        delete_selection(context, image)
        return {"FINISHED"}


class BIE_OT_ImageSelectionDelete(Operator):
    """Clear the selected pixels (they become transparent)"""

    bl_idname = "bie.image_selection_delete"
    bl_label = "Delete Pixels"

    @classmethod
    def poll(cls, context):
        return _has_selection(context)

    def execute(self, context):
        image = editing.paint_image(context)
        return {"FINISHED"} if delete_selection(context, image) else {"CANCELLED"}


# -- floating pixels (paste, duplicate, move) ----------------------------------------------


class BIE_OT_ImageSelectionTransform(Operator):
    """Place pixels: move the mouse, click or Enter to confirm, Esc to cancel"""

    bl_idname = "bie.image_selection_transform"
    bl_label = "Place Pixels"
    bl_options = {"BLOCKING"}

    mode: EnumProperty(
        name="Mode",
        items=(
            ("MOVE", "Move", "Move the selected pixels"),
            ("DUPLICATE", "Duplicate", "Duplicate the selected pixels and move the copy"),
            ("PASTE", "Paste", "Paste the copied pixels"),
            ("PASTE_SYSTEM", "Paste from Clipboard", "Paste the image on the system clipboard"),
            ("GIZMO", "Gizmo", "Move, scale or rotate the selected pixels with the gizmo"),
        ),
        default="MOVE",
    )
    handle: EnumProperty(name="Handle", items=HANDLE_ITEMS, default="MOVE", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        if editing.paint_image(context) is None or context.region is None or context.region.type != "WINDOW":
            return False
        return True

    @classmethod
    def description(cls, _context, properties):
        return {
            "MOVE": "Move the selected pixels: move the mouse, click or Enter to confirm, Esc to cancel",
            "DUPLICATE": "Duplicate the selected pixels and place the copy: click or Enter to confirm, Esc to cancel",
            "PASTE": "Paste the copied pixels where they were copied, then move them: click or Enter to confirm, Esc to cancel",
            "PASTE_SYSTEM": "Paste the image on the system clipboard, then move it: click or Enter to confirm, Esc to cancel",
            "GIZMO": "Move, scale or rotate the selected pixels: drag, release to confirm, Esc to cancel",
        }.get(properties.mode, "")

    def invoke(self, context, event):
        image = editing.paint_image(context)
        self._image_name = image.name
        self._mapping = editing.ViewMapping(context.region, image)
        self._edit = None
        self._hole = None
        mode = self.mode
        if mode == "PASTE":
            if not _CLIPBOARD:
                return {"PASS_THROUGH"}
            crop, mask = _CLIPBOARD["pixels"], _CLIPBOARD["mask"]
            origin, ops = _CLIPBOARD["origin"], _CLIPBOARD["ops"]
        elif mode == "PASTE_SYSTEM":
            found = self._system_clipboard(context, image)
            if found is None:
                self.report({"WARNING"}, "No image on the clipboard")
                return {"CANCELLED"}
            crop, mask = found
            height, width = crop.shape[:2]
            center = self._mapping.to_pixel(float(event.mouse_region_x), float(event.mouse_region_y))
            origin = (int(round(center[0] - width / 2.0)), int(round(center[1] - height / 2.0)))
            ops = [("ADD", box_polygon((0.0, 0.0), (float(width), float(height))))]
        else:
            state = selection(context, image)
            if state is None:
                return {"PASS_THROUGH"}
            if mode in {"MOVE", "GIZMO"}:
                self._edit = editing.PixelEdit(context, image)
                if not self._edit.begin():
                    return {"CANCELLED"}
                pixels = self._edit.pixels
            else:
                pixels = editing.read_pixels(image)
            found = _selected_pixels(context, image, pixels)
            if found is None:
                return {"CANCELLED"}
            box, crop, mask = found
            origin = (box[0], box[1])
            ops = _shifted(_flatten_ops(state["ops"], state["size"]), -box[0], -box[1])
            if mode in {"MOVE", "GIZMO"}:
                x0, y0, x1, y1 = box
                self._hole = (box, np.array(pixels[y0:y1, x0:x1], copy=True))
                raster.clear(pixels, mask, box, self._edit.premultiplied)
                editing.write_pixels(image, pixels)
        width, height = image.size
        x0, y0 = origin
        h, w = crop.shape[:2]
        if x0 >= width or y0 >= height or x0 + w <= 0 or y0 + h <= 0:
            # Pasted outside the image (a smaller image): under the cursor.
            center = self._mapping.to_pixel(float(event.mouse_region_x), float(event.mouse_region_y))
            origin = (int(round(center[0] - w / 2.0)), int(round(center[1] - h / 2.0)))
        self._crop, self._mask, self._origin, self._ops = crop, mask, tuple(origin), ops
        self._offset = (0.0, 0.0)
        self._scale = (1.0, 1.0)
        self._angle = 0.0
        self._pivot = (origin[0] + w / 2.0, origin[1] + h / 2.0)
        self._start_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self._last_mouse = self._start_mouse
        self._start_pixel = self._mapping.to_pixel(*self._start_mouse)
        self._texture = None
        try:
            self._texture = editing.make_texture(editing.display_pixels(crop, mask))
        except (ValueError, TypeError, RuntimeError, *DATA_ERRORS) as exc:
            warn_once("image_selection.texture", "Could not preview the floating pixels", exc)
        _FLOATING["operator"] = self
        context.window_manager.modal_handler_add(self)
        if mode == "GIZMO" and self.handle != "MOVE":
            text = "Scale: Shift keeps the proportions, Alt from the center, release: confirm, Esc: cancel"
            if self.handle == "ROTATE":
                text = "Rotate: Shift in 15 degree steps, release: confirm, Esc: cancel"
        elif mode == "GIZMO":
            text = "Move: Shift: precise, release: confirm, Esc: cancel"
        else:
            text = "Move: mouse or arrow keys, Shift: precise, click or Enter: confirm, Esc: cancel"
        context.area.header_text_set(bpy.app.translations.pgettext_iface(text))
        editing.tag_redraw(context)
        return {"RUNNING_MODAL"}

    def _system_clipboard(self, context, image):
        """(straight linear pixels, mask) of the system clipboard image, or None."""
        space = editing.paint_space(context)
        before = set(bpy.data.images)
        try:
            if not bpy.ops.image.clipboard_paste.poll():
                return None
            bpy.ops.image.clipboard_paste()
        except RuntimeError:
            return None
        finally:
            if space is not None and space.image != image:
                space.image = image
        pasted = [candidate for candidate in bpy.data.images if candidate not in before]
        if not pasted:
            return None
        source = pasted[0]
        try:
            pixels = editing.read_pixels(source)
            crop = editing.to_straight_linear(source, pixels)
        finally:
            bpy.data.images.remove(source)
        return crop, np.ones(crop.shape[:2], dtype=np.float32)

    def _placed(self):
        return (self._origin[0] + int(round(self._offset[0])), self._origin[1] + int(round(self._offset[1])))

    def _plain(self):
        """Whether the pixels only move (no scale, no rotation)."""
        return abs(self._angle) < 1.0e-9 and abs(self._scale[0] - 1.0) < 1.0e-9 and abs(self._scale[1] - 1.0) < 1.0e-9

    def _forward(self, x, y):
        """Where the image point (x, y) of the floating pixels ends up."""
        if self._plain():
            placed = self._placed()
            return (x + placed[0] - self._origin[0], y + placed[1] - self._origin[1])
        px, py = self._pivot
        cos, sin = math.cos(self._angle), math.sin(self._angle)
        dx, dy = (x - px) * self._scale[0], (y - py) * self._scale[1]
        return (px + cos * dx - sin * dy + self._offset[0], py + sin * dx + cos * dy + self._offset[1])

    def _gizmo_update(self, event):
        mouse = self._mapping.to_pixel(float(event.mouse_region_x), float(event.mouse_region_y))
        h, w = self._crop.shape[:2]
        x0, y0 = self._origin
        x1, y1 = x0 + w, y0 + h
        handle = self.handle
        if handle == "ROTATE":
            center = (x0 + w / 2.0, y0 + h / 2.0)
            angle = math.atan2(mouse[1] - center[1], mouse[0] - center[0]) - math.atan2(
                self._start_pixel[1] - center[1], self._start_pixel[0] - center[0])
            if event.shift:
                angle = round(angle / _ROTATE_SNAP) * _ROTATE_SNAP
            self._pivot, self._angle, self._scale, self._offset = center, angle, (1.0, 1.0), (0.0, 0.0)
            return
        # Scale: the opposite side stays (Alt: the center stays).
        horizontal = handle in {"E", "NE", "SE", "W", "NW", "SW"}
        vertical = handle in {"N", "NE", "NW", "S", "SE", "SW"}
        moving_x = x1 if "E" in handle else x0
        moving_y = y1 if "N" in handle else y0
        if event.alt:
            anchor = ((x0 + x1) / 2.0, (y0 + y1) / 2.0)
        else:
            anchor = (x0 if "E" in handle else x1, y0 if "N" in handle else y1)
        sx = (mouse[0] - anchor[0]) / (moving_x - anchor[0]) if horizontal and abs(moving_x - anchor[0]) > 1.0e-9 else 1.0
        sy = (mouse[1] - anchor[1]) / (moving_y - anchor[1]) if vertical and abs(moving_y - anchor[1]) > 1.0e-9 else 1.0
        if event.shift:
            if horizontal and vertical:
                size = max(abs(sx), abs(sy))
                sx, sy = math.copysign(size, sx), math.copysign(size, sy)
            elif horizontal:
                sy = abs(sx)
            else:
                sx = abs(sy)
        # Never collapse to nothing (a flip goes through a sliver).
        sx = math.copysign(max(abs(sx), 1.0 / max(w, 1)), sx)
        sy = math.copysign(max(abs(sy), 1.0 / max(h, 1)), sy)
        self._pivot, self._scale, self._angle, self._offset = anchor, (sx, sy), 0.0, (0.0, 0.0)

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except (*DATA_ERRORS, ValueError, TypeError) as exc:
            warn_once("image_selection.transform", "Placing the pixels stopped", exc)
            return self._cancel(context)

    def _modal(self, context, event):
        if bpy.data.images.get(self._image_name) is None or editing.paint_image(context) is None:
            return self._cancel(context)
        gizmo = self.mode == "GIZMO"
        if gizmo and self.handle != "MOVE" and event.type in _MOVE_EVENTS | {"LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_ALT", "RIGHT_ALT"}:
            self._gizmo_update(event)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if gizmo and event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return self._confirm(context)
        if event.type in _MOVE_EVENTS:
            mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            factor = 0.25 if event.shift else 1.0
            scale_x, scale_y = self._mapping.scale_x, self._mapping.scale_y
            self._offset = (
                self._offset[0] + (mouse[0] - self._last_mouse[0]) * factor / scale_x,
                self._offset[1] + (mouse[1] - self._last_mouse[1]) * factor / scale_y,
            )
            self._last_mouse = mouse
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.value == "PRESS" and event.type in _NUDGE:
            dx, dy = _NUDGE[event.type]
            step = 10.0 if event.shift else 1.0
            self._offset = (round(self._offset[0]) + dx * step, round(self._offset[1]) + dy * step)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.value == "PRESS" and event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"} and not (gizmo and event.type == "LEFTMOUSE"):
            return self._confirm(context)
        if event.value == "PRESS" and event.type in {"ESC", "RIGHTMOUSE"}:
            return self._cancel(context)
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE", "MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM"}:
            # Panning and zooming while placing: the mapping follows.
            self._remap = True
            return {"PASS_THROUGH"}
        return {"RUNNING_MODAL"}

    def _confirm(self, context):
        image = bpy.data.images.get(self._image_name)
        edit = self._edit
        if edit is None:
            edit = editing.PixelEdit(context, image)
            if not edit.begin():
                return self._end(context, {"CANCELLED"})
        if self._plain():
            source = editing.from_straight_linear(image, self._crop)
            placed = self._placed()
            raster.paste(edit.pixels, source, self._mask, placed, edit.premultiplied)
            ops = _shifted(self._ops, placed[0], placed[1])
        else:
            self._paste_transformed(image, edit)
            ox, oy = self._origin
            ops = [
                (op, None if polygon is None else [self._forward(x + ox, y + oy) for x, y in polygon])
                for op, polygon in self._ops
            ]
        edit.commit()
        set_selection(image, ops)
        if raster.mask_box(selection_mask(_SELECTION)) is None:
            clear_selection()
        return self._end(context, {"FINISHED"})

    def _paste_transformed(self, image, edit):
        h, w = self._crop.shape[:2]
        ox, oy = self._origin
        corners = [self._forward(x, y) for x, y in ((ox, oy), (ox + w, oy), (ox + w, oy + h), (ox, oy + h))]
        width, height = image.size
        box = raster.bounds([corners], 1.0, width, height)
        if box is None:
            return
        # Inverse map: output point q -> crop point.
        px, py = self._pivot
        sx, sy = self._scale
        cos, sin = math.cos(self._angle), math.sin(self._angle)
        matrix = ((cos / sx, sin / sx), (-sin / sy, cos / sy))
        tx, ty = px + self._offset[0], py + self._offset[1]
        offset = (
            px - ox - (matrix[0][0] * tx + matrix[0][1] * ty),
            py - oy - (matrix[1][0] * tx + matrix[1][1] * ty),
        )
        source = np.array(self._crop, dtype=np.float32, copy=True)
        source[..., 3] *= self._mask
        resampled = raster.affine_resample(source, matrix, offset, box)
        encoded = editing.from_straight_linear(image, resampled)
        x0, y0, x1, y1 = box
        raster.paste(edit.pixels, encoded, np.ones((y1 - y0, x1 - x0), dtype=np.float32), (x0, y0), edit.premultiplied)

    def _cancel(self, context):
        if self._edit is not None and self._hole is not None:
            box, original = self._hole
            try:
                self._edit.restore(original, box)
            except (*DATA_ERRORS, ValueError) as exc:
                warn_once("image_selection.restore", "Could not put the pixels back; use Undo", exc)
        return self._end(context, {"CANCELLED"})

    def _end(self, context, result):
        if _FLOATING.get("operator") is self:
            _FLOATING.clear()
        self._texture = None
        if context.area is not None:
            context.area.header_text_set(None)
        editing.tag_redraw(context)
        return result

    def draw_floating(self, context, mapping):
        if getattr(self, "_remap", False):
            self._mapping = mapping
            self._remap = False
        ox, oy = self._origin
        h, w = self._crop.shape[:2]
        corners = [mapping.to_region(*self._forward(x, y)) for x, y in ((ox, oy), (ox + w, oy), (ox + w, oy + h), (ox, oy + h))]
        if self._texture is not None:
            editing.draw_texture(self._texture, corners)
        for _op, polygon in self._ops:
            if polygon is not None:
                editing.draw_dashed([mapping.to_region(*self._forward(px + ox, py + oy)) for px, py in polygon], closed=True)
        if self.mode == "GIZMO":
            editing.draw_lines(corners, (0.2, 0.6, 1.0, 0.8), 1.0, closed=True)


# -- toolbar -----------------------------------------------------------------------------


def draw_tool_settings(context, layout, _tool):
    row = layout.row(align=True)
    row.operator(BIE_OT_ImageSelectAll.bl_idname, text="All").action = "SELECT"
    row.operator(BIE_OT_ImageSelectAll.bl_idname, text="None").action = "DESELECT"
    row.operator(BIE_OT_ImageSelectAll.bl_idname, text="Invert").action = "INVERT"
    row = layout.row(align=True)
    row.operator(BIE_OT_ImageSelectionCopy.bl_idname, text="Copy", icon="COPYDOWN")
    row.operator(BIE_OT_ImageSelectionCut.bl_idname, text="Cut")
    row.operator(BIE_OT_ImageSelectionTransform.bl_idname, text="Paste", icon="PASTEDOWN").mode = "PASTE"
    row = layout.row(align=True)
    row.operator(BIE_OT_ImageSelectionTransform.bl_idname, text="Duplicate", icon="DUPLICATE").mode = "DUPLICATE"
    row.operator(BIE_OT_ImageSelectionTransform.bl_idname, text="Move", icon="VIEW_PAN").mode = "MOVE"
    row.operator(BIE_OT_ImageSelectionDelete.bl_idname, text="Delete", icon="TRASH")


def _select_keymap(shape):
    return tuple(
        (BIE_OT_ImageSelect.bl_idname, dict({"type": "LEFTMOUSE", "value": "PRESS"}, **modifier), {"properties": [("shape", shape), ("mode", mode)]})
        for modifier, mode in (({}, "SET"), ({"shift": True}, "ADD"), ({"ctrl": True}, "SUB"))
    ) + (
        # With a Select tool, X clears the selected pixels (as in Grease Pencil).
        (BIE_OT_ImageSelectionDelete.bl_idname, {"type": "X", "value": "PRESS"}, None),
        (BIE_OT_ImageSelectAll.bl_idname, {"type": "D", "value": "PRESS", "ctrl": True}, {"properties": [("action", "DESELECT")]}),
    )


_TOOL_INFO = (
    ("BOX", "bie.image_select_box", "Select Box", "ops.generic.select_box",
     "Select pixels in a rectangle. Shift adds, Ctrl subtracts, a click or Ctrl+D deselects. Drag the gizmo to move, scale or rotate the selected pixels; Ctrl+C, Ctrl+V, Shift+D, G and X work on them"),
    ("ELLIPSE", "bie.image_select_ellipse", "Select Ellipse", "ops.generic.select_circle",
     "Select pixels in an ellipse. Shift adds, Ctrl subtracts, a click or Ctrl+D deselects. Drag the gizmo to move, scale or rotate the selected pixels"),
    ("LASSO", "bie.image_select_lasso", "Select Lasso", "ops.generic.select_lasso",
     "Select pixels in a free hand area. Shift adds, Ctrl subtracts, a click or Ctrl+D deselects. Drag the gizmo to move, scale or rotate the selected pixels"),
)


def _make_tool(shape, idname, label, icon, description):
    return type("BIE_TOOL_ImageSelect" + shape.title(), (WorkSpaceTool,), {
        "bl_space_type": "IMAGE_EDITOR",
        "bl_context_mode": "PAINT",
        "bl_idname": idname,
        "bl_label": label,
        "bl_description": description,
        "bl_icon": icon,
        "bl_widget": None,
        "bl_cursor": "CROSSHAIR",
        "bl_keymap": _select_keymap(shape),
        "draw_settings": staticmethod(draw_tool_settings),
    })


TOOLS = tuple(_make_tool(*info) for info in _TOOL_INFO)
# After the native paint tools (Mask is the last of them).
TOOLBAR_ANCHOR = "builtin_brush.mask"
_REGISTERED_TOOLS = []


def _register_tools():
    head = TOOLS[0]
    try:
        bpy.utils.register_tool(head, after={TOOLBAR_ANCHOR}, separator=True, group=True)
        _REGISTERED_TOOLS.append(head)
    except (ValueError, RuntimeError, *DATA_ERRORS) as exc:
        warn_once("image_selection.tool", "Could not add the pixel selection tools", exc)
        return
    for tool in TOOLS[1:]:
        try:
            bpy.utils.register_tool(tool, after={head.bl_idname})
            _REGISTERED_TOOLS.append(tool)
        except (ValueError, RuntimeError, *DATA_ERRORS) as exc:
            warn_once("image_selection.tool." + tool.bl_idname, "Could not add a pixel selection tool", exc)


def _unregister_tools():
    while _REGISTERED_TOOLS:
        tool = _REGISTERED_TOOLS.pop()
        try:
            bpy.utils.unregister_tool(tool)
        except (ValueError, RuntimeError, *DATA_ERRORS):
            pass


# -- shortcuts ---------------------------------------------------------------------------

_KEYMAP_ITEMS = []
# (operator, key, modifiers, properties). They live in the "Image" keymap:
# Blender turns the "Image Paint" one off while a tool other than a brush is
# active. Each operator only runs in Paint mode and passes the key on when
# there is nothing to do (no selection, nothing copied), so Blender's own
# shortcuts keep working.
_SHORTCUTS = (
    (BIE_OT_ImageSelectionCopy.bl_idname, "C", {"ctrl": True}, {}),
    (BIE_OT_ImageSelectionCut.bl_idname, "X", {"ctrl": True}, {}),
    (BIE_OT_ImageSelectionTransform.bl_idname, "V", {"ctrl": True}, {"mode": "PASTE"}),
    (BIE_OT_ImageSelectionTransform.bl_idname, "V", {"ctrl": True, "shift": True}, {"mode": "PASTE_SYSTEM"}),
    (BIE_OT_ImageSelectionTransform.bl_idname, "D", {"shift": True}, {"mode": "DUPLICATE"}),
    (BIE_OT_ImageSelectionTransform.bl_idname, "G", {}, {"mode": "MOVE"}),
    (BIE_OT_ImageSelectionDelete.bl_idname, "DEL", {}, {}),
    (BIE_OT_ImageSelectAll.bl_idname, "A", {"ctrl": True}, {"action": "SELECT"}),
    (BIE_OT_ImageSelectAll.bl_idname, "A", {"alt": True}, {"action": "DESELECT"}),
    (BIE_OT_ImageSelectAll.bl_idname, "D", {"ctrl": True}, {"action": "DESELECT"}),
    (BIE_OT_ImageSelectAll.bl_idname, "I", {"ctrl": True}, {"action": "INVERT"}),
)


def _register_keymaps():
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig is None:
        return
    keymap = keyconfig.keymaps.new(name="Image", space_type="IMAGE_EDITOR")
    for idname, key, modifiers, properties in _SHORTCUTS:
        item = keymap.keymap_items.new(idname, key, "PRESS", **modifiers)
        for name, value in properties.items():
            setattr(item.properties, name, value)
        _KEYMAP_ITEMS.append((keymap, item))


def _unregister_keymaps():
    while _KEYMAP_ITEMS:
        keymap, item = _KEYMAP_ITEMS.pop()
        try:
            keymap.keymap_items.remove(item)
        except (ReferenceError, RuntimeError, *DATA_ERRORS):
            pass


classes = (
    BIE_OT_ImageSelect,
    BIE_OT_ImageSelectAll,
    BIE_OT_ImageSelectionCopy,
    BIE_OT_ImageSelectionCut,
    BIE_OT_ImageSelectionDelete,
    BIE_OT_ImageSelectionTransform,
)


@bpy.app.handlers.persistent
def bie_image_selection_load_post(*_args):
    """A new file starts without a selection.

    The selection is keyed by image name and size, so an "Untitled" image of
    the same size in the next file showed (and cut) the old file's selection.
    The clipboard stays: copying between files is wanted.
    """
    _SELECTION.clear()
    _FLOATING.clear()
    _GESTURE.clear()


def register():
    register_classes(classes)
    append_handler_once(bpy.app.handlers.load_post, bie_image_selection_load_post)
    if bpy.app.background:
        return
    _register_tools()
    _register_keymaps()
    editing.add_overlay(_draw_overlay)


def unregister():
    remove_handlers_by_name(bpy.app.handlers.load_post, bie_image_selection_load_post.__name__)
    editing.remove_overlay(_draw_overlay)
    _unregister_keymaps()
    _unregister_tools()
    _SELECTION.clear()
    _CLIPBOARD.clear()
    _FLOATING.clear()
    _GESTURE.clear()
    unregister_classes(classes)
