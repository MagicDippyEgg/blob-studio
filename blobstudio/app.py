"""Blob Studio main window."""
import json
import os
import re
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QIcon, QImage, QKeySequence,
                           QPainter, QPainterPath, QPen)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QDialogButtonBox, QProgressDialog, QTextBrowser, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSpinBox,
    QSplitter, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget, QInputDialog,
    QListWidget, QListWidgetItem, QMenu,
)
import pyqtgraph.opengl as gl
from pyqtgraph import Vector

from importlib import resources

from . import __version__, crash, gcode, updater
from .mathexpr import HELP
from .planner import PlanError, build_plan
from .settings import (DEFAULTS, FIELDS, GROUPS, PRESETS, PRINTERS, SCHEMA,
                       clean_profile, complete, easy_expr)

APP = "Blob Studio"


def config_path():
    base = QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "settings.json")


class Bridge(QObject):
    done = Signal(int, object, object, float)   # job id, plan, error, seconds
    update_found = Signal(object, object, bool)  # release, error, asked by the user
    download_progress = Signal(int, int)
    download_done = Signal(object, object)       # file path, error


# ---------------- side-profile editor ----------------

class ProfileEditor(QWidget):
    """Side view of the print. Drag dots to change the radius at each height;
    double-click to add a dot, right-click to remove one."""
    changed = Signal(list)

    def __init__(self, points, height=80.0, color="#e8734a", settings=None):
        super().__init__()
        self.settings = settings
        self.pts = clean_profile(points)
        self.height_mm, self.color = height, color
        self.drag, self.hover, self.scale = None, None, None
        self.setMinimumHeight(280)
        self.setMouseTracking(True)
        self.setToolTip("Drag dots to shape the side. Double-click to add a dot, "
                        "right-click a dot to remove it.")

    def set_points(self, points, height=None, color=None):
        self.pts = clean_profile(points)
        if height:
            self.height_mm = height
        if color:
            self.color = color
        self.update()

    # mm <-> pixels: same scale both ways so the side view is true to shape
    def _frame(self):
        m = 22
        if self.scale is None or self.drag is None:
            rmax = max(30.0, max(r for _, r in self.pts) * 1.25)
            self.scale = min((self.width() / 2 - m) / rmax,
                             (self.height() - 2 * m) / max(self.height_mm, 1))
        return self.width() / 2, self.height() - m, self.scale

    def _to_px(self, t, r):
        cx, by, k = self._frame()
        return cx + r * k, by - t * self.height_mm * k

    def _from_px(self, x, y):
        cx, by, k = self._frame()
        return (by - y) / (self.height_mm * k), (x - cx) / k

    def _curve(self, t):
        pts = np.array(self.pts)
        if len(pts) == 1:
            return np.full_like(t, pts[0, 1])
        out = np.interp(t, pts[:, 0], pts[:, 1])
        for (t0, r0), (t1, r1) in zip(pts, pts[1:]):
            u = np.clip((t - t0) / max(t1 - t0, 1e-9), 0, 1)
            seg = r0 + (r1 - r0) * (1 - np.cos(np.pi * u)) / 2
            out = np.where((t >= t0) & (t <= t1), seg, out)
        st = self.settings
        if st and st.get("source") == "easy" and st.get("ripples"):
            out = out * (1 + st["ripple_depth"] / 100 * np.sin(2 * np.pi * st["ripples"] * t))
        return out

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#1e2127"))
        cx, by, k = self._frame()
        # grid every 10 mm
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        for mm in range(0, int(self.width() / k) + 10, 10):
            for x in (cx + mm * k, cx - mm * k):
                p.drawLine(int(x), 0, int(x), self.height())
        for mm in range(0, int(self.height_mm) + 10, 10):
            y = by - mm * k
            p.drawLine(0, int(y), self.width(), int(y))
        # silhouette, mirrored
        t = np.linspace(0, 1, 120)
        r = self._curve(t)
        path = QPainterPath()
        path.moveTo(*self._to_px(0, -r[0]))
        for ti, ri in zip(t, r):
            path.lineTo(*self._to_px(ti, ri))
        for ti, ri in zip(t[::-1], r[::-1]):
            path.lineTo(*self._to_px(ti, -ri))
        path.closeSubpath()
        col = QColor(self.color)
        fill = QColor(col)
        fill.setAlpha(90)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(col, 2))
        p.drawPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1, Qt.DashLine))
        p.drawLine(int(cx), 0, int(cx), self.height())
        if self.settings:  # red where the side leans out or in too fast per layer
            st = self.settings
            # same rule as the planner: how far a layer may step out (or in)
            # past the one below
            limit = st["max_step"] / 100 * st["width"] / st["layer_h"]  # mm per mm
            dr = np.abs(np.diff(r)) / (np.diff(t) * self.height_mm)
            p.setPen(QPen(QColor("#ff4d4d"), 4))
            for j in np.nonzero(dr > limit)[0]:
                for sign in (1, -1):
                    x0, y0 = self._to_px(t[j], sign * r[j])
                    x1, y1 = self._to_px(t[j + 1], sign * r[j + 1])
                    p.drawLine(int(x0), int(y0), int(x1), int(y1))
        # dots
        for i, (ti, ri) in enumerate(self.pts):
            x, y = self._to_px(ti, ri)
            big = i in (self.drag, self.hover)
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(QBrush(col if not big else QColor("white")))
            rad = 7 if big else 5
            p.drawEllipse(int(x - rad), int(y - rad), 2 * rad, 2 * rad)
            if big:
                p.drawText(int(x + 10), int(y - 8),
                           f"r {ri:.1f} mm at {ti * self.height_mm:.0f} mm")
        p.setPen(QColor(255, 255, 255, 150))
        p.drawText(6, 14, f"Side view · {self.height_mm:.0f} mm tall · grid 10 mm")
        p.end()

    def _hit(self, pos):
        best, bd = None, 12.0
        for i, (t, r) in enumerate(self.pts):
            x, y = self._to_px(t, r)
            d = ((x - pos.x()) ** 2 + (y - pos.y()) ** 2) ** 0.5
            if d < bd:
                best, bd = i, d
        return best

    def mousePressEvent(self, e):
        i = self._hit(e.position())
        if e.button() == Qt.RightButton and i is not None and 0 < i < len(self.pts) - 1:
            del self.pts[i]
            self.hover = None
            self.update()
            self.changed.emit([list(p) for p in self.pts])
        elif e.button() == Qt.LeftButton and i is not None:
            self._frame()
            self.drag = i

    def mouseMoveEvent(self, e):
        if self.drag is None:
            h = self._hit(e.position())
            if h != self.hover:
                self.hover = h
                self.update()
            return
        t, r = self._from_px(e.position().x(), e.position().y())
        i, n = self.drag, len(self.pts)
        if i == 0:
            t = 0.0
        elif i == n - 1:
            t = 1.0
        else:
            lo, hi = self.pts[i - 1][0] + 0.02, self.pts[i + 1][0] - 0.02
            t = (lo + hi) / 2 if lo > hi else min(max(t, lo), hi)
        self.pts[i] = [round(t, 4), round(min(max(r, 2.0), 120.0), 1)]
        self.update()
        self.changed.emit([list(p) for p in self.pts])

    def mouseReleaseEvent(self, e):
        if self.drag is not None:
            self.drag = None
            self.scale = None
            self.update()

    def mouseDoubleClickEvent(self, e):
        t, r = self._from_px(e.position().x(), e.position().y())
        if (0.04 < t < 0.96 and self._hit(e.position()) is None
                and all(abs(t - pt) >= 0.05 for pt, _ in self.pts)):
            self.pts.append([round(t, 4), round(min(max(abs(r), 2.0), 120.0), 1)])
            self.pts.sort()
            self.update()
            self.changed.emit([list(p) for p in self.pts])

    def leaveEvent(self, _):
        self.hover = None
        self.update()


