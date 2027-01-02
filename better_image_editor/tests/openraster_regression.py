"""OpenRaster export and import (no window needed).

    blender -b --factory-startup --python-exit-code 1 \
        --python better_image_editor/tests/openraster_regression.py
"""

import importlib
import os
import sys
import tempfile
import traceback
import xml.etree.ElementTree as ET
import zipfile

import addon_utils
import bpy
import numpy as np

PACKAGE = os.environ.get("BIE_TEST_PACKAGE", "bl_ext.user_default.better_image_editor")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
layers = importlib.import_module(PACKAGE + ".layers")
render = importlib.import_module(PACKAGE + ".layers_render")
ora = importlib.import_module(PACKAGE + ".openraster")

FAILURES = []
TMP = tempfile.mkdtemp(prefix="bie_ora_")
W, H = 40, 30


def _check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def _fill(image, rgba, box=None):
    pixels = render.read_straight(image)
    if box is None:
        pixels[...] = rgba
    else:
        x0, y0, x1, y1 = box
        pixels[y0:y1, x0:x1] = rgba
    render.write_straight(image, pixels)
    image.update()


def _document():
    document = bpy.data.images.new("Doc", W, H, alpha=True)
    _fill(document, (1.0, 1.0, 1.0, 1.0))
    layers.start_document(document)
    paint = layers.add_layer(document, "Paint")
    _fill(paint.image, (0.0, 0.0, 1.0, 1.0), (5, 5, 20, 20))
    paint.opacity = 0.5
    paint.blend_mode = "MULTIPLY"
    clip = layers.add_layer(document, "Clip")
    _fill(clip.image, (1.0, 0.0, 0.0, 1.0))
    clip.clipping = True
    # A group holding a hidden layer with a mask.
    with bpy.context.temp_override():
        group = document.bie_layers.add()
    group.kind = "GROUP"
    group.name = "Group"
    uid = layers.ensure_uid(group)
    document.bie_layers.move(len(document.bie_layers) - 1, 0)
    document.bie_layers_index = 0
    inner = layers.add_layer(document, "Inner")
    _fill(inner.image, (0.0, 1.0, 0.0, 1.0))
    inner.mask = layers._new_layer_image(document, "Inner mask", mask=True)
    _fill(inner.mask, (0.0, 0.0, 0.0, 1.0), (0, 0, W // 2, H))
    # Adding items moves the collection: look the group up again.
    group = document.bie_layers["Group"]
    inner = document.bie_layers["Inner"]
    group.opacity = 0.8
    group.blend_mode = "SCREEN"
    group.visible = False
    _check("setup: inner layer in the group", inner.parent == uid)
    layers.update_document(document)
    return document


def case_png_roundtrip():
    pixels = np.random.default_rng(1).random((7, 5, 4)).astype(np.float32)
    back = ora.decode_png(ora.encode_png(pixels))
    _check("png: same size", back.shape == pixels.shape, back.shape)
    _check("png: same pixels (8 bit)", np.abs(back - pixels).max() <= 1.0 / 255.0 + 1e-4, np.abs(back - pixels).max())


def case_export_import():
    document = _document()
    path = os.path.join(TMP, "doc.ora")
    count = ora.export_ora(document, path)
    _check("export: every layer written", count == 4, count)
    with zipfile.ZipFile(path) as archive:
        first = archive.infolist()[0]
        _check("export: mimetype first and stored", first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED)
        _check("export: mimetype value", archive.read("mimetype") == b"image/openraster")
        names = set(archive.namelist())
        _check("export: merged image and thumbnail", {"mergedimage.png", "Thumbnails/thumbnail.png", "stack.xml"} <= names)
        root = ET.fromstring(archive.read("stack.xml"))
    _check("export: canvas size", (root.get("w"), root.get("h")) == (str(W), str(H)))
    top = root.find("stack")
    kinds = [(child.tag, child.get("name")) for child in top]
    _check("export: tree top first", kinds == [("stack", "Group"), ("layer", "Clip"), ("layer", "Paint"), ("layer", "Background")], kinds)
    group = top[0]
    _check("export: group attributes",
           group.get("visibility") == "hidden" and group.get("composite-op") == "svg:screen" and abs(float(group.get("opacity")) - 0.8) < 1e-3,
           group.attrib)
    _check("export: group child", [c.get("name") for c in group] == ["Inner"])
    _check("export: clipping as src-atop", top[1].get("composite-op") == "svg:src-atop", top[1].attrib)
    _check("export: multiply", top[2].get("composite-op") == "svg:multiply" and abs(float(top[2].get("opacity")) - 0.5) < 1e-3)

    with zipfile.ZipFile(path) as archive:
        inner = ora.decode_png(archive.read(group[0].get("src")))
    _check("export: mask applied to the alpha", inner[5, 2, 3] < 0.01 and inner[5, W - 2, 3] > 0.99, (inner[5, 2, 3], inner[5, W - 2, 3]))

    imported, count = ora.import_ora(path, name="Imported")
    _check("import: layer count", count == 4, count)
    items = [(i.name, i.kind, bool(i.parent)) for i in imported.bie_layers]
    _check("import: structure", items == [("Group", "GROUP", False), ("Inner", "LAYER", True), ("Clip", "LAYER", False),
                                         ("Paint", "LAYER", False), ("Background", "LAYER", False)], items)
    by_name = {i.name: i for i in imported.bie_layers}
    _check("import: blend and opacity", by_name["Paint"].blend_mode == "MULTIPLY" and abs(by_name["Paint"].opacity - 0.5) < 1e-3)
    _check("import: clipping back", by_name["Clip"].clipping and by_name["Clip"].blend_mode == "NORMAL")
    _check("import: group settings", not by_name["Group"].visible and by_name["Group"].blend_mode == "SCREEN")
    original = render.read_straight(document)
    again = render.read_straight(imported)
    _check("import: same composite", np.abs(original - again).max() < 2.5 / 255.0, np.abs(original - again).max())
    paint = render.read_straight(by_name["Paint"].image)
    _check("import: layer pixels where they were", paint[10, 10, 2] > 0.99 and paint[25, 30, 3] < 0.01)


def _write_ora(path, stack_xml, files):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), b"image/openraster")
        archive.writestr("stack.xml", stack_xml)
        for name, data in files.items():
            archive.writestr(name, data)


