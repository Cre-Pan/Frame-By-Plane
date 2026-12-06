"""Flat Grease Pencil: strokes drawn as flat geometry lying on a plane or a
surface, instead of the camera-facing ribbons Grease Pencil draws.

An icon in the tool header of the 3D Viewport turns it on per object; its
settings (Surface, Normal, Offset and the Influence) are in the panel of its
modifier in the Modifiers tab, with Emission (off: lit like paint) and Layer
Gap (each stroke a little above the previous one, so the drawing order holds,
also in Solid mode). A Geometry Nodes modifier turns the strokes into mesh.
Four node groups shared by every object do the work (Prepare, Ribbon, Dots,
Fill); the node group of an object only routes: one framed row per material.

- LINE materials: a flat ribbon as wide as the point radius, with round caps;
- DOTS and SQUARES: one flat quad per dot, placed like Grease Pencil does
  (Radius spacing, Count per segment, Density), aligned to Path, Object or
  Fixed, with the alignment rotation, the point rotation and the material
  randomization;
- fills: a flat filled polygon.

Each Grease Pencil material gets a matching mesh material ("Flat Strokes ...")
that reproduces its colour, texture, texture mix, vertex colour, opacity and
hardness. Points, radii, opacity and vertex colours are read from the strokes
by the node tree, so the flat version follows every edit without a rebuild.

Influence works like the Grease Pencil modifiers: a layer or a layer group, a
layer pass index, a material and a material pass index, each with Invert. The
strokes outside the influence stay ordinary Grease Pencil strokes. The node
tree is rebuilt only when what it depends on (materials, layers, influence)
changes; the check runs on a short timer, never inside the depsgraph handler.

Measured on Blender 5.3 Grease Pencil:

- LINE textures repeat every ``pixel_size * 0.002`` units along the stroke
  (independent of the radius), V spans the stroke width;
- DOTS are circles of diameter ``2 * radius`` (texture clipped to the circle),
  SQUARES are squares;
- Radius placement puts one dot every ``spacing% * diameter``, Density puts
  that many dots per unit of length.
"""

from __future__ import annotations

import math

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once
from ._shared.registration import append_handler_once, register_classes, remove_handlers_by_name, unregister_classes
from ._shared.tasks import cancel, schedule


MOD_NAME = "Flat Strokes"
TREE_PREFIX = "Flat Strokes · "
_MAT_PREFIX = "Flat Strokes "
_TREE_KEY = "bgp_flat_tree"
_SIG_KEY = "bgp_flat_sig"
_UV_UNIT = 0.002          # LINE texture: units per pixel_size step
SOCKET_NORMAL = "Normal"
SOCKET_SURFACE = "Surface"
SOCKET_OFFSET = "Offset"
ICON = "MESH_PLANE"
_SYNC_DELAY = 0.3


# ---------------------------------------------------------------- tiny node-building helper
# ---------------------------------------------------------------- tiny node-building helper
class B:
    def __init__(self, tree):
        self.t = tree
        self.x = 0

    def n(self, kind, x=None, y=0, **props):
        node = self.t.nodes.new(kind)
        for k, v in props.items():
            setattr(node, k, v)
        node.location = (self.x if x is None else x, y)
        self.x += 30
        return node

    @staticmethod
    def i(node, name, k=0):
        socks = [s for s in node.inputs if s.name == name and s.enabled]
        return socks[k] if socks else node.inputs[name]

    @staticmethod
    def o(node, name=None, k=0):
        if name is None:
            return [s for s in node.outputs if s.enabled][k]
        socks = [s for s in node.outputs if s.name == name and s.enabled]
        return socks[k] if socks else node.outputs[name]

    def link(self, a, b):
        self.t.links.new(a, b)

    def set(self, node, name, value, k=0):
        self.i(node, name, k).default_value = value

    # common ops ---------------------------------------------------------
    def math(self, op, a, b=None, c=None):
        m = self.n("ShaderNodeMath", operation=op)
        for idx, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                m.inputs[idx].default_value = v
            else:
                self.link(v, m.inputs[idx])
        return m.outputs[0]

    def vmath(self, op, a, b=None, scale=None):
        m = self.n("ShaderNodeVectorMath", operation=op)
        for idx, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (tuple, list)):
                m.inputs[idx].default_value = v
            else:
                self.link(v, m.inputs[idx])
        if scale is not None:
            sock = self.i(m, "Scale")
            if isinstance(scale, (int, float)):
                sock.default_value = scale
            else:
                self.link(scale, sock)
        return m.outputs["Value"] if op in ('LENGTH', 'DOT_PRODUCT', 'DISTANCE') else m.outputs["Vector"]

    def combine(self, x=0.0, y=0.0, z=0.0):
        c = self.n("ShaderNodeCombineXYZ")
        for idx, v in enumerate((x, y, z)):
            if isinstance(v, (int, float)):
                c.inputs[idx].default_value = v
            else:
                self.link(v, c.inputs[idx])
        return c.outputs[0]

    def sep(self, v):
        s = self.n("ShaderNodeSeparateXYZ")
        self.link(v, s.inputs[0])
        return s.outputs

    def named(self, name, dtype='FLOAT'):
        a = self.n("GeometryNodeInputNamedAttribute", data_type=dtype)
        a.inputs["Name"].default_value = name
        return a

    def store(self, geo, name, value, dtype='FLOAT', domain='POINT'):
        s = self.n("GeometryNodeStoreNamedAttribute", data_type=dtype, domain=domain)
        self.link(geo, s.inputs["Geometry"])
        s.inputs["Name"].default_value = name
        v = self.i(s, "Value")
        if isinstance(value, bpy.types.NodeSocket):
            self.link(value, v)
        else:
            v.default_value = value
        return s.outputs["Geometry"]

    def switch(self, kind, cond, a_false, b_true):
        s = self.n("GeometryNodeSwitch", input_type=kind)
        self.link(cond, s.inputs["Switch"])
        for name, v in (("False", a_false), ("True", b_true)):
            sock = self.i(s, name)
            if isinstance(v, bpy.types.NodeSocket):
                self.link(v, sock)
            else:
                sock.default_value = v
        return self.o(s, "Output")

    def attr_or(self, name, dtype, default):
        """Named attribute, or `default` where the attribute does not exist."""
        a = self.named(name, dtype)
        kind = {'FLOAT': 'FLOAT', 'FLOAT_COLOR': 'RGBA', 'FLOAT_VECTOR': 'VECTOR', 'INT': 'INT', 'BOOLEAN': 'BOOLEAN'}[dtype]
        return self.switch(kind, self.o(a, "Exists"), default, self.o(a, "Attribute"))

    def noise1d(self, w, offset):
        nz = self.n("ShaderNodeTexNoise", noise_dimensions='1D')
        self.link(self.math('ADD', w, float(offset)), self.i(nz, "W"))
        self.set(nz, "Scale", 1.0)
        self.set(nz, "Detail", 0.0)
        return self.o(nz, "Factor")


# ---------------------------------------------------------------- materials
_MAT_VERSION = 2
_MAT_STRUCT_KEY = "bgp_flat_struct"


_MAT_LINK_KEYS = {False: "bgp_flat_material", True: "bgp_flat_fill_material"}
_MAT_SOURCE_KEY = "bgp_flat_source"


def flat_material_of(gpmat, fill=False):
    """The flat material made for a Grease Pencil material, followed through renames."""
    mat = gpmat.get(_MAT_LINK_KEYS[fill])
    # a duplicated Grease Pencil material copies the link: only the source's own counts
    if isinstance(mat, bpy.types.Material) and mat.library is None and mat.get(_MAT_SOURCE_KEY) == gpmat:
        return mat
    mat = bpy.data.materials.get(_MAT_PREFIX + ("Fill " if fill else "") + gpmat.name)
    if mat is None or mat.library is not None or mat.get(_MAT_SOURCE_KEY, gpmat) != gpmat:
        return None
    return mat


def _material_values(g, fill):
    """Values of the generated material that follow the Grease Pencil material, by node name."""
    if fill:
        return {
            "GP Color": tuple(g.fill_color[:3]) + (1.0,),
            "GP Alpha": float(g.fill_color[3]),
            "GP Mix": float(g.mix_factor),
            "GP Texture": g.fill_image,
        }
    return {
        "GP Color": tuple(g.color[:3]) + (1.0,),
        "GP Alpha": float(g.color[3]),
        "GP Mix": float(g.mix_stroke_factor),
        "GP Texture": g.stroke_image,
        "GP Pixel Size": max(float(g.pixel_size), 1e-3),
    }


