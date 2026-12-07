"""Better Grease Pencil preferences.

The Quick Shape settings keep their Frame By Plane names so they can be
imported once from Frame By Plane (see ``import_from_frame_by_plane``).
"""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from bpy.types import AddonPreferences

from ._shared import ADDON_PACKAGE
from ._shared.prefs import import_settings


def _canvas_keymaps_cb(_self, _context):
    from . import canvas_tools

    canvas_tools.refresh_keymaps()


class BGP_AddonPreferences(AddonPreferences):
    bl_idname = ADDON_PACKAGE

    migrated_from_frame_by_plane: BoolProperty(
        name="Settings Imported",
        description="Quick Shape settings were copied from Frame By Plane once",
        default=False,
        options={'HIDDEN'},
    )
    canvas_rotate_enabled: BoolProperty(
        name="Rotate Canvas",
        description="Ctrl+Alt and the middle mouse button turn the 3D Viewport like a sheet of paper",
        default=True,
        update=_canvas_keymaps_cb,
    )
    layer_navigator_enabled: BoolProperty(
        name="Layer Navigator",
        description="Hold Y in Draw, Edit and Sculpt mode to pick the active layer from a list under the cursor; a quick tap still opens the Active Layer menu",
        default=True,
        update=_canvas_keymaps_cb,
    )
    gp_quick_shape_enabled: BoolProperty(
        name="Quick Shape",
        description="With the Grease Pencil Draw brush, draw a line, an arc, an ellipse or a rectangle and keep the pen still at its end: within the first 10 seconds of the stroke it turns into a clean shape that follows the cursor until release. The mouse wheel sets the number of points, the precision key slows the shape down and Ctrl snaps it",
        default=True,
    )
    gp_quick_shape_hold_time: FloatProperty(
        name="Quick Shape Hold Time",
        description="How long the pen must rest at the end of a straight stroke before it turns into a line",
        default=0.4,
        min=0.1,
        max=3.0,
        step=5,
        precision=2,
        subtype='TIME_ABSOLUTE',
        unit='TIME_ABSOLUTE',
    )
    gp_quick_shape_snap_angle: EnumProperty(
        name="Quick Shape Snap Angle",
        description="Angle steps used while Ctrl is held. Every step keeps horizontal, vertical and 45 degree lines",
        items=(
            ('5', "5°", "Snap the line every 5 degrees"),
            ('15', "15°", "Snap the line every 15 degrees"),
            ('22.5', "22.5°", "Snap the line every 22.5 degrees"),
            ('45', "45°", "Snap the line to horizontal, vertical and diagonals only"),
        ),
        default='15',
    )
    gp_quick_shape_precision_key: EnumProperty(
        name="Quick Shape Precision Key",
        description="Key that slows the shape down while it follows the cursor",
        items=(
            ('ALT', "Alt", "Hold Alt for slower, precise movement. Shift keeps its native use and never shows the stabilizer string over the shape"),
            ('SHIFT', "Shift", "Hold Shift for slower, precise movement. Blender also shows the red stabilizer string while Shift is held"),
        ),
        default='SHIFT',
    )
    gp_quick_shape_precision: FloatProperty(
        name="Quick Shape Precision",
        description="Share of the cursor movement applied to the shape while the precision key is held. Lower values move the shape more slowly",
        default=0.25,
        min=0.02,
        max=1.0,
        subtype='FACTOR',
    )

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Quick Shape", icon='IPO_LINEAR')
        row = box.row(align=True)
        row.prop(self, 'gp_quick_shape_enabled', text='Quick Shape', toggle=True, icon='IPO_LINEAR')
        sub = row.row(align=True)
        sub.enabled = self.gp_quick_shape_enabled
        sub.prop(self, 'gp_quick_shape_hold_time', text='Hold')
        sub.prop(self, 'gp_quick_shape_precision_key', text='')
        sub.prop(self, 'gp_quick_shape_precision', text='Precision', slider=True)
        sub.prop(self, 'gp_quick_shape_snap_angle', text='Ctrl')
        box.label(text="Rest the pen at the end of a line, arc, ellipse or rectangle to get a clean shape.", icon='INFO')
        box = layout.box()
        box.label(text="Canvas", icon='VIEW_CAMERA')
        row = box.row(align=True)
        row.prop(self, 'canvas_rotate_enabled', toggle=True, icon='DRIVER_ROTATIONAL_DIFFERENCE')
        row.prop(self, 'layer_navigator_enabled', toggle=True, icon='OUTLINER_DATA_GP_LAYER')
        col = box.column(align=True)
        col.label(text="Ctrl+Alt+Middle Mouse turns the view; Shift snaps to 15°. View > Reset Canvas Rotation.", icon='INFO')
        col.label(text="Hold Y over the Viewport, release over a layer to make it active.", icon='BLANK1')
        box = layout.box()
        box.label(text="Also in this add-on", icon='GREASEPENCIL')
        col = box.column(align=True)
        col.label(text="Shape tools and Shape Gizmo in the Draw mode toolbar")
        col.label(text="Round Corners: Ctrl+B in Edit Mode")
        col.label(text="Separate Stroke and Fill colors (N panel > Grease Pencil)")
        col.label(text="Flat Strokes and Clipping Masks in the layer list")


MIGRATED_PROPERTIES = tuple(name for name in BGP_AddonPreferences.__annotations__ if name.startswith("gp_quick_shape_"))


def import_from_frame_by_plane() -> int:
    """Copy the user's Quick Shape settings from Frame By Plane once."""
    return import_settings("frame_by_plane", MIGRATED_PROPERTIES, "migrated_from_frame_by_plane")


def register():
    bpy.utils.register_class(BGP_AddonPreferences)


def unregister():
    try:
        bpy.utils.unregister_class(BGP_AddonPreferences)
    except RuntimeError:
        pass
