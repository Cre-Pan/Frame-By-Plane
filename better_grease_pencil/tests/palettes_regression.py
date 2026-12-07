"""Palette files (GIMP .gpl, Lospec .hex): parsing, colors and the Draw mode operators.

    blender -b --factory-startup --python-exit-code 1 \
        --python better_grease_pencil/tests/palettes_regression.py
"""

import importlib
import os
import sys
import tempfile
import traceback

import addon_utils
import bpy

PACKAGE = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
files = importlib.import_module(f"{PACKAGE}._shared.palette_files")

FAILURES = []
TMP = tempfile.mkdtemp(prefix="bgp_palettes_")

GPL = """GIMP Palette
Name: Sweetie 16
Columns: 8
# a comment
 26  28  44\tNight
93 39 93
bad line
255 255 255   White with spaces
"""


def _check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def case_parse():
    name, colors = files.parse_gpl(GPL)
    _check("gpl: name", name == "Sweetie 16", name)
    _check("gpl: colors and labels", colors == [(26, 28, 44, "Night"), (93, 39, 93, ""), (255, 255, 255, "White with spaces")], colors)
    try:
        files.parse_gpl("not a palette")
        _check("gpl: refuses other text", False)
    except ValueError:
        _check("gpl: refuses other text", True)
    hexes = files.parse_hex("1a1c2c\n#5D275D\nzzz\nffffff80\n")
    _check("hex: colors", [c[:3] for c in hexes] == [(26, 28, 44), (93, 39, 93), (255, 255, 255)], hexes)


def case_roundtrip():
    name, colors = files.parse_gpl(GPL)
    palette = files.new_palette(name, colors)
    _check("palette: colors", len(palette.colors) == 3)
    _check("palette: linear colors", abs(palette.colors[1].color[0] - files.srgb_to_linear(93 / 255)) < 1e-5)
    back = [c[:3] for c in files.palette_colors(palette)]
    _check("palette: sRGB values come back", back == [c[:3] for c in colors], back)
    path = os.path.join(TMP, "out.gpl")
    files.write_palette_file(palette, path)
    name2, colors2 = files.read_palette_file(path)
    _check("gpl file round trip", name2 == "Sweetie 16" and [c[:3] for c in colors2] == back, (name2, colors2))
    path_hex = os.path.join(TMP, "out.hex")
    files.write_palette_file(palette, path_hex)
    with open(path_hex) as stream:
        _check("hex file", stream.read() == "1a1c2c\n5d275d\nffffff\n")


def case_operators():
    path = os.path.join(TMP, "in.gpl")
    with open(path, "w") as stream:
        stream.write(GPL)
    bpy.ops.wm.read_homefile(use_empty=True)
    data = bpy.data.grease_pencils.new("GP")
    obj = bpy.data.objects.new("GP", data)
    bpy.context.scene.collection.objects.link(obj)
    data.layers.new("L")
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="PAINT_GREASE_PENCIL")
    _check("operator: available in Draw mode", bpy.ops.palette.bgp_import_file.poll())
    result = bpy.ops.palette.bgp_import_file(filepath=path)
    palette = bpy.context.tool_settings.gpencil_paint.palette
    _check("operator: palette used", result == {"FINISHED"} and palette is not None and len(palette.colors) == 3, (result, palette))
    out = os.path.join(TMP, "exported.hex")
    result = bpy.ops.palette.bgp_export_file(filepath=out)
    _check("operator: export keeps .hex", result == {"FINISHED"} and os.path.exists(out))
    bpy.ops.object.mode_set(mode="OBJECT")
    _check("operator: not in Object mode", not bpy.ops.palette.bgp_import_file.poll())


def case_panels():
    for name in ("VIEW3D_PT_tools_grease_pencil_v3_brush_mix_palette", "VIEW3D_PT_tools_grease_pencil_brush_vertex_palette"):
        funcs = getattr(getattr(bpy.types, name).draw, "_draw_funcs", ())
        _check(f"buttons in {name}", any(getattr(f, "__name__", "") == "draw_palette_buttons" for f in funcs))


def main():
    for case in (case_parse, case_roundtrip, case_operators, case_panels):
        try:
            case()
        except Exception:
            traceback.print_exc()
            _check(case.__name__, False)
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("Better Grease Pencil palettes regression passed", flush=True)


main()
