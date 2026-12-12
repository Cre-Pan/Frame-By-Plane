"""Grease Pencil canvas and mask operators, the canvas layer list helpers, the mask library and the Grease Pencil Canvas panel.

Moved out of grease_pencil_bridge.py unchanged. grease_pencil_bridge re-exports these
names for existing callers and reloads this module with itself.
"""

import time

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty
from bpy.types import Operator

from .grease_pencil_bridge import (
    DEFAULT_GP_MASK_BLUR,
    DEFAULT_GP_MASK_EXPAND,
    DEFAULT_GP_MASK_INVERT,
    DEFAULT_GP_MASK_PREVIEW_QUALITY,
    DEFAULT_GP_MASK_QUALITY,
    DEFAULT_GP_MASK_STROKE_WIDTH,
    FBP_DATA_ERRORS,
    GP_MASK_EFFECT_IDS,
    KEY_CANVAS_CLIPPING,
    KEY_CANVAS_SOLO,
    KEY_IS_MASK_IMAGE,
    KEY_MASK_BAKED,
    KEY_REFERENCE_OPACITY,
    Panel,
    _FBPLayoutProxy,
    _GP_MASK_BRUSH_RESTORE,
    _GP_MASK_DEBUG_STATE,
    _GP_MASK_IMAGE_RETIRED_AT,
    _active_canvas,
    _active_gp_brush_stroke_type,
    _apply_canvas_mask_to_binding,
    _apply_canvas_opacity,
    _canvas_pointer,
    _configure_gp_active_tool_after_mode,
    _configure_gp_mask_draw_context,
    _create_mask_canvas,
    _draw_gp_52_material_settings,
    _ensure_gp_current_keyframe,
    _ensure_gp_layer,
    _ensure_gp_material,
    _gp_canvas_enum_items,
    _gp_capture_runtime_targets,
    _gp_drawing_name_for_layer,
    _gp_drawing_owner_enum_items,
    _gp_mask_is_structural_edit_mode,
    _gp_resolve_runtime_targets,
    _gp_safe_set_owner_enum,
    _invalidate_gp_binding_cache,
    _new_canvas,
    _operator_canvas,
    _place_free_canvas_above_reference,
    _quarantine_gp_cycles_proxy,
    _refresh_canvas_dependencies,
    _refresh_layer_tree,
    _same_datablock,
    _select_canvas,
    _set_active_gp_brush_stroke_type,
    _set_drawing_canvas_owner,
    _shared_mask_image_for_binding,
    _start_gp_mask_live_poll,
    _tag_canvas,
    _unregister_runtime_canvas,
    alt_shortcut_label,
    any_gp_canvas_solo,
    clear_gp_canvas_solo,
    configure_layout,
    empty_state,
    fbp_find_id_by_runtime_key,
    fbp_obj_runtime_token,
    fbp_resolve_rig_from_any_object,
    fbp_set_rna_property_silent,
    fbp_warn,
    get_selected_fbp_roots,
    gp_canvas_for_rig,
    gp_canvas_owner,
    gp_canvas_solo_active,
    gp_canvases_for_rig,
    gp_mask_assignments,
    gp_mask_binding_is_shared,
    gp_mask_bindings,
    gp_mask_effect_for_target,
    gp_mask_slot_contract,
    gp_mask_users,
    hint_row,
    invoke_with_selection_modifiers,
    is_gp_canvas,
    is_gp_drawing_canvas,
    is_gp_mask_canvas,
    iter_scene_fbp_rigs,
    iter_scene_gp_canvases,
    object_in_view_layer,
    refresh_gp_mask,
    scene_has_gp_canvas,
    section_gap,
    section_header,
    sync_canvas_transform,
    sync_gp_canvas_visibility,
    sync_gp_mask_interaction_state,
    transient_get,
    transient_set,
    ui_icon,
    ui_icon_kwargs,
    ui_label_icon_kwargs,
)


def _use_fill_and_line_for_mask(context, canvas):
    """Draw masks as Fill + Line, so a closed shape masks its whole inside.

    With Blender's default Line strokes a mask only ever covered a thin line,
    which looked like a drawing on the layer rather than a mask. The brush's
    own stroke type comes back when the mask edit ends.
    """
    if not is_gp_mask_canvas(canvas):
        return False
    previous = _active_gp_brush_stroke_type(context, fallback="")
    if previous not in {"STROKE", "FILL", "BOTH"} or previous == "BOTH":
        return False
    if not _set_active_gp_brush_stroke_type(context, "BOTH"):
        return False
    _GP_MASK_BRUSH_RESTORE.setdefault("mode", previous)
    return True


def _restore_brush_after_mask_edit(context=None):
    previous = _GP_MASK_BRUSH_RESTORE.pop("mode", None)
    if previous:
        try:
            return _set_active_gp_brush_stroke_type(context or bpy.context, previous)
        except FBP_DATA_ERRORS:
            return False
    return False


def _enter_gp_draw_mode(context, canvas, *, tool="PRESERVE"):
    if canvas is None:
        return False
    _ensure_gp_layer(canvas)
    _ensure_gp_material(canvas)
    _ensure_gp_current_keyframe(canvas, context)
    if not _select_canvas(context, canvas):
        return False
    _configure_gp_mask_draw_context(context, canvas)
    # Enter native Paint Mode before touching an explicitly requested tool.
    # Calling tool_set_by_id while still in Object/Edit Mode can leave Blender
    # without a valid Grease Pencil brush for temporary Ctrl erasing.
    try:
        bpy.ops.object.mode_set(mode="PAINT_GREASE_PENCIL")
        if str(getattr(canvas, "mode", "")) != "PAINT_GREASE_PENCIL":
            return False
        _configure_gp_active_tool_after_mode(context, canvas, tool=tool)
        _use_fill_and_line_for_mask(context, canvas)
        _start_gp_mask_live_poll(canvas, scene=getattr(context, "scene", None))
        return True
    except FBP_DATA_ERRORS:
        return False


class FBP_OT_AddGreasePencilCanvas(Operator):
    bl_idname = "fbp.add_grease_pencil_canvas"
    bl_label = "Grease Pencil"
    bl_description = "Create a Grease Pencil Drawing Plane, linked to a Frame By Plane layer or free in world space"
    bl_options = {"REGISTER", "UNDO"}

    canvas_name: StringProperty(
        name="Name",
        description="Name of the Grease Pencil Drawing Plane",
        default="Grease Pencil",
    )
    owner_name: EnumProperty(
        name="Link to Plane",
        description="Choose a Frame By Plane layer or create the Grease Pencil independently",
        items=_gp_drawing_owner_enum_items,
    )
    placement_rig_name: StringProperty(
        name="Placement Reference",
        description="Internal selected Frame By Plane layer used to place an unlinked Drawing Plane at creation time",
        default="",
        options={"HIDDEN", "SKIP_SAVE"},
    )
    distance: FloatProperty(
        name="Distance",
        description="Signed offset from the linked image plane; negative places the drawing behind it",
        default=0.003, soft_min=-1.0, soft_max=1.0, precision=4,
    )
    offset_x: FloatProperty(description='Offset value for positioning the effect, mask, helper or generated element relative to its default placement.', name="Offset X", default=0.0, soft_min=-2.0, soft_max=2.0)
    offset_y: FloatProperty(description='Offset value for positioning the effect, mask, helper or generated element relative to its default placement.', name="Offset Y", default=0.0, soft_min=-2.0, soft_max=2.0)
    canvas_scale: FloatProperty(description='Size control for the generated result. Higher values increase visual coverage and may increase viewport cost.', name="Scale", default=1.0, min=0.001, soft_max=4.0)
    match_keyframes: BoolProperty(
        name="Match Keyframes with Plane",
        description="Create empty Grease Pencil drawings at every source image exposure",
        default=True,
    )
    auto_sync_timing: BoolProperty(
        name="Keep Timing Synced",
        description="Automatically update Grease Pencil exposure timing when the linked plane timing changes",
        default=False,
    )
    enter_draw_mode: BoolProperty(
        name="Start Drawing",
        description="Open Blender Grease Pencil Draw Mode after creation",
        default=False,
    )

    def invoke(self, context, _event):
        roots = tuple(get_selected_fbp_roots(context))
        if not roots:
            try:
                resolved = fbp_resolve_rig_from_any_object(getattr(context, "object", None), context)
                roots = (resolved,) if resolved is not None else ()
            except FBP_DATA_ERRORS:
                roots = ()
        reference = roots[0] if roots else None
        self.placement_rig_name = str(getattr(reference, "name", "") or "")
        # UNLINKED is the default: the Drawing Plane behaves as a new stack
        # layer, not as a helper bound to the selected image plane.  The
        # selected layer is still used as the initial placement reference.
        _gp_safe_set_owner_enum(self, context, "__FREE__")
        if reference is not None:
            self.canvas_name = _gp_drawing_name_for_layer(reference)
        else:
            self.canvas_name = "GP - Layer"
        # Created at once; the settings stay editable in Adjust Last Operation.
        return self.execute(context)

    def draw(self, context):
        layout = configure_layout(self.layout, property_split=True)
        layout.prop(self, "canvas_name", text="Name")
        layout.prop(self, "owner_name", text="Link to Plane")

        linked = self.owner_name != "__FREE__"
        layout.separator()
        col = layout.column(align=True)
        distance = col.column(align=True)
        distance.enabled = linked
        distance.prop(self, "distance", text="Distance")
        offsets = col.column(align=True)
        offsets.enabled = linked
        offsets.prop(self, "offset_x", text="Offset X")
        offsets.prop(self, "offset_y", text="Y")
        layout.prop(self, "canvas_scale", text="Scale")

        layout.separator()
        col = layout.column(heading="Timing")
        sub = col.column()
        sub.enabled = linked
        sub.prop(self, "match_keyframes", text="Match Plane Keys")
        sub.prop(self, "auto_sync_timing", text="Sync Timing")
        layout.prop(self, "enter_draw_mode", text="Start Drawing")

    def execute(self, context):
        rig = None if self.owner_name == "__FREE__" else bpy.data.objects.get(self.owner_name)
        if rig is not None and not bool(getattr(rig, "is_fbp_control", False)):
            self.report({"ERROR"}, "The selected Frame By Plane layer is no longer available")
            return {"CANCELLED"}
        placement_rig = None
        if rig is None:
            placement_rig = bpy.data.objects.get(str(getattr(self, "placement_rig_name", "") or ""))
            if placement_rig is not None and not bool(getattr(placement_rig, "is_fbp_control", False)):
                placement_rig = None
        canvas, created = _new_canvas(
            context,
            rig,
            kind="DRAWING",
            name=str(self.canvas_name or "Grease Pencil"),
            reuse_existing=False,
        )
        if canvas is None:
            self.report({"ERROR"}, "Could not create the Grease Pencil Drawing Plane")
            return {"CANCELLED"}
        try:
            canvas.fbp_gp_attachment_mode = "PLANE" if rig is not None else "WORLD"
            canvas.fbp_gp_canvas_distance = float(self.distance)
            canvas.fbp_gp_canvas_offset_x = float(self.offset_x)
            canvas.fbp_gp_canvas_offset_y = float(self.offset_y)
            canvas.fbp_gp_canvas_scale = float(self.canvas_scale)
            if hasattr(canvas, "fbp_gp_auto_sync_timing"):
                canvas.fbp_gp_auto_sync_timing = bool(self.auto_sync_timing and rig is not None)
            sync_canvas_transform(canvas, scene=getattr(context, "scene", None))
        except FBP_DATA_ERRORS:
            pass
        if rig is None and placement_rig is not None:
            _place_free_canvas_above_reference(context, canvas, placement_rig)
        created_frames = 0
        if rig is not None and bool(self.match_keyframes):
            try:
                from .grease_pencil_workflow import create_missing_drawings
                created_frames = int(create_missing_drawings(canvas, duplicate_previous=False).get("created", 0))
            except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
                fbp_warn("Could not match Grease Pencil keyframes to the source plane", exc)
        _ensure_gp_current_keyframe(canvas, context)
        _select_canvas(context, canvas)
        _refresh_layer_tree(context)
        if bool(self.enter_draw_mode):
            _enter_gp_draw_mode(context, canvas)
        detail = f" · {created_frames} empty keyframe{'s' if created_frames != 1 else ''}" if created_frames else ""
        self.report({"INFO"}, ("Created" if created else "Selected") + f" {canvas.name}{detail}")
        return {"FINISHED"}


