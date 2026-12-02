"""Mask Stack operations: changing Add, Subtract or Intersect edits in place.

Those three are one Math node each, so a change only edits that node. The
result must equal a full rebuild of the mask stage, node for node, and any
change to or from Difference (two nodes) still rebuilds.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \\
        --python frame_by_plane/tests/mask_stack_operation_regression.py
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


def stack_signature(geo, rig):
    result = []
    for material in geo._fbp_plane_materials(rig):
        for node in material.node_tree.nodes:
            if "fbp_mask_stack_operation" not in node:
                continue
            inputs = tuple(
                link.from_node.name for socket in node.inputs for link in socket.links
            )
            outputs = tuple(sorted(
                link.to_node.name for socket in node.outputs for link in socket.links
            ))
            result.append((
                node.name, node.label, node.get("fbp_mask_stack_effect"),
                node.operation, bool(node.use_clamp),
                node["fbp_mask_stack_operation"], inputs, outputs,
            ))
    return sorted(result)


if not INSTALLED_PACKAGE:
    addon.register()
temporary = []
try:
    operator_import = importlib.import_module(f"{PACKAGE_NAME}.operator_import")
    geo = importlib.import_module(f"{PACKAGE_NAME}.geometry_nodes")
    routing = importlib.import_module(f"{PACKAGE_NAME}.effect_shader_routing")
    if getattr(bpy.types, operator_import.FBP_OT_ImportSequence.__name__, None) is None:
        bpy.utils.register_class(operator_import.FBP_OT_ImportSequence)
        temporary.append(operator_import.FBP_OT_ImportSequence)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_mask_stack_"))
    image = bpy.data.images.new("FBP Mask Stack Fixture", width=16, height=16, alpha=True)
    image.filepath_raw = str(workdir / "plate.png")
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)
    assert bpy.ops.fbp.import_sequence(
        'EXEC_DEFAULT', synchronous=True, filepath=str(workdir / "plate.png"),
        directory=str(workdir), media_filter='IMAGES',
    ) == {'FINISHED'}
    rig = [obj for obj in bpy.context.scene.objects if obj.is_fbp_control][0]
    for effect_id in ("SQUARE_MASK", "CIRCLE_MASK", "GRADIENT_MASK", "NOISE_MASK"):
        assert geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False), effect_id

    calls = []
    original_rebuild = geo._fbp_rebuild_shader_stage

    def counting_rebuild(material, stage, *args, **kwargs):
        calls.append(stage)
        return original_rebuild(material, stage, *args, **kwargs)

    steps = (
        ("CIRCLE_MASK", "ADD", False),
        ("CIRCLE_MASK", "SUBTRACT", False),
        ("GRADIENT_MASK", "SUBTRACT", False),
        ("CIRCLE_MASK", "INTERSECT", False),
        ("NOISE_MASK", "DIFFERENCE", True),
        ("NOISE_MASK", "ADD", True),
        ("SQUARE_MASK", "SUBTRACT", False),
    )
    for effect_id, operation, rebuilds in steps:
        calls.clear()
        geo._fbp_rebuild_shader_stage = counting_rebuild
        try:
            assert geo.fbp_set_mask_stack_operation(rig, effect_id, operation)
        finally:
            geo._fbp_rebuild_shader_stage = original_rebuild
        assert bool(calls) == rebuilds, (effect_id, operation, calls)
        assert geo.fbp_mask_stack_operation(rig, effect_id) == operation
        in_place = stack_signature(geo, rig)
        for material in geo._fbp_plane_materials(rig):
            original_rebuild(material, "MASK")
        assert in_place == stack_signature(geo, rig), (effect_id, operation)

    # Stacks built before the combine nodes were tagged fall back to a rebuild.
    for material in geo._fbp_plane_materials(rig):
        for node in material.node_tree.nodes:
            if "fbp_mask_stack_effect" in node:
                del node["fbp_mask_stack_effect"]
    assert not routing._fbp_set_mask_stack_operation_in_place(
        geo._fbp_plane_materials(rig), "CIRCLE_MASK", "INTERSECT", "ADD"
    )
    assert geo.fbp_set_mask_stack_operation(rig, "CIRCLE_MASK", "ADD")
    assert any(
        node.get("fbp_mask_stack_effect") == "CIRCLE_MASK"
        for material in geo._fbp_plane_materials(rig)
        for node in material.node_tree.nodes
    )
    print("FBPTEST mask_stack_operation: PASS")
except Exception:
    traceback.print_exc()
    raise
finally:
    for operator_class in reversed(temporary):
        try:
            bpy.utils.unregister_class(operator_class)
        except RuntimeError:
            pass
    if not INSTALLED_PACKAGE:
        try:
            addon.unregister()
        except Exception:
            traceback.print_exc()
