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
a rotation and a move only, so lines bend without stretching. With Along
Lines, "near" is measured along the strokes (joined where they touch or
cross), so an arm resting next to the body bends without dragging the body.
Point radius, opacity and colors stay the same; Bezier handles follow their
points.

Every drag starts from the strokes as they were when it began, so errors never
add up, and it is one Undo step. Pins are kept in the Grease Pencil data, per
layer and per keyframe, in object space: a pose keeps its pins where they were
posed, and a keyframe with no pins yet starts with those of the keyframe
before it. With New Keyframe (or Blender's Auto Keying) a frame with no
keyframe gets one, copied from the drawing shown, before it is changed.
"""

from __future__ import annotations

import math
import os

import bpy
import gpu
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty
from bpy.types import Operator, PropertyGroup, WorkSpaceTool
from bpy_extras import view3d_utils
from mathutils import Vector
from . import layer_names
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once
from ._shared.registration import register_classes, unregister_classes

from . import shape_gizmo as gizmo
from . import shape_tools as shapes
from .quick_shape import _layer_to_world

ICON = os.path.join(os.path.dirname(__file__), "icons", "tools", "ops.bgp.puppet")
PINS_PROPERTY = "bgp_puppet_pins"
# On every stroke of the in-betweens made by In-betweens.
INBETWEEN_ATTRIBUTE = "bgp_inbetween"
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
    along_lines: BoolProperty(
        name="Along Lines",
        description="A pin pulls only the lines joined to it, measured along the drawing: an arm resting next to the body bends without dragging the body. Off: every pin pulls whatever is near it on screen",
        default=True,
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


def shown_key(layer, scene=None):
    """Frame number of the keyframe ``layer`` shows now (the scene frame
    when it shows none)."""
    frame = layer.current_frame() if layer is not None else None
    if frame is not None:
        return int(frame.frame_number)
    scene = scene or bpy.context.scene
    return int(scene.frame_current) if scene is not None else 0


def _layer_store(gp, layer):
    store = gp.get(PINS_PROPERTY) if gp is not None else None
    if store is None or layer is None:
        return None
    return store.get(_layer_key(layer))


def _unflatten(flat):
    values = list(flat)
    return [Vector(values[i:i + 3]) for i in range(0, len(values) - 2, 3)]


def _split(value):
    """(coordinates, lock radii) of one keyframe's stored pins: a flat list
    of coordinates, or {"co": ..., "lock": ...} when some pin is locked."""
    if hasattr(value, "keys"):
        flat = list(value.get("co", ()))
        locks = [float(radius) for radius in value.get("lock", ())]
    else:
        flat, locks = list(value), []
    count = len(flat) // 3
    locks = (locks + [0.0] * count)[:count]
    return flat, locks


def _pin_count(value):
    return len(_split(value)[0]) // 3


def _chosen_value(gp, layer, key):
    entry = _layer_store(gp, layer)
    if entry is None:
        return None
    if not hasattr(entry, "keys"):
        return entry  # pins saved before keyframes had their own
    if key is None:
        key = shown_key(layer)
    stored = sorted(int(name) for name in entry.keys())
    if not stored:
        return None
    if key in stored:
        return entry[str(key)]
    earlier = [number for number in stored if number < key]
    chosen = earlier[-1] if earlier else stored[0]
    # Pins only carry over to a copy of that keyframe's drawing (as New
    # Keyframe makes): on a drawing of its own they would hold nothing.
    here, there = _frame_at(layer, key), _frame_at(layer, chosen)
    if here is not None and there is not None and not _same_strokes(here.drawing, there.drawing):
        return None
    return entry[str(chosen)]


def read_pins(gp, layer, key=None):
    """Pins of a layer on keyframe ``key`` (the keyframe shown when None), in
    object space. Each keyframe has its own pins, so a pose keeps the pins
    where they were posed; a keyframe that has none yet starts with the pins
    of the nearest keyframe before it (after it, if none is before)."""
    value = _chosen_value(gp, layer, key)
    return _unflatten(_split(value)[0]) if value is not None else []


def read_locks(gp, layer, key=None):
    """Lock radius of every pin read by ``read_pins`` (0 for a pin that holds
    the drawing, more for a locked pin, in object space)."""
    value = _chosen_value(gp, layer, key)
    return _split(value)[1] if value is not None else []


def has_own_pins(gp, layer, key):
    entry = _layer_store(gp, layer)
    return entry is not None and hasattr(entry, "keys") and str(int(key)) in entry.keys()


def write_pins(gp, layer, pins, key=None, locks=None):
    """Set the pins of a layer on keyframe ``key`` (the keyframe shown when
    None). ``locks`` are their lock radii; None keeps the ones stored when
    the number of pins is the same. An empty list clears that keyframe's
    pins."""
    if key is None:
        key = shown_key(layer)
    if locks is None:
        stored = read_locks(gp, layer, key)
        locks = stored if len(stored) == len(pins) else [0.0] * len(pins)
    locks = [float(radius) for radius in locks]
    layer_names.follow(gp)
    store = gp.get(PINS_PROPERTY)
    data = store.to_dict() if store is not None else {}
    name = _layer_key(layer)
    entry = data.get(name)
    if entry is not None and not isinstance(entry, dict):
        entry = None  # pins saved before keyframes had their own
    entry = dict(entry or {})
    if pins:
        flat = [float(c) for pin in pins for c in pin]
        entry[str(int(key))] = {"co": flat, "lock": locks} if any(locks) else flat
    else:
        entry.pop(str(int(key)), None)
        if any(_pin_count(value) for value in entry.values()):
            # Other keyframes have pins: keep an empty list here, or this
            # keyframe would show theirs again.
            entry[str(int(key))] = []
        else:
            entry = {}
    if entry:
        data[name] = entry
    else:
        data.pop(name, None)
    if data:
        gp[PINS_PROPERTY] = data
    elif store is not None:
        del gp[PINS_PROPERTY]
    layer_names.follow(gp)


def forget_pins(gp, layer, key):
    """Drop the pins of keyframe ``key`` itself, so it shows the pins of
    the keyframe before it again."""
    store = gp.get(PINS_PROPERTY)
    entry = _layer_store(gp, layer)
    if entry is None or not hasattr(entry, "keys") or str(int(key)) not in entry.keys():
        return
    data = store.to_dict()
    name = _layer_key(layer)
    data[name].pop(str(int(key)), None)
    if not any(_pin_count(value) for value in data[name].values()):
        data.pop(name)
    if data:
        gp[PINS_PROPERTY] = data
    else:
        del gp[PINS_PROPERTY]


def _follow_renames(gp, renames):
    """Pins stay with their layer when it is renamed."""
    store = gp.get(PINS_PROPERTY)
    if store is not None:
        gp[PINS_PROPERTY] = {
            renames.get("L:" + name, "L:" + name)[2:]: entry for name, entry in store.to_dict().items()
        }


def _selection_key(gp, layer):
    return (gp.name_full, _layer_key(layer))


def selected_pins(gp, layer, count):
    chosen = _SELECTION.get(_selection_key(gp, layer), set())
    return {i for i in chosen if 0 <= i < count}


def set_selected_pins(gp, layer, indices):
    _SELECTION[_selection_key(gp, layer)] = set(indices)


# -- deformation -----------------------------------------------------------------


def _mls_parts(points, rest, moved, falloff, distance2=None):
    import numpy  # lazy: loading the add-on must not import numpy

    if distance2 is None:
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


def rigid_mls(points, rest, moved, turns=None, falloff=1.0, stiffness=0.0, distance2=None):
    """Rigid Moving Least Squares map of 2D points.

    ``points``, ``rest`` and ``moved`` are complex numpy arrays (x + iy):
    the points to map, the pins where they were and where they are now.
    ``turns`` (unit complex numbers, one per pin) and ``stiffness`` (a length,
    one per pin or one for all) let a pin hold a rotation of its own: it then
    acts as a little cross that wide, turned by its turn. ``distance2``
    (points x pins) replaces the straight squared distances, for example
    with distances along the lines of the drawing.
    """
    import numpy  # lazy: loading the add-on must not import numpy

    points = numpy.asarray(points, dtype=numpy.complex128)
    rest = numpy.asarray(rest, dtype=numpy.complex128)
    moved = numpy.asarray(moved, dtype=numpy.complex128)
    if points.size == 0 or rest.size == 0:
        return points.copy()
    distance2, weights, rest_center, moved_center, m = _mls_parts(points, rest, moved, falloff, distance2)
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


def natural_turns(rest, moved, falloff=1.0, pin_distances=None):
    """How much the drawing around each pin turns because of the other pins:
    a unit complex number per pin (1 when fewer than three pins).
    ``pin_distances`` (pins x pins) replaces the straight distances."""
    import numpy  # lazy: loading the add-on must not import numpy

    rest = numpy.asarray(rest, dtype=numpy.complex128)
    moved = numpy.asarray(moved, dtype=numpy.complex128)
    result = numpy.ones(rest.shape, dtype=numpy.complex128)
    if rest.size < 3:
        return result
    for index in range(rest.size):
        others = numpy.arange(rest.size) != index
        distance2 = None
        if pin_distances is not None:
            distance2 = numpy.asarray(pin_distances, dtype=numpy.float64)[index:index + 1, others] ** 2
            if not numpy.isfinite(distance2).any():
                continue
        m = _mls_parts(rest[index:index + 1], rest[others], moved[others], falloff, distance2)[4]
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


# -- the lines of the drawing --------------------------------------------------------

_MAX_NODES = 600
_MAX_FREE_NODES = 1500
_FINE_SAMPLES = 12000
_JOIN_NEIGHBOURS = 8


def _segments(stroke_ids, kept_index, cyclic):
    """Runs of consecutive points of one stroke: [(first, last, closed)] in
    the kept points. ``stroke_ids`` and ``kept_index`` are per kept point (the
    stroke and the point index in the drawing); ``cyclic`` per stroke."""
    import numpy  # lazy: loading the add-on must not import numpy

    count = len(stroke_ids)
    if count == 0:
        return []
    breaks = numpy.ones(count, dtype=bool)
    breaks[1:] = (stroke_ids[1:] != stroke_ids[:-1]) | (kept_index[1:] != kept_index[:-1] + 1)
    starts = numpy.flatnonzero(breaks)
    ends = numpy.append(starts[1:], count) - 1
    result = []
    for first, last in zip(starts.tolist(), ends.tolist()):
        stroke = int(stroke_ids[first])
        whole = int(numpy.count_nonzero(stroke_ids == stroke)) == last - first + 1
        result.append((first, last, bool(whole and cyclic is not None and stroke < len(cyclic) and cyclic[stroke])))
    return result


def _complex_bincount(index, values, size):
    import numpy  # lazy: loading the add-on must not import numpy

    return (numpy.bincount(index, values.real, size) + 1j * numpy.bincount(index, values.imag, size))


class LineGraph:
    """The strokes as a graph: nodes about ``step`` apart along each stroke,
    linked along the strokes and where strokes touch or cross.

    ``points`` are complex plane points, ``segments`` the runs of points that
    make one line (see ``_segments``), ``radii`` the line half-widths."""

    def __init__(self, points, segments, radii):
        import numpy  # lazy: loading the add-on must not import numpy
        from mathutils import kdtree

        self.points = points = numpy.asarray(points, dtype=numpy.complex128)
        self.segments = segments
        count = len(points)
        radii = numpy.broadcast_to(numpy.asarray(radii, dtype=numpy.float64), (count,))
        arc = numpy.zeros(count)
        if count > 1:
            gaps = numpy.abs(numpy.diff(points))
        total = 0.0
        for first, last, closed in segments:
            if last > first:
                arc[first + 1:last + 1] = numpy.cumsum(gaps[first:last])
            total += arc[last]
            if closed:
                total += abs(points[last] - points[first])
        self.arc = arc
        if count:
            size = float(numpy.hypot(numpy.ptp(points.real), numpy.ptp(points.imag)))
        else:
            size = 0.0
        self.size = max(size, 1.0e-6)
        self.step = step = max(total / _MAX_NODES, self.size / 400.0, 1.0e-9)
        self.fine = fine = max(total / _FINE_SAMPLES, self.size / 1000.0, 1.0e-9)

        # Nodes: the ends of every stroke and about one every ``step``; a
        # stroke shorter than half a step is one node in its middle.
        is_node = numpy.zeros(count, dtype=bool)
        for first, last, _closed in segments:
            if arc[last] < 0.5 * step:
                middle = first + int(numpy.searchsorted(arc[first:last + 1], 0.5 * arc[last]))
                is_node[min(middle, last)] = True
                continue
            buckets = numpy.floor(arc[first:last + 1] / step).astype(numpy.int64)
            mark = numpy.ones(last - first + 1, dtype=bool)
            mark[1:] = buckets[1:] != buckets[:-1]
            mark[-1] = True
            is_node[first:last + 1] = mark
        self.nodes = nodes = numpy.flatnonzero(is_node)
        self.node_points = points[nodes]
        node_count = len(nodes)
        node_of = numpy.full(count, -1, dtype=numpy.int64)
        node_of[nodes] = numpy.arange(node_count)

        # Every point between the node before it and the one after it.
        self.before = numpy.zeros(count, dtype=numpy.int64)
        self.after = numpy.zeros(count, dtype=numpy.int64)
        self.t = numpy.zeros(count)
        starts, ends, lengths = [], [], []
        for first, last, closed in segments:
            run = numpy.flatnonzero(is_node[first:last + 1]) + first
            index = numpy.arange(first, last + 1)
            after = numpy.minimum(numpy.searchsorted(run, index, side="left"), len(run) - 1)
            before = numpy.maximum(numpy.searchsorted(run, index, side="right") - 1, 0)
            low, high = run[before], run[after]
            span = arc[high] - arc[low]
            self.before[first:last + 1] = node_of[low]
            self.after[first:last + 1] = node_of[high]
            self.t[first:last + 1] = numpy.where(span > 0.0, (arc[index] - arc[low]) / numpy.where(span > 0.0, span, 1.0), 0.0)
            run_nodes = node_of[run]
            starts.extend(run_nodes[:-1].tolist())
            ends.extend(run_nodes[1:].tolist())
            lengths.extend(numpy.diff(arc[run]).tolist())
            if closed and len(run) > 1:
                starts.append(int(run_nodes[-1]))
                ends.append(int(run_nodes[0]))
                lengths.append(float(abs(points[last] - points[first])))

        # Lines that touch or cross are joined: found on fine samples, so a
        # crossing is not missed between two nodes, then linked node to node.
        # Samples every ``fine`` along the lines (between the points too, as
        # the points of a long straight line can be far apart).
        sample_points, sample_node, sample_run, sample_arc, sample_radii = [], [], [], [], []
        for run, (first, last, _closed) in enumerate(segments):
            run_arc = arc[first:last + 1]
            where = numpy.append(numpy.arange(0.0, run_arc[-1], fine), run_arc[-1]) if run_arc[-1] > 0.0 else run_arc[:1]
            sample_points.append(numpy.interp(where, run_arc, points[first:last + 1].real)
                                 + 1j * numpy.interp(where, run_arc, points[first:last + 1].imag))
            sample_radii.append(numpy.interp(where, run_arc, radii[first:last + 1]))
            run_nodes = numpy.flatnonzero(is_node[first:last + 1]) + first
            node_arc = arc[run_nodes]
            right = numpy.minimum(numpy.searchsorted(node_arc, where), len(run_nodes) - 1)
            left = numpy.maximum(right - 1, 0)
            nearer = numpy.where(numpy.abs(node_arc[left] - where) <= numpy.abs(node_arc[right] - where), left, right)
            sample_node.append(node_of[run_nodes[nearer]])
            sample_run.append(numpy.full(len(where), run, dtype=numpy.int64))
            sample_arc.append(where)
        if sample_points:
            sample_points = numpy.concatenate(sample_points)
            self.sample_node = numpy.concatenate(sample_node)
            sample_run = numpy.concatenate(sample_run)
            sample_arc = numpy.concatenate(sample_arc)
            sample_radii = numpy.concatenate(sample_radii)
        else:
            sample_points = numpy.zeros(0, dtype=numpy.complex128)
            self.sample_node = sample_run = numpy.zeros(0, dtype=numpy.int64)
            sample_arc = sample_radii = numpy.zeros(0)
        self.sample_points = sample_points
        tree = kdtree.KDTree(len(sample_points))
        for index, point in enumerate(sample_points.tolist()):
            tree.insert((point.real, point.imag, 0.0), index)
        tree.balance()
        self.tree = tree
        # One join for each two strokes, where they come closest: strokes
        # that run side by side for a while (two arms leaving the shoulder)
        # are tied at one spot, not welded along the whole stretch.
        closest = {}
        for index, point in enumerate(sample_points.tolist()):
            for _co, other, distance in tree.find_n((point.real, point.imag, 0.0), _JOIN_NEIGHBOURS):
                if other <= index or distance > sample_radii[index] + sample_radii[other] + fine:
                    continue
                if sample_run[index] == sample_run[other] and abs(sample_arc[index] - sample_arc[other]) <= 3.0 * distance + 2.0 * fine:
                    continue  # the same stroke, right next to itself
                a, b = int(self.sample_node[index]), int(self.sample_node[other])
                if a == b:
                    continue
                pair = (min(int(sample_run[index]), int(sample_run[other])), max(int(sample_run[index]), int(sample_run[other])))
                if pair not in closest or distance < closest[pair][0]:
                    closest[pair] = (distance, min(a, b), max(a, b))
        joins = {(a, b) for _distance, a, b in closest.values()}
        self.along_count = len(starts)
        for a, b in sorted(joins):
            starts.append(a)
            ends.append(b)
            lengths.append(float(abs(self.node_points[a] - self.node_points[b])))
        self.edge_i = numpy.asarray(starts, dtype=numpy.int64)
        self.edge_j = numpy.asarray(ends, dtype=numpy.int64)
        self.edge_length = numpy.asarray(lengths, dtype=numpy.float64)
        self.neighbours = [[] for _ in range(node_count)]
        for a, b, length in zip(self.edge_i.tolist(), self.edge_j.tolist(), self.edge_length.tolist()):
            self.neighbours[a].append((b, length))
            self.neighbours[b].append((a, length))

        # Pieces of the drawing that are joined.
        self.component = numpy.full(node_count, -1, dtype=numpy.int64)
        label = 0
        for seed in range(node_count):
            if self.component[seed] >= 0:
                continue
            stack = [seed]
            self.component[seed] = label
            while stack:
                node = stack.pop()
                for other, _length in self.neighbours[node]:
                    if self.component[other] < 0:
                        self.component[other] = label
                        stack.append(other)
            label += 1
        self.sample_radii = sample_radii

    def attach(self, pin):
        """The nodes a pin holds, with how far each is from it: the lines
        under the pin or, off the lines, the nearest one."""
        import numpy  # lazy: loading the add-on must not import numpy

        if not len(self.sample_points):
            return []
        found = self.tree.find_range((pin.real, pin.imag, 0.0), float(self.sample_radii.max()) + 2.0 * self.fine)
        near = [(index, distance) for _co, index, distance in found if distance <= self.sample_radii[index] + 2.0 * self.fine]
        if not near:
            _co, index, distance = self.tree.find((pin.real, pin.imag, 0.0))
            near = [(index, distance)]
        held = {}
        for index, distance in near:
            node = int(self.sample_node[index])
            gap = distance + abs(self.sample_points[index] - self.node_points[node])
            held[node] = min(held.get(node, numpy.inf), gap)
        return sorted(held.items())

    def distances(self, pins):
        """How far every point is from every pin along the lines.

        A point gets infinite distance from pins it is not joined to; points
        joined to no pin at all get the straight distance, so a loose detail
        (an eye) still follows the pins nearest to it. Returns (points x
        pins, pins x pins)."""
        import heapq

        import numpy  # lazy: loading the add-on must not import numpy

        pins = numpy.asarray(pins, dtype=numpy.complex128)
        points = self.points
        straight = numpy.abs(points[:, None] - pins[None, :])
        pin_straight = numpy.abs(pins[:, None] - pins[None, :])
        if not len(points) or not len(pins):
            return straight, pin_straight
        holds = [self.attach(pin) for pin in pins.tolist()]
        node_distances = self.node_distances_from(holds)
        arc = self.arc
        low = self.nodes[self.before]
        high = self.nodes[self.after]
        via_before = node_distances[self.before] + numpy.abs(arc - arc[low])[:, None]
        via_after = node_distances[self.after] + numpy.abs(arc[high] - arc)[:, None]
        result = numpy.minimum(via_before, via_after)
        loose = ~numpy.isfinite(result).any(axis=1)
        result[loose] = straight[loose]
        # A point right on a pin stays exactly on it.
        result = numpy.where(straight <= 1.0e-12, 0.0, numpy.maximum(result, straight))
        pin_distances = numpy.full((len(pins), len(pins)), numpy.inf)
        for row, held in enumerate(holds):
            for node, gap in held:
                pin_distances[row] = numpy.minimum(pin_distances[row], node_distances[node] + gap)
        pin_distances = numpy.minimum(pin_distances, pin_distances.T)
        numpy.fill_diagonal(pin_distances, 0.0)
        self.holds = holds
        self.node_distances = node_distances
        return result, pin_distances


    def node_distances_from(self, holds):
        """Distance along the lines from each hold (see ``attach``) to every
        node: nodes x holds, infinite where not joined."""
        import heapq

        import numpy  # lazy: loading the add-on must not import numpy

        node_distances = numpy.full((len(self.nodes), len(holds)), numpy.inf)
        for column, held in enumerate(holds):
            best = node_distances[:, column]
            heap = []
            for node, gap in held:
                best[node] = min(best[node], gap)
                heap.append((gap, node))
            heapq.heapify(heap)
            while heap:
                length, node = heapq.heappop(heap)
                if length > best[node]:
                    continue
                for other, edge in self.neighbours[node]:
                    candidate = length + edge
                    if candidate < best[other]:
                        best[other] = candidate
                        heapq.heappush(heap, (candidate, other))
        return node_distances


def line_distances(points, segments, radii, pins):
    """Distances from every point to every pin along the lines of the
    drawing (see ``LineGraph.distances``)."""
    return LineGraph(points, segments, radii).distances(pins)


_LOCK_STIFFNESS = 25.0


class RigidLines:
    """As-rigid-as-possible bending of the line graph (Sorkine and Alexa
    2007, as in Igarashi, Moscovich and Hughes 2005 for puppets): the pins
    hold their nodes, and every node turns with its neighbours so the lines
    bend smoothly and keep their length. Pieces of the drawing joined to no
    pin follow ``loose_targets`` instead.

    ``locks`` are locked pins, (center, radius) in the plane: everything
    inside the circle moves as one rigid piece, strokes not joined to the
    rest included (the eyes of a locked head)."""

    def __init__(self, graph, rest, locks=()):
        import numpy  # lazy: loading the add-on must not import numpy

        self.graph = graph
        self.rest = numpy.asarray(rest, dtype=numpy.complex128)
        if not hasattr(graph, "holds"):
            graph.distances(self.rest)
        node_count = len(graph.nodes)
        rest_nodes = graph.node_points
        self.held_by = numpy.full(node_count, -1, dtype=numpy.int64)
        for pin, held in enumerate(graph.holds):
            for node, _gap in held:
                if self.held_by[node] < 0:
                    self.held_by[node] = pin

        # Edges: the graph's, stiffer inside a locked circle, and a star from
        # the node nearest each lock center to every node in its circle.
        i, j = list(graph.edge_i.tolist()), list(graph.edge_j.tolist())
        weights = [1.0] * len(i)
        self.regions = []
        region_of = numpy.full(node_count, -1, dtype=numpy.int64)
        for center, radius in locks:
            inside = numpy.flatnonzero(numpy.abs(rest_nodes - center) <= radius)
            inside = inside[region_of[inside] < 0]
            if not len(inside):
                self.regions.append((numpy.zeros(0, dtype=numpy.int64), -1, complex(center)))
                continue
            hub = int(inside[numpy.argmin(numpy.abs(rest_nodes[inside] - center))])
            region_of[inside] = len(self.regions)
            self.regions.append((inside, hub, complex(center)))
            for node in inside.tolist():
                if node != hub:
                    i.append(hub)
                    j.append(node)
                    weights.append(_LOCK_STIFFNESS)
        self.edge_i = numpy.asarray(i, dtype=numpy.int64)
        self.edge_j = numpy.asarray(j, dtype=numpy.int64)
        self.weight = numpy.asarray(weights, dtype=numpy.float64)
        same = (region_of[self.edge_i] >= 0) & (region_of[self.edge_i] == region_of[self.edge_j])
        self.weight[same] = _LOCK_STIFFNESS
        self.region_of = region_of
        self.region_edges = [((region_of[self.edge_i] == index) & (region_of[self.edge_j] == index))
                             for index in range(len(self.regions))]
        along = numpy.zeros(len(i), dtype=bool)
        along[:graph.along_count] = True
        self.along = along
        self.edge_rest = rest_nodes[self.edge_i] - rest_nodes[self.edge_j]

        # Pieces joined (by lines or locks) to no pin follow loose_targets.
        parent = list(range(node_count))

        def root(node):
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        for a, b in zip(self.edge_i.tolist(), self.edge_j.tolist()):
            ra, rb = root(a), root(b)
            if ra != rb:
                parent[ra] = rb
        piece = numpy.array([root(node) for node in range(node_count)], dtype=numpy.int64)
        pinned = numpy.unique(piece[self.held_by >= 0])
        self.loose = ~numpy.isin(piece, pinned)
        fixed = (self.held_by >= 0) | self.loose
        self.free = numpy.flatnonzero(~fixed)
        self.fixed = numpy.flatnonzero(fixed)
        self.usable = len(self.free) <= _MAX_FREE_NODES
        self.positions = None
        self.turn = numpy.ones(node_count, dtype=numpy.complex128)
        self.fixed_turn = {}
        if not self.usable:
            return
        position = numpy.full(node_count, -1, dtype=numpy.int64)
        position[self.free] = numpy.arange(len(self.free))
        self.position = position
        matrix = numpy.zeros((len(self.free), len(self.free)))
        for a, b in ((self.edge_i, self.edge_j), (self.edge_j, self.edge_i)):
            rows = position[a]
            keep = rows >= 0
            numpy.add.at(matrix, (rows[keep], rows[keep]), self.weight[keep])
            cols = position[b]
            both = keep & (cols >= 0)
            numpy.add.at(matrix, (rows[both], cols[both]), -self.weight[both])
        matrix[numpy.diag_indices_from(matrix)] += 1.0e-9
        self.solver = numpy.linalg.inv(matrix) if len(self.free) else matrix

    def lock_positions(self):
        """Where the lock centers went (the plane points given as locks)."""
        result = []
        for inside, hub, center in self.regions:
            if hub < 0 or self.positions is None:
                result.append(center)
                continue
            rest_hub = self.graph.node_points[hub]
            result.append(complex(self.positions[hub] + self.turn[hub] * (center - rest_hub)))
        return result

    def turn_pins(self, pins, angle):
        """Hold the nodes near ``pins`` turned by ``angle`` on top of how they
        are turned now."""
        import numpy  # lazy: loading the add-on must not import numpy

        graph = self.graph
        for pin in pins:
            if pin in self.fixed_turn:
                continue
            others = numpy.delete(self.rest, pin)
            reach = 0.5 * float(numpy.abs(others - self.rest[pin]).min()) if len(others) else 0.25 * graph.size
            near = numpy.flatnonzero(graph.node_distances[:, pin] <= 0.5 * reach)
            if not len(near):
                near = numpy.array([node for node, _gap in graph.holds[pin]])
            self.fixed_turn[pin] = (near, self.turn[near].copy())
        spin = complex(math.cos(angle), math.sin(angle))
        self.spin = spin

    def solve(self, moved, loose_targets, budget=0.03, iterations=400):
        """Bend for pins at ``moved``: steps from where the last solve ended,
        until the nodes stop moving, ``iterations`` steps or ``budget``
        seconds, whichever comes first."""
        import time

        import numpy  # lazy: loading the add-on must not import numpy

        graph = self.graph
        rest_nodes = graph.node_points
        moved = numpy.asarray(moved, dtype=numpy.complex128)
        if self.positions is None:
            self.positions = numpy.where(self.loose, loose_targets, rest_nodes).astype(numpy.complex128)
            if len(self.free):
                self.positions[self.free] = loose_targets[self.free]
        if not self.fixed_turn and numpy.abs(moved - self.rest).max() <= 1.0e-12 * graph.size:
            # Pins back where they started: the drawing as it was (the
            # steps from a bent pose would only get close to it).
            self.positions = rest_nodes.astype(numpy.complex128)
            self.turn = numpy.ones(len(rest_nodes), dtype=numpy.complex128)
            return self.positions, self.turn
        p = self.positions
        i, j, weight, along = self.edge_i, self.edge_j, self.weight, self.along
        node_count = len(rest_nodes)
        held = self.held_by >= 0
        settled = 1.0e-7 * graph.size
        deadline = time.perf_counter() + budget
        for _step in range(iterations):
            before = p.copy()
            # Local: the turn of every node that fits its edges best.
            # Only the edges along the strokes: where strokes are joined the
            # positions are tied, but each stroke keeps its own turn, so
            # raising an arm does not twist the other arm at the shoulder.
            fit_all = weight * numpy.conj(self.edge_rest) * (p[i] - p[j])
            fit = numpy.where(along, fit_all, 0.0)
            m = _complex_bincount(i, fit, node_count) + _complex_bincount(j, fit, node_count)
            # A node on a stroke of its own (a dot) turns with what it is joined to.
            lonely = numpy.abs(m) <= 1.0e-30
            if lonely.any():
                fit = numpy.where(along, 0.0, fit_all)
                m = m + lonely * (_complex_bincount(i, fit, node_count) + _complex_bincount(j, fit, node_count))
            # A locked circle turns as one piece.
            for (inside, _hub, _center), edges in zip(self.regions, self.region_edges):
                if len(inside):
                    m[inside] = fit_all[edges].sum()
            size = numpy.abs(m)
            turn = numpy.where(size > 1.0e-30, m / numpy.where(size > 1.0e-30, size, 1.0), 1.0 + 0.0j)
            for pin, (near, base) in self.fixed_turn.items():
                turn[near] = base * self.spin
            self.turn = turn
            # The pins and loose pieces are where they must be.
            pins_of = self.held_by[held]
            p[held] = moved[pins_of] + turn[held] * (rest_nodes[held] - self.rest[pins_of])
            p[self.loose] = loose_targets[self.loose]
            if not len(self.free):
                continue
            # Global: positions whose edges best match the turned rest edges.
            target_edges = weight * 0.5 * (turn[i] + turn[j]) * self.edge_rest
            b = _complex_bincount(i, target_edges, node_count) - _complex_bincount(j, target_edges, node_count)
            fixed_i = self.position[i] < 0
            fixed_j = self.position[j] < 0
            pull = ~fixed_i & fixed_j
            b += _complex_bincount(i[pull], weight[pull] * p[j[pull]], node_count)
            pull = ~fixed_j & fixed_i
            b += _complex_bincount(j[pull], weight[pull] * p[i[pull]], node_count)
            p[self.free] = self.solver @ b[self.free]
            if numpy.abs(p - before).max() <= settled or time.perf_counter() > deadline:
                break
        self.positions = p
        return p, self.turn

    def evaluate(self, flat, rows):
        """Where ``flat`` (complex plane points, one per graph point in
        ``rows``) go: each follows the nodes before and after it."""
        graph = self.graph
        before, after, t = graph.before[rows], graph.after[rows], graph.t[rows]
        p, turn, rest_nodes = self.positions, self.turn, graph.node_points
        from_before = p[before] + turn[before] * (flat - rest_nodes[before])
        from_after = p[after] + turn[after] * (flat - rest_nodes[after])
        return (1.0 - t) * from_before + t * from_after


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
        # The lines: which stroke each point is on, closed strokes, widths.
        offsets = numpy.zeros(len(drawing.strokes) + 1, dtype=numpy.int64)
        drawing.curve_offsets.foreach_get("value", offsets)
        self.stroke_ids = numpy.repeat(numpy.arange(len(drawing.strokes)), numpy.diff(offsets))[:count]
        self.cyclic = numpy.zeros(len(drawing.strokes), dtype=bool)
        cyclic = attributes.get("cyclic")
        if cyclic is not None and cyclic.domain == "CURVE" and len(cyclic.data) == len(self.cyclic):
            cyclic.data.foreach_get("value", self.cyclic)
        self.radii = numpy.full(count, 0.01, dtype=numpy.float64)
        radius = attributes.get("radius")
        if radius is not None and radius.domain == "POINT" and len(radius.data) == count:
            values = numpy.empty(count, dtype=numpy.float32)
            radius.data.foreach_get("value", values)
            self.radii = values.astype(numpy.float64)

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

    def __init__(self, parts, plane, rest, falloff, along_lines=True, locks=()):
        import numpy  # lazy: loading the add-on must not import numpy

        self.parts = parts
        self.locks = [(complex(center), float(radius)) for center, radius in locks]
        self.moved = None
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
        self.distance2 = [None] * len(parts)
        self.pin_distances = None
        self.rigid = None
        if along_lines and len(self.rest):
            self._measure_along_lines()

    def _measure_along_lines(self):
        """Distances from the pins along the lines of every part together,
        so strokes of different layers that touch are joined too."""
        import numpy  # lazy: loading the add-on must not import numpy

        points, radii, segments, spans = [], [], [], []
        start = 0
        for part, per_name in zip(self.parts, self.inputs):
            flat = per_name.get("position", (numpy.empty(0, dtype=numpy.complex128), None))[0]
            kept = numpy.flatnonzero(part.mask)
            scale = float(numpy.mean([numpy.linalg.norm(column) for column in numpy.array(part.to_world)[:3, :3].T]))
            for first, last, closed in _segments(part.stroke_ids[kept], kept, part.cyclic):
                segments.append((first + start, last + start, closed))
            points.append(flat)
            radii.append(part.radii[kept] * scale)
            spans.append((start, start + len(flat)))
            start += len(flat)
        if not start:
            return
        graph = LineGraph(numpy.concatenate(points), segments, numpy.concatenate(radii))
        distances, self.pin_distances = graph.distances(self.rest)
        self.distance2 = [distances[low:high] ** 2 for low, high in spans]
        self.spans = spans
        self.node_distance2 = distances[graph.nodes] ** 2
        rigid = RigidLines(graph, self.rest, self.locks)
        self.rigid = rigid if rigid.usable else None

    def apply(self, moved, turned=(), angle=0.0):
        """Bend for pins at ``moved``; the pins in ``turned`` also turn the
        drawing around them by ``angle`` on top of how it turns anyway."""
        import numpy  # lazy: loading the add-on must not import numpy

        moved = numpy.asarray(moved, dtype=numpy.complex128)
        self.moved = moved
        if self.rigid is not None:
            self._apply_rigid(moved, turned, angle)
            return
        turns = stiffness = None
        if turned:
            turns = natural_turns(self.rest, moved, self.falloff, self.pin_distances)
            stiffness = numpy.zeros(len(self.rest))
            for index in turned:
                turns[index] *= complex(math.cos(angle), math.sin(angle))
                stiffness[index] = turn_reach(self.rest, index, self.size)
        origin, x_axis, y_axis, normal = self.plane.arrays()
        for part, per_name, distance2 in zip(self.parts, self.inputs, self.distance2):
            matrix_inverse = numpy.array(part.to_layer, dtype=numpy.float64)
            for name, (flat, height) in per_name.items():
                if not len(flat):
                    continue
                mapped = rigid_mls(flat, self.rest, moved, turns, self.falloff,
                                   0.0 if stiffness is None else stiffness, distance2)
                world = (origin + numpy.outer(mapped.real, x_axis) + numpy.outer(mapped.imag, y_axis)
                         + numpy.outer(height, normal))
                local = world @ matrix_inverse[:3, :3].T + matrix_inverse[:3, 3]
                values = part.data[name].copy()
                values[part.mask] = local
                part.write(name, values)
            part.drawing.tag_positions_changed()

    def _apply_rigid(self, moved, turned, angle):
        import numpy  # lazy: loading the add-on must not import numpy

        rigid = self.rigid
        graph = rigid.graph
        first = rigid.positions is None
        # Pieces joined to no pin, and the first guess, follow the pins
        # nearest along the lines.
        loose_targets = rigid_mls(graph.node_points, self.rest, moved, None, self.falloff, 0.0, self.node_distance2)
        if turned:
            rigid.turn_pins(turned, angle)
        rigid.solve(moved, loose_targets, 0.1 if first else 0.03)
        origin, x_axis, y_axis, normal = self.plane.arrays()
        for part, per_name, (low, high) in zip(self.parts, self.inputs, self.spans):
            matrix_inverse = numpy.array(part.to_layer, dtype=numpy.float64)
            rows = numpy.arange(low, high)
            for name, (flat, height) in per_name.items():
                if not len(flat):
                    continue
                mapped = rigid.evaluate(flat, rows)
                world = (origin + numpy.outer(mapped.real, x_axis) + numpy.outer(mapped.imag, y_axis)
                         + numpy.outer(height, normal))
                local = world @ matrix_inverse[:3, :3].T + matrix_inverse[:3, 3]
                values = part.data[name].copy()
                values[part.mask] = local
                part.write(name, values)
            part.drawing.tag_positions_changed()

    def lock_positions(self):
        """Where the locked pins' centers went with the last ``apply``."""
        if not self.locks or self.moved is None:
            return [center for center, _radius in self.locks]
        if self.rigid is not None:
            return self.rigid.lock_positions()
        centers = [center for center, _radius in self.locks]
        return list(rigid_mls(centers, self.rest, self.moved, None, self.falloff))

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


_LOCK_PX = 45.0


def _object_scale(obj):
    scale = obj.matrix_world.to_scale()
    return max((abs(scale.x) + abs(scale.y) + abs(scale.z)) / 3.0, 1.0e-9)


def lock_radius_for(obj, region, rv3d, plane, pin):
    """Radius, in object space, of a new locked pin's circle: about
    ``_LOCK_PX`` pixels on screen where the pin is."""
    center = obj.matrix_world @ pin
    here = _screen(region, rv3d, center)
    if here is None:
        return 0.1
    beside = view3d_utils.region_2d_to_location_3d(region, rv3d, here + Vector((_LOCK_PX, 0.0)), center)
    radius = (beside - center).length / _object_scale(obj)
    return radius if radius > 1.0e-9 else 0.1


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
    transform: EnumProperty(
        name="Transform",
        items=(
            ("NONE", "None", "Click and drag"),
            ("MOVE", "Move", "Move the selected pins with the mouse (G)"),
            ("ROTATE", "Rotate", "Turn the selected pins around their center (R); one pin turns the drawing around it"),
            ("SCALE", "Scale", "Spread the selected pins from their center, or bring them closer (S)"),
        ),
        default="NONE", options={"SKIP_SAVE"},
    )
    lock: BoolProperty(
        name="Lock",
        description="Add a locked pin, or lock or unlock the pin under the mouse: what is inside a locked pin's circle does not bend",
        default=False, options={"SKIP_SAVE"},
    )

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
        key = shown_key(layer, context.scene)
        had_own = has_own_pins(gp, layer, key)
        pins = read_pins(gp, layer, key)
        locks = read_locks(gp, layer, key)
        selection = selected_pins(gp, layer, len(pins))
        if self.transform != "NONE":
            if not selection:
                return {"PASS_THROUGH"}  # no pins picked: Blender's own G, R, S
            return self._start_transform(context, obj, gp, layer, key, had_own, pins, locks, selection, mouse)
        hit = pin_under_mouse(obj, pins, region, rv3d, mouse)
        if self.delete:
            if hit < 0:
                return {"CANCELLED"}
            del pins[hit]
            del locks[hit]
            write_pins(gp, layer, pins, key, locks)
            set_selected_pins(gp, layer, {i - (i > hit) for i in selection if i != hit})
            _tag_redraw(context)
            return {"FINISHED"}
        plane = view_plane(context, region, rv3d, obj)
        if self.lock and hit >= 0:
            locks[hit] = 0.0 if locks[hit] else lock_radius_for(obj, region, rv3d, plane, pins[hit])
            write_pins(gp, layer, pins, key, locks)
            _tag_redraw(context)
            return {"FINISHED"}
        added = False
        if hit < 0:
            press = _mouse_on_plane(plane, region, rv3d, mouse)
            if press is None:
                return {"CANCELLED"}
            pin = obj.matrix_world.inverted_safe() @ plane.to3d(press)
            pins.append(pin)
            locks.append(lock_radius_for(obj, region, rv3d, plane, pin) if self.lock else 0.0)
            write_pins(gp, layer, pins, key, locks)
            hit = len(pins) - 1
            added = True
            selection = (selection | {hit}) if self.extend else {hit}
        elif self.extend:
            selection = selection ^ {hit}
            set_selected_pins(gp, layer, selection)
            _tag_redraw(context)
            # Selecting pins changes no data: no Undo step for it.
            return {"CANCELLED"}
        elif hit not in selection:
            selection = {hit}
        set_selected_pins(gp, layer, selection)
        self.obj, self.gp, self.layer = obj, gp, layer
        self.region, self.rv3d, self.plane = region, rv3d, plane
        self.pins0 = [Vector(pin) for pin in pins]
        self.locks0 = list(locks)
        self.locks = list(locks)
        self.key0 = self.key = key
        self.had_own = had_own
        # Dragging a locked pin moves its circle (and the other selected
        # locked pins); dragging a pin that holds the drawing bends it.
        self.moving_locks = bool(locks[hit])
        self.moving = sorted(index for index in selection | {hit} if bool(locks[index]) == self.moving_locks)
        self.hit = hit
        self.added = added
        self.press_mouse = mouse
        self.press = _mouse_on_plane(plane, region, rv3d, mouse)
        self.angle = 0.0
        self.wheel = 0
        self.turned = False
        self.deformer = None
        self.dragged = False
        _ACTIVE.clear()
        _ACTIVE.update(key=_selection_key(gp, layer), moving=set(self.moving), angle=0.0, pin=hit,
                       lock=self.moving_locks)
        context.window_manager.modal_handler_add(self)
        _tag_redraw(context)
        return {"RUNNING_MODAL"}

    def _start_transform(self, context, obj, gp, layer, key, had_own, pins, locks, selection, mouse):
        region, rv3d = context.region, context.region_data
        plane = view_plane(context, region, rv3d, obj)
        holding = sorted(index for index in selection if not locks[index])
        self.obj, self.gp, self.layer = obj, gp, layer
        self.region, self.rv3d, self.plane = region, rv3d, plane
        self.pins0 = [Vector(pin) for pin in pins]
        self.locks0 = list(locks)
        self.locks = list(locks)
        self.key0 = self.key = key
        self.had_own = had_own
        self.moving_locks = not holding
        self.moving = holding or sorted(selection)
        self.hit = self.moving[0]
        self.added = False
        self.press_mouse = mouse
        self.press = _mouse_on_plane(plane, region, rv3d, mouse)
        world = obj.matrix_world
        flats = [plane.to2d(world @ pins[index]) for index in self.moving]
        self.center = sum(flats, 0j) / len(flats)
        self.angle = 0.0
        self.wheel = 0
        self.turned = False
        self.deformer = None
        self.dragged = False
        _ACTIVE.clear()
        _ACTIVE.update(key=_selection_key(gp, layer), moving=set(self.moving), angle=0.0, pin=self.hit,
                       lock=self.moving_locks)
        context.window_manager.modal_handler_add(self)
        _tag_redraw(context)
        return {"RUNNING_MODAL"}

    def _start_deforming(self, context):
        world = self.obj.matrix_world
        self.rest_all = [self.plane.to2d(world @ pin) for pin in self.pins0]
        self.holding = [index for index, radius in enumerate(self.locks0) if not radius]
        self.locked = [index for index, radius in enumerate(self.locks0) if radius]
        if self.moving_locks:
            return  # a locked circle moves without bending anything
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
        falloff = prefs.falloff if prefs is not None else 1.0
        along_lines = bool(prefs.along_lines) if prefs is not None else True
        scale = _object_scale(self.obj)
        locks = [(self.rest_all[index], self.locks0[index] * scale) for index in self.locked]
        rest = [self.rest_all[index] for index in self.holding]
        self.deformer = Deformer(parts, self.plane, rest, falloff, along_lines, locks)
        # A new keyframe gets its own pins; the keyframe it was copied from
        # keeps the pins where they were.
        self.key = shown_key(self.layer, context.scene)

    def _update(self, context, mouse):
        point = _mouse_on_plane(self.plane, self.region, self.rv3d, mouse)
        if point is None or self.press is None:
            return
        delta = point - self.press
        world = self.obj.matrix_world
        to_object = world.inverted_safe()

        def placed(index, flat):
            height = (world @ self.pins0[index] - self.plane.origin).dot(self.plane.n)
            return to_object @ self.plane.to3d(flat, height)

        target = {index: self.rest_all[index] + delta for index in self.moving}
        size = 1.0
        if self.transform in {"ROTATE", "SCALE"}:
            target = {index: self.rest_all[index] for index in self.moving}
            start = self.press - self.center
            now = point - self.center
            if abs(start) > 1.0e-9 and abs(now) > 1.0e-9:
                change = now / start
                if self.transform == "ROTATE":
                    change /= abs(change)
                    self.angle = math.atan2(change.imag, change.real)
                    # Pins that hold the drawing turn it with them.
                    self.turned = not self.moving_locks
                else:
                    change = size = abs(change)
                target = {index: self.center + change * (self.rest_all[index] - self.center) for index in self.moving}
        pins = [Vector(pin) for pin in self.pins0]
        locks = list(self.locks0)
        for index in self.moving:
            pins[index] = placed(index, target[index])
            if self.moving_locks:
                locks[index] = self.locks0[index] * (1.1 ** self.wheel) * size
        if self.deformer is not None and self.deformer.parts:
            moved = [target.get(index, self.rest_all[index]) for index in self.holding]
            turned = [self.holding.index(index) for index in self.moving] if self.turned else ()
            self.deformer.apply(moved, turned, self.angle)
            for index, where in zip(self.locked, self.deformer.lock_positions()):
                pins[index] = placed(index, where)
        self.locks = locks
        write_pins(self.gp, self.layer, pins, self.key, locks)

    def modal(self, context, event):
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"} or event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            # The wheel turns pins that hold the drawing, and grows or shrinks
            # the circle of locked pins.
            if event.type == "WHEELUPMOUSE":
                self.angle += _ROTATE_STEP
                self.wheel += 1
                self.turned = not self.moving_locks
            elif event.type == "WHEELDOWNMOUSE":
                self.angle -= _ROTATE_STEP
                self.wheel -= 1
                self.turned = not self.moving_locks
            if (not self.dragged and self.transform == "NONE"
                    and (mouse - self.press_mouse).length < _DRAG_PX and not self.wheel):
                return {"RUNNING_MODAL"}
            try:
                if not self.dragged:
                    self.dragged = True
                    self._start_deforming(context)
                self._update(context, mouse)
            except DATA_ERRORS as exc:
                warn_once("puppet.drag", "Could not move the pins", exc)
            _ACTIVE["angle"] = 0.0 if self.moving_locks else self.angle
            _tag_redraw(context)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == ("PRESS" if self.transform != "NONE" else "RELEASE"):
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
            if self.key != self.key0:
                forget_pins(self.gp, self.layer, self.key)
            locks = self.locks0[:len(pins)]
            if self.had_own:
                write_pins(self.gp, self.layer, pins, self.key0, locks)
            else:
                forget_pins(self.gp, self.layer, self.key0)
            _tag_redraw(context)
            return {"CANCELLED"}
        _tag_redraw(context)
        if not self.dragged and not self.added:
            # A click that only picked a pin changes no data: no Undo step.
            return {"CANCELLED"}
        if self.deformer is not None:
            for part in self.deformer.parts:
                # Posed by hand: no longer an in-between to replace.
                _unmark_inbetween(part.drawing)
        return {"FINISHED"}


# -- in-betweens -----------------------------------------------------------------


class ArcInbetween:
    """In-betweens of two poses of the same strokes that move along arcs.

    Every node of the line graph of pose A turns towards pose B a little
    more at each step (Alexa, Cohen-Or and Levin 2000, on lines): the pose
    is rebuilt from its turned edges, so an arm swinging from the shoulder
    sweeps an arc and keeps its length, where a straight blend of the
    points would shorten it. Nodes that stay put between the poses (pins
    that held) stay put; each other piece keeps its center on the straight
    blend. ``a`` and ``b`` are complex plane points of the two poses."""

    def __init__(self, graph, a, b):
        import numpy  # lazy: loading the add-on must not import numpy

        self.graph = graph
        self.a = numpy.asarray(a, dtype=numpy.complex128)
        self.b = numpy.asarray(b, dtype=numpy.complex128)
        nodes = graph.nodes
        node_count = len(nodes)
        self.node_a = node_a = graph.node_points
        self.node_b = node_b = self.b[nodes]
        i, j = graph.edge_i, graph.edge_j
        self.edge_a = node_a[i] - node_a[j]
        self.edge_b = node_b[i] - node_b[j]
        # How much each node turns from A to B, from its own strokes.
        along = numpy.arange(len(i)) < graph.along_count
        fit = numpy.conj(self.edge_a) * self.edge_b
        m = _complex_bincount(i[along], fit[along], node_count) + _complex_bincount(j[along], fit[along], node_count)
        lonely = numpy.abs(m) <= 1.0e-30
        if lonely.any():
            m = m + lonely * (_complex_bincount(i, fit, node_count) + _complex_bincount(j, fit, node_count))
        self.angle = numpy.angle(numpy.where(numpy.abs(m) > 1.0e-30, m, 1.0))
        pair = numpy.exp(1j * self.angle[i]) + numpy.exp(1j * self.angle[j])
        self.edge_angle = numpy.where(numpy.abs(pair) > 1.0e-12, numpy.angle(pair), self.angle[i])
        # Nodes that do not move hold; the rest is solved.
        still = numpy.abs(node_b - node_a) <= 1.0e-6 * graph.size
        self.still = still
        self.free = numpy.flatnonzero(~still)
        self.usable = len(self.free) <= _MAX_FREE_NODES
        if not self.usable or not len(self.free):
            return
        position = numpy.full(node_count, -1, dtype=numpy.int64)
        position[self.free] = numpy.arange(len(self.free))
        self.position = position
        matrix = numpy.zeros((len(self.free), len(self.free)))
        for x, y in ((i, j), (j, i)):
            rows = position[x]
            keep = rows >= 0
            numpy.add.at(matrix, (rows[keep], rows[keep]), 1.0)
            cols = position[y]
            both = keep & (cols >= 0)
            numpy.add.at(matrix, (rows[both], cols[both]), -1.0)
        # A tiny pull to the straight blend only places pieces that hold
        # nowhere (their center follows it); it does not bend them.
        matrix[numpy.diag_indices_from(matrix)] += 1.0e-6
        self.solver = numpy.linalg.inv(matrix)
        self._end = None

    def _nodes_at(self, t):
        import numpy  # lazy: loading the add-on must not import numpy

        graph = self.graph
        blend = (1.0 - t) * self.node_a + t * self.node_b
        if not self.usable or not len(self.free):
            return blend
        i, j = graph.edge_i, graph.edge_j
        spin = numpy.exp(1j * t * self.edge_angle)
        target = spin * ((1.0 - t) * self.edge_a + t * numpy.exp(-1j * self.edge_angle) * self.edge_b)
        node_count = len(self.node_a)
        rhs = _complex_bincount(i, target, node_count) - _complex_bincount(j, target, node_count)
        fixed_i = self.position[i] < 0
        fixed_j = self.position[j] < 0
        pull = ~fixed_i & fixed_j
        rhs += _complex_bincount(i[pull], blend[j[pull]], node_count)
        pull = ~fixed_j & fixed_i
        rhs += _complex_bincount(j[pull], blend[i[pull]], node_count)
        rhs += 1.0e-6 * blend
        result = blend.copy()
        result[self.free] = self.solver @ rhs[self.free]
        return result

    def _carry(self, nodes, t, flat, rows):
        graph = self.graph
        before, after, w = graph.before[rows], graph.after[rows], graph.t[rows]
        import numpy  # lazy: loading the add-on must not import numpy

        turn = numpy.exp(1j * t * self.angle)
        from_before = nodes[before] + turn[before] * (flat - self.node_a[before])
        from_after = nodes[after] + turn[after] * (flat - self.node_a[after])
        return (1.0 - w) * from_before + w * from_after

    def at(self, t, flat_a, flat_b, rows):
        """Points ``flat_a`` of pose A (one per graph point in ``rows``),
        ``flat_b`` the same points in pose B, at ``t`` from A (0) to B (1)."""
        if not self.usable:
            return (1.0 - t) * flat_a + t * flat_b
        nodes = self._nodes_at(t)
        if self._end is None:
            self._end = self._nodes_at(1.0)
        moved = self._carry(nodes, t, flat_a, rows)
        # What the nodes alone do not give (the points between them) comes
        # in step by step, so the last in-between leads exactly to B.
        rest = flat_b - self._carry(self._end, 1.0, flat_a, rows)
        return moved + t * rest


def ease(t, mode):
    if mode == "EASE_IN":
        return t * t
    if mode == "EASE_OUT":
        return 1.0 - (1.0 - t) * (1.0 - t)
    if mode == "EASE_IN_OUT":
        return t * t * (3.0 - 2.0 * t)
    return t


def _mark_inbetween(drawing):
    """Remember that ``drawing`` was made by ``make_inbetweens``, so making
    them again replaces it and nothing else."""
    attribute = drawing.attributes.get(INBETWEEN_ATTRIBUTE)
    if attribute is None:
        attribute = drawing.attributes.new(INBETWEEN_ATTRIBUTE, "BOOLEAN", "CURVE")
    attribute.data.foreach_set("value", [True] * len(attribute.data))


def _unmark_inbetween(drawing):
    attribute = drawing.attributes.get(INBETWEEN_ATTRIBUTE)
    if attribute is not None:
        drawing.attributes.remove(attribute)


def _is_inbetween(frame):
    """Whether ``frame`` is an in-between made here. One with strokes added
    by hand (they have no mark) is not: it has work to keep."""
    if frame.keyframe_type != "BREAKDOWN":
        return False
    attribute = frame.drawing.attributes.get(INBETWEEN_ATTRIBUTE)
    return attribute is not None and len(attribute.data) > 0 and all(item.value for item in attribute.data)


def _poses_around(layer, frame_number):
    """The two poses (not in-betweens made here) around ``frame_number``. A
    breakdown drawn or posed by hand is a pose."""
    frames = sorted((frame for frame in layer.frames if not _is_inbetween(frame)),
                    key=lambda frame: int(frame.frame_number))
    before = [frame for frame in frames if int(frame.frame_number) <= frame_number]
    after = [frame for frame in frames if int(frame.frame_number) > frame_number]
    if not before or not after:
        return None, None
    return before[-1], after[0]


def _same_strokes(a, b):
    import numpy  # lazy: loading the add-on must not import numpy

    if len(a.strokes) != len(b.strokes):
        return False
    offsets_a = numpy.zeros(len(a.strokes) + 1, dtype=numpy.int64)
    offsets_b = numpy.zeros(len(b.strokes) + 1, dtype=numpy.int64)
    a.curve_offsets.foreach_get("value", offsets_a)
    b.curve_offsets.foreach_get("value", offsets_b)
    return bool((offsets_a == offsets_b).all())


def _fit_plane(world):
    """Plane through world points (n x 3): origin, x, y, normal."""
    import numpy  # lazy: loading the add-on must not import numpy

    origin = world.mean(axis=0)
    if len(world) < 3:
        return Plane(Vector(origin), Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((0.0, -1.0, 0.0)))
    _u, _s, axes = numpy.linalg.svd(world - origin, full_matrices=False)
    x_axis, y_axis = Vector(axes[0]).normalized(), Vector(axes[1]).normalized()
    normal = x_axis.cross(y_axis).normalized()
    return Plane(Vector(origin), x_axis, y_axis, normal)


def make_inbetweens(obj, layer, frame_number, step=1, easing="LINEAR"):
    """Fill the frames between the two poses around ``frame_number`` on
    ``layer`` with in-betweens that move along arcs. Returns (number of
    in-betweens made, problem or None)."""
    import numpy  # lazy: loading the add-on must not import numpy

    first, last = _poses_around(layer, frame_number)
    if first is None:
        return 0, "needs a keyframe before and after the current frame"
    start, end = int(first.frame_number), int(last.frame_number)
    if end - start < 2:
        return 0, "the two keyframes have no frames between them"
    if not _same_strokes(first.drawing, last.drawing):
        return 0, "the two keyframes do not have the same strokes: pose one from a copy of the other"
    to_world = _layer_to_world(obj, layer)
    part_a = Part(layer, first.drawing, to_world, False)
    part_b = Part(layer, last.drawing, to_world, False)
    if not part_a.count:
        return 0, "the keyframes are empty"
    matrix = numpy.array(to_world, dtype=numpy.float64)
    inverse = numpy.array(to_world.inverted_safe(), dtype=numpy.float64)
    world_a = part_a.data["position"] @ matrix[:3, :3].T + matrix[:3, 3]
    plane = _fit_plane(world_a)
    origin, x_axis, y_axis, normal = plane.arrays()

    def flat(values):
        offset = values @ matrix[:3, :3].T + matrix[:3, 3] - origin
        return offset @ x_axis + 1j * (offset @ y_axis), offset @ normal

    flat_a = {name: flat(part_a.data[name]) for name in part_a.names}
    flat_b = {name: flat(part_b.data[name]) for name in part_a.names if name in part_b.data}
    count = len(part_a.data["position"])
    rows = numpy.arange(count)
    segments = _segments(part_a.stroke_ids, rows, part_a.cyclic)
    scale = float(numpy.mean([numpy.linalg.norm(column) for column in matrix[:3, :3].T]))
    graph = LineGraph(flat_a["position"][0], segments, part_a.radii * scale)
    arcs = ArcInbetween(graph, flat_a["position"][0], flat_b["position"][0])
    floats = {}
    for name in ("radius", "opacity"):
        attribute_a = first.drawing.attributes.get(name)
        attribute_b = last.drawing.attributes.get(name)
        if attribute_a is None or attribute_b is None or len(attribute_a.data) != count or len(attribute_b.data) != count:
            continue
        values_a = numpy.empty(count, dtype=numpy.float32)
        values_b = numpy.empty(count, dtype=numpy.float32)
        attribute_a.data.foreach_get("value", values_a)
        attribute_b.data.foreach_get("value", values_b)
        if not numpy.array_equal(values_a, values_b):
            floats[name] = (values_a, values_b)

    gp = obj.data
    own_pins = has_own_pins(gp, layer, start) and has_own_pins(gp, layer, end)
    pins_a = read_pins(gp, layer, start) if own_pins else []
    pins_b = read_pins(gp, layer, end) if own_pins else []
    locks = read_locks(gp, layer, start) if own_pins else []
    if len(pins_a) != len(pins_b):
        pins_a = []

    for frame in [frame for frame in layer.frames if start < int(frame.frame_number) < end]:
        number = int(frame.frame_number)
        layer.frames.remove(number)
        forget_pins(gp, layer, number)
    made = 0
    for number in range(start + step, end, step):
        t = ease((number - start) / float(end - start), easing)
        layer.frames.copy(start, number)
        frame = _frame_at(layer, number)
        frame.keyframe_type = "BREAKDOWN"
        drawing = frame.drawing
        for name, (points_a, height_a) in flat_a.items():
            if name not in flat_b:
                continue
            points_b, height_b = flat_b[name]
            mapped = arcs.at(t, points_a, points_b, rows)
            height = (1.0 - t) * height_a + t * height_b
            world = origin + numpy.outer(mapped.real, x_axis) + numpy.outer(mapped.imag, y_axis) + numpy.outer(height, normal)
            local = world @ inverse[:3, :3].T + inverse[:3, 3]
            drawing.attributes[name].data.foreach_set("vector", numpy.ascontiguousarray(local, dtype=numpy.float32).reshape(-1))
        for name, (values_a, values_b) in floats.items():
            values = ((1.0 - t) * values_a + t * values_b).astype(numpy.float32)
            drawing.attributes[name].data.foreach_set("value", values)
        _mark_inbetween(drawing)
        drawing.tag_positions_changed()
        if pins_a:
            # Each pin rides on the point of pose A nearest to it.
            world_matrix = obj.matrix_world
            to_object = world_matrix.inverted_safe()
            positions_a = flat_a["position"][0]
            mapped_points = arcs.at(t, positions_a, flat_b["position"][0], rows)
            pins = []
            for pin_a, pin_b in zip(pins_a, pins_b):
                world_pin = world_matrix @ pin_a
                where = plane.to2d(world_pin)
                nearest = int(numpy.argmin(numpy.abs(positions_a - where)))
                moved = where + (mapped_points[nearest] - positions_a[nearest])
                height = (1.0 - t) * (world_pin - plane.origin).dot(plane.n) + t * ((world_matrix @ pin_b) - plane.origin).dot(plane.n)
                pins.append(to_object @ plane.to3d(complex(moved), height))
            write_pins(gp, layer, pins, number, locks)
        made += 1
    return made, None


_EASING = (
    ("LINEAR", "Linear", "The same distance on every frame"),
    ("EASE_IN", "Ease In", "Start slow, end fast"),
    ("EASE_OUT", "Ease Out", "Start fast, end slow"),
    ("EASE_IN_OUT", "Ease In and Out", "Start and end slow"),
)


class BGP_OT_GPPuppetInbetween(Operator):
    """Fill the frames between the two poses around the current frame with in-betweens that move along arcs, so a turning arm keeps its length (the poses must have the same strokes, as when one was posed from the other with the Puppet)"""

    bl_idname = "bgp.gp_puppet_inbetween"
    bl_label = "Puppet In-betweens"
    bl_options = {"REGISTER", "UNDO"}

    step: IntProperty(
        name="Step",
        description="Make an in-between every this many frames: 1 animates on ones, 2 on twos",
        default=2, min=1, max=12,
    )
    easing: EnumProperty(name="Easing", description="How the in-betweens are spaced", items=_EASING, default="EASE_IN_OUT")

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "GREASEPENCIL" and obj.data.layers.active is not None

    def execute(self, context):
        obj = context.active_object
        prefs = settings(context)
        layers = _editable_layers(obj.data, prefs.layers if prefs is not None else "ACTIVE")
        frame_number = int(context.scene.frame_current)
        total, problems = 0, []
        for layer in layers:
            made, problem = make_inbetweens(obj, layer, frame_number, self.step, self.easing)
            total += made
            if problem:
                problems.append(f"{layer.name}: {problem}")
        if not total:
            self.report({"WARNING"}, "; ".join(problems) or "No in-betweens to make")
            return {"CANCELLED"}
        if problems:
            self.report({"WARNING"}, "; ".join(problems))
        self.report({"INFO"}, f"{total} in-betweens")
        _tag_redraw(context)
        return {"FINISHED"}


class BGP_OT_GPPuppetClear(Operator):
    """Delete the pins of the active layer on this keyframe (only the selected ones when some are selected)"""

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
            locks = read_locks(gp, layer)
            locks = [radius for index, radius in enumerate(locks) if index not in chosen]
            pins = [pin for index, pin in enumerate(pins) if index not in chosen]
        else:
            pins, locks = [], []
        write_pins(gp, layer, pins, None, locks)
        set_selected_pins(gp, layer, set())
        _tag_redraw(context)
        return {"FINISHED"}


class BGP_OT_GPPuppetSelectAll(Operator):
    """Select or deselect all the pins of the active layer (in Edit Mode the points too, as usual)"""

    bl_idname = "bgp.gp_puppet_select_all"
    bl_label = "Select All Pins"
    bl_options = {"INTERNAL"}

    action: EnumProperty(
        name="Action",
        items=(("SELECT", "Select", "Select all the pins"), ("DESELECT", "Deselect", "Deselect all the pins")),
        default="SELECT",
    )

    def invoke(self, context, event):
        _obj, gp, layer = _gp_context(context)
        if layer is not None:
            count = len(read_pins(gp, layer))
            set_selected_pins(gp, layer, set(range(count)) if self.action == "SELECT" else set())
            _tag_redraw(context)
        # Let Blender's own Select All run too (the points in Edit Mode).
        return {"PASS_THROUGH"}


def _tag_redraw(context):
    area = getattr(context, "area", None)
    if area is not None:
        area.tag_redraw()


# -- overlay ---------------------------------------------------------------------

_OVERLAY = {"handle": None}


def _overlay_items(context):
    """Screen points of the pins to draw: [(point, selected, active, lock
    radius in pixels, 0 for a pin that holds the drawing)]."""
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
    locks = read_locks(gp, layer)
    right = rv3d.view_rotation @ Vector((1.0, 0.0, 0.0))
    scale = _object_scale(obj)
    chosen = selected_pins(gp, layer, len(pins))
    dragging = _ACTIVE.get("key") == _selection_key(gp, layer)
    moving = _ACTIVE.get("moving", set()) if dragging else set()
    result = []
    for index, pin in enumerate(pins):
        point = _screen(region, rv3d, obj.matrix_world @ pin)
        if point is None:
            continue
        lit = index in moving or (not dragging and _HOVER.get("index") == index)
        reach = 0.0
        if locks[index]:
            edge = _screen(region, rv3d, obj.matrix_world @ pin + right * (locks[index] * scale))
            reach = (edge - point).length if edge is not None else 0.0
        result.append((point, index in chosen, lit, reach))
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
    for point, selected, lit, reach in items:
        outline = gizmo._circle(point, _PIN_PX, 20)
        if reach:
            # A locked pin: a square, and the circle it keeps rigid.
            gizmo._draw_lines(gizmo._circle(point, reach, 64), gizmo.COLOR_ACTIVE if lit else gizmo.COLOR_LINE, 1.0,
                              closed=True)
            size = _PIN_PX * 0.9
            outline = [point + Vector(corner) * size for corner in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        fill = gizmo.COLOR_ACTIVE if lit else (gizmo.COLOR_WHITE if selected else gizmo.COLOR_SQUARE)
        gizmo._draw_fill(outline, fill)
        gizmo._draw_lines(outline, gizmo.COLOR_BORDER, 1.0, closed=True)
        # The pin's center, where it holds the drawing.
        gizmo._draw_fill(gizmo._circle(point, 1.6, 10), gizmo.COLOR_BORDER)
    angle = _ACTIVE.get("angle", 0.0)
    if _ACTIVE and abs(angle) > 1.0e-9:
        anchor = next((point for point, _selected, lit, _reach in items if lit), None)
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
    layout.prop(prefs, "along_lines")
    layout.prop(prefs, "layers", text="")
    if context.mode == "EDIT_GREASE_PENCIL":
        layout.prop(prefs, "only_selected")
    layout.prop(prefs, "new_keyframe")
    layout.prop(prefs, "show_pins", text="", icon="HIDE_OFF" if prefs.show_pins else "HIDE_ON")
    layout.operator(BGP_OT_GPPuppetClear.bl_idname, text="", icon="TRASH")
    layout.operator(BGP_OT_GPPuppetInbetween.bl_idname, text="In-betweens", icon="IPO_EASE_IN_OUT")


def _keymap():
    op = BGP_OT_GPPuppet.bl_idname
    return (
        (op, {"type": "LEFTMOUSE", "value": "PRESS"}, None),
        (op, {"type": "LEFTMOUSE", "value": "PRESS", "shift": True}, {"properties": [("extend", True)]}),
        (op, {"type": "LEFTMOUSE", "value": "PRESS", "alt": True}, {"properties": [("delete", True)]}),
        (op, {"type": "LEFTMOUSE", "value": "PRESS", "ctrl": True}, {"properties": [("lock", True)]}),
        ("bgp.gp_puppet_select_all", {"type": "A", "value": "PRESS"}, {"properties": [("action", "SELECT")]}),
        ("bgp.gp_puppet_select_all", {"type": "A", "value": "PRESS", "alt": True}, {"properties": [("action", "DESELECT")]}),
        (op, {"type": "G", "value": "PRESS"}, {"properties": [("transform", "MOVE")]}),
        (op, {"type": "R", "value": "PRESS"}, {"properties": [("transform", "ROTATE")]}),
        (op, {"type": "S", "value": "PRESS"}, {"properties": [("transform", "SCALE")]}),
        (BGP_OT_GPPuppetClear.bl_idname, {"type": "X", "value": "PRESS"}, {"properties": [("only_selected", True)]}),
        (BGP_OT_GPPuppetClear.bl_idname, {"type": "DEL", "value": "PRESS"}, {"properties": [("only_selected", True)]}),
        (BGP_OT_GPPuppetHover.bl_idname, {"type": "MOUSEMOVE", "value": "ANY", "any": True}, None),
    )


_DESCRIPTION = (
    "Bend the drawing with pins: click adds a pin, drag a pin to move it and bend the strokes around the other pins. "
    "Ctrl+click adds a locked pin (what is inside its circle stays rigid) or locks a pin. "
    "Shift+click selects more pins, Alt+click deletes a pin, X deletes the selected pins, "
    "the mouse wheel turns the pins while dragging, or sizes a locked pin's circle. "
    "G, R and S move, turn and scale the selected pins"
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


classes = (BGP_GPPuppetSettings, BGP_OT_GPPuppet, BGP_OT_GPPuppetClear, BGP_OT_GPPuppetSelectAll, BGP_OT_GPPuppetInbetween,
           BGP_OT_GPPuppetHover)


def register():
    register_classes(classes)
    bpy.types.Scene.bgp_gp_puppet = PointerProperty(type=BGP_GPPuppetSettings)
    layer_names.add_follower((PINS_PROPERTY,), _follow_renames)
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
    layer_names.remove_follower((PINS_PROPERTY,))
    _SELECTION.clear()
    _ACTIVE.clear()
    try:
        del bpy.types.Scene.bgp_gp_puppet
    except AttributeError:
        pass
    unregister_classes(classes)
