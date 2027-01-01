"""Adding effects keeps one stable stack order and a drawable settings panel."""

import importlib
import os
import random
import sys
import tempfile
import traceback
from pathlib import Path

import bpy

INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_layout_stub import StubLayout  # noqa: E402

addon = importlib.import_module(PACKAGE_NAME)


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def add_layers(work, count):
    operator_class = module("operator_import").FBP_OT_ImportSequence
    if not getattr(operator_class, "is_registered", False):
        bpy.utils.register_class(operator_class)
    for index in range(count):
        image = bpy.data.images.new(f"stack_{index}", 16, 16, alpha=True)
        image.filepath_raw = str(work / f"stack_{index}.png")
        image.file_format = "PNG"
        image.save()
        result = bpy.ops.fbp.import_sequence(
            "EXEC_DEFAULT", synchronous=True, filepath=image.filepath_raw,
            directory=str(work), files=[{"name": f"stack_{index}.png"}], media_filter="IMAGES",
        )
        assert result == {"FINISHED"}, result
    return [obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)]


def check_order_is_stable(geo, rig):
    """A refresh must not read the add-on's own rows as an artist's reorder."""
    added = []
    for effect_id in (
        "GAUSSIAN_BLUR", "WAVE_WARP", "WIND_BENDER", "HUE_SATURATION", "MESH_WIGGLE", "GRADIENT_MAP",
    ):
        assert geo.fbp_add_effect(rig, effect_id), effect_id
        added.append(effect_id)
        check_refresh_keeps(geo, rig, added)
    tokens = geo._fbp_mixed_effect_tokens(rig)
    assert geo._fbp_apply_mixed_effect_order(rig, tokens[2:] + tokens[:2])
    check_refresh_keeps(geo, rig, added[2:] + added[:2])


def check_refresh_keeps(geo, rig, effects):
    rows = [modifier.name for modifier in geo._fbp_plane(rig).modifiers]
    for _ in range(2):
        order = [token.split("::")[0] for token in geo._fbp_mixed_effect_tokens(rig)]
        assert order == effects, (effects, order)
        geo.fbp_sync_effect_items(rig)
    assert [item.name for item in geo._fbp_plane(rig).modifiers] == rows, (effects, rows)


def check_color_ramps_draw(geo, rigs):
    """Color Ramp effects draw with several layers selected."""
    draw = module("effect_ui").fbp_draw_effect_settings
    for obj in bpy.context.scene.objects:
        obj.select_set(obj in rigs)
    bpy.context.view_layer.objects.active = rigs[0]
    drawn = 0
    for effect_id, definition in module("effects_registry").FBP_EFFECT_REGISTRY.items():
        if not definition.get("color_ramp_role"):
            continue
        for rig in rigs:
            assert geo.fbp_effect_is_active(rig, effect_id) or geo.fbp_add_effect(rig, effect_id)
        draw(StubLayout(), rigs[0], effect_id, len(rigs), len(rigs), bpy.context)
        drawn += 1
    assert drawn >= 2, drawn


def check_light_order_matches_full_reconcile():
    """The order-only path returns what the full stack reconciliation returns."""
    instances = module("effect_instances")
    rng = random.Random(7)
    definitions = {
        "A": {"kind": "SHADER", "instance_policy": "MULTI"},
        "B": {"kind": "GEOMETRY", "instance_policy": "SINGLE"},
        "C": {"kind": "BASE", "instance_policy": "SINGLE"},
    }

    def records():
        result = []
        for index in range(rng.randrange(7)):
            effect_id = rng.choice("ABC")
            result.append({
                "effect_id": effect_id,
                "instance_id": f"{effect_id}{rng.randrange(4)}",
                "order": rng.randrange(7),
                **definitions[effect_id],
            })
            if rng.random() < 0.05:
                result[-1].pop(rng.choice(("kind", "instance_policy")))
        return result

    def lookup(effect_id):
        return definitions.get(effect_id, {})

    import json
    for _ in range(3000):
        stored = json.dumps({"instances": records()})
        if rng.random() < 0.05:
            stored = rng.choice(("", "{", "[]", '{"instances": 3}'))
        live = [dict(record, **definitions[record["effect_id"]]) for record in records()]
        full = instances.reconcile_effect_stack(stored, live, definitions=lookup)["instances"]
        expected = [(item["effect_id"], item["instance_id"]) for item in full]
        light = instances.reconciled_effect_instances(stored, live, definitions=lookup)
        assert light == expected, (stored, live, light, expected)


try:
    if not INSTALLED_PACKAGE:
        addon.register()
    geo = module("geometry_nodes")
    check_light_order_matches_full_reconcile()
    with tempfile.TemporaryDirectory(prefix="fbp_stack_order_") as folder:
        rigs = add_layers(Path(folder), 2)
        assert len(rigs) == 2, rigs
        check_order_is_stable(geo, rigs[0])
        check_color_ramps_draw(geo, rigs)
    print("FBPTEST effect_stack_order: PASS")
except Exception:
    traceback.print_exc()
    print("FBPTEST effect_stack_order: FAIL")
    sys.exit(1)
