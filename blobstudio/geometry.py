"""2D loop helpers and STL loading/slicing (numpy only)."""
import struct

import numpy as np


# ---------- loops ----------

def signed_area(loop):
    x, y = loop[:, 0], loop[:, 1]
    return 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)


def clean_loop(loop, min_step=0.05):
    """Drop repeated points; make counter-clockwise."""
    loop = np.asarray(loop, float)
    keep = [0]
    for i in range(1, len(loop)):
        if np.hypot(*(loop[i] - loop[keep[-1]])) >= min_step:
            keep.append(i)
    loop = loop[keep]
    if len(loop) > 2 and np.hypot(*(loop[0] - loop[-1])) < min_step:
        loop = loop[:-1]
    if len(loop) >= 3 and signed_area(loop) < 0:
        loop = loop[::-1]
    return loop


def start_at_angle(loop, center, angle=0.0):
    """Rotate the point order so the loop starts nearest `angle` around `center`.
    Keeps blob positions lined up from layer to layer (for staggering)."""
    d = loop - center
    a = np.arctan2(d[:, 1], d[:, 0])
    diff = np.abs((a - angle + np.pi) % (2 * np.pi) - np.pi)
    # prefer the outermost point among those near the angle
    score = diff - 1e-3 * np.hypot(d[:, 0], d[:, 1])
    return np.roll(loop, -int(np.argmin(score)), axis=0)


def loop_length(loop):
    seg = np.diff(np.vstack([loop, loop[:1]]), axis=0)
    return float(np.sum(np.hypot(seg[:, 0], seg[:, 1])))


def resample_loop(loop, spacing, phase=0.0):
    """Evenly spaced points along a closed loop. `phase` (0..1) shifts the
    points by that fraction of one spacing."""
    closed = np.vstack([loop, loop[:1]])
    seg = np.hypot(*np.diff(closed, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(seg)])
    total = cum[-1]
    if total <= 0:
        return np.empty((0, 2))
    n = max(int(round(total / spacing)), 3)
    s = (np.arange(n) + phase) * total / n
    x = np.interp(s, cum, closed[:, 0])
    y = np.interp(s, cum, closed[:, 1])
    return np.column_stack([x, y])


def inside(points, loops):
    """Even-odd point-in-polygon over several loops (holes work)."""
    px, py = points[:, 0:1], points[:, 1:2]
    result = np.zeros(len(points), bool)
    for loop in loops:
        x1, y1 = loop[:, 0], loop[:, 1]
        x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
        cond = (y1 > py) != (y2 > py)
        with np.errstate(divide="ignore", invalid="ignore"):
            xc = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
        crossings = np.sum(cond & (px < xc), axis=1)
        result ^= (crossings % 2).astype(bool)
    return result


def distance_to_loops(points, loops):
    best = np.full(len(points), np.inf)
    for loop in loops:
        a = loop
        b = np.roll(loop, -1, axis=0)
        ab = b - a
        ab2 = np.maximum(np.sum(ab * ab, axis=1), 1e-12)
        for start in range(0, len(points), 2000):  # chunk to bound memory
            p = points[start:start + 2000, None, :]
            t = np.clip(np.sum((p - a) * ab, axis=2) / ab2, 0, 1)
            proj = a + t[..., None] * ab
            d = np.min(np.hypot(*(p - proj).transpose(2, 0, 1)), axis=1)
            best[start:start + 2000] = np.minimum(best[start:start + 2000], d)
    return best


def hex_fill(loops, spacing, dmin, dmax=np.inf, shift=0.0):
    """Hexagonal grid of points inside the loops, between dmin and dmax mm
    from the edge, ordered back-and-forth row by row."""
    if not loops:
        return np.empty((0, 2))
    allp = np.vstack(loops)
    (x0, y0), (x1, y1) = allp.min(0), allp.max(0)
    dy = spacing * np.sqrt(3) / 2
    rows = []
    for k, y in enumerate(np.arange(y0 + dy / 2, y1, dy)):
        off = (spacing / 2 if k % 2 else 0) + shift * spacing
        xs = np.arange(x0 + off, x1 + spacing, spacing)
        pts = np.column_stack([xs, np.full_like(xs, y)])
        pts = pts[inside(pts, loops)]
        if len(pts):
            d = distance_to_loops(pts, loops)
            pts = pts[(d >= dmin) & (d <= dmax)]
        if len(pts):
            rows.append(pts if len(rows) % 2 == 0 else pts[::-1])
    return np.vstack(rows) if rows else np.empty((0, 2))


# ---------- STL ----------

def load_stl(path):
    """Triangles as an (n, 3, 3) float array. Reads binary and ASCII STL."""
    data = open(path, "rb").read()
    if len(data) >= 84:
        count = struct.unpack("<I", data[80:84])[0]
        if 84 + count * 50 == len(data):
            rec = np.frombuffer(data, dtype=np.dtype([
                ("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                count=count, offset=84)
            return rec["v"].astype(float)
    text = data.decode("utf-8", errors="ignore")
    verts = [list(map(float, line.split()[1:4]))
             for line in text.splitlines() if line.strip().startswith("vertex")]
    if not verts or len(verts) % 3:
        raise ValueError("not a readable STL file")
    return np.array(verts, float).reshape(-1, 3, 3)


def slice_mesh(tris, z):
    """Closed outline loops where the plane at height z cuts the mesh."""
    v = tris[:, :, 2] - z
    v = np.where(np.abs(v) < 1e-7, 1e-7, v)  # nudge vertices off the plane
    pos = v > 0
    cnt = pos.sum(1)
    m = (cnt == 1) | (cnt == 2)
    T, V, P = tris[m], v[m], pos[m]
    if not len(T):
        return []
    pts, cross = [], []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        c = P[:, i] != P[:, j]
        with np.errstate(divide="ignore", invalid="ignore"):
            f = V[:, i] / (V[:, i] - V[:, j])
            p = T[:, i, :2] + (T[:, j, :2] - T[:, i, :2]) * f[:, None]
        pts.append(p)
        cross.append(c)
    pts = np.stack(pts, 1)          # (n, 3, 2)
    cross = np.stack(cross, 1)      # (n, 3)
    order = np.argsort(~cross, axis=1, kind="stable")[:, :2]
    seg = np.take_along_axis(pts, order[:, :, None], axis=1)  # (n, 2, 2)
    return _chain(seg)


def _chain(seg, tol=1e-4):
    keys = np.round(seg / tol).astype(np.int64)
    ends = {}
    for i in range(len(seg)):
        for e in (0, 1):
            ends.setdefault((keys[i, e, 0], keys[i, e, 1]), []).append((i, e))
    used = np.zeros(len(seg), bool)
    loops = []
    for s in range(len(seg)):
        if used[s]:
            continue
        used[s] = True
        loop = [seg[s, 0], seg[s, 1]]
        start = tuple(keys[s, 0])
        cur = tuple(keys[s, 1])
        while cur != start:
            nxt = next(((i, e) for i, e in ends.get(cur, ()) if not used[i]), None)
            if nxt is None:
                break  # open outline (mesh not watertight): keep what we have
            i, e = nxt
            used[i] = True
            loop.append(seg[i, 1 - e])
            cur = tuple(keys[i, 1 - e])
        if len(loop) >= 4:
            loops.append(np.array(loop[:-1] if cur == start else loop))
    return loops
