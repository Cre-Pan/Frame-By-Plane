"""Duplicated layers keep their own animation.

* Duplicate (Layer List, Shift+D, Duplicate Group) gives the copy its own
  Action: moving or keying the copy leaves the original where it is. It used
  to share the original's Action, so both moved together.
* The copy is not pinned in the Graph Editor even when the original is: the
  pin stayed on the copy after unpinning the original and its curves never
  went away.
* Split to New Layer gives the new layer its own Action too.
* Files saved with layers that share an Action are repaired on load: the
  original keeps it, every copy gets its own and loses the inherited pin.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/duplicate_own_animation_regression.py
"""

import importlib
import math
import os
import sys
import tempfile
import traceback
from pathlib import Path

import bpy


INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
addon = importlib.import_module(PACKAGE_NAME)
if not INSTALLED_PACKAGE:
    addon.register()


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def rigs(scene):
    return [obj for obj in scene.objects if bool(getattr(obj, "is_fbp_control", False))]


def key_location(rig, frame, x):
    rig.location.x = x
    rig.keyframe_insert("location", index=0, frame=frame)


def x_at(rig, frame):
    bpy.context.scene.frame_set(frame)
    return rig.matrix_world.translation.x


try:
    groups = module("plane_groups")
    controller_module = module("group_controller")
    operator_import = module("operator_import")
    operator_layers = module("operator_layers")
    operator_sequence = module("operator_sequence")
    layer_animation = module("layer_animation")
    duplicate_group = getattr(controller_module, "FBP_OT_DuplicateLayerCollection", None)
    for operator_class in (
        operator_import.FBP_OT_ImportSequence,
        operator_import.FBP_OT_GenerateMultiplane,
        operator_layers.FBP_OT_CreateLayerCollection,
        operator_sequence.FBP_OT_DuplicateSelectedLayers,
        *((duplicate_group,) if duplicate_group else ()),
    ):
        if not getattr(operator_class, "is_registered", False):
            bpy.utils.register_class(operator_class)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_dup_anim_"))
    names = []
    for index in range(1, 3):
        image = bpy.data.images.new(f"FBP Dup {index}", width=16, height=9, alpha=True)
        try:
            image.generated_color = (0.3 * index, 0.4, 0.6, 1.0)
            image.filepath_raw = str(workdir / f"layer_{index}.png")
            image.file_format = 'PNG'
            image.save()
        finally:
            bpy.data.images.remove(image)
        names.append(f"layer_{index}.png")

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    camera = bpy.data.objects.new("Dup Camera", bpy.data.cameras.new("Dup Camera"))
    camera.location = (0.0, -12.0, 0.0)
    camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    scene.collection.objects.link(camera)
    scene.camera = camera
    bpy.context.view_layer.update()

    rows = [(f"L{index}", "", str(workdir), [name], False) for index, name in enumerate(names)]
    assert operator_import._fbp_prepare_pending_rows(bpy.context, str(workdir), rows) == 2
    assert 'FINISHED' in bpy.ops.fbp.generate_multiplane('EXEC_DEFAULT', camera_mode='KEEP')
    layers = sorted(rigs(scene), key=lambda obj: obj.fbp_depth_order)
    assert len(layers) == 2, [obj.name for obj in layers]
    original = layers[0]
    key_location(original, 1, 0.0)
    key_location(original, 20, 4.0)
    original.animation_data.use_pin = True
    action = original.animation_data.action

    # 1. Duplicate: own Action, not pinned, keys copied.
    assert bpy.ops.fbp.duplicate_selected_layers(
        'EXEC_DEFAULT', rig_name=original.name
    ) == {'FINISHED'}
    duplicate = bpy.data.objects[f"{original.name}_Copy"]
    assert duplicate.animation_data.action is not None
    assert duplicate.animation_data.action != action, "the copy shares the original's Action"
    assert duplicate.animation_data.action_slot is not None, "the copy's Action has no slot"
    assert original.animation_data.action == action
    assert original.animation_data.use_pin, "the original lost its pin"
    assert not duplicate.animation_data.use_pin, "the copy is pinned in the Graph Editor"
    assert abs(x_at(duplicate, 20) - 4.0) < 1.0e-4, x_at(duplicate, 20)

    # Moving (keying) the copy leaves the original where it was.
    key_location(duplicate, 20, 9.0)
    assert abs(x_at(duplicate, 20) - 9.0) < 1.0e-4
    assert abs(x_at(original, 20) - 4.0) < 1.0e-4, "moving the copy moved the original"

    # 2. Duplicate Group (where available): every copied layer has its own Action.
    bpy.ops.object.select_all(action='DESELECT')
    original.select_set(True)
    bpy.context.view_layer.objects.active = original
    assert bpy.ops.fbp.create_layer_collection('EXEC_DEFAULT', mode='PLANES') == {'FINISHED'}
    group = groups.group_chain(original, scene)[-1]
    group_copies = []
    if duplicate_group is not None:
        assert bpy.ops.fbp.duplicate_layer_collection(
            'EXEC_DEFAULT', collection_name=group.name
        ) == {'FINISHED'}
        copy = next(c for c in bpy.data.collections if c.name.startswith(group.name + "."))
        group_copies = groups.group_rigs(copy, scene)
        assert group_copies, "no layer in the copied group"
    for rig in group_copies:
        animation = rig.animation_data
        if animation is None or animation.action is None:
            continue
        assert animation.action != action, (rig.name, "shares the original's Action")
        assert not animation.use_pin, (rig.name, "is pinned")

    # 3. Files that already share an Action are repaired on load.
    shared = layers[1]
    shared.animation_data_create()
    shared.animation_data.action = action
    shared.animation_data.action_slot = action.slots[0]
    shared.animation_data.use_pin = True
    assert action.users >= 2
    repaired = layer_animation.split_shared_layer_actions()
    assert repaired >= 1, repaired
    assert original.animation_data.action == action, "the original lost its Action"
    assert original.animation_data.use_pin
    assert shared.animation_data.action not in (None, action)
    assert shared.animation_data.action_slot is not None
    assert not shared.animation_data.use_pin
    assert layer_animation.split_shared_layer_actions() == 0, "the repair is not idempotent"
    key_location(shared, 20, -3.0)
    assert abs(x_at(original, 20) - 4.0) < 1.0e-4

    print("FBP duplicate own animation regression: PASS")
except Exception:
    traceback.print_exc()
    print("FBP duplicate own animation regression: FAIL")
    sys.exit(1)
