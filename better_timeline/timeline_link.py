"""Link Timelines: keep every time editor lined up frame by frame.

A toggle at the right of the header of every Timeline, Dope Sheet, Graph
Editor, NLA and Sequencer links their visible ranges. Blender's own "Sync
Visible Range" copies the same start/end frame to every editor, so two
timelines stacked one above the other drift apart as soon as one of them has a
wider channel list or an open sidebar: the same frame no longer sits at the
same screen position.

This link aligns them in screen space instead. The editor you scroll, zoom or
resize leads; every other linked editor in the same window gets the same
pixels per frame and puts each frame at the same horizontal position on the
screen, so the playhead, the scene start/end and the preview range line up
vertically across editors whatever their channel list or sidebar width.
Editors that sit side by side (no common horizontal span) or in another window
get the leader's visible range, like the native option.

When the Sequencer shows another scene and the scene of the Timeline, Dope
Sheet, Graph or NLA is used there as a scene clip, those editors line up under
that clip: the clip's first frame sits above the scene frame it shows. With
several clips of the same scene the active one wins, then the one under the
Sequencer playhead, then the nearest. Reversed, strobed or retimed clips are
not mapped and line up frame for frame.

While the Timeline shows a scene used by one clip, the link also works
both ways on the clip itself: the clip is as long as the scene Start..End
(changing one trims the other) and the two playheads stay on the same frame
whichever is scrubbed or played. Only the horizontal view of an editor is
ever changed, so the Sequencer channel height stays as it is.

The toggle is on by default. While it is on, the native "Sync Visible Range"
is switched off on those editors so the two do not fight each other.
"""

from __future__ import annotations

import math

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once
from ._shared.registration import append_handler_once, remove_handlers_by_name
from ._shared.tasks import cancel, schedule



LINK_PROPERTY = "btl_link_timelines"
_TIME_SPACE_TYPES = frozenset({"DOPESHEET_EDITOR", "GRAPH_EDITOR", "NLA_EDITOR", "SEQUENCE_EDITOR"})
# The redraw of a time editor triggers the alignment at once (see
# ``_on_time_region_draw``); the timer is only the safety net for changes that
# do not redraw a linked editor, like a window resize or a file load.
_TICK_ACTIVE = 1.0 / 10.0
_TICK_IDLE = 0.5
_PIXEL_TOLERANCE = 0.5
_SCALE_TOLERANCE = 1.0e-4
_MAX_PASSES = 3
# A linked editor is never zoomed in to show less than this many frames: the
# Graph Editor may go down to a fraction of a frame, but a Timeline that
# narrow has no frame numbers, no grid and no playhead left in its ruler.
_MIN_FOLLOW_SPAN = 2.0
# A view narrower than this has collapsed (float precision of the View2D):
# zooming out cannot widen it again, since each step scales its width. It
# never leads and is put back by the next alignment.
_COLLAPSED_SPAN = 1.0e-3
# Frames this far out are beyond any scene (Blender stops at 1048574) and
# beyond the float precision of the View2D: such a view is broken.
_FAR_FRAME = 1.0e7
# A time editor dragged down to its header keeps a WINDOW region a couple of
# pixels tall, reported at x 0, with no room for its View2D. Zooming or
# panning it then throws its view out to billions of frames, a grey plane
# that no zoom brings back, so such a region is left out of the link until it
# is opened again.
_MIN_REGION_HEIGHT = 16.0
_VIEW_ALL_OPERATORS = {
    "DOPESHEET_EDITOR": ("action", "view_all"),
    "GRAPH_EDITOR": ("graph", "view_all"),
    "NLA_EDITOR": ("nla", "view_all"),
    "SEQUENCE_EDITOR": ("sequencer", "view_all"),
}

# Region key -> (window x of the region, region width, pixels per frame,
# window x of frame 0). Plain numbers only: no RNA survives between ticks.
_STATES = {}
_LEADER = [None]
_LEADER_HINT = [None]
_HEADER_CALLBACKS = []
_SCENE_SYNC_SEEN = set()


def link_enabled(window_manager=None):
    wm = window_manager
    if wm is None:
        wm = getattr(bpy.context, "window_manager", None)
    return bool(getattr(wm, LINK_PROPERTY, True)) if wm is not None else False


