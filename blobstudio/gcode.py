"""G-code for a Plan: the blob moves, printer start/end code, Bambu .gcode.3mf
packing, a time estimate and a safety check."""
import hashlib
import io
import math
import re
import zipfile
from importlib import resources

from .settings import PRINTERS


# ---------- blob moves ----------

def blob_body(plan, bambu=False):
    """G-code lines for all blobs, and estimated seconds. bambu=True adds the
    layer and progress codes Bambu printers show on their screen and app."""
    s = plan.settings
    h, rise = s["layer_h"], s["layer_h"] * s["rise"] / 100
    fil_area = math.pi * (s["filament_d"] / 2) ** 2
    e_unit = plan.blob_volume / fil_area
    zf = s["z_speed"] * 60
    rf = s["retract_speed"] * 60
    tf = s["travel"] * 60
    ret, tip = s["retract"], s["tip"]
    tip_share = s["tip_frac"] / 100 if tip > 0 else 0.0
    g = ["; ---- Blob Studio ----", "G90", "M83", "M107",
         f"G1 Z{h + tip + s['hop'] + 3:.2f} F{zf:.0f}"]
    secs, last, marks = 0.0, None, []
    nl = len(plan.layers)
    for n, L in enumerate(plan.layers):
        if bambu:
            g += ["; CHANGE_LAYER", f"; Z_HEIGHT: {(n + 1) * h:.3f}", f"; LAYER_HEIGHT: {h:.3f}",
                  f"; layer num/total_layer_count: {n + 1}/{nl}", "; update layer progress",
                  f"M73 L{n + 1}", f"M991 S0 P{n} ;notify layer change"]
            marks.append((len(g), secs))  # progress line goes here, filled in below
        else:
            g.append(f"; layer {n + 1}/{nl}")
        if n + 1 == s["fan_layer"]:
            g.append(f"M106 S{round(255 * s['fan'] / 100)}")
        top = (n + 1) * h
        safe = top + tip + s["hop"]
        for (x, y), m in zip(L.xy, L.mult):
            e = e_unit * m
            body_e = e * (1 - tip_share)
            t_ext = plan.blob_volume * m * (1 - tip_share) / s["flow"]
            g.append(f"G1 X{x:.3f} Y{y:.3f} F{tf:.0f}")
            g.append(f"G1 Z{top - rise:.3f} F{zf:.0f}")
            if ret:
                g.append(f"G1 E{ret:.3f} F{rf:.0f}")
            if rise > 0:
                g.append(f"G1 Z{top:.3f} E{body_e:.4f} F{max(rise / t_ext * 60, 1):.2f}")
            else:
                g.append(f"G1 E{body_e:.4f} F{max(body_e / t_ext * 60, 1):.2f}")
            if tip_share:
                t_tip = plan.blob_volume * m * tip_share / s["flow"]
                g.append(f"G1 Z{top + tip:.3f} E{e * tip_share:.4f} "
                         f"F{max(tip / t_tip * 60, 1):.2f}")
            if ret:
                g.append(f"G1 E-{ret:.3f} F{rf:.0f}")
            if s["dwell"]:
                g.append(f"G4 P{int(s['dwell'])}")
            g.append(f"G1 Z{safe:.3f} F{zf:.0f}")
            travel = math.hypot(x - last[0], y - last[1]) if last else 0
            secs += (travel / s["travel"] + 0.15 + (safe - top + rise) * 2 / s["z_speed"]
                     + plan.blob_volume * m / s["flow"] + s["dwell"] / 1000
                     + (2 * ret / s["retract_speed"] if ret else 0))
            last = (x, y)
    g.append("M107")
    for i, done in reversed(marks):  # percent done and minutes left, per layer
        g.insert(i, f"M73 P{int(100 * done / max(secs, 1))} R{math.ceil((secs - done) / 60)}")
    return g, secs


# ---------- Creality Enders (Marlin) ----------

def marlin_file(plan):
    s = plan.settings
    pr = PRINTERS[s["printer"]]
    body, secs = blob_body(plan)
    ret = s["retract"]
    start = [
        f"; Blob Studio - {pr.name}",
        "G21", "G90", "M83", "M220 S100", "M221 S100",
        f"M140 S{s['bed_temp']}", "M104 S150", f"M190 S{s['bed_temp']}",
        "G28", "M420 S1 ; use saved bed mesh",
        "G1 Z10 F600", f"M109 S{s['nozzle_temp']}",
        "G92 E0", "G1 X5 Y20 F6000", "G1 Z0.3 F600",
        "G1 Y120 E10 F1200 ; purge", "G1 X5.5 F3000", "G1 Y20 E10 F1200",
        f"G1 E-{ret:.2f} F2400", "G1 Z5 F600",
    ]
    top = plan.height + s["tip"]
    end = [f"G1 Z{min(top + 20, pr.max_z):.2f} F600", f"G1 X5 Y{pr.bed[1] - 10} F6000",
           "M107", "M104 S0", "M140 S0", "M84 X Y E"]
    return "\n".join(start + body + end) + "\n", secs + 240


