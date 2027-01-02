"""Non-destructive retouch layers for image sequence planes.

Every sequence folder can hold a ``+Livelli`` folder with transparent PNG
layers and grayscale masks, one file per drawing, named exactly like the
drawing it belongs to::

    Personaggio/
      personaggio_0001.png
      +Livelli/
        fbp_layers.json        order (top first), opacity, visibility, clipping
        Originale/mask/        mask of the original drawings
        Correzioni/            one layer
          personaggio_0001.png
          mask/                optional layer mask
        .composito/            generated, can be deleted at any time

Layers follow the drawing, not the timeline: a drawing held for ten frames
shows its retouch on all ten. The original files are never written.

The plane plays ``.composito``: one flattened file per drawing (original,
masks and layers merged), or a hard link to the original when a drawing has
no retouch. Effects that sample the source image again inside their own
nodes (blurs, glass, relief) therefore see the retouch without changes, and
playback still reads one texture per plane.

While retouching, the plane shows a temporary preview material made of the
layers below, the layer (or mask) being painted and the layers above. The
painted file is saved when the drawing changes and when retouching ends.
"""

from __future__ import annotations

import json
import os
import shutil
import time

import bpy
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
    IntProperty, StringProperty,
)

from .native_modifiers import fbp_settle_effect_modifiers
from .registration import (
    append_handler_once, register_classes, remove_handlers_by_name,
    unregister_classes,
)
from .runtime import FBP_DATA_ERRORS, fbp_undo_guard_active, fbp_warn


LAYERS_DIRNAME = "+Livelli"
MANIFEST_NAME = "fbp_layers.json"
MANIFEST_BACKUP_NAME = "fbp_layers.backup.json"
MANIFEST_DAMAGED_NAME = "fbp_layers.damaged.json"
COMPOSITE_DIRNAME = ".composito"
COMPOSITE_INDEX_NAME = "fbp_composite.json"
TRASH_DIRNAME = ".cestino"
ORIGINAL_DIRNAME = "Originale"
MASK_DIRNAME = "mask"
MANIFEST_VERSION = 1
LAYER_FILE_EXT = ".png"
COMPOSITE_REVISION = 2

_MODULE_SUFFIX = "paint_layers"
_SYNCING = set()
_SESSION = {}
# Drawings whose file could not be written: path -> RGBA bytes, or None when the
# file had to be removed. Tried again at every save, kept until Blender closes.
_UNSAVED = {}
_PREVIEW_MATERIAL = "FBP_PaintLayers_Preview"
# Session description kept on the preview material, so Undo/Redo bring it back.
_SESSION_STATE_KEY = "fbp_paint_layers_session"
_SAVED_MATERIALS_KEY = "fbp_paint_layers_saved_materials"


def _warn(message, exc=None):
    fbp_warn(message, exc, event="paint_layers")


# ---------------------------------------------------------------------------
# Paths and manifest
# ---------------------------------------------------------------------------

def layers_dir_for(source_directory):
    return os.path.join(str(source_directory or ""), LAYERS_DIRNAME)


def composite_dir_for(source_directory):
    return os.path.join(layers_dir_for(source_directory), COMPOSITE_DIRNAME)


def layer_file(layers_dir, folder, basename, *, mask=False):
    stem = os.path.splitext(str(basename))[0] + LAYER_FILE_EXT
    if mask:
        return os.path.join(layers_dir, folder, MASK_DIRNAME, stem)
    return os.path.join(layers_dir, folder, stem)


def original_mask_file(layers_dir, basename):
    return layer_file(layers_dir, ORIGINAL_DIRNAME, basename, mask=True)


def _default_manifest():
    return {
        "version": MANIFEST_VERSION,
        "original": {"mask": False, "mask_enabled": True},
        "layers": [],
    }


def _clean_layer(raw):
    try:
        folder = str(raw.get("folder", "") or "").strip()
    except AttributeError:
        return None
    if not folder or os.path.basename(folder) != folder or folder.startswith((".", "_", "+")):
        return None
    if folder == ORIGINAL_DIRNAME:
        return None
    try:
        opacity = max(0.0, min(1.0, float(raw.get("opacity", 1.0))))
    except (TypeError, ValueError):
        opacity = 1.0
    return {
        "name": str(raw.get("name", folder) or folder),
        "folder": folder,
        "visible": bool(raw.get("visible", True)),
        "opacity": opacity,
        "locked": bool(raw.get("locked", False)),
        "clip": bool(raw.get("clip", False)),
        "mask": bool(raw.get("mask", False)),
        "mask_enabled": bool(raw.get("mask_enabled", True)),
    }


