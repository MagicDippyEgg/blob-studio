"""Turn settings into a list of blobs, layer by layer."""
from dataclasses import dataclass, field

import numpy as np

from . import geometry as geo
from .mathexpr import compile_expr, ExprError
from .settings import PRINTERS, complete, easy_expr

SHAPE_VARS = ["theta", "t", "z", "n", "R", "H"]
SIZE_VARS = SHAPE_VARS + ["rnd"]


class PlanError(ValueError):
    pass


@dataclass
class Layer:
    xy: np.ndarray            # (k, 2) blob centres, in print order
    mult: np.ndarray          # (k,) plastic multiplier per blob
    fill: np.ndarray          # (k,) True for floor/fill blobs
    unsupported: np.ndarray   # (k,) True if nothing below it


@dataclass
class Plan:
    settings: dict
    layers: list
    center: tuple
    blob_volume: float        # mm³ of a multiplier-1 blob
    warnings: list = field(default_factory=list)

    @property
    def count(self):
        return sum(len(L.xy) for L in self.layers)

    @property
    def height(self):
        return len(self.layers) * self.settings["layer_h"]

    def all_points(self):
        """(N, 3) blob centres (z = middle of the layer), plus per-blob arrays."""
        h = self.settings["layer_h"]
        pts, mult, fill, uns, layer = [], [], [], [], []
        for n, L in enumerate(self.layers):
            k = len(L.xy)
            pts.append(np.column_stack([L.xy, np.full(k, (n + 0.5) * h)]))
            mult.append(L.mult)
            fill.append(L.fill)
            uns.append(L.unsupported)
            layer.append(np.full(k, n))
        if not pts:
            e = np.empty(0)
            return np.empty((0, 3)), e, e.astype(bool), e.astype(bool), e.astype(int)
        return (np.vstack(pts), np.concatenate(mult), np.concatenate(fill),
                np.concatenate(uns), np.concatenate(layer))

    def stats(self):
        s = self.settings
        vol = sum(float(np.sum(L.mult)) for L in self.layers) * self.blob_volume
        grams = vol / 1000 * s["density"]
        metres = vol / (np.pi * (s["filament_d"] / 2) ** 2) / 1000
        pts = np.vstack([L.xy for L in self.layers]) if self.count else np.zeros((1, 2))
        size = pts.max(0) - pts.min(0) + s["width"]
        return dict(blobs=self.count, layers=len(self.layers), grams=grams,
                    metres=metres, size=(size[0], size[1], self.height),
                    unsupported=sum(int(L.unsupported.sum()) for L in self.layers))


def _expr(text, names, what):
    try:
        return compile_expr(text, names)
    except ExprError as err:
        raise PlanError(f"{what}: {err}") from None


def _math_loops(s, center, nlayers, text):
    f = _expr(text, SHAPE_VARS, "Radius formula")
    theta = np.linspace(0, 2 * np.pi, 720, endpoint=False)
    out, clipped = [], False
    for n in range(nlayers):
        t = n / max(nlayers - 1, 1)
        try:
            r = np.broadcast_to(f(theta=theta, t=t, z=n * s["layer_h"], n=n,
                                  R=s["R"], H=s["height"]), theta.shape).astype(float)
        except ExprError as err:
            raise PlanError(f"Radius formula: {err}") from None
        if not np.all(np.isfinite(r)):
            raise PlanError(f"Radius formula gives an invalid number at layer {n + 1}")
        if np.any(r < s["width"] / 2):
            clipped = True
            r = np.maximum(r, s["width"] / 2)
        a = theta + np.radians(s["twist"]) * n
        loop = np.column_stack([center[0] + r * np.cos(a), center[1] + r * np.sin(a)])
        out.append([geo.clean_loop(loop)])
    warn = ["Radius formula went below half a blob width somewhere; those spots were "
            "pushed out to fit."] if clipped else []
    return out, warn


