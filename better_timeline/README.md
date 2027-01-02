# Better Timeline

Timeline tools for every Blender project, split out of Frame By Plane 10.

* **Scrub Bar**: hold `<` over the 3D Viewport and move the mouse to scrub; release to glide
  back to the frame you started from. The button in the Viewport header pins the bar. It
  shows Grease Pencil keys (copy, paste, duplicate, move, mirror, key type), Onion Skin range
  handles, bookmarks (`A`) and the Preview Range. Hold `<` in the Timeline, Dope Sheet, Graph
  Editor, NLA or Sequencer for a plain hold-to-scrub.
* **Link Timelines** (chain icon in every time editor header): the same frame sits at the same
  screen position in the Timeline, Dope Sheet, Graph Editor, NLA and Sequencer, and a Timeline
  showing a Scene used as a Sequencer clip lines up under that clip.
* **Playback buttons**: choose which jump buttons and Play Reverse the time editor headers show
  (bottom of the Playback popover), plus "current frame" buttons beside Start/End.
* **Insert / Remove Frames** (Key menu of the Dope Sheet and Graph Editor, View menu of the
  Timeline, right-click menu, under *Time*): makes room after the current frame, or takes frames
  out, moving every key, Grease Pencil frame and marker after it, and the scene end with them.
  A drawing on the removed frames that was still shown after them stays, from the first frame left.
  Only Selected when the Dope Sheet shows only the selected objects.
* **Retime Range** (same menus): stretches or squeezes the animation between two frames to a new
  length (preview range or scene range by default); what follows moves with it.
* **Apply Stepped** (Graph Editor, Modifiers tab and Channel menu): turns a Stepped modifier into
  constant keys, with the curve unchanged.

Blender 5.2 and 5.3. Interface in English, Italian, Spanish, French, German, Japanese and
Simplified Chinese (from Blender's language setting).

Insert/Remove Frames and Retime Range follow ideas from open-source add-ons:
[Frameshift](https://github.com/rmp135/frameshift), GP Toolbox by Samuel Bernou and
[Scene Retimer](https://github.com/OEBS-OVER-ENGINEERED-BLENDER-SOLUTIONS/Scene-Retimer)
(GPL-3.0-or-later). No code was copied from them.

## Coming from Frame By Plane

Frame By Plane 10 no longer has these tools. Enable Better Timeline while Frame By Plane is
enabled and it copies your Scrub Bar and playback button settings once. Bookmarks saved in
your `.blend` files keep working.

## Development

`_shared/` is a generated copy of the repository's `shared/` folder: edit `shared/`, then run
`python tools/sync_shared.py`. Tests (Better Timeline installed as an extension):

```bash
blender -b --factory-startup --python-exit-code 1 --python better_timeline/tests/background_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --gpu-backend opengl \
    --python better_timeline/tests/interactive_regression.py
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup --python-exit-code 1 \
    --python better_timeline/tests/timeline_link_regression.py
```
