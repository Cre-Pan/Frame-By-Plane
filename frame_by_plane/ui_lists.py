"""Frame By Plane UI lists: layer stack and layer tree, Grease Pencil layers, images, pending import rows and compositor layers/effects.

Moved out of ui.py unchanged. ui re-exports these
names for existing callers and reloads this module with itself.
"""

import bpy
from bpy.types import UIList

from .ui import (
    FBP_COMPOSITOR_EFFECT_ITEMS,
    FBP_DATA_ERRORS,
    FBP_DATA_IO_ERRORS,
    _fbp_draw_icon_placeholder,
    _fbp_short_ui_name,
    cached_file_exists,
    clipping_mask_icon_kwargs,
    fbp_collection_color_icon,
    fbp_color_plane_type_icon,
    fbp_draw_layer_tag_and_preview,
    fbp_draw_procedural_frame_swatch,
    fbp_draw_uilist_spacer,
    fbp_layer_backend_type,
    fbp_layer_clipping_active_hint,
    fbp_layer_depth_value_from_cache,
    fbp_layer_tag_backend_icon_value,
    fbp_make_depth_context_cache,
    fbp_procedural_kind_for_item,
    fbp_procedural_layer_type,
    fbp_select_plane_icon,
    fbp_select_rig_icon,
    fbp_sequence_index_at_frame,
    fbp_uilist_filter_text,
    fbp_uilist_fixed_row_layouts,
    fbp_uilist_icon_flags,
    fbp_uilist_icon_order,
    fbp_uilist_is_spacer,
    fbp_uilist_pass_memo,
    fbp_uilist_row_layouts,
    fbp_uilist_sort_options,
    fbp_uilist_visible_columns,
    filter_layer_tree_items,
    get_layer_item_for_rig,
    gp_canvas_owner,
    gp_canvas_solo_active,
    gp_internal_layer_icon,
    gp_internal_layer_native_mask_active,
    gp_internal_layer_selected,
    is_compact,
    is_fbp_layer_object,
    is_gp_drawing_canvas,
    is_layer_item_visible_in_collections,
    layer_custom_icon_value,
    layer_filter_is_active,
    load_preview,
    mark_ui_list_draw,
    natural_sort_key,
    pending_collection_is_open,
    transient_get,
    ui_icon,
    ui_icon_kwargs,
    ui_icon_value,
    ui_label_icon_kwargs,
)


class FBP_UL_LayerStack(UIList):
    def filter_items(self, context, data, propname):
        mark_ui_list_draw()
        objs = getattr(data, propname)
        flt_flags = []
        flt_neworder = list(range(len(objs)))
        if getattr(context.scene, 'fbp_sort_layers_alpha', False):
            flt_neworder.sort(key=lambda i: natural_sort_key(getattr(getattr(objs[i], 'obj', None), 'name', '')))
        else:
            depth_ctx = fbp_make_depth_context_cache(context)
            depth_cache = {}
            for i, item in enumerate(objs):
                rig = getattr(item, 'obj', None)
                depth_cache[i] = fbp_layer_depth_value_from_cache(rig, depth_ctx)
            # Physical depth is the only real ordering criterion.  Equal-depth
            # layers keep Scene.fbp_layers order instead of jumping alphabetically.
            flt_neworder.sort(key=lambda i: (depth_cache.get(i, 0.0), i))
        for item in objs:
            visible = is_layer_item_visible_in_collections(context, item)
            flt_flags.append(self.bitflag_filter_item if visible else 0)
        return flt_flags, flt_neworder

    def draw_item(self, context, layout, data, item, icon, _active_data, _active_propname, index):
        mark_ui_list_draw()
        try:
            rig = item.obj
            if not rig or not is_fbp_layer_object(rig):
                layout.label(text="<Deleted Layer>")
                return
            flags = fbp_uilist_icon_flags(context, 'LAYER_PLANES')
            order = fbp_uilist_icon_order(context, 'LAYER_PLANES')
            row = layout.row(align=True)
            for key in order:
                if not flags.get(key, False):
                    continue
                if fbp_uilist_is_spacer(key):
                    fbp_draw_uilist_spacer(row)
                    continue
                if key == 'preview':
                    fbp_draw_layer_tag_and_preview(
                        row, rig, context,
                        inactive=(not bool(getattr(rig, 'fbp_is_visible', True)) or bool(getattr(item, 'rig_locked', False))),
                    )
                elif key == 'clipping':
                    clipping = row.operator(
                        'fbp.toggle_clipping_mask', text='', emboss=False,
                        **clipping_mask_icon_kwargs(fbp_layer_clipping_active_hint(rig)),
                    )
                    clipping.rig_name = rig.name
                elif key == 'label':
                    label = row.operator('fbp.ui_list_name_action', text=rig.name, emboss=False)
                    label.target_type = 'LAYER'
                    label.rig_name = rig.name
                    label.index = index
                elif key == 'solo':
                    row.prop(item, 'solo_view', text='', icon=ui_icon('layer.solo_on') if item.solo_view else ui_icon('layer.solo_off'), emboss=False)
                elif key == 'select':
                    row.prop(item, 'selected', text='', icon=ui_icon('layer.select_on') if item.selected else ui_icon('layer.select_off'), emboss=False)
                elif key == 'holdout':
                    op = row.operator('fbp.toggle_layer_holdout', text='', emboss=False, depress=bool(item.holdout), **ui_icon_kwargs('menu.holdout_plane', fallback='CLIPUV_HLT'))
                    op.rig_name = rig.name
                elif key == 'motion':
                    try:
                        has_motion = len(getattr(rig, 'fbp_motions', ())) > 0 or bool(rig.get('fbp_motion_effect_container', False))
                    except Exception:
                        has_motion = False
                    if has_motion and hasattr(rig, 'fbp_motion_master_enabled'):
                        row.prop(rig, 'fbp_motion_master_enabled', text='', icon='HIDE_OFF' if getattr(rig, 'fbp_motion_master_enabled', True) else 'HIDE_ON', icon_only=True, emboss=False)
                    else:
                        _fbp_draw_icon_placeholder(row)
                elif key == 'visibility':
                    row.prop(rig, 'fbp_is_visible', text='', icon=ui_icon('layer.visible_on') if rig.fbp_is_visible else ui_icon('layer.visible_off'), icon_only=True, emboss=False)
                elif key == 'lock':
                    row.prop(item, 'rig_locked', text='', icon=ui_icon('layer.lock_on') if item.rig_locked else ui_icon('layer.lock_off'), emboss=False)
        except ReferenceError:
            layout.label(text="<Deleted Layer>")


def _fbp_layer_tree_uilist_mode(uilist):
    name = type(uilist).__name__
    if name == 'FBP_UL_LayerTreePlanesList':
        return 'PLANES'
    if name == 'FBP_UL_GreasePencilLayerList':
        return 'GP'
    return 'ALL'


_FBP_LAYER_REORDER_PREVIEW_KEY = "fbp.layer_reorder_preview"


