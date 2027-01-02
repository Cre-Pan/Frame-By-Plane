# Changelog

All notable public changes to Frame By Plane are documented here.

## [10.1.2] - 2027-01-02

Frame By Plane 10.1.2 stops Blender from crashing after Undo, keeps retouches safe, imports PSD files with the right layer order, masks and opacity, and makes commands work while a Lattice is edited or a layer is painted.

### Release

- Version 10.1.2 in the manifest, runtime contract, packaging, publishing tools, CI gate and release notes. Better Timeline, Better Grease Pencil and Better Image Editor 1.1.2.

### Fixes

- **Commands work while a Lattice is being edited or a layer is being painted:** Create Color Plane, Duplicate Layers, Select Missing Layers, selecting a frame from the list, Split Sequence, Merge and the import commands stopped with a Python error outside Object Mode. They now return to Object Mode first, as the Layer List already did.
- **Color of a frame in the list:** in some cases the color chip of a Color Plane frame ignored the new color.
- **Split Sequence:** choosing only transparent frames, or leaving only those behind, now gives a clear message instead of a failed split.
- **Blender no longer crashes after Undo:** pressing Ctrl+Z after Retouch, after rebuilding a Lattice or editing its poses, after changing object masks, puppet grids, plane groups or Motion, after adding Motion or after removing an effect could close Blender. Part of it is a Blender fault (a helper deleted and created again can keep an old reference), which Frame By Plane now avoids.
- **Retouch follows Undo and Redo:** undoing the start of a retouch closes it, redoing it opens it again, and the painted layers are never replaced by a black image.
- **Retouch, soft strokes no longer get darker:** semi-transparent pixels of a retouch layer lost color every time their drawing was shown again while retouching, and looked too dark once merged. Merged frames are made again when the file is opened; strokes already darkened in the layer files stay as they are.
- **Retouch, renaming a sequence on disk:** layers and masks are renamed with their drawings. Before, the retouch disappeared from the plane, although its files were still on disk.
- **Retouch, a drawing that cannot be saved is not lost:** with a full or unreachable disk the strokes stay in memory, the Retouch Layers panel shows a warning, and the next save of the file tries again. A failed write no longer damages the previous version.
- **Retouch, damaged layer list:** when `fbp_layers.json` cannot be read, the layers come back from its backup and from their folders. Before, adding a layer replaced the whole list.
- **Lattice commands that stop with a warning leave nothing behind:** they could leave a cage on a layer that had none.
- **PSD import, order of the layers:** the background was placed nearest to the camera and the top layer farthest. Layers now keep the order of Photoshop, and the setup list shows them from the top down.
- **PSD import, opacity and visibility:** each layer's values were also given to the layers imported before it, so one hidden layer could hide the others.
- **PSD import, masks:** the mask of a group was ignored, a layer's Fill was ignored, and a thin line appeared around masked layers. A group with a mask now becomes one plane, like groups with their own opacity.
- **PSD and Procreate import, clipping and blend modes:** they could use the wrong layer as the one below.
- **Compositor nodes:** adding one without an open Compositor editor gives a clear message instead of a Python error.
- **Scripts without a window:** changing frame after Undo could crash Blender in background mode.

### Performance

- **Many selected layers:** the Add Effect menus open about five times faster with 64 layers selected, as fast as with one.
- **Import and timing:** importing many sequences takes about 20% less time, and changing Start Frame on a looping sequence about half.

### Better add-ons 1.1.2

- **Better Image Editor, OpenRaster export:** an export that stops half way, for example with a full disk, no longer ruins the `.ora` file already there.
- **Better Image Editor, locked layers:** after undoing a lock, painting and locking again, a stroke on the locked layer brought back the old pixels and lost the new ones. Renaming a layer no longer disables its lock.
- **Better Grease Pencil, Puppet In-betweens:** a breakdown drawn or posed by hand between the two poses is kept and used as a pose, instead of being replaced. In-betweens made with an earlier version count as drawn by hand: delete them to make them again.
- **Better Grease Pencil, renamed layers:** Puppet pins and Clipping Masks follow a layer or group when it is renamed.
- **Better Timeline, Remove Frames:** a drawing or a stepped key on the removed frames that was still shown after them stays, from the first frame left.
- **Better Timeline, bookmarks:** deleting a bookmark no longer turns another marker on the same frame into a bookmark.
- **Better Timeline, Scrub Bar:** copied drawings can still be pasted after Ctrl+Z.

### Maintenance

- Functions copied in several files (compositor library index, 3D Viewport checks, Shape Mask gizmos, selection changes) exist once.

## [10.1.1] - 2027-01-02

Frame By Plane 10.1.1 fixes a Blender crash when an add-on is installed or updated with a project open, makes effects faster to add and to play, repairs and improves the weakest effects (Crystal, Bloom, Color Key, Surface Conform, Felt Fuzz, Array, Kinetic Tiles, blurs), and turns the welcome splash into a deck of cards.

### Release

- Version 10.1.1 in the manifest, runtime contract, packaging, publishing tools, CI gate and release notes. Better Timeline, Better Grease Pencil and Better Image Editor 1.1.1.

### Fixes

- **Image effects above 3D effects no longer ruin them:** Invert, Tint, Blur, a mask or any other image effect above Text Matrix, Image Solids or Knit & Crochet made the layer disappear, filled Frame Stack with rectangles and removed the look of Crystal, Broken Glass with its glass material, Cutout Outline, Fiber Tufts, Paper Shards and the sides of Extrude. Each piece now keeps its own material and the image effect passes through it. Knit & Crochet, Crystal and the copies of Frame Stack also follow image effects placed below them, which they ignored. Effects that read the drawing again (blurs, Bloom, Shadow, Ink, Ascii...) act on the current drawing only, not on the earlier frames of Frame Stack or on a picked outline color. Saved projects are updated when they are opened, so a layer that combined these effects can look different.
- **Blurs, edges and print effects work together with color effects:** effects that read the layer image again (Gaussian, Directional, Triangle and Depth Blur, Tilt Shift, Oil Paint, Stained Glass, Dot Matrix, RGB Pixels, Ascii, Textellation) erased every color effect applied before them. They are now always applied first, whatever their row, and their settings say so; a red line warns when two of them hide each other. Chromatic Aberration, Riso Print, Sharpness, Sketch and Adaptive Threshold keep their row and follow the colors they receive instead of mixing in the original ones. Layers where a color effect was being erased change look when the file is opened.
- **Extend keeps its added area under the image effects:** blurs, Ascii, Textellation, Dot Matrix, RGB Pixels, Stained Glass, Luminance, Channel and Edge Distance masks, Rim, Oil Paint, Ink, Emboss and the other effects that read the image again emptied or smeared the strips that Extend adds. They now follow the chosen mode (Repeat Flipped, Repeat, Transparent, Edge Pixel), and the Bloom glow and the Stained Glass frame reach the new border. Layers without Extend do not change.
- **Right result on a sequence Blender has not loaded yet:** pixel radii came out as large as the whole image, so Depth Blur made the drawing vanish, Dither turned black and Detect found no edges. The size stored at import is used until the sequence is loaded, and files saved with the wrong size are repaired.
- **Thin lines survive blurs and Oil Paint in EEVEE:** Gaussian, Directional and Depth Blur and Oil Paint lost outlines that Cycles kept.
- **Radii that fit the image:** a new blur, edge or print effect scales its pixel sizes to the drawing (twice as large in Full HD, four times in 4K), and so do the built-in presets. A new Adaptive Threshold gives clean white in flat areas instead of grey. Existing effects keep their values.
- **Dot Matrix shows dark drawings:** dots followed the light so strictly that dark hair, clothes and lines were almost empty. A new Dot Matrix lifts the dark areas, and the presets are redone: LED Wall and Dead Display light their dots on a black panel, and Printed Dots prints dark ink on paper, with the large dots on the dark areas. Invert is now called Large on Dark. Existing effects keep their values.
- **Wave Mask Detail works from the start:** it changed nothing until Detail Roughness was raised from zero. A new Wave Mask draws the same clean stripes, now with Detail at zero and Detail Roughness at 0.5, so raising Detail roughens their edges right away; Reset returns to those values. Reset also gives Adaptive Threshold back the clean white of a new effect. Existing Wave Masks look the same; raise Detail Roughness to use Detail there.
- **Blender no longer crashes when an add-on is installed, updated or disabled with the Modifiers tab open:** Frame By Plane and Better Grease Pencil each added a header-less child panel to Blender's Geometry Nodes modifier panel. Blender 5.3.1 then animated the modifier panels without end, on every object with a Geometry Nodes modifier, and crashed when any add-on removed a panel meanwhile. The controls an effect cannot show as modifier inputs (curves, colour ramps, Crop buttons, the effect's mask) are now in one panel at the top of the Modifiers tab that follows the active modifier; Flat Strokes has its own panel there. This also stops the constant redraw of the Properties editor. Before they unregister, the add-ons also end any panel animation still running.
- **Mesh effects no longer fill the memory:** Crumple subdivided every face it received, so above Image Relief or Crystal a render could take more than 7 GB on a tiny drawing. It now adds only the detail that is missing, on each separate piece. Frame Stack keeps a single copy of a heavy mesh (Knit & Crochet, Crystal, a dense Image Relief) instead of one per slice, and above Knit & Crochet its slices show the earlier frames instead of black shapes. Crystal at its highest settings stops at about one million faces on the front: a test that went past 7 GB now renders in about a second. Settings inside these limits render the same image as before, and saved files are updated when they open.
- **Frame Stack above Knit & Crochet keeps its copies with few columns:** with large stitches the earlier frames vanished or turned black.
- **Felt Fuzz follows the silhouette:** every strand is tested against the image alpha. Before, whole blocks of a 4 x 4 grid were kept or dropped, so the edge of a drawing could stay bald and thin lines got no fuzz. The viewport now shows 5% of the strands instead of 0.25%, which was practically nothing; renders are not affected by this setting.
- **Felt Fuzz Spread:** a new control leans the strands at random, so the fuzz also shows when the camera faces the layer. It starts at zero, which keeps the look of existing projects.
- **Color Key no longer hides the layer when it is added:** it used to keep only pure green. It now looks at the drawing shown on the current frame and keys out the flat background along its borders (green or blue screen, white paper, any color); a drawing without one stays as it is. Reset does the same, **Remove Background Color** looks again after the image changes, and a key added as the mask of one effect starts from the drawing's main color.
- **Better keys from Color Key:** the new Light Variation also removes the shadows of an uneven green screen without touching black lines, Despill takes out only the key's hue instead of turning the edges grey, and the new Despill Reach cleans the colored fringe that stays around the drawing. Files saved before keep their matte; their Despill changes only in the soft edge. Layers clipped to a keyed layer follow the same matte.
- **Effect presets apply again:** most built-in presets (117 of 141, on every effect) changed nothing and answered "already applied", because a value such as 0.2 is read back from Blender as 0.2000000030.
- **Effects no longer change place in the stack by themselves:** when image and mesh effects were mixed on a layer, an effect copied to other layers could move to another position at the next refresh, which changed the look of the layer.
- **Recolor, Gradient Map and Gradient Light show all their settings with several layers selected:** their panel stopped at the Color Ramp with an error, and edits of the ramp were not copied to the other selected layers.
- **Apply Effects, layers without Emission:** with the default EEVEE engine their baked images came out black. They now keep their colors, as with Cycles.
- **Apply Effects, Opacity:** keyframed Opacity and Group Opacity acted twice after baking, so a layer at 40% dropped to 16%. Opacity is no longer written into the images: the layer keeps it, with its keyframes.
- **Apply Effects changes only its own layer:** with several layers selected, the others lost their Start Frame, Playback mode and Opacity. The baked images also have no dithering noise.
- **A layer with keyframed or Group Opacity accepts a new image sequence:** replacing its images, or Apply Effects, could fail and put the old sequence back.
- **Transform Layer and Timing / Sequence Settings:** no more errors in Adjust Last Operation after the layer is deselected.
- **Better Image Editor, OpenRaster:** a damaged file gives a clear message and leaves no half-read images; if only one layer is damaged, the others open and the message names it. Layers with the same name, which Krita allows, each get their own, and layers in a hidden or transparent nested group stay hidden or transparent.
- **Better Grease Pencil, Round Corners:** points that already look smooth are left alone. Repeating the command multiplied the points of a stroke by up to 26 each time, until Blender stopped responding.
- **Array and Kinetic Tiles no longer turn black in Cycles:** the transparency limit Frame By Plane raises for a render now counts every Array copy and every tile wall a ray can cross, also together, with Frame Stack or keyframed, up to Blender's maximum of 1024 (it stopped at 128). The image does not change where it was already right.
- **Array no longer hides or ignores other mesh effects:** Array is now added above the other mesh effects, and a mesh effect added later goes right below it, so every copy shows it. Adding Kinetic Tiles, Sculpt Waves, Accordion Fold or Image Relief to a layer with Array made the layer disappear; those four now also keep the copies when Array is moved below them by hand, and in files saved that way.
- **3D effects on the same layer no longer erase each other:** a new effect takes the place in the stack where the others survive. Frame Stack, Extrude, Cutout Outline, Felt Fuzz, Fiber Tufts and Paper Shards stay above the effects that rebuild the plane (Accordion Fold, Image Relief, Sculpt Waves, Kinetic Tiles, Crystal, Broken Glass, Surface Conform), Surface Conform goes below the effects that bend it, and Frame Stack goes below the fuzz, tufts, shards and stitches, which copied for every frame could take half a minute or fill the memory. Rows already on the layer do not move.
- **Text Matrix, Image Solids and Knit & Crochet follow the layer as it is:** on a folded, curved, broken or cropped plane each letter, solid or stitch reads the image where it stands, instead of stretching it or making it vanish, and the outline, fuzz, tufts, shards and earlier frames added below them stay visible. Fiber Tufts and Paper Shards also cover the pieces of Broken Glass and a plane laid on a surface. Layers in saved files are updated when the file opens; where one of these effects sits above another 3D effect, the look can change.
- **Crystal with Broken Glass or Kinetic Tiles** keeps its material: the pieces were black, or nearly nothing was left.
- **Lattice also bends Text Matrix, Image Solids, Knit & Crochet, Array, Fiber Tufts and Paper Shards:** added after one of them it did nothing, and after Felt Fuzz it could fill the memory. A new Lattice now bends the plane before them.
- **A red line says why a 3D effect does nothing:** the settings name the effect that hides it and where to move it. Text Matrix, Image Solids and Knit & Crochet cannot be combined with each other or with Extrude, and adding one says so.
- **Array leaves out copies scaled down to nothing:** with a negative Scale Step and many copies they drew a trail of dots behind the stack.
- **Array and Kinetic Tiles show in the viewport what they render:** by default the viewport and playback now use the same number of copies and tiles as the render (16 copies, level 4). Final renders do not change.
- **Kinetic Tiles, Close Back:** a new option closes raised tiles behind, for shots where the camera sees the back of the layer. Tiles at rest no longer carry walls of zero height.
- **Bloom has a real glow:** it only tinted the bright areas. Now the light of the highlights spreads around them and past the edges of the drawing, in Cycles and EEVEE. New Size and Samples settings and three presets (Soft Glow, Neon, Street Lamp). Glow Color tints the color of the highlights instead of replacing it, and Threshold follows the brightness the eye sees. The glow fades out before the picture border, so a drawing close to it shows no straight cut. Bloom already on saved layers is updated when the file opens and keeps its settings and keyframes; the look changes, because the glow is new. The glow reads the original picture: color effects evaluated before Bloom stay visible but do not recolor it.

### Surface Conform

- **It works as soon as you choose the target:** added without a target, the effect was saved as if it had been hidden, so choosing the target did nothing and switching the eye back on left the render off. The same could happen to Accordion Fold, Sculpt Waves and the other mesh effects that pause while their strength is zero.
- **Project, the new default Method:** the plane is laid straight onto the surface and the drawing keeps its proportions from the front. Nearest wraps it to the closest points as before; layers in saved files keep it.
- **Clean outline:** the drawing no longer cuts through round or sharp targets between its points, and Nearest no longer gets a ragged outline on faceted ones.
- **Soft Limit** fades the plane back to flat before Max Distance instead of cutting it off. Targets can also be instances, and a target picked in the Modifiers tab is no longer discarded.
- New layers start at Viewport 5, Playback 4 and Render 6. Like other defaults, this also applies to saved layers whose quality was never changed.

### Performance

- **Felt Fuzz renders faster:** a strand is bent once and repeated, and thin strands are flat ribbons of 4 triangles instead of tubes of 12. With the default settings (50,000 strands) a 160 x 120 Cycles render on one core takes about 1.3 seconds instead of 4, a Full HD one at 32 samples on four cores about 11 instead of 13.5, and the strands need about a third of the memory. Strands thicker than 0.002 stay tubes. Saved projects get the new version when they are opened.
- **3D effects play faster over an image sequence:** the current image is now passed to the effect as a modifier value instead of being written inside its node tree, which Blender then rebuilt at every frame. With a 960 x 540 test sequence a frame takes about 13 ms instead of 20-22 with Crystal, 9 instead of 15 with Text Matrix, 4 instead of 9 with Broken Glass and 3 instead of 7 with Knit & Crochet. The result is the same, and saved projects get it when they are opened.
- **Lighter Bloom, blurs, Edge Distance Mask and Frame Stack:** Cycles renders of a layer with one of these effects take about 2 to 14% less time in the same test, with the same image. Samples above the Samples setting no longer leave anything to compute.
- **Adding effects is about three times faster:** in the 60-layer profile scene a Gaussian Blur takes about 50-60 ms instead of 180 and a Wave Warp about 20 ms instead of 50. The sequence timing and the unused blur samples are set once on the effect's template instead of on every copy, and the effect's row in the Modifiers panel is copied from an identical, unedited one instead of being rebuilt input by input.
- **Smoother timeline with Mesh Wiggle:** Wiggle moves to its next step before Blender evaluates the frame, so stepped frames are no longer evaluated twice. Image sources and material animation are re-checked per layer only after an edit (and every 2-3 seconds). In the same scene a frame takes about 16 ms instead of 21 and the slow ones about 20 ms instead of 36.
- **Smoother timeline with Animate on mesh effects:** Wind, Sculpt Waves, Paper Shards and the other mesh effects with Animate also take their next step before Blender evaluates the frame. With 30 layers and animated Wind and Sculpt Waves on every third one, stepped frames take about 17-22 ms instead of 31-34.
- **Faster first use of an effect:** the bundled effects library now holds the groups with their sequence timing, blur samples and panel inputs already set, instead of preparing them the first time each effect is used in a session. The first Gaussian Blur takes about 160 ms instead of 240 and the first Wind about 110 instead of 200; Wave Warp and Mesh Wiggle are about the same. Saved node layouts are also recognized after a restart.
- **Crystal is much lighter:** the relief is refined before it is shaped instead of passing through a Subdivision Surface, which took about 90% of its time. On a 1280 × 720 drawing at the default viewport quality it evaluates in about 12 ms instead of 33, and with Back Thickness in about 20 ms instead of 170; at render quality with Back Thickness, in about 0.2 s instead of 0.8.
- **Lighter effect stack refresh:** the stack order is read without rebuilding every effect's settings, and the layer's materials are scanned once per refresh instead of once per effect. On layers with seven effects, adding one takes about 60 ms instead of 80 and a refresh about 13 ms instead of 19.
- **Faster timing edits in plane groups:** changing Start Frame, Duration or Playback of a layer with Group Opacity or keyframed Opacity no longer rebuilds its material. It takes about 5 ms instead of 75.
- **Better Image Editor merges layers about three times faster without a GPU**, and saves OpenRaster files faster.

### Crystal

- **The silhouette follows the drawing:** border vertices slide onto the alpha contour, so edges are smooth instead of stepped or spiky, and thin strokes stay whole. The default viewport quality is now closer to the drawing than the render quality was.
- **Viewport and render match:** Edge Width is measured on the plane instead of in grid cells, so the bevel has the same width at every Subdivision. Final renders of existing projects get the wider bevel that the viewport showed; lower Edge Width to narrow it.
- **Back Thickness makes a correct closed volume:** the side walls faced inwards, which rendered as streaks and holes in Cycles. The volume is now watertight, with crisp edges where the walls meet the front and back.
- **Image Distortion for what passes behind the crystal:** turn it on and a character behind the crystal stays readable but stretches along the crystal, sways, breaks into facets and bends at the border, instead of scattering on every bump. Stretch, Waves, Facet Shift, Facet Size, Edge Bend and Subject Distance can be animated, and two presets, Funhouse Mirror and Cartoon Facets, start from it. It works in Cycles, and in Eevee with Raytracing on. It is off in existing crystals.
- **Clay Smoothing is now Surface Detail:** it adds real detail to the relief, colors and silhouette instead of averaging them. Crystal layers in saved files are upgraded when the file opens and keep their settings.

### Compositor effects (Blender 5.3)

- **Depth Fog and Depth Blur in Add Scene Effect:** the two effects that read the scene's depth are now in *Add Scene Effect > Camera & Lens Effects*, with a thumbnail; before they were only in the node editor with the Compositor Tools on. Adding one connects it to the scene, turns on the Z pass and sets its distances from the layers the camera sees; Depth Blur focuses on the camera's depth of field distance, if it is on, or on the selected layer.
- **Depth Blur without halos:** the sharp subject no longer bleeds into the blurred background, and a blurred foreground spreads softly over what is behind it instead of being cut at its outline. New Foreground and Background amounts and Show Blur, and it works with a transparent film.
- **Depth Fog with clean edges:** the jagged, speckled outlines around the cut-out planes are smoothed, and there is no light fringe with a transparent film. New Sky amount, to keep the empty background clear, and Show Fog. Density works the right way round: higher is thicker. Effects already in saved files keep their look.
- **Thumbnails in the Asset Browser:** the 68 Frame By Plane effects for Scene Effects and strip modifiers showed a generic icon. Each one now has a preview of its result on the same sample picture, like Blender's own effects. The effects and their start values are unchanged.

### Internal

- Removed the old Effect Stack lists and their drag operator, which no panel has drawn since effects moved to the Modifiers tab. A new test checks that every name the add-on reads from its own modules exists.

### Welcome splash

