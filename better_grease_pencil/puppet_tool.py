"""Puppet tool for Grease Pencil Draw and Edit mode.

Pins hold the drawing like a puppet: click to add a pin, drag a pin to bend
the strokes of the current frame around the other pins, which stay put.

- click: adds a pin (dragging right away moves it);
- click a pin and drag: moves it, with the other selected pins;
- Shift+click: adds or removes a pin from the selection;
- Alt+click: deletes a pin;
- mouse wheel while dragging: turns the dragged pins;
- Esc or right click while dragging: puts the drawing back.

The deformation is a rigid Moving Least Squares map (Schaefer, McPhail and
Warren 2006) on the drawing plane: every point follows the pins near it with
a rotation and a move only, so lines bend without stretching. Point radius,
opacity and colors stay the same; Bezier handles follow their points.

Every drag starts from the strokes as they were when it began, so errors never
add up, and it is one Undo step. Pins are kept in the Grease Pencil data, per
layer, in object space, so they are still there on the next frame. With New
Keyframe (or Blender's Auto Keying) a frame with no keyframe gets one, copied
from the drawing shown, before it is changed.
"""

from __future__ import annotations

import math
import os

import bpy
import gpu
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty
from bpy.types import Operator, PropertyGroup, WorkSpaceTool
from bpy_extras import view3d_utils
from mathutils import Vector
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once
from ._shared.registration import register_classes, unregister_classes

from . import shape_gizmo as gizmo
from . import shape_tools as shapes
from .quick_shape import _layer_to_world

ICON = os.path.join(os.path.dirname(__file__), "icons", "tools", "ops.bgp.puppet")
PINS_PROPERTY = "bgp_puppet_pins"
TOOL_ID = "bgp.gp_puppet"
TOOL_EDIT_ID = "bgp.gp_puppet_edit"
TOOL_IDS = frozenset({TOOL_ID, TOOL_EDIT_ID})

_HIT_PX = 9.0
_PIN_PX = 6.0
_ROTATE_STEP = math.radians(5.0)
_DRAG_PX = 3.0

# Pins selected in the viewport, per Grease Pencil data and layer; the drag
# running now; the pin under the mouse.
_SELECTION = {}
_ACTIVE = {}
_HOVER = {"key": None, "index": -1}


# -- settings --------------------------------------------------------------------


def _redraw(_self, context):
    screen = getattr(context, "screen", None)
    for area in getattr(screen, "areas", ()):
        if area.type == "VIEW_3D":
            area.tag_redraw()


class BGP_GPPuppetSettings(PropertyGroup):
    falloff: FloatProperty(
        name="Falloff",
        description="How fast the pull of a pin fades with distance. Low values bend the drawing softly over a long stretch, high values keep the bend close to the pins and the parts between them rigid",
        default=1.0, min=0.5, max=3.0, step=10,
    )
    layers: EnumProperty(
        name="Layers",
        description="Strokes the pins move",
        items=(
            ("ACTIVE", "Active Layer", "Move the strokes of the active layer"),
            ("ALL", "All Layers", "Move the strokes of every visible, unlocked layer"),
        ),
        default="ACTIVE",
    )
    only_selected: BoolProperty(
        name="Only Selected",
        description="In Edit Mode, move only the selected points",
        default=False,
    )
    new_keyframe: BoolProperty(
        name="New Keyframe",
        description="When the current frame has no keyframe, add one with a copy of the drawing before moving it, so the earlier frame stays as it was",
        default=True,
    )
    show_pins: BoolProperty(
        name="Show Pins",
        description="Show the pins in the viewport",
        default=True, update=_redraw,
    )


def settings(context):
    return getattr(context.scene, "bgp_gp_puppet", None)


# -- pins ------------------------------------------------------------------------


def _layer_key(layer):
    return str(layer.name)