def _material_structure(g, fill):
    """What changes the shape of the generated node tree (anything else is a value)."""
    if fill:
        return repr((_MAT_VERSION, True, g.fill_style == 'TEXTURE' and g.fill_image is not None))
    return repr((_MAT_VERSION, False, g.mode, g.stroke_style == 'TEXTURE' and g.stroke_image is not None))


def _set_material_values(mat, values):
    """Write the values into the named nodes; nodes the user removed are skipped."""
    nodes = mat.node_tree.nodes
    for name, value in values.items():
        node = nodes.get(name)
        if node is None:
            continue
        if node.type == 'TEX_IMAGE':
            if node.image != value:
                node.image = value
        elif node.type == 'MIX':
            node.inputs["Factor"].default_value = value
        elif node.type in {'RGB', 'VALUE'}:
            node.outputs[0].default_value = value


def flat_material(gpmat, fill=False):
    """The mesh material reproducing a Grease Pencil material.

    Its node tree is generated once. Later changes of the Grease Pencil material
    only update the named value nodes (GP Color, GP Alpha, GP Mix, GP Texture,
    GP Pixel Size), so edits made in the Shader Editor stay. The tree is generated
    again only when its shape must change (a texture added or removed, another
    Line/Dots/Squares mode).
    """
    name = _MAT_PREFIX + ("Fill " if fill else "") + gpmat.name
    mat = flat_material_of(gpmat, fill)
    if mat is None:
        mat = bpy.data.materials.new(name)
    elif mat.name != name and name not in bpy.data.materials:
        mat.name = name          # the Grease Pencil material was renamed: keep the edited flat one
    if gpmat.get(_MAT_LINK_KEYS[fill]) != mat:
        gpmat[_MAT_LINK_KEYS[fill]] = mat
    if mat.get(_MAT_SOURCE_KEY) != gpmat:
        mat[_MAT_SOURCE_KEY] = gpmat
    g = gpmat.grease_pencil
    values = _material_values(g, fill)
    color = values["GP Color"][:3] + (values["GP Alpha"],)
    if tuple(mat.diffuse_color) != color:
        mat.diffuse_color = color          # the Solid mode colour
    structure = _material_structure(g, fill)
    if mat.node_tree is not None and mat.get(_MAT_STRUCT_KEY) == structure:
        _set_material_values(mat, values)
        return mat
    mat.use_nodes = True
    try:
        mat.surface_render_method = 'BLENDED'
    except AttributeError:
        mat.blend_method = 'BLEND'
    mat.use_backface_culling = False
    if hasattr(mat, "use_transparent_shadow"):
        mat.use_transparent_shadow = True
    nt = mat.node_tree
    nt.nodes.clear()
    b = B(nt)
    out = b.n("ShaderNodeOutputMaterial", x=1400)

    def attr(attr_name):
        a = b.n("ShaderNodeAttribute")
        a.attribute_name = attr_name
        return a

    def value(node_name, label):
        v = b.n("ShaderNodeValue")
        v.name = node_name
        v.label = label
        return v.outputs[0]

    col = b.n("ShaderNodeRGB")
    col.name, col.label = "GP Color", "Fill Color" if fill else "Stroke Color"
    rgb_s = col.outputs[0]
    a_s = value("GP Alpha", "Fill Opacity" if fill else "Stroke Opacity")
    texture = (g.fill_image if fill else g.stroke_image)
    if (g.fill_style if fill else g.stroke_style) == 'TEXTURE' and texture is not None:
        uv = attr("bgp_flat_uv").outputs["Vector"]
        if not fill and g.mode == 'LINE':      # U comes in texture pixels: one repeat per Pixel Size
            parts = b.sep(uv)
            uv = b.combine(b.math('DIVIDE', parts[0], value("GP Pixel Size", "Pixel Size")), parts[1])
        tex = b.n("ShaderNodeTexImage", extension='CLIP' if (not fill and g.mode != 'LINE') else 'REPEAT')
        tex.name, tex.label = "GP Texture", "Texture"
        b.link(uv, tex.inputs["Vector"])
        mix = b.n("ShaderNodeMix", data_type='RGBA')
        mix.name, mix.label = "GP Mix", "Mix Color"
        b.link(tex.outputs["Color"], b.i(mix, "A"))
        b.link(rgb_s, b.i(mix, "B"))
        rgb_s = b.o(mix, "Result")
        a_s = b.math('MULTIPLY', a_s, tex.outputs["Alpha"])
    if not fill:
        # vertex colour painted on the strokes
        vc = attr("bgp_flat_vc")
        vmix = b.n("ShaderNodeMix", data_type='RGBA')
        b.link(vc.outputs["Alpha"], b.i(vmix, "Factor"))
        b.link(rgb_s, b.i(vmix, "A"))
        b.link(vc.outputs["Color"], b.i(vmix, "B"))
        rgb_s = b.o(vmix, "Result")
        # material randomization (hue / saturation / value offsets computed per dot)
        sx = b.sep(attr("bgp_flat_hsv").outputs["Vector"])
        hsv = b.n("ShaderNodeHueSaturation")
        b.link(b.math('ADD', sx[0], 0.5), hsv.inputs["Hue"])
        b.link(b.math('ADD', sx[1], 1.0), hsv.inputs["Saturation"])
        b.link(b.math('ADD', sx[2], 1.0), hsv.inputs["Value"])
        b.link(rgb_s, hsv.inputs["Color"])
        rgb_s = hsv.outputs["Color"]
        # hardness: alpha falls off towards the edge (d = 0 centre .. 1 edge)
        loc = b.sep(attr("bgp_flat_local").outputs["Vector"])
        if g.mode == 'BOX':
            d = b.math('MAXIMUM', b.math('ABSOLUTE', loc[0]), b.math('ABSOLUTE', loc[1]))
        else:
            d = b.vmath('LENGTH', b.combine(loc[0], loc[1], 0.0))
        hard = b.math('SUBTRACT', 1.0, attr("bgp_flat_soft").outputs["Fac"])
        ss = b.n("ShaderNodeMapRange", interpolation_type='SMOOTHSTEP', clamp=True)
        b.link(d, ss.inputs["Value"])
        b.link(b.math('MINIMUM', hard, 0.98), ss.inputs["From Min"])
        ss.inputs["From Max"].default_value = 1.0
        ss.inputs["To Min"].default_value = 1.0
        ss.inputs["To Max"].default_value = 0.0
        mask = b.math('MULTIPLY', ss.outputs["Result"], b.math('LESS_THAN', d, 1.0))
        if g.mode == 'LINE':      # caps: only the half outside the ribbon (no double alpha)
            out_side = b.math('GREATER_THAN', b.math('MULTIPLY', loc[0], attr("bgp_flat_capdir").outputs["Fac"]), -1e-4)
            mask = b.math('MULTIPLY', mask, out_side)
        a_s = b.math('MULTIPLY', b.math('MULTIPLY', mask, a_s), attr("bgp_flat_op").outputs["Fac"])
    lp = b.n("ShaderNodeLightPath")
    emit = b.n("ShaderNodeEmission")
    b.link(rgb_s, emit.inputs["Color"])
    emit.inputs["Strength"].default_value = 1.0
    # Emission off (modifier input, read as an attribute): lit like matte paint
    lit = b.n("ShaderNodeBsdfPrincipled")
    b.link(rgb_s, lit.inputs["Base Color"])
    lit.inputs["Roughness"].default_value = 1.0
    b.set(lit, "Specular IOR Level", 0.0)
    # Cycles: bounced (diffuse) light sees the paint, not a lamp, so emissive strokes do not glow
    emitting = b.math('MULTIPLY', attr("bgp_flat_emit").outputs["Fac"],
                      b.math('SUBTRACT', 1.0, lp.outputs["Is Diffuse Ray"]))
    shade = b.n("ShaderNodeMixShader")
    b.link(emitting, shade.inputs[0])
    b.link(lit.outputs[0], shade.inputs[1])
    b.link(emit.outputs[0], shade.inputs[2])
    tr = b.n("ShaderNodeBsdfTransparent")
    mixs = b.n("ShaderNodeMixShader")
    # like Grease Pencil, the flat strokes cast no shadow (paint on a wall does not either)
    a_s = b.math('MULTIPLY', a_s, b.math('SUBTRACT', 1.0, lp.outputs["Is Shadow Ray"]))
    b.link(b.math('MINIMUM', b.math('MAXIMUM', a_s, 0.0), 1.0), mixs.inputs[0])
    b.link(tr.outputs[0], mixs.inputs[1])
    b.link(shade.outputs[0], mixs.inputs[2])
    b.link(mixs.outputs[0], out.inputs["Surface"])
    _tidy_material(nt)
    _set_material_values(mat, values)
    mat[_MAT_STRUCT_KEY] = structure
    return mat


