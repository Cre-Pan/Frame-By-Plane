"""Release notes and user-initiated feedback links for Frame By Plane.

The What's New dialog may appear once after an installed release-family update. Review links
are shown only inside extension preferences and are never opened or prompted
automatically. No telemetry, project data or automatic messages are sent.
"""

from __future__ import annotations

import time
from pathlib import Path

import bpy
from bpy.props import BoolProperty
from bpy.types import Operator

from .constants import FBP_FEEDBACK_RELEASE, FBP_PUBLIC_VERSION_STRING, fbp_icon
from .interface_preferences import fbp_get_addon_preferences
from .registration import register_classes, unregister_classes
from .runtime import (
    FBP_DATA_ERRORS,
    fbp_render_mutation_blocked,
    fbp_undo_guard_active,
    fbp_registration_busy,
    fbp_warn,
)
from .safe_tasks import schedule_once, scheduled_task_pending
from .ui_style import label_multiline
from .common import rna_pointer as _feedback_pointer
from . import better_splash


# True while the native What's New dialog is on screen, so the automatic
# prompt is not queued a second time behind it.
_WHATS_NEW_DIALOG_OPEN = False


FBP_REVIEW_URL = "https://extensions.blender.org/add-ons/frame-by-plane/reviews/"
FBP_SUPPORT_URL = "https://github.com/Cre-Pan/Frame-By-Plane/issues/new"
FBP_WHATS_NEW_URL = "https://extensions.blender.org/add-ons/frame-by-plane/#new"
FBP_CURRENT_RELEASE = FBP_FEEDBACK_RELEASE
FBP_PUBLIC_RELEASE = FBP_PUBLIC_VERSION_STRING

# The release notes are a native Blender dialog: no artwork to redraw for
# every release, and it follows the user's theme and UI scale.
FBP_WHATS_NEW_DIALOG_WIDTH = 520
FBP_WHATS_NEW_DIALOG_HEIGHT = 420
FBP_FEEDBACK_SCREEN_MARGIN = 18
# Keep the automatic release-splash state across an in-place extension reload.
# The normal presentation window is deliberately short, but time spent inside
# Preferences is suspended: an update performed there must wait until the user
# closes/leaves Preferences instead of opening a dialog inside that editor.
_FBP_AUTO_PROMPT_RELEASE = str(globals().get("_FBP_AUTO_PROMPT_RELEASE", "") or "")
_FBP_AUTO_PROMPT_DEADLINE = float(globals().get("_FBP_AUTO_PROMPT_DEADLINE", 0.0) or 0.0)
FBP_AUTO_PROMPT_WINDOW_SECONDS = 30.0
FBP_AUTO_PROMPT_PREFERENCES_POLL_SECONDS = 0.50

# Keep the public update popup deliberately user-facing. Internal audits and release-gate mechanics belong in diagnostic reports,
# not in the first screen shown after an update.
FBP_PUBLIC_RELEASE_ITEMS = (
    (
        "Better Add-ons",
        "Better Timeline, Better Grease Pencil and Better Image Editor are now separate "
        "add-ons that work in any project. Enable them once: they copy your settings.",
        "PLUGIN",
    ),
    (
        "Faster Masks",
        "Grease Pencil masks and the Mask Stack rebuild in a fraction of the time.",
        "MOD_MASK",
    ),
    (
        "Undo You Can Trust",
        "Each Pen line, Ctrl+G and Tab into Edit Mode is one Ctrl+Z step.",
        "LOOP_BACK",
    ),
    (
        "Cleaner Plane Effects",
        "Blurs stay clean at large radii, and Seed works again in every effect.",
        "SHADERFX",
    ),
    (
        "Blender 5.2 LTS and 5.3",
        "One package for both versions.",
        "BLENDER",
    ),
)




def _preferences(context=None):
    try:
        return fbp_get_addon_preferences(context)
    except FBP_DATA_ERRORS:
        return None


