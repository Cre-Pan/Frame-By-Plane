"""Drawing Sequence: an empty image sequence plane to paint frame by frame.

The artist picks a size and a number of drawings. Frame By Plane writes that
many fully transparent PNG files into a new folder::

    <Project Folder or .blend folder>/<Name>/<name>_0001.png ... <name>_NNNN.png

and builds an ordinary image sequence plane from them, so every Frame By
Plane feature (holds, effects, retouch layers, Append into other files)
works on it like on any imported sequence.

The plane's sequence is then shown in an Image Editor in Paint mode. The
editor follows the plane's frame (``paint_layers.sync_image_editors_to_planes``),
so moving the timeline shows the drawing the plane shows there and every
stroke lands in that drawing's own file. With Better Image Editor installed,
its paint, shape and selection tools work on each drawing too.

Painted drawings live in Blender's memory until they are written: saving the
.blend file writes every painted drawing of these planes to its PNG first
(``Image > Save Sequence`` in the Image Editor does it at any time).
"""

from __future__ import annotations

import os
import shutil

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, IntProperty, StringProperty

from .registration import (
    append_handler_once, register_classes, remove_handlers_by_name,
    unregister_classes,
)
from .runtime import FBP_DATA_ERRORS, fbp_warn


DRAWING_SEQUENCE_KEY = "fbp_drawing_sequence"
MAX_FRAMES = 2000
MAX_SIDE = 8192
_MODULE_SUFFIX = "drawing_sequence"


def _warn(message, exc=None):
    fbp_warn(message, exc, event="drawing_sequence")


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def default_base_directory(scene):
    """Folder that receives new drawing folders: Project Folder, else the .blend's."""
    from .path_utils import fbp_scene_project_path
    base = ""
    try:
        base = str(fbp_scene_project_path(scene) or "")
    except FBP_DATA_ERRORS:
        base = ""
    if not base and bpy.data.filepath:
        base = os.path.dirname(bpy.data.filepath)
    return bpy.path.abspath(base) if base else ""


def file_stem(name):
    stem = bpy.path.clean_name(str(name or "").strip()).strip("_")
    return stem or "Drawing"


def unique_folder(base, name):
    """``base/name``, or ``base/name_2``... when a non-empty folder is in the way."""
    stem = file_stem(name)
    candidate = os.path.join(base, stem)
    index = 2
    while os.path.isdir(candidate) and os.listdir(candidate):
        candidate = os.path.join(base, f"{stem}_{index}")
        index += 1
    return candidate


def write_blank_sequence(folder, stem, count, width, height):
    """Write ``count`` transparent PNGs named ``stem_0001.png``...; return the names."""
    from .native_backend import _write_transparent_png
    os.makedirs(folder, exist_ok=True)
    digits = max(4, len(str(count)))
    names = [f"{stem}_{index:0{digits}d}.png" for index in range(1, count + 1)]
    first = os.path.join(folder, names[0])
    _write_transparent_png(first, width, height)
    for name in names[1:]:
        shutil.copyfile(first, os.path.join(folder, name))
    return names


# ---------------------------------------------------------------------------
# Rigs, images and saving
# ---------------------------------------------------------------------------

def is_drawing_sequence(rig):
    try:
        return bool(rig is not None and rig.get(DRAWING_SEQUENCE_KEY))
    except FBP_DATA_ERRORS:
        return False


def drawing_sequence_rigs():
    for obj in bpy.data.objects:
        if is_drawing_sequence(obj) and getattr(obj, "fbp_plane_target", None) is not None:
            yield obj


def rig_image(rig):
    from .paint_layers import plane_image
    try:
        return plane_image(rig)
    except FBP_DATA_ERRORS:
        return None


def _image_editor_override(image):
    """Context override for an Image Editor showing ``image``, else ``edit_image``."""
    window_manager = getattr(bpy.context, "window_manager", None)
    for window in getattr(window_manager, "windows", ()):
        for area in window.screen.areas:
            if area.type != 'IMAGE_EDITOR' or area.spaces.active.image != image:
                continue
            region = next((r for r in area.regions if r.type == 'WINDOW'), None)
            if region is not None:
                return {"window": window, "area": area, "region": region}
    return {"edit_image": image}


