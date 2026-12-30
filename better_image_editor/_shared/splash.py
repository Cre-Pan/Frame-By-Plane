# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Welcome splash: a deck of cards, one for Frame By Plane and one per add-on.

A ``POST_PIXEL`` handler draws the deck in the largest editor of the window.
The front card has an illustration, what the add-on does and its news; the
cards behind peek out above it with their name. The arrows, the wheel, the
arrow keys or a click on a card behind flip through the deck; the X closes it.
The card of an add-on that is not installed links its download page when
Blender may go online (Preferences > System > Allow Online Access).

This file is self-contained (only what Blender ships, plus the pictures in
``welcome_art`` next to it) because every add-on carries its own copy: ``<better addon>/_shared/splash.py`` and
``frame_by_plane/better_splash.py``, written by ``tools/sync_shared.py``.

Several add-ons can carry it at once, so the copies meet in
``bpy.app.driver_namespace["better_addons_splash"]``: each registers itself as
a provider there, only one splash is ever on screen, the automatic splash after
an install or update is shown once for every add-on that is waiting for it,
and the Blender menu entry is drawn by one add-on only. When copies of
different ages meet, the newest ``API`` draws.
"""

from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

import bpy

try:
    import blf
    import gpu
    from gpu_extras.batch import batch_for_shader
    from mathutils import Matrix
except ImportError:  # pragma: no cover - always present inside Blender
    blf = gpu = batch_for_shader = Matrix = None

API = 3  # 2: Doodle Music and a download page for each add-on. 3: the deck of cards
_REGISTRY_KEY = "better_addons_splash"
RELEASES_URL = "https://github.com/Cre-Pan/Frame-By-Plane/releases/latest"
EXTENSIONS_URL = "https://extensions.blender.org/add-ons/frame-by-plane/"
SUPPORT_URL = "https://github.com/Cre-Pan/Frame-By-Plane/issues/new"
_ERRORS = (AttributeError, KeyError, ReferenceError, RuntimeError, TypeError, ValueError, OSError)

TABS = ("frame_by_plane", "better_grease_pencil", "better_image_editor", "better_timeline",
        "grease_pencil_to_music")


# -----------------------------------------------------------------------------
# Which add-on owns this copy


def _addon_root() -> Path:
    here = Path(__file__).resolve().parent
    for folder in (here, here.parent):
        if (folder / "blender_manifest.toml").is_file():
            return folder
    return here


def _manifest() -> dict:
    try:
        import tomllib

        with open(_addon_root() / "blender_manifest.toml", "rb") as handle:
            return tomllib.load(handle)
    except (ImportError, OSError, ValueError):
        return {}


_PACKAGE = __package__ or ""
if _PACKAGE.endswith("._shared"):
    _PACKAGE = _PACKAGE[: -len("._shared")]
_MANIFEST = _manifest()
OWNER = str(_MANIFEST.get("id") or _PACKAGE.rpartition(".")[2] or "better_addon")
OWNER_VERSION = str(_MANIFEST.get("version") or "")
OWNER_PACKAGE = _PACKAGE


# -----------------------------------------------------------------------------
# Content. English and Italian are written here, so the splash speaks the
# user's language even for an add-on that is not installed.

_TEXT = {
    "en": {
        "not_installed": "Not installed",
        "start": "Start",
        "does": "What it does",
        "news": "New in {version}",
        "import": "Import images or video…",
        "psd": "Import PSD…",
        "tutorial": "Live Tutorial",
        "all_news": "All the news  ↗",
        "download": "Download  ↗",
        "report": "Report a Bug  ↗",
        "offline": "Turn on online access in Preferences > System to download it.",
        "menu": "Frame By Plane & Better Add-ons",
    },
    "it": {
        "not_installed": "Non installato",
        "start": "Inizia",
        "does": "Cosa fa",
        "news": "Novità della {version}",
        "import": "Importa immagini o video…",
        "psd": "Importa PSD…",
        "tutorial": "Tutorial dal vivo",
        "all_news": "Tutte le novità  ↗",
        "download": "Scarica  ↗",
        "report": "Segnala un bug  ↗",
        "offline": "Attiva l'accesso online in Preferenze > Sistema per scaricarlo.",
        "menu": "Frame By Plane e Better Add-on",
    },
}

# Each card: name, title on two lines, glyph and tint of its icon, version its
# news belong to, tagline, what it does, news and, for an add-on released on
# its own, the page its Download button opens. The illustration is
# ``welcome_art/<add-on id>.webp``, on black.
_ADDONS = {
    "frame_by_plane": {
        "name": "Frame By Plane",
        "title": ("Frame", "By Plane"),
        "glyph": "PLANES",
        "tint": (0.04, 0.46, 0.92, 1.0),
        "news_version": "10.1",
        "en": {
            "tagline": "Image sequences, Grease Pencil and 2.5D animation.",
            "does": ("Image and video planes", "60+ image effects", "Multiplane depth"),
            "news": ("68 effects in the Compositor", "Nested plane groups", "Faster playback"),
        },
        "it": {
            "tagline": "Sequenze di immagini, Grease Pencil e animazione 2.5D.",
            "does": ("Piani da immagini e video", "Oltre 60 effetti immagine", "Profondità multiplane"),
            "news": ("68 effetti nel Compositor", "Gruppi di piani annidati", "Riproduzione più veloce"),
        },
    },
    "better_grease_pencil": {
        "name": "Better Grease Pencil",
        "title": ("Better", "Grease Pencil"),
        "glyph": "STROKE",
        "tint": (0.88, 0.47, 0.06, 1.0),
        "news_version": "1.1",
        "en": {
            "tagline": "Shapes, colors and clipping for better drawing.",
            "does": ("Quick Shape", "Shape tools", "Clipping mask"),
            "news": ("Puppet tool", "Alpha next to the color", "Last 10 colors used"),
        },
        "it": {
            "tagline": "Forme, colori e ritaglio per disegnare meglio.",
            "does": ("Quick Shape", "Strumenti forma", "Maschera di ritaglio"),
            "news": ("Strumento Puppet", "Alfa accanto al colore", "Ultimi 10 colori usati"),
        },
    },
    "better_image_editor": {
        "name": "Better Image Editor",
        "title": ("Better", "Image Editor"),
        "glyph": "IMAGE",
        "tint": (0.15, 0.62, 0.32, 1.0),
        "news_version": "1.1",
        "en": {
            "tagline": "Layers, filters and text in the Image Editor.",
            "does": ("Paint layers", "Filters and adjustments", "Pixel selection"),
            "news": ("Normal Map", "Outline and Drop Shadow", "OpenRaster files (.ora)"),
        },
        "it": {
            "tagline": "Livelli, filtri e testo nell'Image Editor.",
            "does": ("Livelli di pittura", "Filtri e regolazioni", "Selezione di pixel"),
            "news": ("Normal Map", "Contorno e Ombra", "File OpenRaster (.ora)"),
        },
    },
    "better_timeline": {
        "name": "Better Timeline",
        "title": ("Better", "Timeline"),
        "glyph": "TIMELINE",
        "tint": (0.58, 0.32, 0.84, 1.0),
        "news_version": "1.1",
        "en": {
            "tagline": "Time tools for every project.",
            "does": ("Scrub Bar in the Viewport", "Linked timelines", "Playback buttons"),
            "news": ("Insert / Remove Frames", "Retime Range"),
        },
        "it": {
            "tagline": "Strumenti per il tempo, in ogni progetto.",
            "does": ("Scrub Bar nel Viewport", "Timeline collegate", "Pulsanti di riproduzione"),
            "news": ("Inserisci / Rimuovi frame", "Riscala intervallo"),
        },
    },
    "grease_pencil_to_music": {
        "name": "Doodle Music",
        "title": ("Doodle", "Music"),
        "glyph": "MUSIC",
        "tint": (0.20, 0.78, 0.35, 1.0),
        "url": "https://github.com/Cre-Pan/Grease-Pencil-to-Music/releases/latest",
        "en": {
            "tagline": "Draw music and let it move your animation.",
            "does": ("Draw and hear", "Node desk", "Geometry Nodes"),
            "news": (),
        },
        "it": {
            "tagline": "Disegna la musica e falle muovere l'animazione.",
            "does": ("Disegna e ascolta", "Scrivania a nodi", "Geometry Nodes"),
            "news": (),
        },
    },
}


def _language() -> str:
    try:
        view = bpy.context.preferences.view
        if not bool(getattr(view, "use_translate_interface", True)):
            return "en"
        locale = str(bpy.app.translations.locale or "")
    except _ERRORS:
        return "en"
    return "it" if locale.startswith("it") else "en"


def _t(key: str) -> str:
    return _TEXT.get(_language(), _TEXT["en"]).get(key) or _TEXT["en"][key]


def _addon_text(addon_id: str) -> dict:
    data = _ADDONS[addon_id]
    return data.get(_language()) or data["en"]


def _online() -> bool:
    try:
        return bool(getattr(bpy.app, "online_access", False))
    except _ERRORS:
        return False


# -----------------------------------------------------------------------------
# Registry shared by every copy in the session


def _registry() -> dict:
    namespace = bpy.app.driver_namespace
    registry = namespace.get(_REGISTRY_KEY)
    if not isinstance(registry, dict):
        registry = namespace[_REGISTRY_KEY] = {}
    registry.setdefault("providers", {})
    registry.setdefault("active", None)
    return registry


def _providers() -> dict:
    return _registry()["providers"]


def _active():
    active = _registry().get("active")
    return active if isinstance(active, dict) else None


def installed_ids(context=None) -> set[str]:
    """Add-ons of the splash that are enabled now, with or without this splash."""
    found = set(_providers())
    try:
        prefs = (context or bpy.context).preferences
        for name in prefs.addons.keys():
            short = str(name).rpartition(".")[2]
            if short in _ADDONS:
                found.add(short)
    except _ERRORS:
        pass
    return found


def _installed_version(addon_id: str) -> str:
    provider = _providers().get(addon_id)
    return str(provider.get("version") or "") if isinstance(provider, dict) else ""


def _leader_api() -> int:
    try:
        return max(int(item.get("api", 0) or 0) for item in _providers().values())
    except ValueError:
        return API


def _pending_ids() -> list[str]:
    pending = []
    for addon_id, provider in tuple(_providers().items()):
        check = provider.get("pending")
        try:
            if callable(check) and check():
                pending.append(addon_id)
        except Exception as exc:  # a stale copy must not break the others
            print(f"[{OWNER}] splash: pending check of {addon_id} failed: {exc}")
    return sorted(pending, key=lambda item: TABS.index(item) if item in TABS else len(TABS))


def _mark_seen(addon_ids) -> None:
    for addon_id in tuple(addon_ids or ()):
        provider = _providers().get(addon_id)
        callback = provider.get("mark_seen") if isinstance(provider, dict) else None
        try:
            if callable(callback):
                callback()
        except Exception as exc:
            print(f"[{OWNER}] splash: could not mark {addon_id} as seen: {exc}")


# -----------------------------------------------------------------------------
# "Seen" state of a Better add-on: a small JSON file in the extension's user
# folder, which survives updates. Frame By Plane passes its own preferences.


def _install_stamp() -> str:
    try:
        stamp = (_addon_root() / "__init__.py").stat().st_mtime_ns
    except OSError:
        stamp = 0
    return f"{OWNER_VERSION}:{stamp}"


def _state_file() -> Path | None:
    try:
        folder = bpy.utils.extension_path_user(OWNER_PACKAGE, path="", create=True)
    except _ERRORS:
        return None
    return Path(folder) / "splash.json" if folder else None


def _file_pending() -> bool:
    path = _state_file()
    if path is None:
        return False
    try:
        seen = json.loads(path.read_text(encoding="utf-8")).get("seen", "")
    except (OSError, ValueError, AttributeError):
        seen = ""
    return str(seen) != _install_stamp()


def _file_mark_seen() -> None:
    path = _state_file()
    if path is None:
        return
    try:
        path.write_text(json.dumps({"seen": _install_stamp()}), encoding="utf-8")
    except OSError as exc:
        print(f"[{OWNER}] splash: could not save its state: {exc}")


# -----------------------------------------------------------------------------
# Motion: the Live Tutorial's tween clock, reduced to what the splash uses.


def _clamp01(value: float) -> float:
    return 0.0 if value <= 0.0 else 1.0 if value >= 1.0 else value


def _ease_out_cubic(t: float) -> float:
    t = _clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def _ease_in_out_cubic(t: float) -> float:
    t = _clamp01(t)
    return 4.0 * t ** 3 if t < 0.5 else 1.0 - (2.0 - 2.0 * t) ** 3 * 0.5


class _Motion:
    __slots__ = ("_values", "_events", "_awake_until")

    def __init__(self) -> None:
        self._values: dict[str, tuple[float, float, float, float]] = {}
        self._events: dict[str, tuple[float, float]] = {}
        self._awake_until = 0.0

    def value(self, key: str, target: float, duration: float, ease=_ease_out_cubic) -> float:
        target = float(target)
        entry = self._values.get(key)
        now = time.monotonic()
        if entry is None:
            self._values[key] = (target, target, 0.0, 0.0)
            return target
        current = self._sample(entry, now, ease)
        if entry[1] != target:
            self._values[key] = (current, target, now, duration)
        return current

    @staticmethod
    def _sample(entry, now: float, ease) -> float:
        start_value, target, start, duration = entry
        if duration <= 0.0 or now >= start + duration:
            return target
        return start_value + (target - start_value) * ease((now - start) / duration)

    def trigger(self, key: str, duration: float, delay: float = 0.0) -> None:
        self._events[key] = (time.monotonic() + max(0.0, delay), max(1e-6, duration))

    def elapsed(self, key: str) -> float | None:
        """Seconds since ``key`` started, ``None`` once it is over."""
        entry = self._events.get(key)
        if entry is None:
            return None
        start, duration = entry
        elapsed = time.monotonic() - start
        if elapsed >= duration:
            del self._events[key]
            return None
        return max(0.0, elapsed)

    def wake(self, seconds: float = 0.15) -> None:
        self._awake_until = max(self._awake_until, time.monotonic() + seconds)

    def busy(self) -> bool:
        now = time.monotonic()
        if now < self._awake_until:
            return True
        if any(now < start + duration for start, duration in self._events.values()):
            return True
        return any(entry[3] > 0.0 and now < entry[2] + entry[3] for entry in self._values.values())


_OPEN_SECONDS = 0.75
_FLIP_SECONDS = 0.55
_HOVER_SECONDS = 0.14
_CLOSE_SECONDS = 0.18
_FRAME_INTERVAL = 1.0 / 60.0


# -----------------------------------------------------------------------------
# Drawing primitives

_SHADER = None
_OPACITY = 1.0
_UNIT_CIRCLES: dict[int, tuple[tuple[float, float], ...]] = {}


def _shader():
    global _SHADER
    if _SHADER is None:
        _SHADER = gpu.shader.from_builtin("UNIFORM_COLOR")
    return _SHADER


class _opacity:
    __slots__ = ("factor", "previous")

    def __init__(self, factor: float) -> None:
        self.factor = _clamp01(float(factor))
        self.previous = 1.0

    def __enter__(self) -> None:
        global _OPACITY
        self.previous = _OPACITY
        _OPACITY = self.previous * self.factor

    def __exit__(self, *_exc) -> None:
        global _OPACITY
        _OPACITY = self.previous


class _translated:
    __slots__ = ("dx", "dy", "_context")

    def __init__(self, dx: float, dy: float) -> None:
        self.dx, self.dy = dx, dy
        self._context = None

    def __enter__(self) -> None:
        if self.dx or self.dy:
            self._context = gpu.matrix.push_pop()
            self._context.__enter__()
            gpu.matrix.translate((self.dx, self.dy))

    def __exit__(self, *exc) -> None:
        if self._context is not None:
            self._context.__exit__(*exc)
            self._context = None


def _faded(color):
    alpha = color[3] if len(color) > 3 else 1.0
    return (color[0], color[1], color[2], alpha * _OPACITY)


def _fill(vertices, color, kind: str = "TRI_FAN") -> None:
    color = _faded(color)
    if color[3] <= 0.002:
        return
    shader = _shader()
    batch = batch_for_shader(shader, kind, {"pos": tuple(vertices)})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _round_rect_points(x, y, w, h, radius, segments: int = 8):
    radius = max(0.0, min(float(radius), float(w) * 0.5, float(h) * 0.5))
    if radius <= 0.0:
        return ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
    points = []
    corners = (
        (x + radius, y + radius, math.pi, math.pi * 1.5),
        (x + w - radius, y + radius, math.pi * 1.5, math.tau),
        (x + w - radius, y + h - radius, 0.0, math.pi * 0.5),
        (x + radius, y + h - radius, math.pi * 0.5, math.pi),
    )
    for cx, cy, start, end in corners:
        for index in range(segments + 1):
            angle = start + (end - start) * (index / segments)
            points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return tuple(points)


def _rect(x, y, w, h, radius, color) -> None:
    """A filled rectangle; a ``radius`` also gives it a soft, antialiased edge."""
    if w <= 0.0 or h <= 0.0:
        return
    if radius < 1.0 or w <= 2.0 or h <= 2.0:
        perimeter = _round_rect_points(x, y, w, h, radius)
        _fill(((x + w * 0.5, y + h * 0.5), *perimeter, perimeter[0]), color)
        return
    inner = _round_rect_points(x + 0.5, y + 0.5, w - 1.0, h - 1.0, radius - 0.4)
    outer = _round_rect_points(x - 0.5, y - 0.5, w + 1.0, h + 1.0, radius + 0.5)
    _fill(((x + w * 0.5, y + h * 0.5), *inner, inner[0]), color)
    color = _faded(color)
    if color[3] <= 0.002:
        return
    clear = (*color[:3], 0.0)
    vertices, colors = [], []
    for a, b in zip((*inner, inner[0]), (*outer, outer[0]), strict=True):
        vertices += (a, b)
        colors += (color, clear)
    shader = gpu.shader.from_builtin("SMOOTH_COLOR")
    batch = batch_for_shader(shader, "TRI_STRIP", {"pos": vertices, "color": colors})
    shader.bind()
    batch.draw(shader)


def _unit_circle(segments: int):
    cached = _UNIT_CIRCLES.get(segments)
    if cached is None:
        cached = tuple(
            (math.cos(math.tau * index / segments), math.sin(math.tau * index / segments))
            for index in range(segments + 1)
        )
        _UNIT_CIRCLES[segments] = cached
    return cached


def _circle(cx, cy, radius, color, segments: int = 24) -> None:
    if radius > 0.0:
        _fill(((cx, cy), *((cx + c * radius, cy + s * radius) for c, s in _unit_circle(segments))), color)


def _segment(x1, y1, x2, y2, width, color) -> None:
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length * width * 0.5, dx / length * width * 0.5
    _fill(((x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)), color)


def _font(size: int) -> None:
    blf.size(0, max(6, int(size)))


def _text_width(text: str, size: int) -> float:
    _font(size)
    return blf.dimensions(0, str(text or ""))[0]


def _text(text, x, y, size, color, *, align: str = "LEFT") -> float:
    value = str(text or "")
    _font(size)
    width = blf.dimensions(0, value)[0]
    if align == "CENTER":
        x -= width * 0.5
    elif align == "RIGHT":
        x -= width
    blf.color(0, *_faded(color))
    blf.position(0, x, y, 0)
    blf.draw(0, value)
    gpu.state.blend_set("ALPHA")  # drawing text turns blending off
    return width


def _ellipsize(text: str, max_width: float, size: int) -> str:
    value = " ".join(str(text or "").split())
    if not value or _text_width(value, size) <= max_width:
        return value
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _text_width(value[:mid].rstrip() + "…", size) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo].rstrip() + "…"


def _wrap(text: str, max_width: float, size: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in str(text or "").split():
        candidate = f"{current} {word}".strip()
        if not current or _text_width(candidate, size) <= max_width:
            current = candidate
            continue
        lines.append(current)
        current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _ellipsize(lines[-1] + " …", max_width, size)
    return lines


# -----------------------------------------------------------------------------
# Palette, built on Blender's menu colour


def _mix(a, b, factor: float, *, alpha: float | None = None):
    t = _clamp01(float(factor))
    rgb = tuple(float(a[index]) * (1.0 - t) + float(b[index]) * t for index in range(3))
    return (*rgb, float(alpha if alpha is not None else a[3]))


def _luminance(color) -> float:
    def linear(component: float) -> float:
        value = max(0.0, min(1.0, float(component)))
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(component) for component in color[:3])
    return red * 0.2126 + green * 0.7152 + blue * 0.0722


def _contrast(foreground, background, minimum: float):
    def ratio(a, b):
        lighter, darker = max(_luminance(a), _luminance(b)), min(_luminance(a), _luminance(b))
        return (lighter + 0.05) / (darker + 0.05)

    if ratio(foreground, background) >= minimum:
        return tuple(foreground)
    light = (0.96, 0.96, 0.96, foreground[3])
    dark = (0.035, 0.035, 0.035, foreground[3])
    return light if ratio(light, background) >= ratio(dark, background) else dark


def _palette(context) -> dict:
    surface = (0.11, 0.11, 0.11, 1.0)
    try:
        inner = tuple(context.preferences.themes[0].user_interface.wcol_menu.inner)
        surface = (float(inner[0]), float(inner[1]), float(inner[2]), 1.0)
    except _ERRORS + (IndexError,):
        pass
    if _luminance(surface) > 0.18:
        surface = (0.15, 0.15, 0.16, 1.0)
    white, black = (1.0, 1.0, 1.0, 1.0), (0.0, 0.0, 0.0, 1.0)
    base = _mix(surface, black, 0.40, alpha=1.0)
    palette = {
        "base": base,
        "tab": _mix(surface, black, 0.12, alpha=1.0),
        "button": _mix(surface, white, 0.05, alpha=1.0),
        "button_hover": _mix(surface, white, 0.16, alpha=1.0),
        "accent": (0.28, 0.45, 0.70, 1.0),
        "accent_hover": (0.34, 0.53, 0.80, 1.0),
        "gold": _GOLD,
    }
    palette["text"] = _contrast((0.92, 0.92, 0.92, 1.0), base, 7.0)
    palette["secondary"] = _contrast(_mix(palette["text"], base, 0.35, alpha=1.0), base, 4.5)
    palette["tertiary"] = _contrast(_mix(palette["text"], base, 0.45, alpha=1.0), base, 3.0)
    return palette


# -----------------------------------------------------------------------------
# Icons: white glyphs on tinted rounded tiles, like the tutorial's app icons.


def _glyph(kind: str, x: float, y: float, s: float, color, background=None) -> None:
    if kind == "PLANES":
        # Three planes stacked in depth: the multiplane idea. Each one is cut
        # out of the tile colour so the edges between them stay readable.
        gap = max(1.0, s * 0.035)
        for index, alpha in enumerate((0.55, 0.78, 1.0)):
            off = index * s * 0.14
            px, py, pw, ph = x + s * 0.14 + off, y + s * 0.42 - off, s * 0.46, s * 0.34
            if background is not None and index:
                _rect(px - gap, py - gap, pw + gap * 2.0, ph + gap * 2.0, s * 0.08, background)
            _rect(px, py, pw, ph, s * 0.06, _mix(background or color, color, alpha, alpha=color[3]))
    elif kind == "STROKE":
        # A brush stroke that swells with pressure, ending in a dot.
        steps = 18
        for index in range(steps + 1):
            t = index / steps
            px = x + s * (0.16 + 0.62 * t)
            py = y + s * (0.38 + 0.2 * math.sin(t * math.tau * 0.85))
            _circle(px, py, s * (0.035 + 0.05 * math.sin(math.pi * t)), color, 12)
        _circle(x + s * 0.8, y + s * 0.7, s * 0.07, color, 16)
    elif kind == "IMAGE":
        # A framed picture: border, mountains and a sun.
        b = s * 0.06
        fx, fy, fw, fh = x + s * 0.16, y + s * 0.22, s * 0.68, s * 0.56
        for rx, ry, rw, rh in ((fx, fy, fw, b), (fx, fy + fh - b, fw, b), (fx, fy, b, fh), (fx + fw - b, fy, b, fh)):
            _rect(rx, ry, rw, rh, 0.0, color)
        _fill(((fx + b, fy + b), (fx + fw * 0.48, fy + fh * 0.62), (fx + fw * 0.74, fy + b)), color, "TRIS")
        _fill(((fx + fw * 0.45, fy + b), (fx + fw * 0.7, fy + fh * 0.42), (fx + fw - b, fy + b)), color, "TRIS")
        _circle(fx + fw * 0.72, fy + fh * 0.7, s * 0.06, color, 16)
    elif kind == "TIMELINE":
        # A track with keyframe diamonds and the playhead.
        cy = y + s * 0.4
        _rect(x + s * 0.12, cy - s * 0.025, s * 0.76, s * 0.05, s * 0.025, color)
        for fx in (0.24, 0.5, 0.76):
            cx, r = x + s * fx, s * 0.075
            _fill(((cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)), color)
        px = x + s * 0.62
        _rect(px - s * 0.025, y + s * 0.2, s * 0.05, s * 0.5, 0.0, color)
        _rect(px - s * 0.09, y + s * 0.66, s * 0.18, s * 0.13, s * 0.03, color)
    elif kind == "MUSIC":
        # Two eighth notes under one beam.
        for cx in (0.3, 0.66):
            hx, hy = x + s * cx, y + s * 0.3
            _circle(hx, hy, s * 0.1, color, 20)
            _rect(hx + s * 0.065, hy, s * 0.05, s * 0.44, 0.0, color)
        _fill(((x + s * 0.365, y + s * 0.74), (x + s * 0.775, y + s * 0.8),
               (x + s * 0.775, y + s * 0.68), (x + s * 0.365, y + s * 0.62)), color)


def _icon_tile(addon_id: str, x: float, y: float, size: float, palette, tint=None) -> None:
    data = _ADDONS[addon_id]
    fill = tint or (*data["tint"][:3], 1.0)
    _rect(x, y, size, size, size * 0.26, fill)
    _glyph(data["glyph"], x, y, size, _contrast((1.0, 1.0, 1.0, 1.0), fill, 3.0), fill)


# -----------------------------------------------------------------------------
# Illustrations: read when the splash opens, uploaded at the first draw and
# dropped with it. No Image datablock is made, so the user's file stays clean.


def _load_art() -> dict:
    art = {}
    folder = Path(__file__).resolve().parent / "welcome_art"
    for addon_id in TABS:
        path = folder / f"{addon_id}.webp"
        if not path.is_file():
            continue
        try:
            import imbuf
            import numpy

            picture = imbuf.load(str(path))
            width, height = picture.size
            with picture.with_buffer() as buffer:
                pixels = numpy.array(buffer, dtype=numpy.float32).ravel() / 255.0
            picture.free()
            if len(pixels) == width * height * 4:
                art[addon_id] = (width, height, pixels)
        except (ImportError, *_ERRORS) as exc:
            print(f"[{OWNER}] splash: could not read {path.name}: {exc}")
    return art


def _art_texture(state, addon_id: str):
    texture = state.textures.get(addon_id)
    if texture is None and addon_id in state.art:
        width, height, pixels = state.art.pop(addon_id)
        texture = gpu.types.GPUTexture(
            (width, height), format="RGBA16F", data=gpu.types.Buffer("FLOAT", len(pixels), pixels))
        state.textures[addon_id] = texture
    return texture


def _picture(texture, x, y, w, h) -> None:
    shader = gpu.shader.from_builtin("IMAGE_COLOR")
    batch = batch_for_shader(shader, "TRI_FAN", {
        "pos": ((x, y), (x + w, y), (x + w, y + h), (x, y + h)),
        "texCoord": ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)),
    })
    shader.bind()
    shader.uniform_sampler("image", texture)
    shader.uniform_float("color", (1.0, 1.0, 1.0, _OPACITY))
    batch.draw(shader)


# -----------------------------------------------------------------------------
# The deck: one card per add-on. The cards behind peek out above the front one
# with their name. Flipping slides the front card away and to the back.

_CARD_W, _CARD_H = 800.0, 478.0
_TAB_H, _ART_H = 32.0, 270.0
_DEPTH_SCALE = 0.045
_GOLD = (0.96, 0.71, 0.24, 1.0)


def _peek(depth: float) -> float:
    """How far (unscaled) the top of a card at ``depth`` rises above the front one."""
    return _TAB_H * (depth - _DEPTH_SCALE * 0.5 * depth * (depth + 1.0))


_DECK_H = _CARD_H + _peek(len(TABS) - 1.0)


class _State:
    def __init__(self, tab: str, pending, art=None) -> None:
        self.position = TABS.index(tab) if tab in TABS else 0
        self.pending = set(pending or ())
        self.hover = ""
        self.hitboxes: dict[str, tuple[float, float, float, float]] = {}
        self.motion = _Motion()
        self.closing = False
        self.art = dict(art or {})
        self.textures: dict = {}
        self.flip_seconds = _FLIP_SECONDS
        self.motion.trigger("open", _OPEN_SECONDS)

    @property
    def tab(self) -> str:
        return TABS[self.position % len(TABS)]

    def step(self, amount: int) -> None:
        """Flip ``amount`` cards forward, or back when negative."""
        if amount:
            self.position += amount
            self.flip_seconds = _FLIP_SECONDS + 0.12 * (abs(amount) - 1)

    def set_tab(self, tab: str) -> None:
        if tab in TABS:
            count = len(TABS)
            forward = (TABS.index(tab) - self.position) % count
            self.step(forward if forward <= count // 2 else forward - count)


def _ui_scale(context) -> float:
    try:
        return max(0.25, float(context.preferences.system.dpi) / 72.0)
    except _ERRORS:
        return 1.0


def _hover(state: _State, key: str) -> float:
    return state.motion.value("hover:" + key, 1.0 if state.hover == key else 0.0, _HOVER_SECONDS)


def _covered(context, region) -> tuple[float, float]:
    """Height of the region hidden by the editor's headers, at its bottom and top."""
    bottom = top = 0.0
    for item in getattr(context.area, "regions", ()):
        if item.type not in {"HEADER", "TOOL_HEADER"} or item.height <= 1:
            continue
        low, high = item.y - region.y, item.y + item.height - region.y
        if high <= 0 or low >= region.height:
            continue  # beside the region, not over it
        if low + high < region.height:
            bottom = max(bottom, float(high))
        else:
            top = max(top, float(region.height - low))
    return bottom, top