# ---------------- settings form ----------------

class SettingsForm(QTabWidget):
    changed = Signal()

    def __init__(self, settings):
        super().__init__()
        self.s = settings
        self.widgets, self.rows = {}, {}
        forms = {}
        for group in GROUPS:
            page = QWidget()
            form = QFormLayout(page)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.addTab(scroll, group)
            forms[group] = form
        for f in SCHEMA:
            w = self._make(f)
            label = QLabel(f.label)
            if f.tip:
                label.setToolTip(f.tip)
                w.setToolTip(f.tip)
            forms[f.group].addRow(label, w)
            self.rows[f.key] = (forms[f.group], label, w)
        self.refresh_visibility()

    def _make(self, f):
        v = self.s[f.key]
        if f.kind == "float":
            w = QDoubleSpinBox()
            w.setRange(f.lo, f.hi)
            w.setSingleStep(f.step)
            w.setDecimals(2 if f.step < 0.1 else 1 if f.step < 1 else 0)
            w.setSuffix(f.suffix)
            w.setValue(float(v))
            w.valueChanged.connect(lambda x, k=f.key: self._set(k, float(x)))
            w.setKeyboardTracking(False)
        elif f.kind == "int":
            w = QSpinBox()
            w.setRange(int(f.lo), int(f.hi))
            w.setSingleStep(int(f.step) or 1)
            w.setSuffix(f.suffix)
            w.setValue(int(v))
            w.valueChanged.connect(lambda x, k=f.key: self._set(k, int(x)))
            w.setKeyboardTracking(False)
        elif f.kind == "bool":
            w = QCheckBox()
            w.setChecked(bool(v))
            w.toggled.connect(lambda x, k=f.key: self._set(k, bool(x)))
        elif f.kind == "choice":
            w = QComboBox()
            for val, text in f.choices:
                w.addItem(text, val)
            w.setCurrentIndex(max(w.findData(v), 0))
            w.currentIndexChanged.connect(
                lambda i, k=f.key, w=w: self._set(k, w.itemData(i)))
        elif f.kind in ("text", "expr"):
            w = QLineEdit(str(v))
            if f.kind == "expr":
                w.setFont(QFont("monospace"))
            w.textChanged.connect(lambda x, k=f.key: self._set(k, x))
        elif f.kind == "file":
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            edit = QLineEdit(str(v))
            edit.setPlaceholderText("built-in" if f.key == "template" else "")
            btn = QPushButton("Browse…")
            clear = QPushButton("✕")
            clear.setFixedWidth(28)
            h.addWidget(edit, 1)
            h.addWidget(btn)
            h.addWidget(clear)
            edit.textChanged.connect(lambda x, k=f.key: self._set(k, x))
            btn.clicked.connect(lambda _=0, k=f.key, e=edit: self._browse(k, e))
            clear.clicked.connect(lambda _=0, e=edit: e.setText(""))
            w.edit = edit
        elif f.kind == "profile":
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            ed = ProfileEditor(v, self.s["height"], self.s["color"], self.s)
            ed.changed.connect(lambda pts, k=f.key: self._set(k, pts))
            to_formula = QPushButton("Edit as formula…")
            to_formula.setToolTip("Switch to 'Maths formula' with this shape filled in, "
                                  "so you can tweak it by hand.")
            to_formula.clicked.connect(
                lambda: self.load(dict(self.s, source="math", r_expr=easy_expr(self.s))))
            lay.addWidget(ed)
            lay.addWidget(to_formula)
            w.profile = ed
        elif f.kind == "color":
            w = QPushButton(str(v))
            self._paint_color(w, v)
            w.clicked.connect(lambda _=0, k=f.key, b=w: self._pick_color(k, b))
        else:
            raise ValueError(f.kind)
        self.widgets[f.key] = w
        return w

    def _browse(self, key, edit):
        if key == "stl_path":
            path, _ = QFileDialog.getOpenFileName(self, "Open STL", "", "STL files (*.stl *.STL)")
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "Bambu sliced file", "",
                "Sliced Bambu files (*.gcode *.gcode.3mf *.3mf)")
        if path:
            edit.setText(path)

    def _paint_color(self, btn, value):
        c = QColor(value)
        fg = "#000" if c.lightness() > 128 else "#fff"
        btn.setStyleSheet(f"background:{value}; color:{fg}")
        btn.setText(value)

    def _pick_color(self, key, btn):
        c = QColorDialog.getColor(QColor(self.s[key]), self, "Preview colour")
        if c.isValid():
            self._paint_color(btn, c.name())
            self._set(key, c.name())

    def _set(self, key, value):
        if self.s.get(key) == value:
            return
        if key == "printer":
            # swap in the new printer's suggested motion settings, but keep any
            # the user changed themselves
            old, new = PRINTERS[self.s[key]].motion, PRINTERS[value].motion
            swap = {k: new.get(k, FIELDS[k].default) for k in set(old) | set(new)
                    if self.s[k] == old.get(k, FIELDS[k].default)}
            if swap:
                self.load(dict(self.s, printer=value, **swap))
                return
        self.s[key] = value
        self.refresh_visibility()
        if key in ("height", "color", "layer_h", "width", "max_step", "ripples",
                   "ripple_depth", "source") and "profile" in self.widgets:
            self.widgets["profile"].profile.set_points(self.s["profile"], self.s["height"],
                                                       self.s["color"])
        self.changed.emit()

    def refresh_visibility(self):
        for key, (form, label, w) in self.rows.items():
            show = FIELDS[key].show
            form.setRowVisible(label, show(self.s) if show else True)

    def load(self, settings):
        """Put new values into every control without a burst of updates."""
        self.s.update(complete(settings))
        for key, w in self.widgets.items():
            v = self.s[key]
            w.blockSignals(True)
            if isinstance(w, QDoubleSpinBox):
                w.setValue(float(v))
            elif isinstance(w, QSpinBox):
                w.setValue(int(v))
            elif isinstance(w, QCheckBox):
                w.setChecked(bool(v))
            elif isinstance(w, QComboBox):
                w.setCurrentIndex(max(w.findData(v), 0))
            elif isinstance(w, QLineEdit):
                w.setText(str(v))
            elif hasattr(w, "profile"):
                w.profile.set_points(v, self.s["height"], self.s["color"])
            elif hasattr(w, "edit"):
                w.edit.blockSignals(True)
                w.edit.setText(str(v))
                w.edit.blockSignals(False)
            elif isinstance(w, QPushButton):
                self._paint_color(w, v)
            w.blockSignals(False)
        self.refresh_visibility()
        self.changed.emit()


