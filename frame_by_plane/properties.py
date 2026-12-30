"""Scene, Object, Collection and add-on preference properties."""

import importlib
import sys

import bpy
from types import SimpleNamespace
from bpy.props import (
    StringProperty, IntProperty, BoolProperty, FloatProperty, FloatVectorProperty,
    CollectionProperty, PointerProperty, EnumProperty
)
from bpy.types import PropertyGroup, AddonPreferences
from .i18n import FBP_LANGUAGE_ITEMS, update_interface_language_cb
from .constants import (
    COLLECTION_COLOR_ENUM_ITEMS, FBP_LAYER_BLEND_MODE_ITEMS,
    FBP_LTS_TARGET_VERSION, fbp_icon,
)
from .matrix_presets import ASCII_ATLAS_COLUMNS, ASCII_TEXT_GLYPH_LIMIT, ascii_enum_items
from .ui_icons import custom_icon_generation, layer_custom_icon_value, ui_icon, ui_icon_kwargs
from .ui_style import adaptive_row, configure_layout, hint_row, section_gap, section_header
from .shortcut_runtime import (
    alt_shortcut_label,
    primary_shortcut_label,
    refresh_all_shortcuts,
)

from .storage_keys import fbp_effect_storage_key
from . import fbp_index as _fbp_index
from .registration import register_classes, unregister_classes, unregister_type_properties
from .interface_preferences import (
    clear_interface_preferences_cache,
    fbp_get_addon_preferences,
)
from .preference_application import (
    fbp_apply_preferences_to_scene,
    fbp_mark_scenes_preferences_initialized,
)
from .runtime import (
    FBP_DATA_ERRORS,
    fbp_undo_guard_active,
    fbp_is_silent_property_update,
    fbp_set_rna_property_silent,
    fbp_warn,
    fbp_obj_runtime_token,
    fbp_obj_matches_runtime_token,
    fbp_request_redraw,
)


# Exact RNA ownership registry for this module.  Keep it across in-place Python
# reloads so properties removed from a newer source generation can still be
# retired during the next unregister instead of leaking on bpy.types.
_FBP_REGISTERED_TYPE_PROPERTIES = globals().get(
    "_FBP_REGISTERED_TYPE_PROPERTIES", {}
)
if not isinstance(_FBP_REGISTERED_TYPE_PROPERTIES, dict):
    _FBP_REGISTERED_TYPE_PROPERTIES = {}


def _fbp_rna_property_name(value):
    """Return a safe exact RNA identifier for reload-time ownership data."""
    try:
        return "" if value is None else str(value).strip()
    except FBP_DATA_ERRORS:
        return ""


def _fbp_normalize_rna_registry(value):
    if isinstance(value, (dict, tuple, list, set, frozenset)):
        values = tuple(value)
    else:
        return {}
    normalized = {}
    for raw_name in values:
        name = _fbp_rna_property_name(raw_name)
        if name:
            normalized[name] = None
    return normalized


for _owner_name in ("Scene", "Collection", "Object"):
    _FBP_REGISTERED_TYPE_PROPERTIES[_owner_name] = _fbp_normalize_rna_registry(
        _FBP_REGISTERED_TYPE_PROPERTIES.get(_owner_name, {})
    )


class _FBPTrackedRNAOwner:
    """Delegate RNA assignments while recording exact module ownership.

    Direct ``bpy.types`` assignments are convenient but offer no ownership
    metadata.  The previous teardown scanned every ``fbp_*`` attribute and
    could therefore delete unrelated properties.  These proxies preserve the
    familiar assignment syntax while making partial registration transactional.
    """

    __slots__ = ("_owner", "_owner_name")

    def __init__(self, owner, owner_name):
        object.__setattr__(self, "_owner", owner)
        object.__setattr__(
            self, "_owner_name", _fbp_rna_property_name(owner_name)
        )

    def assign(self, name, definition):
        property_name = _fbp_rna_property_name(name)
        if not property_name:
            raise AttributeError("RNA property name cannot be empty")
        definition = _fbp_bind_effect_setting_update(property_name, definition)
        registry = _FBP_REGISTERED_TYPE_PROPERTIES.setdefault(
            self._owner_name, {}
        )
        # Record before delegating: if Blender rejects a stale or partially
        # registered descriptor, rollback still knows the exact name to remove.
        registry[property_name] = None
        setattr(self._owner, property_name, definition)
        return definition

    def __setattr__(self, name, definition):
        self.assign(name, definition)


class _FBPEffectSettingUpdate:
    """Placeholder for ``update=``: the effect-setting callback of this property.

    Every effect setting needs the same queued update, bound to its effect and
    to its own property name. ``_effect_setting('GLASS')`` in a declaration is
    replaced, when the property is registered, by that callback, so the name
    is written once (on the property itself) instead of in a separate table.
    """

    __slots__ = ("effect_id",)

    def __init__(self, effect_id):
        self.effect_id = effect_id


def _effect_setting(effect_id):
    return _FBPEffectSettingUpdate(effect_id)


def _fbp_bind_effect_setting_update(property_name, definition):
    keywords = getattr(definition, "keywords", None)
    marker = keywords.get("update") if isinstance(keywords, dict) else None
    if not isinstance(marker, _FBPEffectSettingUpdate):
        return definition
    return definition.function(**{
        **keywords,
        "update": _make_effect_update_callback(marker.effect_id, property_name),
    })


_FBP_SCENE_RNA = _FBPTrackedRNAOwner(bpy.types.Scene, "Scene")
_FBP_COLLECTION_RNA = _FBPTrackedRNAOwner(bpy.types.Collection, "Collection")
_FBP_OBJECT_RNA = _FBPTrackedRNAOwner(bpy.types.Object, "Object")
_FBP_POSE_BONE_RNA = _FBPTrackedRNAOwner(bpy.types.PoseBone, "PoseBone")


CAMERA_RATIO_ITEMS = [
    ('CUSTOM',       "Custom",         "Use the custom render resolution", fbp_icon("PREFERENCES"), 0),
    ('4_3',          "4:3",            "1920x1440 classic animation and TV format", fbp_icon("IMAGE_DATA"), 1),
    ('3_4',          "3:4 Vertical",   "1440x1920 vertical classic format", fbp_icon("FILE_IMAGE"), 2),
    ('HD_16_9',      "HD 16:9",        "1920x1080 horizontal HD format", fbp_icon("IMAGE_DATA"), 3),
    ('UHD_4K',       "4K UHD",         "3840x2160 horizontal 4K format", fbp_icon("RENDER_RESULT"), 4),
    ('STORY_9_16',   "Story 9:16",     "1080x1920 vertical social/story format", fbp_icon("FILE_IMAGE"), 5),
    ('1_1',          "Square 1:1",     "2000x2000 square format", fbp_icon("MESH_PLANE"), 6),
    ('5_4',          "5:4",            "2000x1600 classic monitor/print ratio", fbp_icon("IMAGE_DATA"), 7),
    ('16_10',        "16:10",          "1920x1200 widescreen workspace ratio", fbp_icon("IMAGE_DATA"), 8),
    ('PHOTO_3_2',    "Photo 3:2",      "3000x2000 photographic ratio", fbp_icon("FILE_IMAGE"), 9),
    ('PHOTO_2_3',    "Photo 2:3",      "2000x3000 vertical photographic ratio", fbp_icon("FILE_IMAGE"), 10),
    ('CINEMA_185',   "Cinema 1.85:1",  "1850x1000 cinema ratio", fbp_icon("CAMERA_DATA"), 11),
    ('CINEMA_239',   "Cinema 2.39:1",  "2390x1000 widescreen cinema ratio", fbp_icon("CAMERA_DATA"), 12),
    ('TWO_1',        "2:1",            "2000x1000 wide format", fbp_icon("CAMERA_DATA"), 13),
    ('ULTRAWIDE_21_9', "21:9",         "2520x1080 ultrawide format", fbp_icon("CAMERA_DATA"), 14),
    ('A4_LANDSCAPE', "A4 Landscape",  "2480x1754 paper ratio", fbp_icon("FILE_IMAGE"), 15),
    ('A4_PORTRAIT',  "A4 Portrait",   "1754x2480 paper ratio", fbp_icon("FILE_IMAGE"), 16),
]

CAMERA_PROJECTION_ITEMS = [
    ('PERSP', "Perspective", "Create a perspective camera and fit planes using their distance from the camera", 'VIEW_PERSPECTIVE', 0),
    ('ORTHO', "Orthographic", "Create an orthographic camera and fit planes using the camera orthographic scale", 'VIEW_ORTHO', 1),
]

PLAYBACK_ITEMS = [
    ('NONE', "One Shot", "Play once", fbp_icon("FORWARD"), 0),
    ('REPEAT', "Loop", "Repeat forever", fbp_icon("FILE_REFRESH"), 1),
    ('PINGPONG', "Ping-Pong", "Play forward and backward", fbp_icon("UV_SYNC_SELECT"), 2),
]

PLANE_START_FRAME_MODE_ITEMS = (
    ('PLAYHEAD', "Timeline Cursor", "Start new planes at the current timeline cursor, matching the existing Frame By Plane behavior", fbp_icon("PIVOT_CURSOR"), 0),
    ('TIMELINE_START', "Timeline Start", "Start new planes at the Scene start frame", fbp_icon("PREV_KEYFRAME"), 1),
)

RENDER_FILENAME_MODE_ITEMS = (
    ('NATIVE', "Native Pattern", "Use Blender's native output filename pattern exactly"),
    ('COMPOSE', "Name Builder", "Compose the filename from document, prefix, letter, number, suffix and frame tokens"),
)

RENDER_NAME_SOURCE_ITEMS = (
    ('DOCUMENT', "Document Name", "Use the current .blend filename without its extension", 'FILE_BLEND', 0),
    ('CUSTOM', "Custom Name", "Use a custom base filename", fbp_icon("FONT_DATA"), 1),
    ('NONE', "No Base Name", "Build the filename only from the optional tokens", fbp_icon("X"), 2),
)

RENDER_SEPARATOR_ITEMS = (
    # Labels are live examples so the choice reads at a glance; the stored
    # identifiers and numbers are unchanged so saved files keep their value.
    ('NONE', "None", "Join filename parts without a separator", 4),
    ('DASH', "[ - ]  Scene - Test", "Separate filename parts with a spaced dash", 0),
    ('UNDERSCORE', "[_]  Scene_Test", "Separate filename parts with underscores", 1),
    ('SPACE', "[ ]  Scene Test", "Separate filename parts with spaces", 3),
    ('HYPHEN', "[-]  Scene-Test", "Separate filename parts with hyphens", 2),
)

RENDER_FOLDER_BUILDER_MODE_ITEMS = (
    ('SELECT', "Select Folder", "Write directly into a folder selected in the file browser"),
    ('GENERATE', "Generate Folder", "Build a named folder inside the Frame By Plane project folder"),
)

RENDER_FOLDER_TAG_ITEMS = (
    ('NONE', "None", "Do not append a production tag"),
    ('TEST', "TEST", "Append TEST to the generated folder name"),
    ('ANIM', "ANIM", "Append ANIM to the generated folder name"),
    ('FINAL', "FINAL", "Append FINAL to the generated folder name"),
    ('PREV', "PREV", "Append PREV to the generated folder name"),
)

RENDER_TOKEN_MODE_ITEMS = (
    ('NONE', "None", "Do not add a letter or fixed number token"),
    ('LETTER', "Letter", "Add the custom starting letter"),
    ('NUMBER', "Number", "Add the custom starting number"),
    ('LETTER_NUMBER', "Both", "Add the custom starting letter followed by the number"),
)

RENDER_TOKEN_POSITION_ITEMS = (
    ('BEFORE', "Before", "Place the letter/number token before Prefix"),
    ('AFTER', "After", "Place the letter/number token after Suffix"),
)

RENDER_OUTPUT_KIND_ITEMS = (
    ('IMAGES', "Images", "Render the selected still-image format or image sequence"),
    ('VIDEO', "Video", "Render PNG frames safely in background, then create an MP4 automatically with FFmpeg"),
)

RENDER_FRAME_POSITION_ITEMS = (
    ('BEFORE_SUFFIX', "Frame Before Suffix", "Place the frame number immediately before the suffix"),
    ('AFTER_SUFFIX', "Frame After Suffix", "Place the frame number at the end of the filename"),
)

RENDER_FOLDER_MODE_ITEMS = (
    ('ROOT', "Selected Folder", "Write directly into the selected output folder", fbp_icon("FILE_FOLDER"), 0),
    ('TEST', "TEST Number", "Create a numbered TEST folder, optionally with a suffix", fbp_icon("FILE_REFRESH"), 1),
    ('FINAL', "FINAL", "Create a FINAL folder, optionally with a suffix", fbp_icon("FILE_TICK"), 2),
    ('CUSTOM', "Custom Folder", "Create a named subfolder inside the selected output folder", fbp_icon("PREFERENCES"), 3),
)


def _render_section_toggle_cb(show_property):
    """Section switch: off folds the section, on opens it, then updates the path."""
    def update(self, context):
        used = bool(getattr(self, show_property.replace("fbp_render_show_", "fbp_render_use_"), True))
        try:
            if bool(getattr(self, show_property, used)) != used:
                setattr(self, show_property, used)
        except (AttributeError, TypeError, ValueError):
            pass
        update_render_output_path_cb(self, context)
    return update


_RENDER_DATE_STYLE_CACHE = []


def _render_date_style_items(_self, _context):
    """Date styles labelled with today's date (kept alive for Blender)."""
    try:
        from .render_output import fbp_render_date_text
        examples = {style: fbp_render_date_text(style) for style in ('NUMERIC', 'TEXT', 'COMPACT')}
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        examples = {'NUMERIC': "24.11.2026", 'TEXT': "24 Nov 2026", 'COMPACT': "24-11-26"}
    items = [
        ('NUMERIC', f"Numeric  ({examples['NUMERIC']})", "Day, month and full year with dots", 0),
        ('TEXT', f"Extended  ({examples['TEXT']})", "Day, short month name and full year", 1),
        ('COMPACT', f"Compact  ({examples['COMPACT']})", "Day, month and two-digit year", 2),
    ]
    _RENDER_DATE_STYLE_CACHE[:] = items
    return _RENDER_DATE_STYLE_CACHE


def update_render_output_path_cb(self, _context):
    """Push FBP output controls to Blender's native render filepath."""
    if fbp_is_silent_property_update(self) or fbp_undo_guard_active():
        return
    try:
        from .render_output import fbp_sync_native_render_path
        fbp_sync_native_render_path(self)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not update Blender render output path", exc)

FBP_COLOR_TAG_ITEM_LABELS = (
    ('NONE', "None / Default", "Default plane icon; no color tag", 0),
    ('COLOR_01', "Red", "Red plane tag", 1),
    ('COLOR_02', "Orange", "Orange plane tag", 2),
    ('COLOR_03', "Yellow", "Yellow plane tag", 3),
    ('COLOR_04', "Green", "Green plane tag", 4),
    ('COLOR_05', "Cyan", "Cyan plane tag", 5),
    ('COLOR_06', "Purple", "Purple plane tag", 6),
    ('COLOR_07', "Magenta", "Magenta plane tag", 7),
)
_FBP_COLOR_TAG_ITEM_CACHE = {}


def _fbp_color_tag_backend_hint(owner):
    """Best-effort backend hint for color-tag dropdown preview icons."""
    try:
        if bool(getattr(owner, 'fbp_is_drawing_plane', False)):
            return 'CUTOUT'
        if bool(getattr(owner, 'fbp_is_color_plane', False)):
            mode = str(getattr(owner, 'fbp_color_plane_mode', 'SOLID') or 'SOLID').upper()
            return {
                'GRADIENT': 'PROCEDURAL_GRADIENT',
                'HOLDOUT': 'PROCEDURAL_HOLDOUT',
            }.get(mode, 'PROCEDURAL_COLOR')
    except FBP_DATA_ERRORS:
        pass
    try:
        explicit = str(owner.get('fbp_backend_type', '') or '').upper()
        if explicit:
            return explicit
    except FBP_DATA_ERRORS:
        pass
    return 'NATIVE_IMAGE'


def fbp_color_tag_enum_items(owner, _context):
    """Color tags with custom plane-type previews where Blender supports it."""
    backend = _fbp_color_tag_backend_hint(owner)
    cache_key = (str(backend or 'NATIVE_IMAGE').upper(), custom_icon_generation())
    cached = _FBP_COLOR_TAG_ITEM_CACHE.get(cache_key)
    if cached is not None:
        return cached
    items = []
    for identifier, label, description, number in FBP_COLOR_TAG_ITEM_LABELS:
        icon_value = 0
        try:
            icon_value = int(layer_custom_icon_value(cache_key[0], identifier, inactive=False) or 0)
        except Exception:
            icon_value = 0
        if icon_value:
            items.append((identifier, label, description, icon_value, number))
        else:
            fallback_icon = fbp_icon('STRIP_COLOR_09') if identifier == 'NONE' else fbp_icon(f'STRIP_{identifier}')
            items.append((identifier, label, description, fallback_icon, number))
    if len(_FBP_COLOR_TAG_ITEM_CACHE) > 32:
        _FBP_COLOR_TAG_ITEM_CACHE.clear()
    _FBP_COLOR_TAG_ITEM_CACHE[cache_key] = tuple(items)
    return _FBP_COLOR_TAG_ITEM_CACHE[cache_key]


ALPHA_RENDER_METHOD_ITEMS = [
    ('AUTO', "Auto — Depth Safe", "Use depth-safe Dithered alpha for Frame By Plane materials while preserving image and layer transparency", fbp_icon("ANTIALIASED"), 0),
    ('DITHERED', "Dithered", "Use Dithered alpha rendering for transparent Frame By Plane materials. Recommended for Eevee depth of field, motion blur and depth passes", fbp_icon("ANTIALIASED"), 1),
    ('BLENDED', "Blended", "Use smooth blended transparency. This can produce incomplete depth information in Eevee and may limit depth of field", fbp_icon("IMAGE_ALPHA"), 2),
    ('OPAQUE', "Opaque", "Ignore image and layer alpha in the shader so transparent pixels no longer reveal layers behind the plane", fbp_icon("MATERIAL"), 3),
]

GP_FILL_SOLVER_ITEMS = [
    ('DELAUNAY', "Delaunay", "Use Blender 5.2's geometry-based fill solver with native gap detection", fbp_icon("MESH_DATA"), 0),
    ('PIXEL', "Pixel", "Use Blender's pixel-based Grease Pencil fill solver", fbp_icon("ALIASED"), 1),
]

GP_CURVE_TYPE_ITEMS = [
    ('POLY', "Polyline", "Create direct point-to-point Grease Pencil curves; recommended for masks and frame-by-frame drawing", fbp_icon("IPO_LINEAR"), 0),
    ('CATMULL_ROM', "Catmull-Rom", "Create smooth interpolating Grease Pencil curves using Blender 5.2", fbp_icon("IPO_EASE_IN_OUT"), 1),
    ('BEZIER', "Bézier", "Create editable Bézier Grease Pencil curves using Blender 5.2", fbp_icon("IPO_BEZIER"), 2),
    ('NURBS', "NURBS", "Create smooth NURBS Grease Pencil curves using Blender 5.2", fbp_icon("CURVE_NCURVE"), 3),
]

SCENE_PLAYBACK_LOOP_MODE_ITEMS = [
    ('INFINITE', "Infinite", "Loop continuously from the end frame back to the start frame", fbp_icon("FILE_REFRESH"), 0),
    ('STOP_END_FRAME', "Stop at End", "Stop playback on the final frame", fbp_icon("PAUSE"), 1),
    ('STOP_START_FRAME', "Return to Start", "Return to the first frame and stop", fbp_icon("REW"), 2),
    ('RESTORE', "Restore Frame", "Stop on the frame where playback started", fbp_icon("RECOVER_LAST"), 3),
    ('BOUNCE', "Bounce", "Reverse playback direction at the range boundaries", fbp_icon("ARROW_LEFTRIGHT"), 4),
]

ANISOTROPIC_FILTER_ITEMS = [
    ('FILTER_0', "Off", "Disable anisotropic texture filtering", fbp_icon("ALIASED"), 0),
    ('FILTER_2', "2×", "Use two anisotropic samples", fbp_icon("ANTIALIASED"), 1),
    ('FILTER_4', "4×", "Use four anisotropic samples", fbp_icon("ANTIALIASED"), 2),
    ('FILTER_8', "8×", "Use eight anisotropic samples for sharper image planes at oblique angles", fbp_icon("ANTIALIASED"), 3),
    ('FILTER_16', "16×", "Use sixteen anisotropic samples for maximum texture sharpness", fbp_icon("ANTIALIASED"), 4),
]

INTERPOLATION_ITEMS = [
    ('Closest', "Pixel", "Sharp edges and pixel-art filtering", fbp_icon("ALIASED"), 0),
    ('Linear', "Smooth", "Bilinear image filtering", fbp_icon("ANTIALIASED"), 1),
]

RIG_SHAPE_ITEMS = [
    ('DEFAULT', "Rectangle", "Rectangle matching the visible plane; a square with Perfect Shape", fbp_icon("MESH_PLANE"), 0),
    ('CIRCLE', "Circle", "Circular control, useful for suns, heads and round assets", fbp_icon("MESH_CIRCLE"), 2),
    ('TRIANGLE', "Triangle", "Triangular control resting on a flat bottom edge", fbp_icon("MESH_CONE"), 9),
    ('POLYGON', "Polygon", "Regular polygon control; choose how many sides", fbp_icon("MESH_GRID"), 8),
    ('ALPHA', "Alpha Outline", "Follow the visible pixels of the image instead of its rectangle", fbp_icon("IMAGE_ALPHA"), 7),
    ('CUSTOM', "Custom", "Edit and keep the control-rig mesh itself (Legacy wire)", fbp_icon("TOOL_SETTINGS"), 6),
]

RIG_STYLE_ITEMS = [
    ('DIGITAL', "Digital", "Selected layers show a transform box in the rig shape, with handles to move, scale and rotate. No wire is drawn", fbp_icon("SELECT_SET"), 0),
    ('LEGACY', "Legacy", "The rig shape is a coloured wire, always visible, that selects the layer when clicked", fbp_icon("MESH_DATA"), 1),
]

# Shapes of earlier versions, stored as their enum values: Rectangle (1) is
# the same wire as Default; Diamond, Hexagon and Octagon became Polygon.
RIG_SHAPE_LEGACY_VALUES = {1: ('DEFAULT', 0), 3: ('POLYGON', 4), 4: ('POLYGON', 6), 5: ('POLYGON', 8)}

RIG_SHAPE_ALPHA_STYLE_ITEMS = [
    ('PIXEL', "Pixel", "Stepped outline along the image pixels", fbp_icon("ALIASED"), 0),
    ('SMOOTH', "Smooth", "Curved outline around the image that keeps sharp corners sharp", fbp_icon("ANTIALIASED"), 1),
]


ORIENTATION_ITEMS = [
    ('HORIZ', "Horizontal", "Generate planes parallel to the ground", fbp_icon("AXIS_TOP"), 0),
    ('VERT', "Vertical", "Generate standing planes facing the camera", fbp_icon("AXIS_FRONT"), 1),
]

CREATION_MODE_ITEMS = [
    ('SINGLE', "Single Plane", "Create one Frame By Plane layer from a still image or numbered image sequence.", fbp_icon("IMAGE_DATA"), 0),
    ('VIDEO', "Video Plane", "Create one Frame By Plane rig from a supported video/movie file while keeping the source linked to disk.", fbp_icon("FILE_MOVIE"), 1),
    ('MULTI', "Multiplane", "Open Multiplane Setup to organize multiple stills, sequences, videos and folder collections before generating depth-spaced layers for parallax animation.", fbp_icon("RENDERLAYERS"), 2),
    ('CUTOUT', "Cutout Plane", "Create one lightweight Cutout Plane whose ordered drawing library can be switched or keyframed for mouths, poses, expressions and replacement animation.", fbp_icon("MESH_DATA"), 3),
    ('COLOR', "Color Plane", "Create a camera-ratio procedural plane with an editable solid RGBA color, optional emission shading and no external image dependency.", fbp_icon("IMAGE"), 4),
    ('GRADIENT', "Gradient Plane", "Create a camera-ratio plane with an editable linear or radial ColorRamp, alpha mode and local mapping controls.", fbp_icon("NODE_TEXTURE"), 5),
    ('HOLDOUT', "Holdout Plane", "Create an alpha-aware Holdout Plane for masking and compositing while preserving Frame By Plane layer controls and camera fitting.", fbp_icon("GHOST_DISABLED"), 6),
]

COLOR_PLANE_TYPE_ITEMS = [
    ('CUSTOM', "Color", "Create a custom solid color camera-ratio plane", fbp_icon("IMAGE"), 0),
    ('GRADIENT', "Gradient", "Create an editable ColorRamp gradient plane for vignettes, fades and in-camera masks", fbp_icon("NODE_TEXTURE"), 1),
    ('HOLDOUT', "Holdout", "Create a holdout mask plane for compositing", fbp_icon("GHOST_DISABLED"), 2),
]

COLOR_PLANE_PRESET_ITEMS = [
    ('CUSTOM', "Custom", "Use the manually chosen color", fbp_icon("MESH_PLANE"), 0),
    ('BLACK', "Black", "Pure black", fbp_icon("COLORSET_20_VEC"), 1),
    ('WHITE', "White", "Pure white", fbp_icon("SNAP_FACE"), 2),
    ('MIDDLE_GREY', "Middle Grey", "50% grey", fbp_icon("STRIP_COLOR_09"), 3),
    ('GREENSCREEN', "Greenscreen", "Chroma green", fbp_icon("STRIP_COLOR_04"), 4),
    ('BLUE', "Blue", "#6697FFFF", fbp_icon("STRIP_COLOR_05"), 5),
    ('PURPLE', "Purple", "#9450F3FF", fbp_icon("STRIP_COLOR_06"), 6),
    ('ROSE', "Rose", "Rose / pink", fbp_icon("STRIP_COLOR_07"), 7),
    ('YELLOW', "Yellow", "#FFB300FF", fbp_icon("STRIP_COLOR_02"), 8),
    ('ORANGE', "Orange", "#FF7900FF", fbp_icon("STRIP_COLOR_02"), 9),
    ('RED', "Red", "Basic red", fbp_icon("STRIP_COLOR_01"), 10),
]

GRADIENT_MODE_ITEMS = [
    ('LINEAR', "Linear", "Linear gradient from one side of the plane to the other", fbp_icon("ARROW_LEFTRIGHT"), 0),
    ('CENTER', "Radial", "Centered radial gradient useful for vignettes", fbp_icon("EMPTY_ARROWS"), 1),
]

GRADIENT_KIND_ITEMS = [
    ('COLOR', "Color to Color", "Blend from Color A to Color B with full opacity", fbp_icon("COLOR"), 0),
    ('ALPHA', "Transparent to Visible", "Fade from transparent to the selected visible color", fbp_icon("IMAGE_ALPHA"), 1),
]

SHIFT_A_MENU_POSITION_ITEMS = [
    ('TOP', "Top", "Show Frame By Plane at the top of the main Shift+A list", 'TRIA_UP', 0),
    ('IMAGE', "Image", "Show Frame By Plane inside Blender's Shift+A > Image submenu", 'IMAGE_DATA', 1),
    ('BOTTOM', "Bottom", "Show Frame By Plane at the bottom of the main Shift+A list", 'TRIA_DOWN', 2),
]

UILIST_ICON_PRESET_ITEMS = [
    ('FULL', "Full", "Show all supported Layer and Effect UI List icons", fbp_icon("HIDE_OFF"), 0),
    ('ESSENTIAL', "Essential", "Keep the most useful visibility, clipping, lock and selection controls", fbp_icon("CHECKMARK"), 1),
    ('MINIMAL', "Minimal", "Reduce UI Lists to names and core visibility/selection controls", fbp_icon("HIDE_ON"), 2),
    ('CUSTOM', "Custom", "Choose each optional UI List icon independently", fbp_icon("PREFERENCES"), 3),
]

