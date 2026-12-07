# SPDX-License-Identifier: GPL-3.0-or-later
"""Frame By Plane — Live Tutorial

Blender 5.2 interactive tutorial overlay.

The module uses a compact top-center HUD that inherits Blender's active theme.
Flat contextual controls launch the required tools, and unhandled input passes
through so the user can keep working normally.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable, Iterable
import math
import time

import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader

from .runtime import fbp_guarded
from .effects_registry import fbp_effect_definition
from .geometry_nodes import fbp_effect_ids_for_rig
from .grease_pencil_bridge import gp_mask_canvas_for_rig
from .layers import (
    fbp_layer_backend_type,
    fbp_resolve_rig_from_any_object,
    is_fbp_layer_object,
    iter_scene_fbp_rigs,
)
from .materials import rig_holdout_is_active
from .interface_preferences import fbp_get_addon_preferences
from .ui_style import configure_layout, label_multiline, section_header
from .registration import register_interactive_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS
from .tutorial_motion import Motion, bump, clamp01, ease_in_out_cubic, ease_out_back, ease_out_cubic


_PREVIOUS_TUTORIAL_OPERATOR = globals().get("_ACTIVE_OPERATOR")


def _retire_previous_tutorial_operator_early():
    operator = _PREVIOUS_TUTORIAL_OPERATOR
    if operator is None:
        return False
    try:
        operator._close(bpy.context)
        return True
    except FBP_DATA_ERRORS:
        return False


_retire_previous_tutorial_operator_early()


# -----------------------------------------------------------------------------
# Configuration

DETECTION_INTERVAL = 0.45

@dataclass(frozen=True, slots=True)
class TaskSpec:
    key: str
    label: str
    icon: str
    detector: str
    optional: bool = False


@dataclass(frozen=True, slots=True)
class PageSpec:
    title: str
    subtitle: str
    icon: str
    description: tuple[str, ...]
    shortcut: tuple[tuple[str, str], ...] = ()
    tasks: tuple[TaskSpec, ...] = ()
    pro_tip: str = ""
    help_title: str = ""
    help_steps: tuple[str, ...] = ()
    help_notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RouteSpec:
    key: str
    title: str
    subtitle: str
    icon: str
    pages: tuple[PageSpec, ...]


ROUTES: dict[str, RouteSpec] = {
    "IMAGE": RouteSpec(
        key="IMAGE",
        title="Create your first Frame By Plane",
        subtitle="Import, frame, mask and style a single image.",
        icon="IMAGE",
        pages=(
            PageSpec(
                title="Import and frame your image",
                subtitle="Add a Single Plane, then crop it from the Z menu.",
                icon="IMAGE",
                description=(
                    "Start with any supported image. Move, rotate and scale the resulting plane",
                    "as a normal Blender object, then adjust its visible canvas.",
                ),
                shortcut=(("KEY", "Shift + A"), ("TEXT", "Frame By Plane"), ("IMAGE", "Single Plane")),
                tasks=(
                    TaskSpec("image_open_importer", "Open Single Plane", "IMAGE", ""),
                    TaskSpec("image_import", "Choose an image", "IMAGE", "image_import"),
                    TaskSpec("image_open_crop", "Open Crop / Expand", "CROP", "crop_open"),
                    TaskSpec("image_crop", "Adjust the visible canvas", "CROP", "image_crop"),
                ),
                pro_tip="Crop and Expand are effects too: you find them again in Properties > Modifiers.",
                help_title="Import & Framing",
                help_steps=(
                    "Move the pointer over the **3D Viewport**.",
                    "Press **Shift + A**, open **Frame By Plane** and click **Single Plane**.",
                    "Pick an image in the file browser and click **Single Plane** at the bottom right.",
                    "Press **Z**. In the **Effects** corner (bottom right) click **Crop**, or **Expand** for extra space.",
                    "Drag an **L corner** or a **side bar** on the edge of the plane. **Esc** cancels the drag.",
                ),
                help_notes=(
                    "Crop hides pixels without changing the original file.",
                    "Expand adds transparent canvas around the source image.",
                ),
            ),
            PageSpec(
                title="Mask and style the plane",
                subtitle="Draw a Grease Pencil mask, then add Pixelate from Modifiers.",
                icon="MASK",
                description=(
                    "Masks and image effects remain non-destructive. Every effect is a modifier:",
                    "reorder, disable or edit it later in Properties > Modifiers.",
                ),
                shortcut=(("KEY", "Z"), ("MASK", "Masks"), ("TEXT", "then"), ("EFFECT", "Modifiers > Add Modifier > Image")),
                tasks=(
                    TaskSpec("image_mask", "Add a Grease Pencil Mask", "MASK", "image_mask"),
                    TaskSpec("image_open_effects", "Open the Modifiers tab", "EFFECT", "effects_2d_open"),
                    TaskSpec("image_effect", "Add the Pixelate effect", "EFFECT", "image_effect"),
                ),
                pro_tip="Press Z for the quickest route: Masks sit in the bottom-left corner, Effects in the bottom-right one.",
                help_title="Grease Pencil Mask & Pixelate",
                help_steps=(
                    "Click the imported plane to select it.",
                    "Press **Z** and, in the **Masks** corner (bottom left), click the **Grease Pencil Mask** icon.",
                    "Paint the mask in **Draw Mode**, then switch back to **Object Mode** from the header mode menu.",
                    "In the **Properties** editor click the blue **wrench** tab: **Modifiers**.",
                    "Click **Add Modifier > Image** and pick **Pixelate & Mosaic** in the **Pixel & Print** column.",
                    "Adjust the pixel size in the new modifier panel.",
                ),
                help_notes=(
                    "From the viewport: Z > Effects > menu button under Expand > Image Effects.",
                    "Pixelate remains editable and can be restricted by the Grease Pencil mask.",
                ),
            ),
            PageSpec(
                title="Single Plane explored",
                subtitle="Keep experimenting or return to the tutorial library.",
                icon="CHECK",
                description=(
                    "You now have the essential single-image workflow: import, framing,",
                    "masking and non-destructive image effects.",
                ),
                tasks=(
                    TaskSpec("image_import", "Single Plane", "IMAGE", "image_import"),
                    TaskSpec("image_crop", "Crop / Expand", "CROP", "image_crop"),
                    TaskSpec("image_mask", "Mask", "MASK", "image_mask"),
                    TaskSpec("image_effect", "2D Effect", "EFFECT", "image_effect"),
                ),
                help_title="Single Plane Recap",
                help_steps=(
                    "Import: **Shift + A > Frame By Plane > Single Plane**.",
                    "Frame: **Z > Effects > Crop** or **Expand**, then drag the edge handles.",
                    "Mask: **Z > Masks**.",
                    "Effects: **Properties > Modifiers > Add Modifier > Image**.",
                ),
            ),
        ),
    ),
    "DRAW": RouteSpec(
        key="DRAW",
        title="Draw frame by frame on a plane",
        subtitle="Grease Pencil drawing with separate Stroke and Fill colors.",
        icon="DRAW",
        pages=(
            PageSpec(
                title="Add a drawing to your plane",
                subtitle="Create a Grease Pencil Drawing in front of a selected plane.",
                icon="DRAW",
                description=(
                    "The drawing follows the plane it was created from, so moving the",
                    "plane in depth keeps your animation aligned with the artwork.",
                ),
                shortcut=(("KEY", "Shift + A"), ("TEXT", "Frame By Plane"), ("DRAW", "Grease Pencil Drawing")),
                tasks=(
                    TaskSpec("draw_add", "Add a Grease Pencil Drawing", "DRAW", "draw_add"),
                    TaskSpec("draw_mode", "Enter Draw Mode", "DRAW", "draw_mode"),
                ),
                pro_tip="Select a Frame By Plane layer first: the drawing is placed and sized on that plane.",
                help_title="Grease Pencil Drawing",
                help_steps=(
                    "Click an image or color plane in the **3D Viewport** to select it.",
                    "Press **Shift + A**, open **Frame By Plane** and click **Grease Pencil Drawing**.",
                    "With the new drawing selected, press **Ctrl + Tab** or pick **Draw Mode** in the header.",
                ),
                help_notes=(
                    "Grease Pencil Drawing stays inactive in the menu until a plane is selected.",
                    "Each drawing keeps its own layers, keyframes and materials.",
                ),
            ),
            PageSpec(
                title="Stroke and Fill colors",
                subtitle="Paint with two vertex colors: one for lines, one for fills.",
                icon="PALETTE",
                description=(
                    "In Color Attribute mode the header shows a Stroke and a Fill swatch.",
                    "Both draws the line and fills the closed shape in one stroke.",
                ),
                shortcut=(("DRAW", "Header"), ("PALETTE", "Color Attribute"), ("TEXT", "Both")),
                tasks=(
                    TaskSpec("draw_vertex_color", "Switch to Color Attribute", "PALETTE", "draw_vertex_color"),
                    TaskSpec("draw_both", "Choose Both", "PALETTE", "draw_both"),
                    TaskSpec("draw_colors", "Pick a Stroke or Fill color", "PALETTE", "draw_colors"),
                ),
                pro_tip="X swaps Stroke and Fill. Hold Shift + X and move over the canvas to sample a color into Stroke.",
                help_title="Stroke & Fill Colors",
                help_steps=(
                    "In the **Draw Mode** header, click the **Color Attribute** icon next to the material.",
                    "In the **Stroke / Fill / Both** selector, click **Both**.",
                    "Click the **Stroke** swatch for the line color and the **Fill** swatch for the fill color.",
                ),
                help_notes=(
                    "X swaps the two colors; Shift + X samples the viewport into Stroke.",
                    "In Edit Mode the same swatches show every selected color and recolor it in one click.",
                ),
            ),
            PageSpec(
                title="Animate frame by frame",
                subtitle="Auto Keying creates a new drawing whenever you draw on an empty frame.",
                icon="ANIMATE",
                description=(
                    "Move to a new frame and draw: with Auto Keying on, a keyframe is created",
                    "for you. Hold < to scrub and check the motion without leaving Draw Mode.",
                ),
                shortcut=(("KEY", "Auto Keying"), ("KEY", "→ next frame"), ("DRAW", "Draw"), ("KEY", "hold <")),
                tasks=(
                    TaskSpec("draw_autokey", "Turn on Auto Keying", "ANIMATE", "draw_autokey"),
                    TaskSpec("draw_new_key", "Draw on a new frame", "ANIMATE", "draw_new_key"),
                    TaskSpec("draw_scrub", "Hold < to scrub", "LOOP", "", optional=True),
                    TaskSpec("draw_edit_colors", "Recolor strokes in Edit Mode", "PALETTE", "draw_edit_mode", optional=True),
                ),
                pro_tip="Release < and the playhead snaps back to the frame you started from, ready for the next drawing.",
                help_title="Frame by Frame",
                help_steps=(
                    "Turn on **Auto Keying**: the round record button in the **Timeline** header.",
                    "Press **→** (Right Arrow) to move a few frames forward.",
                    "Draw: your first stroke creates the new keyframe.",
                    "Hold **<** over the 3D Viewport and move the mouse to scrub; release to snap back.",
                    "Press **Tab** for **Edit Mode**, select strokes and change their **Stroke** or **Fill** swatch.",
                ),
                help_notes=(
                    "Additive Drawing copies the previous drawing into the new keyframe.",
                    "Hold < comes with the Better Timeline add-on.",
                    "Allow Negative Frames in Preferences lets the scrub go below frame 0.",
                ),
            ),
            PageSpec(
                title="Frame-by-frame drawing explored",
                subtitle="You are ready to animate on your planes.",
                icon="CHECK",
                description=(
                    "You added a drawing to a plane, painted with separate Stroke and",
                    "Fill colors and created keyframes by drawing.",
                ),
                tasks=(
                    TaskSpec("draw_add", "Drawing", "DRAW", "draw_add"),
                    TaskSpec("draw_both", "Stroke + Fill", "PALETTE", "draw_both"),
                    TaskSpec("draw_new_key", "Keyframes", "ANIMATE", "draw_new_key"),
                ),
                pro_tip="Combine drawings with Multiplane depth: each plane can carry its own animated layer.",
                help_title="Frame by Frame Recap",
                help_steps=(
                    "Select a plane, then **Shift + A > Frame By Plane > Grease Pencil Drawing**.",
                    "**Color Attribute** + **Both** for separate Stroke and Fill colors.",
                    "**Auto Keying** on, move to a new frame, draw.",
                    "Hold **<** to scrub the animation.",
                ),
            ),
        ),
    ),
    "COLOR": RouteSpec(
        key="COLOR",
        title="Create an animated Color Plane",
        subtitle="Build colors, gradients, animation and geometry effects.",
        icon="COLOR",
        pages=(
            PageSpec(
                title="Build a procedural Color Plane",
                subtitle="Add the plane, pick its color, then turn it into a gradient.",
                icon="COLOR",
                description=(
                    "A Color Plane needs no external image. It is useful for backgrounds,",
                    "graphic shapes, cards, matte elements and motion design.",
                ),
                shortcut=(("KEY", "Shift + A"), ("TEXT", "Frame By Plane"), ("COLOR", "Color Plane")),
                tasks=(
                    TaskSpec("color_open_creator", "Add a Color Plane", "COLOR", ""),
                    TaskSpec("color_generate", "Create the Color Plane", "COLOR", "color_generate"),
                    TaskSpec("color_open_settings", "Open Layer Settings", "PALETTE", "layer_settings_open"),
                    TaskSpec("color_edit", "Pick a new color", "PALETTE", "color_edit"),
                    TaskSpec("color_add_gradient", "Turn it into a gradient", "GRADIENT", "color_gradient"),
                    TaskSpec("color_gradient_edit", "Edit the gradient", "GRADIENT", "color_gradient_edit"),
                    TaskSpec("color_preview", "View it in Material Preview", "MATERIAL", "color_preview"),
                ),
                pro_tip="Solid shading shows a flat color: press Z and click Material to see the real gradient.",
                help_title="Color Plane",
                help_steps=(
                    "Press **Shift + A**, open **Frame By Plane** and click **Color Plane**. It appears right away.",
                    "In the **Properties** editor click the **Tool** tab (screwdriver and wrench, at the top).",
                    "Scroll to **Layer Settings**. In **Frame Appearance**, click the **Color** field and pick a color.",
                    "Click **Gradient**, next to Color, to blend two colors.",
                    "In **Color Ramp**, click a **color stop** to change it, or drag it. Open **Position** to move, scale or rotate.",
                    "Press **Z** and click **Material** to see the result.",
                ),
                help_notes=(
                    "Solid shading does not display the full material result.",
                    "Size, type and camera options are in the Adjust Last Operation panel, bottom left, right after creation.",
                ),
            ),
            PageSpec(
                title="Animate with procedural frames",
                subtitle="Add Color or Gradient frames, then add a mesh effect.",
                icon="ANIMATE",
                description=(
                    "Color Planes animate through their frames list. Each row keeps its own",
                    "color or gradient and its own duration; no keyframes are needed.",
                ),
                shortcut=(("PALETTE", "Layer Settings"), ("ANIMATE", "Color Plane Frames"), ("MESH", "Add Modifier > Mesh")),
                tasks=(
                    TaskSpec("color_add_frame", "Add a second frame", "ANIMATE", "color_animate"),
                    TaskSpec("color_open_mesh_effects", "Open the Modifiers tab", "MESH", "effects_3d_open"),
                    TaskSpec("color_mesh", "Add a mesh effect", "MESH", "color_mesh"),
                ),
                pro_tip="Mix Color, Gradient and Transparent rows: a Transparent row makes a visible pause or cut.",
                help_title="Frames & Mesh Effects",
                help_steps=(
                    "Select the Color Plane and open **Properties > Tool > Layer Settings**.",
                    "In **Color Plane Frames**, click **Make Multi Color Plane**: the plane gets a list of frames.",
                    "Use the **Color** or **Gradient** icon right of the list to add more rows.",
                    "Select a row and edit its color or gradient in **Frame Appearance**.",
                    "Set each row's duration, reorder or duplicate rows, then press **Space** to play.",
                    "Click the blue **wrench** tab (**Modifiers**), then **Add Modifier > Mesh**.",
                    "Pick a mesh effect such as **Extrude**, **Wind** or **Mesh Wiggle**.",
                ),
                help_notes=(
                    "Pressing I is not required: the ordered frames list drives the Color Plane animation.",
                    "From the viewport: Z > Effects > menu button under Expand > Mesh Effects.",
                    "Mesh effects preserve the procedural material.",
                ),
            ),
            PageSpec(
                title="Animated Color Plane explored",
                subtitle="The procedural workflow is ready for further design.",
                icon="CHECK",
                description=(
                    "You created a material-driven plane that can be animated and modified",
                    "geometrically without relying on an imported texture.",
                ),
                tasks=(
                    TaskSpec("color_generate", "Color Plane", "COLOR", "color_generate"),
                    TaskSpec("color_add_gradient", "Gradient", "GRADIENT", "color_gradient"),
                    TaskSpec("color_add_frame", "Animation", "ANIMATE", "color_animate"),
                    TaskSpec("color_mesh", "Mesh Effect", "MESH", "color_mesh"),
                ),
                help_title="Color Plane Recap",
                help_steps=(
                    "Create: **Shift + A > Frame By Plane > Color Plane**.",
                    "Color and gradient: **Properties > Tool > Layer Settings > Frame Appearance**.",
                    "Animation: **Color Plane Frames** rows.",
                    "Geometry: **Properties > Modifiers > Add Modifier > Mesh**.",
                ),
            ),
        ),
    ),
    "MULTIPLANE": RouteSpec(
        key="MULTIPLANE",
        title="Create a Multiplane Setup",
        subtitle="Import organized layers, set depth and build masks.",
        icon="MULTIPLANE",
        pages=(
            PageSpec(
                title="Prepare and import the artwork",
                subtitle="Use clear names; unsupported and temporary files are skipped.",
                icon="FOLDER",
                description=(
                    "Recommended example: 01_BG.png, 02_Mountains.png, 03_Character/0001.png,",
                    "04_Foreground.png. Numeric prefixes make the intended order explicit.",
                ),
                shortcut=(("KEY", "Shift + A"), ("TEXT", "Frame By Plane"), ("FOLDER", "Multiplane")),
                tasks=(
                    TaskSpec("multi_open_importer", "Open Multiplane", "MULTIPLANE", ""),
                    TaskSpec("multi_generate", "Import a folder of layers", "MULTIPLANE", "multi_generate"),
                ),
                help_title="Multiplane Import",
                help_steps=(
                    "Put one visual layer in each file, or one numbered sequence in each folder.",
                    "Name them with prefixes such as **01_BG**, **02_Midground**, **03_Character**, **04_FG**.",
                    "Press **Shift + A**, open **Frame By Plane** and click **Multiplane**.",
                    "Open the folder in the file browser and click **Multiplane** at the bottom right.",
                    "Read the import report to see what was imported and what was skipped.",
                ),
                help_notes=(
                    "Accepted: PNG, JPG, TIFF, EXR, numbered sequences and supported video formats.",
                    "Skipped: hidden files, thumbnails, temporary files, empty folders and unsupported formats.",
                ),
            ),
            PageSpec(
                title="Set the camera and create depth",
                subtitle="Spread the layers in space and keep their framing.",
                icon="CAMERA",
                description=(
                    "Place background, midground and foreground at different distances.",
                    "Scale layers as needed, then move the camera to preview parallax.",
                ),
                shortcut=(("CAMERA", "Create Camera"), ("KEY", "G / S"), ("KEY", "Z > Cursor to Selected")),
                tasks=(
                    TaskSpec("multi_open_camera", "Open Camera Setup", "CAMERA", ""),
                    TaskSpec("multi_camera", "Set an active camera", "CAMERA", "multi_camera"),
                    TaskSpec("multi_start_depth", "Move a layer", "DEPTH", ""),
                    TaskSpec("multi_depth", "Separate layers in depth", "DEPTH", "multi_depth"),
                ),
                pro_tip="Cursor to Selected from the Z Pie Menu makes local scaling and rotation around the chosen layer faster.",
                help_title="Camera & Depth",
                help_steps=(
                    "Click **Create Camera** in the guide, or keep the scene camera you already have.",
                    "Click one layer in the viewport and press **G** to move it away from the camera.",
                    "Press **S** to scale it back to the framing you want.",
                    "Repeat for the foreground and background layers.",
                    "Move the camera slightly to preview the parallax.",
                ),
                help_notes=(
                    "Close layers move faster; distant layers move more slowly.",
                    "Check the camera clipping range if a layer disappears.",
                ),
            ),
            PageSpec(
                title="Timing, effects and layer relationships",
                subtitle="Set the loop of animated layers, then add effects, clipping and holdout.",
                icon="LAYERS",
                description=(
                    "Animated layers can use independent timing and loop modes. Effects,",
                    "clipping masks and holdouts add depth and local compositing control.",
                ),
                shortcut=(("TEXT", "Properties"), ("PALETTE", "Tool"), ("TEXT", "or"), ("EFFECT", "Modifiers"), ("TEXT", "or"), ("KEY", "Z")),
                tasks=(
                    TaskSpec("multi_open_settings", "Open Layer Settings", "LOOP", "layer_settings_open"),
                    TaskSpec("multi_loop", "Set a loop mode", "LOOP", "multi_loop", optional=True),
                    TaskSpec("multi_open_effects", "Open the Modifiers tab", "EFFECT", "effects_2d_open"),
                    TaskSpec("multi_effect", "Add an effect to one layer", "EFFECT", "multi_effect"),
                    TaskSpec("multi_open_masks", "Find the masks", "MASK", "masks_open"),
                    TaskSpec("multi_clipping", "Clip to the layer below", "CLIP", "multi_clipping", optional=True),
                    TaskSpec("multi_holdout", "Create a holdout", "HOLDOUT", "multi_holdout", optional=True),
                ),
                pro_tip="Blur distant backgrounds, add atmospheric color, and use Grease Pencil holdouts for editable animated cut-outs.",
                help_title="Timing & Compositing",
                help_steps=(
                    "Select a video or sequence layer. In **Properties > Tool > Layer Settings > Animation**, choose **Loop** or **Ping-Pong**.",
                    "Click the blue **wrench** tab (**Modifiers**) and use **Add Modifier > Image**, for example **Gaussian Blur**.",
                    "Masks are in **Add Modifier > Mask**, or press **Z** and use the **Masks** corner.",
                    "In **Properties > Tool > Layers**, right-click the upper layer and choose **Enable Clipping Mask**.",
                    "Press **Z** and click the **Holdout** icon at the bottom to cut through the layers behind.",
                ),
                help_notes=(
                    "Different animated layers can use independent offsets, speeds and ranges.",
                    "Clipping and holdout relationships remain editable after creation.",
                ),
            ),
            PageSpec(
                title="Multiplane Setup explored",
                subtitle="The layered scene is ready for camera animation.",
                icon="CHECK",
                description=(
                    "You prepared layered artwork, generated the setup, created depth and",
                    "explored timing, effects and compositing relationships.",
                ),
                tasks=(
                    TaskSpec("multi_generate", "Multiplane", "MULTIPLANE", "multi_generate"),
                    TaskSpec("multi_camera", "Camera", "CAMERA", "multi_camera"),
                    TaskSpec("multi_depth", "Depth", "DEPTH", "multi_depth"),
                    TaskSpec("multi_effect", "Effects", "EFFECT", "multi_effect"),
                ),
                pro_tip="Animate a camera controller rather than every layer when you want a clean multiplane move.",
                help_title="Multiplane Recap",
                help_steps=(
                    "Prepare clearly named layers and sequences.",
                    "Import the folder: **Shift + A > Frame By Plane > Multiplane**.",
                    "Set the camera and spread the layers in depth with **G** and **S**.",
                    "Timing in **Properties > Tool**, effects and masks in **Properties > Modifiers** or **Z**.",
                ),
            ),
        ),
    ),
}


# -----------------------------------------------------------------------------
# Lightweight scene inspection

_IMAGE_BACKENDS = frozenset({"NATIVE_IMAGE", "NATIVE_SEQUENCE", "NATIVE_MOVIE"})
_CROP_PROPS = (
    "fbp_crop_left", "fbp_crop_right", "fbp_crop_top", "fbp_crop_bottom",
    "fbp_extend_left", "fbp_extend_right", "fbp_extend_top", "fbp_extend_bottom",
    "fbp_extend_mode",
)
_COLOR_PROPS = (
    "fbp_color_plane_mode", "fbp_color_plane_color",
    "fbp_gradient_mode", "fbp_gradient_kind", "fbp_gradient_color_a",
    "fbp_gradient_color_b", "fbp_gradient_reverse", "fbp_gradient_offset_x",
    "fbp_gradient_offset_y", "fbp_gradient_scale_x", "fbp_gradient_scale_y",
    "fbp_gradient_rotation",
)


def _safe_keys(data: Any) -> tuple[str, ...]:
    try:
        return tuple(str(key) for key in data.keys())
    except FBP_DATA_ERRORS:
        return ()


def _marker_score(data: Any) -> int:
    score = 0
    name = str(getattr(data, "name", "")).lower()
    if name.startswith("fbp") or "frame by plane" in name or "frame_by_plane" in name:
        score += 2
    for key in _safe_keys(data):
        low = key.lower()
        if low.startswith("fbp") or "frame_by_plane" in low or "frame by plane" in low:
            score += 3
    return score


def _is_fbp_object(obj: bpy.types.Object) -> bool:
    try:
        if is_fbp_layer_object(obj):
            return True
        resolved = fbp_resolve_rig_from_any_object(obj, context=bpy.context)
        if resolved is not None and is_fbp_layer_object(resolved):
            return True
    except FBP_DATA_ERRORS:
        pass
    if _marker_score(obj) > 0 or _marker_score(getattr(obj, "data", None)) > 0:
        return True
    try:
        return any(bool(getattr(col, "is_fbp_collection", False)) or _marker_score(col) > 0 for col in obj.users_collection)
    except FBP_DATA_ERRORS:
        return False


def _rig_target(obj: bpy.types.Object | None) -> bpy.types.Object | None:
    if obj is None:
        return None
    try:
        resolved = fbp_resolve_rig_from_any_object(obj, context=bpy.context)
    except FBP_DATA_ERRORS:
        resolved = None
    rig = resolved or obj
    try:
        return getattr(rig, "fbp_plane_target", None) or rig
    except FBP_DATA_ERRORS:
        return rig


def _material_objects(obj: bpy.types.Object) -> tuple[bpy.types.Object, ...]:
    target = _rig_target(obj)
    if target is obj or target is None:
        return (obj,)
    return (obj, target)


def _material_has_image(obj: bpy.types.Object) -> bool:
    for material_obj in _material_objects(obj):
        for slot in getattr(material_obj, "material_slots", ()):
            mat = getattr(slot, "material", None)
            if not mat or not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                if node.type == "TEX_IMAGE" and getattr(node, "image", None) is not None:
                    return True
    return False


def _material_has_gradient(obj: bpy.types.Object) -> bool:
    try:
        if bool(getattr(obj, "fbp_is_color_plane", False)) and str(getattr(obj, "fbp_color_plane_mode", "SOLID")) == "GRADIENT":
            return True
    except FBP_DATA_ERRORS:
        pass
    for material_obj in _material_objects(obj):
        for slot in getattr(material_obj, "material_slots", ()):
            mat = getattr(slot, "material", None)
            if not mat or not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                label = f"{node.name} {node.label}".lower()
                if node.type in {"TEX_GRADIENT", "VALTORGB"} or "gradient" in label:
                    return True
    return False


def _value_signature(value: Any) -> str:
    try:
        if isinstance(value, (bool, int, float, str)):
            return repr(value)
        if hasattr(value, "__len__") and not isinstance(value, (bytes, bytearray)):
            vals = tuple(round(float(v), 5) for v in value)
            return repr(vals)
    except FBP_DATA_ERRORS:
        pass
    try:
        return repr(value)
    except FBP_DATA_ERRORS:
        return "<?>"


def _custom_signature(data: Any, contains: tuple[str, ...] = ()) -> tuple[tuple[str, str], ...]:
    result: list[tuple[str, str]] = []
    for key in _safe_keys(data):
        low = key.lower()
        if contains and not any(token in low for token in contains):
            continue
        try:
            result.append((key, _value_signature(data.get(key))))
        except FBP_DATA_ERRORS:
            continue
    return tuple(sorted(result))


def _rna_signature(data: Any, names: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    result: list[tuple[str, str]] = []
    if data is None:
        return ()
    for name in names:
        if not hasattr(data, name):
            continue
        try:
            result.append((name, _value_signature(getattr(data, name))))
        except FBP_DATA_ERRORS:
            continue
    return tuple(result)


def _material_signature(obj: bpy.types.Object) -> tuple[Any, ...]:
    output: list[Any] = []
    for material_obj in _material_objects(obj):
        for slot in getattr(material_obj, "material_slots", ()):
            mat = getattr(slot, "material", None)
            if not mat:
                continue
            output.append(("diffuse", tuple(round(float(v), 5) for v in mat.diffuse_color)))
            if not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                node_sig: list[Any] = [node.type, node.name]
                node_sig.extend(
                    (socket.name, _value_signature(socket.default_value))
                    for socket in list(node.inputs)[:8]
                    if hasattr(socket, "default_value")
                )
                output.append(tuple(node_sig))
    return tuple(output)


def _transform_signature(obj: bpy.types.Object) -> tuple[float, ...]:
    return tuple(round(float(v), 5) for v in (*obj.location, *obj.rotation_euler, *obj.scale))


def _scene_fbp_objects(context: bpy.types.Context) -> tuple[bpy.types.Object, ...]:
    try:
        return tuple(iter_scene_fbp_rigs(context.scene, fallback=True))
    except FBP_DATA_ERRORS:
        return tuple(obj for obj in context.scene.objects if _is_fbp_object(obj))


def _possible_image_planes(context: bpy.types.Context, state: TutorialState) -> tuple[bpy.types.Object, ...]:
    del state
    result = []
    for rig in _scene_fbp_objects(context):
        try:
            backend = str(fbp_layer_backend_type(rig) or "")
        except FBP_DATA_ERRORS:
            backend = ""
        if backend in _IMAGE_BACKENDS or _material_has_image(rig):
            result.append(rig)
    return tuple(result)


def _possible_color_planes(context: bpy.types.Context, state: TutorialState) -> tuple[bpy.types.Object, ...]:
    del state
    return tuple(rig for rig in _scene_fbp_objects(context) if bool(getattr(rig, "fbp_is_color_plane", False)))


def _new_tutorial_rigs(objects: Iterable[bpy.types.Object], state: TutorialState) -> tuple[bpy.types.Object, ...]:
    return tuple(obj for obj in objects if obj.as_pointer() not in state.baseline_objects)


def _active_or_last(objects: Iterable[bpy.types.Object], context: bpy.types.Context) -> bpy.types.Object | None:
    items = tuple(objects)
    active = context.view_layer.objects.active
    try:
        active = fbp_resolve_rig_from_any_object(active, context=context) or active
    except FBP_DATA_ERRORS:
        pass
    if active in items:
        return active
    return items[-1] if items else None


def _activate_tutorial_color_rig(
    context: bpy.types.Context,
    state: TutorialState,
) -> bpy.types.Object | None:
    """Activate the Color Plane created during this tutorial session."""
    rig = _active_or_last(_new_tutorial_rigs(_possible_color_planes(context, state), state), context)
    if rig is None:
        return None
    context.view_layer.objects.active = rig
    rig.select_set(True)
    return rig


def _effect_ids(rig: bpy.types.Object, category: str | None = None) -> tuple[str, ...]:
    result: list[str] = []
    try:
        active_ids = tuple(fbp_effect_ids_for_rig(rig))
    except FBP_DATA_ERRORS:
        active_ids = tuple(
            str(getattr(item, "effect_id", "") or "")
            for item in tuple(getattr(rig, "fbp_effects", ()) or ())
            if str(getattr(item, "row_type", "EFFECT")) == "EFFECT"
        )
    for effect_id in active_ids:
        if not effect_id:
            continue
        if category is not None:
            definition = fbp_effect_definition(effect_id) or {}
            if str(definition.get("category", "2D") or "2D").upper() != category.upper():
                continue
            if category.upper() == "2D" and effect_id in {"CROP", "EXTEND"}:
                continue
        result.append(effect_id)
    return tuple(result)


# -----------------------------------------------------------------------------
# Tutorial state and detectors


@dataclass(slots=True)
class TutorialState:
    route_key: str | None = None
    page_index: int = 0
    completed: set[str] = field(default_factory=set)
    manual_completed: set[str] = field(default_factory=set)
    hitboxes: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)
    hover: str = ""
    baseline_objects: set[int] = field(default_factory=set)
    baseline_collections: set[int] = field(default_factory=set)
    baseline_modifiers: dict[int, int] = field(default_factory=dict)
    baseline_props: dict[int, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    baseline_materials: dict[int, tuple[Any, ...]] = field(default_factory=dict)
    baseline_transforms: dict[int, tuple[float, ...]] = field(default_factory=dict)
    anchors: dict[str, Any] = field(default_factory=dict)
    last_detection: float = 0.0
    # Offset from the default top-centre position, in region pixels at
    # scale 1.0, so a moved card keeps its place when the UI scale changes.
    offset: tuple[float, float] = (0.0, 0.0)
    collapsed: bool = False
    drag_origin: tuple[float, float, float, float] | None = None
    # Animation clock plus what the last drawn frame showed, so the draw
    # handler can tell a new step, a finished task or a finished guide apart.
    motion: Motion = field(default_factory=Motion)
    shown_content: tuple[Any, ...] | None = None
    shown_done: frozenset[str] = frozenset()
    shown_finished: bool = False
    content_direction: float = 1.0
    # Back/Next review finished steps without touching progress: the live
    # position (page_index + active_task) stays where the detectors left it,
    # and ``review_key`` names the earlier step shown instead. Keeping the two
    # apart is what lets Back stay back: the detection timer used to re-advance
    # a page whose steps were all done half a second after Back moved to it.
    review_key: str = ""
    # Guide left through Back on its first step: picking it again resumes it.
    paused_route: str = ""
    # Confetti plays once per run of a guide, not every time the last page
    # is shown again after a review.
    celebrated: bool = False
    # Steps passed with Skip, so the last card can say they were not done.
    skipped: set[str] = field(default_factory=set)

    def reset_baseline(self, context: bpy.types.Context) -> None:
        objects = tuple(context.scene.objects)
        self.baseline_objects = {obj.as_pointer() for obj in objects}
        self.baseline_collections = {col.as_pointer() for col in bpy.data.collections}
        self.baseline_modifiers = {obj.as_pointer(): len(obj.modifiers) for obj in objects}
        self.baseline_props = {obj.as_pointer(): _custom_signature(obj) for obj in objects}
        self.baseline_materials = {obj.as_pointer(): _material_signature(obj) for obj in objects}
        self.baseline_transforms = {obj.as_pointer(): _transform_signature(obj) for obj in objects}
        self.anchors.clear()

    @property
    def route(self) -> RouteSpec | None:
        return ROUTES.get(self.route_key or "")

    @property
    def page(self) -> PageSpec | None:
        route = self.route
        if not route:
            return None
        return route.pages[max(0, min(self.page_index, len(route.pages) - 1))]

    def task_is_done(self, task: TaskSpec) -> bool:
        return task.key in self.completed or task.key in self.manual_completed

    @property
    def active_task(self) -> TaskSpec | None:
        page = self.page
        if page is None:
            return None
        # Preserve the authored micro-step order. Optional actions remain in
        # sequence and expose an explicit Skip button instead of disappearing.
        for task in page.tasks:
            if not self.task_is_done(task):
                return task
        return None

    def enter_route(self, context: bpy.types.Context, route_key: str = "IMAGE") -> None:
        route_key = route_key if route_key in ROUTES else "IMAGE"
        paused, self.paused_route = self.paused_route, ""
        self.review_key = ""
        if paused == route_key:
            # Back from the first step only peeked at the guide list: picking
            # the same guide again resumes it, unless it was already finished.
            self.route_key = route_key
            if not _route_is_finished(self):
                return
        self.route_key = route_key
        self.page_index = 0
        self.celebrated = False
        self.completed.clear()
        self.manual_completed.clear()
        self.skipped.clear()
        self.reset_baseline(context)


Detector = Callable[[bpy.types.Context, TutorialState], bool]


def _detect_image_import(context: bpy.types.Context, state: TutorialState) -> bool:
    return bool(_new_tutorial_rigs(_possible_image_planes(context, state), state))


def _detect_crop_open(context: bpy.types.Context, state: TutorialState) -> bool:
    for rig in _new_tutorial_rigs(_possible_image_planes(context, state), state):
        if any(effect_id in {"CROP", "EXTEND"} for effect_id in _effect_ids(rig)):
            return True
    return False


def _detect_layer_settings_open(context: bpy.types.Context, state: TutorialState) -> bool:
    """Layer Settings is on screen: Properties > Tool, or a sidebar tab showing it."""
    del state
    categories = set(_layer_settings_categories(context))
    if not categories:
        return False
    screen = getattr(context, "screen", None)
    for area in tuple(getattr(screen, "areas", ()) or ()):
        try:
            if area.type == "PROPERTIES":
                if "Tool" in categories and str(area.spaces.active.context or "") == "TOOL":
                    return True
                continue
            if area.type != "VIEW_3D" or not bool(area.spaces.active.show_region_ui):
                continue
            region = next((item for item in area.regions if item.type == "UI"), None)
            if region is not None and str(region.active_panel_category) in categories:
                return True
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            continue
    return False


def _detect_effects_panel_open(context: bpy.types.Context) -> bool:
    """Properties > Modifiers is on screen: every effect and mask lives there."""
    screen = getattr(context, "screen", None)
    for area in tuple(getattr(screen, "areas", ()) or ()):
        if area.type != "PROPERTIES":
            continue
        try:
            if str(area.spaces.active.context or "") == "MODIFIER":
                return True
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            continue
    return False


def _detect_masks_open(context: bpy.types.Context, state: TutorialState) -> bool:
    del state
    return _detect_effects_panel_open(context)


def _detect_effects_2d_open(context: bpy.types.Context, state: TutorialState) -> bool:
    del state
    return _detect_effects_panel_open(context)


def _detect_effects_3d_open(context: bpy.types.Context, state: TutorialState) -> bool:
    del state
    return _detect_effects_panel_open(context)


def _detect_image_crop(context: bpy.types.Context, state: TutorialState) -> bool:
    anchor = state.anchors.get("image_crop")
    plane = _active_or_last(_new_tutorial_rigs(_possible_image_planes(context, state), state), context)
    if plane is None:
        return False
    current = _rna_signature(plane, _CROP_PROPS)
    return bool(anchor is not None and current != anchor)


def _detect_image_mask(context: bpy.types.Context, state: TutorialState) -> bool:
    for rig in _new_tutorial_rigs(_possible_image_planes(context, state), state):
        try:
            if gp_mask_canvas_for_rig(rig) is not None:
                return True
        except FBP_DATA_ERRORS:
            pass
    return False


def _detect_image_effect(context: bpy.types.Context, state: TutorialState) -> bool:
    for rig in _new_tutorial_rigs(_possible_image_planes(context, state), state):
        if "PIXELATE" in _effect_ids(rig, "2D"):
            return True
    return False


def _detect_color_generate(context: bpy.types.Context, state: TutorialState) -> bool:
    return bool(_new_tutorial_rigs(_possible_color_planes(context, state), state))


def _detect_color_edit(context: bpy.types.Context, state: TutorialState) -> bool:
    plane = _active_or_last(_new_tutorial_rigs(_possible_color_planes(context, state), state), context)
    anchor = state.anchors.get("color_values")
    return bool(plane is not None and anchor is not None and _rna_signature(plane, _COLOR_PROPS) != anchor)


def _detect_color_gradient(context: bpy.types.Context, state: TutorialState) -> bool:
    return any(_material_has_gradient(obj) for obj in _new_tutorial_rigs(_possible_color_planes(context, state), state))


def _detect_color_gradient_edit(context: bpy.types.Context, state: TutorialState) -> bool:
    plane = _active_or_last(_new_tutorial_rigs(_possible_color_planes(context, state), state), context)
    anchor = state.anchors.get("color_gradient_values")
    if plane is None or anchor is None:
        return False
    current = (_rna_signature(plane, _COLOR_PROPS), _material_signature(plane))
    return current != anchor


def _detect_color_preview(context: bpy.types.Context, state: TutorialState) -> bool:
    if not _new_tutorial_rigs(_possible_color_planes(context, state), state):
        return False
    screen = getattr(context, "screen", None)
    for area in tuple(getattr(screen, "areas", ()) or ()):
        if area.type != "VIEW_3D":
            continue
        try:
            if area.spaces.active.shading.type in {"MATERIAL", "RENDERED"}:
                return True
        except FBP_DATA_ERRORS:
            pass
    return False


def _detect_color_animate(context: bpy.types.Context, state: TutorialState) -> bool:
    anchors = state.anchors.get("color_frame_counts", {})
    for rig in _new_tutorial_rigs(_possible_color_planes(context, state), state):
        count = len(getattr(rig, "fbp_images", ()) or ())
        baseline = int(anchors.get(rig.as_pointer(), 1 if count else 0))
        if count >= 2 and count > baseline:
            return True
    return False


def _detect_color_mesh(context: bpy.types.Context, state: TutorialState) -> bool:
    anchors = state.anchors.get("color_3d_effects", {})
    for rig in _new_tutorial_rigs(_possible_color_planes(context, state), state):
        current = _effect_ids(rig, "3D")
        if len(current) > int(anchors.get(rig.as_pointer(), 0)):
            return True
    return False


def _detect_multi_generate(context: bpy.types.Context, state: TutorialState) -> bool:
    new_fbp = [obj for obj in _scene_fbp_objects(context) if obj.as_pointer() not in state.baseline_objects]
    if len(new_fbp) >= 2:
        return True
    try:
        if any(col.as_pointer() not in state.baseline_collections and bool(getattr(col, "is_fbp_collection", False)) for col in bpy.data.collections):
            return True
    except FBP_DATA_ERRORS:
        pass
    return False


def _detect_multi_camera(context: bpy.types.Context, state: TutorialState) -> bool:
    return bool(_new_tutorial_rigs(_scene_fbp_objects(context), state)) and context.scene.camera is not None


def _detect_multi_depth(context: bpy.types.Context, state: TutorialState) -> bool:
    objects = _new_tutorial_rigs(_scene_fbp_objects(context), state)
    anchors = state.anchors.get("multi_transforms", {})
    if len(objects) < 2 or not anchors:
        return False
    return any(_transform_signature(obj) != anchors.get(obj.as_pointer()) for obj in objects)


def _detect_multi_loop(context: bpy.types.Context, state: TutorialState) -> bool:
    for obj in _new_tutorial_rigs(_scene_fbp_objects(context), state):
        try:
            if str(getattr(obj, "fbp_loop_mode", "NONE") or "NONE").upper() not in {"", "NONE"}:
                return True
        except FBP_DATA_ERRORS:
            continue
    return False


def _detect_multi_effect(context: bpy.types.Context, state: TutorialState) -> bool:
    anchors = state.anchors.get("multi_effects", {})
    for obj in _new_tutorial_rigs(_scene_fbp_objects(context), state):
        if len(_effect_ids(obj)) > int(anchors.get(obj.as_pointer(), 0)):
            return True
    return False


def _detect_multi_clipping(context: bpy.types.Context, state: TutorialState) -> bool:
    for obj in _new_tutorial_rigs(_scene_fbp_objects(context), state):
        try:
            if getattr(obj, "fbp_clipping_mask_source", None) is not None and "CLIPPING_MASK" in _effect_ids(obj):
                return True
        except FBP_DATA_ERRORS:
            continue
    return False


def _detect_multi_holdout(context: bpy.types.Context, state: TutorialState) -> bool:
    for obj in _new_tutorial_rigs(_scene_fbp_objects(context), state):
        try:
            if rig_holdout_is_active(obj):
                return True
            if bool(getattr(obj, "fbp_is_color_plane", False)) and str(getattr(obj, "fbp_color_plane_mode", "")) == "HOLDOUT":
                return True
        except FBP_DATA_ERRORS:
            continue
    return False


def _draw_paint_context(context: bpy.types.Context):
    """Return (Grease Pencil object, color state, paint, Draw brush settings)."""
    obj = getattr(context, "object", None)
    try:
        if obj is None or obj.type != "GREASEPENCIL":
            return None, None, None, None
    except FBP_DATA_ERRORS:
        return None, None, None, None
    # Separate Stroke/Fill colors come from Better Grease Pencil.
    state = getattr(obj, "bgp_gp_vertex_color_state", None)
    try:
        paint = context.scene.tool_settings.gpencil_paint
        brush = paint.brush
        settings = getattr(brush, "gpencil_settings", None) if brush is not None else None
    except FBP_DATA_ERRORS:
        paint = settings = None
    return obj, state, paint, settings


def _draw_uses_vertex_color(paint: Any, settings: Any) -> bool:
    try:
        if settings is not None and bool(settings.pin_draw_mode):
            return str(settings.brush_draw_mode) == "VERTEXCOLOR"
        return str(paint.color_mode) == "VERTEXCOLOR"
    except FBP_DATA_ERRORS:
        return False


def _gp_keyframe_count(obj: Any) -> int:
    try:
        return sum(len(layer.frames) for layer in obj.data.layers)
    except FBP_DATA_ERRORS:
        return 0


def _changed_since_anchor(state: TutorialState, key: str, value: Any) -> bool:
    """Record ``value`` the first time; report a change on later checks."""
    if key not in state.anchors:
        state.anchors[key] = value
        return False
    return state.anchors[key] != value


def _detect_draw_add(context: bpy.types.Context, state: TutorialState) -> bool:
    for obj in tuple(context.scene.objects):
        try:
            if obj.type == "GREASEPENCIL" and obj.as_pointer() not in state.baseline_objects:
                return True
        except FBP_DATA_ERRORS:
            continue
    # An existing drawing chosen as the active object is just as good.
    obj, _state, _paint, _settings = _draw_paint_context(context)
    return obj is not None


def _detect_draw_mode(context: bpy.types.Context, state: TutorialState) -> bool:
    return str(getattr(context, "mode", "") or "") == "PAINT_GREASE_PENCIL"


def _detect_draw_vertex_color(context: bpy.types.Context, state: TutorialState) -> bool:
    _obj, _state, paint, settings = _draw_paint_context(context)
    return paint is not None and _draw_uses_vertex_color(paint, settings)


def _detect_draw_both(context: bpy.types.Context, state: TutorialState) -> bool:
    _obj, _state, _paint, settings = _draw_paint_context(context)
    try:
        return settings is not None and str(settings.stroke_type) == "BOTH"
    except FBP_DATA_ERRORS:
        return False


def _native_draw_colors(paint: Any):
    """Brush colors Blender itself stores (no Better Grease Pencil installed)."""
    brush = getattr(paint, "brush", None)
    if brush is None:
        return None
    return (
        tuple(round(float(value), 4) for value in brush.color),
        tuple(round(float(value), 4) for value in brush.secondary_color),
    )


def _detect_draw_colors(context: bpy.types.Context, state: TutorialState) -> bool:
    obj, color_state, paint, _settings = _draw_paint_context(context)
    if obj is None:
        return False
    try:
        if color_state is not None:
            colors = (
                tuple(round(float(value), 4) for value in color_state.stroke_color),
                tuple(round(float(value), 4) for value in color_state.fill_color),
            )
        else:
            colors = _native_draw_colors(paint)
            if colors is None:
                return False
    except FBP_DATA_ERRORS:
        return False
    return _changed_since_anchor(state, f"draw_colors:{obj.as_pointer()}", colors)


def _detect_draw_autokey(context: bpy.types.Context, state: TutorialState) -> bool:
    try:
        return bool(context.scene.tool_settings.use_keyframe_insert_auto)
    except FBP_DATA_ERRORS:
        return False


def _detect_draw_new_key(context: bpy.types.Context, state: TutorialState) -> bool:
    obj, _state, _paint, _settings = _draw_paint_context(context)
    if obj is None:
        return False
    key = f"draw_keys:{obj.as_pointer()}"
    count = _gp_keyframe_count(obj)
    if key not in state.anchors:
        state.anchors[key] = count
        return False
    return count > int(state.anchors[key])


def _detect_draw_edit_mode(context: bpy.types.Context, state: TutorialState) -> bool:
    return str(getattr(context, "mode", "") or "") == "EDIT_GREASE_PENCIL"


DETECTORS: dict[str, Detector] = {
    "draw_add": _detect_draw_add,
    "draw_mode": _detect_draw_mode,
    "draw_vertex_color": _detect_draw_vertex_color,
    "draw_both": _detect_draw_both,
    "draw_colors": _detect_draw_colors,
    "draw_autokey": _detect_draw_autokey,
    "draw_new_key": _detect_draw_new_key,
    "draw_edit_mode": _detect_draw_edit_mode,
    "crop_open": _detect_crop_open,
    "layer_settings_open": _detect_layer_settings_open,
    "masks_open": _detect_masks_open,
    "effects_2d_open": _detect_effects_2d_open,
    "effects_3d_open": _detect_effects_3d_open,
    "image_import": _detect_image_import,
    "image_crop": _detect_image_crop,
    "image_mask": _detect_image_mask,
    "image_effect": _detect_image_effect,
    "color_generate": _detect_color_generate,
    "color_edit": _detect_color_edit,
    "color_gradient": _detect_color_gradient,
    "color_gradient_edit": _detect_color_gradient_edit,
    "color_preview": _detect_color_preview,
    "color_animate": _detect_color_animate,
    "color_mesh": _detect_color_mesh,
    "multi_generate": _detect_multi_generate,
    "multi_camera": _detect_multi_camera,
    "multi_depth": _detect_multi_depth,
    "multi_loop": _detect_multi_loop,
    "multi_effect": _detect_multi_effect,
    "multi_clipping": _detect_multi_clipping,
    "multi_holdout": _detect_multi_holdout,
}


def _all_route_tasks(route: RouteSpec) -> tuple[TaskSpec, ...]:
    unique: dict[str, TaskSpec] = {}
    for page in route.pages:
        for task in page.tasks:
            unique.setdefault(task.key, task)
    return tuple(unique.values())


def _capture_completion_anchors(context: bpy.types.Context, state: TutorialState, task_key: str) -> None:
    if task_key in {"draw_both", "draw_vertex_color"}:
        # Colors picked from now on count for "Pick a Stroke or Fill color".
        _detect_draw_colors(context, state)
    elif task_key == "draw_autokey":
        _detect_draw_new_key(context, state)
    elif task_key == "image_import":
        plane = _active_or_last(_new_tutorial_rigs(_possible_image_planes(context, state), state), context)
        if plane:
            state.anchors["image_crop"] = _rna_signature(plane, _CROP_PROPS)
            state.anchors["image_2d_effects"] = {plane.as_pointer(): len(_effect_ids(plane, "2D"))}
    elif task_key == "color_generate":
        plane = _active_or_last(_new_tutorial_rigs(_possible_color_planes(context, state), state), context)
        if plane:
            state.anchors["color_values"] = _rna_signature(plane, _COLOR_PROPS)
            state.anchors["color_3d_effects"] = {plane.as_pointer(): len(_effect_ids(plane, "3D"))}
            frame_count = len(getattr(plane, "fbp_images", ()) or ())
            state.anchors["color_frame_counts"] = {plane.as_pointer(): 1 if frame_count else 0}
    elif task_key == "color_add_gradient":
        plane = _active_or_last(_new_tutorial_rigs(_possible_color_planes(context, state), state), context)
        if plane:
            state.anchors["color_gradient_values"] = (
                _rna_signature(plane, _COLOR_PROPS),
                _material_signature(plane),
            )
    elif task_key == "multi_generate":
        objects = _new_tutorial_rigs(_scene_fbp_objects(context), state)
        state.anchors["multi_transforms"] = {obj.as_pointer(): _transform_signature(obj) for obj in objects}
        state.anchors["multi_effects"] = {obj.as_pointer(): len(_effect_ids(obj)) for obj in objects}


def _update_progress(context: bpy.types.Context, state: TutorialState) -> None:
    route = state.route
    if route is None:
        return

    task = state.active_task
    if task is not None:
        detector = DETECTORS.get(task.detector)
        try:
            if detector is not None and detector(context, state):
                state.completed.add(task.key)
                _capture_completion_anchors(context, state, task.key)
        except (ReferenceError, RuntimeError, AttributeError, TypeError, ValueError):
            # Scene data may be edited while the timer is reading it. Retry on the
            # next detection tick instead of interrupting the user.
            pass
    _advance_completed_page(state)


def _progress_signature(state: TutorialState) -> tuple[Any, ...]:
    """What the timer can change on the card: route, page and finished steps."""
    return (state.route_key, state.page_index, len(state.completed), len(state.manual_completed))


def _advance_completed_page(state: TutorialState) -> bool:
    """Advance after every micro-step on the current page is done or skipped."""
    route = state.route
    page = state.page
    if route is None or page is None or state.page_index >= len(route.pages) - 1:
        return False
    if page.tasks and not all(state.task_is_done(task) for task in page.tasks):
        return False
    state.page_index += 1
    return True


_ROUTE_STEPS: dict[str, tuple[tuple[int, TaskSpec], ...]] = {}


def _route_steps(route: RouteSpec) -> tuple[tuple[int, TaskSpec], ...]:
    """Every step of a guide in order, as (page index, task).

    The summary page repeats earlier keys, so it adds no steps of its own.
    """
    steps = _ROUTE_STEPS.get(route.key)
    if steps is None:
        seen: set[str] = set()
        collected = []
        for page_index, page in enumerate(route.pages):
            for task in page.tasks:
                if task.key not in seen:
                    seen.add(task.key)
                    collected.append((page_index, task))
        steps = _ROUTE_STEPS[route.key] = tuple(collected)
    return steps


def _live_step_index(state: TutorialState) -> int:
    """Index of the first step still to do; the step count when all are done."""
    route = state.route
    if route is None:
        return 0
    steps = _route_steps(route)
    return next((index for index, (_page, task) in enumerate(steps) if not state.task_is_done(task)), len(steps))


def _review_step(state: TutorialState) -> tuple[int, int, TaskSpec] | None:
    """(step index, page index, task) of the step under review, if any."""
    route = state.route
    if route is None or not state.review_key:
        return None
    for index, (page_index, task) in enumerate(_route_steps(route)):
        if task.key == state.review_key:
            return index, page_index, task
    return None


def _shown_step(state: TutorialState) -> tuple[PageSpec | None, TaskSpec | None, bool]:
    """(page, task, reviewing) the card shows: the reviewed step or the live one."""
    review = _review_step(state)
    if review is not None:
        return state.route.pages[review[1]], review[2], True
    return state.page, state.active_task, False


def _shown_position(state: TutorialState) -> int:
    review = _review_step(state)
    return review[0] if review is not None else _live_step_index(state)


def _go_back(state: TutorialState) -> None:
    """One step back. Before the first step, back to the guide list."""
    route = state.route
    if route is None:
        return
    target = _shown_position(state) - 1
    if target < 0:
        state.paused_route = route.key
        state.route_key = None
        state.review_key = ""
        return
    state.review_key = _route_steps(route)[target][1].key


def _go_forward_in_review(state: TutorialState) -> bool:
    """Next while reviewing: the following step, then the live one. False if not reviewing."""
    review = _review_step(state)
    if review is None:
        state.review_key = ""
        return False
    target = review[0] + 1
    if target >= _live_step_index(state):
        state.review_key = ""
    else:
        state.review_key = _route_steps(state.route)[target][1].key
    return True


from .ui_icons import custom_icon_path_for_ui_key, ui_label_icon_kwargs

# -----------------------------------------------------------------------------
# Adaptive HUD drawing

_COLOR_SHADER = None
_IMAGE_SHADER = None
_TUTORIAL_ICON_IMAGES: dict[str, str] = {}
_TUTORIAL_ICON_TEXTURES: dict[str, tuple[int, Any]] = {}
_TUTORIAL_ICON_COLORSPACES = ("Non-Color", "Raw")
_IMAGE_SHADER_SUPPORTS_TINT = False

_CUSTOM_UI_KEYS = {
    "IMAGE": "menu.image_plane",
    "DRAW": "menu.gp_layer",
    "COLOR": "menu.color_plane",
    "MULTIPLANE": "menu.multiplane",
    "MASK": "layer.clipping_on",
    "CLIPPING": "layer.clipping_on",
    "HOLDOUT": "menu.holdout_plane",
    "MATERIAL": "menu.gradient_plane",
    "GRADIENT": "menu.gradient_plane",
    "ANIMATE": "menu.color_plane",
    "LOOP": "menu.video_plane",
    "MESH": "menu.cutout_plane",
    "EFFECT": "menu.gradient_plane",
    "CROP": "menu.image_plane",
    "CAMERA": "menu.multiplane",
    "FOLDER": "menu.multiplane",
    "DEPTH": "menu.multiplane",
}

_NATIVE_HELP_ICONS = {
    "KEY": "EVENT_SHIFT",
    "DRAW": "GREASEPENCIL",
    "TEXT": "RENDERLAYERS",
    "CHECK": "CHECKMARK",
    "CROP": "IMAGE_BACKGROUND",
    "MASK": "MOD_MASK",
    "EFFECT": "SHADERFX",
    "PALETTE": "COLOR",
    "GRADIENT": "COLOR",
    "MATERIAL": "SHADING_RENDERED",
    "ANIMATE": "RENDER_RESULT",
    "MESH": "MESH_DATA",
    "FOLDER": "FILE_FOLDER",
    "CAMERA": "CAMERA_DATA",
    "DEPTH": "FULLSCREEN_ENTER",
    "LOOP": "FILE_REFRESH",
    "CLIPPING": "CLIPUV_HLT",
    "HOLDOUT": "GHOST_DISABLED",
    "INFO": "INFO",
}

_FALLBACK_COLORS = {
    "panel": (0.135, 0.135, 0.135, 0.98),
    "header": (0.105, 0.105, 0.105, 0.99),
    "card": (0.18, 0.18, 0.18, 0.99),
    "card_hover": (0.24, 0.24, 0.24, 1.0),
    "accent": (0.19, 0.48, 0.80, 1.0),
    "text": (0.90, 0.90, 0.90, 1.0),
    "muted": (0.74, 0.74, 0.74, 1.0),
    "line": (0.04, 0.04, 0.04, 0.90),
    "success": (0.31, 0.68, 0.34, 1.0),
}


def _color_shader():
    global _COLOR_SHADER
    if _COLOR_SHADER is None:
        _COLOR_SHADER = gpu.shader.from_builtin("UNIFORM_COLOR")
    return _COLOR_SHADER


def _image_shader():
    global _IMAGE_SHADER, _IMAGE_SHADER_SUPPORTS_TINT
    if _IMAGE_SHADER is None:
        try:
            # Blender's IMAGE_COLOR built-in performs the texture-by-color
            # multiplication in its supported GPU backend. Unlike the removed
            # direct GPUShader constructor, this works on Blender 5.2 and keeps
            # monochrome PNG artwork theme-colored instead of raw white/black.
            _IMAGE_SHADER = gpu.shader.from_builtin("IMAGE_COLOR")
            _IMAGE_SHADER_SUPPORTS_TINT = True
        except (AttributeError, RuntimeError, SystemError, TypeError, ValueError):
            try:
                _IMAGE_SHADER = gpu.shader.from_builtin("IMAGE")
            except ValueError:
                _IMAGE_SHADER = gpu.shader.from_builtin("2D_IMAGE")
            _IMAGE_SHADER_SUPPORTS_TINT = False
    return _IMAGE_SHADER


def _theme_rgba(value: Any, fallback: tuple[float, float, float, float], *, alpha: float | None = None):
    try:
        result = tuple(float(component) for component in value)
        if len(result) == 3:
            result = (*result, fallback[3])
        if len(result) != 4:
            return fallback
        if alpha is not None:
            result = (*result[:3], alpha)
        return result
    except (TypeError, ValueError, ReferenceError):
        return fallback


def _mix_color(a, b, factor: float, *, alpha: float | None = None):
    t = max(0.0, min(1.0, float(factor)))
    result = tuple(float(a[index]) * (1.0 - t) + float(b[index]) * t for index in range(3))
    return (*result, float(alpha if alpha is not None else a[3]))


def _relative_luminance(color) -> float:
    def linear(component: float) -> float:
        value = max(0.0, min(1.0, float(component)))
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(component) for component in color[:3])
    return red * 0.2126 + green * 0.7152 + blue * 0.0722


def _contrast_ratio(foreground, background) -> float:
    lighter = max(_relative_luminance(foreground), _relative_luminance(background))
    darker = min(_relative_luminance(foreground), _relative_luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def _ensure_contrast(foreground, background, minimum: float = 4.5):
    candidate = tuple(float(value) for value in foreground)
    if _contrast_ratio(candidate, background) >= minimum:
        return candidate
    light = (0.96, 0.96, 0.96, candidate[3])
    dark = (0.035, 0.035, 0.035, candidate[3])
    return light if _contrast_ratio(light, background) >= _contrast_ratio(dark, background) else dark


def _theme_palette(context: bpy.types.Context) -> dict[str, tuple[float, float, float, float]]:
    """Read Blender's current widget theme so the HUD belongs to the host UI."""
    palette = dict(_FALLBACK_COLORS)
    try:
        widgets = context.preferences.themes[0].user_interface
        regular = widgets.wcol_regular
        tool = widgets.wcol_tool
        menu = widgets.wcol_menu
        palette.update({
            "panel": _theme_rgba(menu.inner, palette["panel"], alpha=0.98),
            "header": _theme_rgba(tool.inner, palette["header"], alpha=0.99),
            "card": _theme_rgba(regular.inner, palette["card"], alpha=0.99),
            "card_hover": _theme_rgba(regular.inner_sel, palette["card_hover"], alpha=1.0),
            "accent": _theme_rgba(tool.inner_sel, palette["accent"], alpha=1.0),
            "text": _theme_rgba(regular.text, palette["text"], alpha=1.0),
            "muted": _theme_rgba(menu.text, palette["muted"], alpha=0.88),
            "line": _theme_rgba(regular.outline, palette["line"], alpha=0.95),
        })
    except (AttributeError, IndexError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    palette["text"] = _ensure_contrast(palette["text"], palette["panel"], 4.5)
    palette["header_text"] = _ensure_contrast(palette["text"], palette["header"], 4.5)
    palette["card_text"] = _ensure_contrast(palette["text"], palette["card"], 4.5)
    muted = _mix_color(palette["card_text"], palette["card"], 0.24, alpha=0.92)
    palette["muted"] = _ensure_contrast(muted, palette["card"], 3.2)
    accent_label = _mix_color(palette["accent"], palette["card_text"], 0.40, alpha=1.0)
    palette["accent_label"] = _ensure_contrast(accent_label, palette["card"], 3.2)
    palette["accent_text"] = _ensure_contrast(palette["text"], palette["accent"], 4.5)
    palette["progress_active"] = (*palette["accent"][:3], 0.38)
    return palette


def _round_rect_points(x: float, y: float, w: float, h: float, radius: float, segments: int = 10):
    radius = max(0.0, min(float(radius), float(w) * 0.5, float(h) * 0.5))
    if radius <= 0.0:
        return ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
    points: list[tuple[float, float]] = []
    corners = (
        (x + radius, y + radius, math.pi, math.pi * 1.5),
        (x + w - radius, y + radius, math.pi * 1.5, math.tau),
        (x + w - radius, y + h - radius, 0.0, math.pi * 0.5),
        (x + radius, y + h - radius, math.pi * 0.5, math.pi),
    )
    for cx, cy, start, end in corners:
        for index in range(segments + 1):
            angle = start + (end - start) * (index / segments)
            points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return tuple(points)


# Opacity multiplier applied by every primitive below. Animations fade whole
# groups (the card, a sliding step, a chooser card) through ``_opacity``.
_OPACITY = 1.0


class _opacity:
    """Multiply the opacity of everything drawn inside the ``with`` block."""

    __slots__ = ("factor", "previous")

    def __init__(self, factor: float) -> None:
        self.factor = clamp01(float(factor))
        self.previous = 1.0

    def __enter__(self) -> None:
        global _OPACITY
        self.previous = _OPACITY
        _OPACITY = self.previous * self.factor

    def __exit__(self, *_exc) -> None:
        global _OPACITY
        _OPACITY = self.previous


def _faded(color) -> tuple[float, float, float, float]:
    alpha = color[3] if len(color) > 3 else 1.0
    return (color[0], color[1], color[2], alpha * _OPACITY)


def _fill(vertices, color, kind: str = "TRI_FAN") -> None:
    color = _faded(color)
    if color[3] <= 0.002:
        return
    shader = _color_shader()
    batch = batch_for_shader(shader, kind, {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_round_rect(x: float, y: float, w: float, h: float, radius: float, color) -> None:
    if w <= 0.0 or h <= 0.0:
        return
    perimeter = _round_rect_points(x, y, w, h, radius)
    _fill(((x + w * 0.5, y + h * 0.5), *perimeter, perimeter[0]), color)


def _prepare_tutorial_icon_image(image: bpy.types.Image | None) -> bpy.types.Image | None:
    """Load PNG UI artwork as straight-alpha, color-management-neutral data."""
    if image is None:
        return None
    try:
        image.alpha_mode = "STRAIGHT"
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    try:
        image.use_view_as_render = False
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    for colorspace_name in _TUTORIAL_ICON_COLORSPACES:
        try:
            image.colorspace_settings.name = colorspace_name
            break
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            continue
    return image


def _tutorial_image_identity(image) -> int:
    if image is None:
        return 0
    try:
        session_uid = int(getattr(image, "session_uid", 0) or 0)
        if session_uid > 0:
            return -session_uid
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    try:
        return int(image.as_pointer())
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return 0


def _load_tutorial_icon(ui_key: str) -> tuple[bpy.types.Image | None, Any | None]:
    path = custom_icon_path_for_ui_key(ui_key)
    if not path:
        return None, None

    # Keep only the datablock name between redraws. A live Image wrapper can be
    # invalidated by File > Open, Factory Settings or Undo/Main replacement.
    image_name = str(_TUTORIAL_ICON_IMAGES.get(path, "") or "")
    try:
        image = bpy.data.images.get(image_name) if image_name else None
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        image = None
    if image is None:
        try:
            image = bpy.data.images.load(path, check_existing=True)
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, OSError):
            _TUTORIAL_ICON_IMAGES.pop(path, None)
            _TUTORIAL_ICON_TEXTURES.pop(path, None)
            return None, None
        # Custom UI artwork is data, not scene color. It is drawn with straight
        # alpha so translucent anti-aliased edges do not turn into dark halos.
        image = _prepare_tutorial_icon_image(image)
        try:
            _TUTORIAL_ICON_IMAGES[path] = str(getattr(image, "name", "") or "")
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            _TUTORIAL_ICON_IMAGES.pop(path, None)

    image_identity = _tutorial_image_identity(image)
    texture_entry = _TUTORIAL_ICON_TEXTURES.get(path)
    texture = (
        texture_entry[1]
        if isinstance(texture_entry, tuple)
        and len(texture_entry) == 2
        and int(texture_entry[0] or 0) == image_identity
        else None
    )
    if texture is None:
        try:
            texture = gpu.texture.from_image(image)
        except (AttributeError, ReferenceError, RuntimeError, ValueError, TypeError):
            _TUTORIAL_ICON_TEXTURES.pop(path, None)
            return image, None
        _TUTORIAL_ICON_TEXTURES[path] = (image_identity, texture)
    return image, texture


def _draw_custom_icon(
    ui_key: str,
    x: float,
    y: float,
    box_w: float,
    box_h: float,
    tint=(1.0, 1.0, 1.0, 1.0),
) -> bool:
    image, texture = _load_tutorial_icon(ui_key)
    if image is None or texture is None or box_w <= 0.0 or box_h <= 0.0:
        return False
    try:
        image_w, image_h = int(image.size[0]), int(image.size[1])
    except (ReferenceError, TypeError, ValueError):
        return False
    if image_w <= 0 or image_h <= 0:
        return False
    ratio = image_w / image_h
    target_ratio = box_w / box_h
    if ratio >= target_ratio:
        draw_w = box_w
        draw_h = box_w / ratio
    else:
        draw_h = box_h
        draw_w = box_h * ratio
    draw_x = x + (box_w - draw_w) * 0.5
    draw_y = y + (box_h - draw_h) * 0.5
    shader = _image_shader()
    batch = batch_for_shader(
        shader,
        "TRI_FAN",
        {
            "pos": (
                (draw_x, draw_y),
                (draw_x + draw_w, draw_y),
                (draw_x + draw_w, draw_y + draw_h),
                (draw_x, draw_y + draw_h),
            ),
            "texCoord": ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)),
        },
    )
    shader.bind()
    if _IMAGE_SHADER_SUPPORTS_TINT:
        try:
            shader.uniform_float("color", tuple(float(value) for value in _faded(tint)))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass
    try:
        shader.uniform_sampler("image", texture)
    except (ValueError, TypeError):
        return False
    gpu.state.blend_set("ALPHA")
    try:
        batch.draw(shader)
    finally:
        gpu.state.blend_set("ALPHA")
    return True


