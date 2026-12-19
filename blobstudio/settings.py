"""Every setting the app has, with defaults, limits and help text.

The UI builds its controls from SCHEMA, and the planner reads a plain dict.
"""
import math
from dataclasses import dataclass, field


@dataclass
class Printer:
    name: str
    bed: tuple          # x, y mm
    max_z: float
    kind: str           # "marlin" (own start/end code) or "bambu" (template)
    template: str = ""  # bundled template file name
    # Motion settings that suit this printer better than the general defaults
    # (switched in when the printer is picked, unless you've changed them)
    motion: dict = field(default_factory=dict)


PRINTERS = {
    "ender": Printer("Creality Ender 3 V3 SE", (220, 220), 250, "marlin"),
    # Bowden extruder: needs a longer retraction than the direct-drive printers
    "ender3v2neo": Printer("Creality Ender 3 V2 Neo", (220, 220), 250, "marlin",
                           motion={"retract": 3.0, "retract_speed": 35}),
    "a1": Printer("Bambu Lab A1", (256, 256), 256, "bambu", "a1.gcode.3mf"),
    "a1mini": Printer("Bambu Lab A1 mini", (180, 180), 180, "bambu", "a1mini.gcode.3mf"),
    "x2d": Printer("Bambu Lab X2D", (256, 256), 260, "bambu", "x2d.gcode.3mf"),
}


@dataclass
class Field:
    key: str
    label: str
    kind: str                 # float int bool choice text file color expr
    default: object
    group: str
    lo: float = 0
    hi: float = 0
    step: float = 0
    choices: list = field(default_factory=list)   # (value, label)
    tip: str = ""
    show: object = None       # callable(settings) -> bool
    suffix: str = ""


def _bambu(s):
    return PRINTERS[s["printer"]].kind == "bambu"