EFFECTS_VIEW_ITEMS = [
    ('2D', "Image Effects", "Open the Image effects tab by default", fbp_icon("SHADERFX"), 0),
    ('MASK', "Mask", "Open the Mask tab by default", fbp_icon("MOD_MASK"), 1),
    ('3D', "Mesh Effects", "Open the Mesh effects tab by default", fbp_icon("MOD_SCATTER_ON_SURFACE"), 2),
]

PREVIEW_MODE_ITEMS = [
    ('MINIMAL', "Minimal", "Use type icons only; disable thumbnails and procedural color chips", fbp_icon("HIDE_ON"), 0),
    ('COLORS', "Color Chips", "Show Color and Gradient previews without loading image thumbnails", fbp_icon("COLOR"), 1),
    ('THUMBNAILS', "Thumbnails", "Show image thumbnails plus Color and Gradient previews", fbp_icon("IMAGE_DATA"), 2),
]

LAYER_ORDER_ITEMS = [
    ('SCENE', "Scene Order", "Follow collection and scene order in the Layer List", fbp_icon("OUTLINER"), 0),
    ('ALPHABETICAL', "Alphabetical", "Sort Layer List rows alphabetically without changing scene order", fbp_icon("SORTALPHA"), 1),
]


def _get_default_preview_mode(self):
    if bool(getattr(self, "default_show_previews", False)):
        return 2
    if bool(getattr(self, "default_show_color_previews", True)):
        return 1
    return 0


def _set_default_preview_mode(self, value):
    value = int(value or 0)
    self.default_show_previews = value >= 2
    self.default_show_color_previews = value >= 1


def _get_default_layer_order(self):
    return 1 if bool(getattr(self, "default_sort_layers_alpha", False)) else 0


def _set_default_layer_order(self, value):
    self.default_sort_layers_alpha = int(value or 0) == 1


_PREFERENCES_INIT_RETRY_LIMIT = 40
_preferences_init_attempts = 0


# SECTION 00B - Proxy callbacks to core.py #
def _fbp_core_func(name):
    from . import core
    return getattr(core, name)


def _call_core(name, *args, default=None):
    owner = args[0] if args else None
    if fbp_undo_guard_active() or (owner is not None and fbp_is_silent_property_update(owner)):
        return default
    try:
        return _fbp_core_func(name)(*args)
    except ReferenceError:
        return default
    except Exception as exc:
        fbp_warn(f"Properties callback failed: {name}", exc)
        return default


_FBP_LAYERS_MODULE = None


def _fbp_layers_func(name):
    global _FBP_LAYERS_MODULE
    layers = _FBP_LAYERS_MODULE
    if layers is None:
        from . import layers
        _FBP_LAYERS_MODULE = layers
    return getattr(layers, name)


def _call_layers(name, *args, default=None):
    owner = args[0] if args else None
    if fbp_undo_guard_active() or (owner is not None and fbp_is_silent_property_update(owner)):
        return default
    try:
        return _fbp_layers_func(name)(*args)
    except ReferenceError:
        return default
    except Exception as exc:
        fbp_warn(f"Layer property callback failed: {name}", exc)
        return default


def get_fbp_layer_name(self):
    """Expose the live Object name through a rename-safe UI property."""
    try:
        return str(getattr(self, "name", "") or "")
    except FBP_DATA_ERRORS:
        return ""


def set_fbp_layer_name(self, value):
    """Rename an FBP rig and retarget its runtime UI references immediately."""
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return
    requested = str(value or "").strip()
    if not requested:
        return
    try:
        current_name = str(getattr(self, "name", "") or "")
    except FBP_DATA_ERRORS:
        return
    if requested == current_name:
        return
    try:
        if bool(getattr(self, "is_fbp_control", False)):
            from .scene_sync import fbp_rename_layer_rig
            fbp_rename_layer_rig(self, requested, getattr(bpy, "context", None))
        else:
            self.name = requested
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not rename Frame By Plane layer", exc)


def update_show_previews_cb(self, context):
    """Release optional list-thumbnail previews when no Scene still needs them."""
    if bool(getattr(self, "fbp_show_previews", False)):
        return
    try:
        for scene in getattr(bpy.data, "scenes", ()):
            if scene is not self and bool(getattr(scene, "fbp_show_previews", False)):
                return
        _fbp_layers_func("clear_previews")()
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not clear Frame By Plane thumbnail previews", exc)


def update_thumbnail_crop_alpha_cb(self, context):
    """Re-queue progressive Cutout thumbnails after the alpha crop changes."""
    try:
        from .drawing_plane import clear_drawing_preview_runtime_state
        clear_drawing_preview_runtime_state()
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not refresh Frame By Plane thumbnails", exc)


def update_alpha_render_method_cb(self, context):
    """Apply the selected alpha method to every owned FBP material in this Scene."""
    if fbp_is_silent_property_update(self) or fbp_undo_guard_active():
        return
    try:
        from .materials import fbp_refresh_material_render_methods
        fbp_refresh_material_render_methods(scene=self)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not update Frame By Plane alpha rendering", exc)
    fbp_request_redraw(
        context,
        area_types={'VIEW_3D', 'PROPERTIES'},
        all_windows=True,
    )


def update_collection_color_variants_cb(self, context):
    """Apply the current variant mode immediately to this Scene's layers."""
    if self is None:
        return
    target_context = context
    try:
        if not target_context or getattr(target_context, "scene", None) is not self:
            target_context = SimpleNamespace(scene=self)
    except FBP_DATA_ERRORS:
        target_context = SimpleNamespace(scene=self)
    _call_layers("sync_collection_colors_to_rigs", target_context)


def _fbp_effect_requires_material_preview(effect_id):
    """Return whether Solid/Wireframe cannot show the edited effect."""
    effect_id = str(effect_id or "").upper()
    if not effect_id:
        return False
    try:
        from .effects_registry import fbp_effect_definition
        definition = fbp_effect_definition(effect_id)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        definition = {}
    return bool(
        str(definition.get("kind", "") or "").upper() == "SHADER"
        or effect_id == "EMISSION"
        or bool(definition.get("material_preview", False))
    )


def _fbp_effect_preview_area(context):
    """Resolve one intentional viewport target without changing other windows."""
    if context is None:
        return None
    try:
        area = getattr(context, "area", None)
        if str(getattr(area, "type", "") or "") == "VIEW_3D":
            return area
        window = getattr(context, "window", None)
        screen = (
            getattr(window, "screen", None)
            if window is not None
            else getattr(context, "screen", None)
        )
        candidates = [
            candidate
            for candidate in tuple(getattr(screen, "areas", ()) or ())
            if str(getattr(candidate, "type", "") or "") == "VIEW_3D"
        ]
        return max(
            candidates,
            key=lambda candidate: int(getattr(candidate, "width", 0) or 0)
            * int(getattr(candidate, "height", 0) or 0),
            default=None,
        )
    except FBP_DATA_ERRORS:
        return None


def fbp_ensure_effect_preview_mode(context, effect_id):
    """Reveal one shader effect after a real add/edit interaction.

    Material Preview and Rendered are both accepted. The function deliberately
    touches only the active screen's most relevant 3D View and is never called
    by tab selection, row selection, redraw, load or frame handlers.
    """
    if context is None or not _fbp_effect_requires_material_preview(effect_id):
        return False
    area = _fbp_effect_preview_area(context)
    if area is None:
        return False
    try:
        space = getattr(getattr(area, "spaces", None), "active", None)
        shading = getattr(space, "shading", None)
        shading_type = (
            str(getattr(shading, "type", "SOLID") or "SOLID")
            if shading is not None else ""
        )
        if shading is None or shading_type in {"MATERIAL", "RENDERED"}:
            return False
        shading.type = "MATERIAL"
        area.tag_redraw()
        return True
    except FBP_DATA_ERRORS:
        return False

def update_effects_index_cb(self, context):
    """Reveal controls without changing the artist's viewport shading."""
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return
    effect_id = ""
    try:
        items = getattr(self, "fbp_effects", ())
        index = int(getattr(self, "fbp_effects_index", 0) or 0)
        if 0 <= index < len(items):
            effect_id = str(getattr(items[index], "effect_id", "") or "")
    except (AttributeError, IndexError, ReferenceError, RuntimeError, TypeError, ValueError):
        effect_id = ""
    try:
        from .effect_controls import (
            prepare_effect_control_selection,
            schedule_active_effect_controls,
        )
        prepare_effect_control_selection(context, self, effect_id)
        schedule_active_effect_controls(context, select_active=False)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    try:
        from .geometry_nodes import fbp_load_active_effect_instance_settings
        fbp_load_active_effect_instance_settings(self)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass


def update_effect_controls_enabled_cb(self, context):
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return
    try:
        from .effect_controls import (
            hide_rig_effect_controls,
            sync_active_effect_controls,
        )
        if bool(getattr(self, "fbp_effect_controls_enabled", True)):
            # The toggle itself is an explicit Blender UI edit. Create missing
            # helpers synchronously so the controller becomes usable at once
            # and remains inside the same Undo step.
            sync_active_effect_controls(
                context,
                select_active=False,
                create_missing=True,
            )
        else:
            hide_rig_effect_controls(self)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass


# SECTION 00C - Add-on Preferences #

def update_interface_preferences_cb(self, context):
    """Invalidate UI caches and redraw without changing the user's sidebar state."""
    clear_interface_preferences_cache()
    fbp_request_redraw(
        context,
        area_types={'VIEW_3D', 'PROPERTIES', 'PREFERENCES'},
        all_windows=True,
    )


def _fbp_camera_data_from_context(scene, context):
    """Return the selected camera data, falling back to the Scene camera."""
    obj = getattr(context, "object", None) if context is not None else None
    if getattr(obj, "type", None) != 'CAMERA':
        obj = getattr(scene, "camera", None) if scene is not None else None
    data = getattr(obj, "data", None) if obj is not None else None
    return data if data is not None else None


def _fbp_camera_update_blocked(scene):
    return bool(
        fbp_undo_guard_active()
        or fbp_is_silent_property_update(scene)
    )


def update_camera_ratio_cb(scene, context):
    """Apply a chosen Frame By Plane aspect preset immediately."""
    if _fbp_camera_update_blocked(scene):
        return
    try:
        from .core import apply_camera_ratio_settings
        apply_camera_ratio_settings(scene)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not apply the Frame By Plane camera ratio", exc)
    fbp_request_redraw(
        context,
        area_types={'VIEW_3D', 'PROPERTIES'},
        all_windows=True,
    )


def update_camera_projection_cb(scene, context):
    """Keep the selected or Scene camera in sync with generation controls."""
    if _fbp_camera_update_blocked(scene):
        return
    camera_data = _fbp_camera_data_from_context(scene, context)
    if camera_data is None:
        return
    try:
        projection = str(getattr(scene, 'fbp_camera_projection', 'PERSP') or 'PERSP')
        camera_data.type = 'ORTHO' if projection == 'ORTHO' else 'PERSP'
        if camera_data.type == 'ORTHO':
            camera_data.ortho_scale = max(
                0.001,
                float(getattr(scene, 'fbp_camera_ortho_scale', 10.0) or 10.0),
            )
        else:
            camera_data.lens = max(
                1.0,
                float(getattr(scene, 'fbp_camera_lens', 50.0) or 50.0),
            )
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update the active camera projection", exc)
    fbp_request_redraw(context, area_types={'VIEW_3D', 'PROPERTIES'}, all_windows=True)


def update_camera_lens_cb(scene, context):
    if _fbp_camera_update_blocked(scene):
        return
    camera_data = _fbp_camera_data_from_context(scene, context)
    if camera_data is None:
        return
    try:
        camera_data.lens = max(
            1.0,
            float(getattr(scene, 'fbp_camera_lens', 50.0) or 50.0),
        )
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update the active camera lens", exc)
    fbp_request_redraw(context, area_types={'VIEW_3D', 'PROPERTIES'}, all_windows=True)


def update_camera_ortho_scale_cb(scene, context):
    if _fbp_camera_update_blocked(scene):
        return
    camera_data = _fbp_camera_data_from_context(scene, context)
    if camera_data is None:
        return
    try:
        camera_data.ortho_scale = max(
            0.001,
            float(getattr(scene, 'fbp_camera_ortho_scale', 10.0) or 10.0),
        )
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update the active orthographic camera scale", exc)
    fbp_request_redraw(context, area_types={'VIEW_3D', 'PROPERTIES'}, all_windows=True)


def update_camera_clipping_cb(scene, context):
    if _fbp_camera_update_blocked(scene):
        return
    camera_data = _fbp_camera_data_from_context(scene, context)
    if camera_data is None:
        return
    try:
        clip_start = max(
            0.001,
            float(getattr(scene, 'fbp_camera_clip_start', 0.1) or 0.1),
        )
        clip_end = max(
            clip_start + 0.001,
            float(getattr(scene, 'fbp_camera_clip_end', 1000.0) or 1000.0),
        )
        camera_data.clip_start = clip_start
        camera_data.clip_end = clip_end
    except FBP_DATA_ERRORS as exc:
        fbp_warn("Could not update the active camera clipping range", exc)
    fbp_request_redraw(context, area_types={'VIEW_3D', 'PROPERTIES'}, all_windows=True)


def update_shift_a_menu_position_cb(self, context):
    """Re-register the Shift+A entry at its newly selected location."""
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return
    try:
        from .service_registry import call_service
        call_service("ui.refresh_shift_a_menu", default=None)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    update_interface_preferences_cb(self, context)


def update_shortcut_preferences_cb(self, context):
    """Rebuild interactive keymaps immediately after a shortcut preference edit."""
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return
    try:
        refresh_all_shortcuts()
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    update_interface_preferences_cb(self, context)


def update_compositor_effects_menus_cb(self, context):
    """Register or remove the Frame By Plane Effects asset library."""
    from .service_registry import call_service
    call_service("compositor.sync_effect_library", bool(self.compositor_effects_in_blender_menus))


def update_node_view_annotations_cb(self, context):
    """Add or remove the note frames in every generated node view."""
    try:
        from .effect_shader_routing import fbp_tidy_all_node_views
        fbp_tidy_all_node_views(force=True, annotate=bool(self.node_view_annotations))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass


def update_playback_buttons_cb(_self, context):
    """Redraw the time editor headers after a Show Buttons switch."""
    try:
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type in {'DOPESHEET_EDITOR', 'GRAPH_EDITOR', 'NLA_EDITOR', 'SEQUENCE_EDITOR'}:
                    area.tag_redraw()
    except (AttributeError, ReferenceError, RuntimeError):
        pass


