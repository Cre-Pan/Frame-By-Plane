"""Seed a Better add-on's catalogs from Frame By Plane's translations.

    python tools/seed_translations.py better_timeline

For every string in ``<addon>/translations/messages.json`` (see
extract_translations.py), copy the translation Frame By Plane already has into
``<addon>/translations/<language>.json``. Existing entries in the add-on
catalog win, so hand-made translations are never overwritten. Prints the
strings that still miss a translation.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "frame_by_plane" / "translations"


def main() -> int:
    addon = ROOT / sys.argv[1]
    target_dir = addon / "translations"
    messages = json.loads((target_dir / "messages.json").read_text(encoding="utf-8"))
    for source in sorted(SOURCE.glob("*.json")):
        if source.name == "messages.json":
            continue
        fbp = json.loads(source.read_text(encoding="utf-8"))
        target = target_dir / source.name
        current = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
        merged = {}
        missing = []
        for text in messages:
            if text in current:
                merged[text] = current[text]
            elif text in fbp:
                merged[text] = fbp[text]
            else:
                missing.append(text)
        for text, value in current.items():
            merged.setdefault(text, value)
        target.write_text(json.dumps(dict(sorted(merged.items())), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
        print(f"{target.relative_to(ROOT)}: {len(merged)} entries, {len(missing)} missing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
