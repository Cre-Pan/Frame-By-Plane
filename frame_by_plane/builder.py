"""Geometry, rig-building, fit-to-camera and extension helpers."""

import bpy
import math
import mathutils
import os

from .path_utils import natural_sort_key
from .user_storage import fbp_media_cache_roots
from .pillow_media import (
    FBP_PILLOW_CONVERT_EXTENSIONS,
    fbp_default_pillow_cache_root,
    fbp_prepare_pillow_media,
)
from .materials import (
    fbp_rebuild_color_plane_material,
)


# SECTION 01 - Shared runtime helpers #
from .runtime import fbp_warn as _fbp_warn, fbp_set_rna_property_silent, fbp_creation_start_frame, FBP_DATA_ERRORS, FBP_DATA_IO_ERRORS


FBP_CROP_EXTEND_CONTRACT_VERSION = 5


# SECTION 02 - Mesh / Object creation #


def fbp_scene_orientation_is_horizontal(scene):
    """Return True only for the explicit Horizontal creation preset.

    Only the current enum token is accepted; unknown values fall back to Vertical.
    """
    value = str(getattr(scene, 'fbp_pre_orientation', 'VERT') or 'VERT').upper()
    return value == 'HORIZ'


def fbp_apply_creation_orientation(rig, scene):
    """Apply the requested creation orientation to a newly created rig."""
    if not rig:
        return False
    if fbp_scene_orientation_is_horizontal(scene):
        rig.rotation_euler = (0.0, 0.0, 0.0)
        rig.fbp_is_vertical = False
    else:
        rig.rotation_euler = (math.radians(90), 0.0, 0.0)
        rig.fbp_is_vertical = True
    return True


FBP_CAMERA_PLACEMENT_DEFAULT_DEPTH = 10.0


class FBPLayerPlacement:
    """Where newly imported layers are generated.

    With a scene camera every layer is centred on the camera frame, faces the
    camera and steps away from it along the view axis, whatever the camera's
    height, rotation or parenting. The depth of the first layer is the 3D
    cursor's distance along that axis, so a camera made 10 units from the
    cursor gives exactly the classic layout. Without a camera the legacy
    cursor + global axis layout is kept.
    """

    def __init__(self, scene, camera=None, anchor=None):
        self.scene = scene
        cursor = getattr(getattr(scene, "cursor", None), "location", None)
        self.anchor = mathutils.Vector(anchor if anchor is not None else (cursor if cursor is not None else (0.0, 0.0, 0.0)))
        self.camera = None
        self.rotation = None
        self.forward = None
        self.origin = None
        self.vertical = not fbp_scene_orientation_is_horizontal(scene)
        if camera is not None and getattr(camera, "type", "") == 'CAMERA':
            try:
                self._bind_camera(camera)
            except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, ZeroDivisionError) as exc:
                _fbp_warn("Could not place new layers in front of the camera", exc)
                self.camera = None

    def _bind_camera(self, camera):
        cam_loc, cam_rot, _cam_scale = camera.matrix_world.decompose()
        cam_rot.normalize()
        forward = cam_rot @ mathutils.Vector((0.0, 0.0, -1.0))
        if forward.length < 1e-8:
            return
        forward.normalize()
        data = camera.data
        clip_start = max(1e-4, float(getattr(data, "clip_start", 0.1) or 0.1))
        clip_end = max(clip_start * 2.0, float(getattr(data, "clip_end", 1000.0) or 1000.0))
        depth = float((self.anchor - cam_loc).dot(forward))
        if not (clip_start * 1.5 < depth < clip_end * 0.95):
            depth = min(max(FBP_CAMERA_PLACEMENT_DEFAULT_DEPTH, clip_start * 2.0), clip_end * 0.5)

        # Frame centre in camera space: honours lens shift and sensor fit.
        frame = data.view_frame(scene=self.scene)
        center_x = sum(v.x for v in frame) / 4.0
        center_y = sum(v.y for v in frame) / 4.0
        if getattr(data, "type", 'PERSP') == 'ORTHO':
            local = mathutils.Vector((center_x, center_y, -depth))
        else:
            frame_z = abs(frame[0].z) if abs(frame[0].z) > 1e-8 else 1.0
            local = mathutils.Vector((center_x, center_y, -frame_z)) * (depth / frame_z)
        self.camera = camera
        self.rotation = cam_rot
        self.forward = forward
        self.origin = cam_loc + cam_rot @ local
        # The layer stands vertically when the camera looks mostly sideways.
        self.vertical = abs(forward.z) < math.sqrt(0.5)

    @property
    def uses_camera(self):
        return self.camera is not None

    def location(self, offset=0.0):
        """World location of a layer ``offset`` units behind the first one."""
        offset = float(offset or 0.0)
        if self.uses_camera:
            return self.origin + self.forward * offset
        location = self.anchor.copy()
        if self.vertical:
            location.y += offset
        else:
            location.z -= offset
        return location

    def orient(self, rig):
        """Turn a freshly built, unparented rig towards the camera."""
        if not rig or not self.uses_camera:
            return False
        try:
            mode = str(getattr(rig, "rotation_mode", 'XYZ') or 'XYZ')
            if mode == 'QUATERNION':
                rig.rotation_quaternion = self.rotation.copy()
            elif mode == 'AXIS_ANGLE':
                axis, angle = self.rotation.to_axis_angle()
                rig.rotation_axis_angle = (angle, axis.x, axis.y, axis.z)
            else:
                rig.rotation_euler = self.rotation.to_euler(mode)
            rig.fbp_is_vertical = bool(self.vertical)
            return True
        except FBP_DATA_IO_ERRORS:
            return False

    def place(self, rig, offset=0.0):
        """Move and orient an already built rig."""
        if not rig:
            return False
        try:
            rig.location = self.location(offset)
        except FBP_DATA_IO_ERRORS:
            return False
        self.orient(rig)
        return True


def fbp_layer_placement(scene, camera=None, anchor=None):
    """Return the placement for new layers; ``camera`` defaults to scene.camera."""
    if camera is None:
        camera = getattr(scene, "camera", None)
    return FBPLayerPlacement(scene, camera, anchor)

def camera_ratio_scale(context):
    """Return local XY scale matching the active render/camera ratio."""
    sc = context.scene if context else bpy.context.scene
    rx = max(1, int(getattr(sc.render, "resolution_x", 1920)))
    ry = max(1, int(getattr(sc.render, "resolution_y", 1080)))
    aspect = rx / ry
    if aspect >= 1.0:
        return (aspect, 1.0, 1.0)
    return (1.0, 1.0 / aspect, 1.0)

def fbp_link_object(obj, context, target_collection=None):
    """Link an object without bpy.ops so import also works outside a 3D View context."""
    collection = target_collection or getattr(context, "collection", None) or context.scene.collection
    collection.objects.link(obj)
    return obj

def fbp_ensure_render_uv_map(mesh, name="UVMap"):
    """Return the named UV map and make it Blender 5.2's render UV map.

    Blender 5.2 exposes an explicit render-active UV pointer/index on the
    collection. Keeping it aligned prevents Crop/Extend from looking correct in
    the viewport while shaders or render jobs sample a different UV layer.
    """
    if mesh is None:
        return None
    try:
        layers = mesh.uv_layers
        uv_name = str(name or "UVMap")
        layer = layers.get(uv_name)
        if layer is None:
            layer = layers.new(name=uv_name)
        if layer is None:
            return None
        try:
            layers.active = layer
        except FBP_DATA_IO_ERRORS:
            pass
        try:
            index = int(layers.find(layer.name))
        except FBP_DATA_IO_ERRORS:
            index = -1
        if index >= 0:
            try:
                layers.active_index = index
            except FBP_DATA_IO_ERRORS:
                pass
            try:
                layers.active_render_index = index
            except FBP_DATA_IO_ERRORS:
                pass
        try:
            layers.active_render = layer
        except FBP_DATA_IO_ERRORS:
            pass
        try:
            layer.active_render = True
        except FBP_DATA_IO_ERRORS:
            pass
        return layer
    except FBP_DATA_IO_ERRORS:
        return None


def fbp_create_rect_mesh(name, size=2.0, with_face=True):
    """Create a rectangular FBP mesh through the Data API.

    with_face=False is used for the control rig wire rectangle.
    with_face=True is used for the renderable plane and receives a UV map.
    """
    half = float(size) * 0.5
    verts = [(-half, -half, 0.0), (half, -half, 0.0), (half, half, 0.0), (-half, half, 0.0)]
    edges = [] if with_face else [(0, 1), (1, 2), (2, 3), (3, 0)]
    faces = [(0, 1, 2, 3)] if with_face else []
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, edges, faces)
    mesh.update()
    if with_face:
        uv_layer = fbp_ensure_render_uv_map(mesh, "UVMap")
        coords = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
        if mesh.polygons:
            for loop_index, uv in zip(mesh.polygons[0].loop_indices, coords, strict=True):
                uv_layer.data[loop_index].uv = uv
    return mesh


def fbp_rig_shape_margin(rig):
    """Return the controller border in rig-local units (0 when shrinking)."""
    from .rig_style import expand_margin
    return expand_margin(rig)


