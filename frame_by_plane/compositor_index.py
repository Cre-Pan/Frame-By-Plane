"""Index file shared by the two bundled compositor asset libraries."""

import json
from pathlib import Path

import bpy

from .runtime import fbp_warn


MIN_BLENDER = (5, 3, 0)


class CompositorLibraryIndex:
    """One folder of ``assets`` with a .blend library and its JSON index.

    The index is parsed again only when the file on disk changes.
    """

    def __init__(self, folder_name, index_filename):
        self._folder_name = folder_name
        self._index_filename = index_filename
        self._key = None
        self._payload = None

    def folder(self):
        return Path(__file__).resolve().parent / "assets" / self._folder_name

    def index(self):
        """Return the parsed index, or None when the library is missing."""
        path = self.folder() / self._index_filename
        try:
            stat = path.stat()
        except OSError:
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        if self._key != key:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if int(payload.get("version", 0)) < 1 or not isinstance(payload.get("groups"), dict):
                    payload = None
            except (OSError, TypeError, ValueError, AttributeError) as exc:
                fbp_warn(f"Could not read {path.name}", exc)
                payload = None
            self._key = key
            self._payload = payload
        return self._payload

    def available(self):
        """True when this Blender supports the library and its files are there."""
        if bpy.app.version < MIN_BLENDER:
            return False
        index = self.index()
        if not index:
            return False
        return (self.folder() / str(index.get("file", ""))).is_file()
