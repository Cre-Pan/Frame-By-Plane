"""Lattice effect operators: camera flatten, helper editing, poses, pins, bones, corner pin and point handles.

Moved out of effect_operators.py unchanged. effect_operators re-exports these
names for existing callers and reloads this module with itself.
"""

from functools import wraps

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator
from mathutils import Vector

from .effect_operators import (
    FBP_DATA_ERRORS,
    FBP_EFFECT_LATTICE,
    _FBP_LATTICE_BAKED_KEY,
    _FBP_LATTICE_FLATTEN_CACHE,
    _FBP_LATTICE_MODE_KEY,
    _fbp_apply_lattice_camera_flatten,
    _fbp_apply_lattice_corner_pin,
    _fbp_apply_lattice_effect,
    _fbp_apply_lattice_grid_settings,
    _fbp_cleanup_incomplete_lattice_setup,
    _fbp_configure_lattice_visibility,
    _fbp_invalidate_live_lattice_cache,
    _fbp_last_lattice_error,
    _fbp_lattice_detail_modifier,
    _fbp_lattice_fit_matrix,
    _fbp_lattice_grid_loops,
    _fbp_lattice_mode,
    _fbp_lattice_modifier,
    _fbp_lattice_object,
    _fbp_lattice_runtime_key,
    _fbp_lattice_scene_camera,
    _fbp_plane,
    _fbp_reset_lattice_points,
    _fbp_select_lattice_helper,
    _fbp_set_enabled,
    _fbp_stabilize_lattice_helper,
    _fbp_update_lattice_data,
    fbp_focus_lattice_ui,
    fbp_set_rna_property_silent,
)
from .ui_context import restore_modal_cursor


def _lattice_settings(rig):
    """The layer's own Lattice settings, to put them back after a failed command."""
    return {
        prop.identifier: getattr(rig, prop.identifier)
        for prop in rig.bl_rna.properties
        if prop.identifier.startswith("fbp_lattice_")
        and prop.type in {'BOOLEAN', 'ENUM', 'FLOAT', 'INT', 'STRING'}
        and not prop.is_readonly and not getattr(prop, "is_array", False)
    }


def _restores_cage_on_cancel(method):
    """Undo by hand what a command did before it gave up.

    Blender records no Undo step for a cancelled command. A cage created by
    one stayed in the scene without the user asking for it, and the next Undo
    crashed Blender, because its history did not know the new objects.
    """
    def run(self, context, *args):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None:
            return method(self, context, *args)
        rig_name = rig.name
        had_cage = _fbp_lattice_object(rig) is not None
        settings = _lattice_settings(rig)
        result = method(self, context, *args)
        if result != {'CANCELLED'}:
            return result
        rig = bpy.data.objects.get(rig_name)
        if rig is None:
            return result
        changed = {name: value for name, value in settings.items() if getattr(rig, name, value) != value}
        for name, value in changed.items():
            fbp_set_rna_property_silent(rig, name, value)
        if not had_cage:
            if _fbp_lattice_object(rig) is not None:
                _fbp_cleanup_incomplete_lattice_setup(rig, force=True)
        elif changed:
            _fbp_apply_lattice_effect(rig, select=False)
        return result

    # Blender counts the arguments of ``execute`` and ``invoke``.
    if method.__name__ == "invoke":
        @wraps(method)
        def invoke(self, context, event):
            return run(self, context, event)
        return invoke

    @wraps(method)
    def execute(self, context):
        return run(self, context)
    return execute


class FBP_OT_UpdateLatticeFlatten(Operator):
    bl_idname = "fbp.update_lattice_flatten"
    bl_label = "Update Camera Flatten"
    bl_description = "Recalculate the Lattice so the plane preserves its current camera-space perspective on a camera-parallel surface"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None:
            return {'CANCELLED'}
        if _fbp_lattice_scene_camera(getattr(context, "scene", None)) is None:
            self.report({'ERROR'}, "Set an active Scene Camera before using Camera Flatten")
            return {'CANCELLED'}
        if not _fbp_apply_lattice_effect(rig, select=False):
            self.report({'ERROR'}, _fbp_last_lattice_error(rig) or "Could not create the Lattice cage")
            return {'CANCELLED'}
        if not _fbp_apply_lattice_camera_flatten(rig, scene=context.scene, force=True):
            self.report({'WARNING'}, "Camera Flatten could not be calculated for this plane and camera")
            return {'CANCELLED'}
        fbp_focus_lattice_ui(context, rig)
        self.report({'INFO'}, "Updated Camera Flatten")
        return {'FINISHED'}


class FBP_OT_FreezeLatticeFlatten(Operator):
    bl_idname = "fbp.freeze_lattice_flatten"
    bl_label = "Freeze and Edit Lattice"
    bl_description = "Bake the current Camera Flatten into the Lattice, stop live updates and switch to Freeform editing"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
            return {'CANCELLED'}
        if _fbp_lattice_scene_camera(getattr(context, "scene", None)) is None:
            self.report({'ERROR'}, "Set an active Scene Camera before freezing Camera Flatten")
            return {'CANCELLED'}
        _fbp_apply_lattice_camera_flatten(rig, scene=context.scene, force=True)
        fbp_set_rna_property_silent(rig, "fbp_lattice_live_update", False)
        fbp_set_rna_property_silent(rig, "fbp_lattice_mode", "FREEFORM")
        fbp_set_rna_property_silent(rig, "fbp_lattice_interpolation", "LINEAR")
        fbp_set_rna_property_silent(rig, "fbp_lattice_show_cage", True)
        helper = _fbp_lattice_object(rig)
        if helper is not None:
            try:
                helper[_FBP_LATTICE_MODE_KEY] = "FREEFORM"
                helper[_FBP_LATTICE_BAKED_KEY] = True
                _fbp_stabilize_lattice_helper(helper)
                if bpy.context.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                bpy.ops.object.select_all(action="DESELECT")
                helper.hide_set(False)
                helper.select_set(True)
                bpy.context.view_layer.objects.active = helper
                bpy.ops.object.mode_set(mode='EDIT')
                try:
                    bpy.ops.lattice.select_all(action='DESELECT')
                except FBP_DATA_ERRORS:
                    pass
            except FBP_DATA_ERRORS:
                pass
        cache_key = _fbp_lattice_runtime_key(rig)
        if cache_key is not None:
            _FBP_LATTICE_FLATTEN_CACHE.pop(cache_key, None)
        fbp_focus_lattice_ui(context, rig)
        self.report({'INFO'}, "Camera perspective baked into an editable Freeform Lattice")
        return {'FINISHED'}


class FBP_OT_SetupLatticeCameraFlatten(Operator):
    bl_idname = "fbp.setup_lattice_camera_flatten"
    bl_label = "Set Up Camera Flatten"
    bl_description = "Configure a balanced perspective cage, enable Camera Flatten and start live camera-relative correction"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None:
            return {'CANCELLED'}
        camera = _fbp_lattice_scene_camera(getattr(context, "scene", None))
        if camera is None:
            self.report({'ERROR'}, "Set an active Scene Camera before using Camera Flatten")
            return {'CANCELLED'}
        camera_type = str(getattr(getattr(camera, "data", None), "type", "") or "").upper()
        if camera_type not in {"PERSP", "ORTHO"}:
            self.report({'ERROR'}, "Camera Flatten supports Perspective and Orthographic cameras")
            return {'CANCELLED'}
        try:
            from .lattice_corner_pin import remove_handles
            remove_handles(rig, _fbp_lattice_object(rig))
        except (ImportError,) + FBP_DATA_ERRORS:
            pass
        for name, value in (
            ("fbp_lattice_mode", "CAMERA_FLATTEN"),
            ("fbp_lattice_live_update", True),
            ("fbp_lattice_show_cage", True),
            ("fbp_lattice_grid_preset", "LOOPS_4"),
            ("fbp_lattice_mesh_detail_mode", "AUTO"),
            ("fbp_lattice_mesh_density", "DOUBLE"),
            ("fbp_lattice_mesh_subdivisions", 3),
        ):
            fbp_set_rna_property_silent(rig, name, value)
        _fbp_apply_lattice_grid_settings(rig)
        if not _fbp_apply_lattice_effect(rig, select=False):
            return {'CANCELLED'}
        if not _fbp_apply_lattice_camera_flatten(rig, scene=context.scene, force=True):
            self.report({'WARNING'}, "Camera Flatten could not be calculated for this pose")
            return {'CANCELLED'}
        helper = _fbp_lattice_object(rig)
        if helper is not None:
            try:
                helper[_FBP_LATTICE_BAKED_KEY] = False
            except FBP_DATA_ERRORS:
                pass
        fbp_focus_lattice_ui(context, rig)
        self.report({'INFO'}, "Camera Flatten ready: animate the layer or bake the correction")
        return {'FINISHED'}