def _tidy_material(nt):
    """Lay the generated nodes out left to right by their distance from the output."""
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    if out is None:
        return
    depth = {out: 0}
    queue = [out]
    while queue:
        node = queue.pop(0)
        for link in nt.links:
            if link.to_node == node and depth.get(link.from_node, -1) < depth[node] + 1:
                depth[link.from_node] = depth[node] + 1
                queue.append(link.from_node)
    rows = {}
    for node, level in sorted(depth.items(), key=lambda item: item[1]):
        row = rows.setdefault(level, 0)
        node.location = (-level * 220.0, -row * 160.0)
        rows[level] = row + 1


# ---------------------------------------------------------------- geometry nodes
# The work is done by four node groups shared by every object ("Flat Strokes ·
# Prepare / Ribbon / Dots / Fill"). The node group of an object only routes its
# strokes: one row per material, each row a few nodes (select the material,
# run the shared group, set the flat material).
_SHARED_VERSION = 5
_VERSION_KEY = "bgp_flat_version"
SOCKET_GAP = "Layer Gap"
SOCKET_EMISSION = "Emission"
_GN_INPUTS = (
    # name, socket type, default, description
    (SOCKET_NORMAL, 'NodeSocketVector', (0.0, -1.0, 0.0), "Direction the plane of the strokes faces, in object space"),
    (SOCKET_SURFACE, 'NodeSocketObject', None, "Mesh the strokes lie on: each point takes the normal of the nearest surface"),
    (SOCKET_OFFSET, 'NodeSocketFloat', 0.001, "Gap from the plane or surface, so the strokes do not intersect it"),
    (SOCKET_GAP, 'NodeSocketFloat', 0.0005,
     "Distance between strokes drawn over each other: each stroke lies this much above the previous one, so the "
     "strokes and fills keep the Grease Pencil drawing order instead of flickering, also in Solid mode"),
    (SOCKET_EMISSION, 'NodeSocketBool', True,
     "On: the strokes keep their exact colours and ignore the lights, like Grease Pencil. "
     "Off: they are lit by the scene like paint on a wall"),
)


def _socket(tree, name, socket_type, in_out='INPUT', default=None, description=""):
    sock = tree.interface.new_socket(name, in_out=in_out, socket_type=socket_type)
    if default is not None:
        sock.default_value = default
    if description:
        sock.description = description
    return sock


def _interface(tree):
    """Inputs of an object's node group; missing ones are added, existing ones keep their values."""
    have = {(it.name, it.in_out) for it in tree.interface.items_tree if it.item_type == 'SOCKET'}
    if ("Geometry", 'INPUT') not in have:
        _socket(tree, "Geometry", 'NodeSocketGeometry')
    for name, kind, default, description in _GN_INPUTS:
        if (name, 'INPUT') not in have:
            _socket(tree, name, kind, default=default, description=description)
    if ("Geometry", 'OUTPUT') not in have:
        _socket(tree, "Geometry", 'NodeSocketGeometry', 'OUTPUT')


def _shared_group(name, build):
    """A node group shared by every flat object, rebuilt only when the add-on changes it."""
    full = TREE_PREFIX + name
    tree = bpy.data.node_groups.get(full)
    if tree is not None and tree.library is None and tree.get(_VERSION_KEY) == _SHARED_VERSION:
        return tree
    if tree is None or tree.library is not None:
        tree = bpy.data.node_groups.new(full, 'GeometryNodeTree')
    tree.interface.clear()
    tree.nodes.clear()
    build(tree)
    tree[_VERSION_KEY] = _SHARED_VERSION
    return tree


def _frame_normal(b, gi):
    """Field: plane normal (object space) from the Surface object, else the Normal input."""
    info = b.n("GeometryNodeObjectInfo", transform_space='RELATIVE')
    b.link(b.o(gi, SOCKET_SURFACE), info.inputs["Object"])
    size = b.n("GeometryNodeAttributeDomainSize", component='MESH')
    b.link(info.outputs["Geometry"], size.inputs["Geometry"])
    has = b.math('GREATER_THAN', size.outputs["Face Count"], 0.5)
    nrm = b.n("GeometryNodeInputNormal")
    samp = b.n("GeometryNodeSampleNearestSurface", data_type='FLOAT_VECTOR')
    b.link(info.outputs["Geometry"], samp.inputs["Mesh"])
    b.link(b.o(nrm, "Normal"), b.i(samp, "Value"))
    n = b.switch('VECTOR', has, b.o(gi, SOCKET_NORMAL), b.o(samp, "Value"))
    return b.vmath('NORMALIZE', n)


def _in_plane(b, v, n):
    """v projected on the plane orthogonal to n, normalized."""
    d = b.vmath('DOT_PRODUCT', v, n)
    return b.vmath('NORMALIZE', b.vmath('SUBTRACT', v, b.vmath('SCALE', n, scale=d)))


def _rotation(b, n, xdir):
    """Rotation whose Z axis is n and X axis is xdir (already in the plane)."""
    a1 = b.n("FunctionNodeAlignRotationToVector", axis='Z', pivot_axis='AUTO')
    b.link(n, a1.inputs["Vector"])
    a2 = b.n("FunctionNodeAlignRotationToVector", axis='X', pivot_axis='Z')
    b.link(a1.outputs["Rotation"], a2.inputs["Rotation"])
    b.link(xdir, a2.inputs["Vector"])
    return a2.outputs["Rotation"]


def _build_prepare(tree):
    """Grease Pencil -> curves lying on the plane, with the per-point data the materials read."""
    _socket(tree, "Grease Pencil", 'NodeSocketGeometry')
    for name, kind, default, description in _GN_INPUTS[:4]:
        _socket(tree, name, kind, default=default, description=description)
    _socket(tree, "Curves", 'NodeSocketGeometry', 'OUTPUT')
    b = B(tree)
    gi = b.n("NodeGroupInput", x=-400)
    go = b.n("NodeGroupOutput", x=2000)
    g2c = b.n("GeometryNodeGreasePencilToCurves")
    b.link(b.o(gi, "Grease Pencil"), g2c.inputs["Grease Pencil"])
    g2c.inputs["Layers as Instances"].default_value = False
    real = b.n("GeometryNodeRealizeInstances")
    b.link(g2c.outputs["Curves"], real.inputs[0])
    curves = b.store(real.outputs[0], "bgp_flat_n", _frame_normal(b, gi), 'FLOAT_VECTOR')
    # each stroke a little above the previous one (layers and strokes in drawing order)
    index = b.n("GeometryNodeInputIndex")
    curve_index = b.n("GeometryNodeFieldOnDomain", domain='CURVE', data_type='INT')
    b.link(index.outputs[0], curve_index.inputs[0])
    lift = b.math('ADD', b.o(gi, SOCKET_OFFSET), b.math('MULTIPLY', curve_index.outputs[0], b.o(gi, SOCKET_GAP)))
    setp = b.n("GeometryNodeSetPosition")
    b.link(curves, setp.inputs["Geometry"])
    b.link(b.vmath('SCALE', b.named("bgp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"], scale=lift),
           setp.inputs["Offset"])
    curves = setp.outputs["Geometry"]
    curves = b.store(curves, "bgp_flat_op", b.attr_or("opacity", 'FLOAT', 1.0))
    curves = b.store(curves, "bgp_flat_vc", b.attr_or("vertex_color", 'FLOAT_COLOR', (0.0, 0.0, 0.0, 0.0)),
                     'FLOAT_COLOR')
    curves = b.store(curves, "bgp_flat_soft", b.attr_or("softness", 'FLOAT', 0.0), 'FLOAT', 'CURVE')
    b.link(curves, b.i(go, "Curves"))


def _drawn_strokes(b, curves):
    """Curves whose outline is drawn (Blender 5.3 marks fill-only strokes with Hide Stroke)."""
    sep = b.n("GeometryNodeSeparateGeometry", domain='CURVE')
    b.link(curves, sep.inputs["Geometry"])
    hidden = b.n("FunctionNodeBooleanMath", operation='NOT')
    b.link(b.attr_or("hide_stroke", 'BOOLEAN', False), hidden.inputs[0])
    b.link(hidden.outputs[0], sep.inputs["Selection"])
    return sep.outputs["Selection"]