def _install_stamp():
    """Identify this installation of the package, not only its version.

    Installing an extension (from Blender Extensions or by drag and drop)
    extracts fresh files, so the package's modification time changes even when
    the same version is installed again. A normal Blender start keeps it.
    """
    try:
        stamp = Path(__file__).resolve().with_name("__init__.py").stat().st_mtime_ns
    except OSError:
        stamp = 0
    return f"{FBP_CURRENT_RELEASE}:{stamp}"


def _whats_new_is_pending(prefs):
    """Show the release splash once after every installation or update.

    A fresh install (no stored version), a different version and a reinstall
    of the same version (new install stamp) all count as an installation.
    Starting Blender again with the same installed files does not.
    """
    if prefs is None:
        return False
    try:
        if not bool(getattr(prefs, "whats_new_enabled", True)):
            return False
        seen = str(getattr(prefs, "whats_new_last_seen_version", "") or "").strip()
        if seen != FBP_CURRENT_RELEASE:
            return True
        stamp = str(getattr(prefs, "whats_new_install_stamp", "") or "").strip()
        return stamp != _install_stamp()
    except FBP_DATA_ERRORS:
        return False


def _save_feedback_preferences_soon():
    """Persist the feedback dismissal flag outside the current Blender session."""
    if bool(getattr(bpy.app, "background", False)):
        return False

    def _save():
        try:
            bpy.ops.wm.save_userpref()
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not persist Frame By Plane feedback preferences", exc)
        return None

    try:
        return bool(schedule_once(
            "feedback.save_preferences", _save, first_interval=0.05
        ))
    except FBP_DATA_ERRORS:
        return False


def _mark_whats_new_seen(prefs, *, persist=True):
    if prefs is None:
        return False
    try:
        current_value = str(getattr(prefs, "whats_new_last_seen_version", "") or "")
        current_stamp = str(getattr(prefs, "whats_new_install_stamp", "") or "")
        stamp = _install_stamp()
        prefs.whats_new_last_seen_version = FBP_CURRENT_RELEASE
        try:
            prefs.whats_new_install_stamp = stamp
        except FBP_DATA_ERRORS:
            pass
        if bool(persist) and (current_value != FBP_CURRENT_RELEASE or current_stamp != stamp):
            _save_feedback_preferences_soon()
        return True
    except FBP_DATA_ERRORS:
        return False


def _feedback_area_and_region(screen):
    """Return the best area/region pair for centered feedback UI.

    A visible 3D View is preferred so release prompts feel attached
    to the main creative workspace. When a workspace has no 3D View, the
    largest available editor is used and the cursor is placed at screen centre.
    """
    if screen is None:
        return None, None
    try:
        areas = tuple(getattr(screen, "areas", ()) or ())
    except FBP_DATA_ERRORS:
        return None, None
    if not areas:
        return None, None

    view_areas = tuple(area for area in areas if str(getattr(area, "type", "")) == 'VIEW_3D')
    candidates = view_areas or areas
    area = max(
        candidates,
        key=lambda item: max(1, int(getattr(item, "width", 1) or 1))
        * max(1, int(getattr(item, "height", 1) or 1)),
    )
    try:
        regions = tuple(getattr(area, "regions", ()) or ())
    except FBP_DATA_ERRORS:
        regions = ()
    region = next(
        (item for item in regions if str(getattr(item, "type", "")) == 'WINDOW'),
        None,
    )
    return area, region


def _feedback_screen_bounds(screen):
    """Return the Blender-window bounds described by all visible areas."""
    try:
        areas = tuple(getattr(screen, "areas", ()) or ()) if screen is not None else ()
    except FBP_DATA_ERRORS:
        areas = ()
    if not areas:
        return None
    try:
        min_x = min(int(getattr(item, "x", 0) or 0) for item in areas)
        min_y = min(int(getattr(item, "y", 0) or 0) for item in areas)
        max_x = max(
            int(getattr(item, "x", 0) or 0)
            + max(1, int(getattr(item, "width", 1) or 1))
            for item in areas
        )
        max_y = max(
            int(getattr(item, "y", 0) or 0)
            + max(1, int(getattr(item, "height", 1) or 1))
            for item in areas
        )
    except FBP_DATA_ERRORS:
        return None
    return min_x, min_y, max_x, max_y