class FBP_OT_LinkGreasePencilCanvas(Operator):
    bl_idname = "fbp.link_grease_pencil_canvas"
    bl_label = "Link Grease Pencil"
    bl_description = "Link this Drawing Plane to another Frame By Plane layer or make it independent"
    bl_options = {"REGISTER", "UNDO"}

    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})
    owner_name: EnumProperty(
        name="Link to Plane",
        description="Choose the Frame By Plane layer followed by this Drawing Plane",
        items=_gp_drawing_owner_enum_items,
    )
    match_keyframes: BoolProperty(
        name="Match Empty Keyframes",
        description="Create missing blank drawings for the destination plane exposures",
        default=True,
    )
    auto_sync_timing: BoolProperty(
        name="Keep Timing Synced",
        description="Continue matching the destination plane timing after it changes",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        if is_gp_drawing_canvas(_active_canvas(context)):
            return True
        scene = getattr(context, "scene", None) if context is not None else None
        try:
            return scene_has_gp_canvas(scene, kind="DRAWING")
        except FBP_DATA_ERRORS:
            return False

    def invoke(self, context, _event):
        canvas = bpy.data.objects.get(self.canvas_name) if self.canvas_name else _active_canvas(context)
        if not is_gp_drawing_canvas(canvas):
            return {"CANCELLED"}
        self.canvas_name = canvas.name
        owner = gp_canvas_owner(canvas)
        _gp_safe_set_owner_enum(self, context, owner.name if owner is not None else "__FREE__")
        self.auto_sync_timing = bool(getattr(canvas, "fbp_gp_auto_sync_timing", False))
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, _context):
        layout = configure_layout(self.layout)
        layout.prop(self, "owner_name")
        linked = self.owner_name != "__FREE__"
        timing = layout.box()
        timing.enabled = linked
        timing.label(text="Drawing Timing", icon="KEYFRAME")
        row = timing.row(align=True)
        row.prop(self, "match_keyframes")
        row.prop(self, "auto_sync_timing", text="Auto Sync")

    def execute(self, context):
        canvas = bpy.data.objects.get(self.canvas_name) if self.canvas_name else _active_canvas(context)
        if not is_gp_drawing_canvas(canvas):
            self.report({"ERROR"}, "The Grease Pencil Drawing Plane is no longer available")
            return {"CANCELLED"}
        rig = None if self.owner_name == "__FREE__" else bpy.data.objects.get(self.owner_name)
        if rig is not None and (
            not bool(getattr(rig, "is_fbp_control", False))
            or getattr(rig, "fbp_plane_target", None) is None
        ):
            self.report({"ERROR"}, "The destination Frame By Plane layer is no longer available")
            return {"CANCELLED"}
        old_owner = gp_canvas_owner(canvas)
        if not _set_drawing_canvas_owner(canvas, rig, preserve_world=True):
            self.report({"ERROR"}, "Could not update the Grease Pencil link")
            return {"CANCELLED"}

        created_frames = 0
        if rig is not None:
            try:
                canvas.fbp_gp_auto_sync_timing = bool(self.auto_sync_timing)
                if bool(self.match_keyframes):
                    from .grease_pencil_workflow import create_missing_drawings
                    created_frames = int(create_missing_drawings(canvas, duplicate_previous=False).get("created", 0))
            except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
                fbp_warn("Could not synchronize the relinked Grease Pencil timing", exc)
        _refresh_layer_tree(context)
        destination = rig.name if rig is not None else "world space"
        changed_owner = not _same_datablock(old_owner, rig)
        detail = f" · {created_frames} empty keyframe{'s' if created_frames != 1 else ''}" if created_frames else ""
        self.report(
            {"INFO"},
            ("Relinked" if changed_owner else "Updated") + f" {canvas.name} to {destination}{detail}",
        )
        return {"FINISHED"}


class FBP_OT_SelectGreasePencilCanvas(Operator):
    bl_idname = "fbp.select_grease_pencil_canvas"
    bl_label = "Select Grease Pencil Canvas"
    bl_description = 'Select this Grease Pencil canvas and make it active in the 3D Viewport'
    bl_options = {"REGISTER", "UNDO"}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', name="Layer", default="", options={"SKIP_SAVE"})
    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})
    tool: EnumProperty(
        name="Tool",
        description="Preserve Blender's active tool or explicitly choose Fill/Erase",
        items=(
            ("PRESERVE", "Current Tool", "Enter Paint Mode without changing Blender's active Grease Pencil tool or Ctrl eraser"),
            ("DRAW", "Draw", "Explicitly select Blender's native Draw tool"),
            ("FILL", "Fill", "Use Blender 5.2's native Grease Pencil Fill tool"),
            ("ERASE", "Erase", "Use Blender's native Grease Pencil eraser"),
        ),
        default="PRESERVE",
        options={"SKIP_SAVE"},
    )

    def execute(self, context):
        canvas = bpy.data.objects.get(self.canvas_name) if self.canvas_name else None
        if not is_gp_canvas(canvas):
            rig = bpy.data.objects.get(self.rig_name) if self.rig_name else None
            if rig is None:
                roots = get_selected_fbp_roots(context)
                rig = roots[0] if roots else None
            canvas = gp_canvas_for_rig(rig)
        if canvas is None:
            return {"CANCELLED"}
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except FBP_DATA_ERRORS:
            pass
        if not _select_canvas(context, canvas):
            return {"CANCELLED"}
        return {"FINISHED"}


def gp_mask_is_being_edited(context, canvas):
    try:
        return bool(
            canvas is not None
            and getattr(context, "object", None) == canvas
            and str(getattr(context, "mode", "")) == "PAINT_GREASE_PENCIL"
        )
    except FBP_DATA_ERRORS:
        return False


class FBP_OT_EditGreasePencilMask(Operator):
    bl_idname = "fbp.edit_grease_pencil_mask"
    bl_label = "Edit Grease Pencil Mask"
    bl_description = "Show this mask and draw on it at the current frame; click again to finish editing"
    bl_options = {"REGISTER", "UNDO"}

    rig_name: StringProperty(name="Layer", default="", options={"SKIP_SAVE"})
    canvas_name: StringProperty(name="Mask", default="", options={"SKIP_SAVE"})

    def execute(self, context):
        canvas = bpy.data.objects.get(self.canvas_name) if self.canvas_name else None
        rig = bpy.data.objects.get(self.rig_name) if self.rig_name else None
        if not is_gp_mask_canvas(canvas):
            return {"CANCELLED"}
        if gp_mask_is_being_edited(context, canvas):
            _restore_brush_after_mask_edit(context)
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except FBP_DATA_ERRORS:
                pass
            target = rig if rig is not None else gp_canvas_owner(canvas)
            try:
                for obj in tuple(getattr(context, "selected_objects", ()) or ()):
                    obj.select_set(False)
                if target is not None:
                    target.select_set(True)
                    context.view_layer.objects.active = target
            except FBP_DATA_ERRORS:
                pass
            sync_gp_mask_interaction_state(context=context, scene=getattr(context, "scene", None))
            return {"FINISHED"}
        if not _enter_gp_draw_mode(context, canvas):
            self.report({"WARNING"}, "Could not open the Grease Pencil mask for editing")
            return {"CANCELLED"}
        return {"FINISHED"}


class FBP_OT_RefreshGreasePencilMask(Operator):
    bl_idname = "fbp.refresh_grease_pencil_mask"
    bl_label = "Refresh Grease Pencil Mask"
    bl_description = "Rasterize the current Grease Pencil frame into the mask image now"
    bl_options = {"REGISTER", "UNDO"}

    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})
    force: BoolProperty(description='Toggle this option for the current Grease Pencil workflow. Disabled keeps the data available but prevents this behavior from being applied.', name="Force", default=True, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return _active_canvas(context) is not None or bool(get_selected_fbp_roots(context))

    def execute(self, context):
        canvas = _operator_canvas(context, self.canvas_name)
        image, changed = refresh_gp_mask(canvas, force=bool(self.force), scene=getattr(context, "scene", None))
        if image is None:
            self.report({"ERROR"}, "No valid Grease Pencil canvas or owner layer")
            return {"CANCELLED"}
        self.report({"INFO"}, "Grease Pencil mask refreshed" if changed else "Grease Pencil mask is already current")
        return {"FINISHED"}


class FBP_OT_BakeGreasePencilMask(Operator):
    bl_idname = "fbp.bake_grease_pencil_mask"
    bl_label = "Bake Grease Pencil Mask"
    bl_description = "Pack the generated Grease Pencil mask image into the .blend file without disabling live updates"
    bl_options = {"REGISTER", "UNDO"}

    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return _active_canvas(context) is not None or bool(get_selected_fbp_roots(context))

    def execute(self, context):
        canvas = _operator_canvas(context, self.canvas_name)
        image, _changed = refresh_gp_mask(canvas, force=True, scene=getattr(context, "scene", None))
        if image is None:
            return {"CANCELLED"}
        try:
            canvas[KEY_MASK_BAKED] = True
            image.pack()
        except FBP_DATA_ERRORS:
            pass
        self.report({"INFO"}, "Grease Pencil mask baked into the .blend file")
        return {"FINISHED"}


def bind_gp_mask_to_layer(canvas, rig, *, image=None, scene=None, effect_id=None):
    """Use *canvas* as a layer mask of *rig*; return the mask slot or None.

    A layer already using this canvas keeps its slot. Any other layer gets a
    free mask slot (or *effect_id* when given), so a mask drawn for one layer
    can be shared by many.
    """
    if not is_gp_mask_canvas(canvas) or rig is None:
        return None
    try:
        from .geometry_nodes import fbp_add_effect, fbp_effect_is_active, fbp_set_effect_mask_target
        for assigned_effect_id, assigned, _slot in gp_mask_assignments(rig):
            if _same_datablock(assigned, canvas) and effect_id in (None, assigned_effect_id):
                return assigned_effect_id
        if image is None:
            image, _changed = refresh_gp_mask(canvas, force=False, scene=scene)
        if image is None:
            return None
        if effect_id is None:
            effect_id = gp_mask_effect_for_target(rig, "LAYER")
        if effect_id is None or effect_id not in GP_MASK_EFFECT_IDS:
            return None
        if not fbp_effect_is_active(rig, effect_id) and not fbp_add_effect(rig, effect_id, select_object_mask_helper=False):
            return None
        slot = gp_mask_slot_contract(effect_id)
        setattr(rig, slot["canvas"], canvas)
        setattr(rig, slot["source_type"], "GREASE_PENCIL")
        setattr(rig, slot["path"], "")
        if gp_mask_binding_is_shared(canvas, rig):
            setattr(rig, slot["image"], _shared_mask_image_for_binding(canvas, rig, effect_id, slot, scene, force=True) or image)
        else:
            setattr(rig, slot["image"], image)
        fbp_set_effect_mask_target(rig, effect_id, "LAYER")
        _apply_canvas_mask_to_binding(canvas, rig, effect_id, slot)
        _refresh_canvas_dependencies(canvas, scene=scene)
        return effect_id
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return None


class FBP_OT_UseGreasePencilAsMask(Operator):
    bl_idname = "fbp.use_grease_pencil_as_mask"
    bl_label = "Use Grease Pencil as Mask"
    bl_description = "Apply the linked Grease Pencil canvas through Frame By Plane's non-destructive raster mask effect"
    bl_options = {"REGISTER", "UNDO"}

    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return _active_canvas(context) is not None or bool(get_selected_fbp_roots(context))

    def execute(self, context):
        canvas = _operator_canvas(context, self.canvas_name)
        owner = gp_canvas_owner(canvas)
        if owner is None:
            return {"CANCELLED"}
        image, _changed = refresh_gp_mask(canvas, force=True, scene=getattr(context, "scene", None))
        if image is None:
            return {"CANCELLED"}
        selected = list(get_selected_fbp_roots(context))
        targets = []
        for rig in selected or [owner]:
            if rig not in targets:
                targets.append(rig)
        if owner not in targets and is_gp_canvas(getattr(context, "object", None)):
            targets.insert(0, owner)
        applied = 0
        try:
            from .geometry_nodes import fbp_add_effect, fbp_effect_is_active, fbp_set_effect_mask_target
            for rig in targets:
                effect_id = gp_mask_effect_for_target(rig, "LAYER")
                if effect_id is None:
                    continue
                if not fbp_effect_is_active(rig, effect_id):
                    if not fbp_add_effect(rig, effect_id, select_object_mask_helper=False):
                        continue
                slot = gp_mask_slot_contract(effect_id)
                setattr(rig, slot["canvas"], canvas)
                setattr(rig, slot["image"], image)
                setattr(rig, slot["source_type"], "GREASE_PENCIL")
                setattr(rig, slot["path"], "")
                fbp_set_effect_mask_target(rig, effect_id, "LAYER")
                _apply_canvas_mask_to_binding(canvas, rig, effect_id, slot)
                applied += 1
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            self.report({"ERROR"}, f"Could not assign the Grease Pencil mask: {exc}")
            return {"CANCELLED"}
        if not applied:
            self.report({"ERROR"}, "Could not add the raster mask effect to the selected layers")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Grease Pencil mask assigned to {applied} layer{'s' if applied != 1 else ''}")
        return {"FINISHED"}


class FBP_OT_AddGreasePencilMask(Operator):
    bl_idname = "fbp.add_grease_pencil_mask"
    bl_label = "Grease Pencil Mask"
    bl_description = "Create one Grease Pencil mask for the selected layers: it is drawn once and masks each layer where the strokes are in the scene. It starts with Invert on"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(get_selected_fbp_roots(context))

    def execute(self, context):
        targets = list(get_selected_fbp_roots(context))
        if not targets:
            return {"CANCELLED"}
        # One mask for every selected layer: it is drawn once, on the active
        # layer, and each other layer gets the same strokes projected onto
        # its own plane.
        active = fbp_resolve_rig_from_any_object(getattr(context, "object", None), context)
        owner = active if any(_same_datablock(active, rig) for rig in targets) else targets[0]
        canvas, created = _create_mask_canvas(owner, context)
        if canvas is None:
            self.report({"ERROR"}, "Could not create a Grease Pencil mask")
            return {"CANCELLED"}
        if created:
            fbp_set_rna_property_silent(canvas, "fbp_gp_canvas_visible", True)
            fbp_set_rna_property_silent(canvas, "fbp_gp_canvas_opacity", 0.5)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_invert", DEFAULT_GP_MASK_INVERT)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_opacity", 1.0)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_quality", DEFAULT_GP_MASK_QUALITY)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_preview_quality", DEFAULT_GP_MASK_PREVIEW_QUALITY)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_use_blur", False)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_feather", DEFAULT_GP_MASK_BLUR)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_use_expand", False)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_expand", DEFAULT_GP_MASK_EXPAND)
            fbp_set_rna_property_silent(canvas, "fbp_gp_mask_stroke_width", DEFAULT_GP_MASK_STROKE_WIDTH)
        _apply_canvas_opacity(canvas)
        _ensure_gp_current_keyframe(canvas, context)
        image, _changed = refresh_gp_mask(canvas, force=True, scene=getattr(context, "scene", None))
        applied = 0
        if image is not None:
            ordered = [owner] + [rig for rig in targets if not _same_datablock(rig, owner)]
            for rig in ordered:
                if bind_gp_mask_to_layer(canvas, rig, image=image) is not None:
                    applied += 1
        first_canvas = canvas if applied else None
        _refresh_layer_tree(context)
        if not applied:
            self.report({"ERROR"}, "Could not create a Grease Pencil mask")
            return {"CANCELLED"}
        if first_canvas is not None and not _enter_gp_draw_mode(context, first_canvas):
            self.report(
                {"WARNING"},
                "Grease Pencil mask added, but Draw Mode could not start: show the layer's collection and use Edit in the mask panel",
            )
            return {"FINISHED"}
        self.report({"INFO"}, f"Grease Pencil mask ready on {applied} layer{'s' if applied != 1 else ''}")
        return {"FINISHED"}