def read_pins(gp, layer):
    """Pins of a layer, in object space."""
    store = gp.get(PINS_PROPERTY) if gp is not None else None
    if store is None or layer is None:
        return []
    flat = store.get(_layer_key(layer))
    if flat is None:
        return []
    values = list(flat)
    return [Vector(values[i:i + 3]) for i in range(0, len(values) - 2, 3)]


def write_pins(gp, layer, pins):
    store = gp.get(PINS_PROPERTY)
    data = store.to_dict() if store is not None else {}
    key = _layer_key(layer)
    if pins:
        data[key] = [float(c) for pin in pins for c in pin]
    else:
        data.pop(key, None)
    if data:
        gp[PINS_PROPERTY] = data
    elif store is not None:
        del gp[PINS_PROPERTY]


def _selection_key(gp, layer):
    return (gp.name_full, _layer_key(layer))


def selected_pins(gp, layer, count):
    chosen = _SELECTION.get(_selection_key(gp, layer), set())
    return {i for i in chosen if 0 <= i < count}


def set_selected_pins(gp, layer, indices):
    _SELECTION[_selection_key(gp, layer)] = set(indices)


# -- deformation -----------------------------------------------------------------


def _mls_parts(points, rest, moved, falloff):
    import numpy  # lazy: loading the add-on must not import numpy

    distance2 = numpy.abs(points[:, None] - rest[None, :]) ** 2
    weights = 1.0 / numpy.maximum(distance2, 1.0e-12) ** falloff
    total = weights.sum(axis=1)
    rest_center = (weights * rest[None, :]).sum(axis=1) / total
    moved_center = (weights * moved[None, :]).sum(axis=1) / total
    rest_local = rest[None, :] - rest_center[:, None]
    moved_local = moved[None, :] - moved_center[:, None]
    m = (weights * numpy.conj(rest_local) * moved_local).sum(axis=1)
    return distance2, weights, rest_center, moved_center, m


def _unit(m):
    import numpy  # lazy: loading the add-on must not import numpy

    size = numpy.abs(m)
    return numpy.where(size > 1.0e-30, m / numpy.where(size > 1.0e-30, size, 1.0), 1.0 + 0.0j)


def rigid_mls(points, rest, moved, turns=None, falloff=1.0, stiffness=0.0):
    """Rigid Moving Least Squares map of 2D points.

    ``points``, ``rest`` and ``moved`` are complex numpy arrays (x + iy):
    the points to map, the pins where they were and where they are now.
    ``turns`` (unit complex numbers, one per pin) and ``stiffness`` (a length,
    one per pin or one for all) let a pin hold a rotation of its own: it then
    acts as a little cross that wide, turned by its turn.
    """
    import numpy  # lazy: loading the add-on must not import numpy

    points = numpy.asarray(points, dtype=numpy.complex128)
    rest = numpy.asarray(rest, dtype=numpy.complex128)
    moved = numpy.asarray(moved, dtype=numpy.complex128)
    if points.size == 0 or rest.size == 0:
        return points.copy()
    distance2, weights, rest_center, moved_center, m = _mls_parts(points, rest, moved, falloff)
    stiffness = numpy.broadcast_to(numpy.asarray(stiffness, dtype=numpy.float64), rest.shape)
    if turns is not None and stiffness.any():
        turns = numpy.asarray(turns, dtype=numpy.complex128)
        m = m + (weights * (stiffness * stiffness * turns)[None, :]).sum(axis=1)
    result = _unit(m) * (points - rest_center) + moved_center
    # A point on a pin goes exactly where the pin goes.
    hit = distance2 <= 1.0e-24
    if hit.any():
        rows, columns = numpy.nonzero(hit)
        result[rows] = moved[columns]
    return result


def natural_turns(rest, moved, falloff=1.0):
    """How much the drawing around each pin turns because of the other pins:
    a unit complex number per pin (1 when fewer than three pins)."""
    import numpy  # lazy: loading the add-on must not import numpy

    rest = numpy.asarray(rest, dtype=numpy.complex128)
    moved = numpy.asarray(moved, dtype=numpy.complex128)
    result = numpy.ones(rest.shape, dtype=numpy.complex128)
    if rest.size < 3:
        return result
    for index in range(rest.size):
        others = numpy.arange(rest.size) != index
        m = _mls_parts(rest[index:index + 1], rest[others], moved[others], falloff)[4]
        result[index] = _unit(m)[0]
    return result