def _fbp_preview_display_item(context, item, index, list_mode):
    """Resolve a shadow UI row while a modal drag is active.

    The backing CollectionProperty is never reordered during MOUSEMOVE. Only
    the datablock represented by this draw slot and its indentation are swapped
    through primitive transient data.
    """
    scene = getattr(context, "scene", None)
    preview = transient_get(scene, _FBP_LAYER_REORDER_PREVIEW_KEY, None) if scene is not None else None
    if not isinstance(preview, dict):
        return item, None
    if str(preview.get("mode", "") or "").upper() != str(list_mode or "").upper():
        return item, None
    overrides = preview.get("row_overrides", {})
    if not isinstance(overrides, dict):
        return item, None
    override = overrides.get(str(int(index)))
    if not isinstance(override, dict):
        return item, None
    try:
        source_index = int(override.get("source_tree_index", index))
        rows = getattr(scene, "fbp_layer_tree_rows", ()) or ()
        if not (0 <= source_index < len(rows)):
            return item, None
        source_item = rows[source_index]
        depth = max(0, min(10, int(override.get("depth", getattr(source_item, "depth", 0)) or 0)))
        return source_item, depth
    except FBP_DATA_ERRORS:
        return item, None


def _fbp_collection_state_button(layout, item, state, *, icon, enabled=True):
    cell = layout.row(align=True)
    cell.enabled = bool(enabled)
    op = cell.operator('fbp.toggle_collection_state', text='', icon=icon, emboss=False)
    op.collection_name = str(getattr(item, 'collection_name', '') or '')
    op.state = str(state)
    return op


def _fbp_collection_snapshot_icon(item):
    return fbp_collection_color_icon(
        str(getattr(item, 'collection_color_tag', 'NONE') or 'NONE')
    )


def _fbp_collection_color_button(layout, item, collection_name):
    """The group's color icon: a click opens its colors."""
    op = layout.operator(
        'fbp.set_collection_color', text='', icon=_fbp_collection_snapshot_icon(item), emboss=False,
    )
    op.collection_name = collection_name
    op.color_tag = ''
    return op


def _fbp_pass_layer_filter_active(context):
    """Layer filter state, read once per list draw pass (see fbp_template_list)."""
    scene = getattr(context, "scene", None)
    return fbp_uilist_pass_memo(
        ("layer_filter_is_active",), lambda: layer_filter_is_active(scene)
    )


