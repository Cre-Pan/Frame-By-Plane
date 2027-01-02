"""Insert Frames, Remove Frames and Retime Range.

Ideas from open-source animation add-ons (no code copied):
* Insert/Remove Frames: the "insert time" of Frameshift (rmp135/frameshift) and
  GP Toolbox (Samuel Bernou, GPL), the "blank frame" of 2D animation software:
  everything after the current frame moves later (or earlier) by N frames.
* Retime Range: Scene Retimer (GPL-3.0-or-later): the animation between two
  frames is stretched or squeezed to a new length and what follows moves with it.

Both move, in one step that Ctrl+Z takes back: the keys of the actions used in
the scene (objects, their data, shape keys, materials, world, scene), the
Grease Pencil frames, the timeline markers and the scene end (and the preview
range). With Only Selected, only the selected objects and their data.
"""

from __future__ import annotations

import math

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty

_EPS = 1.0e-4

def _round(value):
    """Half frames go up (Python's round() would send 12.5 to 12 and 13.5 to 14)."""
    return int(math.floor(value + 0.5))


_SCOPE_ITEMS = (
    ('ALL', "Whole Scene", "Every object of the scene, its data and materials, the world, the scene itself and the markers"),
    ('SELECTED', "Only Selected", "Only the selected objects and their data; markers and the scene range stay"),
)


# -- What moves ----------------------------------------------------------------------

def _id_with_animation(owner, out):
    if owner is None:
        return
    anim = getattr(owner, "animation_data", None)
    action = getattr(anim, "action", None) if anim is not None else None
    if action is not None and action not in out:
        out.append(action)


def _node_tree_actions(tree, out, seen):
    if tree is None or tree in seen:
        return
    seen.add(tree)
    _id_with_animation(tree, out)
    for node in getattr(tree, "nodes", ()):
        _node_tree_actions(getattr(node, "node_tree", None), out, seen)


def collect_targets(scene, objects=None):
    """Return (actions, grease_pencils) used by ``objects`` (default: the scene's)."""
    whole_scene = objects is None
    if whole_scene:
        objects = list(scene.objects)
    actions = []
    grease_pencils = []
    seen_trees = set()
    for obj in objects:
        _id_with_animation(obj, actions)
        data = getattr(obj, "data", None)
        if data is not None:
            _id_with_animation(data, actions)
            _id_with_animation(getattr(data, "shape_keys", None), actions)
            if isinstance(data, bpy.types.GreasePencil) and data not in grease_pencils:
                grease_pencils.append(data)
        for slot in getattr(obj, "material_slots", ()):
            material = slot.material
            if material is not None:
                _id_with_animation(material, actions)
                _node_tree_actions(material.node_tree, actions, seen_trees)
    if whole_scene:
        _id_with_animation(scene, actions)
        world = scene.world
        if world is not None:
            _id_with_animation(world, actions)
            _node_tree_actions(world.node_tree, actions, seen_trees)
        _node_tree_actions(getattr(scene, "compositing_node_group", None), actions, seen_trees)
    return actions, grease_pencils


def action_fcurves(action):
    for layer in action.layers:
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                yield from bag.fcurves


# -- Time maps -----------------------------------------------------------------------

class TimeMap:
    """``frame -> new frame``; ``drops(frame)`` for frames removed outright."""

    def __init__(self, func, drop=None, scale_at=None):
        self.func = func
        self._drop = drop
        self._scale_at = scale_at

    def __call__(self, frame):
        return self.func(frame)

    def drops(self, frame):
        return bool(self._drop and self._drop(frame))

    def scale_at(self, frame):
        """How much the time around ``frame`` stretches (for Bezier handles)."""
        return self._scale_at(frame) if self._scale_at else 1.0


def shift_map(after, amount):
    """Insert (amount > 0) or remove (amount < 0) frames after ``after``."""
    if amount >= 0:
        return TimeMap(lambda f: f + amount if f > after + _EPS else f)
    count = -amount

    def func(f):
        return f - count if f > after + count + _EPS else f

    def drop(f):
        return after + _EPS < f <= after + count + _EPS

    return TimeMap(func, drop)


