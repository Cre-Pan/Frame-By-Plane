"""Smooth full screen for the 3D Viewport.

Blender's own shortcut (Ctrl+Space) swaps the layout in one step. This
operator still lets Blender do the swap, and only draws the change: a picture
of the Viewport grows over the other editors before entering, and shrinks back
to its place after leaving. The layout itself is never touched, so it always
comes back exactly as it was. Whenever the picture cannot be made, the
shortcut behaves as in Blender.
"""

from __future__ import annotations

import time

import bpy

from .registration import register_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS, fbp_warn
from .shortcut_runtime import (
    addon_keymap,
    keyconfig_triplet,
    refresh_keymap_registration,
    remove_matching_keymap_items,
    shortcut_enabled,
    unregister_keymap_items,
)

try:
    import gpu
    from gpu_extras.batch import batch_for_shader
except ImportError:  # pragma: no cover - always present inside Blender
    gpu = batch_for_shader = None

_SECONDS = 0.38
_CAPTURE_SECONDS = 0.4  # give up on the picture after this long
_NATIVE = "screen.screen_full_area"
_KEYMAPS: list = []
_SHADER = None
_TRANSITION = None


def _picture_shader():
    global _SHADER
    if _SHADER is None:
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant("MAT4", "ModelViewProjectionMatrix")
        info.push_constant("FLOAT", "exponent")
        info.sampler(0, "FLOAT_2D", "image")
        info.vertex_in(0, "VEC2", "pos")
        info.vertex_in(1, "VEC2", "texCoord")
        interface = gpu.types.GPUStageInterfaceInfo("fbp_viewport_fullscreen")
        interface.smooth("VEC2", "uv")
        info.vertex_out(interface)
        info.fragment_out(0, "VEC4", "fragColor")
        info.vertex_source(
            "void main() { uv = texCoord; gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0); }")
        info.fragment_source(
            "void main() { fragColor = vec4(pow(max(texture(image, uv).rgb, vec3(0.0)), vec3(exponent)), 1.0); }")
        _SHADER = gpu.shader.create_from_info(info)
    return _SHADER


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4.0 * t ** 3 if t < 0.5 else 1.0 - (2.0 - 2.0 * t) ** 3 * 0.5


def _rect(area):
    return (area.x, area.y, area.width, area.height)


def _main_region(area):
    return next((region for region in area.regions if region.type == "WINDOW"), None)


def _toggle(window, area) -> None:
    with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=_main_region(area)):
        bpy.ops.screen.screen_full_area()


def _can_animate(context) -> bool:
    if gpu is None or bpy.app.background:
        return False
    area, space = context.area, context.space_data
    if area is None or space is None or area.type != "VIEW_3D" or space.region_quadviews:
        return False
    # Cycles would start its render again just for the picture.
    if space.shading.type == "RENDERED" and context.engine not in {"BLENDER_EEVEE", "BLENDER_WORKBENCH"}:
        return False
    return context.screen.show_fullscreen or len(context.screen.areas) > 1


class _Transition:
    def __init__(self, window, area) -> None:
        self.window, self.area = window, area
        self.region = _main_region(area)
        self.space_ptr = area.spaces.active.as_pointer()
        self.leaving = bool(window.screen.show_fullscreen)
        self.small = self.big = _rect(area)
        if not self.leaving:
            areas = tuple(window.screen.areas)
            left, bottom = min(item.x for item in areas), min(item.y for item in areas)
            self.big = (left, bottom, max(item.x + item.width for item in areas) - left,
                        max(item.y + item.height for item in areas) - bottom)
        self.picture = None
        self.failed = False
        self.started = 0.0  # when the movement began, 0 until the picture is ready
        self.asked = time.monotonic()
        self.handlers: list = []
        space = bpy.types.SpaceView3D
        self.handlers.append((space, space.draw_handler_add(self._capture, (), "WINDOW", "POST_PIXEL"), "WINDOW"))
        area.tag_redraw()

    # -- drawing --------------------------------------------------------------
    def _capture(self) -> None:
        context = bpy.context
        if self.picture is not None or self.failed or context.region != self.region:
            return
        try:
            region, view = context.region, context.region_data
            picture = gpu.types.GPUOffScreen(region.width, region.height)
            picture.draw_view3d(context.scene, context.view_layer, context.space_data, region,
                                view.view_matrix, view.window_matrix, do_color_management=True)
            self.picture = picture
        except Exception as exc:
            self.failed = True
            fbp_warn("Could not animate the full screen Viewport", exc)

    def _draw(self) -> None:
        elapsed = time.monotonic() - self.started
        if self.picture is None or not self.started or elapsed > _SECONDS + 1.0:
            return
        context = bpy.context
        area, region = context.area, context.region
        if context.window != self.window or area is None or region is None:
            return
        same = area == self.area
        if same and region.type != "WINDOW":
            return  # the Viewport's own header and toolbar stay in place
        amount = _ease(elapsed / _SECONDS)
        amount = 1.0 - amount if self.leaving else amount
        x, y, w, h = (a + (b - a) * amount for a, b in zip(self.small, self.big, strict=True))
        x, y = x - region.x, y - region.y
        if x >= region.width or y >= region.height or x + w <= 0.0 or y + h <= 0.0:
            return
        picture = self.picture
        scale = max(w / picture.width, h / picture.height)
        u, v = w / (picture.width * scale) * 0.5, h / (picture.height * scale) * 0.5
        shader = _picture_shader()
        batch = batch_for_shader(shader, "TRI_FAN", {
            "pos": ((x, y), (x + w, y), (x + w, y + h), (x, y + h)),
            "texCoord": ((0.5 - u, 0.5 - v), (0.5 + u, 0.5 - v), (0.5 + u, 0.5 + v), (0.5 - u, 0.5 + v)),
        })
        gpu.state.blend_set("NONE")
        shader.bind()
        shader.uniform_sampler("image", picture.texture_color)
        # A 3D View converts what is drawn over it for the display, the others do not.
        shader.uniform_float("exponent", 2.2 if area.type == "VIEW_3D" and region.type == "WINDOW" else 1.0)
        batch.draw(shader)

    def _redraw(self) -> None:
        for area in self.window.screen.areas:
            for region in area.regions:
                region.tag_redraw()

    # -- clock ------------------------------------------------------------------
    def _start(self) -> None:
        if self.leaving:
            _toggle(self.window, self.area)
            areas = [area for area in self.window.screen.areas if area.type == "VIEW_3D"]
            self.area = next((area for area in areas if area.spaces.active.as_pointer() == self.space_ptr), None)
            if self.area is None:
                return  # Blender has left the full screen; there is no place to shrink to
            self.region = _main_region(self.area)
            self.small = _rect(self.area)
        done = set()
        for area in self.window.screen.areas:
            space = type(area.spaces.active)
            for kind in {region.type for region in area.regions}:
                if (space, kind) in done:
                    continue
                done.add((space, kind))
                try:
                    self.handlers.append((space, space.draw_handler_add(self._draw, (), kind, "POST_PIXEL"), kind))
                except (AttributeError, *FBP_DATA_ERRORS):
                    continue  # an editor that cannot be drawn over is covered at the end
        self.started = time.monotonic()
        self._redraw()

    def step(self):
        """One tick: seconds until the next one, ``None`` at the end."""
        now = time.monotonic()
        if not self.started:
            if self.failed or now - self.asked > _CAPTURE_SECONDS:
                _toggle(self.window, self.area)
                return None
            if self.picture is None:
                self.area.tag_redraw()
                return 0.005
            self._start()
            return 0.005 if self.started else None
        if now - self.started >= _SECONDS:
            if not self.leaving:
                _toggle(self.window, self.area)
            return None
        self._redraw()
        return 0.005

    def stop(self) -> None:
        for space, handler, kind in self.handlers:
            try:
                space.draw_handler_remove(handler, kind)
            except FBP_DATA_ERRORS:
                pass
        self.handlers.clear()
        self.picture = None
        try:
            self._redraw()
        except FBP_DATA_ERRORS:
            pass


