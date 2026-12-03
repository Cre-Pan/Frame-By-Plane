"""Layers panel for retouch layers, in the 3D View and Image Editor sidebars.

Top to bottom like an image editor: every layer shows the drawing of the
current frame as a thumbnail, its mask thumbnail, visibility, lock and the
clipping indent. Clicking a thumbnail chooses what the brush paints.
"""

from __future__ import annotations

import os

import bpy
import bpy.utils.previews as bpy_previews

from . import paint_layers as pl
from .registration import register_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS


_PREVIEWS = {"collection": None, "keys": []}
_PREVIEW_LIMIT = 256


def _thumbnail(path):
    """Icon id of a small preview of ``path`` (0 when the file is missing)."""
    if not path:
        return 0
    try:
        stat = os.stat(path)
    except OSError:
        return 0
    collection = _PREVIEWS["collection"]
    if collection is None:
        collection = bpy_previews.new()
        _PREVIEWS["collection"] = collection
    key = f"{path}|{stat.st_mtime_ns}|{stat.st_size}"
    if key not in collection:
        if len(_PREVIEWS["keys"]) >= _PREVIEW_LIMIT:
            collection.clear()
            _PREVIEWS["keys"].clear()
        try:
            collection.load(key, path, 'IMAGE')
        except (KeyError, RuntimeError, OSError):
            return 0
        _PREVIEWS["keys"].append(key)
    try:
        return int(collection[key].icon_id)
    except (KeyError, RuntimeError):
        return 0


def _thumb_button(layout, icon_path, *, index, target, selected, fallback):
    icon = _thumbnail(icon_path)
    sub = layout.column(align=True)
    sub.scale_x = 1.35
    sub.scale_y = 1.9
    if icon:
        op = sub.operator("fbp.paint_layer_target", text="", icon_value=icon, depress=selected)
    else:
        op = sub.operator("fbp.paint_layer_target", text="", icon=fallback, depress=selected)
    op.index = index
    op.target = target