class FBP_UL_LayerTreeList(UIList):
    """True Blender UIList tree for the Layers panel.

    Layer and collection names stay left-aligned; action icons sit in a fixed
    right-side strip. This gives a stable
    visual column for Solo/Holdout/Plane Lock/Lock/Select while keeping the eye
    as the first icon on every row. Clipping Mask control sits immediately before the layer name, while
    mask/blend badges stay compact after the name.
    """

    def draw_item(self, context, layout, data, item, icon, _active_data, _active_propname, index):
        mark_ui_list_draw()
        if item is None:
            return

        list_mode = _fbp_layer_tree_uilist_mode(self)
        item, preview_depth = _fbp_preview_display_item(context, item, index, list_mode)
        row_type = getattr(item, 'row_type', 'LAYER')
        depth = (
            preview_depth
            if preview_depth is not None
            else max(0, min(10, int(getattr(item, 'depth', 0))))
        )
        profile_id = 'LAYER_GP' if list_mode == 'GP' else 'LAYER_PLANES'
        flags = fbp_uilist_icon_flags(context, profile_id)
        profile_order = fbp_uilist_icon_order(context, profile_id)
        unsupported_columns = (
            {'clipping', 'motion'}
            if row_type == 'GROUP'
            else (
                {'clipping', 'holdout', 'motion'}
                if row_type == 'GP_CANVAS'
                else set()
            )
        )
        row_order = tuple(
            key
            for key in profile_order
            if key not in unsupported_columns or fbp_uilist_is_spacer(key)
        )
        zones = fbp_uilist_row_layouts(
            layout,
            context,
            profile_id,
            order=row_order,
            leading_units=depth + (1 if row_type == 'GROUP' else 0),
        )
        row = zones["row"]
        targets = zones["targets"]

        if row_type == 'GROUP':
            coll_name = str(
                getattr(item, 'collection_name', '')
                or getattr(item, 'name', '')
                or ''
            )
            if not coll_name:
                row.label(text='', icon=ui_icon('generic.error'))
                row.label(text=getattr(item, 'name', '') or 'Missing Collection')
                return

            drag_cell = zones["left"].row(align=True)
            drag_cell.enabled = not _fbp_pass_layer_filter_active(context)
            drag = drag_cell.operator(
                'fbp.drag_layer_collection', text='', icon='GRIP_V', emboss=False,
            )
            drag.tree_index = index
            drag.collection_name = coll_name
            drag.list_mode = list_mode

            for _ in range(depth):
                zones["left"].label(text='', icon=ui_icon('generic.blank'))

            fold = zones["left"].operator(
                'fbp.toggle_collection_collapse',
                text='',
                icon=(
                    ui_icon('setup.collapsed')
                    if bool(getattr(item, 'collection_collapsed', False))
                    else ui_icon('setup.expanded')
                ),
                emboss=False,
            )
            fold.collection_name = coll_name

            for key in row_order:
                if not flags.get(key, False):
                    continue
                target = targets.get(key, zones["right"])
                if fbp_uilist_is_spacer(key):
                    fbp_draw_uilist_spacer(target)
                    continue
                if key == 'preview':
                    _fbp_collection_color_button(target, item, coll_name)
                elif key == 'label':
                    op_sel = target.operator(
                        'fbp.ui_list_name_action', text=coll_name, emboss=False,
                    )
                    op_sel.target_type = 'COLLECTION'
                    op_sel.collection_name = coll_name
                    op_sel.tree_index = index
                    op_sel.list_mode = list_mode
                elif key == 'visibility':
                    _fbp_collection_state_button(
                        target, item, 'VISIBLE',
                        icon=(
                            ui_icon('layer.visible_on')
                            if bool(getattr(item, 'collection_visible', True))
                            else ui_icon('layer.visible_off')
                        ),
                    )
                elif key == 'solo':
                    _fbp_collection_state_button(
                        target, item, 'SOLO',
                        icon=(
                            ui_icon('layer.solo_on')
                            if bool(getattr(item, 'collection_solo', False))
                            else ui_icon('layer.solo_off')
                        ),
                    )
                elif key == 'holdout':
                    _fbp_collection_state_button(
                        target, item, 'HOLDOUT',
                        icon=(
                            ui_icon('layer.clipping_on')
                            if bool(getattr(item, 'collection_holdout', False))
                            else ui_icon('layer.clipping_off')
                        ),
                    )
                elif key == 'plane':
                    _fbp_collection_state_button(
                        target, item, 'PLANE_LOCK',
                        icon=(
                            'RESTRICT_SELECT_ON'
                            if bool(getattr(item, 'collection_plane_locked', True))
                            else 'RESTRICT_SELECT_OFF'
                        ),
                    )
                elif key == 'lock':
                    _fbp_collection_state_button(
                        target, item, 'LOCK',
                        icon=(
                            ui_icon('layer.lock_on')
                            if bool(getattr(item, 'collection_locked', False))
                            else ui_icon('layer.lock_off')
                        ),
                    )
                elif key == 'select':
                    locked = bool(getattr(item, 'collection_locked', False))
                    _fbp_collection_state_button(
                        target, item, 'SELECT', enabled=not locked,
                        icon=(
                            ui_icon('layer.select_on')
                            if bool(getattr(item, 'collection_selected', False))
                            else ui_icon('layer.select_off')
                        ),
                    )
            return

        if row_type == 'GP_CANVAS':
            canvas_name = getattr(item, 'canvas_name', '') or getattr(item, 'name', '')
            canvas = bpy.data.objects.get(canvas_name) if canvas_name else None
            if not is_gp_drawing_canvas(canvas):
                row.label(text='', icon=ui_icon('generic.error'))
                row.label(text=getattr(item, 'name', '') or '<Deleted Grease Pencil>')
                return

            visible = bool(getattr(canvas, 'fbp_gp_canvas_visible', True))
            locked = bool(getattr(canvas, 'hide_select', False))
            selected = bool(canvas.select_get())
            owner = gp_canvas_owner(canvas)

            drag_cell = zones["left"].row(align=True)
            drag_cell.enabled = not _fbp_pass_layer_filter_active(context)
            drag = drag_cell.operator(
                'fbp.drag_layer_tree', text='', icon='GRIP_V', emboss=False,
            )
            drag.tree_index = index
            drag.rig_name = canvas.name
            drag.list_mode = list_mode

            for _ in range(depth):
                zones["left"].label(text='', icon=ui_icon('generic.blank'))

            for key in row_order:
                if not flags.get(key, False):
                    continue
                target = targets.get(key, zones["right"])
                if fbp_uilist_is_spacer(key):
                    fbp_draw_uilist_spacer(target)
                    continue
                if key == 'preview':
                    preview_cell = target.row(align=True)
                    preview_cell.active = visible and not locked
                    gp_color_tag = str(
                        getattr(canvas, 'fbp_color_tag', '')
                        or getattr(owner, 'fbp_color_tag', '')
                        or ''
                    )
                    gp_icon_value = layer_custom_icon_value(
                        'GP_CANVAS',
                        gp_color_tag,
                        inactive=not (visible and not locked),
                    )
                    if gp_icon_value:
                        preview_cell.label(text='', icon_value=gp_icon_value)
                    else:
                        preview_cell.label(text='', **ui_label_icon_kwargs('menu.gp_layer'))
                elif key == 'label':
                    target.active = visible and not locked
                    name = target.operator(
                        'fbp.ui_list_name_action',
                        text=canvas.name,
                        emboss=False,
                    )
                    name.target_type = 'GP_CANVAS'
                    name.rig_name = canvas.name
                    name.tree_index = index
                    name.list_mode = list_mode
                elif key == 'visibility':
                    target.prop(
                        canvas, 'fbp_gp_canvas_visible', text='',
                        icon=ui_icon('layer.visible_on') if visible else ui_icon('layer.visible_off'),
                        icon_only=True, emboss=False,
                    )
                elif key == 'solo':
                    solo = target.operator(
                        'fbp.toggle_gp_canvas_solo', text='',
                        icon=ui_icon('layer.solo_on') if gp_canvas_solo_active(canvas) else ui_icon('layer.solo_off'),
                        emboss=False,
                    )
                    solo.canvas_name = canvas.name
                elif key == 'plane':
                    link = target.operator(
                        'fbp.link_grease_pencil_canvas', text='',
                        icon='LINKED' if owner is not None else 'UNLINKED',
                        emboss=False,
                    )
                    link.canvas_name = canvas.name
                elif key == 'lock':
                    target.prop(
                        canvas, 'fbp_gp_canvas_locked', text='',
                        icon=ui_icon('layer.lock_on') if locked else ui_icon('layer.lock_off'),
                        icon_only=True, emboss=False,
                    )
                elif key == 'select':
                    select_cell = target.row(align=True)
                    select_cell.enabled = not locked
                    select_cell.prop(
                        canvas, 'fbp_gp_canvas_selected', text='',
                        icon=fbp_select_rig_icon(locked, selected),
                        icon_only=True, emboss=False,
                    )
            return

        rig_name = getattr(item, 'rig_name', '') or getattr(item, 'name', '')
        rig = bpy.data.objects.get(rig_name) if rig_name else None
        layer_item = None
        try:
            layer_index = int(getattr(item, 'layer_index', -1))
            scene_layers = context.scene.fbp_layers
            if 0 <= layer_index < len(scene_layers):
                indexed_item = scene_layers[layer_index]
                indexed_rig = getattr(indexed_item, 'obj', None)
                if rig is not None and indexed_rig == rig:
                    layer_item = indexed_item
                elif rig is None and indexed_rig and is_fbp_layer_object(indexed_rig):
                    rig = indexed_rig
                    layer_item = indexed_item
        except FBP_DATA_ERRORS:
            layer_item = None
        if rig is not None and layer_item is None:
            layer_item = get_layer_item_for_rig(context, rig)
        if not rig or not layer_item or not is_fbp_layer_object(rig):
            row.label(text='', icon=ui_icon('generic.error'))
            row.label(text=getattr(item, 'name', '') or '<Deleted Layer>')
            return

        drag_cell = zones["left"].row(align=True)
        drag_cell.enabled = not _fbp_pass_layer_filter_active(context)
        drag = drag_cell.operator(
            'fbp.drag_layer_tree', text='', icon='GRIP_V', emboss=False,
        )
        drag.tree_index = index
        drag.rig_name = rig.name
        drag.list_mode = list_mode

        for _ in range(depth):
            zones["left"].label(text='', icon=ui_icon('generic.blank'))

        # ``rig_locked`` is a Python getter (layer lookup + scene check);
        # read it once per row instead of once per column.
        try:
            rig_locked = bool(layer_item.rig_locked)
        except FBP_DATA_IO_ERRORS:
            rig_locked = None
        try:
            content_enabled = (
                bool(getattr(rig, 'fbp_is_visible', True))
                and not bool(rig_locked if rig_locked is not None else layer_item.rig_locked)
            )
        except FBP_DATA_IO_ERRORS:
            content_enabled = True
        rig_locked = bool(rig_locked)

        for key in row_order:
            if not flags.get(key, False):
                continue
            target = targets.get(key, zones["right"])
            if fbp_uilist_is_spacer(key):
                fbp_draw_uilist_spacer(target)
                continue
            if key == 'preview':
                preview_cell = target.row(align=True)
                preview_cell.active = content_enabled
                fbp_draw_layer_tag_and_preview(
                    preview_cell, rig, context, inactive=not content_enabled
                )
            elif key == 'clipping':
                clipping_active = fbp_layer_clipping_active_hint(rig)
                clipping = target.operator(
                    'fbp.toggle_clipping_mask',
                    text='',
                    emboss=False,
                    **clipping_mask_icon_kwargs(clipping_active),
                )
                clipping.rig_name = rig.name
            elif key == 'label':
                target.active = content_enabled
                op_name = target.operator(
                    'fbp.ui_list_name_action',
                    text=rig.name,
                    emboss=False,
                )
                op_name.target_type = 'LAYER'
                op_name.rig_name = rig.name
                op_name.tree_index = index
                op_name.list_mode = list_mode
            elif key == 'visibility':
                vis_icon = (
                    ui_icon('layer.visible_on')
                    if getattr(rig, 'fbp_is_visible', True)
                    else ui_icon('layer.visible_off')
                )
                target.prop(
                    rig, 'fbp_is_visible', text='',
                    icon=vis_icon, icon_only=True, emboss=False,
                )
            elif key == 'solo':
                solo_icon = (
                    ui_icon('layer.solo_on')
                    if layer_item.solo_view else ui_icon('layer.solo_off')
                )
                target.prop(
                    layer_item, 'solo_view', text='',
                    icon=solo_icon, icon_only=True, emboss=False,
                )
            elif key == 'holdout':
                target.prop(
                    layer_item, 'holdout', text='',
                    icon_only=True, emboss=False,
                    **ui_icon_kwargs("menu.holdout_plane", fallback="CLIPUV_HLT"),
                )
            elif key == 'motion':
                try:
                    has_motion = (
                        len(getattr(rig, 'fbp_motions', ())) > 0
                        or bool(rig.get('fbp_motion_effect_container', False))
                    )
                except Exception:
                    has_motion = False
                if has_motion and hasattr(rig, 'fbp_motion_master_enabled'):
                    target.prop(
                        rig, 'fbp_motion_master_enabled', text='',
                        icon='HIDE_OFF' if getattr(rig, 'fbp_motion_master_enabled', True) else 'HIDE_ON',
                        icon_only=True, emboss=False,
                    )
                else:
                    _fbp_draw_icon_placeholder(target)
            elif key == 'plane':
                op_plane = target.operator(
                    'fbp.select_linked_plane', text='',
                    icon=fbp_select_plane_icon(rig, context), emboss=False,
                )
                op_plane.rig_name = rig.name
            elif key == 'lock':
                lock_icon = (
                    ui_icon('layer.lock_on')
                    if rig_locked else ui_icon('layer.lock_off')
                )
                target.prop(
                    layer_item, 'rig_locked', text='',
                    icon=lock_icon, icon_only=True, emboss=False,
                )
            elif key == 'select':
                select_cell = target.row(align=True)
                select_cell.enabled = not rig_locked
                select_cell.prop(
                    layer_item, 'selected', text='',
                    icon=fbp_select_rig_icon(rig_locked, rig.select_get()),
                    icon_only=True, emboss=False,
                )


