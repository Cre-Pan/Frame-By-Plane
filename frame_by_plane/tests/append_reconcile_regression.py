"""Layers appended from another .blend work like layers made in the file.

* A Clipping Mask appended with its layer brings the source file's camera
  along (Blender appends driver targets). Its drivers must follow the active
  camera of the receiving Scene, both right after Append and when a file
  saved in that state is opened again.
* Appending the same layer twice gives the copy its own stable layer ID; its
  plane and helpers follow the new ID.
* A Scene that never created a layer gets the project contract when it
  receives current layers, so the Project Doctor shows no false error. Data
  without ownership tags (older than 7.1) keeps the warning.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/append_reconcile_regression.py
"""

import importlib
import os
import sys
import tempfile
import time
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


def flush_safe_tasks(rounds=80):
    safe_tasks = module("safe_tasks")
    dispatcher = safe_tasks.scheduled_dispatcher_callback()
    for _index in range(rounds):
        delay = dispatcher()
        if not safe_tasks.scheduled_task_count():
            return
        time.sleep(min(float(delay or 0.02), 0.2))


def register_operators():
    operator_import = module("operator_import")
    operator_layers = module("operator_layers")
    for operator_class in (
        operator_import.FBP_OT_ImportSequence,
        operator_layers.FBP_OT_ToggleClippingMask,
    ):
        if not getattr(operator_class, "is_registered", False):
            bpy.utils.register_class(operator_class)


def clipping_camera_targets():
    material = next(
        (m for m in bpy.data.materials if m.name.startswith("FBP_NativeSeq_top")), None
    )
    assert material is not None, [m.name for m in bpy.data.materials]
    animation = material.node_tree.animation_data
    assert animation is not None and animation.drivers, "the Clipping Mask has no drivers"
    targets = set()
    for curve in animation.drivers:
        for variable in curve.driver.variables:
            if variable.name.startswith("fbp_clip_matrix_driver"):
                targets.add(variable.targets[0].id)
    return targets


def scene_rigs(scene):
    return [obj for obj in scene.objects if bool(getattr(obj, "is_fbp_control", False))]


def append_object(source, name):
    result = bpy.ops.wm.append(
        directory=f"{source}/Object/", filename=name, files=[{"name": name}]
    )
    assert result == {'FINISHED'}, result


def new_target(path):
    reset_to_factory_file()
    if not addon_enabled():
        addon.register()
    register_operators()
    bpy.data.objects.remove(bpy.data.objects["Cube"], do_unlink=True)
    bpy.data.objects["Camera"].location.x += 3.0
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


def reset_to_factory_file():
    """Start from the factory startup file, keeping the add-on enabled.

    read_factory_settings also resets the Preferences, which drops the
    extension repository of an installed package (bl_ext.fbp_audit): the
    add-on could then not be registered again. read_homefile with the
    factory startup file gives the same scene and keeps the Preferences.
    """
    bpy.ops.wm.read_homefile(use_empty=False, use_factory_startup=True)


def addon_enabled():
    return hasattr(bpy.types.Object, "is_fbp_control")


