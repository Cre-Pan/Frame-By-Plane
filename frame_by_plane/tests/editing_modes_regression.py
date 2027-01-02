"""Commands that change the selection work in every mode; caches survive Undo."""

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

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ui_layout_stub import StubLayout  # noqa: E402

addon = importlib.import_module(PACKAGE_NAME)


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def ensure_registered(module_name, *class_names):
    for name in class_names:
        cls = getattr(module(module_name), name)
        if not getattr(cls, "is_registered", False):
            bpy.utils.register_class(cls)


def layers():
    return [obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)]


def select(*objects):
    for obj in bpy.context.scene.objects:
        obj.select_set(obj in objects)
    bpy.context.view_layer.objects.active = objects[0] if objects else None


def import_sequence(work, name, frames=3):
    files = []
    for index in range(frames):
        image = bpy.data.images.new(name, 8, 8, alpha=True)
        image.pixels[:] = (0.2 * index, 0.4, 0.8, 1.0) * 64
        image.filepath_raw = str(work / f"{name}_{index + 1:04d}.png")
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
        files.append({"name": f"{name}_{index + 1:04d}.png"})
    before = set(layers())
    result = bpy.ops.fbp.import_sequence(
        "EXEC_DEFAULT", synchronous=True, filepath=str(work / files[0]["name"]),
        directory=str(work), files=files, media_filter="IMAGES",
    )
    assert result == {"FINISHED"}, result
    return (set(layers()) - before).pop()


def enter_edit_mode():
    """Edit a helper object, as while shaping a Lattice."""
    helper = bpy.data.objects.get("Edit Helper")
    if helper is None:
        helper = bpy.data.objects.new("Edit Helper", bpy.data.lattices.new("Edit Helper"))
        bpy.context.scene.collection.objects.link(helper)
    helper.select_set(True)
    bpy.context.view_layer.objects.active = helper
    bpy.ops.object.mode_set(mode="EDIT")
    assert bpy.context.mode != "OBJECT"


def check_commands_in_edit_mode(layer):
    """These stopped with a Python error unless Object Mode was active."""
    for command, arguments in (
        (bpy.ops.fbp.duplicate_selected_layers, {}),
        (bpy.ops.fbp.select_image_exclusive, {"rig_name": layer.name, "index": 1}),
        (bpy.ops.fbp.create_color_plane, {}),
        (bpy.ops.fbp.select_missing_layers, {}),
    ):
        select(layer)
        enter_edit_mode()
        layer.select_set(True)
        command("EXEC_DEFAULT", **arguments)
        assert bpy.context.mode == "OBJECT", (command.idname(), bpy.context.mode)


def check_color_frame_owner():
    """The color chip of a frame row finds its layer again through the cache."""
    core = module("core")
    layer = next(obj for obj in layers() if obj.fbp_is_color_plane)
    select(layer)
    assert bpy.ops.fbp.insert_transparent_frame("EXEC_DEFAULT") == {"FINISHED"}
    item = layer.fbp_images[0]
    core._fbp_cache_procedural_frame_owner(item, layer, 0)
    assert core._fbp_cached_procedural_frame_owner(item) == (layer, 0)


def check_split_needs_images(layer):
    """Splitting off only transparent frames is refused before any change."""
    select(layer)
    assert bpy.ops.fbp.insert_transparent_frame("EXEC_DEFAULT") == {"FINISHED"}
    for item in layer.fbp_images:
        item.is_selected = item.is_empty
    count, rows = len(layers()), len(layer.fbp_images)
    assert bpy.ops.fbp.split_selected_images_to_new_plane("EXEC_DEFAULT") == {"CANCELLED"}
    assert (len(layers()), len(layer.fbp_images)) == (count, rows)
    assert not any(obj.name.endswith("_Split") for obj in bpy.data.objects)


def check_timing_keys_match():
    """Cached timing keys are the same for equal layers and never shared."""
    backend = module("native_backend")
    arguments = (4, (1, 2, 1, 3), "LOOP", 1, 1, 1, 40, 0, (0, 1, 2, 3))
    first = backend._frame_offset_key_values(*arguments)
    assert backend._frame_offset_key_values(*arguments) == first
    other = backend._frame_offset_key_values(4, (1, 2, 1, 3), "LOOP", 5, *arguments[4:])
    assert other != first


def check_add_menu_state(image_layer):
    """The menus answer for every selected layer, whatever their number."""
    ui = module("effect_ui")
    geometry = module("geometry_nodes")
    color_layer = next(obj for obj in layers() if obj.fbp_is_color_plane)
    geometry.fbp_add_effect(image_layer, "INVERT", select_object_mask_helper=False)
    both = ui._EffectAddMenuState([image_layer, color_layer])
    assert not both.on_every_layer("INVERT")
    assert ui._EffectAddMenuState([image_layer]).on_every_layer("INVERT")
    assert ui._EffectAddMenuState([image_layer]).on_every_layer("CROP", "INVERT")
    assert not ui._EffectAddMenuState([]).on_every_layer("INVERT")
    registry = module("effects_registry")
    for effect_id in registry.FBP_EFFECT_REGISTRY:
        expected = all(
            registry.fbp_effect_supported_for_rig(rig, effect_id)
            for rig in (image_layer, color_layer)
        )
        assert both.supported(effect_id) == expected, effect_id


def check_add_menu_with_user_effect():
    """The menu also lists user effects, on both branches of its last column."""
    ui = module("effect_ui")
    select(*layers())
    original = ui._fbp_custom_effect_ids_for_view
    ui._fbp_custom_effect_ids_for_view = lambda _view: ("INVERT",)
    try:
        ui._fbp_draw_effect_add_columns(StubLayout(), bpy.context, "2D")
    finally:
        ui._fbp_custom_effect_ids_for_view = original


def check_caches_after_undo():
    """Changing frame after Undo in a script wrote to freed modifiers."""
    if not bpy.app.background:
        return
    geometry = module("geometry_nodes")
    handlers = {handler.__name__ for handler in bpy.app.handlers.undo_post}
    assert "fbp_background_history_post_handler" in handlers, handlers
    geometry._FBP_EFFECT_RUNTIME_PROFILE_CACHE["stale"] = {}
    module("handlers").fbp_background_history_post_handler(None)
    assert not geometry._FBP_EFFECT_RUNTIME_PROFILE_CACHE


def main():
    if not INSTALLED_PACKAGE:
        addon.register()
    ensure_registered("operator_import", "FBP_OT_ImportSequence")
    ensure_registered("operator_project", "FBP_OT_SelectMissingLayers")
    ensure_registered("operator_procedural", "FBP_OT_CreateColorPlane")
    ensure_registered(
        "operator_sequence", "FBP_OT_DuplicateSelectedLayers", "FBP_OT_SelectImageExclusive",
        "FBP_OT_InsertTransparentFrame", "FBP_OT_SplitSelectedImagesToNewPlane",
    )
    with tempfile.TemporaryDirectory() as folder:
        layer = import_sequence(Path(folder), "modes")
        check_commands_in_edit_mode(layer)
        check_color_frame_owner()
        check_split_needs_images(layer)
        check_timing_keys_match()
        check_add_menu_state(layer)
        check_add_menu_with_user_effect()
        check_caches_after_undo()
    print("EDITING_MODES_REGRESSION_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