class FBP_OT_AssignGreasePencilMaskToEffect(Operator):
    bl_idname = "fbp.assign_grease_pencil_mask_to_effect"
    bl_label = "Assign Grease Pencil Mask to Effect"
    bl_description = "Use a Grease Pencil matte on one concrete image-effect instance"
    bl_options = {"REGISTER", "UNDO"}

    target_effect_id: StringProperty(name="Effect", default="", options={"SKIP_SAVE"})
    target_instance_id: StringProperty(name="Instance", default="", options={"SKIP_SAVE"})
    canvas_name: EnumProperty(name="Canvas", items=_gp_canvas_enum_items)
    target_payload: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return bool(get_selected_fbp_roots(context))

    def invoke(self, context, _event):
        targets = list(get_selected_fbp_roots(context))
        if not targets:
            return {"CANCELLED"}
        self.target_payload = _gp_capture_runtime_targets(targets)
        active = _active_canvas(context)
        if active is not None:
            try:
                self.canvas_name = fbp_obj_runtime_token(active) or str(active.name)
            except FBP_DATA_ERRORS:
                pass
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, _context):
        layout = configure_layout(self.layout)
        layout.prop(self, "canvas_name", text="Grease Pencil Canvas")
        layout.label(text="The matte is attached only to this effect instance.", icon="BLANK1")

    def execute(self, context):
        target_effect_id = str(self.target_effect_id or "").upper()
        target_instance_id = str(self.target_instance_id or "")
        canvas_token = str(self.canvas_name or "")
        canvas = fbp_find_id_by_runtime_key(bpy.data.objects, canvas_token, "") or bpy.data.objects.get(canvas_token)
        if not is_gp_mask_canvas(canvas):
            self.report({"ERROR"}, "Choose a dedicated Grease Pencil mask")
            return {"CANCELLED"}
        image, _changed = refresh_gp_mask(canvas, force=True, scene=getattr(context, "scene", None))
        if image is None:
            self.report({"ERROR"}, "The Grease Pencil canvas could not generate a mask image")
            return {"CANCELLED"}
        try:
            from .geometry_nodes import (
                _fbp_effect_ref, _fbp_effect_ref_is_active, fbp_add_effect,
                fbp_effect_is_active, fbp_effect_mask_target_ref,
                fbp_set_effect_mask_target,
            )
            from .effects_registry import fbp_effect_definition
            definition = fbp_effect_definition(target_effect_id)
            if not definition or str(definition.get("stage", "") or "") not in {"UV", "COLOR"}:
                self.report({"ERROR"}, "This effect cannot receive a local mask")
                return {"CANCELLED"}
            target_ref = _fbp_effect_ref(target_effect_id, target_instance_id)
            applied = 0
            targets = _gp_resolve_runtime_targets(self.target_payload) if self.target_payload else list(get_selected_fbp_roots(context))
            if not targets:
                self.report({"WARNING"}, "The original target layers no longer exist")
                return {"CANCELLED"}
            for rig in targets:
                if not _fbp_effect_ref_is_active(rig, target_ref):
                    continue
                slot_effect_id = gp_mask_effect_for_target(rig, target_effect_id, target_instance_id)
                if slot_effect_id is None:
                    continue
                if not fbp_effect_is_active(rig, slot_effect_id):
                    if not fbp_add_effect(rig, slot_effect_id, select_object_mask_helper=False):
                        continue
                slot = gp_mask_slot_contract(slot_effect_id)
                setattr(rig, slot["canvas"], canvas)
                setattr(rig, slot["image"], image)
                setattr(rig, slot["source_type"], "GREASE_PENCIL")
                setattr(rig, slot["path"], "")
                fbp_set_effect_mask_target(rig, slot_effect_id, target_effect_id, target_instance_id)
                if fbp_effect_mask_target_ref(rig, slot_effect_id) != target_ref:
                    continue
                _apply_canvas_mask_to_binding(canvas, rig, slot_effect_id, slot)
                applied += 1
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            self.report({"ERROR"}, f"Could not assign the Grease Pencil mask: {exc}")
            return {"CANCELLED"}
        if not applied:
            self.report({"WARNING"}, "The target instance is not active on the selected layers")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Assigned {canvas.name} on {applied} layer{'s' if applied != 1 else ''}")
        return {"FINISHED"}


def _delete_orphan_gp_mask(context, canvas):
    """Delete a dedicated mask canvas as soon as its final effect slot is removed."""
    if not is_gp_mask_canvas(canvas) or gp_mask_bindings(canvas):
        return False
    deleted, _users, _error = delete_gp_canvas(context, canvas)
    return bool(deleted)


class FBP_OT_DetachGreasePencilMaskFromEffect(Operator):
    bl_idname = "fbp.detach_grease_pencil_mask_from_effect"
    bl_label = "Detach Grease Pencil Mask From Effect"
    bl_description = "Remove the GP mask attached to one concrete effect instance"
    bl_options = {"REGISTER", "UNDO"}

    target_effect_id: StringProperty(name="Effect", default="", options={"SKIP_SAVE"})
    target_instance_id: StringProperty(name="Instance", default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return bool(get_selected_fbp_roots(context))

    def execute(self, context):
        target = str(self.target_effect_id or "").upper()
        target_instance = str(self.target_instance_id or "")
        detached = 0
        try:
            from .geometry_nodes import _fbp_effect_ref, fbp_effect_mask_target_ref, fbp_remove_effect
            target_ref = _fbp_effect_ref(target, target_instance)
            for rig in get_selected_fbp_roots(context):
                for effect_id, assigned_canvas, _slot in gp_mask_assignments(rig):
                    if fbp_effect_mask_target_ref(rig, effect_id) != target_ref:
                        continue
                    slot = gp_mask_slot_contract(effect_id)
                    setattr(rig, slot["canvas"], None)
                    setattr(rig, slot["image"], None)
                    setattr(rig, slot["source_type"], "FILE")
                    setattr(rig, slot["path"], "")
                    fbp_remove_effect(rig, effect_id)
                    _delete_orphan_gp_mask(context, assigned_canvas)
                    detached += 1
                    break
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            self.report({"ERROR"}, f"Could not detach the effect mask: {exc}")
            return {"CANCELLED"}
        if not detached:
            self.report({"INFO"}, "No Grease Pencil mask is attached to this effect instance")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Detached {detached} Grease Pencil effect mask{'s' if detached != 1 else ''}")
        return {"FINISHED"}


class FBP_OT_DetachGreasePencilMask(Operator):
    bl_idname = "fbp.detach_grease_pencil_mask"
    bl_label = "Detach Grease Pencil Mask"
    bl_description = "Remove the Grease Pencil mask effect and delete its dedicated drawing datablock"
    bl_options = {"REGISTER", "UNDO"}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', name="Layer", default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        if bool(get_selected_fbp_roots(context)):
            return True
        return gp_canvas_owner(_active_canvas(context)) is not None

    def execute(self, context):
        explicit = bpy.data.objects.get(self.rig_name) if self.rig_name else None
        targets = [explicit] if explicit is not None else list(get_selected_fbp_roots(context))
        if not targets:
            owner = gp_canvas_owner(_active_canvas(context))
            targets = [owner] if owner is not None else []
        detached = 0
        try:
            from .geometry_nodes import fbp_remove_effect
            for rig in targets:
                if rig is None:
                    continue
                assignments = tuple(gp_mask_assignments(rig))
                removed_canvases = []
                rig_detached = False
                for effect_id, assigned_canvas, slot in assignments:
                    setattr(rig, slot["canvas"], None)
                    setattr(rig, slot["image"], None)
                    setattr(rig, slot["source_type"], "FILE")
                    setattr(rig, slot["path"], "")
                    fbp_remove_effect(rig, effect_id)
                    removed_canvases.append(assigned_canvas)
                    rig_detached = True
                for assigned_canvas in dict.fromkeys(removed_canvases):
                    _delete_orphan_gp_mask(context, assigned_canvas)
                detached += int(rig_detached)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            self.report({"ERROR"}, f"Could not detach the Grease Pencil mask: {exc}")
            return {"CANCELLED"}
        if not detached:
            self.report({"INFO"}, "No selected layer is using a Grease Pencil mask")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Detached Grease Pencil mask from {detached} layer{'s' if detached != 1 else ''}")
        return {"FINISHED"}


class FBP_OT_SelectGreasePencilMaskUsers(Operator):
    bl_idname = "fbp.select_grease_pencil_mask_users"
    bl_label = "Select Grease Pencil Mask Users"
    bl_description = "Select every Frame By Plane layer currently using this Grease Pencil mask"
    bl_options = {"REGISTER", "UNDO"}

    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})

    def execute(self, context):
        canvas = bpy.data.objects.get(self.canvas_name) if self.canvas_name else _active_canvas(context)
        users = gp_mask_users(canvas)
        if not users:
            return {"CANCELLED"}
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except FBP_DATA_ERRORS:
            pass
        try:
            for obj in context.selected_objects:
                obj.select_set(False)
            for rig in users:
                rig.hide_set(False)
                rig.select_set(True)
            context.view_layer.objects.active = users[0]
        except FBP_DATA_ERRORS:
            return {"CANCELLED"}
        return {"FINISHED"}


