"""Plain-Python tests for held_frames (needs Pillow, not Blender).

    python frame_by_plane/tests/held_frames_test.py
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

import held_frames  # noqa: E402


def _png(directory, name, color, *, compress=6, hidden_rgb=None):
    image = Image.new("RGBA", (16, 12), (0, 0, 0, 0))
    for x in range(4, 10):
        for y in range(3, 8):
            image.putpixel((x, y), color)
    if hidden_rgb is not None:
        image.putpixel((0, 0), hidden_rgb + (0,))
    image.save(os.path.join(directory, name), compress_level=compress)
    return name


def test_runs_and_durations():
    with tempfile.TemporaryDirectory() as tmp:
        red, blue = (255, 0, 0, 255), (0, 0, 255, 255)
        files = [
            _png(tmp, "f_0001.png", red),
            _png(tmp, "f_0002.png", red),
            _png(tmp, "f_0003.png", red),
            _png(tmp, "f_0004.png", blue),
            _png(tmp, "f_0005.png", red),  # drawing that comes back stays its own row
            _png(tmp, "f_0006.png", red),
        ]
        result = held_frames.merge_held_frames(tmp, files)
        assert result.applied, result
        assert result.files == ("f_0001.png", "f_0004.png", "f_0005.png")
        assert result.runs == ((0, 1, 2), (3,), (4, 5))
        assert result.merged_count == 3
        assert result.durations(None, default_duration=2) == [6, 2, 4]
        assert result.durations([1, 2, 3, 4, 5, 6]) == [6, 4, 11]


def test_same_pixels_different_encoding_and_hidden_colour():
    held_frames.clear_held_frame_cache()
    with tempfile.TemporaryDirectory() as tmp:
        green = (0, 200, 0, 255)
        files = [
            _png(tmp, "a_01.png", green, compress=1),
            _png(tmp, "a_02.png", green, compress=9, hidden_rgb=(255, 255, 0)),
        ]
        result = held_frames.merge_held_frames(tmp, files)
        assert result.files == ("a_01.png",), result
        assert result.decoded_files == 2


def test_partial_alpha_difference_is_kept():
    with tempfile.TemporaryDirectory() as tmp:
        files = [
            _png(tmp, "b_01.png", (10, 10, 10, 255)),
            _png(tmp, "b_02.png", (10, 10, 10, 254)),
        ]
        result = held_frames.merge_held_frames(tmp, files)
        assert result.status == "NO_HOLDS" and len(result.files) == 2


def test_unchanged_inputs():
    assert held_frames.merge_held_frames("", ["only.png"]).status == "SINGLE"
    assert held_frames.merge_held_frames("", ["a.mp4", "b.mp4"]).status == "VIDEO"
    with tempfile.TemporaryDirectory() as tmp:
        name = _png(tmp, "c_01.png", (1, 2, 3, 255))
        result = held_frames.merge_held_frames(tmp, [name, "missing.png"])
        assert result.status == "ERROR" and result.files == (name, "missing.png")
        assert not result.applied


def main() -> int:
    for name, test in sorted(globals().items()):
        if name.startswith("test_"):
            test()
            print(f"ok  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