SCHEMA = [
    # ---- Printer ----
    Field("printer", "Printer", "choice", "ender", "Printer",
          choices=[(k, p.name) for k, p in PRINTERS.items()]),
    Field("template", "Bambu template", "file", "", "Printer",
          tip="Sliced file for this printer (.gcode or .gcode.3mf) whose start and end "
              "code is reused. Leave empty to use the built-in one. Re-slice it when you "
              "change plate, filament or AMS slot.",
          show=_bambu),
    Field("bambu_temp_override", "Override template temperature", "bool", False, "Printer",
          tip="Off: the temperature comes from the template automatically (whatever the "
              "filament was sliced with). On: set your own nozzle temperature.",
          show=_bambu),
    Field("nozzle_temp", "Nozzle temperature", "int", 210, "Printer", 150, 300, 5,
          suffix=" °C", tip="Ender: always used. Bambu: only used if 'Override template "
                             "temperature' is ticked; otherwise the template's own "
                             "temperature is used automatically.",
          show=lambda s: not _bambu(s) or s["bambu_temp_override"]),
    Field("bed_temp", "Bed temperature", "int", 60, "Printer", 0, 110, 5, suffix=" °C",
          tip="Ender only. Bambu uses the template's plate temperature.",
          show=lambda s: not _bambu(s)),
    Field("fan", "Part fan", "int", 100, "Printer", 0, 100, 5, suffix=" %"),
    Field("fan_layer", "Fan on from layer", "int", 2, "Printer", 1, 50, 1),
    Field("color", "Preview colour", "color", "#e8734a", "Printer"),

    # ---- Shape ----
    Field("source", "Shape from", "choice", "easy", "Shape",
          choices=[("easy", "Shape builder"), ("math", "Maths formula"),
                   ("stl", "STL file")]),
    Field("profile", "Side profile", "profile",
          [[0, 26], [0.4, 34], [0.85, 24], [1, 27]], "Shape",
          tip="Drag the dots to shape the side. Double-click to add a dot, right-click a "
              "dot to remove it.", show=lambda s: s["source"] == "easy"),
    Field("section", "Cross-section", "choice", "round", "Shape",
          choices=[("round", "Round"), ("polygon", "Polygon"), ("star", "Star"),
                   ("flower", "Flower"), ("wavy", "Wavy"), ("gear", "Gear")],
          show=lambda s: s["source"] == "easy"),
    Field("section_n", "Sides / points", "int", 5, "Shape", 3, 40, 1,
          show=lambda s: s["source"] == "easy" and s["section"] != "round"),
    Field("section_depth", "Pattern depth", "float", 12, "Shape", 1, 50, 1, suffix=" %",
          show=lambda s: s["source"] == "easy" and s["section"] not in ("round", "polygon")),
    Field("pattern_spiral", "Pattern spiral", "float", 0, "Shape", -1080, 1080, 15,
          suffix=" °", tip="Turns the pattern this much from bottom to top, so it "
                           "spirals up the sides.",
          show=lambda s: s["source"] == "easy" and s["section"] != "round"),
    Field("ripples", "Ripples up the side", "int", 0, "Shape", 0, 40, 1,
          tip="Bands that bulge in and out going up.",
          show=lambda s: s["source"] == "easy"),
    Field("ripple_depth", "Ripple depth", "float", 5, "Shape", 1, 30, 1, suffix=" %",
          show=lambda s: s["source"] == "easy" and s["ripples"] > 0),
    Field("r_expr", "Radius formula r =", "expr", "profile(t, 0,26, 0.4,34, 0.85,24, 1,27)",
          "Shape", tip="Radius in mm for each angle and height. Click Help for variables "
                       "and examples.", show=lambda s: s["source"] == "math"),
    Field("R", "Radius R", "float", 25.0, "Shape", 3, 120, 0.5, suffix=" mm",
          tip="Available as R in formulas.", show=lambda s: s["source"] == "math"),
    Field("height", "Height", "float", 80.0, "Shape", 1.6, 250, 1, suffix=" mm",
          tip="Available as H in formulas.", show=lambda s: s["source"] != "stl"),
    Field("stl_path", "STL file", "file", "", "Shape", show=lambda s: s["source"] == "stl"),
    Field("stl_scale", "Scale", "float", 100.0, "Shape", 1, 2000, 5, suffix=" %",
          show=lambda s: s["source"] == "stl"),
    Field("stl_rotate", "Rotate", "float", 0.0, "Shape", -180, 180, 15, suffix=" °",
          show=lambda s: s["source"] == "stl"),
    Field("fill", "Fill", "choice", "shell", "Shape",
          choices=[("shell", "Shell (hollow)"), ("rings", "Shell + inner rings"),
                   ("solid", "Solid")]),
    Field("rings", "Inner rings", "int", 1, "Shape", 1, 20, 1,
          show=lambda s: s["fill"] == "rings"),
    Field("floor_layers", "Solid floor layers", "int", 1, "Shape", 0, 20, 1,
          tip="Bottom layers filled with blobs (a base for vases)."),
    Field("twist", "Twist", "float", 0.0, "Shape", -20, 20, 0.25, suffix=" °/layer"),
    Field("offset_x", "Move X", "float", 0.0, "Shape", -120, 120, 1, suffix=" mm"),
    Field("offset_y", "Move Y", "float", 0.0, "Shape", -120, 120, 1, suffix=" mm"),

    # ---- Blobs ----
    Field("layer_h", "Layer height", "float", 1.6, "Blobs", 0.4, 4, 0.1, suffix=" mm",
          tip="Height of one row of blobs."),
    Field("width", "Blob width", "float", 3.0, "Blobs", 0.8, 8, 0.1, suffix=" mm"),
    Field("spacing", "Spacing", "float", 2.6, "Blobs", 0.5, 10, 0.1, suffix=" mm",
          tip="Distance between blob centres. Less than the width so blobs fuse; more "
              "than the width leaves gaps (lacy look)."),
    Field("fill_frac", "Blob fullness", "float", 0.80, "Blobs", 0.2, 1.5, 0.05,
          tip="Blob volume as a fraction of a width x layer-height cylinder. Lower if "
              "the nozzle ploughs through blobs; raise if there are gaps."),
    Field("size_expr", "Blob size formula", "expr", "1", "Blobs",
          tip="Multiplier for each blob's amount of plastic (same variables as the "
              "radius formula, plus rnd). e.g. 1.4 - 0.8*t, or 0.6 + 0.8*rnd"),
    Field("size_jitter", "Random size", "float", 0, "Blobs", 0, 80, 5, suffix=" %"),
    Field("pos_jitter", "Random position", "float", 0, "Blobs", 0, 2, 0.1, suffix=" mm"),
    Field("stagger", "Brick stagger", "bool", True, "Blobs",
          tip="Shift every other layer by half a blob, like brickwork."),
    Field("tip", "Spike height", "float", 0.0, "Blobs", 0, 3, 0.1, suffix=" mm",
          tip="Pull a pointy tip up out of each blob as the nozzle lifts. 0 = round."),
    Field("tip_frac", "Spike plastic", "float", 10, "Blobs", 0, 50, 5, suffix=" %",
          show=lambda s: s["tip"] > 0, tip="Share of each blob's plastic used for the tip."),

    # ---- Motion ----
    Field("flow", "Extrusion rate", "float", 5.0, "Motion", 0.5, 25, 0.5, suffix=" mm³/s",
          tip="How fast plastic is pushed out. Lower if the extruder clicks."),
    Field("rise", "Rise while extruding", "float", 50, "Motion", 0, 100, 5, suffix=" %",
          tip="How much of the layer height the nozzle rises while a blob comes out."),
    Field("dwell", "Pause after blob", "int", 150, "Motion", 0, 2000, 50, suffix=" ms"),
    Field("retract", "Retraction", "float", 0.8, "Motion", 0, 6, 0.1, suffix=" mm"),
    Field("retract_speed", "Retraction speed", "float", 40, "Motion", 5, 100, 5,
          suffix=" mm/s"),
    Field("hop", "Lift between blobs", "float", 2.0, "Motion", 0.5, 10, 0.5, suffix=" mm"),
    Field("travel", "Travel speed", "float", 100, "Motion", 10, 300, 10, suffix=" mm/s"),
    Field("z_speed", "Z speed", "float", 10, "Motion", 2, 30, 1, suffix=" mm/s"),
    Field("filament_d", "Filament diameter", "float", 1.75, "Motion", 1.5, 3.0, 0.05,
          suffix=" mm"),
    Field("density", "Filament density", "float", 1.24, "Motion", 0.8, 2.0, 0.01,
          suffix=" g/cm³"),
    Field("max_step", "Overhang warning", "float", 60, "Motion", 20, 150, 5, suffix=" %",
          tip="Blobs further than this share of a blob width from any blob in the layer "
              "below are shown red as unsupported."),
    Field("seed", "Random seed", "int", 1, "Motion", 0, 99999, 1),
]

