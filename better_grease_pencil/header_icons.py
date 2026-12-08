"""Better Grease Pencil toggles on the right side of the 3D Viewport tool header.

Quick Shape and Flat Strokes each put one icon in the tool header. They sit on
the right, right after the header's spacer (before the icons other add-ons
append), where Blender keeps its own mode settings.

A header never wraps: what does not fit past its right edge is simply not
drawn. When the Viewport is too narrow for the tool settings on the left plus
the icons on the right, the icons are drawn first in the header instead, so
they never disappear.
"""

from __future__ import annotations

import bpy

from ._shared.errors import DATA_ERRORS

_PATCH_ORIGINALS = "_bgp_header_icons_originals"
_ITEMS = {}
# Width (in UI units, 20 px at Resolution Scale 1) that the tool settings on
# the left take in each mode, measured on Blender 5.3 with the widest common
# tools (Draw: Line and Polyline with Subdivisions and Thickness Profile).
# Wider viewports keep the icons on the right.
_LEFT_UNITS = {
    "PAINT_GREASE_PENCIL": 60.0,
    "SCULPT_GREASE_PENCIL": 44.0,
    "VERTEX_GREASE_PENCIL": 50.0,
    "WEIGHT_GREASE_PENCIL": 40.0,
}
# Draw brushes with fewer settings than the Draw brush.
_DRAW_BRUSH_UNITS = {"ERASE": 50.0, "FILL": 47.0}
# Draw primitives (Line, Polyline, Arc, Curve, Box, Circle) add Subdivisions
# and Thickness Profile.
_PRIMITIVE_UNITS = 64.0
_PRIMITIVE_PREFIXES = ("builtin.line", "builtin.polyline", "builtin.arc", "builtin.curve", "builtin.box", "builtin.circle")
# Edit Mode: material, the color strip (which grows with the selection's
# colors, see vertex_colors.header_strip_units) and the stroke tools.
_EDIT_BASE_UNITS = 16.0
_DEFAULT_LEFT_UNITS = 30.0
_ICON_UNITS = 1.5


def add(name, draw, order=0):
    """Draw ``draw(layout, context)`` in the tool header; lower ``order`` first."""
    _ITEMS[name] = (order, draw)
    _patch()


def remove(name):
    _ITEMS.pop(name, None)
    if not _ITEMS:
        _unpatch()


def _ui_unit(context):
    try:
        return 20.0 * float(context.preferences.system.ui_scale)
    except DATA_ERRORS:
        return 20.0


def fits_on_right(context, count, region_width=None):
    """Whether ``count`` icons fit on the right of the tool header."""
    if region_width is None:
        region = getattr(context, "region", None)
        try:
            region_width = float(region.width)
        except DATA_ERRORS:
            return True
    needed = left_units(context) + count * _ICON_UNITS
    return region_width / _ui_unit(context) >= needed


def left_units(context):
    """Estimated width of the tool settings left of the spacer, in UI units."""
    mode = str(getattr(context, "mode", "") or "")
    if mode == "EDIT_GREASE_PENCIL":
        try:
            from .vertex_colors import header_strip_units

            return _EDIT_BASE_UNITS + float(header_strip_units(context))
        except (ImportError,) + DATA_ERRORS:
            return 44.0
    if mode == "PAINT_GREASE_PENCIL":
        if _active_tool(context).startswith(_PRIMITIVE_PREFIXES):
            return _PRIMITIVE_UNITS
        try:
            brush_type = str(context.tool_settings.gpencil_paint.brush.gpencil_brush_type)
        except DATA_ERRORS:
            brush_type = ""
        return _DRAW_BRUSH_UNITS.get(brush_type, _LEFT_UNITS[mode])
    return _LEFT_UNITS.get(mode, _DEFAULT_LEFT_UNITS)


def _active_tool(context):
    try:
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
        return str(getattr(tool, "idname", "") or "")
    except DATA_ERRORS:
        return ""


def _draw_items(layout, context):
    drawn = 0
    for _order, draw in sorted(_ITEMS.values(), key=lambda item: item[0]):
        try:
            if draw(layout, context):
                drawn += 1
        except DATA_ERRORS:
            continue
    return drawn


def _visible_count(context):
    """How many icons would draw, without drawing them."""
    probe = _CountingLayout()
    return _draw_items(probe, context)


class _CountingLayout:
    """Stands in for a layout to count the icons that would be drawn."""

    def __getattr__(self, _name):
        return lambda *args, **kwargs: None


def _wants_right(self, context):
    region = getattr(context, "region", None)
    if getattr(region, "type", "TOOL_HEADER") != "TOOL_HEADER":
        return True
    count = _visible_count(context)
    return not count or fits_on_right(context, count)


def _tool_settings(self, context, *args, **kwargs):
    if not _wants_right(self, context):
        row = self.layout.row(align=False)
        _draw_items(row, context)
    return _original("draw_tool_settings")(self, context, *args, **kwargs)


def _mode_settings(self, context, *args, **kwargs):
    if _wants_right(self, context):
        row = self.layout.row(align=False)
        _draw_items(row, context)
    return _original("draw_mode_settings")(self, context, *args, **kwargs)


_WRAPPERS = {"draw_tool_settings": _tool_settings, "draw_mode_settings": _mode_settings}


def _header():
    return getattr(bpy.types, "VIEW3D_HT_tool_header", None)


def _original(name):
    originals = getattr(_header(), _PATCH_ORIGINALS, None) or {}
    return originals[name]


def _patch():
    header = _header()
    if header is None:
        return False
    originals = getattr(header, _PATCH_ORIGINALS, None)
    if originals is None:
        originals = {}
        for name in _WRAPPERS:
            current = getattr(header, name, None)
            if current is None:
                return False
            originals[name] = current
        setattr(header, _PATCH_ORIGINALS, originals)
    for name, wrapper in _WRAPPERS.items():
        # A reloaded copy of this module replaces the wrapper of the old one.
        setattr(header, name, wrapper)
    return True


def _unpatch():
    header = _header()
    originals = getattr(header, _PATCH_ORIGINALS, None) if header is not None else None
    if not originals:
        return
    for name, original in originals.items():
        setattr(header, name, original)
    delattr(header, _PATCH_ORIGINALS)


def is_patched():
    header = _header()
    return bool(header is not None and getattr(header, _PATCH_ORIGINALS, None))
