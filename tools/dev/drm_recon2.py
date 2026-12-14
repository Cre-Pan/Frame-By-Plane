import sys,struct,collections
sys.path.insert(0,__import__("os").path.dirname(__file__))
import drm_vk2 as vk2, lz4.block
import numpy as np
from PIL import Image

TILE=266256
def stream_at(d,p):
    """Decode a tile stream; a tile may continue in a following value after `bv4$`."""
    cur=b''
    while True:
        while d[p:p+4]==b'bv41':
            dec,enc=struct.unpack('<II',d[p+4:p+12]); cur+=lz4.block.decompress(d[p+12:p+12+enc],uncompressed_size=dec,dict=cur[-65536:]); p+=12+enc
        if len(cur)>=TILE or d[p:p+4]!=b'bv4$': return cur
        nxt=d.find(b'bv41',p+4,p+12)
        if nxt<0: return cur
        p=nxt

def morton_decode(c):
    x=y=0
    for i in range(32):
        x|=((c>>(2*i))&1)<<i; y|=((c>>(2*i+1))&1)<<i
    return x,y

def scene_pages(d,H):
    """Newest page per header whose in-page tree holds c-type keys."""
    best=None
    for off,h in H.items():
        kv={}; vk2.walk(d,h['seg'],h['seg']+h['f'][0]*0x80,kv)
        if any(k[0]==0xc7 for k in kv):
            if best is None or h['seq']>best[0]['seq']: best=(h,kv)
    return best

def load(path):
    d=vk2.load(path); H=vk2.headers(d)
    data=vk2.read_all(d,H)
    tiles={}
    for k,(s,v) in data.items():
        if k[0]==0xcf and k[7]==0x7f:
            oid=int.from_bytes(k[1:7],'big'); tiles[oid]=s+v+1
    h,scene=scene_pages(d,H)
    return d,H,data,tiles,h,scene

def cells(d,scene,obj=None):
    out=[]
    for k,(s,v) in scene.items():
        if k[0]!=0xc7 or k[7]!=0x6f: continue
        if obj and k[1:7]!=obj: continue
        val=d[s+v-3:s+v+29]
        if not(val[2:6]==b'\0\0\0\0' and val[6]==0xf0): continue
        ref=struct.unpack_from('<H',val,0)[0]
        raw=int.from_bytes(k[9:16],'big')
        out.append(dict(obj=k[1:7].hex(),tree=k[8],level=raw>>52,idx=(raw&((1<<52)-1))>>4,ref=ref,bbox=tuple(val[27:31])))
    return out
