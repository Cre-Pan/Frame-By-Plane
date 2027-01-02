"""Grease Pencil Puppet tool: the deformation, the pins and new keyframes.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \\
        --python better_grease_pencil/tests/puppet_tool_regression.py
"""

import cmath
import importlib
import os
import sys
import traceback

import bpy
from mathutils import Vector


# Better Grease Pencil installed as an extension (see tests/README.md).
INSTALLED_PACKAGE = True
PACKAGE_NAME = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
addon = importlib.import_module(PACKAGE_NAME)
if not INSTALLED_PACKAGE:
    addon.register()

FAILS = []


def check(name, ok, detail=""):
    print("FBPTEST", "PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        FAILS.append(name)


def close(a, b, tolerance=1.0e-4):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b)) and len(a) == len(b)


def make_stroke(drawing, coordinates, bezier=False, selected=None):
    drawing.add_strokes([len(coordinates)])
    index = len(drawing.strokes) - 1
    if bezier:
        drawing.set_types(type="BEZIER", indices=[index])
    stroke = drawing.strokes[index]
    for i, (x, y) in enumerate(coordinates):
        point = stroke.points[i]
        point.position = (x, 0.0, y)
        point.radius = 0.01 * (i + 1)
        point.select = selected is None or i in selected
    if bezier:
        attributes = drawing.attributes
        for name, kind in (("handle_left", "FLOAT_VECTOR"), ("handle_right", "FLOAT_VECTOR")):
            if attributes.get(name) is None:
                attributes.new(name, kind, "POINT")
        first = drawing.curve_offsets[index].value
        for i, (x, y) in enumerate(coordinates):
            attributes["handle_left"].data[first + i].vector = (x - 0.1, 0.0, y)
            attributes["handle_right"].data[first + i].vector = (x + 0.1, 0.0, y)
    return index


def points_xz(drawing, name="position"):
    return [(round(item.vector[0], 5), round(item.vector[2], 5)) for item in drawing.attributes[name].data]


