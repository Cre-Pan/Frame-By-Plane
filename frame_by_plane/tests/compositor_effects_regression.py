"""Frame By Plane image effects as Scene Effects and VSE strip modifiers.

On Blender 5.3+: every group of assets/compositor_effects appends once, is
usable as a strip modifier and a Scene Effect, and the add operator works for
both targets. With FBP_TEST_RENDER=1 each effect also renders a strip without
NaNs; rendering needs a GPU context (on Linux runners: libegl1), which a
background Blender without it aborts on, so it is opt-in. On 5.2 the library
stays hidden.
"""

import importlib
import math
import os
import sys
import tempfile
from pathlib import Path

import bpy


INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def report(label, value):
    print(f"FBPTEST {label}: {value!r}")


addon = importlib.import_module(PACKAGE_NAME)
if not INSTALLED_PACKAGE:
    addon.register()
effects = importlib.import_module(f"{PACKAGE_NAME}.compositor_effects")

if bpy.app.version < (5, 3, 0):
    report("library_available_52", effects.library_available())
    assert not effects.library_available()
    print("compositor effects: skipped below Blender 5.3")
    raise SystemExit(0)

assert effects.library_available(), "compositor effects library missing"
entries = effects.effect_entries()
report("effects", len(entries))
assert len(entries) >= 60, entries

categories = set(effects.CATEGORIES)
index = effects.library_index()
for key, data in index["groups"].items():
    assert data["catalog"] in categories, (key, data["catalog"])

# Every asset carries a thumbnail for the Asset Browser, and not a blank one.
library_path = effects.library_folder() / index["file"]
with bpy.data.libraries.load(str(library_path), link=True, assets_only=True) as (found, wanted):
    wanted.node_groups = list(found.node_groups)
no_preview = []
for group in wanted.node_groups:
    preview = group.preview
    pixels = preview.image_pixels_float[:] if preview else ()
    if not pixels or max(pixels[:-1]) - min(pixels[:-1]) < 0.1:
        no_preview.append(group.name)
report("without_preview", no_preview)
assert len(wanted.node_groups) == len(entries) and not no_preview, no_preview
bpy.data.libraries.remove(wanted.node_groups[0].library)

scene = bpy.context.scene
scene.render.resolution_x, scene.render.resolution_y = 64, 36
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'OPEN_EXR'

# A small test image: gradient, opaque square, transparent border.
source = bpy.data.images.new("FBP Effects Source", 64, 36, alpha=True)
pixels = []
for y in range(36):
    for x in range(64):
        inside = 6 <= x < 58 and 4 <= y < 32
        pixels += [x / 63.0, y / 35.0, 0.4, 1.0 if inside else 0.0]
source.pixels = pixels
folder = Path(tempfile.mkdtemp(prefix="fbp_fx_"))
source.filepath_raw = str(folder / "source.png")
source.file_format = 'PNG'
source.save()

editor = scene.sequence_editor_create()
strip = editor.strips.new_image("Source", str(folder / "source.png"), channel=1, frame_start=1)
editor.active_strip = strip

# Operator, both targets; the group is appended once and reused.
assert bpy.ops.fbp.add_compositor_effect(key="UV_DISTORTION", target='STRIP') == {'FINISHED'}
assert bpy.ops.fbp.add_compositor_effect(key="UV_DISTORTION", target='SCENE') == {'FINISHED'}
assert strip.modifiers[-1].node_group.get(effects.EFFECT_ID_KEY) == "UV_DISTORTION"
assert scene.compositor_effects[-1].node_group is strip.modifiers[-1].node_group
assert len([g for g in bpy.data.node_groups if g.get(effects.EFFECT_ID_KEY) == "UV_DISTORTION"]) == 1
scene.compositor_effects.remove(scene.compositor_effects[-1])

RENDER = os.environ.get("FBP_TEST_RENDER") == "1"
report("render", RENDER)
failures = []
for key, label, _text in entries:
    group = effects.ensure_group(key)
    if not (group.is_strip_modifier and group.allow_usage_in_scene_compositor_effect):
        failures.append(f"{key}: not usable as strip modifier and Scene Effect")
        continue
    for modifier in tuple(strip.modifiers):
        strip.modifiers.remove(modifier)
    effects.add_strip_modifier(strip, key)
    if not RENDER:
        continue
    scene.render.filepath = str(folder / f"{key}.exr")
    bpy.ops.render.render(write_still=True)
    result = bpy.data.images.load(scene.render.filepath, check_existing=False)
    values = result.pixels[:]
    bpy.data.images.remove(result)
    if not values or any(math.isnan(value) or math.isinf(value) for value in values):
        failures.append(f"{key}: NaN or empty render")
report("failures", failures)
assert not failures, failures
print(f"compositor effects: {len(entries)} effects checked as strip modifiers"
      + (" and rendered" if RENDER else ""))
