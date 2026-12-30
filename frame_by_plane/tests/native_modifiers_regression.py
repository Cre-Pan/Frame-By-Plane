"""Effects in Blender's Modifiers panel: menu, native edits and modifier shells.

Covers the Add Modifier > Mesh entry, the native reorder / visibility / delete
/ duplicate round trip into the Frame By Plane stack, the per-effect Mask
panel and the preview image-effect shells (material links, Cycles parity,
animated inputs, removal and save/reopen).
"""

import importlib
import math
import os
import re
import sys
import tempfile
import traceback
import types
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
WORKDIR = Path(tempfile.mkdtemp(prefix="fbp_native_modifiers_"))
SHELL_EFFECTS = ("HUE_SATURATION", "VIGNETTE", "POSTERIZE", "GRADIENT_MASK", "CIRCLE_MASK", "SQUARE_MASK")


def _modules():
    return (
        importlib.import_module(f"{PACKAGE_NAME}.geometry_nodes"),
        importlib.import_module(f"{PACKAGE_NAME}.native_modifiers"),
        importlib.import_module(f"{PACKAGE_NAME}.effect_shells"),
    )


def _rig(name):
    builder = importlib.import_module(f"{PACKAGE_NAME}.builder")
    fixture = WORKDIR / "fixture.png"
    if not fixture.is_file():
        image = bpy.data.images.new("FBP Native Modifiers Fixture", 16, 16, alpha=True)
        image.generated_color = (0.2, 0.4, 0.8, 1.0)
        image.filepath_raw = str(fixture)
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
    return builder.build_fbp_rig(
        bpy.context, name, str(WORKDIR), [fixture.name], (0.0, 0.0, 0.0),
        target_collection=bpy.context.scene.collection,
    )


def _add(geo, rig, *effect_ids):
    for effect_id in effect_ids:
        assert geo.fbp_add_effect(
            rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
        ), effect_id


def _ids(geo, tokens):
    return [geo._fbp_effect_ref_effect_id(token) for token in tokens]


def _token(geo, rig, effect_id):
    return next(
        token for token in geo._fbp_mixed_effect_tokens(rig)
        if geo._fbp_effect_ref_effect_id(token) == effect_id
    )


def _remove(rig):
    for obj in reversed([rig, *rig.children_recursive]):
        try:
            bpy.data.objects.remove(obj, do_unlink=True)
        except (ReferenceError, RuntimeError):
            pass


def test_native_round_trip():
    geo, native, _shells = _modules()
    rig = _rig("FBP Native Round Trip")
    try:
        _add(geo, rig, "HUE_SATURATION", "MESH_WIGGLE", "VIGNETTE", "PAPER_SHARDS")
        plane = geo._fbp_plane(rig)
        assert native.fbp_native_ui_order(rig) == geo._fbp_mixed_effect_tokens(rig)
        native.fbp_native_remember(rig)
        assert not any(native.fbp_sync_native_modifiers(rig).values())

        # Dragging Paper Shards to the bottom of Modifiers = top of the stack.
        names = [modifier.name for modifier in plane.modifiers]
        plane.modifiers.move(names.index("FBP • Paper Shards"), len(names) - 1)
        assert native.fbp_sync_native_modifiers(rig)["reordered"]
        assert _ids(geo, geo._fbp_mixed_effect_tokens(rig))[0] == "PAPER_SHARDS"
        assert native.fbp_native_ui_order(rig) == geo._fbp_mixed_effect_tokens(rig)

        # Eye icons: a mesh effect modifier and an image-effect stage.
        plane.modifiers["FBP • Mesh Wiggle"].show_viewport = False
        native.fbp_sync_native_modifiers(rig)
        assert geo._fbp_stored_effect_visibility(rig, "MESH_WIGGLE", True) is False
        vignette = _token(geo, rig, "VIGNETTE")
        effect_id, instance_id = geo._fbp_effect_ref_parts(vignette)
        # Every image effect has its own modifier row (its shell).
        plane.modifiers["Vignette"].show_render = False
        native.fbp_sync_native_modifiers(rig)
        assert geo.fbp_effect_render_visible_state(rig, effect_id, instance_id) is False
        # A change made in the Frame By Plane panel shows on the native row.
        geo.fbp_set_effect_render_visible(rig, effect_id, True, instance_id)
        native.fbp_sync_native_modifiers(rig)
        assert plane.modifiers["Vignette"].show_render is True

        # Native delete removes the effect; a native copy is dropped.
        plane.modifiers.remove(plane.modifiers["FBP • Mesh Wiggle"])
        assert native.fbp_sync_native_modifiers(rig)["removed"]
        assert not geo.fbp_effect_is_active(rig, "MESH_WIGGLE")
        source = plane.modifiers["FBP • Paper Shards"]
        copy = plane.modifiers.new("Copy", "NODES")
        copy.node_group = source.node_group
        assert native.fbp_sync_native_modifiers(rig)["duplicates"] == 1
        assert "Copy" not in plane.modifiers

        # Frame By Plane removing the last mesh effect drops every stage;
        # the image effects must survive.
        geo.fbp_remove_effect(rig, "PAPER_SHARDS")
        native.fbp_sync_native_modifiers(rig)
        assert _ids(geo, geo._fbp_mixed_effect_tokens(rig)) == ["HUE_SATURATION", "VIGNETTE"]
    finally:
        _remove(rig)


