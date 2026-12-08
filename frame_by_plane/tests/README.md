# Frame By Plane — Blender 5.3 regression runner

Use an official Blender **5.3.x Stable** executable. The launcher rejects other major/minor versions.

```bash
python tests/run_blender_lts.py --blender /path/to/blender --all
```

On Windows:

```powershell
py tests\run_blender_lts.py `
  --blender "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" `
  --all
```

Suites:

- `background`: complete register/unregister and in-place reload cycles, scheduler teardown, managed collection/Layer Tree lifecycle, Undo/Redo, native GP effect creation/removal, Generic Mesh ownership, compositor artist-node/link preservation, save/reopen and a tiny Workbench render.
- `interactive`: 300 View3D sidebar redraws with nested collections and a GP canvas, then update/reload while Preferences is open; What’s New must remain pending there and appear only after the Preferences window closes.

The focused 7.2 gate runs the dual Stroke/Fill, paint/edit Undo,
compositor opt-in, Object Data Properties and lifecycle regressions as separate
Blender processes:

```bash
python tests/run_7_2_feature_gate.py --blender /path/to/blender
```

## Undo with real input

`undo_interactive_regression.py` draws, drags and presses keys in the 3D
Viewport through the X server (XTest), then checks Ctrl+Z and Redo: Pen,
shape tools and Shape Gizmo, Quick Shape, plane groups, Tab, the layer
transform box and the main layer operators. It needs Linux and X11 (Xvfb
without a display) and the OpenGL backend:

```bash
xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \
    --gpu-backend opengl --python tests/undo_interactive_regression.py
```

`FBP_UNDO_CASES=pen,groups` runs only some cases. Blender exits with code 1
when a check fails.

## Result handling

The launcher does **not** trust Blender's process exit code alone. Blender can exit with code `0` even when one or more Python tests failed. The generated JSON report is parsed and the launcher returns failure unless both conditions are true:

1. Blender exited normally;
2. the suite report contains `"passed": true`.

Each run preserves:

- `stdout.log`;
- `stderr.log`;
- the temporary Blender user directory;
- test `.blend` files and renders;
- the suite JSON report.

Default timeouts are 15 minutes for background and 20 minutes for interactive tests. Override them with `--background-timeout` and `--interactive-timeout`.

On headless Linux, the interactive suite automatically uses `xvfb-run` when available. Without a display server or `xvfb-run`, it fails explicitly instead of hanging.

## Native release gate

The repository-level `Blender 5.3 native release gate` workflow runs the real Blender executable on Linux x64, macOS ARM64 and Windows ARM64/x64. It builds, validates, installs and smoke-tests the package matching each runner. Linux also runs this interactive suite through Xvfb and performs the package-only validation for the fifth macOS x64 ZIP, for which Blender's official 5.3.0 checksum list currently contains no Intel runtime image.

See `docs/BLENDER_5_2_RELEASE_GATE.md` for triggers, runner labels, checksum verification and the publication rule.

## Official `bpy 5.3` module

The background suite can also run without the Blender desktop executable when
the official Blender Foundation `bpy==5.3.0` wheel is installed in Python 3.13:

```bash
python tests/run_bpy_lts.py
```

This mode covers RNA registration, data operations, Grease Pencil backends,
Generic Mesh validation, Compositor contracts, save/reopen and background
rendering. It cannot replace the interactive suite for View3D redraw, detached
Preferences windows, splash focus or GPU/UI behavior.

## Shared Grease Pencil masks

`gp_mask_shared_regression.py` (also in the 7.2 feature gate) adds one
Grease Pencil Mask to two planes of different size and position and checks
that each raster has the strokes where they are in the scene, also after the
borrowing plane moves and after save and reopen; that Invert starts on; that
Imported Layer Mask lists the mask and can use it on a third layer; and that
the mask keys are listed for the Timeline:

```bash
blender --background --factory-startup --python tests/gp_mask_shared_regression.py
```