def _set_font_size(size: int) -> None:
    try:
        blf.size(0, max(8, int(size)))
    except TypeError:
        blf.size(0, max(8, int(size)), 72)


def _text_dimensions(text: str, size: int) -> tuple[float, float]:
    _set_font_size(size)
    return blf.dimensions(0, str(text or ""))


def _draw_text(
    text: str,
    x: float,
    y: float,
    size: int,
    color: tuple[float, float, float, float],
    *,
    align: str = "LEFT",
) -> float:
    value = str(text or "")
    _set_font_size(size)
    width, _height = blf.dimensions(0, value)
    tx = x
    if align == "CENTER":
        tx -= width * 0.5
    elif align == "RIGHT":
        tx -= width
    blf.color(0, *_faded(color))
    blf.position(0, tx, y, 0)
    blf.draw(0, value)
    return width


def _ellipsize(text: str, max_width: float, size: int) -> str:
    value = " ".join(str(text or "").split())
    if not value or _text_dimensions(value, size)[0] <= max_width:
        return value
    suffix = "…"
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = value[:mid].rstrip() + suffix
        if _text_dimensions(candidate, size)[0] <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo].rstrip() + suffix


# Guidance text marks the keys to press and the names to click with **...**.
# The card draws those words in the guide's accent colour; the "?" help,
# which uses plain Blender labels, simply drops the marks.
_EMPHASIS_MARK = "**"
_GUIDANCE_MAX_LINES = 3

