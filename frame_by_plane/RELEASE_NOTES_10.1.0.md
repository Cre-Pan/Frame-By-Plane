# 🎞️ Frame By Plane — 10.1.0

Frame By Plane 10.1.0 brings a **welcome splash** for all four add-ons, **Drawing Sequence** planes, **nested plane groups**, one **Grease Pencil Mask for several layers** repairs for older, duplicated and appended layers, and **faster playback** with geometry and image effects. The Better add-ons move to **1.1.0**, with the new **Puppet tool** in Better Grease Pencil. It installs on **Blender 5.2 LTS** and **Blender 5.3** and includes everything from 10.0.0.

## 👋 Welcome splash

- After an install or update a splash opens once: a deck of cards to flip through, one for Frame By Plane and one per add-on. Cards of add-ons you don't have yet have a Download button when online access is on. Open it again from the Blender menu, *Frame By Plane: Welcome*.

## 🎞️ Frame By Plane

- ✏️ **Drawing Sequence** (Add > Frame By Plane): an empty, transparent image sequence plane to paint frame by frame in the Image Editor, saved to PNG files with the .blend.
- 👥 **Nested plane groups:** inner boxes sit inside outer ones, group names and colors show in the viewport, and the transform box stays on the plane after Origin to 3D Cursor.
- 🎭 **One Grease Pencil Mask for several layers**, Invert on by default, mask keys in the Timeline, and Imported Layer Mask lists the masks of the other layers.
- 🧱 **Edge Pixel after Crop** repeats the pixel at the edge of the cropped image.
- 🧭 **Interface:** the Frame By Plane sidebar tab works again, camera settings live in Output > Format, each layer setting is shown once in Properties, and Preferences use collapsible sub-panels.
- 🩺 **Older files** are repaired when opened, and Project Doctor gets **Rebuild Playback** and **Rebuild Scene**.
- 🔗 **Duplicated and appended layers** get their own animation and ID, and the Clipping Mask follows the scene's camera.
- 🎚️ **Compositor and Video Sequencer effects (Blender 5.3):** 68 Frame By Plane image effects (Turbulence, Halftone, Riso Print, Ink, Swirl, Shadow, the color effects and masks...) work as Scene Effects and as strip modifiers. They appear in Blender's own Add Scene Effect and Add Modifier folders; the ones named like a Blender preset end in "(custom)". After updating from an earlier 10.1.0 build, restart Blender once to see the folders.

## ⚡ Faster

- **Mesh Wiggle and Wind** subdivide the plane only up to the detail they ask for: together they no longer multiply each other's faces (4,096 per layer before, 64 now). In a test scene with 60 layers, a frame went from about 70 ms to about 25 ms.
- **Image effects** (Gaussian Blur and the others that sample the layer's image) no longer re-check their sequence timing on every frame while nothing in the scene changes, and their periodic full check is spread over time instead of landing on the same frame for every layer.
- Large internal modules were split up, with no change in behaviour.

## 🧩 Better add-ons 1.1.0

- ⏱️ **Better Timeline:** Insert / Remove Frames and Retime Range.
- ✏️ **Better Grease Pencil:** the new **Puppet tool** (pins that bend a drawing along its lines, locked pins, in-betweens along arcs), Alpha and recent colors in the Stroke / Fill popover, a faster Pen on big drawings and Shape Gizmo fixes.
- 🖌️ **Better Image Editor:** Normal Map, Layer Styles (Outline, Drop Shadow), OpenRaster (.ora) import and export, and faster filters.

Full details in the changelog on GitHub.
