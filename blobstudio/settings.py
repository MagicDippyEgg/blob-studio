"""Every setting the app has, with defaults, limits and help text.

The UI builds its controls from SCHEMA, and the planner reads a plain dict.
"""
from dataclasses import dataclass, field


@dataclass
class Printer:
    name: str
    bed: tuple          # x, y mm
    max_z: float
    kind: str           # "marlin" (own start/end code) or "bambu" (template)
    template: str = ""  # bundled template file name


PRINTERS = {
    "ender": Printer("Creality Ender 3 V3 SE", (220, 220), 250, "marlin"),
    "a1": Printer("Bambu Lab A1", (256, 256), 256, "bambu", "a1.gcode"),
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
    Field("source", "Shape from", "choice", "math", "Shape",
          choices=[("math", "Maths (radius formula)"), ("stl", "STL file")]),
    Field("r_expr", "Radius formula r =", "expr", "profile(t, 0,26, 0.4,34, 0.85,24, 1,27)",
          "Shape", tip="Radius in mm for each angle and height. Click Help for variables "
                       "and examples.", show=lambda s: s["source"] == "math"),
    Field("R", "Radius R", "float", 25.0, "Shape", 3, 120, 0.5, suffix=" mm",
          tip="Available as R in formulas.", show=lambda s: s["source"] == "math"),
    Field("height", "Height H", "float", 80.0, "Shape", 1.6, 250, 1, suffix=" mm",
          show=lambda s: s["source"] == "math"),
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


def complete(settings):
    """Defaults filled in, unknown keys dropped."""
    out = dict(DEFAULTS)
    out.update({k: v for k, v in (settings or {}).items() if k in DEFAULTS})
    return out


# name -> settings it changes (anything not listed keeps its current value)
PRESETS = {
    "Classic vase": dict(source="math", r_expr="profile(t, 0,26, 0.4,34, 0.85,24, 1,27)",
                         height=80, twist=0, tip=0, fill="shell", size_expr="1"),
    "Small test ring": dict(source="math", r_expr="R", R=10, height=8, twist=0, tip=0,
                            fill="shell", size_expr="1"),
    "Cylinder": dict(source="math", r_expr="R", R=25, height=60, twist=0, tip=0,
                     size_expr="1"),
    "Star pot (twisted)": dict(source="math", r_expr="R*(1 + 0.12*cos(5*theta))", R=28,
                               height=60, twist=1.2, tip=0, size_expr="1"),
    "Wavy pot": dict(source="math", r_expr="R*(1 + 0.08*sin(6*theta + 4*pi*t))", R=28,
                     height=60, twist=0, tip=0, size_expr="1"),
    "Zig-zag tower": dict(source="math", r_expr="R + 3*tri(8*theta)", R=22, height=90,
                          twist=2, tip=0, size_expr="1"),
    "Spiky cactus pot": dict(source="math", r_expr="profile(t, 0,24, 0.5,30, 1,28)",
                             height=60, twist=0, tip=1.4, tip_frac=15, size_expr="1"),
    "Lattice lampshade": dict(source="math", r_expr="profile(t, 0,45, 1,35)", height=90,
                              spacing=3.6, twist=0, tip=0, floor_layers=0,
                              size_expr="1"),
    "Pebble bowl (random)": dict(source="math", r_expr="profile(t, 0,22, 0.7,33, 1,35)",
                                 height=50, size_expr="0.6 + 0.9*rnd", pos_jitter=0.3,
                                 twist=0, tip=0, floor_layers=2),
    "Big-to-small blobs": dict(source="math", r_expr="R", R=26, height=70,
                               size_expr="1.5 - 0.9*t", twist=0, tip=0),
    "Bumpy dots": dict(source="math", r_expr="R + 1.5*max(0, sign(hash(floor(theta*8/pi), n) - 0.7))",
                       R=26, height=60, twist=0, tip=0, size_expr="1"),
}
