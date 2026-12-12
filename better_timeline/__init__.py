"""Better Timeline: Scrub Bar, Link Timelines, playback buttons, Apply Stepped and time tools.

Split out of Frame By Plane 9.x. The modules do not depend on each other except
through the add-on preferences; each one registers and unregisters on its own.
"""

from __future__ import annotations

import importlib

_MODULE_NAMES = (
    "preferences",
    "playback_buttons",
    "timeline_link",
    "scrub_bar",
    "graph_stepped_apply",
    "time_tools",
)

if "_modules" in globals():
    _modules = [importlib.reload(module) for module in _modules]  # noqa: F821
else:
    _modules = [importlib.import_module(f".{name}", __package__) for name in _MODULE_NAMES]


def _migrate_later():
    from .preferences import migrate_from_frame_by_plane

    copied = migrate_from_frame_by_plane()
    if copied:
        from . import scrub_bar

        scrub_bar.refresh_keymaps()
    return None


def _register_splash():
    # Welcome splash shared with Frame By Plane and the other Better add-ons.
    try:
        from ._shared import splash

        splash.register()
    except Exception as exc:
        print(f"[{__package__}] Could not register the welcome splash: {exc}")


def _unregister_splash():
    try:
        from ._shared import splash

        splash.unregister()
    except Exception as exc:
        print(f"[{__package__}] Could not unregister the welcome splash: {exc}")


def register():
    from ._shared.tasks import schedule

    from ._shared import i18n

    registered = []
    try:
        i18n.register()
        for module in _modules:
            module.register()
            registered.append(module)
    except Exception:
        for module in reversed(registered):
            try:
                module.unregister()
            except Exception:
                pass
        i18n.unregister()
        raise
    _register_splash()

    # Wait for every add-on of the session to be enabled before reading
    # Frame By Plane's preferences.
    schedule("preferences.migrate", _migrate_later, first_interval=0.5)


def unregister():
    from ._shared import ADDON_ID, events, i18n, icons, tasks

    tasks.cancel_all()
    _unregister_splash()
    for module in reversed(_modules):
        try:
            module.unregister()
        except Exception as exc:
            print(f"[Better Timeline] Could not unregister {module.__name__}: {exc}")
    events.unsubscribe_owner(ADDON_ID)
    icons.release_icons()
    i18n.unregister()
