# 🎞️ Frame By Plane — 10.1.1

Frame By Plane 10.1.1 fixes a **Blender crash** when an add-on is installed or updated with a project open, makes **effects faster** to add and to play, and turns the **welcome splash** into a deck of cards. The Better add-ons move to **1.1.1**. It installs on **Blender 5.2 LTS** and **Blender 5.3** and includes everything from 10.1.0.

> **Updating from 10.1.0 or earlier:** open Blender on a new, empty file before you install. The version being replaced still has the crash, so don't update with a project open this one time.

## 🩺 Fixed

- **Crash while installing, updating or disabling add-ons:** a panel that Frame By Plane and Better Grease Pencil added to Geometry Nodes modifiers was kept in animation without end, and Blender 5.3 could crash when any add-on was installed or updated meanwhile. The panel is gone, and so is the constant redraw it caused.
- 🎛️ **Extra effect controls** (curves, color ramps, Crop buttons, the effect's mask) are now in one panel at the top of the **Modifiers** tab. It follows the active modifier and hides when there is nothing to show.

## ⚡ Faster

- **Adding effects** is about three times faster in a test scene with 60 layers: a Gaussian Blur takes about 55 ms instead of 180.
- **Timeline:** Mesh Wiggle, and mesh effects with Animate on such as Wind and Sculpt Waves, no longer make Blender evaluate stepped frames twice.
- **First use** of Gaussian Blur and Wind in a session is quicker.

## 👋 Welcome splash

- A **deck of cards** to flip through with the arrows, the mouse wheel or a click, one card per add-on. The X, Esc or a click outside closes it. Open it again from the Blender menu, *Frame By Plane: Welcome*.

## 🧩 Better add-ons 1.1.1

- ✏️ **Better Grease Pencil:** the same crash fix. Flat Strokes now has its own panel in the Modifiers tab.
- ⏱️ 🖌️ **Better Timeline** and **Better Image Editor:** the new welcome splash.

Full details in the changelog on GitHub.
