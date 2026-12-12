"""Copy ``shared/`` into every Better add-on as ``<addon>/_shared``.

    python tools/sync_shared.py          # update the copies
    python tools/sync_shared.py --check  # exit 1 when a copy differs (CI)

Blender extensions cannot depend on each other, so each add-on ships its own
copy of the shared helpers. Edit ``shared/`` only.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "shared"
ADDONS = ("better_timeline", "better_grease_pencil", "better_image_editor")
HEADER = "# Generated copy of shared/ (tools/sync_shared.py). Do not edit.\n"
# Single self-contained files that Frame By Plane, which has no ``_shared``
# package, carries too: shared/<name> -> frame_by_plane/<copy>.
SINGLE_COPIES = {"splash.py": ROOT / "frame_by_plane" / "better_splash.py"}


def _source_files():
    return sorted(path for path in SOURCE.glob("*.py"))


def _expected(path: Path) -> str:
    return HEADER + path.read_text(encoding="utf-8")


def check() -> list[str]:
    problems = []
    for addon in ADDONS:
        addon_dir = ROOT / addon
        if not addon_dir.is_dir():
            continue
        target = addon_dir / "_shared"
        names = {path.name for path in _source_files()}
        present = {path.name for path in target.glob("*.py")} if target.is_dir() else set()
        for extra in sorted(present - names):
            problems.append(f"{addon}/_shared/{extra} is not in shared/")
        for path in _source_files():
            copy = target / path.name
            if not copy.is_file() or copy.read_text(encoding="utf-8") != _expected(path):
                problems.append(f"{addon}/_shared/{path.name} differs from shared/{path.name}")
    for name, copy in SINGLE_COPIES.items():
        source = SOURCE / name
        if not copy.is_file() or copy.read_text(encoding="utf-8") != _expected(source):
            problems.append(f"{copy.relative_to(ROOT)} differs from shared/{name}")
    return problems


def sync() -> None:
    for addon in ADDONS:
        addon_dir = ROOT / addon
        if not addon_dir.is_dir():
            continue
        target = addon_dir / "_shared"
        if target.is_dir():
            shutil.rmtree(target)
        target.mkdir()
        for path in _source_files():
            (target / path.name).write_text(_expected(path), encoding="utf-8")
        print(f"synced {addon}/_shared")
    for name, copy in SINGLE_COPIES.items():
        copy.write_text(_expected(SOURCE / name), encoding="utf-8")
        print(f"synced {copy.relative_to(ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        problems = check()
        for line in problems:
            print(line)
        return 1 if problems else 0
    sync()
    return 0


if __name__ == "__main__":
    sys.exit(main())
