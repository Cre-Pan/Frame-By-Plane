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

Crumple works on separate pieces too (Frame Stack slices, Broken Glass
shards), where a face count says nothing about the density of one piece. Its
level comes from the largest face instead, and a face budget stops the last
case that can still explode: one large face next to thousands of small ones.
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


def face_estimate(group, geometry, prefix, x, y):
    """Count the faces of ``geometry``, copies included, without realizing it.

    Returns ``(sample, faces)``: the sample is the mesh plus one realized copy,
    the count assumes that every other copy is as heavy as that one.
    """
    nodes, links = group.nodes, group.links

    def add(kind, label, dx, dy=0.0):
        node = nodes.new(kind)
        node.name = node.label = f"{prefix} {label}"
        node.location = (x + dx, y + dy)
        return node

    index = add("GeometryNodeInputIndex", "Copy Index", 0.0, -160.0)
    others = _math(nodes, "GREATER_THAN", f"{prefix} Other Copies", (x + 180.0, y - 160.0))
    links.new(index.outputs[0], others.inputs[0])
    others.inputs[1].default_value = 0.5
    first = add("GeometryNodeDeleteGeometry", "First Copy", 360.0)
    first.domain = 'INSTANCE'
    links.new(geometry, first.inputs["Geometry"])
    links.new(others.outputs[0], first.inputs["Selection"])
    sample = add("GeometryNodeRealizeInstances", "Sample", 540.0)
    links.new(first.outputs["Geometry"], sample.inputs["Geometry"])
    size = add("GeometryNodeAttributeDomainSize", "Sample Size", 720.0)
    size.component = 'MESH'
    links.new(sample.outputs["Geometry"], size.inputs["Geometry"])
    copies = add("GeometryNodeAttributeDomainSize", "Copies", 720.0, 200.0)
    copies.component = 'INSTANCES'
    links.new(geometry, copies.inputs["Geometry"])
    count = _math(nodes, "MAXIMUM", f"{prefix} Copy Count", (x + 900.0, y + 200.0))
    links.new(copies.outputs["Instance Count"], count.inputs[0])
    count.inputs[1].default_value = 1.0
    faces = _math(nodes, "MULTIPLY", f"{prefix} Faces", (x + 1080.0, y))
    links.new(size.outputs["Face Count"], faces.inputs[0])
    links.new(count.outputs[0], faces.inputs[1])
    return sample.outputs["Geometry"], faces.outputs[0]


def budget_level(group, faces, budget, prefix, x, y, *, minimum=0.0):
    """Return how many times ``faces`` can be subdivided within ``budget``.

    ``minimum`` levels are always allowed, whatever the budget says.
    """
    nodes, links = group.nodes, group.links
    safe = _math(nodes, "MAXIMUM", f"{prefix} Safe Faces", (x, y))
    links.new(faces, safe.inputs[0])
    safe.inputs[1].default_value = 1.0
    ratio = _math(nodes, "DIVIDE", f"{prefix} Room", (x + 180.0, y))
    ratio.inputs[0].default_value = float(budget)
    links.new(safe.outputs[0], ratio.inputs[1])
    levels = _math(nodes, "LOGARITHM", f"{prefix} Room Levels", (x + 360.0, y))
    links.new(ratio.outputs[0], levels.inputs[0])
    levels.inputs[1].default_value = 4.0
    guard = _math(nodes, "ADD", f"{prefix} Room Guard", (x + 540.0, y))
    links.new(levels.outputs[0], guard.inputs[0])
    guard.inputs[1].default_value = 0.0001
    whole = _math(nodes, "FLOOR", f"{prefix} Whole Levels", (x + 720.0, y))
    links.new(guard.outputs[0], whole.inputs[0])
    level = _math(nodes, "MAXIMUM", f"{prefix} Budget Level", (x + 900.0, y))
    links.new(whole.outputs[0], level.inputs[0])
    level.inputs[1].default_value = minimum
    return level.outputs[0]


