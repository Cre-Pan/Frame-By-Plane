"""Profile Frame By Plane hot paths on a realistic scene in real Blender.

Builds a project with many image-sequence layers, some geometry and shader
effects, then runs cProfile over playback frame changes, depsgraph updates
and the layer/effect list refreshes, and prints the heaviest add-on
functions. Nothing is asserted: this is a measuring tool for the 10.1
optimization work, run on CI because the numbers come from real Blender.

    blender -b --factory-startup --python-exit-code 1 \
        --python tools/profile_hot_paths.py -- [--layers 60] [--frames 120]
"""

import cProfile
import importlib
import io
import pstats
import struct
import sys
import tempfile
import time
import traceback
import zlib
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PACKAGE = "frame_by_plane"


def _arg(name, default):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if name in argv:
        return int(argv[argv.index(name) + 1])
    return default


LAYERS = _arg("--layers", 60)
FRAMES = _arg("--frames", 120)
SEQUENCE_LENGTH = 12
GEOMETRY_EFFECTS = ("MESH_WIGGLE", "WIND_BENDER")
SHADER_EFFECTS = ("GAUSSIAN_BLUR", "WAVE_WARP")


def module(name):
    return importlib.import_module(f"{PACKAGE}.{name}")


def write_png(path, width, height, rgba):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgba) * width
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


def rigs():
    return [obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)]


def build_scene(work):
    operator_class = module("operator_import").FBP_OT_ImportSequence
    if not getattr(operator_class, "is_registered", False):
        bpy.utils.register_class(operator_class)
    started = time.perf_counter()
    for layer in range(LAYERS):
        folder = work / f"layer_{layer:03d}"
        folder.mkdir()
        names = []
        for frame in range(1, SEQUENCE_LENGTH + 1):
            name = f"l{layer:03d}_{frame:04d}.png"
            write_png(folder / name, 32, 32, (layer * 4 % 255, frame * 20 % 255, 90, 255))
            names.append(name)
        result = bpy.ops.fbp.import_sequence(
            'EXEC_DEFAULT',
            synchronous=True,
            filepath=str(folder / names[0]),
            directory=str(folder),
            files=[{"name": name} for name in names],
            media_filter='IMAGES',
        )
        assert result == {'FINISHED'}, result
    import_ms = (time.perf_counter() - started) * 1000.0
    geo = module("geometry_nodes")
    counter = {"added": 0}

    def add_effects():
        for index, rig in enumerate(rigs()):
            if index % 3 == 0:
                for effect_id in GEOMETRY_EFFECTS:
                    counter["added"] += bool(geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False))
            if index % 2 == 0:
                for effect_id in SHADER_EFFECTS:
                    counter["added"] += bool(geo.fbp_add_effect(rig, effect_id, select_object_mask_helper=False))

    effects_ms = profiled("add effects", add_effects, top=25)
    added = counter["added"]
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = max(FRAMES, SEQUENCE_LENGTH)
    print(f"FBP_PROFILE scene: {len(rigs())} layers, {added} effects, "
          f"import {import_ms:.0f} ms, add effects {effects_ms:.0f} ms")
    return {"import": import_ms, "effects": effects_ms}


def profiled(label, function, *, top=30):
    profiler = cProfile.Profile()
    started = time.perf_counter()
    profiler.enable()
    try:
        function()
    finally:
        profiler.disable()
    total_ms = (time.perf_counter() - started) * 1000.0
    for sort in ("cumulative", "tottime"):
        stream = io.StringIO()
        stats = pstats.Stats(profiler, stream=stream)
        stats.sort_stats(sort).print_stats(PACKAGE, top)
        print(f"\n===== FBP_PROFILE {label} ({total_ms:.1f} ms total) sorted by {sort} =====")
        print(stream.getvalue())
    return total_ms


def frame_sweep(scene):
    def run():
        for offset in range(FRAMES):
            scene.frame_set(1 + offset % (scene.frame_end - scene.frame_start + 1))
    return run