def _feedback_center_coordinates(screen, area=None, region=None):
    """Return the geometric centre of the complete Blender window.

    ``area`` and ``region`` remain accepted for backwards compatibility and
    for the context override used to invoke the operator, but feedback windows
    are intentionally centred on the complete screen rather than one editor.
    """
    del area, region
    bounds = _feedback_screen_bounds(screen)
    if bounds is None:
        return None
    min_x, min_y, max_x, max_y = bounds
    return (min_x + max_x) // 2, (min_y + max_y) // 2


def _feedback_ui_scale(context):
    """Return the UI scale used to translate dialog units into window pixels."""
    try:
        preferences = getattr(context, "preferences", None)
        system = getattr(preferences, "system", None)
        value = float(getattr(system, "ui_scale", 1.0) or 1.0)
    except FBP_DATA_ERRORS:
        value = 1.0
    return max(0.75, min(3.0, value))


def _feedback_popup_anchor_coordinates(
    context,
    screen,
    *,
    popup_width,
    popup_height,
):
    """Return Blender's top-centre popup anchor for a centred dialog body.

    Desktop Blender places these feedback windows below the event Y position.
    Supplying the screen centre therefore centres only the popup's top pivot and
    makes the complete dialog appear too low.  This helper compensates for the
    popup dimensions and clamps the result inside the active Blender window.
    """
    bounds = _feedback_screen_bounds(screen)
    centre = _feedback_center_coordinates(screen)
    if bounds is None or centre is None:
        return None

    min_x, min_y, max_x, max_y = bounds
    scale = _feedback_ui_scale(context)
    width = max(1, int(round(float(popup_width) * scale)))
    height = max(1, int(round(float(popup_height) * scale)))
    margin = max(4, int(round(FBP_FEEDBACK_SCREEN_MARGIN * scale)))

    # Blender uses the event as a top-centre style anchor for these two popup
    # APIs.  Move it up by half the body height so the body centre aligns with
    # the actual Blender-window centre.
    anchor_x = int(centre[0])
    anchor_y = int(centre[1] + height * 0.5)

    half_width = width // 2
    if max_x - min_x > width + margin * 2:
        anchor_x = max(min_x + margin + half_width, min(max_x - margin - half_width, anchor_x))
    else:
        anchor_x = int(centre[0])

    # The popup extends downward from the anchor. Keep both the title and the
    # lower action row visible when the window is smaller than the estimate.
    anchor_y = min(max_y - margin, anchor_y)
    if anchor_y - height < min_y + margin:
        anchor_y = min(max_y - margin, min_y + margin + height)

    return anchor_x, anchor_y


def _feedback_override(window, screen, area=None, region=None):
    override = {"window": window, "screen": screen}
    if area is not None:
        override["area"] = area
    if region is not None:
        override["region"] = region
    return override


def _feedback_resolve_ui_context(window_key, area_key=0, region_key=0):
    """Resolve live Window/Screen/Area/Region wrappers from primitive keys."""
    try:
        wm = getattr(bpy.context, "window_manager", None)
        windows = tuple(getattr(wm, "windows", ()) or ()) if wm is not None else ()
        window = next(
            (candidate for candidate in windows if _feedback_pointer(candidate) == int(window_key or 0)),
            None,
        )
        if window is None:
            return None
        screen = getattr(window, "screen", None)
        if screen is None:
            return None
        area = None
        if area_key:
            area = next(
                (candidate for candidate in tuple(getattr(screen, "areas", ()) or ())
                 if _feedback_pointer(candidate) == int(area_key)),
                None,
            )
        region = None
        if area is not None and region_key:
            region = next(
                (candidate for candidate in tuple(getattr(area, "regions", ()) or ())
                 if _feedback_pointer(candidate) == int(region_key)),
                None,
            )
        return window, screen, area, region
    except FBP_DATA_ERRORS:
        return None


