"""Better Timeline preferences.

The Scrub Bar settings keep the names they had in Frame By Plane
(``gp_scrub_*``, ``playback_show_*``) so ``migrate_from_frame_by_plane`` can copy
a user's choices over the first time Better Timeline is enabled while Frame By
Plane is enabled too.
"""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty
from bpy.types import AddonPreferences

from ._shared import ADDON_PACKAGE
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn
from ._shared.prefs import find_addon_preferences, get_addon_preferences


def _redraw_cb(_self, context):
    try:
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
    except DATA_ERRORS:
        pass


def _shortcut_cb(_self, _context):
    from . import scrub_bar

    scrub_bar.refresh_keymaps()


def _playback_buttons_cb(_self, context):
    """Redraw the time editor headers after a Show Buttons switch."""
    try:
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type in {'DOPESHEET_EDITOR', 'GRAPH_EDITOR', 'NLA_EDITOR', 'SEQUENCE_EDITOR'}:
                    area.tag_redraw()
    except DATA_ERRORS:
        pass


class BTL_AddonPreferences(AddonPreferences):
    bl_idname = ADDON_PACKAGE

    migrated_from_frame_by_plane: BoolProperty(
        name="Settings Imported",
        description="Scrub Bar and playback settings were copied from Frame By Plane once",
        default=False,
        options={'HIDDEN'},
    )
    tab: EnumProperty(
        name="Section",
        items=(
            ('SCRUB', "Scrub Bar", "Scrub Bar placement, motion, bookmarks and look", 'TIME', 0),
            ('TIMELINES', "Timelines", "Link Timelines and playback buttons", 'ACTION', 1),
        ),
        default='SCRUB',
    )
    playback_show_jump_endpoints: BoolProperty(
        name="Jump to Start/End",
        description="Show the Jump to Endpoint buttons beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers",
        default=True,
        update=_playback_buttons_cb,
    )
    playback_show_jump_keyframes: BoolProperty(
        name="Jump to Prev/Next Keyframe",
        description="Show the Jump to Keyframe buttons beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers",
        default=False,
        update=_playback_buttons_cb,
    )
    playback_show_jump_delta: BoolProperty(
        name="Jump Time by Delta",
        description="Show the Jump Time by Delta buttons beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers. Jump Unit and Delta stay in this popover",
        default=False,
        update=_playback_buttons_cb,
    )
    playback_show_play_reverse: BoolProperty(
        name="Play Reverse",
        description="Show the Play Reverse button beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers",
        default=True,
        update=_playback_buttons_cb,
    )
    shortcut_gp_frame_scrub: BoolProperty(
        name="Hold < to Scrub",
        description="Hold < in any 3D View mode for momentary scrubbing. The Scrub Bar button in the Viewport header pins the bar",
        default=True,
        update=_shortcut_cb,
    )
    gp_scrub_max_range: IntProperty(
        name="Scrub Range",
        description="Total number of frames shown by the Scrub Bar before edge hold continues scrolling",
        default=50,
        min=1,
        max=240,
        update=_redraw_cb,
    )
    gp_scrub_position: EnumProperty(
        name="Position",
        description="Edge of the active Viewport where the Scrub Bar appears",
        items=(
            ('TOP', "North", "Horizontal slider at the top", 'TRIA_UP', 0),
            ('BOTTOM', "South", "Horizontal slider at the bottom", 'TRIA_DOWN', 1),
            ('LEFT', "West", "Vertical slider on the left", 'TRIA_LEFT', 2),
            ('RIGHT', "East", "Vertical slider on the right", 'TRIA_RIGHT', 3),
        ),
        default='LEFT',
        update=_redraw_cb,
    )
    gp_scrub_invert_vertical: BoolProperty(
        name="Invert Top and Bottom Frames",
        description="For vertical sliders, place earlier frames at the top and later frames at the bottom",
        default=False,
        update=_redraw_cb,
    )
    gp_scrub_sensitivity: FloatProperty(
        name="Sensitivity", description="Mouse movement multiplier", default=2.0, min=0.1, max=12.0,
        update=_redraw_cb,
    )
    gp_scrub_shift_factor: FloatProperty(
        name="Shift Slowdown", description="Sensitivity multiplier while Shift is held", default=0.2, min=0.02, max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_length_ratio: FloatProperty(
        name="Length", description="Slider length relative to the active Viewport", subtype='FACTOR', default=0.5, min=0.1, max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_edge_offset: FloatProperty(
        name="Edge Offset", description="Distance of the slider from the selected Viewport edge", default=240.0, min=8.0, max=240.0, subtype='PIXEL',
        update=_redraw_cb,
    )
    gp_scrub_mouse_magnet: BoolProperty(
        name="Mouse Magnet",
        description="While holding <, blend from relative sensitivity into exact cursor-to-frame mapping near the Scrub Bar; the persistent bar also follows the pointer",
        default=True,
        update=_redraw_cb,
    )
    gp_scrub_mouse_magnet_distance: FloatProperty(
        name="Precise Range",
        description="While holding <, the playhead follows the pointer exactly on the Scrub Bar and blends into relative scrubbing up to this distance from it",
        default=96.0,
        min=24.0,
        max=240.0,
        subtype='PIXEL',
        update=_redraw_cb,
    )
    gp_scrub_mouse_magnet_strength: FloatProperty(
        name="Magnet Strength",
        description="Strength of the gradual transition into direct cursor mapping outside the exact inner zone",
        subtype='FACTOR',
        default=1.0,
        min=0.0,
        max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_mouse_magnet_smoothing: FloatProperty(
        name="Magnet Smoothing",
        description="Transition speed used when the Scrub Bar attaches to or releases from the cursor",
        subtype='FACTOR',
        default=0.22,
        min=0.01,
        max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_return_to_start: BoolProperty(
        name="Return to Start Frame",
        description="After scrubbing with <, release it and the playhead glides back to the frame you started from",
        default=True,
        update=_redraw_cb,
    )
    gp_scrub_return_duration: FloatProperty(
        name="Return Time",
        description="Seconds the playhead takes to glide back to the start frame, including the bounce",
        default=0.45,
        min=0.05,
        max=1.5,
        subtype='TIME_ABSOLUTE',
        update=_redraw_cb,
    )
    gp_scrub_return_bounce: FloatProperty(
        name="Bounce",
        description="How far the playhead passes the start frame before settling, like a magnet snapping back. 0 lands without bouncing",
        subtype='FACTOR',
        default=0.1,
        min=0.0,
        max=0.5,
        update=_redraw_cb,
    )
    gp_scrub_tap_toggles: BoolProperty(
        name="Tap < Pins the Bar",
        description="A quick tap of < shows or hides the persistent Scrub Bar. Off: only the Scrub Bar button in the Viewport header pins it",
        default=False,
        update=_redraw_cb,
    )
    gp_scrub_distance_ramp: FloatProperty(
        name="Speed Ramp Distance",
        description="While holding <, the playhead follows the pointer exactly on the Scrub Bar and speeds up as the pointer moves away, reaching Far Speed at this distance beyond the Precise Range. 0 uses Far Speed right outside the Precise Range",
        default=320.0,
        min=0.0,
        max=2000.0,
        subtype='PIXEL',
        update=_redraw_cb,
    )
    gp_scrub_show_onion_handles: BoolProperty(
        name="Onion Range Handles",
        description="Show draggable before/after onion-skin ranges on the Scrub Bar using Blender or custom onion colors",
        default=True,
        update=_redraw_cb,
    )
    gp_scrub_show_bookmarks: BoolProperty(
        name="Bookmarks",
        description="Show Frame By Plane bookmarks on the Scrub Bar; bookmarks are stored as native Timeline markers",
        default=True,
        update=_redraw_cb,
    )
    gp_scrub_bookmark_color: FloatVectorProperty(
        name="Bookmark Color",
        description="Color used for Frame By Plane bookmarks on the Scrub Bar",
        subtype='COLOR_GAMMA',
        size=4,
        default=(0.95, 0.45, 0.08, 0.82),
        min=0.0,
        max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_bookmark_distance: FloatProperty(
        name="Bookmark Distance",
        description="Distance between the Scrub Bar axis and bookmark triangle",
        default=21.0,
        min=10.0,
        max=96.0,
        subtype='PIXEL',
        update=_redraw_cb,
    )
    gp_scrub_bookmark_triangle_scale: FloatProperty(
        name="Triangle Size",
        description="Scale of bookmark triangles",
        subtype='FACTOR',
        default=1.0,
        min=0.45,
        max=3.0,
        update=_redraw_cb,
    )
    gp_scrub_bookmark_stem_width: FloatProperty(
        name="Stem Thickness",
        description="Thickness of the line connecting a bookmark to the Scrub Bar",
        default=0.9,
        min=0.4,
        max=4.0,
        update=_redraw_cb,
    )
    gp_scrub_bookmark_label_scale: FloatProperty(
        name="Bookmark Label Size",
        description="Scale of bookmark names displayed beside selected or hovered bookmarks",
        subtype='FACTOR',
        default=1.0,
        min=0.6,
        max=2.5,
        update=_redraw_cb,
    )
    gp_scrub_bookmark_label_gap: FloatProperty(
        name="Label Distance",
        description="Distance between the bookmark triangle and its displayed name",
        default=5.0,
        min=0.0,
        max=32.0,
        subtype='PIXEL',
        update=_redraw_cb,
    )
    gp_scrub_tick_scale: FloatProperty(
        name="Tick Size", description="Scale of frame and second ticks", default=0.5, min=0.25, max=3.0,
        update=_redraw_cb,
    )
    gp_scrub_line_width: FloatProperty(
        name="Line Thickness",
        description="Thickness of the slider axis, ticks and keyframe borders",
        default=1.0,
        min=0.5,
        max=6.0,
        update=_redraw_cb,
    )
    gp_scrub_cursor_width: FloatProperty(
        name="Cursor Thickness", description="Thickness of the current-frame cursor connector", default=2.0, min=0.5, max=8.0,
        update=_redraw_cb,
    )
    gp_scrub_cursor_label_scale: FloatProperty(
        name="Cursor Label Size", description="Scale of the rounded current-frame number label", default=1.0, min=0.6, max=2.0,
        update=_redraw_cb,
    )
    gp_scrub_major_interval: IntProperty(
        name="Long Tick Interval", description="Draw a longer lower tick every N frames", default=10, min=2, max=100,
        update=_redraw_cb,
    )
    gp_scrub_micro_tick_length: FloatProperty(
        name="Frame Tick Length", description="Length of the small tick drawn for every frame", default=3.0, min=1.0, max=20.0,
        update=_redraw_cb,
    )
    gp_scrub_major_tick_length: FloatProperty(
        name="Long Tick Length", description="Length of the lower interval ticks", default=7.0, min=2.0, max=32.0,
        update=_redraw_cb,
    )
    gp_scrub_second_tick_length: FloatProperty(
        name="Second Tick Length", description="Half-length of ticks drawn across both sides at every scene second", default=11.0, min=3.0, max=48.0,
        update=_redraw_cb,
    )
    gp_scrub_cursor_color: FloatVectorProperty(
        name="Cursor Color", description="Color of the current-frame line and rounded number label", subtype='COLOR', size=3,
        default=(71 / 255, 114 / 255, 179 / 255), min=0.0, max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_cursor_text_color: FloatVectorProperty(
        name="Cursor Text Color", description="Text color inside the current-frame label", subtype='COLOR', size=3,
        default=(1.0, 1.0, 1.0), min=0.0, max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_line_color: FloatVectorProperty(
        name="Axis Color",
        description="Color of the free-floating scrub axis",
        subtype='COLOR',
        size=3,
        default=(0.0, 0.0, 0.0),
        min=0.0,
        max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_frame_tick_color: FloatVectorProperty(
        name="Frame Tick Color",
        description="RGBA color of the small tick drawn for every frame",
        subtype='COLOR',
        size=4,
        default=(0.0, 0.0, 0.0, 0.58),
        min=0.0,
        max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_major_tick_color: FloatVectorProperty(
        name="Long Tick Color",
        description="RGBA color of the configurable interval ticks",
        subtype='COLOR',
        size=4,
        default=(0.0, 0.0, 0.0, 1.0),
        min=0.0,
        max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_second_tick_color: FloatVectorProperty(
        name="Second Tick Color",
        description="RGBA color of the framerate-based second ticks",
        subtype='COLOR',
        size=4,
        default=(0.0, 0.0, 0.0, 1.0),
        min=0.0,
        max=1.0,
        update=_redraw_cb,
    )
    gp_scrub_text_color: FloatVectorProperty(
        name="Text Color",
        description="Color of frame numbers and the live snap status",
        subtype='COLOR',
        size=3,
        default=(0.0, 0.0, 0.0),
        min=0.0,
        max=1.0,
        update=_redraw_cb,
    )

    def draw(self, context):
        layout = self.layout
        layout.row().prop(self, "tab", expand=True)
        if self.tab == 'TIMELINES':
            self._draw_timelines(context, layout)
        else:
            self._draw_scrub(context, layout)

    def _draw_timelines(self, context, layout):
        box = layout.box()
        box.label(text="Link Timelines", icon='LINKED')
        wm = context.window_manager
        if hasattr(wm, "btl_link_timelines"):
            box.prop(wm, "btl_link_timelines", text="Link Every Timeline", toggle=True)
        box.label(text="Also in the header of every time editor (the chain icon).", icon='INFO')
        box = layout.box()
        box.label(text="Playback Buttons", icon='PLAY')
        col = box.column(heading="Show", align=True)
        col.use_property_split = True
        col.use_property_decorate = False
        col.prop(self, "playback_show_jump_endpoints", text="Jump to Endpoint")
        col.prop(self, "playback_show_jump_keyframes", text="Jump to Keyframe")
        col.prop(self, "playback_show_jump_delta", text="Jump by Delta")
        col.prop(self, "playback_show_play_reverse", text="Play Reverse")

    def _draw_scrub(self, context, layout):
        from .scrub_bar import is_scrub_preview_active

        def _row(parent):
            return parent.row(align=True)

        def hint_row(parent, text, icon='INFO'):
            parent.label(text=text, icon=icon)

        body = layout
        row = _row(body)
        row.prop(self, 'shortcut_gp_frame_scrub', text='Hold < to Scrub', toggle=True, icon='TIME')
        scrub_preview_active = bool(is_scrub_preview_active())

        preview_box = body.box()
        preview_box.label(text='Preview and Placement', icon='VIEW3D')
        row = _row(preview_box)
        row.operator(
            'btl.grease_pencil_scrub_preview',
            text='Hide Live Preview' if scrub_preview_active else 'Show Live Preview',
            icon='HIDE_OFF' if scrub_preview_active else 'HIDE_ON',
            depress=scrub_preview_active,
        )
        row.prop(self, 'gp_scrub_position', text='Position')
        row = _row(preview_box)
        row.prop(self, 'gp_scrub_max_range', text='Visible Frames')
        if self.gp_scrub_position in {'LEFT', 'RIGHT'}:
            row.prop(self, 'gp_scrub_invert_vertical', text='Invert Vertical', toggle=True)

        motion_box = body.box()
        motion_box.label(text='Scrubbing and Layout', icon='MOUSE_MOVE')
        row = _row(motion_box)
        row.prop(self, 'gp_scrub_return_to_start', text='Return to Start Frame', toggle=True, icon='LOOP_BACK')
        duration = row.row(align=True)
        duration.enabled = self.gp_scrub_return_to_start
        duration.prop(self, 'gp_scrub_return_duration', text='Return Time')
        duration.prop(self, 'gp_scrub_return_bounce', text='Bounce', slider=True)
        row.prop(self, 'gp_scrub_tap_toggles', text='Tap < Pins the Bar', toggle=True, icon='PINNED')
        row = _row(motion_box)
        row.prop(self, 'gp_scrub_sensitivity', text='Far Speed', slider=True)
        row.prop(self, 'gp_scrub_distance_ramp', text='Speed Ramp Distance')
        row.prop(self, 'gp_scrub_shift_factor', text='Shift Slowdown', slider=True)
        row = _row(motion_box)
        row.prop(self, 'gp_scrub_length_ratio', text='Length', slider=True)
        row.prop(self, 'gp_scrub_edge_offset', text='Edge Offset')
        row = _row(motion_box)
        row.prop(self, 'gp_scrub_mouse_magnet_distance', text='Precise Range')
        hint_row(motion_box, 'Hold <: exact on the Scrub Bar, faster the further the pointer moves away. Release to glide back.', icon='TIME')

        onion_box = body.box()
        onion_box.label(text='Onion Skin Interface', icon='ONIONSKIN_ON')
        row = _row(onion_box)
        row.prop(self, 'gp_scrub_show_onion_handles', text='Range Handles', toggle=True)

        bookmark_box = body.box()
        bookmark_box.label(text='Bookmarks', icon='BOOKMARKS')
        row = _row(bookmark_box)
        row.prop(self, 'gp_scrub_show_bookmarks', text='Show', toggle=True)
        bookmark_controls = bookmark_box.column(align=False)
        bookmark_controls.enabled = self.gp_scrub_show_bookmarks
        row = _row(bookmark_controls)
        row.prop(self, 'gp_scrub_bookmark_distance', text='Distance')
        row.prop(self, 'gp_scrub_bookmark_triangle_scale', text='Triangle', slider=True)
        row.prop(self, 'gp_scrub_bookmark_stem_width', text='Stem', slider=True)
        row = _row(bookmark_controls)
        row.prop(self, 'gp_scrub_bookmark_label_scale', text='Label Size', slider=True)
        row.prop(self, 'gp_scrub_bookmark_label_gap', text='Label Distance')

        appearance_box = body.box()
        appearance_box.label(text='Timeline Appearance', icon='COLOR')
        row = _row(appearance_box)
        row.prop(self, 'gp_scrub_tick_scale', text='Tick Scale', slider=True)
        row.prop(self, 'gp_scrub_line_width', text='Line', slider=True)
        row.prop(self, 'gp_scrub_major_interval', text='Long Tick Every')
        row = _row(appearance_box)
        row.prop(self, 'gp_scrub_micro_tick_length', text='Frame Tick')
        row.prop(self, 'gp_scrub_major_tick_length', text='Long Tick')
        row.prop(self, 'gp_scrub_second_tick_length', text='Second Tick')
        row = _row(appearance_box)
        row.prop(self, 'gp_scrub_cursor_width', text='Cursor', slider=True)
        row.prop(self, 'gp_scrub_cursor_label_scale', text='Cursor Label', slider=True)
        row = _row(appearance_box)
        row.prop(self, 'gp_scrub_cursor_color', text='Cursor Color')
        row.prop(self, 'gp_scrub_cursor_text_color', text='Cursor Text')
        row = _row(appearance_box)
        row.prop(self, 'gp_scrub_line_color', text='Line')
        row.prop(self, 'gp_scrub_text_color', text='Text')
        row = _row(appearance_box)
        row.prop(self, 'gp_scrub_frame_tick_color', text='Frame Tick')
        row.prop(self, 'gp_scrub_major_tick_color', text='Long Tick')
        row.prop(self, 'gp_scrub_second_tick_color', text='Second Tick')
        row = _row(appearance_box)
        row.prop(self, 'gp_scrub_bookmark_color', text='Bookmark')
        hint_row(appearance_box, 'Hold < to scrub · header button pins the bar · A bookmark · Shift+D duplicate · G move · X delete.', icon='TIME')


MIGRATED_PROPERTIES = tuple(
    name for name in BTL_AddonPreferences.__annotations__
    if name.startswith(("gp_scrub_", "playback_show_")) or name == "shortcut_gp_frame_scrub"
)


def _stored_value(source, name):
    """Read one setting from Frame By Plane's preferences, ``None`` when absent.

    Python cannot read add-on preferences that the add-on no longer defines,
    so Frame By Plane keeps these properties (hidden) until users had a release
    to move over.
    """
    try:
        if name not in type(source).bl_rna.properties:
            return None
        return getattr(source, name)
    except DATA_ERRORS:
        return None


def migrate_from_frame_by_plane() -> int:
    """Copy the user's Scrub Bar and playback settings from Frame By Plane once."""
    preferences = get_addon_preferences()
    if preferences is None or preferences.migrated_from_frame_by_plane:
        return 0
    source = find_addon_preferences("frame_by_plane")
    if source is None:
        return 0
    copied = 0
    for name in MIGRATED_PROPERTIES:
        value = _stored_value(source, name)
        if value is None:
            continue
        rna = preferences.bl_rna.properties[name]
        try:
            if rna.type == 'ENUM' and isinstance(value, int):
                items = [item.identifier for item in rna.enum_items]
                value = items[value] if 0 <= value < len(items) else rna.default
            elif getattr(rna, "array_length", 0):
                value = tuple(value)
            setattr(preferences, name, value)
            copied += 1
        except DATA_ERRORS + (IndexError,) as exc:
            warn(f"Could not import the Frame By Plane setting {name}", exc)
    preferences.migrated_from_frame_by_plane = True
    return copied


def register():
    bpy.utils.register_class(BTL_AddonPreferences)


def unregister():
    try:
        bpy.utils.unregister_class(BTL_AddonPreferences)
    except RuntimeError:
        pass
