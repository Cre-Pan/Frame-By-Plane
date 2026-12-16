"""Frame By Plane image effects for the 5.3 Compositor stack and VSE strips.

``assets/compositor_effects`` holds the Frame By Plane image effects rebuilt
as compositor node groups by ``tools/build_compositor_effects.py``. They need
no render passes, so each one works as a Scene Effect (Add Scene Effect), as a
Video Sequencer strip modifier (Add Modifier) and as a group node.

Two ways to reach them:

* The folder is registered as the "Frame By Plane Effects" asset library
  (Preferences > Frame By Plane, on by default). Its catalogs reuse Blender's
  own Compositing folders (Camera & Lens Effects, Creative, Mask) and add new
  ones (Blur & Sharpen, Color, Distort, Light, Pixel & Print), so Blender
  lists the effects inside its own Add Scene Effect and Add Modifier menus.
* A "Frame By Plane" submenu, with the add-on icon, is appended to both
  menus. It shows the same folders with the custom Frame By Plane icons, plus
  the depth-aware Scene Effects of ``compositor_library``.
"""

import json
from pathlib import Path

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy.types import Menu, Operator

from .registration import register_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS, fbp_warn
from .service_registry import call_service, register_service, unregister_service


LIBRARY_FOLDER = "compositor_effects"
INDEX_FILENAME = "fbp_compositor_effects_index.json"
ASSET_LIBRARY_NAME = "Frame By Plane Effects"
EFFECT_ID_KEY = "fbp_compositor_effect_id"
EFFECT_VERSION_KEY = "fbp_compositor_effect_version"
MIN_BLENDER = (5, 3, 0)

# Menu order and the Frame By Plane artwork that stands for each folder.
CATEGORY_ICONS = (
    ("Camera & Lens Effects", "CHROMATIC_ABERRATION", 'CAMERA_DATA'),
    ("Blur & Sharpen", "GAUSSIAN_BLUR", 'ONIONSKIN_ON'),
    ("Color", "HUE_SATURATION", 'COLOR'),
    ("Creative", "FAMILY_EDGE", 'BRUSH_DATA'),
    ("Distort", "FAMILY_WAVE", 'MOD_WAVE'),
    ("Light", "GRADIENT_LIGHT", 'OUTLINER_OB_LIGHT'),
    ("Pixel & Print", "HALFTONE", 'MESH_GRID'),
    ("Mask", "GRADIENT_MASK", 'MOD_MASK'),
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
# Icons
# ---------------------------------------------------------------------------


def _effect_icon_kwargs(key, fallback):
    """Custom Frame By Plane artwork for key, else the effect's Blender icon."""
    try:
        from .ui_icons import effect_icon_kwargs
        from .effects_registry import FBP_EFFECT_REGISTRY
    except ImportError:
        return {"icon": fallback}
    definition = FBP_EFFECT_REGISTRY.get(key) or {}
    try:
        return effect_icon_kwargs(key, fallback=str(definition.get("icon") or fallback))
    except FBP_DATA_ERRORS:
        return {"icon": fallback}


def addon_icon_kwargs():
    try:
        from .ui_icons import ui_icon_value
        value = ui_icon_value("menu.fbp_addon")
    except (ImportError,) + FBP_DATA_ERRORS:
        value = 0
    return {"icon_value": value} if value else {"icon": 'NODE_COMPOSITING'}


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


# ---------------------------------------------------------------------------
# Menus
# ---------------------------------------------------------------------------


def _category_idname(target, index):
    return f"FBP_MT_{target.lower()}_effects_{index}"


def _make_category_menu(target, index, category):
    def draw(self, _context):
        layout = self.layout
        layout.operator_context = 'EXEC_DEFAULT'
        for key, label, _text in effect_entries(category):
            props = layout.operator(
                FBP_OT_add_compositor_effect.bl_idname, text=label,
                **_effect_icon_kwargs(key, 'NODE_COMPOSITING'),
            )
            props.key = key
            props.target = target

    return type(_category_idname(target, index), (Menu,), {
        "bl_idname": _category_idname(target, index),
        "bl_label": category,
        "draw": draw,
    })


def _draw_categories(layout, target):
    for index, (category, artwork, fallback) in enumerate(CATEGORY_ICONS):
        if not effect_entries(category):
            continue
        layout.menu(_category_idname(target, index), text=category, **_effect_icon_kwargs(artwork, fallback))


class FBP_MT_scene_effects(Menu):
    bl_idname = "FBP_MT_scene_effects"
    bl_label = "Frame By Plane"

    def draw(self, _context):
        layout = self.layout
        _draw_categories(layout, 'SCENE')
        if call_service("compositor.library_available", default=False):
            layout.separator()
            layout.menu("FBP_MT_compositor_library_effects", text="Depth (3D Scene)", icon='IMAGE_ZDEPTH')


class FBP_MT_strip_effects(Menu):
    bl_idname = "FBP_MT_strip_effects"
    bl_label = "Frame By Plane"

    def draw(self, _context):
        _draw_categories(self.layout, 'STRIP')


def _draw_scene_effect_menu(self, _context):
    if not library_available() and not call_service("compositor.library_available", default=False):
        return
    self.layout.separator()
    self.layout.menu(FBP_MT_scene_effects.bl_idname, **addon_icon_kwargs())


def _draw_strip_modifier_menu(self, context):
    if not library_available() or _active_strip(context) is None:
        return
    self.layout.separator()
    self.layout.menu(FBP_MT_strip_effects.bl_idname, **addon_icon_kwargs())


_CATEGORY_MENUS = tuple(
    _make_category_menu(target, index, category)
    for target in ('SCENE', 'STRIP')
    for index, (category, _artwork, _fallback) in enumerate(CATEGORY_ICONS)
)

classes = (
    FBP_OT_add_compositor_effect,
    *_CATEGORY_MENUS,
    FBP_MT_scene_effects,
    FBP_MT_strip_effects,
)

_MENU_HOOKS = (
    ("SCENE_MT_add_compositor_effect", _draw_scene_effect_menu),
    ("SEQUENCER_MT_modifier_add", _draw_strip_modifier_menu),
)


def _hook_menus(add):
    for menu_name, callback in _MENU_HOOKS:
        menu = getattr(bpy.types, menu_name, None)
        if menu is None:
            continue
        try:
            menu.remove(callback)
        except (ValueError, AttributeError):
            pass
        if add:
            menu.append(callback)


def register():
    register_classes(classes)
    _hook_menus(True)
    register_service("compositor.ensure_effect_group", ensure_group, owner=__name__)
    register_service("compositor.sync_effect_library", sync_asset_library, owner=__name__)
    sync_asset_library()


def unregister():
    unregister_service("compositor.sync_effect_library")
    unregister_service("compositor.ensure_effect_group")
    if not bpy.app.background:
        # Leave no library behind when the add-on is disabled or removed.
        sync_asset_library(False)
    _hook_menus(False)
    unregister_classes(classes)