def save_painted_drawings(images=None):
    """Write the painted drawings of every Drawing Sequence plane to disk.

    Returns the number of sequences written. Only painted frames are written
    (``image.save_sequence`` skips untouched ones).
    """
    if images is None:
        images = {rig_image(rig) for rig in drawing_sequence_rigs()}
    saved = 0
    for image in images:
        try:
            if image is None or image.source != 'SEQUENCE' or not image.is_dirty:
                continue
            with bpy.context.temp_override(**_image_editor_override(image)):
                if not bpy.ops.image.save_sequence.poll():
                    _warn(f"Could not write the painted drawings of {image.name}: open it in an Image Editor and use Image > Save Sequence")
                    continue
                bpy.ops.image.save_sequence()
            saved += 1
        except Exception as exc:
            _warn(f"Could not write the painted drawings of {getattr(image, 'name', '?')}", exc)
            continue
        _after_save(image)
    return saved


def _after_save(image):
    """Thumbnails of the frame list read the files again."""
    try:
        from .layers import invalidate_preview_path
    except ImportError:
        return
    for rig in drawing_sequence_rigs():
        if rig_image(rig) != image:
            continue
        for item in getattr(rig, "fbp_images", ()):
            path = str(getattr(item, "filepath", "") or "")
            if path:
                try:
                    invalidate_preview_path(path)
                except FBP_DATA_ERRORS:
                    pass


@persistent
def fbp_drawing_sequence_save_pre(*_args):
    try:
        save_painted_drawings()
    except Exception as exc:
        _warn("Could not write the painted drawings before saving the file", exc)


# ---------------------------------------------------------------------------
# Image Editor
# ---------------------------------------------------------------------------

def _window_region(area):
    return next((r for r in area.regions if r.type == 'WINDOW'), None)


def _image_editor_area(context, preferred=None):
    """An Image Editor of the current screen; split the largest 3D View when none."""
    if preferred is not None and preferred.type == 'IMAGE_EDITOR':
        return preferred
    screen = context.screen
    if screen is None:
        return None
    editors = [area for area in screen.areas if area.type == 'IMAGE_EDITOR']
    if editors:
        return max(editors, key=lambda area: area.width * area.height)
    views = [area for area in screen.areas if area.type == 'VIEW_3D']
    if not views:
        return None
    view = max(views, key=lambda area: area.width * area.height)
    region = _window_region(view)
    before = {area.as_pointer() for area in screen.areas}
    try:
        with context.temp_override(window=context.window, area=view, region=region):
            bpy.ops.screen.area_split(direction='VERTICAL', factor=0.5)
    except Exception as exc:
        _warn("Could not open an Image Editor beside the 3D Viewport", exc)
        return None
    added = [area for area in screen.areas if area.as_pointer() not in before]
    if not added:
        return None
    area = added[0]
    area.type = 'IMAGE_EDITOR'
    return area


def show_in_image_editor(context, image, preferred=None):
    """Show ``image`` in Paint mode, following the plane's frame. Returns the area."""
    area = _image_editor_area(context, preferred)
    if area is None:
        return None
    space = area.spaces.active
    space.image = image
    try:
        space.image_user.frame_duration = max(1, int(image.frame_duration or 1))
        space.image_user.use_auto_refresh = True
    except FBP_DATA_ERRORS:
        pass
    try:
        space.mode = 'PAINT'
    except FBP_DATA_ERRORS as exc:
        _warn("Could not switch the Image Editor to Paint mode", exc)
    try:
        from .paint_layers import sync_image_editors_to_planes
        sync_image_editors_to_planes()
    except Exception as exc:
        _warn("Could not sync the Image Editor to the plane", exc)
    _fit_view_later(area)
    area.tag_redraw()
    return area


def _fit_view_later(area):
    """Fit the drawing in the editor once its new region has a size."""
    pointer = area.as_pointer()

    def fit():
        window_manager = getattr(bpy.context, "window_manager", None)
        for window in getattr(window_manager, "windows", ()):
            for candidate in window.screen.areas:
                if candidate.as_pointer() != pointer or candidate.type != 'IMAGE_EDITOR':
                    continue
                region = _window_region(candidate)
                if region is None or region.width < 2:
                    return None
                try:
                    with bpy.context.temp_override(window=window, area=candidate, region=region):
                        bpy.ops.image.view_all(fit_view=True)
                except Exception:
                    pass  # Fitting the view is cosmetic.
                return None
        return None

    bpy.app.timers.register(fit, first_interval=0.1)


# ---------------------------------------------------------------------------
# Operator
# ---------------------------------------------------------------------------

