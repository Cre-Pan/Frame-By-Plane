"""3D effects on one layer do not erase each other.

* A new effect goes where the others survive, from the Add button and from
  code, and rows already there keep their order.
* Text Matrix, Image Solids and Knit & Crochet follow a broken or folded plane
  and hand on the outline, tufts and frames added below them.
* Fiber Tufts and Paper Shards cover Broken Glass and Surface Conform.
* Broken Glass and Kinetic Tiles keep what the Crystal material reads.
* A new Lattice bends the plane before the effects made of separate pieces.
* Pairs that cannot be combined are reported on the effect that does nothing.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/mesh_effect_pairs_regression.py
"""

import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path

import bpy
import numpy as np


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


geo = module("geometry_nodes")
rules = module("mesh_effect_order")
REPLACERS = ("TEXT_MATRIX", "SPHERE_SCREEN", "KNIT_CROCHET")


def build_layer(folder):
    """Four 64 x 48 frames: an opaque disc on a transparent canvas."""
    width, height = 64, 48
    y, x = np.mgrid[0:height, 0:width]
    names = []
    for frame in range(1, 5):
        pixels = np.ones((height, width, 4), np.float32)
        # Dark enough to have a letter everywhere: near white Text Matrix leaves
        # blanks, and Geometry Nodes in Blender 5.3.0 reads sRGB images lighter.
        pixels[..., 0] = x / width
        pixels[..., 1:3] = 0.2
        pixels[..., 3] = np.hypot(x - width / 2, y - height / 2) < 16
        image = bpy.data.images.new("disc", width, height, alpha=True)
        image.pixels.foreach_set(pixels.ravel())
        names.append(f"disc_{frame:04d}.png")
        image.filepath_raw = str(Path(folder) / names[-1])
        image.file_format = 'PNG'
        image.save()
        bpy.data.images.remove(image)
    return module("builder").build_fbp_rig(
        bpy.context, "Disc", str(folder), names, (0.0, 0.0, 0.0),
        target_collection=bpy.context.scene.collection,
    )


def add(rig, *effects):
    for effect_id in effects:
        assert geo.fbp_add_effect(rig, effect_id), effect_id
    bpy.context.view_layer.update()


def clear(rig):
    for effect_id, definition in geo.FBP_EFFECT_REGISTRY.items():
        if (definition["kind"] == "GEOMETRY" or effect_id == "LATTICE") and geo.fbp_effect_is_active(rig, effect_id):
            geo.fbp_remove_effect(rig, effect_id)
    bpy.context.view_layer.update()


def evaluated_order(rig):
    return [
        geo._fbp_effect_ref_effect_id(token) for token in reversed(geo._fbp_mixed_effect_tokens(rig))
    ]


def result(plane):
    """Evaluated faces, marked pieces among them, instances and their box."""
    graph = bpy.context.evaluated_depsgraph_get()
    mesh = plane.evaluated_get(graph).data
    faces = len(mesh.polygons)
    piece = mesh.attributes.get("fbp_piece")
    marked = sum(item.value for item in piece.data) if piece else 0
    local = plane.matrix_world.inverted()
    points = np.array([
        (local @ item.matrix_world.translation)[:] for item in graph.object_instances
        if item.is_instance and item.parent is not None and item.parent.original == plane
    ], np.float32).reshape(-1, 3)
    return faces, marked, points, mesh


