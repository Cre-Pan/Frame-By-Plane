"""Import with "Merge Held Frames": rows, durations and playback in Blender.

Run inside Blender 5.3 (or the bpy module):

    blender --background --factory-startup --python frame_by_plane/tests/held_frames_regression.py
"""

import importlib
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

addon = importlib.import_module(PACKAGE_NAME)
WORKDIR = Path(tempfile.mkdtemp(prefix="fbp_held_frames_"))
COLORS = {"R": (1.0, 0.0, 0.0, 1.0), "B": (0.0, 0.0, 1.0, 1.0)}
PATTERN = "RRRBRR"  # one drawing held 3, one held 1, the first drawing back for 2


def _write_sequence(prefix):
    names = []
    for index, key in enumerate(PATTERN, start=1):
        name = f"{prefix}_{index:04d}.png"
        image = bpy.data.images.new(f"fixture_{prefix}_{index}", 8, 8, alpha=True)
        image.generated_color = COLORS[key]
        image.filepath_raw = str(WORKDIR / name)
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
        names.append(name)
    return names


def _pixel_key(path):
    image = bpy.data.images.load(path, check_existing=False)
    try:
        pixels = tuple(round(value, 3) for value in image.pixels[:4])
    finally:
        bpy.data.images.remove(image)
    return pixels


def _build(name, files):
    builder = importlib.import_module(f"{PACKAGE_NAME}.builder")
    return builder.build_fbp_rig(
        bpy.context, name, str(WORKDIR), files, (0.0, 0.0, 0.0),
        target_collection=bpy.context.scene.collection,
    )


def main():
    addon.register()
    try:
        scene = bpy.context.scene
        scene.frame_current = 1
        scene.fbp_pre_duration = 2
        native = importlib.import_module(f"{PACKAGE_NAME}.native_backend")

        scene.fbp_import_merge_held_frames = False
        plain = _build("Plain", _write_sequence("plain"))
        assert len(plain.fbp_images) == 6, len(plain.fbp_images)
        assert "fbp_held_frames_merged" not in plain
        print("FBPTEST held_frames_off: 6 rows")

        scene.fbp_import_merge_held_frames = True
        merged = _build("Merged", _write_sequence("held"))
        rows = [(item.name, int(item.duration)) for item in merged.fbp_images]
        assert rows == [("held_0001.png", 6), ("held_0004.png", 2), ("held_0005.png", 4)], rows
        assert int(merged["fbp_held_frames_merged"]) == 3
        assert int(merged["fbp_held_frames_source_count"]) == 6
        print(f"FBPTEST held_frames_rows: {rows}")

        start = int(merged.fbp_start_frame)
        red, blue = _pixel_key(str(WORKDIR / "held_0001.png")), _pixel_key(str(WORKDIR / "held_0004.png"))
        for offset in range(12):
            expected = blue if PATTERN[offset // 2] == "B" else red
            plain_path, plain_visible = native.fbp_native_source_path_at_frame(plain, start + offset)
            merged_path, merged_visible = native.fbp_native_source_path_at_frame(merged, start + offset)
            assert plain_visible and merged_visible
            assert _pixel_key(plain_path) == expected, (offset, plain_path)
            assert _pixel_key(merged_path) == expected, (offset, merged_path)
        print("FBPTEST held_frames_playback: 12 frames match the unmerged import")

    finally:
        addon.unregister()
    assert not hasattr(bpy.types.Scene, "fbp_import_merge_held_frames")
    print("FBPTEST held_frames: passed")


main()
