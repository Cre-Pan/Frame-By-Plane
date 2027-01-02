"""OpenRaster (.ora) export and import for Image Editor layers.

OpenRaster is the open layered format of Krita, GIMP, MyPaint and Pinta
(https://www.openraster.org): a zip with ``stack.xml`` (the layer tree, top
first), one PNG per layer, ``mergedimage.png`` and a thumbnail.

Export writes every layer and group with its name, visibility, opacity and blend
mode. OpenRaster has no layer masks: a mask is applied to the layer's alpha. A
Clipping Mask layer in Normal mode is written as ``svg:src-atop`` (how Krita and
MyPaint clip), text layers as their pixels.

Import makes a new image with those layers. Groups inside groups are flattened
into the outer group (Better Image Editor groups hold layers only); layers
smaller than the canvas or out of it are placed by their x and y.
"""

from __future__ import annotations

import os
import struct
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile
import zlib

import bpy
from bpy.props import StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper, ImportHelper

from . import layers, layers_render as render
from ._shared.errors import DATA_ERRORS
from ._shared.lazy_numpy import np

MIMETYPE = b"image/openraster"

# Blend mode <-> composite-op (OpenRaster 0.0.5 uses the SVG compositing names).
BLEND_TO_OP = {
    "NORMAL": "svg:src-over",
    "MULTIPLY": "svg:multiply",
    "SCREEN": "svg:screen",
    "OVERLAY": "svg:overlay",
    "DARKEN": "svg:darken",
    "LIGHTEN": "svg:lighten",
    "ADD": "svg:plus",
    "SUBTRACT": "krita:subtract",
    "DIFFERENCE": "svg:difference",
}
OP_TO_BLEND = {op: mode for mode, op in BLEND_TO_OP.items()}
OP_TO_BLEND.update({"svg:color-dodge": "SCREEN", "svg:color-burn": "MULTIPLY", "svg:hard-light": "OVERLAY", "svg:soft-light": "OVERLAY"})
CLIP_OP = "svg:src-atop"
# What a missing, damaged or cut short file raises.
READ_ERRORS = (OSError, EOFError, KeyError, ValueError, NotImplementedError, zipfile.BadZipFile, zlib.error, ET.ParseError, *DATA_ERRORS)


# -- PNG ----------------------------------------------------------------------------------


def encode_png(straight):
    """8-bit RGBA PNG bytes from straight display-encoded pixels (h, w, 4), rows bottom up."""
    height, width = straight.shape[:2]
    data = np.clip(np.rint(np.asarray(straight, dtype=np.float32)[::-1] * 255.0), 0, 255).astype(np.uint8)
    rows = np.zeros((height, width * 4 + 1), dtype=np.uint8)
    rows[:, 1:] = data.reshape(height, width * 4)

    def chunk(kind, payload):
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"".join((
        b"\x89PNG\r\n\x1a\n",
        chunk(b"IHDR", header),
        chunk(b"IDAT", zlib.compress(rows.tobytes(), 6)),
        chunk(b"IEND", b""),
    ))


def decode_png(data):
    """Straight display-encoded pixels (h, w, 4), rows bottom up, through Blender's loader."""
    handle, path = tempfile.mkstemp(suffix=".png")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        image = bpy.data.images.load(path, check_existing=False)
        try:
            image.colorspace_settings.name = "sRGB"
        except DATA_ERRORS:
            pass
        try:
            pixels = render.read_straight(image)
        finally:
            bpy.data.images.remove(image)
        if not pixels.size:
            raise ValueError("damaged PNG")
        return pixels
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _downscale(straight, limit=256):
    height, width = straight.shape[:2]
    step = max(1, int(np.ceil(max(width, height) / float(limit))))
    return straight[::step, ::step]


# -- export -----------------------------------------------------------------------------


def _layer_pixels(layer, size):
    """Straight pixels of a layer with its mask applied to the alpha."""
    pixels = render.read_straight(layer.image)
    mask = render.layer_mask(layer, size)
    if mask is not None:
        pixels[..., 3] *= render.mask_values(mask)
    return pixels


def _attributes(item):
    attrs = {
        "name": item.name,
        "visibility": "visible" if item.visible else "hidden",
        "opacity": f"{float(item.opacity):.4f}",
    }
    op = BLEND_TO_OP.get(item.blend_mode, "svg:src-over")
    if getattr(item, "clipping", False) and not layers.is_group(item) and item.blend_mode == "NORMAL":
        op = CLIP_OP
    attrs["composite-op"] = op
    return attrs


