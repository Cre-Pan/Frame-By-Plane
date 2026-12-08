"""Registration facade for Frame By Plane operators.

The implementation is split by responsibility; this module preserves the
public import path and a deterministic registration order.
"""

import bpy

from .registration import register_classes, unregister_classes
from .shortcut_runtime import (
    addon_keymap,
    keyconfig_triplet,
    refresh_keymap_registration,
    primary_modifier_kwargs,
    remove_matching_keymap_items,
    shortcut_enabled,
    unregister_keymap_items,
)
from .operator_common import (
    _fbp_bg_clear_runtime_state,
    _fbp_bg_process_running,
    _fbp_bg_terminate_process,
    _fbp_hide_generation_overlay,
    fbp_warn,
)
from .operator_layers import (
    FBP_OT_SaveFile,
    FBP_OT_LinkCircleMaskNull,
    FBP_OT_PerfectObjectMaskShape,
    FBP_OT_RecreateObjectMaskHelper,
    FBP_OT_EditObjectMaskHelper,
    FBP_OT_ToggleClippingMask,
    FBP_OT_SelectLayerRelationSource,
    FBP_OT_RepairLayerRelation,
    FBP_OT_RepairAllLayerRelations,
    FBP_OT_SetLayerBlendMode,
    FBP_OT_ShowLayerBlendMenu,
    FBP_OT_OpenCreateRig,
    FBP_OT_SelectLinkedPlane,
    FBP_OT_SelectCollectionPlanes,
    FBP_OT_AddColorPlaneVariant,
    FBP_OT_UIListNameAction,
    FBP_OT_SelectLayerExclusive,
    FBP_OT_DuplicateOrDefault,
    FBP_OT_GroupOrPass,
    FBP_OT_UngroupOrPass,
    FBP_OT_SelectAllLayers,
    FBP_OT_ToggleLock,
    FBP_OT_ToggleSelectLayer,
    FBP_OT_ToggleSolo,
    FBP_OT_CreateLayerCollection,
    FBP_OT_MoveLayerCollection,
    FBP_OT_MoveLayerCollectionTo,
    FBP_OT_DragLayerCollection,
    FBP_OT_UngroupSelectedLayers,
    FBP_OT_DragLayerTree,
    FBP_OT_MoveLayerStack,
    FBP_OT_ReverseSelectedLayerOrder,
    FBP_OT_IsolateLayer,
    FBP_OT_FitToCamera,
    FBP_OT_MultiFitCamera,
    FBP_OT_PopupGenerateCamera,
    FBP_OT_SetCurrentFrame,
    FBP_OT_ToggleCollectionCollapse,
    FBP_OT_TogglePendingCollectionCollapse,
    FBP_OT_SetPendingCollectionsOpen,
    FBP_OT_SelectCollectionLayers,
    FBP_OT_ToggleCollectionState,
    FBP_OT_ToggleCollectionVisibility,
    FBP_OT_ToggleCollectionLock,
    FBP_OT_DeleteLayerCollection,
    FBP_OT_DeleteCollectionLayers,
)
from .operator_import import (
    FBP_OT_ImportFolderHierarchy,
    FBP_OT_AddPendingPlane,
    FBP_OT_EditPendingPlane,
    FBP_OT_DragPendingPlane,
    FBP_OT_MovePendingPlane,
    FBP_OT_RemovePendingPlane,
    FBP_OT_ClearPendingPlanes,
    FBP_OT_TogglePendingSequenceCollection,
    FBP_OT_ReversePendingSelectedOrder,
    FBP_OT_ReversePendingSequence,
    FBP_OT_ScanProjectToSetup,
    FBP_OT_AddPendingCollection,
    FBP_OT_AutoSceneBuilder,
    FBP_OT_GenerateMultiplane,
    FBP_OT_ImportSequence,
    FBP_OT_ReplaceSequence,
    FBP_OT_RenameSequenceForBlender,
    FBP_UL_GenerationRenameList,
    FBP_OT_SelectGenerationRenameRow,
    FBP_OT_GenerationReportPopup,
    FBP_OT_RemoveCorruptedGeneratedPlanes,
    FBP_OT_RenameGenerationProblemSequence,
    FBP_OT_ClearGenerationReport,
    FBP_OT_ImportSingleImage,
    FBP_OT_ImportFolderMultiplane,
    FBP_OT_ImportToonBoomExport,
    FBP_OT_LayeredImportReport,
    FBP_OT_ImportPSD,
    FBP_OT_ImportProcreate,
    FBP_FH_ProcreateDrop,
    FBP_FH_LayeredDrop,
    FBP_OT_DropMedia,
    FBP_FH_MediaDrop,
    FBP_OT_PopupSinglePlane,
    FBP_OT_PopupVideoPlane,
    FBP_OT_PopupMultiplane,
    FBP_OT_PopupColorPlane,
    FBP_OT_PopupGradientPlane,
    FBP_OT_PopupHoldoutPlane,
    FBP_OT_CreateColorPlaneFromHex,
    FBP_OT_ImportSingleImageFromClipboard,
)
from .operator_sequence import (
    FBP_OT_UpdateAnimation,
    FBP_OT_RefreshMedia,
    FBP_OT_RefreshAllMedia,
    FBP_OT_SetColorPlaneMode,
    FBP_OT_GradientController,
    FBP_OT_Transform,
    FBP_OT_ResetLayerTransform,
    FBP_OT_PopupTransform,
    FBP_OT_UpdateEmission,
    FBP_OT_UpdateOpacity,
    FBP_OT_UpdateTrack,
    FBP_OT_SelectImageExclusive,
    FBP_OT_DragSequenceFrame,
    FBP_OT_InsertImagesAfterSelected,
    FBP_OT_ConvertColorPlaneToAnimation,
    FBP_OT_InsertLinkedImageAfterSelected,
    FBP_OT_InsertTransparentFrame,
    FBP_OT_LinkImageFrame,
    FBP_OT_SelectAll,
    FBP_OT_ListAction,
    FBP_OT_ReverseSequence,
    FBP_OT_OptimizeSequenceFrames,
    FBP_OT_PopupSequenceSettings,
    FBP_OT_DuplicateSelectedLayers,
    FBP_OT_MergeSelectedToActiveSequence,
    FBP_OT_SplitSelectedImagesToNewPlane,
    FBP_OT_SplitSequenceToPlanes,
    FBP_OT_DeleteSequence,
    FBP_OT_DeleteOrDefault,
)
from .operator_render import (
    FBP_OT_RepairRenderState,
    FBP_OT_SyncRenderOutput,
    FBP_OT_OpenRenderOutputFolder,
    FBP_OT_NextRenderTestFolder,
    FBP_OT_BackgroundRenderFrames,
    FBP_OT_StopBackgroundRender,
    FBP_OT_BackgroundRenderStatus,
)
from .alpha_pick import FBP_OT_SelectPlaneLabel, FBP_OT_SelectThroughAlpha
from .rig_gesture_select import FBP_GESTURE_BINDINGS, FBP_OT_GestureSelect
from .operator_procedural import (
    FBP_OT_CreateColorPlane,
    FBP_OT_ResetCrop,
    FBP_OT_CropAlpha,
    FBP_OT_ResetExtend,
    FBP_OT_FocusCropExtend,
    FBP_OT_PopupCrop,
    FBP_OT_PopupExtend,
    FBP_OT_SetSelectedHoldout,
    FBP_OT_HoldoutAllExceptSelected,
    FBP_OT_RestoreHoldoutMaterials,
    FBP_OT_ToggleCollectionHoldout,
    FBP_OT_ToggleLayerHoldout,
)
from .operator_project import (
    FBP_OT_RemovePendingTreeSelection,
    FBP_OT_RemovePendingPlaneAtIndex,
    FBP_OT_ProjectHealthCheck,
    FBP_OT_OpenLastDiagnosticReport,
    FBP_OT_CopyLastDiagnosticReport,
    FBP_OT_CopyPreviewDiagnostics,
    FBP_OT_OpenDiagnosticReport,
    FBP_OT_CopyDiagnosticMessages,
    FBP_OT_ExportProjectDoctorReport,
    FBP_OT_RelinkFromProjectRoot,
    FBP_OT_SelectMissingLayers,
    FBP_OT_SyncCollectionColors,
    FBP_OT_ApplyPreferencesToScene,
)
from .persistence import FBP_OT_RunPersistenceAudit
from .scene_rebuild import FBP_OT_RebuildScene