def _restore_feedback_cursor(window, coordinates):
    if window is None or not coordinates:
        return None
    try:
        window.cursor_warp(int(coordinates[0]), int(coordinates[1]))
    except FBP_DATA_ERRORS:
        pass
    return None


def _schedule_feedback_cursor_restore(window, coordinates, *, delay=0.08):
    """Restore the cursor without retaining a Window RNA wrapper in a timer."""
    if window is None or not coordinates:
        return False
    try:
        window_key = int(window.as_pointer())
    except FBP_DATA_ERRORS:
        return False
    point = (int(coordinates[0]), int(coordinates[1]))

    def _restore():
        try:
            wm = getattr(bpy.context, "window_manager", None)
            current = next(
                (item for item in tuple(getattr(wm, "windows", ()) or ())
                 if int(item.as_pointer()) == window_key),
                None,
            )
        except FBP_DATA_ERRORS:
            current = None
        return _restore_feedback_cursor(current, point)

    return bool(schedule_once(
        f"feedback.cursor_restore:{window_key}",
        _restore,
        first_interval=max(0.01, float(delay)),
    ))


def _defer_centered_feedback_invoke(
    context,
    event,
    *,
    task_name,
    callback,
    popup_width,
    popup_height,
):
    """Reinvoke one feedback operator with a centred synthetic mouse event.

    Blender's popup APIs intentionally expose width but no x/y placement. The
    operator is therefore invoked on the next UI beat after temporarily warping
    the cursor to the centre of the largest 3D View. The original cursor
    location is restored immediately after the popup has been anchored.
    """
    if bool(getattr(bpy.app, "background", False)) or not callable(callback):
        return False

    window = getattr(context, "window", None)
    screen = getattr(context, "screen", None) or getattr(window, "screen", None)
    if window is None or screen is None:
        return False

    area, region = _feedback_area_and_region(screen)
    target = _feedback_popup_anchor_coordinates(
        context,
        screen,
        popup_width=popup_width,
        popup_height=popup_height,
    )
    if target is None:
        return False

    try:
        original = (int(getattr(event, "mouse_x", target[0])), int(getattr(event, "mouse_y", target[1])))
    except (TypeError, ValueError):
        original = target
    window_key = _feedback_pointer(window)
    area_key = _feedback_pointer(area)
    region_key = _feedback_pointer(region)
    if not window_key:
        return False

    def _invoke_centered():
        resolved = _feedback_resolve_ui_context(window_key, area_key, region_key)
        if resolved is None:
            return None
        current_window, current_screen, current_area, current_region = resolved
        override = _feedback_override(
            current_window, current_screen, current_area, current_region
        )
        try:
            current_window.cursor_warp(int(target[0]), int(target[1]))
            with bpy.context.temp_override(**override):
                callback()
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not centre Frame By Plane feedback UI", exc)
        finally:
            _schedule_feedback_cursor_restore(current_window, original)
        return None

    return schedule_once(
        str(task_name),
        _invoke_centered,
        first_interval=0.01,
    )


def _feedback_windows_show_preferences(windows):
    """Inspect a window snapshot without retaining any of its RNA wrappers."""
    try:
        for window in tuple(windows or ()):
            screen = getattr(window, "screen", None)
            areas = tuple(getattr(screen, "areas", ()) or ()) if screen else ()
            if any(
                str(getattr(area, "type", "") or "") == "PREFERENCES"
                for area in areas
            ):
                return True
    except FBP_DATA_ERRORS:
        # A window can disappear while its RNA list is being traversed. Treat
        # that beat as unsettled; the next poll resolves the live UI afresh.
        return True
    return False