class FBP_UL_LayerTreePlanesList(UIList):
    """Layer tree UIList that shows only FBP plane rows and collections.

    Grease Pencil rows now have their own UIList so GP-specific controls do not
    have to pretend to support every mesh-plane column. Blender RNA classes
    cannot safely derive from another registered Python UIList, so this class
    delegates row drawing instead of inheriting from FBP_UL_LayerTreeList.
    """

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        mark_ui_list_draw()
        return FBP_UL_LayerTreeList.draw_item(
            self, context, layout, data, item, icon, active_data, active_propname, index
        )

    def filter_items(self, context, data, propname):
        mark_ui_list_draw()
        items = getattr(data, propname)
        flags = filter_layer_tree_items(
            context,
            items,
            "PLANES",
            self.bitflag_filter_item,
        )
        return flags, []


class FBP_UL_GreasePencilLayerList(UIList):
    """Grease Pencil rows with a fixed left grip and ordered columns."""

    def filter_items(self, context, data, propname):
        mark_ui_list_draw()
        items = getattr(data, propname)
        flags = filter_layer_tree_items(context, items, "GP", self.bitflag_filter_item)
        return flags, []

    def draw_item(self, context, layout, data, item, icon, _active_data, _active_propname, index):
        mark_ui_list_draw()
        if item is None:
            return
        flags = fbp_uilist_icon_flags(context, 'LAYER_GP')
        order = fbp_uilist_icon_order(context, 'LAYER_GP')
        row_type = str(getattr(item, 'row_type', '') or '')
        depth = max(0, int(getattr(item, 'depth', 0) or 0))
        zones = fbp_uilist_row_layouts(
            layout,
            context,
            'LAYER_GP',
            order=order,
            leading_units=(
                depth + 1
                if row_type == 'GROUP'
                else (depth if row_type == 'GP_LAYER' else 1)
            ),
            trailing_units=1 if row_type == 'GP_LAYER' else 0,
        )
        row = zones["row"]
        targets = zones["targets"]

        if row_type == 'GROUP':
            coll_name = str(
                getattr(item, 'collection_name', '')
                or getattr(item, 'name', '')
                or ''
            )
            grip_cell = zones["left"].row(align=True)
            grip_cell.enabled = bool(coll_name) and not _fbp_pass_layer_filter_active(context)
            if not coll_name:
                grip_cell.label(text='', icon='GRIP_V')
                row.label(
                    text=_fbp_short_ui_name(
                        getattr(item, 'name', '') or 'Missing Collection', 30
                    ),
                    icon=ui_icon('generic.error'),
                )
                return
            drag = grip_cell.operator(
                'fbp.drag_layer_collection', text='', icon='GRIP_V', emboss=False,
            )
            drag.tree_index = index
            drag.collection_name = coll_name
            drag.list_mode = 'GP'
            for _ in range(depth):
                zones["left"].label(text='', icon=ui_icon('generic.blank'))
            fold = zones["left"].operator(
                'fbp.toggle_collection_collapse',
                text='',
                emboss=False,
                icon=(
                    ui_icon('setup.collapsed')
                    if bool(getattr(item, 'collection_collapsed', False))
                    else ui_icon('setup.expanded')
                ),
            )
            fold.collection_name = coll_name
            for key in order:
                if not flags.get(key, False):
                    continue
                target = targets.get(key, zones["right"])
                if fbp_uilist_is_spacer(key):
                    fbp_draw_uilist_spacer(target)
                    continue
                if key == 'preview':
                    _fbp_collection_color_button(target, item, coll_name)
                elif key == 'label':
                    name = target.operator(
                        'fbp.ui_list_name_action', text=coll_name, emboss=False,
                    )
                    name.target_type = 'COLLECTION'
                    name.collection_name = coll_name
                    name.tree_index = index
                    name.list_mode = 'GP'
                elif key == 'visibility':
                    _fbp_collection_state_button(
                        target, item, 'VISIBLE',
                        icon=(
                            ui_icon('layer.visible_on')
                            if bool(getattr(item, 'collection_visible', True))
                            else ui_icon('layer.visible_off')
                        ),
                    )
                elif key == 'solo':
                    _fbp_collection_state_button(
                        target, item, 'SOLO',
                        icon=(
                            ui_icon('layer.solo_on')
                            if bool(getattr(item, 'collection_solo', False))
                            else ui_icon('layer.solo_off')
                        ),
                    )
                elif key == 'lock':
                    _fbp_collection_state_button(
                        target, item, 'LOCK',
                        icon=(
                            ui_icon('layer.lock_on')
                            if bool(getattr(item, 'collection_locked', False))
                            else ui_icon('layer.lock_off')
                        ),
                    )
                elif key == 'select':
                    locked = bool(getattr(item, 'collection_locked', False))
                    _fbp_collection_state_button(
                        target, item, 'SELECT', enabled=not locked,
                        icon=(
                            ui_icon('layer.select_on')
                            if bool(getattr(item, 'collection_selected', False))
                            else ui_icon('layer.select_off')
                        ),
                    )
            return

        if row_type == 'GP_LAYER':
            canvas_name = getattr(item, 'canvas_name', '') or ''
            layer_name = getattr(item, 'gp_layer_name', '') or getattr(item, 'name', '') or 'Layer'
            canvas = bpy.data.objects.get(canvas_name) if canvas_name else None
            # Internal GP layers cannot change tree depth; reserve the fixed grip
            # slot so every row remains aligned with draggable rows.
            zones["left"].label(text='', icon=ui_icon('generic.blank'))
            for _ in range(depth):
                zones["left"].label(text='', icon=ui_icon('generic.blank'))
            for key in order:
                if not flags.get(key, False):
                    continue
                target = targets.get(key, zones["right"])
                if fbp_uilist_is_spacer(key):
                    fbp_draw_uilist_spacer(target)
                    continue
                if key == 'preview':
                    target.label(text='', icon=gp_internal_layer_icon(canvas, layer_name))
                elif key == 'label':
                    op = target.operator('fbp.select_gp_internal_layer', text=layer_name, emboss=False, depress=gp_internal_layer_selected(canvas, layer_name))
                    op.canvas_name = canvas_name
                    op.layer_name = layer_name
                elif key == 'clipping':
                    mask_op = target.operator('fbp.toggle_gp_internal_layer_mask', text='', emboss=False, **clipping_mask_icon_kwargs(bool(gp_internal_layer_native_mask_active(canvas, layer_name))))
                    mask_op.canvas_name = canvas_name
                    mask_op.layer_name = layer_name
            try:
                row.operator_context = 'INVOKE_DEFAULT'
            except FBP_DATA_IO_ERRORS:
                pass
            split = zones["right"].operator('fbp.split_gp_single_layer', text='', icon=ui_icon('sequence.split'), emboss=False)
            split.canvas_name = canvas_name
            split.layer_name = layer_name
            return

        canvas_name = getattr(item, 'canvas_name', '') or getattr(item, 'name', '')
        canvas = bpy.data.objects.get(canvas_name) if canvas_name else None
        if not is_gp_drawing_canvas(canvas):
            row.label(text=getattr(item, 'name', '') or '<Deleted Grease Pencil>', icon=ui_icon('generic.error'))
            return
        visible = bool(getattr(canvas, 'fbp_gp_canvas_visible', True))
        locked = bool(getattr(canvas, 'hide_select', False))
        selected = bool(canvas.select_get())
        owner = gp_canvas_owner(canvas)
        grip_cell = zones["left"].row(align=True)
        grip_cell.enabled = not _fbp_pass_layer_filter_active(context)
        drag = grip_cell.operator('fbp.drag_layer_tree', text='', icon='GRIP_V', emboss=False)
        drag.tree_index = index
        drag.rig_name = canvas.name
        drag.list_mode = 'GP'
        fold = zones["left"].operator('fbp.toggle_gp_layers_expanded', text='', icon=ui_icon('setup.expanded') if bool(getattr(canvas, 'fbp_gp_layers_expanded', False)) else ui_icon('setup.collapsed'), emboss=False)
        fold.canvas_name = canvas.name
        for key in order:
            if not flags.get(key, False):
                continue
            target = targets.get(key, zones["right"])
            if fbp_uilist_is_spacer(key):
                fbp_draw_uilist_spacer(target)
                continue
            if key == 'preview':
                color_tag = str(getattr(canvas, 'fbp_color_tag', '') or getattr(owner, 'fbp_color_tag', '') or '')
                icon_value = layer_custom_icon_value('GP_CANVAS', color_tag, inactive=not (visible and not locked))
                if icon_value:
                    target.label(text='', icon_value=icon_value)
                else:
                    target.label(text='', **ui_label_icon_kwargs('menu.gp_layer'))
            elif key == 'label':
                name = target.operator('fbp.ui_list_name_action', text=canvas.name, emboss=False)
                name.target_type = 'GP_CANVAS'
                name.rig_name = canvas.name
                name.tree_index = index
                name.list_mode = 'GP'
            elif key == 'visibility':
                target.prop(canvas, 'fbp_gp_canvas_visible', text='', icon=ui_icon('layer.visible_on') if visible else ui_icon('layer.visible_off'), icon_only=True, emboss=False)
            elif key == 'solo':
                solo = target.operator('fbp.toggle_gp_canvas_solo', text='', icon=ui_icon('layer.solo_on') if gp_canvas_solo_active(canvas) else ui_icon('layer.solo_off'), emboss=False)
                solo.canvas_name = canvas.name
            elif key == 'plane':
                link = target.operator('fbp.link_grease_pencil_canvas', text='', icon='LINKED' if owner is not None else 'UNLINKED', emboss=False)
                link.canvas_name = canvas.name
            elif key == 'lock':
                target.prop(canvas, 'fbp_gp_canvas_locked', text='', icon=ui_icon('layer.lock_on') if locked else ui_icon('layer.lock_off'), icon_only=True, emboss=False)
            elif key == 'select':
                cell = target.row(align=True)
                cell.enabled = not locked
                cell.prop(canvas, 'fbp_gp_canvas_selected', text='', icon=fbp_select_rig_icon(locked, selected), icon_only=True, emboss=False)