def draw_layers_panel(layout, context):
    rig = pl._context_rig(context)
    if rig is None:
        layout.label(text="Select a Frame By Plane layer", icon='INFO')
        return
    source_directory, _files = pl.rig_sequence(rig)
    if not source_directory:
        layout.label(text="Needs an image sequence from one folder", icon='INFO')
        return
    if rig.get("fbp_paint_layers_synced_dir", "") != pl.layers_dir_for(source_directory):
        pl.request_sync(rig.name)
        layout.label(text=f"Reading {pl.LAYERS_DIRNAME}...", icon='TIME')
        return
    active = pl.session_active(rig)
    row = layout.row(align=True)
    row.scale_y = 1.4
    row.operator(
        "fbp.paint_layers_edit",
        text="Finish Retouch" if active else "Retouch",
        icon='CHECKMARK' if active else 'BRUSH_DATA',
        depress=active,
    )
    row.operator("fbp.paint_layers_refresh", text="", icon='FILE_REFRESH')

    basename = pl.current_drawing(rig)
    info = layout.row()
    info.enabled = False
    info.label(text=basename or "Blank frame: nothing to retouch", icon='IMAGE_DATA' if basename else 'GHOST_DISABLED')

    layers_dir = pl.layers_dir_for(source_directory)
    target = rig.fbp_paint_target
    box = layout.column(align=True)
    for index, item in enumerate(rig.fbp_paint_layers):
        is_active = index == rig.fbp_paint_layers_index
        container = box.box() if is_active else box
        row = container.row(align=True)
        if item.clip:
            row.label(text="", icon='BLANK1')
            row.label(text="", icon='DECORATE_LINKED')
        row.prop(item, "visible", text="", emboss=False, icon='HIDE_OFF' if item.visible else 'HIDE_ON')
        layer_path = pl.layer_file(layers_dir, item.folder, basename) if basename else ""
        _thumb_button(
            row, layer_path, index=index, target='LAYER',
            selected=is_active and target == 'LAYER', fallback='TEXTURE',
        )
        if item.has_mask:
            mask_path = pl.layer_file(layers_dir, item.folder, basename, mask=True) if basename else ""
            _thumb_button(
                row, mask_path, index=index, target='MASK',
                selected=is_active and target == 'MASK', fallback='MOD_MASK',
            )
        name = row.column()
        name.scale_y = 1.9
        name.active = item.visible
        name.prop(item, "name", text="", emboss=False)
        side = row.column(align=True)
        side.scale_y = 0.95
        side.prop(item, "locked", text="", emboss=False, icon='LOCKED' if item.locked else 'UNLOCKED')
        if item.has_mask:
            side.prop(item, "mask_enabled", text="", emboss=False, icon='MOD_MASK' if item.mask_enabled else 'MATPLANE')
        else:
            side.label(text="", icon='BLANK1')

    # The original drawing: always at the bottom and never painted directly.
    original = box.box() if target == 'ORIGINAL_MASK' else box
    row = original.row(align=True)
    row.label(text="", icon='LOCKED')
    original_path = os.path.join(source_directory, basename) if basename else ""
    icon = _thumbnail(original_path)
    thumb = row.column()
    thumb.scale_x = 1.35
    thumb.scale_y = 1.9
    if icon:
        thumb.label(text="", icon_value=icon)
    else:
        thumb.label(text="", icon='IMAGE_DATA')
    if rig.fbp_paint_original_mask:
        _thumb_button(
            row, pl.original_mask_file(layers_dir, basename) if basename else "", index=-1,
            target='ORIGINAL_MASK', selected=target == 'ORIGINAL_MASK', fallback='MOD_MASK',
        )
    name = row.column()
    name.scale_y = 1.9
    name.label(text=pl.ORIGINAL_DIRNAME)
    side = row.column(align=True)
    side.scale_y = 0.95
    if rig.fbp_paint_original_mask:
        side.prop(rig, "fbp_paint_original_mask_enabled", text="", emboss=False,
                  icon='MOD_MASK' if rig.fbp_paint_original_mask_enabled else 'MATPLANE')
    else:
        op = side.operator("fbp.paint_layer_mask", text="", icon='MOD_MASK', emboss=False)
        op.original = True
        op.enable = True

    tools = layout.row(align=True)
    tools.operator("fbp.paint_layer_add", text="", icon='ADD')
    tools.operator("fbp.paint_layer_remove", text="", icon='REMOVE')
    tools.separator()
    tools.operator("fbp.paint_layer_move", text="", icon='TRIA_UP').direction = 'UP'
    tools.operator("fbp.paint_layer_move", text="", icon='TRIA_DOWN').direction = 'DOWN'
    tools.separator()
    if 0 <= rig.fbp_paint_layers_index < len(rig.fbp_paint_layers):
        item = rig.fbp_paint_layers[rig.fbp_paint_layers_index]
        tools.prop(item, "clip", text="", icon='DECORATE_LINKED', toggle=True)
        op = tools.operator(
            "fbp.paint_layer_mask", text="",
            icon='X' if item.has_mask else 'MOD_MASK',
        )
        op.enable = not item.has_mask
        layout.prop(item, "opacity", slider=True)
    elif target == 'ORIGINAL_MASK' and rig.fbp_paint_original_mask:
        op = tools.operator("fbp.paint_layer_mask", text="", icon='X')
        op.original = True
        op.enable = False

    if active and target in {'MASK', 'ORIGINAL_MASK'}:
        hint = layout.row()
        hint.enabled = False
        hint.label(text="Mask: black hides, white shows", icon='INFO')


class FBP_PT_PaintLayers3D(bpy.types.Panel):
    bl_label = "Retouch Layers"
    bl_idname = "FBP_PT_paint_layers_3d"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Frame By Plane"
    bl_order = 5

    @classmethod
    def poll(cls, context):
        if pl.session_active():
            return True
        try:
            rig = pl._context_rig(context)
            return rig is not None and bool(pl.rig_sequence(rig)[0])
        except FBP_DATA_ERRORS:
            return False

    def draw(self, context):
        draw_layers_panel(self.layout, context)


class FBP_PT_PaintLayersImage(bpy.types.Panel):
    bl_label = "Retouch Layers"
    bl_idname = "FBP_PT_paint_layers_image"
    bl_space_type = 'IMAGE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "Frame By Plane"

    @classmethod
    def poll(cls, context):
        return FBP_PT_PaintLayers3D.poll(context)

    def draw(self, context):
        draw_layers_panel(self.layout, context)


classes = (FBP_PT_PaintLayers3D, FBP_PT_PaintLayersImage)


def register():
    if bool(getattr(bpy.app, "background", False)):
        return
    register_classes(classes)


def unregister():
    if bool(getattr(bpy.app, "background", False)):
        return
    unregister_classes(classes)
    collection = _PREVIEWS.get("collection")
    if collection is not None:
        bpy_previews.remove(collection)
    _PREVIEWS["collection"] = None
    _PREVIEWS["keys"].clear()