def _read_manifest_file(path):
    """The JSON object in ``path``, ``None`` when missing. Raises when damaged."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    if not isinstance(data, dict):
        raise ValueError(f"{os.path.basename(path)} is not a layer list")
    return data


def _recovered_manifest(layers_dir):
    """Layer list of a damaged ``fbp_layers.json``: its backup plus the folders."""
    try:
        backup = _read_manifest_file(os.path.join(layers_dir, MANIFEST_BACKUP_NAME)) or {}
    except (OSError, ValueError):
        backup = {}
    try:
        with os.scandir(layers_dir) as entries:
            folders = sorted(entry.name for entry in entries if entry.is_dir())
    except OSError:
        folders = []
    listed = backup.get("layers") if isinstance(backup.get("layers"), list) else []
    layers = [raw for raw in listed if isinstance(raw, dict) and raw.get("folder") in folders]
    known = {raw["folder"] for raw in layers}
    added = [
        {"folder": name, "mask": os.path.isdir(os.path.join(layers_dir, name, MASK_DIRNAME))}
        for name in folders if name not in known
    ]
    original = backup.get("original")
    if not isinstance(original, dict):
        original = {"mask": os.path.isdir(os.path.join(layers_dir, ORIGINAL_DIRNAME, MASK_DIRNAME))}
    return {"original": original, "layers": added + layers}


def read_manifest(layers_dir):
    """Return the validated manifest (empty defaults when missing).

    Layer order is top first, as the panel shows it. A damaged file never
    reads as an empty list: the layers come from the backup and the folders.
    """
    manifest = _default_manifest()
    try:
        data = _read_manifest_file(os.path.join(str(layers_dir or ""), MANIFEST_NAME))
    except (OSError, ValueError) as exc:
        _warn(f"{MANIFEST_NAME} cannot be read: using the layers found in {layers_dir}", exc)
        data = _recovered_manifest(layers_dir)
    if data is None:
        return manifest
    original = data.get("original") if isinstance(data.get("original"), dict) else {}
    manifest["original"] = {
        "mask": bool(original.get("mask", False)),
        "mask_enabled": bool(original.get("mask_enabled", True)),
    }
    seen = set()
    for raw in data.get("layers", []) if isinstance(data.get("layers"), list) else []:
        layer = _clean_layer(raw) if isinstance(raw, dict) else None
        if layer and layer["folder"] not in seen:
            seen.add(layer["folder"])
            manifest["layers"].append(layer)
    return manifest


def write_manifest(layers_dir, manifest):
    os.makedirs(layers_dir, exist_ok=True)
    path = os.path.join(layers_dir, MANIFEST_NAME)
    temp = os.path.join(layers_dir, f".{MANIFEST_NAME}.tmp_{os.getpid()}")
    data = {
        "version": MANIFEST_VERSION,
        "original": dict(manifest.get("original") or {}),
        "layers": [dict(layer) for layer in manifest.get("layers", [])],
    }
    try:
        if _read_manifest_file(path) is not None:
            shutil.copyfile(path, os.path.join(layers_dir, MANIFEST_BACKUP_NAME))
    except ValueError:
        # Keep the damaged list beside the new one instead of overwriting it.
        os.replace(path, os.path.join(layers_dir, MANIFEST_DAMAGED_NAME))
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(temp, path)


def manifest_has_content(manifest):
    return bool(manifest.get("layers")) or bool((manifest.get("original") or {}).get("mask"))


def retouch_rename_pairs(source_directory, sources, targets):
    """``(old, new)`` paths of the retouch files of drawings being renamed.

    Layers and masks are matched to a drawing by name, so they must be renamed
    with it. Hidden folders (merged frames, trash) are left alone.
    """
    layers_dir = layers_dir_for(source_directory)
    pairs = []
    for root, folders, files in os.walk(layers_dir):
        folders[:] = [name for name in folders if not name.startswith(".")]
        if root == layers_dir:
            continue
        present = set(files)
        for source, target in zip(sources, targets, strict=True):
            old, new = (
                os.path.splitext(os.path.basename(path))[0] + LAYER_FILE_EXT for path in (source, target)
            )
            if old in present and old != new:
                pairs.append((os.path.join(root, old), os.path.join(root, new)))
    return pairs


def rename_blocker(source_directory):
    """Why the drawings of a folder cannot be renamed now, or ``""``."""
    layers_dir = layers_dir_for(source_directory)
    if _SESSION and _same_path(_SESSION.get("layers_dir", ""), layers_dir):
        return "Finish Retouch before renaming the drawings"
    save_unsaved_drawings()
    if any(_inside(path, layers_dir) for path in _UNSAVED):
        return "Some retouched drawings are not saved yet: check the disk, then save the file"
    return ""


def _same_path(first, second):
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def _inside(path, folder):
    return os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(folder)) + os.sep)


def unique_layer_folder(layers_dir, manifest, base="Livello"):
    used = {layer["folder"].casefold() for layer in manifest.get("layers", [])}
    used.add(ORIGINAL_DIRNAME.casefold())
    index = 1
    while True:
        name = f"{base} {index}"
        if name.casefold() not in used and not os.path.exists(os.path.join(layers_dir, name)):
            return name
        index += 1


def move_to_trash(layers_dir, relative):
    """Move a layer or mask folder to ``.cestino`` instead of deleting it."""
    source = os.path.join(layers_dir, relative)
    if not os.path.exists(source):
        return ""
    trash = os.path.join(layers_dir, TRASH_DIRNAME)
    os.makedirs(trash, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = os.path.join(trash, f"{relative.replace(os.sep, '_')}_{stamp}")
    suffix = 1
    while os.path.exists(target):
        suffix += 1
        target = os.path.join(trash, f"{relative.replace(os.sep, '_')}_{stamp}_{suffix}")
    shutil.move(source, target)
    return target


# ---------------------------------------------------------------------------
# Pixels: reading, merging and writing (NumPy + OpenImageIO)
# ---------------------------------------------------------------------------

def _np():
    import numpy
    return numpy


def _oiio():
    import OpenImageIO
    return OpenImageIO


def read_rgba(path, size=None):
    """Read ``path`` as straight-alpha float RGBA, top row first.

    ``size`` = ``(width, height)`` resizes a file of another size. Returns
    ``None`` when the file is missing or unreadable.
    """
    if not path or not os.path.isfile(path):
        return None
    oiio = _oiio()
    np = _np()
    try:
        # By default OpenImageIO multiplies the colors by the alpha.
        config = oiio.ImageSpec()
        config.attribute("oiio:UnassociatedAlpha", 1)
        buf = oiio.ImageBuf(str(path), 0, 0, config)
        spec = buf.spec()
        premultiplied = not spec.get_int_attribute("oiio:UnassociatedAlpha")
        if spec.width <= 0 or spec.height <= 0:
            return None
        if size and (spec.width, spec.height) != tuple(size):
            resized = oiio.ImageBuf()
            roi = oiio.ROI(0, int(size[0]), 0, int(size[1]), 0, 1, 0, spec.nchannels)
            if not oiio.ImageBufAlgo.resize(resized, buf, roi=roi):
                return None
            buf = resized
        pixels = buf.get_pixels(oiio.FLOAT)
    except Exception as exc:  # OIIO raises plain RuntimeError/ValueError subclasses.
        _warn(f"Could not read {path}", exc)
        return None
    if pixels is None:
        return None
    pixels = np.asarray(pixels, dtype=np.float32)
    if pixels.ndim == 2:
        pixels = pixels[:, :, None]
    channels = pixels.shape[2]
    height, width = pixels.shape[:2]
    rgba = np.ones((height, width, 4), dtype=np.float32)
    if channels == 1:
        rgba[:, :, :3] = pixels[:, :, :1]
    elif channels == 2:
        rgba[:, :, :3] = pixels[:, :, :1]
        rgba[:, :, 3] = pixels[:, :, 1]
    else:
        rgba[:, :, :3] = pixels[:, :, :3]
        if channels >= 4:
            rgba[:, :, 3] = pixels[:, :, 3]
    if premultiplied and channels in {2, 4}:
        # Formats that always store multiplied colors, such as OpenEXR.
        alpha = rgba[:, :, 3:4]
        rgba[:, :, :3] /= np.where(alpha > 1e-6, alpha, 1.0)
    return rgba


def image_size(path):
    try:
        spec = _oiio().ImageInput.open(str(path))
        if not spec:
            return (0, 0)
        try:
            result = (int(spec.spec().width), int(spec.spec().height))
        finally:
            spec.close()
        return result
    except Exception:
        return (0, 0)


def mask_values(mask_rgba):
    """Grayscale mask: white shows, black hides; transparent counts as white."""
    alpha = mask_rgba[:, :, 3]
    return 1.0 - alpha * (1.0 - mask_rgba[:, :, 0])


def over(dst, src_rgb, src_alpha):
    """Straight-alpha "over": ``src`` on top of ``dst`` (both float RGBA)."""
    np = _np()
    dst_alpha = dst[:, :, 3]
    out_alpha = src_alpha + dst_alpha * (1.0 - src_alpha)
    weight_dst = dst_alpha * (1.0 - src_alpha)
    out = np.empty_like(dst)
    safe = np.where(out_alpha > 1e-6, out_alpha, 1.0)
    for channel in range(3):
        out[:, :, channel] = (src_rgb[:, :, channel] * src_alpha + dst[:, :, channel] * weight_dst) / safe
    out[:, :, 3] = out_alpha
    out[:, :, :3] = np.where(out_alpha[:, :, None] > 1e-6, out[:, :, :3], 0.0)
    return out


def layer_alpha(layer_rgba, layer, mask_rgba):
    alpha = layer_rgba[:, :, 3] * float(layer.get("opacity", 1.0))
    if mask_rgba is not None and layer.get("mask") and layer.get("mask_enabled", True):
        alpha = alpha * mask_values(mask_rgba)
    return alpha


def compose_stack(base, base_alpha, stack):
    """Merge ``stack`` (bottom first) over ``base``.

    ``stack`` rows are ``(layer, rgba or None, mask or None)``. ``base_alpha``
    is what the first clipping layers clip to. Returns ``(rgba, clip_base)``:
    ``clip_base`` is the alpha the next clipping layer would clip to.
    """
    np = _np()
    result = base
    clip_base = base_alpha
    for layer, rgba, mask in stack:
        clip = bool(layer.get("clip"))
        if not layer.get("visible", True) or rgba is None:
            if not clip:
                # A hidden or empty base hides the layers clipped to it.
                clip_base = np.zeros_like(clip_base)
            continue
        alpha = layer_alpha(rgba, layer, mask)
        if clip:
            alpha = alpha * clip_base
        else:
            clip_base = alpha
        result = over(result, rgba, alpha)
    return result, clip_base


def _load_stack(layers_dir, layers_bottom_first, basename, size):
    rows = []
    for layer in layers_bottom_first:
        rgba = read_rgba(layer_file(layers_dir, layer["folder"], basename), size) if layer.get("visible", True) else None
        mask = None
        if rgba is not None and layer.get("mask") and layer.get("mask_enabled", True):
            mask = read_rgba(layer_file(layers_dir, layer["folder"], basename, mask=True), size)
        rows.append((layer, rgba, mask))
    return rows


def original_with_mask(layers_dir, manifest, original_path, basename):
    original = read_rgba(original_path)
    if original is None:
        return None
    info = manifest.get("original") or {}
    if info.get("mask") and info.get("mask_enabled", True):
        mask = read_rgba(original_mask_file(layers_dir, basename), original.shape[1::-1])
        if mask is not None:
            original = original.copy()
            original[:, :, 3] *= mask_values(mask)
    return original


def compose_drawing(layers_dir, manifest, original_path, basename):
    """Return the flattened RGBA of one drawing, or ``None`` if unreadable."""
    original = original_with_mask(layers_dir, manifest, original_path, basename)
    if original is None:
        return None
    size = (original.shape[1], original.shape[0])
    layers = list(reversed(manifest.get("layers", [])))
    stack = _load_stack(layers_dir, layers, basename, size)
    result, _clip_base = compose_stack(original, original[:, :, 3].copy(), stack)
    return result


def write_rgba(path, rgba, *, like=None):
    """Write float RGBA (top row first) through a temporary file.

    The target is replaced atomically, so a composite that was a hard link to
    the original never writes through to the original file.
    """
    oiio = _oiio()
    np = _np()
    height, width = rgba.shape[:2]
    extension = os.path.splitext(path)[1].lower()
    channels = 4
    data = rgba
    if extension in {".jpg", ".jpeg", ".bmp"}:
        channels = 3
        data = rgba[:, :, :3] * rgba[:, :, 3:4]
    elif extension == ".exr":
        data = rgba.copy()
        data[:, :, :3] *= rgba[:, :, 3:4]
    pixel_format = oiio.UINT8
    if like:
        try:
            source = oiio.ImageInput.open(str(like))
            if source:
                try:
                    pixel_format = source.spec().format
                finally:
                    source.close()
        except Exception:
            pixel_format = oiio.UINT8
    spec = oiio.ImageSpec(int(width), int(height), channels, pixel_format)
    if channels == 4 and extension != ".exr":
        spec.attribute("oiio:UnassociatedAlpha", 1)
    buf = oiio.ImageBuf(spec)
    buf.set_pixels(oiio.ROI(0, int(width), 0, int(height), 0, 1, 0, channels), np.ascontiguousarray(np.clip(data, 0.0, 1.0), dtype=np.float32))
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    temp = os.path.join(folder, f".{os.path.splitext(os.path.basename(path))[0]}.tmp_{os.getpid()}{extension}")
    try:
        if not buf.write(temp):
            raise OSError(f"Could not write {path}: {buf.geterror()}")
        os.replace(temp, path)
    except OSError:
        _remove_file(temp)
        raise


def _remove_file(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _link_or_copy(source, target):
    try:
        if os.path.exists(target) and os.path.samefile(source, target):
            return
    except OSError:
        pass
    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    temp = os.path.join(folder, f".{os.path.basename(target)}.tmp_{os.getpid()}")
    try:
        os.remove(temp)
    except OSError:
        pass
    try:
        os.link(source, temp)
    except OSError:
        shutil.copy2(source, temp)
    os.replace(temp, target)


def _stat_key(path):
    try:
        stat = os.stat(path)
        return [int(stat.st_size), int(stat.st_mtime_ns)]
    except OSError:
        return None


def drawing_inputs(layers_dir, manifest, original_path, basename):
    """Files and settings one flattened drawing depends on, or ``None``.

    ``None`` means the drawing has no retouch at all: the composite is a hard
    link to the original.
    """
    inputs = []
    info = manifest.get("original") or {}
    if info.get("mask") and info.get("mask_enabled", True):
        key = _stat_key(original_mask_file(layers_dir, basename))
        if key:
            inputs.append(["original-mask", key])
    for layer in manifest.get("layers", []):
        if not layer.get("visible", True):
            continue
        key = _stat_key(layer_file(layers_dir, layer["folder"], basename))
        if not key:
            continue
        row = [layer["folder"], key, round(float(layer.get("opacity", 1.0)), 4), bool(layer.get("clip"))]
        if layer.get("mask") and layer.get("mask_enabled", True):
            row.append(_stat_key(layer_file(layers_dir, layer["folder"], basename, mask=True)))
        inputs.append(row)
    if not inputs:
        return None
    if any(row[0] != "original-mask" and row[3] for row in inputs):
        # Clipping depends on the order of every layer, including empty ones.
        inputs.append(["order", [layer["folder"] for layer in manifest.get("layers", [])]])
    inputs.append(["original", _stat_key(original_path)])
    inputs.append(["revision", COMPOSITE_REVISION])
    return inputs


def build_composite(source_directory, source_files, upstream_directory, upstream_files, *, only=None):
    """Write ``.composito`` for one sequence. Returns ``(directory, files)``.

    ``upstream_*`` is the sequence Blender would play without layers (the
    original folder or a proxy). Composite files keep its names, so frame
    numbering and timing stay identical. ``only`` limits the work to some
    source basenames. Raises ``OSError`` when the folder cannot be written.
    """
    layers_dir = layers_dir_for(source_directory)
    manifest = read_manifest(layers_dir)
    composite_dir = composite_dir_for(source_directory)
    os.makedirs(composite_dir, exist_ok=True)
    index_path = os.path.join(composite_dir, COMPOSITE_INDEX_NAME)
    try:
        with open(index_path, "r", encoding="utf-8") as handle:
            index = json.load(handle)
        if not isinstance(index, dict):
            index = {}
    except (OSError, ValueError):
        index = {}
    only = {str(name) for name in only} if only else None
    changed = False
    for position, runtime_name in enumerate(upstream_files):
        upstream_path = os.path.join(upstream_directory, runtime_name)
        target = os.path.join(composite_dir, runtime_name)
        if position >= len(source_files):
            # Transparent runtime frame appended by the native backend.
            _link_or_copy(upstream_path, target)
            continue
        source_path = os.path.join(source_directory, source_files[position])
        basename = os.path.basename(source_files[position])
        if only is not None and basename not in only and os.path.exists(target):
            continue
        inputs = drawing_inputs(layers_dir, manifest, source_path, basename)
        if inputs is None:
            _link_or_copy(upstream_path, target)
            if index.pop(runtime_name, None) is not None:
                changed = True
            continue
        key = json.dumps(inputs, sort_keys=True)
        if index.get(runtime_name) == key and os.path.isfile(target):
            try:
                if not os.path.samefile(target, upstream_path):
                    continue
            except OSError:
                continue
        rgba = compose_drawing(layers_dir, manifest, source_path, basename)
        if rgba is None:
            _link_or_copy(upstream_path, target)
            continue
        write_rgba(target, rgba, like=source_path)
        index[runtime_name] = key
        changed = True
    if changed or not os.path.isfile(index_path):
        temp = index_path + f".tmp_{os.getpid()}"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(index, handle, ensure_ascii=False)
        os.replace(temp, index_path)
    return composite_dir, list(upstream_files)


def sequence_supports_layers(source_directory, source_files):
    """Layers need one folder of plain image files (no movies, no subfolders)."""
    if not source_directory or not source_files:
        return False
    for name in source_files:
        name = str(name or "")
        if not name or os.path.basename(name) != name:
            return False
        if os.path.splitext(name)[1].lower() in {
            ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mpeg", ".mpg", ".mxf", ".ogv",
        }:
            return False
    return os.path.isdir(source_directory)


def runtime_override(source_directory, source_files, runtime_directory, runtime_files):
    """Native backend hook: the composite folder to play, or ``""``.

    Called while a native sequence material is built. Never raises: any
    problem falls back to the original files.
    """
    try:
        source_directory = os.path.abspath(bpy.path.abspath(str(source_directory or "")))
        runtime_directory = os.path.abspath(bpy.path.abspath(str(runtime_directory or "")))
        if not sequence_supports_layers(source_directory, source_files):
            return ""
        if len(runtime_files) < len(source_files):
            return ""
        layers_dir = layers_dir_for(source_directory)
        if not os.path.isfile(os.path.join(layers_dir, MANIFEST_NAME)):
            return ""
        if not manifest_has_content(read_manifest(layers_dir)):
            return ""
        directory, _files = build_composite(
            source_directory, list(source_files), str(runtime_directory), list(runtime_files)
        )
        return directory
    except Exception as exc:
        _warn("Retouch layers skipped, the plane plays the original files", exc)
        return ""


# ---------------------------------------------------------------------------
# Rig helpers
# ---------------------------------------------------------------------------

def _native():
    from . import native_backend
    return native_backend


def rig_material(rig):
    try:
        mat = _native()._native_material_from_rig(rig)
    except FBP_DATA_ERRORS:
        mat = None
    if mat is not None:
        return mat
    # While retouching, the plane shows the preview material: the native one
    # is kept aside under the plane's saved-material list.
    plane = getattr(rig, "fbp_plane_target", None) if rig else None
    raw = plane.get(_SAVED_MATERIALS_KEY) if plane is not None else None
    if not raw:
        return None
    try:
        names = json.loads(raw)
    except ValueError:
        return None
    for name in names:
        candidate = bpy.data.materials.get(name) if name else None
        if candidate is not None and bool(candidate.get("fbp_native_sequence", False)):
            return candidate
    return None


def rig_sequence(rig):
    """``(source_directory, source_files)`` of a rig, or ``("", [])``."""
    mat = rig_material(rig)
    if not mat:
        return "", []
    try:
        if bool(mat.get("fbp_native_video", False)):
            return "", []
        directory, files = _native()._decode_sequence_json(mat.get("fbp_native_source_sequence_json", ""))
    except FBP_DATA_ERRORS:
        return "", []
    if not directory or not files:
        return "", []
    directory = os.path.abspath(bpy.path.abspath(directory))
    if not sequence_supports_layers(directory, files):
        return "", []
    return directory, list(files)


def rig_layers_dir(rig):
    directory, _files = rig_sequence(rig)
    return layers_dir_for(directory) if directory else ""


def rig_upstream_sequence(rig):
    """The sequence the plane plays when layers are off: ``(dir, files)``."""
    mat = rig_material(rig)
    if not mat:
        return "", []
    native = _native()
    upstream = native._decode_sequence_json(mat.get("fbp_paint_layers_upstream_json", ""))
    if upstream[0] and upstream[1]:
        return upstream
    return native._decode_sequence_json(mat.get("fbp_native_runtime_sequence_json", ""))


def rig_plays_composite(rig):
    mat = rig_material(rig)
    if not mat:
        return False
    directory, _files = _native()._decode_sequence_json(mat.get("fbp_native_runtime_sequence_json", ""))
    source_directory, _source = rig_sequence(rig)
    if not directory or not source_directory:
        return False
    return os.path.normcase(os.path.abspath(directory)) == os.path.normcase(composite_dir_for(source_directory))


def current_drawing(rig, frame=None):
    """Basename of the drawing the plane shows at ``frame`` (``""`` = blank)."""
    if frame is None:
        frame = int(getattr(bpy.context.scene, "frame_current", 1))
    mat = rig_material(rig)
    if mat is None:
        return ""
    native = _native()
    try:
        timing = native.fbp_native_playback_timing(mat)
        _directory, files = native._decode_sequence_json(mat.get("fbp_native_source_sequence_json", ""))
        if not timing or not timing.get("files"):
            # A still image has no playback timing: it shows on every frame.
            return os.path.basename(files[0]) if len(files) == 1 else ""
        position = native.fbp_native_playback_position(timing, int(frame))
        if not bool(timing["visible"][position]):
            return ""
        index = int(timing["files"][position]) - native._material_frame_number_base(mat)
    except (IndexError, KeyError, *FBP_DATA_ERRORS):
        return ""
    if not (0 <= index < len(files)):
        return ""
    return os.path.basename(files[index])


def layer_items(rig):
    """Retouch layers top first, without the Originale row."""
    return [item for item in rig.fbp_paint_layers if not item.is_original]


def original_item(rig):
    for item in rig.fbp_paint_layers:
        if item.is_original:
            return item
    return None


def original_index(rig):
    for index, item in enumerate(rig.fbp_paint_layers):
        if item.is_original:
            return index
    return -1


def active_item(rig):
    index = rig.fbp_paint_layers_index
    if 0 <= index < len(rig.fbp_paint_layers):
        return rig.fbp_paint_layers[index]
    return None


def manifest_from_rig(rig):
    manifest = _default_manifest()
    original = original_item(rig)
    manifest["original"] = {
        "mask": bool(original.has_mask) if original else False,
        "mask_enabled": bool(original.mask_enabled) if original else True,
    }
    for item in layer_items(rig):
        manifest["layers"].append({
            "name": item.name or item.folder,
            "folder": item.folder,
            "visible": bool(item.visible),
            "opacity": float(item.opacity),
            "locked": bool(item.locked),
            "clip": bool(item.clip),
            "mask": bool(item.has_mask),
            "mask_enabled": bool(item.mask_enabled),
        })
    return manifest


def sync_rig_from_disk(rig):
    """Copy ``fbp_layers.json`` into the rig's layer list."""
    layers_dir = rig_layers_dir(rig)
    key = rig.as_pointer()
    _SYNCING.add(key)
    try:
        manifest = read_manifest(layers_dir) if layers_dir else _default_manifest()
        active = active_item(rig)
        active_folder = "\0original" if active is not None and active.is_original else (active.folder if active else "")
        rig.fbp_paint_layers.clear()
        for layer in manifest["layers"]:
            item = rig.fbp_paint_layers.add()
            item.folder = layer["folder"]
            item.name = layer["name"]
            item.visible = layer["visible"]
            item.opacity = layer["opacity"]
            item.locked = layer["locked"]
            item.clip = layer["clip"]
            item.has_mask = layer["mask"]
            item.mask_enabled = layer["mask_enabled"]
        # The original drawing is always the bottom row of the list.
        item = rig.fbp_paint_layers.add()
        item.is_original = True
        item.folder = ""
        item.name = ORIGINAL_DIRNAME
        item.locked = True
        item.has_mask = manifest["original"]["mask"]
        item.mask_enabled = manifest["original"]["mask_enabled"]
        folders = [entry.folder if not entry.is_original else "\0original" for entry in rig.fbp_paint_layers]
        rig.fbp_paint_layers_index = folders.index(active_folder) if active_folder in folders else 0
        rig["fbp_paint_layers_synced_dir"] = layers_dir
    finally:
        _SYNCING.discard(key)
    return layers_dir