DEFAULTS = {f.key: f.default for f in SCHEMA}
FIELDS = {f.key: f for f in SCHEMA}
GROUPS = ["Printer", "Shape", "Blobs", "Motion"]


def clean_profile(points):
    """Sorted (t, r) points with t strictly increasing from 0 to 1, so the curve
    is always valid however the dots were dragged or saved."""
    pts = sorted((min(max(float(t), 0.0), 1.0), min(max(float(r), 1.0), 150.0))
                 for t, r in (points or [[0, 25], [1, 25]]))
    out = []
    for t, r in pts:
        if out and t - out[-1][0] < 0.01:   # two dots at (almost) one height: merge
            out[-1] = (out[-1][0], (out[-1][1] + r) / 2)
        else:
            out.append((t, r))
    if out[0][0] > 0:
        out.insert(0, (0.0, out[0][1]))
    if out[-1][0] < 1:
        out.append((1.0, out[-1][1]))
    out[0], out[-1] = (0.0, out[0][1]), (1.0, out[-1][1])
    return [[t, r] for t, r in out]


def easy_expr(s):
    """The shape builder's settings written as a radius formula."""
    pts = clean_profile(s["profile"])
    if len(pts) == 1:
        base = f"{pts[0][1]:g}"
    else:
        base = "profile(t, " + ", ".join(f"{t:.6g},{r:.6g}" for t, r in pts) + ")"
    parts = [base]
    k, d = s["section_n"], s["section_depth"] / 100
    a = "theta" if not s["pattern_spiral"] else f"(theta - {math.radians(s['pattern_spiral']):.4g}*t)"
    sec = {
        "polygon": f"cos(pi/{k})/cos(mod({a}, 2*pi/{k}) - pi/{k})",
        "star": f"(1 + {d:.4g}*cos({k}*{a}))",
        "flower": f"(1 + {d:.4g}*(2*abs(cos({k}*{a}/2)) - 1))",
        "wavy": f"(1 + {d:.4g}*sin({k}*{a}))",
        "gear": f"(1 + {d:.4g}*square({k}*{a}))",
    }.get(s["section"])
    if sec:
        parts.append(sec)
    if s["ripples"]:
        parts.append(f"(1 + {s['ripple_depth'] / 100:.4g}*sin(2*pi*{s['ripples']}*t))")
    return "*".join(parts)


