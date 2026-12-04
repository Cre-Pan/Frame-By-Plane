"""Rigs of nested plane groups after Origin to 3D Cursor.

* A layer whose origin was moved onto the camera (or anywhere off the plane)
  shows its transform box on its plane, not at the origin's depth: inside an
  entered group and inside a nested group alike.
* A group with groups nested in it draws its box a little larger, so the
  inner box sits inside it instead of on its lines.
* The group rig takes the color of the group's Layer List icon: the color
  picked for the group, otherwise the color its layers share.
* The GROUP badge names the entered group with its parents.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/nested_group_rig_regression.py
"""

import importlib
import math
import os
import sys
import tempfile
import traceback
from pathlib import Path

import bpy
from mathutils import Vector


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


def make_group(groups, layers):
    bpy.ops.object.select_all(action='DESELECT')
    for rig in layers:
        rig.select_set(True)
    bpy.context.view_layer.objects.active = layers[0]
    assert bpy.ops.fbp.create_layer_collection('EXEC_DEFAULT', mode='PLANES') == {'FINISHED'}
    return groups.group_chain(layers[0], bpy.context.scene)[-1]


def origin_to(layers, point):
    scene = bpy.context.scene
    scene.cursor.location = point
    bpy.ops.object.select_all(action='DESELECT')
    for rig in layers:
        rig.select_set(True)
    bpy.context.view_layer.objects.active = layers[0]
    assert bpy.ops.fbp.layer_origin_set(type='CURSOR') == {'FINISHED'}


def front_size(groups, group):
    bpy.context.view_layer.update()
    outlines = groups.group_outlines(group, bpy.context, bpy.context.evaluated_depsgraph_get())
    assert outlines is not None, group.name
    return outlines


try:
    groups = module("plane_groups")
    controller_module = module("group_controller")
    layer_cage = module("layer_cage")
    layer_origin = module("layer_origin")
    operator_import = module("operator_import")
    operator_layers = module("operator_layers")
    for operator_class in (
        operator_import.FBP_OT_ImportSequence,
        operator_import.FBP_OT_GenerateMultiplane,
        operator_layers.FBP_OT_CreateLayerCollection,
        layer_origin.FBP_OT_LayerOriginSet,
        controller_module.FBP_OT_AddGroupController,
        controller_module.FBP_OT_SetCollectionColor,
    ):
        if not getattr(operator_class, "is_registered", False):
            bpy.utils.register_class(operator_class)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_nested_rig_"))
    names = []
    for index in range(5):
        image = bpy.data.images.new(f"FBP Nested {index}", width=16, height=9, alpha=True)
        try:
            image.generated_color = (0.2 * index, 0.4, 0.6, 1.0)
            image.filepath_raw = str(workdir / f"layer_{index}.png")
            image.file_format = 'PNG'
            image.save()
        finally:
            bpy.data.images.remove(image)
        names.append(f"layer_{index}.png")

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    camera = bpy.data.objects.new("Nested Camera", bpy.data.cameras.new("Nested Camera"))
    camera.location = (0.0, -12.0, 0.0)
    camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    scene.collection.objects.link(camera)
    scene.camera = camera
    bpy.context.view_layer.update()

    rows = [(f"L{index}", "", str(workdir), [name], False) for index, name in enumerate(names)]
    assert operator_import._fbp_prepare_pending_rows(bpy.context, str(workdir), rows) == 5
    assert 'FINISHED' in bpy.ops.fbp.generate_multiplane('EXEC_DEFAULT', camera_mode='KEEP')
    layers = sorted(rigs(scene), key=lambda obj: obj.fbp_depth_order)
    assert len(layers) == 5, [obj.name for obj in layers]

    inner = make_group(groups, layers[3:])
    outer = make_group(groups, layers[:3])
    operator_layers._fbp_canonical_collection_parent(scene, inner).children.unlink(inner)
    outer.children.link(inner)
    assert groups.group_chain(layers[3], scene) == [outer, inner]

    # 1. Origin on the camera (outer group) and off to the side (inner group):
    #    every transform box stays on its plane.
    centers = {rig.name: layer_origin.layer_geometry_center(rig).copy() for rig in layers}
    origin_to(layers[:3], camera.location)
    origin_to(layers[3:], (4.0, 0.0, 3.0))
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for rig in layers:
        center, _size = layer_cage.layer_cage_rect(rig, depsgraph)
        world = rig.matrix_world @ center
        assert (world - centers[rig.name]).length < 1.0e-3, (rig.name, world, centers[rig.name])
        box_center, _box_size, _outline, _alpha = layer_cage.box_shape(rig, center, _size)
        assert abs(box_center.z - center.z) < 1.0e-6, rig.name

    # 2. Controllers go on the planes, the outer one too.
    assert bpy.ops.fbp.add_group_controller('EXEC_DEFAULT', group_name=inner.name) == {'FINISHED'}
    assert bpy.ops.fbp.add_group_controller('EXEC_DEFAULT', group_name=outer.name) == {'FINISHED'}
    outer_controller = controller_module.group_controller(outer)
    assert (outer_controller.matrix_world.translation - camera.location).length > 5.0, "controller on the camera"
    for rig in layers:
        center, _size = layer_cage.layer_cage_rect(rig, bpy.context.evaluated_depsgraph_get())
        assert (rig.matrix_world @ center - centers[rig.name]).length < 1.0e-3, rig.name

    # 3. Nested boxes: the outer box is larger than the inner one at the
    #    same plane, and both stay centered on their planes.
    assert groups.nested_group_levels(outer) == 1
    assert groups.nested_group_levels(inner) == 0
    outer_outlines = front_size(groups, outer)
    inner_outlines = front_size(groups, inner)
    plane_of_inner_front = next(
        corners for corners in outer_outlines
        if abs(sum(corners, Vector()).y / 4.0 - sum(inner_outlines[0], Vector()).y / 4.0) < 1.0e-4
    )
    outer_width = (plane_of_inner_front[1] - plane_of_inner_front[0]).length
    inner_width = (inner_outlines[0][1] - inner_outlines[0][0]).length
    assert outer_width > inner_width * 1.02, (outer_width, inner_width)
    assert (sum(plane_of_inner_front, Vector()) / 4.0 - sum(inner_outlines[0], Vector()) / 4.0).length < 1.0e-4

    # 4. The rig color follows the group's icon color.
    assert bpy.ops.fbp.set_collection_color(
        'EXEC_DEFAULT', collection_name=inner.name, color_tag='COLOR_06'
    ) == {'FINISHED'}
    assert groups.group_color_tag(inner) == 'COLOR_06'
    theme = bpy.context.preferences.themes[0]
    expected = tuple(theme.collection_color[5].color)[:3]
    got = groups._group_color(bpy.context, inner)
    assert all(abs(a - b) < 1.0e-6 for a, b in zip(got, expected)), (got, expected)

    # 5. The badge path of the entered inner group.
    assert groups.group_chain_of_collection(inner, scene) == [outer, inner]
    assert groups.group_chain_of_collection(outer, scene) == [outer]

    print("FBP nested group rig regression: PASS")
except Exception:
    traceback.print_exc()
    print("FBP nested group rig regression: FAIL")
    sys.exit(1)
