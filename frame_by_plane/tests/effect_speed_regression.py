"""Fast effect adds and Mesh Wiggle steps keep the slow path's results.

* A private blur group copied from its primed template has the same sequence
  timing and muted taps as the layer needs, also after Samples changes.
* A Modifiers-panel shell copied from another layer's equals a freshly built
  one, carries its own token and values, and an edited shell is never copied.
* Mesh Wiggle gets its held step before Blender evaluates the frame: the W
  input is right on every frame, including after edits, with Animate on and
  with keyed settings. Animate on other mesh effects works the same way.
* The bundled effects library holds groups ready for their first use, equal to
  what the add-on makes from the original sources. A failure here means the
  library must be rebuilt with tools/build_effects_library.py.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/effect_speed_regression.py
"""

import importlib
import os
import struct
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

import bpy


INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
addon = importlib.import_module(PACKAGE_NAME)
if not INSTALLED_PACKAGE:
    addon.register()


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def write_png(path, rgba):
    def chunk(kind, data):
        data = kind + data
        return struct.pack(">I", len(data) - 4) + data + struct.pack(">I", zlib.crc32(data) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgba) * 16
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * 16))
        + chunk(b"IEND", b"")
    )


def rigs():
    return [obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)]


def import_layer(work, index, frames):
    folder = work / f"layer_{index}"
    folder.mkdir()
    names = [f"l{index}_{frame:04d}.png" for frame in range(1, frames + 1)]
    for number, name in enumerate(names):
        write_png(folder / name, (index * 60 % 255, number * 20 % 255, 90, 255))
    before = set(rigs())
    assert bpy.ops.fbp.import_sequence(
        'EXEC_DEFAULT', synchronous=True, filepath=str(folder / names[0]),
        directory=str(folder), files=[{"name": name} for name in names], media_filter='IMAGES',
    ) == {'FINISHED'}
    return next(rig for rig in rigs() if rig not in before)


TIMING = ("frame_duration", "frame_start", "frame_offset", "use_cyclic", "use_auto_refresh")


def check_blur(rig):
    geo = module("geometry_nodes")
    node = geo._fbp_find_shader_effect_nodes_for_rig(rig, "GAUSSIAN_BLUR")[0]
    source = geo._fbp_shader_image_node(geo._fbp_plane_materials(rig)[0])
    samples = geo._fbp_matrix_source_image_nodes(node.node_tree)
    assert len(samples) > 1
    for sample in samples:
        assert sample.image == source.image
        for name in TIMING:
            assert getattr(sample.image_user, name) == getattr(source.image_user, name), name
    wanted = float(geo._fbp_node_socket(node.inputs, "Samples").default_value)
    taps = [item for item in node.node_tree.nodes if item.get("fbp_sample_tap_threshold") is not None]
    assert taps
    for tap in taps:
        assert tap.mute == (not wanted > float(tap["fbp_sample_tap_threshold"])), (tap.name, wanted)
    # The sums of the taps drop out too, so a muted tap costs nothing.
    sums = [item for item in node.node_tree.nodes if item.get("fbp_sample_tap_sum") is not None]
    assert sums
    for total in sums:
        assert total.mute == (not wanted > float(total["fbp_sample_tap_sum"])), (total.name, wanted)
    return node.node_tree, sum(1 for tap in taps if tap.mute)


def shell_group(rig, effect_id):
    geo = module("geometry_nodes")
    return next(
        modifier.node_group for token, modifier in module("effect_shells").fbp_shell_modifiers(rig)
        if geo._fbp_effect_ref_effect_id(token) == effect_id
    )