def _feedback_preferences_open(window_manager=None):
    """Return whether any live Blender window is currently showing Preferences.

    Only primitive state escapes this function. In particular, no Window,
    Screen or Area RNA wrapper is retained while a dedicated Preferences window
    is being destroyed after an extension update.
    """
    if bool(getattr(bpy.app, "background", False)):
        return False
    try:
        wm = window_manager or getattr(bpy.context, "window_manager", None)
        windows = tuple(getattr(wm, "windows", ()) or ()) if wm else ()
        return _feedback_windows_show_preferences(windows)
    except FBP_DATA_ERRORS:
        return True


def _defer_auto_prompt_for_preferences(now):
    """Suspend expiry while Preferences owns the user's attention."""
    global _FBP_AUTO_PROMPT_DEADLINE
    _FBP_AUTO_PROMPT_DEADLINE = float(now) + FBP_AUTO_PROMPT_WINDOW_SECONDS
    return FBP_AUTO_PROMPT_PREFERENCES_POLL_SECONDS


def _feedback_window_context():
    """Return ``(window_context, retry_delay)`` for safe feedback UI."""
    if bool(getattr(bpy.app, "background", False)):
        return None, None
    if fbp_undo_guard_active() or fbp_render_mutation_blocked():
        return None, 0.75
    try:
        from .importer import fbp_fast_import_is_active
        if fbp_fast_import_is_active():
            return None, 0.5
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return None, 0.5

    wm = getattr(bpy.context, "window_manager", None)
    windows = tuple(getattr(wm, "windows", ()) or ()) if wm else ()
    if not windows:
        # During extension enable/startup the first window usually appears on
        # the following UI beat, so keep this retry deliberately short.
        return None, 0.10
    try:
        if any(bool(getattr(getattr(window, "screen", None), "is_animation_playing", False)) for window in windows):
            return None, 0.75
        if any(bool(getattr(scene, "fbp_background_render_running", False)) for scene in tuple(getattr(bpy.data, "scenes", ()) or ())):
            return None, 0.75
    except FBP_DATA_ERRORS:
        return None, 0.5

    for window in windows:
        screen = getattr(window, "screen", None)
        if screen is not None:
            area, region = _feedback_area_and_region(screen)
            return (window, screen, area, region), None
    return None, 0.10


def _try_show_whats_new_prompt():
    global _FBP_AUTO_PROMPT_RELEASE, _FBP_AUTO_PROMPT_DEADLINE
    if bool(getattr(bpy.app, "background", False)):
        return None
    if fbp_registration_busy():
        return 0.20
    prefs = _preferences()
    if not _whats_new_is_pending(prefs):
        _FBP_AUTO_PROMPT_DEADLINE = 0.0
        return None
    if _WHATS_NEW_DIALOG_OPEN:
        _FBP_AUTO_PROMPT_DEADLINE = 0.0
        return None

    now = time.monotonic()
    # Automatic release notes never interrupt Preferences. Keep the deadline
    # sliding while any Preferences editor/window exists, then use a freshly
    # resolved creative-workspace context as soon as the user leaves it.
    if _feedback_preferences_open():
        return _defer_auto_prompt_for_preferences(now)

    if _FBP_AUTO_PROMPT_DEADLINE and now > _FBP_AUTO_PROMPT_DEADLINE:
        # Do not permanently consume an update notice if Blender never reached
        # a safe presentation context. A later enable/restart may claim it.
        _FBP_AUTO_PROMPT_RELEASE = ""
        _FBP_AUTO_PROMPT_DEADLINE = 0.0
        return None

    window_context, retry_delay = _feedback_window_context()
    if window_context is None:
        return retry_delay

    window, screen, area, region = window_context
    try:
        with bpy.context.temp_override(**_feedback_override(window, screen, area, region)):
            # The GPU card centers itself. Complete its invocation in this UI
            # beat so a reload cannot drop a second, deferred invocation after
            # the automatic request has already been considered successful.
            result = bpy.ops.fbp.whats_new_prompt('INVOKE_DEFAULT', centered_invoke=True)
        if 'CANCELLED' in result:
            # Context can still be settling immediately after an extension
            # update. Retry on the next UI beat instead of waiting seconds.
            return 0.15
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not show Frame By Plane release notes", exc)
        return 0.25
    _FBP_AUTO_PROMPT_DEADLINE = 0.0
    return None


