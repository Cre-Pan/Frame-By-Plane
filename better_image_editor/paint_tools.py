"""Image Editor painting closer to Grease Pencil Draw Mode.

Blender 5.3 already has most of what Grease Pencil shows at the top of the
3D Viewport for painting in the Image Editor: the brush asset selector, the
two colors, the blend mode, Size and Strength with their pen pressure toggles,
and the Advanced, Texture, Stroke, Falloff and Cursor popovers. They live in
the Image Editor's Tool Settings bar, which is hidden by default, and the
toolbar with Fill, Blur, Smear, Clone and Mask is hidden too. This module adds:

* an **Erase** tool beside Paint in the Image Editor toolbar. It uses the
  essentials eraser brushes (blend mode Erase Alpha) and remembers its own
  brush, so switching between Paint and Erase gives back the brush each one
  had, as in Grease Pencil. The tool is registered with brush type Draw: an
  eraser brush is a Draw brush, so Blender keeps a brush slot for it that is
  separate from the Paint tool's own slot;
* the Tool Settings bar and the toolbar shown when an Image Editor switches to
  Paint (a Preferences option, on by default; once per editor, so hiding them
  again is respected);
* a **Randomize** panel under Stroke, as in Grease Pencil: hue, saturation and
  value randomization of the brush color, per dab or per stroke, and with pen
  pressure.
"""

from __future__ import annotations

import bpy
from bpy.app.handlers import persistent
from bpy.types import Panel, WorkSpaceTool

from ._shared.registration import append_handler_once, register_classes, remove_handlers_by_name, unregister_classes
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once
from ._shared.prefs import get_addon_preferences
from ._shared.rna import main_data_collection


ERASE_TOOL_ID = "bie.image_erase"
PAINT_TOOL_ID = "builtin.brush"
ERASE_BLEND = "ERASE_ALPHA"
# The eraser the Erase tool starts with until another eraser is chosen.
DEFAULT_ERASER = {
    "asset_library_type": "ESSENTIALS",
    "asset_library_identifier": "",
    "relative_asset_identifier": "brushes/essentials_brushes-mesh_texture.blend/Brush/Erase Hard",
}

_MSGBUS_OWNER = object()
# Image Editor tool of each workspace the last time the tools changed.
_LAST_TOOL = {}
# Image Editor spaces whose bars were already shown (or that were already
# painting when the file was opened); each is handled once.
_SHOWN_SPACES = set()


def _preferences():
    return get_addon_preferences()


def show_paint_bars_enabled():
    preferences = _preferences()
    return bool(getattr(preferences, "image_editor_paint_bars", True)) if preferences is not None else True


def is_eraser(brush):
    return brush is not None and getattr(brush, "blend", "") == ERASE_BLEND


def image_paint_tool_id(workspace):
    try:
        tool = workspace.tools.from_space_image_mode("PAINT", create=False)
    except DATA_ERRORS:
        return ""
    return str(getattr(tool, "idname", "") or "") if tool is not None else ""


def _paint_areas(workspace=None):
    """(window, area, region) of every visible Image Editor in Paint mode."""
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        if workspace is not None and getattr(window, "workspace", None) != workspace:
            continue
        screen = getattr(window, "screen", None)
        for area in tuple(getattr(screen, "areas", ()) or ()):
            if area.type != "IMAGE_EDITOR":
                continue
            space = area.spaces.active
            if getattr(space, "mode", "") != "PAINT":
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if region is not None:
                yield window, area, region


def activate_eraser(window, area, region, reference=None):
    """Make an eraser the active brush of the Image Editor's Erase tool."""
    reference = dict(reference or DEFAULT_ERASER)
    try:
        with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region):
            result = bpy.ops.brush.asset_activate(**reference)
    except DATA_ERRORS as exc:
        warn_once("image_paint_tools.eraser", "Could not choose an eraser brush", exc)
        return False
    return "FINISHED" in set(result)


def _ensure_eraser(workspace):
    for window, area, region in _paint_areas(workspace):
        scene = getattr(window, "scene", None)
        paint = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
        if paint is None or is_eraser(paint.brush):
            return
        activate_eraser(window, area, region)
        return


