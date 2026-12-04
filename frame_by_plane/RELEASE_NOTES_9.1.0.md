# 🎞️ Frame By Plane — 9.1.0

Frame By Plane 9.1.0 makes **masks faster**, gives **Ctrl+Z** the steps you expect for the Pen, groups and Edit Mode, and fixes **plane effects**, with clean **blurs at large radii**. It installs on **Blender 5.2 LTS** and **Blender 5.3**. It includes everything from 9.0.1, listed in the [9.0.1 release notes](9.0.1.md).

## ⚡ Faster masks

- 🎭 **Grease Pencil masks rebuild faster:** large Fill shapes and dots are drawn in a fraction of the time (a 2000-point fill: about 0.7 s to 0.02 s). The mask is identical, pixel for pixel.
- ✏️ **Dense Grease Pencil lines** rasterize several times faster, with no visible change to the mask.
- 🧮 **Mask Stack:** switching a mask between Add, Subtract and Intersect edits only that mask (about 0.1 s to under 1 ms). Choosing the operation already in use no longer adds an Undo step.

## ↩️ Undo (Ctrl+Z)

- 🖊️ **Pen:** each new line is one Undo step.
- 🗂️ **Ctrl+G / Ctrl+Shift+G** on layers are an Undo step again, so Ctrl+Z no longer also undoes the edit before them.
- ⇥ **Tab** on a layer enters Edit Mode as an Undo step, as in Blender.
- 👥 **Plane groups:** Undo or Redo after leaving a group no longer fades the planes outside it again.
- ✅ Selecting with Select All Layers, Project Doctor, Performance rows, Show Layer Effects and Choose Images are Undo steps.

## 📈 Graph Editor

- 🪜 **Apply Stepped:** one click above the Stepped modifier (sidebar, Modifiers tab) turns it into keyframes with Constant interpolation, one on each step, and removes the modifier. The curve stays the same and Ctrl+Z brings the modifier back. Also in **Channel > Apply Stepped Modifiers** for every selected curve.

## 🛠️ Plane effects fixed

- 🌫️ **Gaussian, Directional and Depth Blur stay clean at large radii:** no more ghost copies, stripes or rings. Lower **Samples** thin the blur instead of shrinking it. Saved files switch to the new blurs when opened.
- 🎲 **Seed works again** in Felt Fuzz, Fiber Tufts, Paper Shards, Broken Glass, Knit & Crochet and Text Matrix, and **Stepped** in Wind. The Animate inputs are now called **Animate Seed** and **Animate Stepped**.
- 🧹 Removing an image effect no longer leaves unlinked nodes in the layer material.
- 💡 **Emission** no longer rebuilds the material when the layer already emits, and keeps the material name.
- 🔄 The effect inputs in the Modifiers panel follow layer-only settings (Pixelate grid size, Animate) right away.
- 🖼️ **Frame Stack works in Blender builds without OpenImageIO.**