def complete(settings):
    """Defaults filled in, unknown keys dropped."""
    out = dict(DEFAULTS)
    out.update({k: v for k, v in (settings or {}).items() if k in DEFAULTS})
    return out


# name -> settings it changes (anything not listed keeps its current value)
PRESETS = {
    "Classic vase": dict(source="easy", profile=[[0, 26], [0.4, 34], [0.85, 24], [1, 27]],
                         height=80),
    "Small test ring": dict(source="easy", profile=[[0, 10], [1, 10]], height=8),
    "Cylinder": dict(source="easy", profile=[[0, 25], [1, 25]], height=60),
    "Star pot (twisted)": dict(source="easy", profile=[[0, 28], [1, 28]], height=60,
                               section="star", section_n=5, section_depth=12, twist=1.2),
    "Wavy pot": dict(source="easy", profile=[[0, 28], [1, 28]], height=60, section="wavy",
                     section_n=6, section_depth=8, pattern_spiral=-120),
    "Hexagon spiral": dict(source="easy", profile=[[0, 24], [0.5, 30], [1, 26]], height=70,
                           section="polygon", section_n=6, twist=1.0),
    "Flower bowl": dict(source="easy", profile=[[0, 22], [0.7, 33], [1, 35]], height=45,
                        section="flower", section_n=8, section_depth=10, floor_layers=2),
    "Ripple tower": dict(source="easy", profile=[[0, 22], [1, 22]], height=80, ripples=4,
                         ripple_depth=6),
    "Spiky cactus pot": dict(source="easy", profile=[[0, 24], [0.5, 30], [1, 28]],
                             height=60, tip=1.4, tip_frac=15),
    "Lattice lampshade": dict(source="easy", profile=[[0, 45], [1, 35]], height=90,
                              spacing=3.6, floor_layers=0),
    "Pebble bowl (random)": dict(source="easy", profile=[[0, 22], [0.7, 33], [1, 35]],
                                 height=50, size_expr="0.6 + 0.9*rnd", pos_jitter=0.3,
                                 floor_layers=2),
    "Big-to-small blobs": dict(source="easy", profile=[[0, 26], [1, 26]], height=70,
                               size_expr="1.5 - 0.9*t"),
    "Zig-zag tower (formula)": dict(source="math", r_expr="R + 3*tri(8*theta)", R=22,
                                    height=90, twist=2),
    "Bumpy dots (formula)": dict(source="math",
                                 r_expr="R + 1.5*max(0, sign(hash(floor(theta*8/pi), n) - 0.7))",
                                 R=26, height=60),
}