def export_ora(document, filepath):
    """Write ``document`` and its layers to ``filepath``. Returns the number of layers written."""
    width, height = (int(v) for v in document.size)
    size = (width, height)
    root = ET.Element("image", {"version": "0.0.5", "w": str(width), "h": str(height)})
    stack = ET.SubElement(root, "stack")
    files = []
    groups = {}
    for item in document.bie_layers:  # top first, like stack.xml
        if layers.is_group(item):
            attrs = _attributes(item)
            attrs["isolation"] = "isolate"
            groups[item.uid] = ET.SubElement(stack, "stack", attrs)
            continue
        if item.image is None:
            continue
        parent = groups.get(item.parent, stack) if item.parent else stack
        path = f"data/layer{len(files):03d}.png"
        attrs = _attributes(item)
        attrs.update({"src": path, "x": "0", "y": "0"})
        ET.SubElement(parent, "layer", attrs)
        files.append((path, encode_png(_layer_pixels(item, size))))
    merged = render.unpremultiply(np.array(layers.composite_pixels(document), dtype=np.float32))
    tree = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    # Written beside the destination and moved over it only once complete: an
    # interrupted export (full disk) leaves the previous file as it was.
    target = os.path.realpath(filepath)
    temporary = f"{target}.{uuid.uuid4().hex}.tmp"
    try:
        with zipfile.ZipFile(temporary, "w") as archive:
            # The mimetype goes first and uncompressed: readers sniff it like a magic number.
            archive.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, compress_type=zipfile.ZIP_STORED)
            archive.writestr("stack.xml", tree, compress_type=zipfile.ZIP_DEFLATED)
            for path, data in files:
                archive.writestr(path, data, compress_type=zipfile.ZIP_STORED)
            archive.writestr("mergedimage.png", encode_png(merged), compress_type=zipfile.ZIP_STORED)
            archive.writestr("Thumbnails/thumbnail.png", encode_png(_downscale(merged)), compress_type=zipfile.ZIP_STORED)
        os.replace(temporary, target)
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    return len(files)


# -- import -----------------------------------------------------------------------------


def _float(value, default):
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _place(pixels, x, y, width, height):
    """A canvas-sized array with ``pixels`` (rows bottom up) at x, y from the top left."""
    canvas = np.zeros((height, width, 4), dtype=np.float32)
    h, w = pixels.shape[:2]
    top = pixels[::-1]  # rows top down
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(width, x + w), min(height, y + h)
    if x1 > x0 and y1 > y0:
        canvas[y0:y1, x0:x1] = top[y0 - y:y1 - y, x0 - x:x1 - x]
    return canvas[::-1]


def read_stack(archive):
    """[(kind, attrs, depth)] of stack.xml, top first; kind 'stack' or 'layer'."""
    root = ET.fromstring(archive.read("stack.xml"))
    width, height = int(root.get("w", 0)), int(root.get("h", 0))
    entries = []

    def walk(node, depth):
        for child in node:
            if child.tag == "stack":
                entries.append(("stack", dict(child.attrib), depth))
                walk(child, depth + 1)
            elif child.tag == "layer":
                entries.append(("layer", dict(child.attrib), depth))

    top = root.find("stack")
    if top is not None:
        walk(top, 0)
    return width, height, entries


def _apply_common(item, attrs):
    item.visible = attrs.get("visibility", "visible") != "hidden"
    item.opacity = _float(attrs.get("opacity"), 1.0)
    op = attrs.get("composite-op", "svg:src-over")
    if op == CLIP_OP and not layers.is_group(item):
        item.clipping = True
        item.blend_mode = "NORMAL"
    else:
        item.blend_mode = OP_TO_BLEND.get(op, "NORMAL")