def save_rig_manifest(rig):
    layers_dir = rig_layers_dir(rig)
    if not layers_dir:
        return ""
    write_manifest(layers_dir, manifest_from_rig(rig))
    return layers_dir


def refresh_plane(rig, *, only=None, force_rebuild=False):
    """Bring the plane in line with the layers on disk.

    Writes the composite of the changed drawings and makes the plane play it,
    or play the original files again when no layer is left.
    """
    source_directory, source_files = rig_sequence(rig)
    if not source_directory:
        return False
    layers_dir = layers_dir_for(source_directory)
    has_content = manifest_has_content(read_manifest(layers_dir))
    plays = rig_plays_composite(rig)
    if has_content and plays and not force_rebuild:
        upstream_directory, upstream_files = rig_upstream_sequence(rig)
        if not upstream_directory or not upstream_files:
            return _rebuild(rig)
        try:
            build_composite(source_directory, source_files, upstream_directory, upstream_files, only=only)
        except OSError as exc:
            _warn("Could not update the retouch composite", exc)
            return False
        _reload_composite_images(source_directory)
        return True
    if has_content or plays or force_rebuild:
        return _rebuild(rig)
    return True


def plane_image(rig):
    """The Image datablock the plane plays now (original, proxy or composite)."""
    mat = rig_material(rig)
    if mat is None:
        return None
    try:
        nodes = _native().fbp_native_sequence_nodes(mat)
        return nodes[0].image if nodes else None
    except (IndexError, *FBP_DATA_ERRORS):
        return None


