# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Console logging with the owning add-on's name."""

from __future__ import annotations

from . import ADDON_LABEL
from .errors import DATA_IO_ERRORS

_WARNED_KEYS: set[str] = set()


def log(message, level="WARNING", exc=None) -> None:
    try:
        suffix = f": {type(exc).__name__}: {exc}" if exc is not None else ""
        print(f"[{ADDON_LABEL} {level}] {message}{suffix}", flush=level in {"ERROR", "CRITICAL"})
    except DATA_IO_ERRORS:
        pass


def warn(message, exc=None) -> None:
    log(message, "WARNING", exc)


def error(message, exc=None) -> None:
    log(message, "ERROR", exc)


def warn_once(key, message, exc=None) -> bool:
    """Log a warning once per add-on session; return whether it was logged."""
    token = str(key or message)
    if token in _WARNED_KEYS:
        return False
    _WARNED_KEYS.add(token)
    warn(message, exc)
    return True


def reset_warnings() -> None:
    _WARNED_KEYS.clear()