def test_modifier_add_menu():
    geo, native, _shells = _modules()
    rig = _rig("FBP Native Menu")
    try:
        class Owner:
            layout = StubLayout()
        context = bpy.context.copy()
        bpy.context.view_layer.objects.active = rig
        native.draw_modifier_add_mesh(Owner, bpy.context)
        entry = [call for call in Owner.layout.calls if call[0] == "menu"]
        assert entry and entry[0][2]["icon"] == "MESH_MONKEY" and entry[0][2]["text"] == "Mesh"
        assert [(call[2]["text"], call[2]["icon"]) for call in entry] == [
            ("Mesh", "MESH_MONKEY"), ("Image", "IMAGE_DATA"), ("Mask", "MOD_MASK"),
        ], entry
        def drawn(menu):
            Owner.layout = StubLayout()
            menu.draw(Owner, bpy.context)
            calls = Owner.layout.calls
            ops = [call for call in calls if call[0] == "operator"]
            headers = [call[2].get("text") for call in calls if call[0] == "label"]
            return calls, ops, headers

        # Classic divided columns: titled sections, FBP artwork icons.
        calls, ops, headers = drawn(native.FBP_MT_ModifierAddMask)
        labels = [call[2].get("text") for call in ops]
        assert {"Circle Mask", "Gradient Mask", "Square Mask", "Noise Mask", "Clipping Mask", "Grease Pencil Mask"} <= set(labels), labels
        mask_titles = [section[0] for section in geo.FBP_MASK_EFFECT_MENU_SECTIONS]
        assert headers and all(title in mask_titles for title in headers), headers
        assert all("icon_value" in call[2] or "icon" in call[2] for call in ops)
        calls, ops, headers = drawn(native.FBP_MT_ModifierAddImage)
        labels = [call[2].get("text") for call in ops]
        assert {"Vignette", "Halftone", "Bloom", "Hue & Saturation", "Crop", "Extend"} <= set(labels), labels
        assert "Layer Blend" not in labels, labels
        assert all(call[1][0] == "fbp.add_effect_modifier" for call in ops), ops
        image_titles = [section[0] for section in geo.FBP_IMAGE_EFFECT_MENU_SECTIONS]
        assert headers and all(title in image_titles for title in headers), headers
        calls, ops, headers = drawn(native.FBP_MT_ModifierAddMesh)
        labels = [call[2].get("text") for call in ops]
        assert "Mesh Wiggle" in labels and "Paper Shards" in labels, labels
        assert "Camera & Layout" in headers and "New User Effect" not in labels, (headers, labels)
        Owner.layout = StubLayout()
        geo.FBP_MT_AddEffect.draw(Owner, bpy.context)
        menus = [call[2].get("text") for call in Owner.layout.calls if call[0] == "menu"]
        assert "Mesh Effects" not in menus, menus
        del context
    finally:
        _remove(rig)


def test_mask_panel():
    geo, _native, _shells = _modules()
    rig = _rig("FBP Native Mask Panel")
    try:
        _add(geo, rig, "HUE_SATURATION", "VIGNETTE")
        effect_id, instance_id = geo._fbp_effect_ref_parts(_token(geo, rig, "HUE_SATURATION"))
        layout = StubLayout()
        geo.fbp_draw_effect_mask_panel(layout, bpy.context, [rig], rig, effect_id, instance_id)
        assert any(call[0] == "operator_menu_enum" for call in layout.calls)
        assert geo.fbp_set_effect_mask_type([rig], "GRADIENT_MASK", effect_id, instance_id)
        assert geo.fbp_masks_targeting_effect(rig, effect_id, instance_id) == ("GRADIENT_MASK",)
        assert geo.fbp_set_effect_mask_type([rig], "CIRCLE_MASK", effect_id, instance_id)
        assert geo.fbp_masks_targeting_effect(rig, effect_id, instance_id) == ("CIRCLE_MASK",)
        assert not geo.fbp_effect_is_active(rig, "GRADIENT_MASK")
        layout = StubLayout()
        geo.fbp_draw_effect_mask_panel(layout, bpy.context, [rig], rig, effect_id, instance_id)
        assert any(call[0] == "panel" for call in layout.calls)
        report = geo.fbp_local_effect_mask_contract_report(rig)
        assert not report["issues"], report
    finally:
        _remove(rig)