RichWord = tuple[tuple[str, bool], ...]


def _plain_text(text: str) -> str:
    return str(text or "").replace(_EMPHASIS_MARK, "")


def _rich_words(text: str) -> list[RichWord]:
    """Split marked text into words, each a run list of (text, emphasised)."""
    words: list[RichWord] = []
    emphasised = False
    for raw in str(text or "").split():
        runs: list[tuple[str, bool]] = []
        for index, part in enumerate(raw.split(_EMPHASIS_MARK)):
            if index:
                emphasised = not emphasised
            if part:
                runs.append((part, emphasised))
        if runs:
            words.append(tuple(runs))
    return words


def _rich_word_text(word: RichWord) -> str:
    return "".join(part for part, _emphasised in word)


def _wrap_rich(text: str, max_width: float, size: int, max_lines: int | None = None) -> list[list[RichWord]]:
    """Wrap marked text to ``max_width``, keeping each word's emphasis."""
    words = _rich_words(text)
    lines: list[list[RichWord]] = []
    current: list[RichWord] = []
    for word in words:
        candidate = " ".join(_rich_word_text(item) for item in (*current, word))
        if not current or _text_dimensions(candidate, size)[0] <= max_width:
            current.append(word)
            continue
        lines.append(current)
        current = [word]
    if current:
        lines.append(current)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        suffix = "…"
        while last:
            text_w = _text_dimensions(" ".join(_rich_word_text(item) for item in last) + suffix, size)[0]
            if text_w <= max_width or len(last) == 1:
                break
            last.pop()
        if last:
            last[-1] = (*last[-1], (suffix, last[-1][-1][1]))
    return lines


