# 🎞️ Frame By Plane — 10.1.1

Frame By Plane 10.1.1 fixes a **Blender crash** when an add-on is installed or updated with a project open, makes **effects faster** to add and to play, repairs and improves **the weakest effects** (Crystal, Bloom, Color Key, Surface Conform, Felt Fuzz, Array, Kinetic Tiles, blurs), and turns the **welcome splash** into a deck of cards. The Better add-ons move to **1.1.1**. It installs on **Blender 5.2 LTS** and **Blender 5.3** and includes everything from 10.1.0.

> **Updating from 10.1.0 or earlier:** open Blender on a new, empty file before you install. The version being replaced still has the crash, so don't update with a project open this one time.

## 🩺 Fixed

- **Crash while installing, updating or disabling add-ons:** a panel that Frame By Plane and Better Grease Pencil added to Geometry Nodes modifiers was kept in animation without end, and Blender 5.3 could crash when any add-on was installed or updated meanwhile. The panel is gone, and so is the constant redraw it caused.
- 🎛️ **Extra effect controls** (curves, color ramps, Crop buttons, the effect's mask) are now in one panel at the top of the **Modifiers** tab. It follows the active modifier and hides when there is nothing to show.
- 💎 **Crystal follows the drawing:** smooth silhouettes instead of steps and spikes, the same bevel width in viewport and render, and a correct closed volume with **Back Thickness**. Renders of existing projects get the wider bevel the viewport showed; lower **Edge Width** to narrow it.
- 🤪 **Crystal, Image Distortion:** a character that passes behind the crystal stretches, sways and breaks into facets like in a cartoon. Start from the **Funhouse Mirror** or **Cartoon Facets** preset. In Eevee, turn on Raytracing.
- 🧠 **Mesh effects no longer fill the memory:** Crumple, Frame Stack and Crystal now stay within a limit when they are combined or set to their maximum.
- 💡 **Bloom** now has a real glow that spreads past the edges of the drawing, with Size, Samples and three presets. Layers that already use it are updated when the file opens, so they will look different.
- 🧶 **Image effects above 3D effects** (Invert, Tint, blurs, masks...) no longer hide Text Matrix, Image Solids and Knit & Crochet or ruin Frame Stack, Crystal, Cutout Outline, Fiber Tufts and Paper Shards: every piece keeps its look and takes the effect. Saved projects that combine them are updated when opened.
- 🌫️ **Blurs, edges and print effects** no longer erase the color effects on the same layer, keep thin lines in EEVEE and start with sizes that fit Full HD and 4K drawings. Layers where a color effect was being erased will look different when the file opens.
- **Dot Matrix** keeps dark drawings visible, and its presets are redone: LED dots on a black panel, or dark ink on paper.
- **Surface Conform** works as soon as you choose the target. The new **Project** method keeps the drawing's proportions, and its outline stays clean on round and sharp surfaces.
- 🟩 **Color Key** no longer hides the layer when you add it: it finds the flat background along the borders (green screen, white paper, any color) and removes it. **Light Variation** also takes out shadows on an uneven screen, and **Despill** cleans the colored fringe without turning edges grey.
- 🧱 **Array and Kinetic Tiles** no longer turn black in Cycles, work beside the other mesh effects, and show in the viewport what they render.
- 🧩 **3D effects on the same layer** no longer erase each other: a new effect takes the place where the others survive, Text Matrix, Image Solids and Knit & Crochet follow folds, shards and curved surfaces, and **Lattice** bends them too. When two effects cannot be combined, a red line says which one to hide or move.
- 🎚️ **Effect presets** apply again: most built-in ones changed nothing.
- **Effects stay in their place** in the stack, and Recolor, Gradient Map and Gradient Light show all their settings with several layers selected.
- 🖼️ **Compositor effects** have a thumbnail in Blender 5.3's Asset Browser that shows what each one does.

## ⚡ Faster

- **Crystal** evaluates two to three times faster at the default viewport quality, and up to ten times faster with Back Thickness.
- **Adding effects** is about three times faster in a test scene with 60 layers: a Gaussian Blur takes about 55 ms instead of 180.
- **Timeline:** Mesh Wiggle, and mesh effects with Animate on such as Wind and Sculpt Waves, no longer make Blender evaluate stepped frames twice.
- **Felt Fuzz** renders about three times faster on small frames and 20% faster in Full HD, uses a third of the memory, follows the exact silhouette, and has a new **Spread** control that makes the fuzz visible from the front.
- **First use** of Gaussian Blur and Wind in a session is quicker.

## 👋 Welcome splash

- A **deck of cards** to flip through with the arrows, the mouse wheel or a click, one card per add-on. The X, Esc or a click outside closes it. Open it again from the Blender menu, *Frame By Plane: Welcome*.

## 🧩 Better add-ons 1.1.1

- ✏️ **Better Grease Pencil:** the same crash fix. Flat Strokes now has its own panel in the Modifiers tab, and **Round Corners** no longer multiplies the points of a stroke each time you repeat it.
- 🖌️ **Better Image Editor:** damaged OpenRaster files open what can be read and say what is missing, layers with the same name keep their own image, and merging layers is faster without a GPU. Also the new welcome splash.
- ⏱️ **Better Timeline:** the new welcome splash.

Full details in the changelog on GitHub.