def _claim_auto_whats_new_prompt(*, now=None):
    """Claim this release's sole automatic splash opportunity."""
    global _FBP_AUTO_PROMPT_RELEASE, _FBP_AUTO_PROMPT_DEADLINE
    if _FBP_AUTO_PROMPT_RELEASE == FBP_CURRENT_RELEASE and (
        not _FBP_AUTO_PROMPT_DEADLINE
        or scheduled_task_pending("fbp_whats_new_prompt")
    ):
        return False
    # A positive deadline denotes an unshown request. Enable/reload may retire
    # the scheduler while Preferences is still open; allow that request to be
    # queued again. A presented popup has deadline zero and stays one-shot.
    current_time = time.monotonic() if now is None else float(now)
    _FBP_AUTO_PROMPT_RELEASE = FBP_CURRENT_RELEASE
    _FBP_AUTO_PROMPT_DEADLINE = current_time + FBP_AUTO_PROMPT_WINDOW_SECONDS
    return True


def fbp_schedule_whats_new_prompt(*, delay=0.0):
    """Offer release notes once after a new version is safely enabled."""
    global _FBP_AUTO_PROMPT_RELEASE, _FBP_AUTO_PROMPT_DEADLINE
    if bool(getattr(bpy.app, "background", False)):
        return False
    prefs = _preferences()
    if not _whats_new_is_pending(prefs):
        return False
    previous_release = _FBP_AUTO_PROMPT_RELEASE
    previous_deadline = _FBP_AUTO_PROMPT_DEADLINE
    if not _claim_auto_whats_new_prompt():
        return False
    accepted = bool(schedule_once(
        "fbp_whats_new_prompt",
        _try_show_whats_new_prompt,
        first_interval=max(0.0, float(delay)),
    ))
    if not accepted:
        # A transient registration/Undo gate must not consume the one automatic
        # opportunity. A later safe registration can claim it again.
        _FBP_AUTO_PROMPT_RELEASE = previous_release
        _FBP_AUTO_PROMPT_DEADLINE = previous_deadline
    return accepted


def _open_external_url(url):
    try:
        result = bpy.ops.wm.url_open(url=str(url))
        return bool(result and 'FINISHED' in result)
    except FBP_DATA_ERRORS as exc:
        fbp_warn(f"Could not open {url}", exc)
        return False


def _fbp_import_blf(gpu_module=None):
    try:
        blf_module = getattr(gpu_module, "blf", None) if gpu_module is not None else None
        if blf_module is not None:
            return blf_module
    except FBP_DATA_ERRORS:
        pass
    try:
        import blf as blf_module
        return blf_module
    except ImportError:
        return None


def _gpu_text(blf_module, text, x, y, size, color=(1.0, 1.0, 1.0, 1.0), *, font_id=0):
    try:
        blf_module.size(font_id, int(size))
        blf_module.color(font_id, *color)
        blf_module.position(font_id, float(x), float(y), 0.0)
        blf_module.draw(font_id, str(text))
    except FBP_DATA_ERRORS:
        pass