# ---------------- 3D preview ----------------

class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.view = gl.GLViewWidget()
        self.view.setBackgroundColor("#1e2127")
        self.view.setMinimumSize(400, 300)
        self.bed_items = []
        self.blobs = None  # added once there is something to draw
        self.slider = QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(self._redraw)
        self.layer_label = QLabel()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Show layers:"))
        row.addWidget(self.slider, 1)
        row.addWidget(self.layer_label)
        lay.addLayout(row)
        self.data = None
        self.bed = None
        self.last_shape = None

    def set_bed(self, size):
        if self.bed == size:
            return
        self.bed = size
        for it in self.bed_items:
            self.view.removeItem(it)
        w, d = size
        verts = np.array([[0, 0, -0.05], [w, 0, -0.05], [w, d, -0.05], [0, d, -0.05]])
        faces = np.array([[0, 1, 2], [0, 2, 3]])
        plate = gl.GLMeshItem(vertexes=verts, faces=faces, color=(0.17, 0.18, 0.2, 1),
                              smooth=False, glOptions="opaque")
        grid = gl.GLGridItem(color=(255, 255, 255, 40))
        grid.setSize(w, d)
        grid.setSpacing(10, 10)
        grid.translate(w / 2, d / 2, 0)
        self.bed_items = [plate, grid]
        for it in self.bed_items:
            self.view.addItem(it)

    def show_plan(self, plan):
        s = plan.settings
        self.set_bed(PRINTERS[s["printer"]].bed)
        pts, mult, fill, uns, layer = plan.all_points()
        base = np.array(QColor(s["color"]).getRgbF()[:3])
        shade = np.where(layer % 2, 0.93, 1.0) * np.where(fill, 0.85, 1.0)
        rgb = np.clip(base[None, :] * shade[:, None], 0, 1)
        rgb[uns] = (0.95, 0.15, 0.15)
        # each blob is a squashed sphere: as wide as the blob, as tall as the layer
        V, F = _icosphere()
        rx = s["width"] / 2 * np.sqrt(mult) * 0.95
        rz = np.full(len(pts), s["layer_h"] / 2 * 1.15)
        verts = V[None] * np.stack([rx, rx, rz], 1)[:, None, :]
        if s["tip"] > 0:  # pull the top of each blob up into a spike
            up = np.clip((V[:, 2] - 0.55) / 0.45, 0, 1) ** 2
            verts[:, :, 2] += up[None] * s["tip"]
            verts[:, :, :2] *= (1 - 0.85 * up)[None, :, None]
        verts = verts + pts[:, None, :]
        self.mesh = dict(verts=verts.reshape(-1, 3).astype(np.float32),
                         faces=(F[None] + len(V) * np.arange(len(pts))[:, None, None])
                         .reshape(-1, 3).astype(np.uint32),
                         colors=_lit(rgb, V).reshape(-1, 4).astype(np.float32),
                         nv=len(V), nf=len(F),
                         layer_end=np.searchsorted(layer, np.arange(1, len(plan.layers) + 1)))
        n = len(plan.layers)
        follow = self.data is None or self.slider.value() == self.slider.maximum()
        self.data = True
        self.slider.blockSignals(True)
        self.slider.setRange(1, max(n, 1))
        if follow or self.slider.value() > n:
            self.slider.setValue(n)
        self.slider.blockSignals(False)
        self.fit = (Vector(plan.center[0], plan.center[1], plan.height / 2),
                    max(plan.stats()["size"]))
        shape = (s["printer"], round(plan.height), plan.center)
        if shape != self.last_shape:
            self.last_shape = shape
            self.view.opts["center"] = Vector(plan.center[0], plan.center[1], plan.height / 2)
            st = plan.stats()
            self.view.setCameraPosition(distance=max(st["size"]) * 2.4 + 40,
                                        elevation=22, azimuth=-60)
        self._redraw()

    def _redraw(self):
        if not self.data:
            return
        m = self.mesh
        if self.blobs is None:
            self.blobs = gl.GLMeshItem(vertexes=m["verts"][:3], faces=m["faces"][:1],
                                       smooth=True, computeNormals=False,
                                       glOptions="opaque")
            self.view.addItem(self.blobs)
        upto = self.slider.value()
        k = int(m["layer_end"][upto - 1]) if len(m["layer_end"]) else 0
        self.blobs.setMeshData(vertexes=m["verts"][:k * m["nv"]],
                               faces=m["faces"][:k * m["nf"]],
                               vertexColors=m["colors"][:k * m["nv"]], smooth=True)
        self.layer_label.setText(f"{upto} / {self.slider.maximum()}")

    def png(self):
        """Square PNG thumbnail for Bambu files: the whole print from a fixed
        front three-quarter view, whatever the preview is showing right now."""
        if not getattr(self, "fit", None):
            return None
        o = self.view.opts
        saved = (Vector(o["center"]), o["distance"], o["elevation"], o["azimuth"],
                 self.slider.value())
        try:
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            center, size = self.fit
            o["center"] = center
            # the square crop is as tall as the view, so fit the print to the height
            self.view.setCameraPosition(distance=size * 2.0 + 25, elevation=25, azimuth=-60)
            self.slider.blockSignals(True)
            self.slider.setValue(self.slider.maximum())
            self.slider.blockSignals(False)
            self._redraw()
            img = self.view.grabFramebuffer()
            side = min(img.width(), img.height())
            img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
            img = img.scaled(512, 512, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            return bytes(ba)
        except Exception:  # thumbnail is a nicety; never block an export
            return None
        finally:  # put the preview back how it was
            o["center"] = saved[0]
            self.view.setCameraPosition(distance=saved[1], elevation=saved[2], azimuth=saved[3])
            self.slider.blockSignals(True)
            self.slider.setValue(saved[4])
            self.slider.blockSignals(False)
            self._redraw()


LIGHT = np.array([-0.45, -0.75, 0.6]) / np.linalg.norm([-0.45, -0.75, 0.6])


def _lit(rgb, V):
    """Per-vertex colours with soft fixed lighting (works on any OpenGL)."""
    d = np.clip(V @ LIGHT, 0, 1)
    light = 0.42 + 0.58 * d                 # ambient + diffuse
    spec = 0.22 * d ** 12                   # small highlight
    c = rgb[:, None, :] * light[None, :, None] + spec[None, :, None]
    return np.concatenate([np.clip(c, 0, 1), np.ones(c.shape[:2] + (1,))], axis=2)


def _icosphere(_cache=[]):
    """Unit sphere mesh (42 vertices, 80 faces)."""
    if _cache:
        return _cache[0]
    p = (1 + 5 ** 0.5) / 2
    v = [(-1, p, 0), (1, p, 0), (-1, -p, 0), (1, -p, 0), (0, -1, p), (0, 1, p),
         (0, -1, -p), (0, 1, -p), (p, 0, -1), (p, 0, 1), (-p, 0, -1), (-p, 0, 1)]
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4),
         (11, 10, 2), (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8),
         (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    v = [np.array(x, float) / np.linalg.norm(x) for x in v]
    mid = {}

    def m(a, b):
        key = (min(a, b), max(a, b))
        if key not in mid:
            c = v[a] + v[b]
            v.append(c / np.linalg.norm(c))
            mid[key] = len(v) - 1
        return mid[key]
    f2 = []
    for a, b, c in f:
        ab, bc, ca = m(a, b), m(b, c), m(c, a)
        f2 += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
    _cache.append((np.array(v), np.array(f2)))
    return _cache[0]


# ---------------- main window ----------------

class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP} {__version__}")
        self.resize(1400, 860)
        cfg = self._load_config()
        self.export_dir = cfg.pop("_export_dir", "")
        self.s = complete(cfg)
        self.plan, self.secs, self.job = None, 0.0, 0
        self.bridge = Bridge()
        self.bridge.done.connect(self._plan_ready)

        self.form = SettingsForm(self.s)
        self.form.changed.connect(self._schedule)
        self.preview = Preview()
        self.info = QLabel()
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        export_btn = QPushButton("Export print file…")
        export_btn.setMinimumHeight(36)
        export_btn.clicked.connect(self.export)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.addWidget(self.preview, 1)
        rl.addWidget(self.info)
        rl.addWidget(self.warn)
        rl.addWidget(export_btn)
        split = QSplitter()
        split.addWidget(self.form)
        split.addWidget(right)
        split.setSizes([430, 970])
        self.setCentralWidget(split)
        self._toolbar()

        self.timer = QTimer(self, singleShot=True, interval=250)
        self.timer.timeout.connect(self._start_plan)
        self._schedule()

    def _toolbar(self):
        tb = QToolBar()
        tb.setMovable(False)
        self.addToolBar(tb)
        tb.addWidget(QLabel(" Preset: "))
        self.preset_box = QComboBox()
        self.preset_box.setMinimumContentsLength(18)
        self.preset_box.activated.connect(self._apply_preset)
        tb.addWidget(self.preset_box)
        mine = QToolButton()
        mine.setText("★")
        mine.setToolTip("My presets: save the current design, or delete ones you saved")
        mine.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(mine)
        menu.addAction("Save as my preset…", self.save_preset)
        menu.addAction("Delete my presets…", self.delete_presets)
        mine.setMenu(menu)
        tb.addWidget(mine)
        self._fill_presets()
        tb.addSeparator()
        for text, key, fn in (("Open settings…", QKeySequence.Open, self.open_settings),
                              ("Save settings…", QKeySequence.Save, self.save_settings),
                              ("Export…", QKeySequence("Ctrl+E"), self.export)):
            a = QAction(text, self)
            a.setShortcut(key)
            a.triggered.connect(fn)
            tb.addAction(a)
        helpb = QToolButton()
        helpb.setText("Help")
        helpb.setPopupMode(QToolButton.InstantPopup)
        hm = QMenu(helpb)
        a = hm.addAction("Formula help", self.help)
        a.setShortcut(QKeySequence.HelpContents)
        self.addAction(a)  # F1 works without opening the menu
        hm.addAction("Check for updates…", lambda: self.check_updates(True))
        hm.addAction("Show log file", self.show_log)
        hm.addSeparator()
        hm.addAction(f"About {APP}", self.about)
        helpb.setMenu(hm)
        tb.addWidget(helpb)

    # --- planning in the background ---
    def _schedule(self):
        self.timer.start()

    def _start_plan(self):
        self.job += 1
        job, s = self.job, dict(self.s)
        self.info.setText("Working…")

        def work():
            try:
                plan = build_plan(s)
                secs = gcode.estimate_seconds(plan)
                self.bridge.done.emit(job, plan, None, secs)
            except PlanError as err:
                self.bridge.done.emit(job, None, str(err), 0.0)
            except Exception as err:  # keep the app alive on surprises
                crash.log.exception("planning failed")
                self.bridge.done.emit(job, None, f"{type(err).__name__}: {err}", 0.0)

        threading.Thread(target=work, daemon=True).start()

    def _plan_ready(self, job, plan, error, secs):
        if job != self.job:
            return  # a newer change is already being planned
        if error:
            self.info.setText("Preview not updated")
            self.warn.setText(f"<span style='color:#ff6b6b'>⚠ {error}</span>")
            return
        self.plan, self.secs = plan, secs
        self.preview.show_plan(plan)
        st = plan.stats()
        h, m = divmod(int(secs // 60), 60)
        self.info.setText(
            f"<b>{st['blobs']:,}</b> blobs · {st['layers']} layers · "
            f"{st['size'][0]:.0f} × {st['size'][1]:.0f} × {st['size'][2]:.0f} mm · "
            f"{st['grams']:.0f} g ({st['metres']:.1f} m) · about <b>{h} h {m:02d} min</b> "
            f"on the {PRINTERS[plan.settings['printer']].name}")
        self.warn.setText("<br>".join(f"<span style='color:#f0b44c'>⚠ {w}</span>"
                                      for w in plan.warnings))

    # --- actions ---
    # --- presets (built-in ones, then the user's own, marked ★) ---
    def _user_presets_path(self):
        return os.path.join(os.path.dirname(config_path()), "my_presets.json")

    def _user_presets(self):
        try:
            data = json.load(open(self._user_presets_path()))
            return {k: v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            return {}

    def _write_user_presets(self, presets):
        with open(self._user_presets_path(), "w") as f:
            json.dump(presets, f, indent=2)

    def _fill_presets(self):
        box = self.preset_box
        box.clear()
        box.addItem("— choose —")
        for name in PRESETS:
            box.addItem(name, ("builtin", name))
        mine = self._user_presets()
        if mine:
            box.insertSeparator(box.count())
            for name in sorted(mine, key=str.lower):
                box.addItem(f"★ {name}", ("mine", name))

    def _apply_preset(self, i):
        data = self.preset_box.itemData(i)
        if not data:
            return
        kind, name = data
        preset = PRESETS.get(name) if kind == "builtin" else self._user_presets().get(name)
        if preset is not None:
            keep = {k: v for k, v in self.s.items()
                    if FIELDS[k].group in ("Printer", "Motion") or k == "stl_path"}
            values = dict(DEFAULTS)
            values.update(keep)
            values.update({k: v for k, v in preset.items() if k in FIELDS})
            self.form.load(values)
        self.preset_box.setCurrentIndex(0)

    def save_preset(self):
        """Save the shape and blob settings (what presets change) under a name."""
        name, ok = QInputDialog.getText(self, "Save as my preset", "Preset name:")
        name = name.strip()
        if not ok or not name:
            return
        if name in PRESETS:
            QMessageBox.warning(self, APP, f"\"{name}\" is a built-in preset; pick another name.")
            return
        mine = self._user_presets()
        if name in mine and QMessageBox.question(
                self, APP, f"Replace your preset \"{name}\"?") != QMessageBox.Yes:
            return
        mine[name] = {k: v for k, v in self.s.items()
                      if FIELDS[k].group in ("Shape", "Blobs")}
        try:
            self._write_user_presets(mine)
        except OSError as err:
            QMessageBox.warning(self, APP, f"Couldn't save the preset:\n{err}")
            return
        self._fill_presets()

    def delete_presets(self):
        mine = self._user_presets()
        if not mine:
            QMessageBox.information(self, APP, "You haven't saved any presets yet.\n"
                                               "(Built-in presets can't be deleted.)")
            return
        d = QDialog(self)
        d.setWindowTitle("Delete my presets")
        lay = QVBoxLayout(d)
        lay.addWidget(QLabel("Tick the presets to delete (built-in ones aren't listed):"))
        lst = QListWidget()
        for name in sorted(mine, key=str.lower):
            it = QListWidgetItem(name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            lst.addItem(it)
        lay.addWidget(lst)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        delete = box.addButton("Delete", QDialogButtonBox.DestructiveRole)
        delete.clicked.connect(d.accept)
        box.rejected.connect(d.reject)
        lay.addWidget(box)
        if d.exec() != QDialog.Accepted:
            return
        gone = [lst.item(i).text() for i in range(lst.count())
                if lst.item(i).checkState() == Qt.Checked]
        if not gone:
            return
        for name in gone:
            mine.pop(name, None)
        try:
            self._write_user_presets(mine)
        except OSError as err:
            QMessageBox.warning(self, APP, f"Couldn't delete:\n{err}")
        self._fill_presets()

    def about(self):
        QMessageBox.about(
            self, f"About {APP}",
            f"<h3>{APP} {__version__}</h3>"
            "<p>Design blob 3D prints and export them for Creality and Bambu Lab printers.</p>"
            f'<p><a href="https://github.com/{updater.REPO}">github.com/{updater.REPO}</a></p>'
            "<p>MIT licence · made with Python, Qt (PySide6), pyqtgraph and NumPy</p>")

    def show_log(self):
        path = crash.log_path()
        if not os.path.exists(path):
            open(path, "a").close()
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def help(self):
        d = QDialog(self)
        d.setWindowTitle("Formula help")
        t = QPlainTextEdit(HELP)
        t.setReadOnly(True)
        t.setFont(QFont("monospace"))
        QVBoxLayout(d).addWidget(t)
        d.resize(640, 520)
        d.exec()

    def open_settings(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open settings", "", "Blob settings (*.json)")
        if path:
            try:
                self.form.load(json.load(open(path)))
            except (OSError, ValueError) as err:
                QMessageBox.warning(self, APP, f"Couldn't open settings:\n{err}")

    def save_settings(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save settings", "blob.json",
                                              "Blob settings (*.json)")
        if path:
            with open(path, "w") as f:
                json.dump(self.s, f, indent=2)

    def export(self):
        if self.timer.isActive() or not self.plan or self.plan.settings != self.s:
            # make sure we export exactly what's shown for the current settings
            try:
                self.plan = build_plan(dict(self.s))
            except PlanError as err:
                QMessageBox.warning(self, APP, str(err))
                return
        plan = self.plan
        try:
            ext, data, secs, problems = gcode.export(plan, png=self.preview.png())
        except (OSError, ValueError) as err:
            QMessageBox.warning(self, APP, f"Couldn't make the print file:\n{err}")
            return
        if problems:
            msg = "The safety check found problems:\n\n" + "\n".join(problems[:10])
            if QMessageBox.warning(self, APP, msg + "\n\nSave anyway?",
                                   QMessageBox.Save | QMessageBox.Cancel) != QMessageBox.Save:
                return
        name = "stl" if self.s["source"] == "stl" else "blob"
        if self.s["source"] == "stl" and self.s["stl_path"]:
            name = os.path.splitext(os.path.basename(self.s["stl_path"]))[0]
        default = os.path.join(self.export_dir,
                               f"blob_{name}_{self.s['printer']}{ext}")
        path, _ = QFileDialog.getSaveFileName(self, "Save print file", default,
                                              f"Print file (*{ext})")
        if not path:
            return
        if not path.endswith(ext):
            path += ext
        with open(path, "wb") as f:
            f.write(data)
        self.export_dir = os.path.dirname(path)
        h, m = divmod(int(secs // 60), 60)
        QMessageBox.information(
            self, APP, f"Saved {os.path.basename(path)}\n\n{plan.count:,} blobs, "
                       f"about {h} h {m:02d} min.\nSafety check: "
                       f"{'passed' if not problems else 'saved with warnings'}.")

    # --- config ---
    def _load_config(self):
        try:
            data = json.load(open(config_path()))
            if "profile" not in data:  # saved before the shape builder existed
                data["source"] = "easy"
            data = {k: v for k, v in data.items() if k in FIELDS or k == "_export_dir"}
            return data
        except (OSError, ValueError):
            return {}

    # --- updates ---
    def _update_prefs(self):
        return updater.Prefs(os.path.join(os.path.dirname(config_path()), "updates.json"))

    def check_updates(self, asked=False):
        """Look for a newer release in the background (asked=False: the daily
        automatic check, which stays quiet unless there is something new)."""
        prefs = self._update_prefs()
        if not asked and not prefs.due():
            return
        prefs.set("last_check", time.time())
        if not hasattr(self, "_ubridge"):
            self._ubridge = Bridge()
            self._ubridge.update_found.connect(self._update_found)

        def work():
            try:
                self._ubridge.update_found.emit(updater.latest_release(), None, asked)
            except Exception as err:  # offline, GitHub down, ...
                self._ubridge.update_found.emit(None, err, asked)
        threading.Thread(target=work, daemon=True).start()

    def _update_found(self, rel, err, asked):
        prefs = self._update_prefs()
        if err or not rel:
            if asked:
                QMessageBox.warning(self, APP, f"Couldn't check for updates:\n{err}")
            return
        new = updater.is_newer(rel["version"])
        if not new or (not asked and prefs.get("skip") == rel["version"]):
            if asked:
                self._update_dialog(rel, newer=False)
            return
        self._update_dialog(rel, newer=True)

    def _update_dialog(self, rel, newer):
        prefs = self._update_prefs()
        kind = updater.install_kind()
        asset = updater.pick_asset(rel, kind)
        d = QDialog(self)
        d.setWindowTitle("Updates")
        lay = QVBoxLayout(d)
        if newer:
            head = (f"<b>Blob Studio {rel['version']} is available.</b> "
                    f"You have {__version__}.")
        else:
            head = f"<b>You have the latest version</b> ({__version__})."
        lay.addWidget(QLabel(head))
        if newer:
            notes = QTextBrowser()
            notes.setOpenExternalLinks(True)
            text = re.sub(r"(?ms)^## Download.*?(?=^## |^\*\*Full Changelog|\Z)", "",
                          rel["notes"]).strip()  # download steps aren't useful here
            notes.setMarkdown(text or "(no notes)")
            notes.setMinimumSize(520, 220)
            lay.addWidget(notes)
            how = {"windows": "The update installs by itself and Blob Studio restarts.",
                   "appimage": "Your AppImage is replaced with the new one and Blob Studio restarts.",
                   "run-user": "The new version installs over this one and Blob Studio restarts.",
                   "run-system": "The new version installs over this one (it asks for your "
                                 "password) and Blob Studio restarts.",
                   "deb": "The new .deb opens in your software installer: click Install there.",
                   "rpm": "The new .rpm opens in your software installer: click Install there.",
                   "source": "You're running from the code: update it with git pull (or "
                             "download from the releases page)."}[kind]
            if not asset and kind != "source":
                how = "There's no download for this system in that release; use the releases page."
            lay.addWidget(QLabel(how))
        auto = QCheckBox("Check for updates when Blob Studio starts")
        auto.setChecked(prefs.get("auto", True))
        auto.toggled.connect(lambda v: prefs.set("auto", v))
        lay.addWidget(auto)
        box = QDialogButtonBox()
        if newer and asset:
            go = box.addButton("Update now", QDialogButtonBox.AcceptRole)
            go.clicked.connect(lambda: (d.accept(), self._download_update(rel, kind, asset)))
        if newer:
            page = box.addButton("Releases page", QDialogButtonBox.HelpRole)
            page.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(rel["url"])))
            skip = box.addButton("Skip this version", QDialogButtonBox.RejectRole)
            skip.clicked.connect(lambda: (prefs.set("skip", rel["version"]), d.reject()))
        close = box.addButton("Later" if newer else "Close", QDialogButtonBox.RejectRole)
        close.clicked.connect(d.reject)
        lay.addWidget(box)
        d.exec()

    def _download_update(self, rel, kind, asset):
        name, url, size, sha = asset
        dest = os.path.join(updater.download_dir(), name)
        prog = QProgressDialog(f"Downloading Blob Studio {rel['version']}…", "Cancel", 0, 100, self)
        prog.setWindowTitle("Updating")
        prog.setMinimumDuration(0)
        prog.setValue(0)
        cancelled = []
        prog.canceled.connect(lambda: cancelled.append(True))
        b = Bridge()
        b.download_progress.connect(
            lambda done, total: prog.setValue(int(100 * done / total)) if total else None)

        def finished(path, err):
            prog.close()
            if isinstance(err, updater.Cancelled):
                return
            if err:
                QMessageBox.warning(self, APP, f"The update didn't download:\n{err}")
                return
            self._install_update(kind, path)
        b.download_done.connect(finished)
        self._dl_bridge = b

        def work():
            try:
                updater.download(url, dest, size, sha, progress=lambda done, total: (
                    b.download_progress.emit(done, total), not cancelled)[1])
                b.download_done.emit(dest, None)
            except BaseException as err:
                b.download_done.emit(None, err)
        threading.Thread(target=work, daemon=True).start()

    def _install_update(self, kind, path):
        self.setEnabled(False)
        QApplication.processEvents()
        try:
            what = updater.install(kind, path)
        except Exception as err:
            self.setEnabled(True)
            QMessageBox.warning(self, APP, f"The update couldn't be installed:\n{err}")
            return
        self.setEnabled(True)
        if what == "opened":
            QMessageBox.information(self, APP, "Finish the update in your software installer, "
                                               "then open Blob Studio again.")
            return
        self.close()  # saves settings
        if what == "restart":
            updater.restart()
        QApplication.quit()

    def closeEvent(self, e):
        try:
            with open(config_path(), "w") as f:
                json.dump(dict(self.s, _export_dir=self.export_dir), f, indent=2)
        except OSError:
            pass
        super().closeEvent(e)


def main():
    if sys.platform.startswith("win"):
        # own taskbar group and icon instead of Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BlobStudio.BlobStudio")
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("BlobStudio")
    app.setDesktopFileName("blob-studio")  # matches the installed menu entry (Wayland icon)
    app.setStyle("Fusion")
    icon = QIcon()
    for name in ("blob-studio.svg", "blob-studio.png"):
        try:
            with resources.as_file(resources.files("blobstudio.icons") / name) as f:
                icon.addFile(str(f))
        except (FileNotFoundError, ModuleNotFoundError):
            pass
    app.setWindowIcon(icon)
    crash.install()
    follow_dark_mode(app)
    w = Main()
    w.show()
    QTimer.singleShot(800, lambda: offer_appimage_menu_entry(w))
    QTimer.singleShot(3000, w.check_updates)  # daily, quiet unless there's a new version
    sys.exit(app.exec())


def follow_dark_mode(app):
    """Installed Linux builds can't load the desktop's own Qt theme plugin (e.g.
    KDE's), so Qt may know the desktop is dark yet still draw light colours.
    If the desktop is dark but the colours are light, switch to dark colours."""
    if not sys.platform.startswith("linux"):
        return
    hints = app.styleHints()
    light = app.palette().window().color().lightness() > 128
    dark = hints.colorScheme() == Qt.ColorScheme.Dark
    if light and not dark:
        try:  # ask the desktop portal, which every modern desktop answers
            from PySide6.QtDBus import QDBusConnection, QDBusMessage
            msg = QDBusMessage.createMethodCall(
                "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.Settings", "ReadOne")
            msg.setArguments(["org.freedesktop.appearance", "color-scheme"])
            reply = QDBusConnection.sessionBus().call(msg, timeout=1000)
            value = reply.arguments()[0] if reply.arguments() else None
            while hasattr(value, "variant"):  # unwrap QDBusVariant
                value = value.variant()
            dark = value == 1  # 1 = prefer dark
        except Exception:
            crash.log.exception("theme: couldn't ask the desktop about dark mode")
    crash.log.info("theme: desktop %s, colours %s", "dark" if dark else "light",
                   "light" if light else "dark")
    if dark and light:
        app.setPalette(dark_palette())


def dark_palette():
    """Dark colours close to KDE's Breeze Dark."""
    from PySide6.QtGui import QPalette
    P, c = QPalette, QColor
    pal = QPalette()
    for role, col in ((P.Window, "#202326"), (P.WindowText, "#fcfcfc"), (P.Base, "#141618"),
                      (P.AlternateBase, "#1d1f22"), (P.ToolTipBase, "#292c30"),
                      (P.ToolTipText, "#fcfcfc"), (P.PlaceholderText, "#a1a9b1"),
                      (P.Text, "#fcfcfc"), (P.Button, "#292c30"), (P.ButtonText, "#fcfcfc"),
                      (P.BrightText, "#ffffff"), (P.Light, "#3b3f44"), (P.Midlight, "#33363b"),
                      (P.Mid, "#232528"), (P.Dark, "#141618"), (P.Shadow, "#0a0b0c"),
                      (P.Highlight, "#3daee9"), (P.HighlightedText, "#fcfcfc"),
                      (P.Link, "#1d99f3"), (P.LinkVisited, "#9b59b6")):
        pal.setColor(role, c(col))
    for role in (P.WindowText, P.Text, P.ButtonText):
        pal.setColor(P.Disabled, role, c("#6e7175"))
    pal.setColor(P.Disabled, P.Highlight, c("#3b3f44"))
    return pal


def offer_appimage_menu_entry(parent):
    """Running as an AppImage: offer once to add Blob Studio to the app menu."""
    appimage = os.environ.get("APPIMAGE")
    if not appimage or not sys.platform.startswith("linux"):
        return
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    desktop = os.path.join(data, "applications", "blob-studio.desktop")
    flag = os.path.join(os.path.dirname(config_path()), "appimage-menu-asked")
    if os.path.exists(flag):
        return
    if os.path.exists(desktop):  # installed some other way (or already added)
        if f'"{appimage}"' in open(desktop, errors="ignore").read():
            return
        if "appimage" not in open(desktop, errors="ignore").read().lower():
            return
    open(flag, "w").close()
    if QMessageBox.question(parent, APP, "Add Blob Studio to your app menu?\n\n"
                            "(If you move this AppImage later, run it once from the new place.)"
                            ) != QMessageBox.Yes:
        return
    icon_dir = os.path.join(data, "icons", "hicolor", "256x256", "apps")
    os.makedirs(icon_dir, exist_ok=True)
    os.makedirs(os.path.dirname(desktop), exist_ok=True)
    try:
        with resources.as_file(resources.files("blobstudio.icons") / "blob-studio.png") as f:
            with open(f, "rb") as src, open(os.path.join(icon_dir, "blob-studio.png"), "wb") as dst:
                dst.write(src.read())
        with open(desktop, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Blob Studio\n"
                    "Comment=Design blob 3D prints and export G-code (AppImage)\n"
                    f'Exec="{appimage}" %f\nIcon=blob-studio\nTerminal=false\n'
                    "Categories=Graphics;3DGraphics;Engineering;\nStartupWMClass=blob-studio\n")
    except OSError as err:
        QMessageBox.warning(parent, APP, f"Couldn't add the menu entry:\n{err}")


if __name__ == "__main__":
    main()