def _compute_layout(context, region) -> dict:
    region_w, region_h = max(1.0, float(region.width)), max(1.0, float(region.height))
    bottom, covered_top = _covered(context, region)
    free_h = max(1.0, region_h - bottom - covered_top)
    # Small editors shrink the whole deck instead of cutting it.
    scale = min(_ui_scale(context), (region_w - 24.0) / _CARD_W, (free_h - 24.0) / _DECK_H)
    scale = max(0.4, scale)
    return {
        "scale": scale, "w": _CARD_W * scale, "h": _CARD_H * scale,
        "cx": region_w * 0.5, "top": bottom + (free_h - _DECK_H * scale) * 0.5 + _CARD_H * scale,
        "region_w": region_w, "region_h": region_h,
        "heading": max(12, round(38 * scale)), "body": max(6, round(13 * scale)),
        "small": max(6, round(12 * scale)),
    }


class _placed:
    """Draw a card in its own space: origin at the middle of its top edge."""

    __slots__ = ("x", "y", "scale", "angle", "_context")

    def __init__(self, x, y, scale=1.0, angle=0.0) -> None:
        self.x, self.y, self.scale, self.angle = x, y, scale, angle
        self._context = None

    def __enter__(self) -> None:
        self._context = gpu.matrix.push_pop()
        self._context.__enter__()
        gpu.matrix.translate((self.x, self.y))
        if self.angle:
            gpu.matrix.multiply_matrix(Matrix.Rotation(self.angle, 4, "Z"))
        if self.scale != 1.0:
            gpu.matrix.scale((self.scale, self.scale))

    def __exit__(self, *exc) -> None:
        self._context.__exit__(*exc)