_addon_keymaps = []


def _register_keymaps():
    """Register optional Object Mode shortcuts without duplicating stale entries."""
    _unregister_keymaps()
    keymap = addon_keymap(
        'Object Mode',
        fallback_space_type='VIEW_3D',
        fallback_region_type='WINDOW',
    )
    if keymap is None:
        return

    owned_ids = {
        'fbp.duplicate_or_default',
        'fbp.delete_or_default',
        'fbp.create_layer_collection',
        'fbp.ungroup_selected_layers',
        'fbp.group_or_pass',
        'fbp.ungroup_or_pass',
        'fbp.select_through_alpha',
        'fbp.select_plane_label',
        'fbp.gesture_select',
        'fbp.enter_plane_group',
        'fbp.exit_plane_group',
    }
    remove_matching_keymap_items(
        keymap,
        lambda item: str(getattr(item, 'idname', '') or '') in owned_ids,
    )

    if shortcut_enabled('shortcut_duplicate_layer'):
        item = keymap.keymap_items.new(
            'fbp.duplicate_or_default',
            type='D',
            value='PRESS',
            shift=True,
        )
        _addon_keymaps.append((keymap, item))

    if shortcut_enabled('shortcut_delete_layer'):
        # X asks for confirmation and Delete does not, as in Blender. Both
        # pass through to Blender's delete when no FBP layer is selected.
        for key, confirm in (('X', True), ('DEL', False)):
            item = keymap.keymap_items.new(
                'fbp.delete_or_default',
                type=key,
                value='PRESS',
            )
            item.properties.confirm = confirm
            _addon_keymaps.append((keymap, item))

    if shortcut_enabled('shortcut_group_layers'):
        group_item = keymap.keymap_items.new(
            'fbp.group_or_pass',
            type='G',
            value='PRESS',
            **primary_modifier_kwargs(),
        )
        _addon_keymaps.append((keymap, group_item))

        ungroup_item = keymap.keymap_items.new(
            'fbp.ungroup_or_pass',
            type='G',
            value='PRESS',
            **primary_modifier_kwargs(shift=True),
        )
        _addon_keymaps.append((keymap, ungroup_item))


    # A click on a layer's name in a Top or Side view selects that layer;
    # anywhere else the click goes on to the bindings below and to Blender.
    mouse, value = _select_mouse_event()
    for toggle in (False, True):
        label_item = keymap.keymap_items.new(
            'fbp.select_plane_label', type=mouse, value=value, shift=toggle,
        )
        label_item.properties.toggle = toggle
        _addon_keymaps.append((keymap, label_item))

    if shortcut_enabled('shortcut_click_through_alpha'):
        select_mouse = 'LEFT'
        try:
            keyconfig = bpy.context.window_manager.keyconfigs.active
            select_mouse = str(getattr(getattr(keyconfig, 'preferences', None), 'select_mouse', 'LEFT') or 'LEFT')
        except (AttributeError, ReferenceError, RuntimeError):
            select_mouse = 'LEFT'
        mouse = 'RIGHTMOUSE' if select_mouse == 'RIGHT' else 'LEFTMOUSE'
        value = 'PRESS' if mouse == 'RIGHTMOUSE' else 'CLICK'
        for toggle in (False, True):
            pick_item = keymap.keymap_items.new(
                'fbp.select_through_alpha', type=mouse, value=value, shift=toggle,
            )
            pick_item.properties.toggle = toggle
            _addon_keymaps.append((keymap, pick_item))
        # Plane groups: a double click enters a group, Esc leaves it (Esc
        # passes through when no group is entered).
        enter_item = keymap.keymap_items.new(
            'fbp.enter_plane_group', type=mouse, value='DOUBLE_CLICK',
        )
        _addon_keymaps.append((keymap, enter_item))
        exit_item = keymap.keymap_items.new('fbp.exit_plane_group', type='ESC', value='PRESS')
        _addon_keymaps.append((keymap, exit_item))
        _register_gesture_keymaps()


