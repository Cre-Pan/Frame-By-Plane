# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Deferred and repeating work on Blender's main thread.

A thin, keyed layer over ``bpy.app.timers``: scheduling the same key twice keeps
one timer with the latest callback, and ``cancel_all`` (called from the add-on's
``unregister``) leaves no timer of this add-on behind.
"""

from __future__ import annotations

import bpy

from .errors import DATA_ERRORS
from .log import warn_once

_TASKS: dict[str, dict] = {}


def _interval(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0.0 else None


def _make_runner(key: str, entry: dict):
    def runner():
        if _TASKS.get(key) is not entry:
            return None
        callback = entry.get("callback")
        try:
            result = _interval(callback()) if callable(callback) else None
        except Exception as exc:  # A failing task must not keep its timer alive.
            warn_once(f"task.{key}", f"Background task {key} failed", exc)
            result = None
        if result is not None:
            return result
        if _TASKS.get(key) is entry and entry.get("callback") is not callback:
            # Rescheduled while running: run the newer callback next.
            return 0.01
        if _TASKS.get(key) is entry:
            _TASKS.pop(key, None)
        return None

    runner.__name__ = f"better_task_{abs(hash(key))}"
    return runner


def schedule(key: str, callback, *, first_interval: float = 0.03, persistent: bool = False) -> bool:
    """Run ``callback`` after ``first_interval`` seconds.

    A positive number returned by the callback runs it again after that many
    seconds. Scheduling a key that is already pending replaces its callback
    without postponing it.
    """
    if not callable(callback):
        return False
    key = str(key or getattr(callback, "__qualname__", "") or "task")
    entry = _TASKS.get(key)
    if entry is not None and _timer_alive(entry):
        entry["callback"] = callback
        return True
    entry = {"callback": callback}
    entry["runner"] = _make_runner(key, entry)
    _TASKS[key] = entry
    try:
        bpy.app.timers.register(
            entry["runner"], first_interval=max(0.0, float(first_interval or 0.0)), persistent=persistent
        )
        return True
    except DATA_ERRORS:
        _TASKS.pop(key, None)
        return False


def _timer_alive(entry) -> bool:
    try:
        return bool(bpy.app.timers.is_registered(entry["runner"]))
    except (KeyError,) + DATA_ERRORS:
        return False


def is_scheduled(key: str) -> bool:
    entry = _TASKS.get(str(key))
    return entry is not None and _timer_alive(entry)


def cancel(key: str) -> bool:
    entry = _TASKS.pop(str(key), None)
    if entry is None:
        return False
    try:
        if bpy.app.timers.is_registered(entry["runner"]):
            bpy.app.timers.unregister(entry["runner"])
    except DATA_ERRORS:
        pass
    return True


def cancel_prefixes(*prefixes: str) -> int:
    wanted = tuple(str(prefix) for prefix in prefixes if prefix)
    if not wanted:
        return 0
    return sum(int(cancel(key)) for key in tuple(_TASKS) if key.startswith(wanted))


def cancel_all() -> int:
    return sum(int(cancel(key)) for key in tuple(_TASKS))