def _fbp_shrink_wire(rig, verts, center):
    """Scale wire vertices towards ``center`` for a negative Expand."""
    from .rig_style import shrink_factor
    factor = shrink_factor(rig)
    if abs(factor - 1.0) <= 1.0e-9:
        return verts
    cx, cy = center
    return [(cx + (x - cx) * factor, cy + (y - cy) * factor, z) for x, y, z in verts]


def _fbp_styled_wire(rig, shape, center, half_extents):
    """Rig-space (verts, edges) of a preset shape around the plane box."""
    from .rig_style import rig_outline
    outline = rig_outline(rig, center, half_extents)
    verts = [(float(x), float(y), 0.0) for x, y in outline]
    edges = [(index, (index + 1) % len(verts)) for index in range(len(verts))]
    return verts, edges


def _fbp_plane_to_rig_matrix(rig, plane):
    """Return the plane-local to rig-local matrix, or None when it is identity.

    The rig wire lives in rig-local space while Crop/Extend write plane-local
    vertices. They only coincide while the plane sits at the rig origin. After
    Blender's Set Origin (or any edit that offsets the child plane) the two
    spaces differ, so the wire must be mapped through the parent relation.
    The relation is read from ``matrix_parent_inverse @ matrix_basis`` instead
    of ``matrix_world`` because world matrices can still be stale while a layer
    is being rebuilt.
    """
    if rig is None or plane is None:
        return None
    try:
        if getattr(plane, "parent", None) == rig:
            relation = plane.matrix_parent_inverse @ plane.matrix_basis
        else:
            relation = rig.matrix_world.inverted_safe() @ plane.matrix_world
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return None
    try:
        identity = mathutils.Matrix.Identity(4)
        if all(
            abs(float(relation[row][col]) - float(identity[row][col])) <= 1.0e-9
            for row in range(4) for col in range(4)
        ):
            return None
    except (IndexError, TypeError, ValueError):
        return None
    return relation


def fbp_plane_bounds_in_rig_space(rig, min_x, max_x, min_y, max_y, plane=None):
    """Map plane-local XY bounds to the rig-local XY bounds of the wire."""
    if plane is None:
        plane = getattr(rig, "fbp_plane_target", None) if rig else None
    bounds = (float(min_x), float(max_x), float(min_y), float(max_y))
    relation = _fbp_plane_to_rig_matrix(rig, plane)
    if relation is None:
        return bounds
    try:
        corners = [
            relation @ mathutils.Vector((x, y, 0.0))
            for x in (bounds[0], bounds[1])
            for y in (bounds[2], bounds[3])
        ]
    except (AttributeError, TypeError, ValueError):
        return bounds
    xs = [float(corner.x) for corner in corners]
    ys = [float(corner.y) for corner in corners]
    return min(xs), max(xs), min(ys), max(ys)


def _fbp_plane_depth_in_rig_space(rig, x=0.0, y=0.0):
    """Rig-local Z of the plane surface, so the wire sits on the image."""
    relation = _fbp_plane_to_rig_matrix(rig, getattr(rig, "fbp_plane_target", None) if rig else None)
    if relation is None:
        return 0.0
    try:
        return float((relation @ mathutils.Vector((float(x), float(y), 0.0))).z)
    except (AttributeError, TypeError, ValueError):
        return 0.0


def _fbp_wire_at_depth(verts, depth):
    if abs(float(depth)) <= 1.0e-9:
        return verts
    return [(x, y, float(depth)) for x, y, _z in verts]


def _fbp_plane_mesh_bounds_in_rig_space(rig):
    plane = getattr(rig, "fbp_plane_target", None) if rig else None
    vertices = tuple(getattr(getattr(plane, "data", None), "vertices", ()) or ())
    if not vertices:
        return None
    xs = [float(vertex.co.x) for vertex in vertices]
    ys = [float(vertex.co.y) for vertex in vertices]
    return fbp_plane_bounds_in_rig_space(rig, min(xs), max(xs), min(ys), max(ys), plane=plane)


_FBP_IMAGE_ALPHA_CACHE = globals().get("_FBP_IMAGE_ALPHA_CACHE", {})
if not isinstance(_FBP_IMAGE_ALPHA_CACHE, dict):
    _FBP_IMAGE_ALPHA_CACHE = {}


_FBP_ALPHA_FOLLOW_STATE = globals().get("_FBP_ALPHA_FOLLOW_STATE", {})
if not isinstance(_FBP_ALPHA_FOLLOW_STATE, dict):
    _FBP_ALPHA_FOLLOW_STATE = {}


def _fbp_alpha_follow_key(rig):
    try:
        return int(rig.as_pointer())
    except (AttributeError, ReferenceError):
        return id(rig)


def fbp_refresh_perfect_rigs(objects):
    """Rebuild Legacy Perfect Shape wires whose rig X/Y scale ratio changed.

    The wire lives in rig space, so stretching the layer would stretch a
    circle into an ellipse; the rebuilt wire divides the scale out again.
    """
    from .rig_style import perfect_scale_key
    refreshed = 0
    for obj in tuple(objects or ()):
        try:
            if not bool(getattr(obj, "is_fbp_control", False)):
                continue
            key = perfect_scale_key(obj)
            if key is None:
                continue
            mesh = getattr(obj, "data", None)
            if mesh is None or not isinstance(mesh, bpy.types.Mesh):
                continue
            if abs(float(mesh.get("fbp_rig_perfect_key", 0.0) or 0.0) - key) <= 1.0e-5:
                continue
        except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            continue
        if fbp_apply_rig_shape(obj):
            refreshed += 1
    return refreshed


def fbp_refresh_alpha_follow_rigs(scene):
    """Rebuild Alpha Outline wires that follow the frame when the frame changes."""
    if scene is None:
        return 0
    refreshed = 0
    for obj in tuple(getattr(scene, "objects", ()) or ()):
        try:
            if (
                not bool(getattr(obj, "is_fbp_control", False))
                or str(getattr(obj, "fbp_rig_shape", "") or "") != "ALPHA"
                or not bool(getattr(obj, "fbp_rig_shape_alpha_follow", False))
                or str(getattr(obj, "mode", "OBJECT") or "OBJECT") != "OBJECT"
                or not fbp_rig_wire_visible(obj)
            ):
                continue
        except ReferenceError:
            continue
        path = fbp_rig_alpha_frame_source(obj, scene)
        if not path or _FBP_ALPHA_FOLLOW_STATE.get(_fbp_alpha_follow_key(obj)) == path:
            continue
        if fbp_apply_rig_shape(obj, "ALPHA"):
            refreshed += 1
    return refreshed


def _fbp_plane_source_image(rig):
    plane = getattr(rig, "fbp_plane_target", None) if rig else None
    for mat in tuple(getattr(getattr(plane, "data", None), "materials", ()) or ()):
        tree = getattr(mat, "node_tree", None) if mat else None
        for node in tuple(getattr(tree, "nodes", ()) or ()):
            if getattr(node, "type", None) == 'TEX_IMAGE' and getattr(node, "image", None):
                return node.image
    return None


def fbp_rig_alpha_frame_source(rig, scene=None, *, force=False):
    """Source file shown now when the Alpha Outline follows the frame, else ""."""
    if not force and not bool(getattr(rig, "fbp_rig_shape_alpha_follow", False)):
        return ""
    scene = scene or getattr(getattr(bpy, "context", None), "scene", None)
    if scene is None:
        return ""
    try:
        from .native_backend import fbp_native_source_path_at_frame
        path, visible = fbp_native_source_path_at_frame(rig, int(scene.frame_current))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return ""
    return path if path and visible and os.path.isfile(path) else ""


def fbp_rig_alpha_union(rig, *, frame_path=None):
    """Return the visible-alpha union of a layer's source, or ``None``.

    Files on disk are read through Pillow (the union of every sequence frame,
    so the outline and Crop Alpha cover the whole animation). Packed or
    generated images fall back to the Blender pixel buffer. ``frame_path``
    restricts the outline to the one frame shown now (Follow Frame).
    """
    from . import rig_alpha_shape as alpha_shape

    if frame_path:
        try:
            union = alpha_shape.alpha_union_from_paths(
                (frame_path,), max_side=alpha_shape.FBP_ALPHA_FRAME_MAX_SIDE,
            )
            if union is not None:
                return union
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as exc:
            _fbp_warn("Could not read frame alpha", exc)

    paths = []
    try:
        from .native_backend import fbp_native_source_sequence_from_rig
        directory, files = fbp_native_source_sequence_from_rig(rig)
        for name in files or ():
            name = str(name or "")
            if name:
                paths.append(name if os.path.isabs(name) else os.path.join(str(directory or ""), name))
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        paths = []
    if paths:
        try:
            union = alpha_shape.alpha_union_from_paths(paths)
            if union is not None:
                return union
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as exc:
            _fbp_warn("Could not read source alpha", exc)

    image = _fbp_plane_source_image(rig)
    if image is None:
        return None
    try:
        filepath = bpy.path.abspath(str(getattr(image, "filepath", "") or ""))
        source = str(getattr(image, "source", "FILE") or "FILE")
        if source == 'FILE' and filepath and os.path.isfile(filepath) and not getattr(image, "packed_file", None):
            union = alpha_shape.alpha_union_from_paths((filepath,))
            if union is not None:
                return union
        if source not in {'FILE', 'GENERATED'}:
            return None
        width, height = (int(value) for value in image.size)
        if width <= 0 or height <= 0:
            return None
        key = (str(image.name_full), width, height, filepath, bool(getattr(image, "is_dirty", False)))
        cached = _FBP_IMAGE_ALPHA_CACHE.get(str(image.name_full))
        if cached is not None and cached[0] == key and not key[-1]:
            return cached[1]
        import numpy as np
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        union = alpha_shape.alpha_union_from_rgba(pixels, width, height)
        if len(_FBP_IMAGE_ALPHA_CACHE) > 16:
            _FBP_IMAGE_ALPHA_CACHE.clear()
        _FBP_IMAGE_ALPHA_CACHE[str(image.name_full)] = (key, union)
        return union
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        _fbp_warn("Could not read image alpha", exc)
        return None


