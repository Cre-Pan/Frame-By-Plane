# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Shared helpers for the Better add-ons (Better Timeline, Better Grease Pencil,
Better Image Editor).

Blender extensions cannot depend on each other, so this package is copied into
every add-on as ``<addon>/_shared`` by ``tools/sync_shared.py``. Edit the files
in the repository's ``shared/`` folder, never the copies, then run the sync
script. CI fails when a copy differs from the source.

Every helper here works out which add-on owns it from its own package name, so
the copies never touch each other's classes, handlers, timers or preferences.
"""

from __future__ import annotations

# ``bl_ext.user_default.better_timeline._shared`` -> ``bl_ext.user_default.better_timeline``
ADDON_PACKAGE = (__package__ or "").rpartition(".")[0] or (__package__ or "")
# ``better_timeline``
ADDON_ID = ADDON_PACKAGE.rpartition(".")[2]
# ``Better Timeline``
ADDON_LABEL = " ".join(part.capitalize() for part in ADDON_ID.split("_") if part) or "Better"