def check_rules():
    place = rules.fbp_place_new_mesh_effect
    assert place(["SCULPT_WAVES", "THICKNESS"], ["SCULPT_WAVES", "THICKNESS"], "SCULPT_WAVES") == ["THICKNESS", "SCULPT_WAVES"]
    # Top row first; an effect with nothing to respect stays on top.
    for stack in (["MESH_WIGGLE", "GLASS"], ["GLASS", "SCULPT_WAVES"], ["INVERT", "KNIT_CROCHET"]):
        assert place(stack, stack, stack[0]) == stack, stack
    # Only the new row moves, and image effects do not count.
    stack = ["CRYSTAL", "LAYERED_ECHO", "INVERT", "FRAME_STACK", "GLASS", "IMAGE_RELIEF"]
    assert place(stack, stack, "CRYSTAL") == ["LAYERED_ECHO", "INVERT", "FRAME_STACK", "GLASS", "CRYSTAL", "IMAGE_RELIEF"]
    conflict = rules.fbp_mesh_effect_conflict
    assert conflict("FRAME_STACK", ["SCULPT_WAVES", "FRAME_STACK"]) == ("MOVE_UP", "SCULPT_WAVES")
    assert conflict("FIBER_TUFTS", ["FIBER_TUFTS", "TEXT_MATRIX"]) == ("MOVE_DOWN", "TEXT_MATRIX")
    assert conflict("KNIT_CROCHET", ["KNIT_CROCHET", "TEXT_MATRIX"]) == ("EXCLUSIVE", "TEXT_MATRIX")
    assert conflict("THICKNESS", ["KNIT_CROCHET", "THICKNESS"]) == ("EXCLUSIVE", "KNIT_CROCHET")
    # No pair placed by the rules is reported, except the exclusive ones.
    ids = sorted(rules._STAGES) + ["LAYERED_ECHO", "MESH_WIGGLE", "WIND_BENDER"]
    for first in ids:
        for second in ids:
            if first == second:
                continue
            order = place([second, first], [second, first], second)
            reasons = {conflict(item, order)[0] for item in order} - {""}
            assert reasons <= {"EXCLUSIVE"}, (first, second, order, reasons)
            exclusive = {first, second} <= set(REPLACERS) | {"THICKNESS"} and {first, second} & set(REPLACERS)
            assert bool(reasons) == bool(exclusive), (first, second, reasons)


def check_added_order(rig):
    operators = module("effect_operators")
    if not getattr(operators.FBP_OT_AddEffect, "is_registered", False):
        bpy.utils.register_class(operators.FBP_OT_AddEffect)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    for first, second in (
        ("FRAME_STACK", "SCULPT_WAVES"), ("THICKNESS", "GLASS"), ("GLASS", "CRYSTAL"),
        ("KNIT_CROCHET", "FRAME_STACK"), ("LAYERED_ECHO", "ACCORDION_FOLD"), ("IMAGE_RELIEF", "SURFACE_CONFORM"),
    ):
        add(rig, first, second)
        assert evaluated_order(rig) == [second, first], evaluated_order(rig)
        clear(rig)
        for effect_id in (first, second):
            assert bpy.ops.fbp.add_effect("EXEC_DEFAULT", effect_id=effect_id) == {"FINISHED"}
        assert evaluated_order(rig) == [second, first], evaluated_order(rig)
        clear(rig)


def check_replacers(rig, plane):
    for effect_id in REPLACERS:
        add(rig, effect_id)
        alone = result(plane)[2]
        assert len(alone) > 50, (effect_id, len(alone))
        clear(rig)
        # Same image, same place on a plane another effect cut into triangles.
        add(rig, "CRYSTAL", effect_id)
        cut = result(plane)[2]
        assert abs(np.ptp(cut[:, 0]) / np.ptp(alone[:, 0]) - 1.0) < 0.15, (effect_id, np.ptp(cut, 0), np.ptp(alone, 0))
        clear(rig)
        # The pieces lie on the folds.
        add(rig, "ACCORDION_FOLD", effect_id)
        assert np.ptp(result(plane)[2][:, 2]) > np.ptp(alone[:, 2]) + 0.02, effect_id
        clear(rig)
        # Holes stay empty.
        add(rig, "GLASS", effect_id)
        counts = []
        for gap in (0.0, 0.7):
            rig.fbp_glass_gap = gap
            geo.update_effect_setting_cb(rig, bpy.context, "GLASS", "fbp_glass_gap")
            bpy.context.view_layer.update()
            counts.append(len(result(plane)[2]))
        assert 10 < counts[1] < 0.85 * counts[0], (effect_id, counts)
        clear(rig)
        for below in ("CUTOUT_OUTLINE", "FRAME_STACK", "FIBER_TUFTS"):
            add(rig, below, effect_id)
            _faces, marked, points, _mesh = result(plane)
            if below == "FIBER_TUFTS":
                assert len(points) > len(alone), (effect_id, below, len(points))
            else:
                assert marked or len(points) > len(alone), (effect_id, below)
                assert abs(len(points) - len(alone)) < 64, (effect_id, below, len(points), len(alone))
            clear(rig)


