# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Palette files: GIMP ``.gpl`` and Lospec/Paint.NET ``.hex`` <-> Blender palettes.

GIMP palettes are what GIMP, Krita, Inkscape, Aseprite and MyPaint exchange;
``.hex`` (one RRGGBB per line) is how Lospec shares its pixel-art palettes.
The idea is the Paint Palettes add-on that came with Blender (GPL); the code is
new. File colors are sRGB 0-255; Blender palette colors are scene linear.
"""

from __future__ import annotations

import os
import re

import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

EXTENSIONS = (".gpl", ".hex", ".txt")
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?$")


def srgb_to_linear(value):
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def linear_to_srgb(value):
    value = max(0.0, min(1.0, value))
    return value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1.0 / 2.4) - 0.055


def parse_gpl(text):
    """(name, [(r, g, b, label)]) with r, g, b 0-255 from GIMP palette text."""
    lines = text.splitlines()
    if not lines or not lines[0].strip().startswith("GIMP Palette"):
        raise ValueError("not a GIMP palette (first line must be 'GIMP Palette')")
    name = ""
    colors = []
    for line in lines[1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.lower().startswith("name:"):
            name = stripped.split(":", 1)[1].strip()
            continue
        if stripped.lower().startswith("columns:"):
            continue
        parts = stripped.split(None, 3)
        if len(parts) < 3:
            continue
        try:
            r, g, b = (max(0, min(255, int(float(part)))) for part in parts[:3])
        except ValueError:
            continue
        colors.append((r, g, b, parts[3].strip() if len(parts) > 3 else ""))
    return name, colors


def parse_hex(text):
    """Colors of a ``.hex`` palette: one RRGGBB (or #RRGGBB, RRGGBBAA) per line."""
    colors = []
    for line in text.splitlines():
        match = _HEX.match(line.strip())
        if match:
            value = match.group(1)
            colors.append((int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), ""))
    if not colors:
        raise ValueError("no RRGGBB colors in the file")
    return colors


def read_palette_file(path):
    """(name, colors) of a .gpl or .hex file."""
    with open(path, encoding="utf-8", errors="replace") as stream:
        text = stream.read()
    stem = os.path.splitext(os.path.basename(path))[0]
    if text.lstrip().startswith("GIMP Palette"):
        name, colors = parse_gpl(text)
        return name or stem, colors
    return stem, parse_hex(text)


def format_gpl(name, colors, columns=0):
    lines = ["GIMP Palette", f"Name: {name}"]
    if columns:
        lines.append(f"Columns: {int(columns)}")
    lines.append("#")
    for r, g, b, label in colors:
        lines.append(f"{r:3d} {g:3d} {b:3d}\t{label or f'#{r:02X}{g:02X}{b:02X}'}")
    return "\n".join(lines) + "\n"


def format_hex(colors):
    return "".join(f"{r:02x}{g:02x}{b:02x}\n" for r, g, b, _label in colors)


def palette_colors(palette):
    """File colors (0-255 sRGB) of a Blender palette."""
    colors = []
    for item in palette.colors:
        r, g, b = (int(round(linear_to_srgb(float(c)) * 255.0)) for c in item.color[:3])
        colors.append((r, g, b, ""))
    return colors


def new_palette(name, colors):
    palette = bpy.data.palettes.new(name or "Palette")
    for r, g, b, _label in colors:
        item = palette.colors.new()
        item.color = tuple(srgb_to_linear(c / 255.0) for c in (r, g, b))
    if len(palette.colors):
        palette.colors.active = palette.colors[0]
    return palette


def write_palette_file(palette, path):
    colors = palette_colors(palette)
    text = format_hex(colors) if path.lower().endswith(".hex") else format_gpl(palette.name, colors)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return len(colors)


# -- operators (each add-on registers its own, with its own prefix) ------------------------


def make_operators(prefix, settings_for_context):
    """Import and Export operator classes named ``palette.<prefix>_import_file`` and
    ``palette.<prefix>_export_file``. ``settings_for_context(context)`` returns the
    paint settings holding ``palette`` (or None where the operators do not apply)."""
    class ImportPalette(bpy.types.Operator, ImportHelper):
        """Load a GIMP (.gpl) or Lospec (.hex) palette file as a new palette and use it"""

        bl_idname = f"palette.{prefix}_import_file"
        bl_label = "Import Palette"
        bl_options = {"REGISTER", "UNDO"}

        filter_glob: StringProperty(default="*.gpl;*.hex;*.txt", options={"HIDDEN"})

        @classmethod
        def poll(cls, context):
            return settings_for_context(context) is not None

        def execute(self, context):
            try:
                name, colors = read_palette_file(self.filepath)
            except (OSError, ValueError) as exc:
                self.report({"ERROR"}, f"Could not read the palette: {exc}")
                return {"CANCELLED"}
            palette = new_palette(name, colors)
            settings_for_context(context).palette = palette
            self.report({"INFO"}, f"Palette {palette.name}: {len(colors)} colors")
            return {"FINISHED"}

    class ExportPalette(bpy.types.Operator, ExportHelper):
        """Save the palette as a GIMP palette (.gpl) for GIMP, Krita, Inkscape or Aseprite; a .hex name saves one RRGGBB per line"""

        bl_idname = f"palette.{prefix}_export_file"
        bl_label = "Export Palette"
        bl_options = {"REGISTER"}

        filename_ext = ".gpl"
        filter_glob: StringProperty(default="*.gpl;*.hex", options={"HIDDEN"})
        check_extension = None  # keep .hex when typed

        @classmethod
        def poll(cls, context):
            settings = settings_for_context(context)
            return settings is not None and settings.palette is not None

        def invoke(self, context, event):
            if not self.filepath:
                self.filepath = bpy.path.clean_name(settings_for_context(context).palette.name) + ".gpl"
            return super().invoke(context, event)

        def execute(self, context):
            path = self.filepath
            if not path.lower().endswith((".gpl", ".hex")):
                path += ".gpl"
            try:
                count = write_palette_file(settings_for_context(context).palette, path)
            except OSError as exc:
                self.report({"ERROR"}, f"Could not write {path}: {exc}")
                return {"CANCELLED"}
            self.report({"INFO"}, f"Saved {count} colors to {os.path.basename(path)}")
            return {"FINISHED"}

    ImportPalette.__name__ = f"PALETTE_OT_{prefix}_import_file"
    ExportPalette.__name__ = f"PALETTE_OT_{prefix}_export_file"
    return ImportPalette, ExportPalette


def draw_buttons(layout, import_class, export_class):
    row = layout.row(align=True)
    row.operator(import_class.bl_idname, text="Import", icon="IMPORT")
    row.operator(export_class.bl_idname, text="Export", icon="EXPORT")