class FBP_OT_RestoreGreasePencilReferenceOpacity(Operator):
    bl_idname = "fbp.restore_grease_pencil_reference_opacity"
    bl_label = "Restore Reference Opacity"
    bl_description = 'Restore the linked source layer opacity saved before Grease Pencil editing'
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _active_canvas(context) is not None or bool(get_selected_fbp_roots(context))

    def execute(self, context):
        canvas = _active_canvas(context)
        rig = gp_canvas_owner(canvas)
        if rig is None:
            return {"CANCELLED"}
        try:
            original = float(canvas.get(KEY_REFERENCE_OPACITY, 1.0) or 1.0)
            canvas.fbp_gp_reference_opacity = original
            if not fbp_set_rna_property_silent(rig, "fbp_opacity", original):
                return {"CANCELLED"}
            from .materials import do_update_opacity
            do_update_opacity(rig)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            return {"CANCELLED"}
        return {"FINISHED"}


def delete_gp_canvas(context, canvas):
    """Delete one generated GP canvas without touching its owner layer or plane.

    Returns ``(deleted, detached_user_count, error_message)`` and is shared by
    the dedicated operator, Layer List deletion and the global Delete override.
    Keeping the operation here prevents callers from resolving a canvas back to
    its owner rig and accidentally deleting the complete Frame By Plane layer.
    """
    if not is_gp_canvas(canvas):
        return False, 0, "No Grease Pencil canvas selected"
    rig = gp_canvas_owner(canvas)
    data = getattr(canvas, "data", None)
    image = getattr(canvas, "fbp_gp_mask_image", None)
    proxy = getattr(canvas, "fbp_gp_cycles_proxy", None)
    users = gp_mask_users(canvas)
    try:
        canvas["fbp_gp_deleting"] = True
        if _same_datablock(getattr(context, "object", None), canvas) and str(getattr(context, "mode", "OBJECT")) != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except (AttributeError, RuntimeError, TypeError, ValueError):
                pass
        if rig is not None:
            try:
                from .grease_pencil_workflow import restore_workflow_reference
                restore_workflow_reference(canvas)
            except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
                fbp_warn("Could not restore the source layer before deleting its Grease Pencil canvas", exc)
        if rig is not None and _same_datablock(getattr(rig, "fbp_gp_canvas", None), canvas):
            rig.fbp_gp_canvas = next(
                (item for item in gp_canvases_for_rig(rig) if not _same_datablock(item, canvas)),
                None,
            )
        from .geometry_nodes import fbp_remove_effect
        for user_rig in users:
            assignments = tuple(gp_mask_assignments(user_rig))
            for effect_id, assigned_canvas, slot in assignments:
                if not _same_datablock(assigned_canvas, canvas):
                    continue
                setattr(user_rig, slot["canvas"], None)
                setattr(user_rig, slot["image"], None)
                setattr(user_rig, slot["source_type"], "FILE")
                setattr(user_rig, slot["path"], "")
                fbp_remove_effect(user_rig, effect_id)
        _unregister_runtime_canvas(canvas)
        # Keep generated proxy IDs quarantined so Blender Undo never restores a
        # canvas that points into already-freed Object/Material/NodeTree data.
        _quarantine_gp_cycles_proxy(proxy)
        bpy.data.objects.remove(canvas, do_unlink=True)
        if data is not None and int(getattr(data, "users", 0) or 0) == 0:
            bpy.data.grease_pencils.remove(data)
        if image is not None and bool(image.get(KEY_IS_MASK_IMAGE, False)):
            try:
                image["fbp_orphan_candidate"] = True
                _GP_MASK_IMAGE_RETIRED_AT[str(image.name)] = time.monotonic()
            except FBP_DATA_ERRORS:
                pass
        if rig is not None and _same_datablock(bpy.data.objects.get(getattr(rig, "name", "")), rig):
            try:
                for selected in tuple(getattr(context, "selected_objects", ()) or ()):
                    selected.select_set(False)
                rig.hide_set(False)
                rig.select_set(True)
                context.view_layer.objects.active = rig
            except FBP_DATA_ERRORS:
                pass
    except FBP_DATA_ERRORS as exc:
        try:
            canvas.pop("fbp_gp_deleting", None)
        except FBP_DATA_ERRORS:
            pass
        return False, len(users), str(exc)
    _refresh_layer_tree(context)
    return True, len(users), ""


class _FBP_GPCanvasRowOperator:
    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})

    def _canvas(self, context):
        canvas = _operator_canvas(context, getattr(self, "canvas_name", ""))
        return canvas if is_gp_drawing_canvas(canvas) else None


def _fbp_gp_data_layers(canvas):
    try:
        return tuple(getattr(getattr(canvas, 'data', None), 'layers', ()) or ())
    except FBP_DATA_ERRORS:
        return ()


_GP_SELECTED_LAYERS_STATE_KEY = "gp.selected_layers"


_GP_LAYER_SELECTION_ANCHOR_STATE_KEY = "gp.layer_selection_anchor"


def gp_internal_layer_selected(canvas, layer_name):
    """Return transient UI multi-selection for one native GP layer.

    Selection highlights are editor state, not project data. Keeping them out of
    Object IDProperties avoids native IDProperty reads from UIList redraws after
    Undo, object deletion, file reload or extension reinstall.
    """
    if canvas is None or not layer_name:
        return False
    values = transient_get(canvas, _GP_SELECTED_LAYERS_STATE_KEY, ())
    try:
        return str(layer_name) in {str(value) for value in tuple(values or ())}
    except (TypeError, ValueError):
        return False


def _fbp_gp_layer_by_name(canvas, layer_name):
    wanted = str(layer_name or '')
    for layer in _fbp_gp_data_layers(canvas):
        try:
            if str(getattr(layer, 'name', '') or '') == wanted:
                return layer
        except FBP_DATA_ERRORS:
            continue
    return None


def _fbp_gp_layer_index(canvas, layer):
    """Return the native stack index for a Grease Pencil layer object."""
    if canvas is None or layer is None:
        return -1
    for index, candidate in enumerate(_fbp_gp_data_layers(canvas)):
        try:
            if candidate is layer or str(getattr(candidate, 'name', '') or '') == str(getattr(layer, 'name', '') or ''):
                return int(index)
        except FBP_DATA_ERRORS:
            continue
    return -1


def _fbp_gp_layer_below(canvas, layer):
    """Return the native GP layer directly underneath ``layer``.

    Blender's Grease Pencil layer stack API stores the masking source as a
    native layer-mask item.  In the UI, the source artists expect is the layer
    immediately below the active one in the Mask panel.  On current Blender GP
    builds that maps to the previous native layer index; keep the next-index
    fallback only for imported or reordered data.
    """
    layers = _fbp_gp_data_layers(canvas)
    index = _fbp_gp_layer_index(canvas, layer)
    if index < 0 or len(layers) < 2:
        return None
    if index - 1 >= 0:
        return layers[index - 1]
    if index + 1 < len(layers):
        return layers[index + 1]
    return None


def _fbp_gp_mask_collection(layer):
    for attr in ('mask_layers', 'layer_masks', 'masks'):
        try:
            collection = getattr(layer, attr, None)
            if collection is not None:
                return collection
        except FBP_DATA_ERRORS:
            continue
    return None


def _fbp_gp_mask_item_name(mask_item):
    for attr in ('name', 'layer_name', 'mask_layer_name'):
        try:
            value = str(getattr(mask_item, attr, '') or '')
            if value:
                return value
        except FBP_DATA_ERRORS:
            continue
    for attr in ('layer', 'source_layer', 'mask_layer'):
        try:
            layer = getattr(mask_item, attr, None)
            value = str(getattr(layer, 'name', '') or '') if layer is not None else ''
            if value:
                return value
        except FBP_DATA_ERRORS:
            continue
    return ''


def _fbp_gp_layer_has_native_mask(layer, source_name=''):
    if layer is None:
        return False
    try:
        enabled = any(bool(getattr(layer, attr)) for attr in ('use_masks', 'use_mask_layer', 'use_clipping_mask') if hasattr(layer, attr))
    except FBP_DATA_ERRORS:
        enabled = False
    collection = _fbp_gp_mask_collection(layer)
    if collection is None:
        return bool(enabled)
    if not source_name:
        try:
            return bool(enabled and len(collection) > 0)
        except FBP_DATA_ERRORS:
            return bool(enabled)
    wanted = str(source_name or '')
    try:
        for mask_item in collection:
            if _fbp_gp_mask_item_name(mask_item) == wanted:
                return bool(enabled)
    except FBP_DATA_ERRORS:
        pass
    return False


def gp_internal_layer_native_mask_active(canvas, layer_name):
    """Return whether a GP internal layer is masked by its underlying layer."""
    layer = _fbp_gp_layer_by_name(canvas, layer_name) if canvas else None
    source = _fbp_gp_layer_below(canvas, layer) if layer is not None else None
    source_name = str(getattr(source, 'name', '') or '') if source is not None else ''
    return _fbp_gp_layer_has_native_mask(layer, source_name)


def _fbp_gp_remove_mask_reference(collection, source):
    wanted = str(getattr(source, 'name', source) or '')
    removed = False
    if not wanted or collection is None:
        return False
    try:
        for mask_item in tuple(collection):
            if _fbp_gp_mask_item_name(mask_item) == wanted:
                remove = getattr(collection, 'remove', None)
                if callable(remove):
                    try:
                        remove(mask_item)
                    except TypeError:
                        remove(wanted)
                    removed = True
    except FBP_DATA_ERRORS:
        pass
    return removed


def _fbp_gp_enable_native_layer_masks(layer, enabled=True):
    changed = False
    for attr in ('use_masks', 'use_mask_layers', 'use_layer_masks', 'use_mask_layer', 'use_clipping_mask', 'use_clip_mask'):
        try:
            if hasattr(layer, attr) and bool(getattr(layer, attr)) != bool(enabled):
                setattr(layer, attr, bool(enabled))
                changed = True
        except FBP_DATA_ERRORS:
            continue
    return changed


