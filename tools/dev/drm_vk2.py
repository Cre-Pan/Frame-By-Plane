"""Valkyrie (.drm) B-tree reader, second attempt.

Findings encoded here:
- 128-byte blocks; trailer u16: top 4 bits = shared prefix length,
  low 12 bits = 4*n (leaf) or 4*n+1 (internal).
- Values are stored right-aligned before the trailer in REVERSE key order.
- Leaf values are byte offsets inside the 64 KB segment (value starts 2 bytes earlier).
- Internal values are child pointers in 64-byte units inside the same segment.
- Superblock records (u32 logical segment, u32 header block); the node header's
  first u16 field is the root block of that version.
"""
import struct

SEG = 0x10000
BLK = 0x80


def load(path):
    with open(path, 'rb') as fh:
        return fh.read()


def parse_block(d, off):
    blk = d[off:off + BLK]
    if len(blk) < BLK:
        return None
    t = struct.unpack_from('<H', blk, BLK - 2)[0]
    plen = t >> 12
    low = t & 0xfff
    internal = (low & 3) == 1
    if (low & 3) not in (0, 1):
        return None
    n = low >> 2
    if n == 0:
        return None
    slen = 16 - plen
    vstart = BLK - 2 - plen - 2 * n
    if vstart < 0 or n * slen > vstart:
        return None
    prefix = blk[BLK - 2 - plen:BLK - 2]
    keys = [prefix + blk[i * slen:(i + 1) * slen] for i in range(n)]
    vals = list(struct.unpack_from('<%dH' % n, blk, vstart))[::-1]
    return internal, list(zip(keys, vals))


def headers(d):
    out = {}
    for off in range(0, len(d), BLK):
        if d[off:off + 8] == b'Valkyrie' and off not in (0, 0x1000):
            seq = struct.unpack_from('<I', d, off + 8)[0]
            f = struct.unpack_from('<10H', d, off + 0x14)
            out[off] = dict(off=off, seq=seq, f=f, seg=off & ~(SEG - 1), blk=(off & (SEG - 1)) // BLK)
    return out


def superblock_trees(d):
    """Return list of (logical_seg, header_block, minkey, maxkey) found in the newest superblock."""
    trees = []
    best = None
    for sb in (0, 0x1000):
        gen = struct.unpack_from('<I', d, sb + 0x24)[0]
        if best is None or gen > best[0]:
            best = (gen, sb)
    sb = best[1]
    for rec in range(sb + 0x48, sb + 0x130, 4):
        pass
    # records observed at sb+0x50 and sb+0xb0: u32 seg, u32 blk, 16B min, 16B max
    for pos in (0x50, 0xb0):
        seg_l, blk = struct.unpack_from('<II', d, sb + pos)
        trees.append((seg_l, blk, d[sb + pos + 8:sb + pos + 24], d[sb + pos + 24:sb + pos + 40]))
    return trees


def resolve_root(d, hdrs, header_block):
    """Pick the newest header at this block number across physical segments."""
    cands = [h for h in hdrs.values() if h['blk'] == header_block]
    if not cands:
        return None
    return max(cands, key=lambda h: h['seq'])


def walk(d, seg, block_off, out, depth=0, seen=None):
    seen = seen if seen is not None else set()
    if block_off in seen or depth > 12:
        return
    seen.add(block_off)
    r = parse_block(d, block_off)
    if not r:
        return
    internal, kv = r
    if internal:
        for k, v in kv:
            walk(d, seg, seg + v * 0x40, out, depth + 1, seen)
    else:
        for k, v in kv:
            out[k] = (seg, v)


def read_tree(d, hdrs, header_block):
    h = resolve_root(d, hdrs, header_block)
    if not h:
        return {}, None
    out = {}
    walk(d, h['seg'], h['seg'] + h['f'][0] * BLK, out)
    return out, h


def value(d, seg, v, n=40):
    return d[seg + v - 2:seg + v - 2 + n]


def _is_ptr(d, hdrs_by_blk, raw):
    if len(raw) < 8:
        return False
    seg_l, blk, flag = struct.unpack_from('<IHH', raw, 0)
    return seg_l < 4096 and flag in (0, 0xffff) and blk in hdrs_by_blk


def read_all(d, hdrs=None, trace=None):
    """Walk every page reachable from the superblock; return {key: (seg, voff)}."""
    hdrs = hdrs or headers(d)
    by_blk = {}
    for h in hdrs.values():
        by_blk.setdefault(h['blk'], []).append(h)
    result = {}
    visited = set()

    def page(header_block, depth):
        cands = by_blk.get(header_block)
        if not cands or depth > 8:
            return
        h = max(cands, key=lambda x: x['seq'])
        if h['off'] in visited:
            return
        visited.add(h['off'])
        kv = {}
        walk(d, h['seg'], h['seg'] + h['f'][0] * BLK, kv)
        raws = {k: d[s + v - 2:s + v + 6] for k, (s, v) in kv.items()}
        index_page = kv and all(_is_ptr(d, by_blk, r) for r in raws.values())
        if trace is not None:
            trace.append((depth, hex(h['off']), h['seq'], len(kv), index_page))
        if index_page:
            for k, r in raws.items():
                page(struct.unpack_from('<IHH', r, 0)[1], depth + 1)
        else:
            result.update(kv)

    for seg_l, blk, mn, mx in superblock_trees(d):
        page(blk, 0)
    return result