def case_import_other_apps():
    """Nested groups, offsets and layers bigger than the canvas, as Krita or MyPaint write them."""
    small = np.zeros((4, 6, 4), dtype=np.float32)
    small[...] = (1.0, 0.5, 0.0, 1.0)
    xml = """<?xml version='1.0' encoding='UTF-8'?>
<image version="0.0.3" w="20" h="10"><stack>
  <stack name="Outer"><stack name="Nested"><layer name="Deep" src="data/a.png" x="2" y="1" composite-op="svg:overlay"/></stack>
    <layer name="Side" src="data/a.png" x="17" y="8"/></stack>
  <layer name="Missing" src="data/none.png"/>
  <layer name="Plain" src="data/a.png" x="0" y="0" opacity="0.25" visibility="hidden"/>
</stack></image>"""
    path = os.path.join(TMP, "other.ora")
    _write_ora(path, xml, {"data/a.png": ora.encode_png(small)})
    document, count = ora.import_ora(path)
    names = [(i.name, i.kind, i.parent != "") for i in document.bie_layers]
    _check("other: nested group flattened, missing file skipped",
           names == [("Outer", "GROUP", False), ("Deep", "LAYER", True), ("Side", "LAYER", True), ("Plain", "LAYER", False)], names)
    deep = render.read_straight(document.bie_layers["Deep"].image)
    # x=2, y=1 from the top left: rows are bottom up in Blender.
    _check("other: offset from the top left", deep[10 - 1 - 1, 2, 3] > 0.99 and deep[10 - 1, 2, 3] < 0.01 and deep[8, 1, 3] < 0.01)
    side = render.read_straight(document.bie_layers["Side"].image)
    _check("other: layer cut at the canvas edge", side[0, 19, 3] > 0.99 and side.shape == (10, 20, 4))
    plain = document.bie_layers["Plain"]
    _check("other: opacity and visibility", abs(plain.opacity - 0.25) < 1e-3 and not plain.visible)
    _check("other: overlay", document.bie_layers["Deep"].blend_mode == "OVERLAY")


def case_bad_file():
    path = os.path.join(TMP, "bad.ora")
    with open(path, "wb") as stream:
        stream.write(b"not a zip")
    try:
        ora.import_ora(path)
        _check("bad file raises", False)
    except zipfile.BadZipFile:
        _check("bad file raises", True)


