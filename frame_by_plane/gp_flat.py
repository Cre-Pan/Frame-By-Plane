"""Flat Grease Pencil: strokes drawn as flat geometry lying on a plane or a
surface, instead of the camera-facing ribbons Grease Pencil draws.

An icon in the tool header of the 3D Viewport (and the Flat Strokes panel in
the Frame By Plane sidebar) turns it on per object. A Geometry Nodes modifier,
with one node group per object, turns the strokes into mesh:

- LINE materials: a flat ribbon as wide as the point radius, with round caps;
- DOTS and SQUARES: one flat quad per dot, placed like Grease Pencil does
  (Radius spacing, Count per segment, Density), aligned to Path, Object or
  Fixed, with the alignment rotation, the point rotation and the material
  randomization;
- fills: a flat filled polygon.

Each Grease Pencil material gets a matching mesh material ("FBP Flat ...")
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

from .managed_timers import fbp_register_timer_once, fbp_unregister_managed_timer
from .registration import append_handler_once, register_classes, remove_handlers_by_name, unregister_classes
from .runtime import FBP_DATA_ERRORS, fbp_warn_once

MOD_NAME = "FBP Flat Strokes"
TREE_PREFIX = "FBP Flat · "
_MAT_PREFIX = "FBP Flat "
_TREE_KEY = "fbp_flat_tree"
_SIG_KEY = "fbp_flat_sig"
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
        kind = {'FLOAT': 'FLOAT', 'FLOAT_COLOR': 'RGBA', 'FLOAT_VECTOR': 'VECTOR', 'INT': 'INT'}[dtype]
        return self.switch(kind, self.o(a, "Exists"), default, self.o(a, "Attribute"))

    def noise1d(self, w, offset):
        nz = self.n("ShaderNodeTexNoise", noise_dimensions='1D')
        self.link(self.math('ADD', w, float(offset)), self.i(nz, "W"))
        self.set(nz, "Scale", 1.0)
        self.set(nz, "Detail", 0.0)
        return self.o(nz, "Factor")


# ---------------------------------------------------------------- materials
def flat_material(gpmat, fill=False):
    """Create/update the mesh material reproducing a Grease Pencil material."""
    name = _MAT_PREFIX + ("Fill " if fill else "") + gpmat.name
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    try:
        mat.surface_render_method = 'BLENDED'
    except AttributeError:
        mat.blend_method = 'BLEND'
    mat.use_backface_culling = False
    for k in ('use_transparent_shadow',):
        if hasattr(mat, k):
            setattr(mat, k, True)
    g = gpmat.grease_pencil
    nt = mat.node_tree
    nt.nodes.clear()
    b = B(nt)
    out = b.n("ShaderNodeOutputMaterial", x=1400)

    def attr(name, kind='FLOAT'):
        a = b.n("ShaderNodeAttribute")
        a.attribute_name = name
        return a

    if fill:
        rgb = tuple(g.fill_color[:3])
        alpha = g.fill_color[3]
        col = b.n("ShaderNodeRGB")
        col.outputs[0].default_value = rgb + (1.0,)
        rgb_s = col.outputs[0]
        a_s = alpha
        if g.fill_style == 'TEXTURE' and g.fill_image is not None:
            uv = attr("fbp_flat_uv")
            tex = b.n("ShaderNodeTexImage", extension='REPEAT')
            tex.image = g.fill_image
            b.link(uv.outputs["Vector"], tex.inputs["Vector"])
            mix = b.n("ShaderNodeMix", data_type='RGBA')
            b.set(mix, "Factor", g.mix_factor)
            b.link(tex.outputs["Color"], b.i(mix, "A"))
            b.link(rgb_s, b.i(mix, "B"))
            rgb_s = b.o(mix, "Result")
            a_s = b.math('MULTIPLY', a_s, tex.outputs["Alpha"])
        mat.diffuse_color = rgb + (alpha,)
    else:
        rgb = tuple(g.color[:3])
        col = b.n("ShaderNodeRGB")
        col.outputs[0].default_value = rgb + (1.0,)
        rgb_s = col.outputs[0]
        a_s = None
        if g.stroke_style == 'TEXTURE' and g.stroke_image is not None:
            uv = attr("fbp_flat_uv")
            tex = b.n("ShaderNodeTexImage", extension='CLIP' if g.mode != 'LINE' else 'REPEAT')
            tex.image = g.stroke_image
            b.link(uv.outputs["Vector"], tex.inputs["Vector"])
            mix = b.n("ShaderNodeMix", data_type='RGBA')
            b.set(mix, "Factor", g.mix_stroke_factor)
            b.link(tex.outputs["Color"], b.i(mix, "A"))
            b.link(rgb_s, b.i(mix, "B"))
            rgb_s = b.o(mix, "Result")
            a_s = tex.outputs["Alpha"]
        # vertex colour painted on the strokes
        vc = attr("fbp_flat_vc")
        vmix = b.n("ShaderNodeMix", data_type='RGBA')
        b.link(vc.outputs["Alpha"], b.i(vmix, "Factor"))
        b.link(rgb_s, b.i(vmix, "A"))
        b.link(vc.outputs["Color"], b.i(vmix, "B"))
        rgb_s = b.o(vmix, "Result")
        # material randomization (hue / saturation / value offsets computed per dot)
        hsv_a = attr("fbp_flat_hsv")
        sx = b.sep(hsv_a.outputs["Vector"])
        hsv = b.n("ShaderNodeHueSaturation")
        b.link(b.math('ADD', sx[0], 0.5), hsv.inputs["Hue"])
        b.link(b.math('ADD', sx[1], 1.0), hsv.inputs["Saturation"])
        b.link(b.math('ADD', sx[2], 1.0), hsv.inputs["Value"])
        b.link(rgb_s, hsv.inputs["Color"])
        rgb_s = hsv.outputs["Color"]
        # hardness: alpha falls off towards the edge (d = 0 centre .. 1 edge)
        loc = b.sep(attr("fbp_flat_local").outputs["Vector"])
        if g.mode == 'BOX':
            d = b.math('MAXIMUM', b.math('ABSOLUTE', loc[0]), b.math('ABSOLUTE', loc[1]))
        else:
            d = b.vmath('LENGTH', b.combine(loc[0], loc[1], 0.0))
        hard = b.math('SUBTRACT', 1.0, attr("fbp_flat_soft").outputs["Fac"])
        ss = b.n("ShaderNodeMapRange", interpolation_type='SMOOTHSTEP', clamp=True)
        b.link(d, ss.inputs["Value"])
        b.link(b.math('MINIMUM', hard, 0.98), ss.inputs["From Min"])
        ss.inputs["From Max"].default_value = 1.0
        ss.inputs["To Min"].default_value = 1.0
        ss.inputs["To Max"].default_value = 0.0
        mask = b.math('MULTIPLY', ss.outputs["Result"], b.math('LESS_THAN', d, 1.0))
        if g.mode == 'LINE':      # caps: only the half outside the ribbon (no double alpha)
            out_side = b.math('GREATER_THAN', b.math('MULTIPLY', loc[0], attr("fbp_flat_capdir").outputs["Fac"]), -1e-4)
            mask = b.math('MULTIPLY', mask, out_side)
        a_s = b.math('MULTIPLY', mask, a_s if a_s is not None else 1.0)
        a_s = b.math('MULTIPLY', a_s, attr("fbp_flat_op").outputs["Fac"])
        a_s = b.math('MULTIPLY', a_s, float(g.color[3]))
        mat.diffuse_color = rgb + (g.color[3],)
    emit = b.n("ShaderNodeEmission")
    b.link(rgb_s, emit.inputs["Color"])
    emit.inputs["Strength"].default_value = 1.0
    tr = b.n("ShaderNodeBsdfTransparent")
    mixs = b.n("ShaderNodeMixShader")
    # like Grease Pencil, the flat strokes cast no shadow (paint on a wall does not either)
    lp = b.n("ShaderNodeLightPath")
    a_s = b.math('MULTIPLY', a_s, b.math('SUBTRACT', 1.0, lp.outputs["Is Shadow Ray"]))
    b.link(b.math('MINIMUM', b.math('MAXIMUM', a_s, 0.0), 1.0), mixs.inputs[0])
    b.link(tr.outputs[0], mixs.inputs[1])
    b.link(emit.outputs[0], mixs.inputs[2])
    b.link(mixs.outputs[0], out.inputs["Surface"])
    return mat


# ---------------------------------------------------------------- geometry nodes
def _interface(tree):
    tree.interface.clear()
    tree.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    s = tree.interface.new_socket(SOCKET_NORMAL, in_out='INPUT', socket_type='NodeSocketVector')
    s.default_value = (0.0, -1.0, 0.0)
    s.description = "Direction the plane of the strokes faces, in object space"
    s = tree.interface.new_socket(SOCKET_SURFACE, in_out='INPUT', socket_type='NodeSocketObject')
    s.description = "Mesh the strokes lie on: each point takes the normal of the nearest surface"
    s = tree.interface.new_socket(SOCKET_OFFSET, in_out='INPUT', socket_type='NodeSocketFloat')
    s.default_value = 0.001
    s.description = "Gap from the plane or surface, so the strokes do not intersect it"
    tree.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')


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
    sn = b.o(samp, "Value")
    n = b.switch('VECTOR', has, b.o(gi, SOCKET_NORMAL), sn)
    return b.vmath('NORMALIZE', n)


def _in_plane(b, v, n):
    """v projected on the plane orthogonal to n, normalized."""
    d = b.vmath('DOT_PRODUCT', v, n)
    return b.vmath('NORMALIZE', b.vmath('SUBTRACT', v, b.vmath('SCALE', n, scale=d)))


def _ribbon(b, curves, g):
    """LINE material: ribbon + round caps, with fbp_flat_uv / fbp_flat_local attributes."""
    ps = max(float(g.pixel_size), 1e-3) * _UV_UNIT
    sp = b.n("GeometryNodeSplineParameter")
    u_scale = b.attr_or("u_scale", 'FLOAT', 1.0)
    u = b.math('MULTIPLY', b.math('DIVIDE', sp.outputs["Length"], ps), u_scale)
    curves = b.store(curves, "fbp_flat_u", u)
    nrm = b.n("GeometryNodeSetCurveNormal")
    b.link(curves, nrm.inputs["Curve"])
    nrm.inputs["Mode"].default_value = "Free"
    b.link(b.named("fbp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"], nrm.inputs["Normal"])
    line = b.n("GeometryNodeCurvePrimitiveLine")
    line.inputs["Start"].default_value = (0.0, -1.0, 0.0)
    line.inputs["End"].default_value = (0.0, 1.0, 0.0)
    psp = b.n("GeometryNodeSplineParameter")
    prof = b.store(line.outputs["Curve"], "fbp_flat_v", psp.outputs["Factor"])
    c2m = b.n("GeometryNodeCurveToMesh")
    b.link(nrm.outputs["Curve"], c2m.inputs["Curve"])
    b.link(prof, c2m.inputs["Profile Curve"])
    b.link(b.n("GeometryNodeInputRadius").outputs[0], c2m.inputs["Scale"])
    mesh = c2m.outputs["Mesh"]
    v = b.named("fbp_flat_v").outputs["Attribute"]
    mesh = b.store(mesh, "fbp_flat_uv", b.combine(b.named("fbp_flat_u").outputs["Attribute"], v), 'FLOAT_VECTOR')
    mesh = b.store(mesh, "fbp_flat_local", b.combine(0.0, b.math('SUBTRACT', b.math('MULTIPLY', v, 2.0), 1.0), 0.0),
                   'FLOAT_VECTOR')

    # round caps: a disc on each end point, oriented like the stroke
    ends = b.n("GeometryNodeCurveEndpointSelection")
    sep = b.n("GeometryNodeSeparateGeometry", domain='POINT')
    capf = b.n("GeometryNodeSplineParameter")
    capdir = b.math('SUBTRACT', b.math('MULTIPLY', b.math('GREATER_THAN', capf.outputs["Factor"], 0.5), 2.0), 1.0)
    cap_cap = b.n("GeometryNodeCaptureAttribute", domain='POINT')
    b.link(b.store(curves, "fbp_flat_capdir", capdir), cap_cap.inputs["Geometry"])
    cap_cap.capture_items.new('BOOLEAN', "end")
    b.link(ends.outputs["Selection"], cap_cap.inputs[1])
    pts2 = b.n("GeometryNodeCurveToPoints", mode='EVALUATED')
    b.link(cap_cap.outputs["Geometry"], pts2.inputs["Curve"])
    b.link(pts2.outputs["Points"], sep.inputs["Geometry"])
    b.link(cap_cap.outputs[1], sep.inputs["Selection"])
    tdir = _in_plane(b, b.o(pts2, "Tangent"), b.named("fbp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"])
    rot = _rotation(b, b.named("fbp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"], tdir)
    circ = b.n("GeometryNodeMeshCircle", fill_type='TRIANGLE_FAN')
    circ.inputs["Vertices"].default_value = 32
    circ.inputs["Radius"].default_value = 1.0
    cpos = b.n("GeometryNodeInputPosition")
    cs = b.sep(cpos.outputs[0])
    disc = b.store(circ.outputs["Mesh"], "fbp_flat_v", b.math('ADD', b.math('MULTIPLY', cs[1], 0.5), 0.5))
    disc = b.store(disc, "fbp_flat_local", cpos.outputs[0], 'FLOAT_VECTOR')
    inst = b.n("GeometryNodeInstanceOnPoints")
    b.link(sep.outputs["Selection"], inst.inputs["Points"])
    b.link(disc, inst.inputs["Instance"])
    b.link(rot, inst.inputs["Rotation"])
    rad = b.n("GeometryNodeInputRadius").outputs[0]
    b.link(b.combine(rad, rad, rad), inst.inputs["Scale"])
    real = b.n("GeometryNodeRealizeInstances")
    b.link(inst.outputs["Instances"], real.inputs[0])
    caps = real.outputs[0]
    # caps keep the colour of the stroke end (nudged inside, away from the texture seam)
    cu = b.math('SUBTRACT', b.named("fbp_flat_u").outputs["Attribute"],
                b.math('MULTIPLY', b.named("fbp_flat_capdir").outputs["Attribute"], 0.01))
    caps = b.store(caps, "fbp_flat_uv", b.combine(cu, b.named("fbp_flat_v").outputs["Attribute"]), 'FLOAT_VECTOR')
    join = b.n("GeometryNodeJoinGeometry")
    b.link(caps, join.inputs[0])
    b.link(mesh, join.inputs[0])
    return join.outputs[0]


def _rotation(b, n, xdir):
    """Rotation whose Z axis is n and X axis is xdir (already in the plane)."""
    a1 = b.n("FunctionNodeAlignRotationToVector", axis='Z', pivot_axis='AUTO')
    b.link(n, a1.inputs["Vector"])
    a2 = b.n("FunctionNodeAlignRotationToVector", axis='X', pivot_axis='Z')
    b.link(a1.outputs["Rotation"], a2.inputs["Rotation"])
    b.link(xdir, a2.inputs["Vector"])
    return a2.outputs["Rotation"]


def _dots(b, curves, g, obj_x):
    """DOTS / SQUARES material: one flat quad per dot, placed and rotated like Grease Pencil."""
    rad = b.n("GeometryNodeInputRadius").outputs[0]
    if g.placement_mode == 'COUNT':
        sub = b.n("GeometryNodeSubdivideCurve")
        b.link(curves, sub.inputs["Curve"])
        sub.inputs["Cuts"].default_value = max(0, int(g.placement_count) - 1)
        placed = sub.outputs["Curve"]
    else:
        res = b.n("GeometryNodeResampleCurve")
        b.link(curves, res.inputs["Curve"])
        res.inputs["Mode"].default_value = "Length"
        if g.placement_mode == 'DENSITY':
            res.inputs["Length"].default_value = 1.0 / max(float(g.placement_density), 1e-3)
        else:
            avg = b.n("GeometryNodeFieldOnDomain", domain='CURVE', data_type='FLOAT')
            b.link(rad, avg.inputs[0])
            step = b.math('MULTIPLY', avg.outputs[0], 2.0 * max(float(g.placement_radius_spacing), 1.0) / 100.0)
            b.link(b.math('MAXIMUM', step, 1e-4), res.inputs["Length"])
        placed = res.outputs["Curve"]
    sp = b.n("GeometryNodeSplineParameter")
    placed = b.store(placed, "fbp_flat_len", sp.outputs["Length"])
    pts = b.n("GeometryNodeCurveToPoints", mode='EVALUATED')
    b.link(placed, pts.inputs["Curve"])
    n = b.named("fbp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"]
    if g.alignment_mode == 'PATH':
        xdir = _in_plane(b, b.o(pts, "Tangent"), n)
    else:                      # OBJECT / FIXED: no screen on a flat plane, use the object X axis
        xdir = _in_plane(b, obj_x, n)
    rot = _rotation(b, n, xdir)
    # rotation: material alignment + point rotation + randomization
    angle = b.math('ADD', float(g.alignment_rotation), b.attr_or("rotation", 'FLOAT', 0.0))
    w = b.math('MULTIPLY', b.named("fbp_flat_len").outputs["Attribute"], float(g.random_noise_scale) * 10.0)
    rnd = g.use_randomization
    size_mul, op_mul = 1.0, 1.0
    hsv = (0.0, 0.0, 0.0)
    if rnd:
        def jit(offset):
            return b.math('SUBTRACT', b.math('MULTIPLY', b.noise1d(w, offset), 2.0), 1.0)   # -1..1
        if g.random_rotation_factor:
            angle = b.math('ADD', angle, b.math('MULTIPLY', jit(11.0), math.pi * g.random_rotation_factor))
        if g.random_size_factor:
            size_mul = b.math('MAXIMUM', b.math('ADD', 1.0, b.math('MULTIPLY', jit(23.0), g.random_size_factor)), 0.0)
        if g.random_strength_factor:
            op_mul = b.math('SUBTRACT', 1.0, b.math('MULTIPLY', b.math('ABSOLUTE', jit(37.0)), g.random_strength_factor))
        hsv = b.combine(b.math('MULTIPLY', jit(41.0), 0.5 * g.random_hue_factor),
                        b.math('MULTIPLY', jit(53.0), g.random_saturation_factor),
                        b.math('MULTIPLY', jit(67.0), g.random_value_factor))
    spin = b.n("FunctionNodeAxisAngleToRotation")
    spin.inputs["Axis"].default_value = (0.0, 0.0, 1.0)
    b.link(angle, spin.inputs["Angle"])
    rr = b.n("FunctionNodeRotateRotation", rotation_space='LOCAL')
    b.link(rot, rr.inputs["Rotation"])
    b.link(spin.outputs["Rotation"], rr.inputs["Rotate By"])
    points = pts.outputs["Points"]
    points = b.store(points, "fbp_flat_hsv", hsv, 'FLOAT_VECTOR')
    if not isinstance(op_mul, float):
        points = b.store(points, "fbp_flat_op", b.math('MULTIPLY', b.named("fbp_flat_op").outputs["Attribute"], op_mul))
    grid = b.n("GeometryNodeMeshGrid")
    for k, v in (("Size X", 2.0), ("Size Y", 2.0), ("Vertices X", 2), ("Vertices Y", 2)):
        grid.inputs[k].default_value = v
    quad = b.store(grid.outputs["Mesh"], "fbp_flat_uv", grid.outputs["UV Map"], 'FLOAT_VECTOR')
    gpos = b.n("GeometryNodeInputPosition").outputs[0]
    quad = b.store(quad, "fbp_flat_local", gpos, 'FLOAT_VECTOR')
    inst = b.n("GeometryNodeInstanceOnPoints")
    b.link(points, inst.inputs["Points"])
    b.link(quad, inst.inputs["Instance"])
    b.link(rr.outputs["Rotation"], inst.inputs["Rotation"])
    s = rad if isinstance(size_mul, float) else b.math('MULTIPLY', rad, size_mul)
    b.link(b.combine(s, s, s), inst.inputs["Scale"])
    real = b.n("GeometryNodeRealizeInstances")
    b.link(inst.outputs["Instances"], real.inputs[0])
    return real.outputs[0]


def _fill(b, curves, normal_in):
    """Flat fill: rotate the strokes so the plane is XY, fill, rotate back."""
    al = b.n("FunctionNodeAlignRotationToVector", axis='Z', pivot_axis='AUTO')
    b.link(b.vmath('NORMALIZE', normal_in), al.inputs["Vector"])
    inv = b.n("FunctionNodeInvertRotation")
    b.link(al.outputs["Rotation"], inv.inputs[0])
    t1 = b.n("GeometryNodeTransform")
    b.link(curves, t1.inputs["Geometry"])
    b.link(inv.outputs[0], t1.inputs["Rotation"])
    fill = b.n("GeometryNodeFillCurve")
    b.link(t1.outputs[0], fill.inputs["Curve"])
    fill.inputs["Mode"].default_value = "N-gons"
    pos = b.n("GeometryNodeInputPosition").outputs[0]
    mesh = b.store(fill.outputs["Mesh"], "fbp_flat_uv", pos, 'FLOAT_VECTOR')
    t2 = b.n("GeometryNodeTransform")
    b.link(mesh, t2.inputs["Geometry"])
    b.link(al.outputs["Rotation"], t2.inputs["Rotation"])
    return t2.outputs[0]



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
    """(Re)build the object's node group and flat materials from its Grease Pencil data."""
    settings = obj.fbp_gp_flat
    tree = _owned_tree(obj)
    tree.nodes.clear()
    b = B(tree)
    gi = b.n("NodeGroupInput")
    go = b.n("NodeGroupOutput")
    out = b.n("GeometryNodeJoinGeometry")
    b.link(out.outputs[0], b.i(go, "Geometry"))
    geometry = b.o(gi, "Geometry")
    kept = []
    layers = affected_layers(obj, settings)
    slots = affected_slots(obj, settings)
    if layers == [] or not slots:
        b.link(geometry, out.inputs[0])
        tree[_SIG_KEY] = signature(obj)
        return tree
    if layers is not None and len(layers) < len(obj.data.layers):
        geometry = _split(b, geometry, _layer_selection(b, layers), 'LAYER', kept)
    if len(slots) < len(obj.material_slots):
        geometry = _split(b, geometry, _slot_selection(b, slots), 'CURVE', kept)
    for part in kept:
        b.link(part, out.inputs[0])

    g2c = b.n("GeometryNodeGreasePencilToCurves")
    b.link(geometry, g2c.inputs["Grease Pencil"])
    g2c.inputs["Layers as Instances"].default_value = False
    real = b.n("GeometryNodeRealizeInstances")
    b.link(g2c.outputs["Curves"], real.inputs[0])
    curves = real.outputs[0]
    # per-point data shared by every branch
    n = _frame_normal(b, gi)
    curves = b.store(curves, "fbp_flat_n", n, 'FLOAT_VECTOR')
    setp = b.n("GeometryNodeSetPosition")
    b.link(curves, setp.inputs["Geometry"])
    b.link(b.vmath('SCALE', b.named("fbp_flat_n", 'FLOAT_VECTOR').outputs["Attribute"], scale=b.o(gi, SOCKET_OFFSET)),
           setp.inputs["Offset"])
    curves = setp.outputs["Geometry"]
    curves = b.store(curves, "fbp_flat_op", b.attr_or("opacity", 'FLOAT', 1.0))
    curves = b.store(curves, "fbp_flat_vc", b.attr_or("vertex_color", 'FLOAT_COLOR', (0.0, 0.0, 0.0, 0.0)),
                     'FLOAT_COLOR')
    curves = b.store(curves, "fbp_flat_soft", b.attr_or("softness", 'FLOAT', 0.0), 'FLOAT', 'CURVE')
    obj_x = (1.0, 0.0, 0.0)
    mat_idx = b.attr_or("material_index", 'INT', 0)
    for i in slots:
        gm = obj.material_slots[i].material
        g = gm.grease_pencil
        if g.hide:
            continue
        cmp = b.n("FunctionNodeCompare", data_type='INT', operation='EQUAL')
        b.link(mat_idx, b.i(cmp, "A"))
        b.i(cmp, "B").default_value = i
        sel = b.n("GeometryNodeSeparateGeometry", domain='CURVE')
        b.link(curves, sel.inputs["Geometry"])
        b.link(cmp.outputs["Result"], sel.inputs["Selection"])
        part = sel.outputs["Selection"]
        if g.show_fill and g.fill_color[3] > 0.0:
            fill = _fill(b, part, b.o(gi, SOCKET_NORMAL))
            sm = b.n("GeometryNodeSetMaterial")
            b.link(fill, sm.inputs["Geometry"])
            sm.inputs["Material"].default_value = flat_material(gm, fill=True)
            b.link(sm.outputs[0], out.inputs[0])
        if getattr(g, "is_stroke_visible", g.show_stroke):     # 5.x: visibility follows the opacity
            geo = _ribbon(b, part, g) if g.mode == 'LINE' else _dots(b, part, g, obj_x)
            sm = b.n("GeometryNodeSetMaterial")
            b.link(geo, sm.inputs["Geometry"])
            sm.inputs["Material"].default_value = flat_material(gm)
            b.link(sm.outputs[0], out.inputs[0])
    tree[_SIG_KEY] = signature(obj)
    return tree


