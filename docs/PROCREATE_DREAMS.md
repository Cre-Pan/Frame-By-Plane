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

## Confirmed with a controlled sample (Dream_18, one imported 512x512 PNG)

Decoded pixel-perfect against the known source image (0 differing pixels):

- **Tiles:** each raster value is one Apple LZ4 stream that decodes to
  266,256 bytes = **258 x 258 RGBA8**, i.e. a **256 x 256 tile with a 1 px
  apron** on every side. Crop `(1, 1, 257, 257)`.
- **Pixel format:** RGBA, 8 bit, **premultiplied alpha** (a 50% cell
  `90 70 A5 80` is stored `48 38 52 80`).
- **Orientation:** rows are stored **bottom-up**; flip vertically.
- **Mipmaps:** besides the 4 full-resolution tiles of a 512 x 512 image, the
  value holds reduced levels (1/2, 1/8 and 1 px per 64 px cell): 19 tile
  streams in total. Only level 0 is needed for import.
- **Value framing:** each value in a page's data area is preceded by a 3-byte
  header: `u16 (compressed_length << 1 | 1)` and a type byte `0x02`.
- **Pages are versioned (copy-on-write):** inside each 64 KB segment, nodes
  start on 256-byte boundaries with `Valkyrie` + `u32 sequence`. Successive
  nodes in a segment are newer versions of the same page; the last one is
  current. Values are packed from the **end** of the segment downwards; the
  node header field at 0x20 is the number of value bytes in use.
- **Thumbnails:** 512 x 512 PNG previews composited over white, stored more
  than once (one per page version).
- **Undo labels:** localised action names appear as plain UTF-8 (for example
  `importa contenuto visivo`), so strings are length-prefixed, not absent.

Confirmed with a three-track flipbook sample (TX) and an empty movie (T0):

- **Track names are plain UTF-8**, prefixed by one byte `(byte_length - 1) * 2`
  (`Traccia 1 - BN`, `Traccia 2 - RGB e Altri`, `Traccia 3 - Opacità 50%`),
  inside per-track records. Undo labels are stored the same way
  (`rinomina traccia`, `opacità traccia`, `ColorDrop`, `aggiungi flip-book`).
- An empty movie has no LZ4 streams at all; every drawn frame adds tiles.
  ColorDrop fills are stored as ordinary tiles (solid `ff0000ff`, `123456ff`, ...).
- **Tile values are addressed by object id:** in the tile page, keys are
  `u16 object id` + `0x7f` (pixel data), followed by an array of `u16`
  offsets inside the 64 KB segment; the value starts 2 bytes before the
  `bv41` header (after the 3-byte length/type prefix). Each object also has
  properties `0x70` and `0x7c` (small tagged integers, one looks like the
  compressed size) stored in another page, plus 12-byte content ids that
  look like truncated UUIDs.

- **Stage size:** a value with tag byte `0x0e` followed by `u32 width`,
  `u32 height` (little-endian). A new movie stores `1080 x 1080`; in T4 the
  history keeps `1080 x 1080`, then `512 x 1080`, then `512 x 512` as the
  user typed the new size. Older versions stay in the file, so a reader must
  follow the current page version, not the first match.

Confirmed with P1-P4 (one dot per known tile, same movie):

- **Tiles are content-addressed.** Each tile object has three properties
  (key suffix byte): `0x70` = a 32-byte value (tag `0x40`) that is the
  **SHA-256 of the decompressed 258 x 258 tile**; `0x7c` = an `0x0e` integer
  equal to the compressed stream length + 1; `0x7f` = the LZ4 pixel stream
  (in a separate tile page, keyed `cf 00 00 00 00 <id hi> <id lo> 7f`).
  Verified on the P1 dot tile: SHA-256 `71c131ac...74a27654` matches.
- A **hash index** (keys `0x90` + first 12 bytes of the hash + `00`/`01`)
  maps each hash to an object reference (`0x0e`, value `(object_id << 4) | 7`)
  and to the last 20 bytes of the hash (tag `0x28`).
- The same tile keeps the same hash and records across P1-P4, so tile
  identity is stable between saves; position is therefore not in the tile
  itself but in the drawing object that references the hashes.
- **Leaf blocks are 128 bytes:** key suffixes from the start, one `u16`
  value offset per key right-aligned before an 8- or 16-byte trailer that
  holds the shared key prefix plus a `u16` (suffix length and flags). Value
  offsets point 2 bytes into the value inside the same 64 KB segment.

**Track opacity** is a little-endian `f64` in an `0x0e` value (12-byte slot:
tag, 8-byte double, 3 bytes padding), range 0-1. Every slider step is kept
as a new version, packed downwards, so the **lowest address is the current
value**. The slider moves in steps of 1/416: "10%" is stored as
`0.0985577` (41/416) and "100%" as `0.997596` (415/416), which is why an
exact `0.5` or `0.1` never appears. Confirmed with TX at 50%, 100% and 10%.