def turn_reach(rest, index, size):
    """Stiffness of a turned pin: half the way to the nearest other pin."""
    import numpy  # lazy: loading the add-on must not import numpy

    rest = numpy.asarray(rest, dtype=numpy.complex128)
    others = numpy.delete(rest, index)
    if others.size == 0:
        return 0.25 * size
    return 0.5 * float(numpy.abs(others - rest[index]).min())


# -- targets ---------------------------------------------------------------------


def _editable_layers(gp, mode):
    active = gp.layers.active
    if mode == "ACTIVE":
        return [active] if active is not None and not active.lock and not active.hide else []
    return [layer for layer in gp.layers if not layer.lock and not layer.hide]


def _use_new_keyframe(context, prefs):
    tool = context.scene.tool_settings
    return bool(prefs is not None and prefs.new_keyframe) or bool(getattr(tool, "use_keyframe_insert_auto", False))


def ensure_keyframe(layer, frame_number):
    """The drawing of ``layer`` to change at ``frame_number``: a keyframe on
    that frame is added, as a copy of the frame shown, when there is none."""
    frame = layer.current_frame()
    if frame is None:
        return None
    if int(frame.frame_number) == int(frame_number):
        return frame.drawing
    target = _frame_at(layer, frame_number)
    if target is None:
        layer.frames.copy(int(frame.frame_number), int(frame_number))
        target = _frame_at(layer, frame_number)
    return target.drawing if target is not None else None


def _frame_at(layer, frame_number):
    return next((frame for frame in layer.frames if int(frame.frame_number) == int(frame_number)), None)


class Part:
    """The points of one layer's drawing that the pins move."""

    def __init__(self, layer, drawing, to_world, only_selected):
        import numpy  # lazy: loading the add-on must not import numpy

        self.layer = layer
        self.drawing = drawing
        self.to_world = to_world
        self.to_layer = to_world.inverted_safe()
        attributes = drawing.attributes
        self.names = [name for name in ("position", "handle_left", "handle_right") if attributes.get(name) is not None]
        self.data = {}
        for name in self.names:
            data = attributes[name].data
            flat = numpy.empty(3 * len(data), dtype=numpy.float64)
            data.foreach_get("vector", flat)
            self.data[name] = flat.reshape(-1, 3)
        count = len(self.data["position"]) if "position" in self.data else 0
        self.mask = numpy.ones(count, dtype=bool)
        if only_selected:
            self.mask = _point_selection(drawing, count)

    @property
    def count(self):
        return int(self.mask.sum())

    def write(self, name, values):
        import numpy  # lazy: loading the add-on must not import numpy

        flat = numpy.ascontiguousarray(values, dtype=numpy.float32).reshape(-1)
        self.drawing.attributes[name].data.foreach_set("vector", flat)


def _point_selection(drawing, count):
    import numpy  # lazy: loading the add-on must not import numpy

    attribute = drawing.attributes.get(".selection")
    if attribute is None:
        return numpy.ones(count, dtype=bool)
    values = numpy.zeros(len(attribute.data), dtype=bool)
    attribute.data.foreach_get("value", values)
    if attribute.domain == "POINT":
        return values
    offsets = numpy.zeros(len(drawing.strokes) + 1, dtype=numpy.int64)
    drawing.curve_offsets.foreach_get("value", offsets)
    return numpy.repeat(values, numpy.diff(offsets))