# SECTION 02 - UIList: Frames / Images #
# ###ICON Panel Sequence, Functions: current frame, empty frame, missing file, image preview.
class FBP_UL_ImageList(UIList):
    """Stable compact sequence-frame row for the 7.1 interface."""

    def draw_item(self, context, layout, data, item, icon, _active_data, _active_propname, index):
        mark_ui_list_draw()
        rig = data
        is_empty = bool(getattr(item, "is_empty", False))
        is_missing = False
        try:
            current_index = fbp_sequence_index_at_frame(rig, getattr(context.scene, 'frame_current', None))
        except Exception:
            current_index = getattr(rig, 'fbp_images_index', -1)
        is_active = index == current_index
        is_color_plane = bool(getattr(rig, "fbp_is_color_plane", False))

        custom_icon = ui_icon_value("menu.image_plane") or ui_icon("menu.image_plane")
        if is_empty:
            custom_icon = ui_icon("sequence.empty_frame")
        elif is_color_plane:
            procedural_type = fbp_procedural_kind_for_item(rig, index, fbp_procedural_layer_type(rig))
            custom_key = (
                "menu.gradient_plane" if procedural_type == 'GRADIENT'
                else ("menu.holdout_plane" if procedural_type == 'HOLDOUT' else "menu.color_plane")
            )
            custom_icon = ui_icon_value(custom_key) or fbp_color_plane_type_icon(rig) or ui_icon("sequence.empty_frame")
        else:
            try:
                img_path = getattr(item, "filepath", "") or ""
                if img_path and not cached_file_exists(bpy.path.abspath(img_path)):
                    is_missing = True
                if img_path and context.scene.fbp_show_previews:
                    thumb = load_preview(img_path, scene=context.scene)
                    if thumb:
                        custom_icon = thumb.icon_id
            except FBP_DATA_IO_ERRORS:
                pass

        zones = fbp_uilist_fixed_row_layouts(
            layout,
            context,
            left_units=4.0,
            right_units=4.0,
            label_alignment="LEFT",
        )
        left = zones["left"]
        name_cell = zones["name"]
        right = zones["right"]

        drag = left.operator(
            "fbp.drag_sequence_frame",
            text="",
            icon='GRIP_V',
            emboss=False,
        )
        drag.rig_name = rig.name
        drag.index = index

        op = left.operator(
            "fbp.select_image_exclusive",
            text="",
            icon=(
                ui_icon("sequence.current_frame")
                if is_active else ui_icon("sequence.normal_frame")
            ),
            emboss=False,
        )
        op.rig_name = rig.name
        op.index = index

        show_proc_preview = bool(
            getattr(context.scene, 'fbp_show_color_previews', False)
            and is_color_plane
            and not is_empty
        )
        can_relink_media = bool(
            not is_color_plane
            and fbp_layer_backend_type(rig)
            in {'NATIVE_IMAGE', 'NATIVE_SEQUENCE', 'NATIVE_MOVIE'}
        )
        preview_cell = left.row(align=True)
        preview_cell.ui_units_x = 2.0
        preview_cell.alignment = "RIGHT"
        if is_missing and can_relink_media:
            relink = preview_cell.operator(
                "fbp.link_image_frame",
                text="",
                icon=ui_icon("generic.error"),
                emboss=False,
            )
            relink.rig_name = rig.name
            relink.index = index
        elif show_proc_preview:
            fbp_draw_procedural_frame_swatch(preview_cell, rig, index)
        elif can_relink_media:
            relink = preview_cell.operator(
                "fbp.link_image_frame",
                text="",
                icon_value=custom_icon if isinstance(custom_icon, int) else 0,
                icon='NONE' if isinstance(custom_icon, int) else custom_icon,
                emboss=False,
            )
            relink.rig_name = rig.name
            relink.index = index
        elif is_empty:
            preview_cell.label(text="", icon=ui_icon("sequence.empty_frame"))
        elif isinstance(custom_icon, int):
            preview_cell.label(text='', icon_value=custom_icon)
        else:
            preview_cell.label(text='', icon=custom_icon)

        display_name = item.name if not is_empty else "Alpha"
        name_op = name_cell.operator(
            "fbp.ui_list_name_action",
            text=(
                f"{index + 1} - ({display_name})"
                if is_empty
                else f"{index + 1} - {display_name}"
            ),
            emboss=False,
        )
        name_op.target_type = 'FRAME'
        name_op.rig_name = rig.name
        name_op.index = index

        compact = right.row(align=True)
        compact.ui_units_x = 3.0
        compact.prop(item, "duration", text="", slider=True, emboss=False)
        selected = bool(getattr(item, "is_selected", False))
        right.prop(
            item,
            "is_selected",
            text="",
            icon="CHECKBOX_HLT" if selected else "CHECKBOX_DEHLT",
            icon_only=True,
            emboss=False,
        )