- **A description behind an info button:** the info button beside the title (or the I key) smoothly raises the title and fades in a short description of the add-on below it; a click on it, Esc or another card puts everything back the same way.
- **More news on each card:** up to four lines about the version of that add-on.
- **The cards speak seven languages:** English, Italian, Spanish, French, German, Japanese and Simplified Chinese, from Blender's language setting. The splash `API` is 4.
- **The splash is now a deck of cards:** one card per add-on in the style of the 7.1 to 9.0 release splashes, with an illustration, the news in the middle and the links and the Tutorial button on the right. Version number and button take their colour from the illustration. The cards behind peek out above the front one with their name; the arrows, the mouse wheel, the arrow keys or a click on a card behind flip through them up to the last one; the X, Esc or a click outside sends the cards left away one after the other. Titles use Arial Rounded MT Bold when the computer has it (macOS, Windows with Office), otherwise Nunito. The 3D Viewport, whatever its size, smoothly pushes the other editors aside before the cards appear, and every border goes back to its place after they are gone (in a project that takes more than 80 ms to redraw they jump there instead), also from Blender menu > Frame By Plane: Welcome. Pictures and fonts (Nunito and Arimo, OFL) live in `shared/welcome` and `tools/sync_shared.py` copies them next to each `splash.py`; the splash `API` is 3.
- **Doodle Music is the fifth card** of the welcome splash, next to Frame By Plane and the Better add-ons: draw music with Grease Pencil and let it drive the animation (Pilot node, keyframes, a Geometry Nodes group and `doodle.*` events on the shared event bus). Each add-on released on its own can now give its card a download page (`url`).

## [10.1.0] - Unreleased

Frame By Plane 10.1.0 brings the work merged after 10.0.0: a welcome splash with a tab for each add-on, Drawing Sequence planes, nested plane groups, one Grease Pencil Mask for several layers, repairs for older, duplicated and appended layers, and Better Timeline, Better Grease Pencil (with the new Puppet tool) and Better Image Editor 1.1.0, plus faster playback with geometry and image effects and a split of the largest modules.

### Release

- Version 10.1.0 in the manifest, runtime contract, packaging, publishing tools, CI gate and release notes. Better Timeline, Better Grease Pencil and Better Image Editor 1.1.0.

### Compositor and Video Sequencer effects (Blender 5.3)

- **68 Frame By Plane image effects as Scene Effects and strip modifiers:** Turbulence, Halftone, Riso Print, Swirl, Ink, Pencil Sketch, Dither, Shadow, Rim, the color effects, the masks and more are rebuilt as compositor node groups (`tools/build_compositor_effects.py`, library in `assets/compositor_effects`). Each one works in the 5.3 Compositor stack (Add Scene Effect), as a Video Sequencer strip modifier (Add Modifier) and as a group node, with Factor and its own controls; mask effects make the image transparent outside the mask and have Invert and Show Mask.
- **In Blender's own folders:** the effects sit in Camera & Lens Effects, Creative and Mask next to Blender's presets, plus new Blur & Sharpen, Color, Distort, Light and Pixel & Print folders. This works through a "Frame By Plane Effects" asset library that the add-on registers; it stays registered while the add-on is disabled or updated (Blender reads a re-added library only after a restart), is removed on uninstall and can be turned off in Preferences > Frame By Plane. Effects whose name matches or is close to one of Blender's (Bloom, Chromatic Aberration, Vignette, Grain, Dither, Rim) end in "(custom)".
- The depth-aware Scene Effects are no longer in a Frame By Plane submenu of Add Scene Effect; they stay in the node editor's Add > Frame By Plane menus.
- Not included, because they need another layer, an object or a texture atlas: Crop, Extend, Emission, Lattice, Layer Blend, Alpha and Luma Matte, Clipping, Imported and Grease Pencil masks, Ascii, Textellation, Stained Glass, Curves, Gradient Map and Recolor (Tritone covers them), Triangle Mask and the mesh effects.

### Performance

- **Adaptive subdivision for Mesh Wiggle and Wind:** each Subdivide Mesh now adds only the levels missing from the mesh it receives (`max(0, ceil(level - log4(faces)))`), so Wind before Mesh Wiggle no longer gives 4,096 faces per layer (64 now). The groups are patched in place, so saved files upgrade too. In the 60-layer profile scene a frame went from about 65-85 ms to about 25 ms.
- **Image effects:** the full re-check of private image samples runs every 2-3 seconds per effect instead of every 2 seconds for all of them on the same frame, and the per-frame timing-curve check is skipped while the scene stamp shows no edit, Undo or file load.
- **Profiling on CI:** `tools/profile_hot_paths.py` and `tools/subdivision_audit.py` run in the *Performance profile* job (workflow dispatch or the `perf-profile` label).

### Code structure

- The largest modules were split, without behaviour changes: effect properties, generic mesh effects, effect menus, built-in effect builders (geometry, color, mask, UV), Grease Pencil operators, effect group helpers, layered-file imports, UI lists, compositor validation and Lattice operators now live in their own modules; unused re-exports were removed.

### Better Timeline 1.1.0

- Better Timeline 1.1.0: **Insert / Remove Frames and Retime Range** (Key menu of the Dope Sheet and Graph Editor, View menu of the Timeline, right-click menu > Time): make room after the current frame or take frames out, moving keys, Grease Pencil frames, markers and the scene end; or stretch a frame range to a new length. Ideas from Frameshift, GP Toolbox and Scene Retimer (no code copied).

### Better Grease Pencil 1.1.0

