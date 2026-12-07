"""Link Timelines: every time editor keeps each frame at the same screen x.

Needs a window (the link works on editor regions), so it does not run in the
background feature gate. On Linux without a display:
    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --enable-event-simulate \
        --python-exit-code 1 --python better_timeline/tests/timeline_link_regression.py

Checks, on the factory Layout screen split into a Timeline and a Graph Editor:

* the toggle is on by default and the native Sync Visible Range gets switched off;
* the two editors line up although their channel lists differ;
* hiding the Graph Editor channel list makes it lead and the Timeline follows;
* zooming/panning either editor makes it lead; opening a sidebar moves nothing;
* a Timeline zoomed in to nothing (no ruler left) is widened again, and an
  editor zoomed in deeper than two frames leaves the others at two frames;
* an editor dragged down to its header is left alone while the others zoom
  and pan, and lines up again when opened; a view already thrown out to
  billions of frames is reset;
* with the toggle off nothing follows; turning it back on realigns;
* a Timeline showing a scene used as a clip in the Sequencer lines up under
  that clip, follows it when the clip moves, and leads or follows on pan/zoom;
* the Sequencer channel height never changes while the Timeline zooms and
  pans or the Sequencer panels open and close;
* the clip follows the scene Start/End and trimming the clip sets them, every
  scene frame staying at the same Sequencer frame;
* the two playheads stay together when either is moved, scrubbed or played;
* unregister removes the property and the header buttons.
"""

import importlib
import os
import sys
import traceback
from pathlib import Path

import bpy


# Run with Better Timeline installed as an extension (see tests/README.md).
PACKAGE_NAME = os.environ.get("BTL_TEST_PACKAGE", "bl_ext.user_default.better_timeline")
addon = importlib.import_module(PACKAGE_NAME)
addon.register()
link = importlib.import_module(f"{PACKAGE_NAME}.timeline_link")

TOLERANCE_PX = 1.5
FAILURES = []


def _regions():
    window = bpy.context.window_manager.windows[0]
    found = []
    for area in window.screen.areas:
        if area.type in {"DOPESHEET_EDITOR", "GRAPH_EDITOR"}:
            region = next(region for region in area.regions if region.type == "WINDOW")
            found.append((area, region))
    return window, found


def _screen_x(region, frame):
    view = region.view2d
    left = view.region_to_view(0.0, 0.0)[0]
    right = view.region_to_view(float(region.width), 0.0)[0]
    return region.x + (frame - left) * region.width / (right - left)


def _aligned():
    _window, found = _regions()
    (_a, first), (_b, second) = found[:2]
    return all(abs(_screen_x(first, f) - _screen_x(second, f)) <= TOLERANCE_PX for f in (1, 50, 120))


def _check(name, condition):
    print(("[PASS] " if condition else "[FAIL] ") + name, flush=True)
    if not condition:
        FAILURES.append(name)


def _op(area_index, operator, **kwargs):
    window, found = _regions()
    area, region = found[area_index]
    with bpy.context.temp_override(window=window, area=area, region=region):
        operator(**kwargs)


def step_split():
    wm = bpy.context.window_manager
    _check("toggle on by default", bool(getattr(wm, link.LINK_PROPERTY, False)))
    _check("redraw trigger registered", len(link._DRAW_HANDLES) == 4)
    window = wm.windows[0]
    if getattr(bpy.app, "use_event_simulate", False):
        # Close the splash screen, which would catch the simulated mouse.
        window.event_simulate(type="MOUSEMOVE", value="NOTHING", x=20, y=20)
        window.event_simulate(type="ESC", value="PRESS", x=20, y=20)
        window.event_simulate(type="ESC", value="RELEASE", x=20, y=20)
    # The factory Timeline is a strip a few pixels tall: use the 3D Viewport
    # area instead, so both editors have room for their views.
    next(area for area in window.screen.areas if area.type == "DOPESHEET_EDITOR").type = "OUTLINER"
    area = next(area for area in window.screen.areas if area.type == "VIEW_3D")
    area.type = "DOPESHEET_EDITOR"
    area.spaces.active.mode = "TIMELINE"
    with bpy.context.temp_override(window=window, area=area):
        bpy.ops.screen.area_split(direction="HORIZONTAL", factor=0.5)
    _window, found = _regions()
    found[1][0].type = "GRAPH_EDITOR"
    found[0][0].spaces.active.show_locked_time = True


