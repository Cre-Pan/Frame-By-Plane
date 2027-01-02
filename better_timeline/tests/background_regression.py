"""Better Timeline background checks (no window needed).

    blender -b --factory-startup --python-exit-code 1 \
        --python better_timeline/tests/background_regression.py

Needs Better Timeline installed as an extension in the user_default
repository (``blender --command extension install-file -r user_default -e ZIP``)
or BTL_TEST_PACKAGE naming the module.

* Scrub Bar math, bookmarks, onion range, header hook (ported from Frame By Plane);
* playback buttons wrapper and its Show switches;
* Apply Stepped turns a Stepped modifier into constant keys;
* the add-on enables, disables and enables again with nothing left behind;
* settings saved by Frame By Plane are imported once.
"""

import importlib
import math
import os
import sys
import traceback
from pathlib import Path

import addon_utils
import bpy

PACKAGE = os.environ.get("BTL_TEST_PACKAGE", "bl_ext.user_default.better_timeline")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
assert PACKAGE in bpy.context.preferences.addons, "Better Timeline is not installed"


def test_scrub_bar_regressions():
    scrub = importlib.import_module(f"{PACKAGE}.scrub_bar")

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
    assert scrub.BTL_OT_TimelineHoldScrub in scrub._classes

    # While drawing, the bar shows only the active layer's keys.
    layered_data = bpy.data.grease_pencils.new("BTL Scrub Layers")
    layered = bpy.data.objects.new("BTL Scrub Layers", layered_data)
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
    assert not bool(getattr(native_header_draw, "_btl_scrub_header_patch", False))
    from bl_ui import space_view3d as native_view3d

    native_gp_layer_draw = getattr(
        native_view3d.draw_topbar_grease_pencil_layer_panel,
        "_btl_original_draw",
        native_view3d.draw_topbar_grease_pencil_layer_panel,
    )
    scrub._unregister_header()
    assert bpy.types.VIEW3D_HT_header.draw is native_header_draw
    assert native_view3d.draw_topbar_grease_pencil_layer_panel is native_gp_layer_draw
    scrub._register_header()
    assert bpy.types.VIEW3D_HT_header.draw is native_header_draw
    assert native_view3d.draw_topbar_grease_pencil_layer_panel is native_gp_layer_draw
    assert sum(bool(getattr(callback, "_btl_scrub_center_patch", False))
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

    icon_path = Path(scrub.__file__).resolve().parent / "icons" / "floating_timeline.png"
    assert icon_path.is_file(), icon_path
    return {
        "magnet_outer_offset": outer,
        "direct_scrub_factor": direct,
        "range_50": scrub.scrub_display_range(RangeScene(), 50, 50),
    }

def test_playback_buttons_contract():
    """Show Buttons switches hide transport buttons in Blender's own header."""
    import importlib as _importlib
    from types import SimpleNamespace

    buttons = importlib.import_module(f"{PACKAGE}.playback_buttons")
    preferences = importlib.import_module(f"{PACKAGE}.preferences")
    rna = preferences.BTL_AddonPreferences.bl_rna.properties
    names = [prop for prop, _idname in buttons.BTL_PLAYBACK_BUTTON_PREFS]
    assert [rna[name].default for name in names] == [True, False, False]
    assert rna["playback_show_play_reverse"].default is True
    # Direct-source registration has no enabled extension entry in Preferences.
    prefs = SimpleNamespace(playback_show_play_reverse=True, **{name: False for name in names})
    original_get_prefs = buttons.get_addon_preferences
    buttons.get_addon_preferences = lambda _context=None: prefs
    for module_name in ("space_time", "space_dopesheet", "space_graph", "space_nla", "space_sequencer"):
        module = _importlib.import_module(f"bl_ui.{module_name}")
        assert getattr(module.playback_controls, "_btl_original", None) is not None, module_name
    panel = next(
        getattr(bpy.types, name) for name in ("TIME_PT_playback_options", "TIME_PT_jump")
        if getattr(bpy.types, name, None) is not None
    )
    assert buttons.btl_draw_playback_button_options in getattr(panel.draw, "_draw_funcs", ()), panel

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
        picks = [call for call in calls if call[0] == "btl.set_range_to_current_frame"]
        assert picks == [("btl.set_range_to_current_frame", "PASTEDOWN")] * 2, calls
    finally:
        buttons.get_addon_preferences = original_get_prefs

    saved = (scene.frame_current, scene.frame_start, scene.frame_end, scene.use_preview_range,
             scene.frame_preview_start, scene.frame_preview_end)
    try:
        scene.use_preview_range = False
        scene.frame_start, scene.frame_end = 1, 100
        scene.frame_set(40)
        assert bpy.ops.btl.set_range_to_current_frame(end=False) == {"FINISHED"}
        assert (scene.frame_start, scene.frame_end) == (40, 100)
        scene.frame_set(60)
        assert bpy.ops.btl.set_range_to_current_frame(end=True) == {"FINISHED"}
        assert (scene.frame_start, scene.frame_end) == (40, 60)
        scene.frame_set(20)
        assert bpy.ops.btl.set_range_to_current_frame(end=True) == {"FINISHED"}
        assert (scene.frame_start, scene.frame_end) == (20, 20)
        scene.use_preview_range = True
        scene.frame_preview_start, scene.frame_preview_end = 1, 50
        scene.frame_set(30)
        assert bpy.ops.btl.set_range_to_current_frame(end=False) == {"FINISHED"}
        assert (scene.frame_preview_start, scene.frame_preview_end) == (30, 50)
        assert (scene.frame_start, scene.frame_end) == (20, 20)
    finally:
        scene.frame_start, scene.frame_end = saved[1], saved[2]
        scene.use_preview_range = saved[3]
        scene.frame_preview_start, scene.frame_preview_end = saved[4], saved[5]
        scene.frame_set(saved[0])



# -- Apply Stepped (ported from Frame By Plane PR #147) ----------------------------

from bpy_extras import anim_utils

stepped = importlib.import_module(f"{PACKAGE}.graph_stepped_apply")
FAILURES = []


def _check(name, condition, detail=""):
    print(("[PASS] " if condition else "[FAIL] ") + name + (f"  {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def _fcurves(obj):
    adt = obj.animation_data
    return anim_utils.action_get_channelbag_for_slot(adt.action, adt.action_slot).fcurves


def _make_object(name, keys, index=0):
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    for frame, value in keys:
        obj.location[index] = value
        obj.keyframe_insert("location", index=index, frame=frame)
    fcurve = next(fc for fc in _fcurves(obj) if fc.data_path == "location" and fc.array_index == index)
    return obj, fcurve


def _values(fcurve, first, last):
    return [fcurve.evaluate(float(frame)) for frame in range(first, last + 1)]


def _same(a, b, tol=1.0e-4):
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def case_basic():
    _obj, fc = _make_object("Basic", [(1, 0.0), (13, 12.0), (25, -3.0)])
    mod = fc.modifiers.new("STEPPED")
    mod.frame_step = 3.0
    before = _values(fc, -5, 35)
    count = stepped.apply_stepped_modifier(fc, mod, bpy.context.scene)
    after = _values(fc, -5, 35)
    _check("basic: same value on every frame", _same(before, after), f"{before} vs {after}")
    _check("basic: modifier removed", len(fc.modifiers) == 0)
    frames = [round(p.co.x, 3) for p in fc.keyframe_points]
    _check("basic: one key per step", frames == [1, 3, 6, 9, 12, 15, 18, 21, 24, 27], str(frames))
    _check("basic: constant interpolation", all(p.interpolation == "CONSTANT" for p in fc.keyframe_points))
    _check("basic: count returned", count == 10, str(count))
    fc.extrapolation = "LINEAR"
    _check("basic: last step holds with linear extrapolation", _same(_values(fc, 27, 40), [-3.0] * 14), str(_values(fc, 27, 40)))


def case_offset_limits():
    _obj, fc = _make_object("Limits", [(0, 0.0), (40, 40.0)])
    mod = fc.modifiers.new("STEPPED")
    mod.frame_step = 2.5
    mod.frame_offset = 1.0
    mod.use_frame_start = True
    mod.frame_start = 10
    mod.use_frame_end = True
    mod.frame_end = 30
    before = _values(fc, -2, 42)
    stepped.apply_stepped_modifier(fc, mod, bpy.context.scene)
    after = _values(fc, -2, 42)
    _check("limits: same value on every frame", _same(before, after), f"{before} vs {after}")
    _check("limits: keys outside the range kept", any(abs(p.co.x) < 1e-4 for p in fc.keyframe_points)
           and any(abs(p.co.x - 40) < 1e-4 for p in fc.keyframe_points))


def case_stack():
    _obj, fc = _make_object("Stack", [(1, 0.0), (30, 5.0)])
    noise = fc.modifiers.new("NOISE")
    noise.strength = 2.0
    mod = fc.modifiers.new("STEPPED")
    mod.frame_step = 4.0
    below = fc.modifiers.new("GENERATOR")
    below.mode = "POLYNOMIAL"
    below.use_additive = True
    below.coefficients = (1.0, 0.0)
    before = _values(fc, 1, 30)
    stepped.apply_stepped_modifier(fc, mod, bpy.context.scene)
    after = _values(fc, 1, 30)
    _check("stack: same value on every frame", _same(before, after), f"{before} vs {after}")
    _check("stack: only the modifier below stays", [m.type for m in fc.modifiers] == ["GENERATOR"],
           str([m.type for m in fc.modifiers]))



def case_several_curves():
    obj_a, fc_a = _make_object("SelA", [(1, 0.0), (20, 10.0)])
    obj_b, fc_b = _make_object("SelB", [(1, 5.0), (20, -5.0)], index=1)
    for fc in (fc_a, fc_b):
        fc.modifiers.new("STEPPED").frame_step = 2.0
        fc.select = True
    before = (_values(fc_a, 1, 20), _values(fc_b, 1, 20))
    curves = [fc_a, fc_b]
    count = 0
    for fc in curves:
        mod = stepped._stepped_modifiers(fc)[-1]
        count += stepped.apply_stepped_modifier(fc, mod, bpy.context.scene) or 0
    _check("all: both curves applied", not fc_a.modifiers and not fc_b.modifiers)
    _check("all: values kept", _same(before[0], _values(fc_a, 1, 20)) and _same(before[1], _values(fc_b, 1, 20)))


def case_registration():
    _check("operator registered", hasattr(bpy.types, "GRAPH_OT_btl_apply_stepped"))
    _check("panel registered", hasattr(bpy.types, "GRAPH_PT_btl_stepped_apply"))
    menu = bpy.types.GRAPH_MT_channel
    funcs = getattr(menu.draw, "_draw_funcs", ())
    _check("channel menu entry", any(getattr(f, "__name__", "") == "draw_channel_menu" for f in funcs))


# -- Settings imported from Frame By Plane -------------------------------------------

def case_migration():
    """Values saved by Frame By Plane are copied once; a FBP without them is skipped."""
    preferences = importlib.import_module(f"{PACKAGE}.preferences")
    own = bpy.context.preferences.addons[PACKAGE].preferences
    own.migrated_from_frame_by_plane = False
    own.gp_scrub_max_range = 50

    class FakeFrameByPlanePreferences(bpy.types.AddonPreferences):
        bl_idname = "frame_by_plane"
        gp_scrub_max_range: bpy.props.IntProperty(default=50)
        gp_scrub_position: bpy.props.EnumProperty(items=(("LEFT", "Left", ""), ("TOP", "Top", ""), ("BOTTOM", "Bottom", "")))
        playback_show_jump_keyframes: bpy.props.BoolProperty(default=False)
        gp_scrub_cursor_color: bpy.props.FloatVectorProperty(subtype="COLOR", size=3, default=(0.0, 0.0, 0.0))

    bpy.utils.register_class(FakeFrameByPlanePreferences)
    entry = bpy.context.preferences.addons.new()
    entry.module = "frame_by_plane"
    try:
        source = entry.preferences
        source.gp_scrub_max_range = 120
        source.gp_scrub_position = "BOTTOM"
        source.playback_show_jump_keyframes = True
        source.gp_scrub_cursor_color = (0.25, 0.5, 0.75)
        copied = preferences.migrate_from_frame_by_plane()
        _check("migration: copied", copied == 4, str(copied))
        _check("migration: int", own.gp_scrub_max_range == 120)
        _check("migration: enum", own.gp_scrub_position == "BOTTOM", own.gp_scrub_position)
        _check("migration: bool", own.playback_show_jump_keyframes is True)
        _check("migration: color", tuple(round(v, 3) for v in own.gp_scrub_cursor_color) == (0.25, 0.5, 0.75))
        own.gp_scrub_max_range = 77
        _check("migration: only once", preferences.migrate_from_frame_by_plane() == 0 and own.gp_scrub_max_range == 77)

        # A Frame By Plane that no longer defines these settings: nothing to copy.
        bpy.utils.unregister_class(FakeFrameByPlanePreferences)

        class FakeFrameByPlaneWithoutScrub(bpy.types.AddonPreferences):
            bl_idname = "frame_by_plane"
            interface_language: bpy.props.StringProperty()

        bpy.utils.register_class(FakeFrameByPlaneWithoutScrub)
        own.migrated_from_frame_by_plane = False
        copied = preferences.migrate_from_frame_by_plane()
        _check("migration: nothing to copy is fine", copied == 0 and own.gp_scrub_max_range == 77,
               f"{copied} {own.gp_scrub_max_range}")
        bpy.utils.unregister_class(FakeFrameByPlaneWithoutScrub)
    finally:
        bpy.context.preferences.addons.remove(entry)
        if hasattr(bpy.types, "FakeFrameByPlanePreferences"):
            bpy.utils.unregister_class(FakeFrameByPlanePreferences)


def case_translations():
    i18n = importlib.import_module(f"{PACKAGE}._shared.i18n")
    catalog = i18n._catalog("it")
    _check("translations: Italian catalog", catalog.get(("*", "Link Timelines")) == "Collega timeline")
    bpy.context.preferences.view.language = "it_IT"
    try:
        i18n.apply()
        translated = bpy.app.translations.pgettext_iface("Link Every Timeline")
        _check("translations: registered for Italian", translated == "Collega tutte le timeline", translated)
    finally:
        bpy.context.preferences.view.language = "en_US"
        i18n.apply()


def case_header_draw():
    """The Viewport header strip (pin, Return to Start, menu) and its popover draw."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ui_layout_stub import StubLayout

    scrub = importlib.import_module(f"{PACKAGE}.scrub_bar")

    class PanelProxy:
        def __init__(self, cls):
            object.__setattr__(self, "_cls", cls)
            object.__setattr__(self, "layout", StubLayout())

        def __getattr__(self, name):
            return getattr(object.__getattribute__(self, "_cls"), name)

    available = scrub._scrub_header_available
    scrub._scrub_header_available = lambda _context: True
    try:
        header = StubLayout()
        scrub._draw_scrub_header_control(header, bpy.context)
        _check("header strip: Return to Start toggle",
               any(call[0] == "prop" and call[1][1] == "gp_scrub_return_to_start" for call in header.calls))
        popover = scrub.BTL_PT_GreasePencilScrubSliderPopover
        proxy = PanelProxy(popover)
        popover.draw(proxy, bpy.context)
        _check("header popover draws", len(proxy.layout.calls) > 5, str(len(proxy.layout.calls)))
    finally:
        scrub._scrub_header_available = available


def case_lifecycle():
    """Disable and enable again: nothing of the add-on stays behind."""
    addon_utils.disable(PACKAGE)
    _check("disable: link property removed", not hasattr(bpy.types.WindowManager, "btl_link_timelines"))
    _check("disable: Apply Stepped removed", not hasattr(bpy.types, "GRAPH_OT_btl_apply_stepped"))
    _check("disable: preferences removed", not hasattr(bpy.types, "BTL_AddonPreferences"))
    from bl_ui import space_time
    _check("disable: playback controls restored", getattr(space_time.playback_controls, "_btl_original", None) is None)
    handlers = [h for h in bpy.app.handlers.frame_change_post if "better_timeline" in str(getattr(h, "__module__", ""))]
    _check("disable: handlers removed", not handlers, str(handlers))
    addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
    _check("enable again: link property", hasattr(bpy.types.WindowManager, "btl_link_timelines"))
    _check("enable again: Apply Stepped", hasattr(bpy.types, "GRAPH_OT_btl_apply_stepped"))
    handlers = [h for h in bpy.app.handlers.frame_change_post if "better_timeline" in str(getattr(h, "__module__", ""))]
    _check("enable again: one frame handler", len(handlers) == 1, str(handlers))


def test_playback_buttons_skip_frame_by_plane_wrapper():
    """A Frame By Plane 9 wrapper under ours is dropped, not wrapped (the
    "current frame" buttons came twice, then a stale one hid Start and End)."""
    import bl_ui.space_time as space_time

    buttons = importlib.import_module(f"{PACKAGE}.playback_buttons")
    native = buttons._native_playback_controls(space_time.playback_controls)
    assert not hasattr(native, "_btl_original") and not hasattr(native, "_fbp_original")

    def fbp9_wrapper(layout, context):
        raise RuntimeError("stale Frame By Plane wrapper drawn")

    fbp9_wrapper._fbp_original = native
    buttons._restore_playback_controls()
    try:
        for name in ("space_time", "space_dopesheet", "space_graph", "space_nla", "space_sequencer"):
            module = importlib.import_module(f"bl_ui.{name}")
            if hasattr(module, "playback_controls"):
                module.playback_controls = fbp9_wrapper
        buttons._patch_playback_controls()
        current = space_time.playback_controls
        assert getattr(current, "_btl_original", None) is native, current
    finally:
        buttons._restore_playback_controls()
        for name in ("space_time", "space_dopesheet", "space_graph", "space_nla", "space_sequencer"):
            module = importlib.import_module(f"bl_ui.{name}")
            if getattr(module, "playback_controls", None) is fbp9_wrapper:
                module.playback_controls = native
        buttons._patch_playback_controls()


def case_bookmark_deleted_next_to_marker():
    """Deleting a bookmark leaves another marker on its frame alone."""
    scrub = importlib.import_module(f"{PACKAGE}.scrub_bar")
    scene = bpy.data.scenes.new("Bookmarks")
    bookmark = scene.timeline_markers.new("\u2726 - Note", frame=10)
    scrub.reconcile_scrub_bookmarks(scene)
    scene.timeline_markers.new("Camera B", frame=10)
    scene.timeline_markers.remove(bookmark)
    records = scrub.scrub_bookmark_records(scene)
    names = [marker.name for marker in scene.timeline_markers]
    _check("bookmarks: a plain marker on the same frame stays plain", names == ["Camera B"] and not records, (names, records))
    bpy.data.scenes.remove(scene)


def case_scrub_clipboard_survives_undo():
    scrub = importlib.import_module(f"{PACKAGE}.scrub_bar")
    classes = (scrub.BTL_OT_CopyGreasePencilScrubKeyframes, scrub.BTL_OT_PasteGreasePencilScrubKeyframes)
    added = [cls for cls in classes if not cls.is_registered]
    for cls in added:
        bpy.utils.register_class(cls)
    try:
        data = bpy.data.grease_pencils.new("Clip")
        obj = bpy.data.objects.new("Clip", data)
        bpy.context.scene.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        for name in ("Clip A", "Clip B"):
            data.materials.append(bpy.data.materials.new(name))
        layer = data.layers.new("Lines")
        for number in (1, 5):
            frame = layer.frames.new(number)
            frame.drawing.add_strokes([number + 1])
            frame.drawing.strokes[0].material_index = 1
            frame.select = True
        materials = len(bpy.data.materials)
        bpy.ops.ed.undo_push(message="one")
        bpy.context.scene.frame_set(3)
        bpy.ops.ed.undo_push(message="two")
        _check("clipboard: copy", bpy.ops.btl.copy_grease_pencil_scrub_keyframes() == {"FINISHED"})
        for attempt in (20, 30):
            bpy.ops.ed.undo()
            bpy.context.scene.frame_set(attempt)
            _check("clipboard: paste after Undo", bpy.ops.btl.paste_grease_pencil_scrub_keyframes() == {"FINISHED"})
            layer = bpy.data.objects["Clip"].data.layers["Lines"]
            pasted = {
                frame.frame_number: (len(frame.drawing.strokes[0].points), frame.drawing.strokes[0].material_index)
                for frame in layer.frames if frame.frame_number >= 20
            }
            _check("clipboard: same drawings and materials", pasted == {attempt: (2, 1), attempt + 4: (6, 1)}, pasted)
            bpy.ops.ed.undo_push(message="pasted")
        _check("clipboard: no materials brought along", len(bpy.data.materials) == materials, len(bpy.data.materials))
        _check("clipboard: no library left", not any("btl_scrub" in library.name for library in bpy.data.libraries))
        path = scrub._SCRUB_FRAME_CLIPBOARD["path"]
        scrub._clear_scrub_frame_clipboard()
        _check("clipboard: its file is removed", bool(path) and not os.path.exists(path), path)
    finally:
        for cls in added:
            bpy.utils.unregister_class(cls)


def main():
    cases = (
        test_scrub_bar_regressions,
        test_playback_buttons_contract,
        test_playback_buttons_skip_frame_by_plane_wrapper,
        case_registration,
        case_basic,
        case_offset_limits,
        case_stack,
        case_several_curves,
        case_migration,
        case_translations,
        case_header_draw,
        case_bookmark_deleted_next_to_marker,
        case_scrub_clipboard_survives_undo,
        case_lifecycle,
    )
    for case in cases:
        try:
            result = case()
            if case.__name__.startswith("test_"):
                _check(case.__name__, True)
        except Exception:
            traceback.print_exc()
            _check(case.__name__, False)
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("Better Timeline background regression passed", flush=True)


main()