class Plane:
    """The drawing plane: world points to complex 2D coordinates, a height,
    and back."""

    def __init__(self, origin, x_axis, y_axis, normal):
        self.origin, self.x, self.y, self.n = origin, x_axis, y_axis, normal

    def to2d(self, world):
        offset = world - self.origin
        return complex(offset.dot(self.x), offset.dot(self.y))

    def to3d(self, point, height=0.0):
        return self.origin + self.x * point.real + self.y * point.imag + self.n * height

    def arrays(self):
        import numpy  # lazy: loading the add-on must not import numpy

        return (numpy.array(self.origin, dtype=numpy.float64), numpy.array(self.x, dtype=numpy.float64),
                numpy.array(self.y, dtype=numpy.float64), numpy.array(self.n, dtype=numpy.float64))


class Deformer:
    """Bends the target strokes for pins moved from ``rest`` (complex plane
    points), always starting from the strokes as they were at the start."""

    def __init__(self, parts, plane, rest, falloff):
        import numpy  # lazy: loading the add-on must not import numpy

        self.parts = parts
        self.plane = plane
        self.rest = numpy.asarray(rest, dtype=numpy.complex128)
        self.falloff = float(falloff)
        origin, x_axis, y_axis, normal = plane.arrays()
        self.inputs = []
        lows, highs = [], []
        for part in parts:
            matrix = numpy.array(part.to_world, dtype=numpy.float64)
            per_name = {}
            for name in part.names:
                local = part.data[name][part.mask]
                world = local @ matrix[:3, :3].T + matrix[:3, 3]
                offset = world - origin
                flat = offset @ x_axis + 1j * (offset @ y_axis)
                height = offset @ normal
                per_name[name] = (flat, height)
                if name == "position" and len(flat):
                    lows.append((flat.real.min(), flat.imag.min()))
                    highs.append((flat.real.max(), flat.imag.max()))
            self.inputs.append(per_name)
        if lows:
            low = numpy.min(numpy.array(lows), axis=0)
            high = numpy.max(numpy.array(highs), axis=0)
            size = float(numpy.hypot(*(high - low)))
        else:
            size = 0.0
        if len(self.rest) > 1:
            spread = numpy.abs(self.rest[:, None] - self.rest[None, :]).max()
            size = max(size, float(spread))
        self.size = max(size, 1.0e-6)

    def apply(self, moved, turned=(), angle=0.0):
        """Bend for pins at ``moved``; the pins in ``turned`` also turn the
        drawing around them by ``angle`` on top of how it turns anyway."""
        import numpy  # lazy: loading the add-on must not import numpy

        moved = numpy.asarray(moved, dtype=numpy.complex128)
        turns = stiffness = None
        if turned:
            turns = natural_turns(self.rest, moved, self.falloff)
            stiffness = numpy.zeros(len(self.rest))
            for index in turned:
                turns[index] *= complex(math.cos(angle), math.sin(angle))
                stiffness[index] = turn_reach(self.rest, index, self.size)
        origin, x_axis, y_axis, normal = self.plane.arrays()
        for part, per_name in zip(self.parts, self.inputs):
            matrix_inverse = numpy.array(part.to_layer, dtype=numpy.float64)
            for name, (flat, height) in per_name.items():
                if not len(flat):
                    continue
                mapped = rigid_mls(flat, self.rest, moved, turns, self.falloff, 0.0 if stiffness is None else stiffness)
                world = (origin + numpy.outer(mapped.real, x_axis) + numpy.outer(mapped.imag, y_axis)
                         + numpy.outer(height, normal))
                local = world @ matrix_inverse[:3, :3].T + matrix_inverse[:3, 3]
                values = part.data[name].copy()
                values[part.mask] = local
                part.write(name, values)
            part.drawing.tag_positions_changed()

    def restore(self):
        for part in self.parts:
            for name in part.names:
                part.write(name, part.data[name])
            part.drawing.tag_positions_changed()


# -- view helpers ----------------------------------------------------------------


def active_tool_id(context):
    try:
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except DATA_ERRORS:
        return None
    return getattr(tool, "idname", None)


def _gp_context(context):
    obj = context.active_object
    if obj is None or obj.type != "GREASEPENCIL":
        return None, None, None
    gp = obj.data
    return obj, gp, gp.layers.active


