"""Builders of the built-in UV (distortion) shader effects.

Moved out of builtin_effects.py unchanged. builtin_effects re-exports these
builders, reloads this module with itself and dispatches to them from
``create_builtin_effect_group``.
"""

import bpy

from .builtin_effects import (
    _group_io,
    _input,
    _math,
    _node,
    _socket,
    _uv_center_vector,
    _uv_mix,
    _vector_math,
)


def _create_uv_distortion(name):
    """Procedural 4D turbulence that separates pattern evolution from strength."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector", default=(0.0, 0.0, 0.0))
    _socket(group, "Noise Scale", "INPUT", "NodeSocketFloat", default=10.0, minimum=0.001, maximum=1000.0)
    _socket(group, "Distortion Amount", "INPUT", "NodeSocketFloat", default=0.05, minimum=-10.0, maximum=10.0)
    _socket(group, "Evolution", "INPUT", "NodeSocketFloat", default=0.0, minimum=-10000.0, maximum=10000.0)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    noise = _node(group, "ShaderNodeTexNoise", "Turbulence Field", -620, 80)
    noise.noise_dimensions = '4D'
    detail = _input(noise, "Detail", 3)
    roughness = _input(noise, "Roughness", 4)
    if detail is not None:
        detail.default_value = 2.0
    if roughness is not None:
        roughness.default_value = 0.55

    centered = _vector_math(group, "SUBTRACT", "Center Turbulence", -350, 80, noise.outputs["Color"])
    centered.inputs[1].default_value = (0.5, 0.5, 0.5)
    scaled = _vector_math(group, "SCALE", "Scale Turbulence", -110, 80, centered.outputs[0])
    warped = _vector_math(group, "ADD", "Distorted UV", 150, 80, inp.outputs["Vector"], scaled.outputs[0])

    links.new(inp.outputs["Vector"], noise.inputs["Vector"])
    links.new(inp.outputs["Noise Scale"], noise.inputs["Scale"])
    links.new(inp.outputs["Evolution"], noise.inputs["W"])
    links.new(inp.outputs["Distortion Amount"], _input(scaled, "Scale", 3))
    links.new(warped.outputs[0], out.inputs["Vector Out"])
    group["fbp_uv_distortion_contract_version"] = 1
    return group


def _create_pixelate(name):
    """Aspect-aware rectangular pixel grid with rotatable sampling cells."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector", default=(0.0, 0.0, 0.0))
    _socket(group, "Pixels X", "INPUT", "NodeSocketFloat", default=64.0, minimum=1.0, maximum=8192.0)
    _socket(group, "Pixels Y", "INPUT", "NodeSocketFloat", default=36.0, minimum=1.0, maximum=8192.0)
    _socket(group, "Rotation", "INPUT", "NodeSocketFloat", default=0.0, minimum=-6.283185307, maximum=6.283185307)
    _socket(group, "Offset X", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Offset Y", "INPUT", "NodeSocketFloat", default=0.0, minimum=-1.0, maximum=1.0)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    offset = _node(group, "ShaderNodeCombineXYZ", "Pixel Grid Offset", -980, 230)
    shifted = _vector_math(group, "ADD", "Offset Pixel Grid", -790, 120, inp.outputs["Vector"], offset.outputs[0])
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Pixel Grid", -590, 120)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    separate = _node(group, "ShaderNodeSeparateXYZ", "Separate Pixel UV", -390, 120)

    x_mul = _math(group, "MULTIPLY", "X Cells", -180, 250, separate.outputs["X"], inp.outputs["Pixels X"])
    x_floor = _math(group, "FLOOR", "X Floor", 0, 250, x_mul.outputs[0])
    x_half = _math(group, "ADD", "X Center", 180, 250, value_1=x_floor.outputs[0], value_2=0.5)
    x_div = _math(group, "DIVIDE", "X Normalize", 360, 250, x_half.outputs[0], inp.outputs["Pixels X"])
    y_mul = _math(group, "MULTIPLY", "Y Cells", -180, -20, separate.outputs["Y"], inp.outputs["Pixels Y"])
    y_floor = _math(group, "FLOOR", "Y Floor", 0, -20, y_mul.outputs[0])
    y_half = _math(group, "ADD", "Y Center", 180, -20, value_1=y_floor.outputs[0], value_2=0.5)
    y_div = _math(group, "DIVIDE", "Y Normalize", 360, -20, y_half.outputs[0], inp.outputs["Pixels Y"])
    combine = _node(group, "ShaderNodeCombineXYZ", "Pixelated UV", 560, 120)
    inverse_angle = _math(group, "MULTIPLY", "Inverse Pixel Rotation", 360, -210, value_1=inp.outputs["Rotation"], value_2=-1.0)
    unrotate = _node(group, "ShaderNodeVectorRotate", "Restore Pixel Grid Rotation", 760, 120)
    unrotate.rotation_type = "Z_AXIS"
    unrotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    subtract_offset = _vector_math(group, "SUBTRACT", "Restore Pixel Grid Offset", 970, 120, unrotate.outputs["Vector"], offset.outputs[0])

    links.new(inp.outputs["Offset X"], offset.inputs["X"])
    links.new(inp.outputs["Offset Y"], offset.inputs["Y"])
    links.new(shifted.outputs[0], rotate.inputs["Vector"])
    links.new(inp.outputs["Rotation"], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], separate.inputs[0])
    links.new(x_div.outputs[0], combine.inputs["X"]); links.new(y_div.outputs[0], combine.inputs["Y"])
    links.new(separate.outputs["Z"], combine.inputs["Z"])
    links.new(combine.outputs[0], unrotate.inputs["Vector"]); links.new(inverse_angle.outputs[0], unrotate.inputs["Angle"])
    links.new(subtract_offset.outputs[0], out.inputs["Vector Out"])
    group["fbp_pixelate_contract_version"] = 2
    return group


