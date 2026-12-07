"""Palette import and export in the Image Editor (no window needed).

    blender -b --factory-startup --python-exit-code 1 \
        --python better_image_editor/tests/palettes_regression.py
"""

import os
import sys
import tempfile
import traceback

import addon_utils
import bpy

PACKAGE = os.environ.get("BIE_TEST_PACKAGE", "bl_ext.user_default.better_image_editor")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)

FAILURES = []


def _check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def case_import_export():
    folder = tempfile.mkdtemp(prefix="bie_palettes_")
    path = os.path.join(folder, "pico.hex")
    with open(path, "w") as stream:
        stream.write("000000\n1d2b53\n7e2553\n")
    bpy.ops.mesh.primitive_plane_add()
    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    if True:
        result = bpy.ops.palette.bie_import_file(filepath=path)
        palette = bpy.context.tool_settings.image_paint.palette
        _check("import: palette used for image painting", result == {"FINISHED"} and palette is not None and palette.name == "pico")
        _check("import: colors", len(palette.colors) == 3)
        out = os.path.join(folder, "pico_out")
        result = bpy.ops.palette.bie_export_file(filepath=out)
        _check("export: .gpl added", result == {"FINISHED"} and os.path.exists(out + ".gpl"))
        with open(out + ".gpl") as stream:
            text = stream.read()
        _check("export: GIMP header and colors", text.startswith("GIMP Palette\nName: pico") and " 29  43  83" in text, text)


def case_panel():
    funcs = getattr(bpy.types.IMAGE_PT_paint_swatches.draw, "_draw_funcs", ())
    _check("buttons in the Color Palette panel", any(getattr(f, "__name__", "") == "draw_palette_buttons" for f in funcs))


def main():
    for case in (case_import_export, case_panel):
        try:
            case()
        except Exception:
            traceback.print_exc()
            _check(case.__name__, False)
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("Better Image Editor palettes regression passed", flush=True)


main()