class FBP_OT_WhatsNewPrompt(Operator):
    bl_idname = "fbp.whats_new_prompt"
    bl_label = f"Frame By Plane {FBP_PUBLIC_RELEASE} — What’s New"
    bl_description = (
        "See the current Frame By Plane improvements"
    )

    force: BoolProperty(
        name="Show Again",
        description="Open the current release notes even if this version was already viewed",
        default=False,
        options={'SKIP_SAVE', 'HIDDEN'},
    )
    centered_invoke: BoolProperty(description='Toggle this option for the current release or support popup. Disabled keeps the data available but prevents this behavior from being applied.', 
        name="Centred Invocation",
        default=False,
        options={'SKIP_SAVE', 'HIDDEN'},
    )
    start_tutorial: BoolProperty(
        name="Open Tutorial",
        description="Open the interactive Frame By Plane Live Tutorial instead of the release notes",
        default=False,
        options={'SKIP_SAVE', 'HIDDEN'},
    )

    def invoke(self, context, event):
        global _WHATS_NEW_DIALOG_OPEN
        if bool(getattr(self, "start_tutorial", False)):
            _mark_whats_new_seen(_preferences(context))
            return bpy.ops.fbp.live_tutorial('INVOKE_DEFAULT')
        prefs = _preferences(context)
        if prefs is None:
            return {'CANCELLED'}
        if not bool(self.force) and not _whats_new_is_pending(prefs):
            return {'CANCELLED'}
        # Preferences open the dialog where the button is. Elsewhere it is
        # re-invoked once from the middle of the window.
        native_preferences = str(getattr(getattr(context, 'area', None), 'type', '') or '') == 'PREFERENCES'

        # Outside Preferences the release splash is the welcome deck of cards
        # shared with the Better add-ons (better_splash.py). The native dialog
        # below stays as the fallback when no editor can host it.
        pending = _whats_new_is_pending(prefs)
        if not native_preferences and not better_splash._automation_session() and better_splash.open_splash(
            context, "frame_by_plane", auto=pending
        ):
            # Closing the splash marks a pending release as seen (_splash_seen).
            _WHATS_NEW_DIALOG_OPEN = bool(pending)
            return {'FINISHED'}

        if not native_preferences and not bool(self.centered_invoke):
            force = bool(self.force)
            if _defer_centered_feedback_invoke(
                context,
                event,
                task_name="fbp_centered_whats_new_prompt",
                callback=lambda: bpy.ops.fbp.whats_new_prompt(
                    'INVOKE_DEFAULT',
                    force=force,
                    centered_invoke=True,
                ),
                popup_width=FBP_WHATS_NEW_DIALOG_WIDTH,
                popup_height=FBP_WHATS_NEW_DIALOG_HEIGHT,
            ):
                return {'FINISHED'}

        wm = context.window_manager
        try:
            result = wm.invoke_props_dialog(
                self,
                width=FBP_WHATS_NEW_DIALOG_WIDTH,
                title=self.bl_label,
                confirm_text="Got It",
                cancel_default=False,
            )
        except TypeError:
            result = wm.invoke_props_dialog(self, width=FBP_WHATS_NEW_DIALOG_WIDTH)
        # Mark the release as seen only from execute()/cancel(), after Blender
        # has actually presented and dismissed the dialog.
        if result and 'CANCELLED' not in result:
            _WHATS_NEW_DIALOG_OPEN = True
        return result

    def execute(self, context):
        global _WHATS_NEW_DIALOG_OPEN
        _WHATS_NEW_DIALOG_OPEN = False
        _mark_whats_new_seen(_preferences(context))
        return {'FINISHED'}

    def cancel(self, context):
        # Any explicit dismissal counts as viewed. Otherwise Blender reloads,
        # file-load handlers or extension re-enables can schedule the same
        # startup popup again, which feels like a first-run bug.
        global _WHATS_NEW_DIALOG_OPEN
        _WHATS_NEW_DIALOG_OPEN = False
        _mark_whats_new_seen(_preferences(context))

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=False)
        for title, description, icon_key in FBP_PUBLIC_RELEASE_ITEMS:
            item = col.column(align=True)
            item.label(text=title, icon=fbp_icon(icon_key, icon_key))
            detail = item.column(align=True)
            detail.active = False
            label_multiline(detail, str(description), width=70)
            col.separator(factor=0.4)

        row = layout.row(align=True)
        row.operator("fbp.open_whats_new_page", text="All Changes", icon=fbp_icon('URL'))
        row.operator("fbp.open_base_tutorial", text="Tutorial", icon=fbp_icon('HELP'))
        row.operator("fbp.open_support_page", text="Report a Bug", icon=fbp_icon('ERROR'))

        note = layout.row(align=False)
        note.active = False
        note.label(text="Shown once per update. No telemetry or project data is collected.")


