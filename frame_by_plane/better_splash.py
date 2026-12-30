# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Welcome splash: a deck of cards, one for Frame By Plane and one per add-on.

The 3D Viewport grows and pushes the other editors aside, the cards appear on
it, and once they are gone every border goes back to its place. Without a Viewport the deck is drawn in the
largest editor of the window. A ``POST_PIXEL`` handler draws it.
The front card has an illustration, what the add-on does and its news; the
cards behind peek out above it with their name. The arrows, the wheel, the
arrow keys or a click on a card behind flip through the deck, which ends at its
last card; the X or a click outside sends the cards left away one by one. The
info button (or I) lays a short description of the add-on over its illustration.
The card of an add-on that is not installed links its download page when
Blender may go online (Preferences > System > Allow Online Access).

This file is self-contained (only what Blender ships, plus the pictures in
``welcome`` next to it) because every add-on carries its own copy: ``<better addon>/_shared/splash.py`` and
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
import re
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

API = 4  # 2: Doodle Music and a download page for each add-on. 3: the deck of cards. 4: the info button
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
# Content. Every language is written here, so the splash speaks the user's
# language even for an add-on that is not installed.

_TEXT = {
    "en": {
        "not_installed": "Not installed",
        "start": "Start",
        "does": "What it does",
        "news": "New in {version}",
        "import": "Import images or video…",
        "psd": "Import PSD…",
        "tutorial": "TUTORIAL",
        "links": "Links",
        "free": "Free. Works on its own or together with the other add-ons.",
        "all_news": "All the news",
        "download": "DOWNLOAD",
        "report": "Report a Bug",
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
        "tutorial": "TUTORIAL",
        "links": "Link",
        "free": "Gratuito. Funziona da solo o insieme agli altri add-on.",
        "all_news": "Tutte le novità",
        "download": "SCARICA",
        "report": "Segnala un bug",
        "offline": "Attiva l'accesso online in Preferenze > Sistema per scaricarlo.",
        "menu": "Frame By Plane e Better Add-on",
    },
    "es": {
        "not_installed": "No instalado",
        "start": "Empezar",
        "does": "Qué hace",
        "news": "Novedades de la {version}",
        "import": "Importar imágenes o vídeo…",
        "psd": "Importar PSD…",
        "tutorial": "TUTORIAL",
        "links": "Enlaces",
        "free": "Gratis. Funciona solo o junto con los otros add-ons.",
        "all_news": "Todas las novedades",
        "download": "DESCARGAR",
        "report": "Informar de un error",
        "offline": "Activa el acceso en línea en Preferencias > Sistema para descargarlo.",
        "menu": "Frame By Plane y Better Add-ons",
    },
    "fr": {
        "not_installed": "Non installé",
        "start": "Commencer",
        "does": "À quoi il sert",
        "news": "Nouveautés de la {version}",
        "import": "Importer images ou vidéo…",
        "psd": "Importer un PSD…",
        "tutorial": "TUTORIEL",
        "links": "Liens",
        "free": "Gratuit. Fonctionne seul ou avec les autres add-ons.",
        "all_news": "Toutes les nouveautés",
        "download": "TÉLÉCHARGER",
        "report": "Signaler un bug",
        "offline": "Activez l'accès en ligne dans Préférences > Système pour le télécharger.",
        "menu": "Frame By Plane et Better Add-ons",
    },
    "de": {
        "not_installed": "Nicht installiert",
        "start": "Loslegen",
        "does": "Was es kann",
        "news": "Neu in {version}",
        "import": "Bilder/Video importieren…",
        "psd": "PSD importieren…",
        "tutorial": "TUTORIAL",
        "links": "Links",
        "free": "Kostenlos. Läuft allein oder zusammen mit den anderen Add-ons.",
        "all_news": "Alle Neuheiten",
        "download": "HERUNTERLADEN",
        "report": "Fehler melden",
        "offline": "Zum Herunterladen den Online-Zugriff unter Einstellungen > System aktivieren.",
        "menu": "Frame By Plane & Better Add-ons",
    },
    "ja": {
        "not_installed": "未インストール",
        "start": "はじめる",
        "does": "できること",
        "news": "{version} の新機能",
        "import": "画像・動画をインポート…",
        "psd": "PSD をインポート…",
        "tutorial": "チュートリアル",
        "links": "リンク",
        "free": "無料。単体でも、ほかのアドオンと一緒でも使えます。",
        "all_news": "すべての新機能",
        "download": "ダウンロード",
        "report": "バグを報告",
        "offline": "ダウンロードするには、プリファレンス > システムでオンラインアクセスを有効にしてください。",
        "menu": "Frame By Plane と Better アドオン",
    },
    "zh": {
        "not_installed": "未安装",
        "start": "开始",
        "does": "功能",
        "news": "{version} 新功能",
        "import": "导入图像或视频…",
        "psd": "导入 PSD…",
        "tutorial": "教程",
        "links": "链接",
        "free": "免费。可单独使用，也可与其他插件配合使用。",
        "all_news": "全部新功能",
        "download": "下载",
        "report": "报告错误",
        "offline": "要下载，请在 偏好设置 > 系统 中启用在线访问。",
        "menu": "Frame By Plane 与 Better 插件",
    },
}

