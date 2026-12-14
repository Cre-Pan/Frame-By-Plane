# Procreate Dreams (.drm) and Frame By Plane

Status: **research**. Frame By Plane recognises a `.drm` movie
(`frame_by_plane/procreate_dreams_probe.py`) but cannot import its tracks,
keyframes, masks or opacity yet. This page records what is known about the
format, the export path that works today, and the sample files needed to go
further.

## Export from Procreate Dreams today

The most faithful path is one transparent PNG sequence per track, imported as
a folder:

1. In Dreams, open the movie settings and make the stage background
   **transparent**. PNG sequences keep the alpha channel; MP4 does not.
2. Turn off every track except the one to export (or every group except
   one). A track that is a clipping mask, alpha mask or luminance mask must be
   exported **together with the track it masks**, because the mask result
   only exists once both are composited.
3. *Share > Advanced export > Frames as images*, format **PNG**, at the full
   movie size and frame rate. Keep the whole movie range, even if the track
   is empty at the start: every folder then starts on frame 1 and stays in sync.
4. Rename the exported folder after the track and prefix a number to keep the
   order (`01_background`, `02_character`, `03_fx`). A folder or file whose
   name starts with `_` is skipped.
5. Put all track folders in one root folder and use
   **Frame By Plane > Import Folder** on it. Each folder becomes a plane with
   its image sequence; set the depth of each plane for parallax.
6. Export the audio separately from Dreams (*Advanced export*, video with
   Linear PCM audio, or the original audio file) and add it to the VSE.

What this keeps: drawings, timing, motion and opacity **baked into the
pixels**, blend modes only as the final look. What it loses: editable
keyframes, editable opacity and transforms, live blend modes between tracks.
To animate in Blender instead, export a track without its Dreams motion
(remove or disable the keyframes in a duplicate of the movie) and animate the
plane in Blender.

## What is inside a .drm

Observed on a Dreams 2.x movie (container version 2, 38.8 MB):

| Part | Finding |
| --- | --- |
| Signature | ASCII `Valkyrie` + `u32 version = 2` at offset 0, repeated in a second superblock at 4096 |
| Pages | The file is a sequence of 64 KB segments, each starting with the signature |
| Segment header | Bytes 0x14-0x27: three `u16` counters, three `u16` table offsets, two `u16` free-space offsets, `0xFFFF` (slotted-page layout: keys from the start, values from the end) |
| Keys | Binary, about 9-16 bytes: a type byte (`0x0b`, `0x0f`, `0xb0`, `0xc3`, `0xc7`, `0xcf`, ...) followed by big-endian object ids. Copy-on-write B-tree style |
| Pixels | Apple `COMPRESSION_LZ4` frames: `bv41` + `u32 decoded` + `u32 encoded` + LZ4 block, closed by `bv4$`. Blocks may reference the previous block's 64 KB window. Tiles decode to 64 KB or 128 KB of RGBA |
| Timeline data | Records of little-endian doubles and packed integers (for example `0x5e` records holding small integers and fractions). No readable keys, track names or plist |
| Thumbnail | A 600x338 PNG, stored fragmented across pages (IDAT split), so it cannot be read contiguously |
| Audio / video | No MP4/MOV/CAF container found in the studied file |

The format is proprietary and changes with Dreams updates. An importer must
refuse unknown container versions instead of guessing.

## Sample files needed

Reverse engineering needs controlled pairs: the same movie saved twice with
**one** change. Please make them on the iPad, export each with
*Share > Procreate Dreams* (.drm), and name them as below.

1. `00_empty.drm`: new 1920x1080, 24 fps movie, nothing drawn.
2. `01_one_track.drm`: one drawing track, one frame, a red square.
3. `02_two_tracks.drm`: as 01 plus a second track with a blue circle.
4. `03_rename.drm`: as 02, second track renamed `ABCDEFG`.
5. `04_opacity_50.drm`: as 02, second track opacity 50%.
6. `05_blend_multiply.drm`: as 02, second track blend mode Multiply.
7. `06_clipping.drm`: as 02, second track set as Clipping Mask.
8. `07_hidden.drm`: as 02, second track hidden.
9. `08_move_key.drm`: as 02, second track with two position keyframes
   (frame 1 at the centre, frame 24 moved right).
10. `09_opacity_key.drm`: as 02, opacity keyframes 100% to 0% over 24 frames.
11. `10_flipbook_3.drm`: one flipbook track with three drawn frames.
12. `11_scene_2.drm`: as 02 with a second scene.
13. `12_audio.drm`: as 02 plus a short WAV on an audio track.

Then compare them:

```bash
python tools/dev/drm_probe.py inspect 02_two_tracks.drm --segments
python tools/dev/drm_probe.py diff 02_two_tracks.drm 04_opacity_50.drm
python tools/dev/drm_probe.py doubles 04_opacity_50.drm --segment N
```

## Possible import order

1. Raster: walk the B-tree to map tile keys to LZ4 values and rebuild each
   drawing (frames 01, 10).
2. Track list, order, visibility, opacity, blend mode (02-07): map to the
   existing Procreate layer model (`FBP_ProcreateLayer`), so the Multiplane
   generator, blend modes and clipping already in Frame By Plane are reused.
3. Keyframes (08, 09): map to Blender F-Curves on the plane rig.
4. Scenes and audio (11, 12): one Blender scene or one VSE strip each.
