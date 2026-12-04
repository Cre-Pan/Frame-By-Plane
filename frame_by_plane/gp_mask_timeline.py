"""Grease Pencil Mask keys in the Timeline and Dope Sheet.

Blender lists the keys of the selected objects only. A Grease Pencil Mask is
a separate object that stays hidden while its layer is selected, so its
drawings vanished from the Timeline as soon as the mask editing ended. This
module draws the keys of the masks used by the selected layers on the summary
row of every Timeline and Dope Sheet, in the mask color, next to the layer's
own keys. While the mask itself is being edited it is selected and Blender
shows its keys natively, so nothing is drawn then.
"""

from __future__ import annotations

import bpy

from .runtime import FBP_DATA_ERRORS, fbp_warn_once


# Mask key colors: fill and outline, like a Blender keyframe but tinted.
_KEY_FILL = (0.45, 0.85, 1.0, 1.0)
_KEY_OUTLINE = (0.0, 0.0, 0.0, 0.85)
_DRAW_HANDLES = []
# The first channel row starts below the band of frame numbers, which is
# 1.2 widget units tall (UI_TIME_SCRUB_MARGIN_Y in Blender).
_FIRST_CHANNEL_TOP = 24.0


def _selected_rigs(context):
    try:
        from .layers import get_selected_fbp_roots
        return tuple(get_selected_fbp_roots(context) or ())
    except (ImportError, *FBP_DATA_ERRORS):
        return ()


def mask_key_frames(context):
    """Frames of the mask keys to draw for the current selection."""
    rigs = _selected_rigs(context)
    if not rigs:
        return ()
    try:
        from .grease_pencil_bridge import gp_mask_timeline_frames
    except ImportError:
        return ()
    return gp_mask_timeline_frames(getattr(context, "scene", None), rigs, skip_selected=True)


def _summary_row_center(context, region):
    """Region y of the middle of the first (summary) channel row."""
    try:
        scale = float(context.preferences.system.ui_scale)
    except FBP_DATA_ERRORS:
        scale = 1.0
    channel_height = 0.8 * 20.0 * scale
    first_top = _FIRST_CHANNEL_TOP * scale
    _x, y = region.view2d.view_to_region(0.0, -first_top - channel_height * 0.5, clip=False)
    return y, channel_height


def _diamond(cx, cy, radius):
    return (
        (cx, cy - radius), (cx + radius, cy), (cx, cy + radius),
        (cx, cy - radius), (cx, cy + radius), (cx - radius, cy),
    )


def _draw_mask_keys():
    context = bpy.context
    try:
        space = context.space_data
        if space is None or space.type != "DOPESHEET_EDITOR":
            return
        if space.mode not in {"TIMELINE", "DOPESHEET"}:
            return
        region = context.region
        if region is None or region.type != "WINDOW":
            return
    except FBP_DATA_ERRORS:
        return
    frames = mask_key_frames(context)
    if not frames:
        return
    try:
        import gpu
        from gpu_extras.batch import batch_for_shader
        center_y, channel_height = _summary_row_center(context, region)
        radius = max(3.0, channel_height * 0.32)
        view2d = region.view2d
        fill = []
        outline = []
        for frame in frames:
            x, _y = view2d.view_to_region(float(frame), 0.0, clip=False)
            if x < -radius or x > region.width + radius:
                continue
            outline.extend(_diamond(x, center_y, radius + 1.0))
            fill.extend(_diamond(x, center_y, radius))
        if not fill:
            return
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        for coords, color in ((outline, _KEY_OUTLINE), (fill, _KEY_FILL)):
            batch = batch_for_shader(shader, "TRIS", {"pos": coords})
            shader.uniform_float("color", color)
            batch.draw(shader)
        gpu.state.blend_set("NONE")
    except Exception as exc:  # A draw callback must never raise.
        fbp_warn_once("gp_mask_timeline.draw", "Could not draw Grease Pencil Mask keys in the Timeline", exc)


def register():
    if bool(getattr(bpy.app, "background", False)):
        return
    if _DRAW_HANDLES:
        return
    try:
        handle = bpy.types.SpaceDopeSheetEditor.draw_handler_add(_draw_mask_keys, (), "WINDOW", "POST_PIXEL")
        _DRAW_HANDLES.append(handle)
    except (TypeError, ValueError, RuntimeError) as exc:
        fbp_warn_once("gp_mask_timeline.register", "Could not show Grease Pencil Mask keys in the Timeline", exc)


def unregister():
    while _DRAW_HANDLES:
        handle = _DRAW_HANDLES.pop()
        try:
            bpy.types.SpaceDopeSheetEditor.draw_handler_remove(handle, "WINDOW")
        except (TypeError, ValueError, RuntimeError):
            pass
