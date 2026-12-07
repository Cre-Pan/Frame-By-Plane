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
except Exception:
    traceback.print_exc()
    FAILS.append("error")

print("FBPTEST puppet tool:", "FAIL " + str(FAILS) if FAILS else "PASS", flush=True)
sys.exit(1 if FAILS else 0)