def _space_is_time_editor(space):
    space_type = getattr(space, "type", "")
    if space_type not in _TIME_SPACE_TYPES:
        return False
    if space_type == "GRAPH_EDITOR" and getattr(space, "mode", "") == "DRIVERS":
        return False
    if space_type == "SEQUENCE_EDITOR" and getattr(space, "view_type", "SEQUENCER") == "PREVIEW":
        return False
    return True


def _region_key(window, area, region):
    return (int(window.as_pointer()), int(area.as_pointer()), int(region.as_pointer()))


def _time_regions():
    """Yield (key, window, area, region) for every visible time editor."""
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        screen = getattr(window, "screen", None)
        for area in tuple(getattr(screen, "areas", ()) or ()):
            if area.type not in _TIME_SPACE_TYPES or not _space_is_time_editor(area.spaces.active):
                continue
            for region in area.regions:
                if region.type == "WINDOW" and region.width > 1 and region.height >= _MIN_REGION_HEIGHT * _ui_scale():
                    yield _region_key(window, area, region), window, area, region
                    break


def _sequencer_scene(window):
    workspace = getattr(window, "workspace", None)
    return getattr(workspace, "sequencer_scene", None) or getattr(window, "scene", None)



def _scene_strips(sequencer_scene, scene):
    editor = getattr(sequencer_scene, "sequence_editor", None)
    if editor is None:
        return []
    return [
        strip for strip in tuple(getattr(editor, "strips_all", None) or getattr(editor, "strips", ()) or ())
        if getattr(strip, "type", "") == "SCENE"
        and getattr(strip, "scene", None) == scene
        and not bool(getattr(strip, "mute", False))
    ]


def _strip_value(strip, names, default=0.0):
    """Read the first of ``names`` the strip has (5.3 renamed several fields)."""
    for name in names:
        if hasattr(strip, name):
            return float(getattr(strip, name) or 0.0)
    return float(default)


def _clip_left(strip):
    return _strip_value(strip, ("left_handle", "frame_final_start"))


def _clip_right(strip):
    return _strip_value(strip, ("right_handle", "frame_final_end"))


def _relation_strip(sequencer_scene, scene):
    """The clip of ``scene`` the timeline should sit under.

    The active clip if it shows that scene, else the top one under the
    Sequencer playhead, else the nearest one to the playhead.
    """
    strips = _scene_strips(sequencer_scene, scene)
    if not strips:
        return None
    active = getattr(getattr(sequencer_scene, "sequence_editor", None), "active_strip", None)
    if active is not None and active in strips:
        return active
    playhead = float(sequencer_scene.frame_current)

    def distance(strip):
        left = _clip_left(strip)
        right = _clip_right(strip) - 1.0
        gap = left - playhead if playhead < left else max(0.0, playhead - right)
        return (gap, -int(getattr(strip, "channel", 0) or 0), left)

    return min(strips, key=distance)


def _strip_shift(strip):
    """Sequencer frame minus scene frame for a 1:1 scene clip, else None."""
    if bool(getattr(strip, "use_reverse_frames", False)):
        return None
    if float(getattr(strip, "strobe", 1.0) or 1.0) > 1.0 or len(getattr(strip, "retiming_keys", ()) or ()):
        return None
    return (
        _strip_value(strip, ("content_start", "frame_start"))
        - float(strip.scene.frame_start)
        - _strip_value(strip, ("content_trim_start", "animation_offset_start"))
    )


def _frame_shift(window, area):
    """Frames to add to this editor's frames to get Sequencer frames.

    A Dope Sheet, Graph, NLA or Timeline showing a scene that the Sequencer
    uses as a clip lines up under that clip; everything else is 0.
    """
    if area.type == "SEQUENCE_EDITOR":
        return 0.0
    scene = getattr(window, "scene", None)
    sequencer_scene = _sequencer_scene(window)
    if scene is None or sequencer_scene is None or scene == sequencer_scene:
        return 0.0
    strip = _relation_strip(sequencer_scene, scene)
    shift = _strip_shift(strip) if strip is not None else None
    return float(shift) if shift is not None else 0.0


def _finite(*values):
    return all(math.isfinite(value) for value in values)