def _fbp_wrap_uv(value, mode):
    if 0.0 <= value <= 1.0:
        return value
    if mode == "REPEAT":
        return value % 1.0
    if mode == "MIRROR":
        period = value % 2.0
        return period if period <= 1.0 else 2.0 - period
    if mode == "EDGE":
        return min(1.0, max(0.0, value))
    return None


def fbp_rig_shown_alpha(rig, scene=None):
    """``(visible, union, extend_mode)`` for the frame the layer shows now.

    ``visible`` is False when the layer shows nothing on this frame; ``union``
    is ``None`` when the alpha cannot be read.
    """
    try:
        from .native_backend import fbp_native_source_path_at_frame
        scene = scene or getattr(getattr(bpy, "context", None), "scene", None)
        path, visible = fbp_native_source_path_at_frame(rig, int(scene.frame_current)) if scene else ("", True)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        path, visible = "", True
    mode = str(getattr(rig, "fbp_extend_mode", "MIRROR") or "MIRROR").upper()
    if not visible:
        return False, None, mode
    frame_path = path if path and os.path.isfile(path) else None
    return True, fbp_rig_alpha_union(rig, frame_path=frame_path), mode


def fbp_rig_alpha_visible_at_uv(rig, u, v, scene=None):
    """True/False when a click at UV (u, v) lands on solid pixels of the
    shown frame (faint pixels and scattered specks do not count).

    Returns ``None`` when the alpha cannot be read, so callers can fall back
    to treating the plane as solid.
    """
    visible, union, mode = fbp_rig_shown_alpha(rig, scene)
    if not visible:
        return False
    if union is None:
        return None
    u = _fbp_wrap_uv(float(u), mode)
    v = _fbp_wrap_uv(float(v), mode)
    if u is None or v is None:
        return False
    from .rig_alpha_shape import solid_at
    solid = solid_at(union, u, v)
    if solid is not None:
        return solid
    mask = union.mask
    rows, cols = mask.shape
    col = min(cols - 1, max(0, int(u * cols)))
    row = min(rows - 1, max(0, int((1.0 - v) * rows)))
    return bool(mask[row, col])


def _fbp_alpha_rig_geometry(rig, margin):
    """Rig-space wire geometry outlining the visible alpha, or ``None``."""
    frame_path = fbp_rig_alpha_frame_source(rig)
    union = fbp_rig_alpha_union(rig, frame_path=frame_path)
    _FBP_ALPHA_FOLLOW_STATE[_fbp_alpha_follow_key(rig)] = frame_path
    if union is None:
        return None
    from . import rig_alpha_shape as alpha_shape
    try:
        _source, cropped, _extended, uv = fbp_plane_reference_bounds(rig)
        style = str(getattr(rig, "fbp_rig_shape_alpha_style", "SMOOTH") or "SMOOTH").upper()
        cells = int(getattr(rig, "fbp_rig_shape_alpha_detail", alpha_shape.FBP_ALPHA_OUTLINE_CELLS) or 64)
        outline = alpha_shape.outline_for_union(
            union, uv, cropped, style=style, margin=margin, cells=cells,
        )
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        _fbp_warn("Could not build alpha rig outline", exc)
        return None
    if outline is None:
        return None
    points, edges = outline
    relation = _fbp_plane_to_rig_matrix(rig, getattr(rig, "fbp_plane_target", None))
    if relation is None:
        verts = [(float(x), float(y), 0.0) for x, y in points]
    else:
        verts = [tuple(relation @ mathutils.Vector((x, y, 0.0))) for x, y in points]
    return verts, edges


def fbp_migrate_legacy_rig_shapes(objects=None):
    """Move rig shapes removed from the menu (Rectangle, Diamond, Hexagon,
    Octagon) to Rectangle or Polygon. Returns the number of layers changed."""
    from .properties import RIG_SHAPE_LEGACY_VALUES

    changed = 0
    for obj in tuple(objects if objects is not None else bpy.data.objects):
        try:
            if not bool(getattr(obj, "is_fbp_control", False)) or getattr(obj, "fbp_rig_shape", "DEFAULT"):
                continue
            getter = getattr(obj, "bl_system_properties_get", None)
            stored = getter() if getter is not None else obj
            raw = stored.get("fbp_rig_shape") if stored is not None else None
            shape, sides = RIG_SHAPE_LEGACY_VALUES.get(int(raw) if raw is not None else -1, ('DEFAULT', 0))
            if sides:
                obj.fbp_rig_shape_sides = sides
            obj.fbp_rig_shape = shape
            changed += 1
        except (*FBP_DATA_ERRORS, TypeError, ValueError):
            continue
    return changed


def fbp_object_local_bounds(obj):
    """Local bounding-box corners of ``obj``.

    A layer with Use Rig off keeps an empty rig mesh (so Blender draws no
    points), so its bounds come from the image plane mapped into rig space.
    """
    bounds = tuple(tuple(corner[:3]) for corner in (getattr(obj, "bound_box", ()) or ()))
    try:
        if not bool(getattr(obj, "is_fbp_control", False)) or len(obj.data.vertices):
            return bounds
        plane = getattr(obj, "fbp_plane_target", None)
        if plane is None:
            return bounds
        corners = tuple(tuple(corner[:3]) for corner in plane.bound_box)
        relation = _fbp_plane_to_rig_matrix(obj, plane)  # None means identity
        if relation is None:
            return corners
        return tuple(tuple(relation @ mathutils.Vector(corner)) for corner in corners)
    except FBP_DATA_ERRORS:
        return bounds


def fbp_show_rig_on_new_layers():
    try:
        from .interface_preferences import fbp_get_addon_preferences
        preferences = fbp_get_addon_preferences()
        return bool(getattr(preferences, "rig_show_on_new_layers", False)) if preferences else False
    except (ImportError, AttributeError, ReferenceError, RuntimeError):
        return False


def fbp_rig_wire_visible(rig):
    """True when the layer shows its rig wire (Use Rig); Custom always shows."""
    if str(getattr(rig, "fbp_rig_shape", "DEFAULT") or "DEFAULT").upper() == "CUSTOM":
        return True
    return bool(getattr(rig, "fbp_rig_visible", True))


def _fbp_write_rig_wire(rig, mesh, verts, edges):
    """Write the wire outline to the rig mesh.

    With Use Rig off the mesh stays empty, so Blender draws nothing (loose
    points would still show as dots); ``fbp_object_local_bounds`` gives the
    layer's bounds from its image plane instead.
    """
    mesh.clear_geometry()
    if fbp_rig_wire_visible(rig):
        verts = [tuple(float(value) for value in vert) for vert in verts]
        edges = [tuple(int(value) for value in edge) for edge in edges]
        mesh.from_pydata(verts, edges, [])
    # A Perfect Shape wire depends on the rig's X/Y scale ratio: remember the
    # ratio it was built for, so a scale change rebuilds it.
    try:
        from .rig_style import perfect_scale_key
        key = perfect_scale_key(rig)
        mesh["fbp_rig_perfect_key"] = float(key) if key is not None else 0.0
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    mesh.update()


def _fbp_rig_shape_wire(rig, shape):
    """Rig-space (verts, edges) for a preset or Alpha Outline shape."""
    margin = fbp_rig_shape_margin(rig)
    bounds = _fbp_plane_mesh_bounds_in_rig_space(rig)
    if bounds is not None:
        min_x, max_x, min_y, max_y = bounds
        # Every shape follows the visible (cropped) plane, so a cropped
        # layer or a moved origin never leaves the wire off the image.
        center = ((max_x + min_x) * 0.5, (max_y + min_y) * 0.5)
        half_extents = (max(0.0001, (max_x - min_x) * 0.5), max(0.0001, (max_y - min_y) * 0.5))
    else:
        offset_x, offset_y = fbp_plane_origin_offset(rig)
        center = (-offset_x, -offset_y)
        half_extents = fbp_native_aspect_half_extents(rig)
    alpha_geometry = _fbp_alpha_rig_geometry(rig, margin) if shape == "ALPHA" else None
    if alpha_geometry is not None:
        verts, edges = alpha_geometry
        return _fbp_shrink_wire(rig, verts, center), edges
    verts, edges = _fbp_styled_wire(rig, shape, center, half_extents)
    return _fbp_wire_at_depth(verts, _fbp_plane_depth_in_rig_space(rig)), edges