def _button(state, layout, key, rect, label, *, fill=None, hover_fill, color, align="LEFT") -> None:
    """A clickable row; ``rect`` is in card space, its hitbox in the region's."""
    scale = layout["scale"]
    hover = _hover(state, key)
    if layout["live"]:
        state.hitboxes[key] = (rect[0] + layout["cx"], rect[1] + layout["top"], rect[2], rect[3])
    if fill is not None:
        _rect(*rect, 5.0 * scale, _mix(fill, hover_fill, hover))
    elif hover > 0.0:
        _rect(*rect, 5.0 * scale, (*hover_fill[:3], hover))
    size = layout["body"]
    x = rect[0] + (rect[2] * 0.5 if align == "CENTER" else 10.0 * scale)
    _text(_ellipsize(label, rect[2] - 16.0 * scale, size), x, rect[1] + rect[3] * 0.5 - size * 0.36, size, color,
          align=align)


def _draw_tab(layout, palette, addon_id, installed, *, front: bool) -> None:
    scale = layout["scale"]
    x, tab_h, size = -layout["w"] * 0.5, _TAB_H * scale, layout["body"]
    tile = 18.0 * scale
    _icon_tile(addon_id, x + 14.0 * scale, -tab_h + (tab_h - tile) * 0.5, tile, palette)
    base = -tab_h * 0.5 - size * 0.36
    cursor = x + 41.0 * scale
    cursor += _text(_ADDONS[addon_id]["name"], cursor, base, size, palette["text"]) + 10.0 * scale
    note = _installed_version(addon_id) if front and addon_id in installed else ""
    if addon_id not in installed:
        note = _t("not_installed")
    _text(note, cursor, base, layout["small"], palette["tertiary"])