**Keyframes** (T - Posizione, transforms typed numerically): 52-byte
records with tag `0x5e`, then five little-endian `f64` and a footer
(`u32` flag 0/1, `u32` 2, 3 bytes). The first and third doubles are the
**time in frames** (12 fps: 12, 24, ...), the fifth is the **value**; the
second and fourth are usually 0 (probably handles). Values seen:
position in pixels (`512`, `-512`), scale as a factor (`1.0`, `2.0`),
rotation in **radians** (`1.5708` = 90 deg, `-3.1416` = 180 deg). Undo
labels name the channels: `sposta orizzontalmente`, `sposta verticalmente`,
`ridimensiona X`, `ridimensiona Y`, `ruota`, `ritemporizza fotogrammi chiave`.
Every edit leaves an older copy, so the current curve has to be read through
the index, not by scanning.

**Index structure (in progress, `tools/dev/drm_valkyrie.py`):**

- Keys are always 16 bytes; the first byte is the table: `0x90` hash index,
  `0xb0` object properties, `0xc0`/`0xc1`/`0xc2`/`0xc7` scene objects
  (`0xc7` = drawings), `0xcb`/`0xcf` pixel streams.
- A 128-byte **leaf block** ends with the shared key prefix and a `u16`
  whose top 4 bits are the prefix length and low 12 bits are `4 * n`
  (n = entries); internal blocks have the low bits `4 * n + 1`. Leaves hold
  n key suffixes (16 - prefix bytes each) from the start and n `u16` value
  offsets right-aligned before the trailer.
- The superblock (offset 0 and 4096) holds the tree roots as
  `(logical segment, block)` plus the root key range; physical segment =
  logical + 5 in the samples. Internal child pointers are not decoded yet.
- **Drawings** (`0xc7` keys, object id in bytes 5-6, `0x6f` tag) store
  32-byte cell records: a `u16` reference `(tile_object << 4) | 7`, then
  a 4-byte **bounding box inside the tile** (0-255, bottom-up). The hash
  index maps each tile SHA-256 to the same reference.
- **Drawing coordinates** are pixels with the origin at the stage's
  bottom-left and **y up**: P2's two dots give bounds `(15, 7)-(503, 497)`;
  P3's dot above the frame extends them to `(15, 7)-(536, 533)`. Tile
  `(i, j)` covers `[256 i, 256 (i+1))`; the dot at the stage's top-left is
  tile `(0, 1)` with local rows 226-241 bottom-up, matching the pixels.
- A per-drawing `0x0e` pair stores the minimum occupied tile with an offset
  of 15 (`(15, 16)` for P1's single tile `(0, 1)`, `(15, 15)` once tile
  `(1, 0)` is added).

Still open: the keys that map each tile to its position, mip level and
drawing. In this sample the position was recovered by matching content.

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

## Tree traversal and drawing reconstruction (Q2)

- Superblock trees point at a node-header block; the newest header (by seq) with that block number is the root page. The header's first field is the page's root block; internal child values are offsets in 64-byte units inside the same segment.
- Values are stored right-aligned before the trailer in reverse key order.
- Top-level pages can be index pages whose values are `u32 segment, u16 header block, u16 flag`, pointing at further pages.
- The current scene page (c0/c1/c2/c7 keys) is the newest header whose tree holds `0xc7` keys.
- Drawing cells: `0xc7` key bytes 9..15 = `level<<52 | morton_index<<4`. Level 6 is full resolution (a quadtree pyramid down to level 0). Cell value `u16 ref` = `(id<<4)|7` and resolves through the `0x90` hash index (`…000001` → `0x0e u32 ref`) to the SHA-256 prefix of the decompressed tile.
- Orientation (confirmed by the user on Q2): tile rows are stored bottom-up and morton y grows upward; x = morton x, no mirroring. About 20 of 361 Q2 tiles are split across several values and are not stitched yet. Q2 reconstructs correctly apart from tiles whose stream is not found (`tools/dev/drm_render2.py`).
- Tile streams are chunked values: key `cf <id:6> 7f 00 … <byte offset:u64>` with chunks at offsets 0, 4096, 8192…; a value is `u16 ((len-1)<<1|1)` followed by `len` bytes, and chunk 0 starts with a `0x02` codec tag before the `bv41` frames. A tile's id is `cell ref >> 4`. When a chunk has several versions, the one whose decoded tile matches the SHA-256 in the `0x90` index wins (`tools/dev/drm_tiles3.py`). On Q2 this resolves 768 of 782 tiles; 3 of 361 full-resolution cells remain.
