# Better Image Editor

Painting tools for Blender's Image Editor (Paint mode), with the feel of Grease Pencil Draw mode.

* **Layers** in the sidebar's Layers tab, opened once when an editor starts painting. Each row:
  grip to drag, group arrow, thumbnail (without alpha) or folder, mask (or add one), Clipping
  Mask, name; on the right Lock Alpha, visibility and Lock (a locked layer takes strokes back).
  Beside the list: the settings menu (Merge Down, Merge Group, Flatten, Open Image, masks...),
  Add, Text, Image of the file, Group and Delete. Blend modes (Normal, Multiply, Screen, Overlay,
  Darken, Lighten, Add, Subtract, Difference), opacity, layer masks (white shows, black hides),
  Clipping Mask on the layer below and Lock Alpha; add, delete, duplicate, merge down, reorder and
  flatten. The first `+` keeps the image as the Background layer, locked, with a transparent layer above it to paint on. While a stroke goes on, the image (and so materials and the 3D View) follows it. The editor paints the active
  layer (or its mask) and shows the whole stack while you paint; the image itself always holds the
  composite of the visible layers, so materials and Image > Save see the sum. Layers are packed
  into the .blend. Single images only (no sequences, movies or UDIM tiles).
* **Layer groups**: folders with their own blend mode, opacity and visibility, opened and closed
  in the list; moving a layer (arrows or grip) steps into and out of groups, a group moves with
  its layers; Ungroup keeps them, Remove deletes them.
* **Text layers**: type the text right on the image (Shift+Enter for a new line, a click moves
  it, Enter is done, Esc cancels); text, font, size, color, position, alignment and line spacing
  stay editable. Rasterize Text to paint on it.
* **Images as layers**: Open Image (a file) or Image (one already in the file, such as a
  texture) adds it as a layer, fitted, filled, stretched or at its own size.
* Picking a **select tool** selects the active layer's pixels, so its gizmo is there to move,
  scale and rotate the layer.
* **Filters** (Blur, Sharpen, Add Noise, Pixelate, Make Seamless) and **Adjustments**
  (Brightness/Contrast, Hue/Saturation/Value, Levels, Color Curves with Blender's curve editor,
  Invert, Desaturate), previewed in the image while their dialog is open, in Image > Filters,
  Image > Adjustments and the Layers tab, on the active layer and only inside the pixel
  selection when there is one; **Transform** selects the layer's pixels and shows the gizmo to
  move, scale and rotate them.
* **Normal Map panel** (Layers tab of the sidebar):
  * **Generate Normal Map**: the image, read as a height map (white high, black low), becomes a
    tangent space normal map. Height from luminance or one channel, Strength, Smooth, Invert
    Height, Sobel or Simple slopes, OpenGL or DirectX green, Tileable for seamless textures. By
    default it writes a new packed Non-Color image (`<name>_normal`) and keeps the source; with
    New Image off it changes the layer in place (inside the selection, one Ctrl+Z).
  * **Generated maps stay linked to their source**: showing a map, the panel edits its settings
    and the map is drawn again at once. With **Live** on it follows the source whenever it
    changes, also while a stroke goes on: paint a gray height and watch the normal map.
  * **PBR Set**: Normal, Ambient Occlusion, Curvature and Roughness maps from one image, and a
    material with the image times the AO as color, the roughness and the normal map wired to a
    Principled BSDF (the curvature map is there to mix wear and dirt).
  * **Tools**: Flip Green (OpenGL / DirectX), Normalize, Blend Normal Map (adds the bumps of
    another normal map, Reoriented Normal Mapping).
  * **Paint Direction**: sets the brush color to the normal of a direction and tilt, to paint
    normals by hand; Flat paints (0.5, 0.5, 1).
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

* **Layer Styles** (Layers tab > Layer Style): Outline and Drop Shadow for the active layer, each a
  layer of its own right below it, drawn again from the layer's shape whenever it is painted
  or its color, width, offset or softness change, like Krita's layer styles.
* **OpenRaster** (Image menu): Export OpenRaster saves the layers, groups, opacity and blend
  modes as an `.ora` file that Krita, GIMP, MyPaint and Pinta open with its layers (masks are
  applied to the layers, a Clipping Mask in Normal mode is kept); Open OpenRaster makes a new
  image with the layers of an `.ora` file. The format is the open standard of
  [openraster.org](https://www.openraster.org).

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
blender -b --factory-startup --python-exit-code 1 --python better_image_editor/tests/openraster_regression.py
blender -b --factory-startup --python-exit-code 1 --python better_image_editor/tests/layer_styles_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/paint_bars_interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/layers_interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/filters_interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python-exit-code 1 --python better_image_editor/tests/groups_text_curves_interactive_regression.py
```