# ---------------------------------------------------------------- signature
def _material_signature(material):
    g = material.grease_pencil
    return (material.name, g.mode, g.stroke_style, g.show_stroke, g.show_fill, g.hide, g.pass_index,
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
    s = obj.fbp_gp_flat
    parts = [repr((s.layer_filter, s.use_layer_group_filter, s.invert_layer_filter, s.use_layer_pass_filter,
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
    return obj.modifiers.get(MOD_NAME) if obj is not None else None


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
        if obj.type == 'GREASEPENCIL' and obj.library is None and obj.modifiers.get(MOD_NAME) is not None:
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
        except FBP_DATA_ERRORS as exc:
            fbp_warn_once("gp_flat.sync." + obj.name, "Could not update the flat Grease Pencil strokes", exc)
    return rebuilt


def _sync_timer():
    sync_now()
    return None


def _schedule_sync():
    fbp_register_timer_once(_sync_timer, _SYNC_DELAY)


_WATCHED = (bpy.types.Material, bpy.types.Object, bpy.types.GreasePencil)


@persistent
def fbp_gp_flat_depsgraph(_scene, depsgraph):
    """Cheap: only notices that something a flat object may depend on changed."""
    try:
        for update in depsgraph.updates:
            if isinstance(update.id, _WATCHED):
                break
        else:
            return
    except FBP_DATA_ERRORS:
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


class FBP_GPFlatSettings(PropertyGroup):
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


class FBP_OT_GPFlatRebuild(Operator):
    bl_idname = "fbp.gp_flat_rebuild"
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


class FBP_OT_GPFlatSurface(Operator):
    bl_idname = "fbp.gp_flat_surface"
    bl_label = "Use Selected Mesh"
    bl_description = "Lay the flat strokes on the selected mesh: each point takes the normal of the nearest surface"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return modifier(_gp_object(context)) is not None and \
            any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        obj = _gp_object(context)
        mesh = next(o for o in context.selected_objects if o.type == 'MESH')
        _set_input(modifier(obj), SOCKET_SURFACE, mesh)
        obj.update_tag()
        return {'FINISHED'}


class FBP_OT_GPFlatRemove(Operator):
    bl_idname = "fbp.gp_flat_remove"
    bl_label = "Remove Flat Strokes"
    bl_description = "Remove the flat strokes modifier and its node group from this object"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return modifier(_gp_object(context)) is not None

    def execute(self, context):
        remove(_gp_object(context))
        return {'FINISHED'}


def _input(mod, name):
    """The modifier's value holder for one node group input (Blender 5.2+: ``properties.inputs``)."""
    tree = getattr(mod, "node_group", None)
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    if tree is None or inputs is None:
        return None
    for item in tree.interface.items_tree:
        if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and item.name == name:
            return getattr(inputs, item.identifier, None)
    return None


def _set_input(mod, name, value):
    handle = _input(mod, name)
    if handle is not None:
        handle.value = value


# ---------------------------------------------------------------- UI
def draw_influence(layout, obj):
    settings = obj.fbp_gp_flat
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


def draw_settings(layout, obj):
    mod = modifier(obj)
    if not is_on(obj) or mod is None:
        layout.label(text="Strokes lying on a plane or a wall, with the same materials", icon='INFO')
        return
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    for name in (SOCKET_SURFACE, SOCKET_NORMAL, SOCKET_OFFSET):
        handle = _input(mod, name)
        if handle is not None:
            col.prop(handle, "value", text=name)
    row = layout.row(align=True)
    row.operator(FBP_OT_GPFlatSurface.bl_idname, icon='EYEDROPPER')
    row.operator(FBP_OT_GPFlatRebuild.bl_idname, text="", icon='FILE_REFRESH')
    row.operator(FBP_OT_GPFlatRemove.bl_idname, text="", icon='TRASH')
    box = layout.box()
    box.label(text="Influence", icon='FILTER')
    draw_influence(box, obj)


class FBP_PT_GPFlat(Panel):
    bl_idname = "FBP_PT_gp_flat"
    bl_label = "Flat Strokes"
    bl_description = "Grease Pencil strokes lying flat on a plane or a surface instead of facing the camera"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Frame By Plane"
    bl_order = 5

    @classmethod
    def poll(cls, context):
        return _gp_object(context) is not None

    def draw_header(self, context):
        self.layout.prop(context.object.fbp_gp_flat, "enabled", text="", icon=ICON)

    def draw(self, context):
        draw_settings(self.layout, context.object)


class FBP_PT_GPFlatPopover(Panel):
    bl_idname = "FBP_PT_gp_flat_popover"
    bl_label = "Flat Strokes"
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"
    bl_ui_units_x = 14

    @classmethod
    def poll(cls, context):
        return _gp_object(context) is not None

    def draw(self, context):
        self.layout.prop(context.object.fbp_gp_flat, "enabled", icon=ICON)
        draw_settings(self.layout, context.object)


def draw_header_toggle(self, context):
    """Tool header of the 3D Viewport: one icon on/off, and the options next to it while on."""
    obj = _gp_object(context)
    if obj is None or not hasattr(obj, "fbp_gp_flat"):
        return
    row = self.layout.row(align=True)
    row.prop(obj.fbp_gp_flat, "enabled", text="", icon=ICON)
    if is_on(obj):
        row.popover(FBP_PT_GPFlatPopover.bl_idname, text="")


CLASSES = (
    FBP_GPFlatSettings, FBP_OT_GPFlatRebuild, FBP_OT_GPFlatSurface, FBP_OT_GPFlatRemove,
    FBP_PT_GPFlat, FBP_PT_GPFlatPopover,
)


def register():
    register_classes(CLASSES)
    bpy.types.Object.fbp_gp_flat = PointerProperty(type=FBP_GPFlatSettings)
    append_handler_once(bpy.app.handlers.depsgraph_update_post, fbp_gp_flat_depsgraph)
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is not None:
        header.append(draw_header_toggle)


def unregister():
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is not None:
        try:
            header.remove(draw_header_toggle)
        except (ValueError, RuntimeError):
            pass
    remove_handlers_by_name(bpy.app.handlers.depsgraph_update_post, fbp_gp_flat_depsgraph.__name__)
    fbp_unregister_managed_timer(_sync_timer)
    if hasattr(bpy.types.Object, "fbp_gp_flat"):
        del bpy.types.Object.fbp_gp_flat
    unregister_classes(CLASSES)