def _on_tools_changed():
    """An Erase tool picked in the toolbar starts with an eraser brush.

    Blender restores the brush the Erase tool used last (its own slot, apart
    from the Paint tool's). Only a brush that does not erase, the first time
    or after another brush was picked from the Erase tool, is replaced by the
    default eraser; it happens when the tool is picked, not while it is used.
    """
    for workspace in tuple(main_data_collection("workspaces", ()) or ()):
        key = workspace.name_full
        tool_id = image_paint_tool_id(workspace)
        previous = _LAST_TOOL.get(key)
        _LAST_TOOL[key] = tool_id
        if tool_id == ERASE_TOOL_ID and previous != ERASE_TOOL_ID:
            _ensure_eraser(workspace)


def _image_spaces():
    wm = getattr(bpy.context, "window_manager", None)
    for window in tuple(getattr(wm, "windows", ()) or ()):
        screen = getattr(window, "screen", None)
        for area in tuple(getattr(screen, "areas", ()) or ()):
            if area.type == "IMAGE_EDITOR":
                yield area.spaces.active


def show_paint_bars(space):
    """Show the Tool Settings bar and the toolbar of one Image Editor."""
    try:
        space.show_region_tool_header = True
        space.show_region_toolbar = True
    except DATA_ERRORS as exc:
        warn_once("image_paint_tools.bars", "Could not show the Image Editor paint bars", exc)


def _on_image_mode_changed():
    if not show_paint_bars_enabled():
        return
    for space in _image_spaces():
        if getattr(space, "mode", "") != "PAINT":
            continue
        pointer = space.as_pointer()
        if pointer in _SHOWN_SPACES:
            continue
        _SHOWN_SPACES.add(pointer)
        show_paint_bars(space)


def _prime_state():
    """Remember what is already on screen: an editor that was painting when the
    file was opened keeps its layout, and the current tools are not 'new'."""
    _LAST_TOOL.clear()
    _SHOWN_SPACES.clear()
    for workspace in tuple(main_data_collection("workspaces", ()) or ()):
        _LAST_TOOL[workspace.name_full] = image_paint_tool_id(workspace)
    for space in _image_spaces():
        if getattr(space, "mode", "") == "PAINT":
            _SHOWN_SPACES.add(space.as_pointer())


def _prime_state_deferred():
    try:
        _prime_state()
    except (AttributeError, *DATA_ERRORS) as exc:
        warn_once("image_paint_tools.prime", "Could not read the open workspaces", exc)
    return None


def _subscribe():
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    bpy.msgbus.subscribe_rna(
        key=(bpy.types.WorkSpace, "tools"),
        owner=_MSGBUS_OWNER,
        args=(),
        notify=_on_tools_changed,
    )
    bpy.msgbus.subscribe_rna(
        key=(bpy.types.SpaceImageEditor, "mode"),
        owner=_MSGBUS_OWNER,
        args=(),
        notify=_on_image_mode_changed,
    )


@persistent
def bie_image_paint_tools_load_post(*_args):
    _prime_state()
    _subscribe()


class BIE_TOOL_ImageErase(WorkSpaceTool):
    bl_space_type = "IMAGE_EDITOR"
    bl_context_mode = "PAINT"
    bl_idname = ERASE_TOOL_ID
    bl_label = "Erase"
    bl_description = (
        "Erase pixels to transparency with an eraser brush. The tool keeps its own brush: "
        "pick another eraser from the brush selector in the Tool Settings bar"
    )
    bl_icon = "brush.gpencil_draw.erase"
    bl_widget = None
    bl_options = {"USE_BRUSHES"}
    # Eraser brushes are Draw brushes with the Erase Alpha blend mode. With
    # this brush type Blender keeps the Erase tool's brush apart from the
    # Paint tool's one and does not leave the tool when an eraser is picked.
    bl_brush_type = "DRAW"
    bl_keymap = None