def fbp_apply_rig_shape(rig, shape=None, *, size=2.1):
    """Replace only the control-rig wire mesh, preserving plane/media/effects."""
    if rig is None or not bool(getattr(rig, "is_fbp_control", False)):
        return False
    shape = str(shape or getattr(rig, "fbp_rig_shape", "DEFAULT") or "DEFAULT").upper()
    if shape == "CUSTOM":
        return False
    mesh = getattr(rig, "data", None)
    if mesh is None or not isinstance(mesh, bpy.types.Mesh):
        return False
    try:
        # Editing the wire manually remains valid. Presets are applied only when
        # the user explicitly chooses one from the rig panel in Object Mode.
        if str(getattr(rig, "mode", "OBJECT") or "OBJECT") != "OBJECT":
            return False
        fit_mode = str(getattr(rig, "fbp_rig_shape_fit_mode", "FIT_PLANE") or "FIT_PLANE").upper()
        # Use Rig off: nothing is drawn, so skip building the outline at all.
        verts, edges = _fbp_rig_shape_wire(rig, shape) if fbp_rig_wire_visible(rig) else ((), ())
        _fbp_write_rig_wire(rig, mesh, verts, edges)
        mesh["fbp_rig_shape"] = shape
        mesh["fbp_rig_shape_fit_mode"] = fit_mode
        rig.update_tag()
        return True
    except Exception as exc:
        _fbp_warn("Could not apply Frame By Plane rig shape", exc)
        return False

def _fbp_aspect_from_plane_image(rig):
    plane = getattr(rig, "fbp_plane_target", None) if rig else None
    if not plane or not getattr(plane, "data", None):
        return None
    try:
        for mat in plane.data.materials:
            if not mat:
                continue
            try:
                width = float(mat.get("fbp_source_width", 0.0))
                height = float(mat.get("fbp_source_height", 0.0))
                if width > 0.0 and height > 0.0:
                    if width >= height:
                        return 1.0, max(height / width, 0.0001), int(width), int(height)
                    return max(width / height, 0.0001), 1.0, int(width), int(height)
            except FBP_DATA_IO_ERRORS:
                pass
            if not getattr(mat, "node_tree", None):
                continue
            for node in mat.node_tree.nodes:
                if getattr(node, "type", None) != 'TEX_IMAGE':
                    continue
                img = getattr(node, "image", None)
                if not img:
                    continue
                width, height = img.size
                width = float(width)
                height = float(height)
                if width > 0.0 and height > 0.0:
                    if width >= height:
                        return 1.0, max(height / width, 0.0001), int(width), int(height)
                    return max(width / height, 0.0001), 1.0, int(width), int(height)
    except FBP_DATA_IO_ERRORS:
        pass
    return None

def fbp_native_aspect_half_extents(rig):
    """Return normalized half-extents for native image planes.

    Procedural FBP layers keep their image aspect in the rig scale. Native layers
    bake the aspect into the generated plane/frame mesh instead, so crop and
    extend operate on the real visible rectangle and the controller does not
    appear square while the material is correct.
    """
    if not rig:
        return 1.0, 1.0
    try:
        if not bool(rig.get("fbp_native_backend", False)):
            return 1.0, 1.0
    except FBP_DATA_ERRORS:
        return 1.0, 1.0
    material_aspect = _fbp_aspect_from_plane_image(rig)
    try:
        ax = float(rig.get("fbp_native_aspect_x", 0.0))
        ay = float(rig.get("fbp_native_aspect_y", 0.0))
        src_w = float(rig.get("fbp_source_width", 0.0))
        src_h = float(rig.get("fbp_source_height", 0.0))
        # Keep cached dimensions consistent with the current source image.
        # Comparing the actual aspect avoids rewriting valid square-image data
        # every time Crop, Extend or Fit queries the plane bounds.
        if material_aspect:
            real_ax, real_ay, width, height = material_aspect
            cache_mismatch = (
                src_w <= 0.0
                or src_h <= 0.0
                or ax <= 0.0
                or ay <= 0.0
                or abs(ax - real_ax) > 1e-6
                or abs(ay - real_ay) > 1e-6
                or abs(src_w - float(width)) > 0.5
                or abs(src_h - float(height)) > 0.5
            )
            if cache_mismatch:
                ax, ay = real_ax, real_ay
                try:
                    rig["fbp_source_width"] = int(width)
                    rig["fbp_source_height"] = int(height)
                    rig["fbp_native_aspect_x"] = float(ax)
                    rig["fbp_native_aspect_y"] = float(ay)
                except FBP_DATA_IO_ERRORS:
                    pass
                return ax, ay
        if ax > 0.0 and ay > 0.0:
            return ax, ay
    except FBP_DATA_IO_ERRORS:
        pass
    try:
        width = float(rig.get("fbp_source_width", 0.0))
        height = float(rig.get("fbp_source_height", 0.0))
        if width > 0.0 and height > 0.0:
            if width >= height:
                return 1.0, max(height / width, 0.0001)
            return max(width / height, 0.0001), 1.0
    except FBP_DATA_IO_ERRORS:
        pass
    if material_aspect:
        return material_aspect[0], material_aspect[1]
    return 1.0, 1.0

FBP_PLANE_ORIGIN_OFFSET_KEY = "fbp_plane_origin_offset"