def _screen(region, rv3d, world):
    point = view3d_utils.location_3d_to_region_2d(region, rv3d, world)
    return Vector(point) if point is not None else None


def pin_under_mouse(obj, pins, region, rv3d, mouse):
    best, best_distance = -1, _HIT_PX
    for index, pin in enumerate(pins):
        point = _screen(region, rv3d, obj.matrix_world @ pin)
        if point is None:
            continue
        distance = (point - mouse).length
        if distance <= best_distance:
            best, best_distance = index, distance
    return best


def view_plane(context, region, rv3d, obj):
    return Plane(*shapes.drawing_plane(context, region, rv3d, obj))


def _mouse_on_plane(plane, region, rv3d, mouse):
    from mathutils import geometry

    start = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    hit = geometry.intersect_line_plane(start, start + direction, plane.origin, plane.n)
    return plane.to2d(hit) if hit is not None else None


# -- operators -------------------------------------------------------------------


class BGP_OT_GPPuppet(Operator):
    """Add a pin, or drag a pin to bend the drawing around the other pins"""

    bl_idname = "bgp.gp_puppet"
    bl_label = "Puppet"
    bl_options = {"REGISTER", "UNDO", "BLOCKING", "INTERNAL"}

    extend: BoolProperty(name="Extend", default=False, options={"SKIP_SAVE"})
    delete: BoolProperty(name="Delete", default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            obj is not None and obj.type == "GREASEPENCIL"
            and context.mode in {"PAINT_GREASE_PENCIL", "EDIT_GREASE_PENCIL"}
            and obj.data.layers.active is not None
        )

    def invoke(self, context, event):
        region, rv3d = context.region, context.region_data
        if region is None or rv3d is None or region.type != "WINDOW":
            return {"CANCELLED"}
        obj, gp, layer = _gp_context(context)
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        pins = read_pins(gp, layer)
        hit = pin_under_mouse(obj, pins, region, rv3d, mouse)
        selection = selected_pins(gp, layer, len(pins))
        if self.delete:
            if hit < 0:
                return {"CANCELLED"}
            del pins[hit]
            write_pins(gp, layer, pins)
            set_selected_pins(gp, layer, {i - (i > hit) for i in selection if i != hit})
            _tag_redraw(context)
            return {"FINISHED"}
        plane = view_plane(context, region, rv3d, obj)
        added = False
        if hit < 0:
            press = _mouse_on_plane(plane, region, rv3d, mouse)
            if press is None:
                return {"CANCELLED"}
            pins.append(obj.matrix_world.inverted_safe() @ plane.to3d(press))
            write_pins(gp, layer, pins)
            hit = len(pins) - 1
            added = True
            selection = (selection | {hit}) if self.extend else {hit}
        elif self.extend:
            selection = selection ^ {hit}
            set_selected_pins(gp, layer, selection)
            _tag_redraw(context)
            return {"FINISHED"}
        elif hit not in selection:
            selection = {hit}
        set_selected_pins(gp, layer, selection)
        self.obj, self.gp, self.layer = obj, gp, layer
        self.region, self.rv3d, self.plane = region, rv3d, plane
        self.pins0 = [Vector(pin) for pin in pins]
        self.moving = sorted(selection | {hit})
        self.hit = hit
        self.added = added
        self.press_mouse = mouse
        self.press = _mouse_on_plane(plane, region, rv3d, mouse)
        self.angle = 0.0
        self.turned = False
        self.deformer = None
        self.dragged = False
        _ACTIVE.clear()
        _ACTIVE.update(key=_selection_key(gp, layer), moving=set(self.moving), angle=0.0, pin=hit)
        context.window_manager.modal_handler_add(self)
        _tag_redraw(context)
        return {"RUNNING_MODAL"}

    def _start_deforming(self, context):
        prefs = settings(context)
        frame_number = context.scene.frame_current
        use_key = _use_new_keyframe(context, prefs)
        only_selected = bool(prefs.only_selected) if prefs is not None and context.mode == "EDIT_GREASE_PENCIL" else False
        parts = []
        for layer in _editable_layers(self.gp, prefs.layers if prefs is not None else "ACTIVE"):
            drawing = ensure_keyframe(layer, frame_number) if use_key else None
            if drawing is None:
                frame = layer.current_frame()
                drawing = frame.drawing if frame is not None else None
            if drawing is None or len(drawing.strokes) == 0:
                continue
            part = Part(layer, drawing, _layer_to_world(self.obj, layer), only_selected)
            if part.count:
                parts.append(part)
        world = self.obj.matrix_world
        rest = [self.plane.to2d(world @ pin) for pin in self.pins0]
        falloff = prefs.falloff if prefs is not None else 1.0
        self.deformer = Deformer(parts, self.plane, rest, falloff)
        self.rest = rest

    def _update(self, context, mouse):
        point = _mouse_on_plane(self.plane, self.region, self.rv3d, mouse)
        if point is None or self.press is None:
            return
        delta = point - self.press
        world = self.obj.matrix_world
        to_object = world.inverted_safe()
        pins = [Vector(pin) for pin in self.pins0]
        for index in self.moving:
            height = (world @ self.pins0[index] - self.plane.origin).dot(self.plane.n)
            pins[index] = to_object @ self.plane.to3d(self.rest[index] + delta, height)
        write_pins(self.gp, self.layer, pins)
        if self.deformer is None or not self.deformer.parts:
            return
        moved = list(self.rest)
        for index in self.moving:
            moved[index] = self.rest[index] + delta
        self.deformer.apply(moved, self.moving if self.turned else (), self.angle)

    def modal(self, context, event):
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"} or event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            if event.type == "WHEELUPMOUSE":
                self.angle += _ROTATE_STEP
                self.turned = True
            elif event.type == "WHEELDOWNMOUSE":
                self.angle -= _ROTATE_STEP
                self.turned = True
            if not self.dragged and (mouse - self.press_mouse).length < _DRAG_PX and not self.turned:
                return {"RUNNING_MODAL"}
            try:
                if not self.dragged:
                    self.dragged = True
                    self._start_deforming(context)
                self._update(context, mouse)
            except DATA_ERRORS as exc:
                warn_once("puppet.drag", "Could not move the pins", exc)
            _ACTIVE["angle"] = self.angle
            _tag_redraw(context)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return self._end(context, cancel=False)
        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            return self._end(context, cancel=True)
        if event.type in {"RET", "NUMPAD_ENTER", "SPACE"} and event.value == "PRESS":
            return self._end(context, cancel=False)
        return {"RUNNING_MODAL"}

    def _end(self, context, cancel):
        _ACTIVE.clear()
        if cancel:
            if self.deformer is not None:
                self.deformer.restore()
            pins = self.pins0
            if self.added:
                pins = pins[:-1]
                set_selected_pins(self.gp, self.layer, set())
            write_pins(self.gp, self.layer, pins)
            _tag_redraw(context)
            return {"CANCELLED"}
        _tag_redraw(context)
        return {"FINISHED"}