def _stl_loops(s, center, cache={}):
    path = s["stl_path"]
    if not path:
        raise PlanError("Choose an STL file (Shape tab).")
    key = (path,)
    try:
        import os
        key = (path, os.path.getmtime(path))
    except OSError:
        raise PlanError(f"Can't open STL file: {path}") from None
    if key not in cache:
        cache.clear()
        try:
            cache[key] = geo.load_stl(path)
        except (OSError, ValueError) as err:
            raise PlanError(f"Can't read STL: {err}") from None
    tris = cache[key] * (s["stl_scale"] / 100)
    if s["stl_rotate"]:
        a = np.radians(s["stl_rotate"])
        c, si = np.cos(a), np.sin(a)
        x, y = tris[..., 0].copy(), tris[..., 1].copy()
        tris = tris.copy()
        tris[..., 0], tris[..., 1] = c * x - si * y, si * x + c * y
    lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
    mid = (lo[:2] + hi[:2]) / 2
    tris = tris - np.array([mid[0] - center[0], mid[1] - center[1], lo[2]])
    height = hi[2] - lo[2]
    h = s["layer_h"]
    nlayers = int(round(height / h))
    if nlayers < 1:
        raise PlanError("STL is thinner than one layer; scale it up.")
    out, warn = [], []
    for n in range(nlayers):
        z = min((n + 0.5) * h, height - 1e-3)
        loops = [geo.clean_loop(L) for L in geo.slice_mesh(tris, z)]
        loops = [L for L in loops if len(L) >= 3 and geo.loop_length(L) >= s["spacing"]]
        if s["twist"]:
            a = np.radians(s["twist"]) * n
            c, si = np.cos(a), np.sin(a)
            d = [L - center for L in loops]
            loops = [np.column_stack([c * D[:, 0] - si * D[:, 1],
                                      si * D[:, 0] + c * D[:, 1]]) + center for D in d]
        out.append(loops)
    if not any(out):
        raise PlanError("The STL didn't produce any outlines; is it a closed solid?")
    return out, warn