# Each card: name, title, version its news belong to, what the add-on does, the
# description behind the info button, its news (first words in bold, four at most) and, for an add-on released on its own, the page
# its Download button opens. The illustration is ``welcome/<add-on id>.webp``:
# replace the file and the card takes its colours from the new one.
_ADDONS = {
    "frame_by_plane": {
        "name": "Frame By Plane",
        "title": "Frame by Plane",
        "news_version": "10.1",
        "en": {
            "does": ("Image and video planes", "60+ image effects", "Multiplane depth"),
            "about": (
                "Turns images, sequences, videos and PSD files into planes to animate in 3D space, like the "
                "layers of a multiplane camera. Each layer keeps its own timing, masks, deformations and "
                "effects, all non-destructive. For 2D and 2.5D animation, cut-out, "
                "parallax and animated backgrounds."
            ),
            "news": (
                ("68 effects", "in Compositor and Sequencer"),
                ("Drawing Sequence:", "paint frame by frame"),
                ("Groups", "inside other groups"),
                ("One mask", "for several layers"),
            ),
        },
        "it": {
            "does": ("Piani da immagini e video", "Oltre 60 effetti immagine", "Profondità multiplane"),
            "about": (
                "Trasforma immagini, sequenze, video e file PSD in piani da animare nello spazio 3D, come i "
                "livelli di una macchina multiplane. Ogni livello ha tempi, maschere, deformazioni ed effetti "
                "propri, tutto in modo non distruttivo. Per animazione 2D e 2.5D, cut-out, "
                "parallasse e fondali animati."
            ),
            "news": (
                ("68 effetti", "in Compositor e Sequencer"),
                ("Sequenza da disegnare:", "frame per frame"),
                ("Gruppi", "dentro altri gruppi"),
                ("Una maschera", "per più livelli"),
            ),
        },
        "es": {
            "does": ("Planos de imágenes y vídeos", "Más de 60 efectos de imagen", "Profundidad multiplano"),
            "about": (
                "Convierte imágenes, secuencias, vídeos y archivos PSD en planos que se animan en el espacio "
                "3D, como las capas de una cámara multiplano. Cada capa tiene sus propios tiempos, máscaras, "
                "deformaciones y efectos, todo de forma no destructiva. Para animación 2D y 2.5D, cut-out, "
                "paralaje y fondos animados."
            ),
            "news": (
                ("68 efectos", "en Compositor y Sequencer"),
                ("Drawing Sequence:", "pinta cuadro a cuadro"),
                ("Grupos", "dentro de otros grupos"),
                ("Una máscara", "para varias capas"),
            ),
        },
        "fr": {
            "does": ("Plans d'images et de vidéos", "Plus de 60 effets d'image", "Profondeur multiplane"),
            "about": (
                "Transforme images, séquences, vidéos et fichiers PSD en plans à animer dans l'espace 3D, "
                "comme les calques d'une caméra multiplane. Chaque calque a son propre timing, ses masques, "
                "ses déformations et ses effets, le tout sans rien détruire. Pour l'animation 2D et 2.5D, le "
                "cut-out, la parallaxe et les décors animés."
            ),
            "news": (
                ("68 effets", "dans Compositor et Sequencer"),
                ("Drawing Sequence :", "image par image"),
                ("Groupes", "dans d'autres groupes"),
                ("Un masque", "pour plusieurs calques"),
            ),
        },
        "de": {
            "does": ("Ebenen aus Bildern und Videos", "Über 60 Bildeffekte", "Multiplane-Tiefe"),
            "about": (
                "Macht aus Bildern, Sequenzen, Videos und PSD-Dateien Ebenen, die sich im 3D-Raum animieren "
                "lassen, wie bei einer Multiplane-Kamera. Jede Ebene hat ihr eigenes Timing, eigene Masken, "
                "Verformungen und Effekte, alles nicht-destruktiv. Für 2D- und 2.5D-Animation, Cut-out, "
                "Parallaxe und animierte Hintergründe."
            ),
            "news": (
                ("68 Effekte", "in Compositor und Sequencer"),
                ("Drawing Sequence:", "Bild für Bild malen"),
                ("Gruppen", "in anderen Gruppen"),
                ("Eine Maske", "für mehrere Ebenen"),
            ),
        },
        "ja": {
            "does": ("画像と動画をプレーンに", "60 以上の画像エフェクト", "マルチプレーンの奥行き"),
            "about": (
                "画像、連番、動画、PSD ファイルを、3D 空間で動かせるプレーンに変えます。マルチプレーンカメラのレイ"
                "ヤーのような仕組みです。タイミング、マスク、変形、エフェクトはレイヤーごとに設定でき、すべて非破壊です。"
                "2D・2.5D アニメーション、切り絵、視差効果、動く背景に。"
            ),
            "news": (
                ("68 のエフェクト", "を合成と動画編集に"),
                ("Drawing Sequence：", "1 コマずつ描く"),
                ("グループ", "の中にグループ"),
                ("1 つのマスク", "を複数のレイヤーに"),
            ),
        },
        "zh": {
            "does": ("图像和视频平面", "60 多种图像效果", "多平面景深"),
            "about": (
                "把图像、序列、视频和 PSD 文件变成可在 3D 空间中制作动画的平面，就像多平面摄影机的图层。每个图层"
                "都有自己的时间、遮罩、变形和效果，全部为非破坏性。适用于 2D 和 2.5D 动画、剪纸动画、视差和动态"
                "背景。"
            ),
            "news": (
                ("68 种效果", "用于合成器和序列编辑器"),
                ("Drawing Sequence：", "逐帧绘制"),
                ("群组", "可以嵌套"),
                ("一个遮罩", "用于多个图层"),
            ),
        },
    },
    "better_grease_pencil": {
        "name": "Better Grease Pencil",
        "title": "Better Grease Pencil",
        "news_version": "1.1",
        "en": {
            "does": ("Quick Shape", "Shape tools", "Clipping mask"),
            "about": (
                "Makes drawing with Grease Pencil quicker. Hold the pen still at the end of a stroke and it "
                "becomes a clean shape; draw lines, polygons and stars you can edit afterwards; bend a "
                "drawing with pins, round its corners and pick separate stroke and fill colors."
            ),
            "news": (
                ("Puppet:", "bend drawings with pins"),
                ("In-betweens", "from one pose to the next"),
                ("Alpha and last 10 colors", "at hand"),
                ("Pen", "faster on big drawings"),
            ),
        },
        "it": {
            "does": ("Quick Shape", "Strumenti forma", "Maschera di ritaglio"),
            "about": (
                "Rende più veloce disegnare con Grease Pencil. Tieni ferma la penna a fine tratto e diventa "
                "una forma pulita; disegna linee, poligoni e stelle modificabili anche dopo; piega un disegno "
                "con i pin, arrotonda gli angoli e scegli colori separati per tratto e riempimento."
            ),
            "news": (
                ("Puppet:", "piega i disegni con i pin"),
                ("Intercalazioni", "da una posa all'altra"),
                ("Alfa e ultimi 10 colori", "a portata di mano"),
                ("Penna", "più veloce sui disegni grandi"),
            ),
        },
        "es": {
            "does": ("Quick Shape", "Herramientas de forma", "Máscara de recorte"),
            "about": (
                "Hace más rápido dibujar con Grease Pencil. Mantén quieto el lápiz al final de un trazo y se "
                "convierte en una forma limpia; dibuja líneas, polígonos y estrellas que puedes editar "
                "después; dobla un dibujo con pines, redondea sus esquinas y elige colores separados para "
                "trazo y relleno."
            ),
            "news": (
                ("Puppet:", "dobla los dibujos con pines"),
                ("Intercalados", "de una pose a la siguiente"),
                ("Alfa y últimos 10 colores", "a mano"),
                ("Pen", "más rápido en dibujos grandes"),
            ),
        },
        "fr": {
            "does": ("Quick Shape", "Outils de forme", "Masque d'écrêtage"),
            "about": (
                "Rend le dessin au Grease Pencil plus rapide. Gardez le stylet immobile à la fin d'un trait "
                "et il devient une forme nette ; dessinez des lignes, polygones et étoiles modifiables "
                "ensuite ; pliez un dessin avec des épingles, arrondissez ses angles et choisissez des "
                "couleurs séparées pour le trait et le remplissage."
            ),
            "news": (
                ("Puppet :", "plier les dessins avec des épingles"),
                ("Intervalles", "d'une pose à l'autre"),
                ("Alpha et 10 dernières couleurs", "sous la main"),
                ("Pen", "plus rapide sur les grands dessins"),
            ),
        },
        "de": {
            "does": ("Quick Shape", "Formwerkzeuge", "Schnittmaske"),
            "about": (
                "Macht das Zeichnen mit Grease Pencil schneller. Halte den Stift am Ende eines Strichs "
                "still, und er wird zur sauberen Form; zeichne Linien, Polygone und Sterne, die sich später "
                "bearbeiten lassen; biege Zeichnungen mit Pins, runde ihre Ecken ab und wähle getrennte "
                "Farben für Strich und Füllung."
            ),
            "news": (
                ("Puppet:", "Zeichnungen mit Pins biegen"),
                ("Zwischenbilder", "von Pose zu Pose"),
                ("Alpha und letzte 10 Farben", "griffbereit"),
                ("Pen", "schneller bei großen Zeichnungen"),
            ),
        },
        "ja": {
            "does": ("クイックシェイプ", "シェイプツール", "クリッピングマスク"),
            "about": (
                "グリースペンシルでの作画を速くします。ストロークの終わりでペンを止めると、きれいな図形に変わります。線、"
                "多角形、星は描いた後でも編集できます。ピンで絵を曲げたり、角を丸めたり、ストロークと塗りの色を別々に選ん"
                "だりできます。"
            ),
            "news": (
                ("Puppet：", "ピンで絵を曲げる"),
                ("中割り", "をポーズの間に作成"),
                ("アルファと最近の 10 色", "をすぐ選べる"),
                ("ペン", "が大きな絵でも速い"),
            ),
        },
        "zh": {
            "does": ("快速形状", "形状工具", "剪切蒙版"),
            "about": (
                "让蜡笔绘画更快。在笔画结尾停住笔，它就会变成规整的形状；绘制之后仍可编辑的直线、多边形和星形；用图钉弯曲"
                "画面，把边角变圆，并分别选择描边和填充的颜色。"
            ),
            "news": (
                ("Puppet：", "用图钉弯曲画面"),
                ("中间帧", "从一个姿势到下一个"),
                ("Alpha 和最近 10 种颜色", "触手可及"),
                ("钢笔", "处理大型画面更快"),
            ),
        },
    },
    "better_image_editor": {
        "name": "Better Image Editor",
        "title": "Better Image Editor",
        "news_version": "1.1",
        "en": {
            "does": ("Paint layers", "Filters and adjustments", "Pixel selection"),
            "about": (
                "Turns Blender's Image Editor into a small painting program: layers with groups, masks and "
                "blend modes, editable text, pixel selections, filters and color adjustments with a live "
                "preview. Textures and materials follow while you paint, without leaving Blender."
            ),
            "news": (
                ("Normal Map", "and PBR maps from an image"),
                ("Layer Styles:", "Outline and Shadow"),
                ("OpenRaster:", "open and save .ora"),
                ("Filters", "up to 3 times faster"),
            ),
        },
        "it": {
            "does": ("Livelli di pittura", "Filtri e regolazioni", "Selezione di pixel"),
            "about": (
                "Trasforma l'Image Editor di Blender in un piccolo programma di pittura: livelli con gruppi, "
                "maschere e metodi di fusione, testo modificabile, selezioni di pixel, filtri e regolazioni "
                "colore con anteprima. Texture e materiali si aggiornano mentre dipingi, senza uscire da "
                "Blender."
            ),
            "news": (
                ("Normal Map", "e mappe PBR da un'immagine"),
                ("Stili livello:", "Contorno e Ombra"),
                ("OpenRaster:", "apri e salva .ora"),
                ("Filtri", "fino a 3 volte più veloci"),
            ),
        },
        "es": {
            "does": ("Capas de pintura", "Filtros y ajustes", "Selección de píxeles"),
            "about": (
                "Convierte el Image Editor de Blender en un pequeño programa de pintura: capas con grupos, "
                "máscaras y modos de fusión, texto editable, selecciones de píxeles, filtros y ajustes de "
                "color con vista previa. Las texturas y los materiales se actualizan mientras pintas, sin "
                "salir de Blender."
            ),
            "news": (
                ("Normal Map", "y mapas PBR de una imagen"),
                ("Estilos de capa:", "Contorno y Sombra"),
                ("OpenRaster:", "abre y guarda .ora"),
                ("Filtros", "hasta 3 veces más rápidos"),
            ),
        },
        "fr": {
            "does": ("Calques de peinture", "Filtres et réglages", "Sélection de pixels"),
            "about": (
                "Transforme l'Image Editor de Blender en petit logiciel de peinture : calques avec groupes, "
                "masques et modes de fusion, texte modifiable, sélections de pixels, filtres et réglages de "
                "couleur avec aperçu. Textures et matériaux suivent pendant que vous peignez, sans quitter "
                "Blender."
            ),
            "news": (
                ("Normal Map", "et cartes PBR d'une image"),
                ("Styles de calque :", "Contour et Ombre"),
                ("OpenRaster :", "ouvrir et enregistrer .ora"),
                ("Filtres", "jusqu'à 3 fois plus rapides"),
            ),
        },
        "de": {
            "does": ("Malebenen", "Filter und Anpassungen", "Pixelauswahl"),
            "about": (
                "Macht aus Blenders Image Editor ein kleines Malprogramm: Ebenen mit Gruppen, Masken und "
                "Mischmodi, bearbeitbarer Text, Pixelauswahl, Filter und Farbanpassungen mit Vorschau. "
                "Texturen und Materialien folgen beim Malen, ohne Blender zu verlassen."
            ),
            "news": (
                ("Normal Map", "und PBR-Maps aus einem Bild"),
                ("Ebenenstile:", "Kontur und Schatten"),
                ("OpenRaster:", ".ora öffnen und speichern"),
                ("Filter", "bis zu 3-mal schneller"),
            ),
        },
        "ja": {
            "does": ("ペイントレイヤー", "フィルターと色調補正", "ピクセル選択"),
            "about": (
                "Blender の画像エディターを小さなペイントソフトに変えます。グループ、マスク、合成モード付きのレイ"
                "ヤー、編集できるテキスト、ピクセル選択、プレビュー付きのフィルターと色調補正。描いている間もテクスチャと"
                "マテリアルが更新され、Blender から出る必要はありません。"
            ),
            "news": (
                ("ノーマルマップ", "と PBR マップを画像から"),
                ("レイヤースタイル：", "輪郭と影"),
                ("OpenRaster：", ".ora を開く・保存"),
                ("フィルター", "が最大 3 倍速く"),
            ),
        },
        "zh": {
            "does": ("绘画图层", "滤镜和调整", "像素选区"),
            "about": (
                "把 Blender 的图像编辑器变成一个小型绘画程序：带群组、蒙版和混合模式的图层，可编辑的文字，像素选"
                "区，以及带预览的滤镜和颜色调整。绘画时纹理和材质会同步更新，无需离开 Blender。"
            ),
            "news": (
                ("法线贴图", "和 PBR 贴图，来自一张图像"),
                ("图层样式：", "轮廓和投影"),
                ("OpenRaster：", "打开和保存 .ora"),
                ("滤镜", "最多快 3 倍"),
            ),
        },
    },
    "better_timeline": {
        "name": "Better Timeline",
        "title": "Better Timeline",
        "news_version": "1.1",
        "en": {
            "does": ("Scrub Bar in the Viewport", "Linked timelines", "Playback buttons"),
            "about": (
                "Helps you move through time. Hold < over the 3D Viewport to scrub the animation and find "
                "your Grease Pencil keys there; keep Timeline, Dope Sheet, Graph Editor and Sequencer lined "
                "up on the same frame; make room or change the length of a whole part in one step."
            ),
            "news": (
                ("Insert / Remove", "frames at any point"),
                ("Retime", "a part to a new length"),
                ("Markers and scene end", "follow along"),
            ),
        },
        "it": {
            "does": ("Scrub Bar nel Viewport", "Timeline collegate", "Pulsanti di riproduzione"),
            "about": (
                "Ti aiuta a muoverti nel tempo. Tieni premuto < sul Viewport 3D per scorrere l'animazione e "
                "trovare lì le chiavi Grease Pencil; tieni Timeline, Dope Sheet, Graph Editor e Sequencer "
                "allineati sullo stesso frame; fai spazio o cambia durata a un intero pezzo in un colpo solo."
            ),
            "news": (
                ("Inserisci / Rimuovi", "frame in ogni punto"),
                ("Riscala", "un pezzo a una nuova durata"),
                ("Marcatori e fine scena", "seguono da soli"),
            ),
        },
        "es": {
            "does": ("Scrub Bar en el Viewport", "Líneas de tiempo vinculadas", "Botones de reproducción"),
            "about": (
                "Te ayuda a moverte por el tiempo. Mantén pulsado < sobre el Viewport 3D para recorrer la "
                "animación y encontrar ahí las claves de Grease Pencil; mantén Timeline, Dope Sheet, Graph "
                "Editor y Sequencer alineados en el mismo fotograma; haz sitio o cambia la duración de toda "
                "una parte de una vez."
            ),
            "news": (
                ("Insertar / Quitar", "fotogramas donde quieras"),
                ("Reajustar", "una parte a otra duración"),
                ("Marcadores y fin de escena", "los siguen"),
            ),
        },
        "fr": {
            "does": ("Scrub Bar dans le Viewport", "Timelines liées", "Boutons de lecture"),
            "about": (
                "Vous aide à vous déplacer dans le temps. Maintenez < sur le Viewport 3D pour parcourir "
                "l'animation et y retrouver les clés Grease Pencil ; gardez Timeline, Dope Sheet, Graph "
                "Editor et Sequencer alignés sur la même image ; faites de la place ou changez la durée de "
                "toute une partie d'un seul coup."
            ),
            "news": (
                ("Insérer / Retirer", "des images n'importe où"),
                ("Réajuster", "la durée d'une partie"),
                ("Marqueurs et fin de scène", "suivent"),
            ),
        },
        "de": {
            "does": ("Scrub Bar im Viewport", "Verknüpfte Timelines", "Wiedergabeknöpfe"),
            "about": (
                "Hilft dir, dich durch die Zeit zu bewegen. Halte < über dem 3D-Viewport gedrückt, um durch "
                "die Animation zu fahren und dort die Grease-Pencil-Keys zu finden; halte Timeline, Dope "
                "Sheet, Graph Editor und Sequencer auf demselben Frame ausgerichtet; schaffe Platz oder "
                "ändere die Länge eines ganzen Abschnitts in einem Schritt."
            ),
            "news": (
                ("Einfügen / Entfernen", "von Frames überall"),
                ("Umtimen:", "Abschnitte neu bemessen"),
                ("Marker und Szenenende", "folgen mit"),
            ),
        },
        "ja": {
            "does": ("ビューポートのスクラブバー", "タイムラインの連動", "再生ボタン"),
            "about": (
                "時間の移動を助けます。3D ビューポートの上で < を押したままにすると、アニメーションをスクラブでき、"
                "グリースペンシルのキーもそこに表示されます。タイムライン、ドープシート、グラフエディター、シーケンサーを"
                "同じフレームにそろえ、間を空けたり、区間全体の長さを一度に変えたりできます。"
            ),
            "news": (
                ("フレームの挿入 / 削除", "をどこでも"),
                ("リタイム：", "区間を新しい長さに"),
                ("マーカーとシーンの終わり", "も一緒に移動"),
            ),
        },
        "zh": {
            "does": ("视口中的拖动条", "联动时间线", "播放按钮"),
            "about": (
                "帮助你在时间中移动。在 3D 视口上按住 < 即可拖动预览动画，并在那里找到蜡笔关键帧；让时间线、动画摄"
                "影表、曲线编辑器和序列编辑器对齐到同一帧；一步就能腾出空间或改变整段的长度。"
            ),
            "news": (
                ("插入 / 移除帧", "可在任意位置"),
                ("重新定时：", "把一段改为新的长度"),
                ("标记和场景结束帧", "随之移动"),
            ),
        },
    },
    "grease_pencil_to_music": {
        "name": "Doodle Music",
        "title": "Doodle Music",
        "url": "https://github.com/Cre-Pan/Grease-Pencil-to-Music/releases/latest",
        "en": {
            "does": ("Draw and hear", "Node desk", "Geometry Nodes"),
            "about": (
                "Draw with Grease Pencil and listen to it: the strokes become music, and the music can drive "
                "the animation in turn, with keyframes, nodes and Geometry Nodes."
            ),
            "news": (),
        },
        "it": {
            "does": ("Disegna e ascolta", "Scrivania a nodi", "Geometry Nodes"),
            "about": (
                "Disegna con Grease Pencil e ascolta: i tratti diventano musica, e la musica può a sua volta "
                "guidare l'animazione, con keyframe, nodi e Geometry Nodes."
            ),
            "news": (),
        },
        "es": {
            "does": ("Dibuja y escucha", "Escritorio de nodos", "Geometry Nodes"),
            "about": (
                "Dibuja con Grease Pencil y escúchalo: los trazos se convierten en música, y la música puede "
                "a su vez guiar la animación, con fotogramas clave, nodos y Geometry Nodes."
            ),
            "news": (),
        },
        "fr": {
            "does": ("Dessiner et écouter", "Bureau à nœuds", "Geometry Nodes"),
            "about": (
                "Dessinez au Grease Pencil et écoutez : les traits deviennent de la musique, et la musique "
                "peut à son tour piloter l'animation, avec des images clés, des nœuds et Geometry Nodes."
            ),
            "news": (),
        },
        "de": {
            "does": ("Zeichnen und hören", "Node-Schreibtisch", "Geometry Nodes"),
            "about": (
                "Zeichne mit Grease Pencil und hör es dir an: Aus den Strichen wird Musik, und die Musik "
                "kann wiederum die Animation steuern, mit Keyframes, Nodes und Geometry Nodes."
            ),
            "news": (),
        },
        "ja": {
            "does": ("描いて聴く", "ノードデスク", "ジオメトリノード"),
            "about": (
                "グリースペンシルで描いて、聴いてみましょう。ストロークが音楽になり、その音楽でキーフレーム、ノード、ジオ"
                "メトリノードを通じてアニメーションを動かすこともできます。"
            ),
            "news": (),
        },
        "zh": {
            "does": ("边画边听", "节点工作台", "几何节点"),
            "about": (
                "用蜡笔绘画，然后聆听：笔画会变成音乐，音乐又能通过关键帧、节点和几何节点来驱动动画。"
            ),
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
    if locale.lower().startswith("zh"):
        # Simplified Chinese only, as in the add-ons.
        return "zh" if locale.lower() in {"zh_hans", "zh_cn"} else "en"
    code = locale.partition("_")[0].lower()
    return code if code in _TEXT else "en"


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


def _linear(t: float) -> float:
    return _clamp01(t)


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
_INFO_SECONDS = 0.7  # the title rises, then the description fades in; back in reverse
_CLOSE_SECONDS = 0.18  # a plain fade, before a button opens something else
_AWAY_SECONDS, _AWAY_STAGGER = 0.42, 0.09  # closing: each card, and the wait before the next
_FRAME_INTERVAL = 1.0 / 60.0


# -----------------------------------------------------------------------------
# Drawing primitives

_SHADER = None
_OPACITY = 1.0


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


def _shade(x, y, w, h, bottom, top) -> None:
    """A rectangle that goes from one colour to another, bottom to top."""
    shader = gpu.shader.from_builtin("SMOOTH_COLOR")
    batch = batch_for_shader(shader, "TRI_STRIP", {
        "pos": ((x, y), (x + w, y), (x, y + h), (x + w, y + h)),
        "color": (_faded(bottom), _faded(bottom), _faded(top), _faded(top)),
    })
    shader.bind()
    batch.draw(shader)


def _segment(x1, y1, x2, y2, width, color) -> None:
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length * width * 0.5, dx / length * width * 0.5
    _fill(((x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)), color)


_FONTS: dict[str, int] = {}


def _font(size: int, font: str) -> int:
    # The bundled fonts have no Japanese or Chinese: Blender's interface font does.
    font_id = _FONTS.get(font, 0) if font == "title" or _language() not in {"ja", "zh"} else 0
    blf.size(font_id, max(6, int(size)))
    return font_id


def _text_width(text: str, size: int, font: str = "regular") -> float:
    return blf.dimensions(_font(size, font), str(text or ""))[0]


def _text(text, x, y, size, color, *, align: str = "LEFT", font: str = "regular") -> float:
    value = str(text or "")
    font_id = _font(size, font)
    width = blf.dimensions(font_id, value)[0]
    if align == "CENTER":
        x -= width * 0.5
    elif align == "RIGHT":
        x -= width
    blf.color(font_id, *_faded(color))
    # Between two pixels, Blender cuts the top row of every letter: a card at rest
    # gets its text on whole pixels, at its real size. Moving cards stay smooth.
    matrix = gpu.matrix.get_model_view_matrix()
    scale, steps = matrix[0][0], (1.0 - matrix[0][0]) / _DEPTH_SCALE
    if abs(matrix[0][1]) < 1e-6 and abs(steps - round(steps)) < 1e-3:
        with gpu.matrix.push_pop():
            gpu.matrix.load_matrix(Matrix.Translation((0.0, 0.0, matrix[2][3])))
            blf.size(font_id, max(6, int(size)) * scale)
            blf.position(font_id, round(matrix[0][3] + x * scale), round(matrix[1][3] + y * scale), 0)
            blf.draw(font_id, value)
    else:
        blf.position(font_id, x, y, 0)
        blf.draw(font_id, value)
    gpu.state.blend_set("ALPHA")  # drawing text turns blending off
    return width


def _ellipsize(text: str, max_width: float, size: int, font: str = "regular") -> str:
    value = " ".join(str(text or "").split())
    if not value or _text_width(value, size, font) <= max_width:
        return value
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _text_width(value[:mid].rstrip() + "…", size, font) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo].rstrip() + "…"


# Words, or single characters of Japanese and Chinese, which has no spaces; a
# closing mark stays with the character before it.
_TOKENS = re.compile(r"[\u3000-\u9fff\uff00-\uffef][、。，．：；！？）」』・ー]*|[^\s\u3000-\u9fff\uff00-\uffef]+[、。，．：；！？）」』]*|\s+")


def _wrap(text: str, max_width: float, size: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for token in _TOKENS.findall(str(text or "")):
        candidate = current + token
        if not current.strip() or token.isspace() or _text_width(candidate, size) <= max_width:
            current = candidate if current or not token.isspace() else ""
            continue
        lines.append(current.rstrip())
        current = token
    if current.strip():
        lines.append(current.rstrip())
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _ellipsize(lines[-1] + " …", max_width, size)
    return lines


# -----------------------------------------------------------------------------
# Colours of the release splashes (7.1 to 9.0). The accent of each card comes
# from its illustration.

_WHITE = (1.0, 1.0, 1.0, 1.0)
_BASE = (0.051, 0.051, 0.051, 1.0)  # 0D0D0D
_DARK = (0.106, 0.106, 0.106, 1.0)
_LINE = (0.165, 0.165, 0.165, 1.0)
_EDGE = (0.45, 0.45, 0.45, 1.0)
_STRONG = (0.80, 0.80, 0.80, 1.0)
_BODY = (0.60, 0.60, 0.60, 1.0)
_MUTED = (0.46, 0.46, 0.46, 1.0)
_LINK = (0.54, 0.54, 0.54, 1.0)
_ACCENT = (0.25, 0.50, 0.72, 1.0)  # 407FB7, without an illustration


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


# -----------------------------------------------------------------------------
# Illustrations and fonts, in ``welcome`` next to this file. Pictures are read
# when the splash opens, uploaded at the first draw and dropped with it. No
# Image datablock is made, so the user's file stays clean.

_FOLDER = Path(__file__).resolve().parent / "welcome"


def _title_font() -> Path:
    """Arial Rounded MT Bold, the title of the release splashes, from the
    computer's own fonts: its licence does not let the add-on carry it. macOS
    has it and so does Office on Windows; elsewhere Nunito, a similar one."""
    home = Path.home()
    folders = (
        Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"), home / "Library/Fonts",
        Path(os.environ.get("WINDIR") or "C:/Windows") / "Fonts",
        Path(os.environ.get("LOCALAPPDATA") or home) / "Microsoft/Windows/Fonts",
        home / ".local/share/fonts", home / ".fonts",
    )
    for folder in folders:
        for name in ("Arial Rounded Bold.ttf", "ARLRDBD.TTF"):
            try:
                if (folder / name).is_file():
                    return folder / name
            except OSError:
                continue
    return _FOLDER / "title.woff2"


def _load_fonts() -> None:
    for name in ("title", "bold", "regular"):
        if name in _FONTS:
            continue
        paths = [_FOLDER / f"{name}.woff2"]
        if name == "title":
            paths.insert(0, _title_font())
        _FONTS[name] = 0  # Blender's interface font
        for path in paths:
            font = blf.load(str(path)) if path.is_file() else -1
            if font >= 0:
                _FONTS[name] = font
                break


def _accent(pixels):
    """The colour that stands out in an illustration, for its card's details."""
    import numpy

    rgb = pixels.reshape(-1, 4)[::7, :3]
    high, low = rgb.max(axis=1), rgb.min(axis=1)
    chroma = high - low
    vivid = (chroma > 0.12) & (high > 0.3)
    if int(vivid.sum()) < 50:
        return _ACCENT
    rgb, high, chroma = rgb[vivid], high[vivid], chroma[vivid]
    red, green, blue = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    hue = numpy.where(
        high == red, ((green - blue) / chroma) % 6.0,
        numpy.where(high == green, (blue - red) / chroma + 2.0, (red - green) / chroma + 4.0))
    # The hue with the most vivid pixels wins, counting its neighbours too.
    slots = (hue * 4.0).astype(int) % 24
    weight = chroma * chroma * high
    totals = numpy.bincount(slots, weights=weight, minlength=24)
    totals = totals + 0.5 * (numpy.roll(totals, 1) + numpy.roll(totals, -1))
    chosen = slots == int(totals.argmax())
    color = numpy.average(rgb[chosen], axis=0, weights=weight[chosen])
    # Same hue, bright enough to read on the card and never neon.
    color = color / max(1e-4, float(color.max())) * 0.90
    color = color + (float(color.max()) - color) * 0.18
    accent = (float(color[0]), float(color[1]), float(color[2]), 1.0)
    for _step in range(12):
        if (_luminance(accent) + 0.05) / (_luminance(_BASE) + 0.05) >= 5.0:
            break
        accent = _mix(accent, _WHITE, 0.08)
    return accent


def _load_art() -> dict:
    art = {}
    for addon_id in TABS:
        path = _FOLDER / f"{addon_id}.webp"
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
                art[addon_id] = (width, height, pixels, _accent(pixels))
        except (ImportError, *_ERRORS) as exc:
            print(f"[{OWNER}] splash: could not read {path.name}: {exc}")
    return art


def _art_texture(state, addon_id: str):
    texture = state.textures.get(addon_id)
    if texture is None and addon_id in state.art:
        width, height, pixels, _color = state.art.pop(addon_id)
        texture = gpu.types.GPUTexture(
            (width, height), format="RGBA16F", data=gpu.types.Buffer("FLOAT", len(pixels), pixels))
        state.textures[addon_id] = texture
    return texture


def _picture(texture, x, y, w, h, radius) -> None:
    """Fill the rectangle with the picture, cropped to fit, top corners rounded."""
    points = [(x, y), (x + w, y)]
    points += [point for point in _round_rect_points(x, y, w, h, radius) if point[1] > y + h * 0.5]
    scale = max(w / texture.width, h / texture.height)
    span_u, span_v = w / (texture.width * scale), h / (texture.height * scale)
    # Too tall a picture loses its bottom, where it fades into the card.
    coords = [((px - x) / w * span_u + (1.0 - span_u) * 0.5, 1.0 - (y + h - py) / h * span_v) for px, py in points]
    shader = gpu.shader.from_builtin("IMAGE_COLOR")
    batch = batch_for_shader(shader, "TRI_FAN", {"pos": points, "texCoord": coords})
    shader.bind()
    shader.uniform_sampler("image", texture)
    shader.uniform_float("color", (1.0, 1.0, 1.0, _OPACITY))
    batch.draw(shader)


# -----------------------------------------------------------------------------
# The deck: one card per add-on. The cards behind peek out above the front one
# with their name. Flipping slides the front card away; going back returns it.

_CARD_W, _CARD_H = 800.0, 520.0
_TAB_H, _ART_H = 34.0, 330.0
_TITLE_Y, _TITLE_RAISED = -322.0, -98.0
_DEPTH_SCALE = 0.045


def _peek(depth: float) -> float:
    """How far (unscaled) the top of a card at ``depth`` rises above the front one."""
    return _TAB_H * (depth - _DEPTH_SCALE * 0.5 * depth * (depth + 1.0))


_DECK_H = _CARD_H + _peek(len(TABS) - 1.0)


class _State:
    def __init__(self, tab: str, pending, art=None) -> None:
        # The deck starts from the card that was asked for, the others follow.
        start = TABS.index(tab) if tab in TABS else 0
        self.order = TABS[start:] + TABS[:start]
        self.position = 0
        self.pending = set(pending or ())
        self.hover = ""
        self.hitboxes: dict[str, tuple[float, float, float, float]] = {}
        self.motion = _Motion()
        self.info = ""  # the card whose description is open
        self.closing = ""  # "fade" or "deck" while the splash goes away
        self.close_from = 0.0
        self.art = dict(art or {})
        self.accents = {addon_id: item[3] for addon_id, item in self.art.items()}
        self.textures: dict = {}
        self.flip_seconds = _FLIP_SECONDS
        self.motion.trigger("open", _OPEN_SECONDS)

    @property
    def tab(self) -> str:
        return self.order[self.position]

    def can_step(self, amount: int) -> bool:
        return 0 <= self.position + amount < len(self.order)

    def go_to(self, position: int) -> None:
        position = max(0, min(len(self.order) - 1, position))
        distance = abs(position - self.position)
        if distance:
            self.info = ""
            self.position = position
            self.flip_seconds = _FLIP_SECONDS + 0.12 * (distance - 1)

    def step(self, amount: int) -> None:
        """Flip ``amount`` cards forward, or back when negative, up to the ends."""
        self.go_to(self.position + amount)

    def set_tab(self, tab: str) -> None:
        if tab in self.order:
            self.go_to(self.order.index(tab))

    def toggle_info(self) -> None:
        self.info = "" if self.info else self.tab

    def close(self, *, fade: bool) -> None:
        self.closing = "fade" if fade else "deck"
        self.close_from = self.motion.value("deck", self.position, self.flip_seconds, _ease_in_out_cubic)
        left = len(self.order) - 1 - math.floor(self.close_from)
        self.motion.trigger("close", _CLOSE_SECONDS if fade else _AWAY_SECONDS + _AWAY_STAGGER * left)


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
        "heading": max(12, round(50 * scale)), "body": max(6, round(14 * scale)),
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


def _hit(state, layout, key, x, y, w, h) -> float:
    """Make a rectangle in card space clickable; returns its hover amount."""
    if layout["live"]:
        state.hitboxes[key] = (x + layout["cx"], y + layout["top"], w, h)
    return _hover(state, key)


def _button(state, layout, key, x, y, w, h, label, fill, color, *, outline=None) -> None:
    scale = layout["scale"]
    hover = _hit(state, layout, key, x, y, w, h)
    if outline is not None:
        _rect(x, y, w, h, 6.0 * scale, _mix(outline, _WHITE, 0.12 * hover))
        edge = max(1.0, 1.2 * scale)
        x, y, w, h = x + edge, y + edge, w - edge * 2.0, h - edge * 2.0
    _rect(x, y, w, h, 6.0 * scale, _mix(fill, _WHITE, (0.12 if outline is not None else 0.25) * hover))
    size = layout["small"]
    if outline is not None:
        color = _mix(color, _WHITE, 0.6 * hover)
    _text(_ellipsize(label, w - 16.0 * scale, size, "bold"), x + w * 0.5, y + h * 0.5 - size * 0.36, size,
          color, align="CENTER", font="bold")


def _link(state, layout, key, x, y, label) -> None:
    """Underlined text, as *Discover More...* in the release splashes."""
    scale, size = layout["scale"], layout["body"]
    width = _text_width(label, size)
    hover = _hit(state, layout, key, x - 6.0 * scale, y - 8.0 * scale, width + 12.0 * scale, 27.0 * scale)
    color = _mix(_LINK, _WHITE, 0.7 * hover)
    _text(label, x, y, size, color)
    _rect(x, y - 4.0 * scale, width, max(1.0, scale), 0.0, color)


def _info_shown(state, addon_id) -> float:
    """0 with the illustration in view, 1 with the description open."""
    return state.motion.value(f"info:{addon_id}", 1.0 if state.info == addon_id else 0.0, _INFO_SECONDS, _linear)


def _draw_about(state, layout, addon_id, about, shown) -> None:
    """The description over the illustration, under the raised title."""
    scale = layout["scale"]
    x, w, pad = -layout["w"] * 0.5, layout["w"], 44.0 * scale
    top, bottom = -_TAB_H * scale, -_ART_H * scale
    if state.info == addon_id:
        if layout["live"]:
            state.hitboxes["info"] = (0.0, 0.0, -1.0, -1.0)  # the button wins the click
        _hit(state, layout, "info_close", x, bottom, w, top - bottom)
    if shown <= 0.0:
        return
    with _opacity(_ease_in_out_cubic(shown / 0.7)):
        # A veil over the whole illustration, without an edge at the bottom.
        veil, corner, fade = (*_BASE[:3], 0.90), 10.0 * scale, 60.0 * scale
        corners = _round_rect_points(x, -layout["h"], w, layout["h"], corner)
        _fill(((x, -corner), (x + w, -corner), *corners[len(corners) // 2:]), veil)
        _rect(x, bottom + fade, w, -corner - bottom - fade, 0.0, veil)
        _shade(x, bottom, w, fade, (*_BASE[:3], 0.0), veil)
    text = _ease_in_out_cubic((shown - 0.45) / 0.55)
    if text <= 0.0:
        return
    with _opacity(text):
        size, line_h = max(7, round(17 * scale)), 27.0 * scale
        y = (_TITLE_RAISED - 48.0) * scale
        for line in _wrap(about, w - pad * 2.0, size, 7):
            _text(line, x + pad, y, size, _STRONG)
            y -= line_h


def _draw_info_button(state, layout, title_y, accent, shown) -> None:
    scale = layout["scale"]
    radius, cx, cy = 13.0 * scale, layout["w"] * 0.5 - 57.0 * scale, title_y + 17.0 * scale
    hover = _hit(state, layout, "info", cx - radius, cy - radius, radius * 2.0, radius * 2.0)
    edge = max(1.0, 1.3 * scale)
    _rect(cx - radius, cy - radius, radius * 2.0, radius * 2.0, radius,
          _mix(_mix(_LINK, _WHITE, 0.7 * hover), accent, shown))
    inner = radius - edge
    _rect(cx - inner, cy - inner, inner * 2.0, inner * 2.0, inner,
          _mix(_mix(_BASE, _WHITE, 0.12 * hover), accent, shown))
    ink = _mix(_mix(_STRONG, _WHITE, hover), _BASE, shown)
    thick = 2.4 * scale
    _rect(cx - thick * 0.5, cy - 6.0 * scale, thick, 8.0 * scale, 0.0, ink)
    _rect(cx - thick * 0.5, cy + 4.0 * scale, thick, thick, 0.0, ink)


def _draw_content(state, layout, addon_id, installed) -> None:
    scale, size, small = layout["scale"], layout["body"], layout["small"]
    data, text = _ADDONS[addon_id], _addon_text(addon_id)
    x, w = -layout["w"] * 0.5, layout["w"]
    pad, row_h = 44.0 * scale, 27.0 * scale
    accent = state.accents.get(addon_id, _ACCENT)
    is_installed = addon_id in installed
    is_home = addon_id == "frame_by_plane" and is_installed

    shown = _info_shown(state, addon_id)
    _draw_about(state, layout, addon_id, text["about"], shown)

    # Title, with the version its news belong to in the illustration's colour. It
    # rises to make room for the description.
    y = (_TITLE_Y + (_TITLE_RAISED - _TITLE_Y) * _ease_in_out_cubic(shown / 0.75)) * scale
    width = _text(data["title"], x + pad - 2.0 * scale, y, layout["heading"], _WHITE, font="title")
    if data.get("news_version"):
        _text(data["news_version"], x + pad + width + 34.0 * scale, y, layout["heading"], accent, font="title")

    _draw_info_button(state, layout, y, accent, shown)

    # Three columns: start (or what it does), news, links.
    top = -368.0 * scale
    first = top - 30.0 * scale
    left, middle, right = x + pad, x + 280.0 * scale, x + 592.0 * scale
    side_w = x + w - pad - right

    _text(_t("start" if is_home else "does"), left, top, small, _MUTED, font="bold")
    if is_home:
        actions = [(key, _t(key)) for key, idname in _ACTIONS if _operator_exists(idname)]
        for index, (key, label) in enumerate(actions):
            _button(state, layout, key, left, first - 16.0 * scale - index * 42.0 * scale, 196.0 * scale, 34.0 * scale,
                    label, _DARK, _STRONG, outline=_LINE)
    else:
        for index, label in enumerate(text["does"]):
            _text(label, left, first - index * row_h, size, _BODY)

    if is_installed and text["news"]:
        _text(_t("news").format(version=data["news_version"]), middle, top, small, _MUTED, font="bold")
        for index, (strong, rest) in enumerate(text["news"]):
            line_y = first - index * 24.0 * scale
            offset = _text(strong, middle, line_y, size, _STRONG, font="bold") + size * 0.3
            _text(_ellipsize(rest, right - middle - offset - 14.0 * scale, size), middle + offset, line_y, size, _BODY)
    elif not is_installed:
        _text(_t("not_installed"), middle, top, small, _MUTED, font="bold")
        line_y = first
        for line in _wrap(_t("free" if _online() else "offline"), 270.0 * scale, size, 4):
            _text(line, middle, line_y, size, _BODY)
            line_y -= 20.0 * scale

    # Links, then one button on its own.
    online = _online()
    links = []
    if online and is_home:
        links.append(("all_news", _t("all_news")))
    if online and is_installed:
        links.append(("report", _t("report")))
    if links:
        _text(_t("links"), right, top, small, _MUTED, font="bold")
    for index, (key, label) in enumerate(links):
        _link(state, layout, key, right, first - index * row_h, label)
    main = ""
    if is_home and _operator_exists(_TUTORIAL):
        main = "tutorial"
    elif not is_installed and online:
        main = "download"
    if main:
        button_y = first - (90.0 if links else 16.0) * scale
        _button(state, layout, main, right, button_y, side_w, 36.0 * scale, _t(main), accent, _BASE)


def _draw_one(state, layout, addon_id, installed, *, depth=0.0, away=0.0, opacity=1.0, rise=1.0,
              content=True) -> None:
    """One card at ``depth`` in the deck, or leaving it (``away`` 0 to 1)."""
    scale = layout["scale"]
    w, h, radius = layout["w"], layout["h"], 10.0 * scale
    tab_h, art_h = _TAB_H * scale, _ART_H * scale
    x, edge = -w * 0.5, max(1.0, 1.2 * scale)
    lift = 5.0 * scale * _hover(state, f"tab:{addon_id}") if depth > 0.5 else 0.0
    placed = _placed(
        layout["cx"] - 430.0 * scale * away,
        layout["top"] + _peek(depth) * scale * rise - 50.0 * scale * away + lift,
        1.0 - _DEPTH_SCALE * depth, math.radians(9.0) * away,
    )
    with _opacity(opacity), placed:
        for spread, alpha in ((14.0, 0.05), (8.0, 0.07), (4.0, 0.10)):
            grow = spread * scale
            _rect(x - grow, -h - grow * 1.3, w + grow * 2.0, h + grow * 2.0, radius + grow, (0.0, 0.0, 0.0, alpha))
        # A thin edge, lighter on top, as in the release splashes.
        _rect(x - edge, -h - edge, w + edge * 2.0, h + edge * 2.0, radius + edge, _LINE)
        _rect(x - edge, -radius * 2.0, w + edge * 2.0, radius * 2.0 + edge, radius + edge, _EDGE)
        _rect(x, -h, w, h, radius, _BASE)
        texture = _art_texture(state, addon_id)
        clear = (*_BASE[:3], 0.0)
        if texture is not None:
            _picture(texture, x, -art_h, w, art_h, radius)
            # The illustration fades into the card, under the title.
            _shade(x, -art_h - 1.0, w, 50.0 * scale, _BASE, (*_BASE[:3], 0.85))
            _shade(x, -art_h - 1.0 + 50.0 * scale, w, 110.0 * scale, (*_BASE[:3], 0.85), clear)
            dark = (*_BASE[:3], 0.45)
            _shade(x, -tab_h - 24.0 * scale, w, tab_h + 24.0 * scale - radius, clear, dark)
            corners = _round_rect_points(x, -h, w, h, radius)
            _fill(((x, -radius), (x + w, -radius), *corners[len(corners) // 2:]), dark)
        if content:
            _draw_content(state, layout, addon_id, installed)
        size = layout["small"]
        base = -tab_h * 0.5 - size * 0.36
        _text(_ADDONS[addon_id]["name"], x + 16.0 * scale, base, size, _WHITE, font="bold")
        version = _installed_version(addon_id) if addon_id in installed else _t("not_installed")
        _text(version, x + w - (44.0 if depth < 0.5 else 16.0) * scale, base, size, (1.0, 1.0, 1.0, 0.8),
              align="RIGHT", font="bold")
        dim = min(0.6, depth * 0.16) * (1.0 - 0.6 * _hover(state, f"tab:{addon_id}"))
        if dim > 0.0:
            _rect(x - edge, -h - edge, w + edge * 2.0, h + edge * 2.0, radius + edge, (0.0, 0.0, 0.0, dim))


def _draw_controls(state, layout) -> None:
    """The close button and the arrows: they stay in place while cards move."""
    scale, cx = layout["scale"], layout["cx"]

    def control(key, x, y, radius, strokes, fill, enabled=True) -> None:
        hover = _hover(state, key) if enabled else 0.0
        if enabled:
            state.hitboxes[key] = (x - radius, y - radius, radius * 2.0, radius * 2.0)
        ink = _STRONG if enabled else _mix(fill, _STRONG, 0.18)
        _rect(x - radius, y - radius, radius * 2.0, radius * 2.0, radius, _mix(fill, _WHITE, 0.18 * hover))
        arm = radius * 0.34
        for x1, y1, x2, y2 in strokes:
            _segment(x + x1 * arm, y + y1 * arm, x + x2 * arm, y + y2 * arm, max(1.4, 1.7 * scale),
                     _mix(ink, _WHITE, hover))

    control("x", cx + layout["w"] * 0.5 - 20.0 * scale, layout["top"] - _TAB_H * 0.5 * scale, 11.0 * scale,
            ((-1.0, -1.0, 1.0, 1.0), (-1.0, 1.0, 1.0, -1.0)), (0.0, 0.0, 0.0, 0.55))
    y, size = layout["top"] - layout["h"] + 24.0 * scale, layout["small"]
    control("previous", cx - 40.0 * scale, y, 13.0 * scale, ((0.5, 1.0, -0.5, 0.0), (-0.5, 0.0, 0.5, -1.0)), _DARK,
            state.can_step(-1))
    control("next", cx + 40.0 * scale, y, 13.0 * scale, ((-0.5, 1.0, 0.5, 0.0), (0.5, 0.0, -0.5, -1.0)), _DARK,
            state.can_step(1))
    _text(f"{state.position + 1} / {len(state.order)}", cx, y - size * 0.36, size, _BODY, align="CENTER")


def _draw_card(context, region, state: _State) -> None:
    _load_fonts()
    layout = _compute_layout(context, region)
    state.hitboxes.clear()
    installed = installed_ids(context)
    count = len(state.order)
    opened = state.motion.elapsed("open")
    appear = _ease_out_cubic(opened / 0.3) if opened is not None else 1.0
    shown = controls = appear
    position = state.motion.value("deck", state.position, state.flip_seconds, _ease_in_out_cubic)
    front = max(0, min(count - 1, math.floor(position + 1e-4)))
    # How far each card has gone: 0 in the deck, 1 out of it.
    gone = {front: _clamp01(position - front)}
    if gone[front] < 1e-3:
        gone[front] = 0.0
    if state.closing:
        elapsed = state.motion.elapsed("close")
        if state.closing == "fade":
            shown = controls = appear = 1.0 - _ease_out_cubic(elapsed / _CLOSE_SECONDS) if elapsed is not None else 0.0
        else:
            # The cards left go away in turn, as if flipped one after the other.
            front = max(0, min(count - 1, math.floor(state.close_from + 1e-4)))
            total = _AWAY_SECONDS + _AWAY_STAGGER * (count - 1 - front)
            elapsed = total if elapsed is None else elapsed
            started = _clamp01(state.close_from - front)
            for index in range(front, count):
                gone[index] = _ease_in_out_cubic((elapsed - _AWAY_STAGGER * (index - front)) / _AWAY_SECONDS)
            gone[front] = started + (1.0 - started) * gone[front]
            shown = 1.0 - _ease_in_out_cubic((elapsed - total + 0.35) / 0.35)
            controls = 1.0 - _clamp01(elapsed / 0.12)
    layout["live"] = not state.closing and gone[front] == 0.0
    gpu.state.blend_set("ALPHA")
    try:
        with _opacity(shown):
            _rect(0.0, 0.0, layout["region_w"], layout["region_h"], 0.0, (0.0, 0.0, 0.0, 0.45))
        with _opacity(appear), _translated(0.0, (appear - 1.0) * 14.0 * layout["scale"]):
            # The controls come first in the hitboxes, so they win the click.
            for key in ("x", "next", "previous"):
                state.hitboxes[key] = (0.0, 0.0, -1.0, -1.0)
            depths, depth = {}, 0.0
            for index in range(front, count):
                depths[index] = depth
                depth += 1.0 - gone.get(index, 0.0)
            for index in range(count - 1, front - 1, -1):
                away, depth = gone.get(index, 0.0), depths[index]
                if away >= 1.0:
                    continue
                # The deck opens like a fan: the cards behind rise one by one.
                rise = 1.0 if opened is None else _ease_out_cubic(_clamp01((opened - 0.12 - 0.05 * depth) / 0.35))
                _draw_one(state, layout, state.order[index], installed, depth=depth, away=away, rise=rise,
                          opacity=1.0 - _clamp01((away - 0.35) / 0.5),
                          content=index == front or depth < index - front)
            if controls > 0.0:
                with _opacity(controls):
                    _draw_controls(state, layout)
        left, top = layout["cx"] - layout["w"] * 0.5, layout["top"]
        state.hitboxes["card"] = (left, top - layout["h"], layout["w"], layout["h"])
        if layout["live"]:
            for depth in range(1, count - front):
                scale = 1.0 - _DEPTH_SCALE * depth
                width, height = layout["w"] * scale, _TAB_H * layout["scale"] * scale
                state.hitboxes[f"tab:{state.order[front + depth]}"] = (
                    layout["cx"] - width * 0.5, top + _peek(depth) * layout["scale"] - height, width, height)
    finally:
        gpu.state.blend_set("NONE")


# Buttons of the Frame By Plane card, with the operator each one opens.
_ACTIONS = (
    ("import", "fbp.import_sequence"),
    ("psd", "fbp.import_psd"),
)
_TUTORIAL = "fbp.live_tutorial"
_OPERATORS = {**dict(_ACTIONS), "tutorial": _TUTORIAL}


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
        # A 3D Viewport of any size, as it grows for the cards; then an Image
        # Editor when it is large enough.
        largest = max(area.width * area.height for area in areas)
        preferred = [area for area in areas if area.type == "VIEW_3D"] or [
            area for area in areas if area.type == "IMAGE_EDITOR" and area.width * area.height >= largest * 0.45]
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
# Room for the cards: the 3D Viewport grows before they appear and shrinks back
# to its place after they are gone. The borders between the editors really move,
# a step per frame, as if someone dragged them: the other editors end up as thin
# strips, and every border goes back to where it was.

_GROW_SECONDS = 0.55
_HEAVY_SECONDS = 0.08  # a redraw slower than this (12 a second) makes the movement jerky
_SETTLE_TICKS = 40  # frames to put each border exactly in its place at the end
_GROWTH = None  # the movement on screen
_ROOM = None  # a Viewport that has grown, to shrink back later


class _Border:
    """A border that moves as one: the editors' sides that lie on it."""

    __slots__ = ("axis", "side", "across", "start", "end", "depth")

    def __init__(self, axis, side, across, start, end, depth) -> None:
        self.axis = axis  # 0: a vertical border, moves along x
        self.side = side  # (editor index, 0 low or 1 high): where to read its position
        self.across = across  # index of an editor along it: where to take hold of it
        self.start, self.end, self.depth = start, end, depth


def _rects(screen):
    return [(area.x, area.y, area.x + area.width, area.y + area.height) for area in screen.areas]


def _find_borders(rects, main: int, thin: int) -> list:
    """The borders to move so that the editor ``main`` pushes the others aside."""
    borders = []
    touch = 8  # editors are a few pixels apart
    for axis in (0, 1):
        other = 1 - axis
        sides = [(index, high) for index in range(len(rects)) for high in (0, 1)]
        parent = {side: side for side in sides}

        def place(side, axis=axis):
            return rects[side[0]][axis + 2 * side[1]]

        def group(side, parent=parent):
            while parent[side] != side:
                side = parent[side]
            return side

        for number, side in enumerate(sides):
            for mate in sides[number + 1:]:
                a, b = rects[side[0]], rects[mate[0]]
                if (abs(place(side) - place(mate)) <= touch
                        and min(a[other + 2], b[other + 2]) - max(a[other], b[other]) >= -touch):
                    parent[group(side)] = group(mate)
        members: dict = {}
        for side in sides:
            members.setdefault(group(side), []).append(side)

        for high in (1, 0):  # towards the right or the top, then the left or the bottom
            limit = max(rect[axis + 2] for rect in rects) if high else min(rect[axis] for rect in rects)
            depths: dict = {}

            def depth(key, high=high, limit=limit, depths=depths, members=members, group=group, place=place,
                      axis=axis) -> int:
                """Room that the editors beyond a border need when they are thin."""
                if key not in depths:
                    depths[key] = 0
                    needed = 0
                    for index, side_high in members[key]:
                        if side_high == high:
                            continue
                        size = min(thin, rects[index][axis + 2] - rects[index][axis])
                        beyond = (index, high)
                        if abs(place(beyond) - limit) > touch:
                            size += 3 + depth(group(beyond))
                        needed = max(needed, size)
                    depths[key] = needed
                return depths[key]

            if abs(place((main, high)) - limit) <= touch:
                continue
            depth(group((main, high)))
            for key, needed in depths.items():
                side = members[key][0]
                start = place(side)
                end = limit - needed if high else limit + needed
                if (end - start) * (1 if high else -1) > 0:
                    across = max((item[0] for item in members[key]),
                                 key=lambda index: rects[index][other + 2] - rects[index][other])
                    borders.append(_Border(axis, side, across, start, end, needed))
    return borders


def _hold_borders(window) -> bool:
    """Let ``screen.area_move`` run wherever the pointer is.

    Blender allows it only when no region is under the pointer. Entering and
    leaving the full screen clears that, and nothing is drawn in between.
    """
    def allowed() -> bool:
        with bpy.context.temp_override(window=window, screen=window.screen):
            return bpy.ops.screen.area_move.poll()

    if allowed():
        return True
    for _step in range(2):
        area = max(window.screen.areas, key=lambda item: item.width * item.height)
        region = next(item for item in area.regions if item.type == "WINDOW")
        with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region):
            bpy.ops.screen.screen_full_area()
    return allowed()


class _Growth:
    def __init__(self, window, area) -> None:
        rects = _rects(window.screen)
        thin = round(30.0 * max(0.5, float(bpy.context.preferences.system.ui_scale)))
        # Editors are looked up again at each step: only names and numbers are kept.
        self.window_ptr = window.as_pointer()
        self.screen = window.screen.name
        self.kinds = [item.type for item in window.screen.areas]
        self.borders = _find_borders(rects, rects.index((area.x, area.y, area.x + area.width, area.y + area.height)),
                                     thin)
        self.done = None
        self.back = False
        self.seconds = 0.0 if window.screen.is_animation_playing else _GROW_SECONDS
        self.started = 0.0
        self.settling = 0
        self.asked = 0.0  # when the last trial redraw was asked for
        self.redraws: list = []

    def run(self, done, *, back: bool = False) -> None:
        global _GROWTH
        self.done, self.back = done, back
        self.started, self.settling = 0.0, 0
        _GROWTH = self
        if not bpy.app.timers.is_registered(_growth_tick):
            # Always from a timer: never while an operator runs in one of the editors.
            bpy.app.timers.register(_growth_tick, first_interval=0.0)

    def _try_out(self, window, now: float) -> bool:
        """Time a few redraws before moving; whether that is done.

        In a heavy project the borders jump to their place instead of moving.
        """
        if self.asked:
            self.redraws.append(now - self.asked)
        slow = [seconds for seconds in self.redraws if seconds > _HEAVY_SECONDS]
        if len(self.redraws) >= 3 or len(slow) >= 2:
            # One slow redraw is only the first one, which loads what it draws.
            if len(slow) >= 2:
                self.seconds = 0.0
            return True
        for area in window.screen.areas:
            area.tag_redraw()
        self.asked = time.monotonic()
        return False

    def undo(self) -> None:
        """Put the borders back at once, even while the add-on is going away."""
        self.back, self.seconds, self.settling = True, 0.0, 0

        def tick():
            try:
                return self.step()
            except Exception as exc:
                print(f"[{OWNER}] splash: could not move the editors: {exc}")
                return None

        bpy.app.timers.register(tick, first_interval=0.0)

    def _move(self, window, border, rects, goal: int) -> bool:
        """Bring a border to ``goal``; whether it was already there."""
        axis, other = border.axis, 1 - border.axis
        place = rects[border.side[0]][axis + 2 * border.side[1]]
        # Two borders that meet would become one for Blender.
        taken = {rect[axis + 2 * high] + shift for index, rect in enumerate(rects) for high in (0, 1)
                 for shift in range(-4, 5) if abs(rect[axis + 2 * high] - place) > 8}
        if goal != border.start:
            step = 1 if place > goal else -1
            while goal in taken and goal != place:
                goal += step
        if goal == place:
            return True
        along = (rects[border.across][other] + rects[border.across][other + 2]) // 2
        # The border itself lies in the gap beside the editor.
        point = (place - 1 + 2 * border.side[1], along)
        if axis:
            point = (along, place - 1 + 2 * border.side[1])
        if _hold_borders(window):
            with bpy.context.temp_override(window=window, screen=window.screen):
                bpy.ops.screen.area_move(x=point[0], y=point[1], delta=goal - place)
        return False

    def step(self):
        """One frame: seconds until the next one, ``None`` at the end."""
        window = next((item for item in bpy.context.window_manager.windows if item.as_pointer() == self.window_ptr),
                      None)
        if window is None:
            return None
        if window.screen.name != self.screen:
            return 0.25  # another workspace or a full screen: go on when it is back
        if [area.type for area in window.screen.areas] != self.kinds:
            return None
        now = time.monotonic()
        if not self.started:
            if not self.back and not self._try_out(window, now):
                return 0.0
            self.started = now
        progress = _clamp01((now - self.started) / self.seconds) if self.seconds else 1.0
        amount = _ease_in_out_cubic(1.0 - progress if self.back else progress)
        still = True
        # Growing, the outer borders make room first; shrinking, the inner ones do.
        for border in sorted(self.borders, key=lambda item: item.depth, reverse=self.back):
            goal = round(border.start + (border.end - border.start) * amount)
            still = self._move(window, border, _rects(window.screen), goal) and still
        if progress >= 1.0:
            self.settling += 1
            if still or self.settling > (_SETTLE_TICKS if self.back else 2):
                return None
        return 0.004


def _growth_tick():
    global _GROWTH
    growth = _GROWTH
    if growth is None:
        return None
    try:
        delay = growth.step()
    except Exception as exc:  # for example the window was closed meanwhile
        print(f"[{OWNER}] splash: could not move the editors: {exc}")
        delay = None
    if delay is None and _GROWTH is growth:
        _GROWTH = None
        done, growth.done = growth.done, None
        if done is not None:
            done()
        return 0.0 if _GROWTH is not None else None
    return delay


def _make_growth(window, area):
    """The movement that gives the cards room, ``None`` when there is none to make."""
    try:
        if area.type != "VIEW_3D" or window.screen.show_fullscreen:
            return None
        growth = _Growth(window, area)
    except _ERRORS:
        return None
    return growth if growth.borders else None


def _shrink_back(done=None, *, animate: bool = True) -> None:
    global _GROWTH, _ROOM
    room, _ROOM = _ROOM, None
    if not animate:
        room = room or _GROWTH  # it may be on its way back already
        _GROWTH = None
        if room is not None:
            room.undo()
    elif room is not None:
        room.run(done, back=True)
    elif done is not None:
        done()


@bpy.app.handlers.persistent
def _drop_growth(*_args) -> None:
    """A file was opened: its editors are other ones."""
    global _GROWTH, _ROOM
    _GROWTH = _ROOM = None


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
        if _GROWTH is not None and _GROWTH.screen == window.screen.name:
            # Still shrinking back from the last time: open again after that.
            before, auto = _GROWTH.done, bool(self.auto)

            def done() -> None:
                if before is not None:
                    before()
                open_splash(None, tab or None, auto=auto)

            _GROWTH.done = done
            return {"FINISHED"}
        growth = None if self.grown or _GROWTH is not None else _make_growth(window, area)
        if growth is not None:
            self._make_room(growth, window, tab, bool(self.auto))
            return {"FINISHED"}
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
        self.then = ""  # operator to open once the splash is gone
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

    @staticmethod
    def _make_room(growth, window, tab, auto) -> None:
        """Grow the Viewport, then open the splash on it."""
        asked = {"tab": tab, "auto": auto}

        def show(other, pending=()) -> None:
            asked["tab"] = other or asked["tab"]
            asked["auto"] = asked["auto"] or bool(pending)

        def close() -> None:
            _registry()["active"] = None
            _shrink_back(animate=False)

        def done() -> None:
            _registry()["active"] = None
            try:
                target = _target(bpy.context)
                category, name = SPLASH_IDNAME.split(".", 1)
                with bpy.context.temp_override(window=window, area=target[1], region=target[2]):
                    getattr(getattr(bpy.ops, category), name)("INVOKE_DEFAULT", grown=True, **asked)
            except _ERRORS as exc:
                print(f"[{OWNER}] could not open the splash: {exc}")
            if _OPERATOR is None:
                _shrink_back()

        global _ROOM
        _ROOM = growth
        _registry()["active"] = {"owner": OWNER, "api": API, "show": show, "close": close}
        growth.run(done)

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

    def _finish(self, context, *, animate: bool = True) -> None:
        global _OPERATOR
        del context
        self._give_back(animate)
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

    def _give_back(self, animate: bool) -> None:
        """Return the Viewport to its place, then open what a button asked for."""
        idname, self.then = getattr(self, "then", ""), ""

        def after() -> None:
            if idname:
                bpy.app.timers.register(lambda: _open_operator(idname), first_interval=0.05)

        _shrink_back(after, animate=animate)

    def _start_close(self, *, fade: bool = False) -> None:
        if self.state.closing:
            return
        self.state.close(fade=fade)
        self._refresh()

    def cancel(self, context) -> None:
        self._finish(context)

    def _run(self, key: str) -> None:
        state = self.state
        if key.startswith("tab:"):
            state.set_tab(key[4:])
        elif key in {"next", "previous"}:
            state.step(1 if key == "next" else -1)
        elif key == "info":
            state.toggle_info()
        elif key == "info_close":
            state.info = ""
        elif key == "x":
            self._start_close()
        elif key == "download":
            _open_url(_ADDONS.get(state.tab, {}).get("url") or RELEASES_URL)
        elif key == "all_news":
            _open_url(EXTENSIONS_URL)
        elif key == "report":
            _open_url(SUPPORT_URL)
        elif key in _OPERATORS:
            self.then = _OPERATORS[key]
            self._start_close(fade=True)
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
        if event.value == "PRESS" and (event.type == "I" or (event.type == "ESC" and state.info)):
            state.toggle_info()
            self._refresh()
            return {"RUNNING_MODAL"}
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
                "grown": BoolProperty(name="Viewport Grown", default=False, options={"SKIP_SAVE", "HIDDEN"}),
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
        # Persistent: Blender may be starting with a file to open.
        bpy.app.timers.register(_auto_tick, first_interval=max(0.0, float(delay)), persistent=True)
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

_JOINED: dict = {}


@bpy.app.handlers.persistent
def _join(*_args) -> None:
    """Join the shared registry, again after each file: Blender empties it."""
    if _JOINED:
        _providers()[OWNER] = _JOINED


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
    _JOINED.update({
        "id": OWNER,
        "api": API,
        "version": str(version or OWNER_VERSION),
        "idname": SPLASH_IDNAME,
        "pending": pending or _file_pending,
        "mark_seen": mark_seen or _file_mark_seen,
    })
    _join()
    for handler in (_join, _drop_growth):
        if handler not in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.append(handler)
    menu = getattr(bpy.types, "TOPBAR_MT_blender", None)
    if menu is not None:
        try:
            menu.remove(_menu_draw)
        except _ERRORS:
            pass
        menu.append(_menu_draw)
    if auto:
        schedule_auto(1.0)


def settle_panels() -> None:
    """Finish the panel animations of every open Properties editor.

    Blender rebuilds the modifier and constraint panels whenever any panel
    class goes away, and crashes if one of them is still opening, closing or
    being dragged (its handler reads the freed panel on the next timer tick,
    seen on 5.3.1). Leaving the editor for another one and back ends those
    animations the regular way, so call this before unregistering panels.
    """
    if bool(getattr(bpy.app, "background", False)):
        return
    manager = getattr(bpy.context, "window_manager", None)
    for window in getattr(manager, "windows", ()):
        for area in window.screen.areas:
            if area.type != 'PROPERTIES':
                continue
            try:
                with bpy.context.temp_override(window=window, area=area):
                    try:
                        area.type = 'INFO'
                    finally:
                        area.type = 'PROPERTIES'
            except _ERRORS:
                continue


def unregister() -> None:
    global _OPERATOR
    if bool(getattr(bpy.app, "background", False)):
        return
    settle_panels()
    active = _active()
    if active is not None and active.get("owner") == OWNER:
        operator = _OPERATOR
        try:
            if operator is not None:
                # Close without marking: an update reloads us and shows it again.
                operator.state.pending = set()
                operator._finish(None, animate=False)
        except _ERRORS:
            pass
        _registry()["active"] = None
    _shrink_back(animate=False)
    _OPERATOR = None
    _providers().pop(OWNER, None)
    _JOINED.clear()
    for handler in (_join, _drop_growth):
        if handler in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.remove(handler)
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
