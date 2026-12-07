# Better Grease Pencil

Drawing tools for Grease Pencil, split out of Frame By Plane 10.

* **Quick Shape**: rest the pen at the end of a line, arc, ellipse or rectangle and the stroke
  becomes a clean shape. Ctrl snaps the angle, the settings are in the add-on preferences.
* **Shape tools** (Draw mode toolbar): Line, Polyline, Arc, Rectangle, Ellipse, Polygon, Star,
  Arrow and Smooth, with the **Shape Gizmo** to edit the last shape (move, extrude, insert and
  delete points, handle types).
* **Round Corners**: `Ctrl+B` in Edit Mode rounds the selected corners of the strokes.
* **Stroke and Fill colors**: separate Stroke and Fill colors for Draw and Vertex Paint (N panel >
  Grease Pencil and the tool header), Swap, and `Shift+X` to sample the color of a stroke.
* **Flat Strokes**: draws the strokes of a Grease Pencil object flat on a plane or on a surface
  instead of facing the camera, with the same materials, limited to a layer, a layer group or a
  material if you want. Its settings are in the Modifiers tab: Emission (off to light the strokes
  like paint), Layer Gap (keeps the drawing order, also in Solid mode), Surface, Normal, Offset.
  The Materials sub-panel opens each flat material in the Shader Editor; your node edits stay when
  the Grease Pencil material changes (only the GP Color, GP Alpha, GP Mix, GP Texture and GP Pixel
  Size nodes are updated). In Cycles the Transparent bounces are raised so overlapping strokes do
  not render black.
* **Clipping Mask** (layer list): clips the active layer or group on the one directly below it,
  with a native Grease Pencil mask.
* **Rotate Canvas**: `Ctrl+Alt` + middle mouse turns the 3D Viewport around the center of the
  screen like a sheet of paper; Shift snaps to 15 degrees, Esc puts it back. Through the camera
  it turns the camera (and the render). View > Reset Canvas Rotation levels the view again, or
  turns the camera back.
* **Layer Navigator**: hold `Y` in Draw, Edit or Sculpt mode, release over a layer to make it
  active; click the dot to hide a layer, the square to lock it. A quick tap of `Y` still opens
  Blender's Active Layer menu. Both shortcuts can be switched off in the preferences.

* **Palette files**: Import and Export under the palette of Draw mode (Color > Palette, Vertex
  Color) and Vertex Paint: GIMP `.gpl` palettes (GIMP, Krita, Inkscape, Aseprite) and Lospec
  `.hex` pixel-art palettes. The idea comes from Blender's old Paint Palettes add-on (GPL).

Rotate Canvas and the Layer Navigator follow Grease Pencil Tools by Samuel Bernou (GPL), once
bundled with Blender; the code is new.

Blender 5.2 and 5.3. Interface in English and Italian; Spanish, French, German, Japanese and
Simplified Chinese cover the strings that came from Frame By Plane, the rest is still English.

## Coming from Frame By Plane

Frame By Plane 10 no longer has these tools. Enable Better Grease Pencil while Frame By Plane is
enabled and it copies your Quick Shape settings once. Shapes drawn with Frame By Plane keep their
data (`fbp_shape_*` stroke attributes), so the Shape Gizmo still edits them.

## Development

`_shared/` is a generated copy of the repository's `shared/` folder: edit `shared/`, then run
`python tools/sync_shared.py`. Tests (Better Grease Pencil installed as an extension):

```bash
for test in better_grease_pencil/tests/*_regression.py; do
    [ "$(basename "$test")" = interactive_regression.py ] && continue
    blender -b --factory-startup --python-exit-code 1 --python "$test" || break
done
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python better_grease_pencil/tests/interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python better_grease_pencil/tests/canvas_tools_interactive.py
```