def retime_map(start, end, new_length):
    """Stretch ``start..end`` to ``new_length`` frames, shifting what follows."""
    old = float(end - start)
    if old <= 0.0:
        raise ValueError("empty range")
    factor = float(new_length) / old
    delta = float(new_length) - old

    def func(f):
        if f < start - _EPS:
            return f
        if f <= end + _EPS:
            return start + (f - start) * factor
        return f + delta

    def scale_at(f):
        return factor if start - _EPS <= f <= end + _EPS else 1.0

    return TimeMap(func, scale_at=scale_at)


# -- Applying a map -------------------------------------------------------------------

def _first_frame_kept(frame, time_map):
    """The first whole frame after ``frame`` that is not removed."""
    frame = math.floor(frame) + 1
    while time_map.drops(frame):
        frame += 1
    return frame


def remap_fcurve(fcurve, time_map, snap=False):
    """Move the keys of ``fcurve``. Returns the number of keys that changed."""
    points = fcurve.keyframe_points
    if not len(points):
        return 0
    plan = []
    for index, point in enumerate(points):
        x = point.co.x
        if time_map.drops(x):
            new_x = None
            if point.interpolation == 'CONSTANT':
                # A value held beyond the removed frames (a drawing of a Stepped
                # animation) starts on the first frame that stays.
                held = _first_frame_kept(x, time_map)
                if index + 1 == len(points) or points[index + 1].co.x > held + _EPS:
                    new_x = time_map(held)
            plan.append((index, new_x))
            continue
        new_x = time_map(x)
        if snap and abs(new_x - x) > _EPS:
            new_x = float(_round(new_x))
        plan.append((index, new_x))
    # Keys that land on the same frame: the later one wins.
    taken = {}
    for index, new_x in plan:
        if new_x is not None:
            taken[round(new_x / _EPS)] = index
    keep = set(taken.values())
    changed = 0
    for index, new_x in plan:
        if new_x is None or index not in keep:
            continue
        point = points[index]
        x = point.co.x
        if abs(new_x - x) <= _EPS / 10 and abs(time_map.scale_at(x) - 1.0) <= 1.0e-9:
            continue
        scale = time_map.scale_at(x)
        left = point.handle_left.x - x
        right = point.handle_right.x - x
        point.co.x = new_x
        point.handle_left.x = new_x + left * scale
        point.handle_right.x = new_x + right * scale
        changed += 1
    removed = [index for index, new_x in plan if new_x is None or index not in keep]
    for index in sorted(removed, reverse=True):
        points.remove(points[index], fast=True)
    if changed or removed:
        fcurve.update()
    return changed + len(removed)


def _first_frame_held(layer, number, time_map):
    """The first frame that stays and still shows the drawing of the removed
    key ``number``, or None."""
    frame = _first_frame_kept(number, time_map)
    shown = layer.get_frame_at(frame)
    return frame if shown is not None and shown.frame_number == number else None


def remap_grease_pencil(grease_pencil, time_map):
    """Move the frames of every layer. Returns the number of frames moved or removed."""
    total = 0
    for layer in grease_pencil.layers:
        frames = layer.frames
        numbers = sorted(frame.frame_number for frame in frames)
        if not numbers:
            continue
        target = {}
        dropped = []
        for number in numbers:
            if time_map.drops(number):
                held = _first_frame_held(layer, number, time_map)
                if held is None:
                    dropped.append(number)
                else:
                    target[number] = _round(time_map(held))
                continue
            target[number] = _round(time_map(number))
        # Frames that land on the same number: the later one wins.
        winner = {}
        for number in numbers:
            if number in target:
                winner[target[number]] = number
        for number, new in list(target.items()):
            if winner[new] != number:
                dropped.append(number)
                del target[number]
        for number in dropped:
            frames.remove(number)
        moves = [(old, new) for old, new in target.items() if old != new]
        if not moves:
            total += len(dropped)
            continue
        # The map never changes the order of frames: moving right from the last
        # frame and left from the first, every target number is already free.
        moves.sort(reverse=moves[0][1] > moves[0][0])
        for old, new in moves:
            frames.move(old, new)
        total += len(moves) + len(dropped)
    if total:
        grease_pencil.update_tag()
    return total


