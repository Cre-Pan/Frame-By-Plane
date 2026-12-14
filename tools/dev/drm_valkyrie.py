"""Experimental Valkyrie (.drm) reader for reverse engineering (dev only).

Parses node headers, 128-byte leaf blocks (keys + u16 value offsets) and
builds a newest-version key map. It does not yet follow the B-tree from the
superblock root, so deleted keys can still appear. See
docs/PROCREATE_DREAMS.md.
"""
import struct
SEG=0x10000; BLK=0x80
def load(p): return open(p,'rb').read()
def node_headers(d):
    out=[]
    for off in range(0,len(d),BLK):
        if d[off:off+8]==b'Valkyrie' and off not in (0,0x1000):
            seq=struct.unpack_from('<I',d,off+8)[0]; f=struct.unpack_from('<10H',d,off+0x14)
            out.append(dict(off=off,seq=seq,f=f,seg=off&~(SEG-1),blk=(off&(SEG-1))//BLK))
    return out
def parse_leaf(d,b):
    """Return (prefix,[(key,u16)]) if block looks like a leaf, else None."""
    blk=d[b:b+BLK]
    for tl in range(1,17):
        # trailer = prefix(tl-? ) ; we read u16 at end
        pass
    t=struct.unpack_from('<H',blk,BLK-2)[0]
    plen=t>>12; n4=t&0xfff
    if n4%4 or n4==0: return None
    n=n4//4; slen=16-plen
    vstart=BLK-2-plen-2*n
    if vstart<0 or n*slen>vstart: return None
    prefix=blk[BLK-2-plen:BLK-2]
    keys=[prefix+blk[i*slen:(i+1)*slen] for i in range(n)]
    vals=list(struct.unpack_from('<%dH'%n,blk,vstart))
    return prefix,list(zip(keys,vals))

def latest_nodes(d):
    """For each segment keep the newest node (highest seq); return list of nodes with block spans."""
    hs=node_headers(d)
    by={}
    for h in hs: by.setdefault(h['seg'],[]).append(h)
    out=[]
    for seg,lst in by.items():
        lst.sort(key=lambda h:h['off'])
        for i,h in enumerate(lst):
            end=lst[i+1]['off'] if i+1<len(lst) else None
            h['end']= end if end else h['seg']+h['f'][2]*BLK
        out.append(max(lst,key=lambda h:h['seq']))
    return sorted(out,key=lambda h:h['off']),hs
def node_entries(d,h):
    ents=[]
    start=h['off']; end=h['seg']+h['f'][2]*BLK
    for b in range(start+BLK,end,BLK):
        r=parse_leaf(d,b)
        if r: ents.append((b,r))
    return ents
def value_at(d,seg,v):
    return seg+v-2

def all_entries(d):
    """key -> (seq, seg, valoff) from the newest node that contains the key."""
    hs=node_headers(d)
    hs.sort(key=lambda h:h['off'])
    best={}
    for i,h in enumerate(hs):
        nxt=[x['off'] for x in hs if x['seg']==h['seg'] and x['off']>h['off']]
        end=min(nxt) if nxt else h['seg']+h['f'][2]*BLK
        for b in range(h['off']+BLK,end,BLK):
            r=parse_leaf(d,b)
            if not r: continue
            for k,v in r[1]:
                if k not in best or best[k][0]<h['seq']:
                    best[k]=(h['seq'],h['seg'],v,b)
    return best