def step_initial():
    _window, found = _regions()
    _check("editors differ in channel width", found[0][1].x != found[1][1].x)
    _check("aligned after split", _aligned())
    _check("native sync off", not any(area.spaces.active.show_locked_time for area, _r in found))
    found[0][0].spaces.active.show_region_ui = True
    STATE["before_sidebar"] = [_screen_x(region, 50) for _a, region in found]


def step_sidebar():
    _window, found = _regions()
    after = [_screen_x(region, 50) for _a, region in found]
    _check("sidebar moves nothing", all(abs(a - b) <= TOLERANCE_PX for a, b in zip(after, STATE["before_sidebar"])))
    STATE["timeline_x"] = _screen_x(found[0][1], 50)
    found[1][0].spaces.active.show_region_channels = False


def step_channels():
    _window, found = _regions()
    _check("channel list resize leads", abs(_screen_x(found[0][1], 50) - STATE["timeline_x"]) > 5)
    _check("aligned after channel resize", _aligned())
    _op(1, bpy.ops.view2d.zoom, deltax=40, deltay=0)
    _op(1, bpy.ops.view2d.pan, deltax=120, deltay=0)


def step_graph_zoom():
    _check("aligned after Graph Editor zoom", _aligned())
    _op(0, bpy.ops.view2d.pan, deltax=-200, deltay=0)


def step_timeline_pan():
    _check("aligned after Timeline pan", _aligned())
    bpy.context.window_manager.btl_link_timelines = False
    _op(0, bpy.ops.view2d.pan, deltax=-300, deltay=0)


def _span(region):
    view = region.view2d
    return view.region_to_view(float(region.width), 0.0)[0] - view.region_to_view(0.0, 0.0)[0]


def _zoom_to_span(area_index, span):
    _window, found = _regions()
    region = found[area_index][1]
    scale = bpy.context.preferences.system.ui_scale
    _op(area_index, bpy.ops.view2d.zoom, deltax=(_span(region) - span) * 0.5 * scale, deltay=0.0, use_cursor_init=False)


def step_collapse():
    # Zoomed in to nothing, a Timeline loses its ruler and a zoom out step
    # cannot widen it again: the link has to put it back.
    window, found = _regions()
    area, region = found[0]
    with bpy.context.temp_override(window=window, area=area, region=region):
        for _step in range(200):
            bpy.ops.view2d.zoom_in()
    STATE["collapsed_span"] = _span(region)


def step_collapsed():
    _window, found = _regions()
    _check("Timeline was collapsed", STATE["collapsed_span"] < link._COLLAPSED_SPAN)
    _check("collapsed Timeline widened again", _span(found[0][1]) > 10.0)
    _check("aligned after a collapsed Timeline", _aligned())
    _zoom_to_span(1, 0.25)
    _window, found = _regions()
    view = found[1][1].view2d
    STATE["graph_middle"] = view.region_to_view(found[1][1].width * 0.5, 0.0)[0]


def step_graph_deep():
    _window, found = _regions()
    timeline = found[0][1]
    span = _span(timeline)
    _check("Timeline keeps a couple of frames when the Graph Editor zooms deeper", 1.9 <= span <= 2.1)
    view = timeline.view2d
    left = view.region_to_view(0.0, 0.0)[0]
    _check("Timeline shows the frames the Graph Editor shows", left <= STATE["graph_middle"] <= left + span)
    _zoom_to_span(1, 90.0)


def step_graph_back():
    _check("aligned again after the Graph Editor zooms out", _aligned())


def _move_edge(delta):
    """Drag the edge between the two editors by ``delta`` pixels (up is +).

    Done with simulated mouse events, the way a person drags it: the area
    move operator needs the mouse over the edge.
    """
    window, found = _regions()
    upper = max((area for area, _r in found), key=lambda area: area.y)
    x, y = upper.x + upper.width // 2, upper.y - 1
    window.event_simulate(type="MOUSEMOVE", value="NOTHING", x=x, y=y)
    window.event_simulate(type="LEFTMOUSE", value="PRESS", x=x, y=y)
    for step in range(1, 9):
        window.event_simulate(type="MOUSEMOVE", value="NOTHING", x=x, y=y + int(delta * step / 8))
    window.event_simulate(type="LEFTMOUSE", value="RELEASE", x=x, y=y + int(delta))


def _upper():
    _window, found = _regions()
    return max(found, key=lambda item: item[0].y)


def step_header_only():
    if not getattr(bpy.app, "use_event_simulate", False):
        print("[SKIP] header-only steps need --enable-event-simulate", flush=True)
        for step in HEADER_STEPS[1:]:
            STEPS.remove(step)
        return
    # Dragging the Graph Editor up until the Timeline above it shows only its
    # header leaves a WINDOW region two pixels tall: the link must leave it
    # alone, or its view is thrown out to billions of frames (a grey plane).
    area, _region = _upper()
    STATE["upper_type"] = area.type
    STATE["upper_height"] = area.height
    _move_edge(area.height)