def check_scatter(rig, plane):
    for effect_id in ("FIBER_TUFTS", "PAPER_SHARDS"):
        add(rig, "GLASS", effect_id)
        assert len(result(plane)[2]) > 20, (effect_id, len(result(plane)[2]))
        clear(rig)


def check_fuzz_on_plane_only(rig, plane):
    """Fuzz does not grow on the frames and outline added beside the plane."""
    def strands():
        return result(plane)[1]
    add(rig, "FELT_FUZZ")
    alone = strands()
    clear(rig)
    for below in ("FRAME_STACK", "CUTOUT_OUTLINE"):
        add(rig, below)
        pieces = strands()
        add(rig, "FELT_FUZZ")
        assert evaluated_order(rig) == [below, "FELT_FUZZ"], evaluated_order(rig)
        assert alone > 0 and strands() - pieces == alone, (below, alone, pieces, strands())
        clear(rig)


def check_crystal_material(rig, plane):
    for effect_id in ("GLASS", "KINETIC_TILES"):
        add(rig, effect_id)
        assert "fbp_crystal_color" not in result(plane)[3].attributes, effect_id
        add(rig, "CRYSTAL")
        mesh = result(plane)[3]
        assert len(mesh.polygons) > 20, (effect_id, len(mesh.polygons))
        colors = mesh.attributes.get("fbp_crystal_color")
        assert colors is not None and max(item.color[0] for item in colors.data) > 0.3, effect_id
        clear(rig)


def check_lattice(rig, plane):
    add(rig, "TEXT_MATRIX", "MESH_WIGGLE")
    assert evaluated_order(rig) == ["MESH_WIGGLE", "TEXT_MATRIX"], evaluated_order(rig)
    add(rig, "LATTICE")
    lattice = rig.fbp_lattice_object
    flat = result(plane)[2]
    for point in lattice.data.points:
        point.co_deform = (point.co.x, point.co.y + 0.6 * point.co.x, point.co.z)
    bpy.context.view_layer.update()
    bent = result(plane)[2]
    assert np.ptp(bent[:, 1]) > np.ptp(flat[:, 1]) + 0.08, (np.ptp(bent, 0), np.ptp(flat, 0))
    types = [item.type for item in plane.modifiers]
    wiggle = list(plane.modifiers).index(geo.fbp_find_effect_modifier(rig, "MESH_WIGGLE"))
    assert wiggle < types.index("LATTICE"), types
    clear(rig)


def check_conflict_on_layer(rig):
    add(rig, "TEXT_MATRIX", "KNIT_CROCHET")
    below, above = evaluated_order(rig)
    assert geo.fbp_mesh_effect_conflict_for_rig(rig, above) == ("EXCLUSIVE", below)
    assert geo.fbp_mesh_effect_conflict_for_rig(rig, below) == ("", "")
    geo.fbp_set_effect_visible(rig, below, False)
    assert geo.fbp_mesh_effect_conflict_for_rig(rig, above) == ("", "")
    clear(rig)


try:
    for item in list(bpy.data.objects):
        bpy.data.objects.remove(item)
    check_rules()
    with tempfile.TemporaryDirectory(prefix="fbp_mesh_pairs_") as folder:
        layer = build_layer(folder)
        surface = geo._fbp_plane(layer, repair=False)
        bpy.context.view_layer.update()
        check_added_order(layer)
        check_replacers(layer, surface)
        check_scatter(layer, surface)
        check_fuzz_on_plane_only(layer, surface)
        check_crystal_material(layer, surface)
        check_lattice(layer, surface)
        check_conflict_on_layer(layer)
    print("PASS mesh_effect_pairs_regression")
except Exception:
    traceback.print_exc()
    print("FAIL mesh_effect_pairs_regression")
    sys.exit(1)