def _build_ribbon(tree):
    """LINE strokes: a flat ribbon as wide as the radius, with round caps."""
    _socket(tree, "Curves", 'NodeSocketGeometry')
    _socket(tree, "Mesh", 'NodeSocketGeometry', 'OUTPUT')
    b = B(tree)
    gi = b.n("NodeGroupInput", x=-400)
    go = b.n("NodeGroupOutput", x=2000)
    curves = _drawn_strokes(b, b.o(gi, "Curves"))
    sp = b.n("GeometryNodeSplineParameter")
    # U in texture pixels; the material divides it by its Pixel Size
    u = b.math('MULTIPLY', b.math('DIVIDE', sp.outputs["Length"], _UV_UNIT), b.attr_or("u_scale", 'FLOAT', 1.0))
    curves = b.store(curves, "bgp_flat_u", u)
    nrm = b.n("GeometryNodeSetCurveNormal")
    b.link(curves, nrm.inputs["Curve"])
    nrm.inputs["Mode"].default_value = "Free"
    b.link(b.named("bgp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"], nrm.inputs["Normal"])
    line = b.n("GeometryNodeCurvePrimitiveLine")
    line.inputs["Start"].default_value = (0.0, -1.0, 0.0)
    line.inputs["End"].default_value = (0.0, 1.0, 0.0)
    psp = b.n("GeometryNodeSplineParameter")
    prof = b.store(line.outputs["Curve"], "bgp_flat_v", psp.outputs["Factor"])
    c2m = b.n("GeometryNodeCurveToMesh")
    b.link(nrm.outputs["Curve"], c2m.inputs["Curve"])
    b.link(prof, c2m.inputs["Profile Curve"])
    b.link(b.n("GeometryNodeInputRadius").outputs[0], c2m.inputs["Scale"])
    v = b.named("bgp_flat_v").outputs["Attribute"]
    mesh = b.store(c2m.outputs["Mesh"], "bgp_flat_uv", b.combine(b.named("bgp_flat_u").outputs["Attribute"], v),
                   'FLOAT_VECTOR')
    mesh = b.store(mesh, "bgp_flat_local", b.combine(0.0, b.math('SUBTRACT', b.math('MULTIPLY', v, 2.0), 1.0), 0.0),
                   'FLOAT_VECTOR')
    # round caps: a disc on each end point, oriented like the stroke
    ends = b.n("GeometryNodeCurveEndpointSelection")
    capf = b.n("GeometryNodeSplineParameter")
    capdir = b.math('SUBTRACT', b.math('MULTIPLY', b.math('GREATER_THAN', capf.outputs["Factor"], 0.5), 2.0), 1.0)
    cap_cap = b.n("GeometryNodeCaptureAttribute", domain='POINT')
    b.link(b.store(curves, "bgp_flat_capdir", capdir), cap_cap.inputs["Geometry"])
    cap_cap.capture_items.new('BOOLEAN', "end")
    b.link(ends.outputs["Selection"], cap_cap.inputs[1])
    pts = b.n("GeometryNodeCurveToPoints", mode='EVALUATED')
    b.link(cap_cap.outputs["Geometry"], pts.inputs["Curve"])
    sep = b.n("GeometryNodeSeparateGeometry", domain='POINT')
    b.link(pts.outputs["Points"], sep.inputs["Geometry"])
    b.link(cap_cap.outputs[1], sep.inputs["Selection"])
    n = b.named("bgp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"]
    rot = _rotation(b, n, _in_plane(b, b.o(pts, "Tangent"), n))
    circ = b.n("GeometryNodeMeshCircle", fill_type='TRIANGLE_FAN')
    circ.inputs["Vertices"].default_value = 32
    circ.inputs["Radius"].default_value = 1.0
    cpos = b.n("GeometryNodeInputPosition")
    cs = b.sep(cpos.outputs[0])
    disc = b.store(circ.outputs["Mesh"], "bgp_flat_v", b.math('ADD', b.math('MULTIPLY', cs[1], 0.5), 0.5))
    disc = b.store(disc, "bgp_flat_local", cpos.outputs[0], 'FLOAT_VECTOR')
    inst = b.n("GeometryNodeInstanceOnPoints")
    b.link(sep.outputs["Selection"], inst.inputs["Points"])
    b.link(disc, inst.inputs["Instance"])
    b.link(rot, inst.inputs["Rotation"])
    rad = b.n("GeometryNodeInputRadius").outputs[0]
    b.link(b.combine(rad, rad, rad), inst.inputs["Scale"])
    real = b.n("GeometryNodeRealizeInstances")
    b.link(inst.outputs["Instances"], real.inputs[0])
    # caps keep the colour of the stroke end (nudged inside, away from the texture seam)
    cu = b.math('SUBTRACT', b.named("bgp_flat_u").outputs["Attribute"],
                b.math('MULTIPLY', b.named("bgp_flat_capdir").outputs["Attribute"], 0.01))
    caps = b.store(real.outputs[0], "bgp_flat_uv", b.combine(cu, b.named("bgp_flat_v").outputs["Attribute"]),
                   'FLOAT_VECTOR')
    join = b.n("GeometryNodeJoinGeometry")
    b.link(caps, join.inputs[0])
    b.link(mesh, join.inputs[0])
    b.link(join.outputs[0], b.i(go, "Mesh"))


# Dots inputs: name, socket type, default, Grease Pencil material property (or a function of it)
_DOTS_INPUTS = (
    ("Placement", 'NodeSocketInt', 0, lambda g: {'RADIUS': 0, 'COUNT': 1, 'DENSITY': 2}.get(g.placement_mode, 0)),
    ("Count", 'NodeSocketInt', 2, lambda g: int(g.placement_count)),
    ("Spacing", 'NodeSocketFloat', 100.0, lambda g: float(g.placement_radius_spacing)),
    ("Density", 'NodeSocketFloat', 10.0, lambda g: float(g.placement_density)),
    ("Follow Path", 'NodeSocketBool', True, lambda g: g.alignment_mode == 'PATH'),
    ("Rotation", 'NodeSocketFloat', 0.0, lambda g: float(g.alignment_rotation)),
    ("Random", 'NodeSocketBool', False, lambda g: bool(g.use_randomization)),
    ("Random Size", 'NodeSocketFloat', 0.0, lambda g: float(g.random_size_factor)),
    ("Random Strength", 'NodeSocketFloat', 0.0, lambda g: float(g.random_strength_factor)),
    ("Random Rotation", 'NodeSocketFloat', 0.0, lambda g: float(g.random_rotation_factor)),
    ("Random Hue", 'NodeSocketFloat', 0.0, lambda g: float(g.random_hue_factor)),
    ("Random Saturation", 'NodeSocketFloat', 0.0, lambda g: float(g.random_saturation_factor)),
    ("Random Value", 'NodeSocketFloat', 0.0, lambda g: float(g.random_value_factor)),
    ("Noise Scale", 'NodeSocketFloat', 0.0, lambda g: float(g.random_noise_scale)),
)