def _patch_by_face_size(group, subdivide):
    """Subdivide until the largest face is as small as the level asks for."""
    nodes, links = group.nodes, group.links
    mesh_in = subdivide.inputs["Mesh"]
    level_in = subdivide.inputs["Level"]
    if not mesh_in.is_linked or not level_in.is_linked:
        return False
    level_source = level_in.links[0].from_socket
    if level_source.node.name.startswith(_MARKER):
        return False
    source = mesh_in.links[0].from_socket
    x, y = float(subdivide.location.x) - 2600.0, float(subdivide.location.y) + 700.0
    sample, faces = face_estimate(group, source, _MARKER, x, y)

    area = nodes.new("GeometryNodeInputMeshFaceArea")
    area.name = area.label = f"{_MARKER} Face Area"
    area.location = (x + 720.0, y - 360.0)
    largest = nodes.new("GeometryNodeAttributeStatistic")
    largest.data_type = 'FLOAT'
    largest.domain = 'FACE'
    largest.name = largest.label = f"{_MARKER} Largest Face"
    largest.location = (x + 900.0, y - 360.0)
    links.new(sample, largest.inputs["Geometry"])
    links.new(area.outputs[0], next(item for item in largest.inputs if item.name == "Attribute" and item.enabled))
    bounds = nodes.new("GeometryNodeBoundBox")
    bounds.name = bounds.label = f"{_MARKER} Bounds"
    bounds.location = (x + 720.0, y - 700.0)
    links.new(sample, bounds.inputs["Geometry"])
    size = nodes.new("ShaderNodeVectorMath")
    size.operation = 'SUBTRACT'
    size.name = size.label = f"{_MARKER} Size"
    size.location = (x + 900.0, y - 700.0)
    links.new(bounds.outputs["Max"], size.inputs[0])
    links.new(bounds.outputs["Min"], size.inputs[1])
    sides = nodes.new("ShaderNodeSeparateXYZ")
    sides.name = sides.label = f"{_MARKER} Sides"
    sides.location = (x + 1080.0, y - 700.0)
    links.new(size.outputs["Vector"], sides.inputs[0])
    # The side with the largest area, so a tilted plane counts like a flat one.
    previous = None
    for offset, (first, second) in enumerate((("X", "Y"), ("Y", "Z"), ("X", "Z"))):
        side = _math(nodes, "MULTIPLY", f"{_MARKER} Side {first}{second}", (x + 1260.0, y - 700.0 - offset * 180.0))
        links.new(sides.outputs[first], side.inputs[0])
        links.new(sides.outputs[second], side.inputs[1])
        if previous is None:
            previous = side.outputs[0]
            continue
        widest = _math(nodes, "MAXIMUM", f"{_MARKER} Widest {offset}", (x + 1440.0, y - 700.0 - offset * 180.0))
        links.new(previous, widest.inputs[0])
        links.new(side.outputs[0], widest.inputs[1])
        previous = widest.outputs[0]
    safe_area = _math(nodes, "MAXIMUM", f"{_MARKER} Safe Area", (x + 1260.0, y - 360.0))
    links.new(largest.outputs["Max"], safe_area.inputs[0])
    safe_area.inputs[1].default_value = 1.0e-12
    ratio = _math(nodes, "DIVIDE", f"{_MARKER} Size Ratio", (x + 1620.0, y - 500.0))
    links.new(previous, ratio.inputs[0])
    links.new(safe_area.outputs[0], ratio.inputs[1])
    safe_ratio = _math(nodes, "MAXIMUM", f"{_MARKER} Safe Ratio", (x + 1800.0, y - 500.0))
    links.new(ratio.outputs[0], safe_ratio.inputs[0])
    safe_ratio.inputs[1].default_value = 1.0
    existing = _math(nodes, "LOGARITHM", f"{_MARKER} Existing Levels", (x + 1980.0, y - 500.0))
    links.new(safe_ratio.outputs[0], existing.inputs[0])
    existing.inputs[1].default_value = 4.0
    missing = _math(nodes, "SUBTRACT", f"{_MARKER} Missing Levels", (x + 2160.0, y - 500.0))
    links.new(level_source, missing.inputs[0])
    links.new(existing.outputs[0], missing.inputs[1])
    guard = _math(nodes, "SUBTRACT", f"{_MARKER} Rounding Guard", (x + 2160.0, y - 320.0))
    links.new(missing.outputs[0], guard.inputs[0])
    guard.inputs[1].default_value = 0.001
    rounded = _math(nodes, "CEIL", f"{_MARKER} Rounded", (x + 2340.0, y - 320.0))
    links.new(guard.outputs[0], rounded.inputs[0])
    room = budget_level(group, faces, SUBDIVISION_FACE_BUDGET, _MARKER, x + 1260.0, y)
    capped = _math(nodes, "MINIMUM", f"{_MARKER} Within Budget", (x + 2340.0, y - 140.0))
    links.new(rounded.outputs[0], capped.inputs[0])
    links.new(room, capped.inputs[1])
    level = _math(nodes, "MAXIMUM", _MARKER, (x + 2340.0, y))
    links.new(capped.outputs[0], level.inputs[0])
    level.inputs[1].default_value = 0.0
    links.new(level.outputs[0], level_in)
    return True


# Faces a subdivision may produce on its own: 4 ** 9, a 512 x 512 grid.
SUBDIVISION_FACE_BUDGET = 262144
_BY_FACE_SIZE = frozenset({"STOP_MOTION_CRUMPLE"})
ADAPTIVE_SUBDIVISION_EFFECTS = frozenset({"MESH_WIGGLE", "WIND_BENDER"}) | _BY_FACE_SIZE


def patch_adaptive_subdivision(group, effect_id=""):
    """Make every Subdivide Mesh of ``group`` adaptive. Idempotent.

    Returns True when the group was changed.
    """
    if group is None or getattr(group, "bl_idname", "") != "GeometryNodeTree":
        return False
    try:
        if int(group.get(ADAPTIVE_SUBDIVISION_KEY, 0) or 0) >= ADAPTIVE_SUBDIVISION_VERSION:
            return False
        changed = False
        patch = _patch_by_face_size if effect_id in _BY_FACE_SIZE else _patch_one
        for node in tuple(group.nodes):
            if getattr(node, "bl_idname", "") == "GeometryNodeSubdivideMesh":
                changed = patch(group, node) or changed
        group[ADAPTIVE_SUBDIVISION_KEY] = ADAPTIVE_SUBDIVISION_VERSION
        return changed
    except _DATA_ERRORS as exc:
        fbp_warn(f"Could not make subdivision adaptive in {getattr(group, 'name', '?')}", exc)
        return False

