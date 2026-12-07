"""Better Image Editor preferences."""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from bpy.types import AddonPreferences

from ._shared import ADDON_PACKAGE
from ._shared.prefs import get_addon_preferences, import_settings


class BIE_AddonPreferences(AddonPreferences):
    bl_idname = ADDON_PACKAGE

    migrated_from_frame_by_plane: BoolProperty(
        name="Settings Imported",
        description="Quick Shape settings were copied from Frame By Plane once",
        default=False,
        options={'HIDDEN'},
    )
    image_editor_paint_bars: BoolProperty(
        name="Show Paint Bars",
        description=(
            "When an Image Editor switches to Paint, show its Tool Settings bar (brush selector, "
            "Size, Strength, pen pressure, Advanced, Stroke) and its toolbar (Paint, Erase, Fill...), "
            "as in Grease Pencil Draw Mode. Each editor is set once, so hiding them again is kept"
        ),
        default=True,
    )
    image_editor_layers_tab: BoolProperty(
        name="Open the Layers Tab",
        description=(
            "When an Image Editor switches to Paint, open its sidebar on the Layers tab (layer list, "
            "opacity and the composite of the visible layers). Each editor is set once, so closing it again is kept"
        ),
        default=True,
    )
    quick_shape_hold_time: FloatProperty(
        name="Quick Shape Hold Time",
        description="How long the pen must rest at the end of a stroke of the Quick Shape tool before it turns into a shape",
        default=0.4,
        min=0.1,
        max=3.0,
        step=5,
        precision=2,
        subtype='TIME_ABSOLUTE',
        unit='TIME_ABSOLUTE',
    )
    quick_shape_snap_angle: EnumProperty(
        name="Snap Angle",
        description="Angle steps used while Ctrl is held. Every step keeps horizontal, vertical and 45 degree lines",
        items=(
            ('5', "5°", "Snap the line every 5 degrees"),
            ('15', "15°", "Snap the line every 15 degrees"),
            ('22.5', "22.5°", "Snap the line every 22.5 degrees"),
            ('45', "45°", "Snap the line to horizontal, vertical and diagonals only"),
        ),
        default='15',
    )

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Paint", icon='TPAINT_HLT')
        row = box.row(align=True)
        row.prop(self, 'image_editor_paint_bars', toggle=True)
        row.prop(self, 'image_editor_layers_tab', toggle=True)
        box = layout.box()
        box.label(text="Shape tools", icon='IPO_LINEAR')
        row = box.row(align=True)
        row.prop(self, 'quick_shape_hold_time', text='Quick Shape Hold')
        row.prop(self, 'quick_shape_snap_angle', text='Ctrl')
        box = layout.box()
        box.label(text="Also in this add-on", icon='IMAGE')
        col = box.column(align=True)
        col.label(text="Paint layers with opacity, in the Layers tab of the Image Editor sidebar")
        col.label(text="Filters and Adjustments in the Image menu and the Layers tab")
        col.label(text="Erase tool and Randomize in the Image Editor Paint toolbar")
        col.label(text="Shape tools and Quick Shape in the Paint toolbar")
        col.label(text="Pixel selection: Copy, Cut, Paste, Duplicate, Move and Delete")


MIGRATED_PROPERTIES = {
    "quick_shape_hold_time": "gp_quick_shape_hold_time",
    "quick_shape_snap_angle": "gp_quick_shape_snap_angle",
}


def import_from_frame_by_plane() -> int:
    """Copy the Quick Shape timing and snap from Frame By Plane once."""
    return import_settings("frame_by_plane", MIGRATED_PROPERTIES, "migrated_from_frame_by_plane")


def quick_shape_settings(context=None):
    """(enabled, hold, snap, precision), the same tuple Better Grease Pencil uses."""
    preferences = get_addon_preferences(context)
    try:
        hold = float(getattr(preferences, "quick_shape_hold_time", 0.4))
    except (TypeError, ValueError):
        hold = 0.4
    try:
        snap = float(str(getattr(preferences, "quick_shape_snap_angle", "15") or "15"))
    except (TypeError, ValueError):
        snap = 15.0
    return True, min(max(hold, 0.1), 3.0), min(max(snap, 1.0), 90.0), 0.25


def register():
    bpy.utils.register_class(BIE_AddonPreferences)


def unregister():
    try:
        bpy.utils.unregister_class(BIE_AddonPreferences)
    except RuntimeError:
        pass
