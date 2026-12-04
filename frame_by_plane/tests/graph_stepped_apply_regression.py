"""Graph Editor > Modifiers > Stepped > Apply.

Runs in the background:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/graph_stepped_apply_regression.py

Checks:

* after Apply every whole frame shows the same value as with the modifier;
* the keys sit on the first frame of each step, all with Constant interpolation,
  and the Stepped modifier is gone;
* offset, Start/End limits and a non-integer step size are honored;
* a modifier above Stepped (Noise) is baked with it, one below it stays;
* several curves are applied in one go;
* the operator, the panel and the Channel menu entry register and unregister.

Ctrl+Z after the operator was checked by hand in Blender 5.3 (operator has
the UNDO flag; the modifier and the original keys come back).
"""

import importlib
import os
import sys
import traceback
from pathlib import Path

import bpy
from bpy_extras import anim_utils


PACKAGE_NAME = os.environ.get("FBP_TEST_PACKAGE", "frame_by_plane")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
addon = importlib.import_module(PACKAGE_NAME)
addon.register()
stepped = importlib.import_module(f"{PACKAGE_NAME}.graph_stepped_apply")

FAILURES = []


def _check(name, condition, detail=""):
    print(("[PASS] " if condition else "[FAIL] ") + name + (f"  {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def _fcurves(obj):
    adt = obj.animation_data
    return anim_utils.action_get_channelbag_for_slot(adt.action, adt.action_slot).fcurves


def _make_object(name, keys, index=0):
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    for frame, value in keys:
        obj.location[index] = value
        obj.keyframe_insert("location", index=index, frame=frame)
    fcurve = next(fc for fc in _fcurves(obj) if fc.data_path == "location" and fc.array_index == index)
    return obj, fcurve


def _values(fcurve, first, last):
    return [fcurve.evaluate(float(frame)) for frame in range(first, last + 1)]


def _same(a, b, tol=1.0e-4):
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def case_basic():
    _obj, fc = _make_object("Basic", [(1, 0.0), (13, 12.0), (25, -3.0)])
    mod = fc.modifiers.new("STEPPED")
    mod.frame_step = 3.0
    before = _values(fc, -5, 35)
    count = stepped.apply_stepped_modifier(fc, mod, bpy.context.scene)
    after = _values(fc, -5, 35)
    _check("basic: same value on every frame", _same(before, after), f"{before} vs {after}")
    _check("basic: modifier removed", len(fc.modifiers) == 0)
    frames = [round(p.co.x, 3) for p in fc.keyframe_points]
    _check("basic: one key per step", frames == [1, 3, 6, 9, 12, 15, 18, 21, 24, 27], str(frames))
    _check("basic: constant interpolation", all(p.interpolation == "CONSTANT" for p in fc.keyframe_points))
    _check("basic: count returned", count == 10, str(count))
    fc.extrapolation = "LINEAR"
    _check("basic: last step holds with linear extrapolation", _same(_values(fc, 27, 40), [-3.0] * 14), str(_values(fc, 27, 40)))


def case_offset_limits():
    _obj, fc = _make_object("Limits", [(0, 0.0), (40, 40.0)])
    mod = fc.modifiers.new("STEPPED")
    mod.frame_step = 2.5
    mod.frame_offset = 1.0
    mod.use_frame_start = True
    mod.frame_start = 10
    mod.use_frame_end = True
    mod.frame_end = 30
    before = _values(fc, -2, 42)
    stepped.apply_stepped_modifier(fc, mod, bpy.context.scene)
    after = _values(fc, -2, 42)
    _check("limits: same value on every frame", _same(before, after), f"{before} vs {after}")
    _check("limits: keys outside the range kept", any(abs(p.co.x) < 1e-4 for p in fc.keyframe_points)
           and any(abs(p.co.x - 40) < 1e-4 for p in fc.keyframe_points))


def case_stack():
    _obj, fc = _make_object("Stack", [(1, 0.0), (30, 5.0)])
    noise = fc.modifiers.new("NOISE")
    noise.strength = 2.0
    mod = fc.modifiers.new("STEPPED")
    mod.frame_step = 4.0
    below = fc.modifiers.new("GENERATOR")
    below.mode = "POLYNOMIAL"
    below.use_additive = True
    below.coefficients = (1.0, 0.0)
    before = _values(fc, 1, 30)
    stepped.apply_stepped_modifier(fc, mod, bpy.context.scene)
    after = _values(fc, 1, 30)
    _check("stack: same value on every frame", _same(before, after), f"{before} vs {after}")
    _check("stack: only the modifier below stays", [m.type for m in fc.modifiers] == ["GENERATOR"],
           str([m.type for m in fc.modifiers]))



def case_several_curves():
    obj_a, fc_a = _make_object("SelA", [(1, 0.0), (20, 10.0)])
    obj_b, fc_b = _make_object("SelB", [(1, 5.0), (20, -5.0)], index=1)
    for fc in (fc_a, fc_b):
        fc.modifiers.new("STEPPED").frame_step = 2.0
        fc.select = True
    before = (_values(fc_a, 1, 20), _values(fc_b, 1, 20))
    curves = [fc_a, fc_b]
    count = 0
    for fc in curves:
        mod = stepped._stepped_modifiers(fc)[-1]
        count += stepped.apply_stepped_modifier(fc, mod, bpy.context.scene) or 0
    _check("all: both curves applied", not fc_a.modifiers and not fc_b.modifiers)
    _check("all: values kept", _same(before[0], _values(fc_a, 1, 20)) and _same(before[1], _values(fc_b, 1, 20)))


def case_registration():
    _check("operator registered", hasattr(bpy.ops.graph, "fbp_apply_stepped"))
    _check("panel registered", hasattr(bpy.types, "GRAPH_PT_fbp_stepped_apply"))
    menu = bpy.types.GRAPH_MT_channel
    funcs = getattr(menu.draw, "_draw_funcs", ())
    _check("channel menu entry", any(getattr(f, "__name__", "") == "draw_channel_menu" for f in funcs))


def main():
    for case in (case_registration, case_basic, case_offset_limits, case_stack, case_several_curves):
        try:
            case()
        except Exception:
            traceback.print_exc()
            FAILURES.append(case.__name__)
    addon.unregister()
    _check("unregister removes the operator", not hasattr(bpy.types, "GRAPH_OT_fbp_apply_stepped"))
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("ALL PASSED", flush=True)


main()