def _usable(left, right):
    """True if a view from frame ``left`` to ``right`` can lead or be zoomed."""
    return (
        _finite(left, right)
        and right - left >= _COLLAPSED_SPAN
        and max(abs(left), abs(right)) <= _FAR_FRAME
    )


def _measure(region, shift=0.0):
    """Return (region x, width, pixels per frame, window x of Sequencer frame 0, shift).

    None for a collapsed or broken view (see ``_usable``): it cannot lead.
    """
    view = region.view2d
    left = float(view.region_to_view(0.0, 0.0)[0])
    right = float(view.region_to_view(float(region.width), 0.0)[0])
    span = right - left
    if not _usable(left, right):
        return None
    scale = float(region.width) / span
    return (float(region.x), float(region.width), scale, float(region.x) - (left + shift) * scale, shift)


def _shift_changed(old, new):
    if old is None or new is None:
        return False
    return abs(old[4] - new[4]) > 1.0e-6


def _state_changed(old, new):
    if old is None or new is None:
        return old is not new
    if abs(old[0] - new[0]) > _PIXEL_TOLERANCE or abs(old[1] - new[1]) > _PIXEL_TOLERANCE:
        return True
    if abs(old[2] - new[2]) > _SCALE_TOLERANCE * max(abs(old[2]), 1.0e-9):
        return True
    return abs(old[3] - new[3]) > _PIXEL_TOLERANCE


def _target_range(leader_window, leader_region, leader_state, window, region, shift=0.0):
    """Return the (first, last) frame the follower region should show."""
    scale, origin = leader_state[2], leader_state[3]
    same_window = leader_window == window
    overlap = (
        min(leader_region.x + leader_region.width, region.x + region.width)
        - max(leader_region.x, region.x)
    )
    if same_window and overlap > 0:
        # Same pixels per frame and every frame at the same screen x.
        first = (float(region.x) - origin) / scale
        last = (float(region.x + region.width) - origin) / scale
    else:
        first = (float(leader_region.x) - origin) / scale
        last = (float(leader_region.x + leader_region.width) - origin) / scale
    if last - first < _MIN_FOLLOW_SPAN:
        # The leader is zoomed in further than a Timeline can show: keep the
        # same frames in the middle instead of following it all the way.
        middle = (first + last) * 0.5
        first, last = middle - _MIN_FOLLOW_SPAN * 0.5, middle + _MIN_FOLLOW_SPAN * 0.5
    return first - shift, last - shift


def _frame_to_pixels(region, frames):
    """Map frames to float region pixels (View2D.view_to_region rounds)."""
    view = region.view2d
    left = float(view.region_to_view(0.0, 0.0)[0])
    right = float(view.region_to_view(float(region.width), 0.0)[0])
    span = right - left
    if not _usable(left, right):
        return None
    scale = float(region.width) / span
    return tuple((float(frame) - left) * scale for frame in frames)


def _range_matches(region, first, last):
    pixels = _frame_to_pixels(region, (first, last))
    if pixels is None:
        # A collapsed view never matches: it has to be widened again.
        return False
    return (
        abs(pixels[0]) <= _PIXEL_TOLERANCE
        and abs(pixels[1] - float(region.width)) <= _PIXEL_TOLERANCE
    )


def _ui_scale():
    system = getattr(getattr(bpy.context, "preferences", None), "system", None)
    try:
        return max(float(getattr(system, "ui_scale", 1.0) or 1.0), 1.0e-3)
    except (TypeError, ValueError):
        return 1.0


def _view_x(region):
    view = region.view2d
    left = float(view.region_to_view(0.0, 0.0)[0])
    right = float(view.region_to_view(float(region.width), 0.0)[0])
    return left, right


def _reset_view(window, area, region):
    """Bring a broken view (far out or not a number) back with View All.

    The zoom and pan operators work in steps of the current view, which a
    broken view cannot take; View All sets the view outright. Smooth View is
    turned off for the call so the view is final at once.
    """
    left, right = _view_x(region)
    if _finite(left, right) and max(abs(left), abs(right)) <= _FAR_FRAME:
        return
    module, name = _VIEW_ALL_OPERATORS.get(area.type, (None, None))
    operator = getattr(getattr(bpy.ops, module, None), name, None) if module else None
    if operator is None:
        return
    view = getattr(getattr(bpy.context, "preferences", None), "view", None)
    smooth = getattr(view, "smooth_view", None)
    try:
        if smooth:
            view.smooth_view = 0
        with bpy.context.temp_override(window=window, area=area, region=region):
            operator()
    except DATA_ERRORS as exc:
        warn_once("timeline_link.reset", "Could not reset a broken timeline view", exc)
    finally:
        if smooth:
            try:
                view.smooth_view = smooth
            except DATA_ERRORS:
                pass


