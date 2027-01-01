"""Apply Effects keeps the layer's opacity and leaves other layers alone."""

import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path
from types import SimpleNamespace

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


def ensure_registered(cls):
    if not getattr(cls, "is_registered", False):
        bpy.utils.register_class(cls)


def add_layers(work, count):
    ensure_registered(module("operator_import").FBP_OT_ImportSequence)
    for index in range(count):
        image = bpy.data.images.new(f"apply_{index}", 16, 16, alpha=True)
        image.pixels[:] = (0.2, 0.4, 0.8, 1.0) * 256
        image.filepath_raw = str(work / f"apply_{index}.png")
        image.file_format = "PNG"
        image.save()
        result = bpy.ops.fbp.import_sequence(
            "EXEC_DEFAULT", synchronous=True, filepath=image.filepath_raw,
            directory=str(work), files=[{"name": f"apply_{index}.png"}], media_filter="IMAGES",
        )
        assert result == {"FINISHED"}, result
    return [obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)]


def select(*objects):
    for obj in bpy.context.scene.objects:
        obj.select_set(obj in objects)
    bpy.context.view_layer.objects.active = objects[0] if objects else None


def check_opacity_stays_live(rig, other):
    """The baked frames are opaque: keyframes and group opacity act on them once."""
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 2
    groups = module("group_controller")
    collection = bpy.data.collections.new("Apply Group")
    scene.collection.children.link(collection)
    collection.objects.link(rig)
    controller, _skipped = groups.create_group_controller(bpy.context, collection)
    if controller is None:  # Not a plane group: parent the layer by hand.
        controller = bpy.data.objects.new("Apply Group Controller", None)
        controller.fbp_is_group_controller = True
        scene.collection.objects.link(controller)
        rig.parent = controller
    controller.fbp_group_opacity = 0.5
    select(rig)
    for frame, value in ((1, 1.0), (2, 0.4)):
        rig.fbp_opacity = value
        rig.keyframe_insert("fbp_opacity", frame=frame)
    other.fbp_opacity = 0.7
    other.fbp_start_frame = 5
    other.fbp_loop_mode = "REPEAT"
    select(rig, other)

    assert module("geometry_nodes").fbp_add_effect(rig, "INVERT", select_object_mask_helper=False)
    result = bpy.ops.fbp.apply_image_effects(engine="CYCLES", frames="SCENE", rig_name=rig.name)
    assert result == {"FINISHED"}, result
    bake = module("effect_bake")
    images = [
        bpy.data.images.load(path, check_existing=False)
        for path in sorted(str(p) for p in Path(baked_directory(rig)).glob("*.png"))
    ]
    assert len(images) == 2, images
    for image in images:
        pixel = tuple(image.pixels[(8 * 16 + 8) * 4:][:4])
        assert pixel[3] > 0.99, ("opacity must not be baked", pixel)
        assert pixel[0] > pixel[2], ("Invert must be baked", pixel)
    assert bake._plane_materials(rig.fbp_plane_target)

    curve = module("runtime").fbp_find_action_fcurve(rig, "fbp_opacity")
    assert curve is not None and not curve.mute
    assert abs(controller.fbp_group_opacity - 0.5) < 1e-6
    scene.frame_set(2)
    assert abs(rig.fbp_opacity - 0.4) < 1e-6, rig.fbp_opacity
    state = (round(other.fbp_opacity, 3), other.fbp_start_frame, other.fbp_loop_mode)
    assert state == (0.7, 5, "REPEAT"), ("the other selected layer changed", state)


def baked_directory(rig):
    from os.path import dirname

    for material in module("effect_bake")._plane_materials(rig.fbp_plane_target):
        for node in material.node_tree.nodes:
            image = getattr(node, "image", None)
            if image is not None and "baked" in image.filepath:
                return dirname(bpy.path.abspath(image.filepath))
    raise AssertionError("the layer does not play the baked frames")


def check_replace_with_driven_opacity(rig, directory):
    """Keyframed or Group Opacity at 100% must not block a new sequence."""
    core = module("core")
    names = sorted(path.name for path in Path(directory).glob("*.png"))
    for frame in (1, 2):
        bpy.context.scene.frame_set(frame)
        assert core.fbp_replace_sequence_backend(rig, directory, names), frame
        material = rig.fbp_plane_target.data.materials[0]
        assert core.do_update_animation(rig)
        assert rig.fbp_plane_target.data.materials[0] == material, "a timing edit rebuilt the material"


def check_lit_layer_is_not_black(rig):
    """EEVEE renders a layer without Emission through its plain colour."""
    bake = module("effect_bake")
    select(rig)
    rig.fbp_use_emission = False
    module("materials").do_update_emission(rig, force=True)
    for material in bake._plane_materials(rig.fbp_plane_target):
        links = len(material.node_tree.links)
        assert not bake._is_emission(material)
        routing = bake._MaterialRouting(material)
        routing.route()
        assert bake._is_emission(material)
        routing.restore()
        assert not bake._is_emission(material) and len(material.node_tree.links) == links


def check_dialogs_without_selection():
    """Adjust Last Operation redraws these dialogs after the layer is deselected."""
    select()
    sequence = module("operator_sequence")
    for cls in (sequence.FBP_OT_PopupTransform, sequence.FBP_OT_PopupSequenceSettings):
        cls.draw(SimpleNamespace(layout=None), bpy.context)


def main():
    if not INSTALLED_PACKAGE:
        addon.register()
    ensure_registered(module("effect_bake").FBP_OT_ApplyImageEffects)
    with tempfile.TemporaryDirectory() as work:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(work) / "apply.blend"))
        rig, other = add_layers(Path(work), 2)[:2]
        check_opacity_stays_live(rig, other)
        check_replace_with_driven_opacity(rig, baked_directory(rig))
        check_lit_layer_is_not_black(other)
        check_dialogs_without_selection()
    print("Apply Effects regression passed", flush=True)


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