def check_adds(layers):
    geo, shells = module("geometry_nodes"), module("effect_shells")
    trees = []
    for rig in layers:
        assert geo.fbp_add_effect(rig, "GAUSSIAN_BLUR")
        if rig is layers[1]:
            muted = check_blur(rig)[1]
            node = geo._fbp_find_shader_effect_nodes_for_rig(rig, "GAUSSIAN_BLUR")[0]
            geo._fbp_node_socket(node.inputs, "Samples").default_value = 7
            assert geo._fbp_sync_sample_tap_mutes(rig, "GAUSSIAN_BLUR", node)
            assert check_blur(rig)[1] > muted
        assert geo.fbp_add_effect(rig, "WAVE_WARP")
        trees.append(check_blur(rig)[0])
    assert len(set(trees)) == len(layers)
    check_blur(layers[0])

    for effect_id in ("GAUSSIAN_BLUR", "WAVE_WARP"):
        copied = shell_group(layers[1], effect_id)
        assert copied != shell_group(layers[0], effect_id)
        shells._SHELL_TEMPLATES.clear()
        fresh = shells._build_shell_group(layers[1], effect_id, "TOKEN")
        assert shells._shell_fingerprint(fresh) == shells._shell_fingerprint(copied), effect_id
        for key in ("fbp_shell_mapping", shells._SHELL_LAYER_MAPPING_KEY):
            assert list(fresh.get(key, ())) == list(copied.get(key, ())), key
        copy = shells._build_shell_group(layers[2], effect_id, "OTHER")
        assert copy[shells._SHELL_TOKEN_KEY] == "OTHER"
        assert shells._SHELL_SYNCED_KEY not in copy
        # An artist's edit of the source must not spread to new layers.
        note = fresh.nodes.new("NodeReroute")
        clean = shells._build_shell_group(layers[2], effect_id, "CLEAN")
        assert len(clean.nodes) == len(fresh.nodes) - 1
        fresh.nodes.remove(note)
        for group in (fresh, copy, clean):
            bpy.data.node_groups.remove(group)


def wiggle_input(rig):
    geo = module("geometry_nodes")
    inputs = module("effect_modifier_inputs")
    modifier = geo.fbp_find_effect_modifier(rig, "MESH_WIGGLE")
    identifier = geo._fbp_interface_socket_for_name(geo._fbp_interface_inputs(modifier.node_group), "W")
    return inputs._fbp_modifier_input_get(modifier, identifier)


def check_wiggle(rig):
    geo = module("geometry_nodes")
    scene = bpy.context.scene
    pre = bpy.app.handlers.frame_change_pre
    post = bpy.app.handlers.frame_change_post
    names = [getattr(item, "__name__", "") for item in pre]
    assert names.count("fbp_effect_early_frame_change_pre") == 1
    assert geo.fbp_add_effect(rig, "MESH_WIGGLE")
    rig.fbp_mesh_wiggle_speed = 1.0
    rig.fbp_mesh_wiggle_hold = 3
    bpy.context.view_layer.update()
    seen = {}

    def before_evaluation(_scene, *_args):
        seen["pre"] = wiggle_input(rig)

    pre.append(before_evaluation)
    try:
        def sweep(early=True):
            values = []
            for frame in (1, 2, 3, 4, 5, 9, 8, 30, 2, 2, 1):
                scene.frame_set(frame)
                expected = geo._fbp_effect_runtime_value(
                    rig, "MESH_WIGGLE", "fbp_mesh_wiggle_w", rig.fbp_mesh_wiggle_w, scene=scene
                )
                assert abs(wiggle_input(rig) - expected) < 1e-4, (frame, wiggle_input(rig), expected)
                if early:
                    assert abs(seen["pre"] - expected) < 1e-4, (frame, seen, expected)
                values.append(round(expected, 4))
            return values

        plain = sweep()
        assert len(set(plain)) > 2 and plain[0] == plain[1] == plain[2] != plain[3]
        rig.fbp_mesh_wiggle_seed = 7
        assert sweep() != plain
        # An edit made straight on the modifier heals on the next frame.
        held = wiggle_input(rig)
        geo._fbp_set_modifier_input(
            geo.fbp_find_effect_modifier(rig, "MESH_WIGGLE"),
            geo.fbp_find_effect_modifier(rig, "MESH_WIGGLE").node_group, "W", held + 5.0,
        )
        bpy.context.view_layer.update()
        scene.frame_set(4)
        sweep()
        evolve = dict(geo.FBP_EVOLVE_EFFECT_PROPERTIES).get("MESH_WIGGLE")
        assert evolve
        still = sweep()
        setattr(rig, evolve, True)
        assert sweep() != still
        setattr(rig, evolve, False)
        assert sweep() == still
        # Keyed settings are only known after evaluation.
        rig.fbp_mesh_wiggle_w = 0.0
        rig.keyframe_insert("fbp_mesh_wiggle_w", frame=1)
        rig.fbp_mesh_wiggle_w = 10.0
        rig.keyframe_insert("fbp_mesh_wiggle_w", frame=30)
        geo._fbp_invalidate_effect_ids_cache(rig)
        bpy.context.view_layer.update()
        sweep(early=False)
    finally:
        pre.remove(before_evaluation)
    assert [getattr(item, "__name__", "") for item in post].count("fbp_effect_evolve_frame_change") == 1