def step_header_zoom():
    area, region = _upper()
    _check("upper editor shows only its header", region.height < link._MIN_REGION_HEIGHT)
    _window, found = _regions()
    lower = next(index for index, (a, _r) in enumerate(found) if a != area)
    _op(lower, bpy.ops.view2d.zoom, deltax=30, deltay=0)
    _op(lower, bpy.ops.view2d.pan, deltax=150, deltay=0)


def step_header_more():
    _window, found = _regions()
    area, _region = _upper()
    lower = next(index for index, (a, _r) in enumerate(found) if a != area)
    _op(lower, bpy.ops.view2d.zoom, deltax=-60, deltay=0)


def step_header_open():
    area, region = _upper()
    view = region.view2d
    left = view.region_to_view(0.0, 0.0)[0]
    right = view.region_to_view(float(region.width), 0.0)[0]
    _check("header-only editor keeps a sane view", abs(left) < 1.0e5 and abs(right) < 1.0e5 and right - left > 1.0)
    _move_edge(-(STATE["upper_height"] - area.height))


def step_header_reopened():
    area, region = _upper()
    _check("editor opened again", region.height > 100)
    _check("aligned after opening the editor again", _aligned())


def step_broken_view():
    # A view already thrown out to billions of frames (as 1.0.1 left it,
    # maybe saved in a file) cannot be zoomed back: the link resets it.
    bpy.context.window_manager.btl_link_timelines = False
    area, _region = _upper()
    _move_edge(area.height)


def step_broken_pan():
    # What 1.0.1 did: align the region while only its header shows.
    window, _found = _regions()
    area, region = _upper()
    for _attempt in range(4):
        link._apply_range(window, area, region, 40.0, 160.0)
    _move_edge(-(STATE["upper_height"] - area.height))


def step_broken_link():
    area, region = _upper()
    view = region.view2d
    left = view.region_to_view(0.0, 0.0)[0]
    STATE["was_broken"] = not (abs(left) < link._FAR_FRAME)
    bpy.context.window_manager.btl_link_timelines = True


def step_broken_fixed():
    area, region = _upper()
    view = region.view2d
    left = view.region_to_view(0.0, 0.0)[0]
    right = view.region_to_view(float(region.width), 0.0)[0]
    _check("view was thrown out", STATE["was_broken"])
    _check("broken view brought back", abs(left) < 1.0e5 and right - left > 1.0)
    _check("aligned after a broken view", _aligned())


def step_off():
    _check("toggle off leaves editors alone", not _aligned())
    bpy.context.window_manager.btl_link_timelines = True


def step_on_again():
    _check("realigned when turned back on", _aligned())
    window = bpy.context.window_manager.windows[0]
    edit = window.scene
    shot = bpy.data.scenes.new("Shot")
    shot.frame_start, shot.frame_end = 20, 80
    editor = edit.sequence_editor_create()
    strip = editor.strips.new_scene("Shot", shot, channel=2, frame_start=100)
    if hasattr(strip, "content_trim_start"):
        strip.content_trim_start = 5
    else:
        strip.animation_offset_start = 5
    editor.active_strip = strip
    window.workspace.sequencer_scene = edit
    window.scene = shot
    _window, found = _regions()
    found[1][0].type = "SEQUENCE_EDITOR"


def _clip_regions():
    window = bpy.context.window_manager.windows[0]
    timeline = sequencer = None
    for area in window.screen.areas:
        region = next((r for r in area.regions if r.type == "WINDOW"), None)
        if area.type == "DOPESHEET_EDITOR":
            timeline = region
        elif area.type == "SEQUENCE_EDITOR":
            sequencer = (area, region)
    return window, timeline, sequencer


def _under_clip():
    _window, timeline, (_area, sequencer) = _clip_regions()
    strip = next(
        s for s in bpy.context.window_manager.windows[0].workspace.sequencer_scene.sequence_editor.strips
        if s.type == "SCENE"
    )
    start = float(strip.left_handle if hasattr(strip, "left_handle") else strip.frame_final_start)
    # The clip's first frame shows the scene Start (25: start 20 + offset 5,
    # which Link Timelines turns into the scene Start when it first sees it).
    first = strip.scene.frame_start
    return all(
        abs(_screen_x(timeline, first + step) - _screen_x(sequencer, start + step)) <= TOLERANCE_PX
        for step in (0, 35)
    )