def _fbp_gp_call_native_layer_mask_rna(layer, source, *, add=True):
    """Use Blender 5.2's context-free ``GreasePencilLayerMasks`` API.

    The API landed in Blender 5.2.  Keep several guarded call signatures so
    patch releases and backports remain harmless, then verify the collection
    rather than trusting a return value.
    """
    if layer is None or source is None:
        return False
    collection = _fbp_gp_mask_collection(layer)
    source_name = str(getattr(source, 'name', '') or '')
    if collection is None or not source_name:
        return False

    def _contains():
        try:
            return any(_fbp_gp_mask_item_name(item) == source_name for item in collection)
        except FBP_DATA_ERRORS:
            return False

    if add:
        if _contains():
            return True
        method = getattr(collection, 'add', None)
        if not callable(method):
            return False
        calls = (
            lambda: method(source),
            lambda: method(source_name),
            lambda: method(layer=source),
            lambda: method(name=source_name),
        )
        for call in calls:
            try:
                call()
            except TypeError:
                continue
            except FBP_DATA_ERRORS:
                continue
            if _contains():
                return True
        return _contains()

    if not _contains():
        return True
    method = getattr(collection, 'remove', None)
    if not callable(method):
        return False
    try:
        matching = next((item for item in tuple(collection) if _fbp_gp_mask_item_name(item) == source_name), None)
    except Exception:
        matching = None
    calls = []
    if matching is not None:
        calls.append(lambda: method(matching))
    calls.extend((lambda: method(source), lambda: method(source_name)))
    for call in calls:
        try:
            call()
        except TypeError:
            continue
        except FBP_DATA_ERRORS:
            continue
        if not _contains():
            return True
    return not _contains()


def _fbp_gp_make_native_mask_target_active(context, canvas, layer):
    """Make ``canvas`` and its internal GP ``layer`` the active native target.

    Blender's native mask operator writes to the active Grease Pencil object and
    active GP layer. The Layer List button prepares the same state artists get in
    the Data
    properties panel before calling ``bpy.ops.grease_pencil.layer_mask_add``.
    """
    if canvas is None or layer is None:
        return
    try:
        if getattr(canvas, 'mode', 'OBJECT') != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
    except FBP_DATA_ERRORS:
        pass
    try:
        for obj in tuple(getattr(context, 'selected_objects', ()) or ()):
            obj.select_set(False)
    except FBP_DATA_ERRORS:
        pass
    try:
        canvas.hide_set(False)
        canvas.hide_viewport = False
        canvas.select_set(True)
        context.view_layer.objects.active = canvas
    except FBP_DATA_ERRORS:
        pass
    try:
        layers = getattr(getattr(canvas, 'data', None), 'layers', None)
        if layers is not None:
            index = _fbp_gp_layer_index(canvas, layer)
            if hasattr(layers, 'active'):
                layers.active = layer
            if index >= 0 and hasattr(layers, 'active_index'):
                layers.active_index = index
    except FBP_DATA_ERRORS:
        pass


def _fbp_gp_set_properties_context_to_data(context):
    """Best-effort DATA tab activation for native Grease Pencil mask ops."""
    touched = []
    candidates = []
    try:
        candidates.append(getattr(context, 'space_data', None))
    except FBP_DATA_ERRORS:
        pass
    try:
        screen = getattr(context, 'screen', None)
        for area in tuple(getattr(screen, 'areas', ()) or ()):
            if getattr(area, 'type', '') != 'PROPERTIES':
                continue
            for space in tuple(getattr(area, 'spaces', ()) or ()):
                candidates.append(space)
    except FBP_DATA_ERRORS:
        pass
    for space in candidates:
        if space is None or not hasattr(space, 'context'):
            continue
        try:
            old = space.context
            if old != 'DATA':
                space.context = 'DATA'
                touched.append((space, old))
        except FBP_DATA_ERRORS:
            continue
    return touched


def _fbp_gp_restore_properties_context(touched):
    for space, old in reversed(tuple(touched or ())):
        try:
            space.context = old
        except FBP_DATA_ERRORS:
            pass


def _fbp_gp_call_native_layer_mask_operator(context, canvas, layer, source_name, *, add=True):
    """Call Blender's native GP layer mask operator on the active GP layer."""
    wanted = str(source_name or '')
    if not wanted:
        return False
    op_name = 'layer_mask_add' if add else 'layer_mask_remove'
    op = getattr(bpy.ops.grease_pencil, op_name, None)
    if op is None:
        return False

    _fbp_gp_make_native_mask_target_active(context, canvas, layer)
    touched = _fbp_gp_set_properties_context_to_data(context)

    def _call_with_current_context():
        for kwargs in ({'name': wanted}, {'layer_name': wanted}, {'mask_name': wanted}, {}):
            try:
                result = op(**kwargs)
                if result is None or 'CANCELLED' not in set(result):
                    return True
            except TypeError:
                continue
            except FBP_DATA_ERRORS:
                continue
        return False

    try:
        if _call_with_current_context():
            return True
        # Some builds require a Properties/DATA area override.  Keep this as a
        # secondary path only, so the operator still works from the viewport UI.
        try:
            screen = getattr(context, 'screen', None)
            for area in tuple(getattr(screen, 'areas', ()) or ()):
                if getattr(area, 'type', '') != 'PROPERTIES':
                    continue
                region = next((r for r in getattr(area, 'regions', ()) if getattr(r, 'type', '') == 'WINDOW'), None)
                space = getattr(area, 'spaces', None).active if getattr(area, 'spaces', None) else None
                try:
                    with context.temp_override(area=area, region=region, space_data=space, object=canvas, active_object=canvas, selected_objects=[canvas]):
                        if _call_with_current_context():
                            return True
                except FBP_DATA_ERRORS:
                    continue
        except FBP_DATA_ERRORS:
            pass
    finally:
        _fbp_gp_restore_properties_context(touched)
    return False


def _fbp_gp_layer_color_tag_index(layer, fallback_index=-1):
    """Return 1..7 for colored GP layers; never returns the brown 08 icon."""
    if layer is None:
        return 0
    for attr in ('color_tag', 'fbp_color_tag'):
        try:
            value = str(getattr(layer, attr, '') or '').upper()
        except FBP_DATA_ERRORS:
            value = ''
        except Exception:
            value = ''
        if value:
            digits = ''.join(ch for ch in value if ch.isdigit())
            if digits:
                idx = int(digits)
                if 1 <= idx <= 7:
                    return idx
                if idx == 8:
                    return 0
    # Some Blender GP layer builds expose a display/channel color but not a
    # color-tag enum.  If a real non-default color is present, assign a stable
    # non-brown layer-group icon by row index.
    for attr in ('channel_color', 'color', 'tint_color'):
        try:
            color = tuple(getattr(layer, attr))
        except FBP_DATA_ERRORS:
            continue
        if len(color) >= 3:
            rgb = tuple(float(v) for v in color[:3])
            if any(abs(v) > 0.001 for v in rgb) and not all(abs(v - 1.0) < 0.001 for v in rgb):
                try:
                    return (max(0, int(fallback_index)) % 7) + 1
                except (TypeError, ValueError, OverflowError):
                    return 1
    return 0


def gp_internal_layer_icon(canvas, layer_name):
    layer = _fbp_gp_layer_by_name(canvas, layer_name) if canvas else None
    index = _fbp_gp_layer_index(canvas, layer)
    color_index = _fbp_gp_layer_color_tag_index(layer, index)
    if 1 <= color_index <= 7:
        return f'LAYERGROUP_COLOR_{color_index:02d}'
    return 'OUTLINER_DATA_GP_LAYER'


def _fbp_remove_gp_layer(data, layer):
    try:
        layers = getattr(data, 'layers', None)
        if layers is None or layer is None:
            return False
        remove = getattr(layers, 'remove', None)
        if callable(remove):
            remove(layer)
            return True
    except FBP_DATA_ERRORS:
        pass
    return False


