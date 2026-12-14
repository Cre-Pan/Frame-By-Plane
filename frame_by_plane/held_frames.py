"""Merge held (identical consecutive) frames of an image sequence at import.

Animation exported frame by frame (for example Procreate Dreams *Frames as
images*) writes one file per movie frame, so a drawing held for six frames
becomes six identical PNGs. This module finds runs of consecutive frames with
identical pixels and keeps only the first file of each run, so the importer
can give that row the summed duration. Timing stays exactly the same; the
plane gets one row per real drawing instead of one row per movie frame.

The scan is Blender-independent so it can be tested without bpy. It never
rewrites or deletes source files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from collections.abc import Iterable, Sequence


_VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mpeg", ".mpg", ".mxf", ".ogv",
}
_CACHE_LIMIT = 4096
_PIXEL_DIGEST_CACHE = globals().get("_PIXEL_DIGEST_CACHE", {})
if not isinstance(_PIXEL_DIGEST_CACHE, dict):
    _PIXEL_DIGEST_CACHE = {}


@dataclass(frozen=True)
class HeldFrameMergeResult:
    """Outcome of a held-frame scan.

    ``runs`` holds, for every kept row, the indexes of the source files it
    replaces (the first index is the file that is kept). ``status`` is
    ``MERGED`` when at least one frame was folded into the previous one.
    """

    files: tuple[str, ...] = ()
    runs: tuple[tuple[int, ...], ...] = ()
    status: str = "DISABLED"
    detail: str = ""
    files_scanned: int = 0
    decoded_files: int = 0

    @property
    def merged_count(self) -> int:
        return sum(len(run) - 1 for run in self.runs)

    @property
    def applied(self) -> bool:
        return self.status == "MERGED" and self.merged_count > 0

    def durations(
        self,
        source_durations: Sequence[int] | None,
        default_duration: int = 1,
    ) -> list[int]:
        """Return one duration per kept row: the sum of the merged rows."""
        fallback = max(1, int(default_duration or 1))
        result = []
        for run in self.runs:
            total = 0
            for index in run:
                value = fallback
                if source_durations is not None and index < len(source_durations):
                    try:
                        value = max(1, int(source_durations[index]))
                    except (TypeError, ValueError):
                        value = fallback
                total += value
            result.append(max(1, total))
        return result


@dataclass
class _ScanState:
    decoded: int = 0
    raw_digests: dict = field(default_factory=dict)


def clear_held_frame_cache() -> None:
    _PIXEL_DIGEST_CACHE.clear()


def _stat_key(path: str):
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (
        os.path.normcase(os.path.realpath(path)),
        int(getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))),
        int(stat.st_size),
    )


def _remember(key, value) -> None:
    if key is None:
        return
    if len(_PIXEL_DIGEST_CACHE) >= _CACHE_LIMIT and key not in _PIXEL_DIGEST_CACHE:
        _PIXEL_DIGEST_CACHE.clear()
    _PIXEL_DIGEST_CACHE[key] = value


def _raw_digest(path: str) -> bytes:
    digest = hashlib.blake2b(digest_size=20)
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.digest()


def _pixel_digest(path: str, state: _ScanState):
    """Return (width, height, digest) of the visible pixels of one image.

    Fully transparent pixels are normalised to transparent black, because
    encoders may keep arbitrary colour under zero alpha; those pixels are
    invisible and must not prevent a merge.
    """
    key = _stat_key(path)
    if key is not None and key in _PIXEL_DIGEST_CACHE:
        return _PIXEL_DIGEST_CACHE[key]

    from PIL import Image

    with Image.open(path) as source:
        if getattr(source, "n_frames", 1) > 1:
            raise ValueError("animated image")
        width, height = (int(source.size[0]), int(source.size[1]))
        image = source.convert("RGBA")
    state.decoded += 1
    alpha = image.getchannel("A")
    low, _high = alpha.getextrema()
    if low == 0:
        visible = alpha.point(lambda value: 255 if value else 0)
        image = Image.composite(image, Image.new("RGBA", image.size, (0, 0, 0, 0)), visible)
    digest = hashlib.blake2b(image.tobytes(), digest_size=20).digest()
    result = (width, height, digest)
    _remember(key, result)
    return result


def _same_frame(previous: str, current: str, state: _ScanState) -> bool:
    raw = state.raw_digests
    if previous not in raw:
        raw[previous] = _raw_digest(previous)
    if current not in raw:
        raw[current] = _raw_digest(current)
    if raw[previous] == raw[current]:
        return True
    return _pixel_digest(previous, state) == _pixel_digest(current, state)


def merge_held_frames(directory: str, files: Iterable[str]) -> HeldFrameMergeResult:
    """Fold runs of consecutive identical frames into their first file.

    Only *consecutive* frames are compared, so a drawing that comes back later
    in the sequence keeps its own row and the original order is preserved.
    Videos, single files, animated images and unreadable files leave the
    sequence unchanged.
    """
    names = [str(value) for value in (files or ()) if value]
    if len(names) < 2:
        return HeldFrameMergeResult(
            files=tuple(names), runs=tuple((index,) for index in range(len(names))),
            status="SINGLE", detail="Fewer than two frames", files_scanned=len(names),
        )

    paths = []
    for name in names:
        path = name if os.path.isabs(name) else os.path.join(str(directory or ""), name)
        path = os.path.abspath(os.path.normpath(path))
        if os.path.splitext(path)[1].lower() in _VIDEO_EXTENSIONS:
            return HeldFrameMergeResult(
                files=tuple(names), runs=tuple((index,) for index in range(len(names))),
                status="VIDEO", detail="Video frames are not merged",
            )
        paths.append(path)

    state = _ScanState()
    runs: list[list[int]] = [[0]]
    try:
        for index in range(1, len(paths)):
            if not os.path.isfile(paths[index]):
                raise OSError(f"Missing source: {paths[index]}")
            if _same_frame(paths[runs[-1][0]], paths[index], state):
                runs[-1].append(index)
            else:
                runs.append([index])
    except (OSError, ValueError, RuntimeError, ImportError, MemoryError) as exc:
        return HeldFrameMergeResult(
            files=tuple(names), runs=tuple((index,) for index in range(len(names))),
            status="ERROR", detail=str(exc), files_scanned=len(paths),
            decoded_files=state.decoded,
        )

    kept = tuple(names[run[0]] for run in runs)
    frozen_runs = tuple(tuple(run) for run in runs)
    merged = len(names) - len(kept)
    return HeldFrameMergeResult(
        files=kept,
        runs=frozen_runs,
        status="MERGED" if merged else "NO_HOLDS",
        detail=f"{len(names)} frames -> {len(kept)} drawings",
        files_scanned=len(paths),
        decoded_files=state.decoded,
    )