class FBP_OT_NewDrawingSequence(bpy.types.Operator):
    bl_idname = "fbp.new_drawing_sequence"
    bl_label = "Drawing Sequence"
    bl_description = (
        "Create a plane playing an empty, transparent image sequence and paint it "
        "frame by frame in the Image Editor. Each drawing is a PNG file in a new folder"
    )
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(
        name="Name",
        description="Name of the plane and of the folder that holds its drawings",
        default="Drawing",
    )
    directory: StringProperty(
        name="Folder",
        description=(
            "Where the new drawing folder is created. Empty: the Project Folder, "
            "else the folder of the saved .blend file"
        ),
        subtype='DIR_PATH',
        default="",
    )
    width: IntProperty(
        name="Width",
        description="Width of every drawing in pixels",
        default=1920, min=1, max=MAX_SIDE, subtype='PIXEL',
    )
    height: IntProperty(
        name="Height",
        description="Height of every drawing in pixels",
        default=1080, min=1, max=MAX_SIDE, subtype='PIXEL',
    )
    frame_count: IntProperty(
        name="Drawings",
        description="Number of empty drawings in the sequence",
        default=12, min=1, max=MAX_FRAMES, soft_max=240,
    )
    open_image_editor: BoolProperty(
        name="Paint in Image Editor",
        description=(
            "Show the sequence in an Image Editor in Paint mode. Without an Image Editor "
            "on screen, the largest 3D Viewport is split in two"
        ),
        default=True,
    )

    def invoke(self, context, event):
        del event
        render = context.scene.render
        scale = max(1, int(render.resolution_percentage)) / 100.0
        self.width = max(1, min(MAX_SIDE, int(round(render.resolution_x * scale))))
        self.height = max(1, min(MAX_SIDE, int(round(render.resolution_y * scale))))
        if not self.directory:
            self.directory = default_base_directory(context.scene)
        return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Create")

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "name")
        layout.prop(self, "directory")
        if not self.directory:
            layout.label(text="Save the .blend file or choose a folder", icon='ERROR')
        col = layout.column(align=True)
        col.prop(self, "width")
        col.prop(self, "height")
        layout.prop(self, "frame_count")
        scene = context.scene
        if hasattr(scene, "fbp_pre_duration"):
            layout.prop(scene, "fbp_pre_duration", text="Frame Hold")
        layout.prop(self, "open_image_editor")

    def execute(self, context):
        base = bpy.path.abspath(self.directory) if self.directory else default_base_directory(context.scene)
        if not base:
            self.report({'ERROR'}, "Save the .blend file or choose a folder for the drawings")
            return {'CANCELLED'}
        width = max(1, min(MAX_SIDE, int(self.width)))
        height = max(1, min(MAX_SIDE, int(self.height)))
        count = max(1, min(MAX_FRAMES, int(self.frame_count)))
        folder = unique_folder(base, self.name)
        try:
            names = write_blank_sequence(folder, file_stem(self.name).lower(), count, width, height)
        except OSError as exc:
            self.report({'ERROR'}, f"Could not write the drawings in {folder}: {exc}")
            return {'CANCELLED'}

        from .operator_import import _fbp_execute_single_plane_import
        preferred = context.area if context.area is not None and context.area.type == 'IMAGE_EDITOR' else None
        result = _fbp_execute_single_plane_import(self, context, folder, names)
        if 'FINISHED' not in result:
            return result
        rig = context.view_layer.objects.active
        if rig is None or not getattr(rig, "fbp_plane_target", None):
            self.report({'WARNING'}, "The plane was created, but it is not the active layer")
            return {'FINISHED'}
        rig[DRAWING_SEQUENCE_KEY] = True
        image = rig_image(rig)
        if self.open_image_editor and image is not None and not bpy.app.background:
            if show_in_image_editor(context, image, preferred) is None:
                self.report({'WARNING'}, "Open an Image Editor and pick the drawing sequence to paint it")
        self.report({'INFO'}, f"{count} empty drawings in {folder}")
        return {'FINISHED'}


def draw_image_editor_menu(self, context):
    del context
    layout = self.layout
    layout.separator()
    layout.operator_context = 'INVOKE_DEFAULT'
    layout.operator(FBP_OT_NewDrawingSequence.bl_idname, text="New Drawing Sequence Plane", icon='TPAINT_HLT')


classes = (FBP_OT_NewDrawingSequence,)


def register():
    register_classes(classes)
    append_handler_once(bpy.app.handlers.save_pre, fbp_drawing_sequence_save_pre, module_suffix=_MODULE_SUFFIX)
    if not bpy.app.background:
        bpy.types.IMAGE_MT_image.append(draw_image_editor_menu)


def unregister():
    if not bpy.app.background:
        try:
            bpy.types.IMAGE_MT_image.remove(draw_image_editor_menu)
        except (ValueError, RuntimeError):
            pass
    try:
        remove_handlers_by_name(bpy.app.handlers.save_pre, "fbp_drawing_sequence_save_pre", module_suffix=_MODULE_SUFFIX)
    except (TypeError, *FBP_DATA_ERRORS):
        pass
    unregister_classes(classes)