def _create_swirl(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector")
    _socket(group, "Center X", "INPUT", "NodeSocketFloat", default=0.5, minimum=-2.0, maximum=3.0)
    _socket(group, "Center Y", "INPUT", "NodeSocketFloat", default=0.5, minimum=-2.0, maximum=3.0)
    _socket(group, "Radius", "INPUT", "NodeSocketFloat", default=0.5, minimum=0.001, maximum=4.0)
    _socket(group, "Angle", "INPUT", "NodeSocketFloat", default=3.141592654, minimum=-25.13274123, maximum=25.13274123)
    _socket(group, "Factor", "INPUT", "NodeSocketFloat", default=1.0, minimum=0.0, maximum=1.0)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group); links = group.links
    center = _uv_center_vector(group, inp, prefix="Swirl", x=-1260, y=80)
    centered = _vector_math(group, "SUBTRACT", "Swirl Centered UV", -1060, 80, inp.outputs["Vector"], center)
    sep = _node(group, "ShaderNodeSeparateXYZ", "Swirl Coordinates", -860, 80)
    x2 = _math(group, "MULTIPLY", "Swirl X Squared", -650, 250, sep.outputs["X"], sep.outputs["X"]); y2 = _math(group, "MULTIPLY", "Swirl Y Squared", -650, 100, sep.outputs["Y"], sep.outputs["Y"])
    r2 = _math(group, "ADD", "Swirl Radius Squared", -470, 180, x2.outputs[0], y2.outputs[0]); radius = _math(group, "SQRT", "Swirl Radius", -290, 180, r2.outputs[0])
    safe_radius = _math(group, "MAXIMUM", "Safe Swirl Radius", -470, -20, value_1=inp.outputs["Radius"], value_2=0.0001)
    normalized = _math(group, "DIVIDE", "Normalized Swirl Radius", -100, 180, radius.outputs[0], safe_radius.outputs[0])
    inv = _math(group, "SUBTRACT", "Swirl Falloff", 80, 180, value_1=1.0, value_2=normalized.outputs[0]); clamp = _math(group, "MAXIMUM", "Clamp Swirl Falloff", 260, 180, value_1=inv.outputs[0], value_2=0.0)
    falloff = _math(group, "MULTIPLY", "Smooth Swirl Falloff", 440, 180, clamp.outputs[0], clamp.outputs[0]); theta = _math(group, "MULTIPLY", "Swirl Angle", 620, 180, falloff.outputs[0], inp.outputs["Angle"])
    cosine = _math(group, "COSINE", "Swirl Cosine", 800, 260, theta.outputs[0]); sine = _math(group, "SINE", "Swirl Sine", 800, 100, theta.outputs[0])
    xcos = _math(group, "MULTIPLY", "Swirl X Cos", 980, 320, sep.outputs["X"], cosine.outputs[0]); ysin = _math(group, "MULTIPLY", "Swirl Y Sin", 980, 210, sep.outputs["Y"], sine.outputs[0]); xr = _math(group, "SUBTRACT", "Swirl X", 1160, 280, xcos.outputs[0], ysin.outputs[0])
    xsin = _math(group, "MULTIPLY", "Swirl X Sin", 980, 80, sep.outputs["X"], sine.outputs[0]); ycos = _math(group, "MULTIPLY", "Swirl Y Cos", 980, -30, sep.outputs["Y"], cosine.outputs[0]); yr = _math(group, "ADD", "Swirl Y", 1160, 30, xsin.outputs[0], ycos.outputs[0])
    combine = _node(group, "ShaderNodeCombineXYZ", "Swirled Coordinates", 1340, 150); warped = _vector_math(group, "ADD", "Swirl Restore Center", 1530, 150, combine.outputs[0], center)
    links.new(centered.outputs[0], sep.inputs[0])
    links.new(xr.outputs[0], combine.inputs["X"]); links.new(yr.outputs[0], combine.inputs["Y"])
    result = _uv_mix(group, inp.outputs["Vector"], warped.outputs[0], inp.outputs["Factor"], prefix="Swirl", x=1720, y=150)
    links.new(result, out.inputs["Vector Out"])
    return group