class BIE_PT_image_paint_randomize(Panel):
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_context = ".paint_common_2d"
    bl_category = "Tool"
    bl_parent_id = "IMAGE_PT_paint_stroke"
    bl_label = "Randomize"
    bl_options = {"DEFAULT_CLOSED"}

    @staticmethod
    def _color_owner(context):
        paint = context.tool_settings.image_paint
        brush = paint.brush
        if brush is None:
            return None, None
        unified = getattr(paint, "unified_paint_settings", None)
        owner = unified if (unified is not None and getattr(brush, "use_unified_color", False)) else brush
        return brush, owner

    @classmethod
    def poll(cls, context):
        space = getattr(context, "space_data", None)
        if getattr(space, "mode", "") != "PAINT":
            return False
        brush, owner = cls._color_owner(context)
        if brush is None or not hasattr(owner, "use_color_jitter"):
            return False
        return bool(brush.image_paint_capabilities.has_color)

    def draw_header(self, context):
        _brush, owner = self._color_owner(context)
        layout = self.layout
        layout.use_property_split = False
        layout.prop(owner, "use_color_jitter", text=self.bl_label if self.is_popover else "")

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        _brush, owner = self._color_owner(context)
        col = layout.column(align=True)
        col.enabled = bool(owner.use_color_jitter)
        for amount, per_stroke, pressure, label in (
            ("hue_jitter", "use_stroke_random_hue", "use_random_press_hue", "Hue"),
            ("saturation_jitter", "use_stroke_random_sat", "use_random_press_sat", "Saturation"),
            ("value_jitter", "use_stroke_random_val", "use_random_press_val", "Value"),
        ):
            row = col.row(align=True)
            row.prop(owner, amount, slider=True, text=label)
            row.prop(owner, per_stroke, text="", icon="GP_SELECT_STROKES")
            row.prop(owner, pressure, text="", icon="STYLUS_PRESSURE")


classes = (BIE_PT_image_paint_randomize,)
_REGISTERED_TOOLS = []


def _move_after_paint_tool():
    """Put Erase right below Paint.

    ``register_tool(after=...)`` in Blender 5.3 looks for the end of a group
    inside the tool definition instead of the toolbar list, so the tool lands
    one slot too low (below Blur). Moving it in the same list keeps
    ``unregister_tool`` working, since that looks the tool up by identity.
    """
    try:
        from bl_ui.space_toolsystem_common import ToolSelectPanelHelper
        panel = ToolSelectPanelHelper._tool_class_from_space_type("IMAGE_EDITOR")
        tools = panel._tools["PAINT"]
        index = next(i for i, item in enumerate(tools) if getattr(item, "idname", None) == ERASE_TOOL_ID)
        paint = next(i for i, item in enumerate(tools) if getattr(item, "idname", None) == PAINT_TOOL_ID)
    except (ImportError, KeyError, StopIteration, *DATA_ERRORS):
        return
    if index != paint + 1:
        tools.insert(paint + 1, tools.pop(index))


# Blender 5.2 picks the toolbar tool from the brush: activating an eraser
# brush jumps back to the Paint tool and stores the eraser in Paint's slot,
# so the Erase tool needs Blender 5.3.
ERASE_TOOL_SUPPORTED = bpy.app.version >= (5, 3, 0)


def _register_tool():
    if not ERASE_TOOL_SUPPORTED:
        return
    try:
        bpy.utils.register_tool(BIE_TOOL_ImageErase, after={PAINT_TOOL_ID}, separator=False)
        _REGISTERED_TOOLS.append(BIE_TOOL_ImageErase)
    except (ValueError, RuntimeError, *DATA_ERRORS) as exc:
        warn_once("image_paint_tools.tool", "Could not add the Image Editor Erase tool", exc)
        return
    _move_after_paint_tool()


def _unregister_tool():
    while _REGISTERED_TOOLS:
        tool = _REGISTERED_TOOLS.pop()
        try:
            bpy.utils.unregister_tool(tool)
        except (ValueError, RuntimeError, *DATA_ERRORS):
            pass


def register():
    register_classes(classes)
    if bpy.app.background:
        return
    _register_tool()
    # When Blender starts with the add-on enabled, register() runs before the
    # file is loaded and bpy.data is restricted (no workspaces yet): read the
    # screen once Blender is ready.
    if isinstance(bpy.data, bpy.types.BlendData):
        _prime_state()
    else:
        bpy.app.timers.register(_prime_state_deferred, first_interval=0.0)
    _subscribe()
    append_handler_once(bpy.app.handlers.load_post, bie_image_paint_tools_load_post)


def unregister():
    remove_handlers_by_name(bpy.app.handlers.load_post, bie_image_paint_tools_load_post.__name__)
    try:
        bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    except DATA_ERRORS:
        pass
    if bpy.app.timers.is_registered(_prime_state_deferred):
        bpy.app.timers.unregister(_prime_state_deferred)
    _unregister_tool()
    _LAST_TOOL.clear()
    _SHOWN_SPACES.clear()
    unregister_classes(classes)


__all__ = (
    "DEFAULT_ERASER",
    "ERASE_TOOL_ID",
    "activate_eraser",
    "image_paint_tool_id",
    "is_eraser",
    "show_paint_bars",
)
