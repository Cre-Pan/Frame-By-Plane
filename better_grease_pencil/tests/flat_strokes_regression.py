"""Flat Strokes: influenced strokes become a mesh, the rest stays Grease Pencil.

    blender -b --factory-startup --python-exit-code 1 \
        --python better_grease_pencil/tests/flat_strokes_regression.py

Ported from Frame By Plane PR #143.
"""

import importlib
import os
import sys
import traceback

import addon_utils
import bpy

PACKAGE = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)


def test_flat_strokes_influence():
    """Flat Strokes turn the influenced strokes into mesh and keep the rest as Grease Pencil."""
    flat = importlib.import_module(f"{PACKAGE}.flat_strokes")
    data = bpy.data.grease_pencils.new("FBP Flat Test")
    obj = bpy.data.objects.new("FBP Flat Test", data)
    bpy.context.collection.objects.link(obj)
    material = bpy.data.materials.new("FBP Flat Test Ink")
    bpy.data.materials.create_gpencil_data(material)
    obj.data.materials.append(material)
    group = data.layer_groups.new("Group")
    frame_number = bpy.context.scene.frame_current
    for name, parent, z in (("Outside", None, 0.0), ("Inside", group, 0.5)):
        layer = data.layers.new(name, layer_group=parent) if parent else data.layers.new(name)
        drawing = layer.frames.new(frame_number).drawing
        drawing.add_strokes([4])
        for index, point in enumerate(drawing.strokes[0].points):
            point.position = (index * 0.2, 0.0, z)
            point.radius = 0.05

    def evaluated():
        depsgraph = bpy.context.evaluated_depsgraph_get()
        geometry = bpy.types.GeometrySet.from_evaluated_object(obj.evaluated_get(depsgraph))
        strokes = 0
        if geometry.grease_pencil is not None:
            for layer in geometry.grease_pencil.layers:
                current = layer.current_frame()
                strokes += len(current.drawing.strokes) if current else 0
        return (len(geometry.mesh.polygons) if geometry.mesh else 0), strokes

    tree = None
    try:
        settings = obj.bgp_gp_flat
        settings.enabled = True
        tree = flat.modifier(obj).node_group
        faces, strokes = evaluated()
        assert faces > 0 and strokes == 0, (faces, strokes)
        settings.layer_filter = "Group"
        settings.use_layer_group_filter = True
        faces_group, strokes = evaluated()
        assert 0 < faces_group < faces and strokes == 1, (faces_group, strokes)
        settings.invert_layer_filter = True
        assert evaluated()[1] == 1
        settings.layer_filter = ""
        settings.material_filter = material
        settings.invert_material_filter = True
        assert evaluated() == (0, 2)
        settings.invert_material_filter = False
        data.layers["Inside"].name = "Renamed"
        assert flat.sync_now() == 1
        assert flat.sync_now() == 0
        tree_name = tree.name
        tree = None
        flat.remove(obj)
        assert flat.modifier(obj) is None and tree_name not in bpy.data.node_groups
    finally:
        bpy.data.objects.remove(obj)
        bpy.data.grease_pencils.remove(data)
        for mat in [m for m in bpy.data.materials if m.name.startswith("Flat Strokes ")]:
            bpy.data.materials.remove(mat)
        if tree is not None and tree.name in bpy.data.node_groups:
            bpy.data.node_groups.remove(tree)
    return "layer group, invert and material influence; rebuild only on change"


try:
    print("flat strokes:", test_flat_strokes_influence(), flush=True)
    print("FBPTEST flat strokes: PASS", flush=True)
except Exception:
    traceback.print_exc()
    sys.exit(1)