class FBP_OT_OpenWhatsNewPage(Operator):
    bl_idname = "fbp.open_whats_new_page"
    bl_label = "Discover More"
    bl_description = (
        "Open the official Frame By Plane page on Blender Extensions, where the "
        "public What's New section and release notes are published"
    )

    def execute(self, context):
        if not _open_external_url(FBP_WHATS_NEW_URL):
            self.report({'WARNING'}, "Could not open the What's New page")
            return {'CANCELLED'}
        return {'FINISHED'}


class FBP_OT_OpenBaseTutorial(Operator):
    bl_idname = "fbp.open_base_tutorial"
    bl_label = "Tutorial"
    bl_description = "Open the interactive Frame By Plane Live Tutorial"

    def invoke(self, context, event):
        del event
        return bpy.ops.fbp.live_tutorial('INVOKE_DEFAULT')

    def execute(self, context):
        return bpy.ops.fbp.live_tutorial('INVOKE_DEFAULT')


class FBP_OT_OpenReviewPage(Operator):
    bl_idname = "fbp.open_review_page"
    bl_label = "Leave a Review"
    bl_description = (
        "Open the official Frame By Plane review page on Blender Extensions. "
        "Frame By Plane does not send any usage or project data"
    )

    def execute(self, context):
        if not _open_external_url(FBP_REVIEW_URL):
            self.report({'WARNING'}, "Could not open the review page")
            return {'CANCELLED'}

        return {'FINISHED'}


class FBP_OT_OpenSupportPage(Operator):
    bl_idname = "fbp.open_support_page"
    bl_label = "Report a Bug"
    bl_description = (
        "Open the public Frame By Plane GitHub issue page. Nothing is submitted "
        "automatically and you can review the report before posting"
    )

    def execute(self, context):
        if not _open_external_url(FBP_SUPPORT_URL):
            self.report({'WARNING'}, "Could not open the bug report page")
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (
    FBP_OT_WhatsNewPrompt,
    FBP_OT_OpenBaseTutorial,
    FBP_OT_OpenWhatsNewPage,
    FBP_OT_OpenReviewPage,
    FBP_OT_OpenSupportPage,
)


def quiesce_feedback_runtime():
    """Forget an open What's New dialog before Blender unregisters its class."""
    global _WHATS_NEW_DIALOG_OPEN
    was_open = _WHATS_NEW_DIALOG_OPEN
    _WHATS_NEW_DIALOG_OPEN = False
    return was_open


def _splash_pending():
    return _whats_new_is_pending(_preferences())


def _splash_seen():
    """The welcome splash was closed: the release counts as viewed."""
    global _WHATS_NEW_DIALOG_OPEN
    _WHATS_NEW_DIALOG_OPEN = False
    _mark_whats_new_seen(_preferences())


def register():
    if bool(getattr(bpy.app, "background", False)):
        return
    quiesce_feedback_runtime()
    register_classes(classes)
    try:
        better_splash.register(
            version=FBP_PUBLIC_RELEASE,
            pending=_splash_pending,
            mark_seen=_splash_seen,
            auto=False,
        )
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not register the Frame By Plane welcome splash", exc)
    fbp_schedule_whats_new_prompt(delay=0.80)


def unregister():
    quiesce_feedback_runtime()
    try:
        better_splash.unregister()
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not unregister the Frame By Plane welcome splash", exc)
    unregister_classes(classes)