def _apply_range(window, area, region, first, last):
    """Show frames first..last in region, touching only its horizontal view.

    The view is zoomed with ``view2d.zoom`` and moved with ``view2d.pan``,
    both with no vertical delta, so the vertical view (the Sequencer channel
    height and its scroll) is never changed. ``view2d.zoom_border`` was used
    before: it maps its rectangle through the View2D mask, which is shorter
    than the region where a scroll bar sits, so each alignment made the view a
    little taller and the Sequencer channels shrank until they were tiny.

    The zoom delta is in view units times the UI scale, the pan delta in
    whole pixels; each pass measures again, so a second pass corrects what
    the first missed.
    """
    target = float(last) - float(first)
    width = float(region.width)
    if not _finite(first, last) or target < _COLLAPSED_SPAN or width <= 1.0:
        return
    for _pass in range(_MAX_PASSES):
        if _range_matches(region, first, last):
            return
        try:
            with bpy.context.temp_override(window=window, area=area, region=region):
                left, right = _view_x(region)
                span = right - left
                if not _finite(left, right):
                    return
                # The zoom adds the same amount to both sides, so it also
                # widens a collapsed view, where a zoom out step cannot.
                if span < _COLLAPSED_SPAN or abs(span - target) * width / span > _PIXEL_TOLERANCE * 0.5:
                    result = bpy.ops.view2d.zoom(
                        deltax=(span - target) * 0.5 * _ui_scale(), deltay=0.0, use_cursor_init=False,
                    )
                    if "FINISHED" not in result:
                        return
                    left, right = _view_x(region)
                    span = right - left
                    if not _usable(left, right):
                        return
                offset = round((float(first) - left) * width / span)
                if abs(offset) > 1.0e8:
                    return
                offset = int(offset)
                if offset:
                    result = bpy.ops.view2d.pan(deltax=offset, deltay=0)
                    if "FINISHED" not in result:
                        return
        except DATA_ERRORS as exc:
            warn_once("timeline_link.zoom", "Could not align a linked timeline", exc)
            return


def _disable_native_lock(area):
    space = area.spaces.active
    if bool(getattr(space, "show_locked_time", False)):
        try:
            space.show_locked_time = False
        except DATA_ERRORS:
            pass


def _enable_scene_time_sync(window):
    """Let the Sequencer playhead follow the scene playhead when they differ."""
    workspace = getattr(window, "workspace", None)
    if workspace is None:
        return
    key = int(workspace.as_pointer())
    if key in _SCENE_SYNC_SEEN:
        return
    _SCENE_SYNC_SEEN.add(key)
    sequencer_scene = getattr(workspace, "sequencer_scene", None)
    if sequencer_scene is None or sequencer_scene == getattr(window, "scene", None):
        return
    if hasattr(workspace, "use_scene_time_sync") and not workspace.use_scene_time_sync:
        try:
            workspace.use_scene_time_sync = True
        except DATA_ERRORS:
            pass


def _pick_default_leader(entries):
    """Prefer a Timeline, then the widest editor."""
    best = None
    best_score = None
    for key, _window, area, region in entries:
        space = area.spaces.active
        is_timeline = area.type == "DOPESHEET_EDITOR" and getattr(space, "mode", "") == "TIMELINE"
        score = (1 if is_timeline else 0, int(region.width))
        if best_score is None or score > best_score:
            best, best_score = key, score
    return best


# (Sequencer scene name, strip name) -> (scene start, scene end, left handle,
# right handle, shift) as last seen in step. Names, not RNA: undo rebuilds it.
_CLIPS = {}
_MODAL_PREFIXES = ("TRANSFORM_OT_", "SEQUENCER_OT_", "ANIM_OT_")


