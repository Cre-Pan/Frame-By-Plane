# 🎞️ Frame By Plane — 9.0.1

Frame By Plane 9.0.1 reworks the **Grease Pencil shape tools and their gizmo**: a Figma-like box with a movable pivot, rotation, slant and perspective, handles that follow each shape, corners that round all the way to a circle, bendable lines and arrows, and Blender's **Pen** in Draw mode. It installs on **Blender 5.2 LTS** and **Blender 5.3**. It includes everything from 9.0.0, listed in the [9.0.0 release notes](9.0.0.md).

## 🆕 New in 9.0.1

- 🔲 **Shape Gizmo, reworked (Blender 5.3).** A margin around the strokes. The **X** in the middle is the pivot: drag it, and it snaps to the center, corners and sides with guides (Ctrl: free). The **circle above** turns the box and the selection, the **triangle below** turns only the box. **Ctrl on a side** slants the selection, **Ctrl on a corner** gives it perspective. Alt and Ctrl work when held before the click. Blender's G, R and S are followed, and a shape moved, turned or scaled evenly keeps its settings.
- 🎛️ **Shape handles that follow the shape.** A dot inside the first corner rounds the corners. An arc along the outline at the first corner sets the sides or star points (counter-clockwise adds, clockwise removes). A mark inside the star's first valley sets its inner radius. They show as soon as a shape is drawn with a shape tool, and what they change becomes the tool's setting.
- 📍 **Location, Rotation and Scale fields** in the Select tool header while a shape is selected, at the left with the **Shape Gizmo** toggle and **Reset Gizmo**. They start from zero for each new selection.
- 🖊️ **Pen in Draw mode:** Blender's own Pen, with the brush's material, size, strength, color and Stroke Mode. Its line's first and last points show with their handles while you draw; Enter or Esc ends the line.
- ↪️ **Bend lines and arrows** with the dot in their middle (also **Bend** in the Tool Header). The **arrow head keeps its length** whatever the arrow's length and follows a bent shaft.
- 🖌️ **Stroke, Fill or Both** for the shape tools, the Polyline, the Smooth Line and the Pen, with the Draw tool's **Advanced**, **Stroke** and **Cursor** popovers.
- ✅ **Select Last Shape** (Advanced popover of the Select tool, on by default): switching to a Select tool selects the shape just drawn. **X** or **Delete** with a Select tool in Draw mode deletes the selection.

## 🛠️ Better and fixed in 9.0.1

- ⭕ **Corners round all the way:** at full roundness a square or a regular polygon becomes a circle (Round or Squircle) and a rectangle a pill. On open polylines two corners stop where they touch. The same in the Tool Header, the Adjust Last Operation panels and Ctrl+B in Edit Mode.
- 🧭 **Tool Header** like the Draw tool's: Size and Strength apart with their labels; the Quick Shape toggle sits with Draw on Back.
- 👁️ Draw mode shows no points or handles of the selected shape.
- ⚡ The gizmo reads large selections about ten times faster.
- 🔁 Changing a setting of the last shape keeps it where it was moved, turned or scaled.