def check_animate(rig, effect_id):
    """Animate of a mesh effect: right on every frame, before evaluation."""
    geo = module("geometry_nodes")
    inputs = module("effect_modifier_inputs")
    scene = bpy.context.scene
    definition = geo.fbp_effect_definition(effect_id)
    prop = definition["evolve_property"]
    assert geo.fbp_add_effect(rig, effect_id)
    setattr(rig, dict(geo.FBP_EVOLVE_EFFECT_PROPERTIES)[effect_id], True)
    bpy.context.view_layer.update()
    modifier = geo.fbp_find_effect_modifier(rig, effect_id)

    def current():
        identifier = geo._fbp_interface_socket_for_name(
            geo._fbp_interface_inputs(modifier.node_group), definition["property_map"][prop]
        )
        return float(inputs._fbp_modifier_input_get(modifier, identifier))

    seen = []

    def before_evaluation(_scene, *_args):
        seen.append(current())

    bpy.app.handlers.frame_change_pre.append(before_evaluation)
    try:
        values = set()
        for frame in (1, 2, 6, 10, 9, 30, 1):
            scene.frame_set(frame)
            expected = float(geo._fbp_cast_effect_value(prop, geo._fbp_effect_runtime_value(
                rig, effect_id, prop, getattr(rig, prop), scene=scene
            )))
            assert abs(current() - expected) < 1e-3, (effect_id, frame, current(), expected)
            assert abs(seen[-1] - expected) < 1e-3, (effect_id, frame, seen[-1], expected)
            values.add(round(expected, 3))
        assert len(values) > 2, (effect_id, values)
    finally:
        bpy.app.handlers.frame_change_pre.remove(before_evaluation)


def group_contents(group):
    """Return what a group computes: panel inputs, nodes and links."""
    inputs = []
    for item in group.interface.items_tree:
        inputs.append((
            item.item_type, item.name, str(getattr(item, "identifier", "")),
            str(getattr(item, "socket_type", "")), str(getattr(item, "in_out", "")),
            tuple(
                repr(tuple(value)) if hasattr(value, "__len__") and not isinstance(value, str) else repr(value)
                for value in (
                    getattr(item, key, None)
                    for key in ("default_value", "min_value", "max_value", "hide_in_modifier")
                )
            ),
        ))
    nodes = sorted(
        (node.bl_idname, node.name, bool(node.mute))
        for node in group.nodes if node.bl_idname not in {"NodeFrame", "NodeReroute", "NodeComment"}
    )
    links = sorted(
        (link.from_node.name, link.from_socket.identifier, link.to_node.name, link.to_socket.identifier)
        for link in group.links
    )
    return {"inputs": inputs, "nodes": nodes, "links": links}