def _draw_content(state, layout, palette, addon_id, installed) -> None:
    scale = layout["scale"]
    data, text = _ADDONS[addon_id], _addon_text(addon_id)
    x, w = -layout["w"] * 0.5, layout["w"]
    pad = 28.0 * scale
    # Illustration on black, with the title over it.
    art_h = _ART_H * scale
    art_y = -_TAB_H * scale - art_h
    _rect(x, art_y, w, art_h, 1.0, (0.0, 0.0, 0.0, 1.0))
    texture = _art_texture(state, addon_id)
    if texture is not None:
        picture_w = art_h * texture.width / max(1, texture.height)
        _picture(texture, x + w - picture_w, art_y, picture_w, art_h)
    white, soft = (1.0, 1.0, 1.0, 1.0), (0.74, 0.74, 0.74, 1.0)
    lines = _wrap(text["tagline"], 270.0 * scale, layout["body"], 3)
    y = art_y + 28.0 * scale + (len(lines) - 1) * 19.0 * scale
    line_y = y
    for line in lines:
        _text(line, x + pad, line_y, layout["body"], soft)
        line_y -= 19.0 * scale
    y += 28.0 * scale
    for line in reversed(data["title"]):
        # Blender has no bold for the interface font: two passes thicken it.
        for shift in (0.0, 0.8 * scale):
            _text(line, x + pad + shift, y, layout["heading"], white)
        y += layout["heading"] * 1.04

    # Two columns: what to do (or what it does) and the news.
    row_h = 28.0 * scale
    top = art_y - 30.0 * scale
    is_installed = addon_id in installed
    left, middle = x + pad, x + pad + 276.0 * scale
    is_home = addon_id == "frame_by_plane" and is_installed
    _text(_t("start" if is_home else "does"), left, top, layout["small"], palette["secondary"])
    first = top - 11.0 * scale - row_h
    if is_home:
        actions = [(key, _t(key)) for key, idname in _ACTIONS if _operator_exists(idname)]
        for index, (key, label) in enumerate(actions):
            _button(state, layout, key, (left - 10.0 * scale, first - index * row_h, 256.0 * scale, row_h), label,
                    fill=palette["button"] if index == 0 else None, hover_fill=palette["button_hover"],
                    color=palette["text"])
    else:
        for index, label in enumerate(text["does"]):
            _text(label, left, first - index * row_h + row_h * 0.5 - layout["body"] * 0.36, layout["body"],
                  palette["text"])
    if is_installed:
        news = text["news"]
        if news:
            _text(_t("news").format(version=data["news_version"]), middle, top, layout["small"], palette["secondary"])
        for index, label in enumerate(news):
            _text(label, middle, first - index * row_h + row_h * 0.5 - layout["body"] * 0.36, layout["body"],
                  palette["text"])
        if is_home and _online():
            _button(state, layout, "all_news", (middle - 10.0 * scale, first - len(news) * row_h, 190.0 * scale, row_h),
                    _t("all_news"), hover_fill=palette["button_hover"], color=palette["gold"])
        if _online():
            label = _t("report")
            width = _text_width(label, layout["body"]) + 20.0 * scale
            _button(state, layout, "report", (x + w - pad + 10.0 * scale - width, top - row_h * 0.35, width, row_h), label,
                    hover_fill=palette["button_hover"], color=palette["secondary"])
    else:
        _text(_t("not_installed"), middle, top, layout["small"], palette["secondary"])
        if _online():
            label = _t("download")
            width = _text_width(label, layout["body"]) + 36.0 * scale
            _button(state, layout, "download", (middle, first - 6.0 * scale, width, 32.0 * scale), label,
                    fill=palette["accent"], hover_fill=palette["accent_hover"], color=(1.0, 1.0, 1.0, 1.0), align="CENTER")
        else:
            line_y = first + row_h * 0.5 - layout["body"] * 0.36
            for line in _wrap(_t("offline"), 210.0 * scale, layout["body"], 4):
                _text(line, middle, line_y, layout["body"], palette["text"])
                line_y -= 19.0 * scale