def _build_dots(tree):
    """DOTS / SQUARES strokes: one flat quad per dot, placed and rotated like Grease Pencil."""
    _socket(tree, "Curves", 'NodeSocketGeometry')
    for name, kind, default, _read in _DOTS_INPUTS:
        _socket(tree, name, kind, default=default)
    _socket(tree, SOCKET_GAP, 'NodeSocketFloat', default=0.0005)
    _socket(tree, "Mesh", 'NodeSocketGeometry', 'OUTPUT')
    b = B(tree)
    gi = b.n("NodeGroupInput", x=-400)
    go = b.n("NodeGroupOutput", x=2400)
    curves = _drawn_strokes(b, b.o(gi, "Curves"))
    mode = b.o(gi, "Placement")
    rad = b.n("GeometryNodeInputRadius").outputs[0]
    # Count per segment
    sub = b.n("GeometryNodeSubdivideCurve")
    b.link(curves, sub.inputs["Curve"])
    b.link(b.math('MAXIMUM', b.math('SUBTRACT', b.o(gi, "Count"), 1.0), 0.0), sub.inputs["Cuts"])
    # Radius spacing (Spacing % of the diameter) or Density (dots per unit)
    avg = b.n("GeometryNodeFieldOnDomain", domain='CURVE', data_type='FLOAT')
    b.link(rad, avg.inputs[0])
    by_radius = b.math('MAXIMUM', b.math('MULTIPLY', avg.outputs[0],
                                         b.math('DIVIDE', b.math('MAXIMUM', b.o(gi, "Spacing"), 1.0), 50.0)), 1e-4)
    by_density = b.math('DIVIDE', 1.0, b.math('MAXIMUM', b.o(gi, "Density"), 1e-3))
    res = b.n("GeometryNodeResampleCurve")
    b.link(curves, res.inputs["Curve"])
    res.inputs["Mode"].default_value = "Length"
    b.link(b.switch('FLOAT', b.math('GREATER_THAN', mode, 1.5), by_radius, by_density), res.inputs["Length"])
    placed = b.switch('GEOMETRY', b.math('COMPARE', mode, 1.0, 0.1), res.outputs["Curve"], sub.outputs["Curve"])
    sp = b.n("GeometryNodeSplineParameter")
    placed = b.store(placed, "bgp_flat_len", sp.outputs["Length"])
    placed = b.store(placed, "bgp_flat_t", sp.outputs["Factor"])
    pts = b.n("GeometryNodeCurveToPoints", mode='EVALUATED')
    b.link(placed, pts.inputs["Curve"])
    n = b.named("bgp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"]
    # Path follows the stroke; Object / Fixed have no screen on a flat plane: the object X axis
    xdir = b.switch('VECTOR', b.o(gi, "Follow Path"), _in_plane(b, (1.0, 0.0, 0.0), n),
                    _in_plane(b, b.o(pts, "Tangent"), n))
    rot = _rotation(b, n, xdir)
    # randomization: noise along the stroke, scaled by each factor (0 when Random is off)
    on = b.o(gi, "Random")
    w = b.math('MULTIPLY', b.named("bgp_flat_len").outputs["Attribute"],
               b.math('MULTIPLY', b.o(gi, "Noise Scale"), 10.0))

    def jit(offset, factor_name, scale=1.0):
        noise = b.math('SUBTRACT', b.math('MULTIPLY', b.noise1d(w, offset), 2.0), 1.0)      # -1..1
        factor = b.math('MULTIPLY', b.math('MULTIPLY', b.o(gi, factor_name), scale), on)
        return b.math('MULTIPLY', noise, factor)

    angle = b.math('ADD', b.math('ADD', b.o(gi, "Rotation"), b.attr_or("rotation", 'FLOAT', 0.0)),
                   jit(11.0, "Random Rotation", math.pi))
    size_mul = b.math('MAXIMUM', b.math('ADD', 1.0, jit(23.0, "Random Size")), 0.0)
    op_mul = b.math('SUBTRACT', 1.0, b.math('ABSOLUTE', jit(37.0, "Random Strength")))
    hsv = b.combine(jit(41.0, "Random Hue", 0.5), jit(53.0, "Random Saturation"), jit(67.0, "Random Value"))
    spin = b.n("FunctionNodeAxisAngleToRotation")
    spin.inputs["Axis"].default_value = (0.0, 0.0, 1.0)
    b.link(angle, spin.inputs["Angle"])
    rr = b.n("FunctionNodeRotateRotation", rotation_space='LOCAL')
    b.link(rot, rr.inputs["Rotation"])
    b.link(spin.outputs["Rotation"], rr.inputs["Rotate By"])
    points = b.store(pts.outputs["Points"], "bgp_flat_hsv", hsv, 'FLOAT_VECTOR')
    points = b.store(points, "bgp_flat_op", b.math('MULTIPLY', b.named("bgp_flat_op").outputs["Attribute"], op_mul))
    # the dots of a stroke climb a little, within half a Layer Gap: Cycles does not stack
    # see-through faces at the same depth, so coplanar dots would show only one of them
    climb = b.n("GeometryNodeSetPosition")
    b.link(points, climb.inputs["Geometry"])
    step = b.math('MULTIPLY', b.named("bgp_flat_t").outputs["Attribute"],
                  b.math('MULTIPLY', b.math('MAXIMUM', b.o(gi, SOCKET_GAP), 1e-4), 0.45))
    b.link(b.vmath('SCALE', n, scale=step), climb.inputs["Offset"])
    points = climb.outputs["Geometry"]
    grid = b.n("GeometryNodeMeshGrid")
    for k, v in (("Size X", 2.0), ("Size Y", 2.0), ("Vertices X", 2), ("Vertices Y", 2)):
        grid.inputs[k].default_value = v
    quad = b.store(grid.outputs["Mesh"], "bgp_flat_uv", grid.outputs["UV Map"], 'FLOAT_VECTOR')
    quad = b.store(quad, "bgp_flat_local", b.n("GeometryNodeInputPosition").outputs[0], 'FLOAT_VECTOR')
    inst = b.n("GeometryNodeInstanceOnPoints")
    b.link(points, inst.inputs["Points"])
    b.link(quad, inst.inputs["Instance"])
    b.link(rr.outputs["Rotation"], inst.inputs["Rotation"])
    s = b.math('MULTIPLY', rad, size_mul)
    b.link(b.combine(s, s, s), inst.inputs["Scale"])
    real = b.n("GeometryNodeRealizeInstances")
    b.link(inst.outputs["Instances"], real.inputs[0])
    b.link(real.outputs[0], b.i(go, "Mesh"))


def _build_fill(tree):
    """Fills: rotate the strokes so the plane is XY, fill, rotate back."""
    _socket(tree, "Curves", 'NodeSocketGeometry')
    _socket(tree, SOCKET_NORMAL, 'NodeSocketVector', default=(0.0, -1.0, 0.0))
    _socket(tree, SOCKET_GAP, 'NodeSocketFloat', default=0.0005)
    _socket(tree, "Mesh", 'NodeSocketGeometry', 'OUTPUT')
    b = B(tree)
    gi = b.n("NodeGroupInput", x=-400)
    go = b.n("NodeGroupOutput", x=800)
    al = b.n("FunctionNodeAlignRotationToVector", axis='Z', pivot_axis='AUTO')
    b.link(b.vmath('NORMALIZE', b.o(gi, SOCKET_NORMAL)), al.inputs["Vector"])
    inv = b.n("FunctionNodeInvertRotation")
    b.link(al.outputs["Rotation"], inv.inputs[0])
    # Blender 5.3: only strokes with a Fill ID are fills; the strokes sharing one are a fill with holes
    fill_id = b.attr_or("fill_id", 'INT', 1)
    keep = b.n("GeometryNodeSeparateGeometry", domain='CURVE')
    b.link(b.o(gi, "Curves"), keep.inputs["Geometry"])
    b.link(b.math('GREATER_THAN', fill_id, 0.5), keep.inputs["Selection"])
    t1 = b.n("GeometryNodeTransform")
    b.link(keep.outputs["Selection"], t1.inputs["Geometry"])
    b.link(inv.outputs[0], t1.inputs["Rotation"])
    fill = b.n("GeometryNodeFillCurve")
    b.link(t1.outputs[0], fill.inputs["Curve"])
    fill.inputs["Mode"].default_value = "N-gons"
    if "Group ID" in fill.inputs:
        b.link(b.attr_or("fill_id", 'INT', 1), fill.inputs["Group ID"])
    mesh = b.store(fill.outputs["Mesh"], "bgp_flat_uv", b.n("GeometryNodeInputPosition").outputs[0], 'FLOAT_VECTOR')
    t2 = b.n("GeometryNodeTransform")
    b.link(mesh, t2.inputs["Geometry"])
    b.link(al.outputs["Rotation"], t2.inputs["Rotation"])
    # half a gap under the strokes of the same stroke, so its outline stays on top
    b.link(b.vmath('SCALE', b.vmath('NORMALIZE', b.o(gi, SOCKET_NORMAL)),
                   scale=b.math('MULTIPLY', b.o(gi, SOCKET_GAP), -0.5)), t2.inputs["Translation"])
    b.link(t2.outputs[0], b.i(go, "Mesh"))


_SHARED_BUILDERS = {
    "Prepare": _build_prepare, "Ribbon": _build_ribbon, "Dots": _build_dots, "Fill": _build_fill,
}


def shared_groups():
    return {name: _shared_group(name, build) for name, build in _SHARED_BUILDERS.items()}


def _group_node(tree, group, location, label=""):
    node = tree.nodes.new("GeometryNodeGroup")
    node.node_tree = group
    node.location = location
    if label:
        node.label = label
    return node


# ---------------------------------------------------------------- influence
def _layer_in_group(layer, group_name):
    parent = getattr(layer, "parent_group", None)
    while parent is not None:
        if parent.name == group_name:
            return True
        parent = getattr(parent, "parent_group", None)
    return False


def affected_layers(obj, settings):
    """Names of the layers the influence keeps, or ``None`` when it keeps every layer."""
    name = settings.layer_filter
    use_pass = settings.use_layer_pass_filter
    if not name and not use_pass:
        return None
    result = []
    for layer in obj.data.layers:
        if name:
            match = _layer_in_group(layer, name) if settings.use_layer_group_filter else layer.name == name
            if match == settings.invert_layer_filter:
                continue
        if use_pass and (layer.pass_index == settings.layer_pass_filter) == settings.invert_layer_pass_filter:
            continue
        result.append(layer.name)
    return result


