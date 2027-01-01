"""Starting values of Color Key, read from the layer's own image.

A new Color Key used to keep only pure green, so most drawings vanished as
soon as it was added. Now it looks at the drawing shown on the current frame:
a flat background along the borders is keyed out, and when there is none the
effect starts as a green screen key, which leaves other drawings as they are.
"""

from __future__ import annotations

import os

import bpy

from .lazy_numpy import np  # NumPy loads on first use, not at Blender start
from .runtime import FBP_DATA_ERRORS, fbp_set_rna_property_silent, fbp_warn


# Long side of the reduced copy the colors are read from.
_SAMPLE_SIDE = 256
# Share of the border a single color must cover to count as the background.
_BACKGROUND_SHARE = 0.5
# Linear RGB distance that gathers one color with its noise and shadows.
_CLUSTER_RADIUS = 0.2
# Keep in step with builtin_effects._key_color_distance.
KEY_SHADE_DARKEN = 0.75
_KEY_EPSILON = 1.0e-4
# Light Variation given to a colored background.
SCREEN_VARIATION = 0.5

_DEFAULTS = {
    "fbp_color_mask_color": (0.0, 1.0, 0.0, 1.0),
    "fbp_color_mask_tolerance": 0.12,
    "fbp_color_mask_light_variation": 0.0,
    "fbp_color_mask_softness": 0.08,
    "fbp_color_mask_factor": 1.0,
    "fbp_color_mask_invert": False,
    "fbp_color_mask_despill": 0.0,
    "fbp_color_mask_despill_reach": 0.0,
}
# Without a flat background: pure green is removed and nothing else changes.
_GREEN_SCREEN = {
    **_DEFAULTS,
    "fbp_color_mask_tolerance": 0.20,
    "fbp_color_mask_invert": True,
}