def case_same_names_and_nested_groups():
    """Two layers may share a name in other apps; a hidden nested group hides its layers."""
    small = np.ones((4, 4, 4), dtype=np.float32)
    xml = """<?xml version='1.0' encoding='UTF-8'?>
<image version="0.0.3" w="8" h="8"><stack>
  <stack name="Art"><stack name="Off" visibility="hidden"><layer name="Ink" src="a.png"/></stack>
    <stack name="Faint" opacity="0.5"><layer name="Ink" src="a.png" opacity="0.5"/></stack>
    <layer name="Ink" src="a.png"/></stack>
  <layer name="Art" src="a.png"/>
</stack></image>"""
    path = os.path.join(TMP, "names.ora")
    _write_ora(path, xml, {"a.png": ora.encode_png(small)})
    document, _count = ora.import_ora(path)
    names = [i.name for i in document.bie_layers]
    _check("names: every layer has its own", names == ["Art", "Ink", "Ink 1", "Ink 2", "Art 1"], names)
    state = [(i.visible, round(i.opacity, 3)) for i in document.bie_layers][1:4]
    _check("nested group: hidden and opacity kept", state == [(False, 1.0), (True, 0.25), (True, 1.0)], state)


def case_damaged_files():
    """Cut short or damaged files give a message and leave no images behind."""
    good = os.path.join(TMP, "good.ora")
    ora.export_ora(_document(), good)
    with zipfile.ZipFile(good) as archive:
        contents = {name: archive.read(name) for name in archive.namelist()}
    path = os.path.join(TMP, "damaged.ora")
    layer = contents["data/layer001.png"]
    xml = contents.pop("stack.xml")
    contents["data/layer001.png"] = layer[: len(layer) // 3][:20]
    _write_ora(path, xml, {k: v for k, v in contents.items() if k != "mimetype"})
    data = open(good, "rb").read()
    offset = data.find(b"stack.xml") + len(b"stack.xml")
    broken = os.path.join(TMP, "broken.ora")
    with open(broken, "wb") as stream:  # the packed stack.xml itself is damaged
        stream.write(data[:offset] + b"\xff" * 40 + data[offset + 40:])
    skipped = []
    document, count = ora.import_ora(path, skipped=skipped)
    _check("damaged layer: the others open", count == 3 and len(skipped) == 1, (count, skipped))
    before = set(bpy.data.images.keys())
    try:
        ora.import_ora(broken)
        _check("damaged file: raises", False)
    except Exception as exc:
        _check("damaged file: an error the operator reports", isinstance(exc, ora.READ_ERRORS), repr(exc))
    _check("damaged file: nothing left behind", set(bpy.data.images.keys()) == before)


def case_interrupted_export():
    """An export that stops half way leaves the file already there as it was."""
    path = os.path.join(TMP, "kept.ora")
    document = _document()
    ora.export_ora(document, path)
    before = open(path, "rb").read()
    write = zipfile.ZipFile.writestr

    def full_disk(archive, name, *args, **kwargs):
        if name == "mergedimage.png":
            raise OSError(28, "No space left on device")
        return write(archive, name, *args, **kwargs)

    zipfile.ZipFile.writestr = full_disk
    try:
        ora.export_ora(document, path)
        _check("interrupted export: raises", False)
    except OSError:
        pass
    finally:
        zipfile.ZipFile.writestr = write
    _check("interrupted export: the previous file is intact", open(path, "rb").read() == before)
    left = [name for name in os.listdir(TMP) if name.startswith("kept.ora.")]
    _check("interrupted export: no temporary file left", not left, left)


def case_registration():
    _check("operators", hasattr(bpy.types, "BIE_OT_export_openraster") or hasattr(bpy.ops.bie, "export_openraster"))
    funcs = getattr(bpy.types.IMAGE_MT_image.draw, "_draw_funcs", ())
    _check("Image menu entry", any(getattr(f, "__module__", "").endswith("openraster") for f in funcs))


def main():
    for case in (case_png_roundtrip, case_export_import, case_import_other_apps, case_bad_file, case_same_names_and_nested_groups, case_damaged_files, case_interrupted_export, case_registration):
        try:
            case()
        except Exception:
            traceback.print_exc()
            _check(case.__name__, False)
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("Better Image Editor OpenRaster regression passed", flush=True)


main()