class FBP_OT_BakeLatticeFlatten(Operator):
    bl_idname = "fbp.bake_lattice_flatten"
    bl_label = "Bake and Keep Animating"
    bl_description = "Bake the current camera correction into the Lattice, stop live recalculation and keep the layer selected for normal animation"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
            return {'CANCELLED'}
        if _fbp_lattice_scene_camera(getattr(context, "scene", None)) is None:
            self.report({'ERROR'}, "Set an active Scene Camera before baking Camera Flatten")
            return {'CANCELLED'}
        if not _fbp_apply_lattice_camera_flatten(rig, scene=context.scene, force=True):
            self.report({'WARNING'}, "Camera Flatten could not be calculated for this pose")
            return {'CANCELLED'}
        fbp_set_rna_property_silent(rig, "fbp_lattice_live_update", False)
        fbp_set_rna_property_silent(rig, "fbp_lattice_mode", "FREEFORM")
        fbp_set_rna_property_silent(rig, "fbp_lattice_interpolation", "LINEAR")
        helper = _fbp_lattice_object(rig)
        if helper is not None:
            try:
                helper[_FBP_LATTICE_MODE_KEY] = "FREEFORM"
                helper[_FBP_LATTICE_BAKED_KEY] = True
                _fbp_stabilize_lattice_helper(helper)
            except FBP_DATA_ERRORS:
                pass
        cache_key = _fbp_lattice_runtime_key(rig)
        if cache_key is not None:
            _FBP_LATTICE_FLATTEN_CACHE.pop(cache_key, None)
        try:
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            plane = _fbp_plane(rig)
            if helper is not None:
                helper.select_set(False)
            for obj in (rig, plane):
                if obj is not None:
                    obj.select_set(True)
            bpy.context.view_layer.objects.active = rig
        except FBP_DATA_ERRORS:
            pass
        fbp_focus_lattice_ui(context, rig)
        self.report({'INFO'}, "Perspective baked. Local rotation and animation remain editable")
        return {'FINISHED'}


class FBP_OT_RebuildLatticeHelper(Operator):
    bl_idname = "fbp.rebuild_lattice_helper"
    bl_label = "Rebuild Lattice Cage"
    bl_description = "Remove only the generated Lattice helper and modifiers for this layer, then create a clean cage without changing the source plane or image"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None:
            self.report({'ERROR'}, "Frame By Plane layer not found")
            return {'CANCELLED'}
        _fbp_cleanup_incomplete_lattice_setup(rig, force=True)
        _fbp_set_enabled(rig, FBP_EFFECT_LATTICE, True)
        if not _fbp_apply_lattice_effect(rig, select=False):
            _fbp_set_enabled(rig, FBP_EFFECT_LATTICE, False)
            self.report({'ERROR'}, _fbp_last_lattice_error(rig) or "Lattice rebuild failed")
            return {'CANCELLED'}
        fbp_focus_lattice_ui(context, rig)
        self.report({'INFO'}, "Lattice cage rebuilt")
        return {'FINISHED'}


class FBP_OT_SelectLatticeHelper(Operator):
    bl_idname = "fbp.select_lattice_helper"
    bl_label = "Select Lattice Cage"
    bl_description = "Reveal and select the generated Lattice cage. Object transforms stay locked; use Edit Cage for deformation"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
            self.report({'ERROR'}, _fbp_last_lattice_error(rig) or "Could not create the Lattice cage")
            return {'CANCELLED'}
        helper = _fbp_lattice_object(rig)
        if helper is None:
            self.report({'ERROR'}, "The Lattice cage is missing")
            return {'CANCELLED'}
        fbp_set_rna_property_silent(rig, "fbp_lattice_show_cage", True)
        plane = _fbp_plane(rig)
        _fbp_configure_lattice_visibility(
            rig, plane, helper, _fbp_lattice_modifier(plane),
            _fbp_lattice_detail_modifier(plane), context=context,
        )
        if not _fbp_select_lattice_helper(rig, helper, context=context):
            self.report({'ERROR'}, "The cage exists but is not available in the active View Layer")
            return {'CANCELLED'}
        return {'FINISHED'}


