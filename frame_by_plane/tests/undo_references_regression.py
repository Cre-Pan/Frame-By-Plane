"""Commands must leave nothing for later that Undo would keep half done.

Blender keeps a datablock whose saved bytes did not change between two Undo
steps. A helper recreated at the same address, or a modifier added after the
step was saved, then points to freed memory and Blender crashes.
"""

import importlib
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


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def ensure_registered(module_name, *class_names):
    for class_name in class_names:
        cls = getattr(module(module_name), class_name)
        if not getattr(cls, "is_registered", False):
            bpy.utils.register_class(cls)


def add_layer(work):
    path = work / "undo.png"
    image = bpy.data.images.new("undo", 8, 8, alpha=True)
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    result = bpy.ops.fbp.import_sequence(
        "EXEC_DEFAULT", synchronous=True, filepath=str(path),
        directory=str(work), files=[{"name": path.name}], media_filter="IMAGES",
    )
    assert result == {"FINISHED"}, result


def layer():
    return next(obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False))


def select_layer():
    rig = layer()
    for obj in bpy.context.scene.objects:
        obj.select_set(obj == rig)
    bpy.context.view_layer.objects.active = rig
    return rig


def rows():
    return [
        (item.name, getattr(getattr(item, "node_group", None), "name", ""))
        for item in layer().fbp_plane_target.modifiers
    ]


def run(name, **arguments):
    select_layer()
    return getattr(bpy.ops.fbp, name)("EXEC_DEFAULT", True, **arguments)


def check_rows_settle_inside_the_step():
    geometry = module("geometry_nodes")

    def assert_settled(label):
        before = rows()
        geometry.fbp_sync_effect_items(layer(), [layer()])
        assert rows() == before, (label, before, rows())

    start = rows()
    bpy.ops.ed.undo_push(message="Before motion")
    assert run("motion_add") == {"FINISHED"}
    assert any("Motion" in name for name, _group in rows()), rows()
    assert_settled("motion_add")
    bpy.ops.ed.undo()
    bpy.context.view_layer.update()
    assert rows() == start, rows()
    bpy.ops.ed.redo()
    bpy.context.view_layer.update()
    assert all(group for _name, group in rows()), rows()

    geometry.fbp_add_effect(layer(), "GAUSSIAN_BLUR", select_object_mask_helper=False)
    geometry.fbp_sync_effect_items(layer(), [layer()])
    bpy.ops.ed.undo_push(message="Blur")
    for name, arguments in (
        ("toggle_layer_holdout", {"rig_name": layer().name}),
        ("toggle_layer_holdout", {"rig_name": layer().name}),
        ("remove_effect", {"effect_id": "GAUSSIAN_BLUR"}),
        ("clear_effect_stack", {}),
    ):
        assert run(name, **arguments) == {"FINISHED"}, name
        assert_settled(name)
    assert rows() == [], rows()


def check_cancelled_lattice_command():
    """A command stopped by a warning leaves the layer as it found it."""
    objects = set(bpy.data.objects.keys())
    lattices = len(bpy.data.lattices)
    assert run("edit_lattice_pose", rig_name=layer().name) == {"CANCELLED"}
    assert set(bpy.data.objects.keys()) == objects
    assert len(bpy.data.lattices) == lattices
    assert layer().fbp_lattice_object is None and rows() == []


def check_recreated_helpers():
    """Rebuilding crashed at the first Undo, poses after some hundred."""
    name = layer().name
    module("geometry_nodes").fbp_add_effect(layer(), "LATTICE", select_object_mask_helper=False)
    bpy.ops.ed.undo_push(message="Lattice")
    for step in range(40):
        assert run("rebuild_lattice_helper", rig_name=name) == {"FINISHED"}
        helper = layer().fbp_lattice_object
        assert layer()["fbp_reference_uid"] == helper.session_uid
        assert run("add_lattice_pose", rig_name=name, preset="SWAY") == {"FINISHED"}
        data = layer().fbp_lattice_object.data
        assert data["fbp_reference_uid"] == data.shape_keys.session_uid
        for action in ("undo", "undo", "redo") if step % 2 else ("undo",):
            getattr(bpy.ops.ed, action)()
            bpy.context.view_layer.update()
            helper = layer().fbp_lattice_object
            assert helper is not None and helper.name in bpy.data.objects, step


def main():
    if not INSTALLED_PACKAGE:
        addon.register()
    ensure_registered("operator_import", "FBP_OT_ImportSequence")
    ensure_registered("operator_procedural", "FBP_OT_ToggleLayerHoldout")
    ensure_registered("motion_runtime", "FBP_OT_MotionAdd")
    ensure_registered("effect_operators", "FBP_OT_RemoveEffect", "FBP_OT_ClearEffectStack")
    ensure_registered(
        "effect_lattice_operators", "FBP_OT_EditLatticePose",
        "FBP_OT_AddLatticePose", "FBP_OT_RebuildLatticeHelper",
    )
    bpy.context.preferences.edit.use_global_undo = True
    with tempfile.TemporaryDirectory() as folder:
        add_layer(Path(folder))
        check_rows_settle_inside_the_step()
        check_cancelled_lattice_command()
        check_recreated_helpers()
    print("Undo references regression passed", flush=True)


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