# SECTION 03 - UIList: Multiplane Setup #
# ###ICON Panel Multiplane Setup, Functions: collection, folder, remove, file count.
class FBP_UL_PendingList(UIList):
    """Scrollable preview list for the Multiplane Setup import."""

    _PROFILE = "PENDING_SETUP"

    def filter_items(self, context, data, propname):
        mark_ui_list_draw()
        items = getattr(data, propname)
        flags = [self.bitflag_filter_item] * len(items)
        if not getattr(context.scene, 'fbp_sort_layers_alpha', False):
            return flags, []
        order = list(range(len(items)))
        order.sort(key=lambda i: natural_sort_key(getattr(items[i], 'collection_name', '') + ' / ' + getattr(items[i], 'name', '')))
        return flags, order

    def _collection_parts(self, item):
        raw = (getattr(item, 'collection_name', '') or '').strip()
        if not raw:
            return []
        return [part.strip() for part in raw.split('/') if part.strip()]

    def _file_count(self, item):
        try:
            return sum(1 for value in str(getattr(item, 'files_str', '') or '').split('|') if value)
        except FBP_DATA_IO_ERRORS:
            return 0

    def _row_icon(self, context, item, file_count, parts):
        # ###ICON Panel Multiplane Setup, Function Folder/Collection: setup.folder
        # ###ICON Panel Multiplane Setup, Function Sequence: setup.sequence
        # ###ICON Panel Multiplane Setup, Function Static Image: setup.image
        if parts:
            return ui_icon('setup.folder')
        return ui_icon('setup.sequence') if file_count > 1 else ui_icon('setup.image')

    def draw_item(self, context, layout, data, item, icon, _active_data, _active_propname, index):
        mark_ui_list_draw()
        if item is None:
            return

        parts = self._collection_parts(item)
        depth = min(8, len(parts))
        file_count = self._file_count(item)
        row_icon = self._row_icon(context, item, file_count, parts)
        is_sequence = file_count > 1

        order = fbp_uilist_icon_order(context, self._PROFILE)
        zones = fbp_uilist_row_layouts(
            layout,
            context,
            self._PROFILE,
            order=order,
            leading_units=depth,
        )
        targets = zones["targets"]
        zones["left"].label(text="", icon="GRIP_V")
        for _ in range(depth):
            zones["left"].label(text='', icon=ui_icon('generic.blank'))

        visible = set(fbp_uilist_visible_columns(context, self._PROFILE))
        for key in order:
            if key not in visible:
                continue
            target = targets.get(key, zones["right"])
            if fbp_uilist_is_spacer(key):
                fbp_draw_uilist_spacer(target)
                continue
            if key == "pending_color":
                target.prop(item, 'fbp_color_tag', text='', icon_only=True)
            elif key == "pending_status":
                if is_sequence:
                    target.label(text=f"F {file_count}")
                elif file_count == 1:
                    target.label(text="F 1")
                else:
                    target.label(text="empty", icon=ui_icon('generic.error'))
            elif key == "label":
                if parts:
                    target.label(text=f"{parts[-1]} /", icon=row_icon)
                name_op = target.operator(
                    'fbp.ui_list_name_action',
                    text=item.name,
                    icon=row_icon if not parts else 'NONE',
                    emboss=False,
                )
                name_op.target_type = 'PENDING'
                name_op.index = index
            elif key == "pending_edit":
                edit = target.operator(
                    'fbp.edit_pending_plane', text='', icon=ui_icon('setup.edit'), emboss=False
                )
                edit.index = index


