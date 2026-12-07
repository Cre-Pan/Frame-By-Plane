"""Rotate Canvas and Layer Navigator.

Ideas from Grease Pencil Tools by Samuel Bernou (GPL), once bundled with Blender
(no code copied):

* **Rotate Canvas** (``Ctrl+Alt`` + middle mouse in the 3D Viewport): turns the
  view around the center of the screen like a sheet of paper on the desk. Shift
  snaps to 15 degree steps, Esc or right-click puts it back. Through the camera
  it turns the camera around its own axis (the render turns with it): Reset
  Canvas Rotation brings the camera back to where it was before.
* **Layer Navigator** (hold ``Y`` in Draw, Edit and Sculpt mode): the layers of
  the active Grease Pencil, top first, open in a list under the cursor. Release
  ``Y`` over a layer to make it active; a click on the dot hides or shows the
  layer, a click on the square locks or unlocks it. A quick tap of ``Y`` still
  opens Blender's Active Layer menu.
"""

from __future__ import annotations

import math
import time

import bpy
from mathutils import Matrix, Quaternion, Vector

from ._shared import ADDON_PACKAGE
from ._shared.errors import DATA_ERRORS
from ._shared.keymaps import native_keymap_names, unregister_keymap_items
from ._shared.log import warn_once

CAMERA_ROLL_PROPERTY = "bgp_canvas_roll"
SNAP_STEP = math.radians(15.0)
_TAP_SECONDS = 0.22
_TAP_PIXELS = 6.0
_ADDON_KEYMAPS = []


def _prefs():
    try:
        return bpy.context.preferences.addons[ADDON_PACKAGE].preferences
    except (KeyError, AttributeError):
        return None


# -- Rotate Canvas: math ---------------------------------------------------------------

def screen_angle(x, y, center_x, center_y):
    return math.atan2(y - center_y, x - center_x)


def unwrap(delta):
    """Bring an angle difference into -pi..pi."""
    return (delta + math.pi) % (2.0 * math.pi) - math.pi


def snapped(angle, snap):
    return round(angle / SNAP_STEP) * SNAP_STEP if snap else angle


def rolled_view(rotation, angle):
    """View rotation turned so the drawing on screen turns by ``angle`` (counter-clockwise)."""
    return rotation @ Quaternion((0.0, 0.0, 1.0), -angle)


def rolled_camera(matrix, angle):
    """Camera matrix turned around its own view axis, same sense as ``rolled_view``."""
    location = matrix.to_translation()
    rotated = matrix @ Matrix.Rotation(-angle, 4, "Z")
    rotated.translation = location
    return rotated


def level_view(rotation):
    """The same view direction with the roll taken away: world up (or +Y, looking
    straight down or up) points up on screen."""
    back = (rotation @ Vector((0.0, 0.0, 1.0))).normalized()
    up = Vector((0.0, 0.0, 1.0))
    if abs(back.dot(up)) > 0.999:
        up = Vector((0.0, 1.0, 0.0))
    right = up.cross(back).normalized()
    up = back.cross(right).normalized()
    return Matrix((right, up, back)).transposed().to_quaternion()


def _in_camera(rv3d):
    return rv3d is not None and rv3d.view_perspective == "CAMERA"


def reset_camera_roll(camera):
    """Turn ``camera`` back by the roll Rotate Canvas gave it. Returns True if it moved."""
    angle = float(camera.get(CAMERA_ROLL_PROPERTY, 0.0) or 0.0)
    if CAMERA_ROLL_PROPERTY in camera:
        del camera[CAMERA_ROLL_PROPERTY]
    if abs(angle) < 1.0e-9:
        return False
    camera.matrix_world = rolled_camera(camera.matrix_world.copy(), -angle)
    return True