def build_plan(settings):
    s = complete(settings)
    pr = PRINTERS[s["printer"]]
    center = (pr.bed[0] / 2 + s["offset_x"], pr.bed[1] / 2 + s["offset_y"])
    h, w, sp = s["layer_h"], s["width"], s["spacing"]
    if s["source"] == "stl":
        layer_loops, warnings = _stl_loops(s, center)
    else:
        nlayers = max(int(round(s["height"] / h)), 1)
        text = easy_expr(s) if s["source"] == "easy" else s["r_expr"]
        layer_loops, warnings = _math_loops(s, center, nlayers, text)
    nl = len(layer_loops)
    size_f = _expr(s["size_expr"], SIZE_VARS, "Blob size formula")
    rng = np.random.default_rng(int(s["seed"]))
    blob_volume = s["fill_frac"] * np.pi / 4 * w * w * h
    layers, prev, prev_loops, prev_solid = [], None, [], False
    for n, loops in enumerate(layer_loops):
        phase = 0.5 * (n % 2) if s["stagger"] else 0.0
        shell = [geo.resample_loop(geo.start_at_angle(L, center), sp, phase) for L in loops]
        shell = np.vstack(shell) if shell else np.empty((0, 2))
        # the fill grid turns with the twist so inner blobs stay stacked
        ang = np.radians(s["twist"]) * n
        rot = lambda P, a: (P - center) @ np.array([[np.cos(a), np.sin(a)],
                                                    [-np.sin(a), np.cos(a)]]) + center
        local = [rot(L, -ang) for L in loops]
        if n < s["floor_layers"] or s["fill"] == "solid":
            inner = rot(geo.hex_fill(local, sp, 0.7 * sp, shift=phase), ang)
        elif s["fill"] == "rings":
            inner = rot(geo.hex_fill(local, sp, 0.7 * sp, (s["rings"] + 0.7) * sp,
                                     shift=phase), ang)
        else:
            inner = np.empty((0, 2))
        xy = np.vstack([inner, shell])
        is_fill = np.concatenate([np.ones(len(inner), bool), np.zeros(len(shell), bool)])
        if s["pos_jitter"] > 0 and len(xy):
            xy = xy + rng.normal(0, s["pos_jitter"] / 2, xy.shape).clip(-1, 1) * s["pos_jitter"]
        k = len(xy)
        d = xy - center
        theta = np.mod(np.arctan2(d[:, 1], d[:, 0]), 2 * np.pi)
        t = n / max(nl - 1, 1)
        try:
            m = np.broadcast_to(size_f(theta=theta, t=t, z=n * h, n=n, R=s["R"],
                                       H=nl * h, rnd=rng.random(k)), (k,)).astype(float)
        except ExprError as err:
            raise PlanError(f"Blob size formula: {err}") from None
        if not np.all(np.isfinite(m)):
            raise PlanError("Blob size formula gives an invalid number")
        if s["size_jitter"]:
            m = m * (1 + s["size_jitter"] / 100 * rng.uniform(-1, 1, k))
        m = np.clip(m, 0.1, 4.0)
        if prev is None or not len(prev) or not k:
            uns = np.zeros(k, bool) if n == 0 else np.ones(k, bool)
        else:
            # How far each blob hangs out past the layer below: distance to the
            # wall line the blobs below sit on (so it doesn't matter whether a blob
            # lands on one blob or between two), or to the nearest fill blob.
            dist = np.min(np.hypot(*(xy[:, None, :] - prev[None, :, :]).transpose(2, 0, 1)),
                          axis=1) if k * len(prev) < 4e6 else _nearest(xy, prev)
            if prev_loops:
                dist = np.minimum(dist, geo.distance_to_loops(xy, prev_loops))
            uns = dist > s["max_step"] / 100 * w
            if prev_solid and prev_loops and uns.any():
                # anything above a filled area of the layer below rests on it
                on_fill = geo.inside(xy, prev_loops)
                if prev_solid != "solid":  # inner rings: only the band near the wall
                    on_fill &= geo.distance_to_loops(xy, prev_loops) <= prev_solid
                uns &= ~on_fill
        layers.append(Layer(xy, m, is_fill, uns))
        prev, prev_loops = xy, loops
        prev_solid = ("solid" if n < s["floor_layers"] or s["fill"] == "solid"
                      else (s["rings"] + 0.7) * sp if s["fill"] == "rings" else False)
    plan = Plan(s, layers, center, blob_volume, warnings)
    if not plan.count:
        raise PlanError("No blobs: the shape is too small for this blob spacing.")
    _check_fits(plan, pr)
    return plan


def _nearest(a, b):
    out = np.empty(len(a))
    for i in range(0, len(a), 500):
        chunk = a[i:i + 500]
        out[i:i + 500] = np.min(np.hypot(*(chunk[:, None] - b[None]).transpose(2, 0, 1)), 1)
    return out


def _check_fits(plan, pr):
    s = plan.settings
    pts = np.vstack([L.xy for L in plan.layers])
    r = s["width"] / 2
    if (pts.min() - r < 0 or pts[:, 0].max() + r > pr.bed[0]
            or pts[:, 1].max() + r > pr.bed[1]):
        plan.warnings.append(f"Part of the print is off the {pr.name} bed. "
                             "Make it smaller or use Move X/Y.")
    top = plan.height + s["tip"] + s["hop"]
    if top > pr.max_z:
        plan.warnings.append(f"Too tall for the {pr.name} ({plan.height:.0f} mm; "
                             f"max about {pr.max_z - s['tip'] - s['hop']:.0f} mm).")
    st = plan.stats()
    if st["unsupported"]:
        plan.warnings.append(f"{st['unsupported']} blobs have nothing under them "
                             "(red in the preview). Gentler overhangs print better.")