try:
    puppet = importlib.import_module(PACKAGE_NAME + ".puppet_tool")
    import numpy

    # -- the map itself ----------------------------------------------------------
    points = numpy.array([0j, 1 + 0j, 1j, 2 + 2j])
    moved = puppet.rigid_mls(points, [0.5 + 0j], [1.5 + 0j])
    check("mls: one pin moves everything by the same amount", numpy.allclose(moved - points, 1.0), moved - points)

    rest = numpy.array([0j, 2 + 0j])
    moved = puppet.rigid_mls(numpy.array([1 + 0j, 1 + 1j]), rest, rest * 1j)
    check("mls: two pins turned together turn the drawing rigidly", numpy.allclose(moved, [1j, -1 + 1j]), moved)

    rest = numpy.array([0j, 2 + 0j, 4 + 0j])
    target = numpy.array([0j, 2 + 0j, 3 + 1.5j])
    moved = puppet.rigid_mls(rest, rest, target)
    check("mls: points on a pin go exactly where the pin goes", numpy.allclose(moved, target), moved)

    line = numpy.linspace(0.0, 4.0, 81).astype(numpy.complex128)
    bent = puppet.rigid_mls(line, rest, target)
    steps = numpy.abs(numpy.diff(bent))
    check("mls: a bent line does not tear or bunch up", steps.max() < 3.0 * steps.mean() and steps.min() > 0.2 * steps.mean(),
          (steps.min(), steps.max(), steps.mean()))
    near_anchor = numpy.abs(bent[:5] - line[:5]).max()
    check("mls: the line stays put near a pin that does not move", near_anchor < 0.05, near_anchor)

    turned = puppet.rigid_mls(numpy.array([1 + 0j]), [0j], [0j], [1j], 1.0, puppet.turn_reach([0j], 0, 4.0))
    check("mls: a turned pin turns the drawing around it", numpy.allclose(turned, [1j]), turned)
    natural = puppet.natural_turns(rest, target)
    check("mls: natural turns are unit rotations", numpy.allclose(numpy.abs(natural), 1.0), natural)
    check("mls: a pin whose neighbours stay put has no turn of its own", abs(cmath.phase(natural[2])) < 1.0e-9, natural)

    # -- along the lines --------------------------------------------------------
    # A body (a vertical line) and an arm hanging close to it, joined at the
    # shoulder: raising the hand must not drag the body along.
    body = numpy.array([1j * y for y in numpy.linspace(0.0, 2.0, 21)])
    arm_line = numpy.array([complex(0.15 * t, 2.0 - 1.4 * t) for t in numpy.linspace(0.0, 1.0, 15)])
    figure = numpy.concatenate([body, arm_line])
    figure_pins = numpy.array([2j, 0j, 0.15 + 0.6j])  # shoulder, hip, hand
    raised = figure_pins.copy()
    raised[2] = 1.3 + 1.6j
    distances, pin_distances = puppet.line_distances(figure, [(0, 20, False), (21, 35, False)], 0.01, figure_pins)
    straight = puppet.rigid_mls(figure, figure_pins, raised)
    along = puppet.rigid_mls(figure, figure_pins, raised, distance2=distances ** 2)
    body_straight = numpy.abs(straight[:21] - body).max()
    body_along = numpy.abs(along[:21] - body).max()
    print("FBPTEST INFO body moved: straight %.3f, along the lines %.3f" % (body_straight, body_along), flush=True)
    check("lines: an arm next to the body bends without dragging the body", body_along < 0.25 < body_straight,
          (body_straight, body_along))
    arm_length = numpy.abs(numpy.diff(arm_line)).sum()
    check("lines: the arm keeps its length", abs(numpy.abs(numpy.diff(along[21:])).sum() - arm_length) < 0.05 * arm_length)
    check("lines: the hand goes where its pin goes", abs(along[-1] - raised[2]) < 1.0e-6, along[-1])
    # Near the shoulder arm and body overlap, so the way is a bit shorter
    # than arm + body, but far longer than straight across (0.62).
    check("lines: hand to hip is measured through the shoulder", 2.8 < pin_distances[2, 1] <= arm_length + 2.0 + 1.0e-6,
          pin_distances)
    # Two strokes that cross are joined; a loose stroke follows the nearest pins.
    cross = numpy.concatenate([numpy.linspace(-1, 1, 11) + 0j, 1j * numpy.linspace(-1, 1, 11), 3 + 1j * numpy.linspace(0, 1, 5)])
    distances, _ = puppet.line_distances(cross, [(0, 10, False), (11, 21, False), (22, 26, False)], 0.01, numpy.array([-1 + 0j]))
    check("lines: crossing strokes are joined", abs(distances[21, 0] - 2.0) < 0.05, distances[21, 0])
    check("lines: a loose stroke falls back to the straight distance", abs(distances[22, 0] - 4.0) < 1.0e-6, distances[22, 0])
    square = numpy.array([0, 1, 2, 2 + 1j, 2 + 2j, 1 + 2j, 2j, 1j], dtype=numpy.complex128)
    distances, _ = puppet.line_distances(square, [(0, 7, True)], 0.01, numpy.array([0j]))
    check("lines: a closed stroke is measured both ways", abs(distances[7, 0] - 1.0) < 1.0e-6, distances[7, 0])
    distances, _ = puppet.line_distances(square, [(0, 7, False)], 0.01, numpy.array([0j]))
    check("lines: an open stroke is measured one way", abs(distances[7, 0] - 7.0) < 1.0e-6, distances[7, 0])

    # -- as rigid as possible along the lines ------------------------------------------
    # A stick figure: head, body, two arms hanging next to the body, legs.
    # Raising the right hand must leave the left arm, the legs and the head
    # where they are, and keep the right arm's length.
    ring = numpy.exp(1j * numpy.linspace(0.0, 2.0 * numpy.pi, 40, endpoint=False))
    parts = [2.35j + 0.3 * ring, numpy.linspace(2.05j, 0.9j, 20), numpy.linspace(1.9j, 0.18 + 0.75j, 20),
             numpy.linspace(1.9j, -0.18 + 0.75j, 20), numpy.linspace(0.9j, 0.25 + 0j, 20), numpy.linspace(0.9j, -0.25 + 0j, 20)]
    figure = numpy.concatenate(parts)
    runs, first = [], 0
    for index, line in enumerate(parts):
        runs.append((first, first + len(line) - 1, index == 0))
        first += len(line)
    figure_pins = numpy.array([2.0j, 0.9j, 0.18 + 0.75j, -0.18 + 0.75j, 0.25 + 0j, -0.25 + 0j])
    raised = figure_pins.copy()
    raised[2] = 1.1 + 1.9j
    graph = puppet.LineGraph(figure, runs, 0.01)
    distances, _ = graph.distances(figure_pins)
    rigid = puppet.RigidLines(graph, figure_pins)
    check("rigid: the figure is small enough to solve", rigid.usable)
    for step in range(1, 11):
        pose = figure_pins + (raised - figure_pins) * step / 10.0
        guess = puppet.rigid_mls(graph.node_points, figure_pins, pose, distance2=distances[graph.nodes] ** 2)
        rigid.solve(pose, guess, 0.2)
    posed = rigid.evaluate(figure, numpy.arange(len(figure)))
    moved_by = [float(numpy.abs(posed[a:b + 1] - figure[a:b + 1]).max()) for a, b, _closed in runs]
    print("FBPTEST INFO rigid: largest move of head, body, right arm, left arm, legs:",
          " ".join("%.3f" % value for value in moved_by), flush=True)
    check("rigid: the hand goes where its pin goes", abs(posed[runs[2][1]] - raised[2]) < 1.0e-3, posed[runs[2][1]])
    check("rigid: the left arm stays", moved_by[3] < 0.1, moved_by)
    check("rigid: the legs stay", max(moved_by[4:]) < 1.0e-3, moved_by)
    check("rigid: the head and body barely move", moved_by[0] < 0.1 and moved_by[1] < 0.1, moved_by)
    arm_rest = numpy.abs(numpy.diff(parts[2])).sum()
    arm_posed = numpy.abs(numpy.diff(posed[runs[2][0]:runs[2][1] + 1])).sum()
    check("rigid: the raised arm keeps its length", abs(arm_posed - arm_rest) < 0.05 * arm_rest, (arm_rest, arm_posed))
    rigid.solve(figure_pins, puppet.rigid_mls(graph.node_points, figure_pins, figure_pins), 1.0, 5000)
    back = rigid.evaluate(figure, numpy.arange(len(figure)))
    check("rigid: pins put back put the drawing back", numpy.abs(back - figure).max() < 1.0e-3, numpy.abs(back - figure).max())

    # -- locked pins -------------------------------------------------------------
    # A line held at both ends, its middle locked: pulling an end bends the
    # line, but not inside the locked circle.
    line = numpy.linspace(0.0, 4.0, 81) + 0j
    ends = numpy.array([0j, 4 + 0j])
    pulled = numpy.array([0j, 2.5 + 2.5j])

    def middle_bend(locks):
        graph = puppet.LineGraph(line, [(0, 80, False)], 0.01)
        distances, _ = graph.distances(ends)
        rigid = puppet.RigidLines(graph, ends, locks)
        for step in range(1, 11):
            pose = ends + (pulled - ends) * step / 10.0
            rigid.solve(pose, puppet.rigid_mls(graph.node_points, ends, pose, distance2=distances[graph.nodes] ** 2), 0.2)
        bent = rigid.evaluate(line, numpy.arange(81))[28:53]
        along = (bent[-1] - bent[0]) / abs(bent[-1] - bent[0])
        return float(numpy.abs(((bent - bent[0]) * numpy.conj(along)).imag).max()), rigid

    free_bend, _ = middle_bend([])
    locked_bend, rigid = middle_bend([(2 + 0j, 0.6)])
    print("FBPTEST INFO lock: middle bends %.4f free, %.4f locked" % (free_bend, locked_bend), flush=True)
    check("lock: the locked circle does not bend", locked_bend < 0.02 < free_bend, (free_bend, locked_bend))
    check("lock: its pin moves with it", abs(rigid.lock_positions()[0] - 2.0) > 0.5, rigid.lock_positions())
    # A head locked with a loose eye inside: the eye moves with the head.
    head = 2.35j + 0.3 * numpy.exp(1j * numpy.linspace(0.0, 2.0 * numpy.pi, 40, endpoint=False))
    neck = numpy.linspace(2.05j, 0j, 30)
    eye = numpy.array([0.1 + 2.4j, 0.12 + 2.4j])
    drawing_points = numpy.concatenate([head, neck, eye])
    graph = puppet.LineGraph(drawing_points, [(0, 39, True), (40, 69, False), (70, 71, False)], 0.01)
    holds = numpy.array([0j, 2.05j])
    distances, _ = graph.distances(holds)
    rigid = puppet.RigidLines(graph, holds, [(2.35j, 0.4)])
    tilted = numpy.array([0j, 1.0 + 1.8j])
    for step in range(1, 11):
        pose = holds + (tilted - holds) * step / 10.0
        rigid.solve(pose, puppet.rigid_mls(graph.node_points, holds, pose, distance2=distances[graph.nodes] ** 2), 0.2)
    posed = rigid.evaluate(drawing_points, numpy.arange(len(drawing_points)))
    gaps_before = numpy.abs(head[:, None] - eye[None, :])
    gaps_after = numpy.abs(posed[:40, None] - posed[None, 70:72])
    check("lock: a loose eye inside a locked head moves with it", numpy.abs(gaps_before - gaps_after).max() < 1.0e-3
          and numpy.abs(posed[:40] - head).max() > 0.5, numpy.abs(gaps_before - gaps_after).max())

    # -- a Grease Pencil object --------------------------------------------------
    scene = bpy.context.scene
    scene.frame_set(1)
    gp = bpy.data.grease_pencils.new("FBP Puppet")
    obj = bpy.data.objects.new("FBP Puppet", gp)
    scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    layer = gp.layers.new("Arm", set_active=True)
    other = gp.layers.new("Other")
    gp.layers.active = layer
    drawing = layer.frames.new(1).drawing
    arm = [(x * 0.5, 0.0) for x in range(9)]
    make_stroke(drawing, arm)
    make_stroke(drawing, [(0.0, 1.0), (4.0, 1.0)], bezier=True)
    other_drawing = other.frames.new(1).drawing
    make_stroke(other_drawing, [(0.0, -1.0), (4.0, -1.0)])

    # Pins: kept per layer, in object space.
    pins = [Vector((0.0, 0.0, 0.0)), Vector((2.0, 0.0, 0.0)), Vector((4.0, 0.0, 0.0))]
    puppet.write_pins(gp, layer, pins)
    check("pins: read back as written", [tuple(p) for p in puppet.read_pins(gp, layer)] == [tuple(p) for p in pins])
    check("pins: another layer has its own pins", puppet.read_pins(gp, other) == [])

    # The front view plane: x right, z up.
    plane = puppet.Plane(Vector((0.0, 0.0, 0.0)), Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((0.0, -1.0, 0.0)))
    rest = [plane.to2d(pin) for pin in pins]
    before = points_xz(drawing)
    radii = [round(point.radius, 6) for stroke in drawing.strokes for point in stroke.points]
    part = puppet.Part(layer, drawing, puppet._layer_to_world(obj, layer), only_selected=False)
    deformer = puppet.Deformer([part], plane, rest, falloff=1.0)
    deformer.apply([rest[0], rest[1], complex(3.0, 1.5)])
    after = points_xz(drawing)
    check("deform: the moved pin's end of the arm follows it", close(after[8], (3.0, 1.5)), after[8])
    check("deform: the anchor end stays put", close(after[0], (0.0, 0.0)), after[0])
    check("deform: depth is kept", all(abs(item.vector[1]) < 1.0e-6 for item in drawing.attributes["position"].data))
    check("deform: radii are kept",
          [round(point.radius, 6) for stroke in drawing.strokes for point in stroke.points] == radii)
    handles = points_xz(drawing, "handle_right")
    check("deform: Bezier handles follow their points", all(abs(h[0] - p[0]) < 0.3 and abs(h[1] - p[1]) < 0.3
                                                           for h, p in zip(handles[9:], after[9:])), (handles[9:], after[9:]))
    check("deform: other layers are left alone (Active Layer)", points_xz(other_drawing) == [(0.0, -1.0), (4.0, -1.0)])
    # A second move starts again from the original drawing.
    deformer.apply([rest[0], rest[1], complex(4.0, 0.0)])
    check("deform: every move starts from the drawing at the start", close(sum(points_xz(drawing), ()), sum(before, ())),
          points_xz(drawing))
    deformer.apply([rest[0], rest[1], complex(3.0, 1.5)])
    deformer.restore()
    check("deform: cancel puts the drawing back", points_xz(drawing) == before, points_xz(drawing))

    # Only the selected points (Edit Mode option).
    drawing.attributes[".selection"].data.foreach_set("value", [i < 5 for i in range(len(drawing.attributes[".selection"].data))])
    part = puppet.Part(layer, drawing, puppet._layer_to_world(obj, layer), only_selected=True)
    puppet.Deformer([part], plane, rest, 1.0).apply([rest[0] + 1.0, rest[1] + 1.0, rest[2] + 1.0])
    after = points_xz(drawing)
    check("only selected: selected points move", close(after[0], (1.0, 0.0)), after[0])
    check("only selected: the rest stays", after[5:] == before[5:], after[5:])

    # Layer transforms: points in layer space, pins and plane in world space.
    other.translation = (0.0, 0.0, 2.0)
    part = puppet.Part(other, other_drawing, puppet._layer_to_world(obj, other), only_selected=False)
    puppet.Deformer([part], plane, [0j], 1.0).apply([complex(1.0, 0.0)])
    check("layer transform: a moved layer moves by the pin's world move",
          points_xz(other_drawing) == [(1.0, -1.0), (5.0, -1.0)], points_xz(other_drawing))
    other.translation = (0.0, 0.0, 0.0)

    # -- new keyframes ------------------------------------------------------------
    scene.frame_set(5)
    key_drawing = puppet.ensure_keyframe(layer, 5)
    numbers = sorted(int(frame.frame_number) for frame in layer.frames)
    check("keyframe: a new keyframe is added on the current frame", numbers == [1, 5], numbers)
    check("keyframe: it starts as a copy of the frame shown", points_xz(key_drawing) == points_xz(drawing))
    check("keyframe: an existing keyframe is used as it is", puppet.ensure_keyframe(layer, 5).as_pointer() == key_drawing.as_pointer())
    scene.frame_set(1)

    # -- pins per keyframe ---------------------------------------------------------
    puppet.write_pins(gp, layer, [Vector((0.0, 0.0, 0.0))], 1)
    puppet.write_pins(gp, layer, [Vector((1.0, 0.0, 1.0))], 5)
    check("keys: each keyframe keeps its own pins",
          [tuple(p) for p in puppet.read_pins(gp, layer, 1)] == [(0.0, 0.0, 0.0)]
          and [tuple(p) for p in puppet.read_pins(gp, layer, 5)] == [(1.0, 0.0, 1.0)])
    check("keys: a keyframe without pins starts with those before it",
          [tuple(p) for p in puppet.read_pins(gp, layer, 8)] == [(1.0, 0.0, 1.0)])
    # A keyframe drawn anew (not a copy) does not show the pins before it.
    fresh = layer.frames.new(8).drawing
    make_stroke(fresh, [(0.0, 0.0), (1.0, 1.0)])
    check("keys: a drawing of its own does not get the pins before it", puppet.read_pins(gp, layer, 8) == [],
          puppet.read_pins(gp, layer, 8))
    layer.frames.remove(8)
    layer.frames.copy(5, 8)
    check("keys: a copy of the keyframe before gets its pins", len(puppet.read_pins(gp, layer, 8)) == 1)
    layer.frames.remove(8)
    scene.frame_set(5)
    check("keys: the keyframe shown is the default", puppet.shown_key(layer) == 5
          and [tuple(p) for p in puppet.read_pins(gp, layer)] == [(1.0, 0.0, 1.0)])
    scene.frame_set(1)
    puppet.write_pins(gp, layer, [], 5)
    check("keys: clearing a keyframe does not bring back the pins before it", puppet.read_pins(gp, layer, 5) == [])
    puppet.forget_pins(gp, layer, 5)
    check("keys: forgetting a keyframe's pins shows those before it again", len(puppet.read_pins(gp, layer, 5)) == 1)
    gp[puppet.PINS_PROPERTY] = {layer.name: [0.0, 0.0, 0.0, 2.0, 0.0, 0.0]}
    check("keys: pins saved by the first version still read", len(puppet.read_pins(gp, layer, 3)) == 2)
    puppet.write_pins(gp, layer, pins)

    # -- locks are stored with the pins ---------------------------------------------
    puppet.write_pins(gp, layer, [Vector((0.0, 0.0, 0.0)), Vector((1.0, 0.0, 0.0))], 7, [0.0, 0.3])
    check("lock: lock radii read back with their pins", puppet.read_locks(gp, layer, 7) == [0.0, 0.3]
          and len(puppet.read_pins(gp, layer, 7)) == 2, puppet.read_locks(gp, layer, 7))
    puppet.write_pins(gp, layer, [Vector((0.0, 0.0, 1.0)), Vector((1.0, 0.0, 1.0))], 7)
    check("lock: moving the pins keeps their locks", puppet.read_locks(gp, layer, 7) == [0.0, 0.3])
    check("lock: pins without locks read as holding", puppet.read_locks(gp, layer, 1) == [0.0] * len(puppet.read_pins(gp, layer, 1)))
    puppet.forget_pins(gp, layer, 7)
    puppet.write_pins(gp, layer, pins)

    # -- in-betweens along arcs -------------------------------------------------------
    figure_layer = gp.layers.new("Figure", set_active=True)
    figure_drawing = figure_layer.frames.new(1).drawing
    for index, line in enumerate(parts):
        make_stroke(figure_drawing, [(z.real, z.imag) for z in line])
        figure_drawing.strokes[index].cyclic = index == 0
    for stroke in figure_drawing.strokes:
        for point in stroke.points:
            point.radius = 0.01  # thin lines: they touch only where they meet
    figure_layer.frames.copy(1, 9)
    pose_drawing = puppet._frame_at(figure_layer, 9).drawing
    part = puppet.Part(figure_layer, pose_drawing, puppet._layer_to_world(obj, figure_layer), only_selected=False)
    deformer = puppet.Deformer([part], plane, list(figure_pins), 1.0, True)
    for step in range(1, 11):
        deformer.apply(list(figure_pins + (raised - figure_pins) * step / 10.0))
    puppet.write_pins(gp, figure_layer, [Vector((z.real, 0.0, z.imag)) for z in figure_pins], 1)
    puppet.write_pins(gp, figure_layer, [Vector((z.real, 0.0, z.imag)) for z in raised], 9)
    made, problem = puppet.make_inbetweens(obj, figure_layer, 1, step=2, easing="LINEAR")
    frames = sorted((int(frame.frame_number), frame.keyframe_type) for frame in figure_layer.frames)
    check("in-betweens: on twos, marked as breakdowns", made == 3 and problem is None and frames == [
        (1, "KEYFRAME"), (3, "BREAKDOWN"), (5, "BREAKDOWN"), (7, "BREAKDOWN"), (9, "KEYFRAME")], (made, problem, frames))

    def arm_of(number):
        values = points_xz(puppet._frame_at(figure_layer, number).drawing)[runs[2][0]:runs[2][1] + 1]
        return numpy.array([complex(x, z) for x, z in values])

    start_arm, end_arm = arm_of(1), arm_of(9)
    length = lambda arm: float(numpy.abs(numpy.diff(arm)).sum())  # noqa: E731
    middle = arm_of(5)
    straight_middle = 0.5 * (start_arm + end_arm)
    print("FBPTEST INFO in-between arm length: arc %.3f, straight blend %.3f, pose %.3f"
          % (length(middle), length(straight_middle), length(start_arm)), flush=True)
    check("in-betweens: a swinging arm keeps its length", abs(length(middle) - length(start_arm)) < 0.03 * length(start_arm)
          < length(start_arm) - length(straight_middle), (length(middle), length(straight_middle)))
    shoulder = start_arm[0]
    radius = abs(start_arm[-1] - shoulder)
    check("in-betweens: the hand moves on an arc around the shoulder",
          all(abs(abs(arm_of(number)[-1] - shoulder) - radius) < 0.08 * radius for number in (3, 5, 7)),
          [abs(arm_of(number)[-1] - shoulder) for number in (3, 5, 7)])
    check("in-betweens: the poses stay as they were", numpy.allclose(arm_of(1), start_arm) and numpy.allclose(arm_of(9), end_arm))
    check("in-betweens: they get pins too", len(puppet.read_pins(gp, figure_layer, 5)) == len(figure_pins))
    made, _problem = puppet.make_inbetweens(obj, figure_layer, 4, step=1, easing="EASE_IN_OUT")
    frames = sorted(int(frame.frame_number) for frame in figure_layer.frames)
    check("in-betweens: made again, they replace the old ones", made == 7 and frames == list(range(1, 10)), frames)
    # A breakdown drawn by hand is a pose: In-betweens never replaces it.
    by_hand = puppet._frame_at(figure_layer, 5)
    puppet._unmark_inbetween(by_hand.drawing)
    by_hand.drawing.strokes[0].points[0].position = (7.0, 0.0, 7.0)
    made, problem = puppet.make_inbetweens(obj, figure_layer, 3, step=2, easing="LINEAR")
    kept = points_xz(puppet._frame_at(figure_layer, 5).drawing)[0]
    frames = sorted(int(frame.frame_number) for frame in figure_layer.frames)
    check("in-betweens: a breakdown drawn by hand stays", made == 1 and kept == (7.0, 7.0) and frames == [1, 3, 5, 6, 7, 8, 9],
          (made, problem, kept, frames))
    puppet._frame_at(figure_layer, 7).drawing.add_strokes([2])
    check("in-betweens: one with strokes added by hand stays", not puppet._is_inbetween(puppet._frame_at(figure_layer, 7)))
    # Pins stay with their layer when it is renamed.
    figure_name = figure_layer.name
    bpy.context.view_layer.update()
    figure_layer.name = "Renamed figure"
    bpy.context.view_layer.update()
    check("pins: they follow a renamed layer", len(puppet.read_pins(gp, figure_layer, 1)) == len(figure_pins))
    figure_layer.name = figure_name
    bpy.context.view_layer.update()
    figure_drawing.remove_strokes(indices=[5])
    made, problem = puppet.make_inbetweens(obj, figure_layer, 4)
    check("in-betweens: poses with different strokes are refused", made == 0 and "strokes" in (problem or ""), problem)
    for number in range(1, 10):
        puppet.forget_pins(gp, figure_layer, number)
    gp.layers.remove(figure_layer)
    gp.layers.active = layer

    # -- operators ------------------------------------------------------------------
    puppet.set_selected_pins(gp, layer, {1})
    with bpy.context.temp_override(active_object=obj, object=obj):
        result = bpy.ops.bgp.gp_puppet_clear(only_selected=True)
    check("clear: X deletes only the selected pins", result == {"FINISHED"} and len(puppet.read_pins(gp, layer)) == 2,
          (result, puppet.read_pins(gp, layer)))
    with bpy.context.temp_override(active_object=obj, object=obj):
        result = bpy.ops.bgp.gp_puppet_clear()
    check("clear: Clear Pins deletes all the pins of the layer", result == {"FINISHED"} and puppet.read_pins(gp, layer) == [],
          (result, puppet.read_pins(gp, layer)))
    check("clear: no empty storage is left behind", gp.get(puppet.PINS_PROPERTY) is None, gp.get(puppet.PINS_PROPERTY))

    # -- speed ---------------------------------------------------------------------
    import time

    count = 100000
    rng = numpy.random.default_rng(1)
    many = rng.random(count) + 1j * rng.random(count)
    pins = rng.random(10) + 1j * rng.random(10)
    start = time.perf_counter()
    puppet.rigid_mls(many, pins, pins + 0.1)
    elapsed = time.perf_counter() - start
    print("FBPTEST INFO 100000 points, 10 pins: %.1f ms" % (elapsed * 1000.0), flush=True)
    check("speed: 100000 points and 10 pins in under half a second", elapsed < 0.5, elapsed)
    # Along Lines measures once when a drag starts: 1000 wavy strokes.
    rows = numpy.repeat(numpy.arange(1000), 100)
    steps = numpy.tile(numpy.arange(100), 1000)
    lines = steps * 0.01 + 0.05 * numpy.sin(steps * 0.3 + rows) + 1j * (rows * 0.002 + 0.01 * numpy.cos(steps * 0.2))
    runs = [(i * 100, i * 100 + 99, False) for i in range(1000)]
    start = time.perf_counter()
    puppet.line_distances(lines, runs, 0.002, pins)
    elapsed = time.perf_counter() - start
    print("FBPTEST INFO Along Lines, 100000 points in 1000 strokes, 10 pins: %.0f ms" % (elapsed * 1000.0), flush=True)
    check("speed: Along Lines starts a drag in under a second", elapsed < 1.0, elapsed)
except Exception:
    traceback.print_exc()
    FAILS.append("error")

print("FBPTEST puppet tool:", "FAIL " + str(FAILS) if FAILS else "PASS", flush=True)
sys.exit(1 if FAILS else 0)
