"""Frame By Plane image effects for the 5.3 Compositor stack and VSE strips.

``assets/compositor_effects`` holds the Frame By Plane image effects rebuilt
as compositor node groups by ``tools/build_compositor_effects.py``. They need
no render passes, so each one works as a Scene Effect (Add Scene Effect), as a
Video Sequencer strip modifier (Add Modifier) and as a group node.

The folder is registered as the "Frame By Plane Effects" asset library
(Preferences > Frame By Plane, on by default). Its catalogs reuse Blender's
own Compositing folders (Camera & Lens Effects, Creative, Mask) and add new
ones (Blur & Sharpen, Color, Distort, Light, Pixel & Print), so Blender lists
the effects inside its own Add Scene Effect and Add Modifier menus.
``fbp.add_compositor_effect`` adds one from scripts.
"""

import json
from pathlib import Path

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy.types import Operator

from .registration import register_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS, fbp_warn
from .service_registry import register_service, unregister_service


LIBRARY_FOLDER = "compositor_effects"
INDEX_FILENAME = "fbp_compositor_effects_index.json"
ASSET_LIBRARY_NAME = "Frame By Plane Effects"
EFFECT_ID_KEY = "fbp_compositor_effect_id"
EFFECT_VERSION_KEY = "fbp_compositor_effect_version"
MIN_BLENDER = (5, 3, 0)

# Asset catalogs (folders of Blender's menus) the effects use.
CATEGORIES = (
    "Camera & Lens Effects", "Blur & Sharpen", "Color", "Creative",
    "Distort", "Light", "Pixel & Print", "Mask",
)

_INDEX_CACHE = {"key": None, "payload": None}


def library_folder():
    return Path(__file__).resolve().parent / "assets" / LIBRARY_FOLDER


def library_index():
    """Return the parsed index, or None when the library is missing."""
    path = library_folder() / INDEX_FILENAME
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (stat.st_mtime_ns, stat.st_size)
    if _INDEX_CACHE["key"] != key:
        payload = None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if int(payload.get("version", 0)) < 1 or not isinstance(payload.get("groups"), dict):
                payload = None
        except (OSError, TypeError, ValueError, AttributeError) as exc:
            fbp_warn(f"Could not read {path.name}", exc)
            payload = None
        _INDEX_CACHE["key"] = key
        _INDEX_CACHE["payload"] = payload
    return _INDEX_CACHE["payload"]


def library_available():
    if bpy.app.version < MIN_BLENDER:
        return False
    index = library_index()
    if not index:
        return False
    return (library_folder() / str(index.get("file", ""))).is_file()


def effect_entries(category=None):
    """(key, label, description) of every effect, optionally in one folder, by label."""
    index = library_index() or {}
    entries = []
    for key, data in dict(index.get("groups", {})).items():
        if category is not None and data.get("catalog") != category:
            continue
        entries.append((key, str(data.get("label", key)), str(data.get("description", ""))))
    entries.sort(key=lambda item: item[1].lower())
    return entries


# ---------------------------------------------------------------------------
# Asset library: lists the effects in Blender's own menus
# ---------------------------------------------------------------------------


def _preferences():
    package = __package__ or "frame_by_plane"
    addon = bpy.context.preferences.addons.get(package)
    return getattr(addon, "preferences", None)


def native_menus_enabled():
    prefs = _preferences()
    return bool(getattr(prefs, "compositor_effects_in_blender_menus", True))


def _own_asset_libraries():
    libraries = bpy.context.preferences.filepaths.asset_libraries
    return [library for library in libraries if library.name == ASSET_LIBRARY_NAME]


def _prefer_append(library):
    """Append (reusing data when Blender offers it) instead of linking or packing."""
    if library.import_method in {'APPEND_REUSE', 'APPEND'}:
        return
    for method in ('APPEND_REUSE', 'APPEND'):
        try:
            library.import_method = method
            return
        except TypeError:
            continue


def sync_asset_library(enabled=None):
    """Add, repoint or remove the Frame By Plane Effects asset library."""
    if bpy.app.background and enabled is None:
        return False
    if enabled is None:
        enabled = native_menus_enabled()
    enabled = bool(enabled) and library_available()
    libraries = bpy.context.preferences.filepaths.asset_libraries
    folder = str(library_folder())
    try:
        own = _own_asset_libraries()
        if not enabled:
            for library in own:
                libraries.remove(library)
            return False
        library = own[0] if own else libraries.new(name=ASSET_LIBRARY_NAME, directory=folder)
        for extra in own[1:]:
            libraries.remove(extra)
        if Path(library.path) != Path(folder):
            library.path = folder
        _prefer_append(library)
        if not library.enabled:
            library.enabled = True
        return True
    except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
        fbp_warn("Could not register the Frame By Plane Effects asset library", exc)
        return False


