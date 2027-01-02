"""Layered documents keep each layer's order, opacity, visibility and masks."""

import importlib
import os
import platform
import sys
import tempfile
import traceback
import zipfile
from pathlib import Path
from types import SimpleNamespace

import bpy

INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
SOURCE = Path(__file__).resolve().parents[1]
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(SOURCE.parent))

addon = importlib.import_module(PACKAGE_NAME)
SIZE = (16, 12)


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def layers():
    return {
        obj.name: obj for obj in bpy.context.scene.objects
        if getattr(obj, "is_fbp_control", False)
    }


def check_generated_layers(work):
    layered = module("layered_import")
    specs = (
        # Front to back, as the extractors return them.
        {"name": "front", "opacity": 0.5},
        {"name": "hidden", "visible": False},
        {"name": "clipped", "is_clipping": True},
        {"name": "multiply", "opacity": 0.25, "blend_mode": "MULTIPLY", "blend_supported": True},
        {"name": "screen", "blend_mode": "SCREEN", "blend_supported": True},
        {"name": "back"},
    )
    records = []
    for index, spec in enumerate(specs):
        image = bpy.data.images.new(spec["name"], *SIZE, alpha=True)
        image.pixels[:] = (0.1 * index, 0.5, 0.2, 1.0) * (SIZE[0] * SIZE[1])
        image.filepath_raw = str(work / f"{spec['name']}.png")
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
        values = {"visible": True, "opacity": 1.0, "blend_mode": "NORMAL", **spec}
        records.append(layered.FBP_LayeredLayerRecord(
            collection_path="", relative_file=f"{spec['name']}.png", kind="pixel",
            source_layer_path=spec["name"], source_index=index, **values,
        ))
    extraction = SimpleNamespace(
        records=records, output_directory=str(work), cache_key="test", source_format="PSD",
        width=SIZE[0], height=SIZE[1], warnings=[],
    )
    prepare = module("operator_import_layered")._fbp_prepare_layered_pending_rows
    assert prepare(bpy.context, str(work / "document.psd"), extraction) == len(specs)
    assert bpy.ops.fbp.generate_multiplane("EXEC_DEFAULT") == {"FINISHED"}
    bpy.context.view_layer.update()

    rigs = layers()
    camera = bpy.context.scene.camera.matrix_world.translation
    by_distance = sorted(rigs, key=lambda name: (rigs[name].matrix_world.translation - camera).length)
    assert by_distance == [spec["name"] for spec in specs], by_distance
    for spec in specs:
        rig = rigs[spec["name"]]
        assert abs(rig.fbp_opacity - spec.get("opacity", 1.0)) < 1e-5, (rig.name, rig.fbp_opacity)
        assert rig.fbp_is_visible == spec.get("visible", True), rig.name
        assert rig.fbp_plane_target.hide_render != spec.get("visible", True), rig.name
    assert rigs["clipped"].fbp_clipping_mask_source == rigs["multiply"]
    assert rigs["multiply"].fbp_layer_blend_source == rigs["screen"]
    assert rigs["screen"].fbp_layer_blend_source == rigs["back"]


def load_psd_backend(folder):
    """Import psd-tools, from the packaged wheels when it is not installed."""
    try:
        import psd_tools
        return psd_tools
    except ImportError:
        pass
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        return None
    for wheel in (SOURCE / "wheels").glob("*.whl"):
        if "manylinux" in wheel.name or wheel.name.endswith("none-any.whl"):
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(folder)
    sys.path.append(str(folder))
    try:
        import psd_tools
        return psd_tools
    except ImportError:
        return None


def check_psd_extraction(work, psd_tools):
    from PIL import Image
    from psd_tools.constants import Tag

    layered = module("layered_import")
    document = psd_tools.PSDImage.new("RGBA", SIZE)

    def pixels(name, color, left=0, top=0):
        return document.create_pixel_layer(
            Image.new("RGBA", (8, 8), color), name=name, left=left, top=top,
        )

    pixels("background", (255, 0, 0, 255))
    pixels("half fill", (0, 255, 0, 255)).tagged_blocks.set_data(Tag.BLEND_FILL_OPACITY, 128)
    group = document.create_group(name="masked group")
    group.append(pixels("child", (0, 0, 255, 255)))
    mask = Image.new("L", SIZE, 0)
    mask.paste(255, (0, 0, 4, 12))
    group.create_mask(mask, top=0, left=0)
    hidden_half = Image.new("L", (8, 8), 0)
    hidden_half.paste(255, (0, 0, 4, 8))
    pixels("masked layer", (9, 9, 9, 255), 4, 2).create_mask(hidden_half)

    # psd-tools cannot save a group mask: hand over the document in memory.
    path = str(work / "document.psd")
    psd_tools.PSDImage.new("RGBA", SIZE).save(path)
    original = psd_tools.PSDImage.__dict__["open"]
    psd_tools.PSDImage.open = classmethod(lambda _cls, _path, **_options: document)
    try:
        result = layered.fbp_extract_psd_layers(path, reuse_cache=False)
    finally:
        psd_tools.PSDImage.open = original
    found = {record.name: record for record in result.records}
    assert [record.name for record in result.records] == [
        "masked layer", "Group Composite", "half fill", "background",
    ], list(found)
    assert abs(found["half fill"].opacity - 128 / 255) < 1e-5
    assert found["background"].opacity == 1.0

    def extracted(name):
        return Image.open(os.path.join(result.output_directory, name))

    assert extracted(found["Group Composite"].relative_file).getbbox() == (0, 0, 4, 8)
    layer_mask = extracted(found["masked layer"].mask_relative_file)
    # The visible half starts at x=4 and repeats one pixel past the border.
    assert [layer_mask.getpixel((x, 5)) for x in (2, 3, 4, 7, 8, 13)] == [0, 255, 255, 255, 0, 0]


def main():
    if not INSTALLED_PACKAGE:
        addon.register()
    for name, class_name in (("operator_import", "FBP_OT_GenerateMultiplane"),):
        cls = getattr(module(name), class_name)
        if not getattr(cls, "is_registered", False):
            bpy.utils.register_class(cls)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        check_generated_layers(work)
        wheels = work / "wheels"
        wheels.mkdir()
        psd_tools = load_psd_backend(wheels)
        if psd_tools is None:
            print("psd-tools is not available: extraction not checked", flush=True)
        else:
            check_psd_extraction(work, psd_tools)
    print("Layered import regression passed", flush=True)


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