def remap_markers(scene, time_map):
    count = 0
    for marker in list(scene.timeline_markers):
        if time_map.drops(marker.frame):
            scene.timeline_markers.remove(marker)
            count += 1
            continue
        new = _round(time_map(marker.frame))
        if new != marker.frame:
            marker.frame = new
            count += 1
    return count


def remap_scene_range(scene, time_map):
    def mapped(frame):
        if time_map.drops(frame):
            # A range end inside removed frames stops where they began.
            frame = math.floor(frame)
            while frame > -1_000_000 and time_map.drops(frame):
                frame -= 1
        return _round(time_map(frame))

    end = mapped(scene.frame_end)
    scene.frame_end = max(end, scene.frame_start)
    if scene.use_preview_range:
        preview_end = mapped(scene.frame_preview_end)
        scene.frame_preview_end = max(preview_end, scene.frame_preview_start)


def apply_time_map(scene, time_map, objects=None, snap=False, markers=True):
    """Apply ``time_map`` to everything Insert/Remove/Retime move. Returns counts."""
    actions, grease_pencils = collect_targets(scene, objects)
    keys = sum(remap_fcurve(fcurve, time_map, snap) for action in actions for fcurve in action_fcurves(action))
    frames = sum(remap_grease_pencil(gp, time_map) for gp in grease_pencils)
    moved_markers = 0
    if objects is None and markers:
        moved_markers = remap_markers(scene, time_map)
        remap_scene_range(scene, time_map)
    return {"keys": keys, "frames": frames, "markers": moved_markers}


# -- Operators -------------------------------------------------------------------------

def _default_scope(context):
    space = getattr(context, "space_data", None)
    dopesheet = getattr(space, "dopesheet", None) if space is not None else None
    if dopesheet is not None and getattr(dopesheet, "show_only_selected", False):
        return 'SELECTED'
    return 'ALL'


def _scope_objects(context, scope):
    if scope != 'SELECTED':
        return None
    return list(getattr(context, "selected_objects", ()) or ())


def _redraw(context):
    screen = getattr(context, "screen", None)
    for area in screen.areas if screen else ():
        if area.type in {"DOPESHEET_EDITOR", "GRAPH_EDITOR", "NLA_EDITOR", "VIEW_3D", "SEQUENCE_EDITOR"}:
            area.tag_redraw()


def _report(operator, counts):
    operator.report(
        {"INFO"},
        f"Moved {counts['keys']} keys, {counts['frames']} Grease Pencil frames, {counts['markers']} markers",
    )