def _transform_running():
    """True while a strip is dragged: its handles are not final yet."""
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        for operator in tuple(getattr(window, "modal_operators", ()) or ()):
            if str(getattr(operator, "bl_idname", "")).startswith(_MODAL_PREFIXES):
                return True
    return False


def _single_clips():
    """Yield (Sequencer scene, strip) for scenes used by exactly one scene clip.

    A scene cut into several clips has no single in/out to follow, so it is
    left alone.
    """
    wm = getattr(bpy.context, "window_manager", None)
    seen = set()
    for window in tuple(getattr(wm, "windows", ()) or ()):
        sequencer_scene = _sequencer_scene(window)
        if sequencer_scene is None or int(sequencer_scene.as_pointer()) in seen:
            continue
        seen.add(int(sequencer_scene.as_pointer()))
        editor = getattr(sequencer_scene, "sequence_editor", None)
        if editor is None:
            continue
        clips = {}
        for strip in tuple(getattr(editor, "strips_all", None) or getattr(editor, "strips", ()) or ()):
            scene = getattr(strip, "scene", None) if getattr(strip, "type", "") == "SCENE" else None
            if scene is None or scene == sequencer_scene:
                continue
            clips.setdefault(int(scene.as_pointer()), []).append(strip)
        for strips in clips.values():
            if len(strips) == 1 and not bool(getattr(strips[0], "mute", False)):
                yield sequencer_scene, strips[0]


def _clip_state(strip):
    shift = _strip_shift(strip)
    if shift is None:
        return None
    scene = strip.scene
    return (
        int(scene.frame_start), int(scene.frame_end),
        int(round(_clip_left(strip))), int(round(_clip_right(strip))), float(shift),
    )


def _set_first(owner, names, value):
    for name in names:
        if hasattr(owner, name):
            setattr(owner, name, value)
            return


def _fit_strip(strip, start, shift):
    """Make the clip show exactly the scene range, scene frame f at f + shift."""
    _set_first(strip, ("content_trim_start", "animation_offset_start"), 0)
    _set_first(strip, ("content_trim_end", "animation_offset_end"), 0)
    _set_first(strip, ("content_start", "frame_start"), float(start) + float(shift))
    _set_first(strip, ("left_handle_offset", "frame_offset_start"), 0)
    _set_first(strip, ("right_handle_offset", "frame_offset_end"), 0)


def _set_scene_range(scene, start, end):
    end = max(int(end), int(start))
    if int(start) > int(scene.frame_end):
        scene.frame_end = end
        scene.frame_start = int(start)
    else:
        scene.frame_start = int(start)
        scene.frame_end = end


def sync_scene_clips():
    """Keep each scene clip as long as its scene's Start..End, both ways.

    Changing the scene Start/End (Timeline header, Output properties) trims
    or extends its clip in the Sequencer, every scene frame staying where it
    was; trimming the clip's handles sets the scene Start/End. Moving the clip
    changes nothing else. Reversed, strobed or retimed clips are left alone.
    Return True if anything was changed.
    """
    changed = False
    alive = set()
    dragging = None
    for sequencer_scene, strip in tuple(_single_clips()):
        key = (sequencer_scene.name, strip.name)
        alive.add(key)
        state = _clip_state(strip)
        if state is None:
            _CLIPS.pop(key, None)
            continue
        start, end, left, right, shift = state
        old = _CLIPS.get(key)
        if left == start + shift and right == end + 1 + shift:
            _CLIPS[key] = state
            continue
        if dragging is None:
            dragging = _transform_running()
        if dragging:
            continue
        try:
            if old is None or ((start, end) == old[:2] and (left, right) != old[2:4]):
                # The clip was trimmed (or is seen for the first time, as in a
                # file just opened: the edit is kept as it is): the scene takes
                # the clip's in/out.
                _set_scene_range(strip.scene, left - shift, right - 1 - shift)
                _fit_strip(strip, left - shift, shift)
            else:
                # The scene range changed: the clip follows, every scene frame
                # staying at the same Sequencer frame.
                if (left, right) == old[2:4]:
                    shift = old[4]
                _fit_strip(strip, start, shift)
        except DATA_ERRORS as exc:
            warn_once("timeline_link.clip", "Could not match a scene clip to its scene range", exc)
            continue
        _CLIPS[key] = _clip_state(strip) or state
        changed = True
    for key in tuple(_CLIPS):
        if key not in alive:
            del _CLIPS[key]
    return changed


