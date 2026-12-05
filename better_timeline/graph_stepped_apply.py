"""Apply the Stepped F-Curve modifier of the Graph Editor as real keyframes.

Blender's own way is Channel > Bake Channels with Interpolation set to
Constant, but there the step and the frame range must be typed again by hand
and the whole modifier stack of the selected channels is baked. "Apply"
reads the step, the offset and the start/end limits of the Stepped modifier
itself: on each frame where the curve jumps to a new step it puts a keyframe
with Constant interpolation and the value the curve shows on that frame, then
removes the modifier. The curve looks exactly the same afterwards, on every
whole frame, and Ctrl+Z brings the modifier back.

Like applying a mesh modifier, the modifiers above the Stepped one in the
stack (Noise, Cycles...) are applied with it; the ones below it stay.
"""

from __future__ import annotations

import math

import bpy
from bpy.props import BoolProperty


_VALUE_TOLERANCE = 1.0e-6
# Frames sampled at most for one curve: a safety net against a runaway range
# (for example a Cycles modifier with Stepped limits far away).
_MAX_SAMPLES = 200_000


def _stepped_modifiers(fcurve):
    return [mod for mod in fcurve.modifiers if mod.type == "STEPPED"]


def _stepped_time(modifier, frame):
    """Time Blender evaluates the curve at, same rule as ``fcm_stepped_time``."""
    if modifier.use_frame_start and frame < modifier.frame_start:
        return frame
    if modifier.use_frame_end and frame > modifier.frame_end:
        return frame
    step = float(modifier.frame_step)
    if step == 0.0:
        return frame
    # C truncates toward zero, not floor.
    block = int((frame - modifier.frame_offset) / step)
    return block * step + modifier.frame_offset


def _key_range(fcurve):
    points = fcurve.keyframe_points
    if not len(points):
        return None
    frames = [point.co.x for point in points]
    return min(frames), max(frames)


def _bake_range(fcurve, modifier, scene, baked_modifiers):
    """Whole frames to bake: the key range, widened when needed."""
    start = end = None
    keys = _key_range(fcurve)
    if keys is not None:
        start, end = keys
        # The step that holds the last key starts before it: one more step
        # reaches the frame where the curve shows the last key value.
        end += abs(float(modifier.frame_step))
    other_effects = any(mod != modifier for mod in baked_modifiers)
    if keys is None or other_effects:
        # Modifiers that make values outside the keys (Generator, Noise,
        # Cycles...): cover the scene range too.
        scene_start, scene_end = float(scene.frame_start), float(scene.frame_end)
        start = scene_start if start is None else min(start, scene_start)
        end = scene_end if end is None else max(end, scene_end)
    if modifier.use_frame_start:
        start = max(start, float(modifier.frame_start))
    if modifier.use_frame_end:
        end = min(end, float(modifier.frame_end))
    # Modifier own Restrict Frame Range: outside it the modifier does nothing.
    if modifier.use_restricted_range:
        start = max(start, float(modifier.frame_start))
        end = min(end, float(modifier.frame_end))
    first = math.floor(start)
    last = math.ceil(end)
    if last < first:
        return None
    return first, last


def _sample(fcurve, modifier, first, last):
    """Return [(frame, value)] for the first frame of every step."""
    samples = []
    previous_time = None
    previous_value = None
    for frame in range(first, last + 1):
        time = _stepped_time(modifier, float(frame))
        value = fcurve.evaluate(float(frame))
        jumped = previous_time is None or abs(time - previous_time) > 1.0e-6
        # Influence, blend in/out or a restricted range can make the value
        # move inside one step: a key keeps that change too.
        changed = previous_value is not None and abs(value - previous_value) > _VALUE_TOLERANCE
        if jumped or changed:
            samples.append((float(frame), value))
        previous_time = time
        previous_value = value
    return samples


def _bridge_samples(fcurve, first, last):
    return [(float(frame), fcurve.evaluate(float(frame))) for frame in range(first, last + 1)]


