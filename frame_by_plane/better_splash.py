# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Welcome splash with one tab per add-on: Frame By Plane and the Better add-ons.

The card is drawn in the style of Frame By Plane's Live Tutorial (same palette,
rounded cards, pill buttons, icon tiles and motion) by a ``POST_PIXEL`` handler
in the largest editor of the window. Tabs at the top switch between Frame By
Plane, Better Grease Pencil, Better Image Editor, Better Timeline and Doodle
Music. A tab of
an add-on that is not installed describes it and, when Blender may go online
(Preferences > System > Allow Online Access), links its download page.

This file is self-contained (only ``bpy``, ``gpu`` and ``blf``) because every
add-on ships its own copy: ``<better addon>/_shared/splash.py`` and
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
except ImportError:  # pragma: no cover - always present inside Blender
    blf = gpu = batch_for_shader = None

API = 2  # 2: a fifth tab, Doodle Music, and a download page for each add-on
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
        "window": "Frame By Plane & Better Add-ons",
        "installed": "Installed",
        "not_installed": "Not installed",
        "got_it": "Got It",
        "download": "Download",
        "tutorial": "Tutorial",
        "whats_new": "What's New",
        "report": "Report a Bug",
        "recommend": "Free. Works on its own or together with the other add-ons. Get it from GitHub:",
        "recommend_offline": "Not installed. Turn on online access (Preferences > System) to see where to download it.",
        "note": "Shown once per update. Nothing is sent. Esc or a click outside closes it.",
        "menu": "Frame By Plane & Better Add-ons",
    },
    "it": {
        "window": "Frame By Plane e Better Add-on",
        "installed": "Installato",
        "not_installed": "Non installato",
        "got_it": "Ho capito",
        "download": "Scarica",
        "tutorial": "Tutorial",
        "whats_new": "Novità",
        "report": "Segnala un bug",
        "recommend": "Gratuito. Funziona da solo o insieme agli altri add-on. Scaricalo da GitHub:",
        "recommend_offline": "Non installato. Attiva l'accesso online (Preferenze > Sistema) per vedere dove scaricarlo.",
        "note": "Appare una volta per aggiornamento. Non invia nulla. Esc o un clic fuori la chiude.",
        "menu": "Frame By Plane e Better Add-on",
    },
}