def _draw_rich_lines(
    lines: Iterable[list[RichWord]],
    x: float,
    y: float,
    size: int,
    color: tuple[float, float, float, float],
    emphasis_color: tuple[float, float, float, float],
    line_height: float,
) -> float:
    space = _text_dimensions(" ", size)[0]
    cursor_y = y
    for line in lines:
        cursor_x = x
        for word in line:
            for part, emphasised in word:
                cursor_x += _draw_text(part, cursor_x, cursor_y, size, emphasis_color if emphasised else color)
            cursor_x += space
        cursor_y -= line_height
    return cursor_y


def _inside(rect: tuple[float, float, float, float], x: float, y: float) -> bool:
    rx, ry, rw, rh = rect
    return rx <= x <= rx + rw and ry <= y <= ry + rh


def _ui_scale(context: bpy.types.Context) -> float:
    """Blender's UI scale factor (Resolution Scale times the display's pixel density).

    ``system.dpi`` is 72 at a scale of 1.0, so this matches the factor Blender
    applies to its own widgets and text.
    """
    system = context.preferences.system
    try:
        return max(0.25, float(system.dpi) / 72.0)
    except (AttributeError, TypeError, ValueError):
        return max(0.25, float(getattr(system, "ui_scale", 1.0) or 1.0))


_ROUTE_SHORT_LABELS = {
    "IMAGE": "Single Plane",
    "DRAW": "Frame by Frame",
    "COLOR": "Color Plane",
    "MULTIPLANE": "Multiplane",
}

_ROUTE_ICON_UI_KEYS = {
    "IMAGE": "menu.image_plane",
    "DRAW": "menu.gp_layer",
    "COLOR": "menu.color_plane",
    "MULTIPLANE": "menu.multiplane",
}

_ROUTE_CARD_DETAILS = {
    "IMAGE": "Import · crop · mask · 2D FX",
    "DRAW": "Draw · Stroke + Fill · keys · scrub",
    "COLOR": "Color · gradient · animation · mesh",
    "MULTIPLANE": "Camera · depth · loop · masks",
}

# Guidance is drawn under the step title. Words between ** are drawn in the
# guide's accent colour: the keys to press and the names to click.
_TASK_GUIDANCE = {
    "draw_add": "Click a plane to select it, then press **Shift + A** and choose **Frame By Plane > Grease Pencil Drawing**.",
    "draw_mode": "With the drawing selected, press **Ctrl + Tab** or pick **Draw Mode** in the header.",
    "draw_vertex_color": "In the **Draw Mode** header, click the **Color Attribute** icon next to the material.",
    "draw_both": "In the **Stroke / Fill / Both** selector click **Both**: one stroke draws the line and fills it.",
    "draw_colors": "Click the **Stroke** swatch for the line color, or the **Fill** swatch for the inside.",
    "draw_autokey": "Click the round **Auto Keying** button in the **Timeline** header, so drawing creates keyframes.",
    "draw_new_key": "Press **→** to move to an empty frame, then draw a stroke.",
    "draw_scrub": "Hold **<** over the 3D Viewport and move the mouse; release to snap back.",
    "draw_edit_colors": "Press **Tab** for **Edit Mode**, select strokes and change their **Stroke** or **Fill** swatch.",
    "image_open_importer": "Hover the **3D Viewport**, press **Shift + A** and choose **Frame By Plane > Single Plane**.",
    "image_import": "Pick an **image** or a **video**, then click **Single Plane** at the bottom right of the file browser. **?** explains every option.",
    "image_open_crop": "Press **Z** over the viewport. In the **Effects** corner, bottom right, click **Crop** (or **Expand** for extra space).",
    "image_crop": "Drag an **L corner** or a **side bar** on the edge of the plane. **Esc** cancels the drag.",
    "image_open_masks": "Press **Z** and look at the **Masks** corner, bottom left.",
    "image_mask": "Press **Z** and click the **Grease Pencil Mask** icon in the **Masks** corner, bottom left. Then paint the mask.",
    "image_open_effects": "In the **Properties** editor click the blue **wrench** tab: **Modifiers**.",
    "image_effect": "Click **Add Modifier > Image** and choose **Pixelate & Mosaic** in the **Pixel & Print** column.",
    "color_open_creator": "Press **Shift + A** and choose **Frame By Plane > Color Plane**. The plane appears right away.",
    "color_generate": "Press **Shift + A** and choose **Frame By Plane > Color Plane**, or click the button below.",
    "color_open_settings": "In the **Properties** editor click the **Tool** tab (screwdriver and wrench, at the top) and find **Layer Settings**.",
    "color_edit": "In **Layer Settings > Frame Appearance**, click the **Color** field and pick a new color.",
    "color_add_gradient": "In **Frame Appearance**, click **Gradient** next to **Color**: the plane now blends two colors.",
    "color_gradient_edit": "In **Color Ramp**, click a **color stop** to change its color, or drag it. **Position** moves, scales and rotates the gradient.",
    "color_preview": "Press **Z** and click **Material**, on the right. **Solid** shading does not show the gradient.",
    "color_add_frame": "In **Color Plane Frames**, click **Make Multi Color Plane**. The **Color** and **Gradient** icons right of the list add more rows.",
    "color_open_mesh_effects": "In the **Properties** editor click the blue **wrench** tab: **Modifiers**.",
    "color_mesh": "Click **Add Modifier > Mesh** and pick an effect, such as **Extrude** or **Wind**.",
    "multi_open_importer": "Press **Shift + A** and choose **Frame By Plane > Multiplane**.",
    "multi_generate": "Open a folder with at least **two layers** and click **Multiplane** at the bottom right. **?** explains the options.",
    "multi_open_camera": "Click **Create Camera** below to frame a new camera on the layers. Your scene camera works too.",
    "multi_camera": "Confirm **Create Camera** with **OK**, or keep the scene camera: the guide moves on by itself.",
    "multi_start_depth": "Click one layer in the viewport and press **G** to move it. Click to confirm.",
    "multi_depth": "Push the background **away from the camera** and bring the foreground **closer**. **S** rescales a layer.",
    "multi_open_settings": "In the **Properties** editor click the **Tool** tab (screwdriver and wrench, at the top) and find **Layer Settings**.",
    "multi_loop": "Select a **sequence** or **video** layer. In **Layer Settings > Animation**, choose **Loop** or **Ping-Pong**.",
    "multi_open_effects": "With a layer selected, click the blue **wrench** tab in **Properties**: **Modifiers**.",
    "multi_effect": "Click **Add Modifier > Image** and pick an effect, such as **Gaussian Blur** on a distant layer.",
    "multi_open_masks": "Masks are in **Add Modifier > Mask**. In the viewport, press **Z**: the **Masks** corner is bottom left.",
    "multi_clipping": "In **Properties > Tool > Layers**, right-click the **upper** layer and choose **Enable Clipping Mask**.",
    "multi_holdout": "Select a layer, press **Z** and click the **Holdout** icon at the bottom: it cuts through the layers behind.",
}