def _select_mouse_event():
    """``(type, value)`` of a click select with the active keymap's select mouse."""
    select_mouse = 'LEFT'
    try:
        keyconfig = bpy.context.window_manager.keyconfigs.active
        select_mouse = str(getattr(getattr(keyconfig, 'preferences', None), 'select_mouse', 'LEFT') or 'LEFT')
    except (AttributeError, ReferenceError, RuntimeError):
        select_mouse = 'LEFT'
    mouse = 'RIGHTMOUSE' if select_mouse == 'RIGHT' else 'LEFTMOUSE'
    return mouse, ('PRESS' if mouse == 'RIGHTMOUSE' else 'CLICK')


def _register_gesture_keymaps():
    """Box/lasso bindings that also select layers without a visible rig.

    They mirror Blender's own bindings; with no rig-less layer in view the
    operator passes the event through, so Blender's gesture runs as before.
    """
    _window_manager, addon_config, default_config = keyconfig_triplet()
    if addon_config is None:
        return
    keymaps = {}
    for name, gesture, event_type, value, shift, ctrl, mode in FBP_GESTURE_BINDINGS:
        keymap = keymaps.get(name)
        if keymap is None:
            if name == 'Object Mode':
                keymap = addon_keymap(name, fallback_space_type='VIEW_3D', fallback_region_type='WINDOW')
            else:
                reference = default_config.keymaps.get(name) if default_config else None
                if reference is None:
                    continue
                try:
                    keymap = addon_config.keymaps.new(
                        name=name, space_type=reference.space_type,
                        region_type=reference.region_type, tool=bool(getattr(reference, 'is_tool', True)),
                    )
                except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
                    keymap = None
            if keymap is None:
                continue
            remove_matching_keymap_items(
                keymap, lambda item: str(getattr(item, 'idname', '') or '') == 'fbp.gesture_select',
            )
            keymaps[name] = keymap
        item = keymap.keymap_items.new(
            'fbp.gesture_select', type=event_type, value=value, shift=shift, ctrl=ctrl,
        )
        item.properties.gesture = gesture
        item.properties.mode = mode
        _addon_keymaps.append((keymap, item))