def _srgb_to_linear(rgb):
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _reduced(pixels):
    step = max(1, max(pixels.shape[:2]) // _SAMPLE_SIDE)
    return pixels[::step, ::step]


def _file_rgba(path):
    """Reduced RGBA floats (0..1, file values) of an image file, or ``None``."""
    try:
        from PIL import Image
        with Image.open(path) as image:
            if image.mode not in {"1", "L", "LA", "P", "PA", "RGB", "RGBA", "CMYK"}:
                raise ValueError("needs Blender's reader")
            image.draft("RGB", (_SAMPLE_SIDE, _SAMPLE_SIDE))  # JPEG only
            # Nearest keeps real colors: averaging would invent edge mixes.
            scale = min(1.0, _SAMPLE_SIDE / float(max(image.size)))
            size = tuple(max(1, round(side * scale)) for side in image.size)
            if image.mode in {"P", "PA", "1"}:
                image = image.convert("RGBA")
            image = image.resize(size, Image.Resampling.NEAREST).convert("RGBA")
            return np.asarray(image, dtype=np.float32) / 255.0
    except (ImportError, OSError, SyntaxError, TypeError, ValueError):
        pass
    try:
        from .frame_stack import _bpy_read, _file_key
        key = _file_key(path)
        return _reduced(_bpy_read(path, key)[0]) if key else None
    except (ImportError, MemoryError, OSError, *FBP_DATA_ERRORS):
        return None


def fbp_color_key_pixels(rig, scene=None):
    """Reduced scene-linear RGBA of the drawing shown now, or ``None``."""
    from .builder import _fbp_plane_source_image
    try:
        image = _fbp_plane_source_image(rig)
        if image is None:
            return None
        source = str(image.source)
        path = ""
        if source == 'SEQUENCE':
            from .native_backend import fbp_native_source_path_at_frame
            scene = scene or bpy.context.scene
            path, visible = fbp_native_source_path_at_frame(rig, int(scene.frame_current))
            if not visible:
                path = ""
        if not path and source != 'MOVIE' and image.packed_file is None:
            path = bpy.path.abspath(str(image.filepath or ""), library=image.library)
        pixels = None
        if path and os.path.isfile(path):
            pixels = _file_rgba(path)
        elif source in {'FILE', 'GENERATED'}:
            width, height = (int(value) for value in image.size)
            if width > 0 and height > 0:
                pixels = np.empty(width * height * 4, dtype=np.float32)
                image.pixels.foreach_get(pixels)
                pixels = _reduced(pixels.reshape(height, width, 4))
        if pixels is None or not pixels.size:
            return None
        pixels = np.nan_to_num(np.array(pixels, dtype=np.float32))
        space = str(image.colorspace_settings.name or "")
        if not (image.is_float or space.startswith("Linear") or space in {"Non-Color", "Raw"}):
            pixels[..., :3] = _srgb_to_linear(np.clip(pixels[..., :3], 0.0, 1.0))
        return pixels
    except (ImportError, MemoryError, OSError, *FBP_DATA_ERRORS) as exc:
        fbp_warn("Could not read the drawing for Color Key", exc)
        return None


def key_distance(colors, key, variation=0.0):
    """NumPy twin of the distance the Color Key shader measures."""
    scale = (colors @ key + _KEY_EPSILON) / (float(key @ key) + _KEY_EPSILON)
    scale = np.clip(scale, 1.0 - KEY_SHADE_DARKEN * variation, 1.0 + variation)
    return np.linalg.norm(colors / scale[:, None] - key, axis=1)


def _is_screen(color):
    """True for a real hue, whose lighter and darker shades belong together.

    Shades of paper white are the greys of the drawing, so they do not.
    """
    return float(np.linalg.norm(color - color.mean())) > 0.1


def _main_color(colors):
    """``(color, members)`` of the most common color, ``(None, None)`` if empty."""
    if not len(colors):
        return None, None
    # Bins on display-like values, so dark colors are told apart too.
    bins = np.clip(np.sqrt(np.clip(colors, 0.0, 1.0)) * 7.999, 0, 7).astype(np.int32)
    codes = bins[:, 0] * 64 + bins[:, 1] * 8 + bins[:, 2]
    color = np.median(colors[codes == np.bincount(codes).argmax()], axis=0)
    members = None
    for _pass in range(3):  # Moves from one shade to the middle of them all.
        variation = SCREEN_VARIATION if _is_screen(color) else 0.0
        members = key_distance(colors, color, variation) < _CLUSTER_RADIUS
        if not members.any():
            break
        color = np.median(colors[members], axis=0)
    return color, members


def color_key_background(pixels):
    """Values that key out the flat background of ``pixels``, or ``None``."""
    height, width = pixels.shape[:2]
    band = max(1, round(min(height, width) * 0.03))
    border = np.ones((height, width), dtype=bool)
    border[band:height - band, band:width - band] = False
    edge = pixels[border]
    solid = edge[edge[:, 3] > 0.5][:, :3]
    if len(solid) < len(edge) * _BACKGROUND_SHARE:
        return None  # Cut-out drawing: there is no background to remove.
    color, members = _main_color(solid)
    if color is None or members.sum() < len(edge) * _BACKGROUND_SHARE:
        return None
    color = np.clip(color, 0.0, 1.0)
    screen = _is_screen(color)
    variation = SCREEN_VARIATION if screen else 0.0
    spread = float(np.percentile(key_distance(solid[members], color, variation), 98))
    return {
        "fbp_color_mask_color": (*(float(value) for value in color), 1.0),
        "fbp_color_mask_tolerance": min(0.3, max(0.06, spread + 0.03)),
        "fbp_color_mask_light_variation": variation,
        "fbp_color_mask_softness": 0.12 if screen else 0.35,
        "fbp_color_mask_factor": 1.0,
        "fbp_color_mask_invert": True,
        "fbp_color_mask_despill": 1.0 if screen else 0.0,
        "fbp_color_mask_despill_reach": 0.5 if screen else 0.0,
    }


def color_key_selection(pixels):
    """Values that select the drawing's most common color, or ``None``."""
    color, _members = _main_color(pixels[pixels[..., 3] > 0.5][:, :3])
    if color is None:
        return None
    return {
        **_DEFAULTS,
        "fbp_color_mask_color": (*(float(value) for value in np.clip(color, 0.0, 1.0)), 1.0),
    }


def _write(rig, values):
    changed = False
    for name, value in values.items():
        changed = bool(fbp_set_rna_property_silent(rig, name, value)) or changed
    return changed


def _untouched(rig):
    try:
        for name, default in _DEFAULTS.items():
            value = getattr(rig, name)
            if isinstance(default, tuple):
                if any(abs(a - b) > 1.0e-5 for a, b in zip(value, default)):
                    return False
            elif abs(float(value) - float(default)) > 1.0e-5:
                return False
    except FBP_DATA_ERRORS:
        return False
    return True


def fbp_prepare_new_color_key(rig, *, select=False, force=False):
    """Give a new Color Key values that suit the layer's drawing.

    ``select`` picks the main color, for a key that limits another effect.
    Values the user already changed stay, unless ``force`` is set.
    """
    if rig is None or not (force or _untouched(rig)):
        return False
    pixels = fbp_color_key_pixels(rig)
    values = None
    if pixels is not None:
        values = color_key_selection(pixels) if select else color_key_background(pixels)
    return _write(rig, values or _GREEN_SCREEN)


def fbp_color_key_from_background(rig):
    """Key out the drawing's flat background; False when it has none."""
    pixels = fbp_color_key_pixels(rig)
    values = color_key_background(pixels) if pixels is not None else None
    if values is None:
        return False
    _write(rig, values)
    return True
