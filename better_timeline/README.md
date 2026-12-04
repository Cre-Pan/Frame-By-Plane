# Better Timeline

Timeline tools for every Blender project, split out of Frame By Plane 9.1.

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
* **Apply Stepped** (Graph Editor, Modifiers tab and Channel menu): turns a Stepped modifier into
  constant keys, with the curve unchanged.

Blender 5.2 and 5.3. Interface in English, Italian, Spanish, French, German, Japanese and
Simplified Chinese (from Blender's language setting).

## Coming from Frame By Plane

Frame By Plane 9.1 no longer has these tools. Enable Better Timeline while Frame By Plane is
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
