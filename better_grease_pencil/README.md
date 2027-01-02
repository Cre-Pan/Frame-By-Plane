# Better Grease Pencil

Drawing tools for Grease Pencil, split out of Frame By Plane 10.

* **Quick Shape**: rest the pen at the end of a line, arc, ellipse or rectangle and the stroke
  becomes a clean shape. Ctrl snaps the angle, the settings are in the add-on preferences.
* **Shape tools** (Draw mode toolbar): Line, Polyline, Arc, Rectangle, Ellipse, Polygon, Star,
  Arrow and Smooth, with the **Shape Gizmo** to edit the last shape (move, extrude, insert and
  delete points, handle types).
* **Puppet** (Draw and Edit mode toolbar): pins hold the drawing like a puppet. Click to add a
  pin, drag a pin to bend the strokes of the current frame around the other pins. With
  **Along Lines** (on by default) the drawing bends as rigidly as possible along its strokes,
  joined where they touch or cross: raising an arm that hangs next to the body leaves the body
  and the other arm where they are, and the arm keeps its length. Off, the pins pull whatever is
  near them on screen (a rigid Moving Least Squares map). The mouse wheel turns the dragged pin,
  Shift+click selects more pins, Alt+click or `X` deletes them, Esc cancels a drag.
  **G**, **R** and **S** move, turn (one pin alone turns the drawing around it) and scale the
  selected pins, bending the drawing; **A** and **Alt+A** select and deselect all the pins.
  Picking a pin is no Undo step. Pins are kept per layer and per keyframe: a pose keeps its pins
  where they were posed, and a keyframe without pins starts with those of the keyframe before
  it when its drawing is a copy of that one (a frame drawn anew starts without pins). A pin
  holds every stroke under it, strokes drawn over it later included. **New Keyframe** (or Auto
  Keying) adds a keyframe with a copy of the drawing before changing a frame that has none. Each
  drag is one Undo step. **Ctrl+click** adds a locked pin (or locks the pin under the mouse):
  what is inside its circle stays rigid while the rest bends, loose strokes inside it (an eye in
  a head) included; the mouse wheel while dragging a locked pin sizes its circle.
  **In-betweens** fills the frames between the two poses around the current frame: every part of
  the drawing turns towards the next pose a little more at each frame, so a swinging arm moves on
  an arc and keeps its length (a straight blend of the points shortens it). Step (1 on ones, 2 on
  twos) and Easing in the redo panel; the in-betweens are breakdown keyframes, replaced when made
  again (a breakdown drawn or posed by hand stays, and counts as a pose), and the two poses must have the same strokes (one posed from a copy of the other).
  Header: Falloff, Along Lines, Active/All Layers, Only Selected (Edit Mode), New Keyframe, Show
  Pins, Clear Pins, In-betweens.
* **Round Corners**: `Ctrl+B` in Edit Mode rounds the selected corners of the strokes.
* **Stroke and Fill colors**: separate Stroke and Fill colors for Draw and Vertex Paint (N panel >
  Grease Pencil and the tool header), Swap, and `Shift+X` to sample the color of a stroke. The
  color popover has an Alpha slider (in Draw it is the brush's Mix Factor) and a row with the
  last colors you picked.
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
```
