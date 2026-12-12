"""Subdivide a Geometry Nodes effect only up to the density it asks for.

An effect that runs ``Subdivide Mesh`` at its full level on whatever reaches
it multiplies the faces of a plane that an earlier effect already subdivided:
Wind before Mesh Wiggle gave every layer 4 ** (4 + 2) faces where 4 ** 4
were enough, and 20 such layers took most of a frame. The patched group
computes the missing levels instead::

    level = max(0, ceil(Subdivision - log4(input faces)))

A single-quad plane still gets exactly ``Subdivision`` levels; a plane that is
already as dense gets none; one in between gets only the missing levels,
rounded up so the result is never coarser than requested.
"""

from .runtime import fbp_warn

ADAPTIVE_SUBDIVISION_VERSION = 1
ADAPTIVE_SUBDIVISION_KEY = "fbp_adaptive_subdivision_version"
_MARKER = "FBP Adaptive Level"
_DATA_ERRORS = (AttributeError, KeyError, ReferenceError, RuntimeError, TypeError, ValueError)


def _math(nodes, operation, name, location):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    node.name = name
    node.label = name
    node.location = location
    return node


def _patch_one(group, subdivide):
    nodes = group.nodes
    links = group.links
    mesh_in = subdivide.inputs.get("Mesh")
    level_in = subdivide.inputs.get("Level")
    if mesh_in is None or level_in is None:
        return False
    if level_in.is_linked:
        level_source = level_in.links[0].from_socket
        if getattr(level_source.node, "name", "").startswith(_MARKER):
            return False
    else:
        level_source = None
    if not mesh_in.is_linked:
        return False
    mesh_source = mesh_in.links[0].from_socket
    x, y = float(subdivide.location.x), float(subdivide.location.y)

    face_count = nodes.new("GeometryNodeAttributeDomainSize")
    face_count.component = 'MESH'
    face_count.name = f"{_MARKER} Face Count"
    face_count.label = "Input Face Count"
    face_count.location = (x - 900.0, y + 220.0)
    links.new(mesh_source, face_count.inputs["Geometry"])

    faces = _math(nodes, "MAXIMUM", f"{_MARKER} Faces", (x - 720.0, y + 220.0))
    links.new(face_count.outputs["Face Count"], faces.inputs[0])
    faces.inputs[1].default_value = 1.0

    existing = _math(nodes, "LOGARITHM", f"{_MARKER} Existing Levels", (x - 560.0, y + 220.0))
    links.new(faces.outputs[0], existing.inputs[0])
    existing.inputs[1].default_value = 4.0

    missing = _math(nodes, "SUBTRACT", f"{_MARKER} Missing Levels", (x - 400.0, y + 220.0))
    if level_source is not None:
        links.new(level_source, missing.inputs[0])
    else:
        missing.inputs[0].default_value = float(level_in.default_value)
    links.new(existing.outputs[0], missing.inputs[1])

    # log4(4 ** n) can come out a hair above or below n.
    guard = _math(nodes, "SUBTRACT", f"{_MARKER} Rounding Guard", (x - 260.0, y + 220.0))
    links.new(missing.outputs[0], guard.inputs[0])
    guard.inputs[1].default_value = 0.0001

    rounded = _math(nodes, "CEIL", f"{_MARKER} Rounded", (x - 120.0, y + 220.0))
    links.new(guard.outputs[0], rounded.inputs[0])

    level = _math(nodes, "MAXIMUM", _MARKER, (x - 120.0, y + 120.0))
    links.new(rounded.outputs[0], level.inputs[0])
    level.inputs[1].default_value = 0.0
    links.new(level.outputs[0], level_in)
    return True


ADAPTIVE_SUBDIVISION_EFFECTS = frozenset({"MESH_WIGGLE", "WIND_BENDER"})


def patch_adaptive_subdivision(group):
    """Make every Subdivide Mesh of ``group`` adaptive. Idempotent.

    Returns True when the group was changed.
    """
    if group is None or getattr(group, "bl_idname", "") != "GeometryNodeTree":
        return False
    try:
        if int(group.get(ADAPTIVE_SUBDIVISION_KEY, 0) or 0) >= ADAPTIVE_SUBDIVISION_VERSION:
            return False
        changed = False
        for node in tuple(group.nodes):
            if getattr(node, "bl_idname", "") == "GeometryNodeSubdivideMesh":
                changed = _patch_one(group, node) or changed
        group[ADAPTIVE_SUBDIVISION_KEY] = ADAPTIVE_SUBDIVISION_VERSION
        return changed
    except _DATA_ERRORS as exc:
        fbp_warn(f"Could not make subdivision adaptive in {getattr(group, 'name', '?')}", exc)
        return False

