#!/usr/bin/env python3
"""Inspect and compare Procreate Dreams .drm files for reverse engineering.

Usage:
    python tools/dev/drm_probe.py inspect movie.drm
    python tools/dev/drm_probe.py diff base.drm changed.drm
    python tools/dev/drm_probe.py doubles movie.drm --segment 15

``diff`` compares the record pages (segments without LZ4 pixel payloads) of
two files made from the same movie with ONE change (see
docs/PROCREATE_DREAMS.md). It prints the 16-byte rows that differ, which is
the quickest way to locate where Dreams stores opacity, keyframes, masks and
track order. Nothing is written to the input files.
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frame_by_plane"))

import procreate_dreams_probe as probe  # noqa: E402

SEG = probe.FBP_DRM_SEGMENT_SIZE


def _record_segments(data: bytes) -> dict[int, bytes]:
    """Segments that carry records rather than LZ4 pixel data."""
    out = {}
    for index in range(len(data) // SEG):
        page = data[index * SEG:(index + 1) * SEG]
        if page[:8] != probe.FBP_DRM_SIGNATURE:
            continue
        if page.count(probe.FBP_DRM_LZ4_BLOCK) == 0:
            out[index] = page
    return out


def cmd_inspect(args) -> int:
    result = probe.fbp_inspect_procreate_dreams(args.path, max_lz4_samples=args.samples)
    print("\n".join(result.summary_lines()))
    if args.segments:
        for seg in result.segment_headers:
            print(
                f"seg {seg.index:5d} @0x{seg.offset:08x} counters={seg.counters} "
                f"tables={tuple(hex(v) for v in seg.table_offsets)} "
                f"free={tuple(hex(v) for v in seg.free_offsets)}"
            )
    return 0 if result.valid else 1


def cmd_diff(args) -> int:
    a = Path(args.base).read_bytes()
    b = Path(args.changed).read_bytes()
    ra, rb = _record_segments(a), _record_segments(b)
    print(f"record segments: base {len(ra)}, changed {len(rb)}")
    # Copy-on-write stores move pages, so match pages by content similarity.
    unmatched = dict(rb)
    shown = 0
    for ia, pa in ra.items():
        best, best_score = None, -1
        for ib, pb in unmatched.items():
            score = sum(1 for k in range(0, SEG, 64) if pa[k:k + 64] == pb[k:k + 64])
            if score > best_score:
                best, best_score = ib, score
        if best is None:
            print(f"seg {ia}: no counterpart")
            continue
        pb = unmatched.pop(best)
        if pa == pb:
            continue
        print(f"=== base seg {ia} ~ changed seg {best} (similarity {best_score}/{SEG // 64})")
        for row in range(0, SEG, 16):
            if pa[row:row + 16] != pb[row:row + 16]:
                print(f"  0x{row:04x}  {pa[row:row + 16].hex(' ')}")
                print(f"          {pb[row:row + 16].hex(' ')}")
                shown += 1
                if shown >= args.limit:
                    print("  ... limit reached")
                    return 0
    for ib in unmatched:
        print(f"seg {ib}: only in changed file")
    return 0


def cmd_doubles(args) -> int:
    data = Path(args.path).read_bytes()
    page = data[args.segment * SEG:(args.segment + 1) * SEG]
    for offset in range(0x30, SEG - 8):
        value = struct.unpack_from("<d", page, offset)[0]
        if value != 0.0 and abs(value) < 1e6 and (abs(value) > 1e-6):
            exponent = (struct.unpack_from("<Q", page, offset)[0] >> 52) & 0x7FF
            if 0x3E0 < exponent < 0x420:
                print(f"0x{offset:04x}  {value!r}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("inspect")
    p.add_argument("path")
    p.add_argument("--samples", type=int, default=64)
    p.add_argument("--segments", action="store_true")
    p.set_defaults(func=cmd_inspect)
    p = sub.add_parser("diff")
    p.add_argument("base")
    p.add_argument("changed")
    p.add_argument("--limit", type=int, default=400)
    p.set_defaults(func=cmd_diff)
    p = sub.add_parser("doubles")
    p.add_argument("path")
    p.add_argument("--segment", type=int, required=True)
    p.set_defaults(func=cmd_doubles)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