def check_prepared_library():
    """The library holds what the first use of each effect would write."""
    geo = module("geometry_nodes")
    assets = module("effect_assets")
    shells = module("effect_shells")
    subdivision = module("adaptive_subdivision")
    registry = module("effects_registry").FBP_EFFECT_REGISTRY
    asset_ids = [str(item.get("asset_id", "") or "") for item in registry.values()]
    append = assets._fbp_append_builtin_from_effects_library
    geometry_count = shader_count = 0
    for effect_id, definition in registry.items():
        asset_id = str(definition.get("asset_id", "") or "")
        if definition.get("custom") or assets._fbp_effects_library_file(
                str(definition.get("canonical_name", "") or "") or "-") is None:
            continue
        shared = asset_ids.count(asset_id) > 1
        if definition.get("kind") == "GEOMETRY":
            if shared:
                continue
            baked = append(effect_id, definition, definition["canonical_name"], asset_id)
            assert baked is not None, effect_id
            assert not shells.fbp_extend_geometry_group(baked, effect_id), (effect_id, "panel inputs")
            contents = group_contents(baked)
            geo._fbp_remove_node_group(baked)
            geo._FBP_EFFECT_GROUP_CACHE.clear()
            assets._fbp_append_builtin_from_effects_library = lambda *_args: None
            try:
                source = assets._fbp_load_effect_group(effect_id)
            finally:
                assets._fbp_append_builtin_from_effects_library = append
            assert source is not None, effect_id
            if effect_id in subdivision.ADAPTIVE_SUBDIVISION_EFFECTS:
                subdivision.patch_adaptive_subdivision(source, effect_id)
            shells.fbp_extend_geometry_group(source, effect_id)
            expected = group_contents(source)
            for key, value in expected.items():
                assert contents[key] == value, (
                    effect_id, key, [item for item in value if item not in contents[key]][:3],
                    [item for item in contents[key] if item not in value][:3],
                )
            geo._fbp_remove_node_group(source)
            geo._FBP_EFFECT_GROUP_CACHE.clear()
            geometry_count += 1
        elif definition.get("image_aware"):
            baked = append(effect_id, definition, definition["canonical_name"], asset_id)
            assert baked is not None, effect_id
            for node in geo._fbp_matrix_source_image_nodes(baked):
                user = node.image_user
                timing = (user.frame_start, user.frame_duration, user.frame_offset)
                # A sequence in a new file: frames 1-250 and the hold margin.
                assert timing == (-499, 1250, -500), (effect_id, timing)
                assert user.use_auto_refresh and not user.use_cyclic, effect_id
            geo._fbp_remove_node_group(baked)
            shader_count += 1
    assert geometry_count > 15 and shader_count > 10, (geometry_count, shader_count)


def check_image_frame(rig, effect_id):
    """The image frame is a modifier value: playback leaves the node tree alone."""
    geo = module("geometry_nodes")
    materials = module("effect_materials")
    inputs = module("effect_modifier_inputs")
    scene = bpy.context.scene
    assert geo.fbp_add_effect(rig, effect_id)
    bpy.context.view_layer.update()
    modifier = geo.fbp_find_effect_modifier(rig, effect_id)
    group = modifier.node_group

    def frame_input():
        return materials._fbp_alpha_image_node(group).inputs["Frame"]

    def check():
        assert frame_input().is_linked, effect_id
        user = geo._fbp_shader_image_node(geo._fbp_plane_materials(rig)[0]).image_user
        identifier = geo._fbp_interface_socket_for_name(geo._fbp_interface_inputs(group), "Source Frame")
        for frame in (1, 3, 2):
            scene.frame_set(frame)
            expected = materials._fbp_geometry_image_frame(user, frame)
            assert inputs._fbp_modifier_input_get(modifier, identifier) == expected, (effect_id, frame)
        updated = []

        def after(_scene, depsgraph):
            updated.extend(update.id.original for update in depsgraph.updates)

        bpy.app.handlers.depsgraph_update_post.append(after)
        try:
            scene.frame_set(4)
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(after)
        assert group not in updated, effect_id
        scene.frame_set(1)

    check()
    # A file saved by an earlier version wrote the frame on the node.
    socket = next(item for item in group.interface.items_tree if item.name == "Source Frame")
    group.nodes.remove(group.nodes["FBP Source Frame"])
    group.interface.remove(socket)
    assert not frame_input().is_linked
    geo._fbp_interface_inputs(group)
    assert materials.fbp_expose_saved_source_frames() == 1
    check()
    geo.fbp_remove_effect(rig, effect_id)


def main():
    operator_class = module("operator_import").FBP_OT_ImportSequence
    if not getattr(operator_class, "is_registered", False):
        bpy.utils.register_class(operator_class)
    check_prepared_library()
    with tempfile.TemporaryDirectory(prefix="fbp_effect_speed_") as directory:
        work = Path(directory)
        # Different lengths, so the template timing has to change between layers.
        layers = [import_layer(work, index, frames) for index, frames in enumerate((6, 9, 6))]
        check_adds(layers)
        for rig in layers:
            check_blur(rig)
        check_wiggle(layers[0])
        for effect_id in ("WIND_BENDER", "SCULPT_WAVES"):
            check_animate(layers[1], effect_id)
        for effect_id in ("GLASS", "FELT_FUZZ"):
            check_image_frame(layers[2], effect_id)
    print("FBP effect speed regression: PASS")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
