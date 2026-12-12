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
- Grease Pencil timing (Plane → GP, GP → Plane, Offset, Auto Sync) and onion skin tools
- Independent Grease Pencil Stroke and Fill colors in Draw, Vertex Paint and Edit modes
- Stroke, Fill and Both drawing targets, mixed-selection swatches, X swap and Stroke-only Shift+X sampling
- Grease Pencil Shape Tools: Line, Arc, Arrow, Rectangle, Ellipse, Polygon, Star, Polyline and Smooth Line in the Draw mode toolbar, with X/Y, sides/points, inner radius and corner roundness in the Tool Header (live on the last shape)
- Grease Pencil Shape Gizmo (5.3, Select tool in Draw mode): move, scale, rotate around a movable pivot; shape handles for sides/points, inner radius, roundness, arc curvature, line ends; Bézier points and handles
- Grease Pencil Round Corners: Ctrl+B in Edit Mode rounds the selected points (Squircle or Round, Width, Corner Points; 0 points = bevel cut), with Bezier segments split exactly
- Grease Pencil Quick Shape: rest the pen at the end of a line, arc, ellipse, rectangle, polyline or polygon to get a clean shape with only its own points; mouse wheel for the point count, Shift for precision, Ctrl to snap, Points, Curve Type and Corner Type (Squircle/Round) in Adjust Last Operation, on/off button in the 3D Viewport header
- Camera-facing layers, projectors and 2.5D depth controls
- Drawing Sequence: an empty, transparent image sequence plane (size, number of drawings, Frame Hold) painted frame by frame in the Image Editor; saving the .blend writes the painted drawings to their PNG files

## Moved to Better Timeline

The Scrub Bar, Link Timelines and the playback buttons are now a separate add-on,
**Better Timeline** (folder `better_timeline/` in this repository): hold < to scrub in the
Viewport with bookmarks and Preview Range, linked Timeline, Dope Sheet, Graph Editor, NLA
and Sequencer, Scene Strip frame sync, configurable playback buttons and Apply Stepped in
the Graph Editor. With both add-ons enabled, Better Timeline imports your Scrub Bar settings
from Frame By Plane once.

## Moved to Better Grease Pencil

Quick Shape, the shape tools with the Shape Gizmo, Round Corners and the separate Stroke/Fill
colors are now in **Better Grease Pencil** (folder `better_grease_pencil/`), together with the
new Flat Strokes and Clipping Masks. With both add-ons enabled, Better Grease Pencil imports
your Quick Shape settings from Frame By Plane once; shapes drawn with Frame By Plane can still
be edited with the Shape Gizmo.

## Better Image Editor

Painting tools for the Image Editor are a separate add-on, **Better Image Editor** (folder
`better_image_editor/`): paint bars shown once, an Erase tool, Randomize, shape tools and
Quick Shape, and pixel selection with copy, paste, duplicate and move.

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
- One Grease Pencil mask shared by several layers, projected onto each plane; its keys shown in the Timeline
- Imported Layer Mask lists the masks of the other layers, with preview and settings
- Blender-native compositor groups with artist-node preservation and explicit render opt-in
- Safe Repair snapshots and rollback-aware project health checks

## Production and diagnostics

- Project folders: generated media is saved in an `assets` folder next to the `.blend`
- Save/reopen and Undo/Redo-aware state management
- Background rendering and image-sequence output
- Diagnostic reports designed for GitHub bug reports
- No telemetry and no automatic project upload

For installation, see [INSTALLATION.md](INSTALLATION.md). For common failures, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