class BGP_OT_GPPuppetClear(Operator):
    """Delete the pins of the active layer (only the selected ones when some are selected)"""

    bl_idname = "bgp.gp_puppet_clear"
    bl_label = "Clear Pins"
    bl_options = {"REGISTER", "UNDO"}

    only_selected: BoolProperty(name="Only Selected", default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        obj, gp, layer = _gp_context(context)
        return layer is not None and bool(read_pins(gp, layer))

    def execute(self, context):
        _obj, gp, layer = _gp_context(context)
        pins = read_pins(gp, layer)
        chosen = selected_pins(gp, layer, len(pins))
        if self.only_selected:
            if not chosen:
                return {"CANCELLED"}
            pins = [pin for index, pin in enumerate(pins) if index not in chosen]
        else:
            pins = []
        write_pins(gp, layer, pins)
        set_selected_pins(gp, layer, set())
        _tag_redraw(context)
        return {"FINISHED"}


def _tag_redraw(context):
    area = getattr(context, "area", None)
    if area is not None:
        area.tag_redraw()


# -- overlay ---------------------------------------------------------------------

_OVERLAY = {"handle": None}


def _overlay_items(context):
    """Screen points of the pins to draw: [(point, selected, active)]."""
    if context.mode not in {"PAINT_GREASE_PENCIL", "EDIT_GREASE_PENCIL"} or active_tool_id(context) not in TOOL_IDS:
        return []
    prefs = settings(context)
    if prefs is not None and not prefs.show_pins:
        return []
    obj, gp, layer = _gp_context(context)
    region, rv3d = context.region, context.region_data
    if layer is None or region is None or rv3d is None:
        return []
    pins = read_pins(gp, layer)
    chosen = selected_pins(gp, layer, len(pins))
    dragging = _ACTIVE.get("key") == _selection_key(gp, layer)
    moving = _ACTIVE.get("moving", set()) if dragging else set()
    result = []
    for index, pin in enumerate(pins):
        point = _screen(region, rv3d, obj.matrix_world @ pin)
        if point is None:
            continue
        lit = index in moving or (not dragging and _HOVER.get("index") == index)
        result.append((point, index in chosen, lit))
    return result


def _draw_overlay():
    context = bpy.context
    try:
        items = _overlay_items(context)
    except (KeyError, IndexError, *DATA_ERRORS):
        return
    if not items:
        return
    gpu.state.blend_set("ALPHA")
    for point, selected, lit in items:
        outline = gizmo._circle(point, _PIN_PX, 20)
        fill = gizmo.COLOR_ACTIVE if lit else (gizmo.COLOR_WHITE if selected else gizmo.COLOR_SQUARE)
        gizmo._draw_fill(outline, fill)
        gizmo._draw_lines(outline, gizmo.COLOR_BORDER, 1.0, closed=True)
        # The pin's center, where it holds the drawing.
        gizmo._draw_fill(gizmo._circle(point, 1.6, 10), gizmo.COLOR_BORDER)
    angle = _ACTIVE.get("angle", 0.0)
    if _ACTIVE and abs(angle) > 1.0e-9:
        anchor = next((point for point, _selected, lit in items if lit), None)
        if anchor is not None:
            # A stalk from the pin shows how far it was turned, like the
            # rotation handle of the shape gizmo.
            stalk = Vector((math.cos(math.pi / 2.0 + angle), math.sin(math.pi / 2.0 + angle))) * 22.0
            gizmo._draw_lines([anchor + stalk.normalized() * _PIN_PX, anchor + stalk], gizmo.COLOR_ACTIVE, 1.0)
            gizmo._draw_fill(gizmo._circle(anchor + stalk, 3.0, 12), gizmo.COLOR_ACTIVE)
            gizmo.draw_parts([], -1, None, (anchor, f"{math.degrees(angle):+.0f}°"))
    gpu.state.blend_set("NONE")


class BGP_OT_GPPuppetHover(Operator):
    """Light up the pin under the mouse"""

    bl_idname = "bgp.gp_puppet_hover"
    bl_label = "Puppet Hover"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        region, rv3d = context.region, context.region_data
        obj, gp, layer = _gp_context(context)
        index = -1
        if layer is not None and region is not None and rv3d is not None:
            mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            index = pin_under_mouse(obj, read_pins(gp, layer), region, rv3d, mouse)
        if index != _HOVER.get("index"):
            _HOVER["index"] = index
            _tag_redraw(context)
        return {"PASS_THROUGH"}


# -- tool ------------------------------------------------------------------------


def _draw_settings(context, layout, _tool):
    prefs = settings(context)
    if prefs is None:
        return
    layout.prop(prefs, "falloff")
    layout.prop(prefs, "layers", text="")
    if context.mode == "EDIT_GREASE_PENCIL":
        layout.prop(prefs, "only_selected")
    layout.prop(prefs, "new_keyframe")
    layout.prop(prefs, "show_pins", text="", icon="HIDE_OFF" if prefs.show_pins else "HIDE_ON")
    layout.operator(BGP_OT_GPPuppetClear.bl_idname, text="", icon="TRASH")


def _keymap():
    op = BGP_OT_GPPuppet.bl_idname
    return (
        (op, {"type": "LEFTMOUSE", "value": "PRESS"}, None),
        (op, {"type": "LEFTMOUSE", "value": "PRESS", "shift": True}, {"properties": [("extend", True)]}),
        (op, {"type": "LEFTMOUSE", "value": "PRESS", "alt": True}, {"properties": [("delete", True)]}),
        (BGP_OT_GPPuppetClear.bl_idname, {"type": "X", "value": "PRESS"}, {"properties": [("only_selected", True)]}),
        (BGP_OT_GPPuppetClear.bl_idname, {"type": "DEL", "value": "PRESS"}, {"properties": [("only_selected", True)]}),
        (BGP_OT_GPPuppetHover.bl_idname, {"type": "MOUSEMOVE", "value": "ANY", "any": True}, None),
    )


_DESCRIPTION = (
    "Bend the drawing with pins: click adds a pin, drag a pin to move it and bend the strokes around the other pins. "
    "Shift+click selects more pins, Alt+click deletes a pin, X deletes the selected pins, "
    "the mouse wheel turns the pins while dragging"
)


class BGP_TOOL_GPPuppet(WorkSpaceTool):
    bl_space_type = "VIEW_3D"
    bl_context_mode = "PAINT_GREASE_PENCIL"
    bl_idname = TOOL_ID
    bl_label = "Puppet"
    bl_description = _DESCRIPTION
    bl_icon = ICON
    bl_widget = None
    bl_cursor = "CROSSHAIR"
    bl_keymap = _keymap()
    draw_settings = staticmethod(_draw_settings)


class BGP_TOOL_GPPuppetEdit(WorkSpaceTool):
    bl_space_type = "VIEW_3D"
    bl_context_mode = "EDIT_GREASE_PENCIL"
    bl_idname = TOOL_EDIT_ID
    bl_label = "Puppet"
    bl_description = _DESCRIPTION
    bl_icon = ICON
    bl_widget = None
    bl_cursor = "CROSSHAIR"
    bl_keymap = _keymap()
    draw_settings = staticmethod(_draw_settings)


_REGISTERED_TOOLS = []


def _register_tools():
    for tool, after, separator in (
        (BGP_TOOL_GPPuppet, "bgp.gp_pen", True),
        (BGP_TOOL_GPPuppetEdit, "builtin.shear", False),
    ):
        try:
            bpy.utils.register_tool(tool, after={after}, separator=separator)
            _REGISTERED_TOOLS.append(tool)
        except (ValueError, RuntimeError, *DATA_ERRORS) as exc:
            warn_once("puppet.tool." + tool.bl_idname, "Could not add the Puppet tool", exc)


def _unregister_tools():
    while _REGISTERED_TOOLS:
        tool = _REGISTERED_TOOLS.pop()
        try:
            bpy.utils.unregister_tool(tool)
        except (ValueError, RuntimeError, *DATA_ERRORS):
            pass


classes = (BGP_GPPuppetSettings, BGP_OT_GPPuppet, BGP_OT_GPPuppetClear, BGP_OT_GPPuppetHover)


def register():
    register_classes(classes)
    bpy.types.Scene.bgp_gp_puppet = PointerProperty(type=BGP_GPPuppetSettings)
    if not bpy.app.background:
        _register_tools()
        _OVERLAY["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_overlay, (), "WINDOW", "POST_PIXEL")


def unregister():
    if _OVERLAY["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_OVERLAY["handle"], "WINDOW")
        except (ValueError, RuntimeError):
            pass
        _OVERLAY["handle"] = None
    _unregister_tools()
    _SELECTION.clear()
    _ACTIVE.clear()
    try:
        del bpy.types.Scene.bgp_gp_puppet
    except AttributeError:
        pass
    unregister_classes(classes)