def fbp_plane_origin_offset(rig):
    """Where the plane's origin sits on the image, in plane-local XY.

    ``(0, 0)`` is the middle of the uncropped image. Set Layer Origin moves
    it (for example to the middle of a cropped drawing): the plane mesh is
    built around it, so the plane origin and the rig origin stay together.
    """
    try:
        value = rig.get(FBP_PLANE_ORIGIN_OFFSET_KEY) if rig is not None else None
        if value is None or len(value) < 2:
            return 0.0, 0.0
        x, y = float(value[0]), float(value[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            return 0.0, 0.0
        return x, y
    except (TypeError, ValueError) + FBP_DATA_IO_ERRORS:
        return 0.0, 0.0


def fbp_plane_reference_bounds(rig):
    """Return source, cropped and extended plane bounds in local XY space.

    Crop is expressed in the add-on's historical 0..2 range.  The helper uses
    the same one-pixel safety clamp as ``set_plane_mesh_extension`` so viewport
    controls, Crop/Extend guides and the rendered mesh agree exactly.
    """
    base_x, base_y = fbp_native_aspect_half_extents(rig)
    try:
        left = max(0.0, float(getattr(rig, "fbp_extend_left", 0.0)))
        right = max(0.0, float(getattr(rig, "fbp_extend_right", 0.0)))
        bottom = max(0.0, float(getattr(rig, "fbp_extend_bottom", 0.0)))
        top = max(0.0, float(getattr(rig, "fbp_extend_top", 0.0)))
        crop_left = max(0.0, min(1.999999, float(getattr(rig, "fbp_crop_left", 0.0))))
        crop_right = max(0.0, min(1.999999, float(getattr(rig, "fbp_crop_right", 0.0))))
        crop_bottom = max(0.0, min(1.999999, float(getattr(rig, "fbp_crop_bottom", 0.0))))
        crop_top = max(0.0, min(1.999999, float(getattr(rig, "fbp_crop_top", 0.0))))
        source_width = int(rig.get("fbp_source_width", 0) or 0)
        source_height = int(rig.get("fbp_source_height", 0) or 0)
    except FBP_DATA_IO_ERRORS:
        left = right = bottom = top = 0.0
        crop_left = crop_right = crop_bottom = crop_top = 0.0
        source_width = source_height = 0

    max_horizontal_crop = (2.0 - (2.0 / max(1, source_width))) if source_width > 0 else 1.999998
    max_vertical_crop = (2.0 - (2.0 / max(1, source_height))) if source_height > 0 else 1.999998
    max_horizontal_crop = max(0.0, min(1.999998, max_horizontal_crop))
    max_vertical_crop = max(0.0, min(1.999998, max_vertical_crop))
    if crop_left + crop_right > max_horizontal_crop:
        factor = max_horizontal_crop / max(crop_left + crop_right, 1.0e-12)
        crop_left *= factor
        crop_right *= factor
    if crop_bottom + crop_top > max_vertical_crop:
        factor = max_vertical_crop / max(crop_bottom + crop_top, 1.0e-12)
        crop_bottom *= factor
        crop_top *= factor

    offset_x, offset_y = fbp_plane_origin_offset(rig)
    x0 = -base_x + crop_left * base_x - offset_x
    x1 = base_x - crop_right * base_x - offset_x
    y0 = -base_y + crop_bottom * base_y - offset_y
    y1 = base_y - crop_top * base_y - offset_y
    source = (-base_x - offset_x, base_x - offset_x, -base_y - offset_y, base_y - offset_y)
    cropped = (x0, x1, y0, y1)
    extended = (
        x0 - left * base_x, x1 + right * base_x,
        y0 - bottom * base_y, y1 + top * base_y,
    )
    uv = (
        crop_left * 0.5, 1.0 - crop_right * 0.5,
        crop_bottom * 0.5, 1.0 - crop_top * 0.5,
    )
    return source, cropped, extended, uv


def fbp_update_rig_frame_mesh_to_bounds(rig, min_x, max_x, min_y, max_y, margin=None):
    """Keep the wire rig rectangle aligned with the cropped/extended plane bounds."""
    if not rig or not getattr(rig, 'data', None):
        return False
    try:
        shape = str(getattr(rig, "fbp_rig_shape", "DEFAULT") or "DEFAULT").upper()
        if shape == 'CUSTOM':
            return True
        if not fbp_rig_wire_visible(rig):
            _fbp_write_rig_wire(rig, rig.data, (), ())
            return True
        margin = fbp_rig_shape_margin(rig) if margin is None else max(0.0, float(margin))
        # Callers pass plane-local bounds; the wire lives in rig-local space.
        min_x, max_x, min_y, max_y = fbp_plane_bounds_in_rig_space(rig, min_x, max_x, min_y, max_y)
        mesh = rig.data
        center = ((float(max_x) + float(min_x)) * 0.5, (float(max_y) + float(min_y)) * 0.5)
        half_extents = (max(0.0001, (float(max_x) - float(min_x)) * 0.5), max(0.0001, (float(max_y) - float(min_y)) * 0.5))
        alpha_geometry = _fbp_alpha_rig_geometry(rig, margin) if shape == 'ALPHA' else None
        if alpha_geometry is not None:
            verts, edges = alpha_geometry
            verts = _fbp_shrink_wire(rig, verts, center)
        else:
            verts, edges = _fbp_styled_wire(rig, shape, center, half_extents)
            verts = _fbp_wire_at_depth(verts, _fbp_plane_depth_in_rig_space(rig))
        _fbp_write_rig_wire(rig, mesh, verts, edges)
        return True
    except Exception as exc:
        _fbp_warn("Could not update rig frame mesh bounds", exc)
        return False

def fbp_create_mesh_object(name, mesh, context, location=None, target_collection=None):
    obj = bpy.data.objects.new(name, mesh)
    if location is not None:
        obj.location = location
    fbp_link_object(obj, context, target_collection)
    return obj

# SECTION 03 - Color / Gradient / Holdout Rig Builder #
def build_fbp_color_rig(context, name, color, use_emission=True, holdout=False, location=None, target_collection=None, gradient_settings=None):
    sc = context.scene
    location = location or sc.cursor.location.copy()
    target_collection = target_collection or getattr(context, 'collection', None) or sc.collection

    rig_mesh = fbp_create_rect_mesh("Mesh_" + (name or "Color_Plane") + "_Rig", size=2.1, with_face=False)
    rig = fbp_create_mesh_object(name or "Color Plane", rig_mesh, context, location=location, target_collection=target_collection)
    rig.display_type = 'WIRE'
    rig.is_fbp_control = True
    rig.hide_render = True
    fbp_set_rna_property_silent(rig, 'fbp_use_emission', bool(use_emission))
    fbp_set_rna_property_silent(rig, 'fbp_color_plane_emission', bool(use_emission))
    rig.fbp_loop_mode = 'NONE'
    rig.fbp_global_duration = 1
    rig.fbp_start_frame = fbp_creation_start_frame(sc, context)
    rig.fbp_track_cam = bool(getattr(sc, 'fbp_pre_track_cam', False))
    rig.scale = camera_ratio_scale(context)
    rig.fbp_base_scale_vec = rig.scale
    # Creation-time initialization must not invoke the interactive bulk-color callback.
    fbp_set_rna_property_silent(rig, 'fbp_color_tag', 'NONE')
    rig.fbp_is_color_plane = True
    try:
        rig["fbp_auto_color_plane_name"] = str(rig.name)
    except FBP_DATA_IO_ERRORS:
        pass
    rig.fbp_color_plane_color = color
    rig.fbp_color_plane_mode = 'GRADIENT' if gradient_settings else ('HOLDOUT' if holdout else 'SOLID')
    try:
        rig['fbp_procedural_layer_type'] = rig.fbp_color_plane_mode
        rig['fbp_backend_type'] = {
            'GRADIENT': 'PROCEDURAL_GRADIENT',
            'HOLDOUT': 'PROCEDURAL_HOLDOUT',
        }.get(rig.fbp_color_plane_mode, 'PROCEDURAL_COLOR')
        rig.color = tuple(color)
    except FBP_DATA_IO_ERRORS:
        pass
    if gradient_settings:
        rig.fbp_gradient_mode = gradient_settings.get('mode', 'LINEAR')
        rig.fbp_gradient_kind = gradient_settings.get('kind', 'COLOR')
        rig.fbp_gradient_color_a = gradient_settings.get('color_a', (0, 0, 0, 0))
        rig.fbp_gradient_color_b = gradient_settings.get('color_b', color)
        rig.fbp_gradient_reverse = bool(gradient_settings.get('reverse', False))
        rig.fbp_gradient_offset_x = float(gradient_settings.get('offset_x', 0.0))
        rig.fbp_gradient_offset_y = float(gradient_settings.get('offset_y', 0.0))
        rig.fbp_gradient_scale_x = float(gradient_settings.get('scale_x', 1.0))
        rig.fbp_gradient_scale_y = float(gradient_settings.get('scale_y', 1.0))
        rig.fbp_gradient_rotation = float(gradient_settings.get('rotation', 0.0))
    fbp_apply_creation_orientation(rig, sc)

    plane_mesh = fbp_create_rect_mesh("Mesh_Plane_" + (name or "Color_Plane"), size=2.0, with_face=True)
    plane = fbp_create_mesh_object("Plane_" + rig.name, plane_mesh, context, location=location, target_collection=target_collection)
    plane.is_fbp_plane = True
    try:
        if getattr(plane, "data", None) is not None:
            plane.data["fbp_plane_mesh"] = True
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    plane["fbp_parent_rig_name"] = rig.name
    plane['fbp_backend_type'] = rig.get('fbp_backend_type', 'PROCEDURAL_COLOR')
    plane.parent = rig
    try:
        plane.matrix_parent_inverse.identity()
    except FBP_DATA_IO_ERRORS:
        pass
    plane.location = (0, 0, 0)
    plane.rotation_euler = (0, 0, 0)
    plane.hide_select = True
    rig.fbp_plane_target = plane

    fbp_rebuild_color_plane_material(rig)
    try:
        plane.hide_render = not bool(getattr(rig, 'fbp_is_visible', True))
        for poly in plane.data.polygons:
            poly.material_index = 0
    except (AttributeError, ReferenceError, RuntimeError) as exc:
        _fbp_warn('Could not finalize procedural plane render state', exc)

    # New Color and Gradient planes are genuinely static. The Frames panel owns
    # the explicit conversion to a two-row procedural animation, so creation
    # never presents a simple plane as an already animated Multi Color Plane.
    if not holdout:
        fbp_set_rna_property_silent(rig, 'fbp_sequence_show_frames', True)
    if target_collection:
        rig.fbp_collection_name = target_collection.name
        plane.fbp_collection_name = target_collection.name
    try:
        from .ownership import tag_layer_contract
        tag_layer_contract(rig)
    except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    try:
        # Like image layers, new colour planes hide their rig wire unless the
        # Use Rig on New Layers preference is on; click the plane to select.
        fbp_set_rna_property_silent(rig, 'fbp_rig_visible', fbp_show_rig_on_new_layers())
        fbp_apply_rig_shape(rig)
    except FBP_DATA_IO_ERRORS as exc:
        _fbp_warn('Could not apply the default rig visibility', exc)
    return rig

# SECTION 04 - Plane Extension / Crop Geometry #
_FBP_EXTEND_MAX_TILES = 64


def _fbp_edge_pixel_uvs(u_low, u_high, pixels):
    """Return the UVs of the centres of the first and last pixel kept by a crop.

    Edge Pixel gives every added face one UV. Placed on the crop line itself it
    sits between the last kept pixel and the first cropped one, so Closest
    sampling flickers between them (speckles) and Linear sampling blends them:
    after Crop Alpha the cropped pixel is transparent and the border came out
    half transparent or dotted. The centre of the pixel inside the crop gives
    exactly that pixel's colour with either interpolation. ``pixels`` is the
    image size on this axis; 0 (unknown) keeps the crop line.
    """
    if pixels <= 0:
        return u_low, u_high
    epsilon = 1.0e-6
    first = math.floor(u_low * pixels + epsilon)
    last = math.ceil(u_high * pixels - epsilon) - 1
    first = max(0, min(int(pixels) - 1, first))
    last = max(first, min(int(pixels) - 1, last))
    return (first + 0.5) / pixels, (last + 0.5) / pixels


def _fbp_extend_axis_segments(low, high, u_low, u_high, before, after, world_per_uv, mode, pixels=0):
    """Return ``(positions, uv_pairs)`` for one axis of the Extend grid.

    ``positions`` are the vertex coordinates along the axis and ``uv_pairs``
    the ``(uv_at_start, uv_at_end)`` of every segment between them. Extension
    segments sample the *cropped* image: Repeat tiles it, Repeat Flipped
    alternates mirrored tiles starting at the crop edge, Transparent stays
    outside the image and Edge Pixel holds the pixel just inside the crop edge
    (see ``_fbp_edge_pixel_uvs``). The texture's own wrapping cannot do this
    once the image is cropped, because the pixels just past the crop edge are
    the ones the crop removed.
    """
    width = max(u_high - u_low, 1.0e-9)
    mode = str(mode or "MIRROR").upper()
    edge_low, edge_high = _fbp_edge_pixel_uvs(u_low, u_high, pixels)
    edge_samples = {u_low: edge_low, u_high: edge_high}

    def outward(amount, edge_uv, far_uv, outside_uv):
        # Segments from the crop edge outward, nearest first; each item is
        # (uv length, uv at the inner end, uv at the outer end).
        if amount <= 1.0e-8:
            return []
        if mode == "TRANSPARENT":
            return [(amount, outside_uv, outside_uv)]
        edge_sample = edge_samples.get(edge_uv, edge_uv)
        if mode not in {"REPEAT", "MIRROR"}:
            return [(amount, edge_sample, edge_sample)]
        tiles = int(math.ceil(amount / width - 1.0e-9))
        if tiles > _FBP_EXTEND_MAX_TILES:
            return [(amount, edge_sample, edge_sample)]
        direction = 1.0 if far_uv > edge_uv else -1.0
        result = []
        remaining = amount
        for index in range(tiles):
            length = min(width, remaining)
            remaining -= length
            fraction = length / width
            if mode == "MIRROR" and index % 2 == 0:
                inner = edge_uv
                outer = edge_uv + direction * width * fraction
            elif mode == "MIRROR":
                inner = far_uv
                outer = far_uv - direction * width * fraction
            else:
                # Repeat: the tile next to the edge ends with the far side.
                inner = far_uv
                outer = far_uv - direction * width * fraction
            result.append((length, inner, outer))
        return result

    positions = [low]
    uv_pairs = []
    left_segments = outward(before, u_low, u_high, -1.0)
    cursor = low
    left_positions = []
    left_pairs = []
    for length, inner, outer in left_segments:
        outer_position = cursor - length * world_per_uv
        left_positions.append(outer_position)
        left_pairs.append((outer, inner))
        cursor = outer_position
    positions = list(reversed(left_positions)) + [low, high]
    uv_pairs = list(reversed(left_pairs)) + [(u_low, u_high)]
    cursor = high
    for length, inner, outer in outward(after, u_high, u_low, 2.0):
        cursor = cursor + length * world_per_uv
        positions.append(cursor)
        uv_pairs.append((inner, outer))
    return positions, uv_pairs


def set_plane_mesh_extension(rig, left=0.0, right=0.0, bottom=0.0, top=0.0, mode='MIRROR', crop_left=0.0, crop_right=0.0, crop_bottom=0.0, crop_top=0.0):
    """Extend plane borders without scaling/deforming the center image.

    Rebuilds only the child plane mesh. Object transforms are explicitly preserved
    so opening/changing Crop / Extend never moves the rig or the image plane.
    """
    plane = getattr(rig, "fbp_plane_target", None)
    if not plane or not getattr(plane, "data", None):
        return False

    # Preserve transforms as explicit local components.
    # Do not cache/restore rig.matrix_world here: during freshly-created native
    # layers Blender can still have a stale world matrix, and restoring it may
    # undo the just-applied Vertical orientation/depth offset.
    try:
        rig_location = rig.location.copy()
        rig_rotation = rig.rotation_euler.copy()
        rig_scale = rig.scale.copy()
    except Exception:
        rig_location = rig_rotation = rig_scale = None
    try:
        plane_location = plane.location.copy()
        plane_rotation = plane.rotation_euler.copy()
        plane_scale = plane.scale.copy()
        plane_parent_inverse = plane.matrix_parent_inverse.copy()
    except Exception:
        plane_location = plane_rotation = plane_scale = plane_parent_inverse = None

    left = max(0.0, float(left))
    right = max(0.0, float(right))
    bottom = max(0.0, float(bottom))
    top = max(0.0, float(top))
    crop_left = max(0.0, min(1.999999, float(crop_left)))
    crop_right = max(0.0, min(1.999999, float(crop_right)))
    crop_bottom = max(0.0, min(1.999999, float(crop_bottom)))
    crop_top = max(0.0, min(1.999999, float(crop_top)))

    # Keep at least one source pixel on each axis when dimensions are known.
    # The older fixed 1.98 limit was exact only for 100-pixel images and left
    # large transparent borders around tiny artwork on high-resolution canvases.
    try:
        raw_source_width = int(rig.get("fbp_source_width", 0) or 0)
        raw_source_height = int(rig.get("fbp_source_height", 0) or 0)
        source_width = max(1, raw_source_width) if raw_source_width > 0 else 0
        source_height = max(1, raw_source_height) if raw_source_height > 0 else 0
    except FBP_DATA_IO_ERRORS:
        source_width = source_height = 0
    max_horizontal_crop = (2.0 - (2.0 / source_width)) if source_width > 0 else 1.999998
    max_vertical_crop = (2.0 - (2.0 / source_height)) if source_height > 0 else 1.999998
    max_horizontal_crop = max(0.0, min(1.999998, max_horizontal_crop))
    max_vertical_crop = max(0.0, min(1.999998, max_vertical_crop))
    if crop_left + crop_right > max_horizontal_crop:
        scale = max_horizontal_crop / max(crop_left + crop_right, 1e-12)
        crop_left *= scale
        crop_right *= scale
    if crop_bottom + crop_top > max_vertical_crop:
        scale = max_vertical_crop / max(crop_bottom + crop_top, 1e-12)
        crop_bottom *= scale
        crop_top *= scale
    mode = (mode or 'MIRROR').upper()

    base_x, base_y = fbp_native_aspect_half_extents(rig)
    no_extension = left <= 1e-8 and right <= 1e-8 and bottom <= 1e-8 and top <= 1e-8
    expected_polygon_count = 1 if no_extension else 9
    if not no_extension and max(crop_left, crop_right, crop_bottom, crop_top) > 1e-8:
        column_count = len(_fbp_extend_axis_segments(
            0.0, 1.0, crop_left / 2.0, 1.0 - crop_right / 2.0, left / 2.0, right / 2.0, 1.0, mode,
        )[0]) - 1
        row_count = len(_fbp_extend_axis_segments(
            0.0, 1.0, crop_bottom / 2.0, 1.0 - crop_top / 2.0, bottom / 2.0, top / 2.0, 1.0, mode,
        )[0]) - 1
        expected_polygon_count = column_count * row_count
    mesh = plane.data
    offset_x, offset_y = fbp_plane_origin_offset(rig)
    signature = "|".join((
        str(FBP_CROP_EXTEND_CONTRACT_VERSION),
        mode,
        f"{offset_x:.9f}", f"{offset_y:.9f}",
        f"{base_x:.9f}", f"{base_y:.9f}",
        f"{left:.9f}", f"{right:.9f}", f"{bottom:.9f}", f"{top:.9f}",
        f"{crop_left:.9f}", f"{crop_right:.9f}", f"{crop_bottom:.9f}", f"{crop_top:.9f}",
        str(source_width), str(source_height), str(expected_polygon_count),
    ))
    try:
        if (
            int(plane.get("fbp_crop_extend_contract_version", 0) or 0) == FBP_CROP_EXTEND_CONTRACT_VERSION
            and str(plane.get("fbp_crop_extend_mesh_signature", "") or "") == signature
            and len(getattr(mesh, "polygons", ()) or ()) == expected_polygon_count
            and bool(getattr(mesh, "uv_layers", None))
        ):
            return False
    except FBP_DATA_IO_ERRORS:
        pass

    mats = list(mesh.materials)
    try:
        current_material_index = int(mesh.polygons[0].material_index) if mesh.polygons else 0
    except Exception:
        current_material_index = 0
    if mats:
        current_material_index = max(0, min(current_material_index, len(mats) - 1))
    else:
        current_material_index = 0

    # Crop values use the current 0..2 range, corresponding to 0..100% of
    # the local width/height. Native layers apply that percentage to the real
    # image-aspect half extents instead of rebuilding a square plane.
    # The mesh is built around the plane origin (Set Layer Origin).
    x0 = -base_x + (crop_left * base_x) - offset_x
    x1 = base_x - (crop_right * base_x) - offset_x
    y0 = -base_y + (crop_bottom * base_y) - offset_y
    y1 = base_y - (crop_top * base_y) - offset_y
    no_extension = left <= 1e-8 and right <= 1e-8 and bottom <= 1e-8 and top <= 1e-8

    mesh.clear_geometry()
    if no_extension:
        # Crop-only planes need one real quad. The previous 4x4 grid produced
        # eight zero-area border faces whenever extension values were zero.
        verts = [(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)]
        faces = [(0, 1, 2, 3)]
        mesh.from_pydata(verts, [], faces)
        mesh.update()

        mesh.materials.clear()
        for mat in mats:
            if mat:
                mesh.materials.append(mat)

        uv_layer = fbp_ensure_render_uv_map(mesh, "UVMap")
        if mesh.polygons:
            u0 = crop_left / 2.0
            u1 = 1.0 - (crop_right / 2.0)
            v0 = crop_bottom / 2.0
            v1 = 1.0 - (crop_top / 2.0)
            coords = ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
            for loop_index, uv in zip(mesh.polygons[0].loop_indices, coords, strict=True):
                uv_layer.data[loop_index].uv = uv
            mesh.polygons[0].material_index = current_material_index

        fbp_update_rig_frame_mesh_to_bounds(rig, x0, x1, y0, y1)
    else:
        u0 = crop_left / 2.0
        u1 = 1.0 - (crop_right / 2.0)
        v0 = crop_bottom / 2.0
        v1 = 1.0 - (crop_top / 2.0)
        cropped = max(crop_left, crop_right, crop_bottom, crop_top) > 1e-8
        if cropped:
            # Extension starts exactly at the crop edge and samples only the
            # cropped image (see _fbp_extend_axis_segments).
            xs, x_uvs = _fbp_extend_axis_segments(
                x0, x1, u0, u1, left / 2.0, right / 2.0, 2.0 * base_x, mode, source_width,
            )
            ys, y_uvs = _fbp_extend_axis_segments(
                y0, y1, v0, v1, bottom / 2.0, top / 2.0, 2.0 * base_y, mode, source_height,
            )
        else:
            xs = [x0 - (left * base_x), x0, x1, x1 + (right * base_x)]
            ys = [y0 - (bottom * base_y), y0, y1, y1 + (top * base_y)]
            if mode in {'REPEAT', 'MIRROR', 'TRANSPARENT'}:
                ux = [u0 - left / 2.0, u0, u1, u1 + right / 2.0]
                uy = [v0 - bottom / 2.0, v0, v1, v1 + top / 2.0]
            else:
                ux = [u0, u0, u1, u1]
                uy = [v0, v0, v1, v1]
            x_uvs = [(ux[index], ux[index + 1]) for index in range(3)]
            y_uvs = [(uy[index], uy[index + 1]) for index in range(3)]
        columns = len(xs)
        verts = [(x, y, 0.0) for y in ys for x in xs]

        def vid(ix, iy):
            return iy * columns + ix

        faces = []
        face_cells = []
        for iy in range(len(ys) - 1):
            for ix in range(columns - 1):
                faces.append((vid(ix, iy), vid(ix + 1, iy), vid(ix + 1, iy + 1), vid(ix, iy + 1)))
                face_cells.append((ix, iy))

        mesh.from_pydata(verts, [], faces)
        mesh.update()

        mesh.materials.clear()
        for mat in mats:
            if mat:
                mesh.materials.append(mat)

        uv_layer = fbp_ensure_render_uv_map(mesh, "UVMap")

        # Blender's primitive plane UV orientation is local XY. Assign per face loop.
        for poly, (ix, iy) in zip(mesh.polygons, face_cells, strict=True):
            ua, ub = x_uvs[ix]
            va, vb = y_uvs[iy]
            coords = ((ua, va), (ub, va), (ub, vb), (ua, vb))
            for loop_index, uv in zip(poly.loop_indices, coords, strict=True):
                uv_layer.data[loop_index].uv = uv
            poly.material_index = current_material_index

        fbp_update_rig_frame_mesh_to_bounds(rig, xs[0], xs[-1], ys[0], ys[-1])

    rig["fbp_extend_left"] = left
    rig["fbp_extend_right"] = right
    rig["fbp_extend_bottom"] = bottom
    rig["fbp_extend_top"] = top
    rig["fbp_extend_mode"] = mode
    rig["fbp_crop_left"] = crop_left
    rig["fbp_crop_right"] = crop_right
    rig["fbp_crop_bottom"] = crop_bottom
    rig["fbp_crop_top"] = crop_top
    try:
        plane["fbp_crop_extend_mesh_signature"] = signature
        plane["fbp_crop_extend_contract_version"] = FBP_CROP_EXTEND_CONTRACT_VERSION
    except FBP_DATA_IO_ERRORS:
        pass

    # Rebuilding mesh data must never change user transforms.
    try:
        if rig_location is not None:
            rig.location = rig_location
        if rig_rotation is not None:
            rig.rotation_euler = rig_rotation
        if rig_scale is not None:
            rig.scale = rig_scale
    except FBP_DATA_IO_ERRORS:
        pass
    try:
        if plane_location is not None:
            plane.location = plane_location
        if plane_rotation is not None:
            plane.rotation_euler = plane_rotation
        if plane_scale is not None:
            plane.scale = plane_scale
        if plane_parent_inverse is not None:
            plane.matrix_parent_inverse = plane_parent_inverse
    except FBP_DATA_IO_ERRORS:
        pass
    return True

def fbp_upgrade_edge_pixel_extend_meshes():
    """Rebuild Edge Pixel Extend meshes saved before the pixel-centre sampling.

    Only cropped layers with Extend in Edge Pixel mode are touched; their mesh
    is rebuilt in place and transforms are kept. Returns how many changed.
    """
    changed = 0
    for rig in tuple(getattr(bpy.data, "objects", ()) or ()):
        try:
            if not bool(getattr(rig, "is_fbp_control", False)):
                continue
            if str(getattr(rig, "fbp_extend_mode", "") or "").upper() != "EDGE":
                continue
            plane = getattr(rig, "fbp_plane_target", None)
            if not plane or not getattr(plane, "data", None):
                continue
            if int(plane.get("fbp_crop_extend_contract_version", 0) or 0) >= FBP_CROP_EXTEND_CONTRACT_VERSION:
                continue
            extend = [float(getattr(rig, f"fbp_extend_{side}", 0.0) or 0.0) for side in ("left", "right", "bottom", "top")]
            crop = [float(getattr(rig, f"fbp_crop_{side}", 0.0) or 0.0) for side in ("left", "right", "bottom", "top")]
            if max(extend) <= 1.0e-8 or max(crop) <= 1.0e-8:
                continue
            if set_plane_mesh_extension(rig, *extend, "EDGE", *crop):
                changed += 1
        except FBP_DATA_IO_ERRORS:
            continue
    return changed


# SECTION 05 - Fit to Camera #
def fbp_rig_base_image_size(rig):
    """Return local image dimensions for fit-to-camera, ignoring extensions."""
    try:
        if bool(rig.get("fbp_native_backend", False)):
            base_x, base_y = fbp_native_aspect_half_extents(rig)
            return 2.0 * max(base_x, 0.0001), 2.0 * max(base_y, 0.0001)
    except FBP_DATA_IO_ERRORS:
        pass
    base_x = max(float(getattr(rig, "fbp_base_scale_vec", (1.0, 1.0, 1.0))[0]), 0.0001)
    base_y = max(float(getattr(rig, "fbp_base_scale_vec", (1.0, 1.0, 1.0))[1]), 0.0001)
    return 2.0 * base_x, 2.0 * base_y

FBP_FIT_MODE_ITEMS = (
    ('CONTAIN', "Fit Inside", "Scale uniformly until the first image side touches the camera border; the whole image stays visible", 'FULLSCREEN_EXIT', 0),
    ('COVER', "Fill Frame", "Scale uniformly until the image covers the whole camera frame; the longer side is cropped by the frame", 'FULLSCREEN_ENTER', 1),
    ('WIDTH', "Match Width", "Scale uniformly so the image width matches the camera frame width", 'ARROW_LEFTRIGHT', 2),
    ('HEIGHT', "Match Height", "Scale uniformly so the image height matches the camera frame height", 'EMPTY_SINGLE_ARROW', 3),
    ('STRETCH', "Stretch", "Scale width and height separately so the image matches the camera frame exactly, changing its proportions", 'MOD_LENGTH', 4),
)
FBP_FIT_MODES = frozenset(item[0] for item in FBP_FIT_MODE_ITEMS)


def fbp_scene_fit_mode(scene):
    mode = str(getattr(scene, "fbp_fit_mode", 'CONTAIN') or 'CONTAIN')
    return mode if mode in FBP_FIT_MODES else 'CONTAIN'


def fbp_camera_frame_size(scene, cam, depth):
    """Return the camera frame (width, height) in world units at ``depth``."""
    frame = cam.data.view_frame(scene=scene)
    width = abs(max(v.x for v in frame) - min(v.x for v in frame))
    height = abs(max(v.y for v in frame) - min(v.y for v in frame))
    if getattr(cam.data, 'type', '') == 'ORTHO':
        return width, height
    if getattr(cam.data, 'type', '') == 'PANO':
        return 0.0, 0.0
    frame_z = abs(frame[0].z) if abs(frame[0].z) > 1e-6 else 1.0
    projection_scale = abs(depth) / frame_z
    return width * projection_scale, height * projection_scale


def apply_fit_to_camera(context, rig, cam, mode=None, align=False):
    """Fit the real image rectangle to the camera frame.

    ``mode`` is one of FBP_FIT_MODES (default: the Scene Fit Mode). With
    ``align`` the layer is also centred on the camera frame and turned to
    face the camera at its current depth. Perspective and orthographic
    cameras are both measured at the layer's depth along the view axis, so
    the result does not depend on where the layer sits beside the axis.
    Crop / Extend and the wire rig are ignored.
    """
    if not rig or not cam or getattr(cam, "type", "") != 'CAMERA':
        return False
    if align:
        # A box turned apart from its layer would tilt the fitted image.
        try:
            from .layer_cage import reset_box_orientation
            reset_box_orientation(rig)
        except (ImportError, AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
            pass
    scene = context.scene if context else bpy.context.scene
    mode = mode if mode in FBP_FIT_MODES else fbp_scene_fit_mode(scene)
    is_ortho = getattr(cam.data, 'type', '') == 'ORTHO'

    if align:
        placement = FBPLayerPlacement(scene, cam, rig.matrix_world.translation.copy())
        if not placement.uses_camera:
            return False
        target_location = placement.location(0.0)
        target_rotation = placement.rotation
    else:
        target_location = rig.matrix_world.translation.copy()
        target_rotation = None

    cam_loc, cam_rot, _cam_scale = cam.matrix_world.decompose()
    forward = cam_rot @ mathutils.Vector((0.0, 0.0, -1.0))
    depth = (target_location - cam_loc).dot(forward)
    if abs(depth) < 0.001 and not is_ortho:
        return False
    frame_width, frame_height = fbp_camera_frame_size(scene, cam, depth)
    if frame_width <= 0.0 or frame_height <= 0.0:
        return False

    base_vec = getattr(rig, "fbp_base_scale_vec", (1.0, 1.0, 1.0))
    try:
        native_geometry = bool(rig.get("fbp_native_backend", False))
    except Exception:
        native_geometry = False
    if native_geometry:
        # Native planes carry image aspect in mesh geometry, so fit-to-camera
        # must scale uniformly. Procedural layers carry aspect in rig.scale.
        base_x = base_y = base_z = 1.0
    else:
        base_x = max(float(base_vec[0]), 0.0001)
        base_y = max(float(base_vec[1]), 0.0001)
        base_z = max(float(base_vec[2]), 0.0001)
    img_width, img_height = fbp_rig_base_image_size(rig)
    if img_width <= 0 or img_height <= 0:
        return False

    factor_x = frame_width / img_width
    factor_y = frame_height / img_height
    if mode == 'COVER':
        factor_x = factor_y = max(factor_x, factor_y)
    elif mode == 'WIDTH':
        factor_y = factor_x
    elif mode == 'HEIGHT':
        factor_x = factor_y
    elif mode == 'CONTAIN':
        factor_x = factor_y = min(factor_x, factor_y)
    factor_z = math.sqrt(factor_x * factor_y)

    # A scaled parent would multiply the result: divide its world scale out.
    parent = getattr(rig, "parent", None)
    parent_scale = parent.matrix_world.to_scale() if parent is not None else mathutils.Vector((1.0, 1.0, 1.0))
    parent_scale = [value if abs(value) > 1e-8 else 1.0 for value in parent_scale]

    if align:
        try:
            world = mathutils.Matrix.LocRotScale(target_location, target_rotation, rig.matrix_world.to_scale())
            rig.matrix_world = world
            rig.fbp_is_vertical = bool(placement.vertical)
        except FBP_DATA_IO_ERRORS:
            pass
    rig.scale = (
        base_x * factor_x / parent_scale[0],
        base_y * factor_y / parent_scale[1],
        base_z * factor_z / parent_scale[2],
    )
    return True

# SECTION 06 - Image Sequence Rig Builder #
def fbp_prepare_media_source(context, directory, files_list, item_durations=None):
    """Resolve one Pillow-backed source to Blender-readable cached PNG frames."""
    files_list = [str(f) for f in (files_list or []) if f]
    original_durations = list(item_durations) if item_durations is not None else None
    if not files_list:
        return directory, [], original_durations, None

    render = getattr(getattr(context, "scene", None), "render", None)
    fps = float(getattr(render, "fps", 24) or 24) / max(
        0.001, float(getattr(render, "fps_base", 1.0) or 1.0)
    )

    def prepare_one(source_path, extension):
        roots = fbp_media_cache_roots("media", fbp_default_pillow_cache_root(source_path))
        last_error = None
        for root in roots:
            try:
                os.makedirs(root, exist_ok=True)
                return fbp_prepare_pillow_media(source_path, cache_root=root, fps=fps)
            except OSError as exc:
                last_error = exc
                continue
            except Exception as exc:
                if extension in FBP_PILLOW_CONVERT_EXTENSIONS:
                    raise RuntimeError(f"Could not decode {extension.lstrip('.').upper()} media: {exc}") from exc
                _fbp_warn("Animated image extraction skipped", exc)
                return None
        exc = last_error or OSError("Blender did not provide a writable media cache")
        if extension in FBP_PILLOW_CONVERT_EXTENSIONS:
            raise RuntimeError(f"Could not convert {extension.lstrip('.').upper()} media: {exc}") from exc
        _fbp_warn("Animated image extraction skipped", exc)
        return None

    expanded_files = []
    expanded_durations = []
    prepared_sources = []
    for index, filename in enumerate(files_list):
        source_path = filename
        if not os.path.isabs(source_path):
            source_path = os.path.join(str(directory or ""), source_path)
        source_path = os.path.abspath(source_path)
        extension = os.path.splitext(source_path)[1].lower()
        # A normal numbered PNG/GIF/WebP sequence is already native and must
        # not be opened once per row merely to look for embedded animation.
        should_prepare = len(files_list) == 1 or extension in FBP_PILLOW_CONVERT_EXTENSIONS
        prepared = prepare_one(source_path, extension) if should_prepare else None
        try:
            original_duration = (
                max(1, int(original_durations[index]))
                if original_durations is not None and index < len(original_durations)
                else 1
            )
        except (TypeError, ValueError):
            original_duration = 1
        if prepared is None:
            expanded_files.append(filename)
            expanded_durations.append(original_duration)
            continue

        prepared_sources.append(prepared)
        for frame_index, frame_name in enumerate(prepared.files):
            expanded_files.append(os.path.join(prepared.output_directory, frame_name))
            if prepared.animated:
                expanded_durations.append(prepared.durations[frame_index])
            else:
                expanded_durations.append(original_duration)

    if not prepared_sources:
        return directory, files_list, original_durations, None

    prepared_media = prepared_sources[0] if len(files_list) == 1 else None
    if prepared_media is not None:
        directory = prepared_media.output_directory
        expanded_files = [os.path.basename(path) for path in expanded_files]
    return directory, expanded_files, expanded_durations, prepared_media


def fbp_store_prepared_media_metadata(rig, prepared_media) -> None:
    keys = (
        "fbp_pillow_source_path",
        "fbp_pillow_source_format",
        "fbp_pillow_source_cache_key",
        "fbp_pillow_source_animated",
        "fbp_pillow_source_cache_reused",
        "fbp_pillow_source_durations_ms",
    )
    if prepared_media is None:
        for key in keys:
            try:
                if key in rig:
                    del rig[key]
            except FBP_DATA_IO_ERRORS:
                pass
        return
    try:
        rig["fbp_pillow_source_path"] = prepared_media.source_path
        rig["fbp_pillow_source_format"] = prepared_media.source_format
        rig["fbp_pillow_source_cache_key"] = prepared_media.cache_key
        rig["fbp_pillow_source_animated"] = bool(prepared_media.animated)
        rig["fbp_pillow_source_cache_reused"] = bool(prepared_media.reused_cache)
        rig["fbp_pillow_source_durations_ms"] = "|".join(
            f"{value:.6f}" for value in prepared_media.source_durations_ms
        )
    except FBP_DATA_IO_ERRORS:
        pass


def build_fbp_rig(
    context, rig_name, directory, files_list, location, color_tag='NONE',
    target_collection=None, color_variant_index=0, follow_collection_color=True,
    item_durations=None, source_frame_numbers=None, source_preset="",
):
    """Create an FBP image layer using Blender's native Image Sequence backend only."""
    directory, files_list, item_durations, prepared_media = fbp_prepare_media_source(
        context, directory, files_list, item_durations,
    )

    from .native_backend import build_native_fbp_rig
    try:
        rig = build_native_fbp_rig(
            context, rig_name, directory, files_list, location,
            color_tag=color_tag,
            target_collection=target_collection,
            color_variant_index=color_variant_index,
            follow_collection_color=follow_collection_color,
            item_durations=item_durations,
        )
        if source_preset:
            try:
                rig["fbp_import_preset"] = str(source_preset)
                rig["fbp_source_frame_numbers"] = "|".join(
                    str(int(value)) for value in (source_frame_numbers or ())
                )
            except FBP_DATA_IO_ERRORS:
                pass
        if prepared_media is not None:
            fbp_store_prepared_media_metadata(rig, prepared_media)
        fbp_set_rna_property_silent(rig, "fbp_sequence_show_frames", len(files_list) > 1)
        if len(files_list) > 1:
            natural_order = sorted(files_list, key=natural_sort_key)
            is_reversed = files_list == list(reversed(natural_order)) and files_list != natural_order
            fbp_set_rna_property_silent(rig, "fbp_sequence_reversed", is_reversed)
        # New image layers get a controller that follows their visible pixels.
        # Layers without readable alpha (videos) keep the rectangle fallback.
        try:
            fbp_set_rna_property_silent(rig, "fbp_rig_shape", "ALPHA")
            fbp_set_rna_property_silent(rig, "fbp_rig_visible", fbp_show_rig_on_new_layers())
            fbp_apply_rig_shape(rig, "ALPHA")
        except FBP_DATA_IO_ERRORS as exc:
            _fbp_warn("Could not apply the default Alpha Outline", exc)
        return rig
    except Exception as exc:
        _fbp_warn("Native Image Sequence import failed", exc)
        raise RuntimeError(f"Frame by Plane native Image Sequence import failed: {exc}") from exc