class VIEW3D_OT_bgp_rotate_canvas(bpy.types.Operator):
    bl_idname = "view3d.bgp_rotate_canvas"
    bl_label = "Rotate Canvas"
    bl_description = (
        "Turn the view around the center of the screen like a sheet of paper. Shift snaps to "
        "15 degrees, Esc puts it back. Through the camera, the camera turns (and the render with it)"
    )
    bl_options = {"REGISTER", "BLOCKING"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and context.region_data is not None

    def invoke(self, context, event):
        region = context.region
        rv3d = context.region_data
        self._center = (region.width / 2.0, region.height / 2.0)
        self._start = screen_angle(event.mouse_region_x, event.mouse_region_y, *self._center)
        self._last = self._start
        self._turned = 0.0
        self._angle = 0.0
        self._camera = context.scene.camera if _in_camera(rv3d) else None
        if self._camera is not None:
            self._camera_matrix = self._camera.matrix_world.copy()
            self._camera_roll = float(self._camera.get(CAMERA_ROLL_PROPERTY, 0.0) or 0.0)
        else:
            self._view_rotation = rv3d.view_rotation.copy()
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {"RUNNING_MODAL"}

    def _status(self, context):
        context.area.header_text_set(
            f"Rotate Canvas: {math.degrees(self._angle):.0f}°   Shift: 15° steps   Esc: cancel"
        )

    def _apply(self, context, angle):
        if self._camera is not None:
            self._camera.matrix_world = rolled_camera(self._camera_matrix, angle)
        else:
            context.region_data.view_rotation = rolled_view(self._view_rotation, angle)
        context.area.tag_redraw()

    def _restore(self, context):
        self._apply(context, 0.0)

    def modal(self, context, event):
        if event.type == "MOUSEMOVE" or event.type in {"LEFT_SHIFT", "RIGHT_SHIFT"}:
            now = screen_angle(event.mouse_region_x, event.mouse_region_y, *self._center)
            self._turned += unwrap(now - self._last)
            self._last = now
            self._angle = snapped(self._turned, event.shift)
            self._apply(context, self._angle)
            self._status(context)
            return {"RUNNING_MODAL"}
        if event.type in {"MIDDLEMOUSE", "LEFTMOUSE", "RET", "NUMPAD_ENTER"} and event.value == "RELEASE":
            return self._finish(context)
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self._restore(context)
            context.area.header_text_set(None)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}

    def _finish(self, context):
        context.area.header_text_set(None)
        if self._camera is not None:
            self._camera[CAMERA_ROLL_PROPERTY] = self._camera_roll + self._angle
            # The camera is scene data: one undo step brings it back.
            bpy.ops.ed.undo_push(message="Rotate Canvas")
        return {"FINISHED"}