# ---------- Bambu (A1, A1 mini, X2D): reuse a sliced file's start/end code ----------

def read_template(printer, path=""):
    """(gcode text, 3mf bytes or None) from a user file or the bundled one."""
    if path:
        data = open(path, "rb").read()
        name = path
    else:
        name = PRINTERS[printer].template
        data = resources.files("blobstudio.templates").joinpath(name).read_bytes()
    if name.lower().endswith(".3mf"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            plates = sorted(n for n in z.namelist()
                            if re.fullmatch(r"Metadata/plate_\d+\.gcode", n))
            if not plates:
                raise ValueError("this .3mf has no sliced G-code; export a *sliced* plate")
            return z.read(plates[0]).decode("utf-8", "replace"), data
    return data.decode("utf-8", "replace"), None


def bambu_gcode(plan, template_text):
    s = plan.settings
    pr = PRINTERS[s["printer"]]
    lines = template_text.splitlines()
    if not any("printer_model = Bambu Lab" in l for l in lines[:2000]):
        raise ValueError("template isn't a Bambu Lab sliced file")
    model = next((l.split("=", 1)[1].strip() for l in lines[:2000]
                  if l.startswith("; printer_model =")), "")
    if model and model.lower() != pr.name.lower():
        raise ValueError(f"template was sliced for {model}, not {pr.name}")
    try:
        a = lines.index("; CHANGE_LAYER") - 1
        ends = ([i for i, l in enumerate(lines) if l.startswith("M981 S0")]
                or [i for i, l in enumerate(lines) if l.startswith("; filament end gcode")])
        b = ends[-1]
        assert b > a
    except (ValueError, IndexError, AssertionError):
        raise ValueError("can't find where the template's print starts and ends") from None

    body, secs = blob_body(plan, bambu=True)
    top = plan.height + s["tip"]
    # Bed levelling only covers the template's first layer: widen it to ours.
    import numpy as np
    first = plan.layers[0].xy
    lo = np.maximum(first.min(0) - s["width"] / 2 - 2, 0)
    hi = np.minimum(first.max(0) + s["width"] / 2 + 2, pr.bed)
    head = lines[:a + 1]
    for i, line in enumerate(head):
        head[i] = re.sub(r"^(\s*G29 A\d?) X[-\d.]+ Y[-\d.]+ I[-\d.]+ J[-\d.]+",
                         lambda m: f"{m.group(1)} X{lo[0]:.2f} Y{lo[1]:.2f} "
                                   f"I{hi[0] - lo[0]:.2f} J{hi[1] - lo[1]:.2f}", line)
    # The header tells the printer the layer count, height and time: use ours.
    h_m = divmod(int(secs + 600) // 60, 60)
    hdr_fix = {
        r"; total layer number: .*": f"; total layer number: {len(plan.layers)}",
        r"; max_z_height: .*": f"; max_z_height: {top:.2f}",
        r"; model printing time: .*": f"; model printing time: {int(secs) // 3600}h "
                                      f"{int(secs) % 3600 // 60}m; total estimated time: "
                                      f"{h_m[0]}h {h_m[1]}m",
    }
    for i, line in enumerate(head[:80]):
        for pat, rep in hdr_fix.items():
            if re.fullmatch(pat, line):
                head[i] = rep
    for i, line in enumerate(head):  # start code's time left was the template's
        head[i] = re.sub(r"^(\s*M73 P)\d+ R\d+", lambda m: m.group(1) + "0 R" + str(math.ceil(
            (secs + 600) / 60)), line)
    if s["bambu_temp_override"]:
        body.insert(1, f"M109 S{s['nozzle_temp']} ; Blob Studio temperature")
    # Template end code was written for its own print height: lift its Z moves
    # so they clear the blobs.
    hdr = [float(m.group(1)) for l in lines[:60] if (m := re.match(r"; max_z_height: ([\d.]+)", l))]
    zs = hdr or [float(m.group(1)) for l in lines[a:b] if (m := re.match(r"G[01] .*Z(-?[\d.]+)", l))]
    shift = max(0.0, top + s["hop"] - min(zs or [0.0]))
    end, absolute = [], True
    for line in lines[b:]:
        code = line.split(";")[0]
        if re.search(r"\bG91\b", code):
            absolute = False
        if re.search(r"\bG90\b", code):
            absolute = True
        m = re.search(r"^(\s*G[0-3]\b.*Z)(-?[\d.]+)", code)
        if absolute and m and shift:
            z = min(float(m.group(2)) + shift, pr.max_z - 1)
            line = m.group(1) + f"{z:.3f}" + line[m.end():]
        end.append(line)
    out = head + body + [f"G1 Z{top + s['hop']:.2f} F600"] + end
    return "\n".join(out) + "\n", secs + 600


def pack_3mf(template_3mf, gcode_text, secs, plan, png=None):
    """Swap our G-code (and optionally a preview picture) into a sliced 3mf."""
    data = gcode_text.encode()
    md5 = hashlib.md5(data).hexdigest().upper().encode()
    st = plan.stats()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(template_3mf)) as zin, \
            zipfile.ZipFile(out, "w") as zout:
        plates = sorted(n for n in zin.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", n))
        plate = plates[0]
        num = re.search(r"\d+", plate).group()
        for info in zin.infolist():
            d = zin.read(info.filename)
            if info.filename == plate:
                d = data
            elif info.filename == plate + ".md5":
                d = md5
            elif info.filename == "Metadata/slice_info.config":
                t = d.decode()
                t = re.sub(r'(key="prediction" value=")[^"]*', rf"\g<1>{int(secs)}", t)
                t = re.sub(r'(key="weight" value=")[^"]*', rf"\g<1>{st['grams']:.2f}", t)
                t = re.sub(r'used_m="[^"]*"', f'used_m="{st["metres"]:.2f}"', t)
                t = re.sub(r'used_g="[^"]*"', f'used_g="{st["grams"]:.2f}"', t)
                d = t.encode()
            elif png and info.filename in (f"Metadata/plate_{num}.png",
                                           f"Metadata/plate_{num}_small.png",
                                           f"Metadata/plate_no_light_{num}.png"):
                d = png
            zout.writestr(info, d, compress_type=info.compress_type)
    return out.getvalue()


# ---------- whole export ----------

def export(plan, png=None):
    """Returns (filename extension, bytes, seconds, problems)."""
    s = plan.settings
    pr = PRINTERS[s["printer"]]
    if pr.kind == "marlin":
        text, secs = marlin_file(plan)
        ext, blob = ".gcode", None
    else:
        tmpl, blob = read_template(s["printer"], s["template"])
        text, secs = bambu_gcode(plan, tmpl)
        ext = ".gcode.3mf" if blob else ".gcode"
    problems = verify(text, plan)
    data = pack_3mf(blob, text, secs, plan, png) if blob else text.encode()
    return ext, data, secs, problems


def estimate_seconds(plan):
    return blob_body(plan)[1] + (240 if PRINTERS[plan.settings["printer"]].kind == "marlin" else 600)


def verify(text, plan):
    """Check the blob section: every sideways move happens above the blobs
    already printed, and nothing leaves the bed."""
    s = plan.settings
    pr = PRINTERS[s["printer"]]
    problems = []
    pos = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    top, absolute, in_body, done = 0.0, True, False, False
    for i, line in enumerate(text.splitlines(), 1):
        if line.startswith("; ---- Blob Studio"):
            in_body = True
        code = line.split(";")[0].strip()
        if "G91" in code:
            absolute = False
        if "G90" in code:
            absolute = True
        if in_body and code == "M107" and top > 0:
            done = True
        if not re.match(r"G[01]\b", code) or not absolute:
            continue
        new = dict(pos)
        for k, v in re.findall(r"([XYZE])(-?[\d.]+)", code):
            if k in new:
                new[k] = float(v)
        moved = (new["X"], new["Y"]) != (pos["X"], pos["Y"])
        e = re.search(r"E(-?[\d.]+)", code)
        if in_body and not done:
            ev = float(e.group(1)) if e else 0.0
            if ev > 0 and ("Z" in code or abs(ev - s["retract"]) > 1e-6):
                top = max(top, new["Z"])
            if moved and top and new["Z"] < top + 0.5:
                problems.append(f"line {i}: sideways move only {new['Z'] - top:.2f} mm "
                                "above the print")
            if moved and not (0 <= new["X"] <= pr.bed[0] and 0 <= new["Y"] <= pr.bed[1]):
                problems.append(f"line {i}: move off the bed ({new['X']:.1f}, {new['Y']:.1f})")
        elif done and top and moved and new["Z"] < top + 0.5:
            problems.append(f"line {i}: end code moves sideways at Z{new['Z']:.2f}, "
                            f"below the top of the print ({top:.2f})")
        if new["Z"] > pr.max_z + 0.01:
            problems.append(f"line {i}: Z{new['Z']:.1f} is above the printer's limit")
        pos = new
        if len(problems) > 20:
            break
    return problems