def affected_slots(obj, settings):
    """Indices of the material slots whose strokes become flat."""
    result = []
    wanted = settings.material_filter
    for index, slot in enumerate(obj.material_slots):
        material = slot.material
        if material is None or material.grease_pencil is None:
            continue
        if wanted is not None and (material == wanted) == settings.invert_material_filter:
            continue
        if settings.use_material_pass_filter and \
                (material.grease_pencil.pass_index == settings.material_pass_filter) == settings.invert_material_pass_filter:
            continue
        result.append(index)
    return result


def _any_of(b, selections):
    """Boolean OR of several selection sockets (``None`` when there are none)."""
    result = None
    for selection in selections:
        if result is None:
            result = selection
            continue
        node = b.n("FunctionNodeBooleanMath", operation='OR')
        b.link(result, node.inputs[0])
        b.link(selection, node.inputs[1])
        result = node.outputs[0]
    return result


def _layer_selection(b, names):
    selections = []
    for name in names:
        node = b.n("GeometryNodeInputNamedLayerSelection")
        node.inputs["Name"].default_value = name
        selections.append(node.outputs["Selection"])
    return _any_of(b, selections)


def _slot_selection(b, slots):
    index = b.attr_or("material_index", 'INT', 0)
    selections = []
    for slot in slots:
        cmp = b.n("FunctionNodeCompare", data_type='INT', operation='EQUAL')
        b.link(index, b.i(cmp, "A"))
        b.i(cmp, "B").default_value = slot
        selections.append(cmp.outputs["Result"])
    return _any_of(b, selections)


def _split(b, geometry, selection, domain, kept):
    """Separate ``geometry``: return the selected part, append the rest to ``kept``."""
    sep = b.n("GeometryNodeSeparateGeometry", domain=domain)
    b.link(geometry, sep.inputs["Geometry"])
    b.link(selection, sep.inputs["Selection"])
    kept.append(sep.outputs["Inverted"])
    return sep.outputs["Selection"]


# ---------------------------------------------------------------- node tree
def _shared(tree):
    return tree.users - int(tree.use_fake_user) > 1


def _owned_tree(obj):
    """The object's own node group: reused, or copied when a duplicate shares it."""
    mod = modifier(obj)
    tree = getattr(mod, "node_group", None) if mod is not None else None
    if tree is None or not tree.get(_TREE_KEY) or tree.library is not None:
        tree = bpy.data.node_groups.new(TREE_PREFIX + obj.name, 'GeometryNodeTree')
        tree[_TREE_KEY] = True
        _interface(tree)
        tree.use_fake_user = False
    elif _shared(tree):
        # Shift+D shares the node group: give this object its own before rebuilding.
        tree = tree.copy()
        tree.name = TREE_PREFIX + obj.name
        if mod is not None:
            mod.node_group = tree
    return tree


def build_tree(obj):
    """(Re)build the object's node group and flat materials from its Grease Pencil data.

    The object's tree only routes: one row per material (select its strokes, run
    the shared Ribbon / Dots / Fill group, set the flat material). Everything else
    lives in the shared groups, built once per file.
    """
    settings = obj.bgp_gp_flat
    tree = _owned_tree(obj)
    _interface(tree)
    tree.nodes.clear()
    b = B(tree)
    gi = b.n("NodeGroupInput", x=-900, y=0)
    out = b.n("GeometryNodeJoinGeometry", x=1500, y=0)
    go = b.n("NodeGroupOutput", x=1700, y=0)
    b.link(out.outputs[0], b.i(go, "Geometry"))
    geometry = b.o(gi, "Geometry")
    kept = []
    layers = affected_layers(obj, settings)
    slots = affected_slots(obj, settings)
    slots = [i for i in slots if not obj.material_slots[i].material.grease_pencil.hide]
    if layers == [] or not slots:
        b.link(geometry, out.inputs[0])
        tree[_SIG_KEY] = signature(obj)
        return tree
    b.x = -700
    if layers is not None and len(layers) < len(obj.data.layers):
        geometry = _split(b, geometry, _layer_selection(b, layers), 'LAYER', kept)
    if len(slots) < len(obj.material_slots):
        geometry = _split(b, geometry, _slot_selection(b, slots), 'CURVE', kept)
    for part in kept:
        b.link(part, out.inputs[0])

    groups = shared_groups()
    prep = _group_node(tree, groups["Prepare"], (-450, 0))
    b.link(geometry, prep.inputs["Grease Pencil"])
    for name in (SOCKET_NORMAL, SOCKET_SURFACE, SOCKET_OFFSET, SOCKET_GAP):
        b.link(b.o(gi, name), prep.inputs[name])
    curves = prep.outputs["Curves"]
    meshes = b.n("GeometryNodeJoinGeometry", x=1000, y=-200)
    mat_idx = b.named("material_index", 'INT')
    mat_idx.location = (-250, 200)
    for row, i in enumerate(slots):
        gm = obj.material_slots[i].material
        g = gm.grease_pencil
        y = -row * 260.0
        frame = tree.nodes.new("NodeFrame")
        frame.label = gm.name
        frame.label_size = 14
        cmp = b.n("FunctionNodeCompare", x=-200, y=y, data_type='INT', operation='EQUAL')
        b.link(b.o(mat_idx, "Attribute"), b.i(cmp, "A"))
        b.i(cmp, "B").default_value = i
        sel = b.n("GeometryNodeSeparateGeometry", x=0, y=y, domain='CURVE')
        b.link(curves, sel.inputs["Geometry"])
        b.link(cmp.outputs["Result"], sel.inputs["Selection"])
        members = [cmp, sel]
        part = sel.outputs["Selection"]
        if getattr(g, "is_stroke_visible", g.show_stroke):     # 5.x: visibility follows the opacity
            if g.mode == 'LINE':
                node = _group_node(tree, groups["Ribbon"], (250, y))
            else:
                node = _group_node(tree, groups["Dots"], (250, y))
                for name, _kind, _default, read in _DOTS_INPUTS:
                    node.inputs[name].default_value = read(g)
                b.link(b.o(gi, SOCKET_GAP), node.inputs[SOCKET_GAP])
            b.link(part, node.inputs["Curves"])
            sm = b.n("GeometryNodeSetMaterial", x=550, y=y)
            b.link(node.outputs["Mesh"], sm.inputs["Geometry"])
            sm.inputs["Material"].default_value = flat_material(gm)
            b.link(sm.outputs[0], meshes.inputs[0])
            members += [node, sm]
        if getattr(g, "is_fill_visible", g.show_fill) and g.fill_color[3] > 0.0:
            node = _group_node(tree, groups["Fill"], (250, y - 120))
            b.link(part, node.inputs["Curves"])
            b.link(b.o(gi, SOCKET_NORMAL), node.inputs[SOCKET_NORMAL])
            b.link(b.o(gi, SOCKET_GAP), node.inputs[SOCKET_GAP])
            sm = b.n("GeometryNodeSetMaterial", x=550, y=y - 120)
            b.link(node.outputs["Mesh"], sm.inputs["Geometry"])
            sm.inputs["Material"].default_value = flat_material(gm, fill=True)
            b.link(sm.outputs[0], meshes.inputs[0])
            members += [node, sm]
        for node in members:
            node.parent = frame
    # Emission on/off reaches every flat material as an attribute
    emit = b.n("GeometryNodeStoreNamedAttribute", x=1250, y=-200, data_type='FLOAT', domain='POINT')
    b.link(meshes.outputs[0], emit.inputs["Geometry"])
    emit.inputs["Name"].default_value = "bgp_flat_emit"
    b.link(b.o(gi, SOCKET_EMISSION), b.i(emit, "Value"))
    b.link(emit.outputs[0], out.inputs[0])
    _ensure_cycles_bounces(obj, slots)
    tree[_SIG_KEY] = signature(obj)
    return tree


def _ensure_cycles_bounces(obj, slots):
    """Raise Cycles' Transparent bounces so overlapping see-through dots do not render black.

    Every flat stroke is a see-through surface for Cycles, and dense Dots overlap a
    lot (a 5% spacing stacks about 20 quads): past the limit (8 by default) Cycles
    stops the ray and the pixel turns black. The value is only ever raised.
    """
    needed = 64
    for index in slots:
        g = obj.material_slots[index].material.grease_pencil
        if g.mode != 'LINE' and g.placement_mode == 'RADIUS':
            needed = max(needed, int(200.0 / max(float(g.placement_radius_spacing), 1.0)) + 32)
    needed = min(needed, 1024)
    for scene in bpy.data.scenes:
        cycles = getattr(scene, "cycles", None)
        if cycles is None or scene.objects.get(obj.name) is None:
            continue
        if cycles.transparent_max_bounces < needed:
            cycles.transparent_max_bounces = needed