def _image_editor_spaces():
    for window in getattr(bpy.context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type == 'IMAGE_EDITOR':
                yield area, area.spaces.active


def _rebuild(rig):
    """Rebuild the plane material; Image Editors showing the plane follow it.

    The rebuild replaces the plane's Image (original <-> composite): an Image
    Editor showing the old one would otherwise go empty.
    """
    old = plane_image(rig)
    following = []
    if old is not None:
        following = [space for _area, space in _image_editor_spaces() if space.image == old]
    try:
        result = bool(_native().rebuild_native_sequence_from_rig(rig))
    except Exception as exc:
        _warn("Could not rebuild the plane material for retouch layers", exc)
        return False
    new = plane_image(rig)
    if new is not None:
        for space in following:
            try:
                space.image = new
                space.image_user.frame_duration = max(1, int(new.frame_duration or 1))
                space.image_user.use_auto_refresh = True
            except FBP_DATA_ERRORS:
                pass
    return result


def sync_image_editors_to_planes():
    """Image Editors showing a plane's sequence show the frame the plane shows.

    The plane's timing (holds, order, loops) lives on its node's ImageUser;
    the Image Editor has its own ImageUser that only counts file numbers.
    """
    spaces = [space for _area, space in _image_editor_spaces() if space.image is not None]
    if not spaces:
        return
    users = {}
    for obj in bpy.data.objects:
        if getattr(obj, "fbp_plane_target", None) is None:
            continue
        mat = rig_material(obj)
        if mat is None:
            continue
        try:
            for node in _native().fbp_native_sequence_nodes(mat):
                if node.image is not None:
                    users[node.image.as_pointer()] = node.image_user
        except FBP_DATA_ERRORS:
            continue
    for space in spaces:
        node_user = users.get(space.image.as_pointer())
        if node_user is None:
            continue
        try:
            user = space.image_user
            for name in ("frame_start", "frame_duration", "frame_offset", "use_cyclic"):
                value = getattr(node_user, name)
                if getattr(user, name) != value:
                    setattr(user, name, value)
            if not user.use_auto_refresh:
                user.use_auto_refresh = True
        except FBP_DATA_ERRORS:
            continue


def _reload_composite_images(source_directory):
    composite = os.path.normcase(composite_dir_for(source_directory))
    for image in list(bpy.data.images):
        try:
            path = os.path.normcase(os.path.abspath(bpy.path.abspath(image.filepath)))
        except FBP_DATA_ERRORS:
            continue
        if os.path.dirname(path) == composite:
            try:
                image.reload()
            except FBP_DATA_ERRORS:
                pass


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

def _rig_of_item(item):
    try:
        return item.id_data
    except FBP_DATA_ERRORS:
        return None


_PENDING_REFRESH = {}


def _schedule_refresh(rig):
    """Save the manifest now, update the plane a moment later (slider drags)."""
    if rig is None or rig.as_pointer() in _SYNCING:
        return
    try:
        save_rig_manifest(rig)
    except OSError as exc:
        _warn("Could not save the retouch layers", exc)
        return
    _request_refresh(rig.name)


def _request_refresh(rig_name):
    _PENDING_REFRESH[rig_name] = time.monotonic()
    if not bpy.app.timers.is_registered(_refresh_timer):
        bpy.app.timers.register(_refresh_timer, first_interval=0.35)


def _refresh_timer():
    now = time.monotonic()
    waiting = False
    for name, stamp in list(_PENDING_REFRESH.items()):
        if now - stamp < 0.3:
            waiting = True
            continue
        _PENDING_REFRESH.pop(name, None)
        rig = bpy.data.objects.get(name)
        if rig is None:
            continue
        if session_active(rig):
            _session_reload(keep_target=True)
            _push_drawing_step()
        else:
            refresh_plane(rig)
    return 0.2 if waiting or _PENDING_REFRESH else None


def _item_update(self, _context):
    _schedule_refresh(_rig_of_item(self))


def _target_update(self, _context):
    if self.as_pointer() in _SYNCING:
        return
    if session_active(self):
        _session_reload(keep_target=False)


class FBP_PaintLayerItem(bpy.types.PropertyGroup):
    name: StringProperty(name="Name", default="Livello", update=_item_update)
    folder: StringProperty(name="Folder", options={'HIDDEN'})
    visible: BoolProperty(name="Visible", default=True, update=_item_update,
                          description="Show this retouch layer")
    opacity: FloatProperty(name="Opacity", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                           update=_item_update, description="Opacity of this retouch layer")
    locked: BoolProperty(name="Locked", default=False, update=_item_update,
                         description="Protect this layer from painting")
    clip: BoolProperty(name="Clipping Mask", default=False, update=_item_update,
                       description="Show this layer only inside the layer below it (clipping mask)")
    has_mask: BoolProperty(name="Mask", default=False, options={'HIDDEN'})
    mask_enabled: BoolProperty(name="Use Mask", default=True, update=_item_update,
                               description="Apply this layer's mask")
    is_original: BoolProperty(name="Original", default=False, options={'HIDDEN'})


_TARGET_ITEMS = (
    ('LAYER', "Layer", "Paint the pixels of the active layer"),
    ('MASK', "Layer Mask", "Paint the mask of the active layer: black hides, white shows"),
    ('ORIGINAL_MASK', "Original Mask", "Paint the mask of the original drawing: black hides, white shows"),
)


def _register_properties():
    obj = bpy.types.Object
    obj.fbp_paint_layers = CollectionProperty(type=FBP_PaintLayerItem)
    obj.fbp_paint_layers_index = IntProperty(name="Active Retouch Layer", default=-1, update=_target_update)
    obj.fbp_paint_target = EnumProperty(name="Paint Target", items=_TARGET_ITEMS, default='LAYER', update=_target_update)


def _unregister_properties():
    obj = bpy.types.Object
    for name in (
        "fbp_paint_target",
        "fbp_paint_layers_index", "fbp_paint_layers",
    ):
        try:
            delattr(obj, name)
        except (AttributeError, RuntimeError):
            pass


# ---------------------------------------------------------------------------
# Retouch session (painting)
# ---------------------------------------------------------------------------

def session_active(rig=None):
    if not _SESSION:
        return False
    if rig is None:
        return True
    try:
        return _SESSION.get("rig") == rig.name
    except FBP_DATA_ERRORS:
        return False


def session_rig():
    if not _SESSION:
        return None
    return bpy.data.objects.get(_SESSION.get("rig", ""))


def _new_image(name, width, height, pixels_top_first=None, fill=(0.0, 0.0, 0.0, 0.0)):
    image = bpy.data.images.new(name, int(width), int(height), alpha=True)
    image["fbp_paint_layers_temp"] = True
    _fill_image(image, pixels_top_first, fill)
    return image


def _fill_image(image, pixels_top_first, fill):
    np = _np()
    if pixels_top_first is None:
        width, height = image.size
        data = np.empty((height, width, 4), dtype=np.float32)
        data[:] = fill
    else:
        data = np.ascontiguousarray(np.flipud(pixels_top_first), dtype=np.float32)
    image.pixels.foreach_set(data.ravel())
    image.update()


def _image_pixels_top_first(image):
    np = _np()
    width, height = image.size
    data = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(data)
    return np.flipud(data.reshape(height, width, 4))


def _target_layer(rig):
    """``(layer item or None, target)``; target ``""`` = nothing to paint."""
    item = active_item(rig)
    if item is None:
        return None, ""
    if item.is_original:
        # The original drawing is never painted: only its mask.
        return None, 'ORIGINAL_MASK' if item.has_mask else ""
    target = rig.fbp_paint_target
    if target == 'ORIGINAL_MASK':
        target = 'LAYER'
    if target == 'MASK' and not item.has_mask:
        target = 'LAYER'
    return item, target


def _read_painted(path, size):
    """The layer or mask in ``path``, with the strokes that could not be saved."""
    if path not in _UNSAVED:
        return read_rgba(path, size)
    data = _UNSAVED[path]
    if data is None:
        return None
    if (data.shape[1], data.shape[0]) != tuple(size):
        return read_rgba(path, size)
    return data.astype(_np().float32) / 255.0


def unsaved_count():
    return len(_UNSAVED)


def _forget_unsaved(folder):
    for path in [path for path in _UNSAVED if _inside(path, folder)]:
        del _UNSAVED[path]


def _canvas_is_dirty():
    image = bpy.data.images.get(_SESSION.get("images", {}).get("canvas", ""))
    return image is not None and bool(image.is_dirty)


def save_unsaved_drawings():
    """Try again to write the retouched drawings whose save failed."""
    np = _np()
    for path, data in list(_UNSAVED.items()):
        if path == _SESSION.get("canvas_path") and _canvas_is_dirty():
            continue  # The image being painted is newer.
        try:
            if data is not None:
                write_rgba(path, data.astype(np.float32) / 255.0)
            elif os.path.isfile(path):
                os.remove(path)
        except (OSError, RuntimeError) as exc:
            _warn(f"Could not save {path}", exc)
            continue
        del _UNSAVED[path]
        for obj in bpy.data.objects:
            if getattr(obj, "fbp_plane_target", None) is None:
                continue
            layers_dir = rig_layers_dir(obj)
            if layers_dir and _inside(path, layers_dir):
                _request_refresh(obj.name)


def _session_layers(rig, basename):
    """Images for the preview of ``basename``: below, content, mask, clip, above."""
    np = _np()
    source_directory, _files = rig_sequence(rig)
    layers_dir = layers_dir_for(source_directory)
    manifest = manifest_from_rig(rig)
    original_path = os.path.join(source_directory, basename)
    original_raw = read_rgba(original_path)
    if original_raw is None:
        return None
    size = (original_raw.shape[1], original_raw.shape[0])
    blank = np.zeros_like(original_raw)
    item, target = _target_layer(rig)
    layers_top_first = manifest["layers"]
    if target == 'ORIGINAL_MASK':
        mask_path = original_mask_file(layers_dir, basename)
        mask = _read_painted(mask_path, size)
        content = original_raw
        content_alpha_now = original_raw[:, :, 3] * (mask_values(mask) if mask is not None else 1.0)
        above_stack = _load_stack(layers_dir, list(reversed(layers_top_first)), basename, size)
        above, _clip = compose_stack(blank, content_alpha_now, above_stack)
        return {
            "below": None, "content": content, "mask": mask if mask is not None else None,
            "mask_path": mask_path, "content_path": "", "clip": None, "above": above,
            "opacity": 1.0, "target": target, "size": size,
        }
    if item is None:
        return None
    position = next(i for i, layer in enumerate(layers_top_first) if layer["folder"] == item.folder)
    below_layers = list(reversed(layers_top_first[position + 1:]))
    above_layers = list(reversed(layers_top_first[:position]))
    original = original_with_mask(layers_dir, manifest, original_path, basename)
    below, clip_base = compose_stack(original, original[:, :, 3].copy(), _load_stack(layers_dir, below_layers, basename, size))
    layer = layers_top_first[position]
    content_path = layer_file(layers_dir, layer["folder"], basename)
    content = _read_painted(content_path, size)
    mask_path = layer_file(layers_dir, layer["folder"], basename, mask=True)
    mask = _read_painted(mask_path, size) if layer.get("mask") else None
    visible_layer = dict(layer, visible=True)
    alpha_now = layer_alpha(content, visible_layer, mask) if content is not None else np.zeros(original.shape[:2], np.float32)
    if layer.get("clip"):
        alpha_now = alpha_now * clip_base
        next_clip_base = clip_base if not layer.get("visible", True) else alpha_now
    else:
        next_clip_base = alpha_now if layer.get("visible", True) else np.zeros_like(alpha_now)
    above, _clip = compose_stack(blank, next_clip_base, _load_stack(layers_dir, above_layers, basename, size))
    clip = None
    if layer.get("clip"):
        clip = np.ones_like(original)
        clip[:, :, :3] = clip_base[:, :, None]
    return {
        "below": below, "content": content, "mask": mask if layer.get("mask") else None,
        "mask_path": mask_path, "content_path": content_path, "clip": clip, "above": above,
        "opacity": float(layer.get("opacity", 1.0)) if layer.get("visible", True) else 0.0,
        "target": target, "size": size,
    }


_RETIRED_IMAGES = []


def _remove_session_images():
    """Retire the preview images of the drawing being left.

    Image IDs are never deleted at runtime (Eevee can still hold a pointer to
    them, see ``fbp_release_orphan_image``): their pixels are freed once no
    material uses them, and zero-user Images are not saved with the file.
    """
    _RETIRED_IMAGES.extend(_SESSION.get("images", {}).values())
    _SESSION["images"] = {}


def _release_retired_images():
    from .runtime import fbp_release_orphan_image
    keep = []
    for name in dict.fromkeys(_RETIRED_IMAGES):
        image = bpy.data.images.get(name)
        if image is None:
            continue
        if not fbp_release_orphan_image(image):
            keep.append(name)
    _RETIRED_IMAGES[:] = keep


def _save_image(image, path):
    """Save through a temporary file: a failed write keeps the previous one."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    temp = os.path.join(folder, f".{os.path.splitext(os.path.basename(path))[0]}.tmp_{os.getpid()}{LAYER_FILE_EXT}")
    try:
        image.filepath_raw = temp
        image.file_format = 'PNG'
        image.save()
        os.replace(temp, path)
    except (OSError, RuntimeError):
        _remove_file(temp)
        raise
    finally:
        image.filepath_raw = path


def _save_session_target():
    """Write the painted layer or mask of the current drawing. Returns basename.

    When the file cannot be written the pixels stay in ``_UNSAVED``.
    """
    save_unsaved_drawings()
    basename = _SESSION.get("basename", "")
    canvas_name = _SESSION.get("images", {}).get("canvas", "")
    path = _SESSION.get("canvas_path", "")
    image = bpy.data.images.get(canvas_name) if canvas_name else None
    if not basename or image is None or not path:
        return ""
    if not bool(getattr(image, "is_dirty", False)):
        return ""
    np = _np()
    pixels = _image_pixels_top_first(image)
    if _SESSION.get("canvas_is_mask", False):
        empty = bool(np.all(mask_values(pixels) >= 0.999))
    else:
        empty = bool(np.all(pixels[:, :, 3] <= 0.0))
    try:
        if empty:
            # Nothing left to keep: no file, so the folder lists only the
            # drawings that really have a retouch.
            if os.path.isfile(path):
                os.remove(path)
        else:
            _save_image(image, path)
    except (OSError, RuntimeError) as exc:
        _UNSAVED[path] = None if empty else np.rint(np.clip(pixels, 0.0, 1.0) * 255.0).astype(np.uint8)
        _warn(f"Could not save {path}: the drawing stays in memory and is saved again later", exc)
        return ""
    _UNSAVED.pop(path, None)
    _SESSION.setdefault("touched", set()).add(basename)
    return basename


def _ensure_preview_material(data):
    mat = bpy.data.materials.get(_PREVIEW_MATERIAL)
    if mat is None:
        mat = bpy.data.materials.new(_PREVIEW_MATERIAL)
    mat["fbp_paint_layers_temp"] = True
    mat.use_nodes = True
    try:
        mat.surface_render_method = 'BLENDED'
    except (AttributeError, TypeError):
        pass
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    transparent = nodes.new("ShaderNodeBsdfTransparent")
    transparent.location = (-200, 300)
    images = _SESSION["images"]
    shader = transparent.outputs[0]
    x = 0

    def tex(key, y):
        node = nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images[images[key]]
        node.interpolation = 'Closest'
        node.extension = 'CLIP'
        node.location = (-600, y)
        node.name = f"FBP_Paint_{key}"
        return node

    def layer_over(current, color_socket, alpha_socket, location_x):
        emission = nodes.new("ShaderNodeEmission")
        emission.location = (location_x, -150)
        links.new(color_socket, emission.inputs["Color"])
        mix = nodes.new("ShaderNodeMixShader")
        mix.location = (location_x + 180, 0)
        links.new(alpha_socket, mix.inputs[0])
        links.new(current, mix.inputs[1])
        links.new(emission.outputs[0], mix.inputs[2])
        return mix.outputs[0]

    if "below" in images:
        below = tex("below", 300)
        shader = layer_over(shader, below.outputs["Color"], below.outputs["Alpha"], x)
        x += 360
    content = tex("content", 0)
    alpha = content.outputs["Alpha"]
    if "mask" in images:
        mask = tex("mask", -300)
        separate = nodes.new("ShaderNodeSeparateColor")
        separate.location = (-350, -300)
        links.new(mask.outputs["Color"], separate.inputs[0])
        # value = 1 - maskAlpha * (1 - maskRed)
        inv_red = nodes.new("ShaderNodeMath")
        inv_red.operation = 'SUBTRACT'
        inv_red.inputs[0].default_value = 1.0
        links.new(separate.outputs[0], inv_red.inputs[1])
        hide = nodes.new("ShaderNodeMath")
        hide.operation = 'MULTIPLY'
        links.new(mask.outputs["Alpha"], hide.inputs[0])
        links.new(inv_red.outputs[0], hide.inputs[1])
        value = nodes.new("ShaderNodeMath")
        value.operation = 'SUBTRACT'
        value.inputs[0].default_value = 1.0
        links.new(hide.outputs[0], value.inputs[1])
        multiply = nodes.new("ShaderNodeMath")
        multiply.operation = 'MULTIPLY'
        links.new(alpha, multiply.inputs[0])
        links.new(value.outputs[0], multiply.inputs[1])
        alpha = multiply.outputs[0]
    if "clip" in images:
        clip = tex("clip", -600)
        multiply = nodes.new("ShaderNodeMath")
        multiply.operation = 'MULTIPLY'
        links.new(alpha, multiply.inputs[0])
        links.new(clip.outputs["Color"], multiply.inputs[1])
        alpha = multiply.outputs[0]
    opacity = nodes.new("ShaderNodeMath")
    opacity.operation = 'MULTIPLY'
    opacity.name = "FBP_Paint_Opacity"
    opacity.inputs[1].default_value = float(data.get("opacity", 1.0))
    links.new(alpha, opacity.inputs[0])
    shader = layer_over(shader, content.outputs["Color"], opacity.outputs[0], x)
    x += 360
    above = tex("above", 600)
    shader = layer_over(shader, above.outputs["Color"], above.outputs["Alpha"], x)
    links.new(shader, out.inputs["Surface"])
    canvas_node = nodes.get(f"FBP_Paint_{'mask' if _SESSION.get('canvas_is_mask') else 'content'}")
    if canvas_node is not None:
        nodes.active = canvas_node
    return mat


def _show_plane_materials(materials):
    plane = bpy.data.objects.get(_SESSION.get("plane", ""))
    if plane is None or plane.data is None:
        return
    for slot_index in range(len(plane.data.materials)):
        mat = materials[slot_index] if slot_index < len(materials) else None
        if plane.data.materials[slot_index] != mat:
            plane.data.materials[slot_index] = mat


def _saved_plane_materials():
    plane = bpy.data.objects.get(_SESSION.get("plane", ""))
    try:
        names = json.loads(plane.get(_SAVED_MATERIALS_KEY) or "[]") if plane is not None else []
    except ValueError:
        names = []
    return [bpy.data.materials.get(name) if name else None for name in names]


def _load_session_drawing(rig, basename):
    _remove_session_images()
    _SESSION["basename"] = basename
    _SESSION["canvas_path"] = ""
    data = _session_layers(rig, basename) if basename else None
    if data is None:
        # Blank frame: show the plane as it plays and paint nothing.
        _show_plane_materials(_saved_plane_materials())
        try:
            bpy.context.scene.tool_settings.image_paint.canvas = None
        except FBP_DATA_ERRORS:
            pass
        return False
    width, height = data["size"]
    images = {}
    stem = os.path.splitext(basename)[0]
    if data["below"] is not None:
        images["below"] = _new_image(f"FBP Retouch Below {stem}", width, height, data["below"]).name
    if data["target"] == 'ORIGINAL_MASK':
        images["content"] = _new_image(f"FBP Retouch Original {stem}", width, height, data["content"]).name
    else:
        images["content"] = _new_image(f"FBP Retouch {stem}", width, height, data["content"]).name
    if data["mask"] is not None or data["target"] in {'MASK', 'ORIGINAL_MASK'}:
        images["mask"] = _new_image(
            f"FBP Retouch Mask {stem}", width, height, data["mask"], fill=(1.0, 1.0, 1.0, 1.0),
        ).name
    if data["clip"] is not None:
        images["clip"] = _new_image(f"FBP Retouch Clip {stem}", width, height, data["clip"]).name
    images["above"] = _new_image(f"FBP Retouch Above {stem}", width, height, data["above"]).name
    is_mask = data["target"] in {'MASK', 'ORIGINAL_MASK'}
    images["canvas"] = images["mask"] if is_mask else images["content"]
    _SESSION["images"] = images
    _SESSION["canvas_is_mask"] = is_mask
    _SESSION["canvas_path"] = data["mask_path"] if is_mask else data["content_path"]
    _SESSION["target"] = data["target"]
    mat = _ensure_preview_material(data)
    _release_retired_images()
    plane = bpy.data.objects.get(_SESSION.get("plane", ""))
    if plane is not None and plane.data is not None:
        _show_plane_materials([mat] * len(plane.data.materials))
    mat[_SESSION_STATE_KEY] = json.dumps({
        key: _SESSION.get(key) for key in (
            "rig", "plane", "layers_dir", "previous_mode", "previous_active",
            "basename", "images", "canvas_is_mask", "canvas_path", "target",
        )
    })
    item, _target = _target_layer(rig)
    locked = data["target"] == 'LAYER' and item is not None and item.locked
    canvas = None if locked else bpy.data.images[images["canvas"]]
    if locked:
        # A locked layer is shown but takes no strokes.
        _SESSION["canvas_path"] = ""
    paint = bpy.context.scene.tool_settings.image_paint
    try:
        paint.mode = 'IMAGE'
        paint.canvas = canvas
    except FBP_DATA_ERRORS as exc:
        _warn("Could not set the retouch canvas", exc)
    if canvas is not None:
        _show_canvas_in_image_editors(canvas)
    return True


def _show_canvas_in_image_editors(image):
    for window in getattr(bpy.context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type != 'IMAGE_EDITOR':
                continue
            space = area.spaces.active
            try:
                if space.ui_mode == 'PAINT' or bool(_SESSION):
                    space.image = image
            except FBP_DATA_ERRORS:
                pass
            area.tag_redraw()


def _session_reload(*, keep_target=True):
    rig = session_rig()
    if rig is None:
        _SESSION.clear()
        return
    _save_session_target()
    basename = current_drawing(rig)
    item, target = _target_layer(rig)
    if target == 'LAYER' and item is not None and item.locked:
        _warn("The active retouch layer is locked")
    _load_session_drawing(rig, basename)


def start_session(context, rig):
    """Enter retouching on ``rig``. Returns an error message or ``""``."""
    if _SESSION:
        return "Retouching is already active"
    source_directory, _files = rig_sequence(rig)
    if not source_directory:
        return "Retouch layers need a plane playing an image sequence from one folder"
    plane = getattr(rig, "fbp_plane_target", None)
    if plane is None or plane.data is None:
        return "The plane of this layer is missing"
    layers_dir = layers_dir_for(source_directory)
    sync_rig_from_disk(rig)
    if not layer_items(rig) and _target_layer(rig)[1] != 'ORIGINAL_MASK':
        error = add_layer(rig)
        if error:
            return error
    saved = [mat.name if mat else "" for mat in plane.data.materials]
    plane[_SAVED_MATERIALS_KEY] = json.dumps(saved)
    for mat in plane.data.materials:
        # Keep the plane's own materials in the file while the preview
        # replaces them (a save during retouching would drop them otherwise).
        if mat is not None and not mat.use_fake_user:
            mat.use_fake_user = True
            mat["fbp_paint_layers_fake_user"] = True
    _SESSION.update({
        "rig": rig.name,
        "plane": plane.name,
        "layers_dir": layers_dir,
        "images": {},
        "touched": set(),
        "previous_mode": context.object.mode if context.object else 'OBJECT',
        "previous_active": context.view_layer.objects.active.name if context.view_layer.objects.active else "",
        "shading": [],
    })
    basename = current_drawing(rig)
    if not _load_session_drawing(rig, basename):
        _warn("No drawing is visible on this frame: move to a frame with a drawing to paint")
    fbp_settle_effect_modifiers((rig,))
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                space = area.spaces.active
                _SESSION["shading"].append((area.as_pointer(), space.shading.type))
                if space.shading.type in {'SOLID', 'WIREFRAME'}:
                    space.shading.type = 'MATERIAL'
    try:
        if context.object and context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in context.selected_objects:
            obj.select_set(False)
        plane.hide_select = False
        plane.select_set(True)
        context.view_layer.objects.active = plane
        bpy.ops.object.mode_set(mode='TEXTURE_PAINT')
        paint = context.scene.tool_settings.image_paint
        paint.mode = 'IMAGE'
        canvas = bpy.data.images.get(_SESSION.get("images", {}).get("canvas", ""))
        if canvas is not None:
            paint.canvas = canvas
    except FBP_DATA_ERRORS as exc:
        _warn("Could not enter Texture Paint on the plane", exc)
    return ""


def _restore_viewport_shading(context):
    shading = dict(_SESSION.get("shading", []))
    for window in getattr(context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D' and area.as_pointer() in shading:
                try:
                    area.spaces.active.shading.type = shading[area.as_pointer()]
                except FBP_DATA_ERRORS:
                    pass


def finish_session(context=None, *, refresh=True):
    if not _SESSION:
        return False
    rig = session_rig()
    _save_session_target()
    touched = set(_SESSION.get("touched", set()))
    plane = bpy.data.objects.get(_SESSION.get("plane", ""))
    context = context or bpy.context
    try:
        if plane is not None and context.view_layer.objects.active == plane and plane.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
    except FBP_DATA_ERRORS:
        pass
    _restore_plane_materials(plane)
    _restore_viewport_shading(context)
    _remove_session_images()
    try:
        paint = context.scene.tool_settings.image_paint
        if paint.canvas is not None and paint.canvas.get("fbp_paint_layers_temp"):
            paint.canvas = None
    except FBP_DATA_ERRORS:
        pass
    for window in getattr(context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type != 'IMAGE_EDITOR':
                continue
            try:
                image = area.spaces.active.image
                if image is not None and image.get("fbp_paint_layers_temp"):
                    area.spaces.active.image = None
            except FBP_DATA_ERRORS:
                pass
    preview = bpy.data.materials.get(_PREVIEW_MATERIAL)
    if preview is not None and preview.node_tree is not None:
        # Drop the image references; the zero-user material is not saved.
        preview.node_tree.nodes.clear()
    _release_retired_images()
    previous_active = bpy.data.objects.get(_SESSION.get("previous_active", ""))
    _SESSION.clear()
    try:
        if previous_active is not None:
            for obj in context.selected_objects:
                obj.select_set(False)
            previous_active.select_set(True)
            context.view_layer.objects.active = previous_active
    except FBP_DATA_ERRORS:
        pass
    if refresh and rig is not None:
        refresh_plane(rig, only=touched or None)
    fbp_settle_effect_modifiers((rig,))
    return True


def _restore_plane_materials(plane):
    if plane is None or plane.data is None:
        return
    raw = plane.get(_SAVED_MATERIALS_KEY)
    if not raw:
        return
    try:
        names = json.loads(raw)
    except ValueError:
        names = []
    for index, name in enumerate(names):
        mat = bpy.data.materials.get(name) if name else None
        if index < len(plane.data.materials):
            plane.data.materials[index] = mat
        if mat is not None and mat.get("fbp_paint_layers_fake_user"):
            mat.use_fake_user = False
            del mat["fbp_paint_layers_fake_user"]
    del plane[_SAVED_MATERIALS_KEY]


def _session_frame_changed():
    rig = session_rig()
    if rig is None or fbp_undo_guard_active():
        # After Undo the session is settled by fbp_paint_layers_after_history.
        return
    basename = current_drawing(rig)
    if basename == _SESSION.get("basename"):
        return
    screen = getattr(bpy.context, "screen", None)
    if screen is not None and getattr(screen, "is_animation_playing", False):
        # Reloading every drawing during playback would stall it: switch once
        # playback stops.
        if not bpy.app.timers.is_registered(_after_playback_timer):
            bpy.app.timers.register(_after_playback_timer, first_interval=0.25)
        return
    _session_reload()
    _push_drawing_step()


def _push_drawing_step():
    """Record the change of drawing as an Undo step.

    The preview now uses new images. Blender crashes when an Undo step taken
    before they existed is restored over a change it was never told about.
    """
    if bpy.app.background:
        bpy.ops.ed.undo_push(message="Retouch Drawing")
        return
    if bpy.app.timers.is_registered(_undo_push_timer):
        bpy.app.timers.unregister(_undo_push_timer)
    # Scrubbing past many drawings leaves one step, not one for each.
    bpy.app.timers.register(_undo_push_timer, first_interval=0.2)


def _undo_push_timer():
    if not _SESSION or fbp_undo_guard_active():
        return None
    windows = getattr(bpy.context.window_manager, "windows", ())
    if len(windows):
        try:
            with bpy.context.temp_override(window=windows[0]):
                bpy.ops.ed.undo_push(message="Retouch Drawing")
        except FBP_DATA_ERRORS as exc:
            _warn("Could not record the retouch drawing for Undo", exc)
    return None


def _shown_session_state():
    """The session whose preview is on its plane now, or None."""
    preview = bpy.data.materials.get(_PREVIEW_MATERIAL)
    try:
        state = json.loads(preview.get(_SESSION_STATE_KEY) or "{}") if preview is not None else {}
        plane = bpy.data.objects.get(state.get("plane") or "")
        if plane is not None and any(mat == preview for mat in plane.data.materials):
            return state
    except FBP_DATA_ERRORS:
        pass
    return None


def _pixels_lost(image):
    """Undo brings a generated image back as plain black, without its pixels."""
    return image.source == 'GENERATED' and not image.is_dirty


def _refill_session_images(rig):
    """Read again the preview images whose pixels were freed or not in the Undo step."""
    images = {
        key: bpy.data.images.get(name)
        for key, name in _SESSION.get("images", {}).items() if key != "canvas"
    }
    if all(image is not None and not _pixels_lost(image) for image in images.values()):
        return True
    data = _session_layers(rig, _SESSION.get("basename", ""))
    if (
        data is None or data["target"] != _SESSION.get("target")
        or any(image is None or tuple(image.size) != tuple(data["size"]) for image in images.values())
    ):
        return False
    from .runtime import fbp_mark_image_in_use
    for key, image in images.items():
        if _pixels_lost(image):
            fill = (1.0, 1.0, 1.0, 1.0) if key == "mask" else (0.0, 0.0, 0.0, 0.0)
            _fill_image(image, data[key], fill)
            fbp_mark_image_in_use(image)
    return True


def fbp_paint_layers_after_history():
    """Make the retouch session match the scene restored by Undo or Redo."""
    state = _shown_session_state()
    if state is None:
        if _SESSION:
            # Undone past its start: the plane already shows its own materials.
            if _SESSION.get("touched"):
                _request_refresh(_SESSION.get("rig", ""))
            _restore_viewport_shading(bpy.context)
            _remove_session_images()
            _SESSION.clear()
        return
    _SESSION.update(state)
    _SESSION.setdefault("touched", set())
    _SESSION.setdefault("shading", [])
    rig = session_rig()
    if rig is None:
        _SESSION.clear()
        return
    if not _refill_session_images(rig):
        _load_session_drawing(rig, current_drawing(rig))
        _push_drawing_step()
        return
    canvas = bpy.data.images.get(_SESSION["images"].get("canvas", ""))
    paint = bpy.context.scene.tool_settings.image_paint
    if canvas is not None and _SESSION.get("canvas_path") and paint.canvas != canvas:
        paint.canvas = canvas
    _session_frame_changed()


def _after_playback_timer():
    if not _SESSION:
        return None
    screen = getattr(bpy.context, "screen", None)
    if screen is not None and getattr(screen, "is_animation_playing", False):
        return 0.25
    _session_frame_changed()
    return None


@persistent
def fbp_paint_layers_frame_change(_scene, _depsgraph=None):
    if _SESSION:
        try:
            _session_frame_changed()
        except Exception as exc:
            _warn("Retouch frame change failed", exc)
    elif not bpy.app.background:
        try:
            sync_image_editors_to_planes()
        except Exception as exc:
            _warn("Image Editor frame sync failed", exc)


@persistent
def fbp_paint_layers_save_pre(*_args):
    if _SESSION or _UNSAVED:
        try:
            if _SESSION:
                _save_session_target()
            else:
                save_unsaved_drawings()
        except Exception as exc:
            _warn("Could not save the retouch layer before saving the file", exc)


@persistent
def fbp_paint_layers_load_pre(*_args):
    if _SESSION:
        try:
            _save_session_target()
        except Exception as exc:
            _warn("Could not save the retouch layer", exc)
        _SESSION.clear()


_SYNC_REQUESTS = set()


def request_sync(rig_name):
    """Read ``fbp_layers.json`` for a rig soon (panels cannot write in draw)."""
    _SYNC_REQUESTS.add(str(rig_name))
    if not bpy.app.timers.is_registered(_sync_timer):
        bpy.app.timers.register(_sync_timer, first_interval=0.05)


def _sync_timer():
    names = list(_SYNC_REQUESTS)
    _SYNC_REQUESTS.clear()
    for name in names:
        rig = bpy.data.objects.get(name)
        if rig is None:
            continue
        try:
            sync_rig_from_disk(rig)
        except Exception as exc:
            _warn("Could not read the retouch layers", exc)
    for window in getattr(bpy.context.window_manager, "windows", []):
        for area in window.screen.areas:
            area.tag_redraw()
    return None


@persistent
def fbp_paint_layers_load_post(*_args):
    """Undo a retouch session that ended without Finish (crash, autosave)."""
    for obj in list(bpy.data.objects):
        try:
            if obj.get(_SAVED_MATERIALS_KEY):
                _restore_plane_materials(obj)
        except FBP_DATA_ERRORS:
            continue
    from .runtime import fbp_release_orphan_image
    for image in list(bpy.data.images):
        try:
            if image.get("fbp_paint_layers_temp") and image.users == 0:
                fbp_release_orphan_image(image)
        except FBP_DATA_ERRORS:
            continue
    # Layer files edited outside Blender, or originals replaced on disk:
    # bring the merged frames up to date (unchanged drawings are skipped).
    for obj in list(bpy.data.objects):
        try:
            if getattr(obj, "fbp_plane_target", None) is not None and rig_plays_composite(obj):
                _PENDING_REFRESH[obj.name] = 0.0
        except FBP_DATA_ERRORS:
            continue
    if _PENDING_REFRESH and not bpy.app.timers.is_registered(_refresh_timer):
        bpy.app.timers.register(_refresh_timer, first_interval=0.5)


# ---------------------------------------------------------------------------
# Layer editing
# ---------------------------------------------------------------------------

def add_layer(rig, name=""):
    source_directory, _files = rig_sequence(rig)
    if not source_directory:
        return "Retouch layers need a plane playing an image sequence from one folder"
    layers_dir = layers_dir_for(source_directory)
    try:
        os.makedirs(layers_dir, exist_ok=True)
    except OSError as exc:
        return f"Cannot create {layers_dir}: {exc}"
    sync_rig_from_disk(rig)
    manifest = manifest_from_rig(rig)
    folder = unique_layer_folder(layers_dir, manifest)
    try:
        os.makedirs(os.path.join(layers_dir, folder), exist_ok=True)
    except OSError as exc:
        return f"Cannot create the layer folder: {exc}"
    key = rig.as_pointer()
    _SYNCING.add(key)
    try:
        # Above the active layer; never below the Originale row.
        bottom = original_index(rig)
        index = max(0, rig.fbp_paint_layers_index)
        if bottom >= 0:
            index = min(index, bottom)
        item = rig.fbp_paint_layers.add()
        item.folder = folder
        item.name = name or folder
        rig.fbp_paint_layers.move(len(rig.fbp_paint_layers) - 1, index)
        rig.fbp_paint_layers_index = index
        rig.fbp_paint_target = 'LAYER'
    finally:
        _SYNCING.discard(key)
    try:
        save_rig_manifest(rig)
    except OSError as exc:
        return f"Cannot save {MANIFEST_NAME}: {exc}"
    return ""


def remove_layer(rig, index):
    if not (0 <= index < len(rig.fbp_paint_layers)) or rig.fbp_paint_layers[index].is_original:
        return "No retouch layer selected"
    layers_dir = rig_layers_dir(rig)
    folder = rig.fbp_paint_layers[index].folder
    try:
        move_to_trash(layers_dir, folder)
    except OSError as exc:
        return f"Cannot move the layer to {TRASH_DIRNAME}: {exc}"
    _forget_unsaved(os.path.join(layers_dir, folder))
    key = rig.as_pointer()
    _SYNCING.add(key)
    try:
        rig.fbp_paint_layers.remove(index)
        rig.fbp_paint_layers_index = min(index, len(rig.fbp_paint_layers) - 1)
    finally:
        _SYNCING.discard(key)
    save_rig_manifest(rig)
    return ""


def set_mask(rig, index, enable):
    layers_dir = rig_layers_dir(rig)
    if not layers_dir:
        return "Retouch layers need a plane playing an image sequence from one folder"
    key = rig.as_pointer()
    if 0 <= index < len(rig.fbp_paint_layers) and rig.fbp_paint_layers[index].is_original:
        index = -1
    if index < 0:
        if original_item(rig) is None:
            sync_rig_from_disk(rig)
        relative = os.path.join(ORIGINAL_DIRNAME, MASK_DIRNAME)
    elif index < len(rig.fbp_paint_layers):
        relative = os.path.join(rig.fbp_paint_layers[index].folder, MASK_DIRNAME)
    else:
        return "No retouch layer selected"
    try:
        if enable:
            os.makedirs(os.path.join(layers_dir, relative), exist_ok=True)
        else:
            move_to_trash(layers_dir, relative)
            _forget_unsaved(os.path.join(layers_dir, relative))
    except OSError as exc:
        return str(exc)
    _SYNCING.add(key)
    try:
        if index < 0:
            item = original_item(rig)
            item.has_mask = bool(enable)
            item.mask_enabled = True
            rig.fbp_paint_layers_index = original_index(rig)
            rig.fbp_paint_target = 'ORIGINAL_MASK' if enable else 'LAYER'
        else:
            item = rig.fbp_paint_layers[index]
            item.has_mask = bool(enable)
            item.mask_enabled = True
            rig.fbp_paint_target = 'MASK' if enable else 'LAYER'
    finally:
        _SYNCING.discard(key)
    save_rig_manifest(rig)
    return ""


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def rig_for_image(image):
    """The rig whose plane plays ``image`` (original, proxy or composite)."""
    if image is None:
        return None
    try:
        folder = os.path.normcase(os.path.dirname(os.path.abspath(bpy.path.abspath(image.filepath))))
    except FBP_DATA_ERRORS:
        return None
    if not folder:
        return None
    native = _native()
    for obj in bpy.data.objects:
        if getattr(obj, "fbp_plane_target", None) is None:
            continue
        mat = rig_material(obj)
        if mat is None:
            continue
        for key in ("fbp_native_source_sequence_json", "fbp_native_runtime_sequence_json"):
            try:
                directory, _files = native._decode_sequence_json(mat.get(key, ""))
            except FBP_DATA_ERRORS:
                continue
            if directory and os.path.normcase(os.path.abspath(bpy.path.abspath(directory))) == folder:
                return obj
    return None


def _context_rig(context):
    try:
        from .layers import fbp_resolve_rig_from_any_object
    except ImportError:
        return None
    rig = session_rig()
    if rig is not None:
        return rig
    obj = getattr(context, "object", None)
    rig = fbp_resolve_rig_from_any_object(obj, context) if obj is not None else None
    if rig is not None:
        return rig
    # Image Editor: the layer whose sequence is the image on screen.
    space = getattr(context, "space_data", None)
    if getattr(space, "type", "") == 'IMAGE_EDITOR':
        return rig_for_image(getattr(space, "image", None))
    return None


class _RigOperator:
    @classmethod
    def poll(cls, context):
        rig = _context_rig(context)
        return rig is not None and bool(rig_sequence(rig)[0])


def _after_layer_edit(rig, *, reload_session=True, refresh=True):
    if session_active(rig):
        if reload_session:
            _session_reload()
    elif refresh:
        refresh_plane(rig)


class FBP_OT_PaintLayerAdd(_RigOperator, bpy.types.Operator):
    bl_idname = "fbp.paint_layer_add"
    bl_label = "Add Retouch Layer"
    bl_description = "Add a transparent retouch layer above the active one"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        rig = _context_rig(context)
        _save_session_target() if session_active(rig) else None
        error = add_layer(rig)
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        _after_layer_edit(rig, refresh=False)
        return {'FINISHED'}


class FBP_OT_PaintLayerRemove(_RigOperator, bpy.types.Operator):
    bl_idname = "fbp.paint_layer_remove"
    bl_label = "Remove Retouch Layer"
    bl_description = f"Remove the active retouch layer. Its files move to {LAYERS_DIRNAME}/{TRASH_DIRNAME}"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        rig = _context_rig(context)
        if session_active(rig):
            _save_session_target()
        error = remove_layer(rig, rig.fbp_paint_layers_index)
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        if session_active(rig) and not layer_items(rig) and _target_layer(rig)[1] != 'ORIGINAL_MASK':
            finish_session(context)
            return {'FINISHED'}
        _after_layer_edit(rig)
        return {'FINISHED'}


class FBP_OT_PaintLayerMove(_RigOperator, bpy.types.Operator):
    bl_idname = "fbp.paint_layer_move"
    bl_label = "Move Retouch Layer"
    bl_description = "Move the active retouch layer up or down"
    bl_options = {'REGISTER', 'UNDO'}

    direction: EnumProperty(items=(('UP', "Up", ""), ('DOWN', "Down", "")))

    def execute(self, context):
        rig = _context_rig(context)
        index = rig.fbp_paint_layers_index
        target = index - 1 if self.direction == 'UP' else index + 1
        if not (0 <= index < len(rig.fbp_paint_layers)) or not (0 <= target < len(rig.fbp_paint_layers)):
            return {'CANCELLED'}
        if rig.fbp_paint_layers[index].is_original or rig.fbp_paint_layers[target].is_original:
            # The original drawing stays at the bottom.
            return {'CANCELLED'}
        if session_active(rig):
            _save_session_target()
        key = rig.as_pointer()
        _SYNCING.add(key)
        try:
            rig.fbp_paint_layers.move(index, target)
            rig.fbp_paint_layers_index = target
        finally:
            _SYNCING.discard(key)
        save_rig_manifest(rig)
        _after_layer_edit(rig)
        return {'FINISHED'}


class FBP_OT_PaintLayerMask(_RigOperator, bpy.types.Operator):
    bl_idname = "fbp.paint_layer_mask"
    bl_label = "Layer Mask"
    bl_description = "Add or remove a mask: paint black to hide pixels without erasing them"
    bl_options = {'REGISTER', 'UNDO'}

    original: BoolProperty(default=False, options={'SKIP_SAVE'})
    enable: BoolProperty(default=True, options={'SKIP_SAVE'})

    def execute(self, context):
        rig = _context_rig(context)
        if session_active(rig):
            _save_session_target()
        error = set_mask(rig, -1 if self.original else rig.fbp_paint_layers_index, self.enable)
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        _after_layer_edit(rig, refresh=not self.enable)
        return {'FINISHED'}


class FBP_OT_PaintLayerTarget(_RigOperator, bpy.types.Operator):
    bl_idname = "fbp.paint_layer_target"
    bl_label = "Paint On"
    bl_description = "Choose what to paint: the layer pixels or its mask"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(default=-1, options={'SKIP_SAVE'})
    target: EnumProperty(items=_TARGET_ITEMS, default='LAYER', options={'SKIP_SAVE'})

    def execute(self, context):
        rig = _context_rig(context)
        if session_active(rig):
            _save_session_target()
        key = rig.as_pointer()
        _SYNCING.add(key)
        try:
            if self.target == 'ORIGINAL_MASK':
                rig.fbp_paint_layers_index = original_index(rig)
            elif self.index >= 0:
                rig.fbp_paint_layers_index = self.index
            rig.fbp_paint_target = self.target
        finally:
            _SYNCING.discard(key)
        if session_active(rig):
            _session_reload()
        return {'FINISHED'}


class FBP_OT_PaintLayersEdit(_RigOperator, bpy.types.Operator):
    bl_idname = "fbp.paint_layers_edit"
    bl_label = "Retouch"
    bl_description = (
        "Paint retouch layers and masks on the plane. The original files are never changed; "
        "each drawing keeps its own retouch"
    )
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        rig = _context_rig(context)
        if session_active(rig):
            finish_session(context)
            if _UNSAVED:
                self.report({'WARNING'}, (
                    f"{len(_UNSAVED)} retouched drawing(s) could not be written. They stay in memory: "
                    "check the disk, then save the file before closing Blender"
                ))
            return {'FINISHED'}
        if rig.fbp_paint_target == 'LAYER':
            item, _target = _target_layer(rig)
            if item is not None and item.locked:
                self.report({'WARNING'}, "The active layer is locked")
        error = start_session(context, rig)
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        return {'FINISHED'}


class FBP_OT_PaintLayersRefresh(_RigOperator, bpy.types.Operator):
    bl_idname = "fbp.paint_layers_refresh"
    bl_label = "Reload Retouch Layers"
    bl_description = f"Read {LAYERS_DIRNAME} from disk again and rebuild the merged frames"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        rig = _context_rig(context)
        sync_rig_from_disk(rig)
        if session_active(rig):
            _session_reload()
        else:
            refresh_plane(rig, force_rebuild=True)
        return {'FINISHED'}


classes = (
    FBP_PaintLayerItem,
    FBP_OT_PaintLayerAdd,
    FBP_OT_PaintLayerRemove,
    FBP_OT_PaintLayerMove,
    FBP_OT_PaintLayerMask,
    FBP_OT_PaintLayerTarget,
    FBP_OT_PaintLayersEdit,
    FBP_OT_PaintLayersRefresh,
)


def register():
    register_classes(classes)
    _register_properties()
    for handler_list, callback in (
        (bpy.app.handlers.frame_change_post, fbp_paint_layers_frame_change),
        (bpy.app.handlers.save_pre, fbp_paint_layers_save_pre),
        (bpy.app.handlers.load_pre, fbp_paint_layers_load_pre),
        (bpy.app.handlers.load_post, fbp_paint_layers_load_post),
    ):
        append_handler_once(handler_list, callback, module_suffix=_MODULE_SUFFIX)


def unregister():
    if _SESSION:
        try:
            finish_session(refresh=False)
        except Exception as exc:
            _warn("Could not close retouching", exc)
    for handler_list, name in (
        (bpy.app.handlers.frame_change_post, "fbp_paint_layers_frame_change"),
        (bpy.app.handlers.save_pre, "fbp_paint_layers_save_pre"),
        (bpy.app.handlers.load_pre, "fbp_paint_layers_load_pre"),
        (bpy.app.handlers.load_post, "fbp_paint_layers_load_post"),
    ):
        try:
            remove_handlers_by_name(handler_list, name, module_suffix=_MODULE_SUFFIX)
        except (TypeError, *FBP_DATA_ERRORS):
            pass
    for timer in (_refresh_timer, _undo_push_timer, _after_playback_timer, _sync_timer):
        try:
            if bpy.app.timers.is_registered(timer):
                bpy.app.timers.unregister(timer)
        except (ValueError, RuntimeError):
            pass
    _PENDING_REFRESH.clear()
    _unregister_properties()
    unregister_classes(classes)
