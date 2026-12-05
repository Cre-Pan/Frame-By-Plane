# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Exception groups raised by Blender data access.

RNA access can fail with any of these when an ID, window or area was freed
under the caller (Undo, file load, window close). Catch them instead of a bare
``Exception`` so real programming errors still surface.
"""

DATA_ERRORS = (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError)
DATA_IO_ERRORS = DATA_ERRORS + (KeyError, IndexError, OSError)