# Window pointer -> (timeline scene name, its frame, Sequencer frame) as last
# seen in step.
_PLAYHEADS = {}
_PLAYHEAD_BUSY = [False]


def sync_playheads():
    """Keep the Timeline playhead over the Sequencer playhead, both ways.

    Blender's Scene Time sync moves the scene playhead only when the
    Sequencer playhead is dragged, and never the other way. Here the one that
    moved last leads: scrubbing or playing the Timeline moves the Sequencer
    playhead to the same frame of the clip, scrubbing the Sequencer moves the
    Timeline. Return True if a playhead was moved.
    """
    if _PLAYHEAD_BUSY[0]:
        return False
    wm = getattr(bpy.context, "window_manager", None)
    moved = False
    alive = set()
    _PLAYHEAD_BUSY[0] = True
    try:
        for window in tuple(getattr(wm, "windows", ()) or ()):
            key = int(window.as_pointer())
            scene = getattr(window, "scene", None)
            sequencer_scene = _sequencer_scene(window)
            if scene is None or sequencer_scene is None or scene == sequencer_scene:
                continue
            strip = _relation_strip(sequencer_scene, scene)
            shift = _strip_shift(strip) if strip is not None else None
            if shift is None:
                continue
            alive.add(key)
            shift = int(round(shift))
            frame = int(scene.frame_current)
            sequencer_frame = int(sequencer_scene.frame_current)
            if sequencer_frame != frame + shift:
                old = _PLAYHEADS.get(key)
                sequencer_moved = (
                    old is not None and old[0] == scene.name
                    and old[1] == frame and old[2] != sequencer_frame
                )
                if sequencer_moved:
                    scene.frame_current = sequencer_frame - shift
                else:
                    sequencer_scene.frame_current = frame + shift
                moved = True
            _PLAYHEADS[key] = (scene.name, int(scene.frame_current), int(sequencer_scene.frame_current))
    finally:
        _PLAYHEAD_BUSY[0] = False
    for key in tuple(_PLAYHEADS):
        if key not in alive:
            del _PLAYHEADS[key]
    return moved


@persistent
def btl_timeline_link_frame_change(*_args):
    """Move the other playhead in the same redraw while scrubbing or playing."""
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None or not link_enabled(wm):
        return
    try:
        sync_playheads()
    except DATA_ERRORS as exc:
        warn_once("timeline_link.playhead", "Could not keep the linked playheads together", exc)


def sync_linked_timelines():
    """Align every linked time editor to the leader. Return True if any moved."""
    try:
        sync_scene_clips()
    except DATA_ERRORS as exc:
        warn_once("timeline_link.clips", "Could not match the scene clips to their scenes", exc)
    try:
        sync_playheads()
    except DATA_ERRORS as exc:
        warn_once("timeline_link.playhead", "Could not keep the linked playheads together", exc)
    entries = list(_time_regions())
    if not entries:
        _STATES.clear()
        return False
    by_key = {entry[0]: entry for entry in entries}
    current = {}
    shifts = {}
    for key, window, area, region in entries:
        _disable_native_lock(area)
        try:
            shift = _frame_shift(window, area)
        except DATA_ERRORS:
            shift = 0.0
        shifts[key] = shift
        current[key] = _measure(region, shift)
    # A collapsed view (zoomed in to nothing) cannot lead: it is widened again
    # from whichever editor leads, so it gets its ruler back.
    collapsed = [key for key in current if current[key] is None]
    for _key, window, _area, _region in entries:
        _enable_scene_time_sync(window)

    known = [key for key in current if key in _STATES and current[key] is not None]
    # An editor whose clip moved, or that now sits under another clip, follows.
    regrounded = [key for key in known if _shift_changed(_STATES[key], current[key])]
    changed = [
        key for key in known
        if key not in regrounded and _state_changed(_STATES[key], current[key])
    ]
    fresh = [key for key in current if key not in _STATES and current[key] is not None] + regrounded

    leader = None
    hint = _LEADER_HINT[0]
    _LEADER_HINT[0] = None
    if hint is not None:
        hint_key = next((key for key in by_key if key[1] == hint), None)
        if hint_key is not None and current.get(hint_key) is not None:
            leader = hint_key
    if leader is None and changed:
        leader = _LEADER[0] if _LEADER[0] in changed else changed[0]
    if leader is None and (fresh or collapsed):
        steady = [key for key in known if key not in regrounded]
        if _LEADER[0] in steady:
            leader = _LEADER[0]
        else:
            usable = [by_key[key] for key in current if current[key] is not None]
            leader = _pick_default_leader([by_key[key] for key in steady] or usable)

    moved = False
    if leader is not None and current.get(leader) is not None:
        _LEADER[0] = leader
        _key, leader_window, _leader_area, leader_region = by_key[leader]
        leader_state = current[leader]
        for key, window, area, region in entries:
            if key == leader:
                continue
            shift = shifts[key]
            first, last = _target_range(leader_window, leader_region, leader_state, window, region, shift)
            if _range_matches(region, first, last):
                continue
            if current.get(key) is None:
                _reset_view(window, area, region)
            _apply_range(window, area, region, first, last)
            current[key] = _measure(region, shift)
            moved = True

    _STATES.clear()
    _STATES.update(current)
    _remember_raw_views()
    return moved


