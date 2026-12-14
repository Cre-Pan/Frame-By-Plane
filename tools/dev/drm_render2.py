import sys,struct,hashlib,re
sys.path.insert(0,__import__("os").path.dirname(__file__)); import drm_recon2 as recon2
import numpy as np
from PIL import Image
def build(path):
    d,H,data,tiles,h,scene=recon2.load(path)
    cs=recon2.cells(d,scene)
    ref2hash={}
    for k,(s,v) in data.items():
        if k[0]==0x90 and k[15]==1:
            val=d[s+v-2:s+v+6]
            if val[0]==0x0e: ref2hash[struct.unpack_from('<I',val,1)[0]]=k[1:13]
    byhash={}
    for m in re.finditer(rb'bv41',d):
        try: s=recon2.stream_at(d,m.start())
        except Exception: continue
        if len(s)==266256: byhash.setdefault(hashlib.sha256(s).digest()[:12],s)
    return cs,ref2hash,byhash
def tile_img(raw):
    a=np.frombuffer(raw,np.uint8).reshape(258,258,4)[::-1][1:257,1:257].astype(np.float32)
    al=a[...,3:4]; rgb=np.where(al>0,a[...,:3]*255/np.maximum(al,1),0)
    return np.concatenate([rgb,al],-1).clip(0,255).astype(np.uint8)
def render(cs,ref2hash,byhash,tree,level,out,flipx=False,flipy=False):
    sel=[c for c in cs if c['tree']==tree and c['level']==level]
    pts=[(recon2.morton_decode(c['idx']),c) for c in sel]
    xs=[p[0][0] for p in pts]; ys=[p[0][1] for p in pts]
    W=max(xs)-min(xs)+1; Hh=max(ys)-min(ys)+1
    img=np.zeros((Hh*256,W*256,4),np.uint8); miss=0
    for (x,y),c in pts:
        hsh=ref2hash.get(c['ref']); raw=byhash.get(hsh) if hsh else None
        if raw is None: miss+=1; continue
        gx=(max(xs)-x) if flipx else x-min(xs)
        gy=(y-min(ys)) if flipy else (max(ys)-y)   # gy = row from top
        img[gy*256:(gy+1)*256,gx*256:(gx+1)*256]=tile_img(raw)
    bg=Image.new('RGBA',(img.shape[1],img.shape[0]),(255,255,255,255))
    bg.alpha_composite(Image.fromarray(img,'RGBA'))
    bg.convert('RGB').resize((img.shape[1]//4,img.shape[0]//4)).save(out)
    return len(sel),miss,(W,Hh)