def import_ora(filepath, name=None, skipped=None):
    """A new image with the layers of ``filepath``. Returns (image, layer count).

    Layers whose picture is missing or damaged are left out; their names go
    into the list ``skipped``.
    """
    with zipfile.ZipFile(filepath) as archive:
        width, height, entries = read_stack(archive)
        if width <= 0 or height <= 0:
            raise ValueError("stack.xml has no canvas size")
        name = name or os.path.splitext(os.path.basename(filepath))[0]
        document = bpy.data.images.new(name, width, height, alpha=True)
        document.alpha_mode = "STRAIGHT"
        document.pixels.foreach_set(np.zeros(width * height * 4, dtype=np.float32))
        layers._STATE["syncing"] = True
        count = 0
        complete = False
        try:
            current_group = None  # uid of the top-level group being filled
            group_depth = None
            nested = []  # (depth, visible, opacity) of the groups inside that group
            for kind, attrs, depth in entries:
                if group_depth is not None and depth <= group_depth:
                    current_group, group_depth = None, None
                while nested and depth <= nested[-1][0]:
                    nested.pop()
                if kind == "stack":
                    if current_group is not None:
                        # Nested group: its layers go into the outer one, as
                        # hidden or transparent as the group was.
                        nested.append((depth, attrs.get("visibility") != "hidden", _float(attrs.get("opacity"), 1.0)))
                        continue
                    label = layers._unique_label(document, attrs.get("name") or "Group")
                    item = document.bie_layers.add()
                    item.kind = "GROUP"
                    item.name = label
                    layers.ensure_uid(item)
                    _apply_common(item, attrs)
                    current_group, group_depth = item.uid, depth
                    continue
                src = attrs.get("src", "")
                try:
                    pixels = decode_png(archive.read(src))
                except READ_ERRORS:
                    if skipped is not None:
                        skipped.append(attrs.get("name") or src)
                    continue
                canvas = _place(pixels, int(float(attrs.get("x", 0) or 0)), int(float(attrs.get("y", 0) or 0)), width, height)
                # Other apps allow two layers with one name, here it finds the layer.
                label = layers._unique_label(document, attrs.get("name") or f"Layer {count + 1}")
                image = layers._new_layer_image(document, label)
                render.write_straight(image, canvas)
                image.update()
                item = document.bie_layers.add()
                item.image = image
                item.uid = uuid.uuid4().hex[:12]
                item.name = label
                item.parent = current_group or ""
                _apply_common(item, attrs)
                for _depth, visible, opacity in nested:
                    item.visible = item.visible and visible
                    item.opacity *= opacity
                count += 1
            document.bie_layers_index = next(
                (i for i, item in enumerate(document.bie_layers) if not layers.is_group(item)), 0
            )
            document.bie_edit_mask = False
            complete = True
        finally:
            if not complete:  # a damaged file: leave nothing half read behind
                for image in [item.image for item in document.bie_layers if item.image is not None]:
                    bpy.data.images.remove(image)
                bpy.data.images.remove(document)
            layers._STATE["syncing"] = False
    if count:
        layers.update_document(document)
        layers.update_all_thumbnails(document)
    return document, count


# -- operators --------------------------------------------------------------------------


class BIE_OT_ExportOpenRaster(Operator, ExportHelper):
    """Save the image and its layers, groups, opacity and blend modes as an OpenRaster file for Krita, GIMP or MyPaint. Masks are applied to the layers"""

    bl_idname = "bie.export_openraster"
    bl_label = "Export OpenRaster (.ora)"
    bl_options = {"REGISTER"}

    filename_ext = ".ora"
    filter_glob: StringProperty(default="*.ora", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        _space, document = layers._context_document(context)
        return document is not None and layers.has_layers(document)

    def invoke(self, context, event):
        _space, document = layers._context_document(context)
        if not self.filepath:
            base = bpy.path.clean_name(document.name) or "image"
            folder = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else ""
            self.filepath = os.path.join(folder, base + self.filename_ext)
        return super().invoke(context, event)

    def execute(self, context):
        _space, document = layers._context_document(context)
        try:
            count = export_ora(document, self.filepath)
        except (OSError, *DATA_ERRORS) as exc:
            self.report({"ERROR"}, f"Could not write {self.filepath}: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Saved {count} layers to {os.path.basename(self.filepath)}")
        return {"FINISHED"}


class BIE_OT_ImportOpenRaster(Operator, ImportHelper):
    """Open an OpenRaster file (Krita, GIMP, MyPaint) as a new image with its layers"""

    bl_idname = "bie.import_openraster"
    bl_label = "Open OpenRaster (.ora)"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".ora"
    filter_glob: StringProperty(default="*.ora", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        space = getattr(context, "space_data", None)
        return space is not None and getattr(space, "type", "") == "IMAGE_EDITOR"

    def execute(self, context):
        skipped = []
        try:
            document, count = import_ora(self.filepath, skipped=skipped)
        except READ_ERRORS as exc:
            self.report({"ERROR"}, f"Could not read {os.path.basename(self.filepath)}: {exc or 'the file is damaged'}")
            return {"CANCELLED"}
        context.space_data.image = document
        if skipped:
            self.report({"WARNING"}, f"Opened {count} layers, {len(skipped)} damaged or missing: {', '.join(skipped[:3])}")
        else:
            self.report({"INFO"}, f"Opened {count} layers")
        return {"FINISHED"}


def draw_image_menu(self, context):
    layout = self.layout
    layout.separator()
    layout.operator(BIE_OT_ImportOpenRaster.bl_idname, icon="FILE_FOLDER")
    layout.operator(BIE_OT_ExportOpenRaster.bl_idname, icon="EXPORT")


_CLASSES = (BIE_OT_ExportOpenRaster, BIE_OT_ImportOpenRaster)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.IMAGE_MT_image.append(draw_image_menu)


def unregister():
    try:
        bpy.types.IMAGE_MT_image.remove(draw_image_menu)
    except (ValueError, RuntimeError):
        pass
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
