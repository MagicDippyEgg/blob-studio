"""Headless check: every preset on every printer, plus STL modes."""
import struct, sys, time, tempfile, os
import numpy as np
from blobstudio.planner import build_plan, PlanError
from blobstudio.settings import PRESETS, PRINTERS
from blobstudio import gcode

def write_stl(path, tris):
    with open(path, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(tris)))
        for t in tris:
            f.write(struct.pack("<12fH", 0, 0, 0, *t.reshape(-1), 0))

def torus_knotish(path):
    # twisted hexagonal prism with a hole, 50 mm tall
    k, lay = 6, 25
    tris = []
    def ring(z, r, rot):
        a = np.linspace(0, 2*np.pi, k, endpoint=False) + rot
        return np.column_stack([r*np.cos(a), r*np.sin(a), np.full(k, z)])
    outer = [ring(i*2, 30, i*0.04) for i in range(lay+1)]
    inner = [ring(i*2, 18, i*0.04) for i in range(lay+1)]
    for i in range(lay):
        for j in range(k):
            j2 = (j+1) % k
            for R, flip in ((outer, False), (inner, True)):
                a, b, c, d = R[i][j], R[i][j2], R[i+1][j2], R[i+1][j]
                tris += [(a, b, c), (a, c, d)] if not flip else [(a, c, b), (a, d, c)]
    for R0, R1, z in ((outer[0], inner[0], 0), (outer[-1], inner[-1], 1)):
        for j in range(k):
            j2 = (j+1) % k
            a, b, c, d = R0[j], R0[j2], R1[j2], R1[j]
            tris += [(a, c, b), (a, d, c)] if z == 0 else [(a, b, c), (a, c, d)]
    write_stl(path, np.array(tris, float))

fails = 0
def run(name, s):
    global fails
    t0 = time.time()
    try:
        plan = build_plan(s)
        ext, data, secs, probs = gcode.export(plan)
    except (PlanError, ValueError) as e:
        print(f"FAIL {name}: {e}"); fails += 1; return
    st = plan.stats()
    flag = "OK  " if not probs else "BAD "
    if probs: fails += 1
    print(f"{flag}{name:42s} {st['blobs']:5d} blobs {st['layers']:3d} L "
          f"{st['size'][0]:.0f}x{st['size'][1]:.0f}x{st['size'][2]:.0f} "
          f"{secs/3600:.1f}h {st['grams']:.0f}g {ext} unsup={st['unsupported']} "
          f"warn={len(plan.warnings)} ({time.time()-t0:.1f}s) {probs[:2]}")

for printer in PRINTERS:
    for pname, p in PRESETS.items():
        run(f"{printer}/{pname}", dict(p, printer=printer))
d = tempfile.mkdtemp()
stl = os.path.join(d, "hex_tube.stl"); torus_knotish(stl)
for fill in ("shell", "rings", "solid"):
    for printer in PRINTERS:
        run(f"{printer}/STL {fill}", dict(source="stl", stl_path=stl, fill=fill, rings=2, printer=printer))
run("ender/STL twisted+spikes", dict(source="stl", stl_path=stl, twist=1, tip=1.2, stl_scale=80))
try:
    build_plan(dict(source="math", r_expr="R*(", printer="ender"))
    print("BAD  bad formula was accepted"); fails += 1
except PlanError as e:
    print("OK   bad formula rejected:", e)
print("failures:", fails); sys.exit(1 if fails else 0)