def step_clip():
    _check("timeline under the scene clip", _under_clip())
    strip = bpy.context.window_manager.windows[0].workspace.sequencer_scene.sequence_editor.active_strip
    strip.content_start += 30


def step_clip_moved():
    _check("timeline follows the moved clip", _under_clip())
    window, _timeline, (area, region) = _clip_regions()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.view2d.pan(deltax=-100, deltay=0)
        bpy.ops.view2d.zoom(deltax=30, deltay=0)


def step_clip_pan():
    _check("timeline stays under the clip on Sequencer pan/zoom", _under_clip())


def _sequencer_rows(region):
    view = region.view2d
    return view.region_to_view(0.0, 0.0)[1], view.region_to_view(0.0, float(region.height))[1]


def _clip_strip():
    return bpy.context.window_manager.windows[0].workspace.sequencer_scene.sequence_editor.active_strip


def _timeline_area():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == "DOPESHEET_EDITOR")
    return window, area, next(r for r in area.regions if r.type == "WINDOW")


def step_rows_start():
    _window, _timeline, (_area, sequencer) = _clip_regions()
    STATE["rows"] = _sequencer_rows(sequencer)
    STATE["rows_left"] = 12
    window, area, region = _timeline_area()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.view2d.zoom(deltax=25, deltay=0)
        bpy.ops.view2d.pan(deltax=37, deltay=0)


def step_rows_more():
    window, area, region = _timeline_area()
    STATE["rows_left"] -= 1
    sign = 1 if STATE["rows_left"] % 2 else -1
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.view2d.zoom(deltax=17 * sign, deltay=0)
        bpy.ops.view2d.pan(deltax=-23 * sign, deltay=0)
    if STATE["rows_left"] > 0:
        STEPS.insert(0, step_rows_more)


def step_rows_check():
    _window, _timeline, (area, sequencer) = _clip_regions()
    rows = _sequencer_rows(sequencer)
    _check(
        "Sequencer channel height kept while the Timeline zooms and pans",
        all(abs(a - b) < 1.0e-3 for a, b in zip(rows, STATE["rows"])),
    )
    _check("timeline under the clip after many zooms", _under_clip())
    area.spaces.active.show_region_ui = True
    area.spaces.active.show_region_channels = not area.spaces.active.show_region_channels


def step_sequencer_panels():
    _check("timeline under the clip with the Sequencer sidebar and channels changed", _under_clip())
    window, _timeline, (area, sequencer) = _clip_regions()
    _check(
        "Sequencer channel height kept when its panels change",
        all(abs(a - b) < 1.0e-3 for a, b in zip(_sequencer_rows(sequencer), STATE["rows"])),
    )
    strip = _clip_strip()
    shot = strip.scene
    STATE["seq_x_of_40"] = _strip_frame_x(strip, 40)
    shot.frame_end = shot.frame_end + 20
    STATE["expect_end"] = shot.frame_end


def _strip_frame_x(strip, scene_frame):
    """Sequencer frame that shows ``scene_frame`` of the clip."""
    return strip.content_start + strip.content_trim_start + scene_frame - strip.scene.frame_start


def _clip_matches_scene():
    strip = _clip_strip()
    shot = strip.scene
    left = strip.left_handle
    right = strip.right_handle
    return (
        abs(_strip_frame_x(strip, shot.frame_start) - left) < 1.0e-6
        and abs(_strip_frame_x(strip, shot.frame_end) + 1 - right) < 1.0e-6
    )


def step_scene_end():
    strip = _clip_strip()
    _check("clip grows with the scene End", _clip_matches_scene() and strip.scene.frame_end == STATE["expect_end"])
    _check("scene frames stay in place when End changes", abs(_strip_frame_x(strip, 40) - STATE["seq_x_of_40"]) < 1.0e-6)
    strip.scene.frame_start = strip.scene.frame_start + 6


def step_scene_start():
    strip = _clip_strip()
    _check("clip follows the scene Start", _clip_matches_scene())
    _check("scene frames stay in place when Start changes", abs(_strip_frame_x(strip, 40) - STATE["seq_x_of_40"]) < 1.0e-6)
    STATE["scene_range"] = (strip.scene.frame_start, strip.scene.frame_end)
    strip.right_handle = strip.right_handle - 10
    strip.left_handle = strip.left_handle + 4


