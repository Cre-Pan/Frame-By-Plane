"""Insert Frames, Remove Frames and Retime Range (no window needed).

    blender -b --factory-startup --python-exit-code 1 \
        --python better_timeline/tests/time_tools_regression.py

Needs Better Timeline installed as an extension (see background_regression.py)
or BTL_TEST_PACKAGE naming the module.
"""

import importlib
import os
import sys
import traceback

import addon_utils
import bpy

PACKAGE = os.environ.get("BTL_TEST_PACKAGE", "bl_ext.user_default.better_timeline")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
assert PACKAGE in bpy.context.preferences.addons, "Better Timeline is not installed"
tools = importlib.import_module(f"{PACKAGE}.time_tools")

FAILURES = []


def _check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def _fresh_scene():
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end, scene.frame_current = 1, 40, 10
    return scene


def _keyed_object(scene, name, frames):
    obj = bpy.data.objects.new(name, None)
    scene.collection.objects.link(obj)
    for frame in frames:
        obj.location.x = float(frame)
        obj.keyframe_insert("location", index=0, frame=frame)
    return obj


def _key_frames(obj):
    fcurve = next(iter(tools.action_fcurves(obj.animation_data.action)))
    return [round(p.co.x, 3) for p in fcurve.keyframe_points]


def _key_values(obj):
    fcurve = next(iter(tools.action_fcurves(obj.animation_data.action)))
    return [round(p.co.y, 3) for p in fcurve.keyframe_points]


def _grease_pencil(scene, frames):
    data = bpy.data.grease_pencils.new("GP")
    obj = bpy.data.objects.new("GP", data)
    scene.collection.objects.link(obj)
    layer = data.layers.new("Lines")
    for frame in frames:
        layer.frames.new(frame)
    return obj, layer


def _gp_frames(layer):
    return sorted(frame.frame_number for frame in layer.frames)


def case_insert():
    scene = _fresh_scene()
    obj = _keyed_object(scene, "A", (1, 10, 11, 20))
    _obj_gp, layer = _grease_pencil(scene, (1, 10, 12, 30))
    scene.timeline_markers.new("m5", frame=5)
    scene.timeline_markers.new("m15", frame=15)
    result = bpy.ops.anim.btl_insert_frames(amount=3)
    _check("insert: finished", result == {"FINISHED"}, result)
    _check("insert: keys after the current frame move", _key_frames(obj) == [1, 10, 14, 23], _key_frames(obj))
    _check("insert: key values kept", _key_values(obj) == [1, 10, 11, 20], _key_values(obj))
    _check("insert: GP frames move", _gp_frames(layer) == [1, 10, 15, 33], _gp_frames(layer))
    markers = sorted(m.frame for m in scene.timeline_markers)
    _check("insert: markers move", markers == [5, 18], markers)
    _check("insert: scene longer", scene.frame_end == 43, scene.frame_end)
    bpy.ops.ed.undo_push(message="test")


def case_remove():
    scene = _fresh_scene()
    obj = _keyed_object(scene, "A", (1, 10, 11, 12, 13, 20))
    _obj_gp, layer = _grease_pencil(scene, (10, 11, 13, 14, 30))
    scene.timeline_markers.new("in", frame=12)
    scene.timeline_markers.new("after", frame=20)
    bpy.ops.anim.btl_remove_frames(amount=3)
    _check("remove: keys on removed frames deleted, the rest moves back", _key_frames(obj) == [1, 10, 17], _key_frames(obj))
    _check("remove: values follow", _key_values(obj) == [1, 10, 20], _key_values(obj))
    _check("remove: GP frames", _gp_frames(layer) == [10, 11, 27], _gp_frames(layer))
    markers = sorted((m.name, m.frame) for m in scene.timeline_markers)
    _check("remove: markers", markers == [("after", 17)], markers)
    _check("remove: scene shorter", scene.frame_end == 37, scene.frame_end)


def case_remove_keeps_held_drawing():
    """A drawing (or a stepped key) on the removed frames that is still shown after them stays."""
    scene = _fresh_scene()
    _obj_gp, layer = _grease_pencil(scene, (1, 11, 13, 31))
    for index, frame in enumerate(sorted(layer.frames, key=lambda f: f.frame_number)):
        frame.drawing.add_strokes([index + 2])
    obj = _keyed_object(scene, "A", (1, 11, 13, 31))
    for point in next(iter(tools.action_fcurves(obj.animation_data.action))).keyframe_points:
        point.interpolation = 'CONSTANT'
    bpy.ops.anim.btl_remove_frames(amount=5)
    _check("remove held: GP frames", _gp_frames(layer) == [1, 11, 26], _gp_frames(layer))
    shown = len(layer.get_frame_at(15).drawing.strokes[0].points)
    _check("remove held: the last drawing shown stays", shown == 4, shown)
    _check("remove held: stepped keys", _key_frames(obj) == [1, 11, 26], _key_frames(obj))
    _check("remove held: stepped values", _key_values(obj) == [1, 13, 31], _key_values(obj))


def case_remove_into_end():
    scene = _fresh_scene()
    scene.frame_end = 11
    bpy.ops.anim.btl_remove_frames(amount=5)
    _check("remove past the end stops at the current frame", scene.frame_end == 10, scene.frame_end)