def _unregister_keymaps():
    unregister_keymap_items(_addon_keymaps)


def refresh_keymaps():
    """Public hook used by Add-on Preferences after a shortcut toggle changes."""
    return refresh_keymap_registration(_register_keymaps)


classes = (
    FBP_OT_LinkCircleMaskNull,
    FBP_OT_PerfectObjectMaskShape,
    FBP_OT_RecreateObjectMaskHelper,
    FBP_OT_EditObjectMaskHelper,
    FBP_OT_ToggleClippingMask,
    FBP_OT_SelectLayerRelationSource,
    FBP_OT_RepairLayerRelation,
    FBP_OT_RepairAllLayerRelations,
    FBP_OT_SetLayerBlendMode,
    FBP_OT_ShowLayerBlendMenu,
    FBP_OT_SaveFile,
    FBP_OT_OpenCreateRig,
    FBP_OT_SelectLinkedPlane,
    FBP_OT_SelectCollectionPlanes,
    FBP_OT_AddColorPlaneVariant,
    FBP_OT_UIListNameAction,
    FBP_OT_SelectLayerExclusive,
    FBP_OT_DuplicateOrDefault,
    FBP_OT_GroupOrPass,
    FBP_OT_UngroupOrPass,
    FBP_OT_SelectAllLayers,
    FBP_OT_ToggleLock,
    FBP_OT_ToggleSelectLayer,
    FBP_OT_ToggleSolo,
    FBP_OT_CreateLayerCollection,
    FBP_OT_MoveLayerCollection,
    FBP_OT_MoveLayerCollectionTo,
    FBP_OT_DragLayerCollection,
    FBP_OT_UngroupSelectedLayers,
    FBP_OT_DragLayerTree,
    FBP_OT_MoveLayerStack,
    FBP_OT_ReverseSelectedLayerOrder,
    FBP_OT_IsolateLayer,
    FBP_OT_FitToCamera,
    FBP_OT_MultiFitCamera,
    FBP_OT_PopupGenerateCamera,
    FBP_OT_SetCurrentFrame,
    FBP_OT_ImportFolderHierarchy,
    FBP_OT_AddPendingPlane,
    FBP_OT_EditPendingPlane,
    FBP_OT_DragPendingPlane,
    FBP_OT_MovePendingPlane,
    FBP_OT_RemovePendingPlane,
    FBP_OT_ClearPendingPlanes,
    FBP_OT_TogglePendingSequenceCollection,
    FBP_OT_ReversePendingSelectedOrder,
    FBP_OT_ReversePendingSequence,
    FBP_OT_ScanProjectToSetup,
    FBP_OT_AddPendingCollection,
    FBP_OT_AutoSceneBuilder,
    FBP_OT_GenerateMultiplane,
    FBP_OT_ImportSequence,
    FBP_OT_ReplaceSequence,
    FBP_OT_RenameSequenceForBlender,
    FBP_UL_GenerationRenameList,
    FBP_OT_SelectGenerationRenameRow,
    FBP_OT_GenerationReportPopup,
    FBP_OT_RemoveCorruptedGeneratedPlanes,
    FBP_OT_RenameGenerationProblemSequence,
    FBP_OT_ClearGenerationReport,
    FBP_OT_UpdateAnimation,
    FBP_OT_RefreshMedia,
    FBP_OT_RefreshAllMedia,
    FBP_OT_SetColorPlaneMode,
    FBP_OT_GradientController,
    FBP_OT_Transform,
    FBP_OT_ResetLayerTransform,
    FBP_OT_PopupTransform,
    FBP_OT_UpdateEmission,
    FBP_OT_UpdateOpacity,
    FBP_OT_UpdateTrack,
    FBP_OT_SelectImageExclusive,
    FBP_OT_DragSequenceFrame,
    FBP_OT_InsertImagesAfterSelected,
    FBP_OT_ConvertColorPlaneToAnimation,
    FBP_OT_InsertLinkedImageAfterSelected,
    FBP_OT_InsertTransparentFrame,
    FBP_OT_LinkImageFrame,
    FBP_OT_SelectAll,
    FBP_OT_ListAction,
    FBP_OT_ReverseSequence,
    FBP_OT_OptimizeSequenceFrames,
    FBP_OT_PopupSequenceSettings,
    FBP_OT_DuplicateSelectedLayers,
    FBP_OT_MergeSelectedToActiveSequence,
    FBP_OT_SplitSelectedImagesToNewPlane,
    FBP_OT_SplitSequenceToPlanes,
    FBP_OT_DeleteSequence,
    FBP_OT_DeleteOrDefault,
    FBP_OT_ToggleCollectionCollapse,
    FBP_OT_TogglePendingCollectionCollapse,
    FBP_OT_SetPendingCollectionsOpen,
    FBP_OT_SelectCollectionLayers,
    FBP_OT_ToggleCollectionState,
    FBP_OT_ToggleCollectionVisibility,
    FBP_OT_ToggleCollectionLock,
    FBP_OT_DeleteLayerCollection,
    FBP_OT_DeleteCollectionLayers,
    FBP_OT_RepairRenderState,
    FBP_OT_SyncRenderOutput,
    FBP_OT_OpenRenderOutputFolder,
    FBP_OT_NextRenderTestFolder,
    FBP_OT_BackgroundRenderFrames,
    FBP_OT_StopBackgroundRender,
    FBP_OT_BackgroundRenderStatus,
    FBP_OT_CreateColorPlane,
    FBP_OT_ResetCrop,
    FBP_OT_CropAlpha,
    FBP_OT_SelectThroughAlpha,
    FBP_OT_SelectPlaneLabel,
    FBP_OT_GestureSelect,
    FBP_OT_ResetExtend,
    FBP_OT_FocusCropExtend,
    FBP_OT_PopupCrop,
    FBP_OT_PopupExtend,
    FBP_OT_SetSelectedHoldout,
    FBP_OT_HoldoutAllExceptSelected,
    FBP_OT_RestoreHoldoutMaterials,
    FBP_OT_ToggleCollectionHoldout,
    FBP_OT_ToggleLayerHoldout,
    FBP_OT_RemovePendingTreeSelection,
    FBP_OT_RemovePendingPlaneAtIndex,
    FBP_OT_ProjectHealthCheck,
    FBP_OT_RebuildScene,
    FBP_OT_RunPersistenceAudit,
    FBP_OT_OpenLastDiagnosticReport,
    FBP_OT_CopyLastDiagnosticReport,
    FBP_OT_CopyPreviewDiagnostics,
    FBP_OT_OpenDiagnosticReport,
    FBP_OT_CopyDiagnosticMessages,
    FBP_OT_ExportProjectDoctorReport,
    FBP_OT_RelinkFromProjectRoot,
    FBP_OT_SelectMissingLayers,
    FBP_OT_SyncCollectionColors,
    FBP_OT_ApplyPreferencesToScene,
    FBP_OT_ImportSingleImage,
    FBP_OT_ImportFolderMultiplane,
    FBP_OT_ImportToonBoomExport,
    FBP_OT_LayeredImportReport,
    FBP_OT_ImportPSD,
    FBP_OT_ImportProcreate,
    FBP_FH_ProcreateDrop,
    FBP_FH_LayeredDrop,
    FBP_OT_DropMedia,
    FBP_FH_MediaDrop,
    FBP_OT_PopupSinglePlane,
    FBP_OT_PopupVideoPlane,
    FBP_OT_PopupMultiplane,
    FBP_OT_PopupColorPlane,
    FBP_OT_PopupGradientPlane,
    FBP_OT_PopupHoldoutPlane,
    FBP_OT_CreateColorPlaneFromHex,
    FBP_OT_ImportSingleImageFromClipboard,
)



