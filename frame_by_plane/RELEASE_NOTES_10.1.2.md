# 🎞️ Frame By Plane — 10.1.2

Frame By Plane 10.1.2 stops Blender from **crashing after Undo**, keeps your **retouches** safe, imports **PSD files** with the right layer order, masks and opacity, and makes commands work while a Lattice is edited or a layer is painted. The Better add-ons move to **1.1.2**. It installs on **Blender 5.2 LTS** and **Blender 5.3** and includes everything from 10.1.1.

> **Updating from 10.1.0 or earlier:** open Blender on a new, empty file before you install. Those versions can crash Blender while they are being replaced. From 10.1.1 this is not needed.

## 🩺 Fixed

- **Crashes after Undo:** pressing Ctrl+Z could close Blender after Retouch, after rebuilding a Lattice or editing its poses, after changing object masks, puppet grids, plane groups or Motion, and after removing an effect. Part of the cause is a fault in Blender, which Frame By Plane now avoids.
- **Retouch keeps your work:** soft strokes no longer get darker each time a drawing is shown, renaming a sequence on disk keeps its retouch, strokes that cannot be saved stay in memory, and a damaged layer list is rebuilt.
- 🖌️ **Retouch** follows Undo and Redo: undoing its start closes it, redoing opens it again, and the painted layers are never replaced by a black image.
- 🗂️ **PSD import, layer order:** the background was placed nearest to the camera and the top layer farthest. Layers now keep the order of Photoshop.
- 🗂️ **PSD import, opacity, visibility and masks:** one hidden layer no longer hides the others, group masks and Fill are read, and the thin line around masked layers is gone. A group with a mask becomes one plane.
- 🎭 **PSD and Procreate import:** clipping and blend modes use the right layer below.
- 🧩 **Commands in every mode:** Create Color Plane, Duplicate Layers, Select Missing Layers, Split Sequence, Merge and the import commands no longer stop with an error while a Lattice is edited or a layer is painted.
- **Lattice** commands that stop with a warning no longer leave a cage on the layer.
- **Split Sequence** explains when only transparent frames are left, and the color chip of a Color Plane frame always takes the new color.
- **Compositor nodes:** adding one without an open Compositor editor gives a clear message.

Layers imported from a PSD with an earlier version stay as they are: import the file again to get the right order.

## ⚡ Faster

- **Add Effect menus** open about five times faster with 64 layers selected.
- **Importing many sequences** takes about 20% less time, and changing **Start Frame** on a looping sequence about half.

## 🧩 Better add-ons 1.1.2

- ✏️ **Better Grease Pencil:** Puppet In-betweens keep the breakdowns you draw by hand, and Puppet pins and Clipping Masks follow renamed layers. In-betweens made with an earlier version are kept too: delete them to make them again.
- 🖌️ **Better Image Editor:** an interrupted OpenRaster export no longer ruins the previous file. Locked layers no longer bring back old pixels after Undo, and stay locked when renamed.
- ⏱️ **Better Timeline:** Remove Frames keeps a drawing that was still shown after the removed frames, deleting a bookmark leaves other markers alone, and drawings copied in the Scrub Bar can be pasted after Ctrl+Z.

Full details in the changelog on GitHub.
