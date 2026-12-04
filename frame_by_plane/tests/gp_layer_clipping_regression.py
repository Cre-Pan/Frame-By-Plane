"""Clipping Mask toggle in the native Grease Pencil layer list.

Run with Blender 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/gp_layer_clipping_regression.py
"""

import importlib
import os
import sys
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
addon = importlib.import_module(PACKAGE_NAME)
if not INSTALLED_PACKAGE:
    addon.register()


def masks(layer):
    return [mask.name for mask in layer.mask_layers]


def toggle(gp, node):
    result = bpy.ops.fbp.toggle_gp_node_clipping(
        data_name=gp.name, node_name=node.name, is_group=clip._is_group(node)
    )
    return result


try:
    clip = importlib.import_module(PACKAGE_NAME + ".gp_layer_clipping")
    panel = bpy.types.DATA_PT_grease_pencil_layers
    assert "_fbp_original_draw_settings" in panel.__dict__

    gp = bpy.data.grease_pencils.new("FBP Clip")
    obj = bpy.data.objects.new("FBP Clip", gp)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    fill = gp.layers.new("Fill")
    rough = gp.layers.new("Rough")
    clean = gp.layers.new("Clean", set_active=True)

    # Clean > Rough, Rough > Fill, Fill cannot clip.
    assert not clip.can_clip(fill)
    assert clip.can_clip(rough) and clip.can_clip(clean)
    assert toggle(gp, clean) == {"FINISHED"}
    assert toggle(gp, rough) == {"FINISHED"}
    assert masks(clean) == ["Rough"] and clean.use_masks
    assert masks(rough) == ["Fill"] and rough.use_masks
    assert masks(fill) == [] and not fill.use_masks
    assert clip.is_clipped(gp, clean) and clip.is_clipped(gp, rough)
    assert not clip.is_clipped(gp, fill)
    try:
        bpy.ops.fbp.toggle_gp_node_clipping(data_name=gp.name, node_name="Fill")
        failed = False
    except RuntimeError:
        failed = True
    assert failed or masks(fill) == []

    # Moving a clipped layer re-links it to its new neighbour below.
    gp.layers.move(clean, "DOWN")  # Clean now sits between Fill and Rough.
    bpy.context.view_layer.update()
    clip.sync(gp)
    assert [l.name for l in gp.layers] == ["Fill", "Clean", "Rough"], [l.name for l in gp.layers]
    assert masks(clean) == ["Fill"], masks(clean)
    assert masks(rough) == ["Clean"], masks(rough)

    # Turning off removes the mask and use_masks.
    assert toggle(gp, rough) == {"FINISHED"}
    assert masks(rough) == [] and not rough.use_masks
    assert toggle(gp, clean) == {"FINISHED"}
    assert masks(clean) == [] and not clean.use_masks

    # Groups: a group clipped on the layer below, and a layer clipped on a group.
    gp2 = bpy.data.grease_pencils.new("FBP Clip Groups")
    base = gp2.layers.new("Base")
    group = gp2.layer_groups.new("Ink")
    a = gp2.layers.new("A", layer_group=group)
    b = gp2.layers.new("B", layer_group=group)
    top = gp2.layers.new("Top")
    assert toggle(gp2, group) == {"FINISHED"}
    assert masks(a) == ["Base"] and masks(b) == ["Base"]
    assert clip.is_clipped(gp2, group)
    assert toggle(gp2, top) == {"FINISHED"}
    assert sorted(masks(top)) == ["A", "B"]
    # A layer added to the group later joins both sides.
    c = gp2.layers.new("C", layer_group=group)
    clip.sync(gp2)
    assert masks(c) == ["Base"] and sorted(masks(top)) == ["A", "B", "C"]
    # First child of a group has nothing below it in its own group.
    assert not clip.can_clip(a)
    assert toggle(gp2, group) == {"FINISHED"}
    assert masks(a) == [] and masks(b) == [] and masks(c) == []

    # A mask made by hand in the native panel shows as clipped and toggles off.
    gp3 = bpy.data.grease_pencils.new("FBP Clip Manual")
    lo = gp3.layers.new("Lo")
    hi = gp3.layers.new("Hi")
    hi.mask_layers.add(lo)
    hi.use_masks = True
    assert clip.is_clipped(gp3, hi)
    assert toggle(gp3, hi) == {"FINISHED"}
    assert masks(hi) == [] and not hi.use_masks

    # Panel draw: the override runs against a real layout through the popover
    # helper that the top bar also uses.
    gp.layers.active = rough
    calls = []

    class Recorder:
        def __getattr__(self, name):
            def call(*args, **kwargs):
                calls.append((name, args, kwargs))
                return Recorder()
            return call

        def __setattr__(self, name, value):
            pass

    panel.draw_settings(Recorder(), gp)
    ops = [c[1][0] for c in calls if c[0] == "operator"]
    assert "fbp.toggle_gp_node_clipping" in ops, ops

    addon.unregister()
    assert "_fbp_original_draw_settings" not in panel.__dict__
    calls.clear()
    panel.draw_settings(Recorder(), gp)
    assert "fbp.toggle_gp_node_clipping" not in [c[1][0] for c in calls if c[0] == "operator"]
    addon.register()
    assert "_fbp_original_draw_settings" in panel.__dict__
    print("FBP GP LAYER CLIPPING: OK")
except Exception:
    traceback.print_exc()
    sys.exit(1)
