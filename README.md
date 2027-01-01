# 🎞️ Frame By Plane

[**Download the latest release**](../../releases/latest) · [Blender Extensions](https://extensions.blender.org/add-ons/frame-by-plane/) · [Wiki](../../wiki) · [Changelog](CHANGELOG.md)

**Like Blender's "Image as Plane", but built for animation, image sequences, layered scenes and 2.5D.**

Import images, sequences, videos, PSD files and whole folders as rigged planes, then animate, mask, deform and stylize them one layer at a time, all non-destructively. Made for 2D and 2.5D animation, multiplane camera work, parallax, cut-out and background art, and just as good on a single still image. Works with **Blender 5.2 LTS** and **Blender 5.3**.

![What is Frame by Plane?](docs/images/description/00-cover-storia.jpg)

Rooted in the layered tradition of animation (Lotte Reiniger's silhouettes, the Disney multiplane camera, anime backgrounds, European cut-out): **separate layers, independent timing, real camera depth.**

---

## 🆕 What's new in 10.1.1

- 🩺 **Crash fix:** Blender no longer crashes when an add-on is installed or updated with a project open. For this one update, install from a new, empty file.
- 💎 **Better effects:** Crystal follows the drawing and is much lighter, Bloom has a real glow, Color Key finds the background by itself, and blurs no longer erase color effects.
- 🧩 **Effects that work together:** image and 3D effects on one layer no longer erase each other or fill the memory.
- ⚡ **Faster effects:** adding one takes about a third of the time, and the timeline is smoother with Mesh Wiggle and animated mesh effects.
- 👋 **Welcome splash:** a deck of cards to flip through, one for Frame By Plane and one per add-on.
- 🎛️ Curves, color ramps, Crop buttons and masks of an effect are in one panel at the top of the Modifiers tab.

Full notes: [10.1.1 release notes](release-notes/10.1.1.md) · [10.1.0 release notes](release-notes/10.1.0.md) · [10.0.0 release notes](release-notes/10.0.0.md).

---

## ✨ Features

### 📁 Import

Still images, numbered sequences, videos, folders, layered PSD / PSB, Procreate files and Toon Boom exports. Prefix a file with `_` to skip it.

**Plane types:** Single Plane · Image Sequence · Video Plane · Cutout Plane · Multi Plane · Color Plane · Gradient Plane · Holdout Plane · Grease Pencil Drawing

<table>
  <tr>
    <td width="50%"><img src="docs/images/description/15-multiplane.jpg" alt="Multiplane import"></td>
    <td width="50%"><img src="docs/images/description/14-import-psd.jpg" alt="PSD and Procreate import"></td>
  </tr>
</table>

![Shift+A menu](docs/images/description/3-shift-a.jpg)

### ⏱️ Layers and timing

Every layer is a set of frames, and every frame can have its own timing: reorder, reverse, duplicate, split and merge frames, custom FPS and offset, Loop / Ping-Pong / One Shot, first and last frame holds, Layer Sets and Snapshots.

**Plane groups** with a box rig and a Group Controller move, rotate, scale and fade a whole group. **Retouch layers** paint corrections on a sequence (stored next to it in a `+Livelli` folder) with masks and clipping, while the original drawings stay untouched.

![Layers and Frame List](docs/images/description/16-livelli-frame.jpg)

### 🖼️ Image effects

60+ image effects, loaded from a bundled asset library (also browsable in the Asset Browser under *Frame by Plane > Plane*).

<table>
  <tr>
    <td width="50%"><img src="docs/images/description/1-image-effects.jpg" alt="Image effects menu"></td>
    <td width="50%"><img src="docs/images/description/10-effetti-immagine.jpg" alt="Image effects examples"></td>
  </tr>
</table>

### 🎭 Masks and 🧊 mesh effects

15+ masks (including Grease Pencil masks and Shape Masks with a rotation knob) and 25+ Geometry Nodes mesh effects. Your own Shader or Geometry Nodes groups can be registered as **custom effects**.

![Masks and mesh effects menus](docs/images/description/2-masks-mesh.jpg)

<table>
  <tr>
    <td width="50%"><img src="docs/images/description/11-maschere.jpg" alt="Mask examples"></td>
    <td width="50%"><img src="docs/images/description/12-effetti-mesh.jpg" alt="Mesh effect examples"></td>
  </tr>
</table>

### ✏️ Grease Pencil

Grease Pencil Drawing Planes and Grease Pencil masks, on the same layers and timing as your images.

![Grease Pencil](docs/images/description/4-grease-pencil.jpg)

### 🎥 Camera and compositing

Distribute layers in depth, generate a perspective or orthographic camera, parallax through camera or layer motion, Image Projector, camera aspect and resolution presets. Blender-native compositor layers, plus **Depth Fog** and **Depth Blur** in *Add Scene Effect > Camera & Lens Effects* and Depth Outline, Painterly, Posterize and masked Blur, Grade and Pixelate in the node editor's *Add > Frame By Plane* (Blender 5.3).

![Compositor](docs/images/description/5-compositor.jpg)

### 🥧 Z Pie Menu, 🧰 Project health

The `Z` Pie Menu and custom icons put every tool one key away. **Project Doctor** and the **Performance Dashboard** find missing files and heavy layers; heavy effects have separate viewport, playback and render quality. Live Tutorial and an interface in six languages.

<table>
  <tr>
    <td width="50%"><img src="docs/images/description/13-icone-pie.jpg" alt="Custom icons and Z Pie Menu"></td>
    <td width="50%"><img src="docs/images/description/6-project-health.jpg" alt="Project Doctor and Performance Dashboard"></td>
  </tr>
</table>

---

## 🧩 Better add-ons

Tools that work in any Blender project, not only on Frame By Plane layers. Each one is a single ZIP for every platform, released together with Frame By Plane. Enable them next to Frame By Plane once and they copy your settings.

| Add-on | What it adds |
|---|---|
| ⏱️ **Better Timeline** 1.0.2 | Scrub Bar (hold `<` in the Viewport), Link Timelines, playback buttons, Apply Stepped in the Graph Editor |
| ✏️ **Better Grease Pencil** 1.0.0 | Quick Shape, shape tools and Shape Gizmo, Pen, Puppet, Round Corners (`Ctrl+B`), separate Stroke/Fill colors, Flat Strokes, Clipping Masks |
| 🖌️ **Better Image Editor** 1.0.0 | Paint layers with blend modes, masks, clipping, groups and text layers; filters and adjustments with live preview; Erase tool, Randomize, shape tools, Quick Shape and pixel selection with copy, paste and move |

Details: [Better Timeline](better_timeline/README.md) · [Better Grease Pencil](better_grease_pencil/README.md) · [Better Image Editor](better_image_editor/README.md)

---

## 📦 Install

Requires **Blender 5.2.x LTS or 5.3.x** on Windows (x64, ARM64), macOS (Apple Silicon, Intel) or Linux x64.

1. Download the ZIP for your computer from the [latest release](../../releases/latest).
2. In Blender: **Edit → Preferences → Get Extensions → ⌄ → Install from Disk**.
3. Pick the ZIP without extracting it. Install the Better add-ons the same way.

| Computer | Frame By Plane |
|---|---|
| Most Windows PCs | `frame_by_plane-10.1.1-windows_x64.zip` |
| Windows on ARM | `frame_by_plane-10.1.1-windows_arm64.zip` |
| Apple Silicon Mac | `frame_by_plane-10.1.1-macos_arm64.zip` |
| Intel Mac | `frame_by_plane-10.1.1-macos_x64.zip` |
| 64-bit Linux | `frame_by_plane-10.1.1-linux_x64.zip` |
| Any (Better add-ons) | `better_timeline-1.1.1.zip` · `better_grease_pencil-1.1.1.zip` · `better_image_editor-1.1.1.zip` |

> [!IMPORTANT]
> Don't install GitHub's **Source code (zip)**: use the release assets above. Checksums are in `SHA256SUMS.txt`.

Clean updates and architecture details: [installation guide](docs/INSTALLATION.md).

### Quick start

1. Open the **Frame By Plane** tab in the 3D View sidebar.
2. Choose an image, sequence, folder, PSD, Procreate file or video.
3. Set timing and playback, then create the layer or multiplane project.
4. Refine with **Layers**, **Effects**, **Grease Pencil**, **Camera** and **Render**.

---

## 📖 Documentation and support

[Feature guide](docs/FEATURES.md) · [Installation](docs/INSTALLATION.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Wiki](../../wiki) · [Issues](../../issues)

When reporting a bug, include Blender version, operating system, steps to reproduce and the diagnostic report from **Project Health**. Frame By Plane sends no telemetry or project data.

<details>
<summary><b>🛠️ Development: repository layout, build and tests</b></summary>

```text
frame_by_plane/        Frame By Plane extension: source, tests, assets and bundled wheels
better_timeline/       Better Timeline add-on
better_grease_pencil/  Better Grease Pencil add-on
better_image_editor/   Better Image Editor add-on
shared/                Helpers shared by the Better add-ons, copied into each as _shared/
docs/                  Installation, features, troubleshooting and release docs
tools/                 Validation, asset library and platform build scripts
release-notes/         Copy-ready GitHub release notes
```

Build Frame By Plane for every platform:

```bash
blender --command extension build \
  --source-dir ./frame_by_plane \
  --output-dir ./dist \
  --split-platforms
```

Or run `tools/build_release.sh` (macOS, Linux) / `tools/build_release.ps1` (Windows). Run the regression suites on Blender 5.2 or 5.3:

```bash
python frame_by_plane/tests/run_blender_lts.py --blender /path/to/blender --all
```

A Better add-on is one ZIP for every platform. After editing `shared/`, sync it first:

```bash
python tools/sync_shared.py
blender --command extension build --source-dir ./better_timeline --output-dir ./dist
```

Release process: [docs/RELEASING.md](docs/RELEASING.md). Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

</details>

## License

**GNU General Public License v3.0 or later.** Bundled third-party components keep their own licenses: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