def _draw_one(state, layout, palette, addon_id, installed, *, depth=0.0, away=0.0, opacity=1.0, rise=1.0,
              content=True) -> None:
    """One card at ``depth`` in the deck, or leaving it (``away`` 0 to 1)."""
    scale = layout["scale"]
    w, h, radius = layout["w"], layout["h"], 10.0 * scale
    lift = 5.0 * scale * _hover(state, f"tab:{addon_id}") if depth > 0.5 else 0.0
    placed = _placed(
        layout["cx"] - 430.0 * scale * away,
        layout["top"] + _peek(depth) * scale * rise - 50.0 * scale * away + lift,
        1.0 - _DEPTH_SCALE * depth, math.radians(9.0) * away,
    )
    with _opacity(opacity), placed:
        for spread, alpha in ((14.0, 0.05), (8.0, 0.07), (4.0, 0.10), (1.0, 0.35)):
            grow = spread * scale
            _rect(-w * 0.5 - grow, -h - grow * 1.3, w + grow * 2.0, h + grow * 2.0, radius + grow, (0.0, 0.0, 0.0, alpha))
        _rect(-w * 0.5, -h, w, h, radius, palette["tab"])
        if content:
            foot = h - (_TAB_H + _ART_H) * scale
            _rect(-w * 0.5, -h, w, foot, radius, palette["base"])
            _rect(-w * 0.5, -h + foot - radius * 2.0, w, radius * 2.0, 1.0, palette["base"])
            _draw_content(state, layout, palette, addon_id, installed)
        _draw_tab(layout, palette, addon_id, installed, front=depth < 0.5)
        shade = min(0.5, depth * 0.13) * (1.0 - 0.5 * _hover(state, f"tab:{addon_id}"))
        if shade > 0.0:
            _rect(-w * 0.5, -h, w, h, radius, (0.0, 0.0, 0.0, shade))


