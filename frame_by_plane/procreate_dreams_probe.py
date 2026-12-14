"""Read-only structural probe for Procreate Dreams ``.drm`` movies.

Procreate Dreams stores a movie in a proprietary, undocumented container.
Unlike ``.procreate`` (a ZIP with a keyed-archive plist), a ``.drm`` file is a
paged binary key/value store whose pages start with the ASCII signature
``Valkyrie``. Raster data is stored as Apple ``COMPRESSION_LZ4`` frames
(``bv41`` blocks closed by ``bv4$``); timeline data is binary (doubles and
packed integers) with no readable keys or track names.

This module does **not** import a movie. It only answers, safely and without
Blender, three questions an importer needs before anything else:

* is this really a Procreate Dreams container, and which container version;
* how is it laid out (pages, slotted-page headers, LZ4 blocks);
* which parts can already be decoded on their own.

Everything here is derived from inspecting real files and is a hypothesis
until it is confirmed with controlled sample files (see
``docs/PROCREATE_DREAMS.md``). No Blender dependency is used, so the probe can
run in tests and in ``tools/dev/drm_probe.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import mmap
import os
import struct


FBP_DRM_PROBE_VERSION = "0.1"

FBP_DRM_SIGNATURE = b"Valkyrie"
FBP_DRM_SUPPORTED_CONTAINER_VERSIONS = frozenset({2})
FBP_DRM_SUPERBLOCK_OFFSETS = (0, 4096)
FBP_DRM_SEGMENT_SIZE = 64 * 1024

FBP_DRM_LZ4_BLOCK = b"bv41"
FBP_DRM_LZ4_RAW = b"bv4-"
FBP_DRM_LZ4_END = b"bv4$"

# Hard limits for malformed or hostile files.
FBP_DRM_MAX_FILE_BYTES = 64 * 1024 * 1024 * 1024
FBP_DRM_MAX_LZ4_BLOCK_BYTES = 4 * 1024 * 1024
FBP_DRM_MAX_DECODE_SAMPLES = 256

FBP_DRM_NOT_IMPORTABLE_REASON = (
    "Procreate Dreams .drm movies use a proprietary binary database. Frame By "
    "Plane can recognise the file but cannot rebuild tracks, keyframes, masks "
    "or opacity from it yet. Export each track from Procreate Dreams as a PNG "
    "sequence with a transparent background and import the folder with "
    "Frame By Plane > Import Folder (Multiplane)."
)


@dataclass
class FBP_DrmSegment:
    """Header of one 64 KB page that starts with the Valkyrie signature."""

    index: int
    offset: int
    container_version: int
    # Slotted-page header fields observed at bytes 0x14-0x27. Their meaning is
    # inferred: two record counters, three table offsets, two free-space
    # offsets and a 0xFFFF terminator.
    counters: tuple[int, int, int]
    table_offsets: tuple[int, int, int]
    free_offsets: tuple[int, int]
    is_superblock: bool = False


@dataclass
class FBP_DrmInspection:
    path: str
    size: int = 0
    valid: bool = False
    container_version: int = 0
    superblocks: int = 0
    segments: int = 0
    data_segments: int = 0
    lz4_blocks: int = 0
    lz4_raw_blocks: int = 0
    lz4_streams: int = 0
    lz4_sampled: int = 0
    lz4_standalone_decodable: int = 0
    lz4_needs_previous_window: int = 0
    lz4_undecoded: int = 0
    lz4_decoded_bytes_sampled: int = 0
    png_signatures: int = 0
    importable: bool = False
    reason: str = FBP_DRM_NOT_IMPORTABLE_REASON
    segment_headers: list[FBP_DrmSegment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def summary_lines(self) -> list[str]:
        lines = [
            f"File: {os.path.basename(self.path)} ({self.size:,} bytes)",
            f"Procreate Dreams container: {'yes' if self.valid else 'no'}"
            + (f", version {self.container_version}" if self.valid else ""),
        ]
        if not self.valid:
            lines.extend(self.warnings)
            return lines
        lines += [
            f"Superblocks: {self.superblocks}; 64 KB segments: {self.segments}"
            f" ({self.data_segments} with records)",
            f"Apple LZ4 blocks: {self.lz4_blocks} in {self.lz4_streams} streams"
            f" ({self.lz4_raw_blocks} stored raw)",
            f"Sampled LZ4 blocks: {self.lz4_sampled}; standalone "
            f"{self.lz4_standalone_decodable}; need the previous block "
            f"{self.lz4_needs_previous_window}; not decoded {self.lz4_undecoded}",
            f"PNG signatures (fragmented thumbnails): {self.png_signatures}",
            f"Importable: {'yes' if self.importable else 'no'}",
        ]
        lines.extend(self.warnings)
        return lines


class FBP_DrmLz4Error(ValueError):
    pass


def fbp_lz4_block_decompress(data: bytes | memoryview, decoded_size: int, window: bytes = b"") -> bytes:
    """Decode one raw LZ4 block, optionally continuing a previous window.

    Apple's LZ4 frames let a block reference up to 64 KB of the previous
    block's output, so ``window`` is that output. Raises FBP_DrmLz4Error on any
    malformed input instead of reading out of bounds.
    """
    if decoded_size < 0 or decoded_size > FBP_DRM_MAX_LZ4_BLOCK_BYTES:
        raise FBP_DrmLz4Error("decoded size out of range")
    src = bytes(data)
    out = bytearray(window[-65536:])
    base = len(out)
    limit = base + decoded_size
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        literal = token >> 4
        if literal == 15:
            while True:
                if i >= n:
                    raise FBP_DrmLz4Error("truncated literal length")
                extra = src[i]
                i += 1
                literal += extra
                if extra != 255:
                    break
        if i + literal > n or len(out) + literal > limit:
            raise FBP_DrmLz4Error("literal overflow")
        out += src[i:i + literal]
        i += literal
        if i >= n:
            break
        if i + 2 > n:
            raise FBP_DrmLz4Error("truncated match offset")
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise FBP_DrmLz4Error("match offset outside window")
        length = (token & 15) + 4
        if (token & 15) == 15:
            while True:
                if i >= n:
                    raise FBP_DrmLz4Error("truncated match length")
                extra = src[i]
                i += 1
                length += extra
                if extra != 255:
                    break
        if len(out) + length > limit:
            raise FBP_DrmLz4Error("match overflow")
        start = len(out) - offset
        if length <= offset:
            out += out[start:start + length]
        else:
            for k in range(length):
                out.append(out[start + k])
    if len(out) != limit:
        raise FBP_DrmLz4Error("decoded size mismatch")
    return bytes(out[base:])


def fbp_is_procreate_dreams_file(path: str) -> bool:
    try:
        with open(path, "rb") as handle:
            head = handle.read(12)
    except OSError:
        return False
    return head[:8] == FBP_DRM_SIGNATURE


def _read_segment(buffer, index: int, offset: int) -> FBP_DrmSegment:
    version = struct.unpack_from("<I", buffer, offset + 8)[0]
    fields = struct.unpack_from("<10H", buffer, offset + 0x14)
    return FBP_DrmSegment(
        index=index,
        offset=offset,
        container_version=version,
        counters=(fields[0], fields[1], fields[2]),
        table_offsets=(fields[3], fields[4], fields[5]),
        free_offsets=(fields[6], fields[7]),
        is_superblock=offset in FBP_DRM_SUPERBLOCK_OFFSETS,
    )


def _scan_lz4(buffer, inspection: FBP_DrmInspection, max_samples: int) -> None:
    size = len(buffer)
    position = 0
    in_stream = False
    previous = b""
    samples = 0
    while True:
        found = buffer.find(b"bv4", position)
        if found < 0 or found + 4 > size:
            break
        tag = bytes(buffer[found:found + 4])
        if tag == FBP_DRM_LZ4_END:
            if in_stream:
                inspection.lz4_streams += 1
            in_stream = False
            previous = b""
            position = found + 4
            continue
        if tag not in (FBP_DRM_LZ4_BLOCK, FBP_DRM_LZ4_RAW) or found + 12 > size:
            position = found + 1
            continue
        decoded_size, encoded_size = struct.unpack_from("<II", buffer, found + 4)
        if tag == FBP_DRM_LZ4_RAW:
            encoded_size = decoded_size
        if (
            decoded_size > FBP_DRM_MAX_LZ4_BLOCK_BYTES
            or encoded_size > FBP_DRM_MAX_LZ4_BLOCK_BYTES
            or found + 12 + encoded_size > size
        ):
            position = found + 1
            continue
        in_stream = True
        payload_start = found + (8 if tag == FBP_DRM_LZ4_RAW else 12)
        payload = buffer[payload_start:payload_start + encoded_size]
        if tag == FBP_DRM_LZ4_RAW:
            inspection.lz4_raw_blocks += 1
            previous = bytes(payload)
        else:
            inspection.lz4_blocks += 1
            if samples < max_samples:
                samples += 1
                inspection.lz4_sampled += 1
                try:
                    out = fbp_lz4_block_decompress(payload, decoded_size)
                    inspection.lz4_standalone_decodable += 1
                except FBP_DrmLz4Error:
                    try:
                        out = fbp_lz4_block_decompress(payload, decoded_size, previous)
                        inspection.lz4_needs_previous_window += 1
                    except FBP_DrmLz4Error:
                        inspection.lz4_undecoded += 1
                        out = b""
                inspection.lz4_decoded_bytes_sampled += len(out)
                previous = out
        position = payload_start + encoded_size


def fbp_inspect_procreate_dreams(path: str, *, max_lz4_samples: int = 64) -> FBP_DrmInspection:
    """Inspect a ``.drm`` file without modifying or extracting it."""
    absolute = os.path.abspath(os.fspath(path))
    inspection = FBP_DrmInspection(path=absolute)
    try:
        inspection.size = os.path.getsize(absolute)
    except OSError as exc:
        inspection.warnings.append(f"Cannot read file: {exc}")
        return inspection
    if inspection.size > FBP_DRM_MAX_FILE_BYTES:
        inspection.warnings.append("File is larger than the probe limit.")
        return inspection
    if inspection.size < FBP_DRM_SEGMENT_SIZE // 16:
        inspection.warnings.append("File is too small to be a Procreate Dreams movie.")
        return inspection
    max_lz4_samples = max(0, min(int(max_lz4_samples), FBP_DRM_MAX_DECODE_SAMPLES))
    try:
        with open(absolute, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as buffer:
            if buffer[:8] != FBP_DRM_SIGNATURE:
                inspection.warnings.append("Missing the 'Valkyrie' signature: not a Procreate Dreams container.")
                return inspection
            inspection.container_version = struct.unpack_from("<I", buffer, 8)[0]
            if inspection.container_version not in FBP_DRM_SUPPORTED_CONTAINER_VERSIONS:
                inspection.warnings.append(
                    f"Container version {inspection.container_version} has not been studied yet."
                )
            inspection.valid = True
            for offset in FBP_DRM_SUPERBLOCK_OFFSETS:
                if offset + 64 <= inspection.size and buffer[offset:offset + 8] == FBP_DRM_SIGNATURE:
                    inspection.superblocks += 1
            for index, offset in enumerate(range(0, inspection.size - 0x28, FBP_DRM_SEGMENT_SIZE)):
                if buffer[offset:offset + 8] != FBP_DRM_SIGNATURE:
                    continue
                segment = _read_segment(buffer, index, offset)
                inspection.segments += 1
                if not segment.is_superblock and segment.counters[1] > 0:
                    inspection.data_segments += 1
                inspection.segment_headers.append(segment)
            png_at = buffer.find(b"\x89PNG\r\n\x1a\n")
            while png_at >= 0:
                inspection.png_signatures += 1
                png_at = buffer.find(b"\x89PNG\r\n\x1a\n", png_at + 8)
            _scan_lz4(buffer, inspection, max_lz4_samples)
    except (OSError, ValueError) as exc:
        inspection.valid = False
        inspection.warnings.append(f"Could not inspect file: {exc}")
    return inspection