def _drop_library_if_uninstalled():
    """Timer run after unregister: forget the library once its folder is gone.

    Disabling or updating the add-on keeps the library: Blender only reads a
    re-added asset library's catalogs after a restart, so removing and adding
    it again in one session would hide the effects from the menus. Only an
    uninstall, which deletes the folder, removes it.
    """
    try:
        libraries = bpy.context.preferences.filepaths.asset_libraries
        for library in [lib for lib in libraries if lib.name == ASSET_LIBRARY_NAME]:
            if not Path(library.path).is_dir():
                libraries.remove(library)
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return None


def update_native_menus_cb(self, _context):
    sync_asset_library(bool(getattr(self, "compositor_effects_in_blender_menus", True)))


# ---------------------------------------------------------------------------
# Appending and adding
# ---------------------------------------------------------------------------


def _existing_group(key, version):
    for group in tuple(bpy.data.node_groups):
        try:
            if (
                group.bl_idname == "CompositorNodeTree"
                and group.get(EFFECT_ID_KEY) == key
                and int(group.get(EFFECT_VERSION_KEY, 0)) == version
                and group.library is None
            ):
                return group
        except FBP_DATA_ERRORS:
            continue
    return None


def ensure_group(key):
    """Return the node group of effect key, appending it once per file."""
    if not library_available():
        raise RuntimeError("Frame By Plane compositor effects need Blender 5.3 or newer")
    index = library_index()
    data = dict(index.get("groups", {})).get(key)
    if not data:
        raise RuntimeError(f"Unknown Frame By Plane compositor effect: {key}")
    version = int(index.get("version", 1))
    group = _existing_group(key, version)
    if group is not None:
        return group
    path = library_folder() / str(index.get("file", ""))
    name = str(data["name"])
    with bpy.data.libraries.load(str(path), link=False) as (source, target):
        if name not in source.node_groups:
            raise RuntimeError(f"Frame By Plane compositor effects have no {name}")
        target.node_groups = [name]
    group = target.node_groups[0] if target.node_groups else None
    if group is None:
        raise RuntimeError(f"Could not load {name}")
    try:
        if group.asset_data is not None:
            group.asset_clear()
        group.use_fake_user = False
    except FBP_DATA_ERRORS:
        pass
    return group


def add_scene_effect(scene, key):
    effects = getattr(scene, "compositor_effects", None)
    if effects is None:
        raise RuntimeError("Scene Effects need Blender 5.3 or newer")
    group = ensure_group(key)
    effect = effects.new(group.name)
    effect.node_group = group
    effects.active = effect
    return effect


def add_strip_modifier(strip, key):
    group = ensure_group(key)
    label = str((library_index() or {}).get("groups", {}).get(key, {}).get("label", group.name))
    modifier = strip.modifiers.new(name=label, type='COMPOSITOR')
    modifier.node_group = group
    modifiers = strip.modifiers
    if hasattr(modifiers, "active"):
        try:
            modifiers.active = modifier
        except FBP_DATA_ERRORS:
            pass
    return modifier


def _active_strip(context):
    editor = getattr(context.scene, "sequence_editor", None) if context.scene else None
    strip = getattr(context, "active_strip", None) or getattr(editor, "active_strip", None)
    if strip is None or getattr(strip, "type", "") == 'SOUND':
        return None
    return strip


class FBP_OT_add_compositor_effect(Operator):
    bl_idname = "fbp.add_compositor_effect"
    bl_label = "Add Frame By Plane Effect"
    bl_description = "Add a Frame By Plane image effect"
    bl_options = {'REGISTER', 'UNDO'}

    key: StringProperty(options={'HIDDEN'})
    target: EnumProperty(
        items=(
            ('SCENE', "Scene Effect", "Add to the scene compositor stack"),
            ('STRIP', "Strip Modifier", "Add as a Compositor modifier of the active strip"),
        ),
        default='SCENE',
        options={'HIDDEN'},
    )

    @classmethod
    def poll(cls, context):
        return context.scene is not None and library_available()

    @classmethod
    def description(cls, context, properties):
        for key, _label, text in effect_entries():
            if key == properties.key:
                return text
        return cls.bl_description

    def execute(self, context):
        try:
            if self.target == 'STRIP':
                strip = _active_strip(context)
                if strip is None:
                    self.report({'ERROR'}, "Select an image, movie or effect strip first")
                    return {'CANCELLED'}
                add_strip_modifier(strip, self.key)
            else:
                add_scene_effect(context.scene, self.key)
        except (RuntimeError, OSError) + FBP_DATA_ERRORS as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (FBP_OT_add_compositor_effect,)


def register():
    register_classes(classes)
    register_service("compositor.ensure_effect_group", ensure_group, owner=__name__)
    register_service("compositor.sync_effect_library", sync_asset_library, owner=__name__)
    sync_asset_library()


def unregister():
    unregister_service("compositor.sync_effect_library")
    unregister_service("compositor.ensure_effect_group")
    if not bpy.app.background:
        # Keep the library through a disable or an update (see
        # _drop_library_if_uninstalled); drop it once an uninstall removed
        # the folder.
        try:
            bpy.app.timers.register(_drop_library_if_uninstalled, first_interval=2.0)
        except (AttributeError, RuntimeError, ValueError):
            pass
    unregister_classes(classes)