class FBP_AddonPreferences(AddonPreferences):
    bl_idname = __package__ if __package__ else "frame_by_plane"

    interface_language: EnumProperty(
        name="Language",
        description="Language of the Frame By Plane interface. Automatic follows Blender's language",
        items=FBP_LANGUAGE_ITEMS,
        default='AUTO',
        update=update_interface_language_cb,
    )
    shift_a_menu_position: EnumProperty(
        name="Shift+A Position",
        description="Choose where the Frame By Plane submenu appears in Blender's Add menu",
        items=SHIFT_A_MENU_POSITION_ITEMS,
        default='TOP',
        update=update_shift_a_menu_position_cb,
    )
    row_hover_preview_size: EnumProperty(
        name="Row Hover Preview",
        description="Size of the thumbnail shown beside the Layer and Frame lists while the mouse rests on a row",
        items=(
            ('OFF', "Off", "Show only the text tooltip"),
            ('SMALL', "Small", "Show a 160 px thumbnail beside the list"),
            ('MEDIUM', "Medium", "Show a 256 px thumbnail beside the list"),
            ('LARGE', "Large", "Show a 384 px thumbnail beside the list"),
        ),
        default='MEDIUM',
    )
    node_view_annotations: BoolProperty(
        name="Notes in Node Views",
        description="Add short note frames to the node trees Frame By Plane generates for effects (layer materials, effect groups, effect modifiers). Display only: the result is the same either way",
        default=True,
        update=update_node_view_annotations_cb,
    )
    compositor_effects_in_blender_menus: BoolProperty(
        name="Effects in Blender's Compositor Menus",
        description="List the Frame By Plane image effects inside Blender's own Add Scene Effect and Add Modifier (Video Sequencer) folders, through a \"Frame By Plane Effects\" asset library. Blender 5.3 or newer",
        default=True,
        update=update_compositor_effects_menus_cb,
    )
    show_control_panel_properties: BoolProperty(
        name="Properties > Tool",
        description="Show the Frame By Plane panels in the Tool tab of the Properties editor. When the Frame By Plane tab is off, they also appear in the Tool tab of the 3D View sidebar",
        default=True,
        update=update_interface_preferences_cb,
    )
    show_control_panel_n_panel: BoolProperty(
        name="Frame By Plane Tab",
        description="Show the Frame By Plane panels in their own Frame By Plane tab of the 3D View sidebar (N)",
        default=True,
        update=update_interface_preferences_cb,
    )
    shortcut_duplicate_layer: BoolProperty(
        name="Duplicate Layer",
        description="Use Shift+D for Frame By Plane-aware duplication in Object Mode; ordinary objects still use Blender Duplicate",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    shortcut_delete_layer: BoolProperty(
        name="Delete Layer",
        description="Use X and Delete for Frame By Plane-aware deletion in Object Mode, removing rig and plane together; ordinary objects still use Blender Delete",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    shortcut_group_layers: BoolProperty(
        name="Move Layers to/from Collections",
        description=f"Use {primary_shortcut_label('G')} to group selected layers and {primary_shortcut_label('G', shift=True)} to ungroup them",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    shortcut_click_through_alpha: BoolProperty(
        name="Click Through Transparency",
        description="Click on an image layer's visible pixels to select it; clicks on transparent pixels reach the layer behind",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    rig_show_on_new_layers: BoolProperty(
        name="Legacy Rig on New Layers",
        description="New layers use the Legacy rig style, a coloured wire always visible; off uses the Digital style, a transform box with handles on selected layers, and you select layers by clicking their visible pixels",
        default=False,
    )
    show_layer_cage: BoolProperty(
        name="Transform Box on Selected Layers",
        description="Selected layers show a box: drag inside to move, edges and corners to scale, the top handle to rotate. Unselected layers show nothing",
        default=True,
    )
    # Moved to Better Timeline; kept for its one-time import (see gp_scrub_*).
    playback_show_jump_endpoints: BoolProperty(
        name="Jump to Start/End",
        description="Show the Jump to Endpoint buttons beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers",
        default=True,
        update=update_playback_buttons_cb,
    )
    playback_show_jump_keyframes: BoolProperty(
        name="Jump to Prev/Next Keyframe",
        description="Show the Jump to Keyframe buttons beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers",
        default=False,
        update=update_playback_buttons_cb,
    )
    playback_show_jump_delta: BoolProperty(
        name="Jump Time by Delta",
        description="Show the Jump Time by Delta buttons beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers. Jump Unit and Delta stay in this popover",
        default=False,
        update=update_playback_buttons_cb,
    )
    playback_show_play_reverse: BoolProperty(
        name="Play Reverse",
        description="Show the Play Reverse button beside Play in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer headers",
        default=True,
        update=update_playback_buttons_cb,
    )
    rig_select_by_image: BoolProperty(
        name="Rig Layers: Click Image Too",
        description="Layers that show their rig can also be selected by clicking their visible pixels; off selects them only from the rig wire",
        default=False,
    )
    shortcut_viewport_pie: BoolProperty(
        name="Viewport Pie",
        description="Use Z for the native Blender Frame By Plane Pie Menu",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    pie_north_content: EnumProperty(
        name="North Area",
        description="Choose what the north sector of the native Z Pie displays",
        items=(
            (
                'CURSOR_PIVOT',
                "Cursor + Pivot",
                "Show Cursor on Camera and the pivot controls",
                'PIVOT_CURSOR',
                0,
            ),
            (
                'PIVOT',
                "Pivot Point",
                "Show only the compact pivot controls",
                'PIVOT_MEDIAN',
                1,
            ),
            (
                'ORIENTATION',
                "Orientation",
                "Show the active transform orientation",
                'ORIENTATION_GLOBAL',
                2,
            ),
            (
                'HIDDEN',
                "Hidden",
                "Leave the north sector empty",
                'HIDE_ON',
                3,
            ),
        ),
        default='CURSOR_PIVOT',
    )
    pie_show_south_actions: BoolProperty(
        name="South Actions",
        description="Show Hide, Solo, Holdout, Overlays and the layer Lock buttons in the south sector",
        default=True,
    )
    pie_show_masks: BoolProperty(
        name="Mask Area",
        description="Show Frame By Plane mask favourites in the south-west sector",
        default=True,
    )
    pie_show_effects: BoolProperty(
        name="Effect Area",
        description="Show Frame By Plane or Grease Pencil effects in the south-east sector",
        default=True,
    )
    shortcut_tab_layer_edit: BoolProperty(
        name="Layer Edit Mode",
        description="Use Tab to enter the relevant edit mode for Frame By Plane layers while passing ordinary objects through to Blender",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    shortcut_layer_pose: BoolProperty(
        name="Layer Pose Mode",
        description=f"Use {primary_shortcut_label('T')} (like Free Transform in Photoshop) to pose Frame By Plane layers with their Lattice handles and to go back to the plane; other objects keep Blender's shortcut",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    shortcut_smooth_fullscreen: BoolProperty(
        name="Smooth Full Screen",
        description="Animate the 3D Viewport when Blender's full screen shortcut (Ctrl+Space) enlarges it or returns it to its place",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    pose_mode_auto_lattice: BoolProperty(
        name="Lattice on Pose Mode",
        description="When the Layer Pose shortcut poses a layer that has no Lattice yet, turn Lattice on with one handle per cage point. Off: it poses only layers that already have Lattice",
        default=True,
    )
    shortcut_gp_alt_s_guard: BoolProperty(
        name="Grease Pencil Radius Guard",
        description=f"Observe {alt_shortcut_label('S')} during Grease Pencil mask editing so the live mask preview refreshes after Blender changes stroke radius",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    # Scrub Bar and playback button settings moved to Better Timeline. They stay
    # defined (not drawn, not read) so Better Timeline can import the user's
    # values: Python cannot read add-on preferences an add-on no longer defines.
    # Remove them in Frame By Plane 11, once users had a release to move their settings.
    shortcut_gp_frame_scrub: BoolProperty(
        name="Grease Pencil Frame Scrub",
        description="Hold < in any 3D View mode for momentary scrubbing. The Scrub Bar button in the Viewport header pins the bar",
        default=True,
        update=update_shortcut_preferences_cb,
    )
    gp_scrub_max_range: IntProperty(
        name="Scrub Range",
        description="Total number of frames shown by the Scrub Bar before edge hold continues scrolling",
        default=50,
        min=1,
        max=240,
        update=update_interface_preferences_cb,
    )
    gp_scrub_position: EnumProperty(
        name="Position",
        description="Edge of the active Viewport used by the Grease Pencil frame scrub slider",
        items=(
            ('TOP', "North", "Horizontal slider at the top", 'TRIA_UP', 0),
            ('BOTTOM', "South", "Horizontal slider at the bottom", 'TRIA_DOWN', 1),
            ('LEFT', "West", "Vertical slider on the left", 'TRIA_LEFT', 2),
            ('RIGHT', "East", "Vertical slider on the right", 'TRIA_RIGHT', 3),
        ),
        default='LEFT',
        update=update_interface_preferences_cb,
    )
    gp_scrub_invert_vertical: BoolProperty(
        name="Invert Top and Bottom Frames",
        description="For vertical sliders, place earlier frames at the top and later frames at the bottom",
        default=False,
        update=update_interface_preferences_cb,
    )
    gp_scrub_sensitivity: FloatProperty(
        name="Sensitivity", description="Mouse movement multiplier", default=2.0, min=0.1, max=12.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_shift_factor: FloatProperty(
        name="Shift Slowdown", description="Sensitivity multiplier while Shift is held", default=0.2, min=0.02, max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_length_ratio: FloatProperty(
        name="Length", description="Slider length relative to the active Viewport", subtype='FACTOR', default=0.5, min=0.1, max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_edge_offset: FloatProperty(
        name="Edge Offset", description="Distance of the slider from the selected Viewport edge", default=240.0, min=8.0, max=240.0, subtype='PIXEL',
        update=update_interface_preferences_cb,
    )
    gp_scrub_mouse_magnet: BoolProperty(
        name="Mouse Magnet",
        description="While holding <, blend from relative sensitivity into exact cursor-to-frame mapping near the Scrub Bar; the persistent bar also follows the pointer",
        default=True,
        update=update_interface_preferences_cb,
    )
    gp_scrub_mouse_magnet_distance: FloatProperty(
        name="Precise Range",
        description="While holding <, the playhead follows the pointer exactly on the Scrub Bar and blends into relative scrubbing up to this distance from it",
        default=96.0,
        min=24.0,
        max=240.0,
        subtype='PIXEL',
        update=update_interface_preferences_cb,
    )
    gp_scrub_mouse_magnet_strength: FloatProperty(
        name="Magnet Strength",
        description="Strength of the gradual transition into direct cursor mapping outside the exact inner zone",
        subtype='FACTOR',
        default=1.0,
        min=0.0,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_mouse_magnet_smoothing: FloatProperty(
        name="Magnet Smoothing",
        description="Transition speed used when the Scrub Bar attaches to or releases from the cursor",
        subtype='FACTOR',
        default=0.22,
        min=0.01,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_return_to_start: BoolProperty(
        name="Return to Start Frame",
        description="After scrubbing with <, release it and the playhead glides back to the frame you started from",
        default=True,
        update=update_interface_preferences_cb,
    )
    gp_scrub_return_duration: FloatProperty(
        name="Return Time",
        description="Seconds the playhead takes to glide back to the start frame, including the bounce",
        default=0.45,
        min=0.05,
        max=1.5,
        subtype='TIME_ABSOLUTE',
        update=update_interface_preferences_cb,
    )
    gp_scrub_return_bounce: FloatProperty(
        name="Bounce",
        description="How far the playhead passes the start frame before settling, like a magnet snapping back. 0 lands without bouncing",
        subtype='FACTOR',
        default=0.1,
        min=0.0,
        max=0.5,
        update=update_interface_preferences_cb,
    )
    gp_scrub_tap_toggles: BoolProperty(
        name="Tap < Pins the Bar",
        description="A quick tap of < shows or hides the persistent Scrub Bar. Off: only the Scrub Bar button in the Viewport header pins it",
        default=False,
        update=update_interface_preferences_cb,
    )
    gp_scrub_distance_ramp: FloatProperty(
        name="Speed Ramp Distance",
        description="While holding <, the playhead follows the pointer exactly on the Scrub Bar and speeds up as the pointer moves away, reaching Far Speed at this distance beyond the Precise Range. 0 uses Far Speed right outside the Precise Range",
        default=320.0,
        min=0.0,
        max=2000.0,
        subtype='PIXEL',
        update=update_interface_preferences_cb,
    )
    gp_scrub_show_onion_handles: BoolProperty(
        name="Onion Range Handles",
        description="Show draggable before/after onion-skin ranges on the Scrub Bar using Blender or custom onion colors",
        default=True,
        update=update_interface_preferences_cb,
    )
    gp_scrub_show_bookmarks: BoolProperty(
        name="Bookmarks",
        description="Show Frame By Plane bookmarks on the Scrub Bar; bookmarks are stored as native Timeline markers",
        default=True,
        update=update_interface_preferences_cb,
    )
    gp_scrub_bookmark_color: FloatVectorProperty(
        name="Bookmark Color",
        description="Color used for Frame By Plane bookmarks on the Scrub Bar",
        subtype='COLOR_GAMMA',
        size=4,
        default=(0.95, 0.45, 0.08, 0.82),
        min=0.0,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_bookmark_distance: FloatProperty(
        name="Bookmark Distance",
        description="Distance between the Scrub Bar axis and bookmark triangle",
        default=21.0,
        min=10.0,
        max=96.0,
        subtype='PIXEL',
        update=update_interface_preferences_cb,
    )
    gp_scrub_bookmark_triangle_scale: FloatProperty(
        name="Triangle Size",
        description="Scale of bookmark triangles",
        subtype='FACTOR',
        default=1.0,
        min=0.45,
        max=3.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_bookmark_stem_width: FloatProperty(
        name="Stem Thickness",
        description="Thickness of the line connecting a bookmark to the Scrub Bar",
        default=0.9,
        min=0.4,
        max=4.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_bookmark_label_scale: FloatProperty(
        name="Bookmark Label Size",
        description="Scale of bookmark names displayed beside selected or hovered bookmarks",
        subtype='FACTOR',
        default=1.0,
        min=0.6,
        max=2.5,
        update=update_interface_preferences_cb,
    )
    gp_scrub_bookmark_label_gap: FloatProperty(
        name="Label Distance",
        description="Distance between the bookmark triangle and its displayed name",
        default=5.0,
        min=0.0,
        max=32.0,
        subtype='PIXEL',
        update=update_interface_preferences_cb,
    )
    gp_scrub_tick_scale: FloatProperty(
        name="Tick Size", description="Scale of frame and second ticks", default=0.5, min=0.25, max=3.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_line_width: FloatProperty(
        name="Line Thickness",
        description="Thickness of the slider axis, ticks and keyframe borders",
        default=1.0,
        min=0.5,
        max=6.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_cursor_width: FloatProperty(
        name="Cursor Thickness", description="Thickness of the current-frame cursor connector", default=2.0, min=0.5, max=8.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_cursor_label_scale: FloatProperty(
        name="Cursor Label Size", description="Scale of the rounded current-frame number label", default=1.0, min=0.6, max=2.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_major_interval: IntProperty(
        name="Long Tick Interval", description="Draw a longer lower tick every N frames", default=10, min=2, max=100,
        update=update_interface_preferences_cb,
    )
    gp_scrub_micro_tick_length: FloatProperty(
        name="Frame Tick Length", description="Length of the small tick drawn for every frame", default=3.0, min=1.0, max=20.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_major_tick_length: FloatProperty(
        name="Long Tick Length", description="Length of the lower interval ticks", default=7.0, min=2.0, max=32.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_second_tick_length: FloatProperty(
        name="Second Tick Length", description="Half-length of ticks drawn across both sides at every scene second", default=11.0, min=3.0, max=48.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_cursor_color: FloatVectorProperty(
        name="Cursor Color", description="Color of the current-frame line and rounded number label", subtype='COLOR', size=3,
        default=(71 / 255, 114 / 255, 179 / 255), min=0.0, max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_cursor_text_color: FloatVectorProperty(
        name="Cursor Text Color", description="Text color inside the current-frame label", subtype='COLOR', size=3,
        default=(1.0, 1.0, 1.0), min=0.0, max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_line_color: FloatVectorProperty(
        name="Axis Color",
        description="Color of the free-floating scrub axis",
        subtype='COLOR',
        size=3,
        default=(0.0, 0.0, 0.0),
        min=0.0,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_frame_tick_color: FloatVectorProperty(
        name="Frame Tick Color",
        description="RGBA color of the small tick drawn for every frame",
        subtype='COLOR',
        size=4,
        default=(0.0, 0.0, 0.0, 0.58),
        min=0.0,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_major_tick_color: FloatVectorProperty(
        name="Long Tick Color",
        description="RGBA color of the configurable interval ticks",
        subtype='COLOR',
        size=4,
        default=(0.0, 0.0, 0.0, 1.0),
        min=0.0,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_second_tick_color: FloatVectorProperty(
        name="Second Tick Color",
        description="RGBA color of the framerate-based second ticks",
        subtype='COLOR',
        size=4,
        default=(0.0, 0.0, 0.0, 1.0),
        min=0.0,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    gp_scrub_text_color: FloatVectorProperty(
        name="Text Color",
        description="Color of frame numbers and the live snap status",
        subtype='COLOR',
        size=3,
        default=(0.0, 0.0, 0.0),
        min=0.0,
        max=1.0,
        update=update_interface_preferences_cb,
    )
    show_panel_layers: BoolProperty(
        name="Layers Panel",
        description="Show the Frame By Plane Layers section in enabled panel locations",
        default=True,
        update=update_interface_preferences_cb,
    )
    show_panel_grease_pencil: BoolProperty(
        name="Grease Pencil Panel",
        description="Show the Frame By Plane Grease Pencil section in enabled panel locations",
        default=True,
        update=update_interface_preferences_cb,
    )
    show_panel_layer_settings: BoolProperty(
        name="Layer Settings Panel",
        description="Show selected-layer settings in enabled panel locations",
        default=True,
        update=update_interface_preferences_cb,
    )
    uilist_icon_preset: EnumProperty(
        name="UI List Icon Preset",
        description="Choose how many controls and status icons appear in Frame By Plane UI Lists",
        items=UILIST_ICON_PRESET_ITEMS,
        default='ESSENTIAL',
        update=update_interface_preferences_cb,
    )
    uilist_label_alignment: EnumProperty(
        name="List Name Alignment",
        description="Align the flexible name cell in every customizable UI List row",
        items=(
            ('LEFT', "Left", "Align row names to the left"),
            ('CENTER', "Center", "Center row names"),
            ('RIGHT', "Right", "Align row names to the right"),
        ),
        default='LEFT',
        update=update_interface_preferences_cb,
    )
    uilist_show_preview: BoolProperty(name="Layer Type / Preview", description="Show the layer type, color tag or thumbnail slot beside layer names", default=True, update=update_interface_preferences_cb)
    uilist_show_clipping: BoolProperty(name="Clipping Mask", description="Show the clipping-mask control beside layer names", default=True, update=update_interface_preferences_cb)
    uilist_show_visibility: BoolProperty(name="Visibility", description="Show layer and collection visibility controls", default=True, update=update_interface_preferences_cb)
    uilist_show_solo: BoolProperty(name="Solo", description="Show layer, collection and effect solo controls", default=True, update=update_interface_preferences_cb)
    uilist_show_holdout: BoolProperty(name="Holdout", description="Show layer and collection holdout controls", default=True, update=update_interface_preferences_cb)
    uilist_show_motion: BoolProperty(name="Motion", description="Show the Motion enable control when a layer has Motion effects", default=True, update=update_interface_preferences_cb)
    uilist_show_plane: BoolProperty(name="Select Plane", description="Show the linked-plane selection control", default=True, update=update_interface_preferences_cb)
    uilist_show_lock: BoolProperty(name="Lock", description="Show layer, collection and Grease Pencil lock controls", default=True, update=update_interface_preferences_cb)
    uilist_show_select: BoolProperty(name="Select Rig", description="Show layer, collection and Grease Pencil selection checkboxes", default=True, update=update_interface_preferences_cb)
    uilist_show_effect_type: BoolProperty(name="Effect Type", description="Show each effect's category icon beside its name", default=True, update=update_interface_preferences_cb)
    uilist_show_effect_viewport: BoolProperty(name="Effect Viewport", description="Show effect viewport visibility controls", default=True, update=update_interface_preferences_cb)
    uilist_show_effect_mask: BoolProperty(name="Effect Mask", description="Show the per-effect mask shortcut in Image Effects lists", default=True, update=update_interface_preferences_cb)

    # Per-list column layout. Values are compact comma-separated stable IDs so
    # preferences remain portable and do not require mutable RNA collections.
    uilist_order_layer_planes: StringProperty(default="preview,clipping,label,visibility,solo,holdout,plane,lock,select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_layer_planes: StringProperty(default="preview,clipping,label,visibility,solo,holdout,plane,lock,select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_layer_gp: StringProperty(default="preview,label,visibility,solo,plane,lock,select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_layer_gp: StringProperty(default="preview,label,visibility,solo,plane,lock,select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_effect_image: StringProperty(default="effect_select,effect_type,label,effect_solo,effect_viewport,effect_mask", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_effect_image: StringProperty(default="effect_select,effect_type,label,effect_solo,effect_viewport,effect_mask", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_effect_mask: StringProperty(default="effect_type,label,effect_solo,effect_viewport", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_effect_mask: StringProperty(default="effect_type,label,effect_solo,effect_viewport", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_effect_mesh: StringProperty(default="effect_type,label,effect_solo,effect_viewport", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_effect_mesh: StringProperty(default="effect_type,label,effect_solo,effect_viewport", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_sequence_frames: StringProperty(default="frame_state,frame_preview,label,frame_duration,frame_select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_sequence_frames: StringProperty(default="frame_state,frame_preview,label,frame_duration,frame_select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_pending_setup: StringProperty(default="pending_color,pending_status,label,pending_reverse,pending_select,pending_edit,pending_delete", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_pending_setup: StringProperty(default="pending_color,pending_status,label,pending_reverse,pending_select,pending_edit,pending_delete", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_layer_sets: StringProperty(default="label,count,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_layer_sets: StringProperty(default="label,count,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_visibility_snapshots: StringProperty(default="label,count,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_visibility_snapshots: StringProperty(default="label,count,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_mask_sources: StringProperty(default="preview,label,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_mask_sources: StringProperty(default="preview,label,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_effect_stack_presets: StringProperty(default="preview,label,count,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_effect_stack_presets: StringProperty(default="preview,label,count,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_layer_filter_presets: StringProperty(default="preview,label,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_layer_filter_presets: StringProperty(default="preview,label,apply", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_drawings: StringProperty(default="current,preview,label,remove", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_drawings: StringProperty(default="current,preview,label,remove", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_motion_items: StringProperty(default="enabled,preview,selected,label,slot,link,remove", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_motion_items: StringProperty(default="enabled,preview,selected,label,slot,link,remove", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_generation_rename: StringProperty(default="status,label", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_generation_rename: StringProperty(default="status,label", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_performance_rows: StringProperty(default="status,label,metric_primary,metric_secondary", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_performance_rows: StringProperty(default="status,label,metric_primary,metric_secondary", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_compositor_layers: StringProperty(default="label,compositor_visibility,compositor_holdout,compositor_indirect", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_compositor_layers: StringProperty(default="label,compositor_visibility,compositor_holdout,compositor_indirect", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_compositor_effects: StringProperty(default="label,compositor_enabled,compositor_mix", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_compositor_effects: StringProperty(default="label,compositor_enabled,compositor_mix", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_project_doctor: StringProperty(default="doctor_severity,label,doctor_fix,doctor_select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_project_doctor: StringProperty(default="doctor_severity,label,doctor_fix,doctor_select", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_compositor_packages: StringProperty(default="package_select,package_type,label,package_visibility,package_output", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_compositor_packages: StringProperty(default="package_select,package_type,label,package_visibility,package_output", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_layer_set_rows: StringProperty(default="set_source,label,set_visibility,set_select,set_pin", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_layer_set_rows: StringProperty(default="set_source,label,set_visibility,set_select,set_pin", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_output_passes: StringProperty(default="label,output_enabled,output_link,output_format", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_output_passes: StringProperty(default="label,output_enabled,output_link,output_format", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_order_compositor_stack: StringProperty(default="label,stack_enabled,stack_link", options={'HIDDEN'}, update=update_interface_preferences_cb)
    uilist_visible_compositor_stack: StringProperty(default="label,stack_enabled,stack_link", options={'HIDDEN'}, update=update_interface_preferences_cb)

    default_effects_view: EnumProperty(
        name="Default Effects Tab",
        description="Effects category selected when Frame By Plane initializes a scene",
        items=EFFECTS_VIEW_ITEMS,
        default='2D',
    )
    default_preview_mode: EnumProperty(
        name="List Preview Style",
        description="Choose how much visual information appears in Layer, Frame and Cutout lists",
        items=PREVIEW_MODE_ITEMS,
        get=_get_default_preview_mode,
        set=_set_default_preview_mode,
    )
    default_layer_order: EnumProperty(
        name="Default Layer Order",
        description="Choose whether new scenes follow scene order or display layers alphabetically",
        items=LAYER_ORDER_ITEMS,
        get=_get_default_layer_order,
        set=_set_default_layer_order,
    )

    default_project_path: StringProperty(
        name="Default Project Folder",
        description="Folder automatically assigned to new Frame By Plane scenes",
        subtype='DIR_PATH',
        default="",
    )
    default_last_directory: StringProperty(
        name="Default File Browser Folder",
        description="Starting folder used by Frame By Plane import file browsers",
        subtype='DIR_PATH',
        default="",
    )
    default_creation_mode: EnumProperty(description="Creation mode selected by default in new scenes when Frame By Plane initializes its Create panel.",
        name="Default Creation Mode",
        items=CREATION_MODE_ITEMS,
        default='SINGLE',
    )
    default_frame_duration: IntProperty(
        name="Default Frame Duration",
        description="Number of timeline frames assigned to each newly imported image",
        default=2, min=1, soft_max=24,
    )
    default_plane_start_frame_mode: EnumProperty(
        name="New Plane Start",
        description="Choose whether newly generated planes begin at the current timeline cursor or at the Scene start frame",
        items=PLANE_START_FRAME_MODE_ITEMS,
        default='PLAYHEAD',
    )
    default_scene_fps: IntProperty(
        name="Default Scene FPS",
        description="Frames per second assigned to new Frame By Plane scenes",
        default=24, min=1, max=240,
    )
    default_playback: EnumProperty(description="Playback behavior assigned by default to newly imported animated planes: One Shot, Loop or Ping-Pong.", name="Default Playback", items=PLAYBACK_ITEMS, default='REPEAT')
    default_scene_playback_loop_mode: EnumProperty(
        name="Timeline Loop Mode",
        description="Native Blender 5.2 behavior when timeline playback reaches the final frame",
        items=SCENE_PLAYBACK_LOOP_MODE_ITEMS,
        default='INFINITE',
    )
    default_scene_allow_preroll: BoolProperty(
        name="Allow Timeline Preroll",
        description="Allow Blender 5.2 playback before the scene start frame",
        default=False,
    )
    default_interpolation: EnumProperty(description="Texture filtering assigned by default to new image layers. Pixel preserves hard edges; Smooth uses linear interpolation.", name="Default Image Filter", items=INTERPOLATION_ITEMS, default='Closest')
    default_emission: BoolProperty(
        name="Emission Textures",
        description="Use lightweight shadeless materials for newly imported image layers",
        default=True,
    )
    default_import_crop_alpha: BoolProperty(
        name="Crop Transparent Borders",
        description=(
            "Automatically remove fully transparent outer pixels from newly imported images, "
            "image sequences, PSD/PSB layers and Procreate layers while keeping the rig origin "
            "at the center of the original canvas"
        ),
        default=False,
    )
    default_import_merge_held_frames: BoolProperty(
        name="Merge Held Frames",
        description=(
            "Treat consecutive frames with identical pixels as one drawing: keep one row per drawing and give it the combined duration. Timing is unchanged. Useful for frame-by-frame exports such as Procreate Dreams Frames as images"
        ),
        default=False,
    )
    default_import_crop_alpha_padding: IntProperty(
        name="Alpha Crop Padding",
        description="Transparent-border margin retained around automatically cropped visible pixels",
        default=0, min=0, soft_max=32, max=256,
    )
    default_orientation: EnumProperty(description="Default orientation of newly generated planes: vertical artwork facing the camera or horizontal planes parallel to the ground.", name="Default Plane Orientation", items=ORIENTATION_ITEMS, default='VERT')
    default_layer_offset: FloatProperty(
        name="Default Plane Distance",
        description="Default world-space distance inserted between consecutive layers generated by Multiplane Setup. Larger values create stronger parallax and require more camera depth.",
        default=0.5, min=0.001, soft_max=10.0, unit='LENGTH',
    )
    default_fit_to_camera: BoolProperty(
        name="Fit New Layers to Camera",
        description="Automatically fit generated planes inside the active or generated camera",
        default=False,
    )
    default_camera_fit_source_aspect: BoolProperty(
        name="Camera Uses Source Aspect",
        description="When Frame By Plane generates a camera from Shift+A or Multiplane tools, match output resolution to the first generated layer source aspect",
        default=True,
    )
    default_track_camera: BoolProperty(
        name="Track Camera on New Layers",
        description="Add camera tracking to newly created Frame By Plane layers",
        default=False,
    )
    default_generate_camera: BoolProperty(
        name="Create Camera",
        description="Create a camera by default for new Multiplane projects",
        default=False,
    )
    default_camera_projection: EnumProperty(description="Projection used by newly generated cameras: perspective with a lens value or orthographic with a view scale.",
        name="Default Camera Projection",
        items=CAMERA_PROJECTION_ITEMS,
        default='PERSP',
    )
    default_camera_ratio: EnumProperty(description="Output aspect-ratio preset applied to newly initialized scenes and generated camera setups.", name="Default Aspect Ratio", items=CAMERA_RATIO_ITEMS, default='4_3')
    default_resolution_x: IntProperty(description="Custom horizontal render resolution used when the default aspect-ratio preset is set to Custom.", name="Custom Resolution X", default=1920, min=1, max=65536)
    default_resolution_y: IntProperty(description="Custom vertical render resolution used when the default aspect-ratio preset is set to Custom.", name="Custom Resolution Y", default=1440, min=1, max=65536)
    default_camera_lens: FloatProperty(
        name="Perspective Lens", description="Lens used by newly generated perspective cameras",
        default=50.0, min=1.0, max=500.0,
    )
    default_camera_ortho_scale: FloatProperty(
        name="Orthographic Scale", description="Scale used by newly generated orthographic cameras",
        default=10.0, min=0.001, soft_max=100.0,
    )
    default_camera_clip_start: FloatProperty(
        name="Camera Clip Start", description="Near clipping distance for newly generated cameras",
        default=0.1, min=0.001, soft_max=10.0, unit='LENGTH',
    )
    default_camera_clip_end: FloatProperty(
        name="Camera Clip End", description="Far clipping distance for newly generated cameras",
        default=1000.0, min=1.0, soft_max=10000.0, unit='LENGTH',
    )
    default_camera_pivot: BoolProperty(
        name="3D Cursor on Camera",
        description="Move the 3D cursor to a newly generated camera",
        default=True,
    )
    default_color_variants: BoolProperty(
        name="Collection Color Variants",
        description="Give generated layers subtle viewport color variations inside each collection",
        default=True,
    )
    default_auto_clean_orphans: BoolProperty(
        name="Auto-clean FBP Orphans",
        description="Remove orphaned Frame By Plane planes and unused owned datablocks after normal deletion",
        default=True,
    )
    default_preview_compositor: BoolProperty(
        name="Compositor Layers",
        description="Enable the Compositor Layers preview in newly initialized files; it is outside the Frame By Plane 9 LTS core scope",
        default=False,
    )
    default_preview_procreate_import: BoolProperty(
        name="Procreate Import",
        description="Enable the Procreate archive decoder preview in newly initialized files; PSD/PSB import remains in the LTS scope",
        default=False,
    )
    default_preview_generic_mesh_effects: BoolProperty(
        name="Generic Mesh Effects",
        description="Enable the preview that applies selected Frame By Plane Geometry Nodes effects to ordinary mesh objects",
        default=False,
    )
    default_show_previews: BoolProperty(
        name="List Thumbnails",
        description="Show thumbnails inside layer, frame and Cutout library lists; the large active Cutout preview always remains visible",
        default=False,
    )
    default_show_color_previews: BoolProperty(
        name="Color Previews",
        description="Show procedural color and gradient previews in UI lists",
        default=True,
    )
    default_sort_layers_alpha: BoolProperty(
        name="Sort Layers Alphabetically",
        description="Sort Layer Tree rows alphabetically in newly initialized scenes instead of following scene and collection order. This changes UI ordering only.",
        default=False,
    )
    default_show_project_tools: BoolProperty(
        name="Expand Project Import",
        description="Show the advanced project import section expanded by default",
        default=False,
    )
    default_show_gradient_ramp: BoolProperty(
        name="Expand Gradient Color Ramp",
        description="Show advanced ColorRamp controls by default when creating procedural gradients",
        default=True,
    )
    default_show_gradient_transform: BoolProperty(
        name="Expand Gradient Position",
        description="Show gradient position, scale and rotation controls by default",
        default=True,
    )
    default_alpha_render_method: EnumProperty(
        name="Default Alpha Rendering",
        description="Surface transparency method assigned to Frame By Plane materials. Auto uses depth-safe Dithered alpha",
        items=ALPHA_RENDER_METHOD_ITEMS,
        default='AUTO',
    )
    default_render_output_dir: StringProperty(
        name="Default Render Folder",
        description="Folder used for background-rendered frame sequences; empty creates FBP_Render_Frames beside the .blend file",
        subtype='DIR_PATH',
        default="",
    )
    default_render_prefix: StringProperty(
        name="Render Filename Prefix",
        description="Optional filename prefix used by the render name builder",
        default="",
    )
    default_render_folder_mode: EnumProperty(
        name="Default Render Destination",
        description="Default destination mode used when explicitly applying Frame By Plane render defaults",
        items=RENDER_FOLDER_MODE_ITEMS,
        default='ROOT',
    )
    default_render_name_source: EnumProperty(
        name="Default Render Name",
        description="Default principal filename component used by the render name builder",
        items=RENDER_NAME_SOURCE_ITEMS,
        default='DOCUMENT',
    )
    default_render_separator: EnumProperty(
        name="Default Name Separator",
        description="Default separator inserted between render filename components",
        items=RENDER_SEPARATOR_ITEMS,
        default='DASH',
    )
    default_render_frame_digits: IntProperty(
        name="Default Frame Digits",
        description="Default frame-number zero padding used by the render name builder",
        default=4,
        min=1,
        max=8,
    )
    default_render_auto_increment_test: BoolProperty(
        name="Auto-increment TEST Folders",
        description="Select the next available TEST number before each background render",
        default=True,
    )
    default_cycles_texture_cache: BoolProperty(
        name="Cycles Texture Cache",
        description="Use Blender 5.2's disk-backed texture cache for image-heavy Cycles scenes",
        default=True,
    )
    default_cycles_auto_texture_cache: BoolProperty(
        name="Generate Texture Cache Automatically",
        description="Allow Cycles to generate missing cached texture tiles automatically during rendering",
        default=False,
    )
    default_anisotropic_filter: EnumProperty(
        name="Anisotropic Filtering",
        description="Blender 5.2 texture filtering quality used by the current scene",
        items=ANISOTROPIC_FILTER_ITEMS,
        default='FILTER_2',
    )
    default_gp_fill_solver: EnumProperty(
        name="Grease Pencil Fill Solver",
        description="Native Blender 5.2 fill solver selected when entering Fill from Frame By Plane",
        items=GP_FILL_SOLVER_ITEMS,
        default='DELAUNAY',
    )
    default_gp_fill_gap_factor: FloatProperty(
        name="Fill Gap Detection",
        description="Maximum gap size considered by Blender's Delaunay Grease Pencil fill solver",
        default=0.4,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
    )
    default_gp_fill_auto_remove_guides: BoolProperty(
        name="Remove Fill Guides",
        description="Automatically remove temporary Grease Pencil fill guide strokes after filling",
        default=True,
    )
    default_gp_fill_internal_gaps: BoolProperty(
        name="Stop at Internal Gaps",
        description="Use Blender 5.2 internal-gap boundaries while generating Delaunay fills",
        default=True,
    )
    default_gp_curve_type: EnumProperty(
        name="Grease Pencil Curve Type",
        description="Blender 5.2 curve type selected when entering Draw from Frame By Plane",
        items=GP_CURVE_TYPE_ITEMS,
        default='POLY',
    )
    default_gp_curve_conversion_threshold: FloatProperty(
        name="Curve Conversion Threshold",
        description="Distance threshold Blender 5.2 uses when converting drawn input into smooth Grease Pencil curves",
        default=0.001,
        min=0.0,
        max=1000.0,
        soft_max=1.0,
        subtype='DISTANCE',
        unit='LENGTH',
    )
    # Moved to Better Grease Pencil; kept (not drawn, not read) for its one-time
    # import of the user's values. Remove in Frame By Plane 11.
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
    default_color_plane_type: EnumProperty(description="Procedural plane type selected by default when creating a Color, Gradient or Holdout plane.",
        name="Default Procedural Plane", items=COLOR_PLANE_TYPE_ITEMS, default='CUSTOM',
    )
    default_color_plane_preset: EnumProperty(description="Color preset assigned to new solid Color Planes. Custom uses the editable default color below.",
        name="Default Color Preset", items=COLOR_PLANE_PRESET_ITEMS, default='CUSTOM',
    )
    default_color_plane_color: FloatVectorProperty(description="RGBA color used for new Color Planes when the default preset is Custom.",
        name="Default Custom Color", subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(1.0, 1.0, 1.0, 1.0),
    )
    default_color_plane_emission: BoolProperty(
        name="Color Plane Emission",
        description="Use emission materials for newly created Color and Gradient planes",
        default=True,
    )
    default_gradient_mode: EnumProperty(description="Default gradient shape for newly created Gradient Planes: linear across the plane or radial from the center.", name="Default Gradient Shape", items=GRADIENT_MODE_ITEMS, default='LINEAR')
    default_gradient_kind: EnumProperty(description="Default gradient alpha behavior: fully opaque color-to-color or transparent-to-visible.", name="Default Gradient Type", items=GRADIENT_KIND_ITEMS, default='COLOR')
    default_gradient_color_a: FloatVectorProperty(description="First endpoint color used by newly created procedural Gradient Planes.",
        name="Default Gradient From", subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(1.0, 0.3686274509803922, 0.596078431372549, 1.0),
    )
    default_gradient_color_b: FloatVectorProperty(description="Second endpoint color used by newly created procedural Gradient Planes.",
        name="Default Gradient To", subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(0.058823529411764705, 0.12941176470588237, 0.24313725490196078, 1.0),
    )
    default_gradient_reverse: BoolProperty(description="Swap the first and second endpoints of newly created Gradient Planes.", name="Reverse Gradient", default=True)
    default_gradient_offset_x: FloatProperty(description="Default horizontal offset applied to the procedural gradient mapping on new Gradient Planes.", name="Gradient X Offset", default=0.0, soft_min=-2.0, soft_max=2.0)
    default_gradient_offset_y: FloatProperty(description="Default vertical offset applied to the procedural gradient mapping on new Gradient Planes.", name="Gradient Y Offset", default=0.0, soft_min=-2.0, soft_max=2.0)
    default_gradient_scale_x: FloatProperty(description="Default horizontal scale of the procedural gradient mapping on new Gradient Planes.", name="Gradient Scale X", default=1.0, min=0.001, soft_max=10.0)
    default_gradient_scale_y: FloatProperty(description="Default vertical scale of the procedural gradient mapping on new Gradient Planes.", name="Gradient Scale Y", default=1.0, min=0.001, soft_max=10.0)
    default_gradient_rotation: FloatProperty(description="Default rotation in degrees applied to the gradient mapping on new Gradient Planes.", name="Gradient Rotation", default=0.0, soft_min=-180.0, soft_max=180.0)

    pref_ui_show_workflow_category: BoolProperty(name="Workflow", description="Show workflow, import, timing and procedural defaults", default=False)
    pref_ui_show_interface_category: BoolProperty(name="Interface", description="Show panel placement, list and interface customization", default=False)
    pref_ui_show_camera_render_category: BoolProperty(name="Camera & Render", description="Show camera, output and render defaults", default=False)
    pref_ui_show_advanced_category: BoolProperty(name="Advanced", description="Show performance, diagnostics, update and support tools", default=False)

    pref_ui_show_release: BoolProperty(name="Splash", description="Show release, splash and tutorial actions in Add-on Preferences", default=False)
    pref_ui_show_paths: BoolProperty(name="Paths", description="Show default folders and startup choices", default=False)
    pref_ui_show_import: BoolProperty(name="Import", description="Show import defaults", default=False)
    pref_ui_show_timing: BoolProperty(name="Timing", description="Show timing and playback defaults", default=False)
    pref_ui_show_gp_fill: BoolProperty(name="Grease Pencil Fill", description="Show Blender 5.2 Grease Pencil fill defaults", default=False)
    pref_ui_show_layers: BoolProperty(name="Layer UI", description="Show layer, list and preview defaults", default=False)
    pref_ui_show_camera: BoolProperty(name="Camera", description="Show camera and aspect defaults", default=False)
    pref_ui_show_render: BoolProperty(name="Render", description="Show render and output defaults", default=False)
    pref_ui_show_interface: BoolProperty(name="Interface", description="Show interface, preview and layer-list defaults", default=False)
    pref_ui_show_shortcuts: BoolProperty(name="Shortcuts", description="Show Frame By Plane shortcut controls", default=False)
    pref_ui_show_list_icons: BoolProperty(name="UI List Rows", description="Show modular UI List label and control customization", default=False)
    pref_ui_show_expanded: BoolProperty(name="Expanded Sections", description="Show defaults for expanded workflow sections", default=False)
    pref_ui_show_procedural: BoolProperty(name="Procedural", description="Show Color, Gradient and Holdout plane defaults", default=False)
    pref_ui_show_performance: BoolProperty(name="Performance", description="Show cleanup and performance defaults", default=False)
    pref_ui_show_preview_features: BoolProperty(name="Feature Scope", description="Show stable and preview feature controls", default=False)
    show_performance_dashboard: BoolProperty(
        name="Performance Dashboard",
        description="Show the Performance Dashboard panel in the Output properties",
        default=False,
    )
    render_finish_sound: BoolProperty(
        name="Sound When Render Finishes",
        description=(
            "Play a short, bright chord when a render finishes successfully, "
            "both a normal render and a Frame By Plane background render"
        ),
        default=False,
    )
    pref_ui_show_diagnostics: BoolProperty(name="Diagnostics", description="Show repair, health and report tools", default=False)
    pref_ui_show_links: BoolProperty(name="Links", description="Show update, review and support actions", default=False)

    pie_quick_effect_1: StringProperty(
        name="Pie Quick Effect 1",
        description="Effect assigned to Slot 1 in the Frame By Plane viewport Pie Menu",
        default="",
        options={'HIDDEN'},
    )
    pie_quick_effect_2: StringProperty(
        name="Pie Quick Effect 2",
        description="Effect assigned to Slot 2 in the Frame By Plane viewport Pie Menu",
        default="",
        options={'HIDDEN'},
    )
    pie_quick_effect_3: StringProperty(
        name="Pie Quick Effect 3",
        description="Effect assigned to Slot 3 in the Frame By Plane viewport Pie Menu",
        default="",
        options={'HIDDEN'},
    )
    pie_quick_effect_4: StringProperty(
        name="Pie Quick Effect 4",
        description="Effect assigned to Slot 4 in the Frame By Plane viewport Pie Menu",
        default="",
        options={'HIDDEN'},
    )
    pie_quick_effect_5: StringProperty(
        name="Pie Quick Effect 5",
        description="Effect assigned to Slot 5 in the Frame By Plane viewport Pie Menu",
        default="",
        options={'HIDDEN'},
    )
    pie_quick_mask_1: StringProperty(
        name="Pie Quick Mask 1",
        description="First mask shown in the Frame By Plane viewport Pie Menu",
        default="SHAPE_MASK",
        options={'HIDDEN'},
    )
    pie_quick_mask_2: StringProperty(
        name="Pie Quick Mask 2",
        description="Second mask shown in the Frame By Plane viewport Pie Menu",
        default="GREASE_PENCIL_MASK",
        options={'HIDDEN'},
    )
    pie_quick_mask_3: StringProperty(
        name="Pie Quick Mask 3",
        description="Third mask shown in the Frame By Plane viewport Pie Menu",
        default="COLOR_MASK",
        options={'HIDDEN'},
    )
    pie_quick_mask_4: StringProperty(
        name="Pie Quick Mask 4",
        description="Fourth mask shown in the Frame By Plane viewport Pie Menu",
        default="",
        options={'HIDDEN'},
    )
    pie_quick_mask_5: StringProperty(
        name="Pie Quick Mask 5",
        description="Fifth mask shown in the Frame By Plane viewport Pie Menu",
        default="",
        options={'HIDDEN'},
    )

    whats_new_enabled: BoolProperty(
        name="What's New After Updates",
        description="Show the local release-notes splash once after every installation or update of Frame By Plane, from Blender Extensions or by drag and drop. No telemetry or project data is collected",
        default=True,
    )
    whats_new_install_stamp: StringProperty(
        name="Last Shown Installation",
        description="Identifies the installation the release splash was last shown for",
        default="",
        options={'HIDDEN'},
    )
    whats_new_last_seen_version: StringProperty(description='Whats New Last Seen Version value used by the current Frame By Plane tool. Changes are applied only to compatible Frame By Plane data.',
        name="Last Viewed What's New Version",
        default="",
        options={'HIDDEN'},
    )

    def draw(self, context):
        layout = configure_layout(self.layout)

        def _pref_icon_kwargs(key, fallback='PREFERENCES'):
            try:
                kwargs = ui_icon_kwargs(key, fallback=key)
                if int(kwargs.get('icon_value', 0) or 0) > 0:
                    return kwargs
            except FBP_DATA_ERRORS:
                pass
            return {'icon': ui_icon(key) or fbp_icon(fallback)}

        # Fixed presentation: Comfortable responsive rows and Extra Airy spacing.
        def _preference_row_gap():
            return 0.2

        def _preference_section_gap():
            return 0.66

        def _minimal_collapsible(
            parent,
            prop_name,
            title,
            *,
            icon='PREFERENCES',
            icon_value=0,
            major=False,
            boxed=False,
        ):
            # Native Blender sub-panels: same look, drag-to-open and Ctrl+click
            # behavior as the rest of Preferences. The open state still lives
            # in the existing pref_ui_show_* booleans, so it is remembered.
            del major, boxed
            header, body = parent.panel_prop(self, prop_name)
            if int(icon_value or 0) > 0:
                header.label(text=title, icon_value=int(icon_value))
            else:
                header.label(text=title, icon=icon)
            if body is None:
                return None
            configure_layout(body)
            return body

        def _section(parent, prop_name, title, icon_key, fallback='PREFERENCES'):
            icon_kwargs = _pref_icon_kwargs(icon_key, fallback)
            return _minimal_collapsible(
                parent,
                prop_name,
                title,
                icon=icon_kwargs.get('icon', 'NONE'),
                icon_value=icon_kwargs.get('icon_value', 0),
                major=False,
                boxed=True,
            )

        def _row(parent, scale=1.0, gap=True):
            if gap:
                parent.separator(factor=_preference_row_gap())
            return adaptive_row(
                parent,
                context,
                align=False,
                scale=scale,
                threshold=520.0,
            )

        def _category(prop_name, title, icon='PREFERENCES'):
            return _minimal_collapsible(
                layout,
                prop_name,
                title,
                icon=icon,
                major=True,
                boxed=False,
            )

        hint_row(layout, 'Defaults affect new scenes; update the current file from the controls below.', icon='INFO')

        def _diagnostic_row(parent, operator_id, label, icon, report_name):
            row = _row(parent, scale=1.04)
            row.operator(operator_id, text=label, icon=icon)
            copy = row.operator(
                'fbp.copy_diagnostic_messages',
                text='',
                icon='COPYDOWN',
            )
            copy.report_name = report_name
            copy.full_report = True
            return row

        category = _category('pref_ui_show_workflow_category', 'Workflow', 'TOOL_SETTINGS')
        if category:
            body = _section(category, 'pref_ui_show_release', 'Onboarding', 'menu.shift_a_root', 'PRESET')
            if body:
                row = _row(body)
                row.prop(self, 'whats_new_enabled', text='Show After Install / Update', toggle=True, icon=fbp_icon('PRESET'))
                splash = row.operator('fbp.whats_new_prompt', text="What's New", icon=fbp_icon('PRESET'))
                splash.force = True
                splash.start_tutorial = False
                row.operator('fbp.live_tutorial', text='Tutorial', icon='QUESTION')

            body = _section(category, 'pref_ui_show_paths', 'Startup and Paths', 'settings.project_folder', 'FILE_FOLDER')
            if body:
                row = _row(body)
                row.prop(self, 'default_project_path', text='Project Folder')
                row = _row(body)
                row.prop(
                    self,
                    'default_last_directory',
                    text='Import Folder',
                    icon='FOLDER_REDIRECT',
                )
                filepaths = getattr(getattr(context, 'preferences', None), 'filepaths', None)
                if filepaths is not None and hasattr(filepaths, 'save_modified_images'):
                    row = _row(body)
                    row.prop(filepaths, 'save_modified_images', text='Modified Images')
                row = _row(body)
                row.label(text='', **_pref_icon_kwargs('menu.image_plane', 'IMAGE_DATA'))
                row.prop(self, 'default_creation_mode', text='Create Panel')
                row.prop(self, 'default_show_project_tools', text='Expand Project Import', toggle=True, icon='TOOL_SETTINGS')

            body = _section(category, 'pref_ui_show_import', 'Import Defaults', 'menu.multiplane', 'IMAGE_DATA')
            if body:
                row = _row(body)
                row.prop(self, 'default_orientation', text='Orientation', icon=fbp_icon('AXIS_FRONT'))
                row.prop(self, 'default_interpolation', text='Filtering')
                row = _row(body)
                row.prop(self, 'default_emission', text='Emission', toggle=True, icon='LIGHT_SUN')
                row.prop(self, 'default_import_crop_alpha', text='Crop Alpha', toggle=True, icon='IMAGE_ALPHA')
                pad = row.row(align=False)
                pad.enabled = bool(self.default_import_crop_alpha)
                pad.prop(self, 'default_import_crop_alpha_padding', text='Padding', slider=True)
                row = _row(body)
                row.prop(self, 'default_import_merge_held_frames', text='Merge Held Frames', toggle=True, icon='SEQ_STRIP_DUPLICATE')
                row = _row(body)
                row.prop(self, 'default_layer_offset', text='Layer Spacing', slider=True)
                row.prop(self, 'default_fit_to_camera', text='Fit Camera', toggle=True, icon='FULLSCREEN_ENTER')
                row.prop(self, 'default_track_camera', text='Track Camera', toggle=True, icon='CON_CAMERASOLVER')

            body = _section(category, 'pref_ui_show_timing', 'Timing and Playback', 'settings.render_sequence', 'TIME')
            if body:
                row = _row(body)
                row.prop(self, 'default_frame_duration', text='Frames per Image', slider=True)
                row.prop(self, 'default_scene_fps', text='Scene FPS', slider=True)
                row = _row(body)
                row.prop(self, 'default_plane_start_frame_mode', text='New Plane Start', icon='TIME')
                row = _row(body)
                row.prop(self, 'default_playback', text='Animated Playback')
                row = _row(body)
                row.prop(self, 'default_scene_playback_loop_mode', text='Timeline End')
                row.prop(self, 'default_scene_allow_preroll', text='Preroll', toggle=True, icon='PREVIEW_RANGE')
                hint_row(body, 'Scrub Bar, Link Timelines and the playback buttons are now in the Better Timeline add-on.', icon='INFO')

            body = _section(category, 'pref_ui_show_gp_fill', 'Grease Pencil 5.2', 'menu.gp_layer', 'BRUSH_DATA')
            if body:
                row = _row(body)
                row.prop(self, 'default_gp_fill_solver', text='Solver')
                row.prop(self, 'default_gp_fill_auto_remove_guides', text='Remove Guides', toggle=True, icon='TRASH')
                gap = _row(body)
                gap.enabled = self.default_gp_fill_solver == 'DELAUNAY'
                gap.prop(self, 'default_gp_fill_gap_factor', text='Gap Detection', slider=True)
                gap.prop(self, 'default_gp_fill_internal_gaps', text='Internal Gaps', toggle=True, icon='AUTOMERGE_ON')
                draw = _row(body)
                draw.prop(self, 'default_gp_curve_type', text='Draw Curves')
                draw.prop(self, 'default_gp_curve_conversion_threshold', text='Conversion Threshold')
                hint_row(body, 'Quick Shape, the shape tools, Round Corners and the Stroke/Fill colors are now in the Better Grease Pencil add-on.', icon='INFO')

            body = _section(category, 'pref_ui_show_procedural', 'Procedural Planes', 'menu.color_plane', 'MATERIAL')
            if body:
                row = _row(body)
                row.label(text='', **_pref_icon_kwargs('menu.color_plane', 'MATERIAL'))
                row.prop(self, 'default_color_plane_type', text='Plane Type')
                row.prop(self, 'default_color_plane_preset', text='Color Preset')
                if self.default_color_plane_preset == 'CUSTOM':
                    row = _row(body)
                    row.prop(self, 'default_color_plane_color', text='Custom Color')
                row = _row(body)
                row.prop(self, 'default_color_plane_emission', text='Emission', toggle=True, icon='LIGHT_SUN')
                row.prop(self, 'default_gradient_reverse', text='Reverse Gradient', toggle=True, icon='ARROW_LEFTRIGHT')
                row = _row(body)
                row.label(text='', **_pref_icon_kwargs('menu.gradient_plane', 'COLOR'))
                row.prop(self, 'default_gradient_mode', text='Gradient Shape')
                row.prop(self, 'default_gradient_kind', text='Alpha Mode')
                row = _row(body)
                row.prop(self, 'default_gradient_color_a', text='Color A')
                row.prop(self, 'default_gradient_color_b', text='Color B')
                row = _row(body)
                row.prop(self, 'default_gradient_offset_x', text='Offset X', slider=True)
                row.prop(self, 'default_gradient_offset_y', text='Offset Y', slider=True)
                row = _row(body)
                row.prop(self, 'default_gradient_scale_x', text='Scale X', slider=True)
                row.prop(self, 'default_gradient_scale_y', text='Scale Y', slider=True)
                row.prop(self, 'default_gradient_rotation', text='Rotation', slider=True)

        category = _category('pref_ui_show_interface_category', 'Interface', 'PREFERENCES')
        if category:
            body = _section(category, 'pref_ui_show_interface', 'Interface Behavior', 'settings.display', 'PREFERENCES')
            if body:
                row = _row(body)
                row.prop(self, 'interface_language', text='Language')
                row = _row(body)
                row.prop(self, 'default_preview_mode', text='List Previews')
                row = _row(body)
                row.prop(self, 'default_layer_order', text='Layer Order')
                row = _row(body)
                row.prop(self, 'row_hover_preview_size', text='Row Hover Preview')
                row = _row(body)
                row.label(text='Shift+A Frame By Plane', icon='ADD')
                row.prop(self, 'shift_a_menu_position', text='', expand=True)
                hint_row(body, 'Panels use a Comfortable responsive layout; Preferences use Extra Airy spacing.', icon='INFO')

            body = _section(category, 'pref_ui_show_shortcuts', 'Shortcuts', 'settings.shortcuts', 'PREFERENCES')
            if body:
                row = _row(body)
                row.prop(self, 'shortcut_viewport_pie', text='Z · Viewport Pie', toggle=True, icon='SHADING_RENDERED')
                row.prop(self, 'shortcut_tab_layer_edit', text='Tab · Layer Edit', toggle=True, icon='EDITMODE_HLT')
                row = _row(body)
                row.prop(self, 'shortcut_layer_pose', text=f"{primary_shortcut_label('T')} · Layer Pose", toggle=True, icon='POSE_HLT')
                sub = row.row(align=True)
                sub.enabled = bool(self.shortcut_layer_pose)
                sub.prop(self, 'pose_mode_auto_lattice', text='Auto Lattice', toggle=True, icon='MOD_LATTICE')
                row = _row(body)
                row.prop(self, 'shortcut_smooth_fullscreen', text='Ctrl+Space · Smooth Full Screen', toggle=True, icon='FULLSCREEN_ENTER')
                if self.shortcut_viewport_pie:
                    hint_row(
                        body,
                        'All Z Pie controls use Blender native buttons and gesture handling.',
                        icon='INFO',
                    )
                    pie_box = body.box()
                    section_header(pie_box, 'Z Pie Layout', icon='SHADING_RENDERED')
                    row = _row(pie_box)
                    row.prop(self, 'pie_north_content', text='North')
                    row = _row(pie_box)
                    row.prop(self, 'pie_show_south_actions', text='South', toggle=True, icon='TRIA_DOWN')
                    row.prop(self, 'pie_show_masks', text='Masks', toggle=True, icon='MOD_MASK')
                    row.prop(self, 'pie_show_effects', text='Effects', toggle=True, icon='SHADERFX')
                    slots = pie_box.column(align=True)
                    slots.label(text='Effect Slots', icon='COLLAPSEMENU')
                    for index in range(1, 6):
                        slots.menu(
                            f'FBP_MT_quick_effect_slot_{index}',
                            text=f'Slot {index}',
                            icon='SHADERFX',
                        )
                row = _row(body)
                row.prop(self, 'shortcut_duplicate_layer', text='Shift+D · Duplicate', toggle=True, icon='DUPLICATE')
                row.prop(self, 'shortcut_delete_layer', text='X · Delete', toggle=True, icon='TRASH')
                row = _row(body)
                row.prop(self, 'shortcut_group_layers', text=f"{primary_shortcut_label('G')} · Collection", toggle=True, icon='OUTLINER_COLLECTION')
                row = _row(body)
                row.prop(self, 'shortcut_click_through_alpha', text='Click · Through Transparency', toggle=True, icon='RESTRICT_SELECT_OFF')
                row = _row(body)
                row.prop(self, 'rig_show_on_new_layers', text='Legacy Rig on New Layers', toggle=True, icon='MOD_MESHDEFORM')
                row.prop(self, 'rig_select_by_image', text='Rig Layers: Click Image Too', toggle=True, icon='IMAGE_DATA')
                row = _row(body)
                row.prop(self, 'show_layer_cage', text='Transform Box on Selected Layers', toggle=True, icon='SELECT_SET')
                row = _row(body)
                row.prop(self, 'shortcut_gp_alt_s_guard', text=f"{alt_shortcut_label('S')} · GP Radius", toggle=True, icon='OUTLINER_OB_GREASEPENCIL')
                try:
                    import rna_keymap_ui
                    keyconfig = context.window_manager.keyconfigs.addon
                    for keymap in tuple(getattr(keyconfig, 'keymaps', ()) or ()):
                        for keymap_item in tuple(getattr(keymap, 'keymap_items', ()) or ()):
                            if str(getattr(keymap_item, 'idname', '') or '').startswith('fbp.'):
                                rna_keymap_ui.draw_kmi([], keyconfig, keymap, keymap_item, body, 0)
                except (ImportError, AttributeError, RuntimeError, ReferenceError):
                    pass
                hint_row(body, 'Bindings edited here are the same Keymap items shown in Blender Preferences > Keymap.', icon='INFO')

            body = _section(category, 'pref_ui_show_layers', 'Control Panel Position', 'settings.display', 'PROPERTIES')
            if body:
                # Two explicit icon+text toggle buttons are clearer than a four-state
                # enum and allow both locations to be independently enabled/disabled.
                placement = body.row(align=False)
                placement.prop(
                    self,
                    'show_control_panel_n_panel',
                    text='Frame By Plane Tab',
                    toggle=True,
                    icon=fbp_icon('MENU_PANEL'),
                )
                placement.prop(
                    self,
                    'show_control_panel_properties',
                    text='Properties > Tool',
                    toggle=True,
                    icon=fbp_icon('PROPERTIES'),
                )

                controls = body.column(align=False)
                any_location = bool(self.show_control_panel_properties or self.show_control_panel_n_panel)
                controls.enabled = any_location
                header_row = controls.row(align=False)
                header_row.label(text='Visible Control Panels', icon=fbp_icon('PROPERTIES'))
                row = _row(controls)
                row.prop(self, 'show_panel_layers', text='Layers', toggle=True, icon='RENDERLAYERS')
                row.prop(self, 'show_panel_grease_pencil', text='Grease Pencil', toggle=True, icon='OUTLINER_OB_GREASEPENCIL')
                row.prop(self, 'show_panel_layer_settings', text='Layer Settings', toggle=True, icon='TOOL_SETTINGS')
                body.prop(self, 'node_view_annotations', icon='NODETREE')
                if bpy.app.version >= (5, 3, 0):
                    body.prop(self, 'compositor_effects_in_blender_menus', icon='NODE_COMPOSITING')
                if not any_location:
                    hint_row(body, 'Both control-panel locations are disabled. Shift+A, Modifiers, Output and Camera tools remain available.', icon='HIDE_ON')
                else:
                    hint_row(body, 'Properties = Tool tab. N-Panel = dedicated Frame By Plane tab.', icon='INFO')

            body = _section(category, 'pref_ui_show_list_icons', 'List Controls and Icons', 'settings.display', 'PREFERENCES')
            if body:
                row = adaptive_row(body, context, align=False, scale=1.08, threshold=720.0)
                row.prop(self, 'uilist_icon_preset', text='', expand=True)
                alignment = body.row(align=True)
                alignment.prop(
                    self,
                    'uilist_label_alignment',
                    text='Name',
                    expand=True,
                )
                if self.uilist_icon_preset == 'CUSTOM':
                    hint_row(
                        body,
                        'Each list owns its row layout. Toggle icons above and drag the real preview across the name to change sides.',
                        icon='ARROW_LEFTRIGHT',
                    )
                else:
                    hint_row(body, 'Choose Custom or edit any list below to move and hide individual row items.', icon='INFO')

                from .interface_preferences import (
                    UILIST_PROFILES,
                    fbp_draw_uilist_profile_preview,
                )
                for profile_id, profile in UILIST_PROFILES.items():
                    panel_id = f"fbp_preferences_uilist_{profile_id.lower()}"
                    try:
                        profile_header, profile_body = body.panel(panel_id, default_closed=True)
                    except (AttributeError, RuntimeError, TypeError, ValueError):
                        profile_header = body.row(align=False)
                        profile_body = body.column(align=False)
                    profile_header.label(
                        text=str(profile.get('label', profile_id.title())),
                        icon=str(profile.get('icon', 'PRESET')),
                    )
                    edit = profile_header.operator(
                        'fbp.uilist_columns_popup', text='', icon='THREE_DOTS'
                    )
                    edit.profile = profile_id
                    if profile_body is not None:
                        fbp_draw_uilist_profile_preview(
                            profile_body, context, profile_id, draggable=True
                        )
                        action = profile_body.operator(
                            'fbp.uilist_columns_popup',
                            text='Edit Columns',
                            icon='PREFERENCES',
                        )
                        action.profile = profile_id

            body = _section(category, 'pref_ui_show_expanded', 'Expanded Sections', 'settings.display', 'PREFERENCES')
            if body:
                row = _row(body)
                row.prop(self, 'default_color_variants', text='Collection Color Variants', toggle=True, icon='OUTLINER_COLLECTION')
                row.prop(self, 'default_show_project_tools', text='Expand Project Import', toggle=True, icon='TOOL_SETTINGS')
                row = _row(body)
                row.prop(self, 'default_show_gradient_ramp', text='Expand Color Ramp', toggle=True, icon='COLOR')
                row.prop(self, 'default_show_gradient_transform', text='Expand Gradient Transform', toggle=True, icon='EMPTY_ARROWS')

        category = _category('pref_ui_show_camera_render_category', 'Camera & Render', 'CAMERA_DATA')
        if category:
            body = _section(category, 'pref_ui_show_camera', 'Camera Defaults', 'settings.camera_tab', 'CAMERA_DATA')
            if body:
                row = _row(body)
                row.prop(self, 'default_generate_camera', text='Create Camera', toggle=True, icon='CAMERA_DATA')
                row.prop(self, 'default_camera_fit_source_aspect', text='Use Source Aspect', toggle=True, icon='IMAGE_DATA')
                row.prop(self, 'default_camera_pivot', text='Cursor on Camera', toggle=True, icon='PIVOT_CURSOR')
                row = _row(body)
                row.prop(self, 'default_camera_projection', text='Projection', icon=ui_icon('settings.projection'))
                if self.default_camera_projection == 'ORTHO':
                    row.prop(self, 'default_camera_ortho_scale', text='Ortho Scale', slider=True)
                else:
                    row.prop(self, 'default_camera_lens', text='Lens', slider=True)
                row = _row(body)
                row.prop(self, 'default_camera_ratio', text='Output Aspect', icon=ui_icon('settings.camera_frame'))
                if self.default_camera_ratio == 'CUSTOM':
                    row.prop(self, 'default_resolution_x', text='Width', slider=True)
                    row.prop(self, 'default_resolution_y', text='Height', slider=True)
                row = _row(body)
                row.prop(self, 'default_camera_clip_start', text='Clip Start', slider=True)
                row.prop(self, 'default_camera_clip_end', text='Clip End', slider=True)

            body = _section(category, 'pref_ui_show_render', 'Render Defaults', 'settings.render_tab', 'RENDER_ANIMATION')
            if body:
                row = _row(body)
                row.prop(self, 'default_alpha_render_method', text='Alpha Rendering', icon='IMAGE_ALPHA')
                row.prop(self, 'default_render_folder_mode', text='Destination')
                row = _row(body)
                row.prop(self, 'default_render_name_source', text='Base Name')
                row.prop(self, 'default_render_prefix', text='Prefix', icon=ui_icon('layer.sort_alpha'))
                row = _row(body)
                row.prop(self, 'default_render_separator', text='Separator')
                row.prop(self, 'default_render_frame_digits', text='Frame Digits')
                row.prop(self, 'default_render_auto_increment_test', text='New TEST per Render', toggle=True, icon='FILE_REFRESH')
                row = _row(body)
                row.label(text='', icon=ui_icon('settings.output'))
                row.prop(self, 'default_render_output_dir', text='Render Folder')
                row = _row(body)
                row.prop(self, 'default_anisotropic_filter', text='Anisotropic Filtering')
                row = _row(body)
                row.prop(self, 'default_cycles_texture_cache', text='Cycles Texture Cache', toggle=True, icon='TEXTURE')
                auto = row.row(align=False)
                auto.enabled = bool(self.default_cycles_texture_cache)
                auto.prop(self, 'default_cycles_auto_texture_cache', text='Auto Generate', toggle=True, icon='FILE_REFRESH')

        # File actions remain visible before the optional Advanced tools.
        section_gap(layout, _preference_section_gap())
        footer = layout.row(align=False)
        footer.operator('fbp.apply_preferences_to_scene', text='Update Current File', icon=fbp_icon('CHECKMARK'))
        footer.operator('fbp.save_file', text='Save .blend', icon=fbp_icon('FILE_TICK'))

        category = _category('pref_ui_show_advanced_category', 'Advanced', 'MODIFIER')
        if category:
            body = _section(category, 'pref_ui_show_preview_features', 'LTS Feature Scope', 'settings.health', 'CHECKMARK')
            if body:
                scope = body.row(align=False)
                scope.label(text=f'Core target: {FBP_LTS_TARGET_VERSION}', icon='CHECKMARK')
                scope.label(text='Preview features are excluded from the LTS promise', icon='INFO')
                row = _row(body)
                row.prop(self, 'default_preview_compositor', text='Compositor Tools', toggle=True, icon='NODE_COMPOSITING')
                row.prop(self, 'default_preview_procreate_import', text='Procreate', toggle=True, icon='BRUSH_DATA')
                row.prop(self, 'default_preview_generic_mesh_effects', text='Generic Mesh', toggle=True, icon='MESH_DATA')
                scene = getattr(context, 'scene', None)
                if scene is not None:
                    current = body.box()
                    configure_layout(current)
                    current.label(text='Current File', icon='FILE_BLEND')
                    row = _row(current)
                    row.prop(scene, 'fbp_experimental_compositor', text='Compositor Tools', toggle=True, icon='NODE_COMPOSITING')
                    row.prop(scene, 'fbp_preview_procreate_import', text='Procreate', toggle=True, icon='BRUSH_DATA')
                    row.prop(scene, 'fbp_preview_generic_mesh_effects', text='Generic Mesh', toggle=True, icon='MESH_DATA')
                    enabled_preview = [
                        label for label, property_name in (
                            ('Compositor', 'fbp_experimental_compositor'),
                            ('Procreate', 'fbp_preview_procreate_import'),
                            ('Generic Mesh', 'fbp_preview_generic_mesh_effects'),
                        )
                        if bool(getattr(scene, property_name, False))
                    ]
                    status = current.row(align=True)
                    status.alert = bool(enabled_preview)
                    status.label(
                        text=(
                            'Active Preview: ' + ', '.join(enabled_preview)
                            if enabled_preview else 'LTS-only file: no Preview feature enabled'
                        ),
                        icon='INFO' if enabled_preview else 'CHECKMARK',
                    )
                    status.operator('fbp.copy_preview_diagnostics', text='Copy Diagnostics', icon='COPYDOWN')
                    hint_row(current, 'Project Doctor reports every enabled Preview feature.', icon='INFO')

            body = _section(category, 'pref_ui_show_performance', 'Performance and Safety', 'settings.repair', 'MODIFIER')
            if body:
                row = _row(body)
                row.prop(
                    self,
                    'default_auto_clean_orphans',
                    text='Clean Orphaned Runtime Data',
                    toggle=True,
                    icon='MODIFIER',
                )
                filepaths = getattr(getattr(context, 'preferences', None), 'filepaths', None)
                if filepaths is not None and hasattr(filepaths, 'texture_cache_directory'):
                    row = _row(body)
                    row.prop(filepaths, 'texture_cache_directory', text='Cycles Texture Cache')

            body = _section(category, 'pref_ui_show_diagnostics', 'Diagnostics and Repair', 'settings.repair', 'MODIFIER')
            if body:
                # One diagnostic per row, with a dedicated icon-only report copy.
                _diagnostic_row(body, 'fbp.project_health_check', 'Project Doctor', ui_icon('settings.health'), 'FBP_Project_Health')
                _diagnostic_row(body, 'fbp.run_persistence_audit', 'Persistence Audit', 'FILE_TICK', 'FBP_Persistence_Audit')
                row = _row(body)
                row.prop(self, 'show_performance_dashboard', toggle=True, icon='TIME')

                section_gap(body, 0.45)
                maintenance = adaptive_row(body, context, align=False, scale=1.02, threshold=620.0)
                maintenance.alert = True
                maintenance.operator('fbp.relink_from_project_root', icon=ui_icon('settings.relink'), text='Relink Files')
                maintenance.operator('fbp.select_missing_layers', icon=ui_icon('generic.error'), text='Select Missing')

            body = _section(category, 'pref_ui_show_links', 'Updates and Support', 'menu.video_plane', 'MESH_MONKEY')
            if body:
                row = _row(body)
                op = row.operator('fbp.whats_new_prompt', text="What's New", icon=fbp_icon('PRESET'))
                op.force = True
                op.start_tutorial = False
                row.operator('fbp.open_review_page', text='Leave a Review', icon=fbp_icon('SOLO_ON'))
                row.operator('fbp.open_support_page', text='Report a Bug', icon=fbp_icon('GHOST_DISABLED'))

def _initialize_scene_preferences_after_register():
    """Apply preference defaults only after Blender exposes a stable Main.

    ``register()`` can run while ``bpy.data`` is an internal ``_RestrictData``
    proxy. Returning a retry interval lets the safe-task scheduler wait without
    losing startup initialization or raising during extension enable. Retries
    are bounded so a broken Preferences context cannot leave a permanent timer.
    """
    global _preferences_init_attempts
    try:
        data = bpy.data
        scenes = tuple(data.scenes)
        is_saved = bool(data.is_saved)
        context = bpy.context
    except FBP_DATA_ERRORS:
        _preferences_init_attempts += 1
        return 0.10 if _preferences_init_attempts < _PREFERENCES_INIT_RETRY_LIMIT else None

    prefs = fbp_get_addon_preferences(context)
    if prefs is None:
        _preferences_init_attempts += 1
        return 0.10 if _preferences_init_attempts < _PREFERENCES_INIT_RETRY_LIMIT else None

    if bool(getattr(prefs, 'show_control_panel_properties', True)):
        update_interface_preferences_cb(prefs, context)

    if is_saved:
        _preferences_init_attempts = 0
        fbp_mark_scenes_preferences_initialized(scenes)
        return None

    _preferences_init_attempts = 0
    active_scene = getattr(context, "scene", None)
    if active_scene is not None:
        fbp_apply_preferences_to_scene(active_scene, force=False, context=context)
    for scene in scenes:
        if scene == active_scene:
            continue
        fbp_mark_scenes_preferences_initialized((scene,))
    return None


def update_color_plane_color_cb(self, context):
    return _call_core('update_color_plane_color_cb', self, context)

def update_color_plane_preset_cb(self, context):
    return _call_core('update_color_plane_preset_cb', self, context)

def update_color_tag_cb(self, context):
    result = _call_core('update_color_tag_cb', self, context)
    try:
        from .compositor import fbp_schedule_compositor_update
        fbp_schedule_compositor_update(getattr(context, "scene", None))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return result

def get_rig_style_cb(self):
    try:
        return 1 if bool(self.fbp_rig_visible) else 0
    except (AttributeError, ReferenceError, RuntimeError):
        return 0


def set_rig_style_cb(self, value):
    # The style is stored as Use Rig, so files of earlier versions keep
    # their look: a layer that showed its wire opens as Legacy.
    try:
        legacy = int(value) == 1
        if bool(self.fbp_rig_visible) != legacy:
            self.fbp_rig_visible = legacy
        if legacy:
            # Legacy wires are drawn in the layer colour: make sure the
            # viewports show object colours for wires.
            from .layers import set_viewport_object_color
            set_viewport_object_color(bpy.context)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not change the Frame By Plane rig style", exc)


def update_rig_shape_cb(self, context):
    try:
        from .builder import fbp_apply_rig_shape
        fbp_apply_rig_shape(self, getattr(self, "fbp_rig_shape", "DEFAULT"))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not update Frame By Plane rig shape", exc)
    return None

def update_emission_cb(self, context):
    return _call_core('update_emission_cb', self, context)

def update_global_duration_cb(self, context):
    return _call_core('update_global_duration_cb', self, context)

def update_image_duration_cb(self, context):
    return _call_core('update_image_duration_cb', self, context)

def update_gradient_mapping_cb(self, context):
    return _call_core('update_gradient_mapping_cb', self, context)


def update_gradient_controller_cb(self, context):
    try:
        from .materials import fbp_bind_gradient_controller_drivers
        fbp_bind_gradient_controller_drivers(
            self, getattr(self, "fbp_gradient_controller", None)
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not update the Gradient controller", exc)
    return None

def update_image_index_cb(self, context):
    return _call_core('update_image_index_cb', self, context)

def update_interpolation_cb(self, context):
    return _call_core('update_interpolation_cb', self, context)


def update_extend_mode_cb(self, context):
    return _call_core('update_extend_mode_cb', self, context)


def update_frame_preview_color_cb(self, context):
    return _call_core('update_frame_preview_color_cb', self, context)

def update_layer_stack_index_cb(self, context):
    return _call_core('update_layer_stack_index_cb', self, context)


def update_pending_collection_color_cb(self, context):
    """Apply a preview collection color to every direct layer in that setup collection."""
    try:
        if getattr(self, 'row_type', '') != 'GROUP':
            return
        path = (getattr(self, 'collection_path', '') or '').strip()
        if not path:
            return
        from .ui_layout import fbp_apply_pending_collection_color
        fbp_apply_pending_collection_color(context.scene, path, getattr(self, 'collection_color_tag', 'NONE'))
    except ReferenceError:
        return
    except Exception as exc:
        fbp_warn("Could not update pending collection color", exc)

def update_loop_mode_cb(self, context):
    return _call_core('update_loop_mode_cb', self, context)

def update_mute_cb(self, context):
    # Layer mute belongs to the Layer Tree backend. Routing this through core
    # left the UI boolean changed without applying layer visibility.
    return _call_layers('update_mute_cb', self, context)

def _call_geometry_nodes(name, *args, default=None):
    owner = args[0] if args else None
    if fbp_undo_guard_active() or (owner is not None and fbp_is_silent_property_update(owner)):
        return default
    from . import geometry_nodes
    try:
        return getattr(geometry_nodes, name)(*args)
    except ReferenceError:
        return default
    except Exception as exc:
        fbp_warn(f"Geometry Nodes callback failed: {name}", exc)
        return default


def update_mesh_wiggle_enabled_cb(self, context):
    return _call_geometry_nodes('update_mesh_wiggle_enabled_cb', self, context)


_FBP_VIEW_RENDER_PROPERTY_PAIRS = {
    "fbp_mesh_wiggle_subdivisions": "fbp_mesh_wiggle_render_subdivisions",
    "fbp_stop_motion_resolution": "fbp_stop_motion_render_resolution",
    "fbp_cutout_outline_viewport_resolution": "fbp_cutout_outline_render_resolution",
    "fbp_wind_subdivision": "fbp_wind_render_subdivision",
    "fbp_image_relief_subdivision": "fbp_image_relief_render_subdivision",
    "fbp_crystal_subdivision": "fbp_crystal_render_subdivision",
    "fbp_surface_conform_subdivision": "fbp_surface_conform_render_subdivision",
    "fbp_accordion_subdivision": "fbp_accordion_render_subdivision",
    "fbp_sculpt_waves_subdivision": "fbp_sculpt_waves_render_subdivision",
    "fbp_kinetic_tiles_subdivision": "fbp_kinetic_tiles_render_subdivision",
    "fbp_layered_echo_layers": "fbp_layered_echo_render_layers",
    "fbp_frame_stack_slices": "fbp_frame_stack_render_slices",
    "fbp_yarn_columns": "fbp_yarn_render_columns",
    "fbp_frame_stack_detail": "fbp_frame_stack_render_detail",
    "fbp_thickness_viewport_pixels_x": "fbp_thickness_render_pixels_x",
    "fbp_thickness_viewport_pixels_y": "fbp_thickness_render_pixels_y",
    "fbp_text_matrix_viewport_columns": "fbp_text_matrix_render_columns",
    "fbp_text_matrix_viewport_rows": "fbp_text_matrix_render_rows",
    "fbp_sphere_screen_viewport_columns": "fbp_sphere_screen_render_columns",
    "fbp_sphere_screen_viewport_rows": "fbp_sphere_screen_render_rows",
}


def _fbp_raise_render_quality_from_view(owner, prop_name):
    """Keep final-render quality at least as high as an increased View value."""
    render_prop = _FBP_VIEW_RENDER_PROPERTY_PAIRS.get(str(prop_name or ""))
    if not render_prop or not hasattr(owner, render_prop):
        return False
    try:
        view_value = getattr(owner, prop_name)
        render_value = getattr(owner, render_prop)
        if view_value <= render_value:
            return False
        fbp_set_rna_property_silent(owner, render_prop, view_value)
        return True
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def _fbp_active_effect_instance_for_update(owner, effect_id):
    """Return an instance id only for effects with a real per-instance backend.

    Every concrete stack row has a persistent ``instance_id``, including
    SINGLE and Geometry effects. Treating that storage identity as an editable
    shader-instance channel routed all slider changes through
    ``fbp_update_effect_instance_setting_value()``, which deliberately rejects
    SINGLE and non-shader effects. The RNA value changed in the UI, but the
    generated material or modifier was therefore never updated.
    """
    effect_id = str(effect_id or "")
    if not effect_id:
        return ""
    try:
        from .effects_registry import (
            fbp_effect_definition,
            fbp_effect_multi_instance_enabled,
        )
        definition = fbp_effect_definition(effect_id)
        if (
            not fbp_effect_multi_instance_enabled(effect_id)
            or str(definition.get("kind", "") or "").upper() != "SHADER"
        ):
            return ""
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return ""
    try:
        index = int(getattr(owner, "fbp_effects_index", 0) or 0)
        items = getattr(owner, "fbp_effects", ())
        if 0 <= index < len(items):
            item = items[index]
            if (
                str(getattr(item, "row_type", "EFFECT") or "EFFECT") == "EFFECT"
                and str(getattr(item, "effect_id", "") or "") == effect_id
            ):
                return str(getattr(item, "instance_id", "") or "")
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, IndexError):
        pass
    return ""


def _queue_effect_setting_update(self, context, effect_id, prop_name):
    """Queue one user edit without leaking silent/Undo restoration callbacks.

    Blender invokes RNA update callbacks while Undo/Redo restores Object data and
    while Frame By Plane performs guarded internal writes. Queuing those callbacks
    for a later timer replays a transient state after the history operation has
    completed, which can remove or rebuild a newly restored effect or mask.
    """
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return None
    # RNA supplies a live UI context for user edits. Deferred/internal writes
    # use ``None`` or the silent guard and therefore never force viewport mode.
    if context is not None:
        fbp_ensure_effect_preview_mode(context, effect_id)
    _fbp_raise_render_quality_from_view(self, prop_name)
    instance_id = _fbp_active_effect_instance_for_update(self, effect_id)
    try:
        from .fbp_dirty import mark_effect_setting
        if mark_effect_setting(
            self, effect_id, prop_name, context=context,
            controls=not bool(instance_id), instance_id=instance_id,
        ):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    _call_geometry_nodes(
        'update_effect_setting_cb', self, context, effect_id, prop_name, instance_id
    )
    if not instance_id:
        try:
            from .effect_controls import schedule_sync_controls_from_properties
            schedule_sync_controls_from_properties(self, effect_id, create=False)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
    # Blender RNA update callbacks must return None. The backend's changed flag
    # is intentionally not propagated through this callback boundary.
    return None


def update_mesh_wiggle_shade_smooth_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_shade_smooth')


def update_mesh_wiggle_strength_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_strength')


def update_mesh_wiggle_speed_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_speed')


def update_mesh_wiggle_hold_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_hold')


def update_mesh_wiggle_w_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_w')


def update_mesh_wiggle_seed_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_seed')


def update_mesh_wiggle_unique_seed_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_unique_seed')


def update_mesh_wiggle_noise_scale_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_noise_scale')


def update_mesh_wiggle_detail_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_detail')


def update_mesh_wiggle_subdivisions_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_subdivisions')


def update_mesh_wiggle_playback_subdivisions_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_playback_subdivisions')


def update_mesh_wiggle_render_subdivisions_cb(self, context):
    return _queue_effect_setting_update(self, context, 'MESH_WIGGLE', 'fbp_mesh_wiggle_render_subdivisions')


def _make_effect_update_callback(effect_id, prop_name):
    """Create a small RNA update callback for a registered FBP effect property."""
    def _update(self, context):
        return _queue_effect_setting_update(self, context, effect_id, prop_name)
    return _update






def _make_shape_mask_external_null_update(shape):
    shape = str(shape or "SQUARE").upper()
    prefix = shape.lower()
    def _update(self, context):
        if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
            return
        try:
            target = getattr(self, f"fbp_{prefix}_mask_external_null", None)
            if target is not None:
                fbp_set_rna_property_silent(self, f"fbp_{prefix}_mask_follow_bounds", False)
            from .object_masks import sync_shape_mask_external_null
            sync_shape_mask_external_null(self, shape)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            fbp_warn(f"Could not update {shape.title()} Mask external Null", exc)
        fbp_request_redraw(context, area_types={'VIEW_3D'})
    return _update


update_square_mask_external_null_cb = _make_shape_mask_external_null_update("SQUARE")
update_circle_mask_external_null_cb = _make_shape_mask_external_null_update("CIRCLE")
update_triangle_mask_external_null_cb = _make_shape_mask_external_null_update("TRIANGLE")

def _make_object_mask_follow_update(shape, effect_id, prop_name):
    def _update(self, context):
        if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
            return
        try:
            from .object_masks import sync_object_mask_helper_to_bounds
            sync_object_mask_helper_to_bounds(self, shape, force=True)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            fbp_warn("Could not update Shape Mask bounds", exc)
        return _queue_effect_setting_update(self, context, effect_id, prop_name)
    return _update


def _make_object_mask_runtime_update(shape):
    def _update(self, context):
        if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
            return
        try:
            from .object_masks import (
                find_object_mask_helper,
                sync_object_mask_helper_visibility,
            )
            helper = find_object_mask_helper(self, shape)
            if helper is not None:
                sync_object_mask_helper_visibility(helper, owner=self)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            fbp_warn("Could not update Shape Mask helper state", exc)
        fbp_request_redraw(context, area_types={'VIEW_3D'})
    return _update


update_square_mask_follow_bounds_cb = _make_object_mask_follow_update('SQUARE', 'SQUARE_MASK', 'fbp_square_mask_follow_bounds')
update_circle_mask_follow_bounds_cb = _make_object_mask_follow_update('CIRCLE', 'CIRCLE_MASK', 'fbp_circle_mask_follow_bounds')
update_triangle_mask_follow_bounds_cb = _make_object_mask_follow_update('TRIANGLE', 'TRIANGLE_MASK', 'fbp_triangle_mask_follow_bounds')
update_square_mask_runtime_cb = _make_object_mask_runtime_update('SQUARE')
update_circle_mask_runtime_cb = _make_object_mask_runtime_update('CIRCLE')
update_triangle_mask_runtime_cb = _make_object_mask_runtime_update('TRIANGLE')
def update_lattice_effect_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_effect_cb', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_effect_cb', self, context)


def update_lattice_mesh_detail_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_mesh_detail_cb', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_mesh_detail_cb', self, context)


def update_lattice_grid_preset_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_grid_preset_cb', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_grid_preset_cb', self, context)


def update_lattice_custom_loops_u_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_custom_loops_cb', 'U', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_custom_loops_cb', self, context, 'U')


def update_lattice_custom_loops_v_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_custom_loops_cb', 'V', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_custom_loops_cb', self, context, 'V')


def update_lattice_loop_link_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_loop_link_cb', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_loop_link_cb', self, context)


def update_lattice_camera_settings_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_camera_settings_cb', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_camera_settings_cb', self, context)


def update_lattice_visibility_cb(self, context):
    return _call_geometry_nodes('update_lattice_visibility_cb', self, context)


def update_lattice_pins_cb(self, context):
    return _call_geometry_nodes('update_lattice_pins_cb', self, context)


def update_lattice_handle_size_cb(self, context):
    return _call_geometry_nodes('update_lattice_handle_size_cb', self, context)


def update_lattice_pin_stiffness_cb(self, context):
    return _call_geometry_nodes('update_lattice_pin_stiffness_cb', self, context)


def update_lattice_interpolation_cb(self, context):
    try:
        from .fbp_dirty import mark_geometry_callback
        if mark_geometry_callback(self, 'update_lattice_interpolation_cb', context=context, effect_id='LATTICE'):
            return None
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return _call_geometry_nodes('update_lattice_interpolation_cb', self, context)


def _update_camera_track_cb(self, context):
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return
    try:
        from .geometry_nodes import fbp_update_track_to_camera
        fbp_update_track_to_camera(self, getattr(context, 'scene', None))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn('Could not update Track to Camera', exc)

update_camera_billboard_mode_cb = _update_camera_track_cb
update_camera_billboard_flip_cb = _update_camera_track_cb
update_camera_billboard_influence_cb = _update_camera_track_cb


_EFFECT_ANIMATION_IDS = (
    'MESH_WIGGLE',
    'WIND_BENDER',
    'CUTOUT_OUTLINE',
    'FELT_FUZZ',
    'FIBER_TUFTS',
    'KNIT_CROCHET',
    'PAPER_SHARDS',
    'SPHERE_SCREEN',
    'IMAGE_RELIEF',
    'GLASS',
    'CRYSTAL',
    'SURFACE_CONFORM',
    'ACCORDION_FOLD',
    'SCULPT_WAVES',
    'KINETIC_TILES',
    'LAYERED_ECHO',
    'UV_DISTORTION',
    'WAVE_WARP',
    'RIPPLE_DISTORTION',
    'MOSAIC_JITTER',
    'SLICE_SHIFT',
    'NOISE_MASK',
    'VORONOI_MASK',
    'WAVE_MASK',
    'SOLID_MASK',
    'HUE_SATURATION',
    'GRAIN',
    'PAPER_FIBERS',
    'RISO_PRINT',
    'POSTERIZE',
    'DIGITAL_NOISE',
    'DOT_MATRIX',
    'ASCII_MATRIX',
    'ASCII',
    'TEXT_MATRIX',
)

def _effect_animation_property_name(effect_id, suffix):
    return fbp_effect_storage_key("fbp_anim_", effect_id, f"_{suffix}")


def _make_effect_animation_update_callback(effect_id, suffix):
    def _update(self, context):
        if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
            return None
        try:
            from .fbp_dirty import mark_effect_animation_setting
            if mark_effect_animation_setting(self, effect_id, suffix, context=context):
                return None
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
        _call_geometry_nodes(
            'update_effect_animation_setting_cb', self, context, effect_id, suffix
        )
        return None
    return _update


def _register_effect_animation_properties():
    for effect_id in _EFFECT_ANIMATION_IDS:
        _FBP_OBJECT_RNA.assign(
            _effect_animation_property_name(effect_id, 'evolve'),
            BoolProperty(
                name="Evolve", default=False,
                description="Animate the preferred procedural parameter with deterministic non-repeating noise",
                update=_make_effect_animation_update_callback(effect_id, 'evolve'),
            ),
        )
        _FBP_OBJECT_RNA.assign(
            _effect_animation_property_name(effect_id, 'speed'),
            FloatProperty(
                name="Speed", default=1.0, min=-20.0, max=20.0,
                description="Multiplier applied to Evolution. Zero freezes it; negative values reverse the progression",
                update=_make_effect_animation_update_callback(effect_id, 'speed'),
            ),
        )
        _FBP_OBJECT_RNA.assign(
            _effect_animation_property_name(effect_id, 'step'),
            IntProperty(
                name="Stepped", default=4, min=1, max=240,
                description="Number of frames held before a new procedural value is generated. Set to 1 for a new value every frame",
                update=_make_effect_animation_update_callback(effect_id, 'step'),
            ),
        )
        _FBP_OBJECT_RNA.assign(
            _effect_animation_property_name(effect_id, 'seed'),
            IntProperty(
                name="Seed", default=0, min=0, max=999999,
                description="Select the deterministic infinite procedural-noise stream",
                update=_make_effect_animation_update_callback(effect_id, 'seed'),
            ),
        )
        _FBP_OBJECT_RNA.assign(
            _effect_animation_property_name(effect_id, 'unique'),
            BoolProperty(
                name="Unique per Layer", default=False,
                description="Give every layer a persistent independent procedural-noise stream",
                update=_make_effect_animation_update_callback(effect_id, 'unique'),
            ),
        )
        _FBP_OBJECT_RNA.assign(
            _effect_animation_property_name(effect_id, 'layer_seed'),
            IntProperty(
                name="Internal Layer Seed", default=0, min=0, max=2147483647,
                description="Persistent internal seed used by Unique per Layer",
                options={'HIDDEN'},
            ),
        )



def _fbp_mask_source_poll(owner, candidate):
    """Expose only compatible FBP media rigs from the owner's Scene."""
    try:
        if candidate is None or candidate == owner:
            return False
        if (
            not bool(getattr(candidate, "is_fbp_control", False))
            or bool(getattr(candidate, "fbp_is_color_plane", False))
            or getattr(candidate, "fbp_plane_target", None) is None
        ):
            return False
        owner_scenes = tuple(getattr(owner, "users_scene", ()) or ())
        candidate_scenes = tuple(getattr(candidate, "users_scene", ()) or ())
        if owner_scenes and candidate_scenes:
            owner_keys = {int(scene.as_pointer()) for scene in owner_scenes}
            if not any(int(scene.as_pointer()) in owner_keys for scene in candidate_scenes):
                return False
        return True
    except FBP_DATA_ERRORS:
        return False


def _fbp_layer_blend_source_poll(owner, candidate):
    """Expose image-backed and flat Color Plane sources in the same Scene."""
    try:
        if candidate is None or candidate == owner:
            return False
        if (
            not bool(getattr(candidate, "is_fbp_control", False))
            or getattr(candidate, "fbp_plane_target", None) is None
        ):
            return False
        owner_scenes = tuple(getattr(owner, "users_scene", ()) or ())
        candidate_scenes = tuple(getattr(candidate, "users_scene", ()) or ())
        if owner_scenes and candidate_scenes:
            owner_keys = {int(scene.as_pointer()) for scene in owner_scenes}
            if not any(int(scene.as_pointer()) in owner_keys for scene in candidate_scenes):
                return False
        from .layers import fbp_layer_is_blend_source
        return bool(fbp_layer_is_blend_source(candidate))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def update_object_color_plane_cb(self, context):
    return _call_core('update_object_color_plane_cb', self, context)

def update_object_padding_cb(self, context):
    return _call_core('update_object_padding_cb', self, context)

def update_opacity_cb(self, context):
    return _call_core('update_opacity_cb', self, context)

def update_scene_gradient_preview_cb(self, context):
    return _call_core('update_scene_gradient_preview_cb', self, context)

def update_start_frame_cb(self, context):
    return _call_core('update_start_frame_cb', self, context)

def update_track_cb(self, context):
    return _call_core('update_track_cb', self, context)

def update_visibility_cb(self, context):
    return _call_core('update_visibility_cb', self, context)


def get_collection_holdout(self):
    return _call_layers('get_collection_holdout', self, default=False)

def get_collection_locked(self):
    return _call_layers('get_collection_locked', self, default=False)

def get_collection_selected(self):
    return _call_layers('get_collection_selected', self, default=False)

def get_collection_solo(self):
    return _call_layers('get_collection_solo', self, default=False)

def get_collection_visible(self):
    return _call_layers('get_collection_visible', self, default=True)

def get_layer_holdout(self):
    return _call_layers('get_layer_holdout', self, default=False)

def get_layer_plane_locked(self):
    return _call_layers('get_layer_plane_locked', self, default=False)

def get_layer_rig_locked(self):
    return _call_layers('get_layer_rig_locked', self, default=False)

def get_layer_selected(self):
    return _call_layers('get_layer_selected', self, default=False)

def get_layer_solo_view(self):
    return _call_layers('get_layer_solo_view', self, default=False)

def set_collection_holdout(self, value):
    return _call_layers('set_collection_holdout', self, value)

def set_collection_locked(self, value):
    return _call_layers('set_collection_locked', self, value)

def get_collection_plane_locked(self):
    return _call_layers('get_collection_plane_locked', self, default=True)

def set_collection_plane_locked(self, value):
    return _call_layers('set_collection_plane_locked', self, value)

def set_collection_selected(self, value):
    return _call_layers('set_collection_selected', self, value)

def set_collection_solo(self, value):
    return _call_layers('set_collection_solo', self, value)

def set_collection_visible(self, value):
    return _call_layers('set_collection_visible', self, value)

def set_layer_holdout(self, value):
    return _call_layers('set_layer_holdout', self, value)

def set_layer_plane_locked(self, value):
    return _call_layers('set_layer_plane_locked', self, value)

def set_layer_rig_locked(self, value):
    return _call_layers('set_layer_rig_locked', self, value)

def set_layer_selected(self, value):
    return _call_layers('set_layer_selected', self, value)

def set_layer_solo_view(self, value):
    return _call_layers('set_layer_solo_view', self, value)

# SECTION 01 - PropertyGroup: Layer / Image / Pending Setup #

class FBP_LayerItem(PropertyGroup):
    # Runtime layer row: never keep an Object PointerProperty inside the Scene
    # collection. Blender 5.2 can become unstable while Undo frees such nested
    # pointers. Store the readable name plus the current runtime pointer token.
    # The token keeps the row resolvable during the short interval between an
    # Outliner rename and the deferred scene-sync repair.
    obj_name: StringProperty(description="Stored object name used as a compatibility fallback when the direct Frame By Plane object reference is temporarily unavailable.", name="Object Name", default="", options={'SKIP_SAVE'})
    obj_runtime_key: StringProperty(description="Runtime identity token used to resolve renamed or duplicated Frame By Plane objects safely.", name="Runtime Object Key", default="", options={'SKIP_SAVE'})

    @property
    def obj(self):
        name = str(getattr(self, "obj_name", "") or "")
        runtime_key = str(getattr(self, "obj_runtime_key", "") or "")
        if not name:
            return None
        index = _fbp_index.active_name_index()
        candidate = index.data_object(name) if index is not None else bpy.data.objects.get(name)
        if candidate:
            try:
                if (
                    bool(getattr(candidate, "is_fbp_control", False))
                    and (not runtime_key or fbp_obj_matches_runtime_token(candidate, runtime_key))
                ):
                    return candidate
            except FBP_DATA_ERRORS:
                candidate = None
        # Aggressive branch: current layer rows keep object names synchronized.
        # Do not scan every Object by runtime token on each UI access.
        return None

    @obj.setter
    def obj(self, value):
        try:
            self.obj_name = str(getattr(value, "name", "") or "") if value else ""
            self.obj_runtime_key = fbp_obj_runtime_token(value) if value else ""
        except FBP_DATA_ERRORS:
            self.obj_name = ""
            self.obj_runtime_key = ""

    solo:   BoolProperty(description="Temporary solo state for this layer. When any layer is soloed, non-solo Frame By Plane layers are hidden without changing normal visibility.", default=False)
    mute:   BoolProperty(description="Temporary layer mute state used by the Layers UI and visibility synchronization.", default=False, update=update_mute_cb)
    folded: BoolProperty(description="UI-only collapsed state used when displaying grouped layer information.", default=False)

    selected: BoolProperty(
        name="Selected",
        description="Select this layer in the viewport. Click-drag across rows to paint selection",
        get=get_layer_selected,
        set=set_layer_selected)
    rig_locked: BoolProperty(
        name="Lock Rig",
        description="Lock/unlock rig selection. Click-drag across rows to paint locks",
        get=get_layer_rig_locked,
        set=set_layer_rig_locked)
    plane_locked: BoolProperty(
        name="Lock Plane",
        description="Lock/unlock plane selection. Click-drag across rows to paint locks",
        get=get_layer_plane_locked,
        set=set_layer_plane_locked)
    solo_view: BoolProperty(
        name="Solo",
        description="Solo this layer. Click-drag across rows to paint solo visibility",
        get=get_layer_solo_view,
        set=set_layer_solo_view)
    holdout: BoolProperty(
        name="Holdout",
        description="Toggle alpha-aware holdout for this layer. Transparent pixels stay transparent; visible pixels become holdout",
        get=get_layer_holdout,
        set=set_layer_holdout)


def update_text_matrix_quality_cb(self, context):
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return
    preset = str(getattr(self, "fbp_text_matrix_quality", "CUSTOM") or "CUSTOM")
    values = {
        "DRAFT": (24, 48),
        "PREVIEW": (48, 96),
        "FINAL": (72, 160),
    }.get(preset)
    if values:
        fbp_set_rna_property_silent(
            self, "fbp_text_matrix_viewport_columns", values[0]
        )
        fbp_set_rna_property_silent(
            self, "fbp_text_matrix_render_columns", values[1]
        )
        fbp_set_rna_property_silent(self, "fbp_text_matrix_viewport_rows", 0)
        fbp_set_rna_property_silent(self, "fbp_text_matrix_render_rows", 0)
    # Apply columns and the Auto-row reset in one Geometry Nodes evaluation.
    return _call_geometry_nodes('update_text_matrix_grid_settings_cb', self, context)


def get_effect_item_visible(self):
    rig = getattr(self, "id_data", None)
    return bool(_call_geometry_nodes(
        'fbp_effect_item_visible_get', rig, getattr(self, 'effect_id', ''),
        getattr(self, 'instance_id', ''), default=True,
    ))


def set_effect_item_visible(self, value):
    rig = getattr(self, "id_data", None)
    _call_geometry_nodes(
        'fbp_effect_item_visible_set', rig, getattr(self, 'effect_id', ''),
        bool(value), getattr(self, 'instance_id', ''), default=False,
    )



def update_effect_instance_channel_cb(self, context):
    if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
        return None
    _call_geometry_nodes(
        'update_effect_instance_channel_cb', self, context, default=False
    )
    return None


def _make_effect_instance_animation_update_callback(suffix):
    def _update(self, context):
        if fbp_undo_guard_active() or fbp_is_silent_property_update(self):
            return None
        _call_geometry_nodes(
            'update_effect_instance_animation_setting_cb',
            self, context, suffix, default=False,
        )
        return None
    return _update


class FBP_EffectInstanceChannel(PropertyGroup):
    """Stable, keyframeable value owned by one concrete effect instance.

    Entries are tombstoned instead of removed so Blender F-Curve data paths do
    not change when effects are reordered or another instance is deleted.
    """

    active: BoolProperty(default=True, options={'HIDDEN'})
    effect_id: StringProperty(default='', options={'HIDDEN'})
    instance_id: StringProperty(default='', options={'HIDDEN'})
    property_name: StringProperty(default='', options={'HIDDEN'})
    socket_name: StringProperty(default='', options={'HIDDEN'})
    value_kind: EnumProperty(
        items=(
            ('FLOAT', 'Float', ''),
            ('POSITIVE', 'Positive', ''),
            ('FACTOR', 'Factor', ''),
            ('ANGLE', 'Angle', ''),
            ('INT', 'Integer', ''),
            ('BOOL', 'Boolean', ''),
        ),
        default='FLOAT',
        options={'HIDDEN'},
    )
    float_value: FloatProperty(
        name='Value', default=0.0, min=-1000000.0, max=1000000.0,
        update=update_effect_instance_channel_cb,
    )
    positive_value: FloatProperty(
        name='Value', default=0.0, min=0.0, max=1000000.0,
        update=update_effect_instance_channel_cb,
    )
    factor_value: FloatProperty(
        name='Value', default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        update=update_effect_instance_channel_cb,
    )
    angle_value: FloatProperty(
        name='Value', default=0.0, min=-1000.0, max=1000.0, subtype='ANGLE',
        update=update_effect_instance_channel_cb,
    )
    int_value: IntProperty(
        name='Value', default=0, min=-2147483647, max=2147483647,
        update=update_effect_instance_channel_cb,
    )
    bool_value: BoolProperty(
        name='Value', default=False, update=update_effect_instance_channel_cb,
    )


class FBP_EffectInstanceAnimation(PropertyGroup):
    """Procedural animation settings for one concrete MULTI instance."""

    active: BoolProperty(default=True, options={'HIDDEN'})
    effect_id: StringProperty(default='', options={'HIDDEN'})
    instance_id: StringProperty(default='', options={'HIDDEN'})
    evolve: BoolProperty(
        name='Animate', default=False,
        description='Animate this concrete effect instance independently',
        update=_make_effect_instance_animation_update_callback('evolve'),
    )
    speed: FloatProperty(
        name='Speed', default=1.0, min=-20.0, max=20.0,
        description='Evolution speed for this concrete effect instance',
        update=_make_effect_instance_animation_update_callback('speed'),
    )
    step: IntProperty(
        name='Stepped', default=4, min=1, max=240,
        description='Number of timeline frames held by this instance',
        update=_make_effect_instance_animation_update_callback('step'),
    )
    seed: IntProperty(
        name='Seed', default=0, min=0, max=999999,
        description='Deterministic procedural stream used by this instance',
        update=_make_effect_instance_animation_update_callback('seed'),
    )
    unique: BoolProperty(
        name='Unique per Layer', default=False,
        description='Offset this instance by the persistent seed of its layer',
        update=_make_effect_instance_animation_update_callback('unique'),
    )
    layer_seed: IntProperty(
        name='Internal Layer Seed', default=0, min=0, max=2147483647,
        options={'HIDDEN'},
    )
    amount: FloatProperty(
        name='Evolution Amount', default=1.0, min=-100000.0, max=100000.0,
        options={'HIDDEN'},
        update=_make_effect_instance_animation_update_callback('amount'),
    )


class FBP_EffectItem(PropertyGroup):
    """Runtime mirror of a supported geometry or shader effect.

    Modifiers and tagged shader group nodes remain the source of truth. These
    lightweight rows are rebuilt for the UIList after material or effect-stack
    changes so stale interface data is never retained.
    """
    row_type: EnumProperty(
        name="Row Type",
        description="Internal UI row type used to display real folder rows separately from their member effects",
        items=(
            ('EFFECT', "Effect", "A concrete shader or Geometry Nodes effect"),
            ('GROUP', "Folder", "A persistent Effect Group folder row"),
        ),
        default='EFFECT',
        options={'SKIP_SAVE'},
    )
    effect_id: StringProperty(description="Internal stable identifier of the Frame By Plane effect targeted by this action.", name="Effect ID", default="", options={'SKIP_SAVE'})
    row_uid: StringProperty(
        name="Effect Stack Row ID",
        description="Deterministic runtime identity used to preserve selection anchors when effect rows are rebuilt or reordered",
        default="",
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    instance_id: StringProperty(
        name="Effect Instance ID",
        description="Persistent identity of the concrete effect instance represented by this stack row",
        default="",
        options={'SKIP_SAVE'},
    )
    group_id: StringProperty(
        name="Effect Group ID",
        description="Persistent organizational group assigned to this effect",
        default="",
        options={'SKIP_SAVE'},
    )
    group_name: StringProperty(
        name="Effect Group",
        description="Display name of the organizational Effect Group",
        default="",
        options={'SKIP_SAVE'},
    )
    group_is_first: BoolProperty(
        name="First Group Member",
        description="Internal UI flag marking the first visible member of an Effect Group",
        default=False,
        options={'SKIP_SAVE'},
    )
    group_collapsed: BoolProperty(
        name="Group Collapsed",
        description="Transient read-only mirror of the Effect Group collapse state used while drawing the stack",
        default=False,
        options={'SKIP_SAVE'},
    )
    group_member_count: IntProperty(
        name="Group Member Count",
        description="Transient number of effects represented by this Effect Group row",
        default=0,
        min=0,
        options={'SKIP_SAVE'},
    )
    label: StringProperty(description="User-facing label displayed for this runtime effect-stack entry.", name="Effect", default="Effect", options={'SKIP_SAVE'})
    is_selected: BoolProperty(
        name="Select Effect",
        description="Include this effect in grouped stack actions. When no checkbox is selected, actions use the active row",
        default=False,
        options={'SKIP_SAVE'},
    )
    visible: BoolProperty(
        name="Visible",
        description="Show or hide this effect everywhere, in both the viewport and final render. Click-drag across eye icons to paint visibility",
        get=get_effect_item_visible,
        set=set_effect_item_visible,
        options={'SKIP_SAVE'},
    )


class FBP_EffectGroupItem(PropertyGroup):
    """Persistent organizational metadata for one logical Effect Group."""

    group_id: StringProperty(
        name="Group ID",
        description="Persistent identity shared by the effects assigned to this group",
        default="",
    )
    group_name: StringProperty(
        name="Group Name",
        description="Display name reserved for the Effect Groups interface",
        default="Effect Group",
    )
    collapsed: BoolProperty(
        name="Collapsed",
        description="Store whether this group is collapsed in the Effects Stack",
        default=False,
    )
    color_tag: EnumProperty(
        name="Color Tag",
        description="Color used by the Effect Group folder icon",
        items=COLLECTION_COLOR_ENUM_ITEMS,
        default='NONE',
    )


class FBP_ImageItem(PropertyGroup):
    name:        StringProperty(description="User-facing name stored for this Frame By Plane list entry.", name="Name", default="Image")
    duration:    IntProperty(
        name="Duration",
        description="Number of timeline frames this image/frame stays visible. Dragging is limited to 128; type a larger value when needed",
        default=2,
        min=1,
        soft_max=128,
        update=update_image_duration_cb,
    )
    is_selected: BoolProperty(name="Select", description="Include this frame in frame-list actions such as duplicate, split, sort or delete", default=True)
    is_empty:    BoolProperty(name="Empty", description="Marks this row as a transparent placeholder frame", default=False)
    filepath:    StringProperty(name="File", description="External image or video path used by this logical frame. Frame By Plane links the source and never deletes the file from disk.", subtype='FILE_PATH', default="")
    image:        PointerProperty(name="Image", description="Persistent Blender Image used by Cutout Plane entries", type=bpy.types.Image)
    image_name:   StringProperty(name="Image Data-Block", description="Fallback datablock name for Cutout Plane compatibility", default="")
    managed_image: BoolProperty(name="Managed Buffer", description="Allow Frame By Plane to release inactive CPU/GPU buffers for this external Cutout image", default=False)
    source_width: IntProperty(name="Source Width", description="Cached source width used without decoding the image again", default=0, min=0)
    source_height: IntProperty(name="Source Height", description="Cached source height used without decoding the image again", default=0, min=0)
    stable_id:    StringProperty(name="Stable ID", description="Persistent unique identifier for this frame or drawing row, used to preserve selection, active state and animation references when lists are reordered, duplicated or rebuilt.", default="")
    procedural_kind: EnumProperty(
        name="Frame Type",
        description="Internal type for procedural color/gradient frame rows",
        items=[
            ('AUTO', "Auto", "Infer the procedural frame type from its material"),
            ('SOLID', "Color", "Solid color procedural frame"),
            ('GRADIENT', "Gradient", "Gradient procedural frame"),
            ('HOLDOUT', "Holdout", "Holdout procedural frame"),
        ],
        default='AUTO')
    preview_color_a: FloatVectorProperty(
        name="Color A",
        description="Editable procedural frame color used by the Frames UIList",
        subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(1.0, 1.0, 1.0, 1.0),
        update=update_frame_preview_color_cb)
    preview_color_b: FloatVectorProperty(
        name="Color B",
        description="Editable second procedural frame color for gradient frames",
        subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(1.0, 1.0, 1.0, 1.0),
        update=update_frame_preview_color_cb)


class FBP_LayerTreeRowItem(PropertyGroup):
    """Virtual row used by the Layers UIList tree.

    The real layer data remains in Scene.fbp_layers and Collection/Object
    properties. These rows exist only so the Layer Stack can be drawn as a
    real Blender UIList with collapsible collection headers.
    """
    row_type: EnumProperty(description="Internal row category used to distinguish collection, layer and setup rows in Frame By Plane UI lists.",
        name="Row Type",
        items=[
            ('GROUP', "Collection", "Collection header row"),
            ('LAYER', "Layer", "Frame By Plane layer row"),
            ('GP_CANVAS', "Grease Pencil", "Grease Pencil canvas linked to a Frame By Plane layer"),
            ('GP_LAYER', "Grease Pencil Layer", "Internal layer inside a Grease Pencil canvas"),
        ],
        default='LAYER'
    )
    name: StringProperty(description="User-facing name stored for this Frame By Plane list entry.", name="Display Name", default="")
    collection_name: StringProperty(description="Name of the Blender or pending setup collection targeted by this action.", name="Collection Name", default="")
    rig_name: StringProperty(description="Name of the Frame By Plane control rig targeted by this action. Stored only long enough to resolve the object safely.", name="Rig Name", default="")
    canvas_name: StringProperty(description="Name of the linked Grease Pencil canvas represented by this virtual layer row.", name="Canvas Name", default="")
    gp_layer_name: StringProperty(description="Name of the internal Grease Pencil layer represented by this virtual row.", name="Grease Pencil Layer Name", default="")
    layer_index: IntProperty(description="Index of the corresponding Frame By Plane layer in the scene runtime layer list.", name="Layer Index", default=-1)
    depth: IntProperty(description="Cached hierarchy indentation depth used to draw this tree row.", name="Depth", default=0, min=0)
    layer_count: IntProperty(description="Cached number of Frame By Plane plane layers contained in this collection row.", name="Plane Layer Count", default=0, min=0)
    gp_count: IntProperty(description="Cached number of Grease Pencil drawing layers contained in this collection row.", name="Grease Pencil Layer Count", default=0, min=0)
    child_count: IntProperty(description="Cached number of direct child collections represented by this collection.", name="Child Collection Count", default=0, min=0)
    list_domain: EnumProperty(
        name="Layer List Domain",
        description="Runtime list ownership used to keep Plane and Grease Pencil collection trees completely separate",
        items=[
            ('PLANES', "Planes", "Collection belongs to the plane Layer List"),
            ('GP', "Grease Pencil", "Collection belongs to the Grease Pencil Layer List"),
        ],
        default='PLANES',
        options={'SKIP_SAVE'},
    )
    empty_managed_path: BoolProperty(
        name="Empty Managed Group Path",
        description="Whether this collection row is part of the visible path to an empty Frame By Plane group",
        default=False,
        options={'SKIP_SAVE'},
    )
    collection_collapsed: BoolProperty(name="Collection Collapsed", default=False, options={'SKIP_SAVE'})
    collection_visible: BoolProperty(name="Collection Visible", default=True, options={'SKIP_SAVE'})
    collection_solo: BoolProperty(name="Collection Solo", default=False, options={'SKIP_SAVE'})
    collection_holdout: BoolProperty(name="Collection Holdout", default=False, options={'SKIP_SAVE'})
    collection_plane_locked: BoolProperty(name="Collection Plane Locked", default=True, options={'SKIP_SAVE'})
    collection_locked: BoolProperty(name="Collection Locked", default=False, options={'SKIP_SAVE'})
    collection_selected: BoolProperty(name="Collection Selected", default=False, options={'SKIP_SAVE'})
    collection_color_tag: StringProperty(name="Collection Color Tag", default="NONE", options={'SKIP_SAVE'})


class FBP_PendingPlaneItem(PropertyGroup):
    stable_id: StringProperty(
        name="Setup Row ID",
        description="Persistent identity used to preserve the active Multiplane Setup row after sorting, collapse, reorder or deletion",
        default="",
        options={'HIDDEN'},
    )
    name:          StringProperty(name="Name", description="Editable name assigned to the Frame By Plane control rig and generated layer when this pending Multiplane Setup entry is built.", default="New Layer")
    collection_name: StringProperty(name="Collection", description="Collection name that will receive this pending layer during Multiplane generation. Editing it reorganizes only the setup preview until generation.", default="")
    directory:     StringProperty(name="Source Folder", description="Folder containing the images for this pending layer")
    files_str:     StringProperty(name="Files", description="Internal list of image files that will become this layer sequence")
    is_selected: BoolProperty(
        name="Select Setup Layer",
        description="Include this pending layer in grouped Multiplane Setup actions such as Reverse Selected Order",
        default=False,
    )
    follow_collection_color: BoolProperty(
        name="Follow Collection Color",
        description="Internal import rule: inherit the target collection color instead of keeping an independent layer color",
        default=True,
    )
    fbp_color_tag: EnumProperty(name="Color Tag", description="Color tag to assign to the generated rig and collection", items=fbp_color_tag_enum_items, default=0)
    source_from_layered: BoolProperty(
        name="Layered Document Source",
        description="Internal flag indicating that this setup row was extracted from a layered source document",
        default=False,
    )
    source_document: StringProperty(
        name="Source Document",
        description="Original layered document that produced this cached image",
        subtype='FILE_PATH',
        default="",
    )
    source_layer_path: StringProperty(
        name="Source Layer Path",
        description="Original group and layer path inside the layered document",
        default="",
    )
    source_layer_kind: StringProperty(
        name="Source Layer Type",
        description="Original layered-document source type such as PSD pixel, smart object, Procreate pixel or preview fallback",
        default="",
    )
    source_layer_visible: BoolProperty(
        name="Source Layer Visible",
        description="Visibility stored in the original layered document",
        default=True,
    )
    source_layer_opacity: FloatProperty(
        name="Source Layer Opacity",
        description="Effective opacity inherited from the source layer and its parent groups",
        default=1.0, min=0.0, max=1.0,
    )
    source_blend_mode: StringProperty(
        name="Source Blend Mode",
        description="Source blend mode stored for diagnostics and future material mapping",
        default="NORMAL",
    )
    source_is_clipping: BoolProperty(
        name="Source Clipping Layer",
        description="Original layered-document layer was clipped to the alpha of the layer below",
        default=False,
    )
    source_mask_file: StringProperty(
        name="Source Layer Mask",
        description="Extracted full-canvas raster mask associated with this source layer",
        subtype='FILE_PATH',
        default="",
    )
    source_blend_supported: BoolProperty(
        name="Transfer Source Blend",
        description="Source blend mode has a supported Frame By Plane material mapping",
        default=False,
    )
    source_cache_key: StringProperty(
        name="Source Revision",
        description="Revision key of the layered document used to create this cached PNG",
        default="",
    )
    source_preset: StringProperty(
        name="Import Preset",
        description="Source workflow preset used to prepare this Multiplane Setup row",
        default="",
    )
    source_frame_numbers_str: StringProperty(
        name="Source Frame Numbers",
        description="Internal ordered source drawing/frame numbers preserved by animation export presets",
        default="",
    )
    source_durations_str: StringProperty(
        name="Source Exposures",
        description="Internal per-frame exposure durations prepared before Multiplane generation",
        default="",
    )
    source_flattened_group: BoolProperty(
        name="Flattened PSD Group",
        description="Whether this plane represents a complex PSD group flattened to preserve its appearance",
        default=False,
    )
    source_warnings: StringProperty(
        name="Layer Import Warnings",
        description="Compatibility notes produced while extracting this PSD, PSB or Procreate layer",
        default="",
    )


class FBP_PendingTreeRowItem(PropertyGroup):
    """Virtual row used by the Multiplane Setup UIList tree.

    The real import data remains in Scene.fbp_pending_planes. These rows are
    rebuilt only for display, so the UIList can show folder headers and
    collapsible children without changing the actual import model.
    """
    row_type: EnumProperty(description="Internal row category used to distinguish collection, layer and setup rows in Frame By Plane UI lists.",
        name="Row Type",
        items=[
            ('GROUP', "Group", "Folder header row"),
            ('LAYER', "Layer", "Importable image layer row"),
        ],
        default='LAYER'
    )
    name: StringProperty(description="User-facing name stored for this Frame By Plane list entry.", name="Display Name", default="")
    collection_path: StringProperty(description="Serialized setup collection path used to rebuild nested Multiplane hierarchy before generation.", name="Collection Path", default="")
    pending_index: IntProperty(description="Index of the source Multiplane Setup layer represented by this flattened preview row.", name="Pending Layer Index", default=-1)
    depth: IntProperty(description="Cached hierarchy indentation depth used to draw this tree row.", name="Depth", default=0, min=0)
    file_count: IntProperty(description="Cached number of media files represented by this setup row, used for responsive UI display.", name="Frame Count", default=0, min=0)
    layer_count: IntProperty(description="Cached number of Frame By Plane layers contained in this collection row.", name="Layer Count", default=0, min=0)
    child_count: IntProperty(description="Cached number of direct or nested child rows represented by this collection.", name="Child Count", default=0, min=0)
    can_move_up: BoolProperty(description="Whether this pending setup layer can move upward inside its current collection.", name="Can Move Up", default=False, options={'SKIP_SAVE'})
    can_move_down: BoolProperty(description="Whether this pending setup layer can move downward inside its current collection.", name="Can Move Down", default=False, options={'SKIP_SAVE'})
    can_toggle_structure: BoolProperty(description="Whether this setup row can be converted between an animated sequence and a collection of still planes.", name="Can Split or Merge", default=False, options={'SKIP_SAVE'})
    collection_color_editable: BoolProperty(description="Whether the collection color control can be edited from this Multiplane Setup row.", name="Editable Collection Color", default=True, options={'SKIP_SAVE'})
    collection_color_tag: EnumProperty(
        name="Collection Color",
        description="Color tag that will be assigned to this generated collection",
        items=COLLECTION_COLOR_ENUM_ITEMS,
        default='NONE',
        update=update_pending_collection_color_cb,
        options={'SKIP_SAVE'},
    )


class FBP_GenerationRenameItem(PropertyGroup):
    stable_id: StringProperty(
        name="Report Row ID",
        description="Runtime identity used to preserve the active generation-report row across refreshes",
        default="",
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    rig_name: StringProperty(description="Name of the Frame By Plane control rig targeted by this action. Stored only long enough to resolve the object safely.", name="Rig Name", default="", options={'SKIP_SAVE'})
    display_name: StringProperty(description="User-facing sequence name shown in the generation repair report.", name="Sequence", default="", options={'SKIP_SAVE'})
    message: StringProperty(description="Diagnostic message describing the sequence or generation problem.", name="Issue", default="", options={'SKIP_SAVE'})
    preview_files: StringProperty(description="Compact list of example filenames shown for this generation problem.", name="Files", default="", options={'SKIP_SAVE'})
    is_renamed: BoolProperty(description="Whether this reported sequence has already been repaired by the safe rename operation.", name="Renamed", default=False, options={'SKIP_SAVE'})
    selected: BoolProperty(
        name="Selected",
        description="Include this report row in a multi-row selection",
        default=False,
        options={'SKIP_SAVE'},
    )


# SECTION 02 - Scene / Collection / Object property registration #


def _deactivate_compositor_deferred(scene_name):
    scene = bpy.data.scenes.get(scene_name)
    if scene is not None and not bool(getattr(scene, "fbp_experimental_compositor", False)):
        from .compositor import fbp_deactivate_compositor
        try:
            fbp_deactivate_compositor(scene)
        except FBP_DATA_ERRORS:
            pass
    return None


def update_experimental_compositor_cb(self, _context):
    """Keep preview-only sections inaccessible while their gate is disabled."""
    try:
        if not bool(getattr(self, "fbp_experimental_compositor", False)):
            if str(getattr(self, "fbp_settings_section", "PROJECT") or "PROJECT") == "COMPOSITOR":
                self.fbp_settings_section = 'MAINTENANCE'
            # Turning the tools off must also stop the managed compositor.
            # Removing View Layers from an RNA update is unsafe while panels
            # draw them, so the Compositor button does it directly and other
            # paths defer it.
            if bool(getattr(self, "fbp_compositor_enabled", False)):
                from .safe_tasks import schedule_once
                scene_name = str(self.name)
                schedule_once(
                    f"fbp_compositor_off:{scene_name}",
                    lambda: _deactivate_compositor_deferred(scene_name),
                    first_interval=0.0,
                )
    except FBP_DATA_ERRORS:
        pass

def _register_builtin_effect_properties():
    """Object properties of the built-in effects (effect_properties.py)."""
    module_name = f"{__package__}.effect_properties"
    if module_name in sys.modules:
        importlib.reload(sys.modules[module_name])
    from .effect_properties import register_effect_properties
    register_effect_properties()


def register_properties():
    from .camera_output import (
        CAMERA_RESOLUTION_ITEMS, camera_aspect_get, camera_aspect_set,
        camera_resolution_get, camera_resolution_set,
        camera_width_get, camera_width_set, camera_height_get, camera_height_set,
        FBP_CameraFormatPreset,
    )
    _FBP_SCENE_RNA.fbp_playback_light_mode = EnumProperty(
        name="Light Playback",
        description=(
            "Pause Mesh effects in the viewport while the timeline plays, so playback keeps its frame rate. "
            "They come back when playback stops. Renders and saved settings never change"
        ),
        items=(
            ("OFF", "Off", "Play every effect at full cost"),
            ("HEAVY", "Heavy Effects", "Pause Mesh effects that took more than 4 ms to evaluate"),
            ("ALL", "All Mesh Effects", "Pause every Mesh effect while playing"),
        ),
        default="HEAVY",
        options=set(),
    )
    _FBP_SCENE_RNA.fbp_camera_aspect = StringProperty(
        name="Aspect Ratio", description="Output shape, landscape by default. Use Swap Dimensions for portrait. Keeps the longest pixel dimension; accounts for non-square pixels",
        get=camera_aspect_get, set=camera_aspect_set, options=set())
    _FBP_SCENE_RNA.fbp_camera_resolution = EnumProperty(
        name="Resolution", description="Pixel budget on the longest side, independent of aspect ratio. HD is 1920, 2K is 2048, 4K/8K use UHD dimensions",
        items=CAMERA_RESOLUTION_ITEMS, get=camera_resolution_get,
        set=camera_resolution_set, options=set())
    _FBP_SCENE_RNA.fbp_camera_width = IntProperty(
        name="Width", description="Width in pixels; linked height follows the aspect ratio. Switches resolution to Custom",
        min=4, max=65536, get=camera_width_get, set=camera_width_set, options=set())
    _FBP_SCENE_RNA.fbp_camera_height = IntProperty(
        name="Height", description="Height in pixels; linked width follows the aspect ratio. Switches resolution to Custom",
        min=4, max=65536, get=camera_height_get, set=camera_height_set, options=set())
    _FBP_SCENE_RNA.fbp_camera_dimensions_linked = BoolProperty(
        name="Link Dimensions", default=True, options=set(),
        description="Keep the current aspect ratio when editing either pixel dimension. Unlinked edits create a Custom aspect")
    _FBP_SCENE_RNA.fbp_camera_format_presets = CollectionProperty(type=FBP_CameraFormatPreset)
    _FBP_SCENE_RNA.fbp_last_directory = StringProperty(name="Last Folder", description="Last folder used by Frame By Plane file browsers", subtype='DIR_PATH', default="")
    _FBP_SCENE_RNA.fbp_effect_mask_edit_target = StringProperty(
        name="Effect Mask Editor",
        description="Transient 2D effect whose local masks are expanded below the Effects Stack",
        default="", options={'SKIP_SAVE'},
    )
    _FBP_SCENE_RNA.fbp_project_path = StringProperty(
        name="Project Folder", description="Root folder used for project import, relinking, generated render folders and health checks", subtype='DIR_PATH', default="", update=update_render_output_path_cb)
    _FBP_SCENE_RNA.fbp_parent_import_path = StringProperty(
        name="Project Folder", description="Root folder currently represented by Multiplane Setup. It is used for relative paths, rescanning and relinking without copying source media.", subtype='DIR_PATH')
    _FBP_SCENE_RNA.fbp_cam_ratio = EnumProperty(description="Select the output aspect-ratio preset used when Frame By Plane creates or configures a camera. The preset updates render width and height while Custom keeps the current resolution.",
        name="Camera Ratio",
        items=CAMERA_RATIO_ITEMS,
        default='4_3',
        update=update_camera_ratio_cb)
    _FBP_SCENE_RNA.fbp_camera_projection = EnumProperty(
        name="Camera Projection",
        description="Projection used by newly generated Frame By Plane cameras",
        items=CAMERA_PROJECTION_ITEMS,
        default='PERSP',
        update=update_camera_projection_cb)
    _FBP_SCENE_RNA.fbp_camera_lens = FloatProperty(
        name="Perspective Lens",
        description="Lens in millimeters used by newly generated perspective cameras",
        default=50.0, min=1.0, max=500.0,
        update=update_camera_lens_cb)
    _FBP_SCENE_RNA.fbp_camera_ortho_scale = FloatProperty(
        name="Orthographic Scale",
        description="View scale used by newly generated orthographic cameras",
        default=10.0, min=0.001, soft_max=100.0,
        update=update_camera_ortho_scale_cb)
    _FBP_SCENE_RNA.fbp_camera_clip_start = FloatProperty(
        name="Clip Start", description="Near clipping distance for newly generated cameras",
        default=0.1, min=0.001, soft_max=10.0, unit='LENGTH',
        update=update_camera_clipping_cb)
    _FBP_SCENE_RNA.fbp_camera_clip_end = FloatProperty(
        name="Clip End", description="Far clipping distance for newly generated cameras",
        default=1000.0, min=1.0, soft_max=10000.0, unit='LENGTH',
        update=update_camera_clipping_cb)
    _FBP_SCENE_RNA.fbp_show_previews = BoolProperty(
        name="List Thumbnails",
        description="Show thumbnails inside layer, frame and Cutout library lists; the large active Cutout preview always remains visible",
        default=False,
        update=update_show_previews_cb,
    )
    _FBP_SCENE_RNA.fbp_thumbnail_crop_alpha = BoolProperty(
        name="Crop Transparent Edges",
        description="Trim the transparent border of image thumbnails so the drawn subject fills the preview instead of the empty canvas",
        default=True,
        update=update_thumbnail_crop_alpha_cb,
    )
    _FBP_SCENE_RNA.fbp_thumbnail_background_enabled = BoolProperty(
        name="Thumbnail Background",
        description="Place all Frame By Plane image thumbnails over the selected background color",
        default=False,
    )
    _FBP_SCENE_RNA.fbp_thumbnail_background_color = FloatVectorProperty(
        name="Thumbnail Background Color",
        description="Color shown behind transparent pixels in all Frame By Plane image thumbnails",
        subtype='COLOR', size=3, min=0.0, max=1.0,
        default=(1.0, 1.0, 1.0),
    )
    _FBP_SCENE_RNA.fbp_show_color_previews = BoolProperty(name="Color Previews", description="Show color/gradient chips in Layer and Frame lists instead of generic procedural icons", default=True)
    _FBP_SCENE_RNA.fbp_sort_layers_alpha = BoolProperty(
        name="A-Z",
        description="Sort layers and collections alphabetically instead of by camera distance",
        default=False)
    _FBP_SCENE_RNA.fbp_auto_clean_orphans = BoolProperty(
        name="Auto-clean Orphan Frame By Plane Objects",
        description="After normal deletion, remove orphan FBP planes and safely purge unused FBP mesh/material datablocks. Image datablocks and files on disk are never deleted automatically",
        default=True)
    _FBP_SCENE_RNA.fbp_show_create_tools = BoolProperty(name="Create Tools", description="Show additional tools in the current creation workflow", default=False)
    _FBP_SCENE_RNA.fbp_sequence_show_animation = BoolProperty(
        name="Playback",
        description="Expand the Sequence panel playback controls for all Frame By Plane layers in this scene",
        default=True,
    )
    _FBP_SCENE_RNA.fbp_alpha_render_method = EnumProperty(
        name="Alpha Rendering",
        description="Surface transparency method used by Frame By Plane materials. Auto selects depth-safe Dithered alpha",
        items=ALPHA_RENDER_METHOD_ITEMS,
        default='AUTO',
        update=update_alpha_render_method_cb,
    )
    _FBP_SCENE_RNA.fbp_render_advanced = BoolProperty(
        name="Advanced Render",
        description=(
            "Let Frame By Plane build the render folder and file name and write "
            "them into Blender's Output path. Off: Blender's own Output settings "
            "are used unchanged"
        ),
        default=False,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_use_folder = BoolProperty(
        name="Use Folder",
        description="Build the render folder here. Off: frames are written straight into the Project Folder",
        default=True,
        update=_render_section_toggle_cb("fbp_render_show_folder"),
    )
    _FBP_SCENE_RNA.fbp_render_use_file_naming = BoolProperty(
        name="Use File Naming",
        description="Build the file name here. Off: files are named with the frame number only",
        default=True,
        update=_render_section_toggle_cb("fbp_render_show_file_naming"),
    )
    _FBP_SCENE_RNA.fbp_render_use_prefix = BoolProperty(
        name="Use Prefix",
        description="Include the Prefix section in the file name",
        default=True,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_use_name = BoolProperty(
        name="Use Name",
        description="Include the Name section in the file name; an empty Name uses the .blend file name",
        default=True,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_use_suffix = BoolProperty(
        name="Use Suffix",
        description="Include the Suffix section in the file name",
        default=True,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_prefix_token = EnumProperty(
        name="Prefix Token",
        description="Add a letter, a number or both after the Prefix text",
        items=RENDER_TOKEN_MODE_ITEMS,
        default='NONE',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_suffix_token = EnumProperty(
        name="Suffix Token",
        description="Add a letter, a number or both after the Suffix text",
        items=RENDER_TOKEN_MODE_ITEMS,
        default='NONE',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_output_dir = StringProperty(
        name="Render Folder",
        description="Root output folder synchronized with Blender's native Render File Path",
        subtype='DIR_PATH',
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_show_folder = BoolProperty(
        name="Folder",
        description="Expand the render-folder builder",
        default=True,
    )
    _FBP_SCENE_RNA.fbp_render_show_file_naming = BoolProperty(
        name="File Naming",
        description="Expand the render filename builder",
        default=True,
    )
    _FBP_SCENE_RNA.fbp_render_show_file_extension = BoolProperty(
        name="File Extension",
        description="Expand file format, transparency and image sampling settings",
        default=True,
    )
    _FBP_SCENE_RNA.fbp_render_show_frame_range = BoolProperty(
        name="Frame Range",
        description="Expand animation start, end and step settings",
        default=True,
    )
    _FBP_SCENE_RNA.fbp_render_folder_builder_mode = EnumProperty(
        name="Folder Source",
        description="Select an exact output folder or generate one inside Project Folder",
        items=RENDER_FOLDER_BUILDER_MODE_ITEMS,
        default='GENERATE',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_prefix = StringProperty(
        name="Prefix",
        description="Optional prefix for the generated folder; empty values are skipped",
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_name = StringProperty(
        name="Name",
        description="Generated folder name; empty uses the current .blend project filename",
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_tag = EnumProperty(
        name="Production Tag",
        description="Optional TEST, ANIM, FINAL or PREV tag appended to the generated folder name",
        items=RENDER_FOLDER_TAG_ITEMS,
        default='TEST',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_builder_suffix = StringProperty(
        name="Suffix",
        description="Optional suffix for the generated folder; empty values are skipped",
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_use_date = BoolProperty(
        name="Add Date",
        description="Add the export date to the generated folder name, in the day/month/year order of Blender's language",
        default=False,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_date_style = EnumProperty(
        name="Date Style",
        description="How the export date is written in the folder name",
        items=_render_date_style_items,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_mode = EnumProperty(
        name="Destination",
        description="Write directly into the selected folder or create a TEST, FINAL or custom subfolder",
        items=RENDER_FOLDER_MODE_ITEMS,
        default='ROOT',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_folder_suffix = StringProperty(
        name="Folder Suffix",
        description="Optional suffix appended to TEST, FINAL and custom render folders",
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_test_number = IntProperty(
        name="Test Number",
        description="Number used by the TEST destination folder",
        default=1,
        min=0,
        max=999999,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_test_digits = IntProperty(
        name="Test Digits",
        description="Zero-padding used by the TEST folder number",
        default=2,
        min=1,
        max=6,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_auto_increment_test = BoolProperty(
        name="New TEST Folder per Render",
        description="Before a background render, scan the root folder once and select the next available TEST number",
        default=True,
    )
    _FBP_SCENE_RNA.fbp_render_custom_folder = StringProperty(
        name="Custom Folder",
        description="Custom subfolder created inside the selected render root",
        default="Render",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_filename_mode = EnumProperty(
        name="File Naming",
        description="Use Blender's native filename pattern or the Frame By Plane token builder",
        items=RENDER_FILENAME_MODE_ITEMS,
        default='COMPOSE',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_native_pattern = StringProperty(
        name="Native Pattern",
        description="Filename pattern read directly from Blender; # characters define frame-number padding",
        default="frame_####",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_name_source = EnumProperty(
        name="Base Name",
        description="Choose the principal filename component",
        items=RENDER_NAME_SOURCE_ITEMS,
        default='DOCUMENT',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_custom_name = StringProperty(
        name="Custom Name",
        description="Custom base filename used by the render name builder",
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_prefix = StringProperty(
        name="Prefix",
        description="Optional component placed before the base filename",
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_letter = StringProperty(
        name="Start from Letter",
        description="Custom starting letter or short take identifier used by the filename token",
        default="A",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_token_mode = EnumProperty(
        name="Token",
        description="Add a starting letter, number or both to the filename",
        items=RENDER_TOKEN_MODE_ITEMS,
        default='NONE',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_token_position = EnumProperty(
        name="Position",
        description="Place the letter/number token before Prefix or after Suffix",
        items=RENDER_TOKEN_POSITION_ITEMS,
        default='BEFORE',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_use_number = BoolProperty(
        name="Number",
        description="Add a fixed padded job, version or take number before the frame number",
        default=False,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_number = IntProperty(
        name="Number",
        description="Fixed serial, version or take number added to every output filename",
        default=1,
        min=0,
        max=99999999,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_number_digits = IntProperty(
        name="Digits",
        description="Zero-padding used by the fixed number token",
        default=1,
        min=1,
        max=8,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_suffix = StringProperty(
        name="Suffix",
        description="Optional component placed after the frame number or before it, depending on Number Position",
        default="",
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_separator = EnumProperty(
        name="Separator",
        description="Separator inserted between active filename components",
        items=RENDER_SEPARATOR_ITEMS,
        default='DASH',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_frame_digits = IntProperty(
        name="Frame Digits",
        description="Number of # characters used for the native Blender frame number",
        default=4,
        min=1,
        max=8,
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_frame_position = EnumProperty(
        name="Number Position",
        description="Place the frame number before the suffix or at the end of the filename",
        items=RENDER_FRAME_POSITION_ITEMS,
        default='BEFORE_SUFFIX',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_output_kind = EnumProperty(
        name="Output Type",
        description="Render images normally or render a safe PNG sequence and automatically encode an MP4",
        items=RENDER_OUTPUT_KIND_ITEMS,
        default='IMAGES',
        update=update_render_output_path_cb,
    )
    _FBP_SCENE_RNA.fbp_render_ffmpeg_executable = StringProperty(
        name="FFmpeg",
        description="Optional path to ffmpeg.exe; leave empty to search the system PATH and common installation folders",
        subtype='FILE_PATH',
        default="",
    )
    _FBP_SCENE_RNA.fbp_background_render_keep_log = BoolProperty(
        name="Keep Successful Log",
        description="Copy the completed background-render log and job-state JSON into the output folder; failed and cancelled jobs are always preserved",
        default=False,
    )
    _FBP_SCENE_RNA.fbp_background_render_running = BoolProperty(description="Runtime flag indicating that a Frame By Plane background-render process is currently active. This value is managed automatically and is not saved in the .blend file.", name="Background Render Running", default=False, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_background_render_status = StringProperty(description="Human-readable runtime status reported by the active Frame By Plane background renderer, including idle, rendering, completed, stopped or error states.", name="Background Render Status", default="Idle", options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_background_render_progress = IntProperty(description="Number of frames confirmed as completed by the current Frame By Plane background-render process.", name="Rendered Frames", default=0, min=0, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_background_render_total = IntProperty(description="Total number of frames scheduled for the current Frame By Plane background render.", name="Total Frames", default=0, min=0, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_background_render_output_dir = StringProperty(description="Resolved output directory used by the active background-render process. This runtime path is updated automatically and is not stored in the project.", name="Output Folder", default="", subtype='DIR_PATH', options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_background_render_current_frame = IntProperty(description="Frame currently reported by the isolated Blender render process.", name="Current Render Frame", default=0, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_background_render_eta = StringProperty(description="Estimated remaining render time calculated from the most recent completed frames.", name="Render ETA", default="", options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_background_render_last_log = StringProperty(description="Path to the last preserved background-render failure log.", name="Last Render Log", default="", subtype='FILE_PATH', options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_generation_rename_items = CollectionProperty(description="Runtime list of problematic image sequences reported during generation and available for safe filename repair.", type=FBP_GenerationRenameItem, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_generation_rename_index = IntProperty(name="Rename Sequence Index", description="Active problematic sequence in the generation rename list", default=0, min=0, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_auto_collection_color_variants = BoolProperty(
        name="Collection Color Variants",
        description="Give layers small viewport color variations based on their collection color",
        default=True,
        update=update_collection_color_variants_cb,
    )
    _FBP_SCENE_RNA.fbp_layers = CollectionProperty(description="Runtime mirror of Frame By Plane rig layers in the active scene, used by the Layers tree and multi-layer controls.", type=FBP_LayerItem, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_layer_stack_index = IntProperty(
        name="Layer Index", description="Active layer row in the Frame By Plane layer list", default=0, update=update_layer_stack_index_cb)
    _FBP_SCENE_RNA.fbp_layer_tree_rows = CollectionProperty(description="Flattened runtime rows used to display collections and layers in the Frame By Plane Layers tree without rebuilding hierarchy data for every visible row.", type=FBP_LayerTreeRowItem, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_layer_tree_rows_idx = IntProperty(name="Layer Tree Row", description="Runtime index of the active visible Layer Tree row. Frame By Plane keeps it synchronized with the selected rig while collections are collapsed or reordered.", default=0, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_layer_tree_signature = StringProperty(description="Internal cache signature used to rebuild the Layers tree only when its structure actually changes.", name="Layer Tree Signature", default="", options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_pending_open_collections = StringProperty(description="Internal serialized set of Multiplane Setup collections currently expanded in the preview tree.", name="Open Setup Collections", default="", options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_gradient_preview_material_name = StringProperty(description="Internal name of the temporary material used to generate procedural gradient thumbnails in the user interface.", name="Gradient Preview Material", default="", options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_creation_mode = EnumProperty(description="Choose the Frame By Plane type shown in Create: Single Plane, Video Plane, Multiplane, Cutout Plane, Color Plane, Gradient Plane or Holdout Plane.",
        name="Mode",
        items=CREATION_MODE_ITEMS,
        default='SINGLE')
    _FBP_SCENE_RNA.fbp_effects_view = EnumProperty(
        name="Effect Type",
        description="Choose whether the Effects panel shows image effects, masks or mesh effects",
        items=(
            ('2D', "Image Effects", "Show Base and image-processing shader effects", fbp_icon("SHADERFX"), 0),
            ('MASK', "Mask", "Show Alpha Matte, Luma Matte and future mask-stack effects", fbp_icon("MOD_MASK"), 1),
            ('3D', "Mesh Effects", "Show Geometry Nodes and mesh effects", fbp_icon("MOD_SCATTER_ON_SURFACE"), 2),
        ),
        default='2D',
    )
    _FBP_SCENE_RNA.fbp_pending_planes = CollectionProperty(description="Pending media layers and collections prepared in Multiplane Setup before scene objects are generated.", type=FBP_PendingPlaneItem)
    _FBP_SCENE_RNA.fbp_pending_planes_idx = IntProperty(name="Setup Layer Index", description="Index of the active pending Multiplane Setup entry, used by edit, move, replace and remove actions before scene generation.", default=0)
    _FBP_SCENE_RNA.fbp_pending_tree_rows = CollectionProperty(description="Flattened runtime rows used to display the collapsible Multiplane Setup hierarchy efficiently.", type=FBP_PendingTreeRowItem, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_pending_tree_rows_idx = IntProperty(name="Setup Tree Row", description="Active visual row in the Multiplane Setup tree UIList", default=0, options={'SKIP_SAVE'})
    _FBP_SCENE_RNA.fbp_pending_collection_name = StringProperty(name="Collection", description="Name used when creating a new Multiplane Setup collection", default="New Collection")
    _FBP_SCENE_RNA.fbp_layered_report_source = StringProperty(name="Layered Import Source", description="Original PSD, PSB or Procreate document represented by the current Multiplane Setup report", subtype='FILE_PATH', default="")
    _FBP_SCENE_RNA.fbp_layered_report_format = StringProperty(name="Layered Import Format", description="Source layered-document format used by the current import report", default="")
    _FBP_SCENE_RNA.fbp_layered_report_backend = StringProperty(name="Layered Import Backend", description="Decoder version used to extract the current layered-document setup", default="")
    _FBP_SCENE_RNA.fbp_layered_report_cache_reused = BoolProperty(name="Reused Layer Cache", description="Whether the current layered import reused a previously extracted PNG cache", default=False)
    _FBP_SCENE_RNA.fbp_layered_report_fallback_preview = BoolProperty(name="Flattened Preview Fallback", description="Whether the layered document had to fall back to one flattened preview image", default=False)
    _FBP_SCENE_RNA.fbp_layered_report_skipped_layers = IntProperty(name="Skipped Source Layers", description="Number of source layers that could not produce an importable image", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_flattened_groups = IntProperty(name="Flattened Source Groups", description="Number of complex source groups flattened to preserve their appearance", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_merged_clipping = IntProperty(name="Baked Clipping Layers", description="Number of clipping layers baked into raster fallbacks instead of transferred as editable clipping", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_decoded_layers = IntProperty(name="Decoded Source Layers", description="Number of independently decoded source layers", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_transferred_blends = IntProperty(name="Transferred Blend Modes", description="Number of source blend modes mapped to Frame By Plane layer blending", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_transferred_masks = IntProperty(name="Transferred Masks", description="Number of source masks extracted as editable Frame By Plane masks", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_transferred_clipping = IntProperty(name="Transferred Clipping Layers", description="Number of source clipping relations transferred as editable Frame By Plane clipping", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_unsupported_blends = IntProperty(name="Unsupported Blend Modes", description="Number of source blend modes preserved only as metadata because no reliable mapping was available", default=0, min=0)
    _FBP_SCENE_RNA.fbp_layered_report_warnings = StringProperty(name="Layered Import Warnings", description="Document-level compatibility notes from the current layered import", default="")
    _FBP_SCENE_RNA.fbp_pre_duration = IntProperty(
        name="Duration (Frames)", description="Default duration assigned to each imported image frame", default=2, min=1, soft_max=12)
    _FBP_SCENE_RNA.fbp_pre_shadeless = BoolProperty(name="Shadeless", description="Use lightweight emission materials so image planes are not affected by scene lighting", default=True)
    _FBP_SCENE_RNA.fbp_import_crop_alpha = BoolProperty(
        name="Crop Transparent Borders",
        description=(
            "At import, crop only fully transparent outer pixels while preserving the original full-canvas pivot and layer alignment. "
            "Image sequences use the union of every frame; videos are left unchanged"
        ),
        default=False,
    )
    _FBP_SCENE_RNA.fbp_import_merge_held_frames = BoolProperty(
        name="Merge Held Frames",
        description=(
            "Treat consecutive frames with identical pixels as one drawing: keep one row per drawing and give it the combined duration. Timing is unchanged. Useful for frame-by-frame exports such as Procreate Dreams Frames as images"
        ),
        default=False,
    )
    _FBP_SCENE_RNA.fbp_import_crop_alpha_padding = IntProperty(
        name="Alpha Crop Padding",
        description="Number of transparent pixels retained around the detected alpha bounds; zero crops exactly to every pixel with alpha greater than zero",
        default=0, min=0, soft_max=32, max=256,
    )
    _FBP_SCENE_RNA.fbp_pre_loop_mode = EnumProperty(description="Default playback behavior assigned to newly created animated Single Planes: play once, loop continuously or alternate forward and backward.",
        name="Playback",
        items=PLAYBACK_ITEMS,
        default='REPEAT')
    _FBP_SCENE_RNA.fbp_pre_interpolation = EnumProperty(description="Default texture filtering for newly generated planes. Pixel keeps hard nearest-neighbor edges; Smooth uses linear filtering for scaled artwork.",
        name="",
        items=INTERPOLATION_ITEMS,
        default='Closest')
    _FBP_SCENE_RNA.fbp_pre_orientation = EnumProperty(description="Default spatial orientation for newly generated planes. Vertical faces the camera as artwork; Horizontal places the plane parallel to the ground.",
        name="",
        items=ORIENTATION_ITEMS,
        default='VERT')
    _FBP_SCENE_RNA.fbp_gen_camera   = BoolProperty(name="Create Camera", description="Create or update a camera suitable for the generated multiplane setup", default=False)
    _FBP_SCENE_RNA.fbp_cam_pivot    = BoolProperty(name="Pivot on Camera", description="Move the 3D cursor to the camera pivot when creating a camera setup", default=True)
    _FBP_SCENE_RNA.fbp_layer_offset = FloatProperty(name="Space Between Layers", description="Distance between generated layers; imported top-level collections use a larger gap", default=0.5, min=0.001, soft_max=5.0, unit='LENGTH')
    _FBP_SCENE_RNA.fbp_auto_scale   = BoolProperty(name="Auto-Scale (Fit to Cam)", description="Scale generated planes to the camera frame using the image aspect ratio", default=False)
    from .builder import FBP_FIT_MODE_ITEMS
    _FBP_SCENE_RNA.fbp_fit_mode = EnumProperty(
        name="Fit Mode",
        description="How Fit and Fit to Camera size a layer to the camera frame",
        items=FBP_FIT_MODE_ITEMS,
        default='CONTAIN',
    )
    _FBP_SCENE_RNA.fbp_camera_fit_source_aspect = BoolProperty(
        name="Camera Uses Source Aspect",
        description="When generating a Frame By Plane camera, match the output resolution to the first generated layer source aspect instead of a fixed preset",
        default=True,
    )
    _FBP_SCENE_RNA.fbp_single_fit_camera = BoolProperty(
        name="Fit Camera Aspect Ratio",
        description="After an import, change the output resolution to match the aspect of the new media. Off keeps the current camera framing",
        default=False,
    )
    _FBP_SCENE_RNA.fbp_pre_match_scene_range = BoolProperty(
        name="Set Scene In/Out from Media",
        description="After creating planes from an Image Sequence or a Video, set the Scene Start and End frames to cover their animation (one cycle, including Frame Hold). Single still images never change the range",
        default=False,
    )
    _FBP_SCENE_RNA.fbp_pre_track_cam = BoolProperty(name="Track Camera on New Layers", description="Add camera tracking to newly generated Frame By Plane layers", default=False)
    _FBP_SCENE_RNA.fbp_settings_section = EnumProperty(
        name="Settings Section",
        description="Choose which Frame By Plane settings group to display",
        items=[
            ('PROJECT', "Project", "Project folder and file settings"),
            ('DISPLAY', "Display", "Layer-list thumbnails, sorting and scene workflow options"),
            ('CAMERA', "Camera", "Camera projection and frame ratio"),
            ('RENDER', "Render", "Background render controls"),
            ('MAINTENANCE', "Tools", "Repair, diagnostics and recovery tools for production projects"),
        ],
        default='PROJECT',
    )
    _FBP_SCENE_RNA.fbp_show_project_tools = BoolProperty(name="Project Import", description="Show advanced project and folder import controls", default=False)
    _FBP_SCENE_RNA.fbp_experimental_compositor = BoolProperty(
        name="Compositor Preview",
        description=(
            "Enable the preview Compositor Layers workflow. This feature is outside the Frame By Plane 9 LTS core scope; "
            "disable it to hide and prevent selection of that section"
        ),
        default=False,
        update=update_experimental_compositor_cb,
    )
    _FBP_SCENE_RNA.fbp_preview_procreate_import = BoolProperty(
        name="Procreate Preview",
        description="Enable the Procreate archive/tile decoder. This importer is outside the Frame By Plane 9 LTS core scope",
        default=False,
    )
    _FBP_SCENE_RNA.fbp_preview_generic_mesh_effects = BoolProperty(
        name="Generic Mesh Preview",
        description="Enable Frame By Plane Geometry Nodes effects on ordinary mesh objects. This workflow is outside the Frame By Plane 9 LTS core scope",
        default=False,
    )
    _FBP_SCENE_RNA.fbp_color_plane_type = EnumProperty(
        name="Plane Type",
        description="Choose what kind of camera-ratio plane to create",
        items=COLOR_PLANE_TYPE_ITEMS,
        default='CUSTOM')
    _FBP_SCENE_RNA.fbp_color_plane_color = FloatVectorProperty(
        name="Color", description="RGBA color used for the next generated Color Plane when Custom is selected. Alpha controls transparency and the source color is not color-managed outside Blender.", subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(1.0, 1.0, 1.0, 1.0), update=update_color_plane_color_cb)
    _FBP_SCENE_RNA.fbp_color_plane_preset = EnumProperty(
        name="Preset",
        description="Quick color preset for solid Color Plane creation",
        items=COLOR_PLANE_PRESET_ITEMS,
        default='CUSTOM', update=update_color_plane_preset_cb)
    _FBP_SCENE_RNA.fbp_color_plane_emission = BoolProperty(name="Emission", description="Use a lightweight emission shader for the color plane", default=True, update=update_scene_gradient_preview_cb)
    _FBP_SCENE_RNA.fbp_gradient_mode = EnumProperty(
        name="Gradient Mode", description="Choose a linear gradient across the plane or a centered radial gradient. The selection updates the procedural preview and newly generated Gradient Plane.",
        items=GRADIENT_MODE_ITEMS, default='LINEAR', update=update_scene_gradient_preview_cb)
    _FBP_SCENE_RNA.fbp_gradient_kind = EnumProperty(
        name="Gradient Type", description="Choose whether the gradient blends between two colors or changes alpha",
        items=GRADIENT_KIND_ITEMS, default='COLOR', update=update_scene_gradient_preview_cb)
    _FBP_SCENE_RNA.fbp_gradient_color_a = FloatVectorProperty(name="From", subtype='COLOR', size=4, min=0.0, max=1.0, description="Start color of the gradient ramp. In alpha mode this side is forced transparent", default=(1.0, 0.3686274509803922, 0.596078431372549, 1.0), update=update_scene_gradient_preview_cb)
    _FBP_SCENE_RNA.fbp_gradient_color_b = FloatVectorProperty(name="To", subtype='COLOR', size=4, min=0.0, max=1.0, description="End color of the gradient ramp or visible color in alpha mode", default=(0.058823529411764705, 0.12941176470588237, 0.24313725490196078, 1.0), update=update_scene_gradient_preview_cb)
    _FBP_SCENE_RNA.fbp_gradient_reverse = BoolProperty(name="Reverse Gradient", description="Swap the start and end of the generated gradient", default=True, update=update_scene_gradient_preview_cb)
    _FBP_SCENE_RNA.fbp_gradient_offset_x = FloatProperty(name="Gradient X Offset", description="Move the generated gradient horizontally before creating the plane", default=0.0, soft_min=-2.0, soft_max=2.0)
    _FBP_SCENE_RNA.fbp_gradient_offset_y = FloatProperty(name="Gradient Y Offset", description="Move the generated gradient vertically before creating the plane", default=0.0, soft_min=-2.0, soft_max=2.0)
    _FBP_SCENE_RNA.fbp_gradient_scale_x = FloatProperty(name="Gradient Scale X", description="Stretch or compress the generated gradient horizontally", default=1.0, min=0.001, soft_min=0.1, soft_max=10.0)
    _FBP_SCENE_RNA.fbp_gradient_scale_y = FloatProperty(name="Gradient Scale Y", description="Stretch or compress the generated gradient vertically", default=1.0, min=0.001, soft_min=0.1, soft_max=10.0)
    _FBP_SCENE_RNA.fbp_gradient_rotation = FloatProperty(name="Gradient Rotation", description="Rotate the procedural gradient mapping around the center of the plane in degrees without rotating the plane object itself.", default=0.0, soft_min=-180.0, soft_max=180.0)
    _FBP_SCENE_RNA.fbp_show_gradient_ramp = BoolProperty(name="Gradient Ramp", description="Expand or collapse the advanced ColorRamp editor used to adjust gradient stops, positions, interpolation and alpha values.", default=True)
    _FBP_SCENE_RNA.fbp_show_gradient_transform = BoolProperty(name="Gradient Position", description="Show gradient position, scale and rotation controls", default=True)
    _FBP_COLLECTION_RNA.is_fbp_collection = BoolProperty(description="Internal marker identifying a Blender collection as managed by Frame By Plane.", default=False)
    _FBP_COLLECTION_RNA.fbp_collapsed = BoolProperty(name="Collapsed", description="Collapse or expand this collection in the Frame By Plane Layers list", default=True)
    _FBP_COLLECTION_RNA.fbp_layer_order = FloatProperty(name="Layer List Order", description="Persistent mixed stack position used when a collection is placed between layers or other collections in the Frame By Plane Layer List", default=-1.0, min=-1.0, options={'HIDDEN'})
    _FBP_COLLECTION_RNA.fbp_layer_order_mixed = BoolProperty(
        name="Mixed Layer List Order",
        description="Use explicit mixed ordering for layers and nested collections",
        default=False,
        options={'HIDDEN'},
    )
    _FBP_COLLECTION_RNA.fbp_color_tag_explicit = BoolProperty(
        name="Explicit Collection Color",
        description="Keep the collection icon color captured from the active layer when the collection was created",
        default=False,
        options={'HIDDEN'},
    )
    _FBP_COLLECTION_RNA.fbp_layer_list_domain = EnumProperty(
        name="Layer List",
        description="Choose which dedicated Frame By Plane Layer List owns this collection",
        items=[
            ('AUTO', "Automatic", "Infer the list from the collection contents"),
            ('PLANES', "Planes", "Show this collection only in the plane Layer List"),
            ('GP', "Grease Pencil", "Show this collection only in the Grease Pencil Layer List"),
        ],
        default='AUTO',
        options={'HIDDEN'},
    )
    _FBP_COLLECTION_RNA.fbp_collection_selected = BoolProperty(name="Select Collection Layers", description="Select or deselect all Frame By Plane and Grease Pencil layers inside this collection. Click-drag across matching icons to paint selection", get=get_collection_selected, set=set_collection_selected)
    _FBP_COLLECTION_RNA.fbp_collection_solo = BoolProperty(name="Solo Collection Layers", description="Solo or unsolo all Frame By Plane and Grease Pencil layers inside this collection. Click-drag across matching icons to paint solo state", get=get_collection_solo, set=set_collection_solo)
    _FBP_COLLECTION_RNA.fbp_collection_locked = BoolProperty(name="Lock Collection Layers", description="Lock or unlock all Frame By Plane rigs and Grease Pencil layers in this collection. Click-drag across matching icons to paint locks", get=get_collection_locked, set=set_collection_locked)
    _FBP_COLLECTION_RNA.fbp_collection_plane_locked = BoolProperty(name="Lock Collection Planes", description="Lock or unlock linked image/color planes in this collection. Click-drag across matching icons to paint plane selectability", get=get_collection_plane_locked, set=set_collection_plane_locked)
    _FBP_COLLECTION_RNA.fbp_collection_visible = BoolProperty(name="Collection Visibility", description="Show or hide all Frame By Plane and Grease Pencil layers in this collection. Click-drag across matching icons to paint visibility", get=get_collection_visible, set=set_collection_visible)
    _FBP_COLLECTION_RNA.fbp_collection_holdout = BoolProperty(name="Holdout Collection Layers", description="Toggle alpha-aware holdout on all Frame By Plane layers inside this collection. Click-drag across matching icons to paint holdouts", get=get_collection_holdout, set=set_collection_holdout)
    _FBP_OBJECT_RNA.is_fbp_control     = BoolProperty(description="Internal marker identifying an object as a Frame By Plane control rig rather than an ordinary scene object.", default=False)
    _FBP_OBJECT_RNA.is_fbp_plane       = BoolProperty(description="Internal marker identifying an object as a plane owned by a Frame By Plane rig.", default=False)
    _FBP_OBJECT_RNA.fbp_layer_order = FloatProperty(
        name="Layer List Order",
        description="Optional explicit mixed-stack order. Plane layers normally use their physical camera depth and reset this value after a completed move",
        default=-1.0,
        min=-1.0,
        options={'HIDDEN'},
    )
    _FBP_OBJECT_RNA.fbp_is_drawing_plane = BoolProperty(
        name="Is Cutout Plane",
        description="Internal flag for manually selected Cutout Plane image libraries",
        default=False,
    )
    _FBP_OBJECT_RNA.fbp_drawing_auto_key = BoolProperty(
        name="Auto Key Drawing",
        description="Insert or update a Constant keyframe when the drawing slider changes",
        default=True,
    )
    _FBP_OBJECT_RNA.fbp_layer_name = StringProperty(
        name="Layer Name",
        description="Rename this Frame By Plane layer and update all linked UI references immediately",
        get=get_fbp_layer_name,
        set=set_fbp_layer_name,
        options={'SKIP_SAVE'},
    )
    _FBP_OBJECT_RNA.fbp_collection_name = StringProperty(name="FBP Collection", description="Internal name of the collection this Frame By Plane layer belongs to", default="")
    _FBP_OBJECT_RNA.fbp_follow_collection_color = BoolProperty(name="Follow Collection Color", description="Use the parent collection color tag as the rig viewport color", default=True)
    _FBP_OBJECT_RNA.fbp_color_variant_index = IntProperty(name="Color Variant", description="Internal color variation index used to make layers readable", default=0)
    _FBP_OBJECT_RNA.fbp_base_scale_vec = FloatVectorProperty(name="Base Scale Vector", description="Original generated scale vector used by Fit to Camera", default=(1.0, 1.0, 1.0))
    _FBP_OBJECT_RNA.fbp_preview_path   = StringProperty(name="Preview Path", description="Image path used for the layer thumbnail preview", default="")
    _FBP_OBJECT_RNA.fbp_is_vertical    = BoolProperty(name="Vertical", description="Whether this layer is standing vertically instead of lying horizontally", default=False)
    _FBP_OBJECT_RNA.fbp_images         = CollectionProperty(description="Ordered logical frame list used by this Frame By Plane layer, including linked media, durations, transparent frames and Cutout entries.", type=FBP_ImageItem)
    _FBP_OBJECT_RNA.fbp_images_index   = IntProperty(name="Active Frame", description="Active frame row in the selected Frame By Plane sequence", update=update_image_index_cb)
    _FBP_OBJECT_RNA.fbp_sequence_reversed = BoolProperty(
        name="Reverse Sequence",
        description="Internal direction state controlled by the sequence-side reverse icon",
        default=False,
    )
    _FBP_OBJECT_RNA.fbp_color_tag      = EnumProperty(
        name="Color Tag", description="Viewport and collection color tag for this Frame By Plane layer",
        items=fbp_color_tag_enum_items, default=0, update=update_color_tag_cb)
    _FBP_OBJECT_RNA.fbp_rig_shape = EnumProperty(
        name="Rig Shape",
        description="Choose the viewport wire shape of this Frame By Plane control without changing its image plane",
        items=RIG_SHAPE_ITEMS,
        default='DEFAULT',
        update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_rig_style = EnumProperty(
        name="Rig Style",
        description="Digital: a transform box with handles in the rig shape, shown on selected layers. Legacy: a coloured wire in the rig shape, always visible",
        items=RIG_STYLE_ITEMS,
        get=get_rig_style_cb,
        set=set_rig_style_cb,
        options={'SKIP_SAVE'},
    )
    _FBP_OBJECT_RNA.fbp_rig_shape_expand = FloatProperty(
        name="Expand",
        description="Border of the controller around the visible plane: 0 matches the plane, 1 is the standard spacing, higher values grow it (up to 2 plane units). Negative values shrink it inside the plane, down to 10%",
        default=1.0, min=-18.0, max=40.0, soft_min=-18.0, soft_max=20.0,
        precision=2, update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_rig_shape_fit_mode = EnumProperty(
        name="Shape Fit",
        description="Fit the chosen controller shape to the plane bounds or keep perfect proportions",
        items=(
            ('FIT_PLANE', "Fit to Plane", "Stretch the controller shape to the visible plane bounds", fbp_icon("FULLSCREEN_ENTER"), 0),
            ('PERFECT', "Perfect Shape", "Keep a square, circle or regular polygon, even when the layer is scaled or stretched", fbp_icon("MESH_CIRCLE"), 1),
        ),
        default='FIT_PLANE',
        update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_rig_shape_sides = IntProperty(
        name="Sides",
        description="Number of sides of the Polygon controller",
        default=6, min=3, max=50, soft_min=3, soft_max=10,
        update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_rig_visible = BoolProperty(
        name="Legacy Rig",
        description="Legacy rig style: show this layer's coloured controller wire and select the layer from it. Off is the Digital style: no wire, a transform box with handles on the selected layer, and you click the visible pixels of the image to select the layer",
        default=True,
        update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_rig_shape_alpha_style = EnumProperty(
        name="Outline",
        description="How the Alpha Outline controller follows the visible pixels",
        items=RIG_SHAPE_ALPHA_STYLE_ITEMS,
        default='SMOOTH',
        update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_rig_shape_alpha_follow = BoolProperty(
        name="Follow Frame",
        description="For image sequences, outline only the drawing shown on the current frame instead of every frame together",
        default=True,
        update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_rig_shape_alpha_detail = IntProperty(
        name="Detail",
        description="Outline resolution across the long side of the visible image; higher values follow small details more closely",
        default=64, min=8, max=256, soft_min=16, soft_max=128,
        update=update_rig_shape_cb,
    )
    _FBP_OBJECT_RNA.fbp_sequence_show_frames = BoolProperty(
        name="Frames",
        description="Expand this layer's frame list; single-image layers start collapsed",
        default=False,
    )
    _FBP_OBJECT_RNA.fbp_gp_layers_expanded = BoolProperty(
        name="Grease Pencil Layers",
        description="Expand the internal Grease Pencil layers in Frame By Plane UI lists",
        default=False,
    )
    _FBP_OBJECT_RNA.fbp_depth_order    = IntProperty(name="Depth Order", description="Internal depth order used for generated layers", default=0)
    _FBP_OBJECT_RNA.fbp_loop_mode = EnumProperty(description="Choose how this animated layer behaves outside its logical image range. One Shot holds the end frame, Loop repeats, and Ping-Pong alternates direction.",
        name="Playback",
        items=[
            ('NONE',     "One Shot",  "Play the sequence once and hold the last frame", fbp_icon("FORWARD"),        0),
            ('REPEAT',   "Loop",      "Repeat the image sequence indefinitely", fbp_icon("FILE_REFRESH"),   1),
            ('PINGPONG', "Ping-Pong", "Play forward and backward in a loop", fbp_icon("UV_SYNC_SELECT"), 2),
        ],
        default='NONE', update=update_loop_mode_cb)
    _FBP_OBJECT_RNA.fbp_use_emission   = BoolProperty(
        name="Shadeless", description="Use an emission-style material so the image is not affected by scene lighting", default=False, update=update_emission_cb)
    _FBP_OBJECT_RNA.fbp_interpolation  = EnumProperty(description="Choose how the image texture is sampled. Pixel preserves sharp pixel-art edges; Smooth blends neighboring pixels during scaling and camera movement.",
        name="Filter",
        items=[
            ('Closest', "Pixel",  "Use nearest-neighbor filtering for sharp pixel edges", fbp_icon("ALIASED"), 0),
            ('Linear',  "Smooth", "Use linear filtering for smoother image scaling", fbp_icon("ANTIALIASED"), 1),
        ],
        default='Closest', update=update_interpolation_cb)
    _FBP_OBJECT_RNA.fbp_plane_target    = PointerProperty(name="Linked Plane", description="Image plane controlled by this Frame By Plane rig", type=bpy.types.Object)
    _FBP_OBJECT_RNA.fbp_global_duration = IntProperty(
        name="Global Duration", description="Set the duration in frames for all frames in this sequence", default=2, min=1, update=update_global_duration_cb)
    _FBP_OBJECT_RNA.fbp_start_frame     = IntProperty(
        name="Start Frame", description="Timeline frame where this sequence starts playing", default=1, update=update_start_frame_cb)
    _FBP_OBJECT_RNA.fbp_opacity         = FloatProperty(
        name="Opacity", description="Overall opacity multiplier for this layer. At 100% Frame By Plane removes unnecessary multiply nodes where safe; lower values preserve source alpha.", default=1.0, min=0.0, max=1.0,
        subtype='FACTOR', update=update_opacity_cb)
    _FBP_OBJECT_RNA.fbp_track_cam       = BoolProperty(
        name="Track Camera", description="Constrain this layer to face the active camera", default=False, update=update_track_cb)
    _FBP_OBJECT_RNA.fbp_is_visible      = BoolProperty(
        name="Visible", description="Show or hide this Frame By Plane layer in the viewport and render", default=True, update=update_visibility_cb)
    _FBP_OBJECT_RNA.fbp_is_color_plane = BoolProperty(name="Is Color Plane", description="Internal flag for rigged Frame By Plane color, holdout and gradient planes", default=False)
    _FBP_OBJECT_RNA.fbp_color_plane_mode = EnumProperty(
        name="Plane Type", description="Change the selected color plane between solid color, gradient and holdout material",
        items=[('SOLID', "Solid", "Use one editable solid color"), ('GRADIENT', "Gradient", "Use an editable color-ramp gradient"), ('HOLDOUT', "Holdout", "Use a compositor holdout material")],
        default='SOLID', update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_color_plane_color = FloatVectorProperty(name="Color", subtype='COLOR', size=4, min=0.0, max=1.0, description="Solid color used by this Frame By Plane color plane", default=(1.0, 1.0, 1.0, 1.0), update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_color_plane_emission = BoolProperty(name="Emission", description="Use a lightweight emission shader for this color or gradient plane", default=True, update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_gradient_mode = EnumProperty(
        name="Gradient Mode", description="Choose whether this existing Gradient Plane uses a linear mapping or a centered radial mapping. The material preview updates immediately.",
        items=[('LINEAR', "Linear", "Linear gradient from one side of the plane to the other", fbp_icon("ARROW_LEFTRIGHT"), 0), ('CENTER', "Radial", "Centered radial gradient useful for vignettes", fbp_icon("EMPTY_ARROWS"), 1)], default='LINEAR', update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_gradient_kind = EnumProperty(
        name="Gradient Type", description="Choose whether this gradient blends between two colors or changes alpha",
        items=[('COLOR', "Color to Color", "Blend between the From and To colors", fbp_icon("COLOR"), 0), ('ALPHA', "Transparent to Visible", "Fade from the From color at 0 alpha to the To color", fbp_icon("IMAGE_ALPHA"), 1)], default='COLOR', update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_gradient_color_a = FloatVectorProperty(name="From", subtype='COLOR', size=4, min=0.0, max=1.0, description="Start color of the gradient ramp. In alpha mode this side is forced transparent", default=(1.0, 0.3686274509803922, 0.596078431372549, 1.0), update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_gradient_color_b = FloatVectorProperty(name="To", subtype='COLOR', size=4, min=0.0, max=1.0, description="RGBA color at the To side of this Gradient Plane. Its alpha participates in the material transparency and updates the preview immediately.", default=(0.058823529411764705, 0.12941176470588237, 0.24313725490196078, 1.0), update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_gradient_reverse = BoolProperty(name="Reverse Gradient", description="Reverse the gradient direction by swapping its two endpoints without changing their stored colors or the plane transform.", default=True, update=update_object_color_plane_cb)
    _FBP_OBJECT_RNA.fbp_gradient_offset_x = FloatProperty(name="Gradient X Offset", description="Offset the procedural gradient horizontally in local plane coordinates without moving the object or changing its UV layout.", default=0.0, soft_min=-2.0, soft_max=2.0, update=update_gradient_mapping_cb)
    _FBP_OBJECT_RNA.fbp_gradient_offset_y = FloatProperty(name="Gradient Y Offset", description="Offset the procedural gradient vertically in local plane coordinates without moving the object or changing its UV layout.", default=0.0, soft_min=-2.0, soft_max=2.0, update=update_gradient_mapping_cb)
    _FBP_OBJECT_RNA.fbp_gradient_scale_x = FloatProperty(name="Gradient Scale X", description="Stretch or compress this gradient horizontally", default=1.0, min=0.001, soft_min=0.1, soft_max=10.0, update=update_gradient_mapping_cb)
    _FBP_OBJECT_RNA.fbp_gradient_scale_y = FloatProperty(name="Gradient Scale Y", description="Scale the procedural gradient vertically around its center. Values below one compress the transition; larger values stretch it.", default=1.0, min=0.001, soft_min=0.1, soft_max=10.0, update=update_gradient_mapping_cb)
    _FBP_OBJECT_RNA.fbp_gradient_rotation = FloatProperty(name="Gradient Rotation", description="Rotate this Gradient Plane's procedural mapping around the local center in degrees without rotating the object.", default=0.0, soft_min=-180.0, soft_max=180.0, update=update_gradient_mapping_cb)
    _FBP_OBJECT_RNA.fbp_gradient_controller = PointerProperty(
        name="Gradient Controller",
        description="External Empty whose local X/Y position drives this Gradient frame center and can be keyframed like any Blender object",
        type=bpy.types.Object,
        poll=lambda self, candidate: candidate is not self and getattr(candidate, "type", "") == "EMPTY",
        update=update_gradient_controller_cb,
    )
    _FBP_OBJECT_RNA.fbp_show_gradient_ramp = BoolProperty(name="Gradient Ramp", description="Show the advanced ColorRamp controls for this plane", default=True)
    _FBP_OBJECT_RNA.fbp_show_gradient_transform = BoolProperty(name="Gradient Position", description="Show the gradient position, scale and rotation controls for this plane", default=True)
    _FBP_OBJECT_RNA.fbp_effects = CollectionProperty(
        type=FBP_EffectItem,
        description="Runtime list of geometry and shader effects shared by the selected Frame By Plane layers",
        options={'SKIP_SAVE'})
    _FBP_OBJECT_RNA.fbp_effect_instance_channels = CollectionProperty(
        type=FBP_EffectInstanceChannel,
        description="Stable keyframeable channels owned by concrete effect instances")
    _FBP_OBJECT_RNA.fbp_effect_instance_animations = CollectionProperty(
        type=FBP_EffectInstanceAnimation,
        description="Stable procedural animation settings owned by concrete effect instances")
    _FBP_OBJECT_RNA.fbp_effects_index = IntProperty(
        name="Active Effect",
        description="Selected effect in the Frame By Plane effect stack",
        default=0, min=0, options={'SKIP_SAVE'}, update=update_effects_index_cb)
    _FBP_OBJECT_RNA.fbp_effect_controls_enabled = BoolProperty(
        name="Effect Controls",
        description="Show a selectable viewport control for the active spatial effect",
        default=True, update=update_effect_controls_enabled_cb)
    _FBP_OBJECT_RNA.fbp_effects_signature = StringProperty(description="Internal cache signature of the current effect stack, used to avoid unnecessary UI synchronization and node-tree rebuilds.",
        name="Effect Stack Signature", default="", options={'SKIP_SAVE'})
    _FBP_OBJECT_RNA.fbp_effect_groups = CollectionProperty(
        type=FBP_EffectGroupItem,
        description="Persistent organizational groups used by the Frame By Plane Effects Stack")
    _FBP_OBJECT_RNA.fbp_effect_groups_index = IntProperty(
        name="Active Effect Group",
        description="Reserved index for the future Effect Groups interface",
        default=0, min=0)
    _FBP_POSE_BONE_RNA.fbp_lattice_pin_stiffness = FloatProperty(
        name="Stiff Area",
        description="Size of the area around this pin that moves rigidly instead of bending, like an After Effects starch pin. 0 bends right up to the pin",
        default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        update=update_lattice_pin_stiffness_cb,
    )
    _FBP_OBJECT_RNA.fbp_gradient_shadow_position = FloatProperty(description="Offset of the Gradient Light shadow boundary across the plane.", name="Shadow Position", default=0.0, soft_min=-2.0, soft_max=2.0, precision=3, update=_effect_setting('GRADIENT_LIGHT'))
    _FBP_OBJECT_RNA.fbp_gradient_softness = FloatProperty(description="Width of the Gradient Light transition between lit and shadowed regions.", name="Softness", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_effect_setting('GRADIENT_LIGHT'))
    _FBP_OBJECT_RNA.fbp_gradient_shadow_color = FloatVectorProperty(description="RGBA color mixed into the shadow side of Gradient Light.", name="Shadow Color", subtype='COLOR', size=4, min=0.0, max=1.0, default=(0.0, 0.0, 0.05, 1.0), update=_effect_setting('GRADIENT_LIGHT'))
    _register_builtin_effect_properties()
    _register_effect_animation_properties()


# SECTION 03 - Unregister properties #
def _unregister_fbp_type_properties(owner, owner_name):
    """Remove only RNA properties assigned by this module generation."""
    owner_name = _fbp_rna_property_name(owner_name)
    registry = _FBP_REGISTERED_TYPE_PROPERTIES.get(owner_name, {})
    names = tuple(registry) if isinstance(registry, dict) else tuple(registry or ())
    removed = unregister_type_properties(owner, names)
    if isinstance(registry, dict):
        registry.clear()
    else:
        _FBP_REGISTERED_TYPE_PROPERTIES[owner_name] = {}
    return removed


def unregister_properties():
    removed = 0
    for owner, owner_name in (
        (bpy.types.Scene, "Scene"),
        (bpy.types.Collection, "Collection"),
        (bpy.types.Object, "Object"),
        (bpy.types.PoseBone, "PoseBone"),
    ):
        removed += _unregister_fbp_type_properties(owner, owner_name)
    return removed


# SECTION 04 - Registerable classes #
property_classes = (
    FBP_AddonPreferences,
    FBP_LayerItem,
    FBP_EffectInstanceChannel,
    FBP_EffectInstanceAnimation,
    FBP_EffectItem,
    FBP_EffectGroupItem,
    FBP_LayerTreeRowItem,
    FBP_ImageItem,
    FBP_PendingPlaneItem,
    FBP_PendingTreeRowItem,
    FBP_GenerationRenameItem,
)


def register():
    global _preferences_init_attempts
    _preferences_init_attempts = 0
    clear_interface_preferences_cache()
    register_classes(property_classes)
    try:
        register_properties()
    except Exception:
        unregister_properties()
        unregister_classes(property_classes)
        raise
    # The isolated background child loads a snapshot that already contains all
    # Scene properties. Do not start a preference-initialization timer that could
    # wake while Cycles is rendering and rewrite output or UI defaults.
    if not bool(getattr(bpy.app, "background", False)):
        try:
            from .safe_tasks import schedule_once
            schedule_once(
                "properties.initialize_scene_preferences",
                _initialize_scene_preferences_after_register,
                first_interval=0.05,
            )
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
            fbp_warn("Could not schedule Frame By Plane preference initialization", exc)



def _clear_runtime_ui_rows_before_unregister():
    """Release transient PropertyGroup rows before their RNA classes disappear."""
    try:
        scenes = tuple(getattr(getattr(bpy, 'data', None), 'scenes', ()) or ())
    except FBP_DATA_ERRORS:
        return
    for scene in scenes:
        for attr in ('fbp_layer_tree_rows', 'fbp_pending_tree_rows', 'fbp_layers'):
            try:
                rows = getattr(scene, attr, None)
                if rows is not None:
                    rows.clear()
            except FBP_DATA_ERRORS:
                pass
        try:
            scene.fbp_layer_tree_signature = ''
        except FBP_DATA_ERRORS:
            pass


def unregister():
    global _preferences_init_attempts
    _preferences_init_attempts = 0
    clear_interface_preferences_cache()
    _clear_runtime_ui_rows_before_unregister()
    unregister_properties()
    unregister_classes(property_classes)