_DRAW_SPACES = ("SpaceDopeSheetEditor", "SpaceGraphEditor", "SpaceNLA", "SpaceSequenceEditor")
_DRAW_HANDLES = []
_FAST_PENDING = [False]
# Region pointer -> (region x, width, first frame, last frame) as last aligned.
_RAW = {}


def _raw_view(region):
    view = region.view2d
    return (
        int(region.x), int(region.width),
        float(view.region_to_view(0.0, 0.0)[0]),
        float(view.region_to_view(float(region.width), 0.0)[0]),
    )


def _remember_raw_views():
    _RAW.clear()
    for _key, _window, _area, region in _time_regions():
        _RAW[int(region.as_pointer())] = _raw_view(region)


def _fast_sync():
    _FAST_PENDING[0] = False
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None or not link_enabled(wm):
        return None
    try:
        sync_linked_timelines()
    except DATA_ERRORS as exc:
        warn_once("timeline_link.sync", "Could not keep the linked timelines aligned", exc)
        _STATES.clear()
    return None


def _on_time_region_draw():
    """Align the others as soon as a linked editor redraws with a new view.

    Drawing must not change other regions, so this only compares four numbers
    and asks for an immediate one-shot timer, which Blender runs before the
    next redraw: the followers move in the same frame instead of up to a
    polling interval later.
    """
    if _FAST_PENDING[0]:
        return
    try:
        context = bpy.context
        region = context.region
        if region is None or region.type != "WINDOW" or not link_enabled(context.window_manager):
            return
        if not _space_is_time_editor(context.space_data):
            return
        current = _raw_view(region)
    except DATA_ERRORS:
        return
    old = _RAW.get(int(region.as_pointer()))
    if old is not None and old[:2] == current[:2]:
        span = max(abs(old[3] - old[2]), 1.0e-9)
        pixel = span / max(float(current[1]), 1.0)
        if abs(old[2] - current[2]) <= pixel * 0.25 and abs(old[3] - current[3]) <= pixel * 0.25:
            return
    _FAST_PENDING[0] = True
    try:
        bpy.app.timers.register(_fast_sync, first_interval=0.0)
    except (ValueError, RuntimeError):
        _FAST_PENDING[0] = False


def _register_draw_handlers():
    for name in _DRAW_SPACES:
        space = getattr(bpy.types, name, None)
        if space is None:
            continue
        try:
            handle = space.draw_handler_add(_on_time_region_draw, (), "WINDOW", "POST_PIXEL")
        except (TypeError, ValueError, RuntimeError):
            continue
        _DRAW_HANDLES.append((space, handle))


def _unregister_draw_handlers():
    for space, handle in _DRAW_HANDLES:
        try:
            space.draw_handler_remove(handle, "WINDOW")
        except (ValueError, RuntimeError):
            pass
    _DRAW_HANDLES.clear()
    try:
        if bpy.app.timers.is_registered(_fast_sync):
            bpy.app.timers.unregister(_fast_sync)
    except (ValueError, RuntimeError):
        pass
    _FAST_PENDING[0] = False
    _RAW.clear()


