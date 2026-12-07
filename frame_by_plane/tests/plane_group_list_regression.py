"""Plane groups from the Layer List, and the group rig after Origin to 3D Cursor.

* A click on a group's name in the Layer List selects the group: its layers,
  or its controller when it has one. The group's Select box shows it at once
  and a click on the box selects or deselects the controller.
* The group's color icon and the right-click menu color the group (its row
  and its rig); the layers keep their own color. The right-click menu of
  the Layer List rows shows again (it was appended to a menu Blender 5 no
  longer has).
* Duplicate Group copies the group with its layers, inner groups and
  controller, next to the original, and selects the copy.
* After Set Layer Origin > Origin to 3D Cursor the group rig stays on the
  planes (it used to jump to the cursor's depth), and Add Group Controller
  puts the controller in the middle of the planes, not on the cursor.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/plane_group_list_regression.py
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


def selected():
    return {obj.name for obj in bpy.context.selected_objects}


def tree_index(scene, name):
    module("operator_common")._fbp_refresh_layer_tree(bpy.context)
    for index, row in enumerate(scene.fbp_layer_tree_rows):
        if row.row_type == 'GROUP' and row.collection_name == name:
            return index
    return -1


def group_row(scene, name):
    index = tree_index(scene, name)
    return scene.fbp_layer_tree_rows[index] if index >= 0 else None


def click_name(scene, collection):
    return bpy.ops.fbp.ui_list_name_action(
        'EXEC_DEFAULT', target_type='COLLECTION', collection_name=collection.name,
        tree_index=tree_index(scene, collection.name), list_mode='PLANES',
    )


def box(groups, group):
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    front, back = groups.group_box(group, bpy.context, depsgraph)
    return [Vector(point) for point in (*front, *back)]


try:
    groups = module("plane_groups")
    controller_module = module("group_controller")
    operator_import = module("operator_import")
    operator_layers = module("operator_layers")
    operator_sequence = module("operator_sequence")
    layer_origin = module("layer_origin")
    for operator_class in (
        operator_import.FBP_OT_ImportSequence,
        operator_import.FBP_OT_GenerateMultiplane,
        operator_layers.FBP_OT_CreateLayerCollection,
        operator_layers.FBP_OT_UIListNameAction,
        operator_layers.FBP_OT_ToggleCollectionState,
        operator_sequence.FBP_OT_DuplicateSelectedLayers,
        layer_origin.FBP_OT_LayerOriginSet,
        controller_module.FBP_OT_AddGroupController,
        controller_module.FBP_OT_SetCollectionColor,
        controller_module.FBP_OT_DuplicateLayerCollection,
    ):
        if not getattr(operator_class, "is_registered", False):
            bpy.utils.register_class(operator_class)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_group_list_"))
    names = []
    for index in range(1, 5):
        image = bpy.data.images.new(f"FBP List {index}", width=16, height=9, alpha=True)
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
    camera = bpy.data.objects.new("List Camera", bpy.data.cameras.new("List Camera"))
    camera.location = (0.0, -12.0, 0.0)
    camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    scene.collection.objects.link(camera)
    scene.camera = camera
    bpy.context.view_layer.update()

    rows = [(f"L{index}", "", str(workdir), [name], False) for index, name in enumerate(names)]
    assert operator_import._fbp_prepare_pending_rows(bpy.context, str(workdir), rows) == 4
    assert 'FINISHED' in bpy.ops.fbp.generate_multiplane('EXEC_DEFAULT', camera_mode='KEEP')
    layers = sorted(rigs(scene), key=lambda obj: obj.fbp_depth_order)
    assert len(layers) == 4, [obj.name for obj in layers]
    for collection in bpy.data.collections:
        collection.fbp_collapsed = False

    bpy.ops.object.select_all(action='DESELECT')
    for rig in layers[:3]:
        rig.select_set(True)
    bpy.context.view_layer.objects.active = layers[0]
    assert bpy.ops.fbp.create_layer_collection('EXEC_DEFAULT', mode='PLANES') == {'FINISHED'}
    group = groups.group_chain(layers[0], scene)[-1]
    members = groups.group_rigs(group, scene)
    assert set(members) == set(layers[:3]), members

    # 1. A click on the group's name selects the group, and its Select box
    #    shows it without waiting for a redraw.
    bpy.ops.object.select_all(action='DESELECT')
    assert click_name(scene, group) == {'FINISHED'}
    assert selected() == {rig.name for rig in members}, selected()
    row = group_row(scene, group.name)
    assert row is not None and row.collection_selected, "group row Select box is off"
    assert scene.fbp_layer_tree_rows_idx == tree_index(scene, group.name)

    # 2. Origin to 3D Cursor: the group rig stays on the planes.
    before = box(groups, group)
    planes_before = [rig.fbp_plane_target.matrix_world.copy() for rig in members]
    scene.cursor.location = (3.0, 5.0, 1.0)
    bpy.ops.object.select_all(action='DESELECT')
    for rig in members:
        rig.select_set(True)
    bpy.context.view_layer.objects.active = members[0]
    assert bpy.ops.fbp.layer_origin_set(type='CURSOR') == {'FINISHED'}
    for rig in members:
        assert (rig.matrix_world.translation - scene.cursor.location).length < 1.0e-4, rig.name
    after = box(groups, group)
    moved = max((a - b).length for a, b in zip(before, after))
    assert moved < 1.0e-3, ("group rig moved with the layer origin", moved, before, after)

    # 3. The controller goes in the middle of the planes, not on the cursor.
    assert bpy.ops.fbp.add_group_controller('EXEC_DEFAULT', group_name=group.name) == {'FINISHED'}
    controller = controller_module.group_controller(group)
    middle = sum((m.translation for m in planes_before), Vector()) / len(planes_before)
    position = controller.matrix_world.translation
    assert (Vector((position.x, position.z)) - Vector((middle.x, middle.z))).length < 1.0e-3, (position, middle)
    assert abs(position.y - middle.y) < 1.0e-3, (position, middle)

    # 4. With a controller, the name click and the Select box select it.
    bpy.ops.object.select_all(action='DESELECT')
    assert click_name(scene, group) == {'FINISHED'}
    assert selected() == {controller.name}, selected()
    assert bpy.context.view_layer.objects.active == controller
    assert group_row(scene, group.name).collection_selected
    assert controller_module.whole_group_selected(bpy.context) == group
    assert bpy.ops.fbp.toggle_collection_state(
        'EXEC_DEFAULT', collection_name=group.name, state='SELECT'
    ) == {'FINISHED'}
    assert not controller.select_get()
    assert not group_row(scene, group.name).collection_selected
    assert bpy.ops.fbp.toggle_collection_state(
        'EXEC_DEFAULT', collection_name=group.name, state='SELECT'
    ) == {'FINISHED'}
    assert controller.select_get()

    # 5. Color: the group's row and rig change, the layers keep theirs.
    layer_colors = [rig.fbp_color_tag for rig in members]
    assert bpy.ops.fbp.set_collection_color(
        'EXEC_DEFAULT', collection_name=group.name, color_tag='COLOR_05'
    ) == {'FINISHED'}
    assert group.color_tag == 'COLOR_05'
    assert group_row(scene, group.name).collection_color_tag == 'COLOR_05'
    assert [rig.fbp_color_tag for rig in members] == layer_colors
    assert bpy.ops.fbp.set_collection_color(
        'EXEC_DEFAULT', collection_name=group.name, color_tag='BOGUS'
    ) == {'CANCELLED'}

    # 6. Duplicate Group: same parent, same settings, every layer copied in
    #    place, its own controller, the copy selected.
    parent = operator_layers._fbp_canonical_collection_parent(scene, group)
    original_objects = {obj.name for obj in group.objects}
    world_of = {rig.name: rig.fbp_plane_target.matrix_world.copy() for rig in members}
    assert bpy.ops.fbp.duplicate_layer_collection(
        'EXEC_DEFAULT', collection_name=group.name
    ) == {'FINISHED'}
    copy = next(c for c in bpy.data.collections if c.name.startswith(group.name + "."))
    assert operator_layers._fbp_canonical_collection_parent(scene, copy) == parent
    assert {obj.name for obj in group.objects} == original_objects, "the original changed"
    assert groups.is_plane_group(copy)
    assert copy.color_tag == 'COLOR_05'
    assert copy.fbp_group_rig_style == group.fbp_group_rig_style
    copies = groups.group_rigs(copy, scene)
    assert len(copies) == len(members), [rig.name for rig in copies]
    new_controller = controller_module.group_controller(copy)
    assert new_controller is not None and new_controller != controller
    for rig in copies:
        assert rig.parent == new_controller, (rig.name, rig.parent)
        source = rig.name.rsplit("_Copy", 1)[0]
        delta = rig.fbp_plane_target.matrix_world.translation - world_of[source].translation
        assert delta.length < 1.0e-4, (rig.name, delta)
    # Moving the copy's controller moves only the copy.
    new_controller.location.x += 2.0
    bpy.context.view_layer.update()
    assert all(
        (rig.fbp_plane_target.matrix_world.translation - world_of[rig.name].translation).length < 1.0e-4
        for rig in members
    ), "moving the copy moved the original"
    assert all(
        rig.fbp_plane_target.matrix_world.translation.x - world_of[rig.name.rsplit("_Copy", 1)[0]].translation.x > 1.9
        for rig in copies
    ), "the copy does not follow its controller"
    assert selected() == {new_controller.name}, selected()
    assert scene.fbp_layer_tree_rows_idx == tree_index(scene, copy.name)

    # 7. A group with an inner group is copied whole.
    bpy.ops.object.select_all(action='DESELECT')
    outside = layers[3]
    outside.select_set(True)
    bpy.context.view_layer.objects.active = outside
    assert bpy.ops.fbp.create_layer_collection('EXEC_DEFAULT', mode='PLANES') == {'FINISHED'}
    lone = groups.group_chain(outside, scene)[-1]
    lone_parent = operator_layers._fbp_canonical_collection_parent(scene, lone)
    lone_parent.children.unlink(lone)
    copy.children.link(lone)
    assert bpy.ops.fbp.duplicate_layer_collection(
        'EXEC_DEFAULT', collection_name=copy.name
    ) == {'FINISHED'}
    second = bpy.data.collections.get(f"{group.name}.003")
    assert second is not None, sorted(c.name for c in bpy.data.collections)
    inner = next(child for child in second.children)
    assert inner != lone and groups.is_plane_group(inner)
    assert len(groups.group_rigs(inner, scene)) == 1
    assert len(groups.group_rigs(second, scene)) == len(members) + 1

    # 8. The right-click menu of the Layer List rows is in Blender's own
    #    button menu (it was appended to a menu Blender 5 no longer has).
    #    The menus are added only with a window: add them here.
    ui = module("ui")
    ui.register_fbp_menus()
    try:
        menu = getattr(bpy.types, "UI_MT_button_context_menu", None)
        draw_funcs = getattr(getattr(menu, "draw", None), "_draw_funcs", ())
        assert any(
            getattr(func, "__name__", "") == "draw_fbp_button_context_menu" for func in draw_funcs
        ), [getattr(func, "__name__", func) for func in draw_funcs]
    finally:
        ui.unregister_fbp_menus()

    print("FBP plane group list regression: PASS")
except Exception:
    traceback.print_exc()
    print("FBP plane group list regression: FAIL")
    sys.exit(1)
