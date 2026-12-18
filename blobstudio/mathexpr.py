"""Safe, vectorised maths expressions for custom shapes and blob sizes.

Only numbers, the variables passed in, arithmetic and the functions in FUNCS
are allowed, so a typed expression can't run arbitrary Python.
"""
import ast

import numpy as np


class ExprError(ValueError):
    pass


def _profile(t, *pairs):
    """Smooth curve through (t, value) points: profile(t, 0,26, 0.4,34, 1,27)."""
    if len(pairs) < 4 or len(pairs) % 2:
        raise ExprError("profile(t, t0, v0, t1, v1, ...) needs at least two (t, value) pairs")
    pts = np.array(pairs, dtype=float).reshape(-1, 2)
    t = np.asarray(t, dtype=float)
    out = np.full(np.broadcast(t).shape, pts[-1, 1])
    out = np.where(t <= pts[0, 0], pts[0, 1], out)
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t1 <= t0:
            raise ExprError("profile() t values must increase")
        u = np.clip((t - t0) / (t1 - t0), 0, 1)
        seg = v0 + (v1 - v0) * (1 - np.cos(np.pi * u)) / 2
        out = np.where((t >= t0) & (t <= t1), seg, out)
    return out


def _smoothstep(a, b, x):
    u = np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)
    return u * u * (3 - 2 * u)


def _tri(x):
    """Triangle wave, period 2*pi, range -1..1 (like a pointy sin)."""
    return 2 / np.pi * np.arcsin(np.sin(x))


def _square(x):
    return np.sign(np.sin(x))


def _saw(x):
    """Sawtooth, period 2*pi, range -1..1."""
    return 2 * (np.mod(np.asarray(x, float) / (2 * np.pi), 1)) - 1


def _hash(*args):
    """Repeatable pseudo-random 0..1 from numbers (same inputs, same value)."""
    a = np.zeros(np.broadcast(*args).shape) if args else np.zeros(())
    for i, v in enumerate(args):
        a = a + np.asarray(v, float) * (12.9898 + 78.233 * i)
    return np.mod(np.sin(a) * 43758.5453, 1.0)


FUNCS = {
    "sin": np.sin, "cos": np.cos, "tan": np.tan,
    "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan, "atan2": np.arctan2,
    "sqrt": np.sqrt, "exp": np.exp, "log": np.log, "abs": np.abs,
    "floor": np.floor, "ceil": np.ceil, "round": np.round, "sign": np.sign,
    "min": np.minimum, "max": np.maximum, "clip": np.clip, "mod": np.mod,
    "profile": _profile, "smoothstep": _smoothstep,
    "tri": _tri, "square": _square, "saw": _saw, "hash": _hash,
}
CONSTS = {"pi": np.pi, "e": np.e, "tau": 2 * np.pi}

_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.FloorDiv,
        ast.USub, ast.UAdd)


def compile_expr(text, variables):
    """Return f(**vars) -> numpy array. `variables` lists the allowed names."""
    text = (text or "").strip().replace("^", "**")
    if not text:
        raise ExprError("expression is empty")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as err:
        raise ExprError(f"can't read expression: {err.msg}") from None
    allowed = set(variables) | set(CONSTS)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Expression, ast.Load, ast.BinOp, ast.UnaryOp) + _OPS):
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            continue
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCS:
                name = getattr(node.func, "id", "?")
                raise ExprError(f"unknown function '{name}'")
            if node.keywords:
                raise ExprError("functions take plain arguments only")
            continue
        if isinstance(node, ast.Name):
            if node.id in FUNCS:
                continue
            if node.id not in allowed:
                raise ExprError(f"unknown name '{node.id}' (use: {', '.join(sorted(allowed))})")
            continue
        raise ExprError(f"'{type(node).__name__}' isn't allowed in expressions")
    code = compile(tree, "<expr>", "eval")

    def run(**values):
        ns = dict(CONSTS)
        ns.update(FUNCS)
        ns.update(values)
        try:
            with np.errstate(all="ignore"):
                out = eval(code, {"__builtins__": {}}, ns)  # noqa: S307 - AST checked above
        except ExprError:
            raise
        except Exception as err:  # numpy/maths errors become readable messages
            raise ExprError(f"{type(err).__name__}: {err}") from None
        return np.asarray(out, dtype=float)

    return run


HELP = """Variables
  theta  angle around the print, 0..2*pi
  t      height fraction, 0 at the bottom, 1 at the top
  z      height in mm
  n      layer number (0 = first layer)
  R      the Radius setting (mm)
  H      the Height setting (mm)
  rnd    random 0..1 per blob (blob size only)

Functions
  sin cos tan asin acos atan atan2 sqrt exp log abs floor ceil round sign
  min max clip mod smoothstep(a, b, x) hash(...)  (repeatable random 0..1)
  tri(x) square(x) saw(x)                          (pointy / square / saw waves)
  profile(t, t0,v0, t1,v1, ...)                    (smooth curve through points)

Constants: pi tau e      Use ^ or ** for powers.

Examples
  R
  R*(1 + 0.12*cos(5*theta))                star
  profile(t, 0,26, 0.4,34, 0.85,24, 1,27)  classic vase
  R*(1 + 0.08*sin(6*theta + 8*pi*t))       wavy
  R + 3*tri(8*theta)                       zig-zag
"""