def _link_timer():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return _TICK_IDLE
    if not link_enabled(wm):
        _STATES.clear()
        _LEADER[0] = None
        return _TICK_IDLE
    try:
        sync_linked_timelines()
    except DATA_ERRORS as exc:
        warn_once("timeline_link.sync", "Could not keep the linked timelines aligned", exc)
        _STATES.clear()
    return _TICK_ACTIVE


def _ensure_timer():
    try:
        schedule("timeline_link.timer", _link_timer, first_interval=0.1, persistent=True)
    except DATA_ERRORS:
        pass


def _link_update(wm, context):
    _STATES.clear()
    _CLIPS.clear()
    _PLAYHEADS.clear()
    _SCENE_SYNC_SEEN.clear()
    area = getattr(context, "area", None)
    _LEADER_HINT[0] = int(area.as_pointer()) if area is not None and area.type in _TIME_SPACE_TYPES else None
    _LEADER[0] = None
    if link_enabled(wm):
        _ensure_timer()


def draw_link_toggle(self, context):
    space = getattr(context, "space_data", None)
    wm = getattr(context, "window_manager", None)
    if space is None or wm is None or not hasattr(wm, LINK_PROPERTY) or not _space_is_time_editor(space):
        return
    linked = link_enabled(wm)
    self.layout.prop(wm, LINK_PROPERTY, text="", icon="LINKED" if linked else "UNLINKED", toggle=True)


_HEADER_NAMES = ("DOPESHEET_HT_header", "GRAPH_HT_header", "NLA_HT_header", "SEQUENCER_HT_header")


def _register_headers():
    for name in _HEADER_NAMES:
        header = getattr(bpy.types, name, None)
        if header is None:
            continue
        for callback in tuple(getattr(header.draw, "_draw_funcs", ()) or ()):
            if getattr(callback, "__name__", "") == draw_link_toggle.__name__ and callback is not draw_link_toggle:
                try:
                    header.remove(callback)
                except (ValueError, RuntimeError):
                    pass
        header.append(draw_link_toggle)
        _HEADER_CALLBACKS.append(name)


def _unregister_headers():
    for name in _HEADER_CALLBACKS:
        header = getattr(bpy.types, name, None)
        if header is None:
            continue
        try:
            header.remove(draw_link_toggle)
        except (ValueError, RuntimeError):
            pass
    _HEADER_CALLBACKS.clear()


@persistent
def btl_timeline_link_load_post(*_args):
    _STATES.clear()
    _CLIPS.clear()
    _PLAYHEADS.clear()
    _SCENE_SYNC_SEEN.clear()
    _LEADER[0] = None
    _ensure_timer()


def register():
    bpy.types.WindowManager.btl_link_timelines = BoolProperty(
        name="Link Timelines",
        description=(
            "Link every timeline (Timeline, Dope Sheet, Graph Editor, NLA, Sequencer): "
            "the same frame sits at the same screen position in all of them, so the "
            "playhead and the start/end frames stay lined up, even when one editor has a "
            "wider channel list or an open sidebar. The editor you scroll or zoom leads"
        ),
        default=True,
        update=_link_update,
    )
    _register_headers()
    _register_draw_handlers()
    append_handler_once(bpy.app.handlers.load_post, btl_timeline_link_load_post)
    append_handler_once(bpy.app.handlers.frame_change_post, btl_timeline_link_frame_change)
    _ensure_timer()


def unregister():
    remove_handlers_by_name(bpy.app.handlers.load_post, btl_timeline_link_load_post.__name__)
    remove_handlers_by_name(bpy.app.handlers.frame_change_post, btl_timeline_link_frame_change.__name__)
    cancel("timeline_link.timer")
    _unregister_draw_handlers()
    _unregister_headers()
    _STATES.clear()
    _CLIPS.clear()
    _PLAYHEADS.clear()
    _SCENE_SYNC_SEEN.clear()
    _LEADER[0] = None
    _LEADER_HINT[0] = None
    try:
        del bpy.types.WindowManager.btl_link_timelines
    except (AttributeError, RuntimeError):
        pass


__all__ = (
    "LINK_PROPERTY",
    "draw_link_toggle",
    "link_enabled",
    "sync_linked_timelines",
)