class FBP_UL_PendingTreeList(UIList):
    """True Blender UIList used as a collapsible tree for Multiplane Setup.

    Rows are virtual display items rebuilt from Scene.fbp_pending_planes.
    Group rows use TRIA_RIGHT / TRIA_DOWN; layer rows keep edit/remove controls.
    """

    _PROFILE = "PENDING_SETUP"

    def filter_items(self, context, data, propname):
        mark_ui_list_draw()
        items = getattr(data, propname, ())
        flags = [self.bitflag_filter_item] * len(items)
        query = fbp_uilist_filter_text(context, self._PROFILE)
        if query:
            matching_paths = set()
            for item in items:
                haystack = " ".join((
                    str(getattr(item, "name", "") or ""),
                    str(getattr(item, "collection_path", "") or ""),
                )).casefold()
                if query in haystack:
                    path = str(getattr(item, "collection_path", "") or "")
                    while path:
                        matching_paths.add(path.casefold())
                        path = path.rsplit(" / ", 1)[0] if " / " in path else ""
            for index, item in enumerate(items):
                haystack = " ".join((
                    str(getattr(item, "name", "") or ""),
                    str(getattr(item, "collection_path", "") or ""),
                )).casefold()
                path = str(getattr(item, "collection_path", "") or "").casefold()
                if query not in haystack and path not in matching_paths:
                    flags[index] = 0
        alphabetical, reverse = fbp_uilist_sort_options(context, self._PROFILE)
        order = list(range(len(items)))
        if alphabetical:
            order.sort(key=lambda i: natural_sort_key(" / ".join((
                str(getattr(items[i], "collection_path", "") or ""),
                "0" if str(getattr(items[i], "row_type", "LAYER") or "LAYER") == "GROUP" else "1",
                str(getattr(items[i], "name", "") or ""),
            ))))
        if reverse:
            order.reverse()
        return flags, order if order != list(range(len(items))) else []

    def draw_item(self, context, layout, data, item, icon, _active_data, _active_propname, index):
        mark_ui_list_draw()
        if item is None:
            return

        scene = context.scene
        depth = max(0, min(10, int(getattr(item, 'depth', 0))))
        row_type = getattr(item, 'row_type', 'LAYER')
        visible = set(fbp_uilist_visible_columns(context, self._PROFILE))
        order = fbp_uilist_icon_order(context, self._PROFILE)

        if row_type == 'GROUP':
            zones = fbp_uilist_row_layouts(
                layout,
                context,
                self._PROFILE,
                order=order,
                leading_units=depth + 1,
            )
            targets = zones["targets"]
            # Group rows are not draggable, but keep the fixed grip slot so
            # their foldout and names align with the layer rows below.
            zones["left"].label(text="", icon=ui_icon("generic.blank"))
            for _ in range(depth):
                zones["left"].label(text='', icon=ui_icon('generic.blank'))
            path = getattr(item, 'collection_path', '') or getattr(item, 'name', '') or 'Unsorted'
            is_open = pending_collection_is_open(scene, path)
            fold_icon = ui_icon('setup.expanded') if is_open else ui_icon('setup.collapsed')
            op = zones["left"].operator(
                'fbp.toggle_pending_collection_collapse',
                text='',
                icon=fold_icon,
                emboss=False,
            )
            op.collection_name = path

            has_children = int(getattr(item, 'child_count', 0)) > 0
            color_editable = bool(getattr(item, 'collection_color_editable', True))
            for key in order:
                if key not in visible:
                    continue
                target = targets.get(key, zones["right"])
                if fbp_uilist_is_spacer(key):
                    fbp_draw_uilist_spacer(target)
                    continue
                if key == 'pending_color':
                    if has_children or not color_editable:
                        target.label(text='', icon=fbp_collection_color_icon('NONE'))
                    else:
                        target.prop(item, 'collection_color_tag', text='', icon_only=True)
                elif key == 'label':
                    name_op = target.operator(
                        'fbp.ui_list_name_action',
                        text=getattr(item, 'name', '') or 'Unsorted',
                        icon='NONE',
                        emboss=False,
                    )
                    name_op.target_type = 'PENDING_GROUP'
                    name_op.collection_name = path
                    name_op.tree_index = index
            return

        pending_index = int(getattr(item, 'pending_index', -1))
        pending = None
        try:
            if 0 <= pending_index < len(scene.fbp_pending_planes):
                pending = scene.fbp_pending_planes[pending_index]
        except Exception:
            pending = None

        file_count = int(getattr(item, 'file_count', 0))
        layer_icon = ui_icon('setup.animated') if file_count > 1 else ui_icon('setup.image')
        timeline_frames = file_count
        if pending is not None and str(getattr(pending, 'source_preset', '') or '') == 'TOON_BOOM_EXPORT':
            try:
                prepared_durations = [
                    max(1, int(value))
                    for value in str(getattr(pending, 'source_durations_str', '') or '').split('|')
                    if value
                ]
            except (TypeError, ValueError):
                prepared_durations = []
            if len(prepared_durations) == file_count:
                timeline_frames = sum(prepared_durations)
        timing_text = (
            f'F {file_count} / T {timeline_frames}'
            if timeline_frames != file_count else f'F {file_count}'
        )

        zones = fbp_uilist_row_layouts(
            layout,
            context,
            self._PROFILE,
            order=order,
            leading_units=depth,
        )
        targets = zones["targets"]

        # Fixed structural grip. It never appears in preferences and cannot be
        # moved or hidden; every other cell can move around the label.
        drag_row = zones["left"].row(align=True)
        drag_row.enabled = bool(
            pending is not None
            and (getattr(item, 'can_move_up', False) or getattr(item, 'can_move_down', False))
        )
        drag = drag_row.operator('fbp.drag_pending_plane', text='', icon='GRIP_V', emboss=False)
        drag.index = pending_index

        for _ in range(depth):
            zones["left"].label(text='', icon=ui_icon('generic.blank'))

        for key in order:
            if key not in visible:
                continue
            target = targets.get(key, zones["right"])
            if fbp_uilist_is_spacer(key):
                fbp_draw_uilist_spacer(target)
                continue
            if key == 'pending_color':
                if pending is not None:
                    target.prop(pending, 'fbp_color_tag', text='', icon_only=True)
            elif key == 'pending_status':
                if pending is not None and bool(getattr(pending, 'source_from_layered', False)):
                    warnings = bool(str(getattr(pending, 'source_warnings', '') or '').strip())
                    if warnings:
                        target.label(text='', icon=ui_icon('ERROR'))
                    elif bool(getattr(pending, 'source_flattened_group', False)):
                        target.label(text='', icon=ui_icon('OUTLINER_COLLECTION'))
                    elif bool(getattr(pending, 'source_is_clipping', False)):
                        target.label(text='', **clipping_mask_icon_kwargs(True))
                    elif str(getattr(pending, 'source_mask_file', '') or ''):
                        target.label(text='', icon=ui_icon('MOD_MASK'))
                    elif not bool(getattr(pending, 'source_layer_visible', True)):
                        target.label(text='', icon=ui_icon('HIDE_ON'))
                target.label(
                    text=timing_text if file_count else '',
                    icon='NONE' if file_count else ui_icon('generic.error'),
                )
            elif key == 'label':
                if pending is not None:
                    name_op = target.operator(
                        'fbp.ui_list_name_action',
                        text=pending.name,
                        icon=layer_icon,
                        emboss=False,
                    )
                    name_op.target_type = 'PENDING'
                    name_op.index = pending_index
                    name_op.tree_index = index
                else:
                    target.label(
                        text=getattr(item, 'name', '') or 'Missing Layer',
                        icon=ui_icon('generic.error'),
                    )
            elif key == 'pending_reverse' and file_count > 1:
                reverse_sequence = target.operator(
                    'fbp.reverse_pending_sequence',
                    text='',
                    icon=ui_icon('sequence.reverse'),
                    emboss=False,
                )
                reverse_sequence.index = pending_index
            elif key == 'pending_select' and pending is not None:
                target.prop(
                    pending,
                    'is_selected',
                    text='',
                    icon='CHECKBOX_HLT' if bool(getattr(pending, 'is_selected', False)) else 'CHECKBOX_DEHLT',
                    icon_only=True,
                    emboss=False,
                )
            elif key == 'pending_edit':
                edit = target.operator(
                    'fbp.edit_pending_plane',
                    text='',
                    icon=ui_icon('setup.edit'),
                    emboss=False,
                )
                edit.index = pending_index
            elif key == 'pending_delete':
                remove = target.operator(
                    'fbp.remove_pending_plane_at_index',
                    text='',
                    icon=ui_icon('generic.delete'),
                    emboss=False,
                )
                remove.index = pending_index