_TASK_ACTION_LABELS = {
    "draw_add": "Add Drawing",
    "draw_mode": "Enter Draw Mode",
    "draw_vertex_color": "Use Color Attribute",
    "draw_both": "Choose Both",
    "draw_colors": "Pick Stroke Color",
    "draw_autokey": "Turn On Auto Keying",
    "draw_new_key": "Go to Next Frame",
    "draw_scrub": "Hold < in the Viewport",
    "draw_edit_colors": "Enter Edit Mode",
    "image_open_importer": "Open Single Plane",
    "image_import": "Add Single Plane",
    "image_open_crop": "Open Z Menu",
    "image_crop": "Open Z Menu",
    "image_open_masks": "Open Z Menu",
    "image_mask": "Open Z Menu",
    "image_open_effects": "Open Modifiers",
    "image_effect": "Add Pixelate",
    "color_open_creator": "Add Color Plane",
    "color_generate": "Add Color Plane",
    "color_open_settings": "Open Layer Settings",
    "color_edit": "Open Layer Settings",
    "color_add_gradient": "Switch to Gradient",
    "color_gradient_edit": "Open Layer Settings",
    "color_preview": "Material Preview",
    "color_add_frame": "Add Color Frame",
    "color_open_mesh_effects": "Open Modifiers",
    "color_mesh": "Open Modifiers",
    "multi_open_importer": "Open Multiplane",
    "multi_generate": "Open Multiplane",
    "multi_open_camera": "Create Camera",
    "multi_camera": "Create Camera",
    "multi_start_depth": "Move Selected Layer",
    "multi_depth": "Move Selected Layer",
    "multi_open_settings": "Open Layer Settings",
    "multi_loop": "Open Layer Settings",
    "multi_open_effects": "Open Modifiers",
    "multi_effect": "Open Modifiers",
    "multi_open_masks": "Open Modifiers",
    "multi_clipping": "Open Layers",
    "multi_holdout": "Open Z Menu",
}

# The HOW path under the guidance: key caps and the names to click, in order.
_TASK_SHORTCUTS = {
    "draw_add": "Select a plane  >  Shift + A  >  Frame By Plane  >  Grease Pencil Drawing",
    "draw_mode": "Ctrl + Tab  >  Draw Mode",
    "draw_vertex_color": "Header  >  Color Attribute",
    "draw_both": "Header  >  Both",
    "draw_colors": "Header  >  Stroke / Fill swatch",
    "draw_autokey": "Timeline  >  Auto Keying",
    "draw_new_key": "→  >  Draw",
    "draw_scrub": "Hold <",
    "draw_edit_colors": "Tab  >  Select  >  Stroke / Fill",
    "image_open_importer": "Shift + A  >  Frame By Plane  >  Single Plane",
    "image_import": "Pick a file  >  Single Plane",
    "image_open_crop": "Z  >  Effects  >  Crop / Expand",
    "image_crop": "Drag a corner or a side bar",
    "image_open_masks": "Z  >  Masks",
    "image_mask": "Z  >  Masks  >  Grease Pencil Mask",
    "image_open_effects": "Properties  >  Modifiers (wrench)",
    "image_effect": "Add Modifier  >  Image  >  Pixelate & Mosaic",
    "color_open_creator": "Shift + A  >  Frame By Plane  >  Color Plane",
    "color_generate": "Shift + A  >  Frame By Plane  >  Color Plane",
    "color_open_settings": "Properties  >  Tool  >  Layer Settings",
    "color_edit": "Frame Appearance  >  Color",
    "color_add_gradient": "Frame Appearance  >  Gradient",
    "color_gradient_edit": "Frame Appearance  >  Color stops / Position",
    "color_preview": "Z  >  Material",
    "color_add_frame": "Color Plane Frames  >  Make Multi Color Plane",
    "color_open_mesh_effects": "Properties  >  Modifiers (wrench)",
    "color_mesh": "Add Modifier  >  Mesh  >  Extrude",
    "multi_open_importer": "Shift + A  >  Frame By Plane  >  Multiplane",
    "multi_generate": "Pick a folder  >  Multiplane",
    "multi_open_camera": "Create Camera",
    "multi_camera": "Create Camera  >  OK",
    "multi_start_depth": "Click a layer  >  G",
    "multi_depth": "G  >  Move away from the camera  >  S",
    "multi_open_settings": "Properties  >  Tool  >  Layer Settings",
    "multi_loop": "Layer Settings  >  Animation  >  Loop",
    "multi_open_effects": "Properties  >  Modifiers (wrench)",
    "multi_effect": "Add Modifier  >  Image  >  Gaussian Blur",
    "multi_open_masks": "Add Modifier  >  Mask",
    "multi_clipping": "Tool  >  Layers  >  Right-click  >  Enable Clipping Mask",
    "multi_holdout": "Z  >  Holdout",
}


def _shortcut_text(page: PageSpec) -> str:
    return "  >  ".join(label for _kind, label in page.shortcut)


# Steps that happen inside Layer Settings. The guide points to the Tool tab
# of the Properties editor; when Preferences hide Layer Settings there, the
# path names the Preferences switch that brings it back.
_LAYER_SETTINGS_TASKS = frozenset({
    "color_open_settings", "color_edit", "color_add_gradient", "color_gradient_edit",
    "color_add_frame", "multi_open_settings", "multi_loop",
})


def _layer_settings_unavailable_path(context: bpy.types.Context) -> str:
    """Preferences path that shows Layer Settings in Properties > Tool, or ""."""
    prefs = _tutorial_preferences(context)
    if prefs is None:
        return ""
    if not bool(getattr(prefs, "show_panel_layer_settings", True)):
        return "Preferences  >  Interface  >  Visible Control Panels  >  Layer Settings"
    if not bool(getattr(prefs, "show_control_panel_properties", True)):
        return "Preferences  >  Interface  >  Control Panel Position  >  Properties"
    return ""


def _task_shortcut_text(context: bpy.types.Context, task: TaskSpec, page: PageSpec) -> str:
    if task.key in _LAYER_SETTINGS_TASKS:
        missing = _layer_settings_unavailable_path(context)
        if missing:
            return missing
    return _TASK_SHORTCUTS.get(task.key, _shortcut_text(page))


def _route_is_finished(state: TutorialState) -> bool:
    route = state.route
    return bool(
        route and not state.review_key and state.page_index == len(route.pages) - 1 and state.active_task is None
    )


def _route_progress(state: TutorialState) -> tuple[int, int, float]:
    route = state.route
    if route is None:
        return 0, 0, 0.0
    tasks = _all_route_tasks(route)
    total = len(tasks)
    completed = sum(1 for task in tasks if state.task_is_done(task))
    review = _review_step(state)
    if review is not None:
        current = review[0] + 1
    else:
        current = min(total, completed + (1 if state.active_task is not None else 0))
    return current, total, (completed / total if total else 1.0)


# Compact top-center tutorial HUD.  The guide deliberately exposes only the
# current action so it can stay open while the viewport remains fully usable.
_CHOOSER_ROUTES = ("IMAGE", "MULTIPLANE", "COLOR", "DRAW")
_SHORTCUT_SEPARATOR = "  >  "
_KEY_NAMES = frozenset({
    "Shift", "Ctrl", "Alt", "Tab", "Esc", "Enter", "Space", "Del",
    "Hold", "→", "←", "↑", "↓", "<", "N", "Z", "G", "S", "X", "I", "A",
})


def _unit_circle(segments: int) -> tuple[tuple[float, float], ...]:
    cached = _UNIT_CIRCLES.get(segments)
    if cached is None:
        cached = tuple(
            (math.cos(math.tau * index / segments), math.sin(math.tau * index / segments))
            for index in range(segments + 1)
        )
        _UNIT_CIRCLES[segments] = cached
    return cached


_UNIT_CIRCLES: dict[int, tuple[tuple[float, float], ...]] = {}


def _draw_circle(cx: float, cy: float, radius: float, color, segments: int = 24) -> None:
    if radius <= 0.0:
        return
    _fill(((cx, cy), *((cx + c * radius, cy + s * radius) for c, s in _unit_circle(segments))), color)


def _draw_ring(cx: float, cy: float, radius: float, width: float, color, segments: int = 32) -> None:
    """Circle outline: the ripple around a step that was just completed."""
    inner = max(0.0, radius - width)
    if radius <= 0.0 or width <= 0.0:
        return
    strip = []
    for c, s in _unit_circle(segments):
        strip.append((cx + c * radius, cy + s * radius))
        strip.append((cx + c * inner, cy + s * inner))
    _fill(strip, color, "TRI_STRIP")


def _is_key_label(label: str) -> bool:
    """Return True for keyboard shortcuts ("Shift + A", "G", "Hold <")."""
    tokens = [token for token in label.replace("+", " ").split() if token]
    return bool(tokens) and all(token in _KEY_NAMES or len(token) == 1 for token in tokens)


# Compact tutorial card. It starts top-centre below the viewport header, can
# be dragged by its title bar and collapsed to the title bar alone, so the
# viewport stays usable while the guide is open. Details live behind "?".
_HUD_TOP_CLEARANCE = 44.0
_COLLAPSED_WIDTH = 420.0


def _compute_hud(
    context: bpy.types.Context, region: bpy.types.Region, state: TutorialState, *, animated: bool = False,
) -> dict[str, Any]:
    """Card layout. ``animated`` lets the height glide to its new size.

    Only the draw handler animates; hit-testing and clamping use the final
    size so a drop or a click never depends on where a glide currently is.
    """
    scale = _ui_scale(context)
    region_w = max(1.0, float(region.width))
    region_h = max(1.0, float(region.height))
    margin = min(8.0 * scale, max(2.0, min(region_w, region_h) * 0.05))
    header_h = 30.0 * scale
    pad = 10.0 * scale
    control_h = 24.0 * scale
    hud = {
        "mode": "CHOOSER" if state.route is None else "STEP",
        "scale": scale,
        "header_h": header_h,
        "pad": pad,
        "palette": _hud_palette(context, state.route.key if state.route is not None else ""),
        "heading_size": max(7, round(13 * scale)),
        "title_size": max(7, round(12 * scale)),
        "body_size": max(6, round(11 * scale)),
        "small_size": max(6, round(10 * scale)),
        "caption_size": max(5, round(9 * scale)),
        "line_h": 14.0 * scale,
    }
    if state.collapsed:
        # The bar is wider than the open card: the step name gets room, and
        # the change of shape reads as "minimised" at a glance.
        width, height = _COLLAPSED_WIDTH * scale, header_h
    elif state.route is None:
        width, height = 340.0 * scale, header_h + 150.0 * scale
    else:
        width = 340.0 * scale
        hud["content_w"] = width - pad * 2.0
        height = header_h + _step_body_height(state, hud) + control_h + pad * 2.0
    width = min(width, max(1.0, region_w - margin * 2.0))
    height = min(height, max(1.0, region_h - margin * 2.0))
    if animated:
        # The top edge stays put (default_y below is measured from the top),
        # so the card unrolls downwards and rolls back up on collapse; the
        # width glides around the centre between card and bar.
        height = max(min(header_h, height), state.motion.value("height", height, _CARD_RESIZE_SECONDS))
        width = max(1.0, state.motion.value("width", width, _CARD_RESIZE_SECONDS))
    header_h = min(header_h, height)
    default_x = (region_w - width) * 0.5
    default_y = region_h - height - _HUD_TOP_CLEARANCE * scale
    x = default_x + state.offset[0] * scale
    y = default_y + state.offset[1] * scale
    x = max(margin, min(region_w - width - margin, x))
    y = max(margin, min(region_h - height - margin, y))

    button = 20.0 * scale
    gap = 4.0 * scale
    header_control_y = y + height - header_h + (header_h - button) * 0.5
    right = x + width - 6.0 * scale
    # The bar has no "–": clicking the bar itself opens the card again, so
    # "?" moves into the slot the collapse button leaves free.
    slots = [(right - button * (index + 1) - gap * index, header_control_y, button, button) for index in range(3)]
    controls = {"close": slots[0]}
    if state.collapsed:
        controls["help"] = slots[1]
    else:
        controls["collapse"] = slots[1]
        controls["help"] = slots[2]
    footer_y = y + pad
    back_w = 58.0 * scale
    next_w = 58.0 * scale
    controls["back"] = (x + pad, footer_y, back_w, control_h)
    controls["next"] = (x + width - pad - next_w, footer_y, next_w, control_h)
    action_rect = None
    if not state.collapsed and state.route is not None and _shown_step(state)[1] is not None:
        action_left = controls["back"][0] + back_w + gap * 2.0
        action_right = controls["next"][0] - gap * 2.0
        action_rect = (action_left, footer_y, max(1.0, action_right - action_left), control_h)
    first_control = controls["help"][0] if state.route is not None else controls.get("collapse", controls["close"])[0]
    hud.update({
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "default_x": default_x,
        "default_y": default_y,
        "margin": margin,
        "header_h": header_h,
        "content_x": x + pad,
        "content_w": width - pad * 2.0,
        "footer_top": footer_y + control_h,
        "action_rect": action_rect,
        "controls": controls,
        "drag_rect": (x, y + height - header_h, max(1.0, first_control - x - gap), header_h),
    })
    return hud


def _step_guidance(state: TutorialState) -> tuple[str, str]:
    _page, task, _reviewing = _shown_step(state)
    if task is not None:
        return task.label, _TASK_GUIDANCE.get(task.key, "Complete this action in Blender to continue.")
    if _route_is_finished(state):
        skipped = sum(1 for _page, step in _route_steps(state.route) if step.key in state.skipped)
        if skipped:
            noun = "step was" if skipped == 1 else "steps were"
            return "Guide complete", f"{skipped} {noun} skipped. Press Back to review them, or pick another guide."
        return "Guide complete", "Every action was detected. Pick another guide or review earlier steps."
    return "Step complete", "Press Next to continue, or Back to review this step."


def _step_body_height(state: TutorialState, hud: dict[str, Any]) -> float:
    """Height of the step body: progress, title, guidance and the HOW path."""
    scale = hud["scale"]
    page, task, _reviewing = _shown_step(state)
    if page is None:
        return 0.0
    _title, guidance = _step_guidance(state)
    lines = len(_wrap_rich(guidance, hud["content_w"], hud["small_size"], max_lines=_GUIDANCE_MAX_LINES))
    height = 10.0 * scale + 3.0 * scale + 14.0 * scale + hud["heading_size"] + lines * hud["line_h"]
    shortcut = _task_shortcut_text(bpy.context, task, page) if task is not None else ""
    if shortcut:
        height += 8.0 * scale + _draw_shortcut_chips(hud, shortcut, 0.0, 0.0, hud["content_w"], measure=True)
    return height


# Apple-style system tints, darkened slightly so white labels stay legible on
# Blender's dark UI. Each guide keeps its own colour from chooser to last step.
_ROUTE_TINTS = {
    "IMAGE": (0.04, 0.46, 0.92, 1.0),
    "DRAW": (0.88, 0.47, 0.06, 1.0),
    "COLOR": (0.15, 0.62, 0.32, 1.0),
    "MULTIPLANE": (0.58, 0.32, 0.84, 1.0),
}


def _hud_palette(context: bpy.types.Context, route_key: str = "") -> dict[str, tuple[float, float, float, float]]:
    """Opaque colours only: translucent fills read differently per theme/GPU.

    The surface follows Blender's menu background so the guide belongs to the
    host UI, but every layer above it is mixed here in Python. Text colours are
    then checked against the exact fill they sit on.
    """
    theme = _theme_palette(context)
    surface = theme["panel"]
    if _relative_luminance(surface) > 0.18:
        # Light themes: keep the guide dark like Blender's popovers.
        surface = (0.15, 0.15, 0.16, 1.0)
    surface = (*surface[:3], 1.0)
    white = (1.0, 1.0, 1.0, 1.0)
    black = (0.0, 0.0, 0.0, 1.0)
    card = _mix_color(surface, white, 0.07, alpha=1.0)
    card_hover = _mix_color(surface, white, 0.12, alpha=1.0)
    tint = _ROUTE_TINTS.get(route_key, theme["accent"])
    tint = (*tint[:3], 1.0)
    palette = {
        "surface": surface,
        "card": card,
        "card_hover": card_hover,
        "hairline": _mix_color(surface, white, 0.13, alpha=1.0),
        "track": _mix_color(surface, white, 0.16, alpha=1.0),
        "button": _mix_color(surface, white, 0.10, alpha=1.0),
        "button_hover": _mix_color(surface, white, 0.17, alpha=1.0),
        "key_cap": _mix_color(surface, white, 0.20, alpha=1.0),
        "key_shadow": _mix_color(surface, black, 0.45, alpha=1.0),
        "tint": tint,
        "tint_hover": _mix_color(tint, white, 0.12, alpha=1.0),
        "tint_soft": _mix_color(card, tint, 0.22, alpha=1.0),
        "success": (0.20, 0.70, 0.36, 1.0),
        "pending": _mix_color(surface, white, 0.24, alpha=1.0),
    }
    palette["text"] = _ensure_contrast((0.95, 0.95, 0.96, 1.0), card, 7.0)
    palette["secondary"] = _ensure_contrast(_mix_color(palette["text"], card, 0.30, alpha=1.0), card, 4.5)
    palette["tertiary"] = _ensure_contrast(_mix_color(palette["text"], card, 0.45, alpha=1.0), card, 3.0)
    palette["on_tint"] = _ensure_contrast(white, tint, 3.0)
    palette["tint_label"] = _ensure_contrast(_mix_color(tint, white, 0.35, alpha=1.0), surface, 4.5)
    palette["tint_soft_label"] = _ensure_contrast(_mix_color(tint, white, 0.55, alpha=1.0), palette["tint_soft"], 4.5)
    # Keys and names to click inside the guidance: the guide's own colour,
    # lifted until it reads clearly on the card.
    palette["emphasis"] = _ensure_contrast(_mix_color(tint, white, 0.45, alpha=1.0), card, 4.5)
    return palette