def _create_bulge_pinch(name):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Radius",.5,.001,4),("Strength",.5,-2,2),("Factor",1,0,1)):
        _socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector","INPUT","NodeSocketVector"); _socket(group,"Vector Out","OUTPUT","NodeSocketVector")
    inp,out=_group_io(group); links=group.links; center=_uv_center_vector(group,inp,prefix="Bulge",x=-1100,y=80)
    centered=_vector_math(group,"SUBTRACT","Bulge Centered UV",-900,80, inp.outputs["Vector"], center); length=_vector_math(group,"LENGTH","Bulge Radius",-700,80, centered.outputs[0])
    safe=_math(group,"MAXIMUM","Safe Bulge Radius",-700,-100,value_1=inp.outputs["Radius"],value_2=.0001); norm=_math(group,"DIVIDE","Bulge Normalized Radius",-500,80, length.outputs["Value"], safe.outputs[0])
    inv=_math(group,"SUBTRACT","Bulge Falloff",-320,80,value_1=1,value_2=norm.outputs[0]); clamp=_math(group,"MAXIMUM","Clamp Bulge Falloff",-140,80,value_1=inv.outputs[0],value_2=0)
    smooth=_math(group,"MULTIPLY","Smooth Bulge Falloff",40,80, clamp.outputs[0], clamp.outputs[0]); amount=_math(group,"MULTIPLY","Bulge Amount",220,80, smooth.outputs[0], inp.outputs["Strength"])
    scale=_math(group,"SUBTRACT","Bulge Scale",400,80,value_1=1,value_2=amount.outputs[0]); safe_scale=_math(group,"MAXIMUM","Safe Bulge Scale",580,80,value_1=scale.outputs[0],value_2=.001)
    scaled=_vector_math(group,"SCALE","Scale Bulge UV",760,80, centered.outputs[0]); warped=_vector_math(group,"ADD","Restore Bulge Center",950,80, scaled.outputs[0], center)
    links.new(safe_scale.outputs[0],_input(scaled,"Scale",3))
    result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Bulge Pinch",x=1140,y=80); links.new(result,out.inputs["Vector Out"]); return group


def _create_lens_warp(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Distortion",0,-4,4),("Zoom",1,.01,8),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector","INPUT","NodeSocketVector");_socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;center=_uv_center_vector(group,inp,prefix="Lens",x=-1050,y=80)
    centered=_vector_math(group,"SUBTRACT","Lens Centered UV",-850,80, inp.outputs["Vector"], center);sep=_node(group,"ShaderNodeSeparateXYZ","Lens Coordinates",-650,80)
    x2=_math(group,"MULTIPLY","Lens X Squared",-450,190, sep.outputs["X"], sep.outputs["X"]);y2=_math(group,"MULTIPLY","Lens Y Squared",-450,40, sep.outputs["Y"], sep.outputs["Y"]);r2=_math(group,"ADD","Lens Radius Squared",-270,120, x2.outputs[0], y2.outputs[0])
    distort=_math(group,"MULTIPLY","Lens Distortion Amount",-90,120, r2.outputs[0], inp.outputs["Distortion"]);scale=_math(group,"ADD","Lens Radial Scale",90,120,value_1=1,value_2=distort.outputs[0]);safezoom=_math(group,"MAXIMUM","Safe Lens Zoom",90,-40,value_1=inp.outputs["Zoom"],value_2=.001);finalscale=_math(group,"DIVIDE","Lens Scale and Zoom",270,120, scale.outputs[0], safezoom.outputs[0])
    scaled=_vector_math(group,"SCALE","Warp Lens UV",460,120, centered.outputs[0]);warped=_vector_math(group,"ADD","Restore Lens Center",650,120, scaled.outputs[0], center)
    links.new(centered.outputs[0],sep.inputs[0]); links.new(finalscale.outputs[0],_input(scaled,"Scale",3))
    result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Lens Warp",x=840,y=120);links.new(result,out.inputs["Vector Out"]);return group


