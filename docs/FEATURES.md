# Frame By Plane feature guide

Frame By Plane is a Blender 5.2 LTS and 5.3 extension for image-sequence animation, Grease Pencil drawing, layered artwork and 2.5D multiplane compositing.

## Supported sources

- Still images and numbered image sequences
- Folders of animation frames
- Video files supported by Blender
- Layered PSD artwork
- Procreate projects
- Solid-color, gradient, holdout and cutout planes

## Animation workflow

- Loop, Ping-Pong and One Shot playback
- Frame offsets, holds and sequence controls
- Viewport Scrub Bar with bookmarks and Preview Range: hold < to scrub, exact on the bar and faster further away, then glide back to the start frame on release
- Compact Timeline playback controls with configurable endpoint, keyframe and delta jumps
- Synchronized time controls across Timeline, Dope Sheet, Graph Editor, NLA and Sequencer
- Apply Stepped in the Graph Editor: turn the Stepped F-Curve modifier into Constant keyframes, one per step, in one click
- Bidirectional Scene Strip frame synchronization while keeping the editor's current Scene
- Grease Pencil timing (Plane → GP, GP → Plane, Offset, Auto Sync) and onion skin tools
- Independent Grease Pencil Stroke and Fill colors in Draw, Vertex Paint and Edit modes
- Stroke, Fill and Both drawing targets, mixed-selection swatches, X swap and Stroke-only Shift+X sampling
- Grease Pencil Shape Tools: Line, Arc, Arrow, Rectangle, Ellipse, Polygon, Star, Polyline and Smooth Line in the Draw mode toolbar, with X/Y, sides/points, inner radius and corner roundness in the Tool Header (live on the last shape)
- Grease Pencil Shape Gizmo (5.3, Select tool in Draw mode): move, scale, rotate around a movable pivot; shape handles for sides/points, inner radius, roundness, arc curvature, line ends; Bézier points and handles
- Grease Pencil Round Corners: Ctrl+B in Edit Mode rounds the selected points (Squircle or Round, Width, Corner Points; 0 points = bevel cut), with Bezier segments split exactly
- Grease Pencil Quick Shape: rest the pen at the end of a line, arc, ellipse, rectangle, polyline or polygon to get a clean shape with only its own points; mouse wheel for the point count, Shift for precision, Ctrl to snap, Points, Curve Type and Corner Type (Squircle/Round) in Adjust Last Operation, on/off button in the 3D Viewport header
- Image Editor painting like Grease Pencil Draw Mode: an Erase tool below Paint with its own eraser brush, the Tool Settings bar (brush selector, Size, Strength, pen pressure, Advanced, Stroke) and the toolbar shown when an editor switches to Paint, and a Randomize panel in Stroke for hue, saturation and value

- Flat Grease Pencil strokes: an icon in the tool header lays the strokes flat on a plane or a mesh surface with the same materials; settings in the Modifiers tab, with Influence by layer, layer group, pass index or material, with Invert
- Camera-facing layers, projectors and 2.5D depth controls

## Image Editor painting

- Shape tools in the Image Editor toolbar (Paint mode): Line, Arrow, Arc, Rectangle, Ellipse, Polygon and Star, painted into the image with anti-aliasing. Outline in the brush color with its width, optional fill color, opacity and Erase in the Tool Header; Shift for precision, Ctrl to snap, Alt from the center, mouse wheel for sides and points
- Image Editor Quick Shape: draw free hand and keep the cursor still a moment; the line becomes a clean line, arc, ellipse, rectangle or polygon (mouse wheel: the other readings), or stays free hand when released without a pause
- Pixel selection: Select Box, Select Ellipse and Select Lasso (Shift adds, Ctrl subtracts, a click deselects), shown as marching ants with every tool. Ctrl+C copies (also to the system clipboard), Ctrl+X cuts, Ctrl+V pastes in place, Ctrl+Shift+V pastes the system clipboard, Shift+D duplicates, G moves, Delete clears; pasted, duplicated and moved pixels float until a click or Enter (Esc cancels, arrow keys nudge). Ctrl+A, Alt+A and Ctrl+I select all, none or the inverse
- Selection gizmo with the Select tools: drag inside to move, square handles to scale (Shift keeps the proportions, Alt from the center), the round handle to rotate (Shift in 15 degree steps); Ctrl+D deselects and X clears the selected pixels
- Each shape, paste, move or delete is one Ctrl+Z, and it works on image sequences too: the frame shown is edited, and Image > Save Sequence writes only the changed frames to disk

## Layer and effect workflow

- Layer List folders, visibility, solo, locking, selection and color tags
- Plane groups with a box rig (nearest and farthest plane joined at the corners): one click selects the group, a double click enters it and fades the planes outside
- Blend modes, clipping, opacity and alpha-aware geometry
- Reorderable, resettable non-destructive effect stacks
- Distortion, blur, color, lighting, stylization and utility effects

## Masks and compositing

- Shape, color, luminance, channel, gradient, noise and imported masks
- Grease Pencil masks with live preview and baked output
- Retouch layers on image sequences: per-drawing PNG layers, masks and clipping masks in a `+Livelli` folder, merged non-destructively before the plane effects
- Blender-native compositor groups with artist-node preservation and explicit render opt-in
- Safe Repair snapshots and rollback-aware project health checks

## Production and diagnostics

- Project folders: generated media is saved in an `assets` folder next to the `.blend`
- Save/reopen and Undo/Redo-aware state management
- Background rendering and image-sequence output
- Diagnostic reports designed for GitHub bug reports
- No telemetry and no automatic project upload

For installation, see [INSTALLATION.md](INSTALLATION.md). For common failures, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