# ---------------------------------------------------------------- signature
def _material_signature(material):
    g = material.grease_pencil
    return (material.name, g.mode, g.stroke_style, getattr(g, "is_stroke_visible", g.show_stroke),
            getattr(g, "is_fill_visible", g.show_fill), g.hide, g.pass_index,
            tuple(round(c, 4) for c in g.color), tuple(round(c, 4) for c in g.fill_color),
            g.fill_style, round(g.mix_stroke_factor, 4), round(g.mix_factor, 4), round(g.pixel_size, 4),
            g.stroke_image.name if g.stroke_image else "", g.fill_image.name if g.fill_image else "",
            g.alignment_mode, round(g.alignment_rotation, 4), g.placement_mode, g.placement_count,
            round(g.placement_radius_spacing, 3), round(g.placement_density, 3), g.use_randomization,
            round(g.random_size_factor, 4), round(g.random_strength_factor, 4), round(g.random_rotation_factor, 4),
            round(g.random_hue_factor, 4), round(g.random_saturation_factor, 4), round(g.random_value_factor, 4),
            round(g.random_noise_scale, 4))


def signature(obj):
    """Everything the generated tree and materials depend on (rebuild when it changes)."""
    s = obj.bgp_gp_flat
    parts = [str(_SHARED_VERSION), repr((s.layer_filter, s.use_layer_group_filter, s.invert_layer_filter, s.use_layer_pass_filter,
                   s.layer_pass_filter, s.invert_layer_pass_filter,
                   s.material_filter.name if s.material_filter else "", s.invert_material_filter,
                   s.use_material_pass_filter, s.material_pass_filter, s.invert_material_pass_filter))]
    for layer in obj.data.layers:
        group = getattr(layer, "parent_group", None)
        groups = []
        while group is not None:
            groups.append(group.name)
            group = getattr(group, "parent_group", None)
        parts.append(repr((layer.name, layer.pass_index, tuple(groups))))
    parts.append("#")
    for slot in obj.material_slots:
        m = slot.material
        parts.append(repr(_material_signature(m)) if m is not None and m.grease_pencil is not None else "-")
    return "|".join(parts)


# ---------------------------------------------------------------- per-object switch
def modifier(obj):
    """The Flat Strokes modifier: by name, or by its generated node group once the user renamed it."""
    if obj is None:
        return None
    mod = obj.modifiers.get(MOD_NAME)
    if mod is not None and mod.type == 'NODES':
        return mod
    for mod in obj.modifiers:
        tree = getattr(mod, "node_group", None) if mod.type == 'NODES' else None
        if tree is not None and tree.get(_TREE_KEY):
            return mod
    return None


def is_on(obj):
    mod = modifier(obj)
    return bool(mod is not None and mod.show_viewport)


def _move_last(obj, mod):
    index = list(obj.modifiers).index(mod)
    if index != len(obj.modifiers) - 1:
        obj.modifiers.move(index, len(obj.modifiers) - 1)     # after the user's Grease Pencil modifiers


def enable(obj, on=True):
    if obj is None or obj.type != 'GREASEPENCIL':
        return
    mod = modifier(obj)
    if on:
        tree = build_tree(obj)
        if mod is None:
            mod = obj.modifiers.new(MOD_NAME, 'NODES')
            _move_last(obj, mod)
            if hasattr(mod, "show_group_selector"):
                mod.show_group_selector = False     # the node group is generated: nothing to pick
        mod.node_group = tree
        mod.show_viewport = mod.show_render = True
    elif mod is not None:
        mod.show_viewport = mod.show_render = False


def remove(obj):
    """Delete the modifier and its node group; the flat materials stay for other users."""
    mod = modifier(obj)
    if mod is None:
        return
    tree = mod.node_group
    obj.modifiers.remove(mod)
    if tree is not None and tree.get(_TREE_KEY) and tree.users == 0:
        bpy.data.node_groups.remove(tree)


def _flat_objects():
    for obj in bpy.data.objects:
        if obj.type == 'GREASEPENCIL' and obj.library is None and modifier(obj) is not None:
            yield obj


def sync_now():
    """Rebuild every flat object whose materials, layers or influence changed. Returns the rebuilt count."""
    rebuilt = 0
    for obj in tuple(_flat_objects()):
        try:
            mod = modifier(obj)
            if not mod.show_viewport:
                continue
            tree = mod.node_group
            if tree is None or tree.get(_SIG_KEY) != signature(obj) or (tree.get(_TREE_KEY) and _shared(tree)):
                mod.node_group = build_tree(obj)
                rebuilt += 1
        except DATA_ERRORS as exc:
            warn_once("gp_flat.sync." + obj.name, "Could not update the flat Grease Pencil strokes", exc)
    return rebuilt


def _sync_timer():
    sync_now()
    return None


def _schedule_sync():
    schedule(_sync_timer, _SYNC_DELAY)


_WATCHED = (bpy.types.Material, bpy.types.Object, bpy.types.GreasePencil)


@persistent
def bgp_gp_flat_depsgraph(_scene, depsgraph):
    """Cheap: only notices that something a flat object may depend on changed."""
    try:
        for update in depsgraph.updates:
            if isinstance(update.id, _WATCHED):
                break
        else:
            return
    except DATA_ERRORS:
        return
    if any(True for _obj in _flat_objects()):
        _schedule_sync()


# ---------------------------------------------------------------- settings
def _get_enabled(self):
    return is_on(self.id_data)


def _set_enabled(self, value):
    enable(self.id_data, bool(value))


def _settings_update(self, _context):
    obj = self.id_data
    if is_on(obj):
        modifier(obj).node_group = build_tree(obj)


def _material_poll(self, material):
    if material is None or material.grease_pencil is None:
        return False
    return any(slot.material == material for slot in getattr(self.id_data, "material_slots", ()))


class BGP_GPFlatSettings(PropertyGroup):
    enabled: BoolProperty(
        name="Flat Strokes", get=_get_enabled, set=_set_enabled,
        description=(
            "Draw the strokes of this Grease Pencil object flat on a plane or on a surface, instead of "
            "facing the camera, with the same materials. Influence limits it to a layer, a layer group "
            "or a material"
        ),
    )
    layer_filter: StringProperty(
        name="Layer", update=_settings_update,
        description="Only the strokes of this layer (or layer group) become flat; empty for every layer",
    )
    use_layer_group_filter: BoolProperty(
        name="Layer Group", update=_settings_update,
        description="Filter by layer group name: every layer inside the group, also nested ones",
    )
    invert_layer_filter: BoolProperty(name="Invert Layer", update=_settings_update,
                                      description="Flatten every layer except this one")
    use_layer_pass_filter: BoolProperty(name="Use Layer Pass", update=_settings_update,
                                        description="Only the layers with this pass index become flat")
    layer_pass_filter: IntProperty(name="Layer Pass", min=0, max=100, update=_settings_update,
                                   description="Layer pass index")
    invert_layer_pass_filter: BoolProperty(name="Invert Layer Pass", update=_settings_update,
                                           description="Flatten every layer except the ones with this pass index")
    material_filter: PointerProperty(
        name="Material", type=bpy.types.Material, poll=_material_poll, update=_settings_update,
        description="Only the strokes with this material become flat; empty for every material",
    )
    invert_material_filter: BoolProperty(name="Invert Material", update=_settings_update,
                                         description="Flatten every material except this one")
    use_material_pass_filter: BoolProperty(name="Use Material Pass", update=_settings_update,
                                           description="Only the materials with this pass index become flat")
    material_pass_filter: IntProperty(name="Material Pass", min=0, max=100, update=_settings_update,
                                      description="Material pass index")
    invert_material_pass_filter: BoolProperty(
        name="Invert Material Pass", update=_settings_update,
        description="Flatten every material except the ones with this pass index")


# ---------------------------------------------------------------- operators
def _gp_object(context):
    obj = getattr(context, "object", None)
    return obj if obj is not None and obj.type == 'GREASEPENCIL' else None


class BGP_OT_GPFlatRebuild(Operator):
    bl_idname = "bgp.gp_flat_rebuild"
    bl_label = "Update Flat Strokes"
    bl_description = "Rebuild the flat strokes from the current Grease Pencil materials and layers"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return modifier(_gp_object(context)) is not None

    def execute(self, context):
        obj = _gp_object(context)
        modifier(obj).node_group = build_tree(obj)
        return {'FINISHED'}


def _shader_editor(context):
    """A Shader Editor of the current screen, or one in a new window."""
    for area in context.screen.areas:
        if area.type == 'NODE_EDITOR' and area.ui_type == 'ShaderNodeTree':
            return area
    bpy.ops.wm.window_new()
    window = context.window_manager.windows[-1]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.ui_type = 'ShaderNodeTree'
    return area


