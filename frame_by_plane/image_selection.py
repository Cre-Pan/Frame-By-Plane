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
* Ctrl+A selects all, Alt+A deselects, Ctrl+I inverts the selection.

Every change of pixels is one Ctrl+Z (see ``image_editing``). The selection
itself is not part of Undo and is not saved in the .blend file.
"""

from __future__ import annotations

import math

import bpy
from bpy.props import EnumProperty
from bpy.types import Operator, WorkSpaceTool

from . import image_editing as editing
from . import image_raster as raster
from .lazy_numpy import np  # NumPy loads on first use, not at Blender start
from .registration import register_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS, fbp_warn_once

_CLICK_PX = 3.0
_ELLIPSE_SEGMENTS = 128
_MOVE_EVENTS = frozenset({"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"})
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
        _SELECTION.update(image=image.name, size=tuple(image.size), ops=list(ops), mask=None)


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
    gesture = _GESTURE.get("operator")
    if gesture is not None:
        try:
            gesture.draw_gesture(context, mapping)
        except ReferenceError:
            _GESTURE.clear()


# -- selecting ---------------------------------------------------------------------------


class FBP_OT_ImageSelect(Operator):
    """Select pixels: drag to select, Shift adds, Ctrl subtracts, click deselects"""

    bl_idname = "fbp.image_select"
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


class FBP_OT_ImageSelectAll(Operator):
    """Select all pixels, none, or invert the selection"""

    bl_idname = "fbp.image_select_all"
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
    except (RuntimeError, *FBP_DATA_ERRORS) as exc:
        fbp_warn_once("image_selection.system_clipboard", "Could not copy the pixels to the system clipboard", exc)
    finally:
        if temporary is not None:
            try:
                bpy.data.images.remove(temporary)
            except (RuntimeError, *FBP_DATA_ERRORS):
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


class FBP_OT_ImageSelectionCopy(Operator):
    """Copy the selected pixels (also to the system clipboard)"""

    bl_idname = "fbp.image_selection_copy"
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


class FBP_OT_ImageSelectionCut(Operator):
    """Copy the selected pixels and clear them"""

    bl_idname = "fbp.image_selection_cut"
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


class FBP_OT_ImageSelectionDelete(Operator):
    """Clear the selected pixels (they become transparent)"""

    bl_idname = "fbp.image_selection_delete"
    bl_label = "Delete Pixels"

    @classmethod
    def poll(cls, context):
        return _has_selection(context)

    def execute(self, context):
        image = editing.paint_image(context)
        return {"FINISHED"} if delete_selection(context, image) else {"CANCELLED"}


# -- floating pixels (paste, duplicate, move) ----------------------------------------------


class FBP_OT_ImageSelectionTransform(Operator):
    """Place pixels: move the mouse, click or Enter to confirm, Esc to cancel"""

    bl_idname = "fbp.image_selection_transform"
    bl_label = "Place Pixels"
    bl_options = {"BLOCKING"}

    mode: EnumProperty(
        name="Mode",
        items=(
            ("MOVE", "Move", "Move the selected pixels"),
            ("DUPLICATE", "Duplicate", "Duplicate the selected pixels and move the copy"),
            ("PASTE", "Paste", "Paste the copied pixels"),
            ("PASTE_SYSTEM", "Paste from Clipboard", "Paste the image on the system clipboard"),
        ),
        default="MOVE",
    )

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
            if mode == "MOVE":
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
            if mode == "MOVE":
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
        self._start_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self._last_mouse = self._start_mouse
        self._texture = None
        try:
            self._texture = editing.make_texture(editing.display_pixels(crop, mask))
        except (ValueError, TypeError, RuntimeError, *FBP_DATA_ERRORS) as exc:
            fbp_warn_once("image_selection.texture", "Could not preview the floating pixels", exc)
        _FLOATING["operator"] = self
        context.window_manager.modal_handler_add(self)
        context.area.header_text_set(bpy.app.translations.pgettext_iface(
            "Move: mouse or arrow keys, Shift: precise, click or Enter: confirm, Esc: cancel"
        ))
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

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except (*FBP_DATA_ERRORS, ValueError, TypeError) as exc:
            fbp_warn_once("image_selection.transform", "Placing the pixels stopped", exc)
            return self._cancel(context)

    def _modal(self, context, event):
        if bpy.data.images.get(self._image_name) is None or editing.paint_image(context) is None:
            return self._cancel(context)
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
        if event.value == "PRESS" and event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"}:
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
        source = editing.from_straight_linear(image, self._crop)
        placed = self._placed()
        raster.paste(edit.pixels, source, self._mask, placed, edit.premultiplied)
        edit.commit()
        set_selection(image, _shifted(self._ops, placed[0], placed[1]))
        if raster.mask_box(selection_mask(_SELECTION)) is None:
            clear_selection()
        return self._end(context, {"FINISHED"})

    def _cancel(self, context):
        if self._edit is not None and self._hole is not None:
            box, original = self._hole
            try:
                self._edit.restore(original, box)
            except (*FBP_DATA_ERRORS, ValueError) as exc:
                fbp_warn_once("image_selection.restore", "Could not put the pixels back; use Undo", exc)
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
        x, y = self._placed()
        h, w = self._crop.shape[:2]
        corners = [mapping.to_region(x, y), mapping.to_region(x + w, y), mapping.to_region(x + w, y + h), mapping.to_region(x, y + h)]
        if self._texture is not None:
            editing.draw_texture(self._texture, corners)
        for op, polygon in self._ops:
            if polygon is not None:
                editing.draw_dashed([mapping.to_region(px + x, py + y) for px, py in polygon], closed=True)


# -- toolbar -----------------------------------------------------------------------------


def draw_tool_settings(context, layout, _tool):
    row = layout.row(align=True)
    row.operator(FBP_OT_ImageSelectAll.bl_idname, text="All").action = "SELECT"
    row.operator(FBP_OT_ImageSelectAll.bl_idname, text="None").action = "DESELECT"
    row.operator(FBP_OT_ImageSelectAll.bl_idname, text="Invert").action = "INVERT"
    row = layout.row(align=True)
    row.operator(FBP_OT_ImageSelectionCopy.bl_idname, text="Copy", icon="COPYDOWN")
    row.operator(FBP_OT_ImageSelectionCut.bl_idname, text="Cut")
    row.operator(FBP_OT_ImageSelectionTransform.bl_idname, text="Paste", icon="PASTEDOWN").mode = "PASTE"
    row = layout.row(align=True)
    row.operator(FBP_OT_ImageSelectionTransform.bl_idname, text="Duplicate", icon="DUPLICATE").mode = "DUPLICATE"
    row.operator(FBP_OT_ImageSelectionTransform.bl_idname, text="Move", icon="VIEW_PAN").mode = "MOVE"
    row.operator(FBP_OT_ImageSelectionDelete.bl_idname, text="Delete", icon="TRASH")


def _select_keymap(shape):
    return tuple(
        (FBP_OT_ImageSelect.bl_idname, dict({"type": "LEFTMOUSE", "value": "PRESS"}, **modifier), {"properties": [("shape", shape), ("mode", mode)]})
        for modifier, mode in (({}, "SET"), ({"shift": True}, "ADD"), ({"ctrl": True}, "SUB"))
    )


_TOOL_INFO = (
    ("BOX", "fbp.image_select_box", "Select Box", "ops.generic.select_box",
     "Select pixels in a rectangle. Shift adds, Ctrl subtracts, a click deselects. Ctrl+C, Ctrl+V, Shift+D, G and Delete work on the selected pixels"),
    ("ELLIPSE", "fbp.image_select_ellipse", "Select Ellipse", "ops.generic.select_circle",
     "Select pixels in an ellipse. Shift adds, Ctrl subtracts, a click deselects"),
    ("LASSO", "fbp.image_select_lasso", "Select Lasso", "ops.generic.select_lasso",
     "Select pixels in a free hand area. Shift adds, Ctrl subtracts, a click deselects"),
)


def _make_tool(shape, idname, label, icon, description):
    return type("FBP_TOOL_ImageSelect" + shape.title(), (WorkSpaceTool,), {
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
    except (ValueError, RuntimeError, *FBP_DATA_ERRORS) as exc:
        fbp_warn_once("image_selection.tool", "Could not add the pixel selection tools", exc)
        return
    for tool in TOOLS[1:]:
        try:
            bpy.utils.register_tool(tool, after={head.bl_idname})
            _REGISTERED_TOOLS.append(tool)
        except (ValueError, RuntimeError, *FBP_DATA_ERRORS) as exc:
            fbp_warn_once("image_selection.tool." + tool.bl_idname, "Could not add a pixel selection tool", exc)


def _unregister_tools():
    while _REGISTERED_TOOLS:
        tool = _REGISTERED_TOOLS.pop()
        try:
            bpy.utils.unregister_tool(tool)
        except (ValueError, RuntimeError, *FBP_DATA_ERRORS):
            pass


# -- shortcuts ---------------------------------------------------------------------------

_KEYMAP_ITEMS = []
# (operator, key, modifiers, properties). They live in the "Image" keymap:
# Blender turns the "Image Paint" one off while a tool other than a brush is
# active. Each operator only runs in Paint mode and passes the key on when
# there is nothing to do (no selection, nothing copied), so Blender's own
# shortcuts keep working.
_SHORTCUTS = (
    (FBP_OT_ImageSelectionCopy.bl_idname, "C", {"ctrl": True}, {}),
    (FBP_OT_ImageSelectionCut.bl_idname, "X", {"ctrl": True}, {}),
    (FBP_OT_ImageSelectionTransform.bl_idname, "V", {"ctrl": True}, {"mode": "PASTE"}),
    (FBP_OT_ImageSelectionTransform.bl_idname, "V", {"ctrl": True, "shift": True}, {"mode": "PASTE_SYSTEM"}),
    (FBP_OT_ImageSelectionTransform.bl_idname, "D", {"shift": True}, {"mode": "DUPLICATE"}),
    (FBP_OT_ImageSelectionTransform.bl_idname, "G", {}, {"mode": "MOVE"}),
    (FBP_OT_ImageSelectionDelete.bl_idname, "DEL", {}, {}),
    (FBP_OT_ImageSelectAll.bl_idname, "A", {"ctrl": True}, {"action": "SELECT"}),
    (FBP_OT_ImageSelectAll.bl_idname, "A", {"alt": True}, {"action": "DESELECT"}),
    (FBP_OT_ImageSelectAll.bl_idname, "I", {"ctrl": True}, {"action": "INVERT"}),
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
        except (ReferenceError, RuntimeError, *FBP_DATA_ERRORS):
            pass


classes = (
    FBP_OT_ImageSelect,
    FBP_OT_ImageSelectAll,
    FBP_OT_ImageSelectionCopy,
    FBP_OT_ImageSelectionCut,
    FBP_OT_ImageSelectionDelete,
    FBP_OT_ImageSelectionTransform,
)


def register():
    register_classes(classes)
    if bpy.app.background:
        return
    _register_tools()
    _register_keymaps()
    editing.add_overlay(_draw_overlay)


def unregister():
    editing.remove_overlay(_draw_overlay)
    _unregister_keymaps()
    _unregister_tools()
    _SELECTION.clear()
    _CLIPBOARD.clear()
    _FLOATING.clear()
    _GESTURE.clear()
    unregister_classes(classes)
