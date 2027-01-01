"""Image effects above (and below) mesh effects that generate their own pieces.

Yarn, glyphs, shards, slices, outlines... keep their own material: an image
effect passes through it instead of painting the layer over pieces that have
no UV map, which hid Text Matrix, Image Solids and Knit & Crochet.

* Every generated material carries the image effects of the whole stack, and
  no stage repaints a face that has one.
* Effects that read the drawing again leave picked colors and earlier frames.
* Picked colors, hidden effects and frame changes reach the copies.
* Mixed stacks saved by earlier versions are updated on load.
* A Cycles render keeps the layer visible (FBP_TEST_RENDER=1).

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/own_surface_effects_regression.py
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
if not INSTALLED_PACKAGE:
    addon.register()

geo = importlib.import_module(f"{PACKAGE_NAME}.geometry_nodes")
builder = importlib.import_module(f"{PACKAGE_NAME}.builder")

# Mesh effect -> material inputs of the pieces it generates.
GENERATED = {
    "TEXT_MATRIX": ("Text Material", "Background Material"),
    "SPHERE_SCREEN": ("Solid Material",),
    "KNIT_CROCHET": ("Yarn Material",),
    "FRAME_STACK": ("Stack Material",),
    "CRYSTAL": ("Crystal Material",),
    "GLASS": ("Glass Material",),
    "CUTOUT_OUTLINE": ("Outline Material",),
    "FIBER_TUFTS": ("Fiber Material",),
    "PAPER_SHARDS": ("Shard Material",),
    "THICKNESS": ("Side Material",),
}


def make_layer(folder):
    for item in list(bpy.data.objects):  # the startup cube hides the layer
        bpy.data.objects.remove(item)
    names = []
    for frame in range(1, 5):
        image = bpy.data.images.new("drawing", 48, 48, alpha=True)
        pixels = []
        for y in range(48):
            for x in range(48):
                inside = (x - 20 - frame * 2) ** 2 + (y - 24) ** 2 < 300
                pixels.extend((0.8, 0.25, 0.1, 1.0) if inside else (0.0, 0.0, 0.0, 0.0))
        image.pixels.foreach_set(pixels)
        names.append(f"drawing_{frame:04d}.png")
        image.filepath_raw = str(Path(folder) / names[-1])
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
    rig = builder.build_fbp_rig(
        bpy.context, "Own Surface", str(folder), names, (0, 0, 0),
        target_collection=bpy.context.scene.collection,
    )
    bpy.context.view_layer.objects.active = rig
    return rig


def add_on_top(rig, effect_id):
    """Add one effect as the top row, like the Add button does."""
    assert geo.fbp_add_effect(rig, effect_id), effect_id
    tokens = geo._fbp_mixed_effect_tokens(rig)
    token = next(item for item in tokens if geo._fbp_effect_ref_effect_id(item) == effect_id)
    geo._fbp_apply_mixed_effect_order(rig, [token] + [item for item in tokens if item != token])


def material_of(rig, effect_id, socket_name):
    modifier = geo.fbp_find_effect_modifier(rig, effect_id)
    identifier = geo._fbp_interface_inputs(modifier.node_group)[socket_name]
    return geo._fbp_modifier_input_get(modifier, identifier)


def effects_in(material):
    return sorted(geo._fbp_shader_effect_id(node) for node in geo._fbp_shader_effect_nodes(material))


def kept_by_stages(rig):
    """Materials each image effect stage leaves alone, one set per stage."""
    return [
        {
            node.inputs["Material"].default_value
            for node in stage.node_group.nodes
            if node.bl_idname == "GeometryNodeMaterialSelection"
        }
        for stage in geo._fbp_mixed_shader_stage_modifiers(geo._fbp_plane(rig))
    ]


def clear(rig, *effect_ids):
    for effect_id in effect_ids:
        geo.fbp_remove_effect(rig, effect_id)


def test_every_generated_material(rig):
    for effect_id, sockets in GENERATED.items():
        for stack in ((effect_id, "INVERT"), ("INVERT", effect_id)):
            for item in stack:
                add_on_top(rig, item)
            picked = effect_id in {"CUTOUT_OUTLINE", "THICKNESS"}
            for socket_name in sockets:
                material = material_of(rig, effect_id, socket_name)
                # A color the artist picked only changes with the rows above.
                below = stack[0] == "INVERT"
                expected = [] if below and (picked or socket_name == "Background Material") else ["INVERT"]
                assert effects_in(material) == expected, (stack, socket_name, effects_in(material))
                stages = kept_by_stages(rig)
                assert stages and all(material in kept for kept in stages), (stack, socket_name)
            clear(rig, "INVERT", effect_id)


def test_effects_that_read_the_drawing(rig):
    for item in ("FRAME_STACK", "CUTOUT_OUTLINE", "PAPER_SHARDS", "GAUSSIAN_BLUR", "INVERT"):
        add_on_top(rig, item)
    assert effects_in(material_of(rig, "FRAME_STACK", "Stack Material")) == ["INVERT"]
    assert effects_in(material_of(rig, "CUTOUT_OUTLINE", "Outline Material")) == ["INVERT"]
    assert effects_in(material_of(rig, "PAPER_SHARDS", "Shard Material")) == ["GAUSSIAN_BLUR", "INVERT"]
    clear(rig, "INVERT", "GAUSSIAN_BLUR", "PAPER_SHARDS", "CUTOUT_OUTLINE", "FRAME_STACK")


def test_live_changes(rig):
    for item in ("CUTOUT_OUTLINE", "KNIT_CROCHET", "SWIRL", "INVERT"):
        add_on_top(rig, item)
    rig.fbp_cutout_outline_color = (0.5, 0.25, 0.0, 1.0)
    geo.update_effect_setting_cb(rig, bpy.context, "CUTOUT_OUTLINE", "fbp_cutout_outline_color")
    outline = material_of(rig, "CUTOUT_OUTLINE", "Outline Material")
    solid = outline.node_tree.nodes["FBP Own Surface Solid"].outputs[0].default_value
    assert effects_in(outline) == ["INVERT", "SWIRL"], effects_in(outline)
    assert abs(solid[0] - 0.5) < 1e-5 and abs(solid[1] - 0.25) < 1e-5, tuple(solid)
    assert all(outline in kept for kept in kept_by_stages(rig))

    # Effects that move pixels read the drawing of the current frame.
    yarn = material_of(rig, "KNIT_CROCHET", "Yarn Material")
    copied = yarn.node_tree.nodes["FBP Effect Boundary Source Image"]
    source = geo._fbp_shader_image_node(geo._fbp_plane_source_material(rig))
    for frame in (3, 1):
        bpy.context.scene.frame_set(frame)
        assert copied.image == source.image
        assert copied.image_user.frame_offset == source.image_user.frame_offset, frame

    assert geo.fbp_set_effect_visible(rig, "INVERT", False)
    for material in (outline, yarn):
        assert all(node.mute for node in geo._fbp_shader_effect_nodes(material, effect_id="INVERT"))
    clear(rig, "INVERT", "SWIRL", "KNIT_CROCHET", "CUTOUT_OUTLINE")

    add_on_top(rig, "KNIT_CROCHET")
    assert not effects_in(material_of(rig, "KNIT_CROCHET", "Yarn Material"))
    clear(rig, "KNIT_CROCHET")


def test_saved_stack_upgrade(rig):
    """Stages saved without the exception for generated pieces get it on load."""
    for item in ("KNIT_CROCHET", "INVERT"):
        add_on_top(rig, item)
    assert geo.fbp_upgrade_generated_surfaces() == 0
    for stage in geo._fbp_mixed_shader_stage_modifiers(geo._fbp_plane(rig)):
        for node in list(stage.node_group.nodes):
            if node.name.startswith("FBP Keep Material"):
                stage.node_group.nodes.remove(node)
    assert geo.fbp_upgrade_generated_surfaces() == 1
    yarn = material_of(rig, "KNIT_CROCHET", "Yarn Material")
    assert all(yarn in kept for kept in kept_by_stages(rig))
    clear(rig, "INVERT", "KNIT_CROCHET")


def test_render(rig, folder):
    """The pieces stay visible and really change color."""
    scene = bpy.context.scene
    plane = geo._fbp_plane(rig)
    bpy.context.view_layer.update()
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    normal = (plane.matrix_world.to_3x3() @ plane.data.polygons[0].normal).normalized()
    camera.location = plane.matrix_world.translation + normal * max(plane.dimensions) * 2.0
    camera.rotation_euler = normal.to_track_quat("Z", "Y").to_euler()
    scene.camera = camera
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 4
    scene.render.resolution_x = scene.render.resolution_y = 64
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"

    def shot():
        scene.render.filepath = str(Path(folder) / "render.png")
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(scene.render.filepath)
        pixels = list(image.pixels)
        bpy.data.images.remove(image)
        alpha = sum(pixels[3::4])
        assert alpha > 0.0, "nothing was rendered"
        return alpha, [sum(c * a for c, a in zip(pixels[i::4], pixels[3::4])) / alpha for i in (0, 2)]

    for effect_id in ("TEXT_MATRIX", "KNIT_CROCHET", "FRAME_STACK"):
        add_on_top(rig, effect_id)
        alpha, (red, blue) = shot()
        add_on_top(rig, "INVERT")
        new_alpha, (new_red, new_blue) = shot()
        assert abs(new_alpha - alpha) < alpha * 0.05, (effect_id, alpha, new_alpha)
        assert red > blue and new_red < new_blue, (effect_id, red, blue, new_red, new_blue)
        clear(rig, "INVERT", effect_id)


def main():
    with tempfile.TemporaryDirectory(prefix="fbp_own_surface_") as folder:
        rig = make_layer(folder)
        test_every_generated_material(rig)
        test_effects_that_read_the_drawing(rig)
        test_live_changes(rig)
        test_saved_stack_upgrade(rig)
        if os.environ.get("FBP_TEST_RENDER") == "1":
            test_render(rig, folder)
    print("FBP_OWN_SURFACE_EFFECTS=PASS")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