def _create_wave_warp(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Amplitude",.025,-1,1),("Frequency",6,.01,256),("Phase",0,-1000,1000),("Speed",1,-20,20),("Angle",0,-6.283185307,6.283185307),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links
    centered=_vector_math(group,"SUBTRACT","Wave Centered UV",-1000,80, inp.outputs["Vector"]);centered.inputs[1].default_value=(.5,.5,0);rotate=_node(group,"ShaderNodeVectorRotate","Wave Direction",-800,80);rotate.rotation_type="Z_AXIS";sep=_node(group,"ShaderNodeSeparateXYZ","Wave Coordinates",-600,80)
    freq=_math(group,"MULTIPLY","Wave Frequency",-400,180, sep.outputs["X"], inp.outputs["Frequency"]);tau=_math(group,"MULTIPLY","Wave Tau",-220,180,value_1=freq.outputs[0],value_2=6.283185307);phase=_math(group,"ADD","Wave Phase",-40,180, tau.outputs[0], inp.outputs["Phase"]);sine=_math(group,"SINE","Wave Sine",140,180, phase.outputs[0]);amp=_math(group,"MULTIPLY","Wave Amplitude",320,180, sine.outputs[0], inp.outputs["Amplitude"]);yadd=_math(group,"ADD","Wave Y",500,40, sep.outputs["Y"], amp.outputs[0]);comb=_node(group,"ShaderNodeCombineXYZ","Wave Coordinates Out",680,80);inv=_math(group,"MULTIPLY","Inverse Wave Angle",500,-180,value_1=inp.outputs["Angle"],value_2=-1);unrotate=_node(group,"ShaderNodeVectorRotate","Restore Wave Direction",880,80);unrotate.rotation_type="Z_AXIS";restore=_vector_math(group,"ADD","Restore Wave Center",1080,80, unrotate.outputs["Vector"]);restore.inputs[1].default_value=(.5,.5,0)
    links.new(centered.outputs[0],rotate.inputs["Vector"]); links.new(inp.outputs["Angle"],rotate.inputs["Angle"]); links.new(rotate.outputs["Vector"],sep.inputs[0]); links.new(sep.outputs["X"],comb.inputs["X"]); links.new(yadd.outputs[0],comb.inputs["Y"]); links.new(sep.outputs["Z"],comb.inputs["Z"]); links.new(comb.outputs[0],unrotate.inputs["Vector"]); links.new(inv.outputs[0],unrotate.inputs["Angle"]); result=_uv_mix(group,inp.outputs["Vector"],restore.outputs[0],inp.outputs["Factor"],prefix="Wave Warp",x=1270,y=80); links.new(result,out.inputs["Vector Out"]); return group


def _create_ripple_distortion(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Amplitude",.02,-1,1),("Frequency",12,.01,512),("Phase",0,-1000,1000),("Speed",1,-20,20),("Radius",.75,.001,4),("Falloff",1,.05,8),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;center=_uv_center_vector(group,inp,prefix="Ripple",x=-1250,y=100);centered=_vector_math(group,"SUBTRACT","Ripple Centered UV",-1050,100, inp.outputs["Vector"], center);length=_vector_math(group,"LENGTH","Ripple Radius",-850,180, centered.outputs[0]);normal=_vector_math(group,"NORMALIZE","Ripple Direction",-850,20, centered.outputs[0])
    freq=_math(group,"MULTIPLY","Ripple Frequency",-650,220, length.outputs["Value"], inp.outputs["Frequency"]);tau=_math(group,"MULTIPLY","Ripple Tau",-470,220,value_1=freq.outputs[0],value_2=6.283185307);phase=_math(group,"ADD","Ripple Phase",-290,220, tau.outputs[0], inp.outputs["Phase"]);sine=_math(group,"SINE","Ripple Sine",-110,220, phase.outputs[0]);wave=_math(group,"MULTIPLY","Ripple Amplitude",70,220, sine.outputs[0], inp.outputs["Amplitude"])
    safe_radius=_math(group,"MAXIMUM","Safe Ripple Radius",-650,-100,value_1=inp.outputs["Radius"],value_2=.0001);normr=_math(group,"DIVIDE","Normalized Ripple Radius",-470,-100, length.outputs["Value"], safe_radius.outputs[0]);inv=_math(group,"SUBTRACT","Ripple Falloff",-290,-100,value_1=1,value_2=normr.outputs[0]);clamp=_math(group,"MAXIMUM","Clamp Ripple Falloff",-110,-100,value_1=inv.outputs[0],value_2=0);power=_math(group,"POWER","Ripple Falloff Power",70,-100, clamp.outputs[0], inp.outputs["Falloff"]);disp=_math(group,"MULTIPLY","Ripple Displacement",250,120, wave.outputs[0], power.outputs[0])
    offset=_vector_math(group,"SCALE","Ripple Offset",440,120, normal.outputs[0]);warpedc=_vector_math(group,"ADD","Ripple Warped Centered",630,120, centered.outputs[0], offset.outputs[0]);warped=_vector_math(group,"ADD","Restore Ripple Center",820,120, warpedc.outputs[0], center)
    links.new(disp.outputs[0],_input(offset,"Scale",3)); result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Ripple Distortion",x=1010,y=120); links.new(result,out.inputs["Vector Out"]); return group


def _create_kaleidoscope(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Center X",.5,-2,3),("Center Y",.5,-2,3),("Segments",6,1,64),("Rotation",0,-6.283185307,6.283185307),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;center=_uv_center_vector(group,inp,prefix="Kaleidoscope",x=-1250,y=100);centered=_vector_math(group,"SUBTRACT","Kaleidoscope Centered UV",-1050,100, inp.outputs["Vector"], center);sep=_node(group,"ShaderNodeSeparateXYZ","Kaleidoscope Coordinates",-850,100)
    x2=_math(group,"MULTIPLY","Kaleidoscope X2",-650,250, sep.outputs["X"], sep.outputs["X"]);y2=_math(group,"MULTIPLY","Kaleidoscope Y2",-650,100, sep.outputs["Y"], sep.outputs["Y"]);r2=_math(group,"ADD","Kaleidoscope R2",-470,180, x2.outputs[0], y2.outputs[0]);radius=_math(group,"SQRT","Kaleidoscope Radius",-290,180, r2.outputs[0]);angle=_math(group,"ARCTAN2","Kaleidoscope Angle",-470,-20, sep.outputs["Y"], sep.outputs["X"]);rot=_math(group,"ADD","Kaleidoscope Rotation",-290,-20, angle.outputs[0], inp.outputs["Rotation"]);safe=_math(group,"MAXIMUM","Kaleidoscope Segments",-290,-180,value_1=inp.outputs["Segments"],value_2=1);sector=_math(group,"DIVIDE","Kaleidoscope Sector",-110,-100,value_1=6.283185307,value_2=safe.outputs[0]);mod=_math(group,"MODULO","Kaleidoscope Modulo",70,-20, rot.outputs[0], sector.outputs[0]);half=_math(group,"MULTIPLY","Kaleidoscope Half Sector",70,-150,value_1=sector.outputs[0],value_2=.5);centerangle=_math(group,"SUBTRACT","Kaleidoscope Center Angle",250,-20, mod.outputs[0], half.outputs[0]);fold=_math(group,"ABSOLUTE","Kaleidoscope Fold",430,-20, centerangle.outputs[0]);unrot=_math(group,"SUBTRACT","Kaleidoscope Unrotate",610,-20, fold.outputs[0], inp.outputs["Rotation"]);cos=_math(group,"COSINE","Kaleidoscope Cos",790,80, unrot.outputs[0]);sin=_math(group,"SINE","Kaleidoscope Sin",790,-80, unrot.outputs[0]);x=_math(group,"MULTIPLY","Kaleidoscope X",970,80, cos.outputs[0], radius.outputs[0]);y=_math(group,"MULTIPLY","Kaleidoscope Y",970,-80, sin.outputs[0], radius.outputs[0]);comb=_node(group,"ShaderNodeCombineXYZ","Kaleidoscope Folded UV",1150,20);warped=_vector_math(group,"ADD","Restore Kaleidoscope Center",1340,20, comb.outputs[0], center)
    links.new(centered.outputs[0],sep.inputs[0]); links.new(x.outputs[0],comb.inputs["X"]); links.new(y.outputs[0],comb.inputs["Y"]); result=_uv_mix(group,inp.outputs["Vector"],warped.outputs[0],inp.outputs["Factor"],prefix="Kaleidoscope",x=1530,y=20); links.new(result,out.inputs["Vector Out"]); return group


def _create_hex_pixelate(name):
    group=bpy.data.node_groups.new(name,"ShaderNodeTree");_socket(group,"Vector","INPUT","NodeSocketVector")
    for n,d,mi,ma in (("Cells X",48,1,8192),("Cells Y",32,1,8192),("Rotation",0,-6.283185307,6.283185307),("Factor",1,0,1)):_socket(group,n,"INPUT","NodeSocketFloat",default=d,minimum=mi,maximum=ma)
    _socket(group,"Vector Out","OUTPUT","NodeSocketVector");inp,out=_group_io(group);links=group.links;rotate=_node(group,"ShaderNodeVectorRotate","Rotate Hex Grid",-1050,100);rotate.rotation_type="Z_AXIS";rotate.inputs["Center"].default_value=(.5,.5,0);sep=_node(group,"ShaderNodeSeparateXYZ","Hex Grid Coordinates",-850,100)
    ys=_math(group,"MULTIPLY","Hex Row Scale",-650,-20, sep.outputs["Y"], inp.outputs["Cells Y"]);yf=_math(group,"FLOOR","Hex Row",-470,-20, ys.outputs[0]);parity=_math(group,"MODULO","Hex Row Parity",-290,-20,value_1=yf.outputs[0],value_2=2);stagger=_math(group,"MULTIPLY","Hex Row Stagger",-110,-20,value_1=parity.outputs[0],value_2=.5)
    xs=_math(group,"MULTIPLY","Hex Column Scale",-650,220, sep.outputs["X"], inp.outputs["Cells X"]);xshift=_math(group,"SUBTRACT","Hex Staggered Column",70,220, xs.outputs[0], stagger.outputs[0]);xf=_math(group,"FLOOR","Hex Column",250,220, xshift.outputs[0]);xhalf=_math(group,"ADD","Hex Column Center",430,220,value_1=xf.outputs[0],value_2=.5);xstagger=_math(group,"ADD","Hex Stagger Restore",610,220, xhalf.outputs[0], stagger.outputs[0]);xn=_math(group,"DIVIDE","Hex X Normalize",790,220, xstagger.outputs[0], inp.outputs["Cells X"])
    yhalf=_math(group,"ADD","Hex Row Center",-110,-140,value_1=yf.outputs[0],value_2=.5);yn=_math(group,"DIVIDE","Hex Y Normalize",70,-140, yhalf.outputs[0], inp.outputs["Cells Y"]);comb=_node(group,"ShaderNodeCombineXYZ","Hex Sample UV",970,80);inv=_math(group,"MULTIPLY","Inverse Hex Rotation",790,-120,value_1=inp.outputs["Rotation"],value_2=-1);unrotate=_node(group,"ShaderNodeVectorRotate","Restore Hex Rotation",1160,80);unrotate.rotation_type="Z_AXIS";unrotate.inputs["Center"].default_value=(.5,.5,0)
    links.new(inp.outputs["Vector"],rotate.inputs["Vector"]); links.new(inp.outputs["Rotation"],rotate.inputs["Angle"]); links.new(rotate.outputs["Vector"],sep.inputs[0]); links.new(xn.outputs[0],comb.inputs["X"]); links.new(yn.outputs[0],comb.inputs["Y"]); links.new(comb.outputs[0],unrotate.inputs["Vector"]); links.new(inv.outputs[0],unrotate.inputs["Angle"]); result=_uv_mix(group,inp.outputs["Vector"],unrotate.outputs["Vector"],inp.outputs["Factor"],prefix="Hex Pixelate",x=1350,y=80); links.new(result,out.inputs["Vector Out"]); return group


def _create_mosaic_jitter(name):
    """Rotatable block sampling with stable per-cell random offsets."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector")
    for socket_name, default, minimum, maximum in (
        ("Cells X", 32, 1, 8192), ("Cells Y", 18, 1, 8192),
        ("Rotation", 0.0, -6.283185307, 6.283185307),
        ("Jitter", 0.6, 0, 4), ("Offset X", 0.0, -2, 2),
        ("Offset Y", 0.0, -2, 2), ("Seed", 0, -100000, 100000),
        ("Factor", 1, 0, 1),
    ):
        _socket(group, socket_name, "INPUT", "NodeSocketFloat", default=default, minimum=minimum, maximum=maximum)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    offset = _node(group, "ShaderNodeCombineXYZ", "Mosaic Grid Offset", -1540, 120)
    shifted = _vector_math(group, "ADD", "Offset Mosaic Grid", -1360, 120, inp.outputs["Vector"], offset.outputs[0])
    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Mosaic Grid", -1160, 120)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    coordinates = _node(group, "ShaderNodeSeparateXYZ", "Mosaic Coordinates", -960, 120)
    links.new(inp.outputs["Offset X"], offset.inputs["X"])
    links.new(inp.outputs["Offset Y"], offset.inputs["Y"])
    links.new(shifted.outputs[0], rotate.inputs["Vector"])
    links.new(inp.outputs["Rotation"], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], coordinates.inputs[0])

    xs = _math(group, "MULTIPLY", "Mosaic X Cells", -760, 250, coordinates.outputs["X"], inp.outputs["Cells X"])
    xf = _math(group, "FLOOR", "Mosaic X Cell", -580, 250, xs.outputs[0])
    xh = _math(group, "ADD", "Mosaic X Center", -400, 250, value_1=xf.outputs[0], value_2=0.5)
    xn = _math(group, "DIVIDE", "Mosaic X Normalize", -220, 250, xh.outputs[0], inp.outputs["Cells X"])
    ys = _math(group, "MULTIPLY", "Mosaic Y Cells", -760, 0, coordinates.outputs["Y"], inp.outputs["Cells Y"])
    yf = _math(group, "FLOOR", "Mosaic Y Cell", -580, 0, ys.outputs[0])
    yh = _math(group, "ADD", "Mosaic Y Center", -400, 0, value_1=yf.outputs[0], value_2=0.5)
    yn = _math(group, "DIVIDE", "Mosaic Y Normalize", -220, 0, yh.outputs[0], inp.outputs["Cells Y"])
    cell = _node(group, "ShaderNodeCombineXYZ", "Mosaic Cell ID", -220, -230)
    noise = _node(group, "ShaderNodeTexWhiteNoise", "Mosaic Random", 0, -190)
    try:
        noise.noise_dimensions = '3D'
    except (AttributeError, TypeError, ValueError):
        pass
    split = _node(group, "ShaderNodeSeparateColor", "Mosaic Random Channels", 200, -190)
    try:
        split.mode = 'RGB'
    except (AttributeError, TypeError, ValueError):
        pass
    rx = _math(group, "SUBTRACT", "Mosaic Random X", 400, -90, value_1=split.outputs[0], value_2=0.5)
    ry = _math(group, "SUBTRACT", "Mosaic Random Y", 400, -230, value_1=split.outputs[1], value_2=0.5)
    jx = _math(group, "MULTIPLY", "Mosaic Jitter X", 580, -90, rx.outputs[0], inp.outputs["Jitter"])
    jy = _math(group, "MULTIPLY", "Mosaic Jitter Y", 580, -230, ry.outputs[0], inp.outputs["Jitter"])
    jxcell = _math(group, "DIVIDE", "Mosaic X Cell Size", 760, -90, jx.outputs[0], inp.outputs["Cells X"])
    jycell = _math(group, "DIVIDE", "Mosaic Y Cell Size", 760, -230, jy.outputs[0], inp.outputs["Cells Y"])
    xo = _math(group, "ADD", "Mosaic Sample X", 940, 180, xn.outputs[0], jxcell.outputs[0])
    yo = _math(group, "ADD", "Mosaic Sample Y", 940, 0, yn.outputs[0], jycell.outputs[0])
    sample = _node(group, "ShaderNodeCombineXYZ", "Mosaic Rotated Sample UV", 1120, 100)
    inverse_angle = _math(group, "MULTIPLY", "Inverse Mosaic Rotation", 940, -330, value_1=inp.outputs["Rotation"], value_2=-1.0)
    unrotate = _node(group, "ShaderNodeVectorRotate", "Restore Mosaic Rotation", 1320, 100)
    unrotate.rotation_type = "Z_AXIS"
    unrotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    restore_offset = _vector_math(group, "SUBTRACT", "Restore Mosaic Grid Offset", 1520, 100, unrotate.outputs["Vector"], offset.outputs[0])

    links.new(xf.outputs[0], cell.inputs["X"]); links.new(yf.outputs[0], cell.inputs["Y"]); links.new(inp.outputs["Seed"], cell.inputs["Z"])
    links.new(cell.outputs[0], noise.inputs["Vector"]); links.new(noise.outputs["Color"], split.inputs[0])
    links.new(xo.outputs[0], sample.inputs["X"]); links.new(yo.outputs[0], sample.inputs["Y"])
    links.new(sample.outputs[0], unrotate.inputs["Vector"]); links.new(inverse_angle.outputs[0], unrotate.inputs["Angle"])
    result = _uv_mix(group, inp.outputs["Vector"], restore_offset.outputs[0], inp.outputs["Factor"], prefix="Mosaic Jitter", x=1710, y=100)
    links.new(result, out.inputs["Vector Out"])
    group["fbp_mosaic_jitter_version"] = 2
    return group


def _create_slice_shift(name):
    """Figma-inspired angled band shift with stable per-slice randomness."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    _socket(group, "Vector", "INPUT", "NodeSocketVector")
    for socket_name, default, minimum, maximum in (
        ("Angle", 0.0, -6.283185307, 6.283185307),
        ("Bands", 18.0, 1.0, 512.0),
        ("Shift", 0.08, -2.0, 2.0),
        ("Random", 0.0, 0.0, 2.0),
        ("Seed", 0.0, -100000.0, 100000.0),
        ("Factor", 1.0, 0.0, 1.0),
    ):
        _socket(group, socket_name, "INPUT", "NodeSocketFloat", default=default, minimum=minimum, maximum=maximum)
    _socket(group, "Vector Out", "OUTPUT", "NodeSocketVector")
    inp, out = _group_io(group)
    links = group.links

    rotate = _node(group, "ShaderNodeVectorRotate", "Rotate Slice Space", -1180, 120)
    rotate.rotation_type = "Z_AXIS"
    rotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)
    sep = _node(group, "ShaderNodeSeparateXYZ", "Slice Coordinates", -980, 120)
    band_scaled = _math(group, "MULTIPLY", "Slice Band Scale", -760, -20, sep.outputs["Y"], inp.outputs["Bands"])
    band_index = _math(group, "FLOOR", "Slice Band Index", -560, -20, band_scaled.outputs[0])
    seed_vector = _node(group, "ShaderNodeCombineXYZ", "Slice Seed Vector", -360, -120)
    noise = _node(group, "ShaderNodeTexWhiteNoise", "Slice Band Noise", -160, -120)
    try:
        noise.noise_dimensions = '3D'
    except (AttributeError, TypeError, ValueError):
        pass
    random_center = _math(group, "SUBTRACT", "Centered Slice Random", 60, -120, value_1=noise.outputs["Value"], value_2=0.5)
    random_amount = _math(group, "MULTIPLY", "Slice Random Amount", 260, -120, random_center.outputs[0], inp.outputs["Random"])
    shift_total = _math(group, "ADD", "Slice Shift Total", 460, 120, value_2=random_amount.outputs[0])
    shifted_x = _math(group, "ADD", "Shifted Slice X", 660, 180, sep.outputs["X"], shift_total.outputs[0])
    shifted = _node(group, "ShaderNodeCombineXYZ", "Shifted Slice UV", 860, 120)
    inv_angle = _math(group, "MULTIPLY", "Inverse Slice Angle", 660, -80, value_1=inp.outputs["Angle"], value_2=-1.0)
    unrotate = _node(group, "ShaderNodeVectorRotate", "Restore Slice Space", 1060, 120)
    unrotate.rotation_type = "Z_AXIS"
    unrotate.inputs["Center"].default_value = (0.5, 0.5, 0.0)

    links.new(inp.outputs["Vector"], rotate.inputs["Vector"])
    links.new(inp.outputs["Angle"], rotate.inputs["Angle"])
    links.new(rotate.outputs["Vector"], sep.inputs[0])
    links.new(band_index.outputs[0], seed_vector.inputs["X"])
    links.new(inp.outputs["Seed"], seed_vector.inputs["Y"])
    links.new(seed_vector.outputs[0], noise.inputs["Vector"])
    # Neighbouring bands move in opposite directions, so Bands cuts the image
    # into visible slices even with Random at zero. Before contract 2 every
    # band moved by the same Shift, which only slid the whole image sideways.
    band_parity = _math(group, "FLOORED_MODULO", "Slice Band Parity", -360, 40, value_1=band_index.outputs[0], value_2=2.0)
    band_sign = _math(group, "MULTIPLY_ADD", "Slice Band Direction", -160, 40, band_parity.outputs[0])
    band_sign.inputs[1].default_value = -2.0
    band_sign.inputs[2].default_value = 1.0
    signed_shift = _math(group, "MULTIPLY", "Signed Slice Shift", 60, 60, inp.outputs["Shift"], band_sign.outputs[0])
    links.new(signed_shift.outputs[0], shift_total.inputs[0])
    links.new(shifted_x.outputs[0], shifted.inputs["X"])
    links.new(sep.outputs["Y"], shifted.inputs["Y"])
    links.new(sep.outputs["Z"], shifted.inputs["Z"])
    links.new(shifted.outputs[0], unrotate.inputs["Vector"])
    links.new(inv_angle.outputs[0], unrotate.inputs["Angle"])
    result = _uv_mix(group, inp.outputs["Vector"], unrotate.outputs["Vector"], inp.outputs["Factor"], prefix="Slice Shift", x=1260, y=120)
    links.new(result, out.inputs["Vector Out"])
    group["fbp_effect_contract_version"] = 2
    return group