def _stop() -> None:
    global _TRANSITION
    transition, _TRANSITION = _TRANSITION, None
    if transition is not None:
        transition.stop()


def _tick():
    if _TRANSITION is None:
        return None
    try:
        delay = _TRANSITION.step()
    except Exception as exc:  # for example the window was closed meanwhile
        fbp_warn("Could not animate the full screen Viewport", exc)
        delay = None
    if delay is None:
        _stop()
    return delay


class FBP_OT_ViewportFullscreen(bpy.types.Operator):
    bl_idname = "fbp.viewport_fullscreen"
    bl_label = "Smooth Full Screen Viewport"
    bl_description = "Grow the 3D Viewport to full screen, or shrink it back to its place"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"

    def execute(self, context):
        global _TRANSITION
        if _TRANSITION is not None:
            return {"CANCELLED"}
        if not _can_animate(context):
            bpy.ops.screen.screen_full_area()
            return {"FINISHED"}
        _TRANSITION = _Transition(context.window, context.area)
        # Persistent: opening a file meanwhile must still end the transition.
        bpy.app.timers.register(_tick, first_interval=0.0, persistent=True)
        return {"FINISHED"}


_CLASSES = (FBP_OT_ViewportFullscreen,)


def _native_shortcuts():
    """The keys Blender uses for its full screen, so a custom keymap is kept."""
    _window_manager, _addon_config, default_config = keyconfig_triplet()
    keymap = default_config.keymaps.get("Screen") if default_config else None
    keys = []
    for item in tuple(getattr(keymap, "keymap_items", ()) or ()):
        if item.idname == _NATIVE and item.active and not getattr(item.properties, "use_hide_panels", False):
            keys.append({"type": item.type, "value": item.value, "ctrl": bool(item.ctrl), "shift": bool(item.shift),
                         "alt": bool(item.alt), "oskey": bool(item.oskey)})
    return keys or [{"type": "SPACE", "value": "PRESS", "ctrl": True}]


def _unregister_keymaps() -> None:
    unregister_keymap_items(_KEYMAPS)


def _register_keymaps() -> bool:
    _unregister_keymaps()
    if not shortcut_enabled("shortcut_smooth_fullscreen"):
        return True
    keymap = addon_keymap("3D View", fallback_space_type="VIEW_3D")
    if keymap is None:
        return False
    idname = FBP_OT_ViewportFullscreen.bl_idname
    remove_matching_keymap_items(keymap, lambda item: item.idname == idname)
    for keys in _native_shortcuts():
        try:
            _KEYMAPS.append((keymap, keymap.keymap_items.new(idname, **keys)))
        except FBP_DATA_ERRORS as exc:
            fbp_warn("Could not register the full screen Viewport shortcut", exc)
    return True


def refresh_keymaps() -> bool:
    """Called by the add-on Preferences after a shortcut is turned on or off."""
    return refresh_keymap_registration(_register_keymaps)


def register() -> None:
    register_classes(_CLASSES)
    _register_keymaps()


def unregister() -> None:
    _unregister_keymaps()
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _stop()
    unregister_classes(_CLASSES)