def _freeze_handles(point):
    """Keep the handles where they are when the neighbor keys change."""
    for side in ("handle_left_type", "handle_right_type"):
        kind = getattr(point, side)
        if kind in {"AUTO", "AUTO_CLAMPED"}:
            setattr(point, side, "ALIGNED")
        elif kind == "VECTOR":
            setattr(point, side, "FREE")


def apply_stepped_modifier(fcurve, modifier, scene):
    """Bake ``modifier`` (and the modifiers above it) into constant keys.

    Returns the number of keys written, or ``None`` when nothing was baked.
    """
    modifiers = list(fcurve.modifiers)
    index = next(i for i, mod in enumerate(modifiers) if mod == modifier)
    baked = [mod for mod in modifiers[: index + 1] if not mod.mute]
    later = modifiers[index + 1:]

    bake_range = _bake_range(fcurve, modifier, scene, baked)
    if bake_range is None or bake_range[1] - bake_range[0] + 1 > _MAX_SAMPLES:
        return None
    first, last = bake_range

    # Sample only what this modifier and the ones above it make: the modifiers
    # below stay on the curve and must not be baked in twice.
    muted = [(mod, mod.mute) for mod in later]
    for mod, _state in muted:
        mod.mute = True
    try:
        samples = _sample(fcurve, modifier, first, last)
    finally:
        for mod, state in muted:
            mod.mute = state

    # The extra step past the last key often repeats its value: no key there.
    while len(samples) > 1 and abs(samples[-1][1] - samples[-2][1]) <= _VALUE_TOLERANCE:
        samples.pop()
    if not samples:
        return None

    points = fcurve.keyframe_points
    before_keys = [p.co.x for p in points if p.co.x < first - 1.0e-4]
    after_keys = [p.co.x for p in points if p.co.x > last + 1.0e-4]
    # Start/End limits leave keys outside the baked range. Their curve between
    # them must not change: freeze their handles, and bake the two segments
    # that cross into the range frame by frame.
    bridge = []
    if before_keys:
        bridge += _bridge_samples(fcurve, math.floor(max(before_keys)) + 1, first - 1)
    if after_keys:
        bridge += _bridge_samples(fcurve, last + 1, math.ceil(min(after_keys)) - 1)
    for point in points:
        if point.co.x < first - 1.0e-4 or point.co.x > last + 1.0e-4:
            _freeze_handles(point)
    if before_keys:
        last_before = max(range(len(points)), key=lambda i: points[i].co.x if points[i].co.x < first - 1.0e-4 else -math.inf)
        points[last_before].interpolation = "LINEAR"

    # Keys inside the baked range are replaced; the ones outside stay.
    for point in reversed(list(points)):
        if first - 1.0e-4 <= point.co.x <= last + 1.0e-4:
            points.remove(point, fast=True)
    for frame, value in bridge:
        point = points.insert(frame, value, options={"FAST"})
        point.interpolation = "LINEAR"
        _freeze_handles(point)
    for frame, value in samples:
        point = points.insert(frame, value, options={"FAST"})
        point.interpolation = "CONSTANT"

    # Muted modifiers above the Stepped one did nothing to the samples: they
    # stay, still muted, like everything below it.
    for mod in baked:
        fcurve.modifiers.remove(mod)
    fcurve.update()
    return len(samples)


def _target_curves(context, only_active):
    if only_active:
        fcurve = getattr(context, "active_editable_fcurve", None)
        return [fcurve] if fcurve is not None else []
    curves = list(getattr(context, "selected_editable_fcurves", None) or ())
    active = getattr(context, "active_editable_fcurve", None)
    if active is not None and active not in curves:
        curves.append(active)
    return curves


