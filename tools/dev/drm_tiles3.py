"""Tile streams: key cf <id:6> 7f ... <chunk:u16 at 14>; value = framed chunk (u16 len<<1|1, 0x02, data)."""
import sys,struct,lz4.block,hashlib
sys.path.insert(0,__import__('os').path.dirname(__file__)); import drm_vk2 as vk2
TILE=266256
def chunk_map(d,H=None):
    H=H or vk2.headers(d)
    best={}
    for off,h in H.items():
        kv={}; vk2.walk(d,h['seg'],h['seg']+h['f'][0]*0x80,kv)
        for k,(s,v) in kv.items():
            if k[0]==0xcf and k[7]==0x7f:
                if k not in best or h['seq']>best[k][0]: best[k]=(h['seq'],s,v)
    return best
def chunk_bytes(d,s,v):
    """Value = u16 (len-1)<<1|1 then len bytes. Chunk 0 starts with a 0x02 codec tag."""
    a=s+v-2; n=(struct.unpack_from('<H',d,a)[0]>>1)+1
    return d[a+2:a+2+n]
def streams(d):
    cm=chunk_map(d); by={}
    for k,(seq,s,v) in cm.items():
        oid=int.from_bytes(k[1:7],'big'); ci=int.from_bytes(k[8:16],'big')
        by.setdefault(oid,[]).append((ci,chunk_bytes(d,s,v)))
    out={}
    for oid,ch in by.items():
        raw=b''.join(c for _,c in sorted(ch)); p=1 if raw[:1]==b'\x02' else 0; cur=b''
        try:
            while raw[p:p+4]==b'bv41':
                dec,enc=struct.unpack_from('<II',raw,p+4)
                cur+=lz4.block.decompress(raw[p+12:p+12+enc],uncompressed_size=dec,dict=cur[-65536:]); p+=12+enc
        except Exception: pass
        out[oid]=cur
    return out


def all_chunks(d,H=None):
    """Every version of every tile chunk: {oid: {chunk: [(seq, bytes), ...]}} (newest first)."""
    H=H or vk2.headers(d)
    by={}
    for off,h in H.items():
        kv={}; vk2.walk(d,h['seg'],h['seg']+h['f'][0]*0x80,kv)
        for k,(s,v) in kv.items():
            if k[0]==0xcf and k[7]==0x7f:
                oid=int.from_bytes(k[1:7],'big'); ci=int.from_bytes(k[8:16],'big')
                b=chunk_bytes(d,s,v)
                lst=by.setdefault(oid,{}).setdefault(ci,[])
                if all(b!=x for _,x in lst): lst.append((h['seq'],b))
    for o in by.values():
        for l in o.values(): l.sort(key=lambda x:-x[0])
    return by

def decode_raw(raw):
    p=1 if raw[:1]==b'\x02' else 0; cur=b''
    while raw[p:p+4]==b'bv41':
        dec,enc=struct.unpack_from('<II',raw,p+4)
        cur+=lz4.block.decompress(raw[p+12:p+12+enc],uncompressed_size=dec,dict=cur[-65536:]); p+=12+enc
    return cur

def resolve(chunks,target,limit=4096):
    """Pick one version per chunk so the decoded tile matches the target hash prefix."""
    import itertools
    keys=sorted(chunks)
    combos=itertools.product(*[chunks[k] for k in keys])
    for n,combo in enumerate(combos):
        if n>=limit: break
        try: s=decode_raw(b''.join(b for _,b in combo))
        except Exception: continue
        if len(s)==TILE and hashlib.sha256(s).digest()[:len(target)]==target: return s
    return None