# Each tab: name, short tab label, tagline, glyph, tint, six features and, for an
# add-on released on its own, the page its Download button opens.
_ADDONS = {
    "frame_by_plane": {
        "name": "Frame By Plane",
        "short": "Frame By Plane",
        "glyph": "PLANES",
        "tint": (0.04, 0.46, 0.92, 1.0),
        "en": {
            "tagline": "Image sequences, Grease Pencil and 2.5D animation, one layer at a time.",
            "features": (
                ("Import Anything", "Images, sequences, videos, PSD and Procreate files become rigged planes."),
                ("Layers and Timing", "Every layer keeps its own timing: loops, ping-pong, holds and FPS."),
                ("60+ Image Effects", "Blurs, glows, halftones and more, non-destructive and animatable."),
                ("Masks", "Shape, color, alpha and Grease Pencil masks, stacked per layer."),
                ("Multiplane Depth", "Real camera depth and parallax for cut-out and background art."),
                ("Live Tutorial", "A guide that watches what you do and moves on by itself."),
            ),
        },
        "it": {
            "tagline": "Sequenze di immagini, Grease Pencil e animazione 2.5D, un livello alla volta.",
            "features": (
                ("Importa di tutto", "Immagini, sequenze, video, PSD e Procreate diventano piani con rig."),
                ("Livelli e tempi", "Ogni livello ha i suoi tempi: loop, ping-pong, pause e FPS."),
                ("Oltre 60 effetti", "Sfocature, bagliori, retini e altro, non distruttivi e animabili."),
                ("Maschere", "Maschere a forma, colore, alfa e Grease Pencil, impilate per livello."),
                ("Profondità multiplane", "Vera profondità di camera e parallasse per cut-out e fondali."),
                ("Tutorial dal vivo", "Una guida che osserva cosa fai e va avanti da sola."),
            ),
        },
    },
    "better_grease_pencil": {
        "name": "Better Grease Pencil",
        "short": "Grease Pencil",
        "glyph": "STROKE",
        "tint": (0.88, 0.47, 0.06, 1.0),
        "en": {
            "tagline": "Shape tools, Quick Shape, Stroke and Fill colors and clipping for Grease Pencil.",
            "features": (
                ("Quick Shape", "Rest the pen at the end of a stroke and it becomes a clean shape."),
                ("Shape Tools", "Line, Arc, Rectangle, Ellipse, Polygon, Star and Arrow, with a gizmo."),
                ("Round Corners", "Ctrl+B in Edit Mode rounds the selected corners."),
                ("Stroke and Fill Colors", "Two colors, Swap, Alpha and the last colors you picked."),
                ("Flat Strokes", "Draw strokes flat on a plane or a surface, with your materials."),
                ("Clipping Mask", "Clip a layer or group on the one right below it."),
            ),
        },
        "it": {
            "tagline": "Strumenti forma, Quick Shape, colori Tratto e Riempimento e clipping per Grease Pencil.",
            "features": (
                ("Quick Shape", "Fermati alla fine del tratto e diventa una forma pulita."),
                ("Strumenti forma", "Linea, Arco, Rettangolo, Ellisse, Poligono, Stella e Freccia, con gizmo."),
                ("Angoli arrotondati", "Ctrl+B in Edit Mode arrotonda gli angoli selezionati."),
                ("Colori Tratto e Riempimento", "Due colori, Scambia, Alfa e gli ultimi colori usati."),
                ("Tratti piatti", "Tratti stesi su un piano o una superficie, con i tuoi materiali."),
                ("Maschera di ritaglio", "Ritaglia un livello o gruppo su quello subito sotto."),
            ),
        },
    },
    "better_image_editor": {
        "name": "Better Image Editor",
        "short": "Image Editor",
        "glyph": "IMAGE",
        "tint": (0.15, 0.62, 0.32, 1.0),
        "en": {
            "tagline": "Paint layers, groups, text, filters, shapes and pixel selection in the Image Editor.",
            "features": (
                ("Paint Layers", "Blend modes, opacity, masks, clipping and Lock Alpha, saved in the .blend."),
                ("Groups and Text", "Layer folders and text you type right on the image."),
                ("Filters and Adjustments", "Blur, Levels, Curves, Hue/Saturation and more, with a live preview."),
                ("Shapes and Quick Shape", "Lines, arrows, ellipses and stars painted with the brush."),
                ("Pixel Selection", "Copy, cut, paste and move pixels with a transform gizmo."),
                ("Layer Styles and .ora", "Outline and Drop Shadow; open and save OpenRaster files."),
            ),
        },
        "it": {
            "tagline": "Livelli di pittura, gruppi, testo, filtri, forme e selezione di pixel nell'Image Editor.",
            "features": (
                ("Livelli di pittura", "Fusione, opacità, maschere, clipping e Blocca alfa, salvati nel .blend."),
                ("Gruppi e testo", "Cartelle di livelli e testo scritto direttamente sull'immagine."),
                ("Filtri e regolazioni", "Sfocatura, Livelli, Curve, Tonalità/Saturazione e altro, in anteprima."),
                ("Forme e Quick Shape", "Linee, frecce, ellissi e stelle dipinte con il pennello."),
                ("Selezione di pixel", "Copia, taglia, incolla e sposta i pixel con un gizmo."),
                ("Stili livello e .ora", "Contorno e Ombra; apri e salva file OpenRaster."),
            ),
        },
    },
    "better_timeline": {
        "name": "Better Timeline",
        "short": "Timeline",
        "glyph": "TIMELINE",
        "tint": (0.58, 0.32, 0.84, 1.0),
        "en": {
            "tagline": "Scrub Bar in the Viewport, linked timelines and time tools for every project.",
            "features": (
                ("Scrub Bar", "Hold < over the Viewport and move the mouse to scrub through frames."),
                ("Link Timelines", "The same frame lines up in every time editor."),
                ("Playback Buttons", "Pick the jump and Play Reverse buttons the headers show."),
                ("Insert / Remove Frames", "Make room or take frames out, moving every key after them."),
                ("Retime Range", "Stretch or squeeze the animation between two frames."),
                ("Apply Stepped", "Turn a Stepped modifier into constant keys."),
            ),
        },
        "it": {
            "tagline": "Scrub Bar nel Viewport, timeline collegate e strumenti per il tempo in ogni progetto.",
            "features": (
                ("Scrub Bar", "Tieni premuto < sul Viewport e muovi il mouse per scorrere i frame."),
                ("Timeline collegate", "Lo stesso frame è allineato in ogni editor del tempo."),
                ("Pulsanti di riproduzione", "Scegli i pulsanti di salto e Play al contrario negli header."),
                ("Inserisci / Rimuovi frame", "Fai spazio o togli frame, spostando le chiavi successive."),
                ("Riscala intervallo", "Allunga o comprimi l'animazione tra due frame."),
                ("Applica Stepped", "Trasforma un modificatore Stepped in chiavi costanti."),
            ),
        },
    },
    "grease_pencil_to_music": {
        "name": "Doodle Music",
        "short": "Doodle Music",
        "glyph": "MUSIC",
        "tint": (0.20, 0.78, 0.35, 1.0),
        "url": "https://github.com/Cre-Pan/Grease-Pencil-to-Music/releases/latest",
        "en": {
            "tagline": "Draw music with Grease Pencil and let it move your animation.",
            "features": (
                ("Draw and Hear", "Time across, pitch up: every stroke plays, its material is the instrument."),
                ("Node Desk", "Tracks, Mixer, effects, notes and values wired as nodes, like the iPad app."),
                ("Pilot Node", "Volume, hits, notes and spectrum bands become keyframes and drivers."),
                ("Geometry Nodes", "A group reads the music inside any Geometry Nodes tree."),
                ("Follow the Music", "Right click any property to make it move with the music."),
                (".doodle Projects", "Open and save the iPad app's projects, nodes and sounds included."),
            ),
        },
        "it": {
            "tagline": "Disegna la musica col Grease Pencil e falle muovere la tua animazione.",
            "features": (
                ("Disegna e ascolta", "Il tempo in orizzontale, l'altezza in verticale: ogni tratto suona."),
                ("Scrivania a nodi", "Tracce, Mixer, effetti, note e valori collegati a nodi, come nell'app iPad."),
                ("Nodo Pilota", "Volume, colpi, note e bande dello spettro diventano keyframe e driver."),
                ("Geometry Nodes", "Un gruppo legge la musica dentro qualsiasi albero Geometry Nodes."),
                ("Segui la musica", "Tasto destro su qualsiasi proprietà e si muove con la musica."),
                ("Progetti .doodle", "Apri e salva i progetti dell'app iPad, con nodi e suoni."),
            ),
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


def _ease_out_back(t: float, overshoot: float = 1.70158) -> float:
    t = _clamp01(t)
    c3 = overshoot + 1.0
    return 1.0 + c3 * (t - 1.0) ** 3 + overshoot * (t - 1.0) ** 2


class _Motion:
    __slots__ = ("_values", "_events", "_awake_until")

    def __init__(self) -> None:
        self._values: dict[str, tuple[float, float, float, float]] = {}
        self._events: dict[str, tuple[float, float]] = {}
        self._awake_until = 0.0

    def value(self, key: str, target: float, duration: float) -> float:
        target = float(target)
        entry = self._values.get(key)
        now = time.monotonic()
        if entry is None:
            self._values[key] = (target, target, 0.0, 0.0)
            return target
        current = self._sample(entry, now)
        if entry[1] != target:
            self._values[key] = (current, target, now, duration)
        return current

    @staticmethod
    def _sample(entry, now: float) -> float:
        start_value, target, start, duration = entry
        if duration <= 0.0 or now >= start + duration:
            return target
        return start_value + (target - start_value) * _ease_out_cubic((now - start) / duration)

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


_OPEN_SECONDS = 0.34
_TAB_SECONDS = 0.7
_HOVER_SECONDS = 0.14
_SLIDE_SECONDS = 0.26
_CLOSE_SECONDS = 0.18
_CELEBRATE_SECONDS = 2.0
_FRAME_INTERVAL = 1.0 / 60.0


# -----------------------------------------------------------------------------
# Drawing primitives (the Live Tutorial's, so both cards look alike)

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
    if w <= 0.0 or h <= 0.0:
        return
    perimeter = _round_rect_points(x, y, w, h, radius)
    _fill(((x + w * 0.5, y + h * 0.5), *perimeter, perimeter[0]), color)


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


def _ring(cx, cy, radius, width, color, segments: int = 32) -> None:
    inner = max(0.0, radius - width)
    strip = []
    for c, s in _unit_circle(segments):
        strip.append((cx + c * radius, cy + s * radius))
        strip.append((cx + c * inner, cy + s * inner))
    _fill(strip, color, "TRI_STRIP")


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
# Palette: the Live Tutorial's, built on Blender's menu colour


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


def _palette(context, tint) -> dict:
    surface = (0.135, 0.135, 0.135, 1.0)
    try:
        inner = tuple(context.preferences.themes[0].user_interface.wcol_menu.inner)
        surface = (float(inner[0]), float(inner[1]), float(inner[2]), 1.0)
    except _ERRORS + (IndexError,):
        pass
    if _luminance(surface) > 0.18:
        surface = (0.15, 0.15, 0.16, 1.0)
    white, black = (1.0, 1.0, 1.0, 1.0), (0.0, 0.0, 0.0, 1.0)
    card = _mix(surface, white, 0.07, alpha=1.0)
    tint = (*tint[:3], 1.0)
    palette = {
        "surface": surface,
        "card": card,
        "card_hover": _mix(surface, white, 0.12, alpha=1.0),
        "hairline": _mix(surface, white, 0.13, alpha=1.0),
        "button": _mix(surface, white, 0.10, alpha=1.0),
        "button_hover": _mix(surface, white, 0.17, alpha=1.0),
        "key_cap": _mix(surface, white, 0.20, alpha=1.0),
        "shadow": _mix(surface, black, 0.45, alpha=1.0),
        "tint": tint,
        "tint_hover": _mix(tint, white, 0.12, alpha=1.0),
        "tint_soft": _mix(card, tint, 0.22, alpha=1.0),
        "success": (0.20, 0.70, 0.36, 1.0),
    }
    palette["text"] = _contrast((0.95, 0.95, 0.96, 1.0), card, 7.0)
    palette["secondary"] = _contrast(_mix(palette["text"], card, 0.30, alpha=1.0), card, 4.5)
    palette["tertiary"] = _contrast(_mix(palette["text"], card, 0.45, alpha=1.0), card, 3.0)
    palette["on_tint"] = _contrast(white, tint, 3.0)
    palette["tint_label"] = _contrast(_mix(tint, white, 0.35, alpha=1.0), surface, 4.5)
    palette["tint_soft_label"] = _contrast(_mix(tint, white, 0.55, alpha=1.0), palette["tint_soft"], 4.5)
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
# The card


class _State:
    def __init__(self, tab: str, pending, celebrate: bool) -> None:
        self.tab = tab if tab in TABS else TABS[0]
        self.previous_tab = self.tab
        self.direction = 1.0
        self.pending = set(pending or ())
        self.hover = ""
        self.hitboxes: dict[str, tuple[float, float, float, float]] = {}
        self.layout: dict = {}
        self.motion = _Motion()
        self.closing = False
        self.motion.trigger("open", _OPEN_SECONDS)
        self.motion.trigger("tab", _TAB_SECONDS)
        if celebrate:
            self.motion.trigger("celebrate", _CELEBRATE_SECONDS, delay=0.2)

    def set_tab(self, tab: str) -> None:
        if tab not in TABS or tab == self.tab:
            return
        self.direction = 1.0 if TABS.index(tab) > TABS.index(self.tab) else -1.0
        self.previous_tab = self.tab
        self.tab = tab
        self.motion.trigger("tab", _TAB_SECONDS)


def _ui_scale(context) -> float:
    try:
        return max(0.25, float(context.preferences.system.dpi) / 72.0)
    except _ERRORS:
        return 1.0


def _hover(state: _State, key: str) -> float:
    return state.motion.value("hover:" + key, 1.0 if state.hover == key else 0.0, _HOVER_SECONDS)


def _compute_layout(context, region, state: _State) -> dict:
    scale = _ui_scale(context)
    region_w, region_h = max(1.0, float(region.width)), max(1.0, float(region.height))
    width, height = 640.0, 448.0
    # Small editors shrink the whole card instead of cutting it.
    scale = min(scale, (region_w - 24.0) / width, (region_h - 24.0) / height)
    scale = max(0.45, scale)
    w, h = width * scale, height * scale
    x = (region_w - w) * 0.5
    y = (region_h - h) * 0.5
    return {
        "scale": scale, "x": x, "y": y, "w": w, "h": h,
        "region_w": region_w, "region_h": region_h,
        "header_h": 30.0 * scale, "tabs_h": 40.0 * scale, "pad": 14.0 * scale,
        "heading": max(8, round(19 * scale)), "title": max(7, round(13 * scale)),
        "body": max(7, round(11 * scale)), "small": max(6, round(10 * scale)),
        "caption": max(6, round(9.5 * scale)), "line": 13.0 * scale,
    }


def _pill(state, layout, key, rect, label, palette, *, primary=False, quiet=False) -> None:
    scale = layout["scale"]
    hover = _hover(state, key)
    state.hitboxes[key] = rect
    if primary:
        fill = _mix(palette["tint"], palette["tint_hover"], hover)
        text_color = palette["on_tint"]
    elif quiet:
        fill = (*palette["button_hover"][:3], hover)
        text_color = _mix(palette["secondary"], palette["text"], hover)
    else:
        fill = _mix(palette["button"], palette["button_hover"], hover)
        text_color = palette["text"]
    if hover > 0.0:
        _rect(rect[0], rect[1] - 1.5 * scale * hover, rect[2], rect[3], rect[3] * 0.5, (0.0, 0.0, 0.0, 0.22 * hover))
    _rect(*rect, rect[3] * 0.5, fill)
    size = layout["body"] if primary else layout["small"]
    _text(_ellipsize(label, rect[2] - 14.0 * scale, size), rect[0] + rect[2] * 0.5,
          rect[1] + rect[3] * 0.5 - size * 0.36, size, text_color, align="CENTER")


def _pill_width(label: str, layout, *, primary=False) -> float:
    size = layout["body"] if primary else layout["small"]
    return _text_width(label, size) + 26.0 * layout["scale"]


def _round_control(state, layout, key, rect, label, palette) -> None:
    hover = _hover(state, key)
    state.hitboxes[key] = rect
    _circle(rect[0] + rect[2] * 0.5, rect[1] + rect[3] * 0.5, rect[2] * 0.5 * (1.0 + 0.08 * hover),
            _mix(palette["button"], palette["button_hover"], hover), 32)
    _text(label, rect[0] + rect[2] * 0.5, rect[1] + rect[3] * 0.5 - layout["small"] * 0.38,
          layout["small"], _mix(palette["secondary"], palette["text"], hover), align="CENTER")


def _draw_tabs(state, layout, palette, installed) -> None:
    scale = layout["scale"]
    x, w = layout["x"] + layout["pad"], layout["w"] - layout["pad"] * 2.0
    top = layout["y"] + layout["h"] - layout["header_h"]
    tabs_h = layout["tabs_h"]
    gap = 6.0 * scale
    tab_w = (w - gap * (len(TABS) - 1)) / len(TABS)
    tab_h = tabs_h - 8.0 * scale
    tab_y = top - tabs_h + 2.0 * scale
    # The selected tab's capsule glides to its new place.
    index = TABS.index(state.tab)
    slide = state.motion.value("tab_x", index, _SLIDE_SECONDS)
    sx = x + slide * (tab_w + gap)
    tint = _ADDONS[state.tab]["tint"]
    _rect(sx, tab_y, tab_w, tab_h, tab_h * 0.5, _mix(palette["card"], tint, 0.24, alpha=1.0))
    for position, addon_id in enumerate(TABS):
        key = f"tab:{addon_id}"
        rect = (x + position * (tab_w + gap), tab_y, tab_w, tab_h)
        state.hitboxes[key] = rect
        hover = _hover(state, key)
        selected = addon_id == state.tab
        if hover > 0.0 and not selected:
            _rect(*rect, tab_h * 0.5, (*palette["button_hover"][:3], hover * 0.8))
        tile = 18.0 * scale * (1.0 + 0.08 * hover)
        tile_x = rect[0] + 8.0 * scale
        tile_y = rect[1] + (tab_h - tile) * 0.5
        with _opacity(1.0 if addon_id in installed or selected else 0.55 + 0.45 * hover):
            _icon_tile(addon_id, tile_x, tile_y, tile, palette)
        label_x = tile_x + 18.0 * scale + 7.0 * scale
        label_w = rect[0] + rect[2] - label_x - 16.0 * scale
        color = palette["text"] if selected else _mix(palette["secondary"], palette["text"], hover)
        _text(_ellipsize(_ADDONS[addon_id]["short"], label_w, layout["small"]), label_x,
              rect[1] + tab_h * 0.5 - layout["small"] * 0.36, layout["small"], color)
        # A green dot marks the add-ons already installed, a ring the others.
        dot_x, dot_y = rect[0] + rect[2] - 9.0 * scale, rect[1] + tab_h * 0.5
        if addon_id in installed:
            _circle(dot_x, dot_y, 3.2 * scale, palette["success"], 16)
        else:
            _ring(dot_x, dot_y, 3.4 * scale, 1.2 * scale, palette["tertiary"], 20)


def _draw_body(state, layout, palette, installed) -> None:
    scale, pad = layout["scale"], layout["pad"]
    x, w = layout["x"] + pad, layout["w"] - pad * 2.0
    top = layout["y"] + layout["h"] - layout["header_h"] - layout["tabs_h"] - 10.0 * scale
    addon_id = state.tab
    data = _ADDONS[addon_id]
    text = _addon_text(addon_id)
    elapsed = state.motion.elapsed("tab")
    # A new tab: the content fades in while sliding from the side it came from.
    appear = _ease_out_cubic(elapsed / 0.32) if elapsed is not None else 1.0
    slide = (1.0 - appear) * 18.0 * scale * state.direction

    with _opacity(appear), _translated(slide, 0.0):
        hero = 54.0 * scale
        pop = _ease_out_back(_clamp01((elapsed - 0.04) / 0.38), 2.0) if elapsed is not None else 1.0
        size = hero * (0.55 + 0.45 * pop)
        hero_y = top - hero
        _rect(x - 2.0 * scale, hero_y - 3.0 * scale, hero + 4.0 * scale, hero + 4.0 * scale, hero * 0.28,
              (0.0, 0.0, 0.0, 0.18))
        _icon_tile(addon_id, x + (hero - size) * 0.5, hero_y + (hero - size) * 0.5, size, palette)
        text_x = x + hero + 14.0 * scale
        text_w = x + w - text_x
        title_y = top - layout["heading"] - 3.0 * scale
        title_w = _text(data["name"], text_x, title_y, layout["heading"], palette["text"])
        # Status pill: installed with its version, or not installed.
        is_installed = addon_id in installed
        version = _installed_version(addon_id)
        status = _t("installed") + (f"  ·  {version}" if version else "") if is_installed else _t("not_installed")
        pill_h = 18.0 * scale
        pill_w = _text_width(status, layout["caption"]) + 22.0 * scale
        pill_x = text_x + title_w + 10.0 * scale
        pill_y = title_y - 3.0 * scale
        if pill_x + pill_w <= x + w:
            fill = _mix(palette["card"], palette["success"], 0.30, alpha=1.0) if is_installed else palette["button"]
            _rect(pill_x, pill_y, pill_w, pill_h, pill_h * 0.5, fill)
            dot = palette["success"] if is_installed else palette["tertiary"]
            _circle(pill_x + 9.0 * scale, pill_y + pill_h * 0.5, 2.6 * scale, dot, 12)
            _text(status, pill_x + 15.0 * scale, pill_y + pill_h * 0.5 - layout["caption"] * 0.36,
                  layout["caption"], _contrast(palette["text"], fill, 4.5))
        line_y = title_y - 19.0 * scale
        for line in _wrap(text["tagline"], text_w, layout["body"], 2):
            _text(line, text_x, line_y, layout["body"], palette["secondary"])
            line_y -= layout["line"] + 2.0 * scale

    # Feature cards: a 2 x 3 grid that rises in one card after another.
    grid_top = top - hero - 14.0 * scale
    footer_h = 64.0 * scale if addon_id not in installed else 30.0 * scale
    grid_bottom = layout["y"] + pad + footer_h + 10.0 * scale
    gap = 8.0 * scale
    features = text["features"][:6]
    rows = max(1, (len(features) + 1) // 2)
    card_w = (w - gap) * 0.5
    card_h = max(30.0 * scale, (grid_top - grid_bottom - gap * (rows - 1)) / rows)
    tint = (*data["tint"][:3], 1.0)
    for index, (title, description) in enumerate(features):
        column, row = index % 2, index // 2
        rect = (x + column * (card_w + gap), grid_top - (row + 1) * card_h - row * gap, card_w, card_h)
        key = f"feature:{index}"
        state.hitboxes[key] = rect
        local = 1.0 if elapsed is None else _clamp01((elapsed - 0.08 - index * 0.05) / 0.32)
        rise = (1.0 - _ease_out_cubic(local)) * -10.0 * scale
        hover = _hover(state, key)
        lift = 2.0 * scale * hover
        radius = 8.0 * scale
        with _opacity(_ease_out_cubic(local)), _translated(0.0, rise + lift):
            if hover > 0.0:
                _rect(rect[0], rect[1] - 3.0 * scale, rect[2], rect[3], radius, (0.0, 0.0, 0.0, 0.25 * hover))
                _rect(rect[0] - 1.0, rect[1] - 1.0, rect[2] + 2.0, rect[3] + 2.0, radius + 1.0, (*tint[:3], hover))
            _rect(*rect, radius, _mix(palette["card"], palette["card_hover"], hover))
            badge = 20.0 * scale
            badge_x = rect[0] + 9.0 * scale
            badge_y = rect[1] + rect[3] - badge - 9.0 * scale
            _rect(badge_x, badge_y, badge, badge, badge * 0.3, _mix(palette["card"], tint, 0.35 + 0.25 * hover, alpha=1.0))
            _text(str(index + 1), badge_x + badge * 0.5, badge_y + badge * 0.5 - layout["small"] * 0.36,
                  layout["small"], palette["text"], align="CENTER")
            tx = badge_x + badge + 9.0 * scale
            tw = rect[0] + rect[2] - tx - 9.0 * scale
            ty = badge_y + badge * 0.5 - layout["body"] * 0.36
            _text(_ellipsize(title, tw, layout["body"]), tx, ty, layout["body"], palette["text"])
            dy = ty - layout["line"] - 3.0 * scale
            max_lines = max(1, int((dy - rect[1] - 4.0 * scale) // layout["line"]) + 1)
            for line in _wrap(description, tw, layout["caption"], min(2, max_lines)):
                _text(line, tx, dy, layout["caption"], palette["secondary"])
                dy -= layout["line"]


def _draw_footer(state, layout, palette, installed) -> None:
    scale, pad = layout["scale"], layout["pad"]
    x, y, w = layout["x"] + pad, layout["y"] + pad, layout["w"] - pad * 2.0
    button_h = 26.0 * scale
    addon_id = state.tab
    elapsed = state.motion.elapsed("tab")
    appear = _ease_out_cubic(_clamp01((elapsed - 0.18) / 0.3)) if elapsed is not None else 1.0
    right = x + w
    got_it = _t("got_it")
    got_w = max(90.0 * scale, _pill_width(got_it, layout, primary=True))
    _pill(state, layout, "close", (right - got_w, y, got_w, button_h), got_it, palette, primary=True)
    right -= got_w + 8.0 * scale

    if addon_id not in installed:
        # Recommendation banner above the footer.
        banner_h = 30.0 * scale
        banner = (x, y + button_h + 8.0 * scale, w, banner_h)
        with _opacity(appear):
            _rect(*banner, 8.0 * scale, palette["tint_soft"])
            if _online():
                label = _t("download") + "  ↗"
                bw = _pill_width(label, layout)
                rect = (banner[0] + banner[2] - bw - 4.0 * scale, banner[1] + 4.0 * scale, bw, banner_h - 8.0 * scale)
                message = _t("recommend")
                _text(_ellipsize(message, rect[0] - banner[0] - 20.0 * scale, layout["small"]), banner[0] + 10.0 * scale,
                      banner[1] + banner_h * 0.5 - layout["small"] * 0.36, layout["small"], palette["tint_soft_label"])
                _pill(state, layout, "download", rect, label, palette, primary=True)
            else:
                _text(_ellipsize(_t("recommend_offline"), banner[2] - 20.0 * scale, layout["small"]),
                      banner[0] + 10.0 * scale, banner[1] + banner_h * 0.5 - layout["small"] * 0.36,
                      layout["small"], palette["tint_soft_label"])
    actions = []
    if addon_id == "frame_by_plane":
        if "frame_by_plane" in installed and _operator_exists("fbp.live_tutorial"):
            actions.append(("tutorial", _t("tutorial")))
        if _online():
            actions.append(("whats_new", _t("whats_new") + "  ↗"))
    if _online() and addon_id in installed:
        actions.append(("report", _t("report") + "  ↗"))
    with _opacity(appear):
        for key, label in actions:
            bw = _pill_width(label, layout)
            if right - bw < x + 120.0 * scale:
                break
            _pill(state, layout, key, (right - bw, y, bw, button_h), label, palette)
            right -= bw + 6.0 * scale
        _text(_ellipsize(_t("note"), right - x - 6.0 * scale, layout["caption"]), x,
              y + button_h * 0.5 - layout["caption"] * 0.36, layout["caption"], palette["tertiary"])


_CONFETTI = tuple(
    (
        math.radians(90.0 + ((index * 73) % 140 - 70)),
        0.55 + ((index * 37) % 100) / 220.0,
        ((index * 53) % 100) / 100.0 * math.tau,
        (((index * 29) % 100) / 50.0 - 1.0) * 9.0,
        index % 5,
        0.75 + ((index * 17) % 100) / 200.0,
    )
    for index in range(48)
)


def _draw_confetti(layout, palette, elapsed: float) -> None:
    scale = layout["scale"]
    colors = (*(tuple(item["tint"]) for item in _ADDONS.values()), palette["success"])
    origin_x = layout["x"] + layout["w"] * 0.5
    origin_y = layout["y"] + layout["h"] - layout["header_h"] * 1.6
    gravity, speed = -620.0 * scale, 470.0 * scale
    fade = 1.0 - _clamp01((elapsed / _CELEBRATE_SECONDS - 0.55) / 0.45)
    by_color: dict[int, list] = {}
    for angle, power, spin0, spin_speed, slot, size in _CONFETTI:
        drag = 1.0 - math.exp(-2.2 * elapsed)
        px = origin_x + math.cos(angle) * speed * power * 0.9 * drag / 2.2
        py = origin_y + math.sin(angle) * speed * power * drag / 2.2 + 0.5 * gravity * elapsed * elapsed * 0.45
        spin = spin0 + spin_speed * elapsed
        hw = 3.4 * scale * size
        hh = 1.7 * scale * size * (0.35 + 0.65 * abs(math.cos(spin * 1.7)))
        c, s = math.cos(spin), math.sin(spin)
        corners = [(px + c * dx - s * dy, py + s * dx + c * dy) for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
        by_color.setdefault(slot, []).extend((corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]))
    with _opacity(fade):
        for slot, vertices in by_color.items():
            _fill(vertices, colors[slot % len(colors)], "TRIS")


def _draw_card(context, region, state: _State) -> None:
    layout = _compute_layout(context, region, state)
    state.layout = layout
    state.hitboxes.clear()
    installed = installed_ids(context)
    palette = _palette(context, _ADDONS[state.tab]["tint"])
    scale = layout["scale"]
    opened = state.motion.elapsed("open")
    appear = _ease_out_cubic(opened / _OPEN_SECONDS) if opened is not None else 1.0
    if state.closing:
        closing = state.motion.elapsed("close")
        appear = 1.0 - _ease_out_cubic(closing / _CLOSE_SECONDS) if closing is not None else 0.0
    x, y, w, h = layout["x"], layout["y"], layout["w"], layout["h"]
    gpu.state.blend_set("ALPHA")
    try:
        # The editor behind dims, the card drops a few pixels into place.
        with _opacity(appear):
            _rect(0.0, 0.0, layout["region_w"], layout["region_h"], 0.0, (0.0, 0.0, 0.0, 0.38))
        with _opacity(appear), _translated(0.0, (1.0 - appear) * 12.0 * scale):
            radius = 12.0 * scale
            for spread, alpha in ((10.0, 0.05), (6.0, 0.08), (3.0, 0.12), (1.0, 0.18)):
                grow = spread * scale
                _rect(x - grow, y - grow * 1.3, w + grow * 2.0, h + grow * 2.0, radius + grow, (0.0, 0.0, 0.0, alpha))
            _rect(x - 1.0, y - 1.0, w + 2.0, h + 2.0, radius + 1.0, palette["hairline"])
            _rect(x, y, w, h, radius, palette["surface"])
            state.hitboxes["card"] = (x, y, w, h)
            # Title bar: the four tiles in a row, the title and the close button.
            header_y = y + h - layout["header_h"]
            mini = 12.0 * scale
            cursor = x + layout["pad"]
            for index, addon_id in enumerate(TABS):
                _icon_tile(addon_id, cursor + index * (mini + 3.0 * scale), header_y + (layout["header_h"] - mini) * 0.5,
                           mini, palette)
            cursor += len(TABS) * (mini + 3.0 * scale) + 6.0 * scale
            _text(_t("window"), cursor, header_y + layout["header_h"] * 0.5 - layout["body"] * 0.36,
                  layout["body"], palette["text"])
            button = 20.0 * scale
            _round_control(state, layout, "x", (x + w - 6.0 * scale - button, header_y + (layout["header_h"] - button) * 0.5,
                                                button, button), "×", palette)
            _rect(x + layout["pad"], header_y - 1.0 * scale, w - layout["pad"] * 2.0, 1.0 * scale, 0.0, palette["hairline"])
            _draw_tabs(state, layout, palette, installed)
            _draw_body(state, layout, palette, installed)
            _draw_footer(state, layout, palette, installed)
        celebrate = state.motion.elapsed("celebrate")
        if celebrate is not None and not state.closing:
            _draw_confetti(layout, palette, celebrate)
    finally:
        gpu.state.blend_set("NONE")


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
        self.state = _State(tab, pending, celebrate=bool(self.auto and pending))
        self.window_ptr = window.as_pointer()
        self.area_ptr = area.as_pointer()
        self.draw_failed = False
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

    def _run(self, context, key: str) -> None:
        state = self.state
        if key.startswith("tab:"):
            state.set_tab(key[4:])
        elif key in {"close", "x"}:
            self._start_close()
        elif key == "download":
            _open_url(_ADDONS.get(state.tab, {}).get("url") or RELEASES_URL)
        elif key == "whats_new":
            _open_url(EXTENSIONS_URL)
        elif key == "report":
            _open_url(SUPPORT_URL)
        elif key == "tutorial":
            self._start_close()
            try:
                bpy.app.timers.register(_open_tutorial, first_interval=_CLOSE_SECONDS + 0.05)
            except _ERRORS:
                pass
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
                if state.motion.busy():
                    self._tag()
                else:
                    self._stop_frames()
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
            state.set_tab(TABS[(TABS.index(state.tab) + step) % len(TABS)])
            self._refresh()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            card = state.hitboxes.get("card")
            if card is None or not _inside(card, mx, my):
                self._start_close()
                return {"RUNNING_MODAL"}
            for key, rect in tuple(state.hitboxes.items()):
                if key != "card" and not key.startswith("feature:") and _inside(rect, mx, my):
                    self._run(context, key)
                    break
            return {"RUNNING_MODAL"}
        # Everything else stays with the splash while it is open.
        return {"RUNNING_MODAL"}


def _open_url(url: str) -> None:
    try:
        bpy.ops.wm.url_open(url=url)
    except _ERRORS as exc:
        print(f"[{OWNER}] could not open {url}: {exc}")


def _open_tutorial():
    try:
        bpy.ops.fbp.live_tutorial("INVOKE_DEFAULT")
    except _ERRORS as exc:
        print(f"[{OWNER}] could not open the tutorial: {exc}")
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