class FBP_OT_ToggleGPLayersExpanded(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = 'fbp.toggle_gp_layers_expanded'
    bl_label = 'Show Grease Pencil Layers'
    bl_description = 'Expand or collapse the internal layers of this Grease Pencil object'
    bl_options = {'INTERNAL'}

    def execute(self, context):
        canvas = self._canvas(context)
        if canvas is None:
            return {'CANCELLED'}
        try:
            canvas.fbp_gp_layers_expanded = not bool(getattr(canvas, 'fbp_gp_layers_expanded', False))
        except FBP_DATA_ERRORS:
            return {'CANCELLED'}
        _refresh_layer_tree(context, update_compositor=False)
        return {'FINISHED'}


class FBP_OT_SelectGPInternalLayer(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = 'fbp.select_gp_internal_layer'
    bl_label = 'Select Grease Pencil Layer'
    bl_description = 'Select this internal Grease Pencil layer and make its canvas active'
    bl_options = {'REGISTER', 'UNDO'}

    layer_name: StringProperty(name='Grease Pencil Layer', default='', options={'SKIP_SAVE'})
    use_shift: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    use_ctrl: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        return invoke_with_selection_modifiers(self, context, event)

    def execute(self, context):
        canvas = self._canvas(context)
        if canvas is None:
            return {'CANCELLED'}
        layer = _fbp_gp_layer_by_name(canvas, self.layer_name)
        names = [
            str(getattr(item, 'name', '') or '')
            for item in _fbp_gp_data_layers(canvas)
        ]
        if self.layer_name not in names:
            return {'CANCELLED'}
        target_index = names.index(self.layer_name)
        try:
            current = {
                str(value)
                for value in tuple(
                    transient_get(canvas, _GP_SELECTED_LAYERS_STATE_KEY, ()) or ()
                )
            }
        except (TypeError, ValueError):
            current = set()
        anchor = int(
            transient_get(canvas, _GP_LAYER_SELECTION_ANCHOR_STATE_KEY, target_index)
        )
        lo, hi = sorted((max(0, anchor), target_index))
        if self.use_shift:
            selected = set(names[lo:hi + 1])
            if self.use_ctrl:
                selected.update(current)
        elif self.use_ctrl:
            selected = set(current)
            if self.layer_name in selected:
                selected.remove(self.layer_name)
            else:
                selected.add(self.layer_name)
        else:
            selected = {self.layer_name}
        transient_set(
            canvas,
            _GP_SELECTED_LAYERS_STATE_KEY,
            tuple(name for name in names if name in selected),
        )
        if not self.use_shift:
            transient_set(canvas, _GP_LAYER_SELECTION_ANCHOR_STATE_KEY, target_index)
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except FBP_DATA_ERRORS:
            pass
        try:
            for obj in tuple(getattr(context, 'selected_objects', ()) or ()):
                obj.select_set(False)
            canvas.hide_set(False)
            canvas.hide_viewport = False
            canvas.select_set(True)
            context.view_layer.objects.active = canvas
        except FBP_DATA_ERRORS:
            pass
        try:
            layers = getattr(getattr(canvas, 'data', None), 'layers', None)
            if layer is not None and hasattr(layers, 'active'):
                layers.active = layer
        except FBP_DATA_ERRORS:
            pass
        return {'FINISHED'}


class FBP_OT_ToggleGPInternalLayerMask(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = 'fbp.toggle_gp_internal_layer_mask'
    bl_label = 'Toggle Grease Pencil Layer Mask'
    bl_description = 'Toggle the native Blender 5.2 mask link with the Grease Pencil layer directly below'
    bl_options = {'REGISTER', 'UNDO'}

    layer_name: StringProperty(name='Grease Pencil Layer', default='', options={'SKIP_SAVE'})

    def execute(self, context):
        canvas = self._canvas(context)
        layer = _fbp_gp_layer_by_name(canvas, self.layer_name) if canvas else None
        if layer is None:
            return {'CANCELLED'}
        source = _fbp_gp_layer_below(canvas, layer)
        source_name = str(getattr(source, 'name', '') or '') if source is not None else ''
        if not source_name:
            self.report({'WARNING'}, 'This GP layer has no underlying layer to use as a native mask')
            return {'CANCELLED'}

        active = _fbp_gp_layer_has_native_mask(layer, source_name)
        changed = False
        if active:
            if _fbp_gp_call_native_layer_mask_rna(layer, source, add=False) or _fbp_gp_call_native_layer_mask_operator(
                context, canvas, layer, source_name, add=False
            ):
                changed = True
            else:
                collection = _fbp_gp_mask_collection(layer)
                changed = _fbp_gp_remove_mask_reference(collection, source)
            try:
                collection = _fbp_gp_mask_collection(layer)
                if collection is not None and len(collection) == 0:
                    changed = bool(_fbp_gp_enable_native_layer_masks(layer, False) or changed)
            except FBP_DATA_ERRORS:
                pass
        else:
            _fbp_gp_enable_native_layer_masks(layer, True)
            if not _fbp_gp_call_native_layer_mask_rna(layer, source, add=True):
                if not _fbp_gp_call_native_layer_mask_operator(context, canvas, layer, source_name, add=True):
                    self.report({'WARNING'}, f'Could not link native GP mask layer: {source_name}')
                    return {'CANCELLED'}
            changed = True

        try:
            layers = getattr(getattr(canvas, 'data', None), 'layers', None)
            if hasattr(layers, 'active'):
                layers.active = layer
        except FBP_DATA_ERRORS:
            pass
        if changed:
            try:
                getattr(canvas, 'data', None).update_tag()
            except FBP_DATA_ERRORS:
                pass
        _refresh_layer_tree(context)
        return {'FINISHED'}


class FBP_OT_SplitGPSingleLayer(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = 'fbp.split_gp_single_layer'
    bl_label = 'Split Grease Pencil Layer'
    bl_description = 'Extract this internal Grease Pencil layer into a new object and remove it from the source GP when possible'
    bl_options = {'REGISTER', 'UNDO'}

    layer_name: StringProperty(name='Grease Pencil Layer', default='', options={'SKIP_SAVE'})

    def execute(self, context):
        canvas = self._canvas(context)
        source_layer = _fbp_gp_layer_by_name(canvas, self.layer_name) if canvas else None
        if canvas is None or source_layer is None:
            return {'CANCELLED'}
        source_layers = _fbp_gp_data_layers(canvas)
        if len(source_layers) <= 1:
            self.report({'WARNING'}, 'This Grease Pencil already contains only this layer')
            return {'CANCELLED'}
        try:
            new_obj = canvas.copy()
            new_obj.data = canvas.data.copy()
            new_obj.name = f'{canvas.name}_{self.layer_name}'
            parent_coll = None
            for coll in tuple(getattr(canvas, 'users_collection', ()) or ()):
                parent_coll = coll
                break
            (parent_coll or context.scene.collection).objects.link(new_obj)
            new_obj.fbp_gp_layers_expanded = True
            for layer in tuple(_fbp_gp_data_layers(new_obj)):
                if str(getattr(layer, 'name', '') or '') != str(self.layer_name):
                    _fbp_remove_gp_layer(new_obj.data, layer)
            # Extraction must not leave the same strokes inside the source GP:
            # otherwise repeated clicks on the chain/split icon generate an
            # infinite set of duplicate objects while the original stack never
            # changes. Remove the selected layer only after the isolated object
            # has been linked successfully.
            refreshed_source = _fbp_gp_layer_by_name(canvas, self.layer_name)
            if refreshed_source is not None:
                _fbp_remove_gp_layer(canvas.data, refreshed_source)
            _tag_canvas(new_obj, gp_canvas_owner(canvas), kind='DRAWING')
            for obj in tuple(getattr(context, 'selected_objects', ()) or ()):
                obj.select_set(False)
            new_obj.select_set(True)
            context.view_layer.objects.active = new_obj
            try:
                canvas.data.update_tag()
                new_obj.data.update_tag()
            except FBP_DATA_ERRORS:
                pass
        except FBP_DATA_ERRORS as exc:
            fbp_warn('Could not split Grease Pencil layer', exc)
            return {'CANCELLED'}
        except Exception as exc:
            fbp_warn('Could not split Grease Pencil layer', exc)
            return {'CANCELLED'}
        _refresh_layer_tree(context)
        self.report({'INFO'}, f'Split GP layer: {self.layer_name}')
        return {'FINISHED'}


class FBP_OT_SplitGPCanvasLayers(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = 'fbp.split_gp_canvas_layers'
    bl_label = 'Split Grease Pencil Layers'
    bl_description = 'Create one Grease Pencil object per internal layer when possible'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        canvas = self._canvas(context) or _active_canvas(context)
        if canvas is None:
            self.report({'WARNING'}, 'Select one Grease Pencil canvas first')
            return {'CANCELLED'}
        layer_names = [str(getattr(layer, 'name', '') or '') for layer in _fbp_gp_data_layers(canvas)]
        if len(layer_names) <= 1:
            self.report({'WARNING'}, 'This Grease Pencil already contains a single layer')
            return {'CANCELLED'}
        created = 0
        # Extract all but the final remaining layer. The original canvas becomes
        # the last layer object, avoiding an empty Grease Pencil datablock.
        for layer_name in layer_names[:-1]:
            op = FBP_OT_SplitGPSingleLayer()
            op.canvas_name = canvas.name
            op.layer_name = layer_name
            if op.execute(context) == {'FINISHED'}:
                created += 1
        if created <= 0:
            return {'CANCELLED'}
        self.report({'INFO'}, f'Extracted {created} GP layer(s); source keeps the final layer')
        return {'FINISHED'}


class FBP_OT_CollapseGPCanvasesToOne(Operator):
    bl_idname = 'fbp.collapse_gp_canvases_to_one'
    bl_label = 'Collapse Layers in One Grease Pencil'
    bl_description = 'Join selected Grease Pencil canvases into one object when Blender supports GP object joining'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        canvases = [obj for obj in tuple(getattr(context, 'selected_objects', ()) or ()) if is_gp_drawing_canvas(obj)]
        if len(canvases) < 2:
            self.report({'WARNING'}, 'Select at least two Grease Pencil canvases')
            return {'CANCELLED'}
        active = getattr(getattr(context, 'view_layer', None), 'objects', None)
        active_obj = getattr(active, 'active', None) if active is not None else None
        target = active_obj if active_obj in canvases else canvases[0]
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except FBP_DATA_ERRORS:
            pass
        try:
            for obj in tuple(getattr(context, 'selected_objects', ()) or ()):
                obj.select_set(False)
            for obj in canvases:
                obj.hide_set(False)
                obj.select_set(True)
            context.view_layer.objects.active = target
            result = bpy.ops.object.join()
            if 'FINISHED' not in result:
                return {'CANCELLED'}
            target.fbp_gp_layers_expanded = True
            _tag_canvas(target, gp_canvas_owner(target), kind='DRAWING')
        except Exception as exc:
            fbp_warn('Could not collapse Grease Pencil canvases', exc)
            self.report({'ERROR'}, 'Blender could not join these Grease Pencil canvases')
            return {'CANCELLED'}
        _refresh_layer_tree(context)
        return {'FINISHED'}


class FBP_OT_DuplicateSelectedGPCanvases(Operator):
    bl_idname = 'fbp.duplicate_selected_gp_canvases'
    bl_label = 'Duplicate Selected Grease Pencil'
    bl_description = 'Duplicate selected Grease Pencil canvases while preserving Frame By Plane canvas tags'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        canvases = [obj for obj in tuple(getattr(context, 'selected_objects', ()) or ()) if is_gp_drawing_canvas(obj)]
        if not canvases:
            canvas = _active_canvas(context)
            canvases = [canvas] if canvas is not None else []
        if not canvases:
            return {'CANCELLED'}
        created = []
        for canvas in canvases:
            try:
                new_obj = canvas.copy()
                new_obj.data = canvas.data.copy()
                new_obj.name = f'{canvas.name}_copy'
                parent_coll = None
                for coll in tuple(getattr(canvas, 'users_collection', ()) or ()):
                    parent_coll = coll
                    break
                (parent_coll or context.scene.collection).objects.link(new_obj)
                _tag_canvas(new_obj, gp_canvas_owner(canvas), kind='DRAWING')
                created.append(new_obj)
            except Exception as exc:
                fbp_warn('Could not duplicate Grease Pencil canvas', exc)
        if not created:
            return {'CANCELLED'}
        try:
            for obj in tuple(getattr(context, 'selected_objects', ()) or ()):
                obj.select_set(False)
            for obj in created:
                obj.select_set(True)
            context.view_layer.objects.active = created[-1]
        except FBP_DATA_ERRORS:
            pass
        _refresh_layer_tree(context)
        return {'FINISHED'}


class FBP_OT_DeleteGreasePencilCanvas(Operator):
    bl_idname = "fbp.delete_grease_pencil_canvas"
    bl_label = "Delete Grease Pencil Canvas"
    bl_description = "Delete the selected generated canvas and detach its mask image; this does not delete the Frame By Plane layer"
    bl_options = {"REGISTER", "UNDO"}

    canvas_name: StringProperty(description='Display name stored by Frame By Plane. Renaming keeps internal identifiers and generated links intact.', name="Canvas", default="", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return _active_canvas(context) is not None

    def invoke(self, context, event):
        canvas = _operator_canvas(context, self.canvas_name)
        if canvas is not None and len(gp_mask_users(canvas)) > 1:
            return context.window_manager.invoke_confirm(self, event)
        return self.execute(context)

    def execute(self, context):
        canvas = _operator_canvas(context, self.canvas_name)
        deleted, users, error = delete_gp_canvas(context, canvas)
        if not deleted:
            self.report({"ERROR"}, f"Could not delete the canvas: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Deleted canvas and detached {users} mask user{'s' if users != 1 else ''}")
        return {"FINISHED"}


class FBP_OT_ToggleGPCanvasSolo(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = "fbp.toggle_gp_canvas_solo"
    bl_label = "Toggle Drawing Plane Solo"
    bl_description = "Solo or unsolo this Drawing Plane in the Layer List"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        canvas = self._canvas(context)
        if canvas is None:
            return {"CANCELLED"}
        scene = getattr(context, "scene", None) if context else None
        activating = not gp_canvas_solo_active(canvas)
        try:
            if activating:
                # GP solo is exclusive and must also isolate against normal FBP
                # plane layers. This keeps Layer List Solo consistent with Z > Solo.
                clear_gp_canvas_solo(scene, except_canvas=canvas)
                fbp_set_rna_property_silent(canvas, "fbp_gp_canvas_visible", True)
                for item in (getattr(scene, "fbp_layers", ()) or ()):
                    item.solo = False
                    rig = getattr(item, "obj", None)
                    if rig is not None:
                        fbp_set_rna_property_silent(rig, "fbp_is_visible", False)
                try:
                    canvas.hide_set(False)
                    canvas.hide_viewport = False
                    if object_in_view_layer(canvas, context):
                        for obj in tuple(getattr(context.scene, "objects", ()) or ()):  # keep Blender selection consistent with Z > Solo
                            if obj.select_get():
                                obj.select_set(False)
                        canvas.select_set(True)
                        context.view_layer.objects.active = canvas
                except FBP_DATA_ERRORS:
                    pass
            else:
                canvas[KEY_CANVAS_SOLO] = False
                if scene is not None and not any_gp_canvas_solo(scene):
                    for item in (getattr(scene, "fbp_layers", ()) or ()):
                        rig = getattr(item, "obj", None)
                        if rig is not None:
                            fbp_set_rna_property_silent(rig, "fbp_is_visible", True)
        except FBP_DATA_ERRORS:
            return {"CANCELLED"}
        try:
            from .layers import update_global_visibility
            update_global_visibility(context)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            sync_gp_canvas_visibility(context)
        _refresh_layer_tree(context)
        return {"FINISHED"}


class FBP_OT_ToggleGPCanvasHoldout(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = "fbp.toggle_gp_canvas_holdout"
    bl_label = "Toggle Drawing Plane Holdout"
    bl_description = "Toggle Blender holdout on this Drawing Plane"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        canvas = self._canvas(context)
        if canvas is None or not hasattr(canvas, "is_holdout"):
            return {"CANCELLED"}
        try:
            canvas.is_holdout = not bool(getattr(canvas, "is_holdout", False))
            _refresh_layer_tree(context)
            return {"FINISHED"}
        except FBP_DATA_ERRORS:
            return {"CANCELLED"}


class FBP_OT_ToggleGPCanvasLockSelect(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = "fbp.toggle_gp_canvas_lock_select"
    bl_label = "Toggle Drawing Plane Lock Select"
    bl_description = "Prevent or allow selecting this Drawing Plane"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        canvas = self._canvas(context)
        if canvas is None:
            return {"CANCELLED"}
        try:
            canvas.hide_select = not bool(getattr(canvas, "hide_select", False))
            if bool(getattr(canvas, "hide_select", False)) and bool(canvas.select_get()):
                canvas.select_set(False)
            _refresh_layer_tree(context)
            return {"FINISHED"}
        except FBP_DATA_ERRORS:
            return {"CANCELLED"}


class FBP_OT_ToggleGPCanvasVisibility(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = "fbp.toggle_gp_canvas_visibility"
    bl_label = "Toggle Drawing Plane Visibility"
    bl_description = "Hide or show this Drawing Plane"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        canvas = self._canvas(context)
        if canvas is None:
            return {"CANCELLED"}
        try:
            canvas.fbp_gp_canvas_visible = not bool(getattr(canvas, "fbp_gp_canvas_visible", True))
        except FBP_DATA_ERRORS:
            return {"CANCELLED"}
        sync_gp_canvas_visibility(context)
        _refresh_layer_tree(context)
        return {"FINISHED"}


class FBP_OT_ToggleGPCanvasClipping(_FBP_GPCanvasRowOperator, Operator):
    bl_idname = "fbp.toggle_gp_canvas_clipping"
    bl_label = "Toggle Drawing Plane Clipping"
    bl_description = "Mixed Grease Pencil/Plane clipping requires a proxy-raster pipeline and is not exposed as a stable layer action yet"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        canvas = self._canvas(context)
        if canvas is None:
            return {"CANCELLED"}
        try:
            if KEY_CANVAS_CLIPPING in canvas:
                canvas[KEY_CANVAS_CLIPPING] = False
        except FBP_DATA_ERRORS:
            pass
        _refresh_layer_tree(context)
        self.report({"WARNING"}, "GP ↔ Plane clipping is not stable yet; use plane-to-plane clipping or a GP Mask effect/proxy workflow")
        return {"CANCELLED"}


def gp_mask_canvas_for_rig(rig):
    """Return the primary/internal GP Mask currently assigned to *rig*."""
    if rig is None:
        return None
    for attr in (
        "fbp_gp_mask_canvas",
        "fbp_gp_mask_slot_2_canvas",
        "fbp_gp_mask_slot_3_canvas",
        "fbp_gp_mask_slot_4_canvas",
    ):
        try:
            canvas = getattr(rig, attr, None)
            if is_gp_mask_canvas(canvas):
                return canvas
        except FBP_DATA_ERRORS:
            continue
    return None


def _gp_canvas_is_selected(context, canvas):
    try:
        return bool(canvas is not None and getattr(context, "object", None) == canvas)
    except FBP_DATA_ERRORS:
        return False


def _draw_gp_mask_action_buttons(row, context, canvas, rig=None, *, include_detach=True):
    selected = _gp_canvas_is_selected(context, canvas)
    select = row.operator(
        "fbp.select_grease_pencil_canvas",
        text="",
        icon="RESTRICT_SELECT_OFF" if selected else "RESTRICT_SELECT_ON",
        emboss=False,
        depress=selected,
    )
    select.rig_name = getattr(rig, "name", "") if rig else ""
    select.canvas_name = getattr(canvas, "name", "") if canvas else ""
    if include_detach:
        detached = row.operator(
            "fbp.detach_grease_pencil_mask",
            text="",
            icon="UNLINKED" if gp_mask_bindings(canvas) else "LINKED",
            emboss=False,
        )
        detached.rig_name = getattr(rig, "name", "") if rig else ""
    return selected


def shared_mask_library_entries(scene, rig=None):
    """List the masks of this scene that a layer can use.

    Each entry is a dict with ``kind`` (``GREASE_PENCIL`` or ``FILE``),
    ``name`` (the canvas, or the layer holding the file), ``label``, ``owner``
    (the layer the mask was made on), ``image`` and, for Grease Pencil masks,
    ``canvas`` and ``users``.
    """
    entries = []
    if scene is None:
        return entries
    try:
        canvases = tuple(iter_scene_gp_canvases(scene, kind="MASK"))
    except FBP_DATA_ERRORS:
        canvases = ()
    for canvas in canvases:
        if not is_gp_mask_canvas(canvas):
            continue
        owner = gp_canvas_owner(canvas)
        try:
            users = gp_mask_users(canvas)
        except FBP_DATA_ERRORS:
            users = ()
        owner_name = str(getattr(owner, "name", "") or "")
        entries.append({
            "kind": "GREASE_PENCIL",
            "name": str(canvas.name),
            "label": owner_name or str(canvas.name),
            "owner": owner,
            "canvas": canvas,
            "image": getattr(canvas, "fbp_gp_mask_image", None),
            "users": users,
        })
    seen_paths = set()
    try:
        rigs = tuple(iter_scene_fbp_rigs(scene, fallback=True))
    except FBP_DATA_ERRORS:
        rigs = ()
    for source in rigs:
        try:
            if str(getattr(source, "fbp_imported_mask_source_type", "FILE") or "FILE") != "FILE":
                continue
            path = str(getattr(source, "fbp_imported_mask_path", "") or "")
        except FBP_DATA_ERRORS:
            continue
        if not path:
            continue
        key = bpy.path.abspath(path)
        if key in seen_paths:
            continue
        seen_paths.add(key)
        name = bpy.path.basename(path) or path
        entries.append({
            "kind": "FILE",
            "name": str(source.name),
            "label": f"{source.name} • {name}",
            "owner": source,
            "path": path,
            "image": None,
            "users": (),
        })
    return entries


def gp_mask_preview_icon(image):
    """Icon id of a small preview of a mask image, or 0."""
    if image is None:
        return 0
    try:
        preview = image.preview_ensure() if hasattr(image, "preview_ensure") else image.preview
        return int(getattr(preview, "icon_id", 0) or 0)
    except FBP_DATA_ERRORS:
        return 0


def _refresh_mask_preview(image):
    try:
        preview = getattr(image, "preview", None)
        if preview is not None:
            preview.reload()
    except FBP_DATA_ERRORS:
        pass


class FBP_OT_UseMaskFromLibrary(Operator):
    bl_idname = "fbp.use_mask_from_library"
    bl_label = "Use Mask"
    bl_description = (
        "Use this mask on the layer. A Grease Pencil mask stays shared: "
        "editing it changes every layer that uses it"
    )
    bl_options = {"REGISTER", "UNDO"}

    rig_name: StringProperty(name="Layer", default="", options={"SKIP_SAVE"})
    effect_id: StringProperty(name="Mask Slot", default="IMPORTED_MASK", options={"SKIP_SAVE"})
    source_kind: StringProperty(name="Kind", default="GREASE_PENCIL", options={"SKIP_SAVE"})
    source_name: StringProperty(name="Mask", default="", options={"SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        source = bpy.data.objects.get(str(getattr(properties, "source_name", "") or ""))
        if str(getattr(properties, "source_kind", "") or "") == "GREASE_PENCIL" and is_gp_mask_canvas(source):
            owner = gp_canvas_owner(source)
            users = len(gp_mask_users(source))
            text = f"Grease Pencil Mask drawn on {getattr(owner, 'name', source.name)}"
            if users > 1:
                text += f", used by {users} layers"
            return text + ". Click to use it on this layer and see its settings: it stays shared, so editing it changes every layer that uses it"
        path = str(getattr(source, "fbp_imported_mask_path", "") or "") if source is not None else ""
        if path:
            return f"Imported mask of {source.name}: {bpy.path.basename(path)}. Click to use it on this layer"
        return cls.bl_description

    def execute(self, context):
        rig = bpy.data.objects.get(self.rig_name) if self.rig_name else None
        if rig is None:
            roots = get_selected_fbp_roots(context)
            rig = roots[0] if roots else None
        if rig is None or not bool(getattr(rig, "is_fbp_control", False)):
            self.report({"WARNING"}, "Select a Frame By Plane layer")
            return {"CANCELLED"}
        effect_id = str(self.effect_id or "IMPORTED_MASK").upper()
        if effect_id not in GP_MASK_EFFECT_IDS:
            return {"CANCELLED"}
        slot = gp_mask_slot_contract(effect_id)
        scene = getattr(context, "scene", None)
        kind = str(self.source_kind or "").upper()
        if kind == "GREASE_PENCIL":
            canvas = bpy.data.objects.get(self.source_name)
            if not is_gp_mask_canvas(canvas):
                self.report({"ERROR"}, "This Grease Pencil mask no longer exists")
                return {"CANCELLED"}
            previous = getattr(rig, slot["canvas"], None)
            if bind_gp_mask_to_layer(canvas, rig, scene=scene, effect_id=effect_id) is None:
                self.report({"ERROR"}, "Could not use this mask on the layer")
                return {"CANCELLED"}
            if previous is not None and not _same_datablock(previous, canvas):
                _invalidate_gp_binding_cache()
                _delete_orphan_gp_mask(context, previous)
            _refresh_mask_preview(getattr(rig, slot["image"], None))
            self.report({"INFO"}, f"{rig.name} uses {canvas.name}")
            return {"FINISHED"}
        source = bpy.data.objects.get(self.source_name)
        path = str(getattr(source, "fbp_imported_mask_path", "") or "") if source is not None else ""
        if not path:
            self.report({"ERROR"}, "This mask has no image file")
            return {"CANCELLED"}
        try:
            from .geometry_nodes import fbp_add_effect, fbp_effect_is_active, fbp_update_shader_effect
            if not fbp_effect_is_active(rig, effect_id) and not fbp_add_effect(rig, effect_id, select_object_mask_helper=False):
                return {"CANCELLED"}
            previous = getattr(rig, slot["canvas"], None)
            setattr(rig, slot["canvas"], None)
            setattr(rig, slot["image"], None)
            setattr(rig, slot["source_type"], "FILE")
            setattr(rig, slot["path"], path)
            factor_prop = slot["invert"].replace("_invert", "_factor")
            for prop, source_prop in ((factor_prop, "fbp_imported_mask_factor"), (slot["invert"], "fbp_imported_mask_invert")):
                if hasattr(rig, prop):
                    setattr(rig, prop, getattr(source, source_prop))
            _invalidate_gp_binding_cache()
            if previous is not None:
                _delete_orphan_gp_mask(context, previous)
            fbp_update_shader_effect(rig, effect_id, property_names=None)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            self.report({"ERROR"}, f"Could not use this mask: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"{rig.name} uses the mask of {source.name}")
        return {"FINISHED"}


def draw_mask_library_ui(layout, context, rig, effect_id):
    """Masks of the other layers, for an Imported Layer Mask slot."""
    scene = getattr(context, "scene", None)
    entries = shared_mask_library_entries(scene, rig)
    slot = gp_mask_slot_contract(effect_id)
    current_canvas = getattr(rig, slot["canvas"], None)
    current_path = str(getattr(rig, slot["path"], "") or "")
    source_type = str(getattr(rig, slot["source_type"], "FILE") or "FILE").upper()
    box = layout.box()
    header = box.row(align=True)
    header.label(text="Masks in this File", icon="MOD_MASK")
    count = header.row(align=True)
    count.alignment = "RIGHT"
    count.label(text=str(len(entries)))
    if not entries:
        box.label(text="No other layer has a mask yet", icon="INFO")
        return
    column = box.column(align=True)
    for entry in entries:
        row = column.row(align=True)
        if entry["kind"] == "GREASE_PENCIL":
            current = source_type == "GREASE_PENCIL" and _same_datablock(current_canvas, entry["canvas"])
            icon_kwargs = ui_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer")
        else:
            current = source_type == "FILE" and bool(current_path) and bpy.path.abspath(current_path) == bpy.path.abspath(entry["path"])
            icon_kwargs = {"icon": "FILE_IMAGE"}
        op = row.operator(
            "fbp.use_mask_from_library", text=entry["label"], depress=current, **icon_kwargs,
        )
        op.rig_name = rig.name
        op.effect_id = effect_id
        op.source_kind = entry["kind"]
        op.source_name = entry["name"]
        users = len(entry.get("users", ()) or ())
        if users > 1:
            count = row.row(align=True)
            count.enabled = False
            count.label(text=str(users), icon="LINKED")
    image = getattr(rig, slot["image"], None)
    icon_id = gp_mask_preview_icon(image)
    if icon_id:
        preview = box.row()
        preview.alignment = "CENTER"
        preview.template_icon(icon_value=icon_id, scale=4.0)


def gp_mask_timeline_frames(scene, rigs, *, skip_selected=False):
    """Keyframes of the Grease Pencil masks used by *rigs*.

    With *skip_selected*, masks that are selected are left out: Blender lists
    their keys itself.
    """
    del scene
    frames = set()
    seen = set()
    for rig in tuple(rigs or ()):
        try:
            assignments = gp_mask_assignments(rig)
        except FBP_DATA_ERRORS:
            continue
        for _effect_id, canvas, _slot in assignments:
            pointer = _canvas_pointer(canvas)
            if not pointer or pointer in seen or not is_gp_mask_canvas(canvas):
                continue
            seen.add(pointer)
            try:
                if skip_selected and canvas.select_get():
                    continue
                for layer in canvas.data.layers:
                    if layer.hide:
                        continue
                    frames.update(int(frame.frame_number) for frame in layer.frames)
            except FBP_DATA_ERRORS:
                continue
    return tuple(sorted(frames))


def draw_gp_mask_settings_ui(layout, context, canvas=None, *, embedded=False, header_actions=True):
    """Draw the simplified GP Mask controls from either mask or owner plane."""
    canvas = canvas or _active_canvas(context)
    if not is_gp_mask_canvas(canvas):
        return False
    # In native GP Edit Mode keep settings read-only/minimal. Native geometry
    # changes still reach the capped quiet-time preview, but property callbacks
    # and repair helpers remain outside Blender's structural edit window.
    if _gp_mask_is_structural_edit_mode(canvas):
        root = layout.box() if embedded else layout
        header = root.row(align=True)
        header.label(text="Grease Pencil Mask", **ui_label_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer"))
        header.label(text="Edit Mode - live preview", icon="FILE_REFRESH")
        msg = root.row(align=True)
        msg.enabled = False
        msg.label(text=f"Stroke Type and {alt_shortcut_label('S')} refresh after the native tool settles", icon="INFO")
        return True
    rig = gp_canvas_owner(canvas)
    root = layout.box() if embedded else layout
    try:
        if not bool(getattr(canvas, "fbp_gp_canvas_visible", True)):
            fbp_set_rna_property_silent(canvas, "fbp_gp_canvas_visible", True)
    except FBP_DATA_ERRORS:
        pass

    if header_actions:
        header = root.row(align=False)
        header.label(text="Grease Pencil Mask", **ui_label_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer"))
        actions = header.row(align=True)
        actions.alignment = 'RIGHT'
        _draw_gp_mask_action_buttons(actions, context, canvas, rig, include_detach=True)

    # Edit / Done is the first thing to reach for: always on top, not inside
    # the closed Grease Pencil Settings section.
    editing = gp_mask_is_being_edited(context, canvas)
    edit_row = root.row(align=True)
    edit = edit_row.operator(
        "fbp.edit_grease_pencil_mask",
        text="Done" if editing else "Edit Grease Pencil Mask",
        icon="CHECKMARK" if editing else "GREASEPENCIL",
        depress=editing,
    )
    edit.rig_name = getattr(rig, "name", "") if rig else ""
    edit.canvas_name = getattr(canvas, "name", "")

    row = root.row(align=True)
    guide = bool(getattr(canvas, "fbp_gp_mask_show_guide", False))
    row.prop(canvas, "fbp_gp_mask_show_guide", text="", icon="HIDE_OFF" if guide else "HIDE_ON")
    row.prop(canvas, "fbp_gp_mask_opacity", text="Opacity", slider=True)
    row.prop(canvas, "fbp_gp_mask_invert", text="", toggle=True, icon=ui_icon("action.invert"))

    # Each checkbox enables its slider; the value is kept while it is off.
    for toggle, value, label in (
        ("fbp_gp_mask_use_blur", "fbp_gp_mask_feather", "Blur"),
        ("fbp_gp_mask_use_expand", "fbp_gp_mask_expand", "Expand"),
    ):
        row = root.row(align=True)
        split = row.split(factor=0.3, align=True)
        split.prop(canvas, toggle, text=label)
        slider = split.row(align=True)
        slider.active = bool(getattr(canvas, toggle, False))
        slider.prop(canvas, value, text="", slider=True)

    expanded = bool(getattr(canvas, "fbp_gp_mask_ui_show_settings", False))
    disclosure = root.row(align=True)
    disclosure.prop(
        canvas,
        "fbp_gp_mask_ui_show_settings",
        text="Grease Pencil Settings",
        icon="DISCLOSURE_TRI_DOWN" if expanded else "DISCLOSURE_TRI_RIGHT",
        emboss=False,
    )
    if expanded:
        settings = root.column(align=False)
        settings.prop(canvas, "fbp_gp_canvas_opacity", text="Visibility", slider=True)
        radius = settings.row(align=True)
        radius.prop(canvas, "fbp_gp_mask_auto_radius", text="Auto", toggle=True)
        manual = radius.row(align=True)
        manual.enabled = not bool(getattr(canvas, "fbp_gp_mask_auto_radius", True))
        manual.prop(canvas, "fbp_gp_mask_stroke_width", text="Radius", slider=True)
        settings.prop(canvas, "fbp_gp_mask_source", text="Geometry")
        # Passive cache/source hint below the editable mask controls.
        try:
            debug_state = _GP_MASK_DEBUG_STATE.get(_canvas_pointer(canvas), {})
            dbg_source = str(
                debug_state.get("source", canvas.get("fbp_gp_mask_debug_source", "")) or ""
            )
            dbg_points = int(
                debug_state.get("points", canvas.get("fbp_gp_mask_debug_points", 0)) or 0
            )
            dbg_lines = int(
                debug_state.get("polylines", canvas.get("fbp_gp_mask_debug_polylines", 0)) or 0
            )
            dbg_fills = int(
                debug_state.get("fills", canvas.get("fbp_gp_mask_debug_fills", 0)) or 0
            )
            if dbg_source:
                dbg = settings.row(align=True)
                dbg.label(
                    text=f"Read {dbg_source.title()} · {dbg_points} pts · {dbg_lines} lines · {dbg_fills} fills",
                    icon="FILE_REFRESH",
                )
        except FBP_DATA_ERRORS:
            pass

    # Final mask quality stays fixed at 1024px; Preview only caps the live
    # preview while drawing.
    root.prop(canvas, "fbp_gp_mask_preview_quality", text="Preview")
    return True


class FBP_PT_GreasePencilCanvas(Panel):
    bl_label = "Grease Pencil"
    bl_description = "Create and manage a Grease Pencil canvas linked to the selected Frame By Plane layer"
    bl_idname = "FBP_PT_grease_pencil_canvas"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Frame By Plane"
    bl_order = 4

    @classmethod
    def poll(cls, context):
        if is_gp_canvas(getattr(context, "object", None)):
            return True
        return bool(get_selected_fbp_roots(context))

    def draw_header(self, _context):
        self.layout.label(text="", **ui_label_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer"))

    def draw(self, context):
        layout = configure_layout(self.layout)
        canvas = _active_canvas(context)
        if canvas is None:
            empty = empty_state(
                layout,
                "No Grease Pencil Layer",
                "Create a drawing layer linked to the selected Frame By Plane layer.",
                icon="GREASEPENCIL",
            )
            empty.operator("fbp.add_grease_pencil_canvas", text="Add Grease Pencil Layer", **ui_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer"))
            return
        if is_gp_mask_canvas(canvas):
            draw_gp_mask_settings_ui(layout, context, canvas)
            return

        rig = gp_canvas_owner(canvas)
        top = layout.box()
        configure_layout(top)
        section_header(top, "Active Drawing", icon="GREASEPENCIL")
        row = top.row(align=False)
        row.prop(canvas, "fbp_color_tag", text="", icon_only=True)
        row.prop(canvas, "fbp_layer_name", text="", **ui_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer"))
        row.operator("fbp.delete_grease_pencil_canvas", text="", icon="TRASH")

        if is_gp_drawing_canvas(canvas):
            linked = rig is not None
            row = top.row(align=False)
            visible = bool(getattr(canvas, "fbp_gp_canvas_visible", True))
            row.prop(
                canvas, "fbp_gp_canvas_visible", text="", toggle=True,
                icon="HIDE_OFF" if visible else "HIDE_ON",
            )
            row.prop(canvas, "fbp_gp_canvas_opacity", text="Opacity", slider=True)
            row.prop(canvas, "fbp_gp_canvas_render", text="", toggle=True, icon="RESTRICT_RENDER_OFF")

            row = top.row(align=True)
            row.label(
                text=(f"Linked to {rig.name}" if linked else "Free / Independent"),
                icon="LINKED" if linked else "UNLINKED",
            )
            relink = row.operator(
                "fbp.link_grease_pencil_canvas",
                text="",
                icon="LINKED" if linked else "UNLINKED",
            )
            relink.canvas_name = canvas.name

            section_gap(layout)
            alignment = layout.box()
            configure_layout(alignment)
            section_header(
                alignment,
                "Plane Link" if linked else "World Placement",
                icon="LINKED" if linked else "WORLD",
            )
            if linked:
                alignment.prop(canvas, "fbp_gp_attachment_mode", text="Attachment")
                row = alignment.row(align=True)
                row.prop(canvas, "fbp_gp_canvas_distance", text="Distance")
                row.prop(canvas, "fbp_gp_canvas_scale", text="Scale")
                row = alignment.row(align=True)
                row.prop(canvas, "fbp_gp_canvas_offset_x", text="Offset X")
                row.prop(canvas, "fbp_gp_canvas_offset_y", text="Y")
                timing = alignment.row(align=True)
                timing.operator("fbp.gp_match_plane_timing", text="Align Existing", icon="TIME")
            else:
                hint_row(alignment, "Transform the object normally in the viewport", icon="INFO")
                alignment.prop(canvas, "fbp_gp_canvas_lock_transform", text="Lock Transform")
            section_gap(layout)
            _draw_gp_52_material_settings(layout, canvas)
            return

        draw_gp_mask_settings_ui(layout, context, canvas)


def draw_gp_canvas_layer_ui(layout, context, canvas=None):
    """Draw GP controls as part of the selected Layer settings, not a panel."""
    canvas = canvas or _active_canvas(context)
    if canvas is None:
        layout.operator("fbp.add_grease_pencil_canvas", text="Add Grease Pencil Layer", **ui_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer"))
        return
    if is_gp_mask_canvas(canvas):
        note = layout.box()
        note.label(text="Grease Pencil Mask", **ui_label_icon_kwargs("menu.gp_layer", fallback="menu.gp_layer"))
        note.label(text="Edit mask settings in Modifiers", icon="MODIFIER")
        return
    # Reuse the tested panel drawing implementations through lightweight UI
    # proxies. The panel classes remain implementation details and are not
    # registered, so Blender exposes one integrated Layer workflow only.
    FBP_PT_GreasePencilCanvas.draw(_FBPLayoutProxy(layout), context)
    if not is_gp_drawing_canvas(canvas):
        return
    workflow = layout.box()
    workflow_open = bool(getattr(canvas, "fbp_gp_ui_show_workflow", False))
    workflow.prop(
        canvas, "fbp_gp_ui_show_workflow", text="Drawing Tools", emboss=False,
        icon="DOWNARROW_HLT" if workflow_open else "RIGHTARROW_THIN",
    )
    if not workflow_open:
        return
    try:
        from .grease_pencil_workflow import FBP_PT_GreasePencilTiming
        box = layout.box()
        opened = bool(getattr(canvas, "fbp_gp_ui_show_timing", False))
        header = box.row(align=True)
        header.prop(
            canvas, "fbp_gp_ui_show_timing", text="Drawing Timing", emboss=False,
            icon="DOWNARROW_HLT" if opened else "RIGHTARROW_THIN",
        )
        header.label(text="", icon="KEYFRAME")
        if opened:
            FBP_PT_GreasePencilTiming.draw(_FBPLayoutProxy(box), context)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not draw integrated Grease Pencil workflow", exc)