class _ScopedTimeOperator:
    scope: EnumProperty(name="Affect", items=_SCOPE_ITEMS, default='ALL', options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.scene is not None


class ANIM_OT_btl_insert_frames(_ScopedTimeOperator, bpy.types.Operator):
    bl_idname = "anim.btl_insert_frames"
    bl_label = "Insert Frames"
    bl_description = (
        "Make room after the current frame: keys, Grease Pencil frames and markers after it "
        "move later by the given number of frames, and the scene gets longer"
    )
    bl_options = {"REGISTER", "UNDO"}

    amount: IntProperty(name="Frames", description="How many frames to insert", default=1, min=1, soft_max=100)

    def invoke(self, context, _event):
        self.scope = _default_scope(context)
        return self.execute(context)

    def execute(self, context):
        scene = context.scene
        counts = apply_time_map(
            scene, shift_map(scene.frame_current, self.amount), _scope_objects(context, self.scope)
        )
        _report(self, counts)
        _redraw(context)
        return {"FINISHED"}


class ANIM_OT_btl_remove_frames(_ScopedTimeOperator, bpy.types.Operator):
    bl_idname = "anim.btl_remove_frames"
    bl_label = "Remove Frames"
    bl_description = (
        "Take frames out after the current frame: keys, Grease Pencil frames and markers on "
        "them are deleted, the ones after move earlier and the scene gets shorter. A drawing "
        "still shown after them stays"
    )
    bl_options = {"REGISTER", "UNDO"}

    amount: IntProperty(name="Frames", description="How many frames to remove", default=1, min=1, soft_max=100)

    def invoke(self, context, _event):
        self.scope = _default_scope(context)
        return self.execute(context)

    def execute(self, context):
        scene = context.scene
        counts = apply_time_map(
            scene, shift_map(scene.frame_current, -self.amount), _scope_objects(context, self.scope)
        )
        _report(self, counts)
        _redraw(context)
        return {"FINISHED"}


class ANIM_OT_btl_retime_range(_ScopedTimeOperator, bpy.types.Operator):
    bl_idname = "anim.btl_retime_range"
    bl_label = "Retime Range"
    bl_description = (
        "Stretch or squeeze the animation between two frames to a new length: keys, Grease "
        "Pencil frames and markers inside move with it, everything after it follows"
    )
    bl_options = {"REGISTER", "UNDO"}

    frame_start: IntProperty(name="Start", description="First frame of the part to retime")
    frame_end: IntProperty(name="End", description="Last frame of the part to retime")
    new_length: IntProperty(
        name="New Length",
        description="Frames the part lasts after the retime (End minus Start now)",
        default=1,
        min=1,
    )
    snap: BoolProperty(
        name="Whole Frames",
        description="Keys that land between two frames go to the nearest whole frame",
        default=True,
    )

    def invoke(self, context, _event):
        scene = context.scene
        self.scope = _default_scope(context)
        if scene.use_preview_range:
            self.frame_start, self.frame_end = scene.frame_preview_start, scene.frame_preview_end
        else:
            self.frame_start, self.frame_end = scene.frame_start, scene.frame_end
        self.new_length = max(1, self.frame_end - self.frame_start)
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        col = layout.column(align=True)
        col.prop(self, "frame_start")
        col.prop(self, "frame_end")
        layout.prop(self, "new_length")
        old = self.frame_end - self.frame_start
        if old > 0:
            row = layout.row()
            row.alignment = 'RIGHT'
            row.label(text=f"{self.new_length / old:.0%}")
        layout.prop(self, "snap")
        layout.prop(self, "scope")

    def execute(self, context):
        if self.frame_end <= self.frame_start:
            self.report({"WARNING"}, "End must come after Start")
            return {"CANCELLED"}
        time_map = retime_map(self.frame_start, self.frame_end, self.new_length)
        counts = apply_time_map(context.scene, time_map, _scope_objects(context, self.scope), snap=self.snap)
        _report(self, counts)
        _redraw(context)
        return {"FINISHED"}


class DOPESHEET_MT_btl_time(bpy.types.Menu):
    bl_idname = "DOPESHEET_MT_btl_time"
    bl_label = "Time"

    def draw(self, _context):
        layout = self.layout
        layout.operator_context = 'INVOKE_DEFAULT'
        layout.operator(ANIM_OT_btl_insert_frames.bl_idname, icon="ADD")
        layout.operator(ANIM_OT_btl_remove_frames.bl_idname, icon="REMOVE")
        layout.separator()
        layout.operator(ANIM_OT_btl_retime_range.bl_idname, icon="MOD_TIME")


def draw_time_menu(self, _context):
    layout = self.layout
    layout.separator()
    layout.menu(DOPESHEET_MT_btl_time.bl_idname, icon="TIME")


_MENUS = ("DOPESHEET_MT_key", "GRAPH_MT_key", "TIME_MT_view", "DOPESHEET_MT_context_menu")
_CLASSES = (ANIM_OT_btl_insert_frames, ANIM_OT_btl_remove_frames, ANIM_OT_btl_retime_range, DOPESHEET_MT_btl_time)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    for name in _MENUS:
        menu = getattr(bpy.types, name, None)
        if menu is not None:
            menu.append(draw_time_menu)


def unregister():
    for name in _MENUS:
        menu = getattr(bpy.types, name, None)
        if menu is not None:
            try:
                menu.remove(draw_time_menu)
            except (ValueError, RuntimeError):
                pass
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
