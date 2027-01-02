"""Retouch Layers panel (3D View and Image Editor sidebars) and its preview.

A UI List, top to bottom like the Grease Pencil layer list: thumbnail of the
drawing on the current frame, mask thumbnail, name, then Clipping Mask, mask,
visibility and lock. The original drawing is always the bottom row.

While retouching, the Image Editor shows the layer being painted. A draw
handler paints the whole stack over it (layers below, the painted layer with
its mask, opacity and clipping, layers above), so the original drawing never
disappears from view and a new layer shows as transparent over it.
"""

from __future__ import annotations

import os

import bpy
import bpy.utils.previews as bpy_previews

from . import paint_layers as pl
from .registration import register_classes, unregister_classes


_PREVIEWS = {"collection": None, "keys": []}
_PREVIEW_LIMIT = 256
_DRAW_HANDLERS = []
_SHADER = {"shader": None, "failed": False}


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


def _clip_icon(active):
    try:
        from .ui_icons import clipping_mask_icon_kwargs
        return clipping_mask_icon_kwargs(active)
    except ImportError:
        return {"icon": 'CLIPUV_HLT' if active else 'CLIPUV_DEHLT'}


def _thumb_target(layout, path, *, index, target, selected, fallback):
    """Thumbnail that chooses what the brush paints (layer pixels or mask)."""
    icon = _thumbnail(path)
    kwargs = {"icon_value": icon} if icon else {"icon": fallback}
    op = layout.operator("fbp.paint_layer_target", text="", emboss=selected, depress=selected, **kwargs)
    op.index = index
    op.target = target


class FBP_UL_PaintLayers(bpy.types.UIList):
    """Retouch layers, top first; the original drawing is the last row."""

    bl_idname = "FBP_UL_paint_layers"

    def draw_item(self, context, layout, data, item, icon, active_data, active_property, index=0, flt_flag=0):
        rig = data
        basename = pl.current_drawing(rig)
        source_directory, _files = pl.rig_sequence(rig)
        layers_dir = pl.layers_dir_for(source_directory) if source_directory else ""
        is_active = index == rig.fbp_paint_layers_index
        target = pl._target_layer(rig)[1] if is_active else ""
        row = layout.row(align=True)
        if item.is_original:
            path = os.path.join(source_directory, basename) if basename and source_directory else ""
            thumb = _thumbnail(path)
            if thumb:
                row.label(text="", icon_value=thumb)
            else:
                row.label(text="", icon='IMAGE_DATA')
            if item.has_mask:
                mask_path = pl.original_mask_file(layers_dir, basename) if basename else ""
                _thumb_target(row, mask_path, index=index, target='ORIGINAL_MASK',
                              selected=target == 'ORIGINAL_MASK', fallback='MOD_MASK')
            # The folder on disk keeps its name; the row reads like the rest
            # of the English interface (and is translated with it).
            row.label(text="Original")
            icons = row.row(align=True)
            icons.alignment = 'RIGHT'
            blank = icons.row(align=True)
            blank.enabled = False
            blank.label(text="", **_clip_icon(False))
            if item.has_mask:
                icons.prop(item, "mask_enabled", text="", emboss=False,
                           icon='MOD_MASK' if item.mask_enabled else 'MATPLANE')
            else:
                icons.label(text="", icon='BLANK1')
            icons.label(text="", icon='HIDE_OFF')
            icons.label(text="", icon='LOCKED')
            return

        path = pl.layer_file(layers_dir, item.folder, basename) if basename and layers_dir else ""
        _thumb_target(row, path, index=index, target='LAYER',
                      selected=target == 'LAYER', fallback='TEXTURE')
        if item.has_mask:
            mask_path = pl.layer_file(layers_dir, item.folder, basename, mask=True) if basename and layers_dir else ""
            _thumb_target(row, mask_path, index=index, target='MASK',
                          selected=target == 'MASK', fallback='MOD_MASK')
        name = row.row(align=True)
        name.active = item.visible
        name.prop(item, "name", text="", emboss=False)
        icons = row.row(align=True)
        icons.alignment = 'RIGHT'
        icons.prop(item, "clip", text="", emboss=False, **_clip_icon(item.clip))
        if item.has_mask:
            icons.prop(item, "mask_enabled", text="", emboss=False,
                       icon='MOD_MASK' if item.mask_enabled else 'MATPLANE')
        else:
            icons.label(text="", icon='BLANK1')
        icons.prop(item, "visible", text="", emboss=False, icon='HIDE_OFF' if item.visible else 'HIDE_ON')
        icons.prop(item, "locked", text="", emboss=False, icon='LOCKED' if item.locked else 'UNLOCKED')


