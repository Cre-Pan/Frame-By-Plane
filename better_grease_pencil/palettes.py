"""Import and export palettes (GIMP .gpl, Lospec .hex) in Draw and Vertex Paint mode.

Buttons under the palette of the Tool settings (Color > Palette) and of
Vertex Paint. See ``_shared/palette_files.py``.
"""

from __future__ import annotations

import bpy

from ._shared import palette_files


def _settings(context):
    tool_settings = getattr(context, "tool_settings", None)
    if tool_settings is None:
        return None
    mode = getattr(context, "mode", "")
    if mode == "PAINT_GREASE_PENCIL":
        return tool_settings.gpencil_paint
    if mode == "VERTEX_GREASE_PENCIL":
        return tool_settings.gpencil_vertex_paint
    return None


ImportPalette, ExportPalette = palette_files.make_operators("bgp", _settings)


def draw_palette_buttons(self, context):
    if _settings(context) is not None:
        palette_files.draw_buttons(self.layout, ImportPalette, ExportPalette)


_PANELS = ("VIEW3D_PT_tools_grease_pencil_v3_brush_mix_palette", "VIEW3D_PT_tools_grease_pencil_brush_vertex_palette")


def register():
    bpy.utils.register_class(ImportPalette)
    bpy.utils.register_class(ExportPalette)
    for name in _PANELS:
        panel = getattr(bpy.types, name, None)
        if panel is not None:
            panel.append(draw_palette_buttons)


def unregister():
    for name in _PANELS:
        panel = getattr(bpy.types, name, None)
        if panel is not None:
            try:
                panel.remove(draw_palette_buttons)
            except (ValueError, RuntimeError):
                pass
    for cls in (ExportPalette, ImportPalette):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