_registered_operator_classes = globals().get("_registered_operator_classes", [])
if not isinstance(_registered_operator_classes, list):
    _registered_operator_classes = []


def register():
    _registered_operator_classes.clear()
    is_background = bool(getattr(bpy.app, "background", False))
    # Background processes use a deliberately small, headless-safe surface.
    # The render child remains isolated further upstream
    # because __init__.py skips operator_project for FBP_BACKGROUND_RENDER_CHILD.
    background_classes = (
        FBP_OT_RepairRenderState,
        FBP_OT_ProjectHealthCheck,
        FBP_OT_RunPersistenceAudit,
        )
    target_classes = background_classes if is_background else classes
    _registered_operator_classes.extend(register_classes(target_classes))
    if not is_background:
        try:
            _register_keymaps()
        except Exception as exc:
            fbp_warn("Could not register Frame By Plane keymaps", exc)
        try:
            _fbp_hide_generation_overlay()
            if _fbp_bg_process_running():
                _fbp_bg_terminate_process(getattr(bpy.context, 'scene', None))
            _fbp_bg_clear_runtime_state(getattr(bpy.context, 'scene', None))
        except Exception as exc:
            fbp_warn("Could not initialize background-render runtime state", exc)


def unregister():
    is_background = bool(getattr(bpy.app, "background", False))
    if not is_background:
        _unregister_keymaps()
        _fbp_hide_generation_overlay()
        try:
            if _fbp_bg_process_running():
                _fbp_bg_terminate_process(getattr(bpy.context, 'scene', None))
            _fbp_bg_clear_runtime_state(getattr(bpy.context, 'scene', None))
        except Exception as exc:
            fbp_warn("Could not clear background-render runtime state", exc)
    unregister_classes(tuple(_registered_operator_classes))
    _registered_operator_classes.clear()