def draw_layers_panel(layout, context):
    rig = pl._context_rig(context)
    if rig is None:
        layout.label(text="Select a Frame By Plane layer", icon='INFO')
        layout.label(text="or show its image sequence here", icon='BLANK1')
        return
    source_directory, _files = pl.rig_sequence(rig)
    if not source_directory:
        layout.label(text="Needs an image sequence from one folder", icon='INFO')
        return
    if (
        rig.get("fbp_paint_layers_synced_dir", "") != pl.layers_dir_for(source_directory)
        or pl.original_item(rig) is None
    ):
        pl.request_sync(rig.name)
        layout.label(text=f"Reading {pl.LAYERS_DIRNAME}...", icon='TIME')
        return
    active = pl.session_active(rig)
    row = layout.row(align=True)
    row.operator(
        "fbp.paint_layers_edit",
        text="Finish Retouch" if active else "Retouch",
        icon='CHECKMARK' if active else 'BRUSH_DATA',
        depress=active,
    )
    row.operator("fbp.paint_layers_refresh", text="", icon='FILE_REFRESH')

    if pl.unsaved_count():
        warning = layout.column(align=True)
        warning.alert = True
        warning.label(text=f"{pl.unsaved_count()} drawing(s) not saved: check the disk,", icon='ERROR')
        warning.label(text="then save the file before closing Blender", icon='BLANK1')

    basename = pl.current_drawing(rig)
    info = layout.row()
    info.enabled = False
    info.label(text=basename or "Blank frame: nothing to retouch",
               icon='IMAGE_DATA' if basename else 'GHOST_DISABLED')

    row = layout.row()
    row.template_list(
        "FBP_UL_paint_layers", "", rig, "fbp_paint_layers", rig, "fbp_paint_layers_index",
        rows=4, sort_lock=True,
    )
    side = row.column(align=True)
    side.operator("fbp.paint_layer_add", text="", icon='ADD')
    side.operator("fbp.paint_layer_remove", text="", icon='REMOVE')
    side.separator()
    item = pl.active_item(rig)
    has_mask = bool(item is not None and item.has_mask)
    op = side.operator("fbp.paint_layer_mask", text="", icon='X' if has_mask else 'MOD_MASK')
    op.enable = not has_mask
    side.separator()
    side.operator("fbp.paint_layer_move", text="", icon='TRIA_UP').direction = 'UP'
    side.operator("fbp.paint_layer_move", text="", icon='TRIA_DOWN').direction = 'DOWN'

    if item is not None and not item.is_original:
        layout.prop(item, "opacity", slider=True)
    target = pl._target_layer(rig)[1]
    if active and target in {'MASK', 'ORIGINAL_MASK'}:
        hint = layout.row()
        hint.enabled = False
        hint.label(text="Mask: black hides, white shows", icon='INFO')
    elif item is not None and item.is_original and not item.has_mask:
        hint = layout.row()
        hint.enabled = False
        hint.label(text="Mask the original to hide pixels", icon='INFO')


class FBP_PT_PaintLayers3D(bpy.types.Panel):
    """Always shown: with no image sequence layer selected it says what to pick."""

    bl_label = "Retouch Layers"
    bl_idname = "FBP_PT_paint_layers_3d"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Frame By Plane"
    bl_order = 5

    def draw(self, context):
        draw_layers_panel(self.layout, context)


class FBP_PT_PaintLayersImage(bpy.types.Panel):
    """Image Editor sidebar, Image tab, in every mode (View, Paint, Mask)."""

    bl_label = "Retouch Layers"
    bl_idname = "FBP_PT_paint_layers_image"
    bl_space_type = 'IMAGE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "Image"

    def draw(self, context):
        draw_layers_panel(self.layout, context)


# ---------------------------------------------------------------------------
# Image Editor preview of the whole stack while retouching
# ---------------------------------------------------------------------------

_VERTEX = """
void main()
{
  uv = texco;
  gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0);
}
"""

_FRAGMENT = """
vec3 to_display(vec3 c)
{
  c = clamp(c, 0.0, 1.0);
  return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}

vec4 layer(sampler2D tex)
{
  vec4 v = texture(tex, uv);
  return vec4(to_display(v.rgb), v.a);
}

void main()
{
  float cell = mod(floor(gl_FragCoord.x / 8.0) + floor(gl_FragCoord.y / 8.0), 2.0);
  vec3 color = mix(vec3(0.20), vec3(0.28), cell);
  if ((flags & 1) != 0) {
    vec4 b = layer(below);
    color = mix(color, b.rgb, b.a);
  }
  vec4 c = layer(content);
  float a = c.a * opacity;
  if ((flags & 2) != 0) {
    vec4 m = layer(mask);
    a *= 1.0 - m.a * (1.0 - m.r);
  }
  if ((flags & 4) != 0) {
    a *= layer(clip).r;
  }
  color = mix(color, c.rgb, a);
  vec4 t = layer(above);
  color = mix(color, t.rgb, t.a);
  fragColor = vec4(color, 1.0);
}
"""