- **Line, Arc and Arrow no longer flash large at the click:** on the click, before the first mouse move, they were drawn about two units long (the Arrow with a large head) and only then followed the cursor. They now start as a dot under the cursor, like the other shapes.
- **A line bent with the gizmo no longer bends the next ones:** the bend went into the tool's Bend setting, so every following Line (and Arrow) was drawn as an arc. A new line or arrow is now always straight, with two points; only the gizmo or the Bend field bends the one just drawn, into a two point Bezier.
- **New Puppet tool** in the Draw and Edit mode toolbars: click to place pins on the drawing, then drag a pin to bend the strokes of the current frame around the other pins, like a puppet. The drawing bends **as rigidly as possible along its strokes** (Along Lines, on by default): strokes are joined where they touch or cross, so a pin only pulls what is joined to it. Raising an arm that hangs next to the body leaves the body and the other arm in place and keeps the arm's length; with Along Lines off the pins pull whatever is near them on screen (a rigid Moving Least Squares map). Radius, opacity and colors stay, Bezier handles follow. The mouse wheel turns the dragged pin, Shift+click selects more pins, Alt+click or X deletes them, Esc or right click cancels the drag; each drag is one Undo step. Pins are saved with the Grease Pencil data per layer and **per keyframe**: a pose keeps its pins where they were posed, an earlier keyframe keeps its own, and a keyframe without pins starts with those of the keyframe before it when its drawing is a copy of that one (a frame drawn anew starts without pins). **G, R and S** move, turn and scale the selected pins, **A / Alt+A** select and deselect them all; picking a pin is no Undo step. **New Keyframe** (on by default, or Blender's Auto Keying) adds a keyframe with a copy of the drawing before changing a frame without one. **Locked pins** (Ctrl+click): what is inside a locked pin's circle stays rigid while the rest bends, loose strokes inside it included; the wheel sizes the circle. **In-betweens** (header button) fills the frames between two poses with breakdowns that move along arcs, so a swinging arm keeps its length, with Step (ones, twos...) and Easing. Options in the header: Falloff, Along Lines, Active or All Layers, Only Selected (Edit Mode), Show Pins, Clear Pins and In-betweens.
- **The Pen and Round Corners no longer slow down on big drawings:** with the Pen active, every viewport redraw read the selection one point at a time (about 50 ms per redraw on a drawing of 40,000 points, so orbiting and drawing stuttered), and so did every Pen click. Round Corners read every point of every stroke before rounding the selected ones. They now read the selection in one call per attribute (about 1 ms) and Round Corners reads only the strokes with selected points.
- **Shape Gizmo, Ctrl on a corner (perspective):** dragging the corner past the middle of the box threw the strokes far away, and the box slid away from the strokes and from the mouse while dragging. The corner now stays under the mouse and stops before the box would fold inward, and the box keeps the same gap on every side of the strokes, also in perspective.
- Better Grease Pencil 1.1.0, **Stroke / Fill color popover:** an **Alpha** slider right under the color (in Draw it is the brush's Mix Factor, the alpha Blender gives new strokes), and a row with the **last 10 colors** picked, as small swatches: a click uses the color again. They are kept in the preferences.
- **The color no longer jumps back while it is being picked (Edit Mode):** every step of a drag first re-read the selection and wrote its previous color into the picker, so the cursor jumped, to the black corner of the reds when that color was black or grey. The color being picked is no longer refreshed until the picker lets go.
- **Quick Shape and Flat Strokes icons back on the right of the tool header**, before the icons other add-ons add there. When the Viewport is too narrow for them they move to the start of the header instead of disappearing past its edge.
- Edit Mode: no more Stroke / Fill icons beside the color strip (they only decorated it); a side with several colors keeps its list button.

### Better Image Editor 1.1.0

- **Normal Map** filter for the Image Editor (Image > Filters, previewed while its dialog is open): the image read as a height map becomes a tangent space normal map. Height from luminance, average or one channel; Strength, Smooth (blur the height first), Invert Height, Sobel or Simple slopes, OpenGL or DirectX green and Tileable (reads across the edges, for seamless textures). New Image (on by default) writes a packed Non-Color `<name>_normal` image and keeps the source; off, it changes the active layer in place, inside the pixel selection, as one Ctrl+Z. Idea from Image Editor Plus (GPL-3.0), written again for this add-on.
- **Better Image Editor, faster** (same results, pixel for pixel): Blur, Sharpen, the Normal Map's Smooth and the Drop Shadow's softness about 3 times faster (on a 2048 px image a Blur preview went from about 2.9 s to 1.1 s); Hue/Saturation/Value about 2 times faster; a filter dialog on a float image converts its pixels once instead of at every change of a setting; the layers merge faster after every stroke and slider change, above all with Layer Styles (each source layer read once, the colors not converted just to read the alpha, no extra copies), and wide Outlines are drawn up to 2 times faster.
- Opening another file frees the GPU textures that Lock Alpha keeps for the layers; before, they stayed in video memory for the rest of the session. A filter dialog opened right after closing another no longer starts a second preview timer.
- Better Image Editor 1.1.0: **OpenRaster (.ora)** export and import in the Image menu: layers, groups, visibility, opacity and blend modes to and from Krita, GIMP, MyPaint and Pinta.
- **Layer Styles:** Outline and Drop Shadow for a layer, kept as a layer below it and drawn again when the layer is painted or the style changes.
- **Normal Map panel** in the Layers tab (Generate Normal Map moves here from Image > Filters). Generated maps remember their source and settings: the panel edits them and the map is drawn again; with **Live** on the map follows its source whenever it changes, also while a stroke goes on. **PBR Set** makes Normal, Ambient Occlusion, Curvature and Roughness maps from one image and a material with them wired to a Principled BSDF. **Tools**: Flip Green (OpenGL / DirectX), Normalize, Blend Normal Map (Reoriented Normal Mapping). **Paint Direction** sets the brush color to the normal of a direction. Ideas from Materialize, Laigter and Krita's tangent normal brush (no code copied).

### Merge Held Frames

- **New import checkbox:** *Merge Held Frames*, next to Crop Alpha in the import options, the Plane Settings popup, the sidebar and the Import Defaults preference. When on, consecutive frames of an image sequence with identical pixels become one row whose duration is the sum of the merged frames, so a frame-by-frame export (for example Procreate Dreams *Frames as images*) arrives as one row per drawing with the same timing. Only consecutive frames are compared, so a drawing that returns later keeps its own row. Byte-identical files are matched without decoding; otherwise the visible pixels are compared, ignoring colour under fully transparent pixels. Videos and single files are untouched, source files are never modified, and an unreadable frame cancels the merge for that layer instead of failing the import. Off by default.

### Nested plane groups

- **Transform box on the plane after Origin to 3D Cursor:** a layer whose origin was moved off its plane (onto the camera, say) showed its Digital transform box at the origin's depth, next to the camera, instead of on the plane. It now sits on the plane, in groups, nested groups and outside them; dragging it moves the plane at its own depth. The plane outlines of the Top/Front/Side views follow it too.
- **Nested group boxes:** a group with groups inside it draws its box a little larger, so each inner box sits inside the outer one instead of on its lines.
- **Group names in the viewport:** a selected or entered group shows its name above its box, in the group's color; the GROUP badge shows the entered group's path (outer › inner) with its cube in the group's color.
- **Group color:** the group rig takes the color of the group's Layer List icon (the color picked for the group, otherwise the color its layers share). Layer Settings and the Layer Transform panel show the group's color icon instead of a white one; a click on it opens the colors.
- New nested_group_rig_regression.py (in the 7.2 feature gate).

### Extend: Edge Pixel after Crop and Crop Alpha

- **Edge Pixel now repeats the pixel at the edge of the cropped image.** After Crop or Crop Alpha the faces added by Extend sampled the crop line itself, which lies between the last pixel kept and the first one cropped away: the border came out dotted with the cropped pixels (after Crop Alpha, transparent dots), or half transparent with Linear interpolation, and the corners were nearly empty. They now sample the centre of the last pixel inside the crop, on every side and in the corners. A crop that ends inside a pixel repeats that pixel.
- Files saved with an earlier version are rebuilt when opened (only cropped layers with Extend in Edge Pixel; transforms are kept).
- New edge_pixel_crop_regression.py (in the 7.2 feature gate).

### Interface pass

- **Welcome splash with a tab for each add-on:** after an install or update a splash opens once with four tabs (Frame By Plane, Better Grease Pencil, Better Image Editor, Better Timeline), each with its version, a tagline and six features. A tab of an add-on that is not installed recommends it, with a Download button when Blender's Allow Online Access is on. It works from whichever of the four add-ons is installed and is never open twice; the Blender menu gets one entry, *Frame By Plane: Welcome*. The Frame By Plane tab has Tutorial, What's New and Report a Bug. It never opens in background runs or with factory settings. The splash code lives in `shared/splash.py`, copied into each add-on by `tools/sync_shared.py`.
- **What's New in Preferences is a native Blender dialog** with the 10.0 highlights and buttons for All Changes, Tutorial and Report a Bug. The old custom splash window, its images and the scripts that built them are gone.
- **The Frame By Plane tab in the 3D View sidebar works again:** it showed only Retouch Layers, because three panels reused the classes of the Tool tab panels. It is now on by default, and the Tool tab copy hides in the 3D View sidebar while the tab is on (Properties > Tool keeps it).
- **Camera settings live in Blender's own panels:** Aspect Ratio, Swap, the presets and Size are at the top of Output > Format, and Advanced Render is a sub-panel of Output. The separate Camera and Output panels are removed, so nothing is shown twice. Generate Camera still shows the same settings in its dialog.
- **Each layer setting is shown once in Properties:** Object Data has an **Image Plane** panel with the name, rig shape, Fit, Transform and Effects, and a button to the Material tab; color, opacity, timing and frames are only in Material > Plane Material. With the rig selected (no Material tab) the Image Plane panel shows them too.
- **Readable layer names:** the list counts only the columns that are switched on, and the default icon set is Essential. Layer Settings uses icon buttons for the color tag, Fit, Transform and Effects when the sidebar is narrow; the list header reads "Drawings" and the Grease Pencil tools are one row.
- **Preferences use Blender's collapsible sub-panels**, with less vertical spacing. Hints wrap to the panel width on Blender 5.3.
- Retouch Layers: the original drawing row reads "Original", and a still image shows its file name as the current drawing.
- Better Grease Pencil: the shape settings (Width, Height, Corners, Roundness) are a popover in the tool header named after the shape, so the header no longer runs off screen; in the sidebar they are labelled rows.
- Better Image Editor: the empty layer list says how to start, Transform Layer is in the layer menu and the Image menu, and the sidebar keeps only the Filters and Adjustments menus.

### Drawing Sequence

- **New Drawing Sequence** (Add > Frame By Plane > Drawing Sequence, and Image > New Drawing Sequence Plane in the Image Editor): a plane playing an empty, transparent image sequence to paint frame by frame. Choose the name, size (the scene resolution by default), the number of drawings and the Frame Hold; Frame By Plane writes one transparent PNG per drawing (`<name>_0001.png`...) in a new folder inside the Project Folder, or beside the saved .blend, and builds an ordinary sequence plane from it, so holds, effects, Retouch layers and Append work as on any imported sequence.
- The sequence opens in an Image Editor in Paint mode (the largest 3D Viewport is split in two when there is no Image Editor). The editor follows the plane's frame, so each stroke goes into the drawing the plane shows on that frame. With Better Image Editor enabled its shape, selection and paint tools work on each drawing too.
- Saving the .blend writes the painted drawings of these planes to their PNG files first (only the painted ones); Image > Save Sequence does it at any time.

### Older files

- **Image sequences from older files are repaired when the file opens.** Project Doctor listed "native playback metadata is stale" and "native Image/ImageUser/F-Curve contract is invalid" for every layer of a file saved by an earlier version, and nothing repaired them before a final render. Opening the file now refreshes those layers once; the frames and timing are unchanged.
- Layers that never changed **Extend Mode** keep the border they were built with (Edge Pixel in older versions) instead of switching to the new default, Repeat Flipped.
- **Project Doctor:** these errors have a **Rebuild Playback** button. The hint used to point to a "Deep Audit Repair" command that does not exist; the other issues now point to their own fix button.
- **Project Doctor: Rebuild Scene.** One button regenerates every layer in place (rig, plane mesh with Crop / Extend, materials, image playback, effects, masks, viewport controls and layer relations) to fix visual errors. Positions, keyframes, constraints and layer settings are kept and checked afterwards. A copy of the file (`<name>_before_rebuild_<date>.blend`) is saved next to it first, and Ctrl+Z undoes the whole rebuild. Custom rig shapes are left as they are.
- Blender 5.3 no longer reports "Optional Blender 5.2 capability unavailable: Geometry Nodes modifier panels": no Frame By Plane feature uses it.

### Duplicated layers and the Graph Editor

- **A duplicated plane moves on its own:** Duplicate (Layer List, Shift+D, Duplicate Group) and Split to New Layer gave the copy the original's animation (the same Action), so moving or keying one moved the other too. The copy now gets its own animation.
- **Graph Editor pin:** the copy of a pinned layer was pinned as well, sharing the original's curves: unpinning or deselecting the original left the same curves in the Graph Editor. The copy is no longer pinned.
- **Files saved with shared animation are repaired on load:** the original layer keeps its animation and pin, every copy gets its own animation and loses the inherited pin.
- New duplicate_own_animation_regression.py (in the 7.2 feature gate).

### Layers appended from another file

- **Clipping Mask follows the right camera after Append:** appending a clipped layer also appends the source file's camera (as Camera.001), and the Clipping Mask kept following that copy instead of the scene's camera, also after saving and reopening. It now follows the active camera right after Append, and files saved in that state are repaired when opened. The appended Camera.001 can be deleted.
- **The same layer appended twice gets its own ID:** the copy kept the original's internal layer ID until Project Doctor > Repair. It now gets its own ID right away (and when an older file is opened), and its plane, helpers and Grease Pencil canvases follow it. Project Doctor > Repair also moves those canvases now.
- **No false Project Doctor error:** a project that never created a layer showed "no 7.1 project contract" after receiving appended layers, and Repair did not clear it. Such a project now gets the contract; data older than 7.1 still gets the warning.
- New append_reconcile_regression.py (in the 7.2 feature gate).

### Masks

- **One Grease Pencil Mask for several layers:** Grease Pencil Mask with several layers selected makes one mask, drawn once. Every layer is masked where the strokes are in the scene, whatever the size and position of its plane: a layer that borrows the mask gets the strokes projected onto its own plane, and follows when it moves. Before, each selected layer got its own empty mask.
- **Invert is on for a new Grease Pencil Mask:** what you draw is hidden. Adding the mask again to a layer that has one no longer resets its settings.
- **Grease Pencil Mask keys in the Timeline:** with the layer selected, the keys of its Grease Pencil Mask are shown on the summary row of the Timeline and Dope Sheet (light blue). They disappeared as soon as the mask editing ended, because the mask is a separate, hidden object.
- **Imported Layer Mask lists the masks of the other layers:** "Masks in this File" shows every Grease Pencil Mask and imported mask of the scene, with how many layers use it. A click uses it on the layer, shows a preview and the mask's own settings (Edit, Opacity, Invert, Blur, Expand). A Grease Pencil Mask stays shared: editing it changes every layer that uses it.

## [10.0.0] - 2026-12-07

Frame By Plane 10 keeps the layer, plane, effect, camera and compositing tools. The tools that work in any Blender project move to three separate add-ons from this repository: **Better Timeline**, **Better Grease Pencil** and **Better Image Editor**. Enable them next to Frame By Plane once and they copy your settings.

### Better Timeline (new add-on)

- **Scrub Bar, Link Timelines and the playback buttons moved to a separate add-on, Better Timeline** (`better_timeline/` in this repository), together with **Apply Stepped** for the Graph Editor. Frame By Plane no longer registers them; a note in Preferences > Timing and Playback says where they went. With both add-ons enabled, Better Timeline copies the Scrub Bar and playback button settings once; Scrub Bar bookmarks saved in `.blend` files keep working.
- Better Timeline has its own operators (`btl.*`), shortcuts (hold `<`), preferences and Italian, Spanish, French, German, Japanese and Simplified Chinese translations, and is one ZIP for every platform.
- Undo/Redo still keeps the frame chosen with the Scrub Bar: Better Timeline now does it with its own handlers.
- Better Timeline 1.0.1: with Frame By Plane 9 enabled too, the "current frame" buttons beside Start/End came twice, and after replacing Frame By Plane 9 in the same session Start and End disappeared from the time editor headers. Better Timeline now draws on Blender's own header function, under any Frame By Plane wrapper.
- Better Timeline 1.0.2: with Link Timelines on and several time editors stacked (Timeline, Graph Editor, Sequencer), zooming one editor far in could squeeze another down to nothing: it lost its frame ruler, grid and playhead, and zooming it out or zooming the others no longer brought it back. A linked editor now keeps at least two frames in view when the leader zooms in deeper, and an editor zoomed in to nothing is widened again from the others. Dragging an editor's edge until a Timeline above it shows only its header no longer throws that Timeline's view out to billions of frames (a grey plane with no playhead that no zoom brought back): an editor showing only its header is left out of the link until it is opened again, and a view already thrown out, also one saved in a file, is reset with View All.
- Fixed in the move: the Scrub Bar **live preview** in Preferences logged an error on every redraw and did not draw the bar.
- The Live Tutorial still checks "Hold < to scrub" when Better Timeline is enabled.
- New `shared/` folder with the helpers every Better add-on carries (registration, timers, keymaps, preferences, icons, translations), copied into each add-on by `tools/sync_shared.py`; CI checks the copies and runs Better Timeline's background and Xvfb tests on Blender 5.2 and 5.3.

### Better Grease Pencil (new add-on)

- **Quick Shape, the shape tools and Shape Gizmo, Round Corners and the separate Stroke/Fill colors moved to a separate add-on, Better Grease Pencil** (`better_grease_pencil/` in this repository). Frame By Plane no longer registers them; a note in its Preferences says where they went. With both add-ons enabled, Better Grease Pencil copies the Quick Shape settings once. Shapes drawn with Frame By Plane keep their stroke data, so the Shape Gizmo still edits them.
- Better Grease Pencil also brings **Flat Strokes** (strokes drawn flat on a plane or a surface, limited to a layer, group or material) and **Clipping Masks** in the layer list, which were never released in Frame By Plane.
- Its operators are `bgp.*`; the shortcuts stay the same (`Ctrl+B` Round Corners, `Shift+X` sample a stroke color, hold the pen for Quick Shape).
- The Live Tutorial reads the Draw colors from Blender's own brush when Better Grease Pencil is not enabled.
- CI runs Better Grease Pencil's background and Xvfb tests on Blender 5.2 and 5.3.
- **Flat Strokes, simpler and closer to Grease Pencil:** the work is done by four node groups shared by every object (Flat Strokes · Prepare, Ribbon, Dots, Fill); the node group of an object only routes its strokes, one framed row of a few nodes per material, instead of hundreds of nodes. New modifier inputs: **Emission** (off: the strokes are lit by the scene like paint) and **Layer Gap** (each stroke lies a little above the previous one, so strokes and fills keep the drawing order instead of flickering, in Material and in Solid mode). Fills follow Blender 5.3 Grease Pencil: only strokes with a fill are filled, strokes of one fill make holes, and fill-only strokes draw no outline (open lines used to get black fills).
- **Flat Strokes in Cycles:** see-through strokes no longer render black where many of them overlap (dense Dots, textured brushes). Each one costs Cycles a transparent bounce, so Flat Strokes raises the scene's Transparent bounces when needed (never lowers them), and the value is in the Materials panel while Cycles is the engine. Emissive strokes no longer light the scene around them, so no glow on the backdrop.
- **Flat Strokes icon right after the tool settings:** in Draw Mode it follows Advanced, Stroke and Cursor. Before it was added after the header's spacer, at the far right edge, where the brush settings pushed it out of view, so it seemed to disappear.
- **Flat Strokes keeps track of renames:** a renamed Flat Strokes modifier is still found (turning the icon off and on no longer adds a second modifier), and renaming a Grease Pencil material renames its flat material instead of making a new one, so node edits stay. A duplicated Grease Pencil material gets its own flat material.
- **Flat Dots as opaque in Cycles as in EEVEE:** the dots of one stroke lay in one plane, and Cycles does not stack see-through faces at the same depth, so dense textured brushes (Oil and similar) rendered much more transparent than in EEVEE and Grease Pencil. The dots of a stroke now climb a tiny step each, within half a Layer Gap.
- **Flat materials can be edited:** the new Materials sub-panel of the Flat Strokes modifier lists the flat materials, and the node button opens each one in a pinned Shader Editor (they are not in the object's slots, so the editor could not show them). Edits stay: a change of the Grease Pencil material now only updates the named nodes GP Color, GP Alpha, GP Mix, GP Texture and GP Pixel Size; the tree is generated again only when a texture is added or removed or the Line/Dots/Squares mode changes.

### Better Image Editor (new add-on)

- **Better Image Editor** (`better_image_editor/` in this repository) brings to the Image Editor's Paint mode: the Tool Settings bar and toolbar shown once when an editor starts painting, an **Erase** tool right below Paint, **Randomize** in the Stroke popover, **shape tools** (Line, Arrow, Arc, Rectangle, Ellipse, Polygon, Star) and **Quick Shape**, and **pixel selection** (Box, Ellipse, Lasso) with copy, cut, paste (also from the system clipboard), duplicate, move with a gizmo and delete. These were developed for Frame By Plane and are released only here. The Erase tool needs Blender 5.3 (in 5.2 activating an eraser brush jumps back to the Paint tool); everything else works in 5.2 too.
- **Layers** for the Image Editor: a Layers tab in the sidebar (opened once when an editor starts painting) with a list in the style of Frame By Plane's layer list (drag grip, Clipping Mask icon, thumbnails, mask thumbnail, blend badge, Lock Alpha, visibility). Blend modes, opacity, layer masks, Clipping Mask and Lock Alpha; add, delete, duplicate, merge down, reorder and flatten. The editor paints the active layer or its mask and draws the whole stack while painting (merged on the GPU); the image always holds the composite of the visible layers, written when a stroke or a pixel tool ends, on Undo/Redo and before saving. Layer images are packed into the .blend.
- **Layer groups** (folders with blend mode, opacity, visibility, open/close; layers move into and out of them with the arrows or the grip) and editable **text layers** (typed right on the image, Shift+Enter for a new line; text, font, size, color, position, alignment, line spacing; Rasterize Text to paint on them) for the Image Editor. **Open Image** / **Image** add an image file or an image of the file (a texture) as a layer. Picking a select tool selects the active layer's pixels, so its transform gizmo shows at once. Undo after Flatten, Remove or Merge Down brings the layers back with their pixels. The layer row reads grip, group arrow, thumbnail, mask, Clipping Mask, name, then Lock Alpha, visibility and a Lock; the buttons beside the list are a settings menu, Add, Text, Image, Group and Delete. **Merge Group** merges a group into one layer. Filters and adjustments preview in the image while their dialog is open. The first `+` keeps the image as a locked Background with a transparent layer above it, active. Text layers cannot be painted (strokes are taken back; filters are off). While a stroke goes on, the image (materials, 3D View) and the layer thumbnail follow it.
- **Filters and Adjustments** for the Image Editor: Blur, Sharpen, Add Noise, Pixelate, Make Seamless, Brightness/Contrast, Hue/Saturation/Value, Levels, Color Curves (Blender's curve editor), Invert and Desaturate, on the active layer and inside the pixel selection; **Transform** selects a layer's pixels for the gizmo.
- Quick Shape recognition and the shape outlines now live in `shared/` and are the same code in Better Grease Pencil and Better Image Editor.
- CI runs Better Image Editor's Xvfb tests on Blender 5.2 and 5.3.

### Release

- Version 10.0.0 (major: Scrub Bar, Link Timelines, the playback buttons, Quick Shape, the shape tools, Round Corners and the Stroke/Fill colors left Frame By Plane) in the manifest, runtime contract, packaging, publishing tools, CI gate and release notes. It includes everything from 9.0.1.
- Translations: the strings of the tools that moved to the Better add-ons are removed from Frame By Plane's catalogs (they live in each add-on).

### Asset libraries for effects

- **Plane effects load from a bundled .blend:** the 108 shader and geometry effect groups now ship in `assets/effects_library`, generated from the Python builders by `tools/build_effects_library.py`. Adding an effect appends its group instead of building it; heavy effects open up to 30 times faster (Stained Glass 1.84 s to 0.06 s, Gaussian Blur 1.23 s to 0.04 s). A group is used only when its revision matches the effect; otherwise the builder makes it as before. The folder is also a Blender asset library (Frame by Plane > Plane > Effects, Masks, Deform).
- **Depth-aware compositor effects (Blender 5.3):** Depth Blur, Depth Fog, Depth Outline, Masked Blur, Masked Grade, Painterly, Posterize and Masked Pixelate, from Add Scene Effect > Frame By Plane in the Compositor tab or from the Frame By Plane menu of the node editor. Each has Factor and a Mask panel (Everywhere, Depth Range, Radial, Linear, Luminance, Invert, Show Mask). Adding one binds it to the scene and turns on the Z pass. Depth / Shape Mask and Scene Depth are also available as nodes.
- Frame By Plane's own compositor tree no longer replaces whichever Scene Effect is active in the 5.3 stack: it keeps its own entry at the top, and the effects above run after it.

### Retouch layers

- **New Retouch Layers panel**, always shown in the 3D View sidebar (Frame By Plane tab) and in the Image Editor sidebar (Image tab, in every mode; it finds the layer from the image on screen): paint corrections on an image sequence plane without touching the original files. Layers and masks are stacked top to bottom with a thumbnail of the drawing on the current frame, visibility, lock, opacity, layer masks, a mask on the original drawing and clipping masks.
- Layers live in a `+Livelli` folder inside the sequence folder, one PNG per drawing with the same name as the drawing, and `fbp_layers.json` for order and settings. A drawing held for several frames keeps its retouch on all of them. Removed layers move to `+Livelli/.cestino`.
- The plane plays `+Livelli/.composito`: one merged file per retouched drawing and a hard link to the original for the others. Layers are therefore applied before the plane effects, and effects that read the image again (blurs, glass, relief) see the retouch too.
- The layers are a UI List like the Grease Pencil layer list: thumbnail, mask thumbnail, name, then Clipping Mask (custom icons), mask, visibility and lock. The original drawing is always the bottom row and is never painted, only masked.
- In the Image Editor the original drawing never disappears: while retouching it shows the whole stack (layers below, the painted layer or mask, layers above), and a new layer shows as transparent over the original, at the same size. An Image Editor showing a plane keeps showing it when the plane switches between original and merged frames, and follows the plane's timing (holds, order, loops).
- **Retouch** enters Texture Paint on the plane with a live preview; the painted layer or mask is saved when the drawing changes and when retouching ends.
- Folders starting with `+` are skipped by imports, like `_` and `.`.

### Plane groups in the Layer List

- **Right-click on a Layer List row works again:** the Frame By Plane entries (Rename, Select, Move, Duplicate, Delete...) were added to a menu Blender 5 no longer has, so the right-click menu showed only Blender's own two entries.
- **Select a group from the Layer List:** a click on a group's name selects the group as a click in the viewport does: its controller when it has one (so G, R, S and I move the whole group, and Layer Settings shows Group Opacity, Ungroup and Duplicate), otherwise all its layers. The group's Select box shows the selection at once; it used to stay off until the pointer moved, and a click on it then deselected the group.
- **Color a group:** a click on the group's color icon in the Layer List, or Color in its right-click menu, colors the group's row and its rig. The layers keep their own color.
- **Duplicate Group** in the right-click menu, in the Layer Options menu with a group row active, and next to Ungroup in Layer Settings: copies the group with its layers, inner groups and controller next to the original, and selects the copy.
- **Group rig after Origin to 3D Cursor:** the group's rig stays on its planes. It moved to the depth of the 3D cursor (where the layer origins went), and Add Group Controller put the controller on the cursor instead of in the middle of the planes.

### Masks

- **Grease Pencil masks rebuild faster:** large Fill shapes are filled row by row instead of testing every edge against every pixel (a 2000-point fill at 1024 px: about 0.7 s to 0.02 s), and single-point strokes (dots) are drawn only around each dot (300 dots: about 0.7 s to 0.03 s). The resulting mask is identical, pixel for pixel.
- **Dense Grease Pencil lines rasterize several times faster:** points closer than a fifth of a mask pixel to the line through their neighbours (in position and in radius) are skipped while computing the mask. The strokes themselves are not changed, and the mask does not visibly change (a test of 12,000 points: 0.15 s to 0.04 s, no pixel changed with hard edges).
- **Mask Stack:** switching a mask between Add, Subtract and Intersect now edits its one node instead of rebuilding every mask of the layer (about 0.1 s to under 1 ms). Difference still rebuilds.
- Choosing the operation a mask already uses in the Mask Stack no longer reports a change or adds an Undo step.
- **Grease Pencil mask Threshold** (not shown in the panel yet) now moves the soft edge smoothly: below 0.5 the edge grows, above 0.5 it is trimmed. It used to jump from no change at 0.5 to a strong trim at 0.49, and its tooltip belonged to another option.

### Shape Masks (Square, Circle, Triangle)

- **Rotation knob:** a round knob on a short stem above the mask turns it around the centre of its bounds, like the layer transform box. Ctrl turns in 15 degree steps, Esc or right click puts it back, and each turn is one Undo step. A mask that follows a Null turns on the spot.
- **Fixed a crash** on Ctrl+Z while editing the mask shape in Edit Mode. Each edit used to make a new mask image and swap it into the material, and the next Ctrl+Z made Blender 5.3 crash. While the shape is in Edit Mode the image is now rewritten in place, and after Undo or Redo it is redrawn whenever it no longer matches the cage.

### Undo (Ctrl+Z)

- **Pen:** each new line is one Undo step. The first Ctrl+Z after a new line used to only take away the brush's style and show the line in Blender's default style.
- **Ctrl+G / Ctrl+Shift+G** on layers are an Undo step again. They recorded none, so the next Ctrl+Z also undid the edit made before them and Redo could not group again.
- **Tab** on a layer enters Edit Mode as an Undo step, as Blender's Tab. Ctrl+Z in Edit Mode used to jump past the start of Edit Mode and undo the edit made before Tab.
- **Plane groups:** Undo or Redo after leaving a group no longer fades the planes outside it again (an Undo step saved while inside the group kept the fade).
- Selecting with **Select All Layers**, a **Project Doctor** problem or a **Performance** row, **Show Layer Effects** and **Choose Images** in the setup list are Undo steps, as selections in Blender.
- New interactive regression test with real mouse and keyboard input for the Pen, shape tools and Shape Gizmo, Quick Shape, plane groups, Tab, the layer transform box and the layer operators (Undo and Redo).

### Plane effects fixes

- **Seed works again** in Felt Fuzz, Fiber Tufts, Paper Shards, Broken Glass, Knit & Crochet and Text Matrix, and **Stepped** in Wind. The Animate section of their modifier had an input with the same name, so the effect's own one stopped receiving the value. The Animate inputs are now called **Animate Seed** and **Animate Stepped**.
- Removing an image effect also removes the setting readers it added to the layer material, instead of leaving unlinked nodes behind after each add and remove.
- **Emission** no longer rebuilds the layer material when the layer already emits, and a real switch keeps the material name instead of adding ".001" every time.
- The effect inputs in the Modifiers panel follow settings that only live on the layer (Pixelate grid size, the Animate section) right away.
- **Gaussian, Directional and Depth Blur stay clean at large radii.** Their samples lie on a spiral (a row for Directional Blur) that turns at every pixel, so a wide blur no longer shows ghost copies, stripes or rings of the image; render samples smooth the remaining fine grain. Lower **Samples** now thin the blur instead of shrinking it, and Depth Blur reads 16 samples instead of 9. Saved files switch to the new blurs when opened.
- **Frame Stack works in Blender builds without OpenImageIO**: drawings are then read through Blender's own image loader, a few per viewport update.

### Session fixes (file load, re-enable, update)

- **Re-enabling or updating Frame By Plane in the same session works again.** Blender 5.3 replaces the Python class behind `CompositorNodeCustomGroup` whenever one of its subclasses is registered or unregistered, so the custom compositor nodes failed with "expected CompositorNodeCustomGroup subclass" and the add-on came back half registered (no menus, no handlers). Registration now points each class at Blender's current base first.
- **Disabling Frame By Plane outside a window** (from a script or a timer) no longer crashes Blender: the generation overlay cleared the status bar text even when nothing was showing, and Blender 5.3 crashes in `status_text_set` without a window.
- **Frame Stack follows its Modifiers panel inputs after opening a file**: its depsgraph handler was not persistent, so the first file load dropped it until the add-on was re-enabled.
- Better Grease Pencil: the **Quick Shape** toggle is the first item of the Draw mode Tool Header, so it no longer falls off the right end of a narrow Viewport.
- Better Grease Pencil: the Clipping Mask layer handler replaces a stale generation left by an interrupted reload instead of running twice.
- Better Image Editor: a new or opened file starts with **no pixel selection**. The selection is keyed by image name and size, so an "Untitled" image of the same size in the next file showed, and cut, the previous file's selection. The clipboard is kept.

## [9.0.1] - Unreleased

### Release

- Version 9.0.1 in the manifest, runtime contract, packaging, publishing tools, CI gate and release notes. It includes everything from 9.0.0.

### Grease Pencil Shape Gizmo, reworked

- A margin between the box and the strokes. The **X** in the middle is the pivot: drag it; it snaps to the center, corners and sides with guides (Ctrl: free). The **circle above** the box turns the box and the selection, the **triangle below** turns only the box. **Ctrl on a side** slants the selection, **Ctrl on a corner** gives it perspective. Alt and Ctrl work when held before the click (own gizmo keymap).
- Blender's G, R and S are followed: the box moves with the strokes, and a shape moved, turned or scaled evenly keeps its settings and handles, without flicker while it moves.
- **Shape handles:** a dot inside the first corner sets the roundness (in toward the center rounds more); an arc along the outline at the first corner clockwise from the top sets the sides or star points (counter-clockwise adds, clockwise removes); a mark inside the star's first valley sets its inner radius; a dot in the middle of an arc, line or arrow bends it. The marks follow the corner's rounding and size, with a margin from the line. Lines, arrows and arcs have no box and no pivot: their end squares move them.
- The handles also show right after a shape is drawn with a shape tool; what they change becomes the tool's setting.
- **Location, Rotation and Scale** fields in the Select tool header while a shape is selected, after the **Shape Gizmo** toggle and **Reset Gizmo**; they start from zero for each selection. **Advanced > Select Last Shape** (on by default) selects the shape just drawn when you switch to a Select tool. **X** or **Delete** with a Select tool deletes the selection.
- The gizmo no longer shows a dot on the first point, and Draw mode shows no points or handles of the selection. Large selections are read about ten times faster.

### Grease Pencil shape tools

- **Corners round all the way:** at full roundness a square or regular polygon becomes a circle (Round or Squircle) and a rectangle a pill; on open polylines a corner may reach the line's end and two corners stop where they touch. The same in the Tool Header, the Adjust Last Operation panels and Ctrl+B in Edit Mode.
- **Tool Header** like the Draw tool's: Size and Strength apart with their labels, **Stroke / Fill / Both**, and the **Advanced**, **Stroke** and **Cursor** popovers. The Quick Shape toggle moved next to Draw on Back.
- **Arrow head** of fixed length (Head is now a distance), following a bent shaft. **Bend** for lines and arrows (Tool Header and gizmo).
- **Pen** tool (its own toolbar group): Blender's Pen in Draw mode, with the brush's material, size, strength, color and Stroke Mode; the line's first and last points show with their handles; Enter or Esc ends the line.
- Changing a setting of the last shape drawn keeps it where it was moved, turned or scaled since.

## [9.0.0] - Unreleased

### Release

- Version 9.0.0 (was prepared as 8.6.0) in the manifest, runtime contract, packaging, publishing tools, CI gate and release notes. The splash artwork is not updated yet and still shows the 8.x artwork.

### Blender 5.3 compatibility

- **Compositor Effects stack.** Blender 5.3 moves the scene compositor into a stack of Compositor Effects and deprecates the old single node group of the scene. Compositor Layers now read and write the node group of the active effect, so Blender 5.3 no longer prints deprecation warnings for it, and Blender 5.2 keeps the old path.
- **Project Doctor checks the compositor again.** The check for Frame By Plane compositor group nodes that lost their node group read a scene property that Blender 5.0 removed, so it never ran. It now looks at the compositor in use.
- Materials and Projector lights no longer set the deprecated `use_nodes` flag when they already have nodes (always the case since Blender 5.0).
- Interface texts say "9 LTS" instead of "8 LTS".

### Link Timelines

- **Every timeline lines up, frame by frame.** A link button at the right of the header of every Timeline, Dope Sheet, Graph Editor, NLA and Sequencer, on by default. The editor you scroll, zoom or resize leads and the others follow with the same zoom and each frame at the same horizontal position on the screen, so the playhead and the Start/End frames sit on one vertical line across all of them. Unlike Blender's Sync Visible Range they stay aligned when one editor has a wider channel list or an open sidebar: opening the N panel moves nothing, resizing the channel list moves the others with it. Editors side by side or in another window get the same visible range. While the link is on, Sync Visible Range is switched off on those editors so the two do not fight. When the Sequencer shows another scene and the scene of the Timeline is used there as a scene clip, the Timeline (and Dope Sheet, Graph, NLA) lines up under that clip, follows it when the clip is moved and picks the active clip when there are several; Scene Time sync is turned on so the playheads follow each other.
- **The Sequencer keeps its channel height.** Moving or zooming a linked timeline no longer zooms the Sequencer out vertically until its channels are tiny: only the horizontal view of the other editors is changed.
- **Both ways, everywhere.** A scene clip is as long as its scene's Start..End: changing Start or End in the Timeline trims or extends the clip, every frame staying in place, and trimming the clip in the Sequencer sets the scene's Start and End (scenes cut into several clips, reversed, strobed or retimed clips are left alone). The Timeline and Sequencer playheads stay on the same frame whichever one is scrubbed or played, with or without sidebars and channel lists open.
- **No more lag.** The other timelines move as soon as the one you scroll or zoom is redrawn, instead of on a 30 times per second check run through the add-on scheduler, so they no longer trail behind it. The periodic check stays, slower, only for window resizes and file loads.

### Choose the playback buttons

- **Show Buttons** at the bottom of the Playback Options popover (the small arrow beside the transport buttons in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer; Time Jump on Blender 5.2) switches each group of transport buttons on or off: **Jump to Endpoint**, **Jump to Keyframe**, **Jump by Delta** and **Play Reverse**, lined up under Wrap Timeline Navigation. **Jump to Endpoint** is on by default; Jump to Keyframe and Jump by Delta are hidden by default. The choice is an add-on preference and holds in every file. Blender's own header drawing is kept: only the switched-off buttons are skipped.
- **Pick the current frame for In and Out.** A paste button (the Paste icon) before **Start** and before **End** in the same headers sets the In or the Out to the current frame (the preview range when it is on). An Out before the In moves the In too, so the range stays valid.
- The layer's **Start Frame** button (Animation box and the Sequence Timing dialog) uses the same Paste icon, placed before the value.

### Sidebar without planes

- **No plane, no plane settings.** While the scene has no Frame By Plane plane, the **Layer Settings** panel is hidden in the Tool tab and in the Frame By Plane tab, and the **Layers** panel shows only the creation controls (no empty plane list, no Sets & Snapshots). Everything else stays where it is. A selected Grease Pencil canvas still shows its settings. The panels come back as soon as the first plane is created.

### New effect: RGB Pixels

- **RGB Pixels** (Add Effect > Digital) turns a layer into a pixel-art RGB mosaic: the image is sampled once per cell and each cell is shown through red, green and blue sub-pixel stripes, like a close-up of a CRT or LED screen. It follows the classic shader recipe (source x CRT pixel, channels multiplied R x R, G x G, B x B, then an Emission-style boost) with a procedural CRT pixel, so no extra texture is needed.
- Settings: **Cell Scale** (pixels across the plane), **Strength** (brightness boost, 2 by default like the recipe's Emission Strength), **RGB Mask** (0 gives plain square pixels), **Stripe Width**, **Row Gap** and **Softness**. Presets: Big Pixels, CRT Close-up, LED Wall, Pixel Art.

### New effect: Stained Glass

- **Stained Glass** (Add Effect > Pixel & Print) turns a layer into a church window that follows the shapes of the image, built only from shader nodes. The image is reduced to a few tones (**Color Levels**), every area of the same tone becomes one piece of glass of a single colour, and black lead is drawn on the borders between colours.
- **Lead**: **Lead Width** sets its thickness, up to exaggerated cartoon-like leading; **Line Wobble**, **Wobble Scale** and **Width Variation** make the stroke look hand-drawn; rounded highlight (**Lead Shine**) and an optional lead border around the window.
- **Islands**: **Split Pieces** cuts the pieces into smaller irregular islands joined by thinner lead (**Pieces Across**, **Split Lead Width**, **Irregularity**, **Turbulence**).
- **Glass**: richer colours (**Color Richness**) or the nearest of six editable traditional glass colours (**Palette Mix**); cloudy thickness, drawn streaks, air bubbles, scratches, per-piece variation, darker glass next to the lead, optional refracted view of the picture, and a backlight with **Light Strength**, **Light Center** and **Light Falloff**.
- Presets: Cathedral, Bold Lead, Tiffany, Clean Glass. Debug views: Glass Pieces and Lead Mask. The lead is found by reading the image at 25 points per pixel, so the effect is marked as heavy.

### Masks in Solid view

- **Masked layers now look masked in Solid view.** Solid shading never runs the plane material, so a masked layer used to show its whole rectangle there. A masked plane now gets a small viewport-only **Solid View Masks** modifier at the end of its stack that removes the parts of the plane the mask stack hides. It works in every Solid colour mode (Texture, Material, Object...), and in Material Preview it only removes pixels that were already fully transparent.
- The cut reads the mask stack from the material itself, with the same helper objects, images and bounds: **Square, Circle and Triangle Mask**, **Grease Pencil Mask** slots and **Imported Layer Mask**, with **Invert**, **Factor** and the **Add / Subtract / Intersect / Difference** operations. Masks it cannot read (procedural, Color Key, Luma/Alpha Matte...) cut nothing, so the cut never hides a visible pixel. Feather stays soft in the material; in Solid the edge sits on the outer border of the mask.
- The edge is smooth, not a staircase: the plane is split into a grid and the vertices next to the edge are moved onto it, with their UVs, so the drawing does not slide. Moving or scaling a mask updates live with no Python; a Feather or shape edit only rewrites node values. Renders never use the modifier. Frame Stack layers keep the whole plane.

### Large preview on list rows

- **Hover a row, see the image.** Resting the mouse on a row of the Layer List, the Frames list or the Multiplane Setup list now shows a larger thumbnail (256 px by default) beside the sidebar, with the row name and frame number. In Properties > Tool it opens in the editor next to the Properties panel (usually the 3D View), against the shared border. It stays clear of Blender's own tooltip and closes as soon as the mouse moves or any key or button is pressed. Size or Off in **Preferences > Interface Behavior > Row Hover Preview**.
- **Tooltip with name and frame.** The row tooltip now shows the row name and its position, for example "Frame 2 of 6 · Scene frames 3-4" on a frame, or the frame shown at the current scene frame on a layer, instead of only "Click to select. Double-click to rename.".

### Plane groups: controller, group opacity, Ungroup

- **Group controller.** Layer List side bar (collection row) or the sidebar's group box > **Add Group Controller** adds an Empty named "<group> Controller" that parents the group's layers while keeping them in place. Move, rotate, scale and key the controller to animate the whole group. Clicking a plane of the group selects the controller, so G/R/S and I act on the group. **Remove Group Controller** gives each layer back its world position.
- **Group Opacity.** The controller has a keyable **Group Opacity** that multiplies the Opacity of every layer of the group, in Material Preview, Rendered and Solid shading, with no handler during playback.
- **Solo** on a selected controller or a whole selected group solos the group's layers.
- **Ungroup** (Ctrl+Shift+G or the button in the group box) dissolves a selected group: its layers and nested groups move to the parent collection and the empty collection is removed.

### Grease Pencil Shape Tools

- **New tools in the Draw mode toolbar**, with their own icons, in three groups after Blender's primitives: **Line, Arc, Arrow**; **Rectangle, Ellipse, Polygon, Star**; **Polyline, Smooth Line**.
- **Drag to draw** with the active brush (its material, stroke and fill colors, size and strength). While drawing, the **mouse wheel** sets the sides, points or star points, **Shift** moves precisely, **Ctrl** snaps angles and makes squares and circles, and **Alt** draws from the center (it flips the arc). **Polyline**: click each point, double-click or Enter to finish, Backspace removes the last point, clicking the first point closes it. **Smooth Line**: draw freely; it becomes a smooth Bézier curve with few points.
- **Tool Header:** brush, Material and Stroke/Fill colors, Size and Strength, then the shape's own settings: **X and Y** (or Length), **Sides**, star **Points** and **Inner Radius**, ellipse and arc **Points**, arc **Angle**, arrow **Head**, Smooth Line **Smoothness**, and for rectangles, polygons, stars and polylines the **Corner Type** (Squircle or Round), **Roundness** and corner **Points**. Changing them also changes the shape just drawn. A click without dragging draws a shape of the X and Y size.
- Shapes are drawn on the plane set by Stroke Placement (Origin or 3D Cursor) and the Drawing Plane, as on the current keyframe (a new one with Auto Keying), and respect Draw on Back. Each shape keeps its kind, frame and settings on its strokes, for the shape gizmo.

### Grease Pencil Shape Gizmo (Blender 5.3)

- **A box around the selected strokes** in Draw mode with the Select tools (Tweak, Box, Lasso, Circle). The **gizmo button** at the end of the Select tool's header shows or hides it.
- **Corner squares** scale (Shift keeps proportions, Alt scales from the pivot), **side bars** scale on one axis, the **triangle under the box** rotates around the pivot (Ctrl: 15° steps, Shift: 1° steps). The **cross** in the middle is the pivot: drag it, or the box outline, to move the strokes; Ctrl+drag moves only the pivot. The **white dot** marks the first point. Right-click or Esc cancels, Ctrl+Z undoes.
- **Shapes from the shape tools** get a box in their own frame (it turns with them) and are rebuilt from their settings, so a scaled rectangle stays a rectangle with the same corners. Their own handles: the **square above the box** sets the sides of a polygon or the points of a star (drag up or down), the **chevron** the star's inner radius, the **arc mark** on a corner the roundness, the **dot on top of an arc** its curvature (past the chord it flips), the **squares at the ends** of lines, arrows and arcs move each end (Ctrl snaps the angle).
- A **single Bézier stroke** (like a Smooth Line) shows its points and handles: drag a point to move it with its handles, drag a handle to change the curve (aligned handles stay aligned, Shift breaks them).
- A shape whose points were edited by hand, a polyline and a group of several strokes are moved, scaled and rotated as points. Moving, rotating and uniformly scaling a group keeps its shapes editable from their settings.

### Grease Pencil Round Corners

- **Ctrl+B in Grease Pencil Edit Mode** rounds the selected points of the strokes, like Bevel for mesh vertices (also in the Point menu and the right-click menu as **Round Corners**). Move the mouse away from the selection to round more, **Shift** for precision, the **mouse wheel** for the points of a Round corner, **C** to switch between Squircle and Round; click or Enter to confirm, right-click or Esc to cancel.
- The **Round Corners** panel (Adjust Last Operation) changes **Corner Type** (Squircle or Round), **Width** and **Corner Points** afterwards; Round with 0 points cuts the corner straight, like a bevel. The corners are the same as the Quick Shape corners.
- The new points get radius, opacity, colors and every other point attribute interpolated from the stroke and stay selected. Bézier strokes keep their curves: their segments are split exactly where each corner starts. A corner never goes past the next point (half the side when that point is rounded too), and the ends of open strokes are not rounded.

### Grease Pencil Quick Shape

- **Clean shapes by resting the pen.** With the Grease Pencil **Draw** brush, draw a line, an arc, an ellipse or a rectangle and keep the pen (or mouse) still at its end for a moment, with the button still pressed: the stroke turns into a clean shape. Until you release, the shape follows the cursor, turning and scaling around the point where the stroke started.
- **Only the shape's own points.** On release the stroke keeps just the points of the shape: a **line has 2 points** (start and end), a **rectangle 4** (Poly), an **ellipse 24 points** (Poly), an **arc 3 Bézier points**, with the same brush, material, colors and thickness.
- **Starts where you started.** Every shape's first point is exactly the point where the stroke began, and that point is also the pivot the shape turns and scales around: lines, arcs (also of an ellipse), polylines and ellipses begin there; rectangles and polygons begin on their corner there (when the stroke started in the middle of a side, that side passes through it). Shapes go in the direction you drew. Ellipses are fitted to the whole stroke and rectangle sides follow where most of the stroke is, so overshoots where the stroke closes do not enlarge the shape.
- **Arc ends without handles.** The first and last points of an arc have no handles; the handles of the inner points are sized so the curve still follows the arc. Every arc has 3 points, however wide; the mouse wheel adds more.
- **Line or arc.** Arcs are recognized in any direction, also drawn right to left. Slightly bowed hand-drawn lines stay lines; an arc comes first only when the stroke clearly bulges. When a stroke could be more than one shape (line or arc, ellipse or rectangle, arc or polyline), the most likely shape is used and the **Quick Shape** panel shows **Shape** buttons to switch to the others.
- **Elliptical arcs.** Arcs a circle cannot follow, such as deep U shapes or flattened curves, become arcs of an ellipse. **Ctrl** turns them into the circular arc through the same start, middle and end.
- **Polylines and polygons.** Only clear ones: a zig-zag with straight segments becomes straight segments with a point only at each change of direction, with sharp corners where the drawn segments meet; closed strokes with straight sides (a triangle, for example) become polygons. The mouse wheel adds points on each segment. Wavy or unclear strokes stay free hand.
- **Mouse wheel** while the shape follows the cursor: more or fewer points (a point per side for rectangles). The count is shown in the header, and Poly shapes (circles, rectangles, lines) show their corners in the preview.
- **Adjust Last Operation:** the **Quick Shape** panel at the bottom of the viewport changes the **Points** and the **Curve Type** (Poly, Bézier, Catmull Rom, NURBS) after release.
- **Corner Type** for rectangles, polygons and polylines, in the same panel: **Squircle** (default, smooth corners that ease into the sides) or **Round** (circular), with a **Rounding** slider (0 keeps sharp corners, 1 reaches half of the shorter side). Round also has **Corner Points**: with 0 the corner is cut with a straight line, like a bevel.
- **Ctrl+Z** after a Quick Shape gives back the stroke as you drew it; a second Ctrl+Z removes it, as with any stroke.
- **Precision key** slows the shape down (a quarter of the cursor movement by default). It is **Shift** by default, which also shows Blender's red stabilizer string; **Alt** can be chosen in the preferences to move precisely without that string. **Ctrl** snaps lines and arcs to 15° steps by default (5°, 15°, 22.5°, 45°; all include horizontal, vertical and 45°) and turns ellipses into circles and rectangles into squares with a snapped rotation.
- **Shift+click strokes** (with the stroke stabilizer) get Quick Shape too. The stroke is started by Blender's own shortcut with the real pen input, so its first point keeps the pen pressure (it no longer starts thin).
- **Automerge** works with Quick Shape: a stroke drawn from the end of a shape is joined to it as usual, along the drawn path also for Bézier arcs (Blender left the new points with handles at the origin, so the stroke shot back to it). A shape drawn from the end of another stroke is joined to it once it has become the shape, and the joined stroke takes the curve type of that latest shape: a Bézier arc followed by a Poly line becomes all Poly (the arc keeps its curve with extra points), a Poly line followed by a Bézier arc all Bézier.
- Quick Shape can start only in the **first 10 seconds** of a stroke; after that the stroke stays free hand however long the pen rests. Scribbles, hooks and back-and-forth strokes are never converted.
- **Header button:** in Grease Pencil Draw mode a shapes button at the right of the 3D Viewport header turns Quick Shape on and off.
- Preferences > Workflow > Grease Pencil 5.2: **Quick Shape** switch, **Hold** time (0.4 s by default), precision key and amount, **Ctrl** snap angle. Ctrl+click (erase) keeps its native behavior.

### Grease Pencil Draw and Edit Mode on Blender 5.3

- **Close Gap removed, native Cyclic on 5.3.** The Close Gap buttons in the Tool Header and Tool panel, the Close Selected Gaps toggle and the G shortcut in Draw Mode are gone on every Blender version, and new strokes keep the closure Blender gives them. On Blender 5.3 the brush's own **Cyclic** option, shown right after Stroke / Fill / Both, closes new strokes; the Tool panel shows it too.
- **Edit Mode header tools.** After the Stroke / Fill colors: **Stroke**, **Fill** and **Both** (set the type of the selected strokes, no more right click > Set Stroke Type), the native **Cyclic** icon (closes the selected strokes; lit when all of them are closed, a click then opens them) and **Arrange** with four stack-of-strokes icons: Bring to Front (large arrow on the left), Bring Forward and Send Backward (arrow from the middle stroke), Send to Back (large arrow on the right). All of them run Blender's own operators, so Undo works as in the native menus.
- **Mixed colors in Edit Mode.** The color strip is mirrored around the swap button: `[Stroke colors] [Stroke icon ▾ +N] ⇄ [Fill icon ▾ +N] [Fill colors]`. Each side shows up to 6 colors; its icon opens the full list and shows how many more there are. The icons sit right against the swap button; Draw and Vertex Paint keep the plain color pair. Colors are listed from the most used, and near-identical colors (less than about 5 of 255 levels apart) share one swatch, so a slightly uneven stroke no longer fills the header; editing that swatch recolors the whole group. The list button reads "N Colors".
- **Assign material in Edit Mode.** Next to the material selector, the material icon opens Blender's Assign Material menu for the selected strokes. (Brushes have no Edit Mode equivalent: strokes do not remember the brush that drew them.)

### Fixes

- **Ctrl+Z after the first Grease Pencil Mask stroke clears the mask again.** Undo brought back the empty drawing but the mask image could keep showing the undone stroke, because Undo does not restore the pixels of generated images and the add-on recycles its mask buffers: when the stroke had been drawn into the image of the undo step, the mask looked frozen. After Undo and Redo the mask is now always drawn again from the restored strokes. The Solid view cut is checked again after Undo too.
- **Modifiers panel no longer flickers in Solid view.** With a masked layer in Solid view, the **Solid View Masks** cut and the effect rows both moved themselves to the end of the modifier stack, so the two kept swapping places and the Modifiers panel jumped continuously in Object Mode. The effect rows now go before the cut, which stays last.
- **Ctrl+Z in Draw Mode no longer changes the Stroke / Fill colors.** A color picked in a panel (Tool settings, the Frame By Plane sidebar or Blender's own brush color) and then a stroke: Ctrl+Z removed the stroke and also brought back the previous color, because a Draw stroke's undo step restores the snapshot taken before the color change. In Draw and Vertex Paint the pair is now a tool setting like Blender's brush colors: Undo and Redo change strokes, never the chosen colors (X no longer adds an undo step of its own either). Edit Mode recolors stay undoable, and their undo step is now also saved when it is committed from a timer (it could be dropped there).
- **Stroke / Fill colors with Unified Color.** With a brush's **Unified Color** on (the Blender 5.3 Vertex Paint brush has it on by default), Blender paints with the paint mode's shared colors, but Frame By Plane wrote its Stroke / Fill pair into the brush's own colors. The header showed one pair while new strokes got another (often black), and X did not swap the Stroke / Fill swatches. The pair now goes to the colors Blender actually paints with, in Draw and Vertex Paint.
- **Keyed Opacity plays back on image layers.** Opacity keys on a layer without a colour plane changed the slider but not the image during playback or render. The layer's Opacity node and viewport colour are now driven by the rig, like colour planes.
- **Shape masks (Square, Circle, Triangle) behave like a rig again.** Dragging a corner or side dot resizes the mask instead of starting a box select; dragging inside the mask moves it; selecting everything and pressing G moves layer and mask together without breaking the shape. Adding a mask keeps the layer active, so the Properties editor stays on its Modifiers.
- **Masks added from the Z pie or the Frame By Plane menus get their modifier row**, so removing that row with X also removes the mask and its helper (before, the helper stayed in the scene).
- **Lattice handles look and size like the other rigs.** Grid points, corners and Puppet Pins (Ctrl+T) are drawn by the handle overlay as filled dots with a dark rim, the same as the plane and mask rigs: they keep the same size on screen at any zoom (Handle Size still scales them), light up under the cursor and take the theme accent when selected. They can be clicked and dragged in every view, not only Top and Side. A pin's area keeps its size in the scene.
- **Grease Pencil Mask** is in Add Modifier > Mask > Layers & Mattes, next to Clipping Mask. Leaving Draw Mode from Blender's mode menu or Ctrl+Tab now finishes the edit like **Done**: the layer becomes active again and the strokes hide, so the masked result is visible. Its modifier row is named "GP Mask" and no longer shows a second Invert box (inverted with respect to the panel's) or an empty Path field.
- **Shape mask dots keep one size on screen.** Zoomed in, the side and corner dots of Square, Circle and Triangle masks showed as big grey discs drawn at their size in the scene; only the fixed-size overlay dots show now, like the Crop rig.
- **Grease Pencil Mask works like a mask.** It used to draw with Blender's default Line strokes and hide only the thin line drawn, so a mask looked like a dark line on the layer. Mask editing now draws Fill + Line (a closed shape covers its whole inside; the brush gets its own stroke type back when you finish) and the drawn area is the part of the layer that stays visible, like Square, Circle and Triangle masks. Invert hides it instead. Masks made with earlier versions keep their look.
- **Grease Pencil Mask panel:** **Edit Grease Pencil Mask** / **Done** sits on top of the panel instead of inside the closed Grease Pencil Settings. Editing a mask whose helper collection or canvas was hidden from the viewport reveals them first, and if Blender still refuses Draw Mode a warning says so instead of nothing happening.
- **Mask visuals.** The Circle and Triangle outline is drawn as one clean line (the black wire of the helper showed through), the feather line is dashed only when there is feather, the node-group picker is hidden on effect rows, and hints repeated in every mask panel are gone.
- **Deleted planes no longer stay in the Layer List.** Planes pasted, appended or deleted outside Frame By Plane are picked up on the next redraw, and the delete button on a row whose plane no longer exists removes the row.
- **Set Layer Origin moves the plane origin on older layers too.** On a plane with a parent inverse or its own offset and scale (layers made by older builds), the plane origin stayed where it was, with Blender's dashed parent line to the layer origin. It now comes onto the layer origin, and the drawing does not move.
- **The transform box reads on light colours.** Its white lines get a dark halo, as its dots already had, so the box stays visible on a light sky or paper as well as on dark drawings.
- **Plane labels never overlap.** With many planes side by side in Top or Front view, the name labels could still overlap. Labels in a row are now spread as one block around their planes.

### Performance and diagnostics

- **Faster viewport overlays.** Plane outlines and labels are cached until the scene, the frame or the view changes: with 100 planes in Top view the overlay costs about 28 ms per redraw instead of 130 ms, and hovering costs a fraction of a millisecond.
- **Faster with many layers (profiled in Blender 5.3 with 100 layers).**
  - After several imports in a row the view is framed once, with every new layer. Each import used to queue its own framing pass that reselected the whole scene: after 100 imports Blender stayed busy for about a minute (4.5 s of Python); now 0.2 s.
  - Playback costs about 7.6 ms of Python per frame instead of 13.8 ms, scrubbing 24 ms instead of 33 ms, moving a layer 15 ms per update instead of 18 ms. The Layer List no longer asks Blender for every collection of every layer (`users_collection` walks the whole file), reads each group's members once per refresh, writes group rows only when a value changes, and checks the tree every 3 s instead of every 0.75 s while playing.
  - Alpha Outline boxes are cached per layer and per drawing, least recently drawn first out. The old cache was emptied at 64 entries, so in bigger projects every click rebuilt the outline (20-30 ms), and scrubbing an Alpha Follow layer rebuilt it on every frame even when going back over the same frames. Building a new outline (first click on a layer, or a frame not drawn yet) also takes about 15 ms instead of 25 ms: the contour tracer finds and links the edges with NumPy, with the same result point for point.
  - Blender starts faster: loading the add-on takes about 150 ms instead of 280 ms. NumPy is loaded the first time an outline or gesture selection needs it (each NumPy name is looked up once, not on every use), and the effect settings sections are computed with their keys split once.
  - Very large projects scale better: Blender looks up objects and collections by name one at a time, so the Layer List's tree and group rows did work that grew with layers × objects. Each pass now builds its name tables once; with 300 layers a sidebar redraw costs about 18 ms of Python instead of 22 ms and scrubbing about 30 ms per frame instead of 35 ms.
  - Importing a 600-frame sequence takes about 380 ms instead of 850 ms: file names are checked without building path objects for every frame, and the frame-offset curve resolves its timing table once.
- **Image effects cost less (30 layers, 60 effects).** During playback, blur and edge effects no longer re-read and hash their layer's whole timing curve on every frame; a full check still runs every 2 s, and any new timing curve is picked up on the next frame. Python per played frame goes from 18.2 to 14.9 ms. Adding an image effect to a sequence no longer writes each sample's frame offset twice (each write re-tags the node tree): adding 60 effects takes 2.3 s instead of 3.1 s.
- **Errors are no longer silent.** An error in a viewport overlay, gizmo or frame handler is logged once with its traceback and listed in **Project Doctor > Runtime messages (this session)** and in the diagnostic report, instead of being swallowed.

### Development

- New regression tests: 100-plane overlay performance, group controller, rig box from source, runtime performance (layer list, name index, alpha cache, contour tracer, framing, long import, lazy NumPy); Unified Color in Draw and Vertex Paint, Blender 5.3 Edit Mode header tools, masks in Solid view, group rig options, Link Timelines (windowed, outside the gate); the 9.0 feature gate runs 30 scripts.
- CI has a **Blender 5.4 canary** job that runs the background suite and the feature gate on the latest 5.4 daily build without blocking the release.
- The effect shader routing code moved out of `geometry_nodes.py` into `effect_shader_routing.py` (first round of splitting the largest files); names are re-exported, so nothing else changes.

### Group rig and editing inside a group

- **Group rig.** A group you create (Ctrl+G or Move Selected to Collection in the Layer List) draws a **box rig**: the outline of its nearest plane, the outline of its farthest plane and four lines joining their corners. Planes in between add nothing, so the box shows where the group starts and ends in depth whatever the size of each plane. The box uses the group's colour; it is thicker when the whole group is selected. Collections generated by an import never get a box. The cube button in the Layer List side bar (shown when a collection row is active) turns the group rig on or off, for example on groups made with an earlier version.
- **Click selects the group, double click enters it.** A click on a plane of a group (its image, its rig wire or the box) selects the whole group; Shift+click toggles it. Selected as a whole, the group shows its box instead of one transform box per plane. A double click enters the group and selects the plane under the cursor: inside, a click selects single planes and a nested group opens one level at a time. Planes outside the entered group are shown at **10% of their opacity**, as in Grease Pencil Edit Mode, so the group stands out in Material Preview and in Solid shading. A **GROUP** badge, styled like the Solo badge (and placed under it when Solo is on), shows that you are inside a group. **Esc** goes up one level, a double click on empty space or a click on a plane outside the group leaves it.
- **Opacity in Solid shading.** With Solid > Material colour every image plane is one flat colour, so transparency alone was hard to see: a plane below 100% Opacity is now also darkened there, in proportion to its opacity. The Opacity slider and the faded planes of an entered group use the same method.
- The reduced opacity is a view state only: the layers' own Opacity never changes, Save and renders always get full opacity, and Undo keeps the planes outside faded while you are inside.

### Rig fixes

- **Legacy shows only its wire.** A Legacy layer no longer shows the Digital transform box, its handles or its knob, not even when it is selected or under the cursor: the coloured wire is the whole controller, as before the rig styles.
- **Alpha Outline box around the drawing.** A Digital layer with the Alpha Outline shape had its corner and side handles, rotate knob and orientation square on the rectangle of the whole plane, far from a small drawing on a large canvas or left over after Crop. The box now sits around the visible pixels, with the outline inside it.
- Viewport overlays never send a point that is not a finite number to the GPU.

### Rotation and layer transform

- **Motion > Infinite Rotation is smooth.** Motion was written by an idle timer that waited for the viewport to calm down, so during playback it caught up only every few frames and every Motion preset looked stepped, whatever its Stepped value. The frame handler now writes Motion on every frame; renders that are not managed by Frame By Plane still wait, as before.
- **The Infinite Rotation effect keeps the drawing's proportions.** On a layer scaled on one axis only, the effect turned the stretched plane, so the drawing sheared as it rotated. It now rotates the plane as a rigid card: the stretch stays on the drawing at every angle. Effects already in a file are upgraded when they are used.
- **Layer Transform in Properties and in the sidebar.** A click on a layer makes its image plane the active object (so Properties > Modifiers shows the effects), and Blender's own Transform fields showed the plane, which sits at zero inside its rig: values typed or keyed there moved the plane away from the rig and the keys went to an object the Graph Editor hides. Properties > Object > Transform now starts with the layer's Location, Rotation and Scale (the rig), and the sidebar's Item tab gets a **Layer Transform** panel with the same fields. Type exact values, key them with I or the dot next to a field, and the keys show in the Graph Editor and Dope Sheet. Alt while editing a field, or right click > Copy All to Selected, gives every selected layer the same value. A warning shows when the plane itself has transform keys.
- **Set Layer Origin.** Blender's Set Origin acts on the rig wire: with the wire hidden it did nothing, and Origin to 3D Cursor hid the shift in the plane's parent inverse. Right click > **Set Layer Origin** (also in Frame By Plane > Layer) moves the layer origin without moving the drawing: **Origin to Geometry** (the middle of the plane as Crop and Extend leave it, so after Crop Alpha the middle of the drawing), **Origin to 3D Cursor** and **Geometry to Origin**. The plane's own origin moves too: its mesh is rebuilt around the new origin (kept by later Crop and Extend changes), so the plane origin sits on the layer origin and Blender draws no dashed parent line. Running it again on a layer set with the previous build also fixes its plane. Location keys, the rig's other children and the transform box anchor follow, so every keyed frame stays where it was. The Crop effect has an **Origin to Centre** button next to Crop Alpha.

### Advanced Render and Project Doctor

- **Advanced Render** replaces the Frame By Plane Render panel in Output Properties. A checkbox in its header turns it on; it is **off by default**, and while it is off Frame By Plane never reads or writes Blender's Output path, so Blender's own Output settings are used as they are. On, it writes the built folder and file name into the Output path as before.
- Removed from the panel: **Frame Range**, **File Extension** (format, transparency, image sampling, Images/Video) and **Background Render**; Blender's own Format, Frame Range and Output panels cover them. **Overwrite** and **Placeholders** moved to an **Existing Files** box after File Naming.
- **File Naming:** Prefix, Name and Suffix are stacked one under the other with a "+" between them, each with a checkbox to leave that part out. Prefix and Suffix each have their own token menu: **None** (X icon), **Letter "Prefix A"**, **Number "Prefix 1"**, **Both "Prefix A1"**; the token is added after that part's text ("Shot A1"). Letter, Number and Digits show under the sections only when a token uses them. Files saved with the old single token keep it on the same side. The Folder builder uses the same stacked layout.
- **Blender 5.3 Projects:** with Project Folder empty, Frame By Plane uses the root folder of the open Blender Project (File > Project) and says so under the field: Advanced Render, Scan to Setup, Build Direct, Read Folder / Reuse Last, the file browsers for sequences and drawings, Package Project and the Project Doctor report. A Project Folder you type still wins.
- **Folder** and **File Naming** have a checkbox in their header (and no icon on the right). Off folds the section and drops its part: Folder off writes straight into the Project Folder, File Naming off names files with the frame number only. On opens it again.
- **Date in the folder name:** a Date checkbox under the generated folder's Suffix adds the export date in brackets, "Test 1 (24.11.2026)", with three styles shown as examples of today: Numeric (24.11.2026), Extended (24 Nov 2026) and Compact (24-11-26; a slash cannot be used in a folder name). Day, month and year follow Blender's language; with English (Blender's only English is US) the operating system's region decides, so an Italian system gets day-month-year. The date is refreshed when a render starts.
- **Separator** lists examples instead of names and icons: None (first), "[ - ] Scene - Test", "[_] Scene_Test", "[ ] Scene Test", "[-] Scene-Test". Saved values are unchanged.
- **Play Sound When Render Finishes** (checkbox in the panel, saved in the Preferences, off by default): a short, bright major chord plays when a render finishes successfully, an F12 / Render Animation or a Frame By Plane background render. The speaker button plays it as a preview. Effect bakes stay silent.
- **Project Doctor** is one panel, closed by default, at the bottom of the Output tab (the "Frame By Plane Diagnostics" wrapper is gone; the Performance Dashboard, when enabled in the Preferences, is its own panel after it). Before the first scan it explains what it checks and shows one **Scan Project** button. After a scan: one summary line (errors and warnings, scan time), **Scan Again**, **Safe Repair** with the number of fixable issues, filter buttons with counts, the list, and the selected issue with its fix and "show" buttons. Report Open / Copy / Save appear only once a report exists.
- Project Doctor no longer reports a layer whose timing does not cover the whole Scene range, nor empty Frame By Plane collections. A layer hidden in the viewport but still rendered, and duplicate image datablocks, are notes instead of warnings.
- Fix: the first issue of the Project Doctor list could not be selected (its index 0 was read as "none").

## [8.5.1] - Unreleased

8.5.1 LTS is the public release after 8.0.1. It collects the work prepared as 8.2.1 and 8.3.0 (below) with a new release splash.

### Release

- New **8.5 LTS** release splash and What's New: Lattice Puppet Rig, Transform Box, native Modifiers panel, new effects, fewer popups and smoother playback.
- Version 8.5.1 in the manifest, runtime contract, packaging and publishing tools, and in the small version label of the splash (the large "8.5 LTS" title is unchanged).

### Blender 5.2 LTS and 5.3

- One package installs and runs on both **Blender 5.2 LTS** and **Blender 5.3** (`blender_version_min = "5.2.0"`, `blender_version_max = "5.4.0"`). The 5.3-only features below check for Blender 5.3 at runtime; on 5.2 the add-on keeps the 8.2.1 behaviour.
- The Z Pie has a **Flip Canvas** toggle in its South actions, next to Overlays, while you look through the camera: it mirrors the camera view (Blender 5.3; on 5.2 the button is not shown). The Onion Skin button keeps one icon; its pressed state shows whether it is on.
- Notes in the generated node trees (layer materials, effect groups, modifier shells) are Blender 5.3 **Comment** nodes with Markdown: one node per note instead of one frame per line. On Blender 5.2 notes stay one frame per line. A file opened in the other version gets its notes rebuilt the next time the tree is laid out.
- Project Doctor, Performance Dashboard, What's New and the Live Tutorial help use Blender 5.3's multi-line labels, so text wraps to the panel width instead of a fixed character count; on Blender 5.2 they wrap at a fixed width as before.
- Scrub Bar keyframe outlines are drawn with the polyline shader, so they keep their width with Vulkan (Blender 5.3's default on Windows and Linux) and Metal.
- The regression runners accept Blender 5.2.x and 5.3.x; CI runs the regression suite on both 5.2 and 5.3.

### Changes

- **Thumbnails show the subject, not the empty canvas.** Image thumbnails in the Frames list, the Layer list, the Cutout library and the Active Drawing preview now trim the transparent border by default, so the drawn subject fills the square with a small margin. **Crop Transparent Edges** turns it off. Both **Show Thumbnails** and **Crop Transparent Edges** are now in the list menu (the three-line button) next to the Frames list and the Cutout library. Only Blender's small preview is processed; source images are never read.
- **Rigs read from every view.** The dots of the layer transform box, the Crop/Extend rig and the effect handles (Vignette, Gradient, Shape Mask...) now **face the view** and keep one size on screen at any angle: seen from a high angle they no longer turn into large flattened ellipses, and lines stay thin. The rotation knob and the box square sit a fixed distance off the box on screen. In **Top and Side views** a layer that faces the camera, which shows as a line, keeps its rig: the outline and the two end dots that stretch it (left/right in Top view, top/bottom in Side view); dragging the line moves the layer in the view's plane, so in Top view it also changes its depth. Rotation, the anchor and the side handles along the line step aside there. Handle drags on a plane seen edge-on follow the line instead of jumping away.
- **The transform box hugs the image plane as Crop and Extend leave it.** A cropped layer gets a smaller box and an extended one a larger box, so the box, its scale corners and the Top and Side view outlines sit on what you see. Effects that grow the evaluated mesh, such as Frame Stack slices with a Scale Step or an offset, still never stretch the box, whatever the layer's scale or its sign.
- **Lattice handles in Top and Side views.** On a layer seen edge-on, the Lattice handles in Pose Mode (Grid points, pins, Corner Pin corners) no longer collapse into a flat line: they are drawn facing the view and can be clicked and dragged there. Handles on the same spot of the line, such as a column of Grid points seen from above, are selected and moved together, in the layer's plane; Shift adds or removes them, Auto Keying keys them as G does.
- **Rig styles, Digital and Legacy.** The Rig Shape popup starts with the style. **Digital** (default) draws no wire: the selected layer's transform box takes the rig shape (Rectangle, Circle, Triangle, Polygon or Alpha Outline), with the corner and side dots on the outline, the rotation knob above and the orientation square below; the outline and the inside move the layer, the dots scale it (Alt symmetric, Shift proportional), and the box keeps the Expand border. **Legacy** is the coloured rig wire, always visible, in the same shapes; it replaces the Use Rig toggle, so layers that showed their wire open as Legacy, and the preference is now **Legacy Rig on New Layers**. The new **Triangle** shape is a Polygon with three sides.
- **Perfect Shape stays perfect when the layer is scaled.** A square, circle or regular polygon rig no longer turns into a rectangle, ellipse or squashed polygon when the layer is stretched with the box, with S, from a parent or by keyframes: the shape is built in world space, and a Legacy wire is rebuilt as soon as the layer's X/Y proportions change. Rectangle with Perfect Shape is a square. Alpha Outline ignores it.
- **Expand reaches further both ways**: from -18 to 40 (soft range up to 20). Positive values add up to 2 plane units of border; negative values shrink the rig towards its centre, down to 10% of the plane.
- **Plane outlines in Top and Side views.** In an orthographic view along an axis (Top, Front, Right...) every visible layer's plane is outlined, with its name beside it, so you can see where each one sits in depth. Selected layers are white, the active layer's name uses the accent colour.
- **Crop and Extend rig**, drawn like the layer transform box: a thin frame on the bounds the effect sets, the size it started from as a **dashed outline** (the whole image for Crop, the cropped image for Extend), dots on the corners and short bars on the sides. Dots and bars keep **one size on screen** whatever the distance from the view, appear when the cursor comes near and light up under the cursor, and the selected one stays in the accent colour. Dragging, Esc, undo and the click-to-select for G work as before. The handle objects no longer draw a mesh of their own, so no world-sized L corner or bar shows under the rig in Solid shading; saved files update on open.
- **Properties > Modifiers is no longer pinned.** When you select a layer, its image plane becomes the active object (without being selected, so G/R/S still move the layer), so the Modifiers tab shows the layer's effects natively. A pin left on a layer plane by an earlier version is released when the file opens. The "Modifiers Follow Layer" preference is gone.
- **Layer names in Top and Side views never overlap.** Layers in depth order take turns: one name on the right of its line, the next on the left (above and below for upright lines in Side views). Names on the same side that would still touch move apart evenly around their layer; only a name moved away from its layer gets a thin line back to it. Each name is plain text in the colour of its layer's colour tag, as the theme shows the tag swatches (white without a tag); a click on a name selects that layer (Shift+click adds or removes it). Selected layers are underlined, the active one with a thicker line, and the name under the cursor lights up.
- **Crop > Tools** takes two rows: Select Rig and Reset Rig, then Crop Alpha and Reset Crop.
- Deleting an effect's modifier or a layer also deletes the Frame By Plane node groups nothing else uses any more (modifier shells, material stages, mesh effect trees), instead of leaving them until the file is saved and reopened.
- Playback: the Grease Pencil frame handler no longer queues an idle task on every frame when no GP mask changes with the frame.
- Code: 133 unused imports removed from `geometry_nodes.py`.

### Fixes

- **Ctrl+Z after Solo** in the Z Pie: Solo was not an Undo step, so Ctrl+Z undid the action before it and left the view in Solo, with only some planes visible. Turning Solo on or off is now its own Undo step: Ctrl+Z brings back every plane, Ctrl+Shift+Z goes back into Solo.
- **Color Plane Opacity can be keyframed.** Keyframed Opacity on Solid and Gradient Color Planes stayed at the value last set with the slider, in playback and in renders. The plane's material now follows the animated Opacity through drivers (viewport, Material Preview, Solid shading, Cycles and Eevee), including keys added in the Timeline, Dope Sheet or Graph Editor and files saved by an earlier version. Changing the colour of a plane no longer resets its Opacity to 100%.
- **Color Plane colour in renders**: after a Color Plane's colour was changed (for example from white to black), renders kept the old colour while the viewport showed the new one. The colour now reaches the node the render reads, In a file saved with the old colour, pick the colour again once (or add or change an effect on the layer) to fix it.
- **Frame Stack** can be edited from Properties > Modifiers again. Its panel showed about fifteen internal inputs (Stack Position, Cycle Length, the timing table...), many greyed out, and Slices, Frame Step, Fixed Start, Start Frame and Detail changed there only took effect at the next frame change. The internal inputs are hidden now and every input applies at once.
- **Modifiers > Copy to Selected** copied only a bare modifier, which the effect stack removed right away. The copy is now turned into the real effect with the source layer's settings; layers that already have the effect take the source values.
- **Transparent frames show as transparent everywhere.** Alpha rows (for example a transparent first and last frame with One Shot) showed the first drawing of the sequence in Solid view and could show it in Material Preview, which made the sequence look broken after adding a PNG with Import Frame. Alpha rows now point at a real transparent PNG at the end of the layer's cached sequence, so Solid, Material Preview, Cycles and Eevee all show them empty. Files saved with an earlier version are updated when they open.
- **No more magenta Alpha frames in Solid view.** If the transparent PNG of the cached sequence went missing on disk (for example after reopening a recovered autosave, or after another Blender session tidied the same cache folder), Alpha rows showed Blender's magenta missing-image colour in Solid view. The file is now recreated when the .blend opens and whenever the layer refreshes; a cache folder missing altogether is rebuilt from the source frames. Cache cleanup now removes only folders created or opened by the same Blender session, so it no longer deletes files another open Blender is still using.
- **Extend after Crop**: with a crop, Repeat, Repeat Flipped and Transparent extensions showed the pixels the crop had removed. Extension tiles now start at the crop edge and sample only the cropped image.

## [8.2.1] - Unreleased

### Layer selection and transform box

- Selected layers show a **transform box** in the style of the new Grease Pencil deform box: a thin white frame with a pivot cross and a rotation knob on top. Drag inside to move the layer, an edge to stretch it, a corner to scale it, and the knob to rotate it around its centre (Ctrl snaps to 15 degrees). The corner and edge dots appear when the cursor comes near. Unselected layers show nothing, so a layer without a rig wire still shows what it covers once selected. Moves are undoable and auto-keyed when Auto Keying is on. A plain click still goes to selection, and a layer that shows effect handles (Crop, Gradient...) shows those instead of the box. Preferences > **Transform Box on Selected Layers** turns it off.
- The transform box is now drawn and driven by Frame By Plane itself, so its dots, knob and anchor follow the layer while you drag it. **Alt** scales symmetrically around the box centre (edges and corners), **Shift** keeps a corner's proportions, and the opposite side stays fixed otherwise. A click on the knob, a dot or an edge no longer selects the layer behind.
- **Anchor point**: click the rotation knob to show the layer's anchor, then drag it. It snaps to the centre, the corners and the middle of the edges, with guide lines while you drag (Ctrl drags it freely). The anchor is stored on the layer and only the box uses it: the knob rotates the layer around it, while the rig origin, the hierarchy and the effects stay as they are (so no dashed parent line appears). Click the knob again to hide it.
- Right-click > Frame By Plane > **Layer** now starts with **Reset**: Position (back to the origin), Rotation (keeps the layer vertical or horizontal), Scale (back to the scale the layer was created with, so a Color Plane keeps its camera aspect), Anchor Point, Box Orientation or All. The same menu also has **Fit to Camera**, **Horizontal / Vertical** and **Place on Ground**. The box changes the layer's rig, never the plane inside it, so Reset brings the layer back exactly.
- A small **square below the box** turns the box without turning the layer (like Procreate): the rig rotates while the plane, its lattice and controls stay where they are, so an edge or corner then stretches the layer along the new direction. Ctrl snaps to 15 degrees. Reset > **Box Orientation** (and All) turns the box back in line with the layer, leaving the layer as it is.
- **Shape Mask** handles use the same style: a thin frame between corner dots, with the edge dots appearing as the cursor comes near.
- **Crop** and **Expand** handles are L corners and short side bars on the edge they move, all visible at once. Drag a corner or a bar to crop with any active tool: the drag no longer starts a box select. Each drag is one undo step, Esc or a right click cancels it, and a plain click still selects the handle for G or the sidebar.
- **Lattice** handles follow the Grease Pencil deform modes. Corner Pin works like **Perspective**: an × on each corner joined by a thin quad. Grid point handles work like **Grid**: small grey rings, corner rings a bit larger, joined by dashed row and column lines that stop at the rings. While a layer shows Corner Pin or Grid handles, its transform box steps aside. Saved files update their handle shapes on open.
- **Effect and gradient handles** follow the same style. Centres are thin hollow rings, offsets a thin cross, angle and direction arrows thinner, gradient stops smaller with a thin ring, and the grip in the middle of a gradient or Tilt-Shift line is a small dot. Handles now keep **one size on screen**, like Blender's gizmos, whether the layer is big, small, near or far. This covers effect handles, Crop/Expand and Shape Mask dots, and the extra Gradient Light stops. Radius circles and gradient lines keep their real size. Direction arrows keep their length, because the length is the effect distance. The handle under the cursor lights up before you click it.
- **Gradient Light** and **Gradient Mask** have a base line from IN to OUT. Drag an end dot to turn the gradient and set where it starts and ends, or drag the line to move it. The colours sit beside the line as small circles on a short stem, so they never cover it. Drag a circle along the line to move that colour. Click a Gradient Light circle to pick its colour, or a Gradient Mask circle to invert the mask. A radial Gradient Mask works the same way along its radius, from the centre out. Each drag is one undo step, and Esc cancels it. The line and its dots work with any active tool, and a plain click still selects the handle.
- **Lattice** handles use the same white as the other handles, and the handle under the cursor lights up, in Object and Pose Mode.
- Selected and hovered handles, the transform box knob and the Lattice handles take their accent colour from the theme's **Active Object** outline (Preferences > Themes > 3D Viewport), so they match the outline of the selected object and follow a theme change right away.
- **Gradient Color Planes** get the same gradient controls. A selected Gradient plane shows a base line from where the ramp starts to where it ends, with every ramp colour as a circle beside it. Drag an end dot to turn and stretch the gradient, the line to move it, or a circle to move that colour, the first and last ones included. Click a circle to pick its colour. A radial gradient runs from its edge to its centre: the centre dot moves it, and the edge dot turns and sizes it, keeping the Scale X/Y ratio. The dots edit Gradient Rotation, Offset and Scale, or move the Gradient Controller when the plane has one. While these controls show, the transform box steps aside.
- The **Gradient Color Plane** line now always crosses the colour bands at a right angle. On a plane that is not square (a camera-ratio plane, for example) a diagonal line used to sit at a skewed angle to the bands; the line now follows the gradient's real direction on the plane, and dragging its ends sets the bands perpendicular to it. Saved gradients render exactly as before.
- While a gradient colour circle is dragged, the circle, the other colours and the line's end dots stay on screen, and the dragged circle follows the mouse along the line (Gradient Color Planes, Gradient Light and Gradient Mask).
- **Pose Mode shows every handle of the layer.** With Ctrl+T (or Pose in the Lattice panel) a layer shows the handles of all its effects that have them, Crop, Extend, Gradient, Shape Mask, Swirl and the others, next to the Lattice handles, without selecting them first. Drag a handle to edit its effect while the layer stays in Pose Mode: moving handles slide in the layer's plane within their limits, angle dials turn (Ctrl snaps to 15 degrees), Esc cancels and each drag is one undo step. A plain click still selects bones. Ctrl+T also works from a selected effect or Shape Mask handle, and leaving Pose Mode brings back the usual rule (only the active effect's handles).
- Clicking a viewport handle (Crop, Expand, Gradient, Shape Mask...) now always picks the handle. Before, a handle drawn over another layer selected that layer instead, so handles covered by a layer in front could not be clicked.

### Effects

- **Every effect is edited in its own modifier panel.** Under the inputs of each image effect, mask and mesh effect, Properties > Modifiers now shows the controls an input cannot be: the Viewport Control checkbox, colour ramps and RGB curves, the Lattice type, cage, poses, bones and pins, Motion, the effect's own **Mask** and the reusable mask sources. Settings that already are modifier inputs are not repeated. Every effect modifier now opens with two rows of buttons: **Tools** (Select Rig, Reset Rig, Crop Alpha, Reset Crop, Fit Canvas, Light Controller, Edit / Perfect / Recreate Shape for Circle, Square and Triangle masks, Capture Reference for Camera Scale Lock, Capture Base for Motion, and for the Lattice Select Cage, Edit Cage, Back to Plane and Point Handles) and **Effect** (Reset, Presets, Node Editor). Those buttons, and the Reset, Presets and Node Editor icons, are no longer repeated under the inputs; no button stays pressed after a click. The separate Frame By Plane Effects section of the Modifiers tab is gone: Layer **Blend** moved to Layer Settings, next to Opacity, and **Stack Presets…** is at the bottom of Add Modifier.
- **Broken Glass** is rebuilt as a shatter tool. It cuts the layer into triangles, either **Impact** (rings and spokes around an impact point, small slivers near it and long shards towards the border) or **Shards** (an even jittered grid), and one **Shatter** slider breaks them apart: at zero the layer is whole, then the pieces open outwards from the impact point (**Spread**) and shrink (**Gap**), fly out (**Explode**), come forward (**Depth**), drop (**Fall**) and tumble (**Spin**). **Pieces**, **Irregularity**, **Thickness** and **Seed** shape the cut, and the impact point has a viewport handle. The pieces keep showing the layer image and the image effects below; **Glass Surface** switches them to the refractive glass material. New presets: Cracked, Shattered, Falling Shards and Glass Pane. Saved files update on open.
- New **Replace Color** image effect (Color section). Pick a **Source Color** (the color picker has an eyedropper) and a **Target Color**: every pixel close to the source is recolored. **Tolerance** sets how far the selection reaches and **Softness** feathers its edge, with the same feel as Color Isolate but measured in display colors and almost ignoring lightness, so the shadows of the picked color stay selected. **Preserve Shading** keeps highlights, shadows and texture by moving the pixels by the source-to-target hue, saturation and value offset; at zero it paints the flat target color. The **Selection** debug view shows what gets replaced.
- **Riso Print**: the old Seed only turned the misregistration, so it is now **Drift Angle**. New **Print Rotation** turns the halftone screen and the grain, and a real **Seed** reshuffles the grain and the dots (each ink's screen phase and the dot size jitter). Riso Print now has the Animation section of the other effects: **Animate** with **Speed** and **Stepped** boils the grain and dots over time.
- **Color Key** (Mask) now includes everything Chroma Key did. Invert keys the color out like a green screen, the new **Despill** greys the leftover key color along soft edges, the debug view gains **Distance**, and the Green Screen and Blue Screen presets moved here. Chroma Key is no longer a separate effect: files that use it are converted to Color Key automatically when opened. Despill applies when the key targets the whole layer.
- Every effect has its own icon in the add menus, the effect stack and the pie menu. Section titles no longer carry icons, internal variants share their family icon, and Solarize sits under Film.
- **Frame Stack** is rewritten from scratch for image sequences. Every slice is a copy of the plane itself (four vertices instead of a remeshed grid) and the material reads its drawing per pixel from a small per-layer **atlas**: drawings are reduced once on background threads with OpenImageIO, so the viewport keeps running while they load, and when the whole sequence fits it is read only once, after which playback writes nothing. Slices are therefore as sharp as Detail asks (256 px on the long side by default, 1024 px for Render) instead of one colour per grid vertex. With 48 frames at 1080p and 12 slices the stack mesh drops from about 12,000 vertices to 48 and a frame change in the viewport from about 20 ms to 6 ms. Solid view with Texture colour shows each slice's own drawing too, instead of the whole atlas grid. Up to 512 slices. Videos keep the per-slice path. Saved files update on open.
- **Frame Stack** follows the playback of image sequences instead of their file numbers. Slices step through the drawings in the layer's timing order, so reordered or repeated rows, blank frames and sequences numbered from any value (0100, 1001…) stack correctly. Looping layers wrap the stack around the cycle when it restarts and Ping-Pong looks back the way the plane came; One Shot keeps the slices before the first frame empty. **Start Frame** of Fixed Range is now a timeline frame. Each layer keeps its own Frame Stack, so two sequences with the effect no longer show the same images (the same fix applies to Knit & Crochet). Saved files update on open.

### Effect panels

- Effects with sub-effects (Warp, Colorize, Pixelate & Mosaic, Edge, Stylize, Posterize, Directional Blur) are one entry in **Add Modifier > Image**. Once added, the title of the effect panel is a dropdown that switches between its variants (Sine wave, Swirl, Bulge / Pinch, Ripple, Lens...). The dropdown always switches the effect whose panel it belongs to; it could switch the wrong one before.
- Effect panels show every control: Swirl, Pixelate and the other effects with a viewport control no longer hide the values that control edits, setting groups start open, and Gaussian and Directional Blur gain **Samples**, Gradient Light **Softness** and **Shadow Color**, Felt Fuzz and Noise Mask their **Seed**.
- **Animate** is the last section of every animatable effect, open by default: its checkbox turns it on and off, with **Seed** and **Stepped** first, then Speed and Unique per Layer. Mesh Wiggle's own Speed, Stepped and Seed now form its Animate section instead of appearing twice.
- **Add Modifier > Image** has even columns of about ten entries: Gobo Shadows and Emission sit in Light, and Motion, Track to Camera (Mesh menu) and the retired Chroma Key no longer pile up under Canvas. The Mask menu uses three columns.
- Every effect modifier row now holds all of the effect's settings as live, editable fields, so the Frame By Plane panel is no longer needed to tweak an effect. Image effects and masks show the panel's names and sections, choices as dropdowns, extra settings (Pixelate grid, Depth Blur focus, ...) and, for animatable effects, an Animate section whose checkbox turns the animation on with Seed, Stepped, Speed and Unique per Layer. Mesh effects (Mesh Wiggle, Glass, ...) send edits made in their modifier row back to the layer. Files saved earlier update their modifier rows on load.
- The modifier rows also carry the panel's buttons: the variant dropdown (Warp: Swirl, Sine wave, ...), Input, Preview, the mask Stack Operation and Viewport Control, matte sources, images and file paths, and an Actions dropdown (Reset to Defaults, Presets, Open in Node Editor for ramps and curves, Select / Reset Viewport Control, Crop Alpha, Reset Crop, Fit Shadow Canvas).
- Mesh effects get the rest of their panel in the modifier row too: playback and render quality, shading (Glass and Crystal IOR, tint, roughness, ...), Mesh Wiggle's seed and the Animate section, each synced with the layer.
- **Apply** (or Ctrl+A) on an image-effect modifier row opens **Apply Effects** instead of silently removing the effect.
- Lighter panels: no repeated Effects box in the Modifiers tab (a hint shows what to click when no effect is open), on/off options are checkboxes instead of full-width blue bars, Viewport Control is a checkbox row, and the internal mixed-stack rows (FBP • Input Material...) are created folded.

### Plane Material

- Properties > **Material** opens with a **Plane Material** panel, right below the material slots, that repeats the selected plane's look from Layer Settings: Opacity, Emission and Blend, then what that plane type has. A **Color Plane** shows Color Plane Frames and **Frame Appearance** (Color or Gradient, the Color Ramp and its Position), an **image sequence** Animation and Frames, a **movie** Movie Playback, and a **Cutout** plane Active Drawing and Cutout Library. The panel draws the same blocks as Layer Settings, so the two always match. It works with EEVEE, Workbench and Cycles.

### Playback speed

- Image sequences no longer slow playback down part-way through the timeline when Blender's image cache is full. Blender keeps decoded sequence frames in its Memory Cache (4 GB by default); six HD layers fill it after about 85 frames, and from there every frame was decoded again from disk, dropping to 8-10 fps. The Timeline's **Playback** popover now shows how much cache the visible sequences need for the playback range, **Raise Image Cache** sets Blender's limit to fit (never above 75% of the computer's memory), and **Preload Frames** decodes every frame up front so even the first playback runs from memory. The Performance Dashboard warns when the cache is too small.
- Image effects that sample the layer several times (Gaussian, Directional and Triangle Blur, Oil Paint, Edge Distance Mask, Tilt Shift, Rim, Edge Work and the other edge effects) no longer slow playback down. Their samples now follow the image sequence with Blender's own animation instead of being updated from Python on every frame, which cost about 25 ms per layer and frame for a blur.
- New **Light Playback** in the Timeline's **Playback** popover, on by default. While the timeline plays, Mesh effects that took more than 4 ms to evaluate are paused in the viewport and come back as soon as playback stops. **All Mesh Effects** pauses every Mesh effect, **Off** plays everything at full cost. Renders, the effect's eye toggle and its settings do not change, and a file saved during playback opens with every effect shown.
- During playback, layers without keyed or evolving effect settings skip the per-frame refresh of Mesh effect materials.
- Scrubbing and stepping through frames is much lighter with Mesh effects on top of image effects: layers without keyed, driven or evolving settings no longer recopy their Mesh effect materials on every frame (about 10 ms per layer), and catch up once when the timeline stops. Their image sequence timing already follows the frame natively. With 8 such layers a frame change went from about 80 ms to about 8 ms of Python work.
- Gaussian, Directional and Triangle Blur read only the image samples their **Samples** setting uses. The samples above it already counted for nothing but were still read from the image on every pixel; now they are skipped, so the default 17 samples read about a third less of the image and low Samples values are proportionally lighter. The picture is the same pixel for pixel in Eevee and Cycles. Keyed or driven Samples keep every sample available.
- **Riso Print** skips the work of what is switched off: with two inks (the default) the third ink's sample, screen and grain are no longer computed, Halftone at zero skips the dot screens and Grain at zero skips the grain noise. Same picture; keyed or driven values keep everything live.
- Editing the layer or its effects with image effects in the Modifiers panel is lighter: syncing the effect modifier rows with the layer went from about 3 ms to about 0.5 ms per update, by caching Blender's property lookups.
- Box and lasso select of layers without a rig no longer stall on layers with dense Mesh effects (Crystal, Broken Glass, reliefs): the gesture now samples all faces at once, about 60 times faster on an 8,000-face plane. Click selection measures the rig wires of all layers in one pass too.
- The Layers list redraws about 1.8 times faster: its rows used to read the list preferences (icons, column order, visible columns, alignment, panel width) again for every row and column, and now read them once per redraw. Each row also reads its lock state once. With 60 layers the Layers panel went from about 5.2 ms to about 3.4 ms of Python per redraw.
- The viewport overlay that draws effect handles no longer rebuilds a list of every scene object on each redraw: with 60 layers it took about 0.7 ms per redraw and now about 3 µs. The Solo badge counts the soloed layers in one read.
- Moving a layer, or editing an effect from the Frame By Plane panel, no longer runs the Modifiers panel sync for every update (about 0.9 ms with 60 layers): only updates that change a plane's modifiers do. Edits in the Modifiers panel sync as before.
- Adding a blur or Riso Print indexes its image samples in one pass over the node links instead of searching all links for each socket.
- Each frame of playback or scrubbing costs about half the Python it did: layers whose effects have nothing that changes per frame (no keyed or driven setting, no Evolve-capable or procedural effect, no image sequence sync, no live Lattice) are skipped outright, the layers with effects are found in one pass over the scene, and the Motion and Grease Pencil frame handlers no longer queue the same deferred update again on every frame. With 60 layers a frame went from about 1.4 ms to about 0.7 ms.
- Selecting or changing anything with many layers is lighter. Blender looks up objects by name one object at a time, so checks that looked up every layer by name grew with layers times objects; the check for deleted layers that runs on every scene update, the background safety scan and the layer index now resolve all names in one pass. With 150 layers the deleted-layer check went from about 9 ms to about 3.5 ms per update.
- The transform box and the effect handles draw and react to the mouse with less work. The box keeps its outline and dots from the last redraw while neither the layer nor the view changes, so hovering does not recompute them, and sends its dots and lines to the GPU in two or three batches instead of one per dot: with 6 selected layers each box draws in about 0.35 ms instead of 0.6 ms. Effect handle shapes are cached until the handle mesh changes instead of being rebuilt from the evaluated mesh on every redraw and mouse move (about 80 µs per handle instead of 340 µs). Finding the handle under the cursor projects the handle points in one step and skips handles far from the cursor, so with 6 effect handles a mouse move costs about 0.9 ms instead of 2.6 ms. Handles and the box look and behave the same, pixel for pixel.
- Extending the timeline with image sequence layers no longer stalls on the next frame change. Each sequence rebuilds its timing to cover the new range, and that rebuild looked up the playback order again for every timeline frame and added its keys one by one. Now the order is worked out once per sequence and the keys go in as one block: with 6 sequences of 120 drawings and a 400-frame timeline the rebuild went from about 1.8 s to about 0.3 s, and the check that runs when a file opens from about 160 ms to about 50 ms. The baked timing is the same key for key.
- Playing or scrubbing layers whose Mesh effects animate on their own (Mesh Wiggle, Evolve, procedural frames) is about four times lighter. Every frame rebuilt the mixed-stack materials that carry the Image effects below a Mesh effect, although Evolve and procedural values only reach the Mesh effect's inputs, never those materials. They are now left alone, and when Image effect values do change on a frame (keys, drivers, Evolve) each layer's materials are refreshed once, after all of that frame's values are written, instead of once per effect. With 8 layers (Gaussian Blur, Hue & Saturation, Crop, Grain and Mesh Wiggle on each) a frame went from about 32 ms to about 7 ms.
- Redrawing the sidebar and the viewport with effect handles costs about 30% less Python: the handles that are visible and each layer's effect group state are worked out once per scene update instead of on every panel and overlay that asks for them.

### Stability

- Keyed or driven Image effect values under a Mesh effect (for example Hue & Saturation below Mesh Wiggle or Glass) showed the previous frame's value on the Mesh effect: its material copy was refreshed before the new values were written. It now shows the current frame.
- The **Scrub Bar** button in the 3D View header (and any other Frame By Plane icon) could show as an empty grey square. If Blender once failed to read an icon PNG, for example while an update was replacing the add-on files, it remembered the failure in its thumbnail cache, and because every release zip gives its files the same date the icon stayed blank in later installs too. Icons that come back empty are now read straight from the PNG, and an icon that cannot be read at all falls back to a Blender icon instead of a blank button.
- Fixed a Blender crash (`EXCEPTION_ACCESS_VIOLATION`) that could hit when an effect was added or edited while another add-on watched scene updates (seen with Doodle Music). The Modifiers panel sync wrote layer settings from inside Blender's scene-update callback, and their updates could rebuild data that the next add-on's callback was still reading. The callback now only notes which layers changed, and the sync runs right after.

### Cleanup

- Mesh effect materials copied the first input of nodes with repeated input names (Math, Mix) into the second one; they now copy input by input.
- Helpers that were copied into several modules now live once: `common.py` holds text cleaning, unique names, Undo steps, the UI scale, the flat colour shader and the view ray (14 copies removed), the Scene libraries (Effect Stack presets, Mask sources, Visibility snapshots, Layer Sets) register through one function, and the frame-change handler writes effect values through one helper instead of five copies. The transform box and Pose Mode handles now use the same view ray as the overlay, which starts on the near clip plane in orthographic views.
- Removed unused compositor helpers and leftover code, and the 7.1.x audit, performance and test reports (their history is in Git and the release notes in `release-notes/`).
- The viewport handle overlay no longer looks through every visible object on each redraw for Lattice handles when the file has no armature: with 60 layers that part went from about 55 µs to about 2 µs per redraw.
- The handle overlay, transform box, Pose Mode handles and Solo badge read the UI scale through the shared helper, and the panel width helper no longer keeps a cache that cost more than the arithmetic it saved.
- Removed code left without callers by the Modifiers-panel move and earlier passes: the panel-draw request for the Modifiers tab pin, two unused caches, a write-only timestamp in the effect update queue, unused imports, variables and `global` statements.
- The two copies of the 8.2.1 release notes (inside the add-on and in `release-notes/`) had drifted apart; they are one text again.
- The Add Effect, Image, Mesh, Mask, Frame By Plane Effects and Effect Presets menus open a search as soon as you type, like the Add Modifier menus.
- **Frame By Plane Diagnostics**: Project Doctor and Performance Dashboard are sub-panels of one Output panel instead of two. The Performance Dashboard is a developer tool and shows only when Preferences > Diagnostics and Repair > **Performance Dashboard** is on.
- Removed the Blender 5.3 Timeline backport, which patched Blender's own playback header and time editors; it is outside the add-on's scope and Blender 5.3 has it natively.
- `geometry_nodes.py` went from about 37,700 to 25,400 lines: effect drawing moved to `effect_ui.py` (one drawing function per effect instead of a 2,100-line if/elif chain) and the effect stack operators to `effect_operators.py`. Effect properties bind their update callback at registration, which removes 764 one-line callbacks from `properties.py`. Names, keyframe paths and saved files are unchanged.
- List draw failures, a layer copy that cannot keep its plane's offset and a failed Layer Sets re-registration are now reported instead of failing silently.
- Every pull request runs the Blender 5.2 background regression suite and the feature gate on Linux; the four-platform release gate keeps its label.
- Dated audits and the post-7.1 roadmap moved to `docs/archive/`.

### Lattice puppet pins

- **Puppet Pins** for the Lattice effect, in the spirit of Puppet Warp. **Add Pins** lets you click on the layer to place pins (Ctrl+Click removes one, Enter finishes). Move a pin with G or rotate it with R and the drawing bends around it while the other pins hold their areas still; keyframe pins like any bone (**Key Pins**). **Rest Pose** returns them to the undeformed layer and **Set as Rest** moves a pin to a better spot without bending the drawing.
- Pins use native Hook modifiers on the cage with automatic smooth weights, so they work with Poses and the cage, animate, save and render without anything running at playback time. **Follow Drawing** spreads each pin's influence through the opaque parts of the image, so a pin on a hand does not drag a separate nearby part across a transparent gap.
- The first pin refines the cage to about 24 points on the long side so the bend stays smooth.
- **Add Pins** no longer fails with a `KeyError` ("Pin 3 3" not found) when the layer's bones were left in Edit Mode or a pin had been renamed: the controls leave Edit Mode first, new pins skip names already taken ("Pin 6", never "Pin 5 2") and pin data left behind by an interrupted add is cleaned up instead of hijacking the next pin.
- **Add Pins** and **Add Bones** always end with Enter, Esc or Right Click, and pressing the button again (it reads **Done Placing** / **Done Drawing** while active) ends it too. Starting the tool twice no longer stacks two tools that kept adding pins after Esc, and a failed click is reported without leaving the tool stuck.
- Clicks on the 3D View's sidebar, toolbar or header no longer place a pin or a joint under them; a click on an existing pin selects it instead of stacking a second pin on it, a click off the layer places nothing, and Quad View uses the view under the mouse.
- Deleting a pin bone by hand also removes its Hook and weights, so the cage is no longer dragged by a pin that is gone.

### Lattice types

- The Lattice panel now opens on a **Type** menu: **Grid**, **Corner Pin**, **Bones**, **Pins** and **Camera**. The types stack on the same cage, and the panel lists the other types that are active on the layer. Cage and mesh settings and Poses fold into collapsible sections.
- All the handles and bones of a layer live in one **Controls** armature, so the viewport shows no relationship line per handle. Handles have their own shapes and colours (pins, bend pins, corners, point handles, IK targets), bones are drawn as sticks, and everything is posed and keyed in Pose Mode. The Lattice settings also appear in the armature's Object Data and Bone tabs.
- **Bones**, in the spirit of Moho: **Add Bones** lets you click joints on the layer (shoulder, elbow, hand). Right Click ends a chain, and a chain that starts on an existing joint branches from it. Ctrl+Click removes the last bone, and Enter finishes in Pose Mode. A chain of two or more bones gets an IK handle at its end. The bones are a native Armature that deforms the cage with smooth weights that follow the drawing, so it can be keyframed, saved and rendered like any rig. **Edit Bones**, **Key Pose**, **Rest Pose**, **Rebind** and **Remove** are in the panel.
- **Corner Pin**, like After Effects: four corner handles map the layer onto any quad with a true perspective, so the drawing foreshortens instead of only shearing. The handles keyframe, and the cage follows them live and on every frame. **Edit Cage** freezes the perspective into a Freeform cage.
- **Grid** gains **Point Handles**: one handle per cage point that you can move and keyframe without entering the cage's Edit Mode (cages of up to 100 points).
- **Pins** gain **Bend** pins, which stay in place and only rotate or scale their area, and a per-pin **Stiff Area** that keeps the area around a pin rigid.

### Viewport controls

- The handles of Crop, Extend and every effect with viewport controls (Swirl, Gradient Mask, Tilt Shift, Directional Blur, Pixelate, Shadow, Wind and the others), and the bounds handles of Shape Masks, are redrawn in one minimal style: thin flat bars, L corners, rings, crosses and arrows in white, like Blender's gizmos, turning to the theme's gizmo yellow while selected.
- New viewport controls: Alpha Matte and Luma Matte get a cross on the matte's centre that moves and turns it, and Riso Print gets an arrow for the Drift Angle.
- Handles are always drawn in front, in every shading mode. In Material Preview and Rendered the solid Crop and Extend bars used to sink behind the image.
- No more dashed relationship lines: handles follow their plane through a collapsed Child Of constraint instead of a parent. Files saved with the old handles are converted when the handles are next shown.
- Handles lie on the plane's real edges: they turn with a tilted layer and bend with it when the Lattice effect deforms it (Grid, Corner Pin, Bones, Pins, Camera), so Crop corners stay on the deformed corners.
- Gradient handles work like Figma's: Gradient Mask and Gradient Light stops are colour swatches (white and black for the mask, the ramp colours for the light) joined by a thin line. Stops added in the Gradient Light Color Ramp appear on that line in their own colour and slide along it with the mouse (with Undo).
- Arrows (Directional Blur, Wave Warp, Emboss, Wind and the other angle handles) are lines with an open V head, and the Directional Blur arrow head keeps its shape at any distance.
- Swirl, Bulge / Pinch, Ripple and Vignette show their reach as a dashed circle with a knob that changes the radius; Vignette also shows where it reaches full strength. Radial Gradient Mask shows its inner and outer circles dashed.
- Shape Masks show a dashed line where the Feather reaches full opacity.

### Z Pie and tooltips

- Z Pie: Hide, Solo and Holdout sit on the first south row; a second row adds Show Overlays (always) and Show Onion Skin (inside a Grease Pencil object). Lock and Selectability appear only while a Frame By Plane layer is selected, or one is still locked from the Pie. Cursor on Camera is an icon-only camera button.
- Operator and effect tooltips are one short sentence; the automatic "Use when", "Example" and "Note" paragraphs are gone. Italian translations follow.

### Effects in Blender's Modifiers panel

- **Add Modifier > Mesh** (monkey icon) lists the Frame By Plane mesh effects; they are no longer in the Frame By Plane Add Effect menu.
- **Add Modifier > Image** and **Add Modifier > Mask** list every image effect and mask. Like Mesh, they open as divided columns with the Frame By Plane icons.
- With a layer selected, **Properties > Modifiers** shows the modifiers of its image plane (it pins itself to the plane and lets go when you change tab or selection; turn it off with Preferences > Modifiers Follow Layer). Drag and drop, the eye and camera toggles, edit mode display and delete work natively and update the Frame By Plane stack. Duplicating an effect stays in the Frame By Plane stack. Modifiers list effects bottom-up, the Frame By Plane stack top-down.
- Every image effect has a **Mask** subpanel: the checkbox turns its mask on and off, the dropdown picks the mask type (it replaces the previous one) and the mask settings appear inline.
- Optional effect sections (Animation, ASCII Edges, Text Matrix Playback Limit) use the same foldout: arrow, checkbox, name.
- Image effects and masks are native modifiers: each one is a row in Properties > Modifiers whose inputs drive the material (keyframes and drivers included), in Eevee and Cycles. Copy to Selected copies them, and the Frame By Plane panel still edits them, including curves, color ramps and Grease Pencil masks. Pixelate's pixel count and the blur sample counts stay on the layer because Frame By Plane adjusts them before rendering.
- Crop, Extend, Emission, Motion, Track to Camera and Lattice also get a row in Modifiers (Add Modifier > Image or > Mesh). The row sets their order and lets you delete them; their settings stay in the Frame By Plane panel, which shows them while the row is active.
- The Frame By Plane effect list is gone: the panel shows the settings of the effect that is active in Properties > Modifiers, and its + button opens Add Modifier. Effect groups, solo and editing several layers at once went with the list.

### Tutorial

- **Back** works on every step. It goes back one step at a time, the finished ones included, and the card shows that step again with its guidance, shortcut and button, marked "done". **Next** walks forward again to where you were. Before, Back after skipped or finished steps was undone half a second later and replayed the confetti. Back from the first step opens the guide list, and picking the same guide again resumes it.
- The confetti plays once per guide. The last card says how many steps were skipped, if any.
- Opening a guide: the progress bar drops into place, the guide's icon and name fade into the title bar, "?" pops in, the step dots appear one after another and Back, the main button and Skip fade in together, and step text fades in place instead of sliding. The ripple around the main button no longer plays when a guide opens, only when the next step becomes live, and it is smaller.
- Minimised tutorial: the bar is wider than the open card and has no "–" button. Click the bar to open the card again (dragging still moves it); it lightens under the pointer.
- The **?** help follows the step shown, also while reviewing.
- Every step is rewritten to say exactly where to click: **Shift + A > Frame By Plane** to create, **Properties > Tool > Layer Settings** for colors, gradients, frames and loop modes, **Properties > Modifiers > Add Modifier** (Image, Mesh, Mask) for effects, and the **Z** menu corners (Masks bottom left, Effects bottom right) as the quick route. The guide no longer sends you to the N-Panel, and its **Open Layer Settings** button opens the Tool tab of the Properties editor.
- The keys to press and the names to click are drawn in the guide's colour inside the step text, which now has room for three lines.
- Color Plane guide: **Switch to Gradient** uses the Gradient button of Frame Appearance, and the frames step starts from **Make Multi Color Plane**. Multiplane guide: clipping starts from a right-click on the layer in the Layers list, holdout from the Z menu. The suggested mesh effects (Extrude, Wind, Mesh Wiggle) are the ones in the Mesh menu.

### Fixes

- Properties > Modifiers no longer stays pinned to an old plane. After Ctrl+Z, Redo or reopening a saved file, Frame By Plane forgot it had set the pin, treated it as the artist's own and left it there, so the tab kept showing a plane that was no longer selected. It now takes those pins back and moves them to the selected layer (or releases them), and also releases a pin whose plane was renamed.
- Transform box: on a layer whose position or rotation is keyframed, the square below the box (and Reset > Box Orientation) no longer turns the box, because the keys would have turned the drawing on every other frame. A message explains why.
- Transform box and handles: with Gizmos or Overlays hidden, clicks no longer land on the invisible box or handles; a click on the box knob, dots or edges no longer adds an empty Undo step.
- Reset Position, Rotation and Scale leave locked channels alone, as Blender's own Clear does, and only auto-key a layer they changed.
- Transform popup: Reset Rotation no longer lays a vertical layer flat, and Reset Rotation / Reset Scale now leave locked channels alone and turn the box back with the layer, like right-click > Layer > Reset.
- Playback and scrubbing with image effects (blurs, Edge, Emboss...) on image sequences: the per-frame check of the effects' image samples is about 40% lighter.
- Effect modifiers no longer rewrite their sync state on every geometry update of the layer when the effect has a colour or vector setting.
- Gradient and Color Plane handles: a handle being dragged is never removed mid-drag (for example when an end dot is dropped on the other end), which could crash Blender.
- Effect panels: settings of effects without a hand-made layout are sorted into sections by whole words, so Triangle Mask no longer files Factor and Feather under Transform, Directional Blur's Samples sit under Quality, Wind Bender's pin settings get their own Pinning section, and a lone Factor joins the main section.
- Heavy effects show a clock in their header instead of a red error sign (red is kept for the two very heavy effects), and its tooltip names the settings that speed up the preview (Samples, Subdivision, Playback ...).
- Mesh effects (Crystal, Glass, Image Relief, Wind Bender ...): their Blender modifier now groups its inputs into the same sections as the Frame By Plane panel, and numbered choices (Texture Type, Pattern, Mode ...) list what each number means in their tooltip and stop at the last choice. Effects added before this update keep their modifier layout.
- Text Matrix: Rows reads "Rows (Auto)" while it is 0, which derives the rows from the plane and font.
- A Grease Pencil Mask no longer keeps rebuilding while you stay in Draw Mode. After each stroke the mask was redrawn at full quality and then, right away, at the lower Preview quality again, so the two passes alternated for as long as Draw Mode stayed on and the Rendered viewport never settled. The full-quality mask now stays until you draw another stroke.
- Fixed a Blender crash (access violation in `image_acquire_ibuf` during the Eevee viewport sync) that could happen in Material Preview right after inserting a keyframe or moving a layer with a Grease Pencil Mask or Shape Mask. Old mask buffers were deleted while a cached viewport shader still pointed at them; they are now emptied instead of deleted, and Blender discards them on the next save.
- Halftone: Color Mode and Use Source Color had no effect, so BW Light, BW Dark and a custom Ink Color all rendered the source colors. They now work, and files saved with the old Halftone are updated when opened.
- Slice Shift: every band moved by the same Shift, which only slid the whole image sideways and left Bands with no visible effect. Neighbouring bands now move in opposite directions; files saved with the old Slice Shift are updated when opened.
- Grain no longer writes negative colors in dark areas.
- Oil Paint and Edge Distance Mask build about five times faster the first time they are added to a file (2 s and 1.5 s before), with an identical result.
- Felt Fuzz: the Render Density slider ends at 400,000 strands instead of 3,000,000. Rendering needs about 1 GB per 100,000 strands, so the old slider end could exhaust memory; higher values can still be typed.
- Extrude: in Array mode, transparent areas rendered black in Cycles once the copies used up the transparent-bounce limit. The automatic limit raised at render time now counts every Array copy.
- Paper Shards: chips darker than about 40% luminance sank below the plane and disappeared. Luminance Lift now raises chips from the plane (light ones for positive values, dark ones for negative values) and never pushes them under it. Files saved with the old Paper Shards are updated when opened.
- Paper Shards and Fiber Tufts: near the edge of a cutout, chips and fibers landed on transparent pixels (and rendered black) while opaque pixels next to them stayed empty. Each chip and fiber is now tested against the exact image alpha, and files saved with the old versions are updated when opened.
- Crosshatch: line edges are smoothed over one source pixel, which removes the jagged edges and moiré, and diagonal hatches now use the same spacing and width as the straight ones. Files saved with the old Crosshatch are updated when opened.
- Apply Effects has more options. **Engine**: EEVEE (new, the default) renders the plane alone through a camera fitted to it, pixel for pixel, and is the fastest on a GPU; Cycles bakes the material and works without a GPU. **Frames**: Current Frame, Scene Range or a new **Custom Range** (Start and End), with a **Step** that bakes one frame every N and holds each image for N frames. **Resolution** bakes smaller images (percentage of the layer's image) and **Samples** smooths noisy effects. The dialog shows the number of frames, the image size and an estimated time, which adapts to the computer after the first run, and the report says how long it took. Workbench is not offered: it does not run the image effects.
- Apply Effects with Cycles is faster: each frame is one bake instead of two (colour and alpha come out of the same pass), and the image is baked as one tile instead of 2048 px tiles. A single 4000 × 6000 frame with a Grease Pencil mask takes about 25 s instead of 39 s on 4 CPU threads, and 10 frames at 1080p about 8.8 s instead of 11.6 s. Half-transparent pixels also keep their colour: before, soft edges and semi-transparent areas were baked darker.
- Apply Effects follows an animated Grease Pencil mask frame by frame, and finds the size of image sequences that the viewport has not drawn yet.
- Imported planes and Multiplane layers are always generated in front of the scene camera. Before, they were placed at the 3D cursor along the world axis, so with a camera raised or lowered from height 0 (or rotated, or parented) they ended up off-frame. Now each layer is centred on the camera frame (lens shift included), faces the camera and steps away from it along its view axis; the 3D cursor only sets the depth of the first layer. Without a camera nothing changes.
- **Fit** has modes: **Fit Inside** (the old behavior), **Fill Frame**, **Match Width**, **Match Height** and **Stretch** (width and height separately, changing the proportions). Pick one from the arrow next to the Fit button or in the redo panel; the last mode is remembered and also used by Fit to Camera during import (Fit Mode next to it). Fit now also centers the layer in the camera frame and turns it to face the camera, keeping its depth (**Center in Camera**, on by default). The frame is measured at the layer's depth along the camera's view axis, so perspective and orthographic cameras give the same framing even for layers that were off-axis or tilted.
- X and Delete remove a Frame By Plane layer and its plane in one step. Blender's own delete removed only the rig, so the plane stayed visible for a moment until the cleanup removed it. X still asks for confirmation, ordinary objects in the same selection are deleted as usual, and the shortcut can be turned off in the add-on Preferences (X · Delete).

## [8.0.1] - Unreleased

### New effects

- **Frame Stack** (Mesh, for image sequences and videos): turns time into a solid. Earlier frames are stacked in depth behind the plane, one slice per frame, with per-slice offset, depth, rotation, twist and scale. **Follow Playback** keeps the newest frame on the plane and the past trailing behind; **Fixed Range** stacks a chosen range and its Start Frame can be animated to scroll the solid through time. Opacity offers the front/back threshold (faint front slices), **Depth Fade**, a **Luminance Key** that hides dark or bright areas without a separate mask video, and **Glow**, an additive mode that needs no sorting. An optional **Outline** draws the volume edges. The plane keeps full resolution; the size of the earlier slices (Detail) is set separately for viewport, playback and render. Cycles automatically gets enough transparent bounces for the slices. Concept inspired by "Video Frame Stack" by hipofizus.

- **Knit & Crochet** (Mesh, for images, sequences and videos): rebuilds the image as yarn. **Knit** makes stockinette V stitches in columns, each row tucked under the next; **Crochet** makes single-crochet stitches (a head over two posts) in brick-offset rows. Every stitch takes its colour from the image, transparent areas stay empty, and sequences and videos stay animated. Thickness, plies and twist shape the yarn; Fuzz adds a woolly sheen; Color Variation and Hand-made add irregularity; Self Light keeps the yarn readable in unlit scenes. Stitch count is set separately for viewport, playback and render.

- **Riso Print** (Image, Pixel / Print menu): reprints the image with two or three spot inks on colored paper, like a risograph. Each ink takes its share of the color, drifts slightly out of register, and can turn into rotated halftone dots with mottled ink grain. Inks, paper, misregistration, dot size, grain and seed are editable, with presets for Pink & Blue, Three Drum and Green & Orange.

- **Oil Paint** (Image, Edges menu): an anisotropic Kuwahara filter. Color flattens into brush-stroke patches that follow the image's edges while contours stay sharp. Radius sets the stroke size, Anisotropy stretches strokes along edges (0 is the classic round filter) and Sharpness decides how crisp the stroke borders are. Transparent pixels never darken the paint.

- **Edge Distance Mask** (Mask, Nodes menu): a mask that ramps from the artwork's transparent edge inward over a set distance, for glowing borders, inner strokes and grow-in reveals (animate Threshold). Invert keeps the band along the edge. With Image Border on, the picture's own border counts as an edge, so fully opaque images get a frame-shaped falloff.

### Plane creation

- **Fewer popups.** Single Plane (images, sequences and videos) and Multiplane show their settings in the file browser sidebar instead of a dialog after the file browser. Color, Gradient, Holdout, Color Plane from Hex and Grease Pencil planes are created at once and adjusted in Blender's Adjust Last Operation panel. Only drag and drop still opens a popup.
- The settings follow Blender's own layout: collapsible Plane and Camera Settings, a compact Playback row and Playback and color preset dropdowns, two-row presets with Dimensions, and an icon-only Orientation. The orientation Swap button is gone.
- In the plane settings, **Set Scene In/Out from Media** is labeled **Set Scene Length from Media**.

### Fixes

- Image Projector: the projection was blurred by default because the light Radius also set the image size. The image size now follows the Cone Angle and Image Zoom only, Radius starts at 0 (labeled Softness) and the whole image fits inside the cone instead of losing its corners.
- Image Projector: image sequences numbered from anything other than 1 (for example 0101) projected nothing, and sequences got the wrong aspect ratio.
- Project Selected FBP Layer now follows the layer's timing (holds, loops) instead of freezing it on the current frame.
- Picking a movie as Projector Media now plays all of its frames; an image used by another plane is no longer renamed or turned into a sequence.
- Projector panel in Blender's layout: labels on the left, Focus in a collapsible section, and the Cycles note appears only when another render engine is active.

## [8.0.0] - Unreleased

Frame By Plane 8 LTS. Includes every 7.5.x change below.

### New

- Grease Pencil Mask: **Edit** / **Done** in the effect header to draw the mask again, and an eye to show or hide its strokes (hidden by default, stays visible once turned on). A new mask covers the shot from frame 1, wherever it is created.
- **Split into Multiple Planes** in the frame list and in right-click → Frame By Plane → Layer: one plane per frame, keeping position and effects.
- A translucent **SOLO** badge at the top center of the Viewport while layer Solo or the Z pie's Solo Selection is on; Hide Overlays hides it.
- Redesigned Live Tutorial with a Frame by Frame guide: each guide has its own color, readable icons and key caps, a HOW path for every action and a card that fits its text.
- Grease Pencil Mask panel: eye, Opacity and Invert on one row; Blur and Expand each have a checkbox that turns its slider on; Edit and Visibility move into a closed Grease Pencil Settings section.

### Fixes

- Grease Pencil Mask stayed misaligned or empty on planes with Crop applied; the mask is now rasterized over the uncropped image rectangle that the plane UVs use.
- A thin unmasked line no longer shows along the image edge when a Grease Pencil Mask stroke runs past it.
- Ctrl+Z after drawing in a new Grease Pencil Mask removed the effect; pie menu effect and mask buttons now push their own undo step.
- Ctrl+Z while drawing in a Grease Pencil Mask could crash Blender: cached drawing references are now dropped on Undo and Redo.
- Editing a mask on a later frame no longer adds an empty key that hid the mask.
- Grease Pencil Mask rasterization is many times faster with identical output.
- Dropping media in the Viewport opens the Import with Frame By Plane window again; it failed with an error after the 8.0 merge.
- In Draw Mode with Close Gap (or Fill in Both mode), existing strokes were closed and refilled when they came into view: scrubbing onto the first keyframe, switching from an empty layer, or moving or pasting a keyframe onto the playhead. Only new strokes change now.
- The Draw Mode color sync does about an eighth of the work per update on long animations.
- An open tutorial card no longer redraws the Viewport twice a second while nothing changes.

## [7.5.4] - Unreleased

Version bumped to 7.5.x (7.5.0 was an internal test build).

### New

- In Draw Mode the Scrub Bar shows, snaps to and edits only the active layer's keyframes; other modes still show every visible layer.
- The Viewport header has a **Return to Start** toggle next to the Scrub Bar pin. The Onion Skin button left the header; the Onion Skin settings stay in the Scrub Bar menu.
- **Set Scene In/Out from Media** (off by default) in the Add Plane dialog, the Multiplane dialog and the sidebar: after creating planes from an Image Sequence or a Video, the Scene Start and End cover their animation (one cycle, including Frame Hold). Still images never change the range.
- The Scrub Bar plays the audio under the playhead when **Audio Scrubbing** is on (Blender's own Timeline setting, now also a toggle in the Scrub Bar menu).
- Holding `<` (or Shift+,) in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer scrubs the playhead left and right from where it is, follows Shift Slowdown, and glides back to the start on release when Return to Start is on. Esc or right-click cancels.

### Fixes

- Holding `<` in the Timeline and other time editors no longer moves the playhead below frame 0 when **Allow Negative Frames** is off in Blender's Preferences.
- Strokes that never had a vertex color read as transparent black. Picking a Stroke or Fill color over one of those kept alpha 0, so nothing changed on screen; the first color picked over an unset one now gets full alpha.
- Leaving Edit Mode no longer turns the Draw and Vertex Paint colors into the selection's colors (often transparent black on uncolored strokes, which also made new fills invisible). Paint modes get back the colors they had before Edit Mode.
- Holding `<` past the end of the Scrub Bar and then moving away from it no longer snaps the playhead back toward the start.
- A click right after the return glide is hit-tested where the pointer really is, so drawing straight away is no longer taken as a Scrub Bar click.
- The return glide lands on the start frame even when it lies outside the scene or preview range.
- Older saved Mouse Magnet on/off and Strength values no longer shrink the Precise Range; Precise Range is also in the Scrub Bar menu under Scrub Speed.
- Editing a swatch can no longer move the open color picker onto another color group when two colors become equal.
- Swap in Edit Mode says why when nothing can be swapped.
- The Scrub Bar menu aligns its labels and is a little wider.
- The Scrub Bar no longer slides left and right toward the mouse. **Mouse Magnet** in Preferences is now **Precise Range**: the distance from the bar within which scrubbing with `<` follows the pointer exactly.
- The Strokes and Fills dropdowns drew an empty list in Blender 5.2 (the list used a layout type Blender no longer accepts); the color list shows again.
- A pinned Scrub Bar no longer redraws the viewport on every timer tick while the mouse rests in the 3D View; hover updates only redraw when the hovered key or bookmark changes. Timer events are no longer swallowed during a hold, and edge scrolling uses the remembered pointer position.
- Pressing Shift or Ctrl while holding `<` before moving no longer jumps the playhead.
- If the Viewport or object goes away during the return glide, the playhead still lands on the start frame.
- Stroke and Fill swatches live in separate lists, so a change on one side can never make an open color picker edit the other side.
- Swap skips strokes whose material draws only a line or only a fill, instead of painting them with an empty color, and no longer adds an empty Undo step when nothing is selected.
- The Edit Mode header no longer rescans the selection on every redraw before the first sync.
- Layers left locked by the removed Limited Loop guard in older files are unlocked on load.

### Apply Effects

- **Apply Effects** (Effects stack menu) bakes a layer's image effects with Cycles into PNG frames in `assets/baked/`, and the layer then plays them, so the result shows in Solid view too. The image effects are switched off, not removed, so the eye icons bring them back; mesh effects stay live. **Keep Original** puts the baked frames on a copy and hides the original instead.

### Languages

- The interface is translated into Italian, Spanish, French, German, Simplified Chinese and Japanese. **Preferences → Interface → Language** is Automatic by default (follows Blender's language); it can also be set to English or to one fixed language.

### Files and storage

- Effect presets are saved in the extension's user folder (`bpy.utils.extension_path_user`) instead of Blender's config folder or `~/.frame_by_plane`. Existing presets are copied over once; the old file is left in place.
- Generated media (PSD/Procreate layers, converted animated images, native sequence proxies, clipboard images) goes into an `assets` folder next to the saved `.blend`. Unsaved files still write next to the source media; the extension user folder is the last resort.
- Icons and the Geometry Nodes library are CC0-1.0; splash artwork is CC-BY-4.0 (see THIRD_PARTY_NOTICES.md).

### Release splash

- The release splash now opens after every installation of Frame By Plane: a fresh install, an update, or reinstalling the same version, from Blender Extensions or by drag and drop. Starting Blender again does not show it. **Show After Install / Update** in Preferences still turns it off.

### Grease Pencil

- Removed the Frame By Plane Grease Pencil effect list and its grouped effect picker (Reset, Move, Toggle, Repair Duplicates and the compatibility report). Grease Pencil drawings now use Blender's own Modifiers and Visual Effects panels; effects already added to a drawing stay on it as normal Blender effects.
- Removed **Draw on Canvas** (the Draw, Fill and Erase buttons next to a Drawing Plane), the **Ink Over Image** panel, **Create Missing / Current GP Drawings** and **Limited Loop Blocks**. Drawing Timing keeps **Plane → GP**, **GP → Plane**, Offset and Auto Sync.
- **Grease Pencil Drawing** in Shift+A is greyed out until a Frame By Plane plane is selected.
- In Edit Mode, selecting strokes with different colors shows every distinct Stroke and Fill color in the Tool Header (`Stroke colors ⇄ Fill colors`), up to 12 swatches; identical colors share one swatch. With more than 12, the larger side collapses into its own **Strokes** or **Fills** dropdown with a color list, **Replace All** and **Invert with Fill/Stroke**. Changing a swatch recolors only the selected strokes or fills that use that color.
- Only colors that are drawn count: if the selected strokes' material hides fills, the Fill side and the swap button disappear (and the other way round).
- **Swap Stroke / Fill** in Edit Mode now swaps each selected stroke's own colors, instead of painting every stroke with one color.
- Edit Mode's Tool Header has the **Material** selector (with Assign), so the material can be changed without leaving Edit Mode.

### Scrub Bar

- Holding **<** now follows the pointer exactly on the Scrub Bar and speeds up as the pointer moves away from it, up to **Far Speed** (Preferences, **Speed Ramp Distance**). Moving only across the bar no longer changes the frame.
- Fixed: after releasing **<** the playhead stayed on the scrubbed frame until the next key press. Blender events carry no timer handle, so the glide never ticked; Scrub Bar edge scrolling and the hover magnet were affected the same way.
- Releasing **<** snaps the playhead back to the frame where you started like a magnet: it accelerates, passes the start frame by a frame or two and settles on it (**Return to Start Frame**, on by default, with **Return Time** and **Bounce**). Any key or click during the glide lands on the start frame at once.
- The Scrub Bar menu in the Viewport header is split into collapsible sections (Scrub Bar, Return to Start, Scrub Speed, Onion Skin, Bookmarks, Preview Range). **Length** is now in the Scrub Bar section, goes down to 10% of the Viewport and updates the bar while it is shown.
- A quick tap of **<** no longer pins the Scrub Bar. Pin it from the Scrub Bar button or its menu in the Viewport header, or turn **Tap < Pins the Bar** back on in Preferences.

### Add Plane dialog

- **Single Plane**, **Video Plane**, **Color Plane**, **Gradient Plane** and **Holdout Plane** open one **Add Plane** dialog with the plane type in a dropdown at the top, so you can switch type without closing it. Settings are grouped into Animation, Plane and Material, Camera, and Placement sections.
- Adding a Single Plane no longer changes the scene resolution to the new image's aspect. Turn on **Fit Camera to New Plane** in the dialog to get the previous behavior.

## [8.0.0] — Prepared 2026-10-20

Includes 7.2.1, which was not published on its own.

### Effect stack performance

- Reordering an effect chain now writes the complete order once and rebuilds each material stage once, instead of rebuilding the stage for every one-step move. Adding effects to a populated stack is roughly twice as fast (16-effect stack: about 1.7 s → 0.8 s in total).
- Shader-stage order lookups scan each material once instead of recomputing node tokens two or three times per node.
- Mixed stacks (Image effects plus at least one Mesh effect) are about three times faster to edit: a 12-effect mixed stack drops from about 2.8 s to 0.95 s of total add time. The stack order is computed once per refresh, Mesh-effect modifiers are identified without re-reading node-group tags per registered effect, and composite stage materials only write socket values that actually changed (this also avoids needless material re-evaluation during playback).

### Compositor

- **F12 asks before rendering an out-of-date compositor.** When Use Compositor in Render is on and compositor changes are waiting for Refresh, F12 / Ctrl+F12 open a short warning with **Update** (refresh, then render), **Ignore** (render the previous setup) and **Cancel**. In every other case F12 renders exactly as before.
- **Opening a file no longer adds a compositor.** Every load gave each scene an empty "FBP Composite" compositor, and F12 then rendered through it even if the Frame By Plane compositor was never used. Files saved that way are cleaned up on load: an empty generated compositor is removed and the native render path comes back.
- **Compositor Off really turns it off.** The Compositor button only hid the panel, while the managed graph, its View Layers and Film Transparent stayed active and F12 still rendered through it. Off now puts back your own compositor, Use Compositing, Film Transparent and View Layer switches, removes the generated View Layers and stops live updates. The FBP nodes (including nodes you added) and the layer list are kept, and turning the compositor on again resumes the same setup.
- **Building the compositor no longer changes F12** until **Use Compositor in Render** is on. Generated View Layers used to render, and Render Managed Layers Only switched off your own View Layers, as soon as the setup was built. They now follow the render opt-in, which also switches them back immediately when it is turned off.
- The Compositor panel now starts with one **Compositor | Refresh | Live Update** row. Compositor turns the tools off as well as on, and Refresh rebuilds the setup; it is highlighted when changes are waiting or nothing has been built yet.
- **Live Update** is off by default: adding layers or effects or changing an effect type no longer rebuilds the compositor after every click. Effect values (mix, thresholds, colors) still update immediately. Turning Live Update on applies any waiting change, and enabling **Use Compositor in Render** brings a waiting setup up to date before rendering.
- The compositor **Color Grade** effect now changes the image. It used a Color Balance mode that ignores Temperature and Tint, and wrote the same value to both white points, which cancel out.
- A copied scene (Full or Linked Copy) no longer renders the original scene's layers into every managed compositor layer.
- With Live Update off, dragging an effect value after changing its type (or reordering) no longer writes into the old effect's node; it waits for Refresh like other structural edits.
- Grouping, ungrouping, moving and removing compositor layers, reordering compositor effects and assigning groups now follow Live Update / Refresh, instead of always rebuilding immediately (and raising an error, for example when the last layer of a folder was removed).
- **Share Unassigned Groups**, **Render Managed Layers Only** and View Layer names now mark the compositor for Refresh when changed.
- With **Render Managed Layers Only** off, turning a native View Layer's render switch on or off is no longer undone by the next compositor sync.
- **Restore Native Compositor** asks for confirmation, because it also deletes the editable Effects & Masks group.
- The compositor no longer re-tags its tree on every scene update while the render opt-in is active, and two layer-remap dropdowns can no longer show garbled names.

### Import

- **Drag and drop shows the import options.** Dropping images, a sequence or a video now always opens the Import with Frame By Plane dialog: Auto / Single Plane / Multiplane, Dropped Media or Parent Folder, the plane settings (Frame Hold, loop, orientation, Shadeless, alpha crop) and a **Camera** choice: **Keep Camera**, **Match Aspect** (change the existing camera's output aspect to the media) or **New Camera**, plus Fit to Camera and, for Multiplane, Layer Spacing. Single Plane and Multiplane now follow the same camera choice; before, Single Plane could only adapt an existing camera and Multiplane always created a new one.

### Tutorial

- The tutorial card is about half the size, follows Blender's Resolution Scale and display density (it ignored scales below 1.0 and was too small on high-density displays), can be **dragged by its title bar** anywhere in the viewport and **collapsed** to the title bar alone, which still shows the current step.

### On-plane controls

- **Gradient Mask**, **Gradient Light** and **Tilt-Shift** handles now line up with the effect on non-square images. The blue and orange bars sat along the UV direction, so on a 16:9 image the visible transition ran at a different angle than the bars. Existing projects render exactly as before; only the handle positions are corrected.
- **Radial Gradient Mask** has its own handles: the yellow handle is the circle centre (drag to move, rotate to turn the handles), blue marks the inner radius where the mask is fully opaque and orange the outer radius where it reaches zero. The radial gradient is now a true circle on non-square images instead of an ellipse stretched to the image proportions (the shorter side keeps its size).
- Touching a **Gradient Light** handle no longer resets **Shadow Position** to zero.
- **Wave Mask** and **Voronoi Mask** get an on-plane arrow to rotate the pattern.

### Lattice (Deform Plane)

- **Poses**: one-click deformations — Sway, Arch, Squash / Stretch, Taper, Shear, Bulge / Pinch, Wave, Flag and Curl — each added as a slider that can be keyframed. Sliders mix freely and go from -1 to 1, so Squash becomes Stretch and Sway bends either way. **Custom** adds an empty pose and opens the cage to shape it; the pose is shown alone until **Back to Plane**.
- Presets land exactly on the cage surface (the B-spline cage no longer softens them depending on the grid density), and a preset that needs more control points refines the cage automatically.
- Changing the **Cage Grid** keeps the current shape, the poses and their animation instead of resetting the cage. Reset and Camera Flatten rewrite only the rest cage; poses keep their deformation on top of it.
- Fixed: refitting the cage after a grid change used the deformed plane's bounds, so the cage grew by the amount of the current deformation.

### Cleanup

- Removed about 700 lines of code that nothing used: 31 helper functions (diagnostic snapshots, legacy timing probes, layer sorting and report helpers), two dead constants and three unused imports. The static orphan audit now lists only two Scrub Bar helpers, which are left as they are.

### Fixes

- Holding `<` past the end of the Scrub Bar and then moving away from it no longer snaps the playhead back toward the start.
- A click right after the return glide is hit-tested where the pointer really is, so drawing straight away is no longer taken as a Scrub Bar click.
- The return glide lands on the start frame even when it lies outside the scene or preview range.
- Older saved Mouse Magnet on/off and Strength values no longer shrink the Precise Range; Precise Range is also in the Scrub Bar menu under Scrub Speed.
- Editing a swatch can no longer move the open color picker onto another color group when two colors become equal.
- Swap in Edit Mode says why when nothing can be swapped.
- The Scrub Bar menu aligns its labels and is a little wider.
- Masks that sample the layer UV (Luma/Alpha Matte, Gradient, Noise, Wave, Voronoi, Channel, Color and Imported masks) no longer lose their UV input after a UV effect is moved or the stack is sorted. They previously appeared frozen until another rebuild.
- Removing a duplicated (multi-instance) effect now also removes its per-instance viewport and render visibility data instead of leaving it on the layer.
- **Clear Effect Stack** and **Remove Selected Effects** now update the saved effect-stack data, so removed effects (and their group membership) no longer remain as hidden records in the .blend file.
- **Copy / Paste Effect Stack** now pastes an exact copy: duplicated effects keep every instance with its own settings, and the visible stack order and effect groups are preserved. Previously only one instance per effect was pasted, with the active instance's values, and the order could change the look of the result.
- **Effect Stack Presets** now restore the saved stack order. Existing presets benefit too, because the order was already stored in them.
- Copying a stack or saving a preset no longer changes the source layer: duplicated effects were silently added to the group of their first instance.
- **Hide in Render** now works for every Image effect. The render only applied it to animated or Evolve effects, so other effects hidden for the render still appeared in F12 output. Mesh-effect render quality settings are now applied to every Mesh effect for the same reason.
- Toggling render visibility for a duplicated effect with several layers selected now reaches every instance.
- In stacks that mix Image and Mesh effects, hiding an effect, Solo, duplicating an instance and removing an instance are now reflected in the final result and in what Mesh effects read. Previously the change only appeared after another edit.
- Removing an effect instance that a local mask was attached to now returns the mask to the layer cleanly; Project Health no longer reports a missing receiver.
- Hiding a global (Layer) mask, in the viewport or for the render, no longer makes a semi-transparent layer more transparent. The hidden mask still multiplied the layer alpha once more (50 % alpha rendered at 25 %).
- Adding an effect while an effect group (or one of its members) is selected now places the new effect inside that group. It was added to the top of the stack while joining the group, so the group also swallowed every row in between.
- Switching an effect to another variant of its family (for example Pixelate → Hex Pixelate) keeps its place in the stack instead of moving it to the bottom. With two variants of one family on a layer (for example Swirl and Bulge Pinch), the switch now replaces the effect you clicked instead of the first one in the family. On a duplicated effect it replaces only the selected copy (the other copies and their settings stay), and a local mask attached to that copy moves to the new variant.
- **Paste Effect Stack** and **Effect Stack Presets** keep local masks on the right duplicated effect, rebuild mask combinations in stack order, and no longer add ungrouped duplicated effects to a group. In Merge mode, masks attached to a replaced effect return to the layer instead of pointing at nothing.
- Adding or removing an effect (including removing the last one) now updates the saved effect-stack data immediately.
- Removing an Image effect that had a local mask no longer disconnects the UV input of the effect above it (for example Swirl above a masked Wave Warp), which made the layer render wrong until the next edit.
- Re-adding an effect that is already on the layer no longer moves it, or its other copies, into the selected group. The same cause briefly grouped pasted copies.
- After a variant switch, a local mask on a duplicable effect follows the new variant's exact copy, so removing that copy returns the mask to the layer.
- **Duplicate** places the copy directly above the original effect, and a copy of a group member joins that group. The copy was listed at the bottom of the stack, although it was evaluated above the original, and the next reorder moved it to the bottom for real.

## [7.2.1] — Prepared 2026-09-07 (released as part of 8.0.0)

- Added paired Gap Off/On icons with separate grouping and explicit, idempotent choices.
- Replaced both Gap assets with the final high-contrast artwork supplied on September 7.
- Separated the GP color pair from Pin Mode and restored the Swap Colors button background in Draw, Vertex Paint and Edit modes.
- Placed Scrub Bar controls first in the centered Viewport lane across all six GP modes without copying Blender's header source.
- Fixed explicit Gap Off for mixed open/closed Edit selections; preserved Draw-only G toggle and Undo handling.

## [7.2.0] — 2026-09-05

### Stable release polish

- Integrated the final original 7.2 artwork with unchanged splash buttons.
- Deferred automatic What's New until Preferences is closed or left, preserving pending notices across add-on reloads.
- Avoided a redundant splash image decode on first load while refreshing existing images after updates.
- Added strict runtime-only package inventory and source/wheel/license checks to both build scripts.
- Extended exclusions for bytecode, temporary work directories and Blender backups; retained saved-project compatibility.

### Grease Pencil color workflow

- Added independent Stroke and Fill RGBA selectors to Draw, Vertex Paint and Edit modes, with native Stroke, Fill and Both behavior.
- Added compact mixed-color selection swatches, separate point/fill edits, `X` swap and continuous Stroke-only `Shift+X` sampling.
- Added Close Gap in the native Tool Header and a Draw-only `G` shortcut that preserves Edit Mode Grab.
- Added dedicated Undo steps and post-Undo Draw tracking recovery for swaps, sampling, Close Gap, point colors, fill colors and new Both-mode strokes.

### UI and rendering

- Added an unparented Object Data Properties image panel plus shared Tool/N-Panel roots for Layers, Grease Pencil and Layer Settings.
- Made the managed compositor explicitly opt-in for renders while preserving previous native render and artist-graph state.
- Retained the 7.1.19 camera format, linked pixel, effect-list, Scrub Bar, timeline synchronization and template/import stability work.

### Validation

- Added a focused Blender 5.2 feature gate for dual colors, Close Gap, Edit/paint Undo, compositor opt-in, Object Data placement and three-cycle lifecycle cleanup.
- Updated the five-platform GitHub Actions gate and installed-package checks for 7.2.0.

## [7.1.19] — 2026-08-10

### Stability and compatibility

- Migrated legacy White Scrub Bar bookmark metadata to adaptive None and legacy Blue metadata to Cyan.
- Kept hexadecimal Color Plane creation under More... while removing the two obsolete folder-import entries from the Shift+A menu.
- Added repository checks that reject drift between the manifest, package builder, Blender Extensions publisher, release notes and native release gate.
- Removed proven orphan code and unused imports while retaining the frozen 7.1.x identifiers and saved-data contracts.
- Fixed the canonical Felt Fuzz socket contract and moved its Alpha Mask upgrade out of per-instance creation.
- Cleared Grease Pencil raster-mask buffers during the normal runtime-cache lifecycle.
- Made import entry points tolerate stale `Scene` RNA wrappers left by New/Open/Reload instead of leaking a `ReferenceError`.

### UX and UI

- Replaced fixed White with adaptive None (`SNAP_FACE`), removed Blue, and matched Grey to Blender's `STRIP_COLOR_09` swatch.
- Simplified the Scrub Bar popover by removing Interaction Info, Add Bookmark and the transparent-viewport explanatory label.
- Reordered the Scrub Bar context menu to Add Bookmark, Select/Deselect All, active Keyframe Type, Mirror, Duplicate (Shift+D) and Delete.
- Kept Blender's native Viewport header draw untouched and verified seven repeated 2D Animation/Storyboarding template changes without a collapsed header.
- Rebuilt the Grease Pencil Effect Stack as a selectable list with add, remove, reorder and reset actions, matching the image-plane Effects workflow.
- Replaced the long native Grease Pencil effect grid with a grouped add menu: Stylize, Light & Edge, Warp, Stroke, Motion & Build, Utility and Surface.
- Expanded native Grease Pencil controls for Rim, Shadow, Blur, Glow and Outline, including quality, Wave/Object shadow modes, Depth of Field, Glow blend controls and Outline material/target settings.
- Fixed the Geometry Nodes icon in the expanded Grease Pencil Compatibility Matrix for Blender 5.2.
- Fixed Glow defaults to use Blender 5.2's actual `opacity` and `size` properties instead of ignored compatibility names.
- Backported the compact playback controls from Blender PR 162412 to Blender 5.2, with configurable endpoint, keyframe and delta jumps.
- Added time synchronization popovers to Timeline, Dope Sheet, Graph Editor, NLA and Sequencer plus bidirectional Scene Strip frame synchronization without forcing an editor to change Scene.

### Release engineering

- Declared and built five platform-specific packages for Windows x64/ARM64, macOS Intel/Apple Silicon and Linux x64.
- Kept package metadata deterministic and expanded release validation for the macOS Intel archive.
- Added a reusable static orphan-code audit and an isolated 133-effect Blender audit matrix.
- Hardened long-path rename recovery so manifests do not exceed Windows `MAX_PATH` during rollback-safe imports.

## [7.1.18] — 2026-08-01

### Stability

- Fixed persistent identity for Blender 5.2 native Grease Pencil Shader Effects and modifiers.
- Prevented repeated add actions from creating unmanaged duplicates.
- Restored native Grease Pencil effect removal, reordering, reset, duplicate repair and open-state persistence.
- Fixed Compositor Safe Repair snapshots for Blender 5.2 color, vector and rotation socket values.

### UX and UI

- Added Expand All and Collapse All actions to the Grease Pencil Effect Stack.
- Fixed Bookmark Color Tag swatches so White, Grey, Yellow, Red, Orange, Green, Blue, Magenta and Purple match their displayed names.
- Kept inline effect sections open or closed across redraws and file saves.
- Improved release documentation, search-oriented project wording and Blender 5.2 troubleshooting.

### Validation

- Passed the complete Blender 5.2.0 background regression suite.
- Passed the interactive 300-redraw sidebar stress suite and Preferences reload test.
- Validated all five declared-platform packages with Blender's native extension validator.
- Normalized release ZIP metadata so repeated builds produce identical SHA-256 hashes.

## [7.1.17] — 2026-08-01

- Added alphabetic Scrub Bar bookmarks, native color tags and improved bookmark interactions.
- Added bookmark appearance controls and Preview Range activation protection.
- Exposed native Grease Pencil Onion Skin controls in the Viewport popover.

## [6.1.0] — 2026-06-26

### Stable native workflow

- Promoted the 6.1 branch to **6.1 LTS**.
- Consolidated image and sequence playback around Blender’s native image-texture backend.
- Improved reliability for alpha, timing, loop modes, layer selection and project reopening.
- Refined single-plane, folder and multiplane imports.

### Effects and compositing

- Expanded and normalized the built-in registry to **62 effects**.
- Improved distortion, blur, color, stylization, masking and utility effect families.
- Refined alpha-aware masks, layer blend modes and effect ordering.
- Improved geometry-based cutout and thickness workflows.

### Interface and workflow

- Polished Layer List, Effects, Project, Camera, Render and Developer sections.
- Added clearer tooltips, diagnostics and copyable error reporting.
- Improved controls for selection, visibility, folders, blend modes and linked effect controllers.

### Reliability and performance

- Added autonomous developer tests and stricter release-gate checks.
- Improved save/reopen, undo/redo and Eevee/Cycles regression coverage.
- Removed obsolete code, redundant assets and orphaned release files.
- Reduced download size with platform-specific packages containing only compatible Python wheels.

### Distribution

- Added dedicated packages for Windows x64, Windows ARM64, macOS x64, macOS ARM64 and Linux x64.
- Kept an optional universal package containing dependencies for every supported platform.

## [6.0.0] — 2026-06-24

- Established the 6.0 generation with expanded effects, layered imports, masks, blend modes, cutout tools, camera workflows and developer diagnostics.