def case_only_selected():
    scene = _fresh_scene()
    moved = _keyed_object(scene, "Moved", (5, 20))
    still = _keyed_object(scene, "Still", (5, 20))
    scene.timeline_markers.new("m", frame=20)
    moved.select_set(True)
    still.select_set(False)
    with bpy.context.temp_override(selected_objects=[moved]):
        bpy.ops.anim.btl_insert_frames(amount=2, scope='SELECTED')
    _check("selected: selected object moves", _key_frames(moved) == [5, 22], _key_frames(moved))
    _check("selected: other object stays", _key_frames(still) == [5, 20], _key_frames(still))
    _check("selected: markers stay", scene.timeline_markers["m"].frame == 20)
    _check("selected: scene range stays", scene.frame_end == 40)


def case_shared_action_once():
    scene = _fresh_scene()
    a = _keyed_object(scene, "A", (5, 20))
    b = bpy.data.objects.new("B", None)
    scene.collection.objects.link(b)
    b.animation_data_create()
    b.animation_data.action = a.animation_data.action
    b.animation_data.action_slot = a.animation_data.action_slot
    bpy.ops.anim.btl_insert_frames(amount=2)
    _check("shared action moves once", _key_frames(a) == [5, 22], _key_frames(a))


def case_material_and_shape_keys():
    scene = _fresh_scene()
    mesh = bpy.data.meshes.new("M")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    obj = bpy.data.objects.new("M", mesh)
    scene.collection.objects.link(obj)
    material = bpy.data.materials.new("Mat")
    mesh.materials.append(material)
    material.diffuse_color[0] = 0.5
    material.keyframe_insert("diffuse_color", index=0, frame=20)
    obj.shape_key_add(name="Basis")
    key = obj.shape_key_add(name="K")
    key.keyframe_insert("value", frame=20)
    bpy.ops.anim.btl_insert_frames(amount=4)
    mat_frames = [p.co.x for fc in tools.action_fcurves(material.animation_data.action) for p in fc.keyframe_points]
    key_frames = [p.co.x for fc in tools.action_fcurves(mesh.shape_keys.animation_data.action) for p in fc.keyframe_points]
    _check("material keys move", mat_frames == [24.0], mat_frames)
    _check("shape keys move", key_frames == [24.0], key_frames)


def case_retime():
    scene = _fresh_scene()
    obj = _keyed_object(scene, "A", (0, 10, 15, 20, 30))
    _obj_gp, layer = _grease_pencil(scene, (10, 12, 13, 20, 25))
    scene.timeline_markers.new("m", frame=25)
    bpy.ops.anim.btl_retime_range(frame_start=10, frame_end=20, new_length=20)
    _check("retime x2: keys", _key_frames(obj) == [0, 10, 20, 30, 40], _key_frames(obj))
    _check("retime x2: GP frames", _gp_frames(layer) == [10, 14, 16, 30, 35], _gp_frames(layer))
    _check("retime x2: markers", scene.timeline_markers["m"].frame == 35)
    _check("retime x2: scene end", scene.frame_end == 50, scene.frame_end)

    bpy.ops.anim.btl_retime_range(frame_start=10, frame_end=30, new_length=5)
    _check("retime squeeze: keys merge to whole frames", _key_frames(obj) == [0, 10, 13, 15, 25], _key_frames(obj))
    _check("retime squeeze: GP frames", _gp_frames(layer) == [10, 11, 12, 15, 20], _gp_frames(layer))

    _obj_gp2, crowded = _grease_pencil(scene, (40, 41, 42, 43))
    crowded.frames[0].keyframe_type = 'BREAKDOWN'
    bpy.ops.anim.btl_retime_range(frame_start=40, frame_end=42, new_length=1)
    _check("retime: GP frames that collide keep the later one", _gp_frames(crowded) == [40, 41, 42], _gp_frames(crowded))


def case_retime_handles():
    scene = _fresh_scene()
    obj = _keyed_object(scene, "A", (10, 20))
    fcurve = next(iter(tools.action_fcurves(obj.animation_data.action)))
    before = fcurve.keyframe_points[1].handle_left.x - fcurve.keyframe_points[1].co.x
    bpy.ops.anim.btl_retime_range(frame_start=10, frame_end=20, new_length=20)
    after = fcurve.keyframe_points[1].handle_left.x - fcurve.keyframe_points[1].co.x
    _check("retime: handles stretch with the keys", abs(after - before * 2.0) < 1.0e-3, f"{before} -> {after}")


def case_menus():
    for name in ("DOPESHEET_MT_key", "GRAPH_MT_key", "TIME_MT_view"):
        funcs = getattr(getattr(bpy.types, name).draw, "_draw_funcs", ())
        _check(f"menu: {name}", any(getattr(f, "__name__", "") == "draw_time_menu" for f in funcs))


def case_translations():
    i18n = importlib.import_module(f"{PACKAGE}._shared.i18n")
    catalog = i18n._catalog("it")
    for english in ("Insert Frames", "Remove Frames", "Retime Range", "New Length"):
        _check(f"translation: {english}", catalog.get(("*", english)) not in (None, english))


def main():
    for case in (
        case_insert,
        case_remove,
        case_remove_keeps_held_drawing,
        case_remove_into_end,
        case_only_selected,
        case_shared_action_once,
        case_material_and_shape_keys,
        case_retime,
        case_retime_handles,
        case_menus,
        case_translations,
    ):
        try:
            case()
        except Exception:
            traceback.print_exc()
            _check(case.__name__, False)
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("Better Timeline time tools regression passed", flush=True)


main()
