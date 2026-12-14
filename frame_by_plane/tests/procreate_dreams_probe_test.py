"""Plain-Python tests for procreate_dreams_probe (no Blender needed).

    python frame_by_plane/tests/procreate_dreams_probe_test.py [optional.drm]
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import procreate_dreams_probe as probe  # noqa: E402


def _lz4_literal_block(payload: bytes) -> bytes:
    """Encode payload as one LZ4 block made of literals only."""
    n = len(payload)
    if n < 15:
        return bytes([n << 4]) + payload
    out = bytearray([0xF0])
    rest = n - 15
    while rest >= 255:
        out.append(255)
        rest -= 255
    out.append(rest)
    return bytes(out) + payload


def test_lz4_literals_and_match():
    assert probe.fbp_lz4_block_decompress(_lz4_literal_block(b"hello"), 5) == b"hello"
    # "abcd" literal, then match offset 4 length 8 -> "abcdabcdabcd"
    block = bytes([0x44]) + b"abcd" + struct.pack("<H", 4)
    assert probe.fbp_lz4_block_decompress(block, 12) == b"abcdabcdabcd"
    # Match that reaches into the previous block's window.
    block = bytes([0x00]) + struct.pack("<H", 3)
    assert probe.fbp_lz4_block_decompress(block, 4, window=b"xyz") == b"xyzx"


def test_lz4_rejects_bad_offsets():
    block = bytes([0x10]) + b"a" + struct.pack("<H", 9)
    try:
        probe.fbp_lz4_block_decompress(block, 6)
    except probe.FBP_DrmLz4Error:
        return
    raise AssertionError("bad offset accepted")


def _synthetic_drm(path: str) -> None:
    seg = probe.FBP_DRM_SEGMENT_SIZE
    data = bytearray(seg * 3)
    for index in range(3):
        base = index * seg
        data[base:base + 8] = probe.FBP_DRM_SIGNATURE
        struct.pack_into("<I", data, base + 8, 2)
        struct.pack_into("<10H", data, base + 0x14, 1, 2, 2, 5, 5, 0xB, 0x28, 0x28, 0xFFFF, 0)
    data[4096:4096 + 8] = probe.FBP_DRM_SIGNATURE
    pixels = b"\xde\xe1\xe1\xff" * 4
    block = _lz4_literal_block(pixels)
    pos = seg + 0x200
    frame = probe.FBP_DRM_LZ4_BLOCK + struct.pack("<II", len(pixels), len(block)) + block + probe.FBP_DRM_LZ4_END
    data[pos:pos + len(frame)] = frame
    with open(path, "wb") as handle:
        handle.write(data)


def test_synthetic_container():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "synthetic.drm")
        _synthetic_drm(path)
        assert probe.fbp_is_procreate_dreams_file(path)
        result = probe.fbp_inspect_procreate_dreams(path)
        assert result.valid and result.container_version == 2
        assert result.superblocks == 2 and result.segments == 3
        assert result.lz4_blocks == 1 and result.lz4_streams == 1
        assert result.lz4_standalone_decodable == 1
        assert not result.importable


def test_rejects_non_drm():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "not.drm")
        with open(path, "wb") as handle:
            handle.write(b"PK\x03\x04" + b"\x00" * 8192)
        assert not probe.fbp_is_procreate_dreams_file(path)
        assert not probe.fbp_inspect_procreate_dreams(path).valid


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    if len(sys.argv) > 1:
        result = probe.fbp_inspect_procreate_dreams(sys.argv[1])
        print("\n".join(result.summary_lines()))
        assert result.valid, "sample file was not recognised"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
