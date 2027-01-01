"""Crystal follows the drawn contour, at the same bevel width at every quality.

* Every border vertex lies on the alpha contour, within a pixel of the image.
* The edge profile covers the same share of the drawing at a low and a high
  Subdivision, so the viewport predicts the render.
* A closed volume is watertight and faces outwards.
* Strokes thinner than a cell of the first grid survive.
* An opaque image gives a flat slab, a transparent one an empty mesh.
* Each crystal carries its centre and long axis for Image Distortion.
* Internal attributes are removed, and the group carries the contract
  number that upgrades saved files.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/crystal_silhouette_regression.py
"""

import importlib
import math
import os
import sys
import traceback
from pathlib import Path

import bmesh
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

SIZE = 512
RADIUS = 0.35


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def image_from_alpha(name, alpha):
    image = bpy.data.images.new(name, SIZE, SIZE, alpha=True, float_buffer=True)
    pixels = np.ones((SIZE, SIZE, 4), np.float32)
    pixels[..., 3] = alpha
    image.pixels.foreach_set(pixels.ravel())
    image.update()
    return image


def unit_plane():
    mesh = bpy.data.meshes.new("FBP Crystal Plane")
    mesh.from_pydata([(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0)], [], [(0, 1, 2, 3)])
    layer = mesh.uv_layers.new(name="UVMap")
    for loop, uv in zip(layer.data, ((0, 0), (1, 0), (1, 1), (0, 1)), strict=True):
        loop.uv = uv
    obj = bpy.data.objects.new("FBP Crystal Plane", mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def evaluate(obj, group, image, **values):
    node = next(node for node in group.nodes if node.get("fbp_alpha_image_node"))
    node.inputs["Image"].default_value = image
    obj.modifiers.clear()
    modifier = obj.modifiers.new("Crystal", 'NODES')
    modifier.node_group = group
    values = {"Pattern Strength": 0.0, "Surface Subdivision": 0, **values}
    sockets = {
        item.name: item for item in group.interface.items_tree
        if getattr(item, "in_out", "") == 'INPUT'
    }
    for name, value in values.items():
        socket = sockets[name]
        assert module("effect_modifier_inputs")._fbp_modifier_input_set(
            modifier, socket.identifier, value
        ) or value == socket.default_value, name
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    result = bmesh.new()
    result.from_mesh(obj.evaluated_get(depsgraph).data)
    names = {attribute.name for attribute in obj.evaluated_get(depsgraph).data.attributes}
    assert not any("internal" in name for name in names), names
    return result


def raised_share(mesh):
    """Mean relief height over the drawing, from 0 (all slope) to 1 (flat top)."""
    layer = mesh.verts.layers.float["fbp_crystal_depth"]
    area = total = 0.0
    for face in mesh.faces:
        flat = [vertex.co.xy for vertex in face.verts]
        size = abs(sum(a.cross(b) for a, b in zip(flat, flat[1:] + flat[:1], strict=True))) / 2.0
        area += size
        total += size * sum(vertex[layer] for vertex in face.verts) / len(face.verts)
    return total / area, area


def main():
    group = module("builtin_effects_geometry")._create_crystal("FBP Test Crystal")
    plane = unit_plane()
    y, x = (np.mgrid[0:SIZE, 0:SIZE] + 0.5) / SIZE - 0.5
    radius = np.hypot(x, y)
    disc = image_from_alpha("FBP Disc", np.clip((RADIUS - radius) * SIZE + 0.5, 0, 1))

    shares = []
    for subdivision in (3, 6):
        mesh = evaluate(plane, group, disc, Subdivision=subdivision)
        errors = [
            abs(vertex.co.xy.length - RADIUS)
            for edge in mesh.edges if edge.is_boundary for vertex in edge.verts
        ]
        assert errors and max(errors) < 1.0 / SIZE, (subdivision, max(errors))
        share, area = raised_share(mesh)
        assert abs(area / (math.pi * RADIUS ** 2) - 1.0) < 0.02, (subdivision, area)
        assert all(face.normal.z > 0.0 for face in mesh.faces), subdivision
        shares.append(share)
        mesh.free()
    assert abs(shares[0] - shares[1]) < 0.03, shares

    solid = evaluate(plane, group, disc, Subdivision=4, Thickness=0.1)
    assert all(edge.is_manifold and edge.is_contiguous for edge in solid.edges)
    assert solid.calc_volume(signed=True) > 0.1 * math.pi * RADIUS ** 2 * 0.95
    solid.free()

    # A stroke 6 pixels wide, much thinner than the first grid's 64-pixel cells.
    stroke = evaluate(plane, group, image_from_alpha("FBP Stroke", np.abs(y - 0.04 - x * 0.3) < 3.0 / SIZE), Subdivision=4, **{"Silhouette Detail": 3})
    span = [vertex.co.x for vertex in stroke.verts]
    assert span and max(span) - min(span) > 0.99, len(span)
    stroke.free()

    slab = evaluate(plane, group, image_from_alpha("FBP Opaque", 1.0), Subdivision=3, Depth=0.2)
    assert len(slab.faces) == 4 ** 5 and all(abs(vertex.co.z - 0.2) < 1.0e-5 for vertex in slab.verts)
    slab.free()
    empty = evaluate(plane, group, image_from_alpha("FBP Clear", 0.0), Subdivision=3, Thickness=0.1)
    assert len(empty.faces) == 0
    empty.free()

    # An ellipse leaning 30 degrees: its long axis and centre reach the material.
    lean = math.radians(30.0)
    along, across = x * math.cos(lean) + y * math.sin(lean), y * math.cos(lean) - x * math.sin(lean)
    ellipse = evaluate(plane, group, image_from_alpha("FBP Ellipse", np.hypot(along / 0.4, across / 0.15) < 1.0), Subdivision=4)
    axis = ellipse.verts.layers.float_vector["fbp_crystal_axis"]
    local = ellipse.verts.layers.float_vector["fbp_crystal_local"]
    for vertex in ellipse.verts:
        found = math.degrees(math.atan2(vertex[axis].y, vertex[axis].x)) % 180.0
        assert abs(found - 30.0) < 3.0, found
        assert (vertex[local].xy - vertex.co.xy).length < 0.01
        assert abs(vertex[local].z - vertex.co.z) < 1.0e-5
    ellipse.free()

    # Influence map: black half keeps the plane flat, white half is raised.
    half = bpy.data.images.new("FBP Half", 64, 64, float_buffer=True)
    pixels = np.ones((64, 64, 4), np.float32)
    pixels[:, :32, :3] = 0.0
    half.pixels.foreach_set(pixels.ravel())
    half.update()
    painted = evaluate(plane, group, disc, Subdivision=4, **{"Use Influence Map": True, "Influence Map": half})
    assert all(abs(v.co.z) < 1.0e-5 for v in painted.verts if v.co.x < -0.05)
    assert max(v.co.z for v in painted.verts if v.co.x > 0.05) > 0.13
    painted.free()

    # Files saved with the old group upgrade on load through this number.
    contracts = module("builtin_effects")._BUILTIN_EFFECT_CONTRACTS
    assert int(group["fbp_effect_contract_version"]) == contracts["CRYSTAL"][1]
    print("FBP_CRYSTAL_SILHOUETTE_OK", [round(value, 3) for value in shares])


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
    finally:
        if not INSTALLED_PACKAGE:
            addon.unregister()