class FBP_OT_SetLatticePerspectiveGrid(Operator):
    bl_idname = "fbp.set_lattice_perspective_grid"
    bl_label = "Set Lattice Grid"
    bl_description = "Set a cage grid preset and matching non-destructive mesh detail. Changing grid resolution resets existing point edits"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    grid_size: IntProperty(description='Size control for the generated result. Higher values increase visual coverage and may increase viewport cost.', name="Grid Size", default=4, min=2, max=8, options={'SKIP_SAVE'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None:
            return {'CANCELLED'}
        raw_size = int(self.grid_size)
        size = 2 if raw_size <= 2 else (4 if raw_size <= 4 else (8 if raw_size >= 8 else 6))
        detail = {2: 1, 4: 2, 6: 3, 8: 4}[size]
        loops = max(0, size - 2)
        preset = {0: "CORNERS", 1: "BASIC", 2: "LOOPS_2", 4: "LOOPS_4"}.get(loops, "CUSTOM")
        fbp_set_rna_property_silent(rig, "fbp_lattice_grid_preset", preset)
        fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_u", loops)
        fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_v", loops)
        _fbp_apply_lattice_grid_settings(rig)
        fbp_set_rna_property_silent(rig, "fbp_lattice_mesh_detail_mode", "AUTO")
        fbp_set_rna_property_silent(rig, "fbp_lattice_mesh_density", "DOUBLE")
        fbp_set_rna_property_silent(rig, "fbp_lattice_mesh_subdivisions", detail)
        if not _fbp_apply_lattice_effect(rig, select=False):
            return {'CANCELLED'}
        fbp_focus_lattice_ui(context, rig)
        self.report({'INFO'}, f"Planar Lattice set to {size} × {size}; mesh density follows at 2×")
        return {'FINISHED'}


class FBP_OT_ResetLatticeHelper(Operator):
    bl_idname = "fbp.reset_lattice_helper"
    bl_label = "Reset Lattice"
    bl_description = "Restore a regular undeformed cage around the current plane and return to Freeform mode"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
            return {'CANCELLED'}
        helper = _fbp_lattice_object(rig)
        plane = _fbp_plane(rig)
        if helper is None or plane is None:
            return {'CANCELLED'}
        fbp_set_rna_property_silent(rig, "fbp_lattice_mode", "FREEFORM")
        fbp_set_rna_property_silent(rig, "fbp_lattice_live_update", True)
        try:
            helper.matrix_world = _fbp_lattice_fit_matrix(plane)
            helper[_FBP_LATTICE_MODE_KEY] = "FREEFORM"
            helper[_FBP_LATTICE_BAKED_KEY] = False
        except FBP_DATA_ERRORS:
            return {'CANCELLED'}
        if not _fbp_reset_lattice_points(helper):
            return {'CANCELLED'}
        _fbp_stabilize_lattice_helper(helper)
        try:
            from .lattice_pins import bind, reset_pins, rig_pins
            reset_pins(rig_pins(rig))
            bind(rig, helper, plane, force=False)
            from .lattice_bones import bones_object, reset_pose
            armature = bones_object(rig)
            if armature is not None:
                reset_pose(armature)
            from .lattice_corner_pin import remove_handles
            remove_handles(rig, helper)
        except (ImportError,) + FBP_DATA_ERRORS:
            pass
        cache_key = _fbp_lattice_runtime_key(rig)
        if cache_key is not None:
            _FBP_LATTICE_FLATTEN_CACHE.pop(cache_key, None)
        fbp_focus_lattice_ui(context, rig)
        self.report({'INFO'}, "Lattice reset")
        return {'FINISHED'}


class FBP_OT_EditLatticeHelper(Operator):
    bl_idname = "fbp.edit_lattice_helper"
    bl_label = "Edit Lattice"
    bl_description = "Enter planar Lattice Edit Mode with all points deselected. Move one control point for a corner, or press A to transform the whole cage"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
            self.report({'ERROR'}, _fbp_last_lattice_error(rig) or "Could not create the Lattice cage")
            return {'CANCELLED'}
        if _fbp_lattice_mode(rig) == "CORNER_PIN":
            # Editing the cage freezes the perspective as a Freeform shape.
            _fbp_apply_lattice_corner_pin(rig, force=True)
            fbp_set_rna_property_silent(rig, "fbp_lattice_mode", "FREEFORM")
            try:
                from .lattice_corner_pin import remove_handles
                helper = _fbp_lattice_object(rig)
                remove_handles(rig, helper)
                if helper is not None:
                    helper[_FBP_LATTICE_MODE_KEY] = "FREEFORM"
            except (ImportError,) + FBP_DATA_ERRORS:
                pass
        if _fbp_lattice_mode(rig) == "CAMERA_FLATTEN":
            _fbp_apply_lattice_camera_flatten(rig, scene=context.scene, force=True)
            fbp_set_rna_property_silent(rig, "fbp_lattice_live_update", False)
            fbp_set_rna_property_silent(rig, "fbp_lattice_mode", "FREEFORM")
            fbp_set_rna_property_silent(rig, "fbp_lattice_interpolation", "LINEAR")
            helper = _fbp_lattice_object(rig)
            if helper is not None:
                try:
                    helper[_FBP_LATTICE_MODE_KEY] = "FREEFORM"
                    helper[_FBP_LATTICE_BAKED_KEY] = True
                    _fbp_stabilize_lattice_helper(helper)
                except FBP_DATA_ERRORS:
                    pass
        fbp_set_rna_property_silent(rig, "fbp_lattice_show_cage", True)
        if not _fbp_apply_lattice_effect(rig, select=True):
            return {'CANCELLED'}
        fbp_focus_lattice_ui(context, rig)
        try:
            bpy.ops.object.mode_set(mode='EDIT')
            try:
                bpy.ops.lattice.select_all(action='DESELECT')
            except FBP_DATA_ERRORS:
                pass
        except FBP_DATA_ERRORS as exc:
            self.report({'ERROR'}, f"Could not enter Lattice Edit Mode: {exc}")
            return {'CANCELLED'}
        return {'FINISHED'}


class FBP_OT_FinishLatticeEditing(Operator):
    bl_idname = "fbp.finish_lattice_editing"
    bl_label = "Finish Lattice Editing"
    bl_description = "Exit Lattice Edit Mode and return selection to the Frame By Plane layer rig"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None:
            self.report({'ERROR'}, "Frame By Plane layer not found")
            return {'CANCELLED'}
        try:
            if getattr(context, "mode", "OBJECT") != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            for obj in tuple(getattr(context, "selected_objects", ()) or ()):
                try:
                    obj.select_set(False)
                except FBP_DATA_ERRORS:
                    pass
            rig.hide_set(False)
            rig.select_set(True)
            context.view_layer.objects.active = rig
            fbp_focus_lattice_ui(context, rig)
        except FBP_DATA_ERRORS as exc:
            self.report({'ERROR'}, f"Could not return to the layer: {exc}")
            return {'CANCELLED'}
        helper = _fbp_lattice_object(rig)
        if helper is not None and _fbp_lattice_exit_edit(context, helper):
            # A pose edit ends here: later cage edits shape the rest cage again.
            from .lattice_poses import set_active_pose
            try:
                set_active_pose(helper, "")
            except FBP_DATA_ERRORS:
                pass
        return {'FINISHED'}


def _fbp_lattice_exit_edit(context, helper):
    """Leave Lattice Edit Mode on the cage itself, whatever object is active.

    Edits made in Edit Mode reach the active shape key only on exit, so this
    must run before the active pose changes or a pose is added or removed.
    """
    if helper is None or str(getattr(helper, "mode", "OBJECT") or "OBJECT") == "OBJECT":
        return True
    # mode_set acts on the active object: make the cage active both in the
    # View Layer and in any context override the caller runs under.
    view_layer = getattr(context, "view_layer", None) or bpy.context.view_layer
    previous = view_layer.objects.active
    try:
        view_layer.objects.active = helper
        with bpy.context.temp_override(active_object=helper, object=helper, edit_object=helper):
            bpy.ops.object.mode_set(mode="OBJECT")
    except FBP_DATA_ERRORS:
        return False
    finally:
        try:
            if previous is not None and previous != helper:
                view_layer.objects.active = previous
        except FBP_DATA_ERRORS:
            pass
    return str(getattr(helper, "mode", "OBJECT") or "OBJECT") == "OBJECT"


def _fbp_lattice_pose_rig(operator, context):
    """Resolve the layer for a pose operator; poses need a Freeform cage."""
    rig = bpy.data.objects.get(str(operator.rig_name or ""))
    if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
        operator.report({'ERROR'}, _fbp_last_lattice_error(rig) or "Could not create the Lattice cage")
        return None, None
    if _fbp_lattice_mode(rig) == "CAMERA_FLATTEN":
        operator.report({'WARNING'}, "Poses work on a Freeform cage: Bake or Freeze Camera Flatten first")
        return None, None
    helper = _fbp_lattice_object(rig)
    if helper is None:
        operator.report({'ERROR'}, "The Lattice cage is missing")
        return None, None
    return rig, helper


class FBP_OT_AddLatticePose(Operator):
    bl_idname = "fbp.add_lattice_pose"
    bl_label = "Add Deformation Pose"
    bl_description = "Add an animatable deformation slider. Presets shape it for you; Custom starts from the rest cage and opens it for editing. Sliders mix and can be keyframed"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    preset: StringProperty(name="Preset", description="Deformation preset; empty for a custom pose", default="", options={'SKIP_SAVE'})

    @_restores_cage_on_cancel
    def execute(self, context):
        from .lattice_poses import PRESETS, add_pose, preset_minimum_points, set_active_pose
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        # Commit the current edit to the key it belongs to first.
        if not _fbp_lattice_exit_edit(context, _fbp_lattice_object(rig) if rig is not None else None):
            return {'CANCELLED'}
        rig, helper = _fbp_lattice_pose_rig(self, context)
        if helper is None:
            return {'CANCELLED'}
        preset = str(self.preset or "").upper()
        if preset and preset not in PRESETS:
            return {'CANCELLED'}
        need_u, need_v = preset_minimum_points(preset) if preset else (2, 2)
        points_u = int(getattr(rig, "fbp_lattice_points_u", 4) or 4)
        points_v = int(getattr(rig, "fbp_lattice_points_v", 4) or 4)
        if points_u < need_u or points_v < need_v:
            # A curve cannot be expressed with too few control points: refine
            # the cage first (existing shape and poses are resampled).
            loops_u, loops_v = _fbp_lattice_grid_loops(rig)
            loops_u, loops_v = max(loops_u, need_u - 2), max(loops_v, need_v - 2)
            fbp_set_rna_property_silent(rig, "fbp_lattice_grid_preset", "CUSTOM")
            fbp_set_rna_property_silent(rig, "fbp_lattice_link_loops", loops_u == loops_v)
            fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_u", loops_u)
            fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_v", loops_v)
            _fbp_apply_lattice_grid_settings(rig)
            if not _fbp_apply_lattice_effect(rig, select=False):
                return {'CANCELLED'}
            helper = _fbp_lattice_object(rig)
            self.report({'INFO'}, f"Cage refined to {loops_u} × {loops_v} loops for a smooth {PRESETS[preset][0]}")
        try:
            pose = add_pose(helper, preset)
        except FBP_DATA_ERRORS as exc:
            self.report({'ERROR'}, f"Could not add the pose: {exc}")
            return {'CANCELLED'}
        _fbp_invalidate_live_lattice_cache()
        if not preset:
            set_active_pose(helper, pose.name)
            if "FINISHED" not in bpy.ops.fbp.edit_lattice_helper(rig_name=rig.name):
                set_active_pose(helper, "")
            return {'FINISHED'}
        set_active_pose(helper, "")
        fbp_focus_lattice_ui(context, rig)
        return {'FINISHED'}


class FBP_OT_EditLatticePose(Operator):
    bl_idname = "fbp.edit_lattice_pose"
    bl_label = "Edit Pose"
    bl_description = "Shape this pose in the cage: it is shown alone at full strength until you press Done"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    pose_name: StringProperty(name="Pose", options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        from .lattice_poses import set_active_pose
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        # Commit the current edit to the key it belongs to first.
        if not _fbp_lattice_exit_edit(context, _fbp_lattice_object(rig) if rig is not None else None):
            return {'CANCELLED'}
        rig, helper = _fbp_lattice_pose_rig(self, context)
        if helper is None or not set_active_pose(helper, self.pose_name):
            return {'CANCELLED'}
        if "FINISHED" not in bpy.ops.fbp.edit_lattice_helper(rig_name=rig.name):
            set_active_pose(helper, "")
            return {'CANCELLED'}
        return {'FINISHED'}


class FBP_OT_RemoveLatticePose(Operator):
    bl_idname = "fbp.remove_lattice_pose"
    bl_label = "Remove Pose"
    bl_description = "Remove this deformation pose and its animation"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    pose_name: StringProperty(name="Pose", options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        from .lattice_poses import remove_pose
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        helper = _fbp_lattice_object(rig) if rig is not None else None
        if helper is None:
            return {'CANCELLED'}
        if not _fbp_lattice_exit_edit(context, helper):
            return {'CANCELLED'}
        try:
            removed = remove_pose(helper, self.pose_name)
        except FBP_DATA_ERRORS as exc:
            self.report({'ERROR'}, f"Could not remove the pose: {exc}")
            return {'CANCELLED'}
        _fbp_invalidate_live_lattice_cache()
        return {'FINISHED'} if removed else {'CANCELLED'}


def _fbp_lattice_pins_target(operator, *, report=True):
    """Resolve (rig, helper, plane) for a pin operator on a Freeform cage."""
    rig = bpy.data.objects.get(str(operator.rig_name or ""))
    if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
        if report:
            operator.report({'ERROR'}, _fbp_last_lattice_error(rig) or "Could not create the Lattice cage")
        return None, None, None
    if _fbp_lattice_mode(rig) == "CAMERA_FLATTEN":
        if report:
            operator.report({'WARNING'}, "Pins work on a Freeform cage: Bake or Freeze Camera Flatten first")
        return None, None, None
    helper = _fbp_lattice_object(rig)
    plane = _fbp_plane(rig)
    if helper is None or plane is None:
        if report:
            operator.report({'ERROR'}, "The Lattice cage is missing")
        return None, None, None
    return rig, helper, plane


def _fbp_refine_lattice_cage(operator, rig, plane, points_u, points_v):
    """Raise the cage to at least points_u × points_v (shape and poses are kept)."""
    current_u = int(getattr(rig, "fbp_lattice_points_u", 4) or 4)
    current_v = int(getattr(rig, "fbp_lattice_points_v", 4) or 4)
    points_u, points_v = max(points_u, current_u), max(points_v, current_v)
    if (points_u, points_v) == (current_u, current_v):
        return True
    loops_u, loops_v = points_u - 2, points_v - 2
    fbp_set_rna_property_silent(rig, "fbp_lattice_grid_preset", "CUSTOM")
    fbp_set_rna_property_silent(rig, "fbp_lattice_link_loops", loops_u == loops_v)
    fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_u", loops_u)
    fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_v", loops_v)
    _fbp_apply_lattice_grid_settings(rig)
    if not _fbp_apply_lattice_effect(rig, select=False):
        return False
    operator.report({'INFO'}, f"Cage refined to {points_u} × {points_v} points")
    return True


def _fbp_click_rest_point(context, plane, region, region_3d, coord):
    """World point on the flat layer under a click (follows a bent layer)."""
    from bpy_extras import view3d_utils
    from .lattice_pins import deformed_hit, ray_plane_point
    origin = view3d_utils.region_2d_to_origin_3d(region, region_3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, region_3d, coord)
    hit = deformed_hit(plane, context.evaluated_depsgraph_get(), origin, direction)
    rest = hit[1] if hit is not None else None
    if rest is None:
        rest = ray_plane_point(plane, origin, direction)
    return rest


# Regions drawn over the 3D View (sidebar, toolbar, headers, asset shelf):
# a click there belongs to the interface, never to the layer under it.
_FBP_VIEW3D_OVERLAP_REGIONS = frozenset({
    'UI', 'TOOLS', 'HEADER', 'TOOL_HEADER', 'FOOTER', 'HUD',
    'ASSET_SHELF', 'ASSET_SHELF_HEADER', 'NAVIGATION_BAR', 'TOOL_PROPS',
})


def _fbp_view3d_under_mouse(context, event):
    """Return (area, region, region_3d) of the 3D View under the mouse.

    Over a 3D View's sidebar, toolbar or header the area comes back without a
    region, so the click reaches the interface instead of placing a handle.
    In Quad View the region under the mouse brings its own view.
    """
    screen = getattr(getattr(context, "window", None), "screen", None)
    if screen is None:
        return None, None, None
    x, y = int(event.mouse_x), int(event.mouse_y)

    def inside(item):
        return item.x <= x < item.x + item.width and item.y <= y < item.y + item.height

    for area in screen.areas:
        if area.type != 'VIEW_3D' or not inside(area):
            continue
        for region in area.regions:
            if region.type in _FBP_VIEW3D_OVERLAP_REGIONS and region.width > 1 and region.height > 1 and inside(region):
                return area, None, None
        for region in area.regions:
            if region.type == 'WINDOW' and inside(region):
                region_3d = getattr(region, "data", None)
                if not isinstance(region_3d, bpy.types.RegionView3D):
                    region_3d = getattr(area.spaces.active, "region_3d", None)
                return area, region, region_3d
        return area, None, None
    return None, None, None


def _fbp_point_on_layer(plane, world_point, margin=0.02):
    """True when a world point on the plane's surface lies inside the layer rectangle."""
    try:
        local = plane.matrix_world.inverted_safe() @ Vector(world_point)
        xs = [vertex.co.x for vertex in plane.data.vertices]
        ys = [vertex.co.y for vertex in plane.data.vertices]
        pad_x = (max(xs) - min(xs)) * margin
        pad_y = (max(ys) - min(ys)) * margin
        return min(xs) - pad_x <= local.x <= max(xs) + pad_x and min(ys) - pad_y <= local.y <= max(ys) + pad_y
    except (ValueError,) + FBP_DATA_ERRORS:
        return True


class _FBPLatticeClickModal:
    """Shared behaviour of the click-to-place Lattice tools (pins, bones).

    Only one of them runs at a time: pressing its button again ends it, and
    starting another one ends the previous one. A failed click is reported and
    never leaves the tool stuck, so Enter, Esc and Right Click always finish.
    """

    _fbp_active_token = None
    _fbp_active_key = None

    @classmethod
    def fbp_is_running(cls, rig_name=""):
        key = _FBPLatticeClickModal._fbp_active_key
        return bool(
            _FBPLatticeClickModal._fbp_active_token is not None and key is not None
            and key[0] == cls.__name__ and (not rig_name or key[1] == rig_name)
        )

    def _fbp_claim(self):
        """Start this tool; return False when the call only ended a running one."""
        if type(self).fbp_is_running(str(self.rig_name or "")):
            _FBPLatticeClickModal._fbp_active_token = None
            _FBPLatticeClickModal._fbp_active_key = None
            _fbp_tag_view3d_redraw()
            return False
        token = object()
        _FBPLatticeClickModal._fbp_active_token = token
        _FBPLatticeClickModal._fbp_active_key = (type(self).__name__, str(self.rig_name or ""))
        self._fbp_token = token
        return True

    def _fbp_superseded(self):
        return getattr(self, "_fbp_token", None) is not _FBPLatticeClickModal._fbp_active_token

    def _fbp_release(self):
        if not self._fbp_superseded():
            _FBPLatticeClickModal._fbp_active_token = None
            _FBPLatticeClickModal._fbp_active_key = None
        self._fbp_token = None

    def cancel(self, context):
        # Blender drops modal handlers on file load or window close.
        self._fbp_release()
        try:
            context.workspace.status_text_set(None)
        except FBP_DATA_ERRORS:
            pass
        restore_modal_cursor(context)


def _fbp_tag_view3d_redraw():
    try:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
    except FBP_DATA_ERRORS:
        pass


class FBP_OT_AddLatticePins(_FBPLatticeClickModal, Operator):
    bl_idname = "fbp.add_lattice_pins"
    bl_label = "Add Puppet Pins"
    bl_description = "Click on the layer in the 3D View to place puppet pins; Ctrl+Click removes the nearest pin. Enter, Esc, Right Click or this button again finishes in Pose Mode. Move (G) or rotate (R) a pin to bend the drawing around it, and keyframe it like any bone"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    _NAVIGATION = {
        'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM',
        'NDOF_MOTION', 'MOUSEROTATE', 'MOUSESMARTZOOM',
        'NUMPAD_0', 'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4', 'NUMPAD_5',
        'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_PERIOD', 'NUMPAD_PLUS', 'NUMPAD_MINUS',
        'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER', 'TIMER_REPORT', 'TIMERREGION',
    }

    def _status(self, context):
        from .lattice_pins import rig_pins
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        count = len(rig_pins(rig)) if rig is not None else 0
        try:
            context.workspace.status_text_set(
                f"Puppet Pins ({count}): Click on the layer to add a pin  ·  Ctrl+Click removes the nearest pin  ·  Enter / Esc / Right Click: done"
            )
        except FBP_DATA_ERRORS:
            pass

    @_restores_cage_on_cancel
    def invoke(self, context, event):
        del event
        from .lattice_pins import needs_denser_cage, puppet_grid_points, rig_pins
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if not _fbp_lattice_exit_edit(context, _fbp_lattice_object(rig) if rig is not None else None):
            return {'CANCELLED'}
        if type(self).fbp_is_running(str(self.rig_name or "")):
            self._fbp_claim()
            return {'CANCELLED'}
        rig, helper, plane = _fbp_lattice_pins_target(self)
        if helper is None:
            return {'CANCELLED'}
        screen = getattr(getattr(context, "window", None), "screen", None)
        if screen is None or not any(area.type == 'VIEW_3D' for area in screen.areas):
            self.report({'ERROR'}, "Open a 3D View to place pins")
            return {'CANCELLED'}
        # Bones left in Edit Mode would keep new pins from getting pose bones.
        from .lattice_bones import bones_object, leave_edit_mode
        if not leave_edit_mode(bones_object(rig)):
            self.report({'ERROR'}, "Press Done on the bones before adding pins")
            return {'CANCELLED'}
        if not rig_pins(rig) and needs_denser_cage(helper):
            # Pins bend the drawing through the cage: give them enough points.
            points_u, points_v = puppet_grid_points(plane)
            loops_u, loops_v = points_u - 2, points_v - 2
            fbp_set_rna_property_silent(rig, "fbp_lattice_grid_preset", "CUSTOM")
            fbp_set_rna_property_silent(rig, "fbp_lattice_link_loops", loops_u == loops_v)
            fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_u", loops_u)
            fbp_set_rna_property_silent(rig, "fbp_lattice_custom_loops_v", loops_v)
            _fbp_apply_lattice_grid_settings(rig)
            if not _fbp_apply_lattice_effect(rig, select=False):
                return {'CANCELLED'}
            self.report({'INFO'}, f"Cage refined to {points_u} × {points_v} points for puppet pins")
        fbp_set_rna_property_silent(rig, "fbp_lattice_show_cage", False)
        self._fbp_claim()
        self._status(context)
        try:
            context.window.cursor_modal_set('CROSSHAIR')
        except FBP_DATA_ERRORS:
            pass
        context.window_manager.modal_handler_add(self)
        _fbp_tag_view3d_redraw()
        return {'RUNNING_MODAL'}

    def _finish(self, context):
        self._fbp_release()
        try:
            context.workspace.status_text_set(None)
        except FBP_DATA_ERRORS:
            pass
        restore_modal_cursor(context)
        _fbp_tag_view3d_redraw()
        return {'FINISHED'}

    def _add(self, context, region, region_3d, coord):
        from bpy_extras import view3d_utils
        from .lattice_bones import armature_world
        from .lattice_pins import add_pin, blended_location, deformed_hit, ray_plane_point, rig_pins, select_pins
        rig, helper, plane = _fbp_lattice_pins_target(self)
        if helper is None:
            return False
        origin = view3d_utils.region_2d_to_origin_3d(region, region_3d, coord)
        direction = view3d_utils.region_2d_to_vector_3d(region, region_3d, coord)
        hit = deformed_hit(plane, context.evaluated_depsgraph_get(), origin, direction)
        rest = hit[1] if hit is not None else None
        if rest is None:
            rest = ray_plane_point(plane, origin, direction)
        if rest is None or not _fbp_point_on_layer(plane, rest):
            self.report({'WARNING'}, "Click on the layer to place a pin")
            return False
        # A click on an existing pin picks it instead of stacking a second pin on it.
        nearest = self._nearest_pin(context, rig, region, region_3d, coord, 12.0)
        if nearest is not None:
            select_pins(context, rig, [nearest])
            return False
        existing = rig_pins(rig)
        current = blended_location(rig, helper, existing, rest)
        kind = str(getattr(rig, "fbp_lattice_pin_kind", "PIN") or "PIN")
        pin = add_pin(rig, helper, plane, rest, kind=kind)
        # On a bent layer the new pin starts where the drawing is now.
        local = armature_world(rig, pin.id_data).inverted_safe() @ current - pin.bone.head_local
        if kind != "BEND":
            pin.location = (local.x, local.y, 0.0)
        select_pins(context, rig, [pin])
        _fbp_invalidate_live_lattice_cache()
        return True

    @staticmethod
    def _nearest_pin(context, rig, region, region_3d, coord, pixels):
        """The puppet pin drawn within ``pixels`` (UI scaled) of a click, or None."""
        from bpy_extras import view3d_utils
        from .lattice_pins import pin_world, puppet_pins
        best = None
        limit = pixels * float(getattr(context.preferences.system, "ui_scale", 1.0) or 1.0)
        for pin in puppet_pins(rig):
            # A pin added by the previous click may not be evaluated yet.
            world = pin_world(rig, pin).translation
            point = view3d_utils.location_3d_to_region_2d(region, region_3d, world)
            if point is None:
                continue
            distance = (point - Vector(coord)).length
            if distance <= limit and (best is None or distance < best[0]):
                best = (distance, pin)
        return best[1] if best is not None else None

    def _remove_nearest(self, context, region, region_3d, coord):
        from .lattice_pins import remove_pin
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        helper = _fbp_lattice_object(rig) if rig is not None else None
        pin = self._nearest_pin(context, rig, region, region_3d, coord, 24.0)
        if pin is None:
            return False
        return remove_pin(rig, helper, pin)

    def modal(self, context, event):
        if self._fbp_superseded():
            return self._finish(context)
        if event.type in {'RET', 'NUMPAD_ENTER', 'ESC'} and event.value == 'PRESS':
            return self._finish(context)
        area, region, region_3d = _fbp_view3d_under_mouse(context, event)
        if event.type == 'RIGHTMOUSE' and event.value == 'PRESS':
            if area is not None:
                return self._finish(context)
            return {'PASS_THROUGH'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and region is not None and region_3d is not None:
            coord = (event.mouse_x - region.x, event.mouse_y - region.y)
            try:
                if event.ctrl:
                    self._remove_nearest(context, region, region_3d, coord)
                else:
                    self._add(context, region, region_3d, coord)
            except Exception as exc:  # noqa: BLE001 - a failed click must never leave the tool stuck
                self.report({'ERROR'}, f"Could not place the pin: {exc}")
            self._status(context)
            area.tag_redraw()
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}


class FBP_OT_RemoveLatticePin(Operator):
    bl_idname = "fbp.remove_lattice_pin"
    bl_label = "Remove Pin"
    bl_description = "Remove this puppet pin and its animation; the other pins take over its area"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    pin_name: StringProperty(name="Pin", default="", description="Pin to remove; empty removes every pin", options={'HIDDEN'})

    def execute(self, context):
        del context
        from .lattice_pins import remove_all_pins, remove_pin, rig_pins
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        helper = _fbp_lattice_object(rig) if rig is not None else None
        if rig is None:
            return {'CANCELLED'}
        if not self.pin_name:
            removed = remove_all_pins(rig, helper, kinds=("PIN", "BEND"))
        else:
            pin = next((item for item in rig_pins(rig) if item.name == self.pin_name), None)
            removed = bool(pin is not None and remove_pin(rig, helper, pin))
        _fbp_invalidate_live_lattice_cache()
        return {'FINISHED'} if removed else {'CANCELLED'}


class FBP_OT_SelectLatticePin(Operator):
    bl_idname = "fbp.select_lattice_pin"
    bl_label = "Select Pin"
    bl_description = "Select this pin in Pose Mode (Shift adds it to the selection). Then G moves it, R rotates it and I keyframes it"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    pin_name: StringProperty(name="Pin", default="", description="Pin to select; empty selects every pin", options={'HIDDEN'})
    extend: BoolProperty(name="Extend", default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.extend = bool(event.shift)
        return self.execute(context)

    def execute(self, context):
        from .lattice_pins import puppet_pins
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        pins = puppet_pins(rig)
        chosen = [pin for pin in pins if not self.pin_name or pin.name == self.pin_name]
        if not chosen:
            return {'CANCELLED'}
        from .lattice_pins import select_pins
        if self.extend:
            chosen = [pin for pin in pins if pin in chosen or bool(getattr(pin, "select", False))]
        if not select_pins(context, rig, chosen):
            self.report({'ERROR'}, "Could not select the pin")
            return {'CANCELLED'}
        fbp_focus_lattice_ui(context, rig)
        return {'FINISHED'}


def _fbp_select_only(context, obj, mode=None):
    """Make obj the only selected, active object, optionally entering a mode."""
    try:
        current = context.view_layer.objects.active
        for item in (current, obj):
            if item is not None and str(getattr(item, "mode", "OBJECT")) != "OBJECT":
                with context.temp_override(active_object=item, object=item, selected_objects=[item], selected_editable_objects=[item]):
                    bpy.ops.object.mode_set(mode="OBJECT")
        for item in tuple(context.view_layer.objects.selected):
            item.select_set(False)
        obj.hide_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        if mode and mode != "OBJECT":
            with context.temp_override(active_object=obj, object=obj, selected_objects=[obj], selected_editable_objects=[obj]):
                bpy.ops.object.mode_set(mode=mode)
        return str(getattr(obj, "mode", "OBJECT")) == str(mode or "OBJECT")
    except FBP_DATA_ERRORS:
        return False


class FBP_OT_AddLatticeBones(_FBPLatticeClickModal, Operator):
    bl_idname = "fbp.add_lattice_bones"
    bl_label = "Add Bones"
    bl_description = "Click joints on the layer to draw a chain of bones: shoulder, elbow, hand. Right Click ends the chain (start the next one on a joint to branch from it), Ctrl+Click removes the last bone, Enter finishes in Pose Mode. Chains get an IK handle at their end"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    def _status(self, context):
        text = (
            "Bones: Click the next joint  ·  Right Click ends this chain  ·  Ctrl+Click removes the last bone  ·  Enter: done"
            if self._joint is not None
            else "Bones: Click the first joint (on a joint to branch from it)  ·  Enter / Esc / Right Click: done"
        )
        try:
            context.workspace.status_text_set(text)
        except FBP_DATA_ERRORS:
            pass

    @_restores_cage_on_cancel
    def invoke(self, context, event):
        del event
        from .lattice_bones import bones_object, ensure_armature
        from .lattice_pins import needs_denser_cage, puppet_grid_points
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if not _fbp_lattice_exit_edit(context, _fbp_lattice_object(rig) if rig is not None else None):
            return {'CANCELLED'}
        if type(self).fbp_is_running(str(self.rig_name or "")):
            self._fbp_claim()
            return {'CANCELLED'}
        rig, helper, plane = _fbp_lattice_pins_target(self)
        if helper is None:
            return {'CANCELLED'}
        screen = getattr(getattr(context, "window", None), "screen", None)
        if screen is None or not any(area.type == 'VIEW_3D' for area in screen.areas):
            self.report({'ERROR'}, "Open a 3D View to draw bones")
            return {'CANCELLED'}
        if bones_object(rig) is None and needs_denser_cage(helper):
            if not _fbp_refine_lattice_cage(self, rig, plane, *puppet_grid_points(plane)):
                return {'CANCELLED'}
            helper = _fbp_lattice_object(rig)
        armature = ensure_armature(rig, helper, plane)
        # The bones are the handles now; the dense cage would only add clutter.
        fbp_set_rna_property_silent(rig, "fbp_lattice_show_cage", False)
        if not _fbp_select_only(context, armature, "EDIT"):
            self.report({'ERROR'}, "Could not edit the bones")
            return {'CANCELLED'}
        self._armature_name = armature.name
        self._joint = None
        self._parent = ""
        self._chain = []
        self._chains = []
        self._fbp_claim()
        self._status(context)
        try:
            context.window.cursor_modal_set('CROSSHAIR')
        except FBP_DATA_ERRORS:
            pass
        context.window_manager.modal_handler_add(self)
        _fbp_tag_view3d_redraw()
        return {'RUNNING_MODAL'}

    def _armature(self):
        return bpy.data.objects.get(self._armature_name)

    def _end_chain(self):
        if self._chain:
            self._chains.append(list(self._chain))
        self._chain = []
        self._joint = None
        self._parent = ""

    def _click(self, context, region, region_3d, coord, ctrl):
        from bpy_extras import view3d_utils
        from .lattice_bones import add_bone, armature_world, local_point, nearest_joint, remove_bone
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        armature = self._armature()
        plane = _fbp_plane(rig) if rig is not None else None
        if rig is None or armature is None or plane is None:
            return
        if str(armature.mode) != 'EDIT':
            _fbp_select_only(context, armature, "EDIT")
        if ctrl:
            if self._chain:
                name = self._chain.pop()
                bone = armature.data.edit_bones.get(name)
                self._joint = bone.head.copy() if bone is not None else None
                self._parent = bone.parent.name if bone is not None and bone.parent else ""
                remove_bone(armature, name)
            else:
                self._joint = None
                self._parent = ""
            return
        rest = _fbp_click_rest_point(context, plane, region, region_3d, coord)
        if rest is None:
            return
        world = armature_world(rig, armature)
        if self._joint is None:
            limit = 16.0 * float(getattr(context.preferences.system, "ui_scale", 1.0) or 1.0)
            joint, parent = nearest_joint(
                armature, world,
                lambda point: view3d_utils.location_3d_to_region_2d(region, region_3d, point),
                coord, limit,
            )
            if joint is None:
                joint, parent = local_point(rig, armature, rest), ""
            self._joint = joint
            self._parent = parent
            try:
                context.scene.cursor.location = world @ joint
            except FBP_DATA_ERRORS:
                pass
            return
        local = local_point(rig, armature, rest)
        if (local - self._joint).length < 1.0e-4:
            return
        name = add_bone(armature, self._joint, local, self._parent)
        self._chain.append(name)
        self._joint = local
        self._parent = name

    def _fbp_safe_finish(self, context):
        try:
            return self._finish(context)
        except Exception as exc:  # noqa: BLE001 - the tool must end even if the bones could not be finished
            self._fbp_release()
            restore_modal_cursor(context)
            try:
                context.workspace.status_text_set(None)
            except FBP_DATA_ERRORS:
                pass
            self.report({'ERROR'}, f"Could not finish the bones: {exc}")
            return {'CANCELLED'}

    def _finish(self, context):
        from .lattice_bones import add_ik_target, bind, bones_object, deform_bones, handle_size, remove_bones, setup_pose_constraints
        self._fbp_release()
        _fbp_tag_view3d_redraw()
        self._end_chain()
        try:
            context.workspace.status_text_set(None)
        except FBP_DATA_ERRORS:
            pass
        restore_modal_cursor(context)
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        armature = self._armature()
        helper = _fbp_lattice_object(rig) if rig is not None else None
        plane = _fbp_plane(rig) if rig is not None else None
        if armature is None or helper is None or plane is None:
            return {'CANCELLED'}
        chains = []
        use_ik = bool(getattr(rig, "fbp_lattice_bones_ik", True))
        if str(armature.mode) != 'EDIT':
            _fbp_select_only(context, armature, "EDIT")
        for chain in self._chains:
            target = add_ik_target(armature, chain) if use_ik and len(chain) >= 2 else ""
            chains.append((chain, target))
        _fbp_select_only(context, armature, "OBJECT")
        if not deform_bones(armature):
            remove_bones(rig, helper)
            if bones_object(rig) is None:
                _fbp_select_only(context, rig)
            return {'CANCELLED'}
        _fbp_select_only(context, armature, "POSE")
        setup_pose_constraints(armature, chains, size=handle_size(plane, "IK", rig))
        bind(rig, helper, plane, force=True)
        _fbp_invalidate_live_lattice_cache()
        self.report({'INFO'}, "Bones ready: R rotates a bone, G moves an IK handle, I keys the pose")
        for area in getattr(getattr(context, "screen", None), "areas", ()) or ():
            area.tag_redraw()
        return {'FINISHED'}

    def modal(self, context, event):
        if self._fbp_superseded():
            return self._fbp_safe_finish(context)
        if event.type in {'RET', 'NUMPAD_ENTER', 'ESC'} and event.value == 'PRESS':
            return self._fbp_safe_finish(context)
        area, region, region_3d = _fbp_view3d_under_mouse(context, event)
        if event.type == 'RIGHTMOUSE' and event.value == 'PRESS':
            if area is None or region is None:
                return {'PASS_THROUGH'}
            if self._joint is None:
                return self._fbp_safe_finish(context)
            self._end_chain()
            self._status(context)
            area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and region is not None and region_3d is not None:
            coord = (event.mouse_x - region.x, event.mouse_y - region.y)
            try:
                self._click(context, region, region_3d, coord, bool(event.ctrl))
            except Exception as exc:  # noqa: BLE001 - a failed click must never leave the tool stuck
                self.report({'ERROR'}, f"Could not add the bone: {exc}")
            self._status(context)
            area.tag_redraw()
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}


_FBP_LATTICE_BONE_ACTIONS = (
    ('POSE', "Pose", "Select the bones in Pose Mode: R rotates a bone, G moves an IK handle"),
    ('EDIT', "Edit Bones", "Move joints in Edit Mode; the weights follow when you press Done"),
    ('DONE', "Done", "Leave the bones and rebuild their weights on the layer"),
    ('REST', "Rest Pose", "Clear the pose of every bone at the current frame"),
    ('KEY', "Key Pose", "Keyframe every bone at the current frame"),
    ('REMOVE', "Remove Bones", "Remove the bones, their weights and their animation"),
)


class FBP_OT_LatticeBonesAction(Operator):
    bl_idname = "fbp.lattice_bones_action"
    bl_label = "Lattice Bones"
    bl_description = "Pose, edit, key or remove the bones of this layer"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    action: EnumProperty(name="Action", items=_FBP_LATTICE_BONE_ACTIONS, default='POSE', options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        del context
        for identifier, _label, text in _FBP_LATTICE_BONE_ACTIONS:
            if identifier == properties.action:
                return text
        return cls.bl_description

    def execute(self, context):
        from .lattice_bones import bind, bones_object, deform_bones, key_pose, remove_bones, reset_pose
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        helper = _fbp_lattice_object(rig) if rig is not None else None
        plane = _fbp_plane(rig) if rig is not None else None
        armature = bones_object(rig)
        if armature is None or helper is None or plane is None or not deform_bones(armature):
            self.report({'WARNING'}, "This layer has no bones")
            return {'CANCELLED'}
        if self.action == 'POSE':
            if not _fbp_select_only(context, armature, "POSE"):
                return {'CANCELLED'}
            try:
                from .effect_controls import ensure_posed_layer_controls
                ensure_posed_layer_controls(context, rig)
            except (ImportError,) + FBP_DATA_ERRORS:
                pass
        elif self.action == 'EDIT':
            if not _fbp_select_only(context, armature, "EDIT"):
                return {'CANCELLED'}
        elif self.action == 'DONE':
            _fbp_select_only(context, armature, "OBJECT")
            bind(rig, helper, plane, force=False)
            _fbp_select_only(context, armature, "POSE")
        elif self.action == 'REST':
            reset_pose(armature)
        elif self.action == 'KEY':
            count = key_pose(armature, frame=context.scene.frame_current)
            self.report({'INFO'}, f"Keyed {len(deform_bones(armature))} bones" if count else "Nothing to key")
        else:
            if str(armature.mode) == 'EDIT':
                _fbp_select_only(context, armature, "OBJECT")
            remove_bones(rig, helper)
            if bones_object(rig) is None:
                _fbp_select_only(context, rig)
        fbp_focus_lattice_ui(context, rig)
        _fbp_invalidate_live_lattice_cache()
        return {'FINISHED'}


_FBP_LATTICE_CORNER_ACTIONS = (
    ('SETUP', "Set Up Corner Pin", "Put four handles on the corners. Move them to place the layer in perspective"),
    ('RESET', "Reset Corners", "Return the handles to the layer's corners"),
    ('KEY', "Key Corners", "Keyframe the four handles at the current frame"),
    ('SELECT', "Select Corners", "Select the four handles"),
    ('REMOVE', "Remove Corner Pin", "Remove the handles and return to a flat Freeform cage"),
)


class FBP_OT_LatticeCornerPin(Operator):
    bl_idname = "fbp.lattice_corner_pin"
    bl_label = "Corner Pin"
    bl_description = "Set up, reset, key or remove the Corner Pin of this layer"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    action: EnumProperty(name="Action", items=_FBP_LATTICE_CORNER_ACTIONS, default='SETUP', options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        del context
        for identifier, _label, text in _FBP_LATTICE_CORNER_ACTIONS:
            if identifier == properties.action:
                return text
        return cls.bl_description

    @_restores_cage_on_cancel
    def execute(self, context):
        from .lattice_corner_pin import MIN_POINTS, corner_handles, ensure_handles, remove_handles, reset_handles
        from .lattice_pins import select_pins
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None or not _fbp_lattice_exit_edit(context, _fbp_lattice_object(rig)):
            return {'CANCELLED'}
        if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
            self.report({'ERROR'}, _fbp_last_lattice_error(rig) or "Could not create the Lattice cage")
            return {'CANCELLED'}
        helper = _fbp_lattice_object(rig)
        plane = _fbp_plane(rig)
        if self.action == 'SETUP':
            if not _fbp_refine_lattice_cage(self, rig, plane, MIN_POINTS, MIN_POINTS):
                return {'CANCELLED'}
            helper = _fbp_lattice_object(rig)
            fbp_set_rna_property_silent(rig, "fbp_lattice_mode", "CORNER_PIN")
            helper[_FBP_LATTICE_MODE_KEY] = "CORNER_PIN"
            _fbp_update_lattice_data(rig, helper)
            ensure_handles(rig, helper, plane)
            _fbp_apply_lattice_corner_pin(rig, force=True)
            _fbp_invalidate_live_lattice_cache()
            select_pins(context, rig, list(corner_handles(rig).values()))
            self.report({'INFO'}, "Corner Pin ready: move the corner handles (G)")
        elif self.action == 'RESET':
            reset_handles(rig, helper)
            _fbp_apply_lattice_corner_pin(rig, force=True)
        elif self.action == 'KEY':
            for handle in corner_handles(rig).values():
                handle.keyframe_insert("location", frame=context.scene.frame_current)
        elif self.action == 'SELECT':
            handles = list(corner_handles(rig).values())
            if not handles or not select_pins(context, rig, handles):
                return {'CANCELLED'}
        else:
            remove_handles(rig, helper)
            fbp_set_rna_property_silent(rig, "fbp_lattice_mode", "FREEFORM")
            helper[_FBP_LATTICE_MODE_KEY] = "FREEFORM"
            _fbp_update_lattice_data(rig, helper)
            _fbp_reset_lattice_points(helper)
            _fbp_invalidate_live_lattice_cache()
        fbp_focus_lattice_ui(context, rig)
        return {'FINISHED'}


_FBP_LATTICE_HANDLE_ACTIONS = (
    ('ADD', "Add Point Handles", "Give every cage point a handle you can move and keyframe in Pose Mode, without editing the cage"),
    ('KEY', "Key Points", "Keyframe every point handle at the current frame"),
    ('REST', "Rest", "Return every point handle to its cage point"),
    ('SELECT', "Pose Points", "Enter Pose Mode on the point handles (Ctrl+T on the plane does the same)"),
    ('REMOVE', "Remove Point Handles", "Remove the point handles and their animation"),
)


class FBP_OT_LatticePointHandles(Operator):
    bl_idname = "fbp.lattice_point_handles"
    bl_label = "Point Handles"
    bl_description = "Add, key, reset or remove the point handles of the Grid cage"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    action: EnumProperty(name="Action", items=_FBP_LATTICE_HANDLE_ACTIONS, default='ADD', options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        del context
        for identifier, _label, text in _FBP_LATTICE_HANDLE_ACTIONS:
            if identifier == properties.action:
                return text
        return cls.bl_description

    @_restores_cage_on_cancel
    def execute(self, context):
        from .lattice_pins import KIND_POINT, MAX_POINT_HANDLES, add_point_handles, key_pins, remove_all_pins, reset_pins, rig_pins, select_pins
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        if rig is None or not _fbp_lattice_exit_edit(context, _fbp_lattice_object(rig)):
            return {'CANCELLED'}
        rig, helper, plane = _fbp_lattice_pins_target(self)
        if helper is None:
            return {'CANCELLED'}
        handles = rig_pins(rig, kinds=(KIND_POINT,))
        if self.action == 'ADD':
            if not add_point_handles(rig, helper, plane):
                self.report({'WARNING'}, f"Point handles need a cage of at most {MAX_POINT_HANDLES} points (for example 8 × 8)")
                return {'CANCELLED'}
            fbp_set_rna_property_silent(rig, "fbp_lattice_show_cage", True)
            select_pins(context, rig, [])
        elif not handles:
            self.report({'WARNING'}, "This layer has no point handles")
            return {'CANCELLED'}
        elif self.action == 'KEY':
            key_pins(handles, frame=context.scene.frame_current)
        elif self.action == 'REST':
            reset_pins(handles)
        elif self.action == 'SELECT':
            select_pins(context, rig, handles)
        else:
            remove_all_pins(rig, helper, kinds=(KIND_POINT,))
        fbp_focus_lattice_ui(context, rig)
        _fbp_invalidate_live_lattice_cache()
        return {'FINISHED'}


_FBP_LATTICE_PIN_ACTIONS = (
    ('KEY', "Key Pins", "Keyframe the location, rotation and scale of every pin at the current frame"),
    ('REST', "Rest Pose", "Return every pin to its rest placement so the layer is no longer bent by the pins"),
    ('SET_REST', "Set as Rest", "Keep the pins where they are and make that their rest placement: the drawing under them goes back to its undeformed shape. Use it to move a pin to a better spot"),
)


class FBP_OT_LatticePinsAction(Operator):
    bl_idname = "fbp.lattice_pins_action"
    bl_label = "Puppet Pins"
    bl_description = "Keyframe, reset or rebind the puppet pins of this layer"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})
    action: EnumProperty(
        name="Action",
        items=_FBP_LATTICE_PIN_ACTIONS,
        default='KEY',
        options={'SKIP_SAVE'},
    )

    @classmethod
    def description(cls, context, properties):
        del context
        for identifier, _label, text in _FBP_LATTICE_PIN_ACTIONS:
            if identifier == properties.action:
                return text
        return cls.bl_description

    @_restores_cage_on_cancel
    def execute(self, context):
        from .lattice_pins import key_pins, puppet_pins, reset_pins, set_rest_from_current
        rig, helper, plane = _fbp_lattice_pins_target(self)
        if helper is None:
            return {'CANCELLED'}
        pins = puppet_pins(rig)
        if not pins:
            self.report({'WARNING'}, "This layer has no puppet pins")
            return {'CANCELLED'}
        if self.action == 'KEY':
            key_pins(pins, frame=context.scene.frame_current)
            self.report({'INFO'}, f"Keyed {len(pins)} pin{'s' if len(pins) != 1 else ''}")
        elif self.action == 'REST':
            reset_pins(pins)
        else:
            set_rest_from_current(rig, helper, plane, pins)
        _fbp_invalidate_live_lattice_cache()
        return {'FINISHED'}


class FBP_OT_RefitLatticeHelper(Operator):
    bl_idname = "fbp.refit_lattice_helper"
    bl_label = "Refit Lattice"
    bl_description = "Refit the generated Lattice around the current linked plane bounds without deleting manual point edits"
    bl_options = {'REGISTER', 'UNDO'}

    rig_name: StringProperty(description='Name of the generated Frame By Plane rig that owns the layer, helper, mask or action target.', options={'HIDDEN'})

    @_restores_cage_on_cancel
    def execute(self, context):
        rig = bpy.data.objects.get(str(self.rig_name or ""))
        helper = _fbp_lattice_object(rig) if rig else None
        plane = _fbp_plane(rig) if rig else None
        if helper is None or plane is None:
            if rig is None or not _fbp_apply_lattice_effect(rig, select=False):
                return {'CANCELLED'}
            helper = _fbp_lattice_object(rig)
            plane = _fbp_plane(rig)
        if _fbp_lattice_mode(rig) == "CAMERA_FLATTEN":
            if not _fbp_apply_lattice_camera_flatten(rig, scene=context.scene, force=True):
                return {'CANCELLED'}
            return {'FINISHED'}
        try:
            helper.matrix_world = _fbp_lattice_fit_matrix(plane)
            _fbp_stabilize_lattice_helper(helper)
        except FBP_DATA_ERRORS:
            return {'CANCELLED'}
        fbp_focus_lattice_ui(context, rig)
        return {'FINISHED'}
