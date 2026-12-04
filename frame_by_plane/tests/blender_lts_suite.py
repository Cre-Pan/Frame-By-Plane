from __future__ import annotations

import importlib
import importlib.util
import contextlib
import json
import math
import os
import sys
import time
import tracemalloc
import traceback
import tomllib
import types
import warnings
from pathlib import Path

import bpy

# Blender's embedded Python can ignore PYTHONDONTWRITEBYTECODE during add-on
# loading. Keep release-gate runs from dirtying the audited source tree.
sys.dont_write_bytecode = True

SOURCE = Path(os.environ["FBP_TEST_SOURCE"]).resolve()
REPORT = Path(os.environ["FBP_TEST_REPORT"]).resolve()
WORKDIR = Path(os.environ.get("FBP_TEST_WORKDIR", REPORT.parent)).resolve()
SUITE = os.environ.get("FBP_TEST_SUITE", "background")
RUN_ID = str(os.environ.get("FBP_TEST_RUN_ID", "") or "")
PACKAGE = "frame_by_plane"
RESULTS = []


def _source_release_version():
    try:
        payload = tomllib.loads((SOURCE / "blender_manifest.toml").read_text(encoding="utf-8"))
        value = str(payload.get("version", "") or "").strip()
        parts = tuple(int(part) for part in value.split("."))
        if len(parts) == 3:
            return value, parts
    except (OSError, TypeError, ValueError, tomllib.TOMLDecodeError):
        pass
    return "0.0.0", (0, 0, 0)


RELEASE_VERSION, RELEASE_PARTS = _source_release_version()
RELEASE_TOKEN = RELEASE_VERSION.replace(".", "_")
if RELEASE_PARTS[2] > 0:
    _previous_parts = (RELEASE_PARTS[0], RELEASE_PARTS[1], RELEASE_PARTS[2] - 1)
elif RELEASE_PARTS[1] > 0:
    _previous_parts = (RELEASE_PARTS[0], RELEASE_PARTS[1] - 1, 999)
else:
    _previous_parts = (max(0, RELEASE_PARTS[0] - 1), 999, 999)
PREVIOUS_RELEASE = ".".join(str(part) for part in _previous_parts)


class SkipTest(RuntimeError):
    pass


def record(name, callback):
    started = time.perf_counter()
    try:
        detail = callback()
        RESULTS.append({
            "name": name,
            "status": "PASS",
            "seconds": time.perf_counter() - started,
            "detail": detail or "",
        })
    except SkipTest as exc:
        RESULTS.append({
            "name": name,
            "status": "SKIP",
            "seconds": time.perf_counter() - started,
            "detail": str(exc),
        })
    except Exception as exc:
        RESULTS.append({
            "name": name,
            "status": "FAIL",
            "seconds": time.perf_counter() - started,
            "error": str(exc),
            "traceback": traceback.format_exc(),
        })
    finally:
        _write_checkpoint()


def _write_json_atomic(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    temp.replace(path)


def _write_checkpoint():
    """Keep completed results available even if Blender itself crashes later."""
    payload = {
        "suite": SUITE,
        "run_id": RUN_ID,
        "blender": bpy.app.version_string,
        "addon_release": RELEASE_VERSION,
        "results": RESULTS,
        "passed": False,
        "in_progress": True,
        "failed": sum(item["status"] == "FAIL" for item in RESULTS),
        "skipped": sum(item["status"] == "SKIP" for item in RESULTS),
        "workdir": str(WORKDIR),
    }
    try:
        _write_json_atomic(REPORT, payload)
    except OSError:
        # A diagnostic checkpoint must never change the test result.
        pass


def reset_file():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _drop_package_modules():
    for name in sorted(
        (name for name in sys.modules if name == PACKAGE or name.startswith(PACKAGE + ".")),
        key=lambda value: value.count("."),
        reverse=True,
    ):
        sys.modules.pop(name, None)


def load_addon_module(*, fresh=False):
    if fresh:
        _drop_package_modules()
    existing = sys.modules.get(PACKAGE)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(
        PACKAGE,
        SOURCE / "__init__.py",
        submodule_search_locations=[str(SOURCE)],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not create the Frame By Plane package spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)
    return module


def reload_addon_module_in_place(module):
    """Re-execute the package while preserving its module identity.

    ``importlib.reload`` asks the import system to rediscover the package by
    name.  That makes the regression suite depend on the extracted source
    directory being named exactly ``frame_by_plane``, even though the suite's
    direct loader intentionally supports arbitrary checkout and artifact paths.
    Blender's extension updater already has the package object and executes the
    package entry point in place, so rebuild the explicit source spec here too.
    """
    spec = importlib.util.spec_from_file_location(
        PACKAGE,
        SOURCE / "__init__.py",
        submodule_search_locations=[str(SOURCE)],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not recreate the Frame By Plane package spec")
    module.__spec__ = spec
    module.__loader__ = spec.loader
    module.__file__ = str(SOURCE / "__init__.py")
    module.__package__ = PACKAGE
    module.__path__ = [str(SOURCE)]
    spec.loader.exec_module(module)
    return module


def import_addon(*, fresh=False):
    module = load_addon_module(fresh=fresh)
    module.register()
    return module


def unregister_addon(module):
    module.unregister()


def test_version():
    accepted = {(5, 2), (5, 3)}
    if os.environ.get("FBP_ALLOW_UNVALIDATED_BLENDER") == "1":
        accepted.add((5, 4))  # CI canary on the next Blender's daily builds
    assert bpy.app.version[:2] in accepted, bpy.app.version_string
    return bpy.app.version_string


def test_release_sync(_module):
    constants = importlib.import_module(f"{PACKAGE}.constants")
    policy = importlib.import_module(f"{PACKAGE}.support_policy")
    assert constants.FBP_VERSION_STRING == RELEASE_VERSION, (constants.FBP_VERSION_STRING, RELEASE_VERSION)
    assert policy.FBP_LTS_TARGET_VERSION == RELEASE_VERSION, (policy.FBP_LTS_TARGET_VERSION, RELEASE_VERSION)
    assert constants.FBP_FEEDBACK_RELEASE == RELEASE_VERSION
    return RELEASE_VERSION


def test_feedback_update_popup_contract(_module):
    """Keep automatic release notes pending until Preferences is gone."""
    feedback = importlib.import_module(f"{PACKAGE}.feedback")

    class FakeArea:
        def __init__(self, area_type):
            self.type = area_type

    class FakeScreen:
        def __init__(self, *area_types):
            self.areas = tuple(FakeArea(value) for value in area_types)

    class FakeWindow:
        def __init__(self, *area_types):
            self.screen = FakeScreen(*area_types)

    assert not feedback._feedback_windows_show_preferences(())
    assert not feedback._feedback_windows_show_preferences((FakeWindow("VIEW_3D"),))
    assert feedback._feedback_windows_show_preferences((
        FakeWindow("VIEW_3D"),
        FakeWindow("PREFERENCES"),
    ))
    assert feedback._feedback_windows_show_preferences((
        FakeWindow("PREFERENCES", "OUTLINER"),
    ))

    previous_deadline = feedback._FBP_AUTO_PROMPT_DEADLINE
    try:
        feedback._FBP_AUTO_PROMPT_DEADLINE = 1.0
        retry = feedback._defer_auto_prompt_for_preferences(100.0)
        assert retry == feedback.FBP_AUTO_PROMPT_PREFERENCES_POLL_SECONDS
        assert feedback._FBP_AUTO_PROMPT_DEADLINE == (
            100.0 + feedback.FBP_AUTO_PROMPT_WINDOW_SECONDS
        )
    finally:
        feedback._FBP_AUTO_PROMPT_DEADLINE = previous_deadline

    # The splash appears after every installation: fresh, update or reinstall.
    from types import SimpleNamespace as _Prefs

    fresh = _Prefs(whats_new_enabled=True, whats_new_last_seen_version="", whats_new_install_stamp="")
    assert feedback._whats_new_is_pending(fresh)
    upgraded = _Prefs(
        whats_new_enabled=True,
        whats_new_last_seen_version=PREVIOUS_RELEASE,
        whats_new_install_stamp="",
    )
    assert feedback._whats_new_is_pending(upgraded)
    seen = _Prefs(
        whats_new_enabled=True,
        whats_new_last_seen_version=feedback.FBP_CURRENT_RELEASE,
        whats_new_install_stamp=feedback._install_stamp(),
    )
    assert not feedback._whats_new_is_pending(seen)
    reinstalled = _Prefs(
        whats_new_enabled=True,
        whats_new_last_seen_version=feedback.FBP_CURRENT_RELEASE,
        whats_new_install_stamp=feedback.FBP_CURRENT_RELEASE + ":1",
    )
    assert feedback._whats_new_is_pending(reinstalled)
    disabled = _Prefs(whats_new_enabled=False, whats_new_last_seen_version="", whats_new_install_stamp="")
    assert not feedback._whats_new_is_pending(disabled)
    marked = _Prefs(whats_new_enabled=True, whats_new_last_seen_version="", whats_new_install_stamp="")
    assert feedback._mark_whats_new_seen(marked, persist=False)
    assert not feedback._whats_new_is_pending(marked)

    titles = tuple(item[0] for item in feedback.FBP_PUBLIC_RELEASE_ITEMS)
    assert titles == (
        "Lattice Puppet Rig",
        "New Transform Box",
        "Native Modifiers Panel",
        "New Effects",
        "Fewer Popups",
        "Blender 5.2 LTS and 5.3",
    )
    assert all("7.1" not in item[1] for item in feedback.FBP_PUBLIC_RELEASE_ITEMS)
    # Fresh assets must be decoded once; reused assets still refresh on update.
    from types import SimpleNamespace

    class FakeImages:
        def __init__(self):
            self.count = 0
            self.reloads = 0
            self.image = SimpleNamespace(reload=self.reload)

        def __len__(self):
            return self.count

        def reload(self):
            self.reloads += 1

        def load(self, _path, check_existing):
            assert check_existing
            self.count = 1
            return self.image

    fake_images = FakeImages()
    original_bpy = feedback.bpy
    try:
        feedback.bpy = SimpleNamespace(data=SimpleNamespace(images=fake_images))
        assert feedback._load_splash_image_from_disk("cover.png") is fake_images.image
        assert fake_images.reloads == 0
        assert feedback._load_splash_image_from_disk("cover.png") is fake_images.image
        assert fake_images.reloads == 1
    finally:
        feedback.bpy = original_bpy
    return {
        "preferences_detected": True,
        "deadline_suspended": True,
        "release_items": len(titles),
        "fresh_image_decoded_once": True,
    }


def test_control_panel_and_camera_contract(module):
    """Exercise panel placement switches and live camera proxy callbacks."""
    del module
    ui = importlib.import_module(f"{PACKAGE}.ui")

    assert ui.FBP_PT_ImagePlaneData.bl_context == "data"
    assert not getattr(ui.FBP_PT_ImagePlaneData, "bl_parent_id", "")
    assert ui.FBP_PT_ImagePlaneData in ui.ui_classes
    assert ui.FBP_PT_ToolSequence in ui.ui_classes
    assert ui.FBP_PT_FrameByPlaneSidebarAnchor in ui.ui_classes
    assert ui.FBP_PT_ToolSidebarAnchor in ui.ui_classes
    assert ui.FBP_PT_LayerStack.bl_parent_id == ui.FBP_PT_FrameByPlaneSidebarAnchor.bl_idname
    assert ui.FBP_PT_ToolLayerStack.bl_parent_id == ui.FBP_PT_ToolSidebarAnchor.bl_idname
    assert ui.FBP_PT_LayerStack in ui.FBP_PT_ToolLayerStack.__mro__[1:]
    assert ui.FBP_PT_Sequence in ui.FBP_PT_ToolSequence.__mro__[1:]

    class FakePreferences:
        show_control_panel_properties = True
        show_control_panel_n_panel = True
        show_panel_layers = True
        show_panel_grease_pencil = True
        show_panel_layer_settings = True

    original_preferences = ui._fbp_ui_preferences
    original_context_available = ui._fbp_tool_ui_context_available
    original_active_plane = ui._fbp_active_plane_context
    original_scene_gp = ui._fbp_scene_has_drawing_gp
    original_stack_available = ui._fbp_layer_stack_context_available
    try:
        ui._fbp_ui_preferences = lambda _context: FakePreferences()
        ui._fbp_tool_ui_context_available = lambda _context: True
        ui._fbp_active_plane_context = lambda _context: bpy.context.object
        ui._fbp_scene_has_drawing_gp = lambda _context: True

        mesh = bpy.data.meshes.new("FBP Panel Contract Mesh")
        obj = bpy.data.objects.new("FBP Panel Contract Rig", mesh)
        bpy.context.scene.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        assert ui.FBP_PT_LayerStack.poll(bpy.context)
        assert ui.FBP_PT_GreasePencilStack.poll(bpy.context)
        assert ui.FBP_PT_Sequence.poll(bpy.context)
        assert ui.FBP_PT_ToolLayerStack.poll(bpy.context)
        assert ui.FBP_PT_ToolGreasePencilStack.poll(bpy.context)
        assert ui.FBP_PT_ToolSequence.poll(bpy.context)
        assert ui.FBP_PT_ImagePlaneData.poll(bpy.context)

        # No plane in the scene and nothing selected: Layer Settings is
        # hidden in both tabs, the Layers panel (creation UI) stays.
        ui._fbp_active_plane_context = lambda _context: None
        ui._fbp_layer_stack_context_available = lambda _context: False
        obj.select_set(False)
        bpy.context.view_layer.objects.active = None
        assert not ui.FBP_PT_Sequence.poll(bpy.context)
        assert not ui.FBP_PT_ToolSequence.poll(bpy.context)
        assert ui.FBP_PT_LayerStack.poll(bpy.context)
        assert ui.FBP_PT_ToolLayerStack.poll(bpy.context)
        # As soon as a plane exists, Layer Settings is back (with its hint).
        ui._fbp_layer_stack_context_available = lambda _context: True
        assert ui.FBP_PT_Sequence.poll(bpy.context)
        assert ui.FBP_PT_ToolSequence.poll(bpy.context)
    finally:
        ui._fbp_ui_preferences = original_preferences
        ui._fbp_tool_ui_context_available = original_context_available
        ui._fbp_active_plane_context = original_active_plane
        ui._fbp_scene_has_drawing_gp = original_scene_gp
        ui._fbp_layer_stack_context_available = original_stack_available

    bpy.ops.object.select_all(action='DESELECT')
    bpy.ops.object.camera_add()
    camera_object = bpy.context.object
    camera_data = camera_object.data
    scene = bpy.context.scene
    scene.camera = camera_object

    scene.fbp_camera_projection = 'ORTHO'
    assert camera_data.type == 'ORTHO'
    scene.fbp_camera_ortho_scale = 7.25
    assert math.isclose(camera_data.ortho_scale, 7.25)
    scene.fbp_camera_projection = 'PERSP'
    assert camera_data.type == 'PERSP'
    scene.fbp_camera_lens = 63.0
    assert math.isclose(camera_data.lens, 63.0)
    scene.fbp_camera_clip_start = 0.25
    scene.fbp_camera_clip_end = 725.0
    assert math.isclose(camera_data.clip_start, 0.25)
    assert math.isclose(camera_data.clip_end, 725.0)
    scene.fbp_cam_ratio = 'HD_16_9'
    assert (scene.render.resolution_x, scene.render.resolution_y) == (1920, 1080)

    return {
        "data_panel": ui.FBP_PT_ImagePlaneData.bl_idname,
        "tool_panels": [
            ui.FBP_PT_ToolLayerStack.bl_idname,
            ui.FBP_PT_ToolGreasePencilStack.bl_idname,
            ui.FBP_PT_ToolSequence.bl_idname,
        ],
        "n_panel_root_panels": 1,
        "camera_projection": camera_data.type,
        "camera_lens": camera_data.lens,
        "camera_ratio": [scene.render.resolution_x, scene.render.resolution_y],
    }


def test_camera_output_format(_module):
    output = importlib.import_module(f"{PACKAGE}.camera_output")
    core = importlib.import_module(f"{PACKAGE}.core")
    scene = bpy.data.scenes.new("FBP Camera Output Regression")
    try:
        scene.fbp_camera_aspect = '16:9'
        checked = {}
        for key, longest in output.RESOLUTION_PRESETS[1:]:
            scene.fbp_camera_resolution = key
            expected = output.resolution_for_aspect(output.parse_aspect_ratio('16:9'), longest)
            assert (scene.render.resolution_x, scene.render.resolution_y) == expected
            assert scene.fbp_camera_resolution == key
            checked[key] = expected
        scene.fbp_camera_aspect = '9:16'
        assert (scene.render.resolution_x, scene.render.resolution_y) == (7680, 4320)
        output.swap_camera_dimensions(scene)
        assert (scene.render.resolution_x, scene.render.resolution_y) == (4320, 7680)
        scene.fbp_camera_aspect = '1:1'
        assert scene.render.resolution_x == scene.render.resolution_y == 7680
        assert output.swap_camera_dimensions(scene) is False
        scene.fbp_camera_resolution = 'CUSTOM'
        scene.fbp_camera_fit_source_aspect = True
        scene.fbp_camera_dimensions_linked = False
        scene.fbp_camera_width = 1234
        scene.fbp_camera_height = 987
        core.apply_camera_ratio_settings(scene)
        assert (scene.render.resolution_x, scene.render.resolution_y) == (1234, 987)
        assert scene.fbp_camera_aspect == '1234:987'
        assert scene.fbp_cam_ratio == 'CUSTOM'

        assert len(output.ASPECT_PRESETS) == 10
        previous_ratio = 0
        scene.render.resolution_percentage = 37
        for key, label in output.ASPECT_PRESETS:
            with bpy.context.temp_override(scene=scene):
                assert 'FINISHED' in bpy.ops.fbp.set_camera_aspect(preset=key)
            ratio = output.parse_aspect_ratio(scene.fbp_camera_aspect)
            assert ratio >= 1 and ratio > previous_ratio
            assert output.camera_aspect_menu_label(scene) == label
            assert scene.render.resolution_percentage == 37
            original = scene.render.resolution_x, scene.render.resolution_y
            output.swap_camera_dimensions(scene)
            assert (scene.render.resolution_x, scene.render.resolution_y) == original[::-1]
            assert output.camera_aspect_menu_label(scene) == label
            output.swap_camera_dimensions(scene)
            assert (scene.render.resolution_x, scene.render.resolution_y) == original
            previous_ratio = ratio
        scene.fbp_camera_resolution = 'HD'
        scene.fbp_camera_aspect = '4:5'
        assert (scene.render.resolution_x, scene.render.resolution_y) == (1920, 1536)
        assert output.camera_aspect_menu_label(scene) == '4:5'

        class Layout:
            def __init__(self, captured, parent=None, align=False):
                self.captured, self.parent, self.align = captured, parent, align
            def row(self, **kwargs):
                return Layout(self.captured, self, kwargs.get('align', False))
            column = row
            def prop(self, owner, key, **kwargs):
                self.captured[key] = (self, kwargs)
            def label(self, **kwargs):
                self.captured['label_icon'] = kwargs.get('icon')
            def menu(self, identifier, **kwargs):
                self.captured['menu'] = (identifier, kwargs.get('text'))
            def operator(self, identifier, **kwargs):
                assert self.align is False
                self.captured['operator'] = (identifier, kwargs.get('icon'), kwargs.get('text'))
            def popover(self, **kwargs):
                self.captured['presets'] = kwargs
        for resolution in ('HD', 'CUSTOM'):
            scene.fbp_camera_resolution = resolution
            for width in (320, 800):
                for linked in (False, True):
                    scene.fbp_camera_dimensions_linked = linked
                    captured = {}
                    output.draw_camera_output(Layout(captured), scene, available_width=width)
                    assert captured['menu'] == ('FBP_MT_camera_aspect', '4:5')
                    assert captured['label_icon'] == 'IMAGE_BACKGROUND'
                    assert captured['operator'] == ('fbp.swap_camera_dimensions', 'RENDER_SWAP_DIMENSIONS', '')
                    assert captured['presets']['panel'] == 'FBP_PT_camera_format_presets'
                    pixel_row = captured['fbp_camera_width'][0]
                    assert pixel_row is captured['fbp_camera_height'][0]
                    assert pixel_row is captured['fbp_camera_dimensions_linked'][0]
                    assert pixel_row.align is False
                    resolution_row = captured['fbp_camera_resolution'][0]
                    assert (pixel_row.parent is resolution_row) == (width >= 540)
                    assert captured['fbp_camera_width'][1]['text'] == 'Width (px)'
                    assert captured['fbp_camera_height'][1]['text'] == 'Height (px)'
                    assert captured['fbp_camera_dimensions_linked'][1]['icon'] == ('LINKED' if linked else 'UNLINKED')
                    assert set(captured) == {'menu', 'label_icon', 'operator', 'presets',
                        'fbp_camera_resolution', 'fbp_camera_width', 'fbp_camera_height',
                        'fbp_camera_dimensions_linked'}
        icons = bpy.types.UILayout.bl_rna.functions['operator'].parameters['icon'].enum_items
        assert {'IMAGE_BACKGROUND', 'RENDER_SWAP_DIMENSIONS', 'LINKED', 'UNLINKED', 'PRESET'} <= set(icons.keys())
        scene.render.resolution_x = 1200
        scene.render.resolution_y = 800
        assert scene.fbp_camera_aspect == '3:2'
        assert scene.fbp_camera_resolution == 'CUSTOM'
        scene.render.pixel_aspect_x = 2.0
        scene.render.pixel_aspect_y = 1.0
        scene.fbp_camera_aspect = '16:9'
        original = (scene.render.resolution_x, scene.render.resolution_y,
                    scene.render.pixel_aspect_x, scene.render.pixel_aspect_y)
        output.swap_camera_dimensions(scene)
        assert scene.fbp_camera_aspect == '9:16'
        assert scene.render.pixel_aspect_x == 1.0 and scene.render.pixel_aspect_y == 2.0
        output.swap_camera_dimensions(scene)
        assert (scene.render.resolution_x, scene.render.resolution_y,
                scene.render.pixel_aspect_x, scene.render.pixel_aspect_y) == original
        return {'presets': checked, 'aspect_presets': len(output.ASPECT_PRESETS),
                'landscape_default_and_swap': True, 'responsive_pixel_fields': True,
                'native_icons_valid': True, 'non_square_pixel_swap': True,
                'native_output_edits_reflected': True, 'draw_read_only': True}
    finally:
        bpy.data.scenes.remove(scene)


def test_camera_pixels_and_presets(_module):
    output = importlib.import_module(f"{PACKAGE}.camera_output")
    scene = bpy.data.scenes.new('FBP Linked Camera Regression')
    loaded = None
    try:
        def size():
            return scene.render.resolution_x, scene.render.resolution_y
        assert scene.fbp_camera_dimensions_linked is True
        scene.fbp_camera_aspect = '1:1'
        scene.fbp_camera_height = 1000
        assert size() == (1000, 1000)
        scene.fbp_camera_width = 1200
        assert size() == (1200, 1200)
        assert scene.fbp_camera_resolution == 'CUSTOM'
        assert output.camera_aspect_menu_label(scene) == '1:1'
        scene.fbp_camera_aspect = '16:9'
        scene.fbp_camera_width = 1920
        assert size() == (1920, 1080)
        scene.fbp_camera_height = 720
        assert size() == (1280, 720)
        output.swap_camera_dimensions(scene)
        scene.fbp_camera_height = 1920
        assert size() == (1080, 1920)
        scene.fbp_camera_dimensions_linked = False
        scene.fbp_camera_width = 1000
        assert size() == (1000, 1920)
        assert output.camera_aspect_menu_label(scene) == 'Custom'
        scene.fbp_camera_dimensions_linked = True
        assert size() == (1000, 1920)  # Re-link never resizes the image.
        scene.fbp_camera_height = 960
        assert size() == (500, 960)
        assert output.camera_aspect_menu_label(scene) == 'Custom'
        scene.fbp_camera_aspect = '1:1'
        assert output.camera_aspect_menu_label(scene) == '1:1'

        scene.render.pixel_aspect_x = 2.0
        scene.fbp_camera_aspect = '16:9'
        scene.fbp_camera_height = 1080
        assert size() == (960, 1080)
        scene.fbp_camera_width = 1920
        assert size() == (1920, 2160)
        # Reject a linked overflow/underflow atomically, with a visible error.
        scene.render.pixel_aspect_x = 1.0
        scene.fbp_camera_aspect = '32:9'
        original = size()
        scene.fbp_camera_height = 65536
        assert size() == original and scene.get(output._ERROR_KEY)
        scene.fbp_camera_width = 4
        assert size() == original and scene.get(output._ERROR_KEY)
        scene.fbp_camera_width = 1920
        assert size() == (1920, 540) and not scene.get(output._ERROR_KEY)

        scene.render.resolution_percentage = 37
        scene.fbp_camera_dimensions_linked = False
        scene.fbp_camera_width = 1234
        scene.fbp_camera_height = 987
        with bpy.context.temp_override(scene=scene):
            assert bpy.ops.fbp.save_camera_format_preset(name='My Format') == {'FINISHED'}
            assert bpy.ops.fbp.save_camera_format_preset(name='My Format') == {'FINISHED'}
            assert [p.name for p in scene.fbp_camera_format_presets] == ['My Format', 'My Format 2']
            scene.fbp_camera_aspect = '16:9'
            scene.fbp_camera_resolution = 'HD'
            scene.fbp_camera_dimensions_linked = True
            assert bpy.ops.fbp.apply_camera_format_preset(index=0) == {'FINISHED'}
            assert size() == (1234, 987)
            assert not scene.fbp_camera_dimensions_linked
            assert output.camera_aspect_menu_label(scene) == 'Custom'
            assert scene.render.resolution_percentage == 37
            assert bpy.ops.fbp.apply_camera_format_preset(index=99) == {'CANCELLED'}
            assert bpy.ops.fbp.remove_camera_format_preset(index=1) == {'FINISHED'}
            assert bpy.ops.fbp.remove_camera_format_preset(index=99) == {'CANCELLED'}
        # Presets persist with scene data rather than a process-local cache.
        preset_file = WORKDIR / 'camera-format-presets.blend'
        bpy.data.libraries.write(str(preset_file), {scene})
        with bpy.data.libraries.load(str(preset_file), link=False) as (source, target):
            target.scenes = [scene.name]
        loaded = target.scenes[0]
        assert loaded.fbp_camera_format_presets[0].name == 'My Format'
        assert loaded.fbp_camera_format_presets[0].width == 1234
        assert loaded.fbp_camera_format_presets[0].linked is False
        return {'linked_default': True, 'both_axes_and_orientations': True,
                'unlinked_custom_aspect': True, 'non_square_pixels': True,
                'bounds_atomic': True, 'preset_save_apply_remove_persistence': True}
    finally:
        if loaded is not None:
            bpy.data.scenes.remove(loaded)
        bpy.data.scenes.remove(scene)


def _owned_handler_count(handler_list, callback_name, module_suffix):
    return sum(
        1
        for callback in tuple(handler_list)
        if str(getattr(callback, "__name__", "")) == callback_name
        and str(getattr(callback, "__module__", "")).endswith(
            f".{module_suffix}"
        )
    )


def test_effect_evolution_handler_lifecycle(module):
    lifecycle = importlib.import_module(f"{PACKAGE}.lifecycle")
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    callback = geometry.fbp_effect_evolve_frame_change
    callback_name = callback.__name__

    def counts():
        return {
            "pre": _owned_handler_count(
                bpy.app.handlers.frame_change_pre,
                callback_name,
                "geometry_nodes",
            ),
            "post": _owned_handler_count(
                bpy.app.handlers.frame_change_post,
                callback_name,
                "geometry_nodes",
            ),
        }

    assert counts() == {"pre": 0, "post": 1}, counts()
    initial_audit = lifecycle.lifecycle_audit(bpy.context.scene, repair=False)
    assert not [
        issue
        for issue in initial_audit["issues"]
        if callback_name in issue
    ], initial_audit

    # Simulate an interrupted older Repair that left callbacks in both phases.
    bpy.app.handlers.frame_change_pre.extend((callback, callback))
    stale_counts = counts()
    assert stale_counts == {"pre": 2, "post": 1}, stale_counts
    stale_audit = lifecycle.lifecycle_audit(bpy.context.scene, repair=False)
    assert any(callback_name in issue for issue in stale_audit["issues"]), stale_audit

    repaired = lifecycle.lifecycle_audit(bpy.context.scene, repair=True)
    assert counts() == {"pre": 0, "post": 1}, (counts(), repaired)
    assert not [
        issue
        for issue in lifecycle.lifecycle_audit(bpy.context.scene, repair=False)["issues"]
        if callback_name in issue
    ]

    module.unregister()
    assert counts() == {"pre": 0, "post": 0}, counts()
    module.register()
    assert counts() == {"pre": 0, "post": 1}, counts()
    return {
        "phase": "frame_change_post",
        "before_repair": stale_counts,
        "after_repair": counts(),
    }


def _addon_handler_total():
    total = 0
    for list_name in dir(bpy.app.handlers):
        if list_name.startswith("_"):
            continue
        handler_list = getattr(bpy.app.handlers, list_name, None)
        if not isinstance(handler_list, list):
            continue
        total += sum(
            1
            for callback in tuple(handler_list)
            if str(getattr(callback, "__module__", "")).startswith(f"{PACKAGE}.")
        )
    return total


def test_registration_failure_transaction(module):
    runtime = importlib.import_module(f"{PACKAGE}.runtime")
    scheduler = importlib.import_module(f"{PACKAGE}.runtime_scheduler")
    lifecycle = importlib.import_module(f"{PACKAGE}.lifecycle")
    properties_module = importlib.import_module(f"{PACKAGE}.properties")

    module.unregister()
    assert runtime.fbp_registration_state() == "INACTIVE"
    assert not runtime.fbp_registration_busy()

    ordered_modules = []
    original_unregister = {}
    target_index = tuple(module.modules).index(properties_module)
    previous_modules = [
        item
        for item in tuple(module.modules)[:target_index]
        if callable(getattr(item, "register", None))
        and callable(getattr(item, "unregister", None))
    ]
    tracked_modules = previous_modules + [properties_module]
    for tracked in tracked_modules:
        callback = tracked.unregister
        original_unregister[tracked] = callback

        def observed_unregister(callback=callback, name=tracked.__name__):
            ordered_modules.append(name)
            return callback()

        tracked.unregister = observed_unregister

    original_properties_register = properties_module.register

    def forced_register_failure():
        raise RuntimeError("forced registration transaction failure")

    properties_module.register = forced_register_failure
    try:
        try:
            module.register()
        except RuntimeError as exc:
            assert "forced registration transaction failure" in str(exc)
        else:
            raise AssertionError("Injected register failure did not propagate")
    finally:
        properties_module.register = original_properties_register
        for tracked, callback in original_unregister.items():
            tracked.unregister = callback

    expected_order = [properties_module.__name__] + [
        item.__name__ for item in reversed(previous_modules)
    ]
    assert ordered_modules == expected_order, (ordered_modules, expected_order)
    assert runtime.fbp_registration_state() == "FAILED"
    assert not runtime.fbp_registration_busy()
    assert _addon_handler_total() == 0, _addon_handler_total()
    rollback_metrics = scheduler.scheduler_metrics()
    assert rollback_metrics["pending"] == 0, rollback_metrics
    assert not rollback_metrics["dispatcher_registered"], rollback_metrics

    module.register()
    assert runtime.fbp_registration_state() == "ACTIVE"
    assert not runtime.fbp_registration_busy()
    assert not lifecycle.lifecycle_audit(bpy.context.scene, repair=False)["issues"]

    original_scheduler_unregister = scheduler.unregister

    def forced_unregister_failure():
        raise RuntimeError("forced teardown transaction failure")

    scheduler.unregister = forced_unregister_failure
    try:
        module.unregister()
    finally:
        scheduler.unregister = original_scheduler_unregister
    assert runtime.fbp_registration_state() == "FAILED_UNSAFE"
    assert runtime.fbp_registration_busy()
    teardown_metrics = scheduler.scheduler_metrics()
    assert teardown_metrics["pending"] == 0, teardown_metrics
    assert not teardown_metrics["dispatcher_registered"], teardown_metrics

    # The failed scheduler unregister retained no work; restore its normal
    # cleanup before enabling the add-on again in this same Blender session.
    original_scheduler_unregister()
    module.register()
    assert runtime.fbp_registration_state() == "ACTIVE"
    assert not runtime.fbp_registration_busy()
    assert not lifecycle.lifecycle_audit(bpy.context.scene, repair=False)["issues"]
    return {
        "register_failure_state": "FAILED",
        "rollback_modules": len(ordered_modules),
        "handlers_after_rollback": 0,
        "teardown_failure_state": "FAILED_UNSAFE",
        "reenabled": True,
    }


def test_generation_timer_deadline(_module):
    operator_common = importlib.import_module(f"{PACKAGE}.operator_common")

    class Probe:
        pass

    operator = Probe()
    operator._fbp_generation_cancelled = False
    operator._fbp_generation_started = False
    operator._fbp_generation_deadline = 100.20

    event = Probe()
    event.type = "TIMER"
    owned_timer = object()
    event.timer = owned_timer
    operator._fbp_generation_timer = owned_timer

    foreign_event = Probe()
    foreign_event.type = "TIMER"
    foreign_event.timer = object()
    assert not operator_common._fbp_claim_generation_start(
        operator, foreign_event, now=100.20
    )

    assert not operator_common._fbp_claim_generation_start(
        operator, event, now=100.01
    )
    assert not operator._fbp_generation_started
    assert operator_common._fbp_claim_generation_start(
        operator, event, now=100.20
    )
    assert operator._fbp_generation_started
    assert not operator_common._fbp_claim_generation_start(
        operator, event, now=100.21
    )

    cancelled = Probe()
    cancelled._fbp_generation_cancelled = True
    cancelled._fbp_generation_started = False
    cancelled._fbp_generation_deadline = 0.0
    assert not operator_common._fbp_claim_generation_start(
        cancelled, event, now=101.0
    )

    non_timer = Probe()
    non_timer.type = "MOUSEMOVE"
    waiting = Probe()
    waiting._fbp_generation_cancelled = False
    waiting._fbp_generation_started = False
    waiting._fbp_generation_deadline = 0.0
    assert not operator_common._fbp_claim_generation_start(
        waiting, non_timer, now=101.0
    )

    chunk = Probe()
    chunk._fbp_generation_timer = owned_timer
    chunk._fbp_generation_next_due = 200.0
    chunk._fbp_generation_advancing = False
    assert not operator_common._fbp_generation_chunk_is_due(
        chunk, foreign_event, now=200.5
    )
    assert not operator_common._fbp_generation_chunk_is_due(
        chunk, event, now=199.999
    )
    assert operator_common._fbp_generation_chunk_is_due(
        chunk, event, now=200.0
    )
    chunk._fbp_generation_advancing = True
    assert not operator_common._fbp_generation_chunk_is_due(
        chunk, event, now=201.0
    )
    return {
        "deadline_seconds": 0.20,
        "foreign_timer_before_deadline": "ignored",
        "single_claim": True,
        "cancelled_claim": False,
        "foreign_1ms_timer_ignored": True,
        "one_step_per_deadline": True,
        "reentrancy_guard": True,
    }


def test_generation_progress_and_rollback(_module):
    operator_import = importlib.import_module(f"{PACKAGE}.operator_import")

    class Probe:
        pass

    operator = Probe()

    def steps():
        yield {"completed": 0, "total": 2, "step": "Prepare", "cancellable": True}
        yield {"completed": 1, "total": 2, "step": "Build", "cancellable": False}
        return {'FINISHED'}

    try:
        result = operator_import._fbp_drain_generation_iterator(
            bpy.context,
            operator,
            steps(),
        )
    finally:
        bpy.context.window_manager.progress_end()
    assert result == {'FINISHED'}, result
    assert operator._fbp_generation_progress_completed == 1
    assert operator._fbp_generation_progress_total == 2

    names = {
        "object": "FBP Rollback Test Object",
        "mesh": "FBP Rollback Test Mesh",
        "material": "FBP Rollback Test Material",
        "image": "FBP Rollback Test Image",
        "nodes": "FBP Rollback Test Nodes",
    }
    before = {
        "objects": len(bpy.data.objects),
        "meshes": len(bpy.data.meshes),
        "materials": len(bpy.data.materials),
        "images": len(bpy.data.images),
        "node_groups": len(bpy.data.node_groups),
    }
    snapshot = operator_import._fbp_multiplane_runtime_snapshot(bpy.context)
    try:
        mesh = bpy.data.meshes.new(names["mesh"])
        obj = bpy.data.objects.new(names["object"], mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj.is_fbp_control = True
        material = bpy.data.materials.new(names["material"])
        mesh.materials.append(material)
        bpy.data.images.new(names["image"], width=8, height=8)
        bpy.data.node_groups.new(names["nodes"], "GeometryNodeTree")
        assert operator_import._fbp_rollback_unexpected_multiplane_build(
            bpy.context,
            snapshot,
        )
        after = {
            "objects": len(bpy.data.objects),
            "meshes": len(bpy.data.meshes),
            "materials": len(bpy.data.materials),
            "images": len(bpy.data.images),
            "node_groups": len(bpy.data.node_groups),
        }
        assert after == before, (before, after)
    finally:
        obj = bpy.data.objects.get(names["object"])
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        for collection_name, key in (
            ("meshes", "mesh"),
            ("materials", "material"),
            ("images", "image"),
            ("node_groups", "nodes"),
        ):
            collection = getattr(bpy.data, collection_name)
            datablock = collection.get(names[key])
            if datablock is not None and int(getattr(datablock, "users", 0) or 0) == 0:
                collection.remove(datablock)
    return {
        "progress_steps": 2,
        "rollback_restored": True,
        "datablock_types": sorted(before),
    }


def test_incremental_generation_owner_contract(_module):
    coordinator = importlib.import_module(f"{PACKAGE}.generation_transaction")

    coordinator.retire_active_generation(
        bpy.context,
        reason="regression preflight",
        rollback=True,
    )
    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_generation_a",
        mode="Regression A",
    )
    assert owner is not None, refusal
    assert owner.token
    assert owner.operator_id == "fbp.test_generation_a"
    assert owner.scene_pointer == bpy.context.scene.as_pointer()

    blocked, blocked_reason = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_generation_b",
        mode="Regression B",
    )
    assert blocked is None
    assert "Regression A" in blocked_reason, blocked_reason
    assert coordinator.active_generation_snapshot()["token"] == owner.token

    owned_mesh = bpy.data.meshes.new("FBP Owned Journal Mesh")
    owned_object = bpy.data.objects.new("FBP Owned Journal Object", owned_mesh)
    bpy.context.scene.collection.objects.link(owned_object)
    owner.record_datablock(owned_mesh, kind="MESH")
    owner.record_datablock(owned_object, kind="OBJECT")

    foreign_mesh = bpy.data.meshes.new("FBP Foreign Journal Mesh")
    foreign_object = bpy.data.objects.new("FBP Foreign Journal Object", foreign_mesh)
    bpy.context.scene.collection.objects.link(foreign_object)
    rollback = coordinator.retire_active_generation(
        bpy.context,
        reason="regression cancellation",
        rollback=True,
    )
    assert rollback["verified"], rollback
    assert not rollback["failed"], rollback
    assert not rollback["remaining"], rollback
    assert bpy.data.objects.get("FBP Owned Journal Object") is None
    assert bpy.data.meshes.get("FBP Owned Journal Mesh") is None
    assert bpy.data.objects.get("FBP Foreign Journal Object") is foreign_object
    assert bpy.data.meshes.get("FBP Foreign Journal Mesh") is foreign_mesh
    assert coordinator.active_generation_snapshot() == {}

    bpy.data.objects.remove(foreign_object, do_unlink=True)
    if foreign_mesh.users == 0:
        bpy.data.meshes.remove(foreign_mesh)
    return {
        "exclusive_owner": True,
        "owner_token": "uuid",
        "foreign_datablock_preserved": True,
        "rollback_verified": True,
    }


def test_incremental_progress_owner_contract(_module):
    coordinator = importlib.import_module(f"{PACKAGE}.generation_transaction")

    class ProgressProbe:
        def __init__(self):
            self.calls = []

        def progress_begin(self, minimum, maximum):
            self.calls.append(("begin", minimum, maximum))

        def progress_update(self, value):
            self.calls.append(("update", value))

        def progress_end(self):
            self.calls.append(("end",))

    probe = ProgressProbe()
    progress = coordinator.GenerationProgressOwner(probe, token="progress-token")
    assert progress.begin()
    assert not progress.begin()
    assert progress.update(0.0, phase="prepare")
    assert progress.update(0.50, phase="build")
    assert progress.update(0.25, phase="late-stale-update")
    assert progress.update(1.0, phase="commit")
    assert progress.end()
    assert not progress.end()
    assert not progress.update(1.0, phase="after-end")

    begins = [call for call in probe.calls if call[0] == "begin"]
    updates = [call[1] for call in probe.calls if call[0] == "update"]
    ends = [call for call in probe.calls if call[0] == "end"]
    assert len(begins) == 1, probe.calls
    assert len(ends) == 1, probe.calls
    assert updates == sorted(updates), updates
    assert updates[-1] == 100.0, updates
    return {
        "begin_calls": len(begins),
        "end_calls": len(ends),
        "monotonic_updates": updates,
        "updates_after_end": 0,
    }


def test_fast_import_preserves_global_undo(_module):
    importer = importlib.import_module(f"{PACKAGE}.importer")
    preferences = bpy.context.preferences.edit
    original = bool(preferences.use_global_undo)
    observations = []
    try:
        for initial in (True, False):
            preferences.use_global_undo = initial
            importer.fbp_begin_fast_import(bpy.context)
            try:
                observations.append(bool(preferences.use_global_undo))
                assert bool(preferences.use_global_undo) is initial
            finally:
                importer.fbp_abort_fast_import(bpy.context)
            assert bool(preferences.use_global_undo) is initial
    finally:
        preferences.use_global_undo = original
        importer.fbp_abort_fast_import(bpy.context)
    return {
        "initial_true_preserved": observations[0],
        "initial_false_preserved": not observations[1],
        "depth": importer.fbp_fast_import_depth(),
    }


def test_incremental_user_state_rollback(_module):
    coordinator = importlib.import_module(f"{PACKAGE}.generation_transaction")
    scene = bpy.context.scene
    mesh = bpy.data.meshes.new("FBP User State Mesh")
    original = bpy.data.objects.new("FBP User State Active", mesh)
    scene.collection.objects.link(original)
    bpy.ops.object.select_all(action='DESELECT')
    original.select_set(True)
    bpy.context.view_layer.objects.active = original
    scene.cursor.location = (1.0, 2.0, 3.0)
    scene.tool_settings.transform_pivot_point = 'CURSOR'
    scene.render.resolution_x = 1234
    scene.render.resolution_y = 567
    scene.render.pixel_aspect_x = 2.0
    scene.render.pixel_aspect_y = 3.0
    before_directory = str(WORKDIR / "before-transaction")
    mutated_directory = str(WORKDIR / "mutated-transaction")
    scene.fbp_last_directory = before_directory

    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_user_state",
        mode="User State Regression",
    )
    assert owner is not None, refusal
    bpy.ops.object.select_all(action='DESELECT')
    scene.cursor.location = (9.0, 9.0, 9.0)
    scene.tool_settings.transform_pivot_point = 'MEDIAN_POINT'
    scene.render.resolution_x = 16
    scene.render.resolution_y = 16
    scene.render.pixel_aspect_x = 1.0
    scene.render.pixel_aspect_y = 1.0
    scene.fbp_last_directory = mutated_directory

    rollback = coordinator.retire_active_generation(
        bpy.context,
        reason="state regression",
        rollback=True,
    )
    assert rollback["verified"], rollback
    assert tuple(scene.cursor.location) == (1.0, 2.0, 3.0)
    assert scene.tool_settings.transform_pivot_point == 'CURSOR'
    assert scene.render.resolution_x == 1234
    assert scene.render.resolution_y == 567
    assert scene.render.pixel_aspect_x == 2.0
    assert scene.render.pixel_aspect_y == 3.0
    assert scene.fbp_last_directory == before_directory
    assert bpy.context.view_layer.objects.active is original
    assert original.select_get()

    bpy.data.objects.remove(original, do_unlink=True)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)
    return {
        "selection": "restored",
        "active_object": "restored",
        "camera_cursor_pivot": "restored",
        "resolution_aspect": "restored",
        "last_directory": "restored",
    }


def test_incremental_lifecycle_and_deep_rollback(_module):
    coordinator = importlib.import_module(f"{PACKAGE}.generation_transaction")
    handlers = importlib.import_module(f"{PACKAGE}.handlers")
    runtime = importlib.import_module(f"{PACKAGE}.runtime")
    scene = bpy.context.scene

    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_deep_rollback",
        mode="Deep Rollback",
    )
    assert owner is not None, refusal
    root = bpy.data.collections.new("FBP Journal Depth 00")
    scene.collection.children.link(root)
    owner.record_collection(root)
    parent = root
    for depth in range(1, 20):
        child = bpy.data.collections.new(f"FBP Journal Depth {depth:02d}")
        parent.children.link(child)
        owner.record_collection(child)
        parent = child

    owned_material = bpy.data.materials.new("FBP Owned Journal Material")
    owned_image = bpy.data.images.new("FBP Owned Journal Image", width=4, height=4)
    owner.record_datablock(owned_material, kind="MATERIAL")
    owner.record_datablock(owned_image, kind="IMAGE")
    foreign_material = bpy.data.materials.new("FBP Foreign Journal Material")
    foreign_image = bpy.data.images.new("FBP Foreign Journal Image", width=4, height=4)
    second_scene = bpy.data.scenes.new("FBP Concurrent Scene")
    fake_context = type("SceneContext", (), {"scene": second_scene})()
    blocked, blocked_reason = coordinator.acquire_generation(
        fake_context,
        operator_id="fbp.test_other_scene",
        mode="Other Scene",
    )
    assert blocked is None and "Deep Rollback" in blocked_reason
    rollback = coordinator.retire_active_generation(
        bpy.context,
        reason="deep rollback regression",
        rollback=True,
    )
    assert rollback["verified"], rollback
    assert sum(item.startswith("COLLECTION:") for item in rollback["removed"]) == 20, rollback
    assert bpy.data.materials.get(foreign_material.name) is foreign_material
    assert bpy.data.images.get(foreign_image.name) is foreign_image
    assert bpy.data.materials.get("FBP Owned Journal Material") is None
    assert bpy.data.images.get("FBP Owned Journal Image") is None
    bpy.data.materials.remove(foreign_material)
    bpy.data.images.remove(foreign_image)
    bpy.data.scenes.remove(second_scene)

    # Deterministic failure immediately after a yielded phase must use the same
    # verified rollback path.
    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_failpoint",
        mode="Failure Injection",
    )
    assert owner is not None, refusal
    fail_mesh = bpy.data.meshes.new("FBP Failpoint Mesh")
    fail_object = bpy.data.objects.new("FBP Failpoint Object", fail_mesh)
    scene.collection.objects.link(fail_object)
    owner.record_datablock(fail_mesh, kind="MESH")
    owner.record_datablock(fail_object, kind="OBJECT")
    coordinator.arm_generation_failpoint("AFTER_YIELD")
    try:
        owner.checkpoint("AFTER_YIELD", completed_steps=1, total_steps=2)
        raise AssertionError("Incremental failpoint did not trigger")
    except RuntimeError as exc:
        assert "AFTER_YIELD" in str(exc)
    failpoint_rollback = coordinator.retire_active_generation(
        bpy.context,
        reason="injected after yield",
        rollback=True,
    )
    assert failpoint_rollback["verified"], failpoint_rollback

    # load_pre must retire before Blender replaces Main.
    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_load_pre",
        mode="Load Lifecycle",
    )
    assert owner is not None, refusal
    load_mesh = bpy.data.meshes.new("FBP Load Pre Mesh")
    load_object = bpy.data.objects.new("FBP Load Pre Object", load_mesh)
    scene.collection.objects.link(load_object)
    owner.record_datablock(load_mesh, kind="MESH")
    owner.record_datablock(load_object, kind="OBJECT")
    handlers.fbp_load_pre_handler(None)
    assert coordinator.active_generation_snapshot() == {}
    assert bpy.data.objects.get("FBP Load Pre Object") is None
    handlers.fbp_set_undo_guard(False)
    runtime.fbp_runtime_set("fbp_pause_managed_timers", False)

    # importlib.reload executes the early retirement hook before accepting a
    # new owner from the reloaded module generation.
    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_reload",
        mode="Reload Lifecycle",
    )
    assert owner is not None, refusal
    reload_mesh = bpy.data.meshes.new("FBP Reload Mesh")
    reload_object = bpy.data.objects.new("FBP Reload Object", reload_mesh)
    scene.collection.objects.link(reload_object)
    owner.record_datablock(reload_mesh, kind="MESH")
    owner.record_datablock(reload_object, kind="OBJECT")
    coordinator = importlib.reload(coordinator)
    assert coordinator.active_generation_snapshot() == {}
    assert bpy.data.objects.get("FBP Reload Object") is None

    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.test_unregister",
        mode="Unregister Lifecycle",
    )
    assert owner is not None, refusal
    unregister_mesh = bpy.data.meshes.new("FBP Unregister Mesh")
    unregister_object = bpy.data.objects.new("FBP Unregister Object", unregister_mesh)
    scene.collection.objects.link(unregister_object)
    owner.record_datablock(unregister_mesh, kind="MESH")
    owner.record_datablock(unregister_object, kind="OBJECT")
    coordinator.unregister()
    assert coordinator.active_generation_snapshot() == {}
    assert bpy.data.objects.get("FBP Unregister Object") is None
    coordinator.register()
    return {
        "different_scene_refused": True,
        "nested_collection_depth": 20,
        "foreign_material_preserved": True,
        "foreign_image_preserved": True,
        "failure_after_yield": "verified rollback",
        "load_pre": "retired",
        "reload_scripts": "retired",
        "unregister": "retired",
    }


def test_synchronous_media_generation(_module):
    operator_import = importlib.import_module(f"{PACKAGE}.operator_import")
    scene = bpy.context.scene
    assert hasattr(bpy.types.Scene, "fbp_project_path")
    assert hasattr(bpy.types.Scene, "fbp_last_directory")
    assert hasattr(scene, "fbp_project_path")
    assert hasattr(scene, "fbp_last_directory")

    reports = []

    class MissingImportProperties:
        pass

    class ReportingOperator:
        def report(self, level, message):
            reports.append((set(level), str(message)))

    incomplete_result = operator_import.FBP_OT_ImportSingleImage.invoke(
        ReportingOperator(),
        type("ImportContext", (), {"scene": MissingImportProperties()})(),
        None,
    )
    assert incomplete_result == {'CANCELLED'}, incomplete_result
    assert reports and reports[-1][0] == {'ERROR'}, reports
    assert "not fully registered" in reports[-1][1], reports

    class StaleImportScene:
        def __getattribute__(self, name):
            if str(name).startswith("fbp_"):
                raise ReferenceError("StructRNA of type Scene has been removed")
            return super().__getattribute__(name)

    stale_result = operator_import.FBP_OT_ImportSingleImage.invoke(
        ReportingOperator(),
        type("StaleImportContext", (), {"scene": StaleImportScene()})(),
        None,
    )
    assert stale_result == {'CANCELLED'}, stale_result
    assert reports[-1][0] == {'ERROR'}, reports
    assert "not fully registered" in reports[-1][1], reports

    directory_probe = type(
        "ImportDirectoryProbe",
        (),
        {"fbp_project_path": "", "fbp_last_directory": str(WORKDIR)},
    )()
    assert operator_import._fbp_scene_import_directory(directory_probe) == str(WORKDIR)

    fixture_path = WORKDIR / "fbp_generation_fixture.png"
    fixture_image = bpy.data.images.new(
        "FBP Generation Fixture Source",
        width=16,
        height=16,
        alpha=True,
    )
    try:
        fixture_image.generated_color = (0.2, 0.4, 0.8, 1.0)
        fixture_image.filepath_raw = str(fixture_path)
        fixture_image.file_format = 'PNG'
        fixture_image.save()
    finally:
        bpy.data.images.remove(fixture_image)
    assert fixture_path.is_file(), fixture_path

    snapshot = operator_import._fbp_multiplane_runtime_snapshot(bpy.context)
    before_rigs = {
        obj.as_pointer()
        for obj in bpy.context.scene.objects
        if bool(getattr(obj, "is_fbp_control", False))
    }
    operator_class = operator_import.FBP_OT_ImportSequence
    temporary_registration = getattr(bpy.types, operator_class.__name__, None) is None
    if temporary_registration:
        bpy.utils.register_class(operator_class)
    try:
        result = bpy.ops.fbp.import_sequence(
            'EXEC_DEFAULT',
            synchronous=True,
            filepath=str(fixture_path),
            directory=str(fixture_path.parent),
            media_filter='IMAGES',
        )
        assert result == {'FINISHED'}, result
        generated = [
            obj
            for obj in bpy.context.scene.objects
            if bool(getattr(obj, "is_fbp_control", False))
            and obj.as_pointer() not in before_rigs
        ]
        assert len(generated) == 1, [obj.name for obj in generated]
        # Clean success reports are intentionally cleared after UI finalization;
        # warning/cancel reports remain available for diagnostics.
        assert operator_import._fbp_generation_report(bpy.context) == {}
    finally:
        assert operator_import._fbp_rollback_unexpected_multiplane_build(
            bpy.context,
            snapshot,
        )
        if temporary_registration:
            bpy.utils.unregister_class(operator_class)

    # An Image Sequence can set the Scene In/Out to its animation (off by default).
    sequence_names = []
    for index in range(1, 4):
        frame_image = bpy.data.images.new(f"FBP Range Fixture {index}", width=8, height=8, alpha=True)
        try:
            frame_image.generated_color = (0.1 * index, 0.3, 0.6, 1.0)
            frame_image.filepath_raw = str(WORKDIR / f"fbp_range_{index:04d}.png")
            frame_image.file_format = 'PNG'
            frame_image.save()
        finally:
            bpy.data.images.remove(frame_image)
        sequence_names.append(f"fbp_range_{index:04d}.png")
    scene = bpy.context.scene
    assert scene.fbp_pre_match_scene_range is False
    previous = (scene.frame_start, scene.frame_end, scene.fbp_pre_duration, scene.frame_current)
    scene.frame_start, scene.frame_end = 1, 250
    scene.frame_current = 11
    scene.fbp_pre_duration = 2
    scene.fbp_pre_match_scene_range = True
    snapshot = operator_import._fbp_multiplane_runtime_snapshot(bpy.context)
    if temporary_registration:
        bpy.utils.register_class(operator_class)
    try:
        result = bpy.ops.fbp.import_sequence(
            'EXEC_DEFAULT',
            synchronous=True,
            filepath=str(WORKDIR / sequence_names[0]),
            directory=str(WORKDIR),
            files=[{"name": name} for name in sequence_names],
            media_filter='IMAGES',
        )
        assert result == {'FINISHED'}, result
        new_rig = [
            obj
            for obj in scene.objects
            if bool(getattr(obj, "is_fbp_control", False))
            and obj.as_pointer() not in before_rigs
        ][-1]
        first = int(new_rig.fbp_start_frame)
        assert (scene.frame_start, scene.frame_end) == (first, first + 5), (
            first,
            scene.frame_start,
            scene.frame_end,
        )
    finally:
        assert operator_import._fbp_rollback_unexpected_multiplane_build(bpy.context, snapshot)
        if temporary_registration:
            bpy.utils.unregister_class(operator_class)
        scene.fbp_pre_match_scene_range = False
        scene.frame_start, scene.frame_end, scene.fbp_pre_duration, scene.frame_current = previous
    return {
        "fixture": str(fixture_path),
        "generated_rigs": 1,
        "background_mode": bool(bpy.app.background),
        "rollback_restored": True,
        "partial_registration_guard": True,
        "stale_scene_guard": True,
    }


def test_register_cycles():
    module = import_addon(fresh=True)
    for cycle in range(3):
        scheduler = importlib.import_module(f"{PACKAGE}.runtime_scheduler")
        assert scheduler.scheduler_accepting_tasks(), f"cycle {cycle}: scheduler not accepting"
        marker = []

        def deferred_probe():
            marker.append(True)
            return None

        assert scheduler.schedule_task(
            f"tests.reload_probe.{cycle}",
            deferred_probe,
            delay=60.0,
            category="tests",
        )
        assert scheduler.task_count(category="tests") == 1
        unregister_addon(module)
        assert not scheduler.scheduler_accepting_tasks()
        assert scheduler.task_count() == 0, scheduler.scheduler_snapshot()
        module = import_addon(fresh=True)

    # Blender's extension updater normally reloads the existing package object
    # rather than deleting every module first. Exercise that separate lifecycle
    # so previous-generation timer globals and class references are retired.
    scheduler = importlib.import_module(f"{PACKAGE}.runtime_scheduler")
    unregister_addon(module)
    assert not scheduler.scheduler_accepting_tasks()
    module = reload_addon_module_in_place(module)
    module.register()
    scheduler = importlib.import_module(f"{PACKAGE}.runtime_scheduler")
    assert scheduler.scheduler_accepting_tasks()
    assert scheduler.task_count(category="tests") == 0
    return module, "3 clean reloads plus 1 in-place extension reload; scheduler quiescent"


def test_scheduler_rna_capture(_module):
    scheduler = importlib.import_module(f"{PACKAGE}.runtime_scheduler")
    scene = bpy.context.scene

    deep_payload = {"a": [{"b": [{"c": [{"d": scene}]}]}]}
    def unsafe_default(payload=deep_payload):
        return None
    assert not scheduler.schedule_task(
        "tests.unsafe_nested_rna", unsafe_default, delay=60.0, category="tests"
    )

    class SlottedCallback:
        __slots__ = ("payload",)
        def __init__(self, payload):
            self.payload = payload
        def __call__(self):
            return None

    assert not scheduler.schedule_task(
        "tests.unsafe_slotted_rna", SlottedCallback({"scene": scene}),
        delay=60.0, category="tests",
    )
    safe_payload = {"a": [{"b": [1, 2, 3, "safe"]}]}
    assert scheduler.schedule_task(
        "tests.safe_nested_primitives", lambda payload=safe_payload: None,
        delay=60.0, category="tests",
    )
    assert scheduler.cancel_task("tests.safe_nested_primitives")

    # The safety scan must fail closed rather than accepting an opaque payload
    # merely because its nesting exceeds the bounded traversal contract.
    too_deep = value = {}
    for index in range(12):
        child = {}
        value[f"level_{index}"] = child
        value = child
    value["leaf"] = "primitive"
    assert not scheduler.schedule_task(
        "tests.inconclusive_deep_payload", lambda payload=too_deep: None,
        delay=60.0, category="tests",
    )
    oversized_payload = {f"item_{index}": index for index in range(96)}
    assert not scheduler.schedule_task(
        "tests.inconclusive_oversized_payload", lambda payload=oversized_payload: None,
        delay=60.0, category="tests",
    )

    # Facade registries must also revalidate their real payload at dispatch.
    # The scheduler itself only owns the wrapper runner, so mutable callbacks
    # could otherwise acquire RNA after registration and bypass the guard.
    safe_tasks = importlib.import_module(f"{PACKAGE}.safe_tasks")
    facade_payload = {"target": "safe"}
    facade_calls = []
    def facade_callback(payload=facade_payload):
        facade_calls.append(payload["target"])
        return None
    assert safe_tasks.schedule_once(
        "tests.mutable_safe_facade", facade_callback, first_interval=60.0
    )
    facade_payload["target"] = scene
    facade_runner = scheduler.task_callback("tests.mutable_safe_facade")
    assert callable(facade_runner)
    assert facade_runner() is None
    assert not facade_calls
    scheduler.cancel_task("tests.mutable_safe_facade")

    managed = importlib.import_module(f"{PACKAGE}.managed_timers")
    managed_payload = {"target": "safe"}
    managed_calls = []
    def managed_callback(payload=managed_payload):
        managed_calls.append(payload["target"])
        return None
    assert managed.fbp_register_timer_once(managed_callback, 60.0)
    managed_payload["target"] = scene
    managed_key = managed._scheduler_key(managed_callback)
    managed_runner = scheduler.task_callback(managed_key)
    assert callable(managed_runner)
    assert managed_runner() is None
    assert not managed_calls
    managed.fbp_unregister_managed_timer(managed_callback)

    metrics = scheduler.scheduler_metrics()
    assert int(metrics.get("rna_callbacks_rejected", 0)) >= 6, metrics
    assert int(metrics.get("rna_scans_inconclusive", 0)) >= 2, metrics
    return (
        "RNA captures, inconclusive payloads and post-registration facade mutations rejected; "
        "bounded primitive payload accepted"
    )


def test_collections(_module):
    layers = importlib.import_module(f"{PACKAGE}.layers")
    ui_layout = importlib.import_module(f"{PACKAGE}.ui_layout")
    scene = bpy.context.scene
    root = layers.get_or_create_child_collection(scene.collection, "FBP Test Root")
    child = layers.get_or_create_child_collection(root, "FBP Test Child")
    nested = layers.get_or_create_child_collection(child, "FBP Test Nested")
    mesh = bpy.data.meshes.new("FBP Test Mesh")
    obj = bpy.data.objects.new("FBP Test Object", mesh)
    nested.objects.link(obj)

    for index in range(80):
        obj.hide_viewport = not obj.hide_viewport
        obj.hide_render = not obj.hide_render
        root.fbp_collapsed = bool(index & 1)
        root.fbp_collapsed = False
        if index % 8 == 0:
            ui_layout.fbp_refresh_layer_tree_rows(bpy.context)
            ui_layout.fbp_refresh_layer_tree_group_snapshots(bpy.context)

    child.children.unlink(nested)
    root.children.link(nested)
    ui_layout.fbp_refresh_layer_tree_rows(bpy.context)
    bpy.data.collections.remove(child)
    ui_layout.fbp_invalidate_layer_tree_snapshot(scene)
    ui_layout.fbp_refresh_layer_tree_rows(bpy.context)
    tree = layers.fbp_build_canonical_collection_tree(scene)
    assert obj.name in bpy.data.objects and nested.name in bpy.data.collections
    assert tree["root"] is scene.collection
    return "managed create/reparent/toggle/delete plus scalar Layer Tree snapshots"


def test_undo_redo(_module):
    override = None
    for window in tuple(bpy.context.window_manager.windows):
        for area in tuple(window.screen.areas):
            if area.type != "VIEW_3D":
                continue
            region = next(
                (candidate for candidate in area.regions if candidate.type == "WINDOW"),
                None,
            )
            if region is not None:
                override = {"window": window, "screen": window.screen, "area": area, "region": region}
                break
        if override is not None:
            break
    if override is None:
        raise SkipTest("Undo operators need an interactive View3D context")
    with bpy.context.temp_override(**override):
        if not bpy.ops.ed.undo_push.poll():
            raise SkipTest("Undo push is unavailable in the interactive View3D context")
        bpy.ops.mesh.primitive_plane_add()
        obj = bpy.context.object
        obj.name = "FBP Undo Target"
        for index in range(20):
            obj.location.x = index
            bpy.ops.ed.undo_push(message=f"FBP test {index}")
        if not bpy.ops.ed.undo.poll():
            raise SkipTest("Undo history was not exposed after 20 pushes")
        undo_count = 0
        for _ in range(20):
            if not bpy.ops.ed.undo.poll():
                break
            bpy.ops.ed.undo()
            undo_count += 1
        redo_count = 0
        for _ in range(undo_count):
            if not bpy.ops.ed.redo.poll():
                break
            bpy.ops.ed.redo()
            redo_count += 1
    if bpy.app.background:
        assert undo_count >= 1 and redo_count == undo_count, (undo_count, redo_count)
    else:
        assert undo_count == 20 and redo_count == 20, (undo_count, redo_count)
    assert bpy.data.objects.get("FBP Undo Target") is not None
    return {
        "pushes": 20,
        "undo": undo_count,
        "redo": redo_count,
        "interactive_20_cycle_requirement": not bpy.app.background,
    }


def test_scrub_bar_regressions(_module):
    scrub = importlib.import_module(f"{PACKAGE}.grease_pencil_scrub")
    bridge = importlib.import_module(f"{PACKAGE}.grease_pencil_bridge")
    icons = importlib.import_module(f"{PACKAGE}.ui_icons")

    vertical = scrub.scrub_overlay_layout(
        900,
        600,
        position="LEFT",
        ui_scale=1.0,
        length_ratio=0.5,
        edge_offset=180.0,
    )
    base_x = float(vertical["x"])
    assert scrub.magnetic_scrub_axis_offset(
        base_x + 150.0,
        300.0,
        vertical,
        capture_px=96.0,
    ) == 0.0
    assert math.isclose(
        scrub.magnetic_scrub_axis_offset(
            base_x + 24.0,
            300.0,
            vertical,
            capture_px=96.0,
        ),
        24.0,
        abs_tol=1.0e-6,
    )
    outer = scrub.magnetic_scrub_axis_offset(
        base_x + 72.0,
        300.0,
        vertical,
        capture_px=96.0,
    )
    assert 0.0 < outer < 72.0
    assert scrub.magnetic_scrub_axis_offset(
        base_x + 24.0,
        800.0,
        vertical,
        capture_px=96.0,
    ) == 0.0

    assert not scrub.scrub_magnet_should_release(
        "TIMER",
        event_in_window=False,
        cursor_in_owned_window=True,
    )
    assert scrub.scrub_magnet_should_release(
        "TIMER",
        event_in_window=True,
        cursor_in_owned_window=False,
    )
    assert scrub.scrub_magnet_should_release(
        "MOUSEMOVE",
        event_in_window=False,
        cursor_in_owned_window=True,
    )

    horizontal = scrub.scrub_overlay_layout(
        900,
        600,
        position="BOTTOM",
        ui_scale=1.0,
        length_ratio=0.5,
        edge_offset=120.0,
    )
    direct = scrub.direct_scrub_mapping_factor(
        (horizontal["x0"] + horizontal["x1"]) * 0.5,
        horizontal["y"],
        horizontal,
        capture_px=96.0,
        inner_px=12.0,
        strength=1.0,
    )
    transition = scrub.direct_scrub_mapping_factor(
        (horizontal["x0"] + horizontal["x1"]) * 0.5,
        horizontal["y"] + 48.0,
        horizontal,
        capture_px=96.0,
        inner_px=12.0,
        strength=1.0,
    )
    relative = scrub.direct_scrub_mapping_factor(
        (horizontal["x0"] + horizontal["x1"]) * 0.5,
        horizontal["y"] + 120.0,
        horizontal,
        capture_px=96.0,
        inner_px=12.0,
        strength=1.0,
    )
    assert direct == 1.0
    assert 0.0 < transition < 1.0
    assert relative == 0.0

    class RangeScene:
        frame_start = 1
        frame_end = 250
        use_preview_range = False

    for center, count, expected in (
        (50, 50, (25, 74)),
        (1, 50, (1, 50)),
        (250, 50, (201, 250)),
    ):
        display = scrub.scrub_display_range(RangeScene(), center, count)
        assert display == expected, (center, count, display)
        assert display[1] - display[0] + 1 == count

    # Relative scrubbing is exact at the magnet range and speeds up with the
    # pointer's distance from the bar, reaching the far speed after the ramp.
    assert scrub.scrub_distance_gain(40.0, 96.0, 320.0, 2.0) == 1.0
    halfway = scrub.scrub_distance_gain(96.0 + 160.0, 96.0, 320.0, 2.0)
    assert 1.0 < halfway < 2.0, halfway
    assert math.isclose(scrub.scrub_distance_gain(2000.0, 96.0, 320.0, 2.0), 2.0)
    assert scrub.scrub_distance_gain(97.0, 96.0, 0.0, 3.0) == 3.0

    # Releasing < glides back with ease-in-out and lands exactly on the start.
    # Scrubbing writes the frame like the Timeline when Audio Scrubbing is on.
    audio_scene = bpy.context.scene
    audio_previous = (bool(audio_scene.use_audio_scrub), int(audio_scene.frame_current))
    for audio_on, frame in ((True, 7), (False, 9)):
        audio_scene.use_audio_scrub = audio_on
        scrub.scrub_scene_frame(audio_scene, frame)
        assert audio_scene.frame_current == frame
    # Without Allow Negative Frames the playhead stops at 0, like Blender's own scrubbing.
    edit_prefs = bpy.context.preferences.edit
    negative_previous = bool(edit_prefs.use_negative_frames)
    try:
        edit_prefs.use_negative_frames = False
        scrub.scrub_scene_frame(audio_scene, -5)
        assert audio_scene.frame_current == 0, audio_scene.frame_current
        edit_prefs.use_negative_frames = True
        scrub.scrub_scene_frame(audio_scene, -5)
        assert audio_scene.frame_current == -5, audio_scene.frame_current
    finally:
        edit_prefs.use_negative_frames = negative_previous
    audio_scene.use_audio_scrub, audio_scene.frame_current = audio_previous
    assert scrub.FBP_OT_TimelineHoldScrub in scrub._classes

    # While drawing, the bar shows only the active layer's keys.
    layered_data = bpy.data.grease_pencils.new("FBP Scrub Layers")
    layered = bpy.data.objects.new("FBP Scrub Layers", layered_data)
    bpy.context.scene.collection.objects.link(layered)
    previous_active = bpy.context.view_layer.objects.active
    bpy.context.view_layer.objects.active = layered
    back = layered_data.layers.new("Back")
    back.frames.new(3)
    front = layered_data.layers.new("Front", set_active=True)
    front.frames.new(8)
    try:
        assert [record[0] for record in scrub.grease_pencil_keyframe_records(layered)] == [3, 8]
        bpy.ops.object.mode_set(mode="PAINT_GREASE_PENCIL")
        assert [record[0] for record in scrub.grease_pencil_keyframe_records(layered)] == [8]
        assert [frame.frame_number for _layer, frame in scrub.grease_pencil_editable_frames(layered)] == [8]
        bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        bpy.context.view_layer.objects.active = previous_active
        bpy.data.objects.remove(layered)
        bpy.data.grease_pencils.remove(layered_data)
    assert {"DOPESHEET_EDITOR", "GRAPH_EDITOR", "NLA_EDITOR", "SEQUENCE_EDITOR"} <= scrub._TIMELINE_SCRUB_AREAS
    assert scrub.scrub_return_frame(30, 10, 0.0, 0.35) == (30, False)
    middle, finished = scrub.scrub_return_frame(30, 10, 0.175, 0.35)
    assert middle == 20 and not finished, middle
    early, _finished = scrub.scrub_return_frame(30, 10, 0.05, 0.35)
    assert early > 28, early  # eases in: slow start
    assert scrub.scrub_return_frame(30, 10, 0.5, 0.35) == (10, True)

    # With a bounce the playhead passes the start frame, then settles on it.
    assert scrub.scrub_return_overshoot(30, 29, 0.1) == 0.0
    assert math.isclose(scrub.scrub_return_overshoot(30, 10, 0.1), 2.0 / 20.0)
    assert math.isclose(scrub.scrub_return_overshoot(14, 10, 0.1), 1.0 / 4.0)
    assert math.isclose(scrub.scrub_return_overshoot(110, 10, 0.5), 3.0 / 100.0)
    frames = [
        scrub.scrub_return_frame(30, 10, step * 0.01, 0.45, 0.1)[0]
        for step in range(46)
    ]
    assert min(frames) == 8, frames
    assert frames[-1] == 10, frames
    assert frames.index(8) < len(frames) - 1
    assert scrub.scrub_return_frame(30, 10, 0.5, 0.45, 0.1) == (10, True)
    assert math.isclose(scrub.scrub_return_curve(0.0, 0.1), 0.0)
    assert math.isclose(scrub.scrub_return_curve(1.0, 0.1), 1.0)
    assert math.isclose(scrub.scrub_return_curve(scrub._RETURN_BOUNCE_PEAK, 0.1), 1.1)

    # A tap no longer pins the bar unless the preference asks for it.
    assert scrub.scrub_release_action(0.05, False, False, tap_toggles=False) == "FINISH_MOMENTARY"
    assert scrub.scrub_release_action(0.05, False, True, tap_toggles=False) == "KEEP_PERSISTENT"
    assert scrub.scrub_release_action(0.05, False, False, tap_toggles=True) == "ENABLE_PERSISTENT"

    # Leaving the exact direct zone must be distinguishable from the outer
    # transition so the modal operator can re-anchor at the exit position.
    assert scrub.direct_scrub_mapping_factor(
        (horizontal["x0"] + horizontal["x1"]) * 0.5,
        horizontal["y"],
        horizontal,
        capture_px=96.0,
        inner_px=12.0,
        strength=1.0,
    ) == 1.0
    assert scrub._bookmark_native_name("Shot A") == "✦ - Shot A"
    assert scrub._bookmark_label_from_name("✦ - Shot A") == "Shot A"
    assert len(scrub._BOOKMARK_COLOR_ITEMS) == 9
    assert {
        identifier: icon
        for identifier, _label, _description, icon, _index in scrub._BOOKMARK_COLOR_ITEMS
    } == {
        "NONE": "SNAP_FACE",
        "GREY": "STRIP_COLOR_09",
        "RED": "STRIP_COLOR_01",
        "ORANGE": "STRIP_COLOR_02",
        "YELLOW": "STRIP_COLOR_03",
        "GREEN": "STRIP_COLOR_04",
        "CYAN": "STRIP_COLOR_05",
        "PURPLE": "STRIP_COLOR_06",
        "MAGENTA": "STRIP_COLOR_07",
    }
    assert scrub._bookmark_color_tag("WHITE") == "NONE"
    assert scrub._bookmark_color_tag("BLUE") == "CYAN"
    assert scrub._bookmark_color_tag("CYAN") == "CYAN"
    assert scrub._bookmark_color_tag("unknown") == "NONE"
    assert scrub._bookmark_color("BLUE") == scrub._BOOKMARK_COLORS["CYAN"]
    assert scrub._bookmark_color("CYAN") == scrub._BOOKMARK_COLORS["CYAN"]
    adaptive_none = scrub._bookmark_color(
        "NONE",
        none_color=(0.12, 0.34, 0.56, 1.0),
    )
    assert adaptive_none == (0.12, 0.34, 0.56, 0.88), adaptive_none
    class FakeScrubInk:
        pass

    original_background_color = scrub.viewport_background_color
    try:
        scrub.viewport_background_color = lambda _context: (0.90, 0.80, 0.70)
        fake_scrub_ink = FakeScrubInk()
        scrub._apply_inverted_scrub_ink(fake_scrub_ink, bpy.context)
        assert fake_scrub_ink._bookmark_none_color[:3] == (0.035, 0.035, 0.035)
        scrub.viewport_background_color = lambda _context: (0.10, 0.12, 0.15)
        scrub._apply_inverted_scrub_ink(fake_scrub_ink, bpy.context)
        assert fake_scrub_ink._bookmark_none_color[:3] == (0.97, 0.97, 0.97)
    finally:
        scrub.viewport_background_color = original_background_color

    class FakeKeyframe:
        def __init__(self, keyframe_type):
            self.keyframe_type = keyframe_type

    assert scrub.selected_keyframe_type_icon(()) == "KEYFRAME"
    assert scrub.selected_keyframe_type_icon(((None, FakeKeyframe("EXTREME")),)) == "KEYTYPE_EXTREME_VEC"
    assert scrub.selected_keyframe_type_icon((
        (None, FakeKeyframe("EXTREME")),
        (None, FakeKeyframe("BREAKDOWN")),
    )) == "KEYFRAME"

    # Blender 5.3 no longer extends VIEW3D_HT_header before add-ons do, so
    # make sure the dynamic draw wrapper exists before taking the reference.
    bpy.types.VIEW3D_HT_header._dyn_ui_initialize()
    native_header_draw = bpy.types.VIEW3D_HT_header.draw
    assert not bool(getattr(native_header_draw, "_fbp_scrub_header_patch", False))
    from bl_ui import space_view3d as native_view3d

    native_gp_layer_draw = getattr(
        native_view3d.draw_topbar_grease_pencil_layer_panel,
        "_fbp_original_draw",
        native_view3d.draw_topbar_grease_pencil_layer_panel,
    )
    scrub._unregister_header()
    assert bpy.types.VIEW3D_HT_header.draw is native_header_draw
    assert native_view3d.draw_topbar_grease_pencil_layer_panel is native_gp_layer_draw
    scrub._register_header()
    assert bpy.types.VIEW3D_HT_header.draw is native_header_draw
    assert native_view3d.draw_topbar_grease_pencil_layer_panel is native_gp_layer_draw
    assert sum(bool(getattr(callback, "_fbp_scrub_center_patch", False))
               for callback in native_header_draw._draw_funcs) == 1

    # The root spacer, rather than mode-specific controls, defines the start
    # of the centered lane. Insert exactly once and preserve both spacers.
    events = []

    class HeaderLayout:
        def separator_spacer(self):
            events.append("spacer")

    original_control = scrub._draw_scrub_header_control
    try:
        scrub._draw_scrub_header_control = lambda _layout, _context: events.append("scrub")
        layout = scrub._ScrubCenterLayoutProxy(HeaderLayout(), bpy.context)
        layout.separator_spacer()
        events.append("native_center_controls")
        layout.separator_spacer()
        assert events == ["spacer", "scrub", "native_center_controls", "spacer"]
    finally:
        scrub._draw_scrub_header_control = original_control

    keys = (10, 20, 30, 40, 60, 70)
    assert scrub._onion_endpoint_frame(50, 2, "BEFORE", "RELATIVE", keys) == 30
    assert scrub._onion_endpoint_frame(50, 2, "AFTER", "RELATIVE", keys) == 70
    assert scrub._onion_amount_from_frame(50, 25, "BEFORE", "RELATIVE", keys) == 2
    assert scrub._onion_amount_from_frame(50, 65, "AFTER", "RELATIVE", keys) == 1

    value = 0.0
    for _index in range(40):
        value = scrub.smooth_scrub_magnet_offset(
            value,
            24.0,
            0.22,
            0.04,
        )
    assert math.isclose(value, 24.0, abs_tol=0.05), value

    class SceneZero:
        frame_current = 0

    assert bridge._scene_current_frame_number(SceneZero(), 1) == 0
    assert icons._FBP_CUSTOM_ICON_UI_KEYS.get("settings.scrub_slider") == "floating_timeline"
    icon_path = SOURCE / "assets" / "icons" / "icon_FLOATINGTIMELINE_paste.png"
    assert icon_path.is_file(), icon_path
    return {
        "magnet_outer_offset": outer,
        "direct_scrub_factor": direct,
        "range_50": scrub.scrub_display_range(RangeScene(), 50, 50),
        "frame_zero": bridge._scene_current_frame_number(SceneZero(), 1),
        "preferences_icon": icon_path.name,
    }


def test_gp_support(_module):
    """Removed Grease Pencil tools must stay unregistered."""
    bridge = importlib.import_module(f"{PACKAGE}.grease_pencil_bridge")
    removed_types = (
        "FBP_UL_GPNativeEffectStack",
        "FBP_MT_gp_native_effects",
        "FBP_MT_gp_native_effect_actions",
        "FBP_PT_grease_pencil_ink_workflow",
        "FBP_PT_grease_pencil_limited_loop",
    )
    for name in removed_types:
        assert not hasattr(bpy.types, name), name

    # Files saved while the old Limited Loop guard held layers locked get
    # their original lock states back on load.
    data = bpy.data.grease_pencils.new("FBP Legacy Loop Locks")
    canvas = bpy.data.objects.new("FBP Legacy Loop Locks", data)
    try:
        free = data.layers.new("Free")
        kept = data.layers.new("Kept")
        free.lock = True
        kept.lock = True
        canvas["fbp_gp_limited_loop_layer_locks"] = '{"Free": false, "Kept": true}'
        canvas["fbp_gp_limited_loop_guard_message"] = "locked"
        assert bridge._restore_legacy_limited_loop_locks(canvas)
        assert free.lock is False and kept.lock is True
        assert "fbp_gp_limited_loop_layer_locks" not in canvas
        assert "fbp_gp_limited_loop_guard_message" not in canvas
        assert not bridge._restore_legacy_limited_loop_locks(canvas)
    finally:
        bpy.data.objects.remove(canvas)
        bpy.data.grease_pencils.remove(data)
    removed_ops = (
        "toggle_gp_native_effect", "reset_gp_native_effect", "move_gp_native_effect",
        "repair_gp_native_effect_duplicates", "copy_gp_effect_compatibility_report",
        "enter_grease_pencil_draw", "gp_set_workflow_state", "gp_create_missing_drawings",
        "gp_create_current_exposure", "gp_add_loop_block", "gp_build_limited_loop",
    )
    for name in removed_ops:
        try:
            getattr(bpy.ops.fbp, name).get_rna_type()
        except KeyError:
            continue
        raise AssertionError(f"fbp.{name} is still registered")
    for name in ("fbp_gp_effect_items", "fbp_gp_effect_compatibility_filter", "fbp_gp_loop_blocks", "fbp_gp_missing_drawing_mode"):
        assert not hasattr(bpy.types.Object, name), name
    assert not hasattr(bridge, "GP_NATIVE_EFFECTS")
    assert importlib.util.find_spec(f"{PACKAGE}.grease_pencil_limited_loop") is None
    return {"removed_types": len(removed_types), "removed_operators": len(removed_ops)}


def test_gp_runtime_cache_cleanup(_module):
    bridge = importlib.import_module(f"{PACKAGE}.grease_pencil_bridge")
    raster = importlib.import_module(f"{PACKAGE}.gp_mask_raster")
    raster._RGBA_CACHE["release-gate"] = (object(), 64)
    raster._GRID_CACHE["release-gate"] = (object(), object(), 96)
    raster._RGBA_CACHE_BYTES = 64
    raster._GRID_CACHE_BYTES = 96
    bridge.clear_grease_pencil_runtime_caches()
    assert not raster._RGBA_CACHE and raster._RGBA_CACHE_BYTES == 0
    assert not raster._GRID_CACHE and raster._GRID_CACHE_BYTES == 0
    return {"rgba_bytes": 0, "grid_bytes": 0, "reload_cleanup": True}


def test_felt_fuzz_canonical_contract(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    builtin = importlib.import_module(f"{PACKAGE}.builtin_effects")
    registry = importlib.import_module(f"{PACKAGE}.effects_registry")
    effect_id = registry.FBP_EFFECT_FELT_FUZZ
    definition = registry.fbp_effect_definition(effect_id)
    group = geo._fbp_load_effect_group(effect_id)
    assert group is not None
    assert builtin._builtin_group_is_complete(group, definition)
    assert int(group.get("fbp_alpha_mask_patch_version", 0) or 0) >= geo.FBP_ALPHA_MASK_PATCH_VERSION
    node_count = len(group.nodes)
    cached = geo._fbp_load_effect_group(effect_id)
    assert cached is group
    assert len(cached.nodes) == node_count
    inputs = geo._fbp_interface_inputs(group)
    assert "Seed" in inputs
    assert "Alpha Threshold" in inputs and "Alpha Resolution" in inputs
    return {"nodes": node_count, "canonical_upgrade_once": True}


def _effect_stack_fixture_rig(name, alpha=1.0, width=16):
    builder = importlib.import_module(f"{PACKAGE}.builder")
    suffix = "" if alpha >= 1.0 else f"_alpha{int(alpha * 100)}"
    suffix += "" if width == 16 else f"_w{width}"
    fixture_path = WORKDIR / f"fbp_effect_stack_fixture{suffix}.png"
    if not fixture_path.is_file():
        image = bpy.data.images.new("FBP Effect Stack Fixture", width=width, height=16, alpha=True)
        try:
            image.generated_color = (0.2, 0.4, 0.8, alpha)
            image.filepath_raw = str(fixture_path)
            image.file_format = 'PNG'
            image.save()
        finally:
            bpy.data.images.remove(image)
    return builder.build_fbp_rig(
        bpy.context, name, str(fixture_path.parent), [fixture_path.name],
        (0.0, 0.0, 0.0), target_collection=bpy.context.scene.collection,
    )


def test_effect_stack_reorder_contract(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Stack Reorder")
    owned = [rig, *rig.children_recursive]
    effects = (
        "SWIRL", "BULGE_PINCH", "GRADIENT_MASK", "LUMA_MATTE",
        "HUE_SATURATION", "PIXELATE", "POSTERIZE", "VIGNETTE",
    )
    rebuild_stage = geo._fbp_rebuild_shader_stage
    rebuilds = []

    def counting_rebuild(material, stage, *args, **kwargs):
        rebuilds.append(stage)
        return rebuild_stage(material, stage, *args, **kwargs)

    def topology():
        result = []
        for material in geo._fbp_plane_materials(rig):
            result.append(sorted(
                (link.from_node.name, link.from_socket.identifier,
                 link.to_node.name, link.to_socket.identifier)
                for link in material.node_tree.links
            ))
        return result

    def assert_canonical(label):
        before = topology()
        for material in geo._fbp_plane_materials(rig):
            for stage in ("UV", "COLOR", "MASK"):
                rebuild_stage(material, stage)
        assert topology() == before, f"{label} left stale shader links"

    def assert_mask_uv_follows_uv_chain(label):
        for material in geo._fbp_plane_materials(rig):
            uv_nodes = geo._fbp_stage_effect_nodes(material, "UV")
            final_uv = geo._fbp_node_socket(
                uv_nodes[-1].outputs,
                geo.fbp_effect_definition(geo._fbp_shader_effect_id(uv_nodes[-1])).get("output_socket", ""),
            )
            for node in geo._fbp_stage_effect_nodes(material, "MASK"):
                definition = geo.fbp_effect_definition(geo._fbp_shader_effect_id(node))
                socket = geo._fbp_node_socket(node.inputs, definition.get("uv_input_socket", ""))
                if socket is None:
                    continue
                assert socket.is_linked, f"{label}: {node.name} lost its UV input"
                assert socket.links[0].from_socket == final_uv, (
                    f"{label}: {node.name} samples {socket.links[0].from_node.name}"
                )

    geo._fbp_rebuild_shader_stage = counting_rebuild
    try:
        for effect_id in effects:
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
        assert_mask_uv_follows_uv_chain("add")

        # Moving a UV effect rebuilds only the UV stage; mask UV inputs must
        # follow the new end of the UV chain instead of being left unlinked.
        assert geo.fbp_move_effect(rig, "BULGE_PINCH", "DOWN")
        assert_mask_uv_follows_uv_chain("UV move")
        assert_canonical("UV move")

        # A complete reorder writes each chain once rather than rebuilding a
        # stage for every one-step move of an insertion sort. A MASK rebuild
        # with local masks also refreshes UV and COLOR: at most five per material.
        order = geo._fbp_mixed_effect_tokens(rig)
        rebuilds.clear()
        assert geo.fbp_sort_effect_stacks_transactional([rig], list(reversed(order)))
        sort_rebuilds = len(rebuilds)
        assert geo._fbp_mixed_effect_tokens(rig) != order
        material_count = len(geo._fbp_plane_materials(rig))
        assert sort_rebuilds <= 5 * material_count, (sort_rebuilds, material_count)
        assert_mask_uv_follows_uv_chain("sort")
        assert_canonical("sort")
    finally:
        geo._fbp_rebuild_shader_stage = rebuild_stage
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"effects": len(effects), "sort_stage_rebuilds": sort_rebuilds}


def test_effect_node_views_contract(_module):
    """Generated node views are framed, ordered and display-only."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    layout = importlib.import_module(f"{PACKAGE}.node_layout")
    rig = _effect_stack_fixture_rig("FBP Effect Node Views")
    owned = [rig, *rig.children_recursive]

    def topology(tree):
        return sorted(
            (link.from_node.name, link.from_socket.identifier,
             link.to_node.name, link.to_socket.identifier)
            for link in tree.links
        )

    def names(tree):
        return sorted(node.name for node in tree.nodes if node.bl_idname != "NodeFrame")

    try:
        for effect_id in ("SWIRL", "HUE_SATURATION", "VIGNETTE", "CIRCLE_MASK", "MESH_WIGGLE"):
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
        materials = [m for m in geo._fbp_plane_materials(rig) if m.node_tree is not None]
        assert materials
        checked = 0
        for material in materials:
            tree = material.node_tree
            if not geo._fbp_shader_effect_nodes(material):
                continue
            assert layout.node_view_is_current(tree), material.name
            frames = [node for node in tree.nodes if layout.is_node_view_helper(node)]
            labels = {frame.label for frame in frames}
            assert "UV effects" in labels and "Color effects" in labels, labels
            assert any(label.startswith("1 · Swirl") for label in labels), labels
            # Every effect node sits in its own numbered frame.
            for node in geo._fbp_shader_effect_nodes(material):
                assert node.parent is not None and layout.is_node_view_helper(node.parent), node.name
            # Left to right: the UV chain ends before the Color chain starts.
            uv = geo._fbp_stage_effect_nodes(material, "UV")
            color = geo._fbp_stage_effect_nodes(material, "COLOR")
            if uv and color:
                assert max(n.location_absolute.x for n in uv) < min(n.location_absolute.x for n in color)
            # A forced relayout and the notes toggle never relink or rename.
            before_links, before_names = topology(tree), names(tree)
            positions = {n.name: tuple(n.location_absolute) for n in tree.nodes if n.bl_idname != "NodeFrame"}
            assert geo.fbp_tidy_layer_material(material, force=True, annotate=False)
            assert not any(n.get("fbp_node_view_note") for n in tree.nodes)
            assert geo.fbp_tidy_layer_material(material, force=True, annotate=True)
            assert any(n.get("fbp_node_view_note") for n in tree.nodes)
            assert topology(tree) == before_links
            assert names(tree) == before_names
            after = {n.name: tuple(n.location_absolute) for n in tree.nodes if n.bl_idname != "NodeFrame"}
            assert after == positions, "relayout is not deterministic"
            checked += 1
        assert checked, "no effect material checked"

        # Effect groups and the modifier shells get frames too.
        swirl = geo._fbp_load_effect_group("SWIRL")
        assert any(layout.is_node_view_helper(node) for node in swirl.nodes)
        output = next(node for node in swirl.nodes if node.bl_idname == "NodeGroupOutput")
        group_input = next(node for node in swirl.nodes if node.bl_idname == "NodeGroupInput")
        assert group_input.location_absolute.x < output.location_absolute.x
        shells = [g for g in bpy.data.node_groups if g.get("fbp_shell_group") and rig.name in g.name]
        assert shells and all(
            any(layout.is_node_view_helper(node) for node in shell.nodes) for shell in shells
        )
        # Cheap when nothing changed.
        material = materials[0]
        started = time.perf_counter()
        for _index in range(20):
            geo.fbp_tidy_layer_material(material)
        per_call_ms = (time.perf_counter() - started) * 50.0
        assert per_call_ms < 5.0, per_call_ms
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"materials": checked, "shells": len(shells), "check_ms": round(per_call_ms, 3)}


def test_effect_mixed_stack_contract(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Mixed Stack")
    owned = [rig, *rig.children_recursive]
    try:
        for effect_id in ("HUE_SATURATION", "MIRROR", "VIGNETTE", "POSTERIZE"):
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
        plane = geo._fbp_plane(rig)
        identified = [geo._fbp_geometry_effect_id_for_modifier(modifier) for modifier in plane.modifiers]
        assert identified.count("MIRROR") == 1, identified
        stages = geo._fbp_mixed_shader_stage_modifiers(plane)
        assert stages and all(geo._fbp_geometry_effect_id_for_modifier(stage) == "" for stage in stages)

        # Composite stage materials mirror live values from the plane source.
        source = geo._fbp_plane_source_material(rig)
        source_node = geo._fbp_shader_effect_nodes(source, effect_id="HUE_SATURATION")[0]
        # Hue & Saturation is a native modifier whose inputs link its sockets;
        # the composites still mirror the socket values Frame By Plane writes.
        socket = next(
            item for item in source_node.inputs
            if getattr(item, "type", "") == "VALUE"
        )
        socket.default_value = float(socket.default_value) + 0.25
        geo._fbp_refresh_geometry_source_materials(rig)
        mirrored = []
        for material in bpy.data.materials:
            if str(material.get("fbp_effect_composite_owner_id", "") or "") != geo._fbp_effect_stack_owner_id(rig):
                continue
            for node in geo._fbp_shader_effect_nodes(material, effect_id="HUE_SATURATION"):
                mirrored.append(float(geo._fbp_node_socket(node.inputs, socket.name).default_value))
        assert mirrored, "no composite contains Hue/Saturation"
        assert all(abs(value - float(socket.default_value)) < 1e-6 for value in mirrored), mirrored
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"stage_modifiers": len(stages), "mirrored_composites": len(mirrored)}


def _flush_fbp_safe_tasks(rounds=80):
    """Run queued FBP safe tasks the way Blender's timer loop would."""
    safe_tasks = importlib.import_module(f"{PACKAGE}.safe_tasks")
    dispatcher = safe_tasks.scheduled_dispatcher_callback()
    for _index in range(rounds):
        delay = dispatcher()
        if not safe_tasks.scheduled_task_count():
            return
        time.sleep(min(float(delay or 0.02), 0.2))


def test_effect_stack_copy_preset_fidelity(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    registry = importlib.import_module(f"{PACKAGE}.effects_registry")
    rigs = [_effect_stack_fixture_rig(f"FBP Effect Copy {name}") for name in ("Source", "Paste", "Preset")]
    source, pasted, preset = rigs
    owned = [obj for rig in rigs for obj in (rig, *rig.children_recursive)]
    registered = []
    for cls in geo.classes:
        if not hasattr(bpy.types, cls.__name__):
            bpy.utils.register_class(cls)
            registered.append(cls)

    def override(rig):
        return bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig])

    def rows(rig):
        return [(item.effect_id, item.instance_id) for item in rig.fbp_effects if item.effect_id]

    def order(rig):
        return [geo._fbp_effect_ref_effect_id(token) for token in geo._fbp_mixed_effect_tokens(rig)]

    def grouped(rig):
        return [
            (effect_id, bool(geo.fbp_effect_group_id_for_rig(
                rig, effect_id, instance_id=instance_id, normalize=False,
            )))
            for effect_id, instance_id in rows(rig)
        ]

    def node_values(rig):
        result = []
        for material in geo._fbp_plane_materials(rig):
            for token in geo._fbp_mixed_effect_tokens(rig):
                effect_id, instance_id = geo._fbp_effect_ref_parts(token)
                for node in geo._fbp_shader_effect_nodes(
                    material, effect_id=effect_id, instance_id=instance_id,
                ):
                    result.append((effect_id, [
                        round(float(socket.default_value), 4) for socket in node.inputs
                        if isinstance(getattr(socket, "default_value", None), (int, float))
                    ]))
        return result

    try:
        ops = bpy.ops.fbp
        with override(source):
            for effect_id in ("HUE_SATURATION", "SWIRL", "MIRROR", "VIGNETTE", "POSTERIZE"):
                assert ops.add_effect(effect_id=effect_id) == {"FINISHED"}, effect_id
            vignette = next(iid for eid, iid in rows(source) if eid == "VIGNETTE")
            assert ops.duplicate_effect_instance(effect_id="VIGNETTE", instance_id=vignette) == {"FINISHED"}
        _flush_fbp_safe_tasks()

        # Edit every row the way the panel does: activate it, then change values.
        for index, (effect_id, instance_id) in enumerate(rows(source)):
            with override(source):
                ops.select_effect(effect_id=effect_id, instance_id=instance_id)
            _flush_fbp_safe_tasks()
            for prop_name in registry.fbp_effect_definition(effect_id).get("property_map", {}):
                prop = source.bl_rna.properties.get(prop_name)
                if prop is None or prop.type != "FLOAT" or getattr(prop, "array_length", 0):
                    continue
                low, high = max(prop.soft_min, -2.0), min(prop.soft_max, 2.0)
                setattr(source, prop_name, low + (high - low) * (0.2 + 0.1 * index))
            _flush_fbp_safe_tasks()

        # Group Posterize with its adjacent Vignette; the other Vignette stays out.
        tokens = geo._fbp_mixed_effect_tokens(source)
        posterize = order(source).index("POSTERIZE")
        neighbour = next(
            tokens[index] for index in (posterize - 1, posterize + 1)
            if 0 <= index < len(tokens) and order(source)[index] == "VIGNETTE"
        )
        with override(source):
            ops.set_effect_selection(mode="NONE")
            ops.select_effect(
                effect_id="POSTERIZE", instance_id=geo._fbp_effect_ref_instance_id(tokens[posterize]),
            )
            ops.select_effect(
                effect_id="VIGNETTE", instance_id=geo._fbp_effect_ref_instance_id(neighbour),
                use_ctrl=True,
            )
            assert ops.create_effect_group() == {"FINISHED"}
        # Attach a local mask to the ungrouped Vignette instance.
        loose = next(
            iid for eid, iid in rows(source)
            if eid == "VIGNETTE" and not geo.fbp_effect_group_id_for_rig(
                source, eid, instance_id=iid, normalize=False,
            )
        )
        with override(source):
            assert ops.add_effect_mask(
                mask_effect_id="GRADIENT_MASK", target_effect_id="VIGNETTE", target_instance_id=loose,
            ) == {"FINISHED"}
        _flush_fbp_safe_tasks()
        groups_before = grouped(source)
        assert sum(flag for effect_id, flag in groups_before if effect_id == "VIGNETTE") == 1, groups_before

        def mask_receiver(rig):
            effect_id, instance_id = geo._fbp_effect_ref_parts(
                geo.fbp_effect_mask_raw_target_ref(rig, "GRADIENT_MASK")
            )
            if instance_id not in [iid for eid, iid in rows(rig) if eid == effect_id]:
                return (effect_id, "missing instance")
            return (effect_id, bool(geo.fbp_effect_group_id_for_rig(
                rig, effect_id, instance_id=instance_id, normalize=False,
            )))

        snapshot = geo.fbp_capture_effect_stack_snapshot(source)
        assert grouped(source) == groups_before, "capturing a stack must not regroup the source"

        with override(source):
            assert ops.copy_effect_stack() == {"FINISHED"}
        with override(pasted):
            assert ops.paste_effect_stack() == {"FINISHED"}
        _flush_fbp_safe_tasks()
        result = geo.fbp_apply_effect_stack_snapshot(preset, snapshot, mode="REPLACE")
        assert result["success"], result
        _flush_fbp_safe_tasks()

        for label, target in (("paste", pasted), ("preset", preset)):
            assert order(target) == order(source), (label, order(source), order(target))
            assert node_values(target) == node_values(source), label
            assert grouped(target) == grouped(source), (label, grouped(source), grouped(target))
            assert mask_receiver(target) == mask_receiver(source) == ("VIGNETTE", False), (
                label, mask_receiver(source), mask_receiver(target),
            )
            report = geo.fbp_local_effect_mask_contract_report(target)
            assert not report.get("issues"), (label, report["issues"])
        detail = {"rows": len(rows(source)), "grouped": sum(flag for _eid, flag in groups_before)}
    finally:
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return detail


def test_effect_family_variant_keeps_position(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Variant Position")
    owned = [rig, *rig.children_recursive]

    def order():
        return [geo._fbp_effect_ref_effect_id(token) for token in geo._fbp_mixed_effect_tokens(rig)]

    try:
        # Pixelate sits mid-stack, between a Mesh effect and another UV effect.
        wanted = ("VIGNETTE", "MIRROR", "PIXELATE", "SWIRL", "BULGE_PINCH", "HUE_SATURATION")
        for effect_id in wanted:
            assert geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False, inherit_active_group=False)
        tokens = geo._fbp_mixed_effect_tokens(rig)
        geo._fbp_apply_mixed_effect_order(rig, sorted(
            tokens, key=lambda token: wanted.index(geo._fbp_effect_ref_effect_id(token)),
        ))
        before = order()
        assert before == list(wanted), before
        assert geo.fbp_switch_effect_family_variant(rig, "PIXELATE", "HEX_PIXELATE")
        expected = ["HEX_PIXELATE" if effect_id == "PIXELATE" else effect_id for effect_id in before]
        assert order() == expected, (before, order())
        assert geo.fbp_effect_stack_v2_report(rig)["valid"]

        registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
        for cls in registered:
            bpy.utils.register_class(cls)
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        try:
            with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
                ops = bpy.ops.fbp
                # Two Wave variants on one layer: the operator replaces the clicked one.
                result = ops.set_effect_family_variant(
                    source_effect_id="BULGE_PINCH", target_effect_id="LENS_WARP",
                )
                assert result == {"FINISHED"}, result
                expected = ["LENS_WARP" if effect_id == "BULGE_PINCH" else effect_id for effect_id in expected]
                assert order() == expected, order()

                # A duplicated effect switches only the selected instance.
                assert ops.add_effect(effect_id="ADAPTIVE_THRESHOLD") == {"FINISHED"}
                first = geo._fbp_effect_ref_instance_id(geo._fbp_mixed_effect_tokens(rig)[0])
                assert ops.duplicate_effect_instance(
                    effect_id="ADAPTIVE_THRESHOLD", instance_id=first,
                ) == {"FINISHED"}
                assert ops.select_effect(effect_id="ADAPTIVE_THRESHOLD", instance_id=first) == {"FINISHED"}
                before = order()
                assert before.count("ADAPTIVE_THRESHOLD") == 2, before
                index = [
                    geo._fbp_effect_ref_instance_id(token) for token in geo._fbp_mixed_effect_tokens(rig)
                ].index(first)
                assert ops.set_effect_family_variant(
                    source_effect_id="ADAPTIVE_THRESHOLD", target_effect_id="EDGE_DETECT",
                ) == {"FINISHED"}
                tokens = geo._fbp_mixed_effect_tokens(rig)
                assert order().count("ADAPTIVE_THRESHOLD") == 1, order()
                assert order().count("EDGE_DETECT") == 1, order()
                assert first not in [geo._fbp_effect_ref_instance_id(token) for token in tokens], tokens
                assert order()[index] == "EDGE_DETECT", (before, order())
                assert geo.fbp_effect_stack_v2_report(rig)["valid"]
        finally:
            for cls in reversed(registered):
                bpy.utils.unregister_class(cls)
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"order": expected}


def test_effect_duplicate_placement(_module):
    """A duplicated effect appears directly above its source, in its group."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Duplicate Placement")
    owned = [rig, *rig.children_recursive]
    registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
    for cls in registered:
        bpy.utils.register_class(cls)

    def refs():
        return list(geo._fbp_mixed_effect_tokens(rig))

    def group_of(ref):
        effect_id, instance_id = geo._fbp_effect_ref_parts(ref)
        return geo.fbp_effect_group_id_for_rig(rig, effect_id, instance_id=instance_id, normalize=False)

    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
            ops = bpy.ops.fbp
            for effect_id in ("HUE_SATURATION", "ADAPTIVE_THRESHOLD", "VIGNETTE", "POSTERIZE"):
                assert ops.add_effect(effect_id=effect_id) == {"FINISHED"}, effect_id
            source = next(ref for ref in refs() if ref.startswith("ADAPTIVE_THRESHOLD"))
            assert ops.duplicate_effect_instance(
                effect_id="ADAPTIVE_THRESHOLD", instance_id=geo._fbp_effect_ref_instance_id(source),
            ) == {"FINISHED"}
            order = refs()
            copy = order[order.index(source) - 1]
            assert copy.startswith("ADAPTIVE_THRESHOLD") and copy != source, order

            # Group Vignette with the two Adaptive Threshold rows, then copy the
            # top member: the copy stays inside the group.
            ops.set_effect_selection(mode="NONE")
            for index, ref in enumerate((copy, source, next(r for r in refs() if r.startswith("VIGNETTE")))):
                effect_id, instance_id = geo._fbp_effect_ref_parts(ref)
                assert ops.select_effect(
                    effect_id=effect_id, instance_id=instance_id, use_ctrl=bool(index),
                ) == {"FINISHED"}
            assert ops.create_effect_group() == {"FINISHED"}
            vignette = next(ref for ref in refs() if ref.startswith("VIGNETTE"))
            group_id = group_of(vignette)
            assert group_id
            assert ops.duplicate_effect_instance(
                effect_id="VIGNETTE", instance_id=geo._fbp_effect_ref_instance_id(vignette),
            ) == {"FINISHED"}
            order = refs()
            vignette_copy = order[order.index(vignette) - 1]
            assert vignette_copy.startswith("VIGNETTE") and vignette_copy != vignette, order
            assert group_of(vignette_copy) == group_id
            assert not group_of(next(ref for ref in order if ref.startswith("POSTERIZE")))

            # Copy Hue/Saturation (below the group) and move only the copy into
            # the group; re-adding Hue/Saturation must not group the original.
            hue = next(ref for ref in refs() if ref.startswith("HUE_SATURATION"))
            assert ops.duplicate_effect_instance(
                effect_id="HUE_SATURATION", instance_id=geo._fbp_effect_ref_instance_id(hue),
            ) == {"FINISHED"}
            order = refs()
            hue_copy = order[order.index(hue) - 1]
            assert geo.fbp_set_effect_group_id(
                rig, "HUE_SATURATION", group_id, instance_id=geo._fbp_effect_ref_instance_id(hue_copy),
            )
            assert ops.select_effect(
                effect_id="HUE_SATURATION", instance_id=geo._fbp_effect_ref_instance_id(hue_copy),
            ) == {"FINISHED"}
            assert ops.add_effect(effect_id="HUE_SATURATION") == {"FINISHED"}
            assert group_of(hue_copy) == group_id
            assert not group_of(hue), "re-adding an effect grouped its other copy"
            assert geo.fbp_effect_stack_v2_report(rig)["valid"]
    finally:
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"rows": len(order)}


def test_effect_remove_masked_uv_instance(_module):
    """Removing a UV effect with a local mask keeps the next UV effect wired."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Remove Masked UV")
    owned = [rig, *rig.children_recursive]
    registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
    for cls in registered:
        bpy.utils.register_class(cls)

    def links():
        return [
            sorted(
                (link.from_node.name, link.from_socket.identifier, link.to_node.name, link.to_socket.identifier)
                for link in material.node_tree.links
            )
            for material in geo._fbp_plane_materials(rig)
        ]

    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
            ops = bpy.ops.fbp
            for effect_id in ("WAVE_WARP", "SWIRL"):
                assert ops.add_effect(effect_id=effect_id) == {"FINISHED"}, effect_id
            wave = next(item.instance_id for item in rig.fbp_effects if item.effect_id == "WAVE_WARP")
            assert ops.add_effect_mask(
                mask_effect_id="GRADIENT_MASK", target_effect_id="WAVE_WARP", target_instance_id=wave,
            ) == {"FINISHED"}
            assert ops.remove_effect(effect_id="WAVE_WARP", instance_id=wave) == {"FINISHED"}
        after_remove = links()
        for material in geo._fbp_plane_materials(rig):
            for stage in ("UV", "COLOR", "MASK"):
                geo._fbp_rebuild_shader_stage(material, stage)
        assert links() == after_remove, "removal left a stale UV graph"
        for material in geo._fbp_plane_materials(rig):
            swirl = geo._fbp_shader_effect_nodes(material, effect_id="SWIRL")
            assert swirl and all(node.inputs[0].is_linked for node in swirl), material.name
    finally:
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"materials": len(after_remove)}


def test_effect_controls_roundtrip(_module):
    """Placing handles from values and reading them back changes nothing.

    Runs on a 2:1 plane so aspect-dependent mappings (gradients) are covered.
    """
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    controls_module = importlib.import_module(f"{PACKAGE}.effect_controls")
    import random
    rnd = random.Random(7)
    owned = []
    drift = {}

    def value(rig, name):
        current = getattr(rig, name)
        return tuple(current) if hasattr(current, "__len__") else float(current)

    def roundtrip(rig, effect_id):
        names = sorted(controls_module.effect_control_driven_properties(effect_id))
        before = {name: value(rig, name) for name in names}
        controls_module.sync_controls_from_properties(rig, effect_id, create=True)
        _flush_fbp_safe_tasks()
        for control in controls_module.rig_effect_controls(rig):
            if (
                controls_module.is_effect_control(control)
                and str(control.get(controls_module.KEY_EFFECT_ID, "")).upper() == effect_id
            ):
                control.pop(controls_module.KEY_SYNC_SIGNATURE, None)
                controls_module.sync_properties_from_control(control)
        _flush_fbp_safe_tasks()
        for name in names:
            old, new = before[name], value(rig, name)
            delta = (
                max(abs(a - b) for a, b in zip(old, new)) if isinstance(old, tuple) else abs(old - new)
            )
            if delta > 1.0e-3:
                drift[f"{effect_id}.{name}"] = (old, new)

    try:
        for effect_id in sorted(controls_module.CONTROL_SPECS):
            rig = _effect_stack_fixture_rig(f"FBP Controls {effect_id}", width=32)
            owned.extend((rig, *rig.children_recursive))
            if not geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False, inherit_active_group=False):
                continue
            _flush_fbp_safe_tasks()
            for name in controls_module.effect_control_driven_properties(effect_id):
                prop = rig.bl_rna.properties.get(name)
                if prop is None or prop.type != "FLOAT" or getattr(prop, "array_length", 0):
                    continue
                if name.startswith(("fbp_crop", "fbp_extend")):
                    low, high = 0.0, 0.3
                elif "angle" in name or "rotation" in name:
                    low, high = -1.2, 1.2
                elif "offset" in name:
                    low, high = -0.2, 0.2
                elif "center" in name or name.endswith(("_x", "_y")):
                    low, high = 0.25, 0.75
                else:
                    low = prop.soft_min + (prop.soft_max - prop.soft_min) * 0.2
                    high = prop.soft_min + (prop.soft_max - prop.soft_min) * 0.5
                setattr(rig, name, rnd.uniform(low, high))
            _flush_fbp_safe_tasks()
            roundtrip(rig, effect_id)
            if effect_id == "GRADIENT_MASK":
                rig.fbp_gradient_mask_type = "RADIAL"
                rig.fbp_gradient_mask_position = 0.45
                rig.fbp_gradient_mask_feather = 0.2
                _flush_fbp_safe_tasks()
                roundtrip(rig, effect_id)
                center = controls_module.find_effect_control(rig, effect_id, "CENTER")
                center_uv = controls_module._local_to_uv(rig, center.location.x, center.location.y)
                assert abs(center_uv[0] - rig.fbp_gradient_mask_center_x) < 1.0e-4, center_uv
                assert abs(center_uv[1] - rig.fbp_gradient_mask_center_y) < 1.0e-4, center_uv
        assert not drift, drift
        issues = controls_module.validate_effect_control_specs()
        assert not issues, issues
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"effects": len(controls_module.CONTROL_SPECS)}


def test_gradient_handles_cycles(_module):
    """On a 2:1 plane the gradient follows its handles and radial is a circle."""
    _skip_unless_cycles_render()
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    controls_module = importlib.import_module(f"{PACKAGE}.effect_controls")
    rig = _effect_stack_fixture_rig("FBP Gradient Handles", width=32)
    owned = [rig, *rig.children_recursive]
    scene = bpy.context.scene
    camera = bpy.data.objects.new("FBP Gradient Handles Camera", bpy.data.cameras.new("FBP Gradient Handles Camera"))
    scene.collection.objects.link(camera)
    previous = {
        "camera": scene.camera, "engine": scene.render.engine, "x": scene.render.resolution_x,
        "y": scene.render.resolution_y, "percentage": scene.render.resolution_percentage,
        "filepath": scene.render.filepath, "transparent": scene.render.film_transparent,
        "color_mode": scene.render.image_settings.color_mode,
    }
    hidden = [obj for obj in scene.objects if obj not in owned and obj is not camera and not obj.hide_render]
    output = WORKDIR / "fbp_gradient_handles.png"
    size = (256, 128)
    try:
        for obj in hidden:
            obj.hide_render = True
        assert geo.fbp_add_effect(rig, "GRADIENT_MASK", select_object_mask_helper=False, inherit_active_group=False)
        _flush_fbp_safe_tasks()
        controls_module.sync_controls_from_properties(rig, "GRADIENT_MASK", create=True)
        _flush_fbp_safe_tasks()
        plane, bounds, _uv = controls_module._plane_and_mapping(rig)
        x0, x1, y0, y1 = bounds[:4]
        bpy.context.view_layer.update()
        matrix = plane.matrix_world.copy()
        from mathutils import Vector
        normal = (matrix.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
        camera.location = matrix @ Vector(((x0 + x1) * 0.5, (y0 + y1) * 0.5, 0.0)) + normal * 5.0
        camera.rotation_euler = matrix.to_euler()
        camera.data.type = "ORTHO"
        camera.data.ortho_scale = (x1 - x0) * matrix.to_scale()[0]
        scene.camera = camera
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = 4
        scene.render.resolution_x, scene.render.resolution_y = size
        scene.render.resolution_percentage = 100
        scene.render.film_transparent = True
        scene.render.image_settings.color_mode = "RGBA"
        scene.render.filepath = str(output)

        def render_alpha():
            bpy.ops.render.render(write_still=True)
            image = bpy.data.images.load(str(output), check_existing=False)
            try:
                pixels = list(image.pixels)
            finally:
                bpy.data.images.remove(image)

            from bpy_extras.object_utils import world_to_camera_view

            def alpha(x, y):
                # Project the plane-local point through the real camera.
                view = world_to_camera_view(scene, camera, plane.matrix_world @ Vector((x, y, 0.0)))
                i = min(size[0] - 1, max(0, round(view.x * size[0] - 0.5)))
                j = min(size[1] - 1, max(0, round(view.y * size[1] - 0.5)))
                return pixels[(j * size[0] + i) * 4 + 3]
            return alpha

        controls = {
            role: controls_module.find_effect_control(rig, "GRADIENT_MASK", role)
            for role in ("CENTER", "IN", "OUT")
        }
        cx, cy, h = (x0 + x1) * 0.5, (y0 + y1) * 0.5, (y1 - y0) * 0.15
        controls["IN"].location.x, controls["IN"].location.y = cx - h, cy - h
        controls["OUT"].location.x, controls["OUT"].location.y = cx + h, cy + h
        for role in ("IN", "OUT"):
            controls[role].pop(controls_module.KEY_SYNC_SIGNATURE, None)
            controls_module.sync_properties_from_control(controls[role])
        _flush_fbp_safe_tasks()
        alpha = render_alpha()
        across = [alpha(cx + t * h, cy - t * h) for t in (-1.5, -0.75, 0.75, 1.5)]
        assert max(across) - min(across) < 0.12, (
            f"gradient skewed against its handles: {across}; "
            f"angle={rig.fbp_gradient_mask_angle:.3f} feather={rig.fbp_gradient_mask_feather:.3f} bounds={bounds}"
        )
        assert alpha(cx - 1.5 * h, cy - 1.5 * h) < 0.05 and alpha(cx + 1.5 * h, cy + 1.5 * h) > 0.95

        rig.fbp_gradient_mask_type = "RADIAL"
        rig.fbp_gradient_mask_feather = 0.3
        _flush_fbp_safe_tasks()
        controls_module.sync_controls_from_properties(rig, "GRADIENT_MASK")
        _flush_fbp_safe_tasks()
        alpha = render_alpha()
        center = controls["CENTER"].location
        inner = (controls["IN"].location - center).length
        outer = (controls["OUT"].location - center).length
        assert alpha(controls["IN"].location.x, controls["IN"].location.y) > 0.95
        assert alpha(controls["OUT"].location.x, controls["OUT"].location.y) < 0.05
        middle = (inner + outer) * 0.5
        ring = [alpha(center.x + middle * math.cos(t), center.y + middle * math.sin(t)) for t in (0.0, math.pi * 0.5, math.pi, math.pi * 1.5)]
        assert max(ring) - min(ring) < 0.12, f"radial gradient is not circular: {ring}"
    finally:
        scene.camera = previous["camera"]
        scene.render.engine = previous["engine"]
        scene.render.resolution_x, scene.render.resolution_y = previous["x"], previous["y"]
        scene.render.resolution_percentage = previous["percentage"]
        scene.render.filepath = previous["filepath"]
        scene.render.film_transparent = previous["transparent"]
        scene.render.image_settings.color_mode = previous["color_mode"]
        for obj in hidden:
            obj.hide_render = False
        for obj in reversed([*owned, camera]):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"across": [round(value, 3) for value in across], "ring": [round(value, 3) for value in ring]}


def test_lattice_poses_contract(_module):
    """Deformation poses are exact, animatable and survive grid changes."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    poses_module = importlib.import_module(f"{PACKAGE}.lattice_poses")
    scene = bpy.context.scene
    rig = _effect_stack_fixture_rig("FBP Lattice Poses", width=32)
    owned = [rig, *rig.children_recursive]
    registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
    for cls in registered:
        bpy.utils.register_class(cls)
    frame = scene.frame_current

    def edges():
        bpy.context.view_layer.update()
        evaluated = plane.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = evaluated.to_mesh()
        try:
            ys = [vertex.co.y for vertex in mesh.vertices]
            top = [vertex.co.x for vertex in mesh.vertices if abs(vertex.co.y - max(ys)) < 1.0e-4]
            return {
                "top_x": sum(top) / len(top),
                "height": max(ys) - min(ys),
                "right": max(vertex.co.x for vertex in mesh.vertices),
            }
        finally:
            evaluated.to_mesh_clear()

    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
            ops = bpy.ops.fbp
            assert ops.add_effect(effect_id="LATTICE") == {"FINISHED"}
            plane = geo._fbp_plane(rig)
            helper = geo._fbp_lattice_object(rig)
            width = edges()["right"] * 2.0
            # Presets are exact on a B-spline cage: Sway moves the top edge by
            # 0.35 of the width, Squash/Stretch scales the height by 0.75/1.25.
            assert ops.add_lattice_pose(rig_name=rig.name, preset="SWAY") == {"FINISHED"}
            sway = poses_module.lattice_poses(helper)[0]
            assert abs(edges()["top_x"] - 0.35 * width) < 1.0e-3, edges()
            sway.value = -1.0
            assert abs(edges()["top_x"] + 0.35 * width) < 1.0e-3, edges()
            assert ops.add_lattice_pose(rig_name=rig.name, preset="SQUASH") == {"FINISHED"}
            squash = poses_module.lattice_poses(helper)[1]
            sway.value = 0.0
            assert abs(edges()["height"] - 0.75) < 1.0e-3, edges()
            squash.value = -1.0
            assert abs(edges()["height"] - 1.25) < 1.0e-3, edges()
            squash.value = 0.0
            # Keyframed slider, then a preset that needs a denser cage and an
            # explicit grid change: shape and animation are kept.
            sway.value = 0.5
            sway.keyframe_insert("value", frame=1)
            sway.value = 1.0
            sway.keyframe_insert("value", frame=20)
            assert ops.add_lattice_pose(rig_name=rig.name, preset="WAVE") == {"FINISHED"}
            assert helper.data.points_u >= 6, helper.data.points_u
            poses_module.lattice_poses(helper)[2].value = 0.0
            rig.fbp_lattice_grid_preset = "LOOPS_4"
            _flush_fbp_safe_tasks()
            assert [pose.name for pose in poses_module.lattice_poses(helper)] == ["Sway", "Squash / Stretch", "Wave"]
            scene.frame_set(20)
            assert abs(edges()["top_x"] - 0.35 * width) < 1.0e-3, edges()
            scene.frame_set(1)
            assert abs(edges()["top_x"] - 0.175 * width) < 1.0e-3, edges()
            # Reset rewrites the rest cage; poses keep their deformation.
            assert ops.reset_lattice_helper(rig_name=rig.name) == {"FINISHED"}
            _flush_fbp_safe_tasks()
            scene.frame_set(20)
            assert abs(edges()["top_x"] - 0.35 * width) < 1.0e-3, edges()
            for pose in poses_module.lattice_poses(helper):
                pose.value = 0.0
            helper.data.shape_keys.animation_data_clear()
            # Custom pose: the cage edit lands in the pose, not in the rest cage.
            rest_right = edges()["right"]
            assert ops.add_lattice_pose(rig_name=rig.name, preset="") == {"FINISHED"}
            assert helper.mode == "EDIT"
            points = helper.data.points
            bpy.ops.lattice.select_all(action="DESELECT")
            points[len(points) - 1].select = True
            bpy.ops.transform.translate(value=(0.3, 0.0, 0.0))
            assert ops.finish_lattice_editing(rig_name=rig.name) == {"FINISHED"}
            assert helper.mode == "OBJECT" and helper.active_shape_key_index == 0
            custom = poses_module.lattice_poses(helper)[-1]
            assert edges()["right"] > rest_right + 0.05, (rest_right, edges())
            custom.value = 0.0
            assert abs(edges()["right"] - rest_right) < 1.0e-4
            for pose in list(poses_module.lattice_poses(helper)):
                assert ops.remove_lattice_pose(rig_name=rig.name, pose_name=pose.name) == {"FINISHED"}
            assert helper.data.shape_keys is None
            assert abs(edges()["right"] - rest_right) < 1.0e-4
    finally:
        scene.frame_set(frame)
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"width": round(width, 3)}


def test_lattice_pins_contract(_module):
    """Puppet pins bend the layer natively, keyframe, survive grid changes and clean up."""
    from mathutils import Vector
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    pins_module = importlib.import_module(f"{PACKAGE}.lattice_pins")
    scene = bpy.context.scene
    rig = _effect_stack_fixture_rig("FBP Lattice Pins", width=32)
    owned = [rig, *rig.children_recursive]
    registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
    for cls in registered:
        bpy.utils.register_class(cls)
    frame = scene.frame_current

    def surface():
        bpy.context.view_layer.update()
        evaluated = plane.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = evaluated.to_mesh()
        try:
            return [plane.matrix_world @ vertex.co for vertex in mesh.vertices]
        finally:
            evaluated.to_mesh_clear()

    def local_point(x, y):
        xs = [vertex.co.x for vertex in plane.data.vertices]
        ys = [vertex.co.y for vertex in plane.data.vertices]
        return plane.matrix_world @ Vector((
            min(xs) + x * (max(xs) - min(xs)), min(ys) + y * (max(ys) - min(ys)), 0.0,
        ))

    def nearest(points, target):
        return min(range(len(points)), key=lambda index: (points[index] - target).length)

    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
            ops = bpy.ops.fbp
            assert ops.add_effect(effect_id="LATTICE") == {"FINISHED"}
            plane = geo._fbp_plane(rig)
            helper = geo._fbp_lattice_object(rig)
            points_u, points_v = pins_module.puppet_grid_points(plane)
            rig.fbp_lattice_grid_preset = "CUSTOM"
            rig.fbp_lattice_link_loops = False
            rig.fbp_lattice_custom_loops_u = points_u - 2
            rig.fbp_lattice_custom_loops_v = points_v - 2
            _flush_fbp_safe_tasks()
            assert (helper.data.points_u, helper.data.points_v) == (points_u, points_v)
            rest = surface()
            left_spot, right_spot = local_point(0.2, 0.5), local_point(0.8, 0.5)
            left = pins_module.add_pin(rig, helper, plane, left_spot)
            right = pins_module.add_pin(rig, helper, plane, right_spot)
            pins_module.add_pin(rig, helper, plane, local_point(0.5, 0.9))
            assert len(pins_module.rig_pins(rig)) == 3
            assert max((a - b).length for a, b in zip(rest, surface())) < 1.0e-5
            # Weights form a partition of unity on every cage point.
            groups = [helper.vertex_groups[f"FBP Pin {index}"] for index in (1, 2, 3)]
            for index in range(len(helper.data.points)):
                total = 0.0
                for group in groups:
                    try:
                        total += group.weight(index)
                    except RuntimeError:
                        pass
                assert abs(total - 1.0) < 1.0e-3, (index, total)
            # A moved pin carries the drawing under it; the other pin anchors.
            left_index, right_index = nearest(rest, left_spot), nearest(rest, right_spot)
            right.location.y += 0.2
            moved = surface()
            assert (moved[right_index] - rest[right_index]).length > 0.19, moved[right_index] - rest[right_index]
            assert (moved[left_index] - rest[left_index]).length < 0.01
            # Rotation pivots on the pin.
            right.location.y -= 0.2
            right.rotation_euler.z = 0.4
            turned = surface()
            assert (turned[right_index] - rest[right_index]).length < 0.01
            assert max((a - b).length for a, b in zip(rest, turned)) > 0.02
            right.rotation_euler.z = 0.0
            # Keyframes animate the puppet natively.
            assert ops.lattice_pins_action(rig_name=rig.name, action="KEY") == {"FINISHED"}
            scene.frame_set(10)
            right.location.y += 0.2
            assert ops.lattice_pins_action(rig_name=rig.name, action="KEY") == {"FINISHED"}
            scene.frame_set(1)
            assert (surface()[right_index] - rest[right_index]).length < 1.0e-3
            scene.frame_set(10)
            assert (surface()[right_index] - rest[right_index]).length > 0.19
            # A grid change rebinds the pins to the new cage.
            rig.fbp_lattice_custom_loops_u = points_u
            _flush_fbp_safe_tasks()
            assert helper.data.points_u == points_u + 2
            scene.frame_set(10)
            assert (surface()[right_index] - rest[right_index]).length > 0.19
            # Rest Pose and Set as Rest.
            left.id_data.animation_data_clear()
            assert ops.lattice_pins_action(rig_name=rig.name, action="REST") == {"FINISHED"}
            assert max((a - b).length for a, b in zip(rest, surface())) < 1.0e-4
            left.location.x += 0.1
            assert ops.lattice_pins_action(rig_name=rig.name, action="SET_REST") == {"FINISHED"}
            assert max((a - b).length for a, b in zip(rest, surface())) < 1.0e-4
            # Pins are bones of one renderless controls armature that resolves to its layer.
            layers = importlib.import_module(f"{PACKAGE}.layers")
            controls = left.id_data
            assert all(pin.id_data == controls for pin in pins_module.rig_pins(rig))
            assert controls.hide_render and controls.data.display_type == "STICK"
            assert all(pin.custom_shape is not None for pin in pins_module.rig_pins(rig))
            assert [obj for obj in rig.children if obj.type == "ARMATURE"] == [controls]
            assert layers.fbp_resolve_rig_from_any_object(controls, bpy.context) == rig
            # Remove one pin, then the effect removes the rest.
            assert ops.remove_lattice_pin(rig_name=rig.name, pin_name=left.name) == {"FINISHED"}
            assert len(pins_module.rig_pins(rig)) == 2
            assert len([m for m in helper.modifiers if m.type == "HOOK"]) == 2
            geo._fbp_remove_lattice_effect(rig)
            assert not [obj for obj in bpy.data.objects if pins_module.is_lattice_controller(obj)]
    finally:
        scene.frame_set(frame)
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed([*owned, *[obj for obj in bpy.data.objects if pins_module.is_lattice_controller(obj)]]):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"grid": [points_u, points_v]}


def test_pose_mode_shows_effect_handles(_module):
    """In Pose Mode a layer shows every effect handle, Crop included, unselected."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    controls_module = importlib.import_module(f"{PACKAGE}.effect_controls")
    bones_module = importlib.import_module(f"{PACKAGE}.lattice_bones")
    rig = _effect_stack_fixture_rig("FBP Pose Handles", width=32)
    other = _effect_stack_fixture_rig("FBP Pose Handles Other", width=32)
    owned = [rig, *rig.children_recursive, other, *other.children_recursive]
    registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
    for cls in registered:
        bpy.utils.register_class(cls)

    def shown(layer):
        _flush_fbp_safe_tasks()
        controls_module.sync_global_controller_visibility(bpy.context)
        return sorted(
            f"{control.get(controls_module.KEY_EFFECT_ID)}:{control.get(controls_module.KEY_ROLE)}"
            for control in controls_module.rig_effect_controls(layer)
            if controls_module.is_effect_control(control) and control.visible_get()
        )

    try:
        for layer in (rig, other):
            for obj in bpy.context.view_layer.objects:
                obj.select_set(False)
            layer.select_set(True)
            bpy.context.view_layer.objects.active = layer
            with bpy.context.temp_override(active_object=layer, object=layer, selected_objects=[layer]):
                for effect_id in ("CROP", "SWIRL", "LATTICE"):
                    assert bpy.ops.fbp.add_effect(effect_id=effect_id) == {"FINISHED"}, effect_id
                    _flush_fbp_safe_tasks()
                assert bpy.ops.fbp.lattice_point_handles(rig_name=layer.name, action="ADD") == {"FINISHED"}
            _flush_fbp_safe_tasks()
        # Object Mode, layer selected, Lattice active: no Crop or Swirl handle.
        assert not shown(rig), shown(rig)
        armature = bones_module.bones_object(rig)
        assert geo._fbp_select_only(bpy.context, armature, "POSE")
        assert bones_module.posed_layer_rigs(bpy.context) == [rig]
        controls_module.ensure_posed_layer_controls(bpy.context, rig)
        handles = shown(rig)
        assert any(item.startswith("CROP:") for item in handles), handles
        assert any(item.startswith("SWIRL:") for item in handles), handles
        assert armature.mode == "POSE" and bpy.context.view_layer.objects.active == armature
        # Only the posed layer shows its handles.
        assert not shown(other), shown(other)
        assert geo._fbp_select_only(bpy.context, rig)
        assert not bones_module.posed_layer_rigs(bpy.context)
        assert not shown(rig), shown(rig)
    finally:
        if bpy.context.mode != "OBJECT" and bpy.ops.object.mode_set.poll():
            bpy.ops.object.mode_set(mode="OBJECT")
        for layer in (rig, other):
            try:
                owned.extend(obj for obj in layer.children_recursive if obj not in owned)
            except ReferenceError:
                pass
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
        for cls in reversed(registered):
            try:
                bpy.utils.unregister_class(cls)
            except RuntimeError:
                pass
    return {"handles": len(handles)}


def test_lattice_pin_names_contract(_module):
    """Add Pin survives renamed pins, stale pin data and controls left in Edit Mode."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    pins_module = importlib.import_module(f"{PACKAGE}.lattice_pins")
    from mathutils import Vector
    rig = _effect_stack_fixture_rig("FBP Lattice Pin Names", width=24)
    owned = [rig, *rig.children_recursive]
    registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
    for cls in registered:
        bpy.utils.register_class(cls)

    def spot(x, y):
        xs = [vertex.co.x for vertex in plane.data.vertices]
        ys = [vertex.co.y for vertex in plane.data.vertices]
        return plane.matrix_world @ Vector((
            min(xs) + x * (max(xs) - min(xs)), min(ys) + y * (max(ys) - min(ys)), 0.0,
        ))

    def hooks_are_consistent():
        for pin in pins_module.rig_pins(rig):
            hook = pins_module.pin_hook(helper, pin)
            assert hook is not None, pin.name
            assert hook.subtarget == pin.name, (hook.subtarget, pin.name)
            assert helper.vertex_groups.get(hook.vertex_group) is not None, hook.vertex_group

    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
            assert bpy.ops.fbp.add_effect(effect_id="LATTICE") == {"FINISHED"}
        plane = geo._fbp_plane(rig)
        helper = geo._fbp_lattice_object(rig)
        first = pins_module.add_pin(rig, helper, plane, spot(0.2, 0.5))
        second = pins_module.add_pin(rig, helper, plane, spot(0.8, 0.5))
        armature = first.id_data
        # A renamed pin takes the name the next pin would get.
        second.name = "Pin 3"
        third = pins_module.add_pin(rig, helper, plane, spot(0.5, 0.2))
        assert third.name not in {first.name, "Pin 3"}, third.name
        hooks_are_consistent()
        # Pin data left behind by an interrupted add does not hijack the next pin.
        helper.vertex_groups.new(name="FBP Pin 4")
        fourth = pins_module.add_pin(rig, helper, plane, spot(0.5, 0.8))
        hooks_are_consistent()
        assert not [group.name for group in helper.vertex_groups if "." in group.name]
        assert pins_module.pin_hook(helper, fourth).name.endswith(fourth.get(pins_module.PIN_ID_KEY))
        # Controls left in Edit Mode (Add Bones) still get a working pin.
        bpy.context.view_layer.objects.active = armature
        armature.select_set(True)
        with bpy.context.temp_override(active_object=armature, object=armature, selected_objects=[armature]):
            bpy.ops.object.mode_set(mode="EDIT")
        assert armature.mode == "EDIT"
        names = set()
        for x in (0.3, 0.4, 0.6):
            pin = pins_module.add_pin(rig, helper, plane, spot(x, 0.6))
            assert pin.name not in names
            assert pin.name.count(" ") == 1, pin.name  # "Pin 6", never "Pin 5 2"
            names.add(pin.name)
        assert armature.mode == "POSE" or armature.mode == "OBJECT", armature.mode
        assert len(pins_module.rig_pins(rig)) == 7
        hooks_are_consistent()
        # A pin bone deleted by hand takes its Hook and group with it on the next bind.
        lattice_bones = importlib.import_module(f"{PACKAGE}.lattice_bones")
        doomed = pins_module.rig_pins(rig)[-1]
        doomed_id = doomed.get(pins_module.PIN_ID_KEY)
        lattice_bones.remove_bone_names(armature, [doomed.name])
        pins_module.bind(rig, helper, plane, force=True)
        assert helper.modifiers.get(f"{pins_module.HOOK_PREFIX}{doomed_id}") is None
        assert helper.vertex_groups.get(f"{pins_module.GROUP_PREFIX}{doomed_id}") is None
        assert len(pins_module.rig_pins(rig)) == 6
        hooks_are_consistent()
        # Weights still form a partition of unity.
        groups = [helper.vertex_groups[pins_module.pin_hook(helper, pin).vertex_group] for pin in pins_module.rig_pins(rig)]
        for index in range(len(helper.data.points)):
            total = 0.0
            for group in groups:
                try:
                    total += group.weight(index)
                except RuntimeError:
                    pass
            assert abs(total - 1.0) < 1.0e-3, (index, total)
    finally:
        try:
            if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed([*owned, *[obj for obj in bpy.data.objects if pins_module.is_lattice_controller(obj)]]):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {}


def test_lattice_types_contract(_module):
    """Bones, Corner Pin, Grid point handles and Bend/Stiff pins stack on one cage."""
    from mathutils import Vector
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    pins_module = importlib.import_module(f"{PACKAGE}.lattice_pins")
    bones_module = importlib.import_module(f"{PACKAGE}.lattice_bones")
    corner_module = importlib.import_module(f"{PACKAGE}.lattice_corner_pin")
    layers = importlib.import_module(f"{PACKAGE}.layers")
    scene = bpy.context.scene
    rig = _effect_stack_fixture_rig("FBP Lattice Types", width=32)
    owned = [rig, *rig.children_recursive]
    registered = [cls for cls in geo.classes if not hasattr(bpy.types, cls.__name__)]
    for cls in registered:
        bpy.utils.register_class(cls)
    frame = scene.frame_current

    def surface():
        bpy.context.view_layer.update()
        evaluated = plane.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = evaluated.to_mesh()
        try:
            return [plane.matrix_world @ vertex.co for vertex in mesh.vertices]
        finally:
            evaluated.to_mesh_clear()

    def local_point(x, y):
        xs = [vertex.co.x for vertex in plane.data.vertices]
        ys = [vertex.co.y for vertex in plane.data.vertices]
        return plane.matrix_world @ Vector((
            min(xs) + x * (max(xs) - min(xs)), min(ys) + y * (max(ys) - min(ys)), 0.0,
        ))

    def nearest(points, target):
        return min(range(len(points)), key=lambda index: (points[index] - target).length)

    def drift(a, b):
        return max((p - q).length for p, q in zip(a, b))

    class _Reporter:
        def report(self, *_args):
            pass

    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
            ops = bpy.ops.fbp
            assert ops.add_effect(effect_id="LATTICE") == {"FINISHED"}
            plane = geo._fbp_plane(rig)
            helper = geo._fbp_lattice_object(rig)
            rest = surface()

            # Grid: one handle per cage point, keyable in Object Mode.
            assert ops.lattice_point_handles(rig_name=rig.name, action="ADD") == {"FINISHED"}
            handles = pins_module.rig_pins(rig, kinds=(pins_module.KIND_POINT,))
            assert len(handles) == len(helper.data.points)
            # Minimal handles: thin shapes in Grease Pencil's deform-box grey,
            # always in front, resized by Handle Size without moving or rebinding anything.
            armature = bones_module.bones_object(rig)
            assert armature.show_in_front
            # Cage corners are larger rings, every other point is a small ring.
            shapes = {h.custom_shape[bones_module.SHAPE_KEY] for h in handles}
            assert shapes == {"POINT", "GRID_CORNER"}, shapes
            assert sum(h.custom_shape[bones_module.SHAPE_KEY] == "GRID_CORNER" for h in handles) == 4
            first = [h for h in handles if h.custom_shape[bones_module.SHAPE_KEY] == "POINT"][0]
            assert len(first.custom_shape.data.polygons) >= 1
            assert first.color.palette == 'CUSTOM'
            normal = tuple(first.color.custom.normal)
            assert normal[0] > 0.8 and abs(normal[0] - normal[2]) < 0.05, normal
            # The overlay draws handles from their world size; Blender's own
            # shape is only a speck at the point.
            base_scale = float(bones_module.handle_world_size(first))
            assert abs(base_scale - bones_module.handle_size(plane, "POINT", rig)) < 1.0e-6
            assert float(first.custom_shape_scale_xyz[0]) < base_scale * 0.01
            bind_before = str(helper.get(pins_module.BIND_SIGNATURE_KEY, ""))
            rig.fbp_lattice_handle_size = 2.0
            assert abs(float(bones_module.handle_world_size(first)) - 2.0 * base_scale) < 1.0e-6
            assert str(helper.get(pins_module.BIND_SIGNATURE_KEY, "")) == bind_before
            rig.fbp_lattice_handle_size = 1.0
            # Lattice is offered in both the Image (Canvas) and Mesh (Deform) menus.
            registry = importlib.import_module(f"{PACKAGE}.effects_registry")
            for sections in (registry.FBP_IMAGE_EFFECT_MENU_SECTIONS, registry.FBP_MESH_EFFECT_MENU_SECTIONS):
                assert any("LATTICE" in tokens for _label, _icon, tokens in sections)
            corner_index = len(helper.data.points) - 1
            moved_handle = [h for h in handles if int(h[pins_module.PIN_POINT_KEY]) == corner_index][0]
            moved_handle.location.x += 0.2
            assert drift(rest, surface()) > 0.05
            assert ops.lattice_point_handles(rig_name=rig.name, action="REST") == {"FINISHED"}
            assert drift(rest, surface()) < 1.0e-5
            assert ops.lattice_point_handles(rig_name=rig.name, action="REMOVE") == {"FINISHED"}
            assert not pins_module.rig_pins(rig)
            assert not helper.vertex_groups and not helper.modifiers

            # Bones: a shoulder-elbow-hand chain with IK, weights on the cage.
            assert geo._fbp_refine_lattice_cage(_Reporter(), rig, plane, *pins_module.puppet_grid_points(plane))
            helper = geo._fbp_lattice_object(rig)
            rest = surface()
            armature = bones_module.ensure_armature(rig, helper, plane)
            assert geo._fbp_select_only(bpy.context, armature, "EDIT")
            to_local = lambda x, y: bones_module.local_point(rig, armature, local_point(x, y))
            upper = bones_module.add_bone(armature, to_local(0.5, 0.9), to_local(0.5, 0.6))
            lower = bones_module.add_bone(armature, to_local(0.5, 0.6), to_local(0.5, 0.3), upper)
            assert armature.data.edit_bones[lower].use_connect
            target = bones_module.add_ik_target(armature, [upper, lower])
            assert geo._fbp_select_only(bpy.context, armature, "POSE")
            bones_module.setup_pose_constraints(armature, [([upper, lower], target)])
            assert bones_module.bind(rig, helper, plane, force=True)
            assert helper.modifiers[0].name == bones_module.MODIFIER_NAME
            assert set(helper.vertex_groups.keys()) == {upper, lower}
            assert drift(rest, surface()) < 1.0e-4
            hand_index = nearest(rest, local_point(0.5, 0.3))
            shoulder_index = nearest(rest, local_point(0.5, 0.9))
            pose_target = armature.pose.bones[target]
            offset = Vector((0.15, 0.0, 0.0))
            pose_target.location = armature.data.bones[target].matrix_local.inverted().to_3x3() @ (
                armature.matrix_world.inverted().to_3x3() @ (plane.matrix_world.to_3x3() @ offset)
            )
            posed = surface()
            assert (posed[hand_index] - rest[hand_index]).length > 0.05
            assert (posed[shoulder_index] - rest[shoulder_index]).length < 0.02
            assert ops.lattice_bones_action(rig_name=rig.name, action="KEY") == {"FINISHED"}
            assert armature.animation_data and armature.animation_data.action
            # The keyed pose would come back on the next evaluation: drop it.
            armature.animation_data_clear()
            assert ops.lattice_bones_action(rig_name=rig.name, action="REST") == {"FINISHED"}
            assert drift(rest, surface()) < 1.0e-4
            assert armature.hide_render
            assert layers.fbp_resolve_rig_from_any_object(armature, bpy.context) == rig
            assert geo._fbp_select_only(bpy.context, rig)

            # Pins stack on the bones: Bend pins only turn, Stiff Area rebinds.
            bend = pins_module.add_pin(rig, helper, plane, local_point(0.2, 0.2), kind=pins_module.KIND_BEND)
            assert pins_module.pin_kind(bend) == pins_module.KIND_BEND and all(bend.lock_location)
            other = pins_module.add_pin(rig, helper, plane, local_point(0.8, 0.8))
            assert drift(rest, surface()) < 1.0e-4
            bend.rotation_euler.z = 0.5
            assert drift(rest, surface()) > 0.01
            bend.rotation_euler.z = 0.0
            before = str(helper.get(pins_module.BIND_SIGNATURE_KEY, ""))
            area_shape = other.custom_shape.name
            other.fbp_lattice_pin_stiffness = 0.6
            _flush_fbp_safe_tasks()
            # The pin's dashed circle grows to show its Stiff Area.
            assert other.custom_shape.name != area_shape
            assert str(helper.get(pins_module.BIND_SIGNATURE_KEY, "")) != before
            assert drift(rest, surface()) < 1.0e-4

            # Corner Pin: true perspective, live while the corners animate.
            assert ops.lattice_corner_pin(rig_name=rig.name, action="SETUP") == {"FINISHED"}
            helper = geo._fbp_lattice_object(rig)
            assert rig.fbp_lattice_mode == "CORNER_PIN"
            corners = corner_module.corner_handles(rig)
            assert sorted(corners) == ["BL", "BR", "TL", "TR"]
            assert min(helper.data.points_u, helper.data.points_v) >= corner_module.MIN_POINTS
            scene.frame_set(1)
            rest = surface()
            assert ops.lattice_corner_pin(rig_name=rig.name, action="KEY") == {"FINISHED"}
            scene.frame_set(10)
            corners["TR"].location.x -= 0.2
            corners["TR"].location.y -= 0.1
            corners["TR"].keyframe_insert("location", frame=10)
            geo.fbp_update_live_lattices(scene, force=True)
            tilted = surface()
            assert drift(rest, tilted) > 0.05
            # A projective map keeps straight lines straight: the diagonal stays a line.
            matrix = corner_module.homography(
                [r for _role, _label, r, _turn in corner_module.ROLES],
                corner_module.corner_targets(rig, helper),
            )
            assert abs(float(matrix[2][0])) + abs(float(matrix[2][1])) > 1.0e-4
            scene.frame_set(1)
            geo.fbp_update_live_lattices(scene, force=True)
            assert drift(rest, surface()) < 1.0e-3
            assert corners["TR"].id_data == armature
            assert layers.fbp_resolve_rig_from_any_object(corners["TR"].id_data, bpy.context) == rig
            assert ops.lattice_corner_pin(rig_name=rig.name, action="REMOVE") == {"FINISHED"}
            assert rig.fbp_lattice_mode == "FREEFORM" and not corner_module.corner_handles(rig)

            # Removing the effect leaves no controller behind.
            geo._fbp_remove_lattice_effect(rig)
            assert not [obj for obj in bpy.data.objects if pins_module.is_lattice_controller(obj)]
            assert not [obj for obj in bpy.data.objects if obj.name.startswith("FBP Handle")]
    finally:
        scene.frame_set(frame)
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed([*owned, *[obj for obj in bpy.data.objects if pins_module.is_lattice_controller(obj)]]):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"types": ["GRID", "BONES", "PINS", "CORNER_PIN"]}


def _effect_stage_materials(geo, rig):
    """Return ``{modifier name: [(socket, shader effect ids)]}`` for material inputs."""
    result = {}
    for modifier in geo._fbp_plane(rig).modifiers:
        node_group = getattr(modifier, "node_group", None)
        if getattr(modifier, "type", "") != "NODES" or node_group is None:
            continue
        for item in node_group.interface.items_tree:
            if (
                getattr(item, "in_out", "") != "INPUT"
                or getattr(item, "socket_type", "") != "NodeSocketMaterial"
            ):
                continue
            material = geo._fbp_modifier_input_get(modifier, item.identifier)
            if material is not None:
                result.setdefault(modifier.name, []).append((item.name, material))
    return result


def test_effect_mixed_stack_keyed_composites(_module):
    """Keyed Image effect values reach the composites under a Mesh effect on
    the same frame, not one frame later."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    scene = bpy.context.scene
    rig = _effect_stack_fixture_rig("FBP Effect Keyed Composite")
    owned = [rig, *rig.children_recursive]
    previous_frame = scene.frame_current
    try:
        for effect_id in ("HUE_SATURATION", "MESH_WIGGLE"):
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
        keyed = 0
        for channel in rig.fbp_effect_instance_channels:
            if channel.effect_id != "HUE_SATURATION" or not channel.active:
                continue
            attribute = {
                "FLOAT": "float_value", "FACTOR": "factor_value", "POSITIVE": "positive_value",
            }.get(channel.value_kind, "")
            if not attribute or not hasattr(channel, attribute):
                continue
            value = float(getattr(channel, attribute))
            setattr(channel, attribute, value)
            channel.keyframe_insert(attribute, frame=1)
            setattr(channel, attribute, value * 0.5 + 0.1)
            channel.keyframe_insert(attribute, frame=12)
            keyed += 1
        assert keyed, "no Hue & Saturation channel to key"
        owner_id = geo._fbp_effect_stack_owner_id(rig)

        def values(material):
            return {
                node.name: tuple(
                    round(float(socket.default_value), 5)
                    for socket in node.inputs
                    if isinstance(getattr(socket, "default_value", None), (int, float))
                )
                for node in geo._fbp_shader_effect_nodes(material, effect_id="HUE_SATURATION")
            }

        compared = 0
        for frame in range(1, 7):
            scene.frame_set(frame)
            geo.fbp_effect_evolve_frame_change(scene)
            source = values(geo._fbp_plane_source_material(rig))
            for material in bpy.data.materials:
                if str(material.get("fbp_effect_composite_owner_id", "") or "") != owner_id:
                    continue
                for name, mirrored in values(material).items():
                    assert source.get(name) == mirrored, (frame, material.name, source.get(name), mirrored)
                    compared += 1
        assert compared, "no composite mirrors Hue & Saturation"
    finally:
        scene.frame_set(previous_frame)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"keyed_channels": keyed, "compared": compared}


def test_effect_stack_evaluation_order(_module):
    """Each row is built only from the rows below it in the visible stack."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Evaluation Order")
    owned = [rig, *rig.children_recursive]
    try:
        for effect_id in ("HUE_SATURATION", "BRIGHTNESS_CONTRAST", "PAPER_SHARDS", "VIGNETTE"):
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
        tokens = {geo._fbp_effect_ref_effect_id(token): token for token in geo._fbp_mixed_effect_tokens(rig)}
        # UI top -> bottom: a color effect above a Mesh effect that reads color.
        desired = [tokens[name] for name in ("VIGNETTE", "PAPER_SHARDS", "BRIGHTNESS_CONTRAST", "HUE_SATURATION")]
        assert geo._fbp_apply_mixed_effect_order(rig, desired)
        mesh = geo.fbp_find_effect_modifier(rig, "PAPER_SHARDS")
        consumed = [
            sorted(geo._fbp_shader_effect_id(node) for node in geo._fbp_shader_effect_nodes(material))
            for _socket, material in _effect_stage_materials(geo, rig).get(mesh.name, ())
        ]
        assert consumed, "Paper Shards must read the cumulative lower-stack material"
        for effect_ids in consumed:
            assert effect_ids == ["BRIGHTNESS_CONTRAST", "HUE_SATURATION"], effect_ids

        # Hiding a lower row must also reach the copied material the Mesh row reads.
        assert geo.fbp_set_effect_visible(rig, "BRIGHTNESS_CONTRAST", False)
        for _socket, material in _effect_stage_materials(geo, rig).get(mesh.name, ()):
            for node in geo._fbp_shader_effect_nodes(material, effect_id="BRIGHTNESS_CONTRAST"):
                assert node.mute, "hidden lower effect must be muted for the Mesh row"
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"mesh_inputs": len(consumed)}


def test_effect_render_visibility_contract(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Render Visibility")
    owned = [rig, *rig.children_recursive]

    def mutes():
        state = {}
        for material in geo._fbp_plane_materials(rig):
            for node in geo._fbp_shader_effect_nodes(material):
                state[(material.name, node.name)] = node.mute
        for modifier_name, inputs in _effect_stage_materials(geo, rig).items():
            for socket_name, material in inputs:
                for node in geo._fbp_shader_effect_nodes(material):
                    state[(modifier_name, socket_name, node.name)] = node.mute
        return state

    try:
        for effect_id in ("HUE_SATURATION", "SWIRL", "MIRROR", "VIGNETTE"):
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
        first_vignette = geo.effect_instance_id(
            geo._fbp_find_shader_effect_nodes_for_rig(rig, "VIGNETTE")[0]
        )
        assert geo.fbp_duplicate_effect_instance(rig, "VIGNETTE", first_vignette)
        second_vignette = next(
            geo.effect_instance_id(node)
            for node in geo._fbp_find_shader_effect_nodes_for_rig(rig, "VIGNETTE")
            if geo.effect_instance_id(node) != first_vignette
        )
        # Whole-effect toggle on a MULTI effect, one exact instance, and a SINGLE effect.
        geo.fbp_set_effect_render_visible(rig, "HUE_SATURATION", False)
        geo.fbp_set_effect_render_visible(rig, "VIGNETTE", False, instance_id=second_vignette)
        geo.fbp_set_effect_render_visible(rig, "SWIRL", False)
        before = mutes()
        assert not any(before.values()), "render-only toggles must not hide the viewport"

        backup = geo.fbp_effect_render_guard_pre(scene=bpy.context.scene, rigs=[rig])
        during = mutes()
        hidden = {"HUE_SATURATION", "SWIRL"}
        for node in geo._fbp_find_shader_effect_nodes_for_rig(rig, "VIGNETTE"):
            expected = geo.effect_instance_id(node) == second_vignette
            assert node.mute is expected, (node.name, node.mute)
        for effect_id in hidden:
            for node in geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id):
                assert node.mute, f"{effect_id} must be hidden in the render"
        composite_mutes = {key: value for key, value in during.items() if len(key) == 3}
        assert composite_mutes and any(composite_mutes.values()), (
            "Mesh-effect composite materials must mirror render-only mutes"
        )

        assert geo.fbp_effect_render_guard_post(backup) == []
        after = mutes()
        assert after == before, (
            "render restore must return every node to its viewport state",
            {key: (before.get(key), after.get(key)) for key in set(before) | set(after) if before.get(key) != after.get(key)},
        )
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"render_backup_entries": len(backup)}


def _skip_unless_cycles_render():
    if (
        os.environ.get("FBP_TEST_SKIP_NATIVE_RENDER", "") == "1"
        and os.environ.get("FBP_TEST_CYCLES_RENDER", "") != "1"
    ):
        raise SkipTest("Native render disabled; set FBP_TEST_CYCLES_RENDER=1 for the Cycles CPU check")


@contextlib.contextmanager
def _cycles_center_renderer(name, owned):
    """Yield a function that renders only ``owned`` and returns the center RGBA."""
    scene = bpy.context.scene
    camera = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    scene.collection.objects.link(camera)
    camera.location = (0.0, -6.0, 0.0)
    camera.rotation_euler = (math.pi / 2.0, 0.0, 0.0)
    settings = scene.render
    previous = {
        "camera": scene.camera, "engine": settings.engine,
        "x": settings.resolution_x, "y": settings.resolution_y,
        "percentage": settings.resolution_percentage, "filepath": settings.filepath,
        "transparent": settings.film_transparent,
        "color_mode": settings.image_settings.color_mode,
        "compositing": settings.use_compositing,
    }
    hidden_objects = [obj for obj in scene.objects if obj not in owned and not obj.hide_render]
    output = WORKDIR / f"{name.replace(' ', '_').lower()}.png"

    def render_center():
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(str(output), check_existing=False)
        try:
            width, height = image.size
            index = ((height // 2) * width + width // 2) * 4
            return tuple(image.pixels[index:index + 4])
        finally:
            bpy.data.images.remove(image)

    try:
        for obj in hidden_objects:
            obj.hide_render = True
        scene.camera = camera
        settings.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = 4
        settings.resolution_x, settings.resolution_y = 32, 24
        settings.resolution_percentage = 100
        settings.filepath = str(output)
        settings.film_transparent = True
        settings.image_settings.color_mode = "RGBA"
        # Earlier compositor tests leave artist nodes without a Group Output
        # in the scene tree; with compositing on, Blender then writes nothing.
        settings.use_compositing = False
        yield render_center
    finally:
        scene.camera = previous["camera"]
        settings.engine = previous["engine"]
        settings.resolution_x, settings.resolution_y = previous["x"], previous["y"]
        settings.resolution_percentage = previous["percentage"]
        settings.filepath = previous["filepath"]
        settings.film_transparent = previous["transparent"]
        settings.image_settings.color_mode = previous["color_mode"]
        settings.use_compositing = previous["compositing"]
        for obj in hidden_objects:
            obj.hide_render = False
        for obj in reversed([*owned, camera]):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass


def test_remesh_effects_keep_image_material(_module):
    """Remeshed mesh effects must not leave faces on an empty material slot."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    results = {}
    for effect_id in ("ACCORDION_FOLD", "KINETIC_TILES", "SCULPT_WAVES", "IMAGE_RELIEF"):
        rig = _effect_stack_fixture_rig(f"FBP Remesh Material {effect_id}", width=32)
        owned = [rig, *rig.children_recursive]
        try:
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
            depsgraph = bpy.context.evaluated_depsgraph_get()
            planes = [
                obj for obj in owned
                if getattr(obj, "type", "") == "MESH" and len(getattr(obj.data, "polygons", ()))
            ]
            assert planes, effect_id
            for plane in planes:
                mesh = plane.evaluated_get(depsgraph).data
                assert len(mesh.polygons), f"{effect_id}: {plane.name} has no faces"
                slots = [mesh.materials[index] if index < len(mesh.materials) else None
                         for index in {poly.material_index for poly in mesh.polygons}]
                assert all(slot is not None for slot in slots), (
                    f"{effect_id}: {plane.name} faces use an empty material slot"
                )
            results[effect_id] = len(planes)
        finally:
            for obj in reversed(owned):
                try:
                    bpy.data.objects.remove(obj, do_unlink=True)
                except (ReferenceError, RuntimeError):
                    pass
    return results


def test_effect_render_visibility_cycles(_module):
    """Render real pixels: a render-hidden effect must not reach the image."""
    _skip_unless_cycles_render()
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Render Pixels")
    with _cycles_center_renderer("FBP Render Pixels Camera", [rig, *rig.children_recursive]) as render_center:
        assert geo.fbp_add_effect(rig, "INVERT", select_object_mask_helper=False, inherit_active_group=False)
        inverted = render_center()
        geo.fbp_set_effect_render_visible(rig, "INVERT", False)
        hidden = render_center()
        # The fixture is (0.2, 0.4, 0.8): Invert makes red brighter than blue.
        assert inverted[0] > inverted[2], inverted
        assert hidden[2] > hidden[0], f"render-hidden Invert still rendered: {hidden}"
        nodes = geo._fbp_find_shader_effect_nodes_for_rig(rig, "INVERT")
        assert nodes and not any(node.mute for node in nodes), "viewport state must be restored"
    return {"inverted": [round(value, 3) for value in inverted], "hidden": [round(value, 3) for value in hidden]}


def test_effect_global_mask_hide_cycles(_module):
    """A hidden global mask must leave the layer alpha untouched, not squared."""
    _skip_unless_cycles_render()
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Global Mask Hide", alpha=0.5)

    def links():
        return [
            sorted(
                (link.from_node.name, link.from_socket.identifier, link.to_node.name, link.to_socket.identifier)
                for link in material.node_tree.links
            )
            for material in geo._fbp_plane_materials(rig)
        ]

    with _cycles_center_renderer("FBP Global Mask Camera", [rig, *rig.children_recursive]) as render_center:
        plain = render_center()[3]
        assert geo.fbp_add_effect(rig, "LUMA_MATTE", select_object_mask_helper=False, inherit_active_group=False)
        geo.fbp_set_effect_visible(rig, "LUMA_MATTE", False)
        viewport_hidden = render_center()[3]
        geo.fbp_set_effect_visible(rig, "LUMA_MATTE", True)
        viewport_links = links()
        geo.fbp_set_effect_render_visible(rig, "LUMA_MATTE", False)
        render_hidden = render_center()[3]
        assert links() == viewport_links, "viewport mask graph must be restored after render"
    assert abs(plain - 0.5) < 0.05, plain
    assert abs(viewport_hidden - plain) < 0.02, (plain, viewport_hidden)
    assert abs(render_hidden - plain) < 0.02, (plain, render_hidden)
    return {"alpha": round(plain, 3), "viewport_hidden": round(viewport_hidden, 3), "render_hidden": round(render_hidden, 3)}


def test_effect_bake_cycles(_module):
    """Apply Effects bakes the shader effects into PNG pixels and restores the material."""
    _skip_unless_cycles_render()
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    bake = importlib.import_module(f"{PACKAGE}.effect_bake")
    rig = _effect_stack_fixture_rig("FBP Effect Bake")
    owned = [rig, *rig.children_recursive]

    def links(materials):
        return [
            sorted(
                (link.from_node.name, link.from_socket.identifier, link.to_node.name, link.to_socket.identifier)
                for link in material.node_tree.links
            )
            for material in materials
        ]

    try:
        assert geo.fbp_add_effect(rig, "INVERT", select_object_mask_helper=False, inherit_active_group=False)
        plane = rig.fbp_plane_target
        materials = bake._plane_materials(plane)
        assert materials
        before = links(materials)
        width, height = bake._source_size(materials)
        assert (width, height) == (16, 16), (width, height)
        output = WORKDIR / "fbp_effect_bake"
        output.mkdir(exist_ok=True)
        files = bake._bake_frames(
            bpy.context, rig, plane, materials, width, height,
            [int(bpy.context.scene.frame_current)], str(output), "bake_",
        )
        assert files == ["bake_0001.png"], files
        assert links(materials) == before, "the material graph must be restored after baking"
        assert not any(
            node.get(bake._BAKE_NODE_TAG) for material in materials for node in material.node_tree.nodes
        ), "temporary bake nodes must be removed"
        image = bpy.data.images.load(str(output / files[0]), check_existing=False)
        try:
            index = (8 * 16 + 8) * 4
            pixel = tuple(image.pixels[index:index + 4])
        finally:
            bpy.data.images.remove(image)
        # The fixture is (0.2, 0.4, 0.8): baked Invert makes red brighter than blue.
        assert pixel[0] > pixel[2], pixel
        assert pixel[3] > 0.99, pixel
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"pixel": [round(value, 3) for value in pixel]}


def test_effect_bake_straight_alpha(_module):
    """One Combined bake keeps the colour of half-transparent pixels straight.

    Two Emit bakes left the texture's Alpha unconnected, so Cycles baked a
    premultiplied colour and soft edges came out darker.
    """
    _skip_unless_cycles_render()
    bake = importlib.import_module(f"{PACKAGE}.effect_bake")
    rig = _effect_stack_fixture_rig("FBP Effect Bake Straight Alpha", alpha=0.5)
    owned = [rig, *rig.children_recursive]
    try:
        plane = rig.fbp_plane_target
        materials = bake._plane_materials(plane)
        width, height = bake._source_size(materials)
        output = WORKDIR / "fbp_effect_bake_straight"
        output.mkdir(exist_ok=True)
        files = bake._bake_frames(
            bpy.context, rig, plane, materials, width, height,
            [int(bpy.context.scene.frame_current)], str(output), "bake_",
        )
        assert not any(
            node.get(bake._BAKE_NODE_TAG) for material in materials for node in material.node_tree.nodes
        ), "temporary bake nodes must be removed"
        image = bpy.data.images.load(str(output / files[0]), check_existing=False)
        try:
            index = (8 * 16 + 8) * 4
            pixel = tuple(image.pixels[index:index + 4])
        finally:
            bpy.data.images.remove(image)
        # The fixture is (0.2, 0.4, 0.8) at 50% alpha.
        assert abs(pixel[3] - 0.5) < 0.02, pixel
        for value, expected in zip(pixel[:3], (0.2, 0.4, 0.8)):
            assert abs(value - expected) < 0.02, pixel
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"pixel": [round(value, 3) for value in pixel]}


def test_effect_bake_eevee_camera(_module):
    """The EEVEE camera of Apply Effects frames the plane's UV square exactly."""
    from bpy_extras.object_utils import world_to_camera_view

    bake = importlib.import_module(f"{PACKAGE}.effect_bake")
    rig = _effect_stack_fixture_rig("FBP Effect Bake Camera", width=32)
    owned = [rig, *rig.children_recursive]
    scene = bpy.data.scenes.new("FBP Effect Bake Camera Scene")
    camera = None
    try:
        rig.location = (1.0, 2.0, 3.0)
        rig.rotation_euler = (0.3, 0.2, 0.5)
        bpy.context.view_layer.update()
        plane = rig.fbp_plane_target
        width, height = bake._source_size(bake._plane_materials(plane))
        assert (width, height) == (32, 16), (width, height)
        scene.render.resolution_x, scene.render.resolution_y = width, height
        depsgraph = bpy.context.evaluated_depsgraph_get()
        camera = bake._fitted_camera(scene, plane, depsgraph, width, height)
        origin, u_edge, v_edge = bake._uv_frame(plane, depsgraph)
        for (u, v) in ((0, 0), (1, 0), (0, 1), (1, 1), (0.5, 0.5)):
            point = origin + u_edge * u + v_edge * v
            projected = world_to_camera_view(scene, camera, point)
            assert abs(projected.x - u) < 1e-4 and abs(projected.y - v) < 1e-4, (u, v, tuple(projected))
            assert projected.z > 0.0, tuple(projected)
    finally:
        if camera is not None:
            data = camera.data
            bpy.data.objects.remove(camera, do_unlink=True)
            bpy.data.cameras.remove(data)
        bpy.data.scenes.remove(scene)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"framed": True}


def test_effect_bake_switch_off(_module):
    """After Apply Effects the image effects are switched off, not removed."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    bake = importlib.import_module(f"{PACKAGE}.effect_bake")
    rig = _effect_stack_fixture_rig("FBP Effect Bake Switch Off")
    owned = [rig, *rig.children_recursive]
    try:
        assert geo.fbp_add_effect(rig, "INVERT", select_object_mask_helper=False, inherit_active_group=False)
        assert geo.fbp_effect_visible_state(rig, "INVERT")
        assert bake.fbp_switch_off_image_effects(rig) >= 1
        assert "INVERT" in tuple(geo.fbp_effect_ids_for_rig(rig)), "the effect must stay in the stack"
        assert not geo.fbp_effect_visible_state(rig, "INVERT")
        assert not geo.fbp_effect_render_visible_state(rig, "INVERT")
        geo.fbp_set_effect_visible(rig, "INVERT", True)
        assert geo.fbp_effect_visible_state(rig, "INVERT"), "the eye icon must switch it back on"
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"switched_off": True}


def test_effect_operator_cleanup_contract(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Effect Operator Cleanup")
    owned = [rig, *rig.children_recursive]
    # Effect operators are interactive-only; register them for this test.
    registered = []
    for cls in geo.classes:
        if not hasattr(bpy.types, cls.__name__):
            bpy.utils.register_class(cls)
            registered.append(cls)

    def per_instance_state_keys():
        return sorted(
            key for key in rig.keys()
            if key.startswith(("fbp_effect_visible_h_", "fbp_effect_render_visible_h_"))
        )

    def assert_persisted_stack_matches(label):
        report = geo.fbp_effect_stack_v2_report(rig)
        assert report["valid"], (label, report["issues"])

    try:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=[rig]):
            ops = bpy.ops.fbp
            for effect_id in ("HUE_SATURATION", "POSTERIZE", "SWIRL"):
                assert ops.add_effect(effect_id=effect_id) == {"FINISHED"}, effect_id

            # Removing a whole MULTI effect retires its per-instance visibility.
            keys_before = set(per_instance_state_keys())
            assert ops.add_effect(effect_id="VIGNETTE") == {"FINISHED"}
            geo.fbp_set_effect_visible(rig, "VIGNETTE", False)
            geo.fbp_set_effect_visible(rig, "VIGNETTE", True)
            vignette_keys = set(per_instance_state_keys()) - keys_before
            assert vignette_keys, "a MULTI effect stores per-instance visibility"
            assert geo.fbp_remove_effect(rig, "VIGNETTE")
            leftover = vignette_keys & set(per_instance_state_keys())
            assert not leftover, leftover

            def instance_of(effect_id):
                return next(
                    (item.instance_id for item in rig.fbp_effects if item.effect_id == effect_id), ""
                )

            # Group two compatible COLOR effects; Swirl lives in the UV chain.
            ops.set_effect_selection(mode="NONE")
            assert ops.select_effect(
                effect_id="HUE_SATURATION", instance_id=instance_of("HUE_SATURATION"),
            ) == {"FINISHED"}
            assert ops.select_effect(
                effect_id="POSTERIZE", instance_id=instance_of("POSTERIZE"), use_ctrl=True,
            ) == {"FINISHED"}
            assert ops.create_effect_group() == {"FINISHED"}
            group_id = geo.fbp_effect_group_id_for_rig(rig, "POSTERIZE", normalize=False)
            assert group_id

            # Adding from a group member places the new row inside that group;
            # it must not land on top and make the group absorb Swirl.
            assert ops.select_effect(
                effect_id="POSTERIZE", instance_id=instance_of("POSTERIZE"),
            ) == {"FINISHED"}
            assert ops.add_effect(effect_id="EDGE_DETECT") == {"FINISHED"}
            rows = [item.effect_id for item in rig.fbp_effects if item.effect_id]
            assert rows.index("EDGE_DETECT") == rows.index("POSTERIZE") + 1, rows
            assert geo.fbp_effect_group_id_for_rig(rig, "EDGE_DETECT", normalize=False) == group_id
            assert not geo.fbp_effect_group_id_for_rig(rig, "SWIRL", normalize=False)
            assert_persisted_stack_matches("add into group")

            # Re-adding an effect already on the layer never moves it into
            # the selected group.
            assert ops.select_effect(effect_id="SWIRL") == {"FINISHED"}
            assert ops.add_effect(effect_id="BRIGHTNESS_CONTRAST") == {"FINISHED"}
            assert not geo.fbp_effect_group_id_for_rig(rig, "BRIGHTNESS_CONTRAST", normalize=False)
            assert ops.select_effect(
                effect_id="POSTERIZE", instance_id=instance_of("POSTERIZE"),
            ) == {"FINISHED"}
            assert ops.add_effect(effect_id="BRIGHTNESS_CONTRAST") == {"FINISHED"}
            assert not geo.fbp_effect_group_id_for_rig(rig, "BRIGHTNESS_CONTRAST", normalize=False)

            ops.set_effect_selection(mode="NONE")
            assert ops.select_effect(effect_id="SWIRL") == {"FINISHED"}
            assert ops.remove_selected_effects() == {"FINISHED"}
            assert_persisted_stack_matches("remove selected")

            assert ops.clear_effect_stack() == {"FINISHED"}
            assert_persisted_stack_matches("clear stack")
            assert not per_instance_state_keys(), per_instance_state_keys()
            stored = geo.decode_effect_stack(
                rig.get(geo.FBP_EFFECT_STACK_KEY, ""), definitions=geo.fbp_effect_definition,
            )
            assert not stored.get("instances"), stored

            # Removing the only remaining row also updates the saved stack.
            assert ops.add_effect(effect_id="PIXELATE") == {"FINISHED"}
            assert ops.remove_effect(effect_id="PIXELATE") == {"FINISHED"}
            assert_persisted_stack_matches("remove last effect")
    finally:
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"operators_registered": len(registered)}


def test_audited_operator_tooltips(_module):
    tooltips = importlib.import_module(f"{PACKAGE}.tooltips")
    audited = (
        "fbp.reset_uilist_filter", "fbp.uilist_column_visibility",
        "fbp.uilist_column_drag", "fbp.uilist_columns_reset",
        "fbp.uilist_label_alignment", "fbp.move_layer_filter_preset",
        "fbp.safe_gp_mask_shrink_fatten",
        "fbp.copy_grease_pencil_scrub_keyframes",
        "fbp.paste_grease_pencil_scrub_keyframes",
        "fbp.duplicate_grease_pencil_scrub_keyframes",
        "fbp.delete_grease_pencil_scrub_keyframes",
        "fbp.select_all_grease_pencil_scrub_keyframes",
        "fbp.mirror_grease_pencil_scrub_keyframes",
        "fbp.set_grease_pencil_scrub_keyframe_type",
        "fbp.set_grease_pencil_scrub_position", "fbp.set_quick_mask_slot",
        "fbp.reset_quick_mask_slots", "fbp.quick_mask_library_popup",
        "fbp.quick_effect_library_popup", "fbp.gradient_controller",
        "fbp.apply_layer_set", "fbp.motion_select_row",
        "fbp.select_generation_rename_row", "fbp.drop_media",
        "fbp.stack_row_action", "fbp.add_compositor_asset",
        "fbp.layer_set_row_action", "fbp.layer_set_batch",
        "fbp.remap_layer_set_source", "fbp.layer_set_preview",
        "fbp.output_pass_action", "fbp.validate_composite",
        "fbp.compositor_package_action", "fbp.compositor_auto_layers",
        "fbp.compositor_select_row", "fbp.compositor_layer_action",
        "fbp.compositor_effect_select_row", "fbp.compositor_sync",
        "fbp.move_effect_stack_preset", "fbp.gradient_light_controller",
    )
    assert len(audited) == 40 and len(set(audited)) == 40, audited
    missing = [item for item in audited if not tooltips.EXACT_TOOLTIPS.get(item)]
    assert not missing, missing
    # Tooltips stay short: one or two plain sentences on a single line.
    verbose = [
        item for item, text in tooltips.EXACT_TOOLTIPS.items()
        if len(text) > 100 or "\n" in text
        or any(token in text for token in ("Use when:", "Example:", "Note:"))
    ]
    assert not verbose, verbose
    compositor = [item for item in audited if "compositor" in item or item in {
        "fbp.stack_row_action", "fbp.layer_set_row_action", "fbp.layer_set_batch",
        "fbp.remap_layer_set_source", "fbp.layer_set_preview",
        "fbp.output_pass_action", "fbp.validate_composite",
    }]
    assert all("Preview" in tooltips.EXACT_TOOLTIPS[item] for item in compositor)
    return {"audited": len(audited), "preview_descriptions": len(compositor)}


def test_preview_scope_policy(_module):
    feature_scope = importlib.import_module(f"{PACKAGE}.feature_scope")

    class PreviewModifier:
        type = "NODES"
        id_data = {"fbp_generic_mesh_modifiers_v1": '{"test":{"fbp_generic_mesh_effect":true}}'}

        class node_group:
            class interface:
                items_tree = (type('Socket', (), dict(item_type='SOCKET', in_out='INPUT',
                               name='FBP Generic Mesh Owner', identifier='owner'))(),)

        class properties:
            class inputs:
                owner = type('Value', (), dict(value='test'))()

    class PreviewObject:
        modifiers = (PreviewModifier(),)

    class PreviewScene:
        fbp_experimental_compositor = True
        fbp_preview_procreate_import = False
        fbp_preview_generic_mesh_effects = False
        fbp_compositor_layers = (object(), object())
        fbp_compositor_enabled = True
        fbp_layered_report_format = "PROCREATE"
        objects = (PreviewObject(),)

    usage = feature_scope.fbp_preview_feature_usage(PreviewScene())
    assert len(usage) == 3, usage
    assert all(item["used"] for item in usage), usage
    assert next(item for item in usage if item["id"] == "compositor_layers")["enabled"]
    diagnostics = feature_scope.fbp_preview_diagnostics_text(PreviewScene())
    assert "outside the Frame By Plane 9 LTS stability promise" in diagnostics
    assert "no file paths, project media or telemetry" in diagnostics

    project_health = importlib.import_module(f"{PACKAGE}.project_health")
    scene = bpy.context.scene
    previous = bool(getattr(scene, "fbp_preview_procreate_import", False))
    try:
        scene.fbp_preview_procreate_import = True
        health = project_health.scan_project_health(scene, repair=False)
    finally:
        scene.fbp_preview_procreate_import = previous
    preview_issues = [
        item for item in health.get("issues", ())
        if item.get("code") == "PREVIEW_FEATURE"
    ]
    assert preview_issues, health
    assert all("not an LTS error" in item.get("message", "") for item in preview_issues)
    return {
        "features": len(usage),
        "used_features": sum(item["used"] for item in usage),
        "doctor_preview_issues": len(preview_issues),
    }


def test_irreversible_action_contracts(_module):
    geometry_nodes = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    operator_import = importlib.import_module(f"{PACKAGE}.operator_import")
    operator_layers = importlib.import_module(f"{PACKAGE}.operator_layers")
    operator_render = importlib.import_module(f"{PACKAGE}.operator_render")

    preset_dir = WORKDIR / "irreversible-contracts"
    preset_dir.mkdir(parents=True, exist_ok=True)
    preset_path = preset_dir / "effect_presets.json"
    preset_payload = '{"PIXELATE": {"Audit": {"size": 4}}}\n'
    preset_path.write_text(preset_payload, encoding="utf-8")
    # The preset library lives in effect_operators (re-exported by
    # geometry_nodes); patch it where its callers look it up.
    effect_operators = importlib.import_module(f"{PACKAGE}.effect_operators")
    original_preset_path = effect_operators._fbp_user_preset_path
    effect_operators._fbp_user_preset_path = lambda: preset_path
    try:
        backup_ok, backup_path = geometry_nodes._fbp_backup_user_preset_library()
        assert backup_ok and backup_path is not None, (backup_ok, backup_path)
        assert backup_path.read_text(encoding="utf-8") == preset_payload

        assert geometry_nodes._fbp_save_user_presets(
            {"PIXELATE": {"Atomic": {"size": 8}}}
        )
        assert json.loads(preset_path.read_text(encoding="utf-8"))["PIXELATE"]["Atomic"]

        backup_path.write_text(
            json.dumps({"PIXELATE": {"Recovered": {"size": 6}}}),
            encoding="utf-8",
        )
        preset_path.write_text("{corrupted json", encoding="utf-8")
        geometry_nodes._FBP_USER_PRESET_CACHE["stamp"] = None
        recovered = geometry_nodes._fbp_load_user_presets()
        assert recovered["PIXELATE"]["Recovered"]["size"] == 6, recovered
        assert geometry_nodes._FBP_USER_PRESET_CACHE["status"] == "RECOVERED_BACKUP"
        prepared, recovered_backup, corrupt_copy, prepare_error = (
            geometry_nodes._fbp_prepare_user_preset_mutation()
        )
        assert prepared and not prepare_error, prepare_error
        assert recovered_backup is not None and corrupt_copy is not None
        assert corrupt_copy.read_text(encoding="utf-8") == "{corrupted json"
        assert json.loads(preset_path.read_text(encoding="utf-8"))["PIXELATE"]["Recovered"]

        # A read-only file can still be atomically replaced when its parent is
        # writable on Unix. Use a regular file as the parent instead, which is
        # a deterministic write failure on every supported operating system.
        invalid_parent = preset_dir / "not-a-directory"
        invalid_parent.write_text("FBP audit blocker", encoding="utf-8")
        effect_operators._fbp_user_preset_path = lambda: invalid_parent / "effect_presets.json"
        try:
            assert not geometry_nodes._fbp_save_user_presets(
                {"PIXELATE": {"Must Not Replace": {"size": 99}}}
            )
        finally:
            effect_operators._fbp_user_preset_path = lambda: preset_path

        preset_path.write_text("{still corrupted", encoding="utf-8")
        backup_path.write_text("{backup corrupted", encoding="utf-8")
        geometry_nodes._FBP_USER_PRESET_CACHE["stamp"] = None
        prepared, _backup, _recovery, prepare_error = (
            geometry_nodes._fbp_prepare_user_preset_mutation()
        )
        assert not prepared and "corrupt" in prepare_error.lower(), prepare_error
    finally:
        effect_operators._fbp_user_preset_path = original_preset_path

    assert "Blender Undo cannot restore" in geometry_nodes.FBP_OT_SaveEffectPreset.bl_description
    assert "Blender Undo cannot restore" in geometry_nodes.FBP_OT_DeleteEffectPreset.bl_description

    sources = (preset_dir / "old one.png", preset_dir / "old two.png")
    targets = (preset_dir / "shot_0001.png", preset_dir / "shot_0002.png")
    for source in sources:
        source.write_bytes(b"FBP audit fixture")
    manifest, error = operator_import.FBP_OT_RenameSequenceForBlender._write_rename_manifest(
        None,
        str(preset_dir),
        tuple(str(path) for path in sources),
        tuple(str(path) for path in targets),
    )
    assert manifest and not error, (manifest, error)
    payload = json.loads(Path(manifest).read_text(encoding="utf-8"))
    assert payload["schema"] == 2 and len(payload["files"]) == 2, payload
    assert len(payload["operation_id"]) == 32, payload
    assert payload["timezone"] == "UTC" and payload["status"] == "PLANNED", payload
    assert payload["files"][0] == {"source": "old one.png", "target": "shot_0001.png"}
    second_manifest, second_error = operator_import.FBP_OT_RenameSequenceForBlender._write_rename_manifest(
        None,
        str(preset_dir),
        tuple(str(path) for path in sources),
        tuple(str(path) for path in targets),
    )
    assert second_manifest and not second_error and second_manifest != manifest
    assert operator_import.FBP_OT_RenameSequenceForBlender._finalize_rename_manifest(
        manifest,
        "COMPLETED",
        detail="regression fixture",
    )
    finalized = json.loads(Path(manifest).read_text(encoding="utf-8"))
    assert finalized["status"] == "COMPLETED" and finalized["finalized_at"], finalized

    assert "INTERNAL" in operator_layers.FBP_OT_RepairLayerRelation.bl_options
    assert "UNDO" not in operator_layers.FBP_OT_RepairLayerRelation.bl_options
    assert "UNDO" not in operator_layers.FBP_OT_RepairAllLayerRelations.bl_options
    assert "UNDO" not in operator_import.FBP_OT_RemoveCorruptedGeneratedPlanes.bl_options
    assert "UNDO" not in operator_render.FBP_OT_SyncRenderOutput.bl_options
    sync_help = operator_render.FBP_OT_SyncRenderOutput.description(
        bpy.context,
        type("SyncProperties", (), {"from_native": True})(),
    )
    assert "no folders or files are created" in sync_help
    return {
        "preset_backup": backup_path.name,
        "preset_atomic_write": True,
        "preset_corrupt_recovery": True,
        "preset_corrupt_fail_closed": True,
        "preset_read_only_preserved": True,
        "preset_save_delete_undo_warning": True,
        "rename_manifest": Path(manifest).name,
        "rename_manifest_uuid": True,
        "rename_manifest_finalized": True,
        "filesystem_undo_advertised": False,
        "targeted_repair_internal": True,
    }


def test_generic_mesh_matrix(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    matrix = geo.fbp_generic_mesh_effect_matrix()
    assert matrix and all("reason" in item for item in matrix)
    assert any(item["supported"] for item in matrix)
    assert all(not item["supported"] for item in matrix if item["alpha_aware"])
    assert not geo.fbp_generic_mesh_effect_support('CAMERA_SCALE_LOCK')['supported']
    return {"total": len(matrix), "supported": sum(item["supported"] for item in matrix)}



def _fbp_test_mesh_object(name, vertices, edges, faces):
    mesh = bpy.data.meshes.new(name + " Mesh")
    mesh.from_pydata(vertices, edges, faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def test_generic_mesh_topology_profiles(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")

    bpy.ops.mesh.primitive_cube_add()
    closed = bpy.context.object
    closed.name = "FBP Topology Closed"

    bpy.ops.mesh.primitive_plane_add()
    open_surface = bpy.context.object
    open_surface.name = "FBP Topology Open"

    wire = _fbp_test_mesh_object(
        "FBP Topology Wire",
        [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)],
        [(0, 1), (1, 2)],
        [],
    )
    non_manifold = _fbp_test_mesh_object(
        "FBP Topology Non Manifold",
        [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, -1.0, 0.0),
            (0.0, 0.0, 1.0),
        ],
        [],
        [(0, 1, 2), (1, 0, 3), (0, 1, 4)],
    )

    profiles = {
        "closed": geo.fbp_generic_mesh_topology_profile(closed),
        "open": geo.fbp_generic_mesh_topology_profile(open_surface),
        "wire": geo.fbp_generic_mesh_topology_profile(wire),
        "non_manifold": geo.fbp_generic_mesh_topology_profile(non_manifold),
    }
    assert profiles["closed"]["classification"] == "CLOSED_MANIFOLD", profiles
    assert profiles["open"]["classification"] == "OPEN_SURFACE", profiles
    assert profiles["wire"]["classification"] == "WIRE", profiles
    assert profiles["non_manifold"]["classification"] == "NON_MANIFOLD", profiles
    assert all(profile.get("coordinate_scan_complete") for profile in profiles.values()), profiles
    assert all(profile.get("sampled_vertices") == profile.get("vertices") for profile in profiles.values()), profiles

    for obj in (closed, open_surface, wire, non_manifold):
        valid, _reason, profile = geo.fbp_generic_mesh_preflight(obj)
        assert valid, profile

    original = tuple(float(value) for value in wire.data.vertices[0].co)
    wire.data.vertices[0].co.x = float("nan")
    valid, reason, profile = geo.fbp_generic_mesh_preflight(wire)
    assert not valid and profile["classification"] == "NON_FINITE", (reason, profile)
    wire.data.vertices[0].co = original
    return {key: value["classification"] for key, value in profiles.items()}


def test_generic_mesh_supported_group_contracts(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    supported = [item["effect_id"] for item in geo.fbp_generic_mesh_effect_matrix() if item["supported"]]
    checked = []
    missing = []
    invalid = []
    for effect_id in supported:
        group = geo.fbp_load_mesh_wiggle_group() if effect_id == geo.FBP_EFFECT_MESH_WIGGLE else geo._fbp_load_effect_group(effect_id)
        if group is None:
            missing.append(effect_id)
            continue
        has_input, has_output = geo._fbp_node_group_geometry_contract(group)
        if not has_input or not has_output:
            invalid.append(effect_id)
        else:
            checked.append(effect_id)
    assert not invalid, {"invalid_geometry_contracts": invalid}
    if not checked:
        raise SkipTest(f"No bundled Generic Mesh group was available; missing: {missing}")
    return {"checked": len(checked), "missing": missing}


def test_generic_mesh_apply(_module):
    scene = bpy.context.scene
    enabled = scene.fbp_preview_generic_mesh_effects
    try:
        scene.fbp_preview_generic_mesh_effects = True
        return _test_generic_mesh_apply_enabled(_module)
    finally:
        scene.fbp_preview_generic_mesh_effects = enabled


def _test_generic_mesh_apply_enabled(_module):
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    metadata = geo.mesh_modifier_metadata
    supported = [item["effect_id"] for item in geo.fbp_generic_mesh_effect_matrix() if item["supported"]]
    assert supported, "No Generic Mesh backend is marked supported"
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=4, y_subdivisions=4)
    obj = bpy.context.object
    effect_id = supported[0]
    changed = geo.fbp_apply_geometry_effect_to_mesh_object(obj, effect_id, scene=bpy.context.scene)
    assert changed, f"Supported Generic Mesh effect {effect_id} failed application with Preview enabled"
    owned = [m for m in obj.modifiers if metadata(m).get("fbp_generic_mesh_effect", False)]
    assert len(owned) == 1 and metadata(owned[0]).get("fbp_effect_id") == effect_id
    assert metadata(owned[0]).get("fbp_input_topology") in {
        "CLOSED_MANIFOLD", "OPEN_SURFACE", "NON_MANIFOLD", "LOOSE_GEOMETRY", "WIRE", "POINTS", "EMPTY"
    }
    valid, reason = geo.fbp_validate_generic_mesh_object(obj)
    assert valid, reason

    # Updating an existing FBP modifier is transactional. A failed evaluated
    # result must restore its previous name, group and custom inputs.
    current = owned[0]
    current.name = "FBP Mesh Effect — Rollback Sentinel"
    input_id = geo._fbp_interface_socket_for_name(geo._fbp_interface_inputs(current.node_group), 'Mirror X')
    assert input_id
    geo._fbp_modifier_input_set(current, input_id, True)
    original_validator = geo.fbp_validate_generic_mesh_object
    geo.fbp_validate_generic_mesh_object = lambda *_args, **_kwargs: (False, "forced runner rollback")
    try:
        assert not geo.fbp_apply_geometry_effect_to_mesh_object(obj, effect_id, scene=bpy.context.scene)
    finally:
        geo.fbp_validate_generic_mesh_object = original_validator
    assert current.name == "FBP Mesh Effect — Rollback Sentinel"
    assert geo.fbp_modifier_input_get(current, input_id) is True

    node_group = current.node_group
    obj.modifiers.remove(current)
    artist = obj.modifiers.new(name="Artist Nodes — Must Survive", type="NODES")
    artist.node_group = node_group
    assert not metadata(artist)
    assert geo.fbp_apply_geometry_effect_to_mesh_object(obj, effect_id, scene=bpy.context.scene)
    owned = [m for m in obj.modifiers if metadata(m).get("fbp_generic_mesh_effect", False)]
    assert len(owned) == 1
    assert obj.modifiers.get(artist.name) == artist
    assert not metadata(artist)

    owned = [m for m in obj.modifiers if metadata(m).get("fbp_generic_mesh_effect", False)]
    assert len(owned) == 1
    duplicate = obj.modifiers.new(name="FBP Duplicate Owned Modifier", type="NODES")
    duplicate.node_group = owned[0].node_group
    geo.set_mesh_modifier_metadata(duplicate, metadata(owned[0]))
    assert geo.fbp_generic_mesh_duplicate_effects(obj).get(effect_id) == 2
    assert geo.fbp_repair_generic_mesh_duplicates(obj) == 1
    assert not geo.fbp_generic_mesh_duplicate_effects(obj)
    assert obj.modifiers.get(artist.name) == artist

    # Multi-object application is atomic: a failure on the second target must
    # restore the first object's FBP modifier and remove the second object's
    # newly-created modifier, while preserving artist modifiers on both.
    first_owned = next(m for m in obj.modifiers if metadata(m).get("fbp_generic_mesh_effect", False))
    first_owned.name = "FBP Atomic Rollback Sentinel"
    geo._fbp_modifier_input_set(first_owned, input_id, True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=3, y_subdivisions=3)
    failing_obj = bpy.context.object
    failing_obj.name = "FBP Atomic Failure Target"
    failing_artist = failing_obj.modifiers.new(name="Artist Modifier — Atomic", type="NODES")
    failing_artist.node_group = node_group

    original_validator = geo.fbp_validate_generic_mesh_object
    def atomic_validator(target, *_args, **_kwargs):
        if target == failing_obj:
            return False, "forced atomic batch failure"
        return original_validator(target, *_args, **_kwargs)
    geo.fbp_validate_generic_mesh_object = atomic_validator
    try:
        changed, failure = geo.fbp_apply_geometry_effect_to_mesh_objects(
            (obj, failing_obj), effect_id, scene=bpy.context.scene
        )
    finally:
        geo.fbp_validate_generic_mesh_object = original_validator
    assert changed == 0 and "rolled back" in failure, (changed, failure)
    restored_owned = [m for m in obj.modifiers if metadata(m).get("fbp_generic_mesh_effect", False)]
    assert len(restored_owned) == 1
    assert restored_owned[0].name == "FBP Atomic Rollback Sentinel"
    assert geo.fbp_modifier_input_get(restored_owned[0], input_id) is True
    assert not [m for m in failing_obj.modifiers if metadata(m).get("fbp_generic_mesh_effect", False)]
    assert failing_obj.modifiers.get(failing_artist.name) == failing_artist

    return {
        "effect": effect_id,
        "artist_modifier_preserved": True,
        "duplicate_repair": True,
        "atomic_batch_rollback": True,
    }


def test_compositor(_module):
    scene = bpy.context.scene
    sets = importlib.import_module(f"{PACKAGE}.compositor_sets")
    tree = sets._root_tree(scene)
    rgb = tree.nodes.new("CompositorNodeRGB")
    rgb_name = "Artist RGB — Must Survive"
    rgb.name = rgb_name
    mix = tree.nodes.new("ShaderNodeMix")
    mix_name = "Artist Mix — Must Survive"
    mix.name = mix_name
    mix.data_type = "RGBA"
    color_b = next(
        socket for socket in mix.inputs
        if socket.name == "B" and socket.type == "RGBA"
    )
    tree.links.new(rgb.outputs[0], color_b)
    rgb.outputs[0].default_value = (0.15, 0.25, 0.35, 1.0)
    mix.blend_type = "MULTIPLY"
    mix.inputs[0].default_value = 0.375
    mix["artist_note"] = "preserve"

    group_tree = bpy.data.node_groups.new("FBP Artist Group Tree", "CompositorNodeTree")
    group_rgb = group_tree.nodes.new("CompositorNodeRGB")
    group_rgb_name = "Artist Group RGB"
    group_rgb.name = group_rgb_name
    group_rgb.outputs[0].default_value = (0.8, 0.1, 0.2, 1.0)
    group_node = tree.nodes.new("CompositorNodeGroup")
    group_node_name = "Artist Group — Must Survive"
    group_node.name = group_node_name
    group_node.node_tree = group_tree

    # Nested group safety limits must propagate to the root completeness flag.
    # A partial deep-group snapshot is not sufficient to authorize Safe Repair.
    deep_trees = [
        bpy.data.node_groups.new(f"FBP Snapshot Depth {index}", "CompositorNodeTree")
        for index in range(5)
    ]
    for index in range(len(deep_trees) - 1):
        nested_node = deep_trees[index].nodes.new("CompositorNodeGroup")
        nested_node.node_tree = deep_trees[index + 1]
    deep_root_node = tree.nodes.new("CompositorNodeGroup")
    deep_root_node.name = "Artist Deep Group — Snapshot Limit Probe"
    deep_root_node.node_tree = deep_trees[0]
    deep_snapshot = sets.fbp_compositor_artist_graph_snapshot(scene)
    assert not deep_snapshot.get("complete", True), deep_snapshot
    assert any("depth-limit" in error for error in deep_snapshot.get("errors", ())), deep_snapshot
    tree.nodes.remove(deep_root_node)
    for deep_tree in reversed(deep_trees):
        if deep_tree.users == 0:
            bpy.data.node_groups.remove(deep_tree)

    graph_before = sets.fbp_compositor_artist_graph_snapshot(scene)
    assert graph_before.get("complete", False), graph_before
    assert graph_before["nodes"] and graph_before["links"]
    bounded = sets.fbp_compositor_artist_graph_snapshot(scene, max_nodes=1)
    assert not bounded.get("complete", True) and bounded.get("errors"), bounded
    original_label = rgb.label
    rgb.label = "Runner State Mutation"
    assert graph_before != sets.fbp_compositor_artist_graph_snapshot(scene)
    rgb.label = original_label
    assert graph_before == sets.fbp_compositor_artist_graph_snapshot(scene)

    original_color = tuple(rgb.outputs[0].default_value)
    rgb.outputs[0].default_value = (0.9, 0.9, 0.9, 1.0)
    assert graph_before != sets.fbp_compositor_artist_graph_snapshot(scene)
    rgb.outputs[0].default_value = original_color

    original_blend = mix.blend_type
    mix.blend_type = "ADD"
    assert graph_before != sets.fbp_compositor_artist_graph_snapshot(scene)
    mix.blend_type = original_blend

    original_group_color = tuple(group_rgb.outputs[0].default_value)
    group_rgb.outputs[0].default_value = (0.1, 0.8, 0.2, 1.0)
    assert graph_before != sets.fbp_compositor_artist_graph_snapshot(scene)
    group_rgb.outputs[0].default_value = original_group_color
    assert graph_before == sets.fbp_compositor_artist_graph_snapshot(scene)

    issues = sets.fbp_validate_composite(scene)
    current_rgb = tree.nodes.get(rgb_name)
    current_mix = tree.nodes.get(mix_name)
    assert current_rgb is not None and current_mix is not None
    assert current_rgb.as_pointer() == rgb.as_pointer()
    assert current_mix.as_pointer() == mix.as_pointer()
    assert graph_before == sets.fbp_compositor_artist_graph_snapshot(scene)

    # Exercise the same rollback primitive used by Safe Repair.
    backup_state = sets._fbp_safe_repair_backup(scene)
    unsafe_rgb = scene.compositing_node_group.nodes.get(rgb_name)
    unsafe_mix = scene.compositing_node_group.nodes.get(mix_name)
    unsafe_rgb.label = "Unsafe Mutation"
    unsafe_rgb.outputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
    unsafe_mix.blend_type = "SCREEN"
    group_rgb.outputs[0].default_value = (0.0, 1.0, 0.0, 1.0)
    assert sets._fbp_safe_repair_restore(scene, backup_state)
    restored_tree = scene.compositing_node_group
    # The failed root can be removed during rollback, invalidating every RNA
    # node wrapper it owned. Resolve the restored nodes with captured strings.
    restored_rgb = restored_tree.nodes.get(rgb_name)
    restored_mix = restored_tree.nodes.get(mix_name)
    assert restored_rgb is not None and restored_mix is not None
    assert restored_rgb.label == original_label
    assert tuple(restored_rgb.outputs[0].default_value) == original_color
    assert restored_mix.blend_type == original_blend
    assert restored_mix.get("artist_note") == "preserve"
    restored_group = restored_tree.nodes.get(group_node_name)
    assert restored_group is not None and restored_group.node_tree is not None
    restored_group_rgb = restored_group.node_tree.nodes.get(group_rgb_name)
    assert restored_group_rgb is not None
    assert tuple(restored_group_rgb.outputs[0].default_value) == original_group_color
    assert not bool(restored_group.node_tree.get("fbp_safe_repair_nested_backup", False))

    # Successful repair paths must discard the deep backup and every orphaned
    # nested copy instead of leaking hidden NodeTree datablocks.
    discard_state = sets._fbp_safe_repair_backup(scene)
    discard_names = [discard_state["backup"].name] + [tree.name for tree in discard_state.get("nested_backups", ())]
    sets._fbp_safe_repair_discard(discard_state)
    assert all(bpy.data.node_groups.get(name) is None for name in discard_names), discard_names

    duplicate = scene.copy()
    duplicate.name = "FBP Duplicate Scene"
    sets.fbp_ensure_scene_copy_independence(duplicate)
    assert duplicate.name in bpy.data.scenes
    return {
        "artist_nodes": len(graph_before["nodes"]),
        "artist_links": len(graph_before["links"]),
        "issues": len(issues or ()),
        "duplicate_scene": duplicate.name,
    }


def test_compositor_scene_copy_isolation(_module):
    """A copied scene must not render the source scene's shadow sources."""
    compositor = importlib.import_module(f"{PACKAGE}.compositor")
    sets = importlib.import_module(f"{PACKAGE}.compositor_sets")
    scene = bpy.context.scene
    rigs = [_effect_stack_fixture_rig(f"FBP Scene Copy {name}") for name in ("A", "B")]
    owned = [obj for rig in rigs for obj in (rig, *rig.children_recursive)]
    previous_preview = bool(scene.fbp_experimental_compositor)
    was_managed = bool(scene.fbp_compositor_enabled)
    layers_before = len(scene.fbp_compositor_layers)
    copy = None

    def foreign_roots(target):
        token = compositor._scene_id(target)
        return [
            (view_layer.name, layer_collection.collection.name)
            for view_layer in target.view_layers
            if view_layer.get(compositor.FBP_COMPOSITOR_LAYER_TAG)
            for layer_collection in compositor._walk_layer_collections(view_layer.layer_collection)
            if layer_collection.collection.get(compositor.FBP_COMPOSITOR_ROOT_TAG)
            and str(layer_collection.collection.get("fbp_compositor_scene_id", "")) != token
            and not layer_collection.exclude
        ]

    try:
        scene.fbp_experimental_compositor = True
        compositor.fbp_auto_compositor_layers(scene)
        compositor.fbp_sync_compositor(scene, context=bpy.context, activate_compositor=True)
        copy = scene.copy()
        assert sets.fbp_ensure_scene_copy_independence(copy)
        compositor.fbp_sync_compositor(copy, context=bpy.context)
        assert not foreign_roots(copy), foreign_roots(copy)
        assert not foreign_roots(scene), foreign_roots(scene)
        managed = sum(1 for layer in copy.view_layers if layer.get(compositor.FBP_COMPOSITOR_LAYER_TAG))
    finally:
        if copy is not None:
            compositor.fbp_restore_compositor(copy, remove_generated=True)
            bpy.data.scenes.remove(copy)
        if not was_managed:
            compositor.fbp_restore_compositor(scene, remove_generated=True)
        while len(scene.fbp_compositor_layers) > layers_before:
            scene.fbp_compositor_layers.remove(len(scene.fbp_compositor_layers) - 1)
        scene.fbp_experimental_compositor = previous_preview
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"managed_layers": managed}


def test_compositor_refresh_contract(_module):
    """Structural edits wait for Refresh unless Live Update is enabled."""
    scene = bpy.context.scene
    compositor = importlib.import_module(f"{PACKAGE}.compositor")
    assert scene.fbp_compositor_live_update is False, "Live Update must default to off"
    was_managed = bool(scene.fbp_compositor_enabled)
    previous_preview = bool(scene.fbp_experimental_compositor)
    scene.fbp_experimental_compositor = True
    layer = compositor.fbp_add_compositor_layer(scene, "FBP Refresh Contract")
    layer.layer_name = "FBP Refresh Contract"
    layer.collection = scene.collection
    compositor.fbp_sync_compositor(scene, context=bpy.context, activate_compositor=True)
    syncs = []
    original = compositor._fbp_sync_compositor_impl

    def counting_sync(*args, **kwargs):
        syncs.append(1)
        return original(*args, **kwargs)

    compositor._fbp_sync_compositor_impl = counting_sync
    try:
        compositor.fbp_sync_compositor(scene, context=bpy.context)
        assert not compositor.fbp_compositor_needs_refresh(scene)
        effect = layer.effects.add()
        effect.effect_type = 'GLOW'
        _flush_fbp_safe_tasks()
        assert compositor.fbp_compositor_needs_refresh(scene), "structural edits must mark Refresh"
        assert len(syncs) == 1, "Live Update off must not rebuild after an edit"

        scene.fbp_compositor_live_update = True
        _flush_fbp_safe_tasks()
        assert len(syncs) == 2 and not compositor.fbp_compositor_needs_refresh(scene), (
            "enabling Live Update must apply the pending change"
        )
        effect.effect_type = 'BLUR'
        _flush_fbp_safe_tasks()
        assert len(syncs) == 3, "Live Update must rebuild after a structural edit"
    finally:
        compositor._fbp_sync_compositor_impl = original
        scene.fbp_compositor_live_update = False
        index = next(
            (i for i, item in enumerate(scene.fbp_compositor_layers) if item.name == "FBP Refresh Contract"),
            -1,
        )
        if index >= 0:
            scene.fbp_compositor_layers.remove(index)
        if was_managed and len(scene.fbp_compositor_layers):
            compositor.fbp_sync_compositor(scene, context=bpy.context)
        else:
            compositor.fbp_restore_compositor(scene)
        scene.fbp_experimental_compositor = previous_preview
    return {"rebuilds": len(syncs)}


def test_compositor_off_restores_render_setup(_module):
    """Building, opting out and turning the compositor off never change F12."""
    scene = bpy.context.scene
    compositor = importlib.import_module(f"{PACKAGE}.compositor")
    sets = importlib.import_module(f"{PACKAGE}.compositor_sets")
    rigs = [_effect_stack_fixture_rig(f"FBP Off Contract {name}") for name in ("A", "B")]
    owned = [obj for rig in rigs for obj in (rig, *rig.children_recursive)]
    previous = {
        "preview": bool(scene.fbp_experimental_compositor),
        "render": bool(scene.fbp_compositor_render_enabled),
        "tree": scene.compositing_node_group,
        "use_compositing": bool(scene.render.use_compositing),
        "film_transparent": bool(scene.render.film_transparent),
    }
    assert not scene.fbp_compositor_enabled, "fixture expects an unmanaged scene"
    native = {layer.name: bool(layer.use) for layer in scene.view_layers}
    layers_before = len(scene.fbp_compositor_layers)

    def managed_layers():
        return [layer for layer in scene.view_layers if layer.get(compositor.FBP_COMPOSITOR_LAYER_TAG)]

    def native_use():
        return {
            layer.name: bool(layer.use) for layer in scene.view_layers
            if not layer.get(compositor.FBP_COMPOSITOR_LAYER_TAG)
        }

    try:
        scene.fbp_experimental_compositor = True
        scene.fbp_compositor_render_enabled = False
        compositor.fbp_auto_compositor_layers(scene)
        compositor.fbp_sync_compositor(scene, context=bpy.context, activate_compositor=True)
        assert managed_layers(), "sync must create managed View Layers"
        assert not any(layer.use for layer in managed_layers()), "managed layers render only after the opt-in"
        assert native_use() == native, "building the compositor must keep native View Layers"
        assert not scene.render.use_compositing

        scene.fbp_compositor_render_enabled = True
        assert all(layer.use for layer in managed_layers())
        assert scene.render.use_compositing
        tree = scene.compositing_node_group
        artist = tree.nodes.new("CompositorNodeRGB")
        artist.name = "FBP Off Contract Artist Node"

        assert bpy.ops.fbp.compositor_toggle() == {'FINISHED'}
        assert not scene.fbp_experimental_compositor and not scene.fbp_compositor_enabled
        assert scene.compositing_node_group == previous["tree"]
        assert bool(scene.render.use_compositing) == previous["use_compositing"]
        assert bool(scene.render.film_transparent) == previous["film_transparent"]
        assert not managed_layers(), "Compositor Off must remove generated View Layers"
        assert native_use() == native
        kept = bpy.data.node_groups.get(tree.name)
        assert kept is not None and kept.use_fake_user, "Compositor Off keeps the FBP graph"

        assert bpy.ops.fbp.compositor_toggle() == {'FINISHED'}
        assert scene.fbp_compositor_enabled and scene.compositing_node_group == kept
        assert kept.nodes.get("FBP Off Contract Artist Node") is not None
        assert not kept.use_fake_user
        assert all(layer.use for layer in managed_layers())

        # Up to 7.2 file load assigned an empty FBP root to every scene.
        compositor.fbp_restore_compositor(scene, remove_generated=True)
        empty = bpy.data.node_groups.new("FBP Off Contract Empty Root", "CompositorNodeTree")
        empty["fbp_role"] = "compositor_root"
        scene.compositing_node_group = empty
        sets.fbp_compositor_sets_load_post(None)
        assert scene.compositing_node_group is None, "load must drop the empty generated root"
        assert bpy.data.node_groups.get("FBP Off Contract Empty Root") is None
        sets.fbp_compositor_sets_load_post(None)
        assert scene.compositing_node_group is None, "load must not create a compositor"
    finally:
        if scene.fbp_compositor_enabled:
            compositor.fbp_restore_compositor(scene, remove_generated=True)
        for tree in tuple(bpy.data.node_groups):
            if tree.use_fake_user and tree.get(compositor.FBP_COMPOSITOR_TREE_TAG):
                bpy.data.node_groups.remove(tree)
        scene.compositing_node_group = previous["tree"]
        scene.render.use_compositing = previous["use_compositing"]
        scene.render.film_transparent = previous["film_transparent"]
        scene.fbp_compositor_render_enabled = previous["render"]
        scene.fbp_experimental_compositor = previous["preview"]
        if compositor.FBP_COMPOSITOR_RESUME_KEY in scene:
            del scene[compositor.FBP_COMPOSITOR_RESUME_KEY]
        while len(scene.fbp_compositor_layers) > layers_before:
            scene.fbp_compositor_layers.remove(len(scene.fbp_compositor_layers) - 1)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"native_layers": len(native)}


def test_frame_stack_samples_earlier_frames(_module):
    """Every Frame Stack slice shows its own earlier frame of the playback."""
    builder = importlib.import_module(f"{PACKAGE}.builder")
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    frame_stack = importlib.import_module(f"{PACKAGE}.frame_stack")
    scene = bpy.context.scene
    red, green, blue, yellow = (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0)

    def write_sequence(folder_name, first_number):
        folder = WORKDIR / folder_name
        folder.mkdir(parents=True, exist_ok=True)
        names = []
        for offset, color in enumerate((red, green, blue, yellow)):
            name = f"stack_{first_number + offset:04d}.png"
            names.append(name)
            path = folder / name
            if not path.is_file():
                image = bpy.data.images.new(name, 16, 9, alpha=True)
                image.generated_color = (*color, 1.0)
                image.filepath_raw = str(path)
                image.file_format = "PNG"
                image.save()
                bpy.data.images.remove(image)
        return folder, names

    previous = (scene.fbp_pre_duration, scene.fbp_pre_loop_mode, scene.frame_current)
    owned = []

    def stack_modifier(rig):
        return next(
            modifier for modifier in geometry._fbp_plane(rig).modifiers
            if modifier.name.startswith("FBP • Frame Stack")
        )

    def set_input(rig, name, value):
        modifier = stack_modifier(rig)
        identifier = geometry._fbp_interface_input_identifier(modifier.node_group, name)
        geometry._fbp_modifier_input_set(modifier, identifier, value)
        # The Modifiers panel edit reaches the runtime through the depsgraph.
        geometry._fbp_plane(rig).update_tag()
        bpy.context.view_layer.update()
        _flush_fbp_safe_tasks()

    def build(name, folder, names, duration, loop_mode):
        scene.fbp_pre_duration = duration
        scene.fbp_pre_loop_mode = loop_mode
        # New layers start at the current frame.
        scene.frame_set(scene.frame_start)
        rig = builder.build_fbp_rig(bpy.context, name, str(folder), names, (0.0, 0.0, 0.0))
        owned.extend((rig, *rig.children_recursive))
        _flush_fbp_safe_tasks()
        assert geometry.fbp_add_effect(
            rig, "FRAME_STACK", select_object_mask_helper=False, inherit_active_group=False,
        )
        rig.fbp_frame_stack_slices = 4
        rig.fbp_frame_stack_step = 1
        rig.fbp_frame_stack_spacing = -0.1
        _flush_fbp_safe_tasks()
        return rig

    def slices(rig, frame=None):
        if frame is not None:
            scene.frame_set(frame)
        _flush_fbp_safe_tasks()
        plane = geometry._fbp_plane(rig)
        material = frame_stack.fbp_frame_stack_material(rig)
        texture = frame_stack._material_node(material, "fbp_frame_stack_atlas_node")
        atlas = texture.image
        width, height = atlas.size
        pixels = list(atlas.pixels)
        evaluated = plane.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = evaluated.to_mesh()
        try:
            cells = mesh.attributes.get("fbp_frame_stack_cell")
            alphas = mesh.attributes.get("fbp_frame_stack_alpha")
            found = {}
            if cells is None:
                return found
            # Solid view in Texture mode draws the atlas through UVMap, so the
            # slice UVs point into the slice's own cell; the plane UV is kept.
            atlas_uv = mesh.attributes.get("UVMap")
            plane_uv = mesh.attributes.get("fbp_frame_stack_uv")
            assert atlas_uv is not None and plane_uv is not None
            for loop in mesh.loops:
                u0, v0, du, dv = cells.data[loop.vertex_index].color
                if du <= 0.0:
                    continue
                u, v = atlas_uv.data[loop.index].vector
                pu, pv = plane_uv.data[loop.index].vector
                assert abs(u - (u0 + pu * du)) < 1e-4 and abs(v - (v0 + pv * dv)) < 1e-4, (u, v, pu, pv, u0, v0, du, dv)
            for vertex, cell, alpha in zip(mesh.vertices, cells.data, alphas.data):
                if alpha.value <= 0.5:
                    continue
                u0, v0, du, dv = cell.color
                x = int((u0 + 0.5 * du) * width)
                y = int((v0 + 0.5 * dv) * height)
                offset = (y * width + x) * 4
                found[round(vertex.co.z, 3)] = tuple(round(value) for value in pixels[offset:offset + 3])
            return found
        finally:
            evaluated.to_mesh_clear()

    def hidden_inputs(rig):
        group = stack_modifier(rig).node_group
        return {
            item.name for item in group.interface.items_tree
            if getattr(item, "in_out", "") == "INPUT" and bool(getattr(item, "hide_in_modifier", False))
        }

    start = scene.frame_start
    try:
        folder, names = write_sequence("frame_stack_sequence", 1)
        rig = build("FBP Frame Stack Test", folder, names, 1, "NONE")
        # Frame 4 (yellow) is the plane; slices behind show frames 3, 2 and 1.
        assert slices(rig, start + 3) == {-0.1: blue, -0.2: green, -0.3: red}, slices(rig, start + 3)
        # Slices are copies of the plane, not a remeshed grid.
        evaluated = geometry._fbp_plane(rig).evaluated_get(bpy.context.evaluated_depsgraph_get())
        assert len(evaluated.data.vertices) <= 4 * 8, len(evaluated.data.vertices)
        # The Modifiers panel shows the artist's inputs only.
        hidden = hidden_inputs(rig)
        assert {"Stack Position", "Use Atlas", "Atlas Columns", "Table Rows", "Stack Material"} <= hidden, hidden
        assert not hidden & {"Slices", "Frame Step", "Fixed Start", "Start Frame", "Detail", "Spacing"}, hidden
        # One Shot: nothing played before the first frame, so those slices stay empty.
        assert slices(rig, start + 1) == {-0.1: red}, slices(rig, start + 1)

        # Edited on the modifier itself, Fixed Start and Start Frame apply at once.
        set_input(rig, "Show Plane", False)
        set_input(rig, "Fixed Start", True)
        set_input(rig, "Start Frame", start + 1)
        assert slices(rig) == {0.0: green, -0.1: red}, slices(rig)
        set_input(rig, "Start Frame", start + 3)
        set_input(rig, "Frame Step", 2)
        assert slices(rig) == {0.0: yellow, -0.1: green}, slices(rig)
        assert geometry.fbp_remove_effect(rig, "FRAME_STACK")

        # A looping sequence numbered from 0100, two frames per drawing: slices
        # step through drawings and wrap around the cycle when it restarts.
        folder, names = write_sequence("frame_stack_sequence_0100", 100)
        looped = build("FBP Frame Stack Loop", folder, names, 2, "REPEAT")
        assert slices(looped, start + 6) == {-0.1: blue, -0.2: green, -0.3: red}, slices(looped, start + 6)
        assert slices(looped, start + 8) == {-0.1: yellow, -0.2: blue, -0.3: green}, slices(looped, start + 8)
        # Fixed Start reads a timeline frame: frame 5 shows the third drawing.
        looped.fbp_frame_stack_fixed_start = True
        looped.fbp_frame_stack_start_frame = start + 4
        looped.fbp_frame_stack_show_plane = False
        _flush_fbp_safe_tasks()
        assert slices(looped, start) == {0.0: blue, -0.1: green, -0.2: red, -0.3: yellow}, slices(looped, start)

        # Ping-Pong runs 1 2 3 4 3 2: after the turn the stack looks back the
        # way the plane came.
        pingpong = build("FBP Frame Stack Ping-Pong", folder, names, 1, "PINGPONG")
        assert slices(pingpong, start + 4) == {-0.1: yellow, -0.2: blue, -0.3: green}, slices(pingpong, start + 4)
        # Each layer keeps its own group (it holds the timing table) and atlas.
        groups = [stack_modifier(layer).node_group for layer in (looped, pingpong)]
        assert len(groups) == 2 and groups[0] is not groups[1], groups
    finally:
        scene.fbp_pre_duration, scene.fbp_pre_loop_mode = previous[0], previous[1]
        scene.frame_set(previous[2])
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"slices": 4, "sequences": 3}


def test_playback_light_and_native_sample_timing(_module):
    """Image-effect samples follow the sequence natively; Light Playback pauses and restores."""
    builder = importlib.import_module(f"{PACKAGE}.builder")
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    scene = bpy.context.scene
    folder = WORKDIR / "playback_light_sequence"
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for index in range(6):
        name = f"pl_{index + 1:04d}.png"
        names.append(name)
        path = folder / name
        if not path.is_file():
            image = bpy.data.images.new(name, 16, 9, alpha=True)
            image.generated_color = (index / 6.0, 0.5, 1.0 - index / 6.0, 1.0)
            image.filepath_raw = str(path)
            image.file_format = "PNG"
            image.save()
            bpy.data.images.remove(image)
    previous = (scene.fbp_pre_duration, scene.frame_current, scene.fbp_playback_light_mode)
    owned = []
    try:
        scene.fbp_pre_duration = 2
        scene.frame_set(scene.frame_start)
        rig = builder.build_fbp_rig(bpy.context, "FBP Playback Light", str(folder), names, (0.0, 0.0, 0.0))
        owned.extend((rig, *rig.children_recursive))
        _flush_fbp_safe_tasks()
        assert geometry.fbp_add_effect(rig, "GAUSSIAN_BLUR", select_object_mask_helper=False, inherit_active_group=False)
        assert geometry.fbp_add_effect(rig, "CRYSTAL", select_object_mask_helper=False, inherit_active_group=False)
        plane = geometry._fbp_plane(rig)
        material = plane.data.materials[0]
        source = geometry._fbp_shader_image_node(material)
        samples = [
            (group, node)
            for group in (n.node_tree for n in material.node_tree.nodes if n.type == "GROUP" and n.node_tree)
            for node in group.nodes
            if node.get("fbp_matrix_source_image_node", False)
        ]
        assert samples, "Gaussian Blur has no private image samples"
        scene.frame_set(scene.frame_start + 1)
        calls = {"count": 0}
        original_copy = geometry._fbp_copy_shader_image_user

        def counting_copy(source_node, target_node):
            changed = original_copy(source_node, target_node)
            calls["count"] += int(bool(changed))
            return changed

        geometry._fbp_copy_shader_image_user = counting_copy
        try:
            for frame in range(scene.frame_start, scene.frame_start + 14):
                scene.frame_set(frame)
                expected = source.image_user.frame_offset
                for group, node in samples:
                    assert node.image_user.frame_offset == expected, (frame, node.name, node.image_user.frame_offset, expected)
        finally:
            geometry._fbp_copy_shader_image_user = original_copy
        # Timing is native animation now; Python no longer rewrites samples.
        assert calls["count"] == 0, calls

        # Between validations a frame change resolves no sample node at all.
        resolves = {"count": 0}
        original_resolve = geometry._fbp_matrix_source_image_nodes

        def counting_resolve(group):
            resolves["count"] += 1
            return original_resolve(group)

        geometry._fbp_matrix_source_image_nodes = counting_resolve
        try:
            for frame in range(scene.frame_start, scene.frame_start + 8):
                scene.frame_set(frame)
        finally:
            geometry._fbp_matrix_source_image_nodes = original_resolve
        assert resolves["count"] <= 2, resolves
        # A timing edit still reaches the samples on the very next frame.
        source_curve = geometry._fbp_frame_offset_curve(source)
        assert source_curve is not None
        source_curve.keyframe_points.insert(scene.frame_start + 40, 3.0)
        scene.frame_set(scene.frame_start + 2)
        for group, node in samples:
            sample_curve = geometry.fbp_find_action_fcurve(group, node.image_user.path_from_id("frame_offset"))
            assert sample_curve is not None and len(sample_curve.keyframe_points) == len(source_curve.keyframe_points), (
                node.name, len(sample_curve.keyframe_points) if sample_curve else None, len(source_curve.keyframe_points),
            )
        assert all(geometry.fbp_find_action_fcurve(group, node.image_user.path_from_id("frame_offset")) is not None
                   for group, node in samples)

        crystal = geometry.fbp_find_effect_modifier(rig, "CRYSTAL")
        assert crystal is not None and crystal.show_viewport
        scene.fbp_playback_light_mode = "ALL"
        assert geometry.fbp_suspend_heavy_effects_for_playback(scene) >= 1
        assert not crystal.show_viewport and crystal.show_render
        assert geometry.fbp_effect_visible_state(rig, "CRYSTAL"), "paused effect must still read as switched on"
        assert geometry.fbp_restore_playback_suspended_effects() >= 1
        assert crystal.show_viewport and geometry.FBP_PLAYBACK_SUSPENDED_KEY not in plane
        # A user who hides the effect while playing keeps it hidden afterwards.
        geometry.fbp_suspend_heavy_effects_for_playback(scene)
        geometry.fbp_set_effect_visible(rig, "CRYSTAL", False)
        geometry.fbp_restore_playback_suspended_effects()
        assert not crystal.show_viewport
        geometry.fbp_set_effect_visible(rig, "CRYSTAL", True)
        scene.fbp_playback_light_mode = "OFF"
        assert geometry.fbp_suspend_heavy_effects_for_playback(scene) == 0 and crystal.show_viewport
    finally:
        scene.fbp_pre_duration, scene.fbp_playback_light_mode = previous[0], previous[2]
        scene.frame_set(previous[1])
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"samples": len(samples)}


def test_knit_crochet_stitches(_module):
    """Knit & Crochet instances one stitch per grid cell, skipping transparency."""
    builder = importlib.import_module(f"{PACKAGE}.builder")
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    path = WORKDIR / "knit_crochet_half_alpha.png"
    if not path.is_file():
        width, height = 32, 18
        image = bpy.data.images.new(path.name, width, height, alpha=True)
        pixels = []
        for _y in range(height):
            for x in range(width):
                # Left half opaque red, right half fully transparent.
                pixels.extend((1.0, 0.0, 0.0, 1.0) if x < width // 2 else (0.0, 0.0, 0.0, 0.0))
        image.pixels = pixels
        image.filepath_raw = str(path)
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
    rig = builder.build_fbp_rig(bpy.context, "FBP Knit Test", str(path.parent), [path.name], (0.0, 0.0, 0.0))
    owned = [rig, *rig.children_recursive]
    _flush_fbp_safe_tasks()

    def stitches():
        plane = geometry._fbp_plane(rig)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        return sum(
            1 for instance in depsgraph.object_instances
            if instance.is_instance and instance.parent and instance.parent.original == plane
        )

    try:
        assert geometry.fbp_add_effect(
            rig, "KNIT_CROCHET", select_object_mask_helper=False, inherit_active_group=False,
        )
        rig.fbp_yarn_columns = 20
        _flush_fbp_safe_tasks()
        knit = stitches()
        # Only the opaque half carries stitches: about 10 of 20 columns.
        assert knit > 0, knit
        rig.fbp_yarn_alpha_threshold = 0.0
        _flush_fbp_safe_tasks()
        full = stitches()
        assert 1.6 * knit <= full <= 2.4 * knit, (knit, full)
        rig.fbp_yarn_alpha_threshold = 0.5
        rig.fbp_yarn_stitch_type = 'CROCHET'
        _flush_fbp_safe_tasks()
        crochet = stitches()
        # Crochet rows are taller than knit rows, so there are fewer of them.
        assert 0 < crochet < knit, (knit, crochet)
        material = bpy.data.materials.get(f"FBP Knit & Crochet • {geometry._fbp_plane(rig).name}")
        assert material is not None and material.get("fbp_yarn_material_version") == 1
        assert geometry.fbp_remove_effect(rig, "KNIT_CROCHET")
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"knit": knit, "crochet": crochet}


def test_effect_audit_fixes_contract(_module):
    """Effect fixes from the 8.0 audit: live controls, clamped Grain, fast builds."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    builtin = importlib.import_module(f"{PACKAGE}.builtin_effects")
    registry = importlib.import_module(f"{PACKAGE}.effects_registry")
    rig = _effect_stack_fixture_rig("FBP Effect Audit Fixes")
    owned = [rig, *rig.children_recursive]
    results = {}
    try:
        for effect_id in ("HALFTONE", "SLICE_SHIFT", "GRAIN", "OIL_PAINT", "EDGE_DISTANCE_MASK"):
            assert geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False, inherit_active_group=False), effect_id
        _flush_fbp_safe_tasks()

        def group_for(effect_id):
            nodes = geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)
            assert nodes and nodes[0].node_tree is not None, effect_id
            return nodes[0].node_tree

        # Color Mode and Use Source Color must reach the Halftone graph.
        halftone = group_for("HALFTONE")
        assert halftone.nodes["Halftone Source Color Mode"].inputs[0].is_linked
        assert halftone.nodes["Halftone BW Dark Mode"].inputs[0].is_linked
        assert halftone.nodes["Halftone Source or Custom Ink"].inputs[0].is_linked
        # Neighbouring Slice Shift bands move in opposite directions.
        assert group_for("SLICE_SHIFT").nodes.get("Slice Band Parity") is not None
        grain = group_for("GRAIN").nodes.get("Add Grain")
        assert grain is not None and grain.clamp_result
        # Large print effects instance shared helpers instead of 500-node graphs.
        for effect_id, limit in (("OIL_PAINT", 260), ("EDGE_DISTANCE_MASK", 200)):
            group = group_for(effect_id)
            helpers = {node.node_tree.name for node in group.nodes if node.type == "GROUP" and node.node_tree}
            assert helpers and len(group.nodes) <= limit, (effect_id, len(group.nodes), helpers)
            results[effect_id] = len(group.nodes)

        # A saved group from an older contract is swapped in place on load.
        definition = registry.FBP_EFFECT_REGISTRY["HALFTONE"]
        halftone["fbp_effect_contract_version"] = 1
        assert not builtin._builtin_group_is_complete(halftone, definition)
        assert builtin.fbp_upgrade_stale_effect_groups(registry.FBP_EFFECT_REGISTRY, SOURCE / "assets") >= 1
        upgraded = group_for("HALFTONE")
        assert builtin._builtin_group_is_complete(upgraded, definition)
        assert upgraded.name == definition["canonical_name"], upgraded.name

        density = bpy.types.Object.bl_rna.properties["fbp_felt_render_density"]
        assert density.soft_max <= 400000, density.soft_max
        for effect_id in ("HALFTONE", "SLICE_SHIFT", "GRAIN", "OIL_PAINT", "EDGE_DISTANCE_MASK"):
            assert geo.fbp_remove_effect(rig, effect_id), effect_id
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return results


def test_effect_audit_followup_contract(_module):
    """Crosshatch, Extrude Array, Paper Shards and Fiber Tufts audit fixes."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    core = importlib.import_module(f"{PACKAGE}.core")
    registry = importlib.import_module(f"{PACKAGE}.effects_registry")
    rig = _effect_stack_fixture_rig("FBP Effect Audit Followup")
    owned = [rig, *rig.children_recursive]
    results = {}
    try:
        for effect_id in ("CROSSHATCH", "PAPER_SHARDS", "FIBER_TUFTS", "THICKNESS"):
            assert geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False, inherit_active_group=False), effect_id
        _flush_fbp_safe_tasks()
        plane = geo._fbp_plane(rig, repair=False)

        crosshatch = geo._fbp_find_shader_effect_nodes_for_rig(rig, "CROSSHATCH")[0].node_tree
        # Diagonal hatches use the same spacing as straight ones, with soft edges.
        assert crosshatch.nodes.get("Crosshatch Diagonal A Spacing") is not None
        assert crosshatch.nodes["Crosshatch 1 Soft Edge"].inputs[1].is_linked

        def modifier_group(effect_id):
            name = registry.FBP_EFFECT_REGISTRY[effect_id]["modifier_name"]
            modifier = plane.modifiers.get(name)
            assert modifier is not None and modifier.node_group is not None, effect_id
            return modifier.node_group

        # Scattered chips and fibers follow the exact alpha, not whole faces.
        shards = modifier_group("PAPER_SHARDS")
        assert shards.nodes.get("Shards Drop Transparent Points") is not None
        assert shards.nodes.get("Shard Source Any Corner Opaque") is not None
        assert modifier_group("FIBER_TUFTS").nodes.get("Fiber Drop Transparent Points") is not None
        # Luminance Lift raises chips from the plane instead of sinking dark ones.
        assert shards.nodes["Shard Image Lift Above Plane"].outputs[0].is_linked
        # Files saved with the old scatter are upgraded on load.
        # The layer owns a private copy; it is replaced by a private fresh copy
        # that keeps its name, owner tags and layer image.
        builtin = importlib.import_module(f"{PACKAGE}.builtin_effects")
        assert shards.get("fbp_private_effect_group")
        private_name = shards.name
        image_before = [
            node.inputs["Image"].default_value for node in shards.nodes
            if node.bl_idname == "GeometryNodeImageTexture" and node.get("fbp_alpha_image_node")
        ]
        assert image_before and all(image is not None for image in image_before)
        shards["fbp_effect_contract_version"] = 1
        assert builtin.fbp_upgrade_stale_effect_groups(registry.FBP_EFFECT_REGISTRY, SOURCE / "assets") >= 1
        upgraded = modifier_group("PAPER_SHARDS")
        assert int(upgraded.get("fbp_effect_contract_version", 0)) == 2
        assert upgraded.name == private_name and upgraded.get("fbp_private_effect_group"), upgraded.name
        assert upgraded.get("fbp_effect_owner") == plane.name
        image_after = [
            node.inputs["Image"].default_value for node in upgraded.nodes
            if node.bl_idname == "GeometryNodeImageTexture" and node.get("fbp_alpha_image_node")
        ]
        assert image_after == image_before, (image_before, image_after)

        # Each Extrude Array copy is one more transparent surface for Cycles.
        rig.fbp_thickness_mode = "VOLUME"
        _flush_fbp_safe_tasks()
        volume_count = core._fbp_cycles_transparent_surface_count(bpy.context.scene, rigs=[rig])
        rig.fbp_thickness_mode = "ARRAY"
        rig.fbp_thickness_array_count = 40
        _flush_fbp_safe_tasks()
        array_count = core._fbp_cycles_transparent_surface_count(bpy.context.scene, rigs=[rig])
        assert array_count == volume_count + 39, (volume_count, array_count)
        recommended, _surfaces = core._fbp_cycles_recommended_transparent_bounces(bpy.context.scene, rigs=[rig])
        assert recommended > 40, recommended
        results = {"volume_surfaces": volume_count, "array_surfaces": array_count}
        for effect_id in ("CROSSHATCH", "PAPER_SHARDS", "FIBER_TUFTS", "THICKNESS"):
            assert geo.fbp_remove_effect(rig, effect_id), effect_id
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return results


def test_blur_spiral_and_frame_stack_fallback(_module):
    """Blurs sample a per-pixel turned spiral; Frame Stack reads without OIIO."""
    import numpy as np
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    builtin = importlib.import_module(f"{PACKAGE}.builtin_effects")
    registry = importlib.import_module(f"{PACKAGE}.effects_registry")
    frame_stack = importlib.import_module(f"{PACKAGE}.frame_stack")
    owned = []
    results = {}
    try:
        rig = _effect_stack_fixture_rig("FBP Blur Spiral")
        owned.extend((rig, *rig.children_recursive))
        for effect_id, taps in (("GAUSSIAN_BLUR", 25), ("DIRECTIONAL_BLUR", 25), ("DEPTH_BLUR", 16)):
            assert geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False, inherit_active_group=False), effect_id
            _flush_fbp_safe_tasks()
            tree = geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)[0].node_tree
            definition = registry.FBP_EFFECT_REGISTRY[effect_id]
            assert int(tree.get("fbp_effect_contract_version", 0)) >= 3, (effect_id, tree.name)
            assert builtin._builtin_group_is_complete(tree, definition), effect_id
            noise = [node for node in tree.nodes if node.bl_idname == "ShaderNodeTexWhiteNoise"]
            assert len(noise) == 1 and noise[0].inputs["Vector"].is_linked, (effect_id, len(noise))
            images = [node for node in tree.nodes if node.type == "TEX_IMAGE"]
            assert len(images) == taps, (effect_id, len(images))
            if effect_id != "DEPTH_BLUR":
                # Every tap stays gated by Samples, so unused taps can be muted.
                assert int(tree.get("fbp_sample_tap_count", 0) or 0) == taps, (effect_id, tree.get("fbp_sample_tap_count"))
            # A group saved before the spiral is swapped on load.
            tree["fbp_effect_contract_version"] = 2
            assert not builtin._builtin_group_is_complete(tree, definition)
            assert builtin.fbp_upgrade_stale_effect_groups(registry.FBP_EFFECT_REGISTRY, SOURCE / "assets") >= 1
            upgraded = geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)[0].node_tree
            assert int(upgraded.get("fbp_effect_contract_version", 0)) >= 3, effect_id
            results[effect_id] = len(images)
            assert geo.fbp_remove_effect(rig, effect_id), effect_id

        # Frame Stack without OpenImageIO: Blender's loader on the main thread.
        folder = WORKDIR / "fbp_frame_stack_fallback"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "drawing.png"
        image = bpy.data.images.new("FBP Stack Fallback", 8, 4, alpha=True)
        try:
            pixels = []
            for y in range(4):
                for x in range(8):
                    # Left half opaque red, right half transparent; top rows green.
                    if x >= 4:
                        pixels.extend((0.0, 0.0, 0.0, 0.0))
                    elif y >= 2:
                        pixels.extend((0.0, 1.0, 0.0, 1.0))
                    else:
                        pixels.extend((1.0, 0.0, 0.0, 1.0))
            image.pixels[:] = pixels
            image.filepath_raw = str(path)
            image.file_format = "PNG"
            image.save()
        finally:
            bpy.data.images.remove(image)
        previous = frame_stack._OIIO[0]
        frame_stack._OIIO[0] = False
        try:
            frame_stack._SIZES.clear()
            frame_stack._RAW.clear()
            assert frame_stack._source_size(str(path)) == (8, 4, False)
            full = frame_stack._decode(str(path), 1, 8, 4, False)
            assert full.dtype == np.uint8 and full.shape == (4, 8, 4)
            # Bottom-up like the atlas: row 0 is the bottom (red) row.
            assert tuple(full[0, 0]) == (255, 0, 0, 255), tuple(full[0, 0])
            assert tuple(full[3, 0]) == (0, 255, 0, 255), tuple(full[3, 0])
            assert int(full[0, 7, 3]) == 0
            # Half size: transparent pixels never darken the box filter.
            half = frame_stack._decode(str(path), 2, 4, 2, False)
            assert tuple(half[0, 0]) == (255, 0, 0, 255), tuple(half[0, 0])
            assert tuple(half[1, 1]) == (0, 255, 0, 255), tuple(half[1, 1])
            assert int(half[0, 3, 3]) == 0
            # Larger cell than the drawing: the drawing sits at the cell's top-left.
            padded = frame_stack._decode(str(path), 2, 6, 3, False)
            assert tuple(padded[2, 0]) == (0, 255, 0, 255) and int(padded[0, 0, 3]) == 0, padded[:, 0].tolist()
            # Deferred requests finish on the main-thread timer, not on workers.
            key = frame_stack._thumb_key(str(path), 1)
            frame_stack._THUMBS.pop(key, None)
            assert frame_stack._request(str(path), 1, 8, 4, False, False) is None
            assert isinstance(frame_stack._PENDING.get(key), frame_stack._MainThreadJob)
            frame_stack._poll()
            assert key not in frame_stack._PENDING
            assert frame_stack._cached_thumb(key) is not None
            readers = [image for image in bpy.data.images if image.filepath and Path(bpy.path.abspath(image.filepath)) == path]
            assert all(image.users == 0 and not image.has_data for image in readers), [(i.name, i.users, i.has_data) for i in readers]
            results["fallback"] = "ok"
        finally:
            frame_stack._OIIO[0] = previous
            frame_stack._SIZES.clear()
            frame_stack._RAW.clear()
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return results


def test_effect_review_fixes_contract(_module):
    """Effect review: own Seed/Stepped inputs, clean removal, Emission material."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    registry = importlib.import_module(f"{PACKAGE}.effects_registry")
    owned = []
    results = {}

    def fixture(name):
        rig = _effect_stack_fixture_rig(name)
        owned.extend((rig, *rig.children_recursive))
        return rig

    def input_names(modifier):
        return [
            item.name for item in modifier.node_group.interface.items_tree
            if getattr(item, "item_type", "") == "SOCKET" and getattr(item, "in_out", "") == "INPUT"
        ]

    try:
        # The Animate section must not reuse the name of an effect's own input:
        # a repeated name made Seed (or Wind's Stepped) unreachable.
        checked = {
            "FELT_FUZZ": ("fbp_felt_seed", "Seed", 7),
            "FIBER_TUFTS": ("fbp_fiber_seed", "Seed", 7),
            "PAPER_SHARDS": ("fbp_shards_seed", "Seed", 7),
            "KNIT_CROCHET": ("fbp_yarn_seed", "Seed", 7),
            "TEXT_MATRIX": ("fbp_text_matrix_seed", "Seed", 7),
            "WIND_BENDER": ("fbp_wind_stepped", "Stepped", 3),
        }
        rig = fixture("FBP Effect Review Inputs")
        for effect_id, (prop_name, socket_name, value) in checked.items():
            assert geo.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
            _flush_fbp_safe_tasks()
            modifier = geo.fbp_find_effect_modifier(rig, effect_id)
            names = input_names(modifier)
            repeated = sorted({name for name in names if names.count(name) > 1})
            assert not repeated, (effect_id, repeated)
            setattr(rig, prop_name, value)
            _flush_fbp_safe_tasks()
            identifier = geo._fbp_interface_input_identifier(modifier.node_group, socket_name)
            assert identifier, (effect_id, socket_name)
            assert geo._fbp_modifier_input_get(modifier, identifier) == value, effect_id
            assert geo.fbp_remove_effect(rig, effect_id), effect_id
        results["inputs"] = len(checked)

        # Removing an image effect also removes the Modifiers-panel readers it
        # added to the material.
        rig = fixture("FBP Effect Review Removal")
        assert geo.fbp_add_effect(rig, "INVERT", select_object_mask_helper=False, inherit_active_group=False)
        _flush_fbp_safe_tasks()
        assert geo.fbp_remove_effect(rig, "INVERT")
        _flush_fbp_safe_tasks()
        leftovers = [
            node.name for material in geo._fbp_plane_materials(rig)
            for node in material.node_tree.nodes if node.get("fbp_shell_attribute")
        ]
        assert not leftovers, leftovers

        # Emission on a layer that already emits keeps its material; a real
        # switch keeps the material name instead of adding ".001" each time.
        rig = fixture("FBP Effect Review Emission")
        assert rig.fbp_use_emission
        material = geo._fbp_plane_materials(rig)[0]
        name = material.name
        for _index in range(2):
            assert geo.fbp_add_effect(rig, "EMISSION", select_object_mask_helper=False, inherit_active_group=False)
            assert geo.fbp_remove_effect(rig, "EMISSION")
        assert geo._fbp_plane_materials(rig)[0] == material
        rig.fbp_use_emission = False
        _flush_fbp_safe_tasks()
        assert geo.fbp_add_effect(rig, "EMISSION", select_object_mask_helper=False, inherit_active_group=False)
        assert geo.fbp_remove_effect(rig, "EMISSION")
        assert geo._fbp_plane_materials(rig)[0].name == name, geo._fbp_plane_materials(rig)[0].name
        results["emission_material"] = name
        assert registry.fbp_effect_definition("EMISSION")
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return results


def test_composite_materials_skip_static_frames(_module):
    """Scrubbing a plain mixed stack leaves composites alone; timing stays native.

    Also pins the socket pairing used by the composite copy: Math nodes repeat
    the "Value" input name and must still copy operand by operand.
    """
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    builder = importlib.import_module(f"{PACKAGE}.builder")
    scene = bpy.context.scene
    folder = WORKDIR / "fbp_composite_sequence"
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for index, color in enumerate(((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0))):
        name = f"comp_{index + 1:04d}.png"
        names.append(name)
        path = folder / name
        if not path.is_file():
            image = bpy.data.images.new(name, 16, 9, alpha=True)
            image.generated_color = (*color, 1.0)
            image.filepath_raw = str(path)
            image.file_format = "PNG"
            image.save()
            bpy.data.images.remove(image)
    previous_frame = scene.frame_current
    scene.frame_set(scene.frame_start)
    rig = builder.build_fbp_rig(bpy.context, "FBP Composite Skip", str(folder), names, (0.0, 0.0, 0.0))
    owned = [rig, *rig.children_recursive]
    refresh = geometry._fbp_refresh_geometry_source_materials
    calls = []
    try:
        _flush_fbp_safe_tasks()
        for effect_id in ("GAUSSIAN_BLUR", "SCULPT_WAVES"):
            assert geometry.fbp_add_effect(
                rig, effect_id, select_object_mask_helper=False, inherit_active_group=False,
            ), effect_id
        _flush_fbp_safe_tasks()
        base = geometry._fbp_plane_materials(rig)[0]
        owner = geometry._fbp_effect_stack_owner_id(rig, ensure=False)
        composites = [
            material for material in bpy.data.materials
            if material.get("fbp_effect_composite_owner_id", "") == owner
        ]
        assert composites, "a mixed stack must build composite materials"
        assert not geometry._fbp_layer_material_frame_dependent(rig)

        def offsets(material):
            return {
                node.name: int(node.image_user.frame_offset)
                for node in material.node_tree.nodes
                if node.type == "TEX_IMAGE" and node.image is not None and node.image.source == "SEQUENCE"
            }

        def counting(target_rig):
            calls.append(target_rig)
            return refresh(target_rig)

        geometry._fbp_refresh_geometry_source_materials = counting
        for frame in (scene.frame_start + 2, scene.frame_start + 5, scene.frame_start + 1):
            scene.frame_set(frame)
            source = offsets(base)
            for material in composites:
                for name, value in offsets(material).items():
                    if name in source:
                        assert value == source[name], (material.name, frame, value, source[name])
        assert not calls, "plain stacks must not rescan composites on every frame"
        assert geometry._FBP_COMPOSITE_MATERIAL_INDEX, "composite lookups must be indexed"

        tree = bpy.data.node_groups.new("FBP Socket Pairing", "ShaderNodeTree")
        try:
            source_math = tree.nodes.new("ShaderNodeMath")
            target_math = tree.nodes.new("ShaderNodeMath")
            source_math.inputs[0].default_value = 0.25
            source_math.inputs[1].default_value = 0.75
            for target, source_socket in geometry._fbp_paired_sockets(source_math.inputs, target_math.inputs):
                geometry._fbp_copy_socket_default(source_socket, target)
            assert abs(target_math.inputs[0].default_value - 0.25) < 1e-6
            assert abs(target_math.inputs[1].default_value - 0.75) < 1e-6
        finally:
            bpy.data.node_groups.remove(tree)
    finally:
        geometry._fbp_refresh_geometry_source_materials = refresh
        scene.frame_set(previous_frame)
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"composites": len(composites)}


def test_ui_draw_pass_contract(_module):
    """Per-row preference reads are shared inside one list draw, never outside.

    ``fbp_template_list`` memoizes icon flags, column order and visible columns
    for the rows of one ``template_list``. Outside a pass every helper must read
    the live preferences, so a preference edit shows on the next redraw.
    """
    prefs_mod = importlib.import_module(f"{PACKAGE}.interface_preferences")
    calls = []

    def counting(key):
        calls.append(key)
        return len(calls)

    assert not prefs_mod.fbp_uilist_pass_active()
    assert prefs_mod.fbp_uilist_pass_memo(("k",), lambda: counting("k")) == 1
    assert prefs_mod.fbp_uilist_pass_memo(("k",), lambda: counting("k")) == 2
    prefs_mod.fbp_uilist_pass_begin()
    try:
        assert prefs_mod.fbp_uilist_pass_active()
        first = prefs_mod.fbp_uilist_pass_memo(("k",), lambda: counting("k"))
        assert prefs_mod.fbp_uilist_pass_memo(("k",), lambda: counting("k")) == first
        prefs_mod.fbp_uilist_pass_begin()
        prefs_mod.fbp_uilist_pass_end()
        # A nested pass keeps the outer memo alive.
        assert prefs_mod.fbp_uilist_pass_memo(("k",), lambda: counting("k")) == first
        for profile in ("LAYER_PLANES", "LAYER_GP"):
            assert prefs_mod.fbp_uilist_icon_flags(bpy.context, profile) == (
                prefs_mod._fbp_uilist_icon_flags_uncached(bpy.context, profile)
            )
            assert prefs_mod.fbp_uilist_icon_order(bpy.context, profile) == (
                prefs_mod._fbp_uilist_icon_order_uncached(bpy.context, profile)
            )
            assert prefs_mod.fbp_uilist_visible_columns(bpy.context, profile) == (
                prefs_mod._fbp_uilist_visible_columns_uncached(bpy.context, profile)
            )
    finally:
        prefs_mod.fbp_uilist_pass_end()
    assert not prefs_mod.fbp_uilist_pass_active()
    assert prefs_mod.fbp_uilist_pass_memo(("k",), lambda: counting("k")) == len(calls)

    # Solo badge count follows the rows exactly.
    solo = importlib.import_module(f"{PACKAGE}.solo_overlay")
    rigs = [_effect_stack_fixture_rig(f"FBP Draw Pass {index}") for index in range(3)]
    try:
        scene = bpy.context.scene
        layers = list(scene.fbp_layers)
        expected = sum(1 for item in layers if bool(item.solo))
        assert solo.solo_layer_count(scene) == expected
        if layers:
            layers[0].solo = True
            try:
                assert solo.solo_layer_count(scene) == sum(1 for item in scene.fbp_layers if bool(item.solo))
            finally:
                layers[0].solo = False
        # The handle overlay scene list is the live object list.
        controls = importlib.import_module(f"{PACKAGE}.effect_controls")
        assert controls._context_scene_objects(bpy.context) == tuple(scene.objects)
    finally:
        for rig in rigs:
            for obj in [*rig.children_recursive, rig]:
                try:
                    bpy.data.objects.remove(obj, do_unlink=True)
                except (ReferenceError, RuntimeError):
                    pass


def test_frame_path_lookup_contract(_module):
    """Per-frame and per-update shortcuts give the same answers as the long way.

    ``ObjectNameLookup`` replaces many linear ``get`` scans with one pass, the
    frame handler skips stacks with nothing that moves per frame, and the frame
    handlers skip rebuilding a deferred task that is already queued.
    """
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    index_mod = importlib.import_module(f"{PACKAGE}.fbp_index")
    layers_mod = importlib.import_module(f"{PACKAGE}.layers")
    safe_tasks = importlib.import_module(f"{PACKAGE}.safe_tasks")
    scene = bpy.context.scene
    static_rig = _effect_stack_fixture_rig("FBP Frame Path Static")
    moving_rig = _effect_stack_fixture_rig("FBP Frame Path Moving")
    loose = bpy.data.objects.new("FBP Frame Path Loose", None)
    try:
        assert geo.fbp_add_effect(
            static_rig, "GAUSSIAN_BLUR",
            select_object_mask_helper=False, inherit_active_group=False,
        )
        evolve_shader = next(
            effect_id for effect_id, _prop in geo.FBP_EVOLVE_EFFECT_PROPERTIES
            if str(geo.fbp_effect_definition(effect_id).get("kind", "")).upper() == "SHADER"
        )
        assert geo.fbp_add_effect(
            moving_rig, evolve_shader,
            select_object_mask_helper=False, inherit_active_group=False,
        )
        bpy.context.view_layer.update()

        lookup = index_mod.ObjectNameLookup(scene)
        names = [obj.name for obj in bpy.data.objects] + ["FBP Frame Path Missing"]
        for name in names:
            assert lookup.data_get(name) == bpy.data.objects.get(name), name
            assert lookup.scene_get(name) == scene.objects.get(name), name
        for obj in bpy.data.objects:
            assert lookup.in_scene(obj) == layers_mod.object_in_scene(obj, scene), obj.name
        assert not lookup.in_scene(loose)
        for item in scene.fbp_layers:
            assert lookup.layer_item_obj(item) == item.obj, item.obj_name
        resolved = index_mod._resolve_cached_names(scene, (static_rig.name, moving_rig.name))
        assert resolved == (static_rig, moving_rig)
        assert index_mod._resolve_cached_names(scene, (static_rig.name, "FBP Frame Path Missing")) == ()
        # The second call answers from the cached names (one-pass resolve).
        assert tuple(geo._fbp_scene_effect_runtime_rigs(scene)) == tuple(
            geo._fbp_scene_effect_runtime_rigs(scene)
        )
        assert static_rig in geo._fbp_scene_effect_runtime_rigs(scene)

        geo._fbp_invalidate_effect_runtime_profile()
        assert geo._fbp_effect_runtime_profile(static_rig).get("frame_idle") is True
        assert geo._fbp_effect_runtime_profile(moving_rig).get("frame_idle") is False
        # A keyed setting moves per frame, so the stack is no longer idle.
        static_rig.keyframe_insert("fbp_gaussian_blur_radius_x", frame=1)
        assert geo._fbp_effect_runtime_profile(static_rig).get("frame_idle") is False

        task_name = "tests.frame_path_payload"
        safe_tasks.cancel_scheduled_prefixes(task_name)
        assert not safe_tasks.scheduled_payload_pending(task_name)
        if safe_tasks.schedule_once(task_name, lambda: None, first_interval=30.0):
            assert safe_tasks.scheduled_payload_pending(task_name) == safe_tasks.scheduled_task_pending(task_name)
        safe_tasks.cancel_scheduled_prefixes(task_name)
        assert not safe_tasks.scheduled_payload_pending(task_name)
    finally:
        geo._fbp_invalidate_effect_runtime_profile()
        try:
            bpy.data.objects.remove(loose, do_unlink=True)
        except (ReferenceError, RuntimeError):
            pass
        for rig in (static_rig, moving_rig):
            for obj in [*rig.children_recursive, rig]:
                try:
                    bpy.data.objects.remove(obj, do_unlink=True)
                except (ReferenceError, RuntimeError):
                    pass


def test_playback_buttons_contract(_module):
    """Show Buttons switches hide transport buttons in Blender's own header."""
    import importlib as _importlib
    from types import SimpleNamespace

    buttons = importlib.import_module(f"{PACKAGE}.playback_buttons")
    properties = importlib.import_module(f"{PACKAGE}.properties")
    rna = properties.FBP_AddonPreferences.bl_rna.properties
    names = [prop for prop, _idname in buttons.FBP_PLAYBACK_BUTTON_PREFS]
    assert [rna[name].default for name in names] == [True, False, False]
    assert rna["playback_show_play_reverse"].default is True
    # Direct-source registration has no enabled extension entry in Preferences.
    prefs = SimpleNamespace(playback_show_play_reverse=True, **{name: False for name in names})
    original_get_prefs = buttons.fbp_get_addon_preferences
    buttons.fbp_get_addon_preferences = lambda _context=None: prefs
    for module_name in ("space_time", "space_dopesheet", "space_graph", "space_nla", "space_sequencer"):
        module = _importlib.import_module(f"bl_ui.{module_name}")
        assert getattr(module.playback_controls, "_fbp_original", None) is not None, module_name
    panel = next(
        getattr(bpy.types, name) for name in ("TIME_PT_playback_options", "TIME_PT_jump")
        if getattr(bpy.types, name, None) is not None
    )
    assert buttons.fbp_draw_playback_button_options in getattr(panel.draw, "_draw_funcs", ()), panel

    class Recorder:
        def __init__(self, calls):
            self.calls = calls
        def __getattr__(self, _name):
            return lambda *args, **kwargs: None
        def __setattr__(self, name, value):
            object.__setattr__(self, name, value)
        def row(self, **_kwargs):
            return Recorder(self.calls)
        column = row
        def operator(self, identifier, **kwargs):
            self.calls.append((identifier, kwargs.get("icon", "")))
            return SimpleNamespace()

    scene = bpy.context.scene
    context = SimpleNamespace(
        space_data=SimpleNamespace(type="DOPESHEET_EDITOR", mode="TIMELINE", view_type="SEQUENCER"),
        scene=scene,
        sequencer_scene=scene,
        screen=SimpleNamespace(is_animation_playing=False),
        workspace=bpy.context.workspace,
        preferences=bpy.context.preferences,
    )
    space_time = _importlib.import_module("bl_ui.space_time")
    try:
        for name in names:
            setattr(prefs, name, False)
        prefs.playback_show_play_reverse = True
        calls = []
        space_time.playback_controls(Recorder(calls), context)
        idnames = {idname for idname, _icon in calls}
        assert not idnames & {"screen.frame_jump", "screen.keyframe_jump", "screen.time_jump"}, calls
        assert ("screen.animation_play", "PLAY") in calls and ("screen.animation_play", "PLAY_REVERSE") in calls, calls

        for name in names:
            setattr(prefs, name, True)
        prefs.playback_show_play_reverse = False
        calls = []
        space_time.playback_controls(Recorder(calls), context)
        idnames = {idname for idname, _icon in calls}
        assert {"screen.frame_jump", "screen.keyframe_jump", "screen.time_jump"} <= idnames, calls
        assert ("screen.animation_play", "PLAY_REVERSE") not in calls, calls
        picks = [call for call in calls if call[0] == "fbp.set_range_to_current_frame"]
        assert picks == [("fbp.set_range_to_current_frame", "PASTEDOWN")] * 2, calls
    finally:
        buttons.fbp_get_addon_preferences = original_get_prefs

    saved = (scene.frame_current, scene.frame_start, scene.frame_end, scene.use_preview_range,
             scene.frame_preview_start, scene.frame_preview_end)
    try:
        scene.use_preview_range = False
        scene.frame_start, scene.frame_end = 1, 100
        scene.frame_set(40)
        assert bpy.ops.fbp.set_range_to_current_frame(end=False) == {"FINISHED"}
        assert (scene.frame_start, scene.frame_end) == (40, 100)
        scene.frame_set(60)
        assert bpy.ops.fbp.set_range_to_current_frame(end=True) == {"FINISHED"}
        assert (scene.frame_start, scene.frame_end) == (40, 60)
        scene.frame_set(20)
        assert bpy.ops.fbp.set_range_to_current_frame(end=True) == {"FINISHED"}
        assert (scene.frame_start, scene.frame_end) == (20, 20)
        scene.use_preview_range = True
        scene.frame_preview_start, scene.frame_preview_end = 1, 50
        scene.frame_set(30)
        assert bpy.ops.fbp.set_range_to_current_frame(end=False) == {"FINISHED"}
        assert (scene.frame_preview_start, scene.frame_preview_end) == (30, 50)
        assert (scene.frame_start, scene.frame_end) == (20, 20)
    finally:
        scene.frame_start, scene.frame_end = saved[1], saved[2]
        scene.use_preview_range = saved[3]
        scene.frame_preview_start, scene.frame_preview_end = saved[4], saved[5]
        scene.frame_set(saved[0])


def test_playback_cache_contract(_module):
    """The Playback popover's cache check counts the frames a sequence shows.

    Every distinct sequence frame in the playback range needs its decoded
    pixels in Blender's Memory Cache; when they do not fit, playback slows down
    from the frame where the cache is full. Raise Image Cache sets the limit to
    fit, capped by the computer's memory.
    """
    cache = importlib.import_module(f"{PACKAGE}.playback_cache")
    builder = importlib.import_module(f"{PACKAGE}.builder")
    scene = bpy.context.scene
    folder = WORKDIR / "fbp_playback_cache_sequence_1024"
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for index in range(1, 5):
        path = folder / f"cache_{index:04d}.png"
        names.append(path.name)
        if path.is_file():
            continue
        image = bpy.data.images.new("FBP Cache Fixture", width=1024, height=512, alpha=True)
        try:
            image.generated_color = (0.1 * index, 0.3, 0.6, 1.0)
            image.filepath_raw = str(path)
            image.file_format = "PNG"
            image.save()
        finally:
            bpy.data.images.remove(image)
    preferences = bpy.context.preferences.system
    original_limit = int(preferences.memory_cache_limit)
    original_range = (scene.frame_start, scene.frame_end, scene.use_preview_range)
    rig = builder.build_fbp_rig(
        bpy.context, "FBP Playback Cache", str(folder), names,
        (0.0, 0.0, 0.0), target_collection=scene.collection,
    )
    try:
        scene.use_preview_range = False
        scene.frame_start, scene.frame_end = 1, 40
        bpy.context.view_layer.update()
        plan = cache.fbp_playback_frame_plan(scene)
        sequence_images = [
            image for image in bpy.data.images
            if image.source == "SEQUENCE" and image.name in plan
        ]
        assert sequence_images, plan
        frames = plan[sequence_images[0].name]
        # Four files: the range shows each of them, and nothing else.
        assert 1 <= len(frames) <= len(names), frames
        # Before the viewport decodes a frame Blender reports no size; the
        # estimate then reads it from the PNG header.
        assert cache._png_header_size(sequence_images[0])[:2] == (1024, 512)

        estimate = cache.fbp_playback_cache_estimate(scene, use_cache=False)
        assert estimate["images"] >= 1 and estimate["frames"] >= len(frames)
        assert estimate["needed_mb"] >= 1

        preferences.memory_cache_limit = 0
        assert cache.fbp_playback_cache_estimate(scene, use_cache=False)["fits"]
        preferences.memory_cache_limit = 1
        small = cache.fbp_playback_cache_estimate(scene, use_cache=False)
        assert small["needed_mb"] > 1, small
        assert not small["fits"]
        assert small["target_mb"] > 1

        class Recorder:
            def __init__(self, calls):
                self.calls = calls
                self.alert = False
            def row(self, **_kwargs):
                return Recorder(self.calls)
            column = row
            def separator(self, **_kwargs):
                pass
            def label(self, **kwargs):
                self.calls.append(("label", kwargs.get("text", ""), self.alert))
            def operator(self, identifier, **kwargs):
                self.calls.append(("operator", identifier, kwargs.get("text", "")))

        calls = []
        cache.fbp_draw_playback_cache(Recorder(calls), bpy.context)
        operators = [call[1] for call in calls if call[0] == "operator"]
        assert operators == ["fbp.playback_cache_raise", "fbp.playback_preload"], calls
        assert any(call[0] == "label" and call[2] for call in calls), calls
        assert bpy.ops.fbp.playback_cache_raise() == {"FINISHED"}
        assert int(preferences.memory_cache_limit) == small["target_mb"]
        assert cache.fbp_playback_cache_estimate(scene, use_cache=False)["fits"]
        ram = cache.fbp_physical_memory_mb()
        assert ram == 0 or ram >= 256
    finally:
        preferences.memory_cache_limit = original_limit
        scene.frame_start, scene.frame_end, scene.use_preview_range = original_range
        for obj in [*rig.children_recursive, rig]:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass


def test_blur_samples_skip_disabled_taps(_module):
    """Blurs fetch only the taps Samples enables, with an identical image.

    Taps above Samples already weigh zero; their Image Texture nodes are muted
    so the GPU stops reading them. Animated or keyed Samples keeps every tap.
    """
    _skip_unless_cycles_render()
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    shells = importlib.import_module(f"{PACKAGE}.effect_shells")
    dirty = importlib.import_module(f"{PACKAGE}.fbp_dirty")
    builder = importlib.import_module(f"{PACKAGE}.builder")
    path = WORKDIR / "fbp_blur_taps_fixture.png"
    if not path.is_file():
        image = bpy.data.images.new("FBP Blur Taps Fixture", 32, 24, alpha=True)
        try:
            pixels = []
            for y in range(24):
                for x in range(32):
                    on = (x // 3 + y // 3) % 2
                    pixels.extend((0.9 if on else 0.1, 0.2, 0.1 if on else 0.8, 1.0))
            image.pixels[:] = pixels
            image.filepath_raw = str(path)
            image.file_format = "PNG"
            image.save()
        finally:
            bpy.data.images.remove(image)
    rig = builder.build_fbp_rig(
        bpy.context, "FBP Blur Taps", str(path.parent), [path.name],
        (0.0, 0.0, 0.0), target_collection=bpy.context.scene.collection,
    )
    owned = [rig, *rig.children_recursive]
    results = {}

    def taps(effect_id):
        tree = geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)[0].node_tree
        images = [node for node in tree.nodes if node.type == "TEX_IMAGE" and "fbp_sample_tap_threshold" in node]
        return tree, images

    with _cycles_center_renderer("FBP Blur Taps Camera", owned) as render_center:
        for effect_id, prefix, radius_props, total in (
            ("GAUSSIAN_BLUR", "fbp_gaussian_blur", ("radius_x", "radius_y"), 25),
            ("TRIANGLE_BLUR", "fbp_triangle_blur", ("radius",), 21),
        ):
            assert geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False, inherit_active_group=False)
            for prop in radius_props:
                setattr(rig, f"{prefix}_{prop}", 2.0)
            for samples in (5, 17, 25):
                setattr(rig, f"{prefix}_samples", samples)
                dirty.flush_dirty()
                tree, images = taps(effect_id)
                assert len(images) == total, (effect_id, len(images))
                muted = sum(1 for node in images if node.mute)
                assert muted == max(0, total - samples), (effect_id, samples, muted)
                fast = render_center()
                for node in images:
                    node.mute = False
                full = render_center()
                assert all(abs(a - b) < 1e-6 for a, b in zip(fast, full)), (effect_id, samples, fast, full)
                tree.pop("fbp_sample_tap_state", None)
                geo._fbp_sync_sample_tap_mutes(rig, effect_id, geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)[0])
                results[f"{effect_id}:{samples}"] = muted
            setattr(rig, f"{prefix}_samples", 5)
            dirty.flush_dirty()
            geo.fbp_remove_effect(rig, effect_id)

        # Triangle Samples keyed in the Modifiers panel: every tap stays live.
        assert geo.fbp_add_effect(rig, "TRIANGLE_BLUR", select_object_mask_helper=False, inherit_active_group=False)
        rig.fbp_triangle_blur_samples = 5
        dirty.flush_dirty()
        _tree, images = taps("TRIANGLE_BLUR")
        assert any(node.mute for node in images)
        node = geo._fbp_find_shader_effect_nodes_for_rig(rig, "TRIANGLE_BLUR")[0]
        attribute = node.inputs["Samples"].links[0].from_node
        plane = geo._fbp_plane(rig)
        plane.keyframe_insert(attribute.attribute_name, frame=1)
        shells.fbp_shell_sync_values(rig)
        assert not any(node.mute for node in images), "keyed Samples must keep every tap"
        results["triangle_keyed_muted"] = 0
        # The saved sync snapshot reads back colours as IDPropertyArray; an
        # unchanged snapshot must compare equal so it is not rewritten on
        # every geometry update of the plane.
        snapshot_group = bpy.data.node_groups.new("FBP Snapshot Probe", "GeometryNodeTree")
        try:
            snapshot = {"color": (1.0, 0.5, 0.25, 1.0), "amount": 0.3, "mode": 2, "image": "\x00ID:Probe"}
            snapshot_group["probe"] = snapshot
            assert shells._same_snapshot(snapshot, dict(snapshot_group["probe"]))
            assert not shells._same_snapshot({**snapshot, "amount": 0.4}, dict(snapshot_group["probe"]))
        finally:
            bpy.data.node_groups.remove(snapshot_group)
        geo.fbp_remove_effect(rig, "TRIANGLE_BLUR")

        # Riso Print: the third ink, the halftone dots and the grain are
        # skipped while their input is zero.
        assert geo.fbp_add_effect(rig, "RISO_PRINT", select_object_mask_helper=False, inherit_active_group=False)
        for use_ink_3, halftone, grain, expected in (
            (False, 0.6, 0.35, 4), (True, 0.6, 0.35, 0), (False, 0.0, 0.0, 10),
        ):
            rig.fbp_riso_use_ink_3 = use_ink_3
            rig.fbp_riso_halftone = halftone
            rig.fbp_riso_grain = grain
            dirty.flush_dirty()
            shells.fbp_shell_sync_values(rig)
            node = geo._fbp_find_shader_effect_nodes_for_rig(rig, "RISO_PRINT")[0]
            muted = [item for item in node.node_tree.nodes if item.mute]
            assert len(muted) == expected, (use_ink_3, halftone, grain, [item.name for item in muted])
            fast = render_center()
            for item in muted:
                item.mute = False
            full = render_center()
            assert all(abs(a - b) < 1e-6 for a, b in zip(fast, full)), (use_ink_3, halftone, grain, fast, full)
            node.node_tree.pop("fbp_gated_node_state", None)
            geo._fbp_sync_runtime_mutes(rig, "RISO_PRINT", node)
            results[f"riso:{int(use_ink_3)},{halftone},{grain}"] = len(muted)
    return results


def test_rig_styles_and_perfect_shape(_module):
    """Digital and Legacy rigs share their shape; Perfect Shape survives scaling."""
    layer_cage = importlib.import_module(f"{PACKAGE}.layer_cage")
    rig = _effect_stack_fixture_rig("FBP Rig Styles")
    owned = [rig, *rig.children_recursive]

    def wire_extent():
        bpy.context.view_layer.update()
        points = [rig.matrix_world @ vertex.co for vertex in rig.data.vertices]
        assert points, "Legacy wire is empty"
        spans = [max(p[axis] for p in points) - min(p[axis] for p in points) for axis in range(3)]
        spans.sort(reverse=True)
        return spans[0], spans[1]

    try:
        rig.fbp_rig_style = 'DIGITAL'
        assert not rig.fbp_rig_visible and len(rig.data.vertices) == 0
        rig.fbp_rig_style = 'LEGACY'
        assert rig.fbp_rig_visible and len(rig.data.vertices) == 4
        rig.fbp_rig_shape = 'CIRCLE'
        rig.fbp_rig_shape_fit_mode = 'PERFECT'
        a, b = wire_extent()
        assert abs(a - b) < 1.0e-4, (a, b)
        # Stretching the layer keeps the Perfect circle round.
        rig.scale = (2.5, 1.0, 1.0)
        a, b = wire_extent()
        assert abs(a - b) < 1.0e-4, ("perfect circle stretched", a, b)
        # Expand grows well past the plane and shrinks inside it.
        rig.fbp_rig_shape_expand = 40.0
        big, _ = wire_extent()
        rig.fbp_rig_shape_expand = -18.0
        small, _ = wire_extent()
        assert big > small * 10.0, (big, small)
        rig.fbp_rig_shape_expand = 1.0
        rig.fbp_rig_shape = 'TRIANGLE'
        assert len(rig.data.vertices) == 3
        # Digital boxes follow the shape with handles on the outline.
        rig.fbp_rig_style = 'DIGITAL'
        assert len(rig.data.vertices) == 0
        for shape, points in (('CIRCLE', 64), ('TRIANGLE', 3), ('POLYGON', 6), ('DEFAULT', 0)):
            rig.fbp_rig_shape = shape
            center, size = layer_cage.layer_cage_rect(rig)
            box_center, box_size, outline, _alpha = layer_cage.box_shape(rig, center, size)
            assert len(outline) == points, (shape, len(outline))
            corners, edges = layer_cage.local_handles(box_center, box_size, outline)
            assert len(corners) == 4 and len(edges) == 4
            if shape == 'CIRCLE':
                world = rig.matrix_world
                radii = [((world @ point) - (world @ box_center)).length for point in (*corners, *edges)]
                assert max(radii) - min(radii) < 1.0e-4, ("digital circle handles off the circle", radii)
    finally:
        for obj in owned:
            if obj.name in bpy.data.objects:
                bpy.data.objects.remove(obj, do_unlink=True)
    return "Digital/Legacy styles, Perfect Shape under non-uniform scale, wide Expand, shaped box handles"


def test_rigless_gesture_select_dense_mesh(_module):
    """Box and lasso pick a rig-less layer quickly even with a dense Mesh effect."""
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    gesture = importlib.import_module(f"{PACKAGE}.rig_gesture_select")
    scene = bpy.context.scene
    rig = _effect_stack_fixture_rig("FBP Gesture Dense")
    owned = [rig, *rig.children_recursive]
    camera = bpy.data.objects.new("FBP Gesture Camera", bpy.data.cameras.new("FBP Gesture Camera"))
    scene.collection.objects.link(camera)
    camera.location = (0.0, -8.0, 0.0)
    camera.rotation_euler = (math.pi / 2.0, 0.0, 0.0)
    owned.append(camera)
    try:
        rig.fbp_rig_visible = False
        assert geometry.fbp_add_effect(
            rig, "GLASS", select_object_mask_helper=False, inherit_active_group=False,
        )
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        plane_eval = rig.fbp_plane_target.evaluated_get(depsgraph)
        polygons = len(plane_eval.data.polygons)
        camera_eval = camera.evaluated_get(depsgraph)
        width, height = 800, 600
        perspective = camera_eval.calc_matrix_camera(depsgraph, x=width, y=height) @ camera_eval.matrix_world.inverted()
        region = types.SimpleNamespace(width=width, height=height)
        region_data = types.SimpleNamespace(perspective_matrix=perspective)
        started = time.perf_counter()
        center = gesture.fbp_rigless_layers_in_gesture(
            bpy.context, region, region_data, box=(330, 470, 230, 370), layers=[rig],
        )
        corner = gesture.fbp_rigless_layers_in_gesture(
            bpy.context, region, region_data, box=(0, 30, 0, 30), layers=[rig],
        )
        lasso = gesture.fbp_rigless_layers_in_gesture(
            bpy.context, region, region_data,
            lasso=[(330, 230), (470, 230), (470, 370), (330, 370)], layers=[rig],
        )
        seconds = time.perf_counter() - started
        assert center == [rig] and lasso == [rig] and corner == [], (center, corner, lasso)
        assert seconds < 1.0, f"three gestures took {seconds:.2f} s on {polygons} faces"
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"polygons": polygons, "seconds": round(seconds, 3)}


def test_color_key_merges_chroma_key(_module):
    """Color Key filters the layer color, and old Chroma Key files convert to it."""
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Color Key Test")
    owned = [rig, *rig.children_recursive]

    def color_feed():
        material = geometry._fbp_plane_materials(rig)[0]
        target = geometry._fbp_material_color_target(material)
        return [(link.from_node.name, link.from_socket.name) for link in target.links]

    try:
        assert geometry.fbp_add_effect(rig, "INVERT", inherit_active_group=False)
        assert geometry.fbp_add_effect(rig, "CHROMA_KEY", inherit_active_group=False)
        rig.fbp_chroma_key_tolerance = 0.25
        rig.fbp_chroma_key_softness = 0.10
        rig.fbp_chroma_key_despill = 0.40
        assert geometry.fbp_migrate_chroma_key_scene_rigs() == 1
        assert not geometry.fbp_effect_is_active(rig, "CHROMA_KEY")
        assert geometry.fbp_effect_is_active(rig, "COLOR_MASK")
        assert rig.fbp_color_mask_invert
        assert abs(rig.fbp_color_mask_tolerance - 0.15) < 1e-5
        assert abs(rig.fbp_color_mask_softness - 0.20) < 1e-5
        assert abs(rig.fbp_color_mask_despill - 0.40) < 1e-5
        # The layer color ends in the key's despill pass, fed by Invert.
        assert color_feed() == [("FBP Effect • Color Key", "Color Out")], color_feed()
        material = geometry._fbp_plane_materials(rig)[0]
        key_node = next(node for node in material.node_tree.nodes if node.name == "FBP Effect • Color Key")
        assert [link.from_node.name for link in key_node.inputs["Color In"].links] == ["FBP Effect • Invert"]
        # Targeting one effect leaves the layer color alone.
        geometry.fbp_set_effect_mask_target(rig, "COLOR_MASK", "INVERT")
        assert color_feed() == [("FBP Effect • Invert", "Color Out")], color_feed()
        geometry.fbp_set_effect_mask_target(rig, "COLOR_MASK", "LAYER")
        assert color_feed() == [("FBP Effect • Color Key", "Color Out")], color_feed()
        # Removing the key restores the plain color chain.
        assert geometry.fbp_remove_effect(rig, "COLOR_MASK")
        assert color_feed() == [("FBP Effect • Invert", "Color Out")], color_feed()
    finally:
        for obj in reversed(owned):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return {"migrated": 1}


def test_print_paint_and_edge_distance_cycles(_module):
    """Riso Print, Oil Paint and Edge Distance Mask render their contracts."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    for effect_id in ("RISO_PRINT", "OIL_PAINT", "EDGE_DISTANCE_MASK"):
        rig = _effect_stack_fixture_rig(f"FBP Build {effect_id}")
        owned = [rig, *rig.children_recursive]
        try:
            assert geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False, inherit_active_group=False), effect_id
            _flush_fbp_safe_tasks()
            nodes = geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)
            assert nodes and all(node.node_tree is not None for node in nodes), effect_id
            # Image-aware: each group samples the layer's own image at its texel size.
            for node in nodes:
                assert any(getattr(inner, "image", None) is not None for inner in node.node_tree.nodes if inner.type == "TEX_IMAGE"), effect_id
                assert abs(node.inputs["Texel X"].default_value - 1.0 / 16.0) < 1e-6, effect_id
            if effect_id == "RISO_PRINT":
                # Drift Angle, Print Rotation and the real Seed are separate
                # inputs, and Animate steps the Seed on held frames.
                rig.fbp_riso_drift_angle = 0.5
                rig.fbp_riso_print_rotation = 0.25
                rig.fbp_riso_seed = 7.0
                _flush_fbp_safe_tasks()
                for node in nodes:
                    assert abs(node.inputs["Drift Angle"].default_value - 0.5) < 1e-6
                    assert abs(node.inputs["Print Rotation"].default_value - 0.25) < 1e-6
                    assert abs(node.inputs["Seed"].default_value - 7.0) < 1e-6
                setattr(rig, geo._fbp_animation_key(effect_id, "evolve"), True)
                setattr(rig, geo._fbp_animation_key(effect_id, "step"), 2)
                # Evaluate held frames without moving the shared test scene.
                seeds = [
                    geo._fbp_effect_runtime_value(
                        rig, effect_id, "fbp_riso_seed", rig.fbp_riso_seed,
                        scene=types.SimpleNamespace(frame_start=1, frame_current=frame),
                    )
                    for frame in (1, 2, 3)
                ]
                assert seeds[0] == seeds[1] != seeds[2], seeds
                setattr(rig, geo._fbp_animation_key(effect_id, "evolve"), False)
            assert geo.fbp_remove_effect(rig, effect_id)
        finally:
            for obj in reversed(owned):
                try:
                    bpy.data.objects.remove(obj, do_unlink=True)
                except (ReferenceError, RuntimeError):
                    pass
    _skip_unless_cycles_render()
    rig = _effect_stack_fixture_rig("FBP Print Paint Pixels")
    results = {}
    with _cycles_center_renderer("FBP Print Paint Camera", [rig, *rig.children_recursive]) as render_center:
        plain = render_center()
        # Flat color stays flat under Oil Paint.
        assert geo.fbp_add_effect(rig, "OIL_PAINT", select_object_mask_helper=False, inherit_active_group=False)
        _flush_fbp_safe_tasks()
        painted = render_center()
        assert max(abs(a - b) for a, b in zip(plain, painted)) < 0.03, (plain, painted)
        assert geo.fbp_remove_effect(rig, "OIL_PAINT")
        # Cyan, magenta and yellow inks with no screen, grain or drift reprint
        # the source exactly: the three-ink separation is an exact solve.
        assert geo.fbp_add_effect(rig, "RISO_PRINT", select_object_mask_helper=False, inherit_active_group=False)
        rig.fbp_riso_ink_1 = (0.0, 1.0, 1.0, 1.0)
        rig.fbp_riso_ink_2 = (1.0, 0.0, 1.0, 1.0)
        rig.fbp_riso_ink_3 = (1.0, 1.0, 0.0, 1.0)
        rig.fbp_riso_use_ink_3 = True
        rig.fbp_riso_paper = (1.0, 1.0, 1.0, 1.0)
        rig.fbp_riso_misregistration = 0.0
        rig.fbp_riso_halftone = 0.0
        rig.fbp_riso_grain = 0.0
        _flush_fbp_safe_tasks()
        printed = render_center()
        assert max(abs(a - b) for a, b in zip(plain, printed)) < 0.03, (plain, printed)
        rig.fbp_riso_use_ink_3 = False
        _flush_fbp_safe_tasks()
        two_inks = render_center()
        # Without yellow nothing prints the fixture's blue absorbance, so it shifts.
        assert max(abs(a - b) for a, b in zip(plain, two_inks)) > 0.03, (plain, two_inks)
        assert geo.fbp_remove_effect(rig, "RISO_PRINT")
        # The 16 px fixture is opaque, so only the image border is an edge:
        # the center is 8 px in, a quarter of the default 32 px ramp.
        assert geo.fbp_add_effect(rig, "EDGE_DISTANCE_MASK", select_object_mask_helper=False, inherit_active_group=False)
        _flush_fbp_safe_tasks()
        near_border = render_center()[3]
        rig.fbp_edge_distance_mask_image_border = False
        _flush_fbp_safe_tasks()
        no_edge = render_center()[3]
        assert abs(near_border - 0.1035) < 0.05, near_border
        assert no_edge > 0.95, no_edge
        results = {"oil": painted[:3], "riso": printed[:3], "border": near_border, "inside": no_edge}
    return {key: [round(v, 3) for v in value] if isinstance(value, tuple) else round(value, 3) for key, value in results.items()}


def test_render_checked_popup_contract(_module):
    """F12 asks before rendering an out-of-date compositor and can update first."""
    compositor = importlib.import_module(f"{PACKAGE}.compositor")
    scene = bpy.context.scene
    previous = {
        "enabled": bool(scene.fbp_compositor_enabled),
        "render": bool(scene.fbp_compositor_render_enabled),
        "refresh": bool(scene.get("fbp_compositor_needs_refresh", False)),
    }
    renders = []
    syncs = []
    original_render = compositor._start_native_render
    original_sync = compositor.fbp_sync_compositor
    compositor._start_native_render = lambda animation: renders.append(bool(animation)) or {'FINISHED'}
    compositor.fbp_sync_compositor = lambda *args, **kwargs: syncs.append(kwargs) or {}
    try:
        scene.fbp_compositor_enabled = False
        assert not compositor.fbp_compositor_render_out_of_date(scene)
        # Blender 5 keeps RNA properties apart from ID properties, so set the
        # opt-in through RNA before marking the pending change (its update
        # would otherwise queue a rebuild).
        scene.fbp_compositor_enabled = True
        scene["fbp_compositor_needs_refresh"] = False
        scene.fbp_compositor_render_enabled = True
        scene["fbp_compositor_needs_refresh"] = True
        assert compositor.fbp_compositor_render_out_of_date(scene)
        scene.fbp_compositor_render_enabled = False
        assert not compositor.fbp_compositor_render_out_of_date(scene), "no prompt without the render opt-in"
        scene["fbp_compositor_needs_refresh"] = False
        scene.fbp_compositor_render_enabled = True
        scene["fbp_compositor_needs_refresh"] = True

        assert bpy.ops.fbp.render_checked_choice(choice='CANCEL') == {'CANCELLED'}
        assert not renders and not syncs
        assert bpy.ops.fbp.render_checked_choice(choice='IGNORE', animation=True) == {'FINISHED'}
        assert renders == [True] and not syncs
        assert bpy.ops.fbp.render_checked_choice(choice='UPDATE') == {'FINISHED'}
        assert len(syncs) == 1 and syncs[0].get("activate_compositor") and renders == [True, False]
        assert bpy.ops.fbp.render_checked() == {'FINISHED'} and renders[-1] is False
        keymaps = [item for _keymap, item in compositor._FBP_RENDER_KEYMAPS]
        if keymaps:
            assert sorted((item.type, item.ctrl, item.properties.animation) for item in keymaps) == [
                ('F12', False, False), ('F12', True, True),
            ]
    finally:
        compositor._start_native_render = original_render
        compositor.fbp_sync_compositor = original_sync
        scene["fbp_compositor_needs_refresh"] = False
        scene.fbp_compositor_render_enabled = previous["render"]
        scene.fbp_compositor_enabled = previous["enabled"]
        scene["fbp_compositor_needs_refresh"] = previous["refresh"]
    return {"renders": len(renders), "keymap_items": len(compositor._FBP_RENDER_KEYMAPS)}


def test_drop_import_camera_modes(_module):
    """Dropped media can keep, adapt or create the camera, for both plane modes."""
    importer = importlib.import_module(f"{PACKAGE}.operator_import")
    registered = []
    for cls in (importer.FBP_OT_DropMedia, importer.FBP_OT_GenerateMultiplane):
        if not hasattr(bpy.types, cls.__name__):
            bpy.utils.register_class(cls)
            registered.append(cls)
    scene = bpy.context.scene
    source = WORKDIR / "drop_camera_modes"
    source.mkdir(parents=True, exist_ok=True)
    for name, size in (("drop_tall.png", (32, 64)), ("drop_wide.png", (64, 32))):
        path = source / name
        if not path.is_file():
            image = bpy.data.images.new(name, *size)
            image.filepath_raw = str(path)
            image.file_format = "PNG"
            image.save()
            bpy.data.images.remove(image)
    previous_camera = scene.camera
    previous_resolution = (scene.render.resolution_x, scene.render.resolution_y)
    results = {}
    try:
        for import_mode, files in (("SINGLE", ["drop_tall.png"]), ("MULTI", ["drop_tall.png", "drop_wide.png"])):
            for camera_mode, new_cameras, resolution in (
                ("KEEP", 0, (1920, 1080)),
                ("ADAPT", 0, (960, 1920)),
                ("NEW", 1, (960, 1920)),
            ):
                before = set(bpy.data.objects)
                camera = bpy.data.objects.new("FBP Drop Camera", bpy.data.cameras.new("FBP Drop Camera"))
                scene.collection.objects.link(camera)
                camera.location = (0.0, -10.0, 0.0)
                camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)
                scene.camera = camera
                scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
                result = bpy.ops.fbp.drop_media(
                    "EXEC_DEFAULT",
                    directory=str(source),
                    files=[{"name": name} for name in files],
                    import_mode=import_mode,
                    camera_mode=camera_mode,
                )
                created = [obj for obj in bpy.data.objects if obj not in before and obj is not camera]
                cameras = [obj for obj in created if obj.type == 'CAMERA']
                key = f"{import_mode}_{camera_mode}"
                assert result == {'FINISHED'}, (key, result)
                assert len(cameras) == new_cameras, (key, [obj.name for obj in cameras])
                assert (scene.render.resolution_x, scene.render.resolution_y) == resolution, (
                    key, scene.render.resolution_x, scene.render.resolution_y,
                )
                results[key] = len(created)
                for obj in reversed(created + [camera]):
                    try:
                        bpy.data.objects.remove(obj, do_unlink=True)
                    except (ReferenceError, RuntimeError):
                        pass
        # Background Blender cannot open the drop dialog, so open and draw it
        # through stand-ins: both used names the 8.0 merge had removed.
        class _Layout:
            def __getattr__(self, _name):
                return lambda *args, **kwargs: self

            def panel(self, *_args, **_kwargs):
                return self, self

            def __setattr__(self, _name, _value):
                pass

        class _Dialog:
            def __init__(self, properties):
                object.__setattr__(self, "_properties", properties)
                object.__setattr__(self, "layout", _Layout())

            def __getattr__(self, name):
                properties = object.__getattribute__(self, "_properties")
                if hasattr(properties, name):
                    return getattr(properties, name)
                value = getattr(importer.FBP_OT_DropMedia, name)
                return value.__get__(self) if callable(value) and not isinstance(value, type) else value

        class _WindowManager:
            def invoke_props_dialog(self, operator, **kwargs):
                self.kwargs = kwargs
                return {'RUNNING_MODAL'}

        class _Context:
            window_manager = _WindowManager()

        properties = bpy.context.window_manager.operator_properties_last("fbp.drop_media")
        dialog = _Dialog(properties)
        assert importer.FBP_OT_DropMedia._invoke_dialog(dialog, _Context()) == {'RUNNING_MODAL'}
        assert _Context.window_manager.kwargs["width"] > 0
        importer.FBP_OT_DropMedia.draw(dialog, bpy.context)
        results["dialog_width"] = _Context.window_manager.kwargs["width"]
    finally:
        scene.camera = previous_camera
        scene.render.resolution_x, scene.render.resolution_y = previous_resolution
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
    return results


def test_toon_boom_contract(_module):
    importer = importlib.import_module(f"{PACKAGE}.operator_import")
    caps = importer.fbp_toon_boom_exchange_capabilities()
    assert caps["raster_export_folder"] is True
    assert caps["native_xstage_import"] is False
    assert caps["round_trip_export"] is False
    return caps


def test_projector_contract(_module):
    projector = importlib.import_module(f"{PACKAGE}.projector")
    builder = importlib.import_module(f"{PACKAGE}.builder")
    assert ".mp4" in projector._MEDIA_EXTENSIONS
    assert ".png" in projector._MEDIA_EXTENSIONS
    assert not (projector._VIDEO_EXTENSIONS & projector._IMAGE_EXTENSIONS)
    # The whole image fits inside the circular cone: corners touch its edge.
    assert abs(projector._projector_cone_fit(1.0) - math.sqrt(0.5)) < 1e-6
    assert abs(projector._projector_cone_fit(2.0) - 2.0 / math.sqrt(5.0)) < 1e-6

    # A 2:1 sequence numbered from 0101.
    directory = WORKDIR / "projector-sequence"
    directory.mkdir(parents=True, exist_ok=True)
    names = [f"proj_{number:04d}.png" for number in (101, 102, 103)]
    for name in names:
        image = bpy.data.images.new("FBP Projector Fixture", width=32, height=16)
        try:
            image.filepath_raw = str(directory / name)
            image.file_format = 'PNG'
            image.save()
        finally:
            bpy.data.images.remove(image)

    operator_class = projector.FBP_OT_AddProjector
    temporary_registration = getattr(bpy.types, operator_class.__name__, None) is None
    if temporary_registration:
        bpy.utils.register_class(operator_class)
    created = []
    previous_engine = bpy.context.scene.render.engine
    try:
        before = set(bpy.data.lights)
        result = bpy.ops.fbp.add_projector(
            'EXEC_DEFAULT', directory=str(directory), files=[{"name": name} for name in names],
        )
        assert result == {'FINISHED'}, result
        light = next(item for item in bpy.data.lights if item not in before)
        created.append(light)
        texture = light.node_tree.nodes[projector.PROJECTOR_TEXTURE_NODE]
        nodes = light.node_tree.nodes
        assert texture.image.source == 'SEQUENCE'
        assert texture.image_user.frame_duration == 3
        # Blender writes frame + offset into the file name: frame 1 -> 0101.
        assert texture.image_user.frame_offset == 100, texture.image_user.frame_offset
        light.fbp_projector_frame_offset = 2
        assert all(
            node.image_user.frame_offset == 102 for node in projector._projector_texture_nodes(light)
        )
        # The size follows the cone, not the light radius, and the aspect is
        # read before Blender empties the size of a SEQUENCE image.
        assert abs(nodes[projector.PROJECTOR_ASPECT_NODE].outputs[0].default_value - 2.0) < 1e-6
        assert light.shadow_soft_size == 0.0
        scale_driver = light.node_tree.animation_data.drivers.find(
            f'nodes["{projector.PROJECTOR_SCALE_NODE}"].outputs[0].default_value'
        ).driver
        assert "radius" not in scale_driver.expression
        assert scale_driver.is_simple_expression

        # A layer keys its frame_offset for holds; the projector follows it.
        rig = builder.build_fbp_rig(
            bpy.context, "FBP Projector Layer", str(directory), names, (0.0, 0.0, 0.0),
            target_collection=bpy.context.scene.collection, item_durations=[2, 2, 2],
        )
        created.extend([rig, *rig.children_recursive])
        bpy.context.view_layer.objects.active = rig.fbp_plane_target
        before = set(bpy.data.lights)
        assert bpy.ops.fbp.add_projector('EXEC_DEFAULT', use_selected_layer=True) == {'FINISHED'}
        layer_light = next(item for item in bpy.data.lights if item not in before)
        created.append(layer_light)
        assert bool(layer_light.get("fbp_projector_layer_timing", False))
        path = f'nodes["{projector.PROJECTOR_TEXTURE_NODE}"].image_user.frame_offset'
        offset_driver = layer_light.node_tree.animation_data.drivers.find(path).driver
        assert offset_driver.expression == "layer + user" and offset_driver.is_simple_expression
        # Picking other media drops the link to the layer.
        layer_light.fbp_projector_image = light.fbp_projector_image
        assert not bool(layer_light.get("fbp_projector_layer_timing", False))
        assert layer_light.node_tree.animation_data.drivers.find(path) is None
    finally:
        for light in [item for item in created if isinstance(item, bpy.types.Light)]:
            for obj in [obj for obj in bpy.data.objects if obj.data == light]:
                bpy.data.objects.remove(obj, do_unlink=True)
            if light.users == 0:
                bpy.data.lights.remove(light)
        for obj in [item for item in created if isinstance(item, bpy.types.Object)]:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except ReferenceError:
                pass
        bpy.context.scene.render.engine = previous_engine
        if temporary_registration:
            bpy.utils.unregister_class(operator_class)
    return sorted(projector._VIDEO_EXTENSIONS)


def test_blender_5x_compat_helpers(_module):
    runtime = importlib.import_module(f"{PACKAGE}.runtime")
    project_health = importlib.import_module(f"{PACKAGE}.project_health")
    scene = bpy.context.scene
    previous = runtime.fbp_scene_compositor_tree(scene)
    tree = bpy.data.node_groups.new("FBP Compat Root", "CompositorNodeTree")
    try:
        runtime.fbp_set_scene_compositor_tree(scene, tree)
        assert runtime.fbp_scene_compositor_tree(scene) == tree
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            assert getattr(scene, "compositing_node_group", None) == tree

        # Project Doctor must see FBP-owned group nodes in the 5.x root.
        broken = tree.nodes.new("CompositorNodeGroup")
        broken.name = "FBP Compat Broken Group"
        broken["fbp_owned"] = True
        broken["fbp_role"] = "effects_stage"
        user_node = tree.nodes.new("CompositorNodeGroup")
        user_node.name = "User Empty Group"
        health = project_health.scan_project_health(scene, repair=False)
        names = {
            item.get("object_name") or item.get("data_name") or ""
            for item in health.get("issues", ())
            if item.get("code") == "COMPOSITOR"
        }
        assert "FBP Compat Broken Group" in str(health), health
        assert "User Empty Group" not in names, names
    finally:
        runtime.fbp_set_scene_compositor_tree(scene, previous)
        bpy.data.node_groups.remove(tree)

    material = bpy.data.materials.new("FBP Compat Material")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            node_tree = runtime.fbp_ensure_node_tree(material)
        assert node_tree is not None and node_tree == material.node_tree
    finally:
        bpy.data.materials.remove(material)
    return "compositor root, Project Doctor and node-tree helpers"


def test_save_reopen(_module):
    path = WORKDIR / f"fbp_{RELEASE_TOKEN}_regression.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
    assert path.exists() and path.stat().st_size > 0
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    assert bpy.context.scene is not None
    return str(path)


def test_tiny_render(_module):
    if os.environ.get("FBP_TEST_SKIP_NATIVE_RENDER", "") == "1":
        raise SkipTest(
            "Hosted background runners do not provide a portable GPU context; "
            "the native render smoke test is required on the release workstation"
        )
    scene = bpy.context.scene
    previous_group = getattr(scene, "compositing_node_group", None)
    previous_use_compositing = bool(scene.render.use_compositing)
    scene.compositing_node_group = None
    scene.render.use_compositing = False
    previous_engine = str(scene.render.engine)
    previous_resolution = (
        int(scene.render.resolution_x),
        int(scene.render.resolution_y),
        int(scene.render.resolution_percentage),
    )
    scene.render.resolution_x = 16
    scene.render.resolution_y = 16
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.object
    bpy.ops.object.camera_add(location=(0.0, -6.0, 0.0))
    camera = bpy.context.object
    camera.rotation_euler = (cube.location - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    rendered = {}
    engines = (
        ("workbench", "BLENDER_WORKBENCH"),
        ("eevee", "BLENDER_EEVEE"),
        ("cycles", "CYCLES"),
    )
    try:
        for label, engine in engines:
            scene.render.engine = engine
            if engine == "CYCLES":
                scene.cycles.samples = 1
                scene.cycles.use_denoising = False
            path = WORKDIR / f"fbp_{RELEASE_TOKEN}_render_{label}.png"
            scene.render.filepath = str(path)
            result = bpy.ops.render.render(write_still=True)
            assert "FINISHED" in result, (engine, result)
            assert path.exists() and path.stat().st_size > 0, (engine, path)
            rendered[label] = str(path)
        return rendered
    finally:
        scene.render.engine = previous_engine
        (
            scene.render.resolution_x,
            scene.render.resolution_y,
            scene.render.resolution_percentage,
        ) = previous_resolution
        scene.compositing_node_group = previous_group
        scene.render.use_compositing = previous_use_compositing


def test_performance_profile_contract(module):
    dashboard = importlib.import_module(f"{PACKAGE}.performance_dashboard")
    geometry = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    scheduler = importlib.import_module(f"{PACKAGE}.runtime_scheduler")
    icons = importlib.import_module(f"{PACKAGE}.ui_icons")
    handlers = importlib.import_module(f"{PACKAGE}.handlers")
    runtime = importlib.import_module(f"{PACKAGE}.runtime")
    coordinator = importlib.import_module(f"{PACKAGE}.generation_transaction")
    scene = bpy.context.scene
    original_frame = int(scene.frame_current)
    profile = dashboard.profile_frame_changes(
        scene,
        frame_count=12,
        warmup=2,
        profile_context="PLAYBACK",
    )
    assert scene.frame_current == original_frame, (scene.frame_current, original_frame)
    assert profile["state_restored"] is True, profile
    assert profile["measured_frames"] == 12, profile
    assert profile["frame_evaluation"]["samples"] == 12, profile
    assert profile["effect_handler"]["timed_samples"] >= 12, profile
    assert profile["scheduler"]["average_task_duration_ms"] >= 0.0, profile
    assert profile["memory"]["python_initial_bytes"] >= 0, profile
    assert profile["memory"]["included_in_timing"] is False, profile
    assert profile["instrumentation"]["timing_tracemalloc"] is False, profile
    assert profile["instrumentation"]["calibration_samples"] == 12, profile
    assert "estimated_overhead_percent" in profile["instrumentation"], profile
    report = dashboard.build_performance_report(scene)
    report["frame_profile"] = profile
    json.dumps(report)
    text = dashboard.performance_report_text(report)
    assert "Profile 120 Frames" in text and "Local runtime profile" in text, text
    startup = module.fbp_startup_profile_snapshot()
    assert startup["register_total_ms"] >= 0.0, startup
    assert "preview_loads" in icons.custom_icon_metrics()
    assert geometry.fbp_effect_runtime_profile_metrics()["timed_samples"] >= 12
    assert "average_dispatch_duration_ms" in scheduler.scheduler_metrics()

    # Every concurrency guard is exercised independently so a later ordering
    # change cannot hide a missing condition behind an earlier rejection.
    dashboard._PROFILE_RUN_ACTIVE = True
    try:
        assert "already active" in dashboard._profile_runtime_block_reason(bpy.context)
    finally:
        dashboard._PROFILE_RUN_ACTIVE = False

    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.profile_guard_test",
        mode="Profiler guard test",
    )
    assert owner is not None, refusal
    try:
        assert "generation" in dashboard._profile_runtime_block_reason(bpy.context).lower()
    finally:
        retired = coordinator.retire_active_generation(
            bpy.context,
            reason="profiler guard test",
            rollback=True,
        )
        assert retired["verified"], retired

    handlers.fbp_set_undo_guard(True, timeout=5.0)
    try:
        assert "Undo" in dashboard._profile_runtime_block_reason(bpy.context)
    finally:
        handlers.fbp_set_undo_guard(False)

    original_render_state = runtime.fbp_render_state
    runtime.fbp_render_state = lambda include_guard=True: runtime.FBP_RENDER_BUSY
    try:
        assert "render" in dashboard._profile_runtime_block_reason(bpy.context).lower()
    finally:
        runtime.fbp_render_state = original_render_state

    fake_context = type(
        "ProfilePlaybackContext",
        (),
        {"screen": type("ProfileScreen", (), {"is_animation_playing": True})()},
    )()
    assert "playback" in dashboard._profile_runtime_block_reason(fake_context).lower()
    assert "background" in dashboard._profile_runtime_block_reason(
        bpy.context,
        reject_background=True,
    ).lower()

    tracemalloc.start()
    try:
        try:
            dashboard.profile_frame_changes(scene, frame_count=1, warmup=0)
        except RuntimeError as exc:
            assert "allocation trace" in str(exc), exc
        else:
            raise AssertionError("Existing tracemalloc run was not refused")
    finally:
        tracemalloc.stop()
    return {
        "measured_frames": 12,
        "handler_samples": profile["effect_handler"]["timed_samples"],
        "timing_tracemalloc": profile["instrumentation"]["timing_tracemalloc"],
        "memory_run_separate": not profile["memory"]["included_in_timing"],
        "estimated_overhead_percent": profile["instrumentation"]["estimated_overhead_percent"],
        "concurrency_guards": [
            "playback",
            "render",
            "generation",
            "undo_load",
            "active_profiler",
            "external_tracemalloc",
            "background_operator",
        ],
        "state_restored": True,
        "json_serializable": True,
    }


def test_layer_box_animated_orientation_guard(_module):
    """Turning the box alone must not break a layer whose transform is keyed,
    and Reset leaves locked channels alone."""
    import math
    from mathutils import Matrix

    cage = importlib.import_module(f"{PACKAGE}.layer_cage")
    sequence = importlib.import_module(f"{PACKAGE}.operator_sequence")
    rig = _effect_stack_fixture_rig("FBP Box Orientation Guard")
    owned = [rig, *rig.children_recursive]
    scene = bpy.context.scene
    frame = scene.frame_current
    auto_key = scene.tool_settings.use_keyframe_insert_auto
    try:
        plane = rig.fbp_plane_target
        assert not cage.transform_animated(rig)
        # Turn the box 30 degrees while the drawing stays (the ORIENT drag).
        initial = cage._basis_world(rig)
        inverses = cage._children_inverses(rig)
        rig.matrix_world = Matrix.Rotation(math.radians(30.0), 4, initial.col[2].xyz.normalized()) @ initial
        cage._keep_children(rig, initial, inverses)
        bpy.context.view_layer.update()
        assert abs(math.degrees(cage.box_orientation_offset(rig)) + 30.0) < 1.0e-3, cage.box_orientation_offset(rig)

        scene.tool_settings.use_keyframe_insert_auto = False
        rig.keyframe_insert("rotation_euler", frame=frame)
        assert cage.transform_animated(rig), "a keyed rotation counts without Auto Keying"
        scene.tool_settings.use_keyframe_insert_auto = True
        assert not cage.transform_animated(rig), "keys only on this frame are rewritten by Auto Keying"
        rig.keyframe_insert("rotation_euler", frame=frame + 10)
        assert cage.transform_animated(rig), "keys on other frames are not"
        plane_before = plane.matrix_world.copy()
        assert not cage.reset_box_orientation(rig)
        bpy.context.view_layer.update()
        assert plane.matrix_world == plane_before

        rig.animation_data_clear()
        assert not cage.transform_animated(rig)
        rig.lock_rotation[2] = True
        assert not cage.reset_box_orientation(rig), "a locked rotation stays"
        rig.lock_rotation[2] = False
        assert cage.reset_box_orientation(rig)
        assert abs(cage.box_orientation_offset(rig)) < 1.0e-5

        rig.location = (1.0, 2.0, 3.0)
        rig.lock_location[1] = True
        assert sequence.fbp_reset_layer_transform(rig, 'POSITION')
        assert tuple(rig.location) == (0.0, 2.0, 0.0), tuple(rig.location)
        assert not sequence.fbp_reset_layer_transform(rig, 'POSITION'), "nothing left to reset"
        rig.lock_location[1] = False

        # The Transform popup's Reset Rotation / Reset Scale are the same
        # reset: a vertical layer stays vertical and locked channels stay.
        rig.fbp_is_vertical = True
        rig.rotation_euler = (math.radians(70.0), 0.2, 0.4)
        rig.lock_rotation[1] = True
        with bpy.context.temp_override(selected_objects=[rig], active_object=rig, object=rig):
            # Operators are not registered in background runs: call execute.
            assert sequence.FBP_OT_Transform.execute(types.SimpleNamespace(mode='RESET_ROT'), bpy.context) == {'FINISHED'}
        assert rig.fbp_is_vertical, "Reset Rotation must not lay a vertical layer flat"
        assert abs(rig.rotation_euler[0] - math.radians(90.0)) < 1.0e-5, tuple(rig.rotation_euler)
        assert abs(rig.rotation_euler[1] - 0.2) < 1.0e-6 and abs(rig.rotation_euler[2]) < 1.0e-6, tuple(rig.rotation_euler)
        rig.lock_rotation[1] = False
        rig.scale = (2.0, 3.0, 4.0)
        rig.lock_scale[0] = True
        with bpy.context.temp_override(selected_objects=[rig], active_object=rig, object=rig):
            # Operators are not registered in background runs: call execute.
            assert sequence.FBP_OT_Transform.execute(types.SimpleNamespace(mode='RESET_SCALE'), bpy.context) == {'FINISHED'}
        rest = sequence.fbp_layer_rest_scale(rig)
        assert abs(rig.scale[0] - 2.0) < 1.0e-6 and all(abs(rig.scale[i] - rest[i]) < 1.0e-6 for i in (1, 2)), tuple(rig.scale)
        rig.lock_scale[0] = False
    finally:
        scene.tool_settings.use_keyframe_insert_auto = auto_key
        scene.frame_set(frame)
        for obj in owned:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return "keyed layers keep their box orientation; Reset honours locks"


def test_gizmo_fit_keeps_dragged_gizmo(_module):
    """Gradient gizmo groups never free the gizmo that is being dragged."""
    overlay = importlib.import_module(f"{PACKAGE}.handle_overlay")

    class FakeGizmo:
        def __init__(self):
            self.is_modal = False
            self.hide = False

    class FakeGizmos(list):
        def new(self, _idname):
            gizmo = FakeGizmo()
            self.append(gizmo)
            return gizmo

        def remove(self, gizmo):
            assert not gizmo.is_modal, "a dragged gizmo was freed"
            list.remove(self, gizmo)

    gizmos = FakeGizmos()
    overlay._fit_gizmos(gizmos, 3, "X")
    assert len(gizmos) == 3 and not any(g.hide for g in gizmos)
    dragged = gizmos[2]
    dragged.is_modal = True
    # The dragged end dot meets the other end: its line has no grips left.
    overlay._fit_gizmos(gizmos, 0, "X")
    assert dragged in gizmos and not dragged.hide
    assert all(g.hide for g in gizmos if g is not dragged)
    dragged.is_modal = False
    overlay._fit_gizmos(gizmos, 1, "X")
    assert len(gizmos) == 1 and not gizmos[0].hide
    return "dragged gizmo kept, spares hidden then trimmed"


def test_gp_flat_influence(_module):
    """Flat Strokes turn the influenced strokes into mesh and keep the rest as Grease Pencil."""
    flat = importlib.import_module(f"{PACKAGE}.gp_flat")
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
        settings = obj.fbp_gp_flat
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
        for mat in [m for m in bpy.data.materials if m.name.startswith("FBP Flat ")]:
            bpy.data.materials.remove(mat)
        if tree is not None and tree.name in bpy.data.node_groups:
            bpy.data.node_groups.remove(tree)
    return "layer group, invert and material influence; rebuild only on change"


def test_color_plane_gradient_line_perpendicular(_module):
    """On a non-square Gradient Color Plane the rig line crosses the bands at
    a right angle, diagonals included, and dragging its ends round-trips."""
    from mathutils import Euler, Vector
    overlay = importlib.import_module(f"{PACKAGE}.handle_overlay")
    procedural = importlib.import_module(f"{PACKAGE}.operator_procedural")
    materials = importlib.import_module(f"{PACKAGE}.materials")
    rig = procedural.fbp_create_color_plane(bpy.context, "GRADIENT")
    owned = [rig, *rig.children_recursive]
    try:
        rig.fbp_gradient_mode = "LINEAR"
        frame = overlay._color_plane_frame(rig)
        assert frame is not None
        bpy.context.view_layer.update()
        basis = frame[0].matrix_world.to_3x3()
        ex = basis @ Vector((frame[3], 0.0, 0.0))
        ey = basis @ Vector((0.0, frame[4], 0.0))
        assert abs(ex.length / ey.length - 1.0) > 0.2, (ex.length, ey.length)
        mat = materials.get_fbp_gradient_material_from_rig(rig)

        def fac(uv):
            # The material's own chain: UV - centre, Mapping (Point), + 0.5, Linear.
            centre = materials.get_fbp_gradient_center_node(mat).inputs[1].default_value
            mapping = materials.get_fbp_gradient_mapping_node(mat)
            scale = mapping.inputs["Scale"].default_value
            rotation = Euler(tuple(mapping.inputs["Rotation"].default_value)).to_matrix()
            v = Vector((uv[0] - centre[0], uv[1] - centre[1], 0.0))
            v = rotation @ Vector((v.x * scale[0], v.y * scale[1], 0.0))
            return v.x + 0.5

        checked = 0
        for rotation in (0.0, 90.0, -46.32, 30.0, 135.0):
            rig.fbp_gradient_rotation = rotation
            rig.fbp_gradient_scale_x = 0.9
            rig.fbp_gradient_scale_y = 0.9
            rig.fbp_gradient_offset_x = 0.3
            rig.fbp_gradient_offset_y = 0.15
            radial, uv_0, uv_1 = overlay.color_plane_endpoints(rig)
            assert not radial
            assert abs(fac(uv_0)) < 1.0e-4 and abs(fac(uv_1) - 1.0) < 1.0e-4, (rotation, fac(uv_0), fac(uv_1))
            # Along a band (same fac) the plane direction is perpendicular to the line.
            line = ex * (uv_1 - uv_0).x + ey * (uv_1 - uv_0).y
            band_uv = None
            mid = (uv_0 + uv_1) * 0.5
            for probe in (Vector((0.1, 0.0)), Vector((0.0, 0.1))):
                df = fac(mid + probe) - fac(mid)
                if abs(df) > 1.0e-9:
                    other = Vector((0.1, 0.0)) if probe.y else Vector((0.0, 0.1))
                    dg = fac(mid + other) - fac(mid)
                    # mid + other - probe * dg / df keeps fac constant.
                    band_uv = other - probe * (dg / df)
                    break
            assert band_uv is not None
            band = ex * band_uv.x + ey * band_uv.y
            cosine = abs(line.normalized().dot(band.normalized()))
            assert cosine < 1.0e-4, (rotation, cosine)
            # Dragging the ends back to where they are changes nothing.
            before = (rig.fbp_gradient_rotation, rig.fbp_gradient_scale_x, rig.fbp_gradient_scale_y)
            overlay.apply_color_plane_endpoints(rig, uv_0, uv_1)
            after = (rig.fbp_gradient_rotation, rig.fbp_gradient_scale_x, rig.fbp_gradient_scale_y)
            delta = (before[0] - after[0] + 180.0) % 360.0 - 180.0
            assert abs(delta) < 1.0e-3 and abs(before[1] - after[1]) < 1.0e-4 and abs(before[2] - after[2]) < 1.0e-4, (before, after)
            checked += 1
        # A 45 degree line on screen gives bands at 45 degrees on screen.
        lx, ly = 1.0 / ex.length, 1.0 / ey.length
        end = Vector((0.5 + 0.3 * lx, 0.5 + 0.3 * ly))
        overlay.apply_color_plane_endpoints(rig, Vector((0.5, 0.5)), end)
        assert abs(fac(Vector((0.5, 0.5)))) < 1.0e-4
        assert abs(fac(end) - 1.0) < 1.0e-4
        along_band = Vector((0.5 + 0.1 * lx, 0.5 - 0.1 * ly))
        assert abs(fac(along_band) - fac(Vector((0.5, 0.5)))) < 1.0e-4
    finally:
        for obj in owned:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return f"{checked} angles perpendicular on a {ex.length:.2f}x{ey.length:.2f} plane"


def test_color_plane_color_reaches_render_source(_module):
    """Changing a Color Plane's color updates the linked source the render uses.

    The effect pipeline links ``FBP_Procedural_Color_Source`` into the shader,
    so a white plane recoloured black used to keep rendering white.
    """
    procedural = importlib.import_module(f"{PACKAGE}.operator_procedural")
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    scene = bpy.context.scene
    previous = tuple(scene.fbp_color_plane_color)
    scene.fbp_color_plane_color = (1.0, 1.0, 1.0, 1.0)
    rig = procedural.fbp_create_color_plane(bpy.context, "CUSTOM")
    owned = [rig, *rig.children_recursive]
    try:
        checked = []
        for emission in (True, False):
            rig.fbp_color_plane_emission = emission
            for color in ((0.0, 0.0, 0.0, 1.0), (0.8, 0.1, 0.2, 1.0), (0.0, 0.0, 0.0, 0.5)):
                rig.fbp_color_plane_color = color
                mat = rig.fbp_plane_target.data.materials[0]
                source = mat.node_tree.nodes.get("FBP_Procedural_Color_Source")
                assert source is not None, "effect color source missing"
                got = tuple(source.outputs[0].default_value)
                assert all(abs(a - b) < 1.0e-5 for a, b in zip(got, color, strict=True)), (emission, color, got)
                alpha = mat.node_tree.nodes.get("FBP_Procedural_Alpha_Source")
                if alpha is not None:
                    assert abs(alpha.outputs[0].default_value - color[3]) < 1.0e-5, (emission, color)
                checked.append(color)
        # A file saved with a stale source heals when the effect chain resolves it.
        rig.fbp_color_plane_color = (0.0, 0.0, 0.0, 1.0)
        mat = rig.fbp_plane_target.data.materials[0]
        source = mat.node_tree.nodes["FBP_Procedural_Color_Source"]
        source.outputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
        geo._fbp_procedural_color_source(mat)
        assert tuple(source.outputs[0].default_value)[:3] == (0.0, 0.0, 0.0)
    finally:
        scene.fbp_color_plane_color = previous
        for obj in owned:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    return f"{len(checked)} colors reached the render source"


def test_color_plane_opacity_static_and_keyframed(_module):
    """Standing check: Color Plane Opacity works in renders, static and keyframed.

    Covers Solid (Emission and Principled) and Gradient planes: a static 50%,
    a colour change after it, keyframes set with the slider, keyframes added
    without the slider (bound by the depsgraph observer) and keys removed.
    """
    from types import SimpleNamespace
    _skip_unless_cycles_render()
    procedural = importlib.import_module(f"{PACKAGE}.operator_procedural")
    materials = importlib.import_module(f"{PACKAGE}.materials")
    runtime = importlib.import_module(f"{PACKAGE}.runtime")
    scene = bpy.context.scene
    previous_color = tuple(scene.fbp_color_plane_color)
    previous_frame = int(scene.frame_current)
    previous_cursor = tuple(scene.cursor.location)
    checked = []

    def near(value, target, tolerance=0.2):
        return abs(float(value) - float(target)) <= tolerance

    try:
        scene.cursor.location = (0.0, 0.0, 0.0)
        for kind, emission in (("CUSTOM", True), ("CUSTOM", False), ("GRADIENT", True)):
            scene.fbp_color_plane_color = (0.0, 0.0, 0.0, 1.0)
            scene.frame_set(1)
            rig = procedural.fbp_create_color_plane(bpy.context, kind)
            rig.fbp_color_plane_emission = emission
            label = f"{kind}/{'emission' if emission else 'principled'}"
            with _cycles_center_renderer(f"FBP Opacity {kind} {int(emission)}", [rig, *rig.children_recursive]) as render_center:
                scene.cycles.samples = 32
                assert near(render_center()[3], 1.0, 0.05), (label, "opaque")
                rig.fbp_opacity = 0.5
                assert near(render_center()[3], 0.5), (label, "static 50%")
                if kind == "CUSTOM":
                    rig.fbp_color_plane_color = (0.2, 0.4, 0.9, 1.0)
                    assert near(render_center()[3], 0.5), (label, "50% after colour change")
                # Keyframes set with the slider.
                scene.frame_set(1)
                rig.fbp_opacity = 0.0
                rig.keyframe_insert("fbp_opacity", frame=1)
                scene.frame_set(11)
                rig.fbp_opacity = 1.0
                rig.keyframe_insert("fbp_opacity", frame=11)
                for frame, target, tolerance in ((1, 0.0, 0.05), (6, 0.5, 0.2), (11, 1.0, 0.05)):
                    scene.frame_set(frame)
                    alpha = render_center()[3]
                    assert near(alpha, target, tolerance), (label, frame, alpha)
                    material = rig.fbp_plane_target.data.materials[0]
                    assert near(material.diffuse_color[3], target, 0.05), (label, "Solid view", frame)
                if kind == "CUSTOM":
                    rig.fbp_color_plane_color = (0.9, 0.1, 0.1, 1.0)
                    scene.frame_set(6)
                    assert near(render_center()[3], 0.5), (label, "keyed after colour change")
                # Keys removed: back to a static value.
                rig.animation_data_clear()
                rig.fbp_opacity = 1.0
                scene.frame_set(1)
                assert near(render_center()[3], 1.0, 0.05), (label, "after removing keys")
                # Keys added without touching the slider (Dope Sheet, paste...).
                runtime.fbp_set_rna_property_silent(rig, "fbp_opacity", 0.0)
                rig.keyframe_insert("fbp_opacity", frame=1)
                runtime.fbp_set_rna_property_silent(rig, "fbp_opacity", 1.0)
                rig.keyframe_insert("fbp_opacity", frame=11)
                assert materials.fbp_color_plane_opacity_depsgraph_update(
                    scene, None, updates=(SimpleNamespace(id=rig),)
                ), (label, "observer missed new keys")
                materials._fbp_run_pending_opacity_bind()
                scene.frame_set(6)
                assert near(render_center()[3], 0.5), (label, "keys added without slider")
            checked.append(label)
    finally:
        scene.fbp_color_plane_color = previous_color
        scene.cursor.location = previous_cursor
        scene.frame_set(previous_frame)
    return ", ".join(checked)


def test_effect_panel_sections_and_hints(_module):
    """Auto sections match whole words; heavy effects explain what helps."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    groups = geo._FBP_EFFECT_UI_GROUPS

    def section_of(effect_id, prop_name):
        for title, _icon, names in groups.get(effect_id, ()):
            if prop_name in names:
                return title
        return ""

    # "triangle" holds "angle" and "directional" holds "direction".
    assert section_of("TRIANGLE_MASK", "fbp_triangle_mask_feather") == "Alpha / Mask"
    assert section_of("DIRECTIONAL_BLUR", "fbp_directional_blur_samples") == "Quality"
    assert section_of("GAUSSIAN_BLUR", "fbp_gaussian_blur_samples") == "Quality"
    # "wind" holds "w"; "matte" in the effect name is not a source.
    assert section_of("WIND_BENDER", "fbp_wind_pin_strength") == "Pinning"
    assert section_of("ALPHA_MATTE", "fbp_alpha_matte_factor") == "Alpha / Mask"
    # A lone mix factor joins the main section.
    assert section_of("WHITE_BALANCE", "fbp_white_balance_factor") == "Color / Tone"
    assert geo._fbp_auto_effect_ui_section("fbp_wind_strength", "Strength", {"wind"})[0] == "Shape / Mix"
    assert geo._fbp_auto_effect_ui_section("fbp_grain_w", "Animate (W)")[0] == "Motion / Random"

    blur = geo.fbp_effect_performance_hint("GAUSSIAN_BLUR")
    assert "Samples" in blur and "renders keep" not in blur, blur
    crystal = geo.fbp_effect_performance_hint("CRYSTAL")
    assert "Playback Subdivision" in crystal and "renders keep" in crystal, crystal
    assert geo.fbp_effect_performance_hint("FELT_FUZZ").startswith("Very heavy")

    rig = types.SimpleNamespace(fbp_text_matrix_viewport_rows=0, fbp_text_matrix_render_rows=12)
    assert geo._fbp_auto_rows_label(rig, "fbp_text_matrix_viewport_rows") == "Rows (Auto)"
    assert geo._fbp_auto_rows_label(rig, "fbp_text_matrix_render_rows") == "Rows"
    return "sections, hints and auto rows"


def test_mesh_effect_modifier_sections(_module):
    """A mesh effect's modifier groups its inputs and names its choices."""
    geo = importlib.import_module(f"{PACKAGE}.geometry_nodes")
    rig = _effect_stack_fixture_rig("FBP Modifier Sections")
    owned = [rig, *rig.children_recursive]
    try:
        assert geo.fbp_add_effect(rig, "CRYSTAL", select_object_mask_helper=False, inherit_active_group=False)
        _flush_fbp_safe_tasks()
        modifier = next(
            modifier
            for obj in (rig, *rig.children_recursive)
            for modifier in getattr(obj, "modifiers", ())
            if modifier.type == "NODES" and modifier.node_group
            and "Texture Type" in geo._fbp_interface_inputs(modifier.node_group)
        )
        interface = modifier.node_group.interface
        sockets = {
            item.name: item for item in interface.items_tree
            if item.item_type == "SOCKET" and item.in_out == "INPUT"
        }
        texture = sockets["Texture Type"]
        assert texture.parent.name == "Procedural Surface", texture.parent.name
        assert sockets["Subdivision"].parent.name == "Quality"
        assert sockets["Playback Subdivision"].parent.name == "Quality"
        assert texture.description.startswith("0 Voronoi, 1 Fractal Noise"), texture.description
        assert texture.max_value == 3
        rig.fbp_crystal_texture_type = "WAVE"
        importlib.import_module(f"{PACKAGE}.fbp_dirty").flush_dirty()
        _flush_fbp_safe_tasks()
        assert int(geo._fbp_modifier_input_get(modifier, texture.identifier)) == 2
    finally:
        for obj in owned:
            if obj.name in bpy.data.objects:
                bpy.data.objects.remove(obj, do_unlink=True)
    return "sections and choices on the Crystal modifier"


def test_icon_runtime_contract(_module):
    icons = importlib.import_module(f"{PACKAGE}.ui_icons")
    icons.unregister_custom_icons()
    icons.custom_icon_metrics(reset=True)
    assert icons.register_custom_icons()
    preload = icons.custom_icon_metrics()
    assert preload["preview_loads"] <= 12, preload
    assert preload["logical_cache_entries"] <= 12, preload
    assert icons._registered_icon_key("layer.visible_on") == "HIDE_OFF"

    before_loads = int(preload["preview_loads"])
    values = tuple(
        icons.effect_custom_icon_value(effect_id)
        for effect_id in ("GP_MASK_SLOT_2", "GP_MASK_SLOT_3", "GP_MASK_SLOT_4")
    )
    after = icons.custom_icon_metrics()
    if any(values):
        assert len(set(values)) == 1, values
        assert int(after["preview_loads"]) - before_loads == 1, (preload, after)
        assert int(after["path_alias_hits"]) >= 2, after
    return {
        "preloaded": preload["preview_loads"],
        "duplicate_alias_ids": values,
        "alias_hits": after["path_alias_hits"],
        "filesystem_checks": after["filesystem_checks"],
    }


def test_icon_rebuild_skips_thumbnail_cache(_module):
    """A PNG Blender could not read once must still draw, not a blank button."""
    icons = importlib.import_module(f"{PACKAGE}.ui_icons")
    import bpy.utils.previews

    path = icons._fbp_existing_icon_path("floating_timeline")
    assert path, "Scrub Bar icon file is missing"
    pcoll = bpy.utils.previews.new()
    try:
        broken = pcoll.load("broken", path + ".missing.png", "IMAGE")
        assert not icons._fbp_preview_has_pixels(broken)
        assert icons._fbp_rebuild_preview_from_file(pcoll, "scrub", path)
        rebuilt = pcoll["scrub"]
        assert tuple(rebuilt.icon_size) == (32, 32), tuple(rebuilt.icon_size)
        assert icons._fbp_preview_has_pixels(rebuilt)
        packed = [value & 0xFFFFFFFF for value in rebuilt.icon_pixels]
        alphas = [value >> 24 for value in packed]
        assert max(alphas) == 255, max(alphas)
        # Premultiplied: colour never exceeds alpha.
        assert all(((value >> shift) & 0xFF) <= (value >> 24) for value in packed for shift in (0, 8, 16))
        reference = pcoll.load("reference", path, "IMAGE")
        if icons._fbp_preview_has_pixels(reference):
            expected = [value & 0xFFFFFFFF for value in reference.icon_pixels]
            worst = max(
                abs(((a >> shift) & 0xFF) - ((b >> shift) & 0xFF))
                for a, b in zip(packed, expected)
                for shift in (0, 8, 16, 24)
            )
            assert worst <= 2, worst
    finally:
        bpy.utils.previews.remove(pcoll)
    return "Scrub Bar icon rebuilt from the PNG"


def _redraw_all(iterations=1):
    for window in tuple(bpy.context.window_manager.windows):
        for area in tuple(window.screen.areas):
            area.tag_redraw()
    if bpy.ops.wm.redraw_timer.poll():
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=max(1, int(iterations)))


def _prepare_view3d_sidebars():
    count = 0
    for window in tuple(bpy.context.window_manager.windows):
        for area in tuple(window.screen.areas):
            if area.type != "VIEW_3D":
                continue
            try:
                area.spaces.active.show_region_ui = True
            except Exception:
                pass
            area.tag_redraw()
            count += 1
    return count


def test_interactive_layer_tree_gp(_module):
    if bpy.app.background:
        raise SkipTest("Interactive UI required")
    layers = importlib.import_module(f"{PACKAGE}.layers")
    ui_layout = importlib.import_module(f"{PACKAGE}.ui_layout")
    scene = bpy.context.scene
    view_count = _prepare_view3d_sidebars()
    if not view_count:
        raise SkipTest("No View3D area available for sidebar redraw stress")

    root = layers.get_or_create_child_collection(scene.collection, "FBP UI Stress Root")
    children = []
    for index in range(20):
        parent = root if index < 10 else children[index - 10]
        child = layers.get_or_create_child_collection(parent, f"FBP UI Child {index:02d}")
        children.append(child)

    result = bpy.ops.fbp.add_grease_pencil_canvas(
        "EXEC_DEFAULT",
        canvas_name="FBP GP Stress",
        owner_name="__FREE__",
        enter_draw_mode=False,
    )
    assert "FINISHED" in result, result
    canvas = bpy.context.object
    ui_layout.fbp_refresh_layer_tree_rows(bpy.context)
    _redraw_all(2)
    preview_result = bpy.ops.fbp.copy_preview_diagnostics("EXEC_DEFAULT")
    assert "FINISHED" in preview_result, preview_result
    assert "Preview Feature Diagnostics" in bpy.context.window_manager.clipboard

    for index in range(300):
        scene.frame_set((index % 48) + 1)
        canvas.hide_viewport = bool(index & 1)
        canvas.hide_viewport = False
        child = children[index % len(children)]
        child.fbp_collapsed = bool(index & 1)
        if index % 5 == 0:
            child.hide_viewport = not child.hide_viewport
        if index % 10 == 0:
            ui_layout.fbp_schedule_layer_tree_rebuild(bpy.context, force=True)
        _redraw_all(1)
    return "300 View3D sidebar redraw cycles with GP and nested managed collections"


def test_interactive_generation_lock_windows(_module):
    if bpy.app.background:
        raise SkipTest("Interactive UI required")
    coordinator = importlib.import_module(f"{PACKAGE}.generation_transaction")
    original_window = bpy.context.window
    if len(bpy.context.window_manager.windows) < 2 and bpy.ops.screen.userpref_show.poll():
        bpy.ops.screen.userpref_show("INVOKE_DEFAULT")
        _redraw_all(2)
    other_window = next(
        (window for window in bpy.context.window_manager.windows if window != original_window),
        None,
    )
    if other_window is None:
        raise SkipTest("Blender did not expose a second interactive window")

    owner, refusal = coordinator.acquire_generation(
        bpy.context,
        operator_id="fbp.generate_multiplane",
        mode="Window A Multiplane",
    )
    assert owner is not None, refusal
    try:
        with bpy.context.temp_override(window=other_window):
            same_blocked, same_reason = coordinator.acquire_generation(
                bpy.context,
                operator_id="fbp.generate_multiplane",
                mode="Window B Multiplane",
            )
            blocked, blocked_reason = coordinator.acquire_generation(
                bpy.context,
                operator_id="fbp.import_sequence",
                mode="Window B Sequence",
            )
        assert same_blocked is None, same_blocked
        assert "Window A Multiplane" in same_reason, same_reason
        assert blocked is None, blocked
        assert "Window A Multiplane" in blocked_reason, blocked_reason
        assert coordinator.active_generation_snapshot()["window_pointer"] == owner.window_pointer
    finally:
        rollback = coordinator.retire_active_generation(
            bpy.context,
            reason="interactive two-window regression",
            rollback=True,
        )
    assert rollback["verified"], rollback
    assert coordinator.active_generation_snapshot() == {}
    return {
        "windows": len(bpy.context.window_manager.windows),
        "same_operator_refused": True,
        "different_operator_refused": True,
        "blocked_job_never_became_owner": True,
        "owner_continued": True,
        "rollback_verified": True,
    }


def test_interactive_scrub_header_contract(_module):
    """Keep the native header draw intact while using its centered lane."""
    if bpy.app.background:
        raise SkipTest("Interactive UI required")
    header = bpy.types.VIEW3D_HT_header
    assert not bool(getattr(header.draw, "_fbp_scrub_header_patch", False))
    callbacks = [callback for callback in header.draw._draw_funcs
                 if bool(getattr(callback, "_fbp_scrub_center_patch", False))]
    assert len(callbacks) == 1
    assert callable(callbacks[0]._fbp_original_draw)
    viewports = []
    for window in tuple(bpy.context.window_manager.windows):
        screen = getattr(window, "screen", None)
        for area in tuple(getattr(screen, "areas", ()) or ()):
            if area.type != "VIEW_3D":
                continue
            headers = [
                (int(region.width), int(region.height))
                for region in area.regions
                if region.type == "HEADER"
            ]
            assert headers, "View3D has no header region"
            assert all(width > 0 and height >= 20 for width, height in headers), headers
            viewports.append(headers)
    assert viewports, "Interactive test has no View3D area"
    return {
        "native_draw_preserved": True,
        "centered_first_spacer_hook": True,
        "viewports": len(viewports),
    }


def test_interactive_reload_and_splash(module):
    if bpy.app.background:
        raise SkipTest("Interactive UI required")
    feedback = importlib.import_module(f"{PACKAGE}.feedback")
    prefs = feedback._preferences()
    if prefs is None:
        # Direct-source registration does not create an enabled extension entry
        # in Preferences. A primitive stand-in still exercises window selection,
        # scheduling and the native Preferences dialog path without RNA capture.
        class TestPreferences:
            whats_new_enabled = True
            whats_new_last_seen_version = PREVIOUS_RELEASE

        prefs = TestPreferences()
        feedback._preferences = lambda _context=None: prefs
    else:
        prefs.whats_new_enabled = True
        prefs.whats_new_last_seen_version = PREVIOUS_RELEASE

    before_windows = tuple(bpy.context.window_manager.windows)
    before = len(before_windows)
    if bpy.ops.screen.userpref_show.poll():
        bpy.ops.screen.userpref_show("INVOKE_DEFAULT")
        _redraw_all(2)
    preference_windows = []
    for window in tuple(bpy.context.window_manager.windows):
        screen = getattr(window, "screen", None)
        areas = tuple(getattr(screen, "areas", ()) or ()) if screen else ()
        preference_area = next(
            (area for area in areas if str(getattr(area, "type", "")) == "PREFERENCES"),
            None,
        )
        if preference_area is not None:
            preference_windows.append((window, screen, preference_area))
    # Blender may create a new temporary window or reuse an existing secondary
    # window for Preferences. Either is a valid update path; it is safe to close
    # the Preferences owner here as long as another Blender window remains.
    dedicated_preferences = (
        preference_windows
        if len(tuple(bpy.context.window_manager.windows)) > 1
        else []
    )
    if not dedicated_preferences:
        raise SkipTest("Could not open a dedicated Preferences window")

    # Earlier Undo tests run in this same synchronous timer callback and have
    # no idle beat to release their guards. Begin the update scenario with a
    # clean runtime, just as an extension enable does in ordinary Blender UI.
    module.unregister()
    module.register()
    # Simulate an update notice that is already waiting in Preferences before
    # a second reload. That pending notice must survive scheduler teardown.
    feedback._FBP_AUTO_PROMPT_RELEASE = ""
    feedback._FBP_AUTO_PROMPT_DEADLINE = 0.0
    assert feedback.fbp_schedule_whats_new_prompt(delay=0.05)
    assert feedback._try_show_whats_new_prompt() == feedback.FBP_AUTO_PROMPT_PREFERENCES_POLL_SECONDS
    module.unregister()
    module.register()
    test_interactive_scrub_header_contract(module)
    feedback = importlib.import_module(f"{PACKAGE}.feedback")
    safe_tasks = importlib.import_module(f"{PACKAGE}.safe_tasks")
    scheduled = feedback.fbp_schedule_whats_new_prompt(delay=0.05)
    if not scheduled and safe_tasks.scheduled_task_pending("fbp_whats_new_prompt"):
        # feedback.register() already claimed and queued the single automatic
        # prompt during module.register(). Accelerate that existing request for
        # the interactive runner instead of treating the intended deduplication
        # result as a scheduling failure.
        scheduled = safe_tasks.schedule_once(
            "fbp_whats_new_prompt",
            feedback._try_show_whats_new_prompt,
            first_interval=0.05,
        )
    assert scheduled, "What's New prompt was not scheduled after update"
    pending_retry = feedback._try_show_whats_new_prompt()
    assert pending_retry == feedback.FBP_AUTO_PROMPT_PREFERENCES_POLL_SECONDS
    assert feedback._ACTIVE_GPU_POPUP is None, "Automatic popup interrupted Preferences"
    assert prefs.whats_new_last_seen_version == PREVIOUS_RELEASE

    for window, screen, area in dedicated_preferences:
        region = next(
            (item for item in tuple(getattr(area, "regions", ()) or ())
             if str(getattr(item, "type", "")) == "WINDOW"),
            None,
        )
        override = {"window": window, "area": area}
        if region is not None:
            override["region"] = region
        with bpy.context.temp_override(**override):
            assert bpy.ops.wm.window_close.poll(), "Preferences window cannot be closed"
            bpy.ops.wm.window_close()

    # This test itself runs inside a Blender timer callback, so sleeping here
    # would prevent the shared scheduler from advancing. Execute its payload
    # synchronously after the actual Preferences window has closed.
    post_close_retry = feedback._try_show_whats_new_prompt()
    assert post_close_retry is None, post_close_retry
    assert feedback._ACTIVE_GPU_POPUP is not None, "Popup did not appear after closing Preferences"
    assert not feedback.fbp_schedule_whats_new_prompt(), "Already presented popup was requeued"
    after = len(bpy.context.window_manager.windows)
    feedback.quiesce_feedback_runtime()
    return {
        "scheduled": True,
        "deferred_while_preferences_open": True,
        "pending_notice_survived_reload": True,
        "shown_after_preferences_closed": True,
        "windows_before": before,
        "windows_after": after,
    }


def finish(module):
    cleanup_error = ""
    try:
        if module is not None:
            module.unregister()
    except Exception as exc:
        cleanup_error = f"{type(exc).__name__}: {exc}"
    failures = [item for item in RESULTS if item["status"] == "FAIL"]
    payload = {
        "suite": SUITE,
        "run_id": RUN_ID,
        "blender": bpy.app.version_string,
        "addon_release": RELEASE_VERSION,
        "results": RESULTS,
        "passed": not failures and not cleanup_error,
        "failed": len(failures),
        "skipped": sum(item["status"] == "SKIP" for item in RESULTS),
        "cleanup_error": cleanup_error,
        "workdir": str(WORKDIR),
    }
    _write_json_atomic(REPORT, payload)
    if os.environ.get("FBP_TEST_NO_QUIT", "") != "1":
        bpy.ops.wm.quit_blender()


def run_background():
    reset_file()
    record("blender_version", test_version)
    holder = {}

    def reg():
        holder["m"], detail = test_register_cycles()
        return detail

    record("register_unregister_reload", reg)
    module = holder.get("m")
    if module:
        tests = (
            ("release_metadata_sync", test_release_sync),
            ("feedback_update_popup_contract", test_feedback_update_popup_contract),
            ("control_panel_and_camera_contract", test_control_panel_and_camera_contract),
            ("camera_output_format", test_camera_output_format),
            ("camera_pixels_and_presets", test_camera_pixels_and_presets),
            ("effect_evolution_handler_lifecycle", test_effect_evolution_handler_lifecycle),
            ("registration_failure_transaction", test_registration_failure_transaction),
            ("generation_timer_deadline", test_generation_timer_deadline),
            ("generation_progress_and_rollback", test_generation_progress_and_rollback),
            ("incremental_generation_owner_contract", test_incremental_generation_owner_contract),
            ("incremental_progress_owner_contract", test_incremental_progress_owner_contract),
            ("fast_import_preserves_global_undo", test_fast_import_preserves_global_undo),
            ("incremental_user_state_rollback", test_incremental_user_state_rollback),
            ("incremental_lifecycle_and_deep_rollback", test_incremental_lifecycle_and_deep_rollback),
            ("synchronous_media_generation", test_synchronous_media_generation),
            ("scheduler_rna_capture_guard", test_scheduler_rna_capture),
            ("collections_and_layer_tree", test_collections),
            ("undo_redo", test_undo_redo),
            ("scrub_bar_regressions", test_scrub_bar_regressions),
            ("gp_effect_support", test_gp_support),
            ("gp_runtime_cache_cleanup", test_gp_runtime_cache_cleanup),
            ("felt_fuzz_canonical_contract", test_felt_fuzz_canonical_contract),
            ("effect_stack_reorder_contract", test_effect_stack_reorder_contract),
            ("effect_mixed_stack_contract", test_effect_mixed_stack_contract),
            ("effect_node_views_contract", test_effect_node_views_contract),
            ("effect_mixed_stack_keyed_composites", test_effect_mixed_stack_keyed_composites),
            ("effect_stack_evaluation_order", test_effect_stack_evaluation_order),
            ("effect_render_visibility_contract", test_effect_render_visibility_contract),
            ("effect_render_visibility_cycles", test_effect_render_visibility_cycles),
            ("remesh_effects_keep_image_material", test_remesh_effects_keep_image_material),
            ("effect_global_mask_hide_cycles", test_effect_global_mask_hide_cycles),
            ("effect_bake_cycles", test_effect_bake_cycles),
            ("effect_bake_straight_alpha", test_effect_bake_straight_alpha),
            ("effect_bake_eevee_camera", test_effect_bake_eevee_camera),
            ("effect_bake_switch_off", test_effect_bake_switch_off),
            ("effect_family_variant_keeps_position", test_effect_family_variant_keeps_position),
            ("effect_duplicate_placement", test_effect_duplicate_placement),
            ("effect_remove_masked_uv_instance", test_effect_remove_masked_uv_instance),
            ("effect_controls_roundtrip", test_effect_controls_roundtrip),
            ("gradient_handles_cycles", test_gradient_handles_cycles),
            ("lattice_poses_contract", test_lattice_poses_contract),
            ("lattice_pins_contract", test_lattice_pins_contract),
            ("lattice_pin_names_contract", test_lattice_pin_names_contract),
            ("pose_mode_shows_effect_handles", test_pose_mode_shows_effect_handles),
            ("lattice_types_contract", test_lattice_types_contract),
            ("effect_operator_cleanup_contract", test_effect_operator_cleanup_contract),
            ("effect_stack_copy_preset_fidelity", test_effect_stack_copy_preset_fidelity),
            ("audited_operator_tooltips", test_audited_operator_tooltips),
            ("preview_scope_policy", test_preview_scope_policy),
            ("irreversible_action_contracts", test_irreversible_action_contracts),
            ("generic_mesh_matrix", test_generic_mesh_matrix),
            ("generic_mesh_topology_profiles", test_generic_mesh_topology_profiles),
            ("generic_mesh_group_contracts", test_generic_mesh_supported_group_contracts),
            ("generic_mesh_artist_modifier_preservation", test_generic_mesh_apply),
            ("compositor_artist_graph", test_compositor),
            ("compositor_scene_copy_isolation", test_compositor_scene_copy_isolation),
            ("compositor_refresh_contract", test_compositor_refresh_contract),
            ("compositor_off_restores_render_setup", test_compositor_off_restores_render_setup),
            ("drop_import_camera_modes", test_drop_import_camera_modes),
            ("render_checked_popup_contract", test_render_checked_popup_contract),
            ("frame_stack_samples_earlier_frames", test_frame_stack_samples_earlier_frames),
            ("playback_light_and_native_sample_timing", test_playback_light_and_native_sample_timing),
            ("knit_crochet_stitches", test_knit_crochet_stitches),
            ("effect_audit_fixes_contract", test_effect_audit_fixes_contract),
            ("effect_audit_followup_contract", test_effect_audit_followup_contract),
            ("effect_review_fixes_contract", test_effect_review_fixes_contract),
            ("blur_spiral_and_frame_stack_fallback", test_blur_spiral_and_frame_stack_fallback),
            ("composite_materials_skip_static_frames", test_composite_materials_skip_static_frames),
            ("rigless_gesture_select_dense_mesh", test_rigless_gesture_select_dense_mesh),
            ("rig_styles_and_perfect_shape", test_rig_styles_and_perfect_shape),
            ("blur_samples_skip_disabled_taps", test_blur_samples_skip_disabled_taps),
            ("ui_draw_pass_contract", test_ui_draw_pass_contract),
            ("frame_path_lookup_contract", test_frame_path_lookup_contract),
            ("playback_buttons_contract", test_playback_buttons_contract),
            ("playback_cache_contract", test_playback_cache_contract),
            ("color_key_merges_chroma_key", test_color_key_merges_chroma_key),
            ("print_paint_and_edge_distance_cycles", test_print_paint_and_edge_distance_cycles),
            ("toon_boom_contract", test_toon_boom_contract),
            ("projector_contract", test_projector_contract),
            ("performance_profile_contract", test_performance_profile_contract),
            ("gizmo_fit_keeps_dragged_gizmo", test_gizmo_fit_keeps_dragged_gizmo),
            ("gp_flat_influence", test_gp_flat_influence),
            ("color_plane_gradient_line_perpendicular", test_color_plane_gradient_line_perpendicular),
            ("color_plane_color_reaches_render_source", test_color_plane_color_reaches_render_source),
            ("color_plane_opacity_static_and_keyframed", test_color_plane_opacity_static_and_keyframed),
            ("effect_panel_sections_and_hints", test_effect_panel_sections_and_hints),
            ("mesh_effect_modifier_sections", test_mesh_effect_modifier_sections),
            ("icon_runtime_contract", test_icon_runtime_contract),
            ("icon_rebuild_skips_thumbnail_cache", test_icon_rebuild_skips_thumbnail_cache),
            ("layer_box_animated_orientation_guard", test_layer_box_animated_orientation_guard),
            ("blender_5x_compat_helpers", test_blender_5x_compat_helpers),
            ("save_reopen", test_save_reopen),
            ("tiny_render", test_tiny_render),
        )
        # FBP_TEST_ONLY="name1,name2" runs just those tests (local debugging).
        only = {item.strip() for item in os.environ.get("FBP_TEST_ONLY", "").split(",") if item.strip()}
        for name, function in tests:
            if only and name not in only:
                continue
            record(name, lambda function=function: function(module))
    finish(module)


def run_interactive():
    reset_file()
    record("blender_version", test_version)
    holder = {}

    def reg():
        holder["m"] = import_addon(fresh=True)
        return "registered"

    record("register", reg)

    def delayed():
        module = holder.get("m")
        if module:
            record("undo_redo_20_cycles", lambda: test_undo_redo(module))
            record("icon_runtime_contract", lambda: test_icon_runtime_contract(module))
            record("generation_lock_two_windows", lambda: test_interactive_generation_lock_windows(module))
            record("scrub_header_native_center_contract", lambda: test_interactive_scrub_header_contract(module))
            record("layer_tree_gp_redraw_stress", lambda: test_interactive_layer_tree_gp(module))
            record("preferences_reload_and_splash", lambda: test_interactive_reload_and_splash(module))
        finish(module)
        return None

    bpy.app.timers.register(delayed, first_interval=0.75)


run_interactive() if SUITE == "interactive" else run_background()