class VIEW3D_OT_bgp_reset_canvas_rotation(bpy.types.Operator):
    bl_idname = "view3d.bgp_reset_canvas_rotation"
    bl_label = "Reset Canvas Rotation"
    bl_description = (
        "Take the roll away from the view; through the camera, turn the camera back by what "
        "Rotate Canvas turned it"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and context.region_data is not None

    def execute(self, context):
        rv3d = context.region_data
        if _in_camera(rv3d):
            camera = context.scene.camera
            if camera is None or not reset_camera_roll(camera):
                self.report({"INFO"}, "The camera was not turned by Rotate Canvas")
                return {"CANCELLED"}
        else:
            rv3d.view_rotation = level_view(rv3d.view_rotation)
        context.area.tag_redraw()
        return {"FINISHED"}


def draw_view_menu(self, _context):
    layout = self.nav_layout
    layout.separator()
    layout.operator(VIEW3D_OT_bgp_reset_canvas_rotation.bl_idname, icon="FILE_REFRESH")


# -- Layer Navigator -------------------------------------------------------------------

def navigator_rows(grease_pencil):
    """[(node, depth, is_group)] of every layer and group, topmost first."""
    rows = []

    def walk(nodes, depth):
        for node in reversed(list(nodes)):
            is_group = isinstance(node, bpy.types.GreasePencilLayerGroup)
            rows.append((node, depth, is_group))
            if is_group:
                walk(node.children, depth + 1)

    walk(grease_pencil.root_nodes, 0)
    return rows


class NavigatorLayout:
    """Where every row sits on screen, the active layer under the cursor."""

    def __init__(self, rows, active, mouse_x, mouse_y, region_width, region_height, scale=1.0):
        self.rows = rows
        self.row_height = round(24 * scale)
        self.width = round(240 * scale)
        self.indent = round(14 * scale)
        self.icon_size = round(16 * scale)
        index = next((i for i, (node, _d, _g) in enumerate(rows) if node == active), 0)
        top = mouse_y + self.row_height * (index + 0.5)
        height = self.row_height * len(rows)
        top = min(max(top, height), region_height)
        left = mouse_x - self.width * 0.5
        self.left = min(max(left, 0), max(region_width - self.width, 0))
        self.top = top

    def row_rect(self, index):
        y1 = self.top - self.row_height * (index + 1)
        return self.left, y1, self.left + self.width, y1 + self.row_height

    def lock_rect(self, index):
        x0, y0, x1, y1 = self.row_rect(index)
        s = self.icon_size
        cy = (y0 + y1) * 0.5
        return x1 - s - 6, cy - s * 0.5, x1 - 6, cy + s * 0.5

    def eye_rect(self, index):
        x0, y0, x1, y1 = self.lock_rect(index)
        s = self.icon_size
        return x0 - s - 6, y0, x0 - 6, y1

    def hit(self, x, y):
        """(row index or None, part: 'ROW', 'EYE' or 'LOCK')."""
        for index in range(len(self.rows)):
            x0, y0, x1, y1 = self.row_rect(index)
            if x0 <= x <= x1 and y0 <= y < y1:
                for part, rect in (("EYE", self.eye_rect(index)), ("LOCK", self.lock_rect(index))):
                    if rect[0] - 3 <= x <= rect[2] + 3:
                        return index, part
                return index, "ROW"
        return None, "ROW"


def _rect_batch(shader, rects):
    from gpu_extras.batch import batch_for_shader

    coords, indices = [], []
    for x0, y0, x1, y1 in rects:
        base = len(coords)
        coords += [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        indices += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    return batch_for_shader(shader, "TRIS", {"pos": coords}, indices=indices)


def _draw_rects(rects, color):
    if not rects:
        return
    import gpu

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    shader.uniform_float("color", color)
    _rect_batch(shader, rects).draw(shader)


def _draw_circle(cx, cy, radius, color, filled):
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    shader.uniform_float("color", color)
    points = [(cx + radius * math.cos(a * math.tau / 16), cy + radius * math.sin(a * math.tau / 16)) for a in range(16)]
    if filled:
        batch = batch_for_shader(shader, "TRI_FAN", {"pos": [(cx, cy)] + points + [points[0]]})
    else:
        batch = batch_for_shader(shader, "LINE_LOOP", {"pos": points})
    batch.draw(shader)


def _draw_navigator(operator, _context):
    import blf
    import gpu

    layout = operator.nav_layout
    if layout is None:
        return
    gpu.state.blend_set("ALPHA")
    theme_text = (0.92, 0.92, 0.92, 1.0)
    dim_text = (0.55, 0.55, 0.55, 1.0)
    count = len(layout.rows)
    x0, _y0, x1, _y1 = layout.row_rect(0)
    _draw_rects([(x0 - 2, layout.top - layout.row_height * count - 2, x1 + 2, layout.top + 2)], (0.08, 0.08, 0.08, 0.92))
    font = 0
    blf.size(font, max(9, round(layout.row_height * 0.5)))
    for index, (node, depth, is_group) in enumerate(layout.rows):
        rect = layout.row_rect(index)
        if node == operator.active:
            _draw_rects([rect], (0.28, 0.45, 0.75, 0.95))
        elif index == operator.hover:
            _draw_rects([rect], (0.3, 0.3, 0.3, 0.9))
        text_x = rect[0] + 8 + depth * layout.indent
        text_y = rect[1] + layout.row_height * 0.3
        blf.position(font, text_x, text_y, 0)
        blf.color(font, *(dim_text if node.hide else theme_text))
        label = ("▾ " if getattr(node, "is_expanded", True) else "▸ ") + node.name if is_group else node.name
        blf.draw(font, label)
        ex0, ey0, ex1, ey1 = layout.eye_rect(index)
        _draw_circle((ex0 + ex1) * 0.5, (ey0 + ey1) * 0.5, (ex1 - ex0) * 0.32, theme_text if not node.hide else dim_text, not node.hide)
        lx0, ly0, lx1, ly1 = layout.lock_rect(index)
        inset = (lx1 - lx0) * 0.22
        lock_rect = (lx0 + inset, ly0 + inset, lx1 - inset, ly1 - inset * 1.6)
        if node.lock:
            _draw_rects([lock_rect], (0.95, 0.7, 0.3, 1.0))
        else:
            r = lock_rect
            border = 1.0
            _draw_rects(
                [(r[0], r[1], r[2], r[1] + border), (r[0], r[3] - border, r[2], r[3]),
                 (r[0], r[1], r[0] + border, r[3]), (r[2] - border, r[1], r[2], r[3])],
                dim_text,
            )
    gpu.state.blend_set("NONE")


def _active_grease_pencil(context):
    obj = context.active_object
    data = getattr(obj, "data", None)
    return data if isinstance(data, bpy.types.GreasePencil) else None


class GREASE_PENCIL_OT_bgp_layer_navigator(bpy.types.Operator):
    bl_idname = "grease_pencil.bgp_layer_navigator"
    bl_label = "Layer Navigator"
    bl_description = (
        "Hold to list the layers under the cursor and release over one to make it active; click "
        "the dot to hide or show a layer, the square to lock it. A quick tap opens the Active Layer menu"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and _active_grease_pencil(context) is not None
        )

    def invoke(self, context, event):
        data = _active_grease_pencil(context)
        rows = navigator_rows(data)
        if not rows:
            return {"PASS_THROUGH"}
        self.data = data
        self.active = data.layers.active
        self.key = event.type
        self.started = time.monotonic()
        self.start_mouse = (event.mouse_region_x, event.mouse_region_y)
        self.clicked = False
        self.hover = None
        scale = context.preferences.system.ui_scale
        region = context.region
        self.nav_layout = NavigatorLayout(
            rows, self.active, event.mouse_region_x, event.mouse_region_y, region.width, region.height, scale
        )
        self.hover, _part = self.nav_layout.hit(event.mouse_region_x, event.mouse_region_y)
        self._handle = bpy.types.SpaceView3D.draw_handler_add(_draw_navigator, (self, context), "WINDOW", "POST_PIXEL")
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def _end(self, context):
        if getattr(self, "_handle", None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, "WINDOW")
            self._handle = None
        if context.area is not None:
            context.area.tag_redraw()

    def _set_active(self, node):
        if isinstance(node, bpy.types.GreasePencilLayer):
            self.data.layers.active = node
            self.active = node

    def modal(self, context, event):
        x, y = event.mouse_region_x, event.mouse_region_y
        if event.type == "MOUSEMOVE":
            self.hover, _part = self.nav_layout.hit(x, y)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            index, part = self.nav_layout.hit(x, y)
            if index is not None:
                node = self.nav_layout.rows[index][0]
                if part == "EYE":
                    node.hide = not node.hide
                elif part == "LOCK":
                    node.lock = not node.lock
                else:
                    self._set_active(node)
                self.clicked = True
                self.data.update_tag()
                context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == self.key and event.value == "RELEASE":
            self._end(context)
            moved = math.dist(self.start_mouse, (x, y)) > _TAP_PIXELS
            if not moved and not self.clicked and time.monotonic() - self.started < _TAP_SECONDS:
                try:
                    bpy.ops.wm.call_menu("INVOKE_DEFAULT", name="GREASE_PENCIL_MT_layer_active")
                except DATA_ERRORS:
                    pass
                return {"CANCELLED"}
            index, part = self.nav_layout.hit(x, y)
            if index is not None and part == "ROW":
                self._set_active(self.nav_layout.rows[index][0])
            return {"FINISHED"}
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self._end(context)
            return {"FINISHED"} if self.clicked else {"CANCELLED"}
        return {"RUNNING_MODAL"}

    def cancel(self, context):
        self._end(context)


# -- Keymaps ---------------------------------------------------------------------------

_NAVIGATOR_KEYMAPS = ("Grease Pencil Draw Mode", "Grease Pencil Paint Mode", "Grease Pencil Edit Mode", "Grease Pencil Sculpt Mode")


def refresh_keymaps():
    unregister_keymap_items(_ADDON_KEYMAPS)
    keyconfigs = getattr(bpy.context.window_manager, "keyconfigs", None)
    keyconfig = getattr(keyconfigs, "addon", None) if keyconfigs else None
    if keyconfig is None:
        return
    prefs = _prefs()
    try:
        if prefs is None or getattr(prefs, "canvas_rotate_enabled", True):
            keymap = keyconfig.keymaps.new(name="3D View", space_type="VIEW_3D", region_type="WINDOW")
            item = keymap.keymap_items.new(
                VIEW3D_OT_bgp_rotate_canvas.bl_idname, "MIDDLEMOUSE", "PRESS", ctrl=True, alt=True
            )
            _ADDON_KEYMAPS.append((keymap, item))
        if prefs is None or getattr(prefs, "layer_navigator_enabled", True):
            for name in native_keymap_names(_NAVIGATOR_KEYMAPS) or _NAVIGATOR_KEYMAPS[:1] + _NAVIGATOR_KEYMAPS[2:]:
                keymap = keyconfig.keymaps.new(name=name, space_type="EMPTY", region_type="WINDOW")
                item = keymap.keymap_items.new(GREASE_PENCIL_OT_bgp_layer_navigator.bl_idname, "Y", "PRESS")
                _ADDON_KEYMAPS.append((keymap, item))
    except DATA_ERRORS as exc:
        warn_once("canvas_tools.keymap", "Could not register the Rotate Canvas or Layer Navigator shortcut", exc)


_CLASSES = (VIEW3D_OT_bgp_rotate_canvas, VIEW3D_OT_bgp_reset_canvas_rotation, GREASE_PENCIL_OT_bgp_layer_navigator)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_view.append(draw_view_menu)
    refresh_keymaps()


def unregister():
    unregister_keymap_items(_ADDON_KEYMAPS)
    try:
        bpy.types.VIEW3D_MT_view.remove(draw_view_menu)
    except (ValueError, RuntimeError):
        pass
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