def _draw_pill_button(
    state: TutorialState,
    hud: dict[str, Any],
    key: str,
    rect: tuple[float, float, float, float],
    label: str,
    *,
    primary: bool = False,
    quiet: bool = False,
) -> None:
    """Capsule button: tinted for the main action, neutral otherwise."""
    palette = hud["palette"]
    scale = hud["scale"]
    hover = _hover_amount(state, key)
    state.hitboxes[key] = rect
    if primary:
        fill = _mix_color(palette["tint"], palette["tint_hover"], hover)
        text_color = palette["on_tint"]
    elif quiet:
        fill = (*palette["button_hover"][:3], hover)
        text_color = _mix_color(palette["secondary"], palette["text"], hover)
    else:
        fill = _mix_color(palette["button"], palette["button_hover"], hover)
        text_color = palette["text"]
    if hover > 0.0:
        # Hover lifts the capsule a hair: a soft shadow grows underneath.
        _draw_round_rect(rect[0], rect[1] - 1.5 * scale * hover, rect[2], rect[3], rect[3] * 0.5, (0.0, 0.0, 0.0, 0.22 * hover))
    _draw_round_rect(*rect, rect[3] * 0.5, fill)
    size = hud["body_size"] if primary else hud["small_size"]
    _draw_text(
        _ellipsize(label, rect[2] - 16.0 * scale, size),
        rect[0] + rect[2] * 0.5,
        rect[1] + rect[3] * 0.5 - size * 0.36,
        size,
        text_color,
        align="CENTER",
    )


def _draw_shortcut_chips(
    hud: dict[str, Any], text: str, x: float, y: float, max_width: float, *, measure: bool = False,
) -> float:
    """Draw ``A  >  B`` as key caps and plain labels joined by chevrons.

    Returns the height used. Long paths wrap onto a second line instead of
    being cut, so every part of the path stays readable.
    """
    palette = hud["palette"]
    scale = hud["scale"]
    size = hud["small_size"]
    parts = [part.strip() for part in str(text or "").split(_SHORTCUT_SEPARATOR) if part.strip()]
    if not parts:
        return 0.0
    pad = 7.0 * scale
    chip_h = 20.0 * scale
    gap = 6.0 * scale
    row_gap = 6.0 * scale
    chevron = "›"
    chevron_w = _text_dimensions(chevron, size)[0]
    baseline = chip_h * 0.5 - size * 0.36
    cursor = x
    row_y = y
    for index, part in enumerate(parts):
        is_key = _is_key_label(part)
        label = _ellipsize(part, max_width - (pad * 2.0 if is_key else 0.0), size)
        width = _text_dimensions(label, size)[0] + (pad * 2.0 if is_key else 0.0)
        lead = (chevron_w + gap * 2.0) if index else 0.0
        if index and cursor + lead + width > x + max_width:
            cursor = x
            row_y -= chip_h + row_gap
            lead = 0.0
        elif index and not measure:
            _draw_text(chevron, cursor + gap, row_y + baseline, size, palette["tertiary"])
        cursor += lead
        if measure:
            pass
        elif is_key:
            radius = 5.0 * scale
            _draw_round_rect(cursor, row_y - 1.5 * scale, width, chip_h, radius, palette["key_shadow"])
            _draw_round_rect(cursor, row_y, width, chip_h, radius, palette["key_cap"])
            _draw_text(label, cursor + width * 0.5, row_y + baseline, size, palette["text"], align="CENTER")
        else:
            _draw_text(label, cursor, row_y + baseline, size, palette["text"])
        cursor += width
    return y - row_y + chip_h


def _draw_icon_tile(ui_key: str, x: float, y: float, size: float, palette: dict[str, Any], tint=None) -> None:
    """Rounded tinted square with a white glyph, like an app icon."""
    fill = tint or palette["tint"]
    _draw_round_rect(x, y, size, size, size * 0.26, fill)
    glyph = size * 0.7
    _draw_custom_icon(
        ui_key,
        x + (size - glyph) * 0.5,
        y + (size - glyph) * 0.5,
        glyph,
        glyph,
        tint=_ensure_contrast((1.0, 1.0, 1.0, 1.0), fill, 3.0),
    )


# -----------------------------------------------------------------------------
# Motion
#
# Every animation is short and runs only after something changed: the card
# opening, a step sliding in, a task confirmed, a guide finished, a hover. The
# operator redraws at frame rate while ``state.motion.busy()`` and stops the
# frame timer the moment it is not, so an idle card never redraws the viewport.

_CARD_OPEN_SECONDS = 0.34
_CARD_RESIZE_SECONDS = 0.24
_CONTENT_SECONDS = 0.36
_CHOOSER_SECONDS = 0.62
_HOVER_SECONDS = 0.14
_PROGRESS_SECONDS = 0.6
_DONE_SECONDS = 0.9
_ATTENTION_SECONDS = 0.9
_CELEBRATE_SECONDS = 2.0
# Opening a guide: the progress bar drops in, the icon and title rise into the
# title bar, "?" pops and the step dots appear one after another.
_ROUTE_IN_SECONDS = 0.9
_DOTS_SECONDS = 1.0
_FRAME_INTERVAL = 1.0 / 60.0


def _hover_amount(state: TutorialState, key: str) -> float:
    return state.motion.value("hover:" + key, 1.0 if state.hover == key else 0.0, _HOVER_SECONDS)


def _content_signature(state: TutorialState) -> tuple[Any, ...]:
    """(route, page, step, collapsed, position, reviewing) of what the card shows."""
    page, task, reviewing = _shown_step(state)
    route = state.route
    page_index = route.pages.index(page) if route is not None and page is not None else 0
    return (
        state.route_key,
        page_index,
        task.key if task is not None else "",
        state.collapsed,
        _shown_position(state),
        reviewing,
    )


def _sync_motion(state: TutorialState) -> None:
    """Start the animations for whatever changed since the last frame."""
    motion = state.motion
    content = _content_signature(state)
    done = frozenset(state.completed | state.manual_completed)
    finished = _route_is_finished(state)
    previous = state.shown_content
    if previous is not None and content != previous:
        same_route = content[0] == previous[0]
        backwards = (same_route and content[4] < previous[4]) or (content[0] is None and previous[0] is not None)
        state.content_direction = -1.0 if backwards else 1.0
        if content[3] == previous[3] or not same_route:
            # Collapsing or expanding resizes the card; the step itself
            # did not change, so it does not slide.
            motion.trigger("content", _CONTENT_SECONDS)
        if not same_route:
            # A new guide starts its progress bar from zero, not from the
            # previous guide's value.
            motion.snap("progress", 0.0)
            motion.trigger("route_in", _ROUTE_IN_SECONDS)
            if content[0] is None:
                motion.trigger("chooser", _CHOOSER_SECONDS)
            else:
                motion.trigger("dots", _DOTS_SECONDS, delay=0.12)
        elif content[1] != previous[1] and content[0] is not None:
            motion.trigger("dots", _DOTS_SECONDS)
        # The ripple around the main button marks a step that just became
        # the live one after the previous was confirmed. Opening a guide,
        # reviewing with Back/Next or expanding the card stay quiet.
        moved_on = same_route and content[4] > previous[4] and not content[5] and not previous[5]
        if moved_on and content[2] and content[2] != previous[2] and not content[3]:
            motion.trigger("attention", _ATTENTION_SECONDS, delay=_CONTENT_SECONDS * 0.6)
    if previous is not None and content[0] == previous[0] and done - state.shown_done:
        motion.trigger("done", _DONE_SECONDS)
    if (
        previous is not None and finished and not state.shown_finished
        and content[0] == previous[0] and not state.celebrated
    ):
        state.celebrated = True
        motion.trigger("celebrate", _CELEBRATE_SECONDS)
    state.shown_content = content
    state.shown_done = done
    state.shown_finished = finished


def _content_motion(state: TutorialState, scale: float) -> tuple[float, float]:
    """(opacity, x offset) of a new step: it only fades in, the text never slides."""
    del scale
    phase = state.motion.phase("content")
    if phase is None:
        return 1.0, 0.0
    return ease_out_cubic(phase), 0.0


class _translated:
    """Shift everything drawn inside the block (blf follows the GPU matrix)."""

    __slots__ = ("dx", "dy", "_context")

    def __init__(self, dx: float, dy: float) -> None:
        self.dx, self.dy = dx, dy
        self._context = None

    def __enter__(self) -> None:
        if self.dx or self.dy:
            self._context = gpu.matrix.push_pop()
            self._context.__enter__()
            gpu.matrix.translate((self.dx, self.dy))

    def __exit__(self, *exc) -> None:
        if self._context is not None:
            self._context.__exit__(*exc)
            self._context = None


# Confetti for a finished guide: fixed pseudo-random particles, so the burst
# looks the same every time and costs one batch per colour per frame.
_CONFETTI = tuple(
    (
        math.radians(90.0 + ((index * 73) % 140 - 70)),  # launch angle
        0.55 + ((index * 37) % 100) / 220.0,  # speed factor
        ((index * 53) % 100) / 100.0 * math.tau,  # spin start
        (((index * 29) % 100) / 50.0 - 1.0) * 9.0,  # spin speed
        index % 5,  # colour slot
        0.75 + ((index * 17) % 100) / 200.0,  # size factor
    )
    for index in range(44)
)


def _draw_confetti(hud: dict[str, Any], phase: float) -> None:
    scale = hud["scale"]
    palette = hud["palette"]
    colors = (*(tuple(tint) for tint in _ROUTE_TINTS.values()), palette["success"])
    origin_x = hud["x"] + hud["width"] * 0.5
    origin_y = hud["y"] + hud["height"] - hud["header_h"] * 1.6
    elapsed = phase * _CELEBRATE_SECONDS
    gravity = -620.0 * scale
    speed = 430.0 * scale
    fade = 1.0 - clamp01((phase - 0.55) / 0.45)
    by_color: dict[int, list[tuple[float, float]]] = {}
    for angle, power, spin0, spin_speed, slot, size in _CONFETTI:
        vx = math.cos(angle) * speed * power * 0.75
        vy = math.sin(angle) * speed * power
        # Air drag keeps the burst compact around the card.
        drag = 1.0 - math.exp(-2.2 * elapsed)
        px = origin_x + vx * drag / 2.2
        py = origin_y + vy * drag / 2.2 + 0.5 * gravity * elapsed * elapsed * 0.45
        spin = spin0 + spin_speed * elapsed
        half_w = 3.4 * scale * size
        half_h = 1.7 * scale * size * (0.35 + 0.65 * abs(math.cos(spin * 1.7)))
        c, s = math.cos(spin), math.sin(spin)
        corners = [(px + c * dx - s * dy, py + s * dx + c * dy) for dx, dy in ((-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h))]
        by_color.setdefault(slot, []).extend((corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]))
    with _opacity(fade):
        for slot, vertices in by_color.items():
            _fill(vertices, colors[slot % len(colors)], "TRIS")


def _draw_route_chooser(state: TutorialState, hud: dict[str, Any]) -> None:
    palette = hud["palette"]
    scale = hud["scale"]
    y, h = hud["y"], hud["height"]
    content_x, content_w = hud["content_x"], hud["content_w"]
    top = y + h - hud["header_h"] - 8.0 * scale - hud["title_size"]
    chooser = state.motion.phase("chooser")
    elapsed = chooser * _CHOOSER_SECONDS if chooser is not None else None
    with _opacity(ease_out_cubic(elapsed / 0.25) if elapsed is not None else 1.0):
        _draw_text("What do you want to make?", content_x, top, hud["title_size"], palette["text"])
    gap = 6.0 * scale
    grid_top = top - 10.0 * scale
    grid_bottom = y + hud["pad"]
    card_h = max(24.0 * scale, (grid_top - grid_bottom - gap) * 0.5)
    card_w = (content_w - gap) * 0.5
    for index, route_key in enumerate(_CHOOSER_ROUTES):
        column, row = index % 2, index // 2
        key = f"route_{route_key}"
        rect = (
            content_x + column * (card_w + gap),
            grid_top - (row + 1) * card_h - row * gap,
            card_w,
            card_h,
        )
        state.hitboxes[key] = rect
        # Cards rise into place one after another, then react to the pointer.
        appear = 1.0 if elapsed is None else clamp01((elapsed - 0.06 - index * 0.07) / 0.32)
        rise = (1.0 - ease_out_cubic(appear)) * -10.0 * scale
        hover = _hover_amount(state, key)
        lift = 2.0 * scale * hover
        tint = (*_ROUTE_TINTS[route_key][:3], 1.0)
        radius = 8.0 * scale
        with _opacity(ease_out_cubic(appear)), _translated(0.0, rise + lift):
            if hover > 0.0:
                _draw_round_rect(rect[0], rect[1] - 3.0 * scale, rect[2], rect[3], radius, (0.0, 0.0, 0.0, 0.25 * hover))
                _draw_round_rect(rect[0] - 1.0, rect[1] - 1.0, rect[2] + 2.0, rect[3] + 2.0, radius + 1.0, (*tint[:3], hover))
            _draw_round_rect(*rect, radius, _mix_color(palette["card"], palette["card_hover"], hover))
            tile = min(26.0 * scale, rect[3] - 12.0 * scale)
            pop = ease_out_back(clamp01((elapsed - 0.12 - index * 0.07) / 0.34)) if elapsed is not None else 1.0
            tile_size = tile * (0.6 + 0.4 * pop) * (1.0 + 0.06 * hover)
            tile_x = rect[0] + 8.0 * scale + (tile - tile_size) * 0.5
            tile_y = rect[1] + (rect[3] - tile_size) * 0.5
            _draw_icon_tile(_ROUTE_ICON_UI_KEYS[route_key], tile_x, tile_y, tile_size, palette, tint)
            text_x = rect[0] + 8.0 * scale + tile + 8.0 * scale
            text_w = rect[0] + rect[2] - text_x - 6.0 * scale
            middle = rect[1] + rect[3] * 0.5
            _draw_text(
                _ellipsize(_ROUTE_SHORT_LABELS[route_key], text_w, hud["body_size"]),
                text_x,
                middle + 2.0 * scale,
                hud["body_size"],
                palette["text"],
            )
            _draw_text(
                _ellipsize(_ROUTE_CARD_DETAILS[route_key], text_w, hud["caption_size"]),
                text_x,
                middle - 11.0 * scale,
                hud["caption_size"],
                palette["secondary"],
            )


def _draw_task_dots(
    state: TutorialState, hud: dict[str, Any], page: PageSpec, shown: TaskSpec | None, right: float, cy: float,
) -> None:
    palette = hud["palette"]
    scale = hud["scale"]
    radius = 3.5 * scale
    spacing = 12.0 * scale
    count = len(page.tasks)
    # On a new guide or page the dots pop in one after another, left to right.
    dots = state.motion.phase("dots")
    elapsed = dots * _DOTS_SECONDS if dots is not None else None
    stagger = min(0.07, 0.5 / max(1, count))
    phase = state.motion.phase("content")
    for index, task in enumerate(reversed(page.tasks)):
        cx = right - radius - index * spacing
        order = count - 1 - index
        appear = 1.0 if elapsed is None else ease_out_back(clamp01((elapsed - order * stagger) / 0.26), 2.2)
        if appear <= 0.0:
            continue
        current = shown is not None and task.key == shown.key
        done = state.task_is_done(task)
        if current:
            # The current dot is a ring; it grows in when its step slides in.
            # A reviewed step keeps its green: it is done, just shown again.
            grow = (ease_out_back(phase, 2.4) if phase is not None else 1.0) * appear
            _draw_circle(cx, cy, (radius + 1.5 * scale) * grow, palette["success"] if done else palette["tint"])
            _draw_circle(cx, cy, max(0.0, (radius - 0.5 * scale) * grow), palette["card"])
        else:
            _draw_circle(cx, cy, radius * appear, palette["success"] if done else palette["pending"])


def _draw_progress_bar(state: TutorialState, hud: dict[str, Any], bar_y: float) -> None:
    palette = hud["palette"]
    scale = hud["scale"]
    content_x, content_w = hud["content_x"], hud["content_w"]
    _current, _total, progress = _route_progress(state)
    shown = state.motion.value("progress", progress, _PROGRESS_SECONDS, ease_in_out_cubic)
    bar_h = 3.0 * scale
    _draw_round_rect(content_x, bar_y, content_w, bar_h, bar_h * 0.5, palette["track"])
    if shown <= 0.0:
        return
    fill_w = max(bar_h, content_w * shown)
    done = state.motion.phase("done")
    glow = bump(done) if done is not None else 0.0
    color = _mix_color(palette["tint"], palette["success"], glow)
    if glow > 0.0:
        # A confirmed step makes the bar glow green while it fills.
        _draw_round_rect(content_x - 2.0 * scale, bar_y - 2.0 * scale, fill_w + 4.0 * scale, bar_h + 4.0 * scale, bar_h, (*color[:3], 0.28 * glow))
    _draw_round_rect(content_x, bar_y, fill_w, bar_h, bar_h * 0.5, color)
    if glow > 0.0:
        _draw_circle(content_x + fill_w - bar_h * 0.5, bar_y + bar_h * 0.5, bar_h * (1.0 + 1.2 * glow), (1.0, 1.0, 1.0, 0.75 * glow), 20)


def _draw_attention(state: TutorialState, hud: dict[str, Any], rect) -> None:
    """One soft ripple around the main button when the next step becomes live."""
    phase = state.motion.phase("attention")
    if phase is None:
        return
    scale = hud["scale"]
    tint = hud["palette"]["tint"]
    for offset in (0.0,):
        wave = phase - offset
        if not 0.0 <= wave <= 1.0:
            continue
        grow = ease_out_cubic(wave) * 4.0 * scale
        alpha = 0.3 * (1.0 - wave)
        _draw_round_rect(rect[0] - grow, rect[1] - grow, rect[2] + grow * 2.0, rect[3] + grow * 2.0, rect[3] * 0.5 + grow, (*tint[:3], alpha))


def _draw_step(state: TutorialState, hud: dict[str, Any]) -> None:
    palette = hud["palette"]
    scale = hud["scale"]
    y, h = hud["y"], hud["height"]
    content_x, content_w = hud["content_x"], hud["content_w"]
    route = state.route
    page, task, reviewing = _shown_step(state)
    if route is None or page is None:
        return

    # Thin progress bar across the whole guide. It stays still while the step
    # below it slides, so the eye keeps a fixed reference. When a guide opens
    # it drops down out of the title bar.
    bar_h = 3.0 * scale
    bar_y = y + h - hud["header_h"] - 6.0 * scale - bar_h
    route_in = state.motion.phase("route_in")
    drop = ease_out_cubic(clamp01(route_in * _ROUTE_IN_SECONDS / 0.42)) if route_in is not None else 1.0
    with _opacity(drop), _translated(0.0, (1.0 - drop) * 9.0 * scale):
        _draw_progress_bar(state, hud, bar_y)

    title, guidance = _step_guidance(state)
    title_y = bar_y - 12.0 * scale - hud["heading_size"] * 0.8
    opacity, slide = _content_motion(state, scale)
    with _opacity(opacity), _translated(slide, 0.0):
        if task is None:
            badge = 16.0 * scale
            celebrate = state.motion.phase("celebrate")
            pop = ease_out_back(clamp01(celebrate / 0.25), 2.6) if celebrate is not None else 1.0
            cx, cy = content_x + badge * 0.5, title_y + 4.0 * scale
            if celebrate is not None:
                ripple = clamp01(celebrate / 0.45)
                _draw_ring(cx, cy, badge * (0.5 + 0.9 * ease_out_cubic(ripple)), 2.0 * scale, (*palette["success"][:3], 0.6 * (1.0 - ripple)))
            _draw_circle(cx, cy, badge * 0.5 * pop, palette["success"])
            with _opacity(clamp01(pop)):
                _draw_text("✓", cx, title_y, hud["small_size"], (1.0, 1.0, 1.0, 1.0), align="CENTER")
            _draw_text(title, content_x + badge + 8.0 * scale, title_y, hud["heading_size"], palette["text"])
        else:
            dots_w = len(page.tasks) * 12.0 * scale + 6.0 * scale
            if reviewing:
                label = title + "  · done"
            else:
                label = title + ("  · optional" if task.optional else "")
            _draw_text(_ellipsize(label, content_w - dots_w, hud["heading_size"]), content_x, title_y, hud["heading_size"], palette["text"])
        lines = _wrap_rich(guidance, content_w, hud["small_size"], max_lines=_GUIDANCE_MAX_LINES)
        cursor = _draw_rich_lines(
            lines, content_x, title_y - 17.0 * scale, hud["small_size"],
            palette["secondary"], palette["emphasis"], hud["line_h"],
        )
        shortcut = _task_shortcut_text(bpy.context, task, page) if task is not None else ""
        if shortcut:
            chip_h = 20.0 * scale
            _draw_shortcut_chips(hud, shortcut, content_x, cursor - chip_h + 4.0 * scale, content_w)
    if task is not None:
        # Dots sit outside the slide: they belong to the page, not the step.
        _draw_task_dots(state, hud, page, task, content_x + content_w, title_y + 4.0 * scale)

    action_rect = hud.get("action_rect")
    if task is not None and action_rect is not None:
        # The main button stays put while the step slides: it is the same
        # control on every step, only its label changes.
        label = _TASK_ACTION_LABELS.get(task.key, "Do This Step")
        _draw_attention(state, hud, action_rect)
        with _opacity(_footer_fade(state)):
            _draw_pill_button(state, hud, "do_action", action_rect, label, primary=not reviewing)