class BGP_OT_GPFlatEditMaterial(Operator):
    bl_idname = "bgp.gp_flat_edit_material"
    bl_label = "Edit Flat Material"
    bl_description = (
        "Show the nodes of this flat material in a Shader Editor (pinned, since the material is not in the "
        "object's slots). Your edits stay: later changes of the Grease Pencil material only update the "
        "GP Color, GP Alpha, GP Mix, GP Texture and GP Pixel Size nodes"
    )
    bl_options = {'REGISTER'}

    material: StringProperty(name="Material")

    def execute(self, context):
        mat = bpy.data.materials.get(self.material)
        if mat is None or mat.node_tree is None:
            self.report({'WARNING'}, "The flat material is not built yet")
            return {'CANCELLED'}
        area = _shader_editor(context)
        space = area.spaces.active
        space.pin = True
        space.node_tree = mat.node_tree
        area.tag_redraw()
        window = next((w for w in context.window_manager.windows if area in w.screen.areas[:]), None)
        bpy.app.timers.register(lambda: _frame_nodes(window, area), first_interval=0.1)
        return {'FINISHED'}


def _frame_nodes(window, area):
    """Frame all nodes once the Shader Editor has drawn the new tree."""
    try:
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.node.view_all()
    except (ReferenceError, RuntimeError, StopIteration, TypeError):
        pass
    return None


# ---------------------------------------------------------------- UI
def draw_influence(layout, obj):
    settings = obj.bgp_gp_flat
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    row = col.row(align=True)
    group = settings.use_layer_group_filter
    row.prop_search(settings, "layer_filter", obj.data, "layer_groups" if group else "layers",
                    text="Layer Group" if group else "Layer",
                    icon='GREASEPENCIL_LAYER_GROUP' if group else 'OUTLINER_DATA_GP_LAYER')
    sub = row.row(align=True)
    sub.prop(settings, "use_layer_group_filter", text="", icon='GREASEPENCIL_LAYER_GROUP')
    sub.prop(settings, "invert_layer_filter", text="", icon='ARROW_LEFTRIGHT')
    row = col.row(align=True, heading="Layer Pass")
    row.prop(settings, "use_layer_pass_filter", text="")
    sub = row.row(align=True)
    sub.active = settings.use_layer_pass_filter
    sub.prop(settings, "layer_pass_filter", text="")
    sub.prop(settings, "invert_layer_pass_filter", text="", icon='ARROW_LEFTRIGHT')
    row = col.row(align=True)
    row.prop(settings, "material_filter", text="Material")
    row.prop(settings, "invert_material_filter", text="", icon='ARROW_LEFTRIGHT')
    row = col.row(align=True, heading="Material Pass")
    row.prop(settings, "use_material_pass_filter", text="")
    sub = row.row(align=True)
    sub.active = settings.use_material_pass_filter
    sub.prop(settings, "material_pass_filter", text="")
    sub.prop(settings, "invert_material_pass_filter", text="", icon='ARROW_LEFTRIGHT')


def draw_materials(layout, obj):
    """One row per flat material, with a button that opens its nodes."""
    col = layout.column(align=True)
    for index in affected_slots(obj, obj.bgp_gp_flat):
        gpmat = obj.material_slots[index].material
        for fill in (False, True):
            mat = flat_material_of(gpmat, fill)
            if mat is None:
                continue
            name = mat.name
            row = col.row(align=True)
            row.label(text=name, icon='MATERIAL')
            row.operator(BGP_OT_GPFlatEditMaterial.bl_idname, text="", icon='NODETREE').material = name
    scene = bpy.context.scene
    if getattr(scene.render, "engine", "") == 'CYCLES' and hasattr(scene, "cycles"):
        layout.prop(scene.cycles, "transparent_max_bounces", text="Cycles Transparent Bounces")


def _flat_modifier_of(context, panel):
    """The Flat Strokes modifier a child panel of a Geometry Nodes modifier panel belongs to."""
    mod = getattr(panel, "custom_data", None)
    obj = _gp_object(context)
    if obj is None or mod is None or getattr(mod, "type", "") != 'NODES':
        return None, None
    tree = getattr(mod, "node_group", None)
    if mod.name != MOD_NAME and not (tree is not None and tree.get(_TREE_KEY)):
        return None, None
    return obj, mod


class BGP_PT_GPFlatModifier(Panel):
    """Influence of Flat Strokes, under the inputs of its own modifier in the Modifiers tab."""

    bl_label = "Flat Strokes"
    bl_idname = "BGP_PT_gp_flat_modifier"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "modifier"
    bl_parent_id = "MOD_PT_GeometryNodes"
    # No header: the rows read as the last ones of the modifier itself.
    bl_options = {"HIDE_HEADER"}

    @classmethod
    def poll(cls, context):
        # The modifier is only known in draw(): poll filters by object.
        obj = _gp_object(context)
        return obj is not None and modifier(obj) is not None

    def draw(self, context):
        obj, mod = _flat_modifier_of(context, self)
        if obj is None:
            return
        layout = self.layout
        header, body = layout.panel("bgp_gp_flat_influence", default_closed=False)
        header.label(text="Influence")
        if body is not None:
            draw_influence(body, obj)
        header, body = layout.panel("bgp_gp_flat_materials", default_closed=True)
        header.label(text="Materials")
        if body is not None:
            draw_materials(body, obj)
        row = layout.row()
        row.operator(BGP_OT_GPFlatRebuild.bl_idname, icon='FILE_REFRESH')


def draw_header_toggle(self, context):
    """Tool header of the 3D Viewport: one icon on/off. The settings are in the Modifiers tab."""
    obj = _gp_object(context)
    if obj is None or not hasattr(obj, "bgp_gp_flat"):
        return
    self.layout.prop(obj.bgp_gp_flat, "enabled", text="", icon=ICON)


# The icon goes right after the active tool's settings (in Draw Mode after Advanced, Stroke and
# Cursor), not with Header.append: appended items come after the spacer, at the far right edge.
_PATCH_ATTR = "_bgp_flat_original_draw_tool_settings"


def _tool_settings_with_toggle(self, context, *args, **kwargs):
    original = getattr(type(self), _PATCH_ATTR, None) or getattr(bpy.types.VIEW3D_HT_tool_header, _PATCH_ATTR)
    result = original(self, context, *args, **kwargs)
    try:
        draw_header_toggle(self, context)
    except DATA_ERRORS:
        pass
    return result


def _patch_tool_header():
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is None or not hasattr(header, "draw_tool_settings"):
        return
    current = header.draw_tool_settings
    if getattr(current, "__name__", "") == _tool_settings_with_toggle.__name__:
        # an earlier generation of this add-on: keep its original, swap in the new wrapper
        header.draw_tool_settings = _tool_settings_with_toggle
        return
    setattr(header, _PATCH_ATTR, current)
    header.draw_tool_settings = _tool_settings_with_toggle


def _unpatch_tool_header():
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is None:
        return
    original = getattr(header, _PATCH_ATTR, None)
    if original is not None and getattr(header.draw_tool_settings, "__name__", "") == _tool_settings_with_toggle.__name__:
        header.draw_tool_settings = original
        delattr(header, _PATCH_ATTR)
    for name in ("draw_header_toggle",):      # earlier versions drew it with Header.prepend/append
        for func in tuple(getattr(header.draw, "_draw_funcs", ())):
            if getattr(func, "__name__", "") == name and getattr(func, "__module__", "") == __name__:
                header.remove(func)


CLASSES = (BGP_GPFlatSettings, BGP_OT_GPFlatRebuild, BGP_OT_GPFlatEditMaterial)
# A background process draws no panel: only the interactive one gets it.
UI_CLASSES = (BGP_PT_GPFlatModifier,)


def register():
    register_classes(CLASSES)
    if not bpy.app.background:
        register_classes(UI_CLASSES)
    bpy.types.Object.bgp_gp_flat = PointerProperty(type=BGP_GPFlatSettings)
    append_handler_once(bpy.app.handlers.depsgraph_update_post, bgp_gp_flat_depsgraph)
    _patch_tool_header()


def unregister():
    _unpatch_tool_header()
    remove_handlers_by_name(bpy.app.handlers.depsgraph_update_post, bgp_gp_flat_depsgraph.__name__)
    cancel(_sync_timer)
    if hasattr(bpy.types.Object, "bgp_gp_flat"):
        del bpy.types.Object.bgp_gp_flat
    if not bpy.app.background:
        unregister_classes(UI_CLASSES)
    unregister_classes(CLASSES)
