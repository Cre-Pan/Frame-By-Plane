# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Custom PNG icons from the add-on's ``icons`` folder.

``icon_kwargs("floating_timeline", "ACTION")`` returns ``{"icon_value": ...}``
when ``icons/floating_timeline.png`` exists, and the native fallback icon
otherwise, so a missing file never breaks a panel.
"""

from __future__ import annotations

import os

from .errors import DATA_IO_ERRORS

_ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icons")
_PREVIEWS = None


def _collection():
    global _PREVIEWS
    if _PREVIEWS is None:
        try:
            import bpy.utils.previews

            _PREVIEWS = bpy.utils.previews.new()
        except DATA_IO_ERRORS + (ImportError,):
            return None
    return _PREVIEWS


def _preview_has_pixels(preview):
    """Return True when Blender actually decoded pixels for *preview*.

    Reading ``icon_size`` makes Blender load the deferred preview now. A preview
    whose image could not be read still gets a positive ``icon_id`` but stays
    0x0, and the button then draws with no icon at all.
    """
    try:
        width, height = tuple(preview.icon_size)[:2]
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return False
    return int(width) > 0 and int(height) > 0


def _rebuild_preview_from_file(pcoll, key, path):
    """Fill *key* with the PNG's pixels without Blender's thumbnail cache.

    ``pcoll.load(..., 'IMAGE')`` goes through the system thumbnail cache. When
    one read of a file fails (for example while an add-on update is replacing
    files) Blender stores a "failed" entry keyed by path and modification
    time. Release zips give every file the same fixed date, so later installs
    match that entry and the icon stays blank for good, even with
    ``force_reload``. Decoding the PNG directly avoids the cache.
    """
    try:
        import imbuf
        image = imbuf.load(path)
    except Exception:
        return False
    try:
        if str(getattr(image, "buffer_type", "BYTE")) != "BYTE":
            image.convert_buffer_type("BYTE")
        if int(getattr(image, "channels", 4) or 4) != 4:
            return False
        width, height = (int(value) for value in tuple(image.size)[:2])
        if width <= 0 or height <= 0:
            return False
        # Previews hold premultiplied alpha and the PNG straight alpha.
        # Premultiply before scaling so transparent edges do not darken.
        with image.with_buffer(write=True) as buffer:
            flat = buffer.cast("B")
            for index in range(0, len(flat), 4):
                alpha = flat[index + 3]
                if alpha < 255:
                    for offset in range(3):
                        flat[index + offset] = (flat[index + offset] * alpha + 127) // 255
        if max(width, height) > 32:
            # Same 32 px size Blender's own preview loader produces.
            scale = 32.0 / max(width, height)
            width = max(1, round(width * scale))
            height = max(1, round(height * scale))
            image.resize((width, height), method="BILINEAR")
        with image.with_buffer() as buffer:
            rgba = bytes(buffer.cast("B"))
        if len(rgba) != width * height * 4:
            return False
        pixels = [
            int.from_bytes(rgba[index:index + 4], "little", signed=True)
            for index in range(0, len(rgba), 4)
        ]
        if key in pcoll:
            del pcoll[key]
        preview = pcoll.new(key)
        # ImBuf rows run bottom to top, the same order previews expect.
        preview.icon_size = (width, height)
        preview.icon_pixels = pixels
        preview.image_size = (width, height)
        preview.image_pixels = pixels
        return True
    except Exception:
        return False
    finally:
        try:
            image.free()
        except Exception:
            pass


def icon_value(name: str) -> int:
    collection = _collection()
    if collection is None:
        return 0
    try:
        if name not in collection:
            path = os.path.join(_ICON_DIR, f"{name}.png")
            if not os.path.isfile(path):
                return 0
            preview = collection.load(name, path, "IMAGE")
            # A PNG Blender's thumbnail cache failed to read once stays blank
            # (Frame By Plane 9.0 bug): decode it directly instead.
            if not _preview_has_pixels(preview):
                _rebuild_preview_from_file(collection, name, path)
        return int(collection[name].icon_id)
    except DATA_IO_ERRORS:
        return 0


def icon_kwargs(name: str, fallback: str = "NONE") -> dict:
    value = icon_value(name)
    return {"icon_value": value} if value else {"icon": fallback}


def release_icons() -> None:
    """Free the previews; call from the add-on's ``unregister``."""
    global _PREVIEWS
    if _PREVIEWS is not None:
        try:
            import bpy.utils.previews

            bpy.utils.previews.remove(_PREVIEWS)
        except DATA_IO_ERRORS + (ImportError,):
            pass
    _PREVIEWS = None