@fbp_guarded("viewport.live_tutorial")
def _draw_overlay(operator: FBP_OT_live_tutorial_modal) -> None:
    context = bpy.context
    area = context.area
    region = context.region
    if area is None or region is None or area.as_pointer() != operator._target_area_ptr or region.type != "WINDOW":
        return
    state = operator._state
    _sync_motion(state)
    hud = _compute_hud(context, region, state, animated=True)
    operator._hud_layout = hud
    _draw_hud(state, hud)


def _draw_round_control(
    state: TutorialState, hud: dict[str, Any], key: str, rect, label: str, *, pop: float = 1.0,
) -> None:
    palette = hud["palette"]
    hover = _hover_amount(state, key)
    state.hitboxes[key] = rect
    if pop <= 0.0:
        return
    _draw_circle(rect[0] + rect[2] * 0.5, rect[1] + rect[3] * 0.5, rect[2] * 0.5 * (1.0 + 0.08 * hover) * pop,
                 _mix_color(palette["button"], palette["button_hover"], hover), 32)
    with _opacity(clamp01(pop)):
        _draw_text(label, rect[0] + rect[2] * 0.5, rect[1] + rect[3] * 0.5 - hud["small_size"] * 0.38,
                   hud["small_size"], _mix_color(palette["secondary"], palette["text"], hover), align="CENTER")


def _route_in_elapsed(state: TutorialState) -> float | None:
    phase = state.motion.phase("route_in")
    return phase * _ROUTE_IN_SECONDS if phase is not None else None


def _footer_fade(state: TutorialState) -> float:
    """Back, the main button and Skip fade in together when a guide opens,
    instead of the main button appearing at full strength on an empty card."""
    elapsed = _route_in_elapsed(state)
    return ease_out_cubic(clamp01((elapsed - 0.12) / 0.3)) if elapsed is not None else 1.0


def _draw_header_badge(state: TutorialState, hud: dict[str, Any], x: float, y: float, size: float) -> None:
    """Route icon in the title bar; it flips to a green tick when a step is confirmed."""
    palette = hud["palette"]
    ui_key = _ROUTE_ICON_UI_KEYS.get(state.route.key, "menu.multiplane") if state.route is not None else "menu.multiplane"
    tint = None if state.route is not None else palette["key_cap"]
    done = state.motion.phase("done")
    if done is None:
        _draw_icon_tile(ui_key, x, y, size, palette, tint)
        return
    # 0 → 0.2: icon shrinks away, tick pops in; 0.75 → 1: icon returns.
    tick = ease_out_back(clamp01(done / 0.3), 2.2) * (1.0 - ease_out_cubic(clamp01((done - 0.72) / 0.28)))
    icon = 1.0 - tick
    cx, cy = x + size * 0.5, y + size * 0.5
    if icon > 0.0:
        s = size * max(0.0, icon)
        with _opacity(icon):
            _draw_icon_tile(ui_key, cx - s * 0.5, cy - s * 0.5, s, palette, tint)
    if tick > 0.0:
        _draw_round_rect(cx - size * 0.5 * tick, cy - size * 0.5 * tick, size * tick, size * tick, size * 0.26 * tick, palette["success"])
        with _opacity(clamp01(tick)):
            _draw_text("✓", cx, cy - hud["small_size"] * 0.38, hud["small_size"], (1.0, 1.0, 1.0, 1.0), align="CENTER")


def _draw_hud(state: TutorialState, hud: dict[str, Any]) -> None:
    scale = hud["scale"]
    motion = state.motion

    opening = motion.phase("open")
    appear = ease_out_cubic(opening) if opening is not None else 1.0
    gpu.state.blend_set("ALPHA")
    try:
        # The card drops a few pixels into place while it fades in.
        with _opacity(appear), _translated(0.0, (1.0 - appear) * 12.0 * scale):
            _draw_card(state, hud)
        celebrate = motion.phase("celebrate")
        if celebrate is not None:
            _draw_confetti(hud, celebrate)
    finally:
        gpu.state.blend_set("NONE")


def _draw_card(state: TutorialState, hud: dict[str, Any]) -> None:
    x, y, w, h, scale = hud["x"], hud["y"], hud["width"], hud["height"], hud["scale"]
    palette = hud["palette"]
    outer_radius = 10.0 * scale
    for spread, alpha in ((6.0, 0.06), (3.0, 0.10), (1.0, 0.16)):
        grow = spread * scale
        _draw_round_rect(x - grow, y - grow * 1.3, w + grow * 2.0, h + grow * 2.0, outer_radius + grow, (0.0, 0.0, 0.0, alpha))
    _draw_round_rect(x - 1.0, y - 1.0, w + 2.0, h + 2.0, outer_radius + 1.0, palette["hairline"])
    controls = hud["controls"]
    surface = palette["surface"]
    if state.collapsed:
        # The whole bar is the "open again" button: it lightens under the pointer.
        surface = _mix_color(surface, palette["card_hover"], _hover_amount(state, "drag_header"))
    _draw_round_rect(x, y, w, h, outer_radius, surface)
    state.hitboxes.clear()
    state.hitboxes["drag_header"] = hud["drag_rect"]
    header_y = y + h - hud["header_h"]
    content_x = hud["content_x"]
    tile = 18.0 * scale
    tile_y = header_y + (hud["header_h"] - tile) * 0.5
    if state.route is not None:
        header_label = _ROUTE_SHORT_LABELS.get(state.route.key, state.route.title)
        current, total, _progress = _route_progress(state)
        if total:
            header_label += f"  ·  {min(current, total)}/{total}"
        _page, task, _reviewing = _shown_step(state)
        if state.collapsed and task is not None:
            header_label += f"  ·  {task.label}"
    else:
        header_label = "Tutorials"
    text_right = controls["help"][0] if state.route is not None else controls.get("collapse", controls["close"])[0]
    # Picking a guide: its icon and name fade into the title bar.
    elapsed = _route_in_elapsed(state)
    rise = ease_out_cubic(clamp01(elapsed / 0.45)) if elapsed is not None else 1.0
    with _opacity(rise):
        _draw_header_badge(state, hud, content_x, tile_y, tile)
        _draw_text(
            _ellipsize(header_label, text_right - content_x - tile - 14.0 * scale, hud["body_size"]),
            content_x + tile + 8.0 * scale,
            header_y + hud["header_h"] * 0.5 - hud["body_size"] * 0.36,
            hud["body_size"],
            palette["text"],
        )
    # While the card unrolls after Expand, the body waits until there is
    # room for it instead of spilling over the title bar.
    expanded = not state.collapsed and h > hud["header_h"] + 24.0 * scale
    if expanded:
        if state.route is None:
            _draw_route_chooser(state, hud)
        else:
            _draw_step(state, hud)
    _draw_round_control(state, hud, "control_close", controls["close"], "×")
    if "collapse" in controls:
        _draw_round_control(state, hud, "control_collapse", controls["collapse"], "–")
    if state.route is not None:
        # "?" arrives with the guide: a small pop once the title has risen.
        pop = ease_out_back(clamp01((elapsed - 0.22) / 0.3), 1.8) if elapsed is not None else 1.0
        _draw_round_control(state, hud, "control_help", controls["help"], "?", pop=pop)
        if expanded:
            _page, task, reviewing = _shown_step(state)
            with _opacity(_footer_fade(state)):
                _draw_pill_button(state, hud, "control_back", controls["back"], "‹  Back")
                if reviewing:
                    _draw_pill_button(state, hud, "control_next", controls["next"], "Next  ›", primary=True)
                elif task is not None:
                    _draw_pill_button(state, hud, "control_skip", controls["next"], "Skip")
                else:
                    next_label = "Guides" if _route_is_finished(state) else "Next  ›"
                    _draw_pill_button(state, hud, "control_next", controls["next"], next_label, primary=True)


# -----------------------------------------------------------------------------
# Native Help popup and contextual tutorial actions


def _tutorial_preferences(context: bpy.types.Context):
    try:
        return fbp_get_addon_preferences(context)
    except (AttributeError, KeyError, ReferenceError, RuntimeError, TypeError, ValueError):
        return None


def _layer_settings_categories(context: bpy.types.Context) -> tuple[str, ...]:
    """Return enabled Layer Settings tabs in the user's preference order."""
    prefs = _tutorial_preferences(context)
    if prefs is None:
        return ("Tool",)
    if not bool(getattr(prefs, "show_panel_layer_settings", True)):
        return ()
    result = []
    if bool(getattr(prefs, "show_control_panel_n_panel", False)):
        result.append("Frame By Plane")
    if bool(getattr(prefs, "show_control_panel_properties", True)):
        result.append("Tool")
    return tuple(result)


def _show_properties_tab(context: bpy.types.Context, tab: str) -> bool:
    """Switch the first Properties editor of the screen to ``tab``."""
    screen = getattr(context, "screen", None)
    for area in tuple(getattr(screen, "areas", ()) or ()):
        if area.type != "PROPERTIES":
            continue
        try:
            area.spaces.active.context = tab
            area.tag_redraw()
            return True
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            continue
    return False


def _show_layer_settings(context: bpy.types.Context) -> bool:
    """Open Layer Settings in Properties > Tool, where the guide points.

    Only when Preferences keep it out of the Tool tab does the button fall
    back to the dedicated sidebar tab, so the click still shows the panel.
    """
    categories = _layer_settings_categories(context)
    if not categories:
        return False
    if "Tool" in categories and _show_properties_tab(context, "TOOL"):
        return True
    area = _find_view3d_area(context)
    active = getattr(getattr(area, "spaces", None), "active", None)
    if area is None or active is None:
        return False
    try:
        active.show_region_ui = True
        region = next((item for item in area.regions if item.type == "UI"), None)
        if region is not None:
            region.active_panel_category = categories[0]
        area.tag_redraw()
        return True
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def _open_effects_view(context: bpy.types.Context, view: str) -> bool:
    try:
        result = bpy.ops.fbp.open_effects_masks(view=str(view or "2D"))
        return "FINISHED" in result
    except (AttributeError, RuntimeError, TypeError):
        return False


def _operator_started(result: set[str]) -> bool:
    return bool({"FINISHED", "RUNNING_MODAL"}.intersection(result))


def _open_viewport_radial(context: bpy.types.Context) -> bool:
    area = _find_view3d_area(context)
    region = next(
        (
            item
            for item in tuple(getattr(area, "regions", ()) or ())
            if str(getattr(item, "type", "") or "") == "WINDOW"
        ),
        None,
    )
    window = getattr(context, "window", None)
    if area is None or region is None or window is None:
        return False
    try:
        with context.temp_override(
            window=window,
            area=area,
            region=region,
            space_data=area.spaces.active,
        ):
            return _operator_started(
                bpy.ops.fbp.call_viewport_pie("INVOKE_DEFAULT")
            )
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return False


def _run_tutorial_task_action(
    context: bpy.types.Context, state: TutorialState, task: TaskSpec | None = None,
) -> bool:
    task = task or state.active_task
    if task is None:
        return False
    key = task.key
    try:
        if key.startswith("draw_"):
            return _run_draw_task_action(context, key)
        if key in {"image_open_importer", "image_import"}:
            return _operator_started(bpy.ops.fbp.popup_single_plane("INVOKE_DEFAULT"))
        if key in {"image_open_crop", "image_crop"}:
            return _open_viewport_radial(context)
        if key in {"image_open_masks", "image_mask"}:
            return _open_viewport_radial(context)
        if key == "multi_open_masks":
            return _open_effects_view(context, "MASK")
        if key == "multi_clipping":
            return _show_properties_tab(context, "TOOL")
        if key == "multi_holdout":
            return _open_viewport_radial(context)
        if key == "image_open_effects":
            return _open_effects_view(context, "2D")
        if key == "image_effect":
            if not _open_effects_view(context, "2D"):
                return False
            result = bpy.ops.fbp.add_effect(effect_id="PIXELATE")
            return _operator_started(result)
        if key in {"multi_open_effects", "multi_effect"}:
            return _open_effects_view(context, "2D")
        if key in {"color_open_creator", "color_generate"}:
            return _operator_started(bpy.ops.fbp.popup_color_plane("INVOKE_DEFAULT", preset_type="CUSTOM"))
        if key in {"color_open_settings", "color_edit", "color_gradient_edit", "multi_open_settings", "multi_loop"}:
            return _show_layer_settings(context)
        if key == "color_add_gradient":
            if _activate_tutorial_color_rig(context, state) is None:
                return False
            _show_layer_settings(context)
            return _operator_started(bpy.ops.fbp.set_color_plane_mode(mode="GRADIENT"))
        if key == "color_preview":
            space = getattr(getattr(context, "area", None), "spaces", None)
            active = getattr(space, "active", None)
            shading = getattr(active, "shading", None)
            if shading is None:
                return False
            shading.type = "MATERIAL"
            return True
        if key == "color_add_frame":
            if _activate_tutorial_color_rig(context, state) is None:
                return False
            return _operator_started(bpy.ops.fbp.insert_images_after_selected(frame_mode="COLOR"))
        if key in {"color_open_mesh_effects", "color_mesh"}:
            return _open_effects_view(context, "3D")
        if key in {"multi_open_importer", "multi_generate"}:
            return _operator_started(bpy.ops.fbp.popup_multiplane("INVOKE_DEFAULT", animation=True))
        if key in {"multi_open_camera", "multi_camera"}:
            return _operator_started(bpy.ops.fbp.popup_generate_camera("INVOKE_DEFAULT"))
        if key in {"multi_start_depth", "multi_depth"}:
            return _operator_started(bpy.ops.transform.translate("INVOKE_DEFAULT"))
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return False
    return False


def _run_draw_task_action(context: bpy.types.Context, key: str) -> bool:
    obj, _state, paint, settings = _draw_paint_context(context)
    if key == "draw_add":
        return _operator_started(bpy.ops.fbp.add_grease_pencil_canvas("INVOKE_DEFAULT"))
    if key == "draw_mode":
        return obj is not None and _operator_started(bpy.ops.object.mode_set(mode="PAINT_GREASE_PENCIL"))
    if key == "draw_edit_colors":
        return obj is not None and _operator_started(bpy.ops.object.mode_set(mode="EDIT_GREASE_PENCIL"))
    if key == "draw_autokey":
        context.scene.tool_settings.use_keyframe_insert_auto = True
        return True
    if key == "draw_new_key":
        context.scene.frame_set(int(context.scene.frame_current) + 1)
        return True
    if str(getattr(context, "mode", "") or "") != "PAINT_GREASE_PENCIL" or paint is None:
        return False
    if key == "draw_vertex_color":
        if settings is not None and bool(settings.pin_draw_mode):
            settings.brush_draw_mode = "VERTEXCOLOR"
        else:
            paint.color_mode = "VERTEXCOLOR"
        return True
    if key == "draw_both":
        if settings is None:
            return False
        settings.stroke_type = "BOTH"
        return True
    if key == "draw_colors":
        return _operator_started(bpy.ops.wm.call_panel(name="FBP_PT_gp_stroke_color_popover", keep_open=True))
    return False


_MANUAL_ACTION_TASKS = frozenset({
    "image_open_importer", "image_open_crop", "image_open_masks", "image_open_effects",
    "color_open_creator", "color_open_settings", "color_open_mesh_effects",
    "multi_open_importer", "multi_open_camera", "multi_start_depth",
    "multi_open_settings", "multi_open_effects", "multi_open_masks",
})


def fbp_notify_tutorial_action(context: bpy.types.Context, *task_keys: str) -> bool:
    """Advance a matching manual micro-step invoked from normal add-on UI."""
    operator = _ACTIVE_OPERATOR
    if operator is None or not task_keys:
        return False
    state = operator._state
    task = state.active_task
    if task is None or task.key not in {str(key) for key in task_keys}:
        return False
    state.manual_completed.add(task.key)
    _capture_completion_anchors(context, state, task.key)
    _advance_completed_page(state)
    operator._refresh()
    return True

_ACTIVE_OPERATOR: FBP_OT_live_tutorial_modal | None = None
_RESUME_STATE: TutorialState | None = None
_RESUME_SCENE_PTR = 0


def _resume_state_for_context(context: bpy.types.Context) -> TutorialState:
    scene_ptr = context.scene.as_pointer()
    if _RESUME_STATE is not None and _RESUME_SCENE_PTR == scene_ptr:
        return _RESUME_STATE
    state = TutorialState()
    state.reset_baseline(context)
    return state


_CLICK_SLOP = 4


def _find_view3d_area(context: bpy.types.Context) -> bpy.types.Area | None:
    if context.area and context.area.type == "VIEW_3D":
        return context.area
    screen = context.window.screen if context.window else context.screen
    if screen:
        return next((area for area in screen.areas if area.type == "VIEW_3D"), None)
    return None


def _tag_area(area_ptr: int) -> None:
    for window in bpy.context.window_manager.windows:
        screen = window.screen
        if not screen:
            continue
        for area in screen.areas:
            if area.as_pointer() == area_ptr:
                area.tag_redraw()
                return


def _help_icon_kwargs(kind: str) -> dict[str, Any]:
    key = str(kind or "INFO").upper()
    custom = _CUSTOM_UI_KEYS.get(key)
    if custom:
        return ui_label_icon_kwargs(custom, fallback="generic.info")
    return {"icon": _NATIVE_HELP_ICONS.get(key, "DOT")}


def _help_labels(layout: bpy.types.UILayout, text: str, *, icon: str | None = None) -> None:
    text = " ".join(_plain_text(text).split())
    if not text:
        return
    label_multiline(layout, text, icon=icon, width=82)