def _shader():
    if _SHADER["shader"] is not None or _SHADER["failed"]:
        return _SHADER["shader"]
    try:
        import gpu
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4', "ModelViewProjectionMatrix")
        info.push_constant('INT', "flags")
        info.push_constant('FLOAT', "opacity")
        for slot, name in enumerate(("below", "content", "mask", "clip", "above")):
            info.sampler(slot, 'FLOAT_2D', name)
        interface = gpu.types.GPUStageInterfaceInfo("fbp_paint_layers_iface")
        interface.smooth('VEC2', "uv")
        info.vertex_in(0, 'VEC2', "pos")
        info.vertex_in(1, 'VEC2', "texco")
        info.vertex_out(interface)
        info.fragment_out(0, 'VEC4', "fragColor")
        info.vertex_source(_VERTEX)
        info.fragment_source(_FRAGMENT)
        _SHADER["shader"] = gpu.shader.create_from_info(info)
    except Exception as exc:
        _SHADER["failed"] = True
        pl._warn("Retouch preview shader unavailable in the Image Editor", exc)
    return _SHADER["shader"]


def session_preview_textures():
    """GPU textures and settings of the drawing being retouched, or ``None``."""
    if not pl._SESSION:
        return None
    images = pl._SESSION.get("images") or {}
    if "content" not in images or "above" not in images:
        return None
    import gpu
    textures = {}
    for key in ("below", "content", "mask", "clip", "above"):
        image = bpy.data.images.get(images[key]) if key in images else None
        if image is not None:
            textures[key] = gpu.texture.from_image(image)
    rig = pl.session_rig()
    opacity = 1.0
    item, target = pl._target_layer(rig) if rig is not None else (None, "")
    if item is not None:
        opacity = float(item.opacity) if item.visible else 0.0
    flags = (1 if "below" in textures else 0) | (2 if "mask" in textures else 0) | (4 if "clip" in textures else 0)
    return {"textures": textures, "flags": flags, "opacity": opacity}


def draw_session_preview(matrix, preview=None):
    """Draw the merged stack over the unit square (the image) with ``matrix``."""
    preview = preview or session_preview_textures()
    shader = _shader()
    if preview is None or shader is None:
        return False
    import gpu
    from gpu_extras.batch import batch_for_shader
    batch = batch_for_shader(
        shader, 'TRI_FAN',
        {"pos": ((0, 0), (1, 0), (1, 1), (0, 1)), "texco": ((0, 0), (1, 0), (1, 1), (0, 1))},
    )
    textures = preview["textures"]
    shader.bind()
    shader.uniform_float("ModelViewProjectionMatrix", matrix)
    shader.uniform_int("flags", preview["flags"])
    shader.uniform_float("opacity", preview["opacity"])
    fallback = textures["content"]
    for name in ("below", "content", "mask", "clip", "above"):
        shader.uniform_sampler(name, textures.get(name, fallback))
    gpu.state.blend_set('NONE')
    batch.draw(shader)
    return True


def _image_editor_draw():
    try:
        space = bpy.context.space_data
        image = getattr(space, "image", None)
        if image is None or not image.get("fbp_paint_layers_temp"):
            return
        import gpu
        draw_session_preview(gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix())
    except Exception as exc:
        pl._warn("Retouch preview could not draw", exc)


classes = (FBP_UL_PaintLayers, FBP_PT_PaintLayers3D, FBP_PT_PaintLayersImage)


def register():
    if bool(getattr(bpy.app, "background", False)):
        return
    register_classes(classes)
    _DRAW_HANDLERS.append(
        bpy.types.SpaceImageEditor.draw_handler_add(_image_editor_draw, (), 'WINDOW', 'POST_VIEW')
    )


def unregister():
    if bool(getattr(bpy.app, "background", False)):
        return
    for handler in _DRAW_HANDLERS:
        try:
            bpy.types.SpaceImageEditor.draw_handler_remove(handler, 'WINDOW')
        except (ValueError, RuntimeError):
            pass
    _DRAW_HANDLERS.clear()
    _SHADER["shader"] = None
    _SHADER["failed"] = False
    unregister_classes(classes)
    collection = _PREVIEWS.get("collection")
    if collection is not None:
        bpy_previews.remove(collection)
    _PREVIEWS["collection"] = None
    _PREVIEWS["keys"].clear()