class FBP_UL_CompositorLayers(UIList):
    """Compact hierarchical mirror of the managed compositor layer stack."""

    bl_idname = "FBP_UL_CompositorLayers"

    def filter_items(self, context, data, propname):
        mark_ui_list_draw()
        items = getattr(data, propname, ())
        flags = [self.bitflag_filter_item] * len(items)
        folders = {
            str(getattr(item, "layer_id", "") or ""): item
            for item in items
            if str(getattr(item, "row_type", 'LAYER') or 'LAYER') == 'FOLDER'
        }
        query = fbp_uilist_filter_text(context, "COMPOSITOR_LAYERS")
        matching_folders = set()
        if query:
            for item in items:
                haystack = " ".join((
                    str(getattr(item, "name", "") or ""),
                    str(getattr(item, "source_kind", "") or ""),
                    str(getattr(item, "source_key", "") or ""),
                )).casefold()
                if query in haystack:
                    parent_id = str(getattr(item, "parent_folder_id", "") or "")
                    while parent_id:
                        matching_folders.add(parent_id)
                        parent = folders.get(parent_id)
                        parent_id = str(getattr(parent, "parent_folder_id", "") or "") if parent else ""
        for index, item in enumerate(items):
            parent_id = str(getattr(item, "parent_folder_id", "") or "")
            visited = ()
            while parent_id and parent_id not in visited:
                visited += (parent_id,)
                parent = folders.get(parent_id)
                if parent is None:
                    break
                if not bool(getattr(parent, "expanded", True)):
                    flags[index] = 0
                    break
                parent_id = str(getattr(parent, "parent_folder_id", "") or "")
            if query and flags[index]:
                haystack = " ".join((
                    str(getattr(item, "name", "") or ""),
                    str(getattr(item, "source_kind", "") or ""),
                    str(getattr(item, "source_key", "") or ""),
                )).casefold()
                layer_id = str(getattr(item, "layer_id", "") or "")
                if query not in haystack and layer_id not in matching_folders:
                    flags[index] = 0
        alphabetical, reverse = fbp_uilist_sort_options(context, "COMPOSITOR_LAYERS")
        order = list(range(len(items)))
        if alphabetical:
            order.sort(key=lambda i: natural_sort_key(" / ".join((
                str(getattr(items[i], "parent_folder_id", "") or ""),
                "0" if str(getattr(items[i], "row_type", "LAYER") or "LAYER") == "FOLDER" else "1",
                str(getattr(items[i], "name", "") or ""),
            ))))
        if reverse:
            order.reverse()
        return flags, order if order != list(range(len(items))) else []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        mark_ui_list_draw()
        if self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text='', icon='RENDERLAYERS')
            return
        row = layout.row(align=True)
        is_folder = str(getattr(item, 'row_type', 'LAYER') or 'LAYER') == 'FOLDER'
        parent_id = str(getattr(item, 'parent_folder_id', '') or '')
        compact = is_compact(context)
        if is_folder:
            row.prop(item, 'expanded', text='', icon='DISCLOSURE_TRI_DOWN' if bool(getattr(item, 'expanded', True)) else 'DISCLOSURE_TRI_RIGHT', emboss=False)
        elif parent_id:
            row.label(text='', icon='BLANK1')

        icon_kwargs = {'icon': 'FILE_FOLDER' if is_folder else 'RENDERLAYERS'}
        if not is_folder and str(getattr(item, 'source_kind', '') or '') == 'LAYER':
            source_id = str(getattr(item, 'source_key', '') or '')
            rig = next((getattr(layer_row, 'obj', None) for layer_row in getattr(context.scene, 'fbp_layers', ()) if str(getattr(getattr(layer_row, 'obj', None), 'fbp_compositor_source_id', '') or '') == source_id), None)
            icon_value = fbp_layer_tag_backend_icon_value(rig) if rig is not None else 0
            if icon_value:
                icon_kwargs = {'icon_value': icon_value}
        display_name = str(getattr(item, 'name', '') or ('Folder' if is_folder else 'Layer'))
        if is_folder:
            child_count = sum(1 for child in getattr(data, 'fbp_compositor_layers', ()) if str(getattr(child, 'parent_folder_id', '') or '') == str(getattr(item, 'layer_id', '') or ''))
            if child_count:
                display_name = f'{display_name} ({child_count})'

        visible = set(fbp_uilist_visible_columns(context, 'COMPOSITOR_LAYERS'))
        for key in fbp_uilist_icon_order(context, 'COMPOSITOR_LAYERS'):
            if key not in visible:
                continue
            if fbp_uilist_is_spacer(key):
                fbp_draw_uilist_spacer(row)
                continue
            if key == 'label':
                select = row.operator('fbp.compositor_select_row', text=_fbp_short_ui_name(display_name, 24 if compact else 32), emboss=False, depress=bool(getattr(item, 'selected', False)), **icon_kwargs)
                select.index = index
            elif key == 'compositor_visibility':
                row.prop(item, 'enabled', text='', icon='HIDE_OFF' if item.enabled else 'HIDE_ON', emboss=False)
            elif key == 'compositor_holdout':
                row.prop(item, 'holdout', text='', emboss=False, **ui_icon_kwargs('menu.holdout_plane', fallback='CLIPUV_HLT'))
            elif key == 'compositor_indirect' and not compact:
                row.prop(item, 'indirect_only', text='', icon='INDIRECT_ONLY_ON' if item.indirect_only else 'INDIRECT_ONLY_OFF', emboss=False)


class FBP_UL_CompositorEffects(UIList):
    """Ordered Blender 5.2 compositor effects for one managed View Layer."""

    bl_idname = "FBP_UL_CompositorEffects"

    def filter_items(self, context, data, propname):
        mark_ui_list_draw()
        items = getattr(data, propname, ())
        flags = [self.bitflag_filter_item] * len(items)
        query = fbp_uilist_filter_text(context, "COMPOSITOR_EFFECTS")
        if query:
            for index, item in enumerate(items):
                haystack = " ".join((
                    str(getattr(item, "effect_type", "") or "").replace('_', ' '),
                    str(getattr(item, "name", "") or ""),
                )).casefold()
                if query not in haystack:
                    flags[index] = 0
        alphabetical, reverse = fbp_uilist_sort_options(context, "COMPOSITOR_EFFECTS")
        order = list(range(len(items)))
        if alphabetical:
            order.sort(key=lambda i: natural_sort_key(str(getattr(items[i], "effect_type", "") or "")))
        if reverse:
            order.reverse()
        return flags, order if order != list(range(len(items))) else []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        mark_ui_list_draw()
        icons = {
            'GLOW': 'LIGHT_SUN', 'BLUR': 'MOD_SMOOTH', 'DEFOCUS': 'CAMERA_DATA',
            'COLOR_GRADE': 'COLOR', 'PIXELATE': 'ALIASED', 'VIGNETTE': 'SHADING_RENDERED',
            'UNSHARP_MASK': 'SHARPCURVE', 'TUNE_IMAGE': 'IMAGE_RGB_ALPHA',
            'FILM_GRAIN': 'RNDCURVE', 'CHROMATIC_ABERRATION': 'SEQ_CHROMA_SCOPE',
            'SEPIA': 'COLOR',
        }
        labels = {identifier: label for identifier, label, _description in FBP_COMPOSITOR_EFFECT_ITEMS}
        if self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text='', icon=icons.get(item.effect_type, 'NODE_COMPOSITING'))
            return
        row = layout.row(align=True)
        visible = set(fbp_uilist_visible_columns(context, 'COMPOSITOR_EFFECTS'))
        for key in fbp_uilist_icon_order(context, 'COMPOSITOR_EFFECTS'):
            if key not in visible:
                continue
            if fbp_uilist_is_spacer(key):
                fbp_draw_uilist_spacer(row)
                continue
            if key == 'label':
                select = row.operator(
                    'fbp.compositor_effect_select_row',
                    text=labels.get(item.effect_type, item.effect_type.replace('_', ' ').title()),
                    icon=icons.get(item.effect_type, 'NODE_COMPOSITING'),
                    emboss=False, depress=bool(getattr(item, 'selected', False)),
                )
                select.layer_id = str(getattr(data, 'layer_id', '') or '')
                select.index = index
            elif key == 'compositor_enabled':
                row.prop(item, 'enabled', text='', icon='CHECKBOX_HLT' if item.enabled else 'CHECKBOX_DEHLT', emboss=False)
            elif key == 'compositor_mix' and item.effect_mix < 0.999:
                row.label(text=f'{round(item.effect_mix * 100):d}%')
