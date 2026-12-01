"""Build every built-in effect node group and dump a canonical JSON description.

Usage: blender -b --factory-startup --python tools/dev/dump_builtin_effect_groups.py -- out.json

Run it before and after a change to builtin_effects.py and compare the two files:
identical output means the generated node groups are unchanged.
"""
import sys, json, importlib, math
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parents[2]))
out_path = sys.argv[sys.argv.index('--')+1]
import bpy
pkg = importlib.import_module('frame_by_plane')
be = importlib.import_module('frame_by_plane.builtin_effects')
reg = importlib.import_module('frame_by_plane.effects_registry')
from pathlib import Path
asset_dir = Path(__file__).resolve().parents[2] / 'frame_by_plane' / 'assets'
for g in list(bpy.data.node_groups): bpy.data.node_groups.remove(g)

def val(v):
    try:
        if isinstance(v,(int,float,bool,str)) or v is None:
            return round(v,6) if isinstance(v,float) else v
        if hasattr(v,'__len__') and not isinstance(v,str):
            return [val(x) for x in v]
    except Exception: pass
    if isinstance(v, bpy.types.ID): return 'ID:'+v.name
    return repr(type(v).__name__)
SKIP={'rna_type','location','location_absolute','dimensions','width','height','select','inputs','outputs','internal_links','interface','parent','is_active_output','type','bl_idname','show_options','show_preview','show_texture','mute','hide','name','label','color','use_custom_color','bl_label','bl_description','bl_icon','bl_static_type','bl_width_default','bl_width_min','bl_width_max','bl_height_default','bl_height_min','bl_height_max','warning_propagation','color_tag'}
def node_props(n):
    d={}
    for p in n.bl_rna.properties:
        k=p.identifier
        if k in SKIP or p.is_readonly and p.type!='POINTER': continue
        try: v=getattr(n,k)
        except Exception: continue
        if p.type=='POINTER':
            if k=='node_tree': d[k]=getattr(v,'name',None)
            elif k=='image': d[k]=getattr(v,'name',None)
            elif k=='color_ramp' and v is not None:
                d[k]={'interp':v.interpolation,'mode':v.color_mode,'els':[(round(e.position,6),val(e.color)) for e in v.elements]}
            elif k=='mapping' and v is not None:
                d[k]=[[ (round(pt.location[0],6),round(pt.location[1],6),pt.handle_type) for pt in c.points] for c in v.curves]
            continue
        d[k]=val(v)
    return d
def sock(s):
    d={'id':s.identifier,'name':s.name,'type':s.bl_idname,'hide':s.hide}
    if hasattr(s,'default_value'): d['dv']=val(s.default_value)
    return d
def dump(g):
    nodes={}
    for n in g.nodes:
        nodes[n.name]={'type':n.bl_idname,'label':n.label,'loc':[round(n.location[0],3),round(n.location[1],3)],
          'parent':n.parent.name if n.parent else None,'mute':n.mute,'hide':n.hide,
          'props':node_props(n),'in':[sock(s) for s in n.inputs if not s.is_linked or True],'out':[s.identifier for s in n.outputs]}
    links=sorted([n for n in ((l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier,l.is_muted) for l in g.links)])
    iface=[]
    for it in g.interface.items_tree:
        d={'type':it.item_type,'name':it.name}
        if it.item_type=='SOCKET':
            d.update(io=it.in_out,st=it.socket_type)
            for k in ('default_value','min_value','max_value','subtype','hide_value','description'):
                if hasattr(it,k): d[k]=val(getattr(it,k))
        iface.append(d)
    props={k:val(g[k]) for k in g.keys()}
    return {'nodes':nodes,'links':links,'iface':iface,'idprops':props}
res={}
for eid in sorted(be.BUILTIN_EFFECT_IDS):
    definition=reg.fbp_effect_definition(eid) or {}
    try:
        grp=be.create_builtin_effect_group(eid, definition, asset_dir)
        res[eid]={'group':getattr(grp,'name',None)}
    except Exception as e:
        res[eid]={'error':repr(e)}
groups={g.name:dump(g) for g in bpy.data.node_groups}
json.dump({'effects':res,'groups':groups},open(out_path,'w'),indent=0,sort_keys=True,default=str)
print('DUMPED',len(groups))