# What each option of the creation dialogs does. Shown only from the "?"
# help so the dialogs themselves stay minimal.
_CAMERA_OPTION_NOTES: tuple[tuple[str, str], ...] = (
    ("Create Camera", "Adds a new camera framed on the planes; the Camera box is then not needed."),
    ("Camera", "The existing scene camera used by the options below."),
    ("Fit to Camera", "Scales the planes to fill the camera frame."),
    ("Track to Camera", "Keeps the planes turned toward the camera when it moves."),
    ("Fit Camera Aspect Ratio", "Changes the render size to the media ratio (off by default)."),
)
_ADD_PLANE_OPTION_NOTES: tuple[tuple[str, str], ...] = (
    ("File browser", "Pick one image, the images of a numbered sequence, or one video. The settings are in the sidebar on the right."),
    ("Frame Hold", "Timeline frames each drawing stays on screen (2 = on twos)."),
    ("Linear / Loop / Ping-Pong", "Plays once, repeats (the default), or plays back and forth."),
    ("Vertical / Horizontal", "Stands facing the camera, or lies flat on the ground."),
    ("Emission", "Ignores scene lights, so the image keeps its original colors."),
    ("Crop Alpha / Padding", "Trims empty transparent borders; Padding keeps a margin."),
    ("Set Scene Length from Media", "Makes the scene range match a new sequence or video."),
) + _CAMERA_OPTION_NOTES
_MULTIPLANE_OPTION_NOTES: tuple[tuple[str, str], ...] = (
    ("Folder", "Open the folder in the file browser and press Multiplane. Every image, sequence folder or video inside becomes one layer, stacked in name order (01_BG, 02_Mid, 03_FG)."),
    ("Frame Hold / playback", "Apply to every animated layer; Loop is the default."),
    ("Space Between Layers", "The depth gap between layers."),
    ("Perspective / Orthographic", "Projection of the camera made by Create Camera."),
) + _CAMERA_OPTION_NOTES
_DIALOG_OPTION_NOTES: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "image_import": ("Single Plane", _ADD_PLANE_OPTION_NOTES),
    "multi_open_importer": ("Multiplane", _MULTIPLANE_OPTION_NOTES),
    "multi_generate": ("Multiplane", _MULTIPLANE_OPTION_NOTES),
}


_PLANE_MATERIAL_NOTE = (
    "The same frame and color controls are also in Properties > Material > Plane Material "
    "while the plane itself is the active object."
)


def _plane_material_panel_registered() -> bool:
    """True once the Plane Material panel of Properties > Material exists."""
    try:
        return any(
            getattr(panel, "bl_label", "") == "Plane Material"
            and getattr(panel, "bl_context", "") == "material"
            and getattr(panel, "is_registered", False)
            for panel in bpy.types.Panel.__subclasses__()
        )
    except (AttributeError, RuntimeError, TypeError):
        return False


class FBP_OT_tutorial_help(bpy.types.Operator):
    """Show the detailed native Blender guide for the current tutorial page."""

    bl_idname = "fbp.tutorial_help"
    bl_label = "Tutorial Help"
    bl_description = 'Open detailed native Blender help for the current live tutorial objective'
    bl_options = {"INTERNAL"}

    def invoke(self, context: bpy.types.Context, event: bpy.types.Event):
        del event
        if _ACTIVE_OPERATOR is None or _shown_step(_ACTIVE_OPERATOR._state)[0] is None:
            return {"CANCELLED"}
        return context.window_manager.invoke_popup(self, width=620)

    def execute(self, context: bpy.types.Context):
        del context
        return {"FINISHED"}

    def draw(self, context: bpy.types.Context) -> None:
        del context
        operator = _ACTIVE_OPERATOR
        if operator is None:
            self.layout.label(text="The live tutorial is no longer active.", icon="INFO")
            return
        state = operator._state
        route = state.route
        page = _shown_step(state)[0]
        if route is None or page is None:
            self.layout.label(text="Choose a tutorial route first.", icon="BOOKMARKS")
            return

        layout = configure_layout(self.layout)
        header = section_header(
            layout,
            page.help_title or page.title,
            icon_value=int(_help_icon_kwargs(page.icon).get("icon_value", 0) or 0),
            icon=str(_help_icon_kwargs(page.icon).get("icon", "INFO")),
            suffix=f"· {route.pages.index(page) + 1} / {len(route.pages)}",
        )
        header.alignment = 'LEFT'

        if page.shortcut:
            box = layout.box()
            configure_layout(box)
            section_header(box, "Shortcut", icon="EVENT_SHIFT")
            kind = page.shortcut[0][0]
            shortcut = " > ".join(label for _kind, label in page.shortcut)
            box.label(text=shortcut, **_help_icon_kwargs(kind))

        guide = layout.box()
        configure_layout(guide)
        section_header(guide, "Step by Step", icon="QUESTION")
        for index, step in enumerate(page.help_steps, start=1):
            _help_labels(guide, f"{index}. {step}")

        dialog = next(
            (_DIALOG_OPTION_NOTES[task.key] for task in page.tasks if task.key in _DIALOG_OPTION_NOTES),
            None,
        )
        if dialog is not None:
            options = layout.box()
            configure_layout(options)
            section_header(options, dialog[0], icon="PREFERENCES")
            for name, text in dialog[1]:
                col = options.column(align=True)
                _help_labels(col, f"{name}: {text}", icon="DOT")

        help_notes = page.help_notes
        if _plane_material_panel_registered() and any(task.key in _LAYER_SETTINGS_TASKS for task in page.tasks):
            help_notes = (*help_notes, _PLANE_MATERIAL_NOTE)
        if help_notes:
            notes = layout.box()
            configure_layout(notes)
            section_header(notes, "Notes", icon="INFO")
            for note in help_notes:
                col = notes.column(align=True)
                _help_labels(col, note, icon="DOT")

        if page.pro_tip:
            pro = layout.box()
            configure_layout(pro)
            section_header(pro, "PRO Tip", icon="SOLO_ON")
            _help_labels(pro, page.pro_tip)


class FBP_OT_live_tutorial_modal(bpy.types.Operator):
    """Internal persistent adaptive tutorial HUD."""

    bl_idname = "fbp.live_tutorial_modal"
    bl_label = "Frame By Plane Live Tutorial"
    bl_description = 'Run the persistent interactive tutorial while allowing normal Blender input'
    bl_options = {"INTERNAL"}

    _draw_handle = None
    _timer = None
    _frame_timer = None
    _window = None
    _target_area_ptr: int = 0
    _scene_ptr: int = 0
    _state: TutorialState
    _hud_layout: dict[str, Any]

    def invoke(self, context: bpy.types.Context, event: bpy.types.Event):
        del event
        global _ACTIVE_OPERATOR
        if _ACTIVE_OPERATOR is not None:
            _ACTIVE_OPERATOR._close(context)

        area = _find_view3d_area(context)
        if area is None:
            self.report({"WARNING"}, "Open a 3D Viewport to start the Frame By Plane tutorial")
            return {"CANCELLED"}
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        if region is None:
            return {"CANCELLED"}

        scene_ptr = context.scene.as_pointer()
        self._scene_ptr = scene_ptr
        self._state = _resume_state_for_context(context)
        self._target_area_ptr = area.as_pointer()
        self._hud_layout = {}
        self._draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_overlay, (self,), "WINDOW", "POST_PIXEL")
        self._window = context.window
        self._timer = context.window_manager.event_timer_add(DETECTION_INTERVAL, window=context.window)
        context.window_manager.modal_handler_add(self)
        _ACTIVE_OPERATOR = self
        state = self._state
        # A card closed mid-drag or under the pointer must not reopen stuck.
        state.drag_origin = None
        state.hover = ""
        state.shown_content = None
        state.motion.snap("height", 0.0)
        state.motion.trigger("open", _CARD_OPEN_SECONDS)
        if state.route is None:
            state.motion.trigger("chooser", _CHOOSER_SECONDS)
        else:
            state.motion.trigger("route_in", _ROUTE_IN_SECONDS)
            state.motion.trigger("dots", _DOTS_SECONDS, delay=0.12)
        self._refresh()
        return {"RUNNING_MODAL"}

    def _close(self, context: bpy.types.Context) -> None:
        global _ACTIVE_OPERATOR, _RESUME_STATE, _RESUME_SCENE_PTR
        if self._draw_handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle, "WINDOW")
            except (ReferenceError, RuntimeError):
                pass
            self._draw_handle = None
        if self._timer is not None:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except (ReferenceError, RuntimeError):
                pass
            self._timer = None
        self._stop_frames()
        self._window = None
        _tag_area(self._target_area_ptr)
        _RESUME_STATE = self._state
        _RESUME_SCENE_PTR = self._scene_ptr or context.scene.as_pointer()
        if _ACTIVE_OPERATOR is self:
            _ACTIVE_OPERATOR = None

    def cancel(self, context: bpy.types.Context) -> None:
        self._close(context)

    def _refresh(self) -> None:
        """Redraw the card and keep frames coming while anything animates."""
        _tag_area(self._target_area_ptr)
        if self._draw_handle is None:
            return
        self._state.motion.wake()
        if self._frame_timer is None and self._window is not None:
            try:
                self._frame_timer = bpy.context.window_manager.event_timer_add(_FRAME_INTERVAL, window=self._window)
            except (ReferenceError, RuntimeError, TypeError, ValueError):
                self._frame_timer = None

    def _stop_frames(self) -> None:
        if self._frame_timer is None:
            return
        try:
            bpy.context.window_manager.event_timer_remove(self._frame_timer)
        except (ReferenceError, RuntimeError):
            pass
        self._frame_timer = None

    def _clamp_offset(self, context: bpy.types.Context) -> None:
        """Keep a dragged card reachable after a drop or a size change."""
        area = next(
            (
                item for window in context.window_manager.windows
                for item in window.screen.areas
                if item.as_pointer() == self._target_area_ptr
            ),
            None,
        )
        region = next((item for item in getattr(area, "regions", ()) if item.type == "WINDOW"), None)
        if region is None:
            return
        state = self._state
        hud = _compute_hud(context, region, state)
        scale = hud["scale"]
        # _compute_hud already clamps the drawn position; store that position
        # back so the next drag starts where the card is visible.
        state.offset = ((hud["x"] - hud["default_x"]) / scale, (hud["y"] - hud["default_y"]) / scale)

    def perform_action(self, context: bpy.types.Context, action: str):
        state = self._state
        if action == "CLOSE":
            self._close(context)
            return {"FINISHED"}
        if action == "ACTION":
            _page, task, reviewing = _shown_step(state)
            if reviewing:
                # Doing a reviewed step again opens its tool; progress stays.
                if not _run_tutorial_task_action(context, state, task):
                    self.report({"INFO"}, f"Select a compatible layer, then complete: {task.label}")
                self._refresh()
                return {"FINISHED"}
            started = _run_tutorial_task_action(context, state)
            if started and task is not None and task.key in _MANUAL_ACTION_TASKS:
                state.manual_completed.add(task.key)
                _capture_completion_anchors(context, state, task.key)
                _advance_completed_page(state)
            if not started:
                task = state.active_task
                label = task.label if task is not None else "this step"
                self.report({"INFO"}, f"Select a compatible layer, then complete: {label}")
            self._refresh()
            return {"FINISHED"}
        if action == "RESTART":
            route = state.route
            if route is not None:
                state.enter_route(context, route.key)
            self._refresh()
            return {"FINISHED"}
        if action == "HELP":
            if state.route is None:
                state.enter_route(context)
            try:
                bpy.ops.fbp.tutorial_help("INVOKE_DEFAULT")
            except RuntimeError:
                pass
            self._refresh()
            return {"FINISHED"}
        if action == "BACK":
            _go_back(state)
            self._refresh()
            return {"FINISHED"}
        if action == "SKIP":
            task = state.active_task
            if task is None or state.review_key:
                return {"CANCELLED"}
            state.manual_completed.add(task.key)
            state.skipped.add(task.key)
            _capture_completion_anchors(context, state, task.key)
            _advance_completed_page(state)
            self.report({"INFO"}, f"Skipped tutorial step: {task.label}")
            self._refresh()
            return {"FINISHED"}
        if action == "NEXT":
            if state.route is None:
                state.enter_route(context)
            elif _go_forward_in_review(state):
                pass
            else:
                task = state.active_task
                if task is not None and not task.optional:
                    self.report({'INFO'}, f"Complete this step first: {task.label}")
                    self._refresh()
                    return {"FINISHED"}
                if task is not None and task.optional:
                    state.manual_completed.add(task.key)
                    state.skipped.add(task.key)
                    _capture_completion_anchors(context, state, task.key)
                    _advance_completed_page(state)
                    self._refresh()
                    return {"FINISHED"}
                if state.page_index < len(state.route.pages) - 1:
                    state.page_index += 1
                else:
                    state.route_key = None
                    state.page_index = 0
                    state.paused_route = ""
            self._refresh()
            return {"FINISHED"}
        return {"CANCELLED"}

    def modal(self, context: bpy.types.Context, event: bpy.types.Event):
        if self._draw_handle is None:
            return {"CANCELLED"}

        if event.type == "TIMER":
            now = time.monotonic()
            if now - self._state.last_detection >= DETECTION_INTERVAL:
                self._state.last_detection = now
                before = _progress_signature(self._state)
                _update_progress(context, self._state)
                # Redraw the viewport only when a step was completed: an idle
                # card otherwise forced a full viewport redraw twice a second.
                if _progress_signature(self._state) != before:
                    self._refresh()
            if self._frame_timer is not None:
                # Frame rate only while something moves; then back to idle.
                if self._state.motion.busy():
                    _tag_area(self._target_area_ptr)
                else:
                    self._stop_frames()
            return {"PASS_THROUGH"}

        in_target = context.area is not None and context.area.as_pointer() == self._target_area_ptr
        state = self._state
        if state.drag_origin is not None:
            # Drag the card by its title bar. Offsets are stored at scale 1.0.
            if event.type == "MOUSEMOVE":
                start_x, start_y, offset_x, offset_y = state.drag_origin
                scale = _ui_scale(context)
                state.offset = (
                    offset_x + (event.mouse_x - start_x) / scale,
                    offset_y + (event.mouse_y - start_y) / scale,
                )
                _tag_area(self._target_area_ptr)
                return {"RUNNING_MODAL"}
            if event.type in {"LEFTMOUSE", "ESC", "RIGHTMOUSE"} and event.value in {"RELEASE", "PRESS"}:
                start_x, start_y = state.drag_origin[0], state.drag_origin[1]
                state.drag_origin = None
                clicked = (
                    event.type == "LEFTMOUSE" and event.value == "RELEASE"
                    and abs(event.mouse_x - start_x) + abs(event.mouse_y - start_y) <= _CLICK_SLOP
                )
                if clicked and state.collapsed:
                    # A click (not a drag) on the bar opens the card again.
                    state.collapsed = False
                    state.hover = ""
                self._clamp_offset(context)
                self._refresh()
                return {"RUNNING_MODAL"}
        if in_target and event.type == "MOUSEMOVE":
            hover = ""
            for key, rect in self._state.hitboxes.items():
                if _inside(rect, event.mouse_region_x, event.mouse_region_y):
                    hover = key
                    break
            if hover != self._state.hover:
                self._state.hover = hover
                self._refresh()
            return {"PASS_THROUGH"}

        if in_target and event.type == "LEFTMOUSE" and event.value == "PRESS":
            # The title bar is a drag handle; its buttons take precedence.
            ordered = sorted(self._state.hitboxes.items(), key=lambda item: item[0] == "drag_header")
            for key, rect in ordered:
                if not _inside(rect, event.mouse_region_x, event.mouse_region_y):
                    continue
                if key == "drag_header":
                    state.drag_origin = (event.mouse_x, event.mouse_y, *state.offset)
                    return {"RUNNING_MODAL"}
                if key == "control_collapse":
                    state.collapsed = not state.collapsed
                    state.hover = ""
                    self._clamp_offset(context)
                    self._refresh()
                    return {"RUNNING_MODAL"}
                control_actions = {
                    "control_close": "CLOSE",
                    "control_help": "HELP",
                    "control_back": "BACK",
                    "control_restart": "RESTART",
                    "control_next": "NEXT",
                    "control_skip": "SKIP",
                }
                if key in control_actions:
                    self.perform_action(context, control_actions[key])
                    return {"FINISHED"} if key == "control_close" else {"RUNNING_MODAL"}
                if key.startswith("route_"):
                    route_key = key.removeprefix("route_")
                    if route_key in ROUTES:
                        self._state.enter_route(context, route_key)
                        self._refresh()
                        return {"RUNNING_MODAL"}
                if key == "do_action":
                    self.perform_action(context, "ACTION")
                    return {"RUNNING_MODAL"}

        return {"PASS_THROUGH"}


class FBP_OT_live_tutorial(bpy.types.Operator):
    """Open the adaptive interactive Frame By Plane tutorial."""

    bl_idname = "fbp.live_tutorial"
    bl_label = "Tutorial"
    bl_description = "Open the interactive Frame By Plane tutorial"
    bl_options = {"REGISTER"}

    def execute(self, context: bpy.types.Context):
        area = _find_view3d_area(context)
        if area is None:
            self.report({"WARNING"}, "Open a 3D Viewport to start the Frame By Plane tutorial")
            return {"CANCELLED"}
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        if region is None:
            return {"CANCELLED"}
        window = getattr(context, "window", None)
        screen = getattr(context, "screen", None) or (getattr(window, "screen", None) if window else None)
        if window is None or screen is None:
            return {"CANCELLED"}
        with context.temp_override(window=window, screen=screen, area=area, region=region):
            return bpy.ops.fbp.live_tutorial_modal("INVOKE_DEFAULT")


CLASSES = [
    FBP_OT_tutorial_help,
    FBP_OT_live_tutorial_modal,
    FBP_OT_live_tutorial,
]


def quiesce_live_tutorial():
    """Close the modal overlay before class/property teardown begins."""
    global _ACTIVE_OPERATOR
    active = _ACTIVE_OPERATOR
    _ACTIVE_OPERATOR = None
    if active is None:
        return False
    try:
        active._close(bpy.context)
        return True
    except FBP_DATA_ERRORS:
        return False


# The Better add-ons announce some actions through a table in the driver
# namespace (their shared/events.py), since add-ons cannot import each other.
# Better Timeline sends "scrub_bar.started" when < starts the Scrub Bar.
_BETTER_EVENTS_KEY = "better_addons_events"
_BETTER_EVENTS_OWNER = "frame_by_plane.live_tutorial"
_BETTER_EVENT_TASKS = {"scrub_bar.started": ("draw_scrub",)}


def _on_better_event(task_keys):
    def callback(context):
        fbp_notify_tutorial_action(context or bpy.context, *task_keys)
    return callback


def _subscribe_better_events() -> None:
    try:
        table = bpy.app.driver_namespace.setdefault(_BETTER_EVENTS_KEY, {})
        for event, task_keys in _BETTER_EVENT_TASKS.items():
            table.setdefault(event, {})[_BETTER_EVENTS_OWNER] = _on_better_event(task_keys)
    except (AttributeError, TypeError, RuntimeError):
        pass


def _unsubscribe_better_events() -> None:
    try:
        table = bpy.app.driver_namespace.get(_BETTER_EVENTS_KEY)
        for listeners in (table or {}).values():
            listeners.pop(_BETTER_EVENTS_OWNER, None)
    except (AttributeError, TypeError, RuntimeError):
        pass


def register() -> None:
    quiesce_live_tutorial()
    register_interactive_classes(CLASSES)
    _subscribe_better_events()


def unregister() -> None:
    global _COLOR_SHADER, _IMAGE_SHADER, _IMAGE_SHADER_SUPPORTS_TINT, _RESUME_STATE, _RESUME_SCENE_PTR
    _unsubscribe_better_events()
    quiesce_live_tutorial()
    unregister_classes(CLASSES)
    _RESUME_STATE = None
    _RESUME_SCENE_PTR = 0
    _TUTORIAL_ICON_TEXTURES.clear()
    _TUTORIAL_ICON_IMAGES.clear()
    _COLOR_SHADER = None
    _IMAGE_SHADER = None
    _IMAGE_SHADER_SUPPORTS_TINT = False