def test_toggle_foldouts():
    geo, _native, _shells = _modules()
    rig = _rig("FBP Native Toggle Foldouts")
    try:
        _add(geo, rig, "ASCII", "MESH_WIGGLE")
        layout = StubLayout()
        geo.fbp_draw_effect_settings(layout, rig, "ASCII", selected_count=1)
        panels = [call[1][0] for call in layout.calls if call[0] == "panel"]
        assert "fbp_effect_ascii_edges" in panels, panels
        toggles = {call[1][1] for call in layout.calls if call[0] == "prop" and call[2].get("text") == ""}
        # ASCII lives on its modifier: the header checkbox edits that input.
        assert "value" in toggles, toggles
        layout = StubLayout()
        geo.fbp_draw_effect_settings(layout, rig, "MESH_WIGGLE", selected_count=1)
        panels = [call[1][0] for call in layout.calls if call[0] == "panel"]
        assert "fbp_effect_animation" in panels, panels
    finally:
        _remove(rig)


def _render_setup(name):
    scene = bpy.context.scene
    for obj in scene.objects:
        if obj.type in {"LIGHT", "CAMERA"} or obj.name == "Cube":
            obj.hide_render = True
    camera = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    scene.collection.objects.link(camera)
    camera.location = (0.0, -6.0, 0.0)
    camera.rotation_euler = (math.pi / 2.0, 0.0, 0.0)
    scene.camera = camera
    scene.render.engine = os.environ.get("FBP_TEST_SHELL_ENGINE", "CYCLES")
    if scene.render.engine == "CYCLES":
        scene.cycles.device = "CPU"
        scene.cycles.samples = 4
    scene.render.resolution_x = scene.render.resolution_y = 24
    scene.render.resolution_percentage = 100
    output = WORKDIR / "shell_render.png"
    scene.render.filepath = str(output)

    def render():
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(str(output), check_existing=False)
        try:
            return list(image.pixels)
        finally:
            bpy.data.images.remove(image)
    return camera, render


def _difference(first, second):
    return max(abs(a - b) for a, b in zip(first, second))


def test_add_image_modifier():
    geo, native, shells = _modules()
    registered = hasattr(bpy.types, "FBP_OT_add_effect_modifier") or "add_effect_modifier" in dir(bpy.ops.fbp)
    if not registered:
        bpy.utils.register_class(native.FBP_OT_AddEffectModifier)
    rig = _rig("FBP Native Add Image")
    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        assert bpy.ops.fbp.add_effect_modifier(effect_id="VIGNETTE") == {"FINISHED"}
        assert geo.fbp_effect_is_active(rig, "VIGNETTE")
        assert [shells.fbp_shell_token(mod) for mod in shells.fbp_shell_modifiers(rig)], "Vignette must land as a modifier"
        assert bpy.ops.fbp.add_effect_modifier(effect_id="POSTERIZE") == {"FINISHED"}
        assert geo.fbp_effect_is_active(rig, "POSTERIZE")
        assert len(shells.fbp_shell_modifiers(rig)) == 2
    finally:
        _remove(rig)
        if not registered:
            bpy.utils.unregister_class(native.FBP_OT_AddEffectModifier)