def _draw_controls(state, layout, palette) -> None:
    """The close button and the arrows: they stay in place while cards move."""
    scale = layout["scale"]
    right, top = layout["cx"] + layout["w"] * 0.5, layout["top"]

    def control(key, cx, cy, radius, symbol, fill) -> None:
        hover = _hover(state, key)
        state.hitboxes[key] = (cx - radius, cy - radius, radius * 2.0, radius * 2.0)
        size = radius * 2.0
        _rect(cx - radius, cy - radius, size, size, radius, _mix(fill, palette["button_hover"], hover))
        color = _mix(palette["secondary"], palette["text"], hover) if key == "x" else palette["text"]
        arm = radius * 0.34
        if symbol == "x":
            strokes = (((-arm, -arm), (arm, arm)), ((-arm, arm), (arm, -arm)))
        else:
            side = -1.0 if symbol == "<" else 1.0
            strokes = (((-arm * 0.5 * side, arm), (arm * 0.5 * side, 0.0)), ((arm * 0.5 * side, 0.0), (-arm * 0.5 * side, -arm)))
        for (x1, y1), (x2, y2) in strokes:
            _segment(cx + x1, cy + y1, cx + x2, cy + y2, max(1.4, 1.7 * scale), color)

    control("x", right - 18.0 * scale, top - _TAB_H * 0.5 * scale, 11.0 * scale, "x", palette["button"])
    y = top - layout["h"] + 34.0 * scale
    control("next", right - 44.0 * scale, y, 16.0 * scale, ">", palette["button"])
    control("previous", right - 124.0 * scale, y, 16.0 * scale, "<", palette["button"])
    _text(f"{state.position % len(TABS) + 1} / {len(TABS)}", right - 84.0 * scale, y - layout["body"] * 0.36,
          layout["body"], palette["secondary"], align="CENTER")


def _draw_card(context, region, state: _State) -> None:
    layout = _compute_layout(context, region)
    state.hitboxes.clear()
    installed = installed_ids(context)
    palette = _palette(context)
    count = len(TABS)
    opened = state.motion.elapsed("open")
    appear = _ease_out_cubic(opened / 0.3) if opened is not None else 1.0
    if state.closing:
        closing = state.motion.elapsed("close")
        appear = 1.0 - _ease_out_cubic(closing / _CLOSE_SECONDS) if closing is not None else 0.0
    position = state.motion.value("deck", state.position, state.flip_seconds, _ease_in_out_cubic)
    front = math.floor(position + 1e-4)
    away = max(0.0, position - front)
    if away < 1e-3:
        away = 0.0
    layout["live"] = away == 0.0
    gpu.state.blend_set("ALPHA")
    try:
        with _opacity(appear):
            _rect(0.0, 0.0, layout["region_w"], layout["region_h"], 0.0, (0.0, 0.0, 0.0, 0.45))
        with _opacity(appear), _translated(0.0, (appear - 1.0) * 14.0 * layout["scale"]):
            # The controls come first in the hitboxes, so they win the click.
            _reserve = ("x", "next", "previous")
            for key in _reserve:
                state.hitboxes[key] = (0.0, 0.0, -1.0, -1.0)

            def rise(depth: float) -> float:
                # The deck opens like a fan: the cards behind rise one by one.
                return 1.0 if opened is None else _ease_out_cubic(_clamp01((opened - 0.12 - 0.05 * depth) / 0.35))

            if away:
                # The front card on its way to the back shows up there already.
                _draw_one(state, layout, palette, TABS[front % count], installed, depth=count - away, opacity=away,
                          content=False)
            for depth in range(count - 1, 0, -1):
                _draw_one(state, layout, palette, TABS[(front + depth) % count], installed, depth=depth - away,
                          rise=rise(depth), content=bool(away) and depth == 1)
            _draw_one(state, layout, palette, TABS[front % count], installed, away=away,
                      opacity=1.0 - _clamp01((away - 0.35) / 0.5))
            _draw_controls(state, layout, palette)
        left, top = layout["cx"] - layout["w"] * 0.5, layout["top"]
        state.hitboxes["card"] = (left, top - layout["h"], layout["w"], layout["h"])
        if layout["live"]:
            for depth in range(1, count):
                scale = 1.0 - _DEPTH_SCALE * depth
                width, height = layout["w"] * scale, _TAB_H * layout["scale"] * scale
                state.hitboxes[f"tab:{TABS[(front + depth) % count]}"] = (
                    layout["cx"] - width * 0.5, top + _peek(depth) * layout["scale"] - height, width, height)
    finally:
        gpu.state.blend_set("NONE")


# Actions of the Frame By Plane card, with the operator each one opens.
_ACTIONS = (
    ("import", "fbp.import_sequence"),
    ("psd", "fbp.import_psd"),
    ("tutorial", "fbp.live_tutorial"),
)


def _operator_exists(idname: str) -> bool:
    try:
        category, name = idname.split(".", 1)
        getattr(getattr(bpy.ops, category), name).get_rna_type()
        return True
    except (AttributeError, KeyError, ValueError, RuntimeError):
        return False


# -----------------------------------------------------------------------------
# Where the card goes

_SPACES = {
    "VIEW_3D": "SpaceView3D",
    "IMAGE_EDITOR": "SpaceImageEditor",
    "NODE_EDITOR": "SpaceNodeEditor",
    "SEQUENCE_EDITOR": "SpaceSequenceEditor",
    "DOPESHEET_EDITOR": "SpaceDopeSheetEditor",
    "GRAPH_EDITOR": "SpaceGraphEditor",
    "CLIP_EDITOR": "SpaceClipEditor",
    "PROPERTIES": "SpaceProperties",
    "OUTLINER": "SpaceOutliner",
    "TEXT_EDITOR": "SpaceTextEditor",
    "NLA_EDITOR": "SpaceNLA",
    "FILE_BROWSER": "SpaceFileBrowser",
}


def _preferences_open() -> bool:
    try:
        for window in tuple(bpy.context.window_manager.windows):
            for area in tuple(window.screen.areas):
                if area.type == "PREFERENCES":
                    return True
    except _ERRORS:
        return True
    return False


def _target(context):
    """``(window, area, region)``: the largest editor of the first usable window."""
    windows = []
    window = getattr(context, "window", None)
    if window is not None:
        windows.append(window)
    try:
        windows.extend(item for item in context.window_manager.windows if item != window)
    except _ERRORS:
        pass
    for window in windows:
        try:
            areas = [area for area in window.screen.areas if area.type in _SPACES]
        except _ERRORS:
            continue
        if not areas:
            continue
        # A 3D View or an Image Editor is preferred when it is large enough.
        largest = max(area.width * area.height for area in areas)
        preferred = [area for area in areas if area.type in {"VIEW_3D", "IMAGE_EDITOR"}
                     and area.width * area.height >= largest * 0.45]
        area = max(preferred or areas, key=lambda item: item.width * item.height)
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        if region is not None:
            return window, area, region
    return None


def _resolve(window_ptr: int, area_ptr: int):
    try:
        for window in bpy.context.window_manager.windows:
            if window.as_pointer() != window_ptr:
                continue
            for area in window.screen.areas:
                if area.as_pointer() == area_ptr:
                    region = next((item for item in area.regions if item.type == "WINDOW"), None)
                    return window, area, region
    except _ERRORS:
        pass
    return None


# -----------------------------------------------------------------------------
# Operators (one set per add-on: Blender identifiers must be unique)

_ID = OWNER.lower()
SPLASH_IDNAME = f"{_ID}.welcome_splash"
_OPERATOR: object | None = None


def _inside(rect, x, y) -> bool:
    return rect[0] <= x <= rect[0] + rect[2] and rect[1] <= y <= rect[1] + rect[3]