def step_clip_trim():
    strip = _clip_strip()
    start, end = STATE["scene_range"]
    _check(
        "trimming the clip sets the scene Start/End",
        (strip.scene.frame_start, strip.scene.frame_end) == (start + 4, end - 10),
    )
    _check("clip still matches the scene after a trim", _clip_matches_scene())
    _check("scene frames stay in place after a trim", abs(_strip_frame_x(strip, 40) - STATE["seq_x_of_40"]) < 1.0e-6)
    _check("timeline under the clip after a trim", _under_clip())


def _playheads_together():
    strip = _clip_strip()
    edit = bpy.context.window_manager.windows[0].workspace.sequencer_scene
    _w, timeline, (_a, sequencer) = _clip_regions()
    return abs(_screen_x(timeline, strip.scene.frame_current) - _screen_x(sequencer, edit.frame_current)) <= TOLERANCE_PX


def step_playhead_sequencer():
    strip = _clip_strip()
    _check("playheads together", _playheads_together())
    edit = bpy.context.window_manager.windows[0].workspace.sequencer_scene
    edit.frame_current = int(strip.left_handle) + 10
    STATE["edit_frame"] = edit.frame_current


def step_playhead_timeline():
    strip = _clip_strip()
    edit = bpy.context.window_manager.windows[0].workspace.sequencer_scene
    _check("Timeline playhead follows the Sequencer playhead", _playheads_together() and edit.frame_current == STATE["edit_frame"])
    strip.scene.frame_current = strip.scene.frame_start + 20
    STATE["shot_frame"] = strip.scene.frame_current


def step_playhead_back():
    strip = _clip_strip()
    _check(
        "Sequencer playhead follows the Timeline playhead",
        _playheads_together() and strip.scene.frame_current == STATE["shot_frame"],
    )
    _window, _timeline, (area, _sequencer) = _clip_regions()
    area.spaces.active.show_region_ui = False


def step_playhead_panels():
    _check("playheads together after closing the Sequencer sidebar", _playheads_together())
    window, area, region = _timeline_area()
    STATE["play_from"] = _clip_strip().scene.frame_current
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.screen.animation_play()


def step_playing():
    moved = _clip_strip().scene.frame_current != STATE["play_from"]
    _check("playheads together while playing", moved and _playheads_together())
    window, area, region = _timeline_area()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.screen.animation_cancel(restore_frame=False)
    _window, _timeline, (area, region) = _clip_regions()
    strip = _clip_strip()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.anim.change_frame(frame=int(strip.left_handle) + 3)
    STATE["edit_frame"] = int(strip.left_handle) + 3


def step_scrubbed():
    edit = bpy.context.window_manager.windows[0].workspace.sequencer_scene
    _check("playheads together after scrubbing the Sequencer", _playheads_together() and edit.frame_current == STATE["edit_frame"])


def step_unregister():
    addon.unregister()
    wm = bpy.context.window_manager
    _check("redraw trigger removed", not link._DRAW_HANDLES)
    _check("property removed", not hasattr(bpy.types.WindowManager, link.LINK_PROPERTY))
    callbacks = getattr(bpy.types.DOPESHEET_HT_header.draw, "_draw_funcs", ()) or ()
    _check("header button removed", not any(getattr(cb, "__name__", "") == "draw_link_toggle" for cb in callbacks))
    del wm


STATE = {}
HEADER_STEPS = [step_header_only, step_header_zoom, step_header_more, step_header_open, step_header_reopened,
                step_broken_view, step_broken_pan, step_broken_link, step_broken_fixed]
STEPS = [step_split, step_initial, step_sidebar, step_channels, step_graph_zoom,
         step_collapse, step_collapsed, step_graph_deep, step_graph_back, *HEADER_STEPS, step_timeline_pan, step_off, step_on_again, step_clip, step_clip_moved, step_clip_pan,
         step_rows_start, step_rows_more, step_rows_check, step_sequencer_panels,
         step_scene_end, step_scene_start, step_clip_trim, step_playhead_sequencer, step_playhead_timeline,
         step_playhead_back, step_playhead_panels, step_playing, step_scrubbed, step_unregister]


def _finish():
    if FAILURES:
        print("Timeline link regression failed: " + ", ".join(FAILURES), flush=True)
        sys.stdout.flush()
        os._exit(1)
    print("Timeline link regression passed", flush=True)
    bpy.ops.wm.quit_blender()


def _runner():
    try:
        STEPS.pop(0)()
    except Exception:
        traceback.print_exc()
        FAILURES.append("exception")
        STEPS.clear()
    if STEPS:
        return 0.6
    _finish()
    return None


bpy.app.timers.register(_runner, first_interval=1.0)