def test_effect_shells():
    geo, native, shells = _modules()
    scene = bpy.context.scene
    rig = _rig("FBP Native Shells")
    camera = None
    try:
        color_effects, masks = SHELL_EFFECTS[:3], SHELL_EFFECTS[3:]
        _add(geo, rig, *color_effects)
        camera, render = _render_setup("FBP Shell Camera")
        before = render()
        for effect_id in color_effects:
            assert shells.fbp_shell_create(rig, effect_id) is not None, effect_id
        plane = geo._fbp_plane(rig)
        # The shells drive the material without changing the image.
        after = render()
        assert _difference(before, after) < 1e-4, _difference(before, after)

        vignette = shells.fbp_shell_modifier(rig, "VIGNETTE", geo._fbp_effect_ref_parts(_token(geo, rig, "VIGNETTE"))[1])
        strength = next(entry for entry in shells._shell_mapping(vignette.node_group) if entry[1] == "Strength")
        geo._fbp_modifier_input_set(vignette, strength[2], 0.0)
        edited = render()
        assert _difference(after, edited) > 0.01, "a modifier input must change the render"

        _add(geo, rig, *masks)
        before = render()
        for effect_id in masks:
            assert shells.fbp_shell_create(rig, effect_id) is not None, effect_id
        assert _difference(before, render()) < 1e-4, "mask shells must not change the image"
        assert len(shells.fbp_shell_modifiers(rig)) == len(SHELL_EFFECTS)
        assert native.fbp_native_ui_order(rig) == geo._fbp_mixed_effect_tokens(rig)

        gradient = shells.fbp_shell_modifier(rig, "GRADIENT_MASK")
        position = next(entry for entry in shells._shell_mapping(gradient.node_group) if entry[1] == "Position")
        handle = geo._fbp_modifier_input_handle(gradient, position[2])
        handle.value = 0.0
        handle.keyframe_insert("value", frame=1)
        handle.value = 1.0
        handle.keyframe_insert("value", frame=10)
        scene.frame_set(1)
        first = render()
        scene.frame_set(10)
        last = render()
        assert _difference(first, last) > 0.01, "a keyframed modifier input must animate"

        # Links survive Frame By Plane rebuilding the material chain.
        tokens = geo._fbp_mixed_effect_tokens(rig)
        geo.fbp_sort_effect_stacks_transactional([rig], list(reversed(_ids(geo, tokens))))
        geo.fbp_sync_effect_items(rig)
        assert shells.fbp_shell_refresh_links(rig) == 0, "shells lost their material links"

        # Native reorder of a shell reorders the image effects.
        native.fbp_native_remember(rig)
        names = [modifier.name for modifier in plane.modifiers]
        plane.modifiers.move(names.index("Posterize"), 0)
        assert native.fbp_sync_native_modifiers(rig)["reordered"]
        assert _ids(geo, geo._fbp_mixed_effect_tokens(rig))[-1] == "POSTERIZE"

        # Native eye toggle mutes the image effect.
        plane.modifiers["Posterize"].show_viewport = False
        native.fbp_sync_native_modifiers(rig)
        posterize = geo._fbp_effect_ref_parts(_token(geo, rig, "POSTERIZE"))
        assert geo.fbp_effect_visible_state(rig, *posterize) is False

        # Native delete removes the effect and its shell.
        plane.modifiers.remove(plane.modifiers["Square Mask"])
        assert native.fbp_sync_native_modifiers(rig)["removed"]
        assert not geo.fbp_effect_is_active(rig, "SQUARE_MASK")

        # A mesh effect turns the stack mixed: shells stay linked.
        _add(geo, rig, "PAPER_SHARDS")
        geo.fbp_sync_effect_items(rig)
        assert shells.fbp_shell_refresh_links(rig) == 0

        # Save / reopen keeps shells and their links.
        path = WORKDIR / "shells.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(path))
        bpy.ops.wm.open_mainfile(filepath=str(path))
        rig = bpy.data.objects["FBP Native Shells"]
        assert len(shells.fbp_shell_modifiers(rig)) == len(SHELL_EFFECTS) - 1
        assert shells.fbp_shell_refresh_links(rig) == 0

        # Back to the panel: values go home, no shell nodes remain.
        vignette_instance = geo._fbp_effect_ref_parts(_token(geo, rig, "VIGNETTE"))[1]
        assert shells.fbp_shell_remove(rig, "VIGNETTE", vignette_instance)
        channel = geo.fbp_effect_instance_channel(rig, "VIGNETTE", vignette_instance, "fbp_vignette_strength")
        assert channel is not None and abs(geo.fbp_effect_instance_channel_value(channel)) < 1e-6
        node = geo._fbp_find_shader_effect_nodes_for_rig(rig, "VIGNETTE", instance_id=vignette_instance)[0]
        assert not node.inputs["Strength"].is_linked and abs(node.inputs["Strength"].default_value) < 1e-6
        assert shells.fbp_shell_remove(rig, "GRADIENT_MASK")
        for material in geo._fbp_plane_materials(rig):
            for node in material.node_tree.nodes:
                assert node.get("fbp_shell_attribute", "") != "GRADIENT_MASK"
        camera = None
    finally:
        if camera is not None:
            try:
                bpy.data.objects.remove(camera, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
        try:
            _remove(rig)
        except (ReferenceError, NameError):
            pass


def test_shell_value_sync():
    """Modifier edits reach the layer; presets and Copy to Selected reach the modifier."""
    geo, _native, shells = _modules()
    source = _rig("FBP Shell Sync Source")
    target = _rig("FBP Shell Sync Target")
    try:
        _add(geo, source, "POSTERIZE")
        modifier = shells.fbp_shell_modifier(
            source, "POSTERIZE", geo._fbp_effect_ref_parts(_token(geo, source, "POSTERIZE"))[1]
        )
        assert modifier is not None, "adding an image effect must create its modifier"
        steps = next(entry for entry in shells._shell_mapping(modifier.node_group) if entry[0] == "fbp_posterize_steps")

        # Modifiers panel edit -> layer setting.
        geo._fbp_modifier_input_set(modifier, steps[2], 7)
        assert shells.fbp_shell_sync_values(source)
        posterize = geo._fbp_effect_ref_parts(_token(geo, source, "POSTERIZE"))
        if posterize[1]:
            channel = geo.fbp_effect_instance_channel(source, *posterize, "fbp_posterize_steps")
            assert int(round(geo.fbp_effect_instance_channel_value(channel))) == 7
        else:
            assert int(source.fbp_posterize_steps) == 7, source.fbp_posterize_steps

        # Frame By Plane write (preset, script) -> modifier input.
        source.fbp_posterize_steps = 3
        geo.update_effect_setting_cb(source, None, "POSTERIZE", "fbp_posterize_steps", "")
        shells.fbp_shell_sync_values(source)
        assert int(shells._modifier_input(modifier, steps[2])) == 3

        # Copy to Selected carries the modifier value to the new modifier.
        geo._fbp_modifier_input_set(modifier, steps[2], 5)
        shells.fbp_shell_sync_values(source)
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        source.select_set(True)
        target.select_set(True)
        bpy.context.view_layer.objects.active = source
        operator = types.SimpleNamespace(effect_id="POSTERIZE", report=lambda *_args: None)
        result = geo.FBP_OT_CopyEffectToSelected.execute(operator, bpy.context)
        assert result == {"FINISHED"}, result
        copied = shells.fbp_shell_modifier(
            target, "POSTERIZE", geo._fbp_effect_ref_parts(_token(geo, target, "POSTERIZE"))[1]
        )
        assert copied is not None
        assert int(shells._modifier_input(copied, steps[2])) == 5, shells._modifier_input(copied, steps[2])
    finally:
        _remove(source)
        _remove(target)


def test_row_effects():
    """Layer effects without material nodes still get a native row."""
    geo, native, shells = _modules()
    rig = _rig("FBP Native Rows")
    try:
        _add(geo, rig, "CROP", "EMISSION", "MOTION")
        geo.fbp_sync_effect_items(rig)
        plane = geo._fbp_plane(rig)
        assert native.fbp_native_ui_order(rig) == geo._fbp_mixed_effect_tokens(rig)
        for name in ("Crop", "Emission", "Motion"):
            modifier = plane.modifiers[name]
            assert shells.fbp_shell_token(modifier), name
            assert not shells._shell_mapping(modifier.node_group), name
        # The active row drives the Frame By Plane panel.
        plane.modifiers.active = plane.modifiers["Crop"]
        assert native.fbp_native_modifier_token(rig, plane.modifiers.active) == "CROP"

        native.fbp_native_remember(rig)
        names = [modifier.name for modifier in plane.modifiers]
        plane.modifiers.move(names.index("Motion"), len(names) - 1)
        assert native.fbp_sync_native_modifiers(rig)["reordered"]
        assert geo._fbp_mixed_effect_tokens(rig)[0] == "MOTION"

        plane.modifiers.remove(plane.modifiers["Emission"])
        assert native.fbp_sync_native_modifiers(rig)["removed"] == ["EMISSION"]
        assert not geo.fbp_effect_is_active(rig, "EMISSION")
    finally:
        _remove(rig)


class _PlaneContext:
    """bpy.context with the Modifiers tab showing the layer's plane."""

    def __init__(self, plane):
        self.object = plane

    def __getattr__(self, name):
        return getattr(bpy.context, name)


def test_no_child_of_modifier_panels():
    """A header-less child of a modifier panel animates it for ever (Blender 5.3.1 crash)."""
    folder = Path(importlib.import_module(PACKAGE_NAME).__file__).parent
    for source in folder.glob("*.py"):
        assert not re.search(r"bl_parent_id\s*=\s*[\"']MOD_PT_", source.read_text(encoding="utf-8")), source.name
    panel = importlib.import_module(f"{PACKAGE_NAME}.native_effect_panel")
    assert all(not getattr(cls, "bl_parent_id", "") for cls in panel.classes)


def test_native_effect_controls():
    """Each modifier panel draws only what its inputs do not already show."""
    geo, _native, shells = _modules()
    panel = importlib.import_module(f"{PACKAGE_NAME}.native_effect_panel")
    rig = _rig("FBP Native Controls")
    try:
        _add(geo, rig, "GRADIENT_MASK", "CURVES", "CROP")
        shells.fbp_shell_ensure(rig)
        plane = geo._fbp_plane(rig)
        context = _PlaneContext(plane)

        def calls(effect_id):
            modifier = shells.fbp_shell_modifier(rig, effect_id)
            assert modifier is not None, effect_id
            layout = StubLayout()
            assert panel.fbp_draw_native_effect_controls(layout, context, modifier), effect_id
            covered = shells.fbp_shell_covered_settings(modifier.node_group)
            assert covered, effect_id
            drawn = {call[1][1] for call in layout.calls if call[0] == "prop" and len(call[1]) > 1 and call[1][0] is rig}
            assert not (drawn & covered), (effect_id, drawn & covered)
            return layout.calls

        def button_rows(effect_id, count=2):
            group = shells.fbp_shell_modifier(rig, effect_id).node_group
            inputs = [item for item in group.interface.items_tree if getattr(item, "in_out", "") == "INPUT"]
            assert inputs[0].socket_type == "NodeSocketGeometry", effect_id
            rows = [item for item in inputs[1:1 + count] if getattr(item, "menu_expanded", False)]
            return [item.name for item in rows]

        # Tools and Effect are the first two inputs, drawn as button rows.
        assert button_rows("GRADIENT_MASK") == ["Tools", "Effect"]
        # Crop's four tools take two rows: rig, then crop.
        assert button_rows("CROP", 3) == ["Tools", "More Tools", "Effect"]
        # No button stays pressed: a press runs and the row goes back to rest.
        modifier = shells.fbp_shell_modifier(rig, "CROP")
        tools = next(
            entry[2] for entry in shells._shell_layer_mapping(modifier.node_group) if entry[0] == "@TOOLS"
        )
        shells.fbp_shell_sync_values(rig)
        assert shells._action_input(modifier, tools) == ""
        handle = geo._fbp_modifier_input_handle(modifier, tools)
        assert "NONE" not in {item.identifier for item in handle.bl_rna.properties["value"].enum_items}
        handle.value = "Reset Rig"
        # Object mask shapes get their helper buttons as Tools too.
        circle = shells._effect_actions("CIRCLE_MASK", geo.fbp_effect_definition("CIRCLE_MASK") or {})
        assert {"EDIT_SHAPE", "PERFECT_SHAPE", "RECREATE_SHAPE"} <= {action[0] for action in circle}
        shells.fbp_shell_sync_values(rig)
        shells.fbp_shell_sync_values(rig)
        assert shells._action_input(modifier, tools) == ""
        mask = calls("GRADIENT_MASK")
        operators = [call[1][0] for call in mask if call[0] == "operator"]
        # Select/Reset Rig are Tools buttons now, not panel buttons.
        assert "fbp.select_effect_control" not in operators and "fbp.reset_effect_control" not in operators
        # Stack Operation is a modifier input: neither its menu nor its hint.
        assert not any(call[0] == "operator_menu_enum" and call[1][0] == "fbp.set_mask_stack_operation" for call in mask)
        assert not any("first active mask" in str(call[2].get("text", "")) for call in mask)
        assert any(call[0] == "template_curve_mapping" for call in calls("CURVES"))
        # Crop has nothing left under its inputs: every button is at the top.
        layout = StubLayout()
        panel.fbp_draw_native_effect_controls(layout, context, shells.fbp_shell_modifier(rig, "CROP"))
        crop_operators = [call[1][0] for call in layout.calls if call[0] == "operator"]
        assert "fbp.crop_alpha" not in crop_operators and "fbp.reset_crop" not in crop_operators

        # A modifier that is not a Frame By Plane effect gets nothing.
        own = plane.modifiers.new("Artist Nodes", "NODES")
        layout = StubLayout()
        assert not panel.fbp_draw_native_effect_controls(layout, context, own)
        assert not layout.calls
        plane.modifiers.remove(own)
    finally:
        _remove(rig)


def test_depsgraph_handler_only_reads():
    """The Modifiers-panel handler defers every write to a safe task.

    Writing layer settings from depsgraph_update_post runs their update
    callbacks there, which can free data that later handlers (other add-ons)
    still read from the same update list.
    """
    geo, native, _shells = _modules()
    rig = _rig("FBP Native Handler Reads")
    try:
        _add(geo, rig, "LATTICE")
        plane = geo._fbp_plane(rig)
        bpy.context.view_layer.update()
        native._run_pending_sync()
        modifier = plane.modifiers["Lattice"]
        before = int(rig.fbp_lattice_points_u)
        # By name: the Actions menu now comes first and shifts the identifiers.
        points_u = geo._fbp_interface_input_identifier(modifier.node_group, "Points U")
        assert points_u
        geo._fbp_modifier_input_set(modifier, points_u, before + 2)

        class _Update:
            id = plane
            is_updated_geometry = True

        class _Depsgraph:
            updates = (_Update(),)

        native.fbp_native_modifiers_depsgraph_post(bpy.context.scene, _Depsgraph())
        assert int(rig.fbp_lattice_points_u) == before, "handler wrote the layer"
        assert rig.name in native._PENDING_VALUE_RIGS
        native._run_pending_sync()
        assert int(rig.fbp_lattice_points_u) == before + 2
        assert not native._PENDING_VALUE_RIGS
    finally:
        _remove(rig)


def _native_copy(source_plane, target_planes, name):
    selected = [source_plane, *target_planes]
    with bpy.context.temp_override(
        object=source_plane, active_object=source_plane,
        selected_objects=selected, selected_editable_objects=selected,
    ):
        return bpy.ops.object.modifier_copy_to_selected(modifier=name)


def test_native_copy_to_selected():
    """Modifiers > Copy to Selected gives the targets the real effect."""
    geo, native, _shells = _modules()
    cases = (
        ("CROP", {"fbp_crop_left": 0.2, "fbp_crop_top": 0.1}),
        ("EXTEND", {"fbp_extend_left": 0.3}),
        ("MESH_WIGGLE", {}),
    )
    for effect_id, values in cases:
        source = _rig(f"Copy Source {effect_id}")
        empty = _rig(f"Copy Empty {effect_id}")
        existing = _rig(f"Copy Existing {effect_id}")
        try:
            _add(geo, source, effect_id)
            _add(geo, existing, effect_id)
            for name, value in values.items():
                setattr(source, name, value)
            planes = [geo._fbp_plane(rig) for rig in (source, empty, existing)]
            for rig in (source, empty, existing):
                native.fbp_sync_native_modifiers(rig)
            modifier_name = next(
                modifier.name for modifier in planes[0].modifiers
                if geo._fbp_effect_ref_effect_id(native.fbp_native_modifier_token(source, modifier)) == effect_id
            )
            assert _native_copy(planes[0], planes[1:], modifier_name) == {"FINISHED"}
            report = native.fbp_sync_native_modifiers(empty)
            assert report.get("adopted"), report
            native.fbp_sync_native_modifiers(existing)
            native.fbp_sync_native_modifiers(source)
            for rig, plane in zip((empty, existing), planes[1:]):
                assert geo.fbp_effect_is_active(rig, effect_id), (rig.name, effect_id)
                tokens = [
                    token for token, _modifier in native.fbp_native_modifier_entries(rig)
                    if geo._fbp_effect_ref_effect_id(token) == effect_id
                ]
                assert len(tokens) == 1, (rig.name, [m.name for m in plane.modifiers])
                for name, value in values.items():
                    assert abs(float(getattr(rig, name)) - value) < 1.0e-6, (rig.name, name)
                # Shell rows own a per-layer group: the bare copy shared the
                # source's. Mesh effects share one library group by design.
                foreign = {
                    modifier.node_group for modifier in planes[0].modifiers
                    if getattr(modifier, "node_group", None) is not None
                } if effect_id in {"CROP", "EXTEND"} else set()
                assert not any(
                    getattr(modifier, "node_group", None) in foreign for modifier in plane.modifiers
                ), (rig.name, "the bare native copy must be replaced")
            assert geo.fbp_effect_is_active(source, effect_id)
        finally:
            for rig in (source, empty, existing):
                _remove(rig)


def test_extend_after_crop_starts_at_crop_edge():
    """Extend samples the cropped image, starting exactly at the crop edge."""
    geo, _native, _shells = _modules()
    builder = importlib.import_module(f"{PACKAGE_NAME}.builder")
    rig = _rig("Extend After Crop")
    try:
        plane = geo._fbp_plane(rig)
        crop_left = 0.4
        u_crop = crop_left / 2.0
        for mode in ("REPEAT", "MIRROR", "TRANSPARENT", "EDGE"):
            builder.set_plane_mesh_extension(rig, 1.5, 0.0, 0.0, 0.0, mode, crop_left, 0.0, 0.0, 0.0)
            mesh = plane.data
            uv = mesh.uv_layers["UVMap"].data
            base_x = builder.fbp_native_aspect_half_extents(rig)[0]
            crop_edge = -base_x + crop_left * base_x
            assert any(abs(vertex.co.x - crop_edge) < 1.0e-6 for vertex in mesh.vertices), mode
            for polygon in mesh.polygons:
                points = [
                    (mesh.vertices[mesh.loops[index].vertex_index].co.x, uv[index].uv.x)
                    for index in polygon.loop_indices
                ]
                if max(x for x, _u in points) > crop_edge + 1.0e-6:
                    continue
                values = [u for _x, u in points]
                if mode == "TRANSPARENT":
                    assert all(u < 0.0 for u in values), (mode, values)
                else:
                    # Never sample the pixels the crop removed.
                    assert all(u >= u_crop - 1.0e-6 for u in values), (mode, values)
                edge_values = [u for x, u in points if abs(x - crop_edge) < 1.0e-6]
                if mode == "MIRROR" and edge_values:
                    assert all(abs(u - u_crop) < 1.0e-6 for u in edge_values), (mode, edge_values)
                if mode == "EDGE" and edge_values:
                    # Edge Pixel holds the centre of the first kept pixel,
                    # never the crop line between it and a cropped pixel.
                    width = int(rig.get("fbp_source_width", 0) or 0)
                    u_pixel = builder._fbp_edge_pixel_uvs(u_crop, 1.0, width)[0]
                    assert u_crop - 1.0e-6 <= u_pixel < u_crop + 1.0 / max(width, 1), (u_pixel, width)
                    assert all(abs(u - u_pixel) < 1.0e-6 for u in edge_values), (mode, edge_values)
                if mode == "REPEAT" and edge_values:
                    assert all(abs(u - 1.0) < 1.0e-6 for u in edge_values), (mode, edge_values)
        # Without a crop the original 3x3 layout is kept.
        builder.set_plane_mesh_extension(rig, 0.5, 0.5, 0.5, 0.5, "REPEAT", 0.0, 0.0, 0.0, 0.0)
        assert len(plane.data.polygons) == 9
    finally:
        _remove(rig)


def test_unused_effect_groups_purged():
    """Deleting an effect modifier or a layer drops its unused node groups."""
    geo, native, shells = _modules()
    rig = _rig("FBP Native Purge")
    _add(geo, rig, "HUE_SATURATION", "MESH_WIGGLE", "CROP")
    shells.fbp_shell_ensure(rig)
    plane = geo._fbp_plane(rig)
    groups = {modifier.node_group.name for modifier in plane.modifiers if modifier.node_group is not None}
    assert any(name.startswith("FBP Shell") for name in groups), groups
    keep = bpy.data.node_groups.new("FBP Artist Template", "GeometryNodeTree")
    keep.use_fake_user = True
    try:
        wiggle = next(m for m in plane.modifiers if "Wiggle" in m.name)
        wiggle_group = wiggle.node_group.name
        plane.modifiers.remove(wiggle)
        native.fbp_purge_unused_effect_groups()
        assert bpy.data.node_groups.get(wiggle_group) is None, wiggle_group
        _remove(rig)
        rig = None
        native.fbp_purge_unused_effect_groups()
        left = [name for name in groups if bpy.data.node_groups.get(name) is not None
                and bpy.data.node_groups[name].users == 0]
        assert not left, left
        assert bpy.data.node_groups.get("FBP Artist Template") is not None
    finally:
        bpy.data.node_groups.remove(keep)
        if rig is not None:
            _remove(rig)


TESTS = (
    test_modifier_add_menu, test_native_round_trip, test_mask_panel, test_toggle_foldouts,
    test_add_image_modifier, test_effect_shells, test_shell_value_sync, test_row_effects,
    test_no_child_of_modifier_panels, test_native_effect_controls, test_depsgraph_handler_only_reads,
    test_native_copy_to_selected, test_extend_after_crop_starts_at_crop_edge,
    test_unused_effect_groups_purged,
)

failed = []
try:
    if not INSTALLED_PACKAGE:
        addon.register()
    for test in TESTS:
        try:
            test()
            print(f"FBPTEST {test.__name__}: PASS")
        except Exception:
            traceback.print_exc()
            failed.append(test.__name__)
            print(f"FBPTEST {test.__name__}: FAIL")
finally:
    if not INSTALLED_PACKAGE:
        try:
            addon.unregister()
        except Exception:
            traceback.print_exc()
if failed:
    raise SystemExit(f"native modifiers regression failed: {', '.join(failed)}")
print("FBPTEST native_modifiers_regression: PASS")