def _draw_callback(operator) -> None:
    try:
        area = bpy.context.area
        region = bpy.context.region
        if area is None or region is None or region.type != "WINDOW" or area.as_pointer() != operator.area_ptr:
            return
        _draw_card(bpy.context, region, operator.state)
    except Exception as exc:  # a draw error must not spam every redraw
        if not getattr(operator, "draw_failed", False):
            operator.draw_failed = True
            print(f"[{OWNER}] splash draw failed: {exc}")


class _SplashModal:
    """Body of the modal operator; the class itself is made in ``_classes``."""

    bl_label = "Welcome"
    bl_description = "Show Frame By Plane and the Better add-ons: what each one does and where to get it"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        global _OPERATOR
        del event
        tab = str(self.tab or "")
        active = _active()
        if active is not None:
            # Only one splash: switch the open one to the requested tab.
            try:
                active["show"](tab or None, tuple(_pending_ids()))
            except Exception:
                _registry()["active"] = None
            else:
                return {"FINISHED"}
        target = _target(context)
        if target is None or blf is None:
            return {"CANCELLED"}
        window, area, region = target
        pending = tuple(_pending_ids()) if self.auto else ()
        if not tab:
            tab = pending[0] if pending else (OWNER if OWNER in TABS else TABS[0])
        self.state = _State(tab, pending, _load_art())
        self.window_ptr = window.as_pointer()
        self.area_ptr = area.as_pointer()
        self.draw_failed = False
        self.pan = self.pan_time = self.scroll_time = 0.0
        self.frame_timer = None
        self.window = window
        space = getattr(bpy.types, _SPACES.get(area.type, ""), None)
        if space is None:
            return {"CANCELLED"}
        self.space = space
        self.handle = space.draw_handler_add(_draw_callback, (self,), "WINDOW", "POST_PIXEL")
        context.window_manager.modal_handler_add(self)
        _OPERATOR = self
        _registry()["active"] = {"owner": OWNER, "api": API, "show": self._show, "close": self._close_now}
        self._refresh()
        return {"RUNNING_MODAL"}

    # -- called by other copies through the registry --------------------
    def _show(self, tab, pending=()) -> None:
        if tab:
            self.state.set_tab(tab)
        self.state.pending.update(pending or ())
        self._refresh()

    def _close_now(self) -> None:
        self._finish(None)

    # -- frame clock ------------------------------------------------------
    def _tag(self) -> None:
        resolved = _resolve(self.window_ptr, self.area_ptr)
        if resolved is not None:
            try:
                resolved[1].tag_redraw()
            except _ERRORS:
                pass

    def _refresh(self) -> None:
        self._tag()
        self.state.motion.wake()
        if self.frame_timer is None and self.window is not None:
            try:
                self.frame_timer = bpy.context.window_manager.event_timer_add(_FRAME_INTERVAL, window=self.window)
            except _ERRORS:
                self.frame_timer = None

    def _stop_frames(self) -> None:
        if self.frame_timer is not None:
            try:
                bpy.context.window_manager.event_timer_remove(self.frame_timer)
            except _ERRORS:
                pass
            self.frame_timer = None

    def _finish(self, context) -> None:
        global _OPERATOR
        del context
        if getattr(self, "handle", None) is not None:
            try:
                self.space.draw_handler_remove(self.handle, "WINDOW")
            except _ERRORS:
                pass
            self.handle = None
        self._stop_frames()
        self._tag()
        self.window = None
        self.state.art.clear()
        self.state.textures.clear()
        registry = _registry()
        active = registry.get("active")
        if isinstance(active, dict) and active.get("owner") == OWNER:
            registry["active"] = None
        if _OPERATOR is self:
            _OPERATOR = None
        pending, self.state.pending = tuple(self.state.pending), set()
        _mark_seen(pending)

    def _start_close(self) -> None:
        if self.state.closing:
            return
        self.state.closing = True
        self.state.motion.trigger("close", _CLOSE_SECONDS)
        self._refresh()

    def cancel(self, context) -> None:
        self._finish(context)

    def _run(self, key: str) -> None:
        state = self.state
        if key.startswith("tab:"):
            state.set_tab(key[4:])
        elif key in {"next", "previous"}:
            state.step(1 if key == "next" else -1)
        elif key == "x":
            self._start_close()
        elif key == "download":
            _open_url(_ADDONS.get(state.tab, {}).get("url") or RELEASES_URL)
        elif key == "all_news":
            _open_url(EXTENSIONS_URL)
        elif key == "report":
            _open_url(SUPPORT_URL)
        elif key in dict(_ACTIONS):
            self._start_close()
            idname = dict(_ACTIONS)[key]
            try:
                bpy.app.timers.register(lambda: _open_operator(idname), first_interval=_CLOSE_SECONDS + 0.05)
            except _ERRORS:
                pass
        self._refresh()

    def _scroll(self, event) -> None:
        """One card per wheel notch or trackpad swipe, not one per event."""
        now = time.monotonic()
        if event.type == "TRACKPADPAN":
            if now - self.pan_time > 0.25:
                self.pan = 0.0
            self.pan_time = now
            dx, dy = event.mouse_prev_x - event.mouse_x, event.mouse_y - event.mouse_prev_y
            self.pan += dx if abs(dx) > abs(dy) else dy
            if abs(self.pan) < 40.0:
                return
            step, pause = (1 if self.pan > 0.0 else -1), 0.45
            self.pan = 0.0
        else:
            step, pause = (1 if event.type == "WHEELDOWNMOUSE" else -1), 0.15
        if now - self.scroll_time < pause:
            return
        self.scroll_time = now
        self.state.step(step)
        self._refresh()

    def modal(self, context, event):
        if getattr(self, "handle", None) is None:
            return {"FINISHED"}
        resolved = _resolve(self.window_ptr, self.area_ptr)
        if resolved is None or resolved[2] is None:
            self._finish(context)
            return {"FINISHED"}
        _window, _area, region = resolved
        state = self.state
        if event.type == "TIMER":
            if state.closing and state.motion.elapsed("close") is None:
                self._finish(context)
                return {"FINISHED"}
            if self.frame_timer is not None:
                if not state.motion.busy():
                    self._stop_frames()
                self._tag()  # also after the last step, to draw the cards at rest
            return {"PASS_THROUGH"}
        if state.closing:
            return {"RUNNING_MODAL"}
        mx, my = event.mouse_x - region.x, event.mouse_y - region.y
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            hover = ""
            for key, rect in state.hitboxes.items():
                if key != "card" and _inside(rect, mx, my):
                    hover = key
                    break
            if hover != state.hover:
                state.hover = hover
                self._refresh()
            return {"PASS_THROUGH"}
        if event.type in {"WINDOW_DEACTIVATE", "TIMER_REPORT", "NDOF_MOTION"}:
            return {"PASS_THROUGH"}
        if event.value == "PRESS" and event.type in {"ESC", "RET", "NUMPAD_ENTER", "SPACE"}:
            self._start_close()
            return {"RUNNING_MODAL"}
        if event.value == "PRESS" and event.type in {"LEFT_ARROW", "RIGHT_ARROW", "TAB"}:
            step = -1 if event.type == "LEFT_ARROW" or (event.type == "TAB" and event.shift) else 1
            state.step(step)
            self._refresh()
            return {"RUNNING_MODAL"}
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE", "TRACKPADPAN"}:
            self._scroll(event)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            for key, rect in tuple(state.hitboxes.items()):
                if key != "card" and _inside(rect, mx, my):
                    self._run(key)
                    break
            else:
                card = state.hitboxes.get("card")
                if card is None or not _inside(card, mx, my):
                    self._start_close()
            return {"RUNNING_MODAL"}
        # Everything else stays with the splash while it is open.
        return {"RUNNING_MODAL"}


def _open_url(url: str) -> None:
    try:
        bpy.ops.wm.url_open(url=url)
    except _ERRORS as exc:
        print(f"[{OWNER}] could not open {url}: {exc}")