class GRAPH_OT_btl_apply_stepped(bpy.types.Operator):
    bl_idname = "graph.btl_apply_stepped"
    bl_label = "Apply Stepped"
    bl_description = (
        "Turn the Stepped modifier into keyframes: a key with Constant interpolation on the "
        "first frame of every step, then the modifier is removed. The curve looks the same. "
        "Modifiers above it in the stack are applied with it"
    )
    bl_options = {"REGISTER", "UNDO"}

    only_active: BoolProperty(
        name="Only Active",
        description="Apply only on the active F-Curve; off: on every selected F-Curve",
        default=True,
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        if context.area is None or context.area.type != "GRAPH_EDITOR":
            cls.poll_message_set("Works in the Graph Editor")
            return False
        curves = _target_curves(context, only_active=False)
        if not any(_stepped_modifiers(fcurve) for fcurve in curves):
            cls.poll_message_set("No Stepped modifier on the active or selected F-Curves")
            return False
        return True

    def execute(self, context):
        scene = context.scene
        curves = [fcurve for fcurve in _target_curves(context, self.only_active) if _stepped_modifiers(fcurve)]
        if not curves:
            self.report({"WARNING"}, "No Stepped modifier to apply")
            return {"CANCELLED"}
        applied = 0
        skipped = 0
        keys = 0
        for fcurve in curves:
            # The last Stepped modifier of the stack, with everything above.
            modifier = _stepped_modifiers(fcurve)[-1]
            if modifier.mute:
                skipped += 1
                continue
            written = apply_stepped_modifier(fcurve, modifier, scene)
            if written is None:
                skipped += 1
                continue
            applied += 1
            keys += written
        if not applied:
            self.report({"WARNING"}, "Nothing applied: the Stepped modifier is muted or its frame range is empty")
            return {"CANCELLED"}
        message = f"Stepped applied on {applied} F-Curve(s), {keys} keys"
        if skipped:
            message += f" ({skipped} skipped: muted or empty range)"
        self.report({"INFO"}, message)
        for area in context.screen.areas if context.screen else ():
            if area.type in {"GRAPH_EDITOR", "DOPESHEET_EDITOR", "TIMELINE", "VIEW_3D"}:
                area.tag_redraw()
        return {"FINISHED"}


class GRAPH_PT_btl_stepped_apply(bpy.types.Panel):
    """Shown under Blender's Modifiers panel when the active curve has Stepped."""

    bl_space_type = "GRAPH_EDITOR"
    bl_region_type = "UI"
    bl_category = "Modifiers"
    bl_label = "Stepped"
    bl_options = {"HIDE_HEADER"}

    @classmethod
    def poll(cls, context):
        fcurve = getattr(context, "active_editable_fcurve", None)
        return fcurve is not None and bool(_stepped_modifiers(fcurve))

    def draw(self, context):
        layout = self.layout
        row = layout.row(align=True)
        row.scale_y = 1.2
        op = row.operator(GRAPH_OT_btl_apply_stepped.bl_idname, text="Apply Stepped", icon="IPO_CONSTANT")
        op.only_active = True
        selected = [
            fcurve
            for fcurve in (getattr(context, "selected_editable_fcurves", None) or ())
            if _stepped_modifiers(fcurve)
        ]
        if len(selected) > 1:
            op = row.operator(GRAPH_OT_btl_apply_stepped.bl_idname, text="All Selected")
            op.only_active = False


def draw_channel_menu(self, context):
    layout = self.layout
    layout.separator()
    op = layout.operator(GRAPH_OT_btl_apply_stepped.bl_idname, text="Apply Stepped Modifiers", icon="IPO_CONSTANT")
    op.only_active = False


_CLASSES = (GRAPH_OT_btl_apply_stepped, GRAPH_PT_btl_stepped_apply)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    menu = getattr(bpy.types, "GRAPH_MT_channel", None)
    if menu is not None:
        menu.append(draw_channel_menu)


def unregister():
    menu = getattr(bpy.types, "GRAPH_MT_channel", None)
    if menu is not None:
        try:
            menu.remove(draw_channel_menu)
        except (ValueError, RuntimeError):
            pass
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass


__all__ = ("apply_stepped_modifier", "GRAPH_OT_btl_apply_stepped")