def timed_frames(scene, repeats=2):
    samples = []
    for _ in range(repeats):
        for offset in range(FRAMES):
            started = time.perf_counter()
            scene.frame_set(1 + offset % (scene.frame_end - scene.frame_start + 1))
            samples.append((time.perf_counter() - started) * 1000.0)
    samples.sort()
    return {
        "median_ms": samples[len(samples) // 2],
        "p95_ms": samples[int(len(samples) * 0.95) - 1],
        "max_ms": samples[-1],
    }


def depsgraph_edits(scene):
    layers = rigs()

    def run():
        for step in range(FRAMES):
            rig = layers[step % len(layers)]
            rig.location.x += 0.001
            bpy.context.view_layer.update()
    return run


def list_refreshes(scene):
    geo = module("geometry_nodes")
    layers = module("layers")

    def run():
        for rig in rigs()[:20]:
            bpy.context.view_layer.objects.active = rig
            geo.fbp_sync_effect_items(rig)
            layers.sync_layer_collection(bpy.context)
    return run


def _fbp_handler_entries():
    entries = []
    for list_name in ("frame_change_pre", "frame_change_post", "depsgraph_update_pre", "depsgraph_update_post"):
        handlers = getattr(bpy.app.handlers, list_name)
        for function in list(handlers):
            if str(getattr(function, "__module__", "") or "").startswith(PACKAGE):
                entries.append((handlers, function))
    return entries


def frame_cost_breakdown(scene):
    """Split a frame between add-on handlers, geometry effects and the rest."""
    results = {"all_on": timed_frames(scene)}
    entries = _fbp_handler_entries()
    for handlers, function in entries:
        handlers.remove(function)
    try:
        results["fbp_handlers_off"] = timed_frames(scene)
        modifiers = [
            modifier
            for rig in rigs()
            for obj in (rig, *getattr(rig, "children_recursive", ()))
            for modifier in getattr(obj, "modifiers", ())
            if modifier.type == 'NODES' and modifier.show_viewport
        ]
        for modifier in modifiers:
            modifier.show_viewport = False
        try:
            results["handlers_and_geometry_nodes_off"] = timed_frames(scene)
        finally:
            for modifier in modifiers:
                modifier.show_viewport = True
        results["geometry_nodes_modifiers"] = len(modifiers)
        geo = module("geometry_nodes")
        groups = {}
        for modifier in modifiers:
            effect_id = geo._fbp_geometry_effect_id_for_modifier(modifier) or "BASE"
            name = getattr(getattr(modifier, "node_group", None), "name", "?")
            key = effect_id if effect_id != "BASE" else f"BASE:{name.split(' • ')[0].split('.')[0]}"
            groups.setdefault(key, []).append(modifier)
        per_group = {}
        for key, members in sorted(groups.items()):
            for modifier in members:
                modifier.show_viewport = False
            try:
                per_group[key] = {
                    "modifiers": len(members),
                    "median_ms_without": timed_frames(scene, repeats=1)["median_ms"],
                }
            finally:
                for modifier in members:
                    modifier.show_viewport = True
        results["handlers_off_without_each_group"] = per_group
    finally:
        for handlers, function in entries:
            handlers.append(function)
    results["fbp_handlers"] = [getattr(function, "__name__", "?") for _handlers, function in entries]
    print(f"FBP_PROFILE frame breakdown: {results}")
    return results


def handler_spikes(scene):
    """Time every add-on handler call and profile only the slow ones."""
    timings = {}
    slow_profiles = {}
    wrapped = []
    for handlers, function in _fbp_handler_entries():
        name = getattr(function, "__name__", "?")

        def make(function=function, name=name):
            import inspect
            try:
                arity = len(inspect.signature(function).parameters)
            except (TypeError, ValueError):
                arity = 2

            def timed(*args):
                args = args[:arity]
                profiler = cProfile.Profile()
                started = time.perf_counter()
                profiler.enable()
                try:
                    return function(*args)
                finally:
                    profiler.disable()
                    elapsed = (time.perf_counter() - started) * 1000.0
                    timings.setdefault(name, []).append(elapsed)
                    if elapsed > 10.0:
                        slow_profiles.setdefault(name, []).append(profiler)
            return timed

        wrapper = make()
        index = list(handlers).index(function)
        handlers.remove(function)
        handlers.insert(index, wrapper)
        wrapped.append((handlers, function, wrapper, index))
    try:
        for offset in range(FRAMES * 2):
            scene.frame_set(1 + offset % (scene.frame_end - scene.frame_start + 1))
    finally:
        for handlers, function, wrapper, index in wrapped:
            if wrapper in handlers:
                handlers.remove(wrapper)
            handlers.insert(index, function)
    summary = {}
    for name, samples in timings.items():
        ordered = sorted(samples)
        summary[name] = {
            "calls": len(ordered),
            "median_ms": round(ordered[len(ordered) // 2], 3),
            "max_ms": round(ordered[-1], 3),
            "over_10ms": sum(1 for value in ordered if value > 10.0),
            "total_ms": round(sum(ordered), 1),
        }
    print(f"FBP_PROFILE handler spikes: {summary}")
    for name, profilers in slow_profiles.items():
        stats = None
        for profiler in profilers:
            if stats is None:
                stream = io.StringIO()
                stats = pstats.Stats(profiler, stream=stream)
            else:
                stats.add(profiler)
        stats.sort_stats("cumulative").print_stats(25)
        print(f"\n===== FBP_PROFILE slow calls of {name} ({len(profilers)} calls over 10 ms), all functions =====")
        print(stream.getvalue())
    return summary


def describe_geometry_stacks():
    """Modifier order, node groups and evaluated face counts of one layer."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for rig in rigs():
        for obj in (rig, *getattr(rig, "children_recursive", ())):
            modifiers = [m for m in getattr(obj, "modifiers", ()) if m.type == 'NODES']
            names = [getattr(m.node_group, "name", "?") for m in modifiers]
            if not any("Wiggle" in name or "Motion" in name or "Wind" in name for name in names):
                continue
            evaluated = obj.evaluated_get(depsgraph)
            faces = len(getattr(evaluated, "data", None).polygons) if getattr(evaluated, "type", "") == 'MESH' else -1
            print(f"FBP_PROFILE stack of {obj.name}: {[(m.name, n, m.show_viewport) for m, n in zip(modifiers, names)]}, evaluated faces {faces}")
            for modifier in modifiers:
                group = modifier.node_group
                if group is None:
                    continue
                subdivs = [
                    (node.name, node.bl_idname, [
                        (socket.name, socket.is_linked, getattr(socket, "default_value", None))
                        for socket in node.inputs if socket.name in {"Level", "Mesh"}
                    ])
                    for node in group.nodes
                    if node.bl_idname in {"GeometryNodeSubdivideMesh", "GeometryNodeSubdivisionSurface", "GeometryNodeMeshGrid"}
                ]
                print(f"FBP_PROFILE   group {group.name} asset={group.get('fbp_effect_asset_id', '')} subdivision nodes: {subdivs}")
            return


def main():
    addon = importlib.import_module(PACKAGE)
    addon.register()
    try:
        with tempfile.TemporaryDirectory(prefix="fbp_profile_") as directory:
            build = build_scene(Path(directory))
            scene = bpy.context.scene
            for offset in range(8):
                scene.frame_set(1 + offset)
            before = timed_frames(scene)
            print(f"FBP_PROFILE frame timing: {before}")
            describe_geometry_stacks()
            frame_cost_breakdown(scene)
            handler_spikes(scene)
            profiled("playback frame_set", frame_sweep(scene))
            profiled("depsgraph edits", depsgraph_edits(scene))
            try:
                profiled("effect/layer list refresh", list_refreshes(scene))
            except Exception:
                traceback.print_exc()
            print(f"FBP_PROFILE summary: build={build} frames={before}")
    finally:
        addon.unregister()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