try:
    register_operators()
    scene_sync = module("scene_sync")
    project_schema = module("project_schema")
    identifiers = module("identifiers")
    handlers = module("handlers")
    effect_masks = module("effect_masks")
    effect_clipping = module("effect_clipping")

    workdir = Path(tempfile.mkdtemp(prefix="fbp_append_"))
    source = workdir / "source.blend"

    # Source file: a layer clipped to the layer below.
    reset_to_factory_file()
    if not addon_enabled():
        addon.register()
    register_operators()
    bpy.data.objects.remove(bpy.data.objects["Cube"], do_unlink=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    for folder, color in (("base", (1.0, 0.0, 0.0, 1.0)), ("top", (0.0, 0.0, 1.0, 0.5))):
        (workdir / folder).mkdir()
        names = []
        for index in range(1, 3):
            image = bpy.data.images.new(f"{folder}{index}", width=8, height=8, alpha=True)
            try:
                image.generated_color = color
                image.filepath_raw = str(workdir / folder / f"{folder}_{index:04d}.png")
                image.file_format = 'PNG'
                image.save()
            finally:
                bpy.data.images.remove(image)
            names.append(f"{folder}_{index:04d}.png")
        assert bpy.ops.fbp.import_sequence(
            'EXEC_DEFAULT',
            synchronous=True,
            filepath=str(workdir / folder / names[0]),
            directory=str(workdir / folder),
            files=[{"name": name} for name in names],
            media_filter='IMAGES',
        ) == {'FINISHED'}
    top = bpy.data.objects["top"]
    assert bpy.ops.fbp.toggle_clipping_mask(rig_name=top.name) == {'FINISHED'}
    flush_safe_tasks()
    assert clipping_camera_targets() == {bpy.context.scene.camera}
    top_plane_name = top.fbp_plane_target.name
    bpy.ops.wm.save_mainfile()

    # 1. Append right after: the Clipping Mask follows the receiving camera.
    new_target(workdir / "target.blend")
    scene = bpy.context.scene
    assert project_schema.project_schema_status(scene)["source_schema"] == 0
    append_object(source, top_plane_name)
    copied_camera = bpy.data.objects.get("Camera.001")
    assert copied_camera is not None, "Append did not bring the source camera"
    assert clipping_camera_targets() == {copied_camera}, "precondition: stale camera"
    assert effect_clipping.fbp_clipping_drivers_follow_other_camera(scene)
    # The depsgraph observer runs these two steps after a topology change.
    scene_sync.fbp_reconcile_scene_layers(scene)
    effect_masks.fbp_sync_clipping_masks(bpy.context)
    flush_safe_tasks()
    assert clipping_camera_targets() == {scene.camera}, clipping_camera_targets()
    assert not effect_clipping.fbp_clipping_drivers_follow_other_camera(scene)
    status = project_schema.project_schema_status(scene)
    assert status["current"] and not status["missing_baseline"], status

    # 2. The same layer appended again gets its own ID; helpers follow it.
    append_object(source, top_plane_name)
    rigs = scene_rigs(scene)
    ids = [identifiers.stable_id(rig, "LAYER") for rig in rigs]
    assert len(set(ids)) < len(ids), "precondition: copied IDs"
    assert scene_sync.fbp_reconcile_scene_layers(scene)
    ids = [identifiers.stable_id(rig, "LAYER") for rig in rigs]
    assert len(set(ids)) == len(ids), ids
    for rig in rigs:
        plane = rig.fbp_plane_target
        assert identifiers.stable_id(plane, "LAYER") == identifiers.stable_id(rig, "LAYER")
        assert plane.get("fbp_owner_id") == identifiers.stable_id(rig, "LAYER"), rig.name
    assert not scene_sync.fbp_reconcile_scene_layers(scene), "the repair is not idempotent"

    # 3. A file saved in the stale state is repaired when it is opened.
    stale = workdir / "stale.blend"
    new_target(stale)
    append_object(source, top_plane_name)
    append_object(source, top_plane_name)
    bpy.ops.wm.save_mainfile()
    bpy.ops.wm.open_mainfile(filepath=str(stale))
    scene = bpy.context.scene
    handlers.fbp_deferred_load_post_rebuild()
    flush_safe_tasks()
    rigs = scene_rigs(scene)
    ids = [identifiers.stable_id(rig, "LAYER") for rig in rigs]
    assert len(ids) == 4 and len(set(ids)) == 4, ids
    assert clipping_camera_targets() == {scene.camera}, clipping_camera_targets()
    assert project_schema.project_schema_status(scene)["current"]

    # 4. Untagged layers (older than 7.1) do not get the contract.
    reset_to_factory_file()
    if not addon_enabled():
        addon.register()
    scene = bpy.context.scene
    legacy = bpy.data.objects.new("Legacy Rig", None)
    scene.collection.objects.link(legacy)
    legacy.is_fbp_control = True
    assert not project_schema.adopt_current_layer_data(scene, (legacy,))
    assert project_schema.project_schema_status(scene)["missing_baseline"]

    print("FBP append reconcile regression: PASS")
except Exception:
    traceback.print_exc()
    print("FBP append reconcile regression: FAIL")
    sys.exit(1)
