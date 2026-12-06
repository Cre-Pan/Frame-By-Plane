# Better Image Editor

Painting tools for Blender's Image Editor (Paint mode), with the feel of Grease Pencil Draw mode.

* **Layers** in the sidebar's Layers tab, opened once when an editor starts painting: a layer
  list with thumbnails, visibility and opacity (add, delete, duplicate, merge down, reorder,
  flatten). The first `+` keeps the image as the Background layer. The editor paints the active
  layer and shows the whole stack while you paint; the image itself always holds the composite of
  the visible layers, so materials and Image > Save see the sum. Layers are packed into the
  .blend. Single images only (no sequences, movies or UDIM tiles).
* **Paint bars**: switching an Image Editor to Paint shows its Tool Settings bar and toolbar
  once (brush, Size, Strength, pressure, Stroke). Hide them again and they stay hidden.
* **Erase tool** right below Paint, with an eraser brush; Paint and Erase each keep their own
  brush (Blender 5.3: in 5.2 picking an eraser always jumps back to the Paint tool, so the Erase
  tool is not added there). **Randomize** (color jitter) sits in the Stroke popover.
* **Shape tools** in the Paint toolbar: Line, Arrow, Arc, Rectangle, Ellipse, Polygon and Star,
  painted with the brush color and an optional fill. Shift for precision, Ctrl to snap, Alt
  from the center, the mouse wheel for sides or points. One `Ctrl+Z` takes each shape back.
* **Quick Shape** tool: draw free hand and keep the cursor still a moment; the line becomes a
  clean line, arc, ellipse, rectangle or polygon (the same recognition as Better Grease Pencil).
* **Pixel selection** (Select Box, Ellipse, Lasso): `Ctrl+C`, `Ctrl+X`, `Ctrl+V` (also from the
  system clipboard with `Ctrl+Shift+V`), `Shift+D` duplicate, `G` move, `X`/`Delete`, with a gizmo
  to move, scale and rotate the floating pixels.

Blender 5.2 and 5.3. Interface in English and Italian; the other languages of Frame By Plane
cover part of the strings.

## Coming from Frame By Plane

These tools were developed inside Frame By Plane but never released there. Enable Better Image
Editor while Frame By Plane is enabled and it copies the Quick Shape hold time and snap angle once.

## Development

`_shared/` is a generated copy of the repository's `shared/` folder: edit `shared/`, then run
`python tools/sync_shared.py`. The shape recognition is `shared/shape_recognition.py` and
`shared/shape_geometry.py`, also used by Better Grease Pencil. Tests (Better Image Editor
installed as an extension, real mouse input through Xvfb):

```bash
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/paint_bars_interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/layers_interactive_regression.py
```