def _open_operator(idname: str):
    target = _target(bpy.context)
    category, name = idname.split(".", 1)
    try:
        operator = getattr(getattr(bpy.ops, category), name)
        if target is None:
            operator("INVOKE_DEFAULT")
        else:
            with bpy.context.temp_override(window=target[0], area=target[1], region=target[2]):
                operator("INVOKE_DEFAULT")
    except _ERRORS as exc:
        print(f"[{OWNER}] could not open {idname}: {exc}")
    return None


_CLASSES: list = []


def _classes():
    if _CLASSES:
        return _CLASSES
    from bpy.props import BoolProperty, StringProperty

    prefix = _ID.upper()
    modal = type(
        f"{prefix}_OT_welcome_splash",
        (_SplashModal, bpy.types.Operator),
        {
            "bl_idname": SPLASH_IDNAME,
            "__annotations__": {
                "tab": StringProperty(name="Tab", default="", options={"SKIP_SAVE", "HIDDEN"}),
                "auto": BoolProperty(name="After Update", default=False, options={"SKIP_SAVE", "HIDDEN"}),
            },
        },
    )
    _CLASSES.append(modal)
    return _CLASSES


# -----------------------------------------------------------------------------
# Public helpers


def open_splash(context=None, tab: str | None = None, *, auto: bool = False) -> bool:
    """Show the splash (or switch the open one) from whichever add-on calls.

    The copy with the newest ``API`` draws; with the same API the caller does.
    """
    context = context or bpy.context
    if bool(getattr(bpy.app, "background", False)):
        return False
    active = _active()
    if active is not None:
        try:
            active["show"](tab, tuple(_pending_ids()) if auto else ())
            return True
        except Exception:
            _registry()["active"] = None
    drawer = OWNER
    if _leader_api() > API:
        newer = [key for key, item in _providers().items() if int(item.get("api", 0) or 0) == _leader_api()]
        drawer = newer[0] if newer else OWNER
    provider = _providers().get(drawer) or {}
    idname = str(provider.get("idname") or SPLASH_IDNAME)
    target = _target(context)
    if target is None:
        return False
    window, area, region = target
    category, name = idname.split(".", 1)
    try:
        with context.temp_override(window=window, area=area, region=region):
            result = getattr(getattr(bpy.ops, category), name)("INVOKE_DEFAULT", tab=tab or "", auto=bool(auto))
    except _ERRORS as exc:
        print(f"[{OWNER}] could not open the splash: {exc}")
        return False
    return bool(result) and ("RUNNING_MODAL" in result or "FINISHED" in result)


def close_splash() -> bool:
    active = _active()
    if active is None:
        return False
    try:
        active["close"]()
    except Exception:
        _registry()["active"] = None
    return True


def splash_is_open() -> bool:
    return _active() is not None


# -----------------------------------------------------------------------------
# Automatic splash after an install or update

_AUTO = {"deadline": 0.0, "scheduled": False}
_AUTO_WINDOW_SECONDS = 30.0


def _auto_tick():
    if bool(getattr(bpy.app, "background", False)) or OWNER not in _providers():
        _AUTO["scheduled"] = False
        return None
    if _leader_api() > API:
        _AUTO["scheduled"] = False
        return None  # a newer copy owns the automatic splash
    pending = _pending_ids()
    if not pending:
        _AUTO["scheduled"] = False
        return None
    active = _active()
    if active is not None:
        try:
            active["show"](None, tuple(pending))
        except Exception:
            _registry()["active"] = None
        _AUTO["scheduled"] = False
        return None
    now = time.monotonic()
    if _preferences_open():
        # Installs and updates happen in Preferences: wait until it closes.
        _AUTO["deadline"] = now + _AUTO_WINDOW_SECONDS
        return 0.5
    if _AUTO["deadline"] and now > _AUTO["deadline"]:
        _AUTO["scheduled"] = False
        return None
    try:
        if any(window.screen.is_animation_playing for window in bpy.context.window_manager.windows):
            return 0.75
    except _ERRORS:
        return 0.5
    if not open_splash(bpy.context, None, auto=True):
        return 0.25
    _AUTO["scheduled"] = False
    return None


def _automation_session() -> bool:
    """Scripted sessions (simulated events, factory settings) get no splash:
    it would catch the clicks a test sends to the editors behind it. The
    splash's own tests set BETTER_SPLASH_IN_TESTS=1."""
    if os.environ.get("BETTER_SPLASH_IN_TESTS") == "1":
        return False
    return bool(getattr(bpy.app, "use_event_simulate", False)) or bool(getattr(bpy.app, "factory_startup", False))


def schedule_auto(delay: float = 1.0) -> bool:
    if bool(getattr(bpy.app, "background", False)) or _AUTO["scheduled"] or _automation_session():
        return False
    _AUTO["deadline"] = time.monotonic() + _AUTO_WINDOW_SECONDS + delay
    _AUTO["scheduled"] = True
    try:
        bpy.app.timers.register(_auto_tick, first_interval=max(0.0, float(delay)))
    except _ERRORS:
        _AUTO["scheduled"] = False
        return False
    return True


# -----------------------------------------------------------------------------
# Blender menu entry, drawn by one add-on only


def _menu_owner() -> str:
    providers = _providers()
    if "frame_by_plane" in providers:
        return "frame_by_plane"  # Frame By Plane has its own entries there
    ordered = sorted(providers, key=lambda item: TABS.index(item) if item in TABS else len(TABS))
    return ordered[0] if ordered else ""


def _menu_draw(self, context):
    del context
    if _menu_owner() != OWNER or OWNER == "frame_by_plane":
        return
    layout = self.layout
    layout.operator_context = "INVOKE_DEFAULT"
    layout.separator()
    op = layout.operator(SPLASH_IDNAME, text=_t("menu"), icon="INFO")
    op.tab = OWNER


# -----------------------------------------------------------------------------
# Registration


def register(*, version: str | None = None, pending=None, mark_seen=None, auto: bool = True) -> None:
    """Register this add-on's splash operator and join the shared registry.

    Better add-ons call it without arguments: their "seen" state is a small
    file in the extension's user folder. Frame By Plane passes its own
    preference-based ``pending`` and ``mark_seen`` and schedules on its own.
    """
    if bool(getattr(bpy.app, "background", False)):
        return
    for cls in _classes():
        try:
            bpy.utils.register_class(cls)
        except ValueError:
            bpy.utils.unregister_class(getattr(bpy.types, cls.__name__))
            bpy.utils.register_class(cls)
    _providers()[OWNER] = {
        "id": OWNER,
        "api": API,
        "version": str(version or OWNER_VERSION),
        "idname": SPLASH_IDNAME,
        "pending": pending or _file_pending,
        "mark_seen": mark_seen or _file_mark_seen,
    }
    menu = getattr(bpy.types, "TOPBAR_MT_blender", None)
    if menu is not None:
        try:
            menu.remove(_menu_draw)
        except _ERRORS:
            pass
        menu.append(_menu_draw)
    if auto:
        schedule_auto(1.0)


def unregister() -> None:
    global _OPERATOR
    if bool(getattr(bpy.app, "background", False)):
        return
    active = _active()
    if active is not None and active.get("owner") == OWNER:
        operator = _OPERATOR
        try:
            if operator is not None:
                # Close without marking: an update reloads us and shows it again.
                operator.state.pending = set()
                operator._finish(None)
        except _ERRORS:
            pass
        _registry()["active"] = None
    _OPERATOR = None
    _providers().pop(OWNER, None)
    try:
        if bpy.app.timers.is_registered(_auto_tick):
            bpy.app.timers.unregister(_auto_tick)
    except _ERRORS:
        pass
    _AUTO["scheduled"] = False
    menu = getattr(bpy.types, "TOPBAR_MT_blender", None)
    if menu is not None:
        try:
            menu.remove(_menu_draw)
        except _ERRORS:
            pass
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except _ERRORS:
            pass
    _CLASSES.clear()
