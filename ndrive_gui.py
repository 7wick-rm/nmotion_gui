#!/usr/bin/env python3
"""
NDrive Z1 Control Panel  v2  -  colourful Tkinter GUI for the NMotion Python SDK (nmotion_transport)

Pure Tkinter (no extra pip packages). Covers EVERY method of the NDrive Z1 firmware 0.3.6 API reference.

Run:
    python3 ndrive_gui.py                 # real hardware
    python3 ndrive_gui.py --demo          # simulated driver, no hardware needed
    python3 ndrive_gui.py --port /dev/ttyACM0 --node 0 --sdk-path ~/nmotion_cli_linux_x86_64_v0-1-7-beta

Python SDK conventions: set methods return a status; get methods return (status, value1, value2, ...).
"""
import argparse
import collections
import csv
import enum
import gc
import glob
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# ======================================================================================
#  THEME
# ======================================================================================
T = dict(
    bg="#0a0e1d", side="#0d1224", panel="#141a31", panel2="#1b2242", field="#0f1428", border="#2a3260",
    text="#eef0ff", muted="#8f97bd", dim="#566091", slate="#3a4372",
    cyan="#22d3ee", blue="#60a5fa", violet="#a78bfa", pink="#f472b6", green="#34d399",
    lime="#a3e635", amber="#fbbf24", orange="#fb923c", red="#f43f5e",
)
GRADS = {
    "cyan": ("#22d3ee", "#3b82f6"), "violet": ("#a78bfa", "#ec4899"), "green": ("#34d399", "#22d3ee"),
    "amber": ("#fbbf24", "#fb7185"), "orange": ("#fb923c", "#f43f5e"), "pink": ("#f472b6", "#a78bfa"),
    "blue": ("#60a5fa", "#a78bfa"), "lime": ("#a3e635", "#34d399"), "red": ("#fb923c", "#f43f5e"),
}
PALETTE = ["cyan", "pink", "amber", "green", "violet", "orange", "blue", "lime"]
FN = {}


def col(x):
    return T.get(x, x)


def _rgb(c):
    c = col(c).lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def mix(a, b, t):
    ra, rb = _rgb(a), _rgb(b)
    return _hex([ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def shade(c, f):
    return mix(c, "#ffffff", f) if f >= 0 else mix(c, "#000000", -f)


def lum(c):
    r, g, b = _rgb(c)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def grad_of(g):
    if isinstance(g, (tuple, list)):
        return col(g[0]), col(g[1])
    a, b = GRADS.get(g, (col(g), col(g)))
    return a, b


def parent_bg(w):
    try:
        return w.cget("bg")
    except Exception:
        return T["panel"]


def init_fonts(root):
    fams = set(tkfont.families(root))
    pick = lambda prefs, d: next((p for p in prefs if p in fams), d)  # noqa: E731
    fam = pick(["Inter", "Ubuntu", "Noto Sans", "Cantarell", "DejaVu Sans"], "TkDefaultFont")
    mono = pick(["Ubuntu Mono", "DejaVu Sans Mono", "Liberation Mono"], "TkFixedFont")
    FN["n"] = tkfont.Font(root=root, family=fam, size=10)
    FN["b"] = tkfont.Font(root=root, family=fam, size=10, weight="bold")
    FN["s"] = tkfont.Font(root=root, family=fam, size=8)
    FN["sb"] = tkfont.Font(root=root, family=fam, size=8, weight="bold")
    FN["h"] = tkfont.Font(root=root, family=fam, size=15, weight="bold")
    FN["big"] = tkfont.Font(root=root, family=fam, size=20, weight="bold")
    FN["mid"] = tkfont.Font(root=root, family=fam, size=12, weight="bold")
    FN["mono"] = tkfont.Font(root=root, family=mono, size=9)


def fmtnum(v, typ="float"):
    if typ == "int":
        return str(int(round(float(v))))
    v = float(v)
    if v == 0:
        return "0"
    a = abs(v)
    s = "%.1f" % v if a >= 100 else "%.2f" % v if a >= 1 else "%.4f" % v if a >= 1e-3 else "%.3g" % v
    if "e" in s:
        return s
    return s.rstrip("0").rstrip(".") if "." in s else s


def nice_step(span, n):
    raw = max(span, 1e-12) / max(1, n)
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def nice_ticks(lo, hi, n=4):
    step = nice_step(hi - lo, n)
    t, out = math.ceil(lo / step) * step, []
    while t <= hi + 1e-12:
        out.append(t)
        t += step
    return out, step


def tick_label(v, step):
    if abs(v) < step * 1e-6:
        return "0"
    dec = max(0, -int(math.floor(math.log10(step))))
    return "%.*f" % (min(dec, 6), v)


def rrect(c, x1, y1, x2, y2, r=8, **kw):
    r = max(1, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2, x1, y2,
           x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


# ======================================================================================
#  CUSTOM WIDGETS
# ======================================================================================
class FancyButton(tk.Canvas):
    """Rounded, glossy button with hover / press feedback."""

    def __init__(self, parent, text, command=None, color="cyan", width=None, height=34, radius=10, font="b", bg=None):
        self.label, self.cmd, self.base = text, command, col(color)
        self.bh, self.r, self.fnt = height, radius, FN[font]
        self.enabled, self.hov, self.down = True, False, False
        self.wd = max(width or 0, self.fnt.measure(text) + 34)
        super().__init__(parent, width=self.wd, height=height + 4, bg=bg or parent_bg(parent),
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Enter>", lambda e: self._st(hov=True))
        self.bind("<Leave>", lambda e: self._st(hov=False, down=False))
        self.bind("<ButtonPress-1>", lambda e: self._st(down=True))
        self.bind("<ButtonRelease-1>", self._rel)
        self.bind("<Configure>", self._resize)
        self._draw()

    def _st(self, **kw):
        self.hov = kw.get("hov", self.hov)
        self.down = kw.get("down", self.down)
        self._draw()

    def _resize(self, e):
        if e.width != self.wd:
            self.wd = e.width
            self._draw()

    def _rel(self, e):
        was = self.down
        self._st(down=False)
        if was and self.enabled and 0 <= e.x <= self.wd and 0 <= e.y <= self.bh + 4 and self.cmd:
            self.cmd()

    def set_text(self, t):
        self.label = t
        self._draw()

    def set_color(self, c):
        self.base = col(c)
        self._draw()

    def set_enabled(self, on):
        self.enabled = on
        self.config(cursor="hand2" if on else "arrow")
        self._draw()

    def _draw(self):
        c, w, h = self, self.wd, self.bh
        c.delete("all")
        base = self.base if self.enabled else T["slate"]
        top = shade(base, -0.18) if self.down and self.enabled else shade(base, 0.16) if self.hov and self.enabled else base
        oy = 1 if self.down else 0
        rrect(c, 2, 4, w - 2, h + 2, self.r, fill=shade(base, -0.62), outline="")
        rrect(c, 2, 2 + oy, w - 2, h + oy, self.r, fill=top, outline="")
        c.create_line(self.r + 3, 4 + oy, w - self.r - 3, 4 + oy, fill=shade(top, 0.38))
        fg = T["bg"] if lum(top) > 0.5 and self.enabled else (T["text"] if self.enabled else T["dim"])
        c.create_text(w / 2, h / 2 + 1 + oy, text=self.label, font=self.fnt, fill=fg)


class ToggleChip(tk.Canvas):
    """Pill that toggles on/off (used as radio chips and filter chips)."""

    def __init__(self, parent, text, color="cyan", on=False, command=None, font="s"):
        self.label, self.color, self.on, self.cmd, self.fnt = text, col(color), on, command, FN[font]
        w = self.fnt.measure(text) + 26
        super().__init__(parent, width=w, height=26, bg=parent_bg(parent), highlightthickness=0, cursor="hand2")
        self.bind("<Button-1>", lambda e: self.cmd and self.cmd(self))
        self.bind("<Enter>", lambda e: self._draw(True))
        self.bind("<Leave>", lambda e: self._draw(False))
        self._draw()

    def set_on(self, on):
        self.on = on
        self._draw()

    def _draw(self, hov=False):
        self.delete("all")
        w = int(self["width"])
        if self.on:
            rrect(self, 1, 2, w - 1, 24, 11, fill=self.color, outline="")
            self.create_text(w / 2, 13, text=self.label, font=FN["sb"], fill=T["bg"])
        else:
            rrect(self, 1, 2, w - 1, 24, 11, fill=mix(self.color, T["panel"], 0.86 if not hov else 0.74),
                  outline=mix(self.color, T["panel"], 0.55))
            self.create_text(w / 2, 13, text=self.label, font=FN["s"], fill=mix(self.color, T["text"], 0.35))


class Toggle(tk.Canvas):
    """Animated on/off switch."""

    def __init__(self, parent, value=False, command=None, color="green"):
        super().__init__(parent, width=46, height=24, bg=parent_bg(parent), highlightthickness=0, cursor="hand2")
        self.on, self.cmd, self.color = bool(value), command, col(color)
        self.pos = 1.0 if self.on else 0.0
        self.bind("<Button-1>", lambda e: self.set(not self.on))
        self._draw()

    def get(self):
        return self.on

    def set(self, v, silent=False):
        v = bool(v)
        changed = v != self.on
        self.on = v
        self._anim()
        if changed and self.cmd and not silent:
            self.cmd(v)

    def _anim(self):
        target = 1.0 if self.on else 0.0
        if abs(self.pos - target) > 0.01:
            self.pos += (target - self.pos) * 0.5
            self._draw()
            self.after(16, self._anim)
        else:
            self.pos = target
            self._draw()

    def _draw(self):
        self.delete("all")
        rrect(self, 1, 2, 45, 22, 10, fill=mix(T["slate"], self.color, self.pos), outline="")
        x = 12 + 22 * self.pos
        self.create_oval(x - 8, 4, x + 8, 20, fill="#ffffff" if self.on else "#c9cff0", outline="")


class Chip(tk.Canvas):
    """Soft status chip:  ● TEXT"""

    def __init__(self, parent, text="", color="dim", bg=None):
        self.txt, self.c = text, col(color)
        super().__init__(parent, width=10, height=26, bg=bg or parent_bg(parent), highlightthickness=0)
        self._draw()

    def set(self, text, color=None):
        self.txt = text
        if color:
            self.c = col(color)
        self._draw()

    def _draw(self):
        self.delete("all")
        w = FN["sb"].measure(self.txt) + 36
        self.config(width=w)
        bg = self["bg"]
        rrect(self, 1, 2, w - 1, 24, 11, fill=mix(self.c, bg, 0.82), outline=mix(self.c, bg, 0.45))
        self.create_oval(10, 9, 17, 16, fill=self.c, outline="")
        self.create_text(23, 13, text=self.txt, font=FN["sb"], fill=self.c, anchor="w")


class GradientBar(tk.Canvas):
    def __init__(self, parent, height=4, stops=("cyan", "violet", "pink", "amber")):
        super().__init__(parent, height=height, bg=T["bg"], highlightthickness=0)
        self.stops = [col(s) for s in stops]
        self.bind("<Configure>", self._d)

    def _d(self, e):
        self.delete("all")
        n = 80
        for i in range(n):
            p = i / (n - 1) * (len(self.stops) - 1)
            k = min(int(p), len(self.stops) - 2)
            self.create_rectangle(e.width * i / n, 0, e.width * (i + 1) / n + 1, 6,
                                  fill=mix(self.stops[k], self.stops[k + 1], p - k), outline="")


class FlowFrame(tk.Frame):
    """Wraps its children onto new lines like text."""

    def __init__(self, parent, px=4, py=4):
        super().__init__(parent, bg=parent_bg(parent))
        self.items, self.px, self.py = [], px, py
        self.bind("<Configure>", self._lay)

    def add(self, w):
        self.items.append(w)
        self._lay()

    def _lay(self, e=None):
        W = self.winfo_width()
        x = y = rowh = 0
        for w in self.items:
            ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
            if x + ww > W and x > 0:
                x, y, rowh = 0, y + rowh + self.py, 0
            w.place(x=x, y=y)
            x += ww + self.px
            rowh = max(rowh, wh)
        if int(self.cget("height") or 0) != y + rowh:
            self.config(height=y + rowh)


class FunSlider(tk.Canvas):
    """Gradient slider with glowing knob and value bubble. Double-click resets. Ctrl+wheel = fine step."""
    PAD = 22

    def __init__(self, parent, lo, hi, value=0.0, typ="float", log=False, grad="cyan", command=None,
                 release=None, default=None, snap_zero=True, height=58):
        super().__init__(parent, height=height, bg=parent_bg(parent), highlightthickness=0, cursor="hand2")
        self.lo, self.hi, self.typ, self.log = float(lo), float(hi), typ, log
        self.g1, self.g2 = grad_of(grad)
        self.cmd, self.rel = command, release
        self.dflt = value if default is None else default
        self.snap = snap_zero
        self.drag = False
        self.v = self._clamp(value)
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._reset)
        for ev, d in (("<Control-Button-4>", 1), ("<Control-Button-5>", -1)):
            self.bind(ev, lambda e, d=d: self._wheel(d))
        self.bind("<Control-MouseWheel>", lambda e: self._wheel(1 if e.delta > 0 else -1))
        self._draw()

    # --- value mapping
    def _clamp(self, v):
        return max(self.lo, min(self.hi, float(v)))

    def _frac(self, v):
        if self.hi == self.lo:
            return 0.0
        if self.log:
            lo, hi = math.log10(self.lo), math.log10(self.hi)
            return (math.log10(max(self.lo, min(self.hi, v))) - lo) / (hi - lo)
        return (self._clamp(v) - self.lo) / (self.hi - self.lo)

    def _val(self, f):
        f = max(0.0, min(1.0, f))
        if self.log:
            lo, hi = math.log10(self.lo), math.log10(self.hi)
            v = 10 ** (lo + (hi - lo) * f)
            return float("%.3g" % v)
        v = self.lo + (self.hi - self.lo) * f
        if self.typ == "int":
            return float(round(v))
        if self.snap and self.lo < 0 < self.hi and abs(v) < (self.hi - self.lo) * 0.012:
            return 0.0
        return float("%.5g" % v)

    # --- api
    def get(self):
        return int(round(self.v)) if self.typ == "int" else self.v

    def set(self, v, silent=True):
        self.v = self._clamp(v)
        self._draw()
        if not silent and self.cmd:
            self.cmd(self.get())

    def set_range(self, lo, hi):
        if hi > lo and (not self.log or lo > 0):
            self.lo, self.hi = float(lo), float(hi)
            self.v = self._clamp(self.v)
            self._draw()

    # --- events
    def _x_to_val(self, x):
        w = max(self.winfo_width(), 160)
        return self._val((x - self.PAD) / (w - 2 * self.PAD))

    def _press(self, e):
        self.drag = True
        self._move(e.x)

    def _motion(self, e):
        if self.drag:
            self._move(e.x)

    def _move(self, x):
        v = self._x_to_val(x)
        if v != self.v:
            self.v = v
            self._draw()
            if self.cmd:
                self.cmd(self.get())
        else:
            self._draw()

    def _release(self, e):
        self.drag = False
        self._draw()
        if self.rel:
            self.rel(self.get())

    def _reset(self, e):
        self.v = self._clamp(self.dflt)
        self._draw()
        if self.cmd:
            self.cmd(self.get())
        if self.rel:
            self.rel(self.get())

    def _wheel(self, d):
        step = 1.0 if self.typ == "int" else (self.hi - self.lo) / 200.0
        if self.log:
            self.v = self._clamp(self.v * (1.05 ** d))
        else:
            self.v = self._clamp(self.v + d * step)
        self._draw()
        if self.cmd:
            self.cmd(self.get())
        if hasattr(self, "_wj"):
            self.after_cancel(self._wj)
        self._wj = self.after(300, lambda: self.rel and self.rel(self.get()))
        return "break"

    # --- drawing
    def _draw(self):
        c = self
        c.delete("all")
        w, h = max(self.winfo_width(), 160), int(self["height"])
        x1, x2, cy, th = self.PAD, w - self.PAD, h * 0.64, 8
        fr = self._frac(self.v)
        kx = x1 + (x2 - x1) * fr
        rrect(c, x1 - 3, cy - th / 2 - 2, x2 + 3, cy + th / 2 + 2, 7, fill=T["field"], outline=T["border"])
        bip = (not self.log) and self.lo < 0 < self.hi
        zx = x1 + (x2 - x1) * self._frac(0) if bip else x1
        a, b = sorted((zx, kx))
        if b - a > 1:
            n = max(2, int((b - a) / 5))
            for i in range(n):
                xa, xb = a + (b - a) * i / n, a + (b - a) * (i + 1) / n + 1
                c.create_rectangle(xa, cy - th / 2, xb, cy + th / 2, outline="",
                                   fill=mix(self.g1, self.g2, (xa - x1) / max(1, x2 - x1)))
        for i in range(11):
            x = x1 + (x2 - x1) * i / 10
            c.create_line(x, cy + 9, x, cy + (14 if i % 5 == 0 else 11), fill=T["dim"])
        c.create_text(x1, h - 5, text=fmtnum(self.lo, self.typ), anchor="w", font=FN["s"], fill=T["dim"])
        c.create_text(x2, h - 5, text=fmtnum(self.hi, self.typ), anchor="e", font=FN["s"], fill=T["dim"])
        if bip:
            c.create_line(zx, cy - 9, zx, cy + 9, fill=T["muted"])
        kc = mix(self.g1, self.g2, fr)
        g = 13 if self.drag else 10
        c.create_oval(kx - g - 5, cy - g - 5, kx + g + 5, cy + g + 5, fill=mix(kc, T["bg"], 0.82), outline="")
        c.create_oval(kx - g, cy - g, kx + g, cy + g, fill="#ffffff", outline="")
        c.create_oval(kx - g + 4, cy - g + 4, kx + g - 4, cy + g - 4, fill=kc, outline="")
        txt = fmtnum(self.v, self.typ)
        tw = FN["sb"].measure(txt) + 16
        bx = max(tw / 2 + 2, min(w - tw / 2 - 2, kx))
        rrect(c, bx - tw / 2, cy - 36, bx + tw / 2, cy - 17, 8, fill=kc, outline="")
        c.create_polygon(kx - 5, cy - 18, kx + 5, cy - 18, kx, cy - 12, fill=kc, outline="")
        c.create_text(bx, cy - 26.5, text=txt, font=FN["sb"], fill=T["bg"] if lum(kc) > 0.45 else T["text"])


class ArcGauge(tk.Canvas):
    """Speedometer-style gauge, zero at the top, auto-scaling span."""

    def __init__(self, parent, title, unit, grad="cyan", min_span=1.0, width=210, height=165):
        super().__init__(parent, width=width, height=height, bg=parent_bg(parent), highlightthickness=0)
        self.title, self.unit, self.min_span = title, unit, min_span
        self.g1, self.g2 = grad_of(grad)
        self.span, self.v = min_span, 0.0
        self.peaks = collections.deque(maxlen=150)
        self._draw()

    def set(self, v):
        self.v = v
        self.peaks.append(abs(v))
        want = max(self.min_span, max(self.peaks) * 1.15)
        mag = 10 ** math.floor(math.log10(want))
        want = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= want)
        self.span = want if want > self.span else self.span + (want - self.span) * 0.08
        self._draw()

    def _draw(self):
        c = self
        c.delete("all")
        w, h = int(self["width"]), int(self["height"])
        cx, cy, r = w / 2, h * 0.58, min(w / 2 - 18, h * 0.5)
        box = (cx - r, cy - r, cx + r, cy + r)
        c.create_arc(*box, start=225, extent=-270, style="arc", width=14, outline=T["field"])
        fr = max(-1.0, min(1.0, self.v / self.span))
        if abs(fr) > 0.002:
            colr = mix(self.g1, self.g2, abs(fr)) if fr >= 0 else mix("#f472b6", "#a78bfa", abs(fr))
            c.create_arc(*box, start=90, extent=-135 * fr, style="arc", width=14, outline=colr)
            ang = math.radians(90 - 135 * fr)
            tx, ty = cx + r * math.cos(ang), cy - r * math.sin(ang)
            c.create_oval(tx - 8, ty - 8, tx + 8, ty + 8, fill="#ffffff", outline="")
            c.create_oval(tx - 4, ty - 4, tx + 4, ty + 4, fill=colr, outline="")
        else:
            c.create_oval(cx - 4, cy - r - 4, cx + 4, cy - r + 4, fill=T["muted"], outline="")
        c.create_text(cx, cy - 4, text=fmtnum(self.v), font=FN["big"], fill=T["text"])
        c.create_text(cx, cy + 20, text=self.unit, font=FN["s"], fill=T["muted"])
        c.create_text(cx, h - 8, text=self.title, font=FN["sb"], fill=self.g1)
        c.create_text(cx - r * 0.72, cy + r * 0.78, text="-" + fmtnum(self.span), font=FN["s"], fill=T["dim"])
        c.create_text(cx + r * 0.72, cy + r * 0.78, text="+" + fmtnum(self.span), font=FN["s"], fill=T["dim"])


class NavItem(tk.Canvas):
    def __init__(self, parent, text, color, command):
        super().__init__(parent, width=196, height=42, bg=T["side"], highlightthickness=0, cursor="hand2")
        self.label, self.c, self.cmd, self.sel, self.hov = text, col(color), command, False, False
        self.bind("<Button-1>", lambda e: self.cmd())
        self.bind("<Enter>", lambda e: self._h(True))
        self.bind("<Leave>", lambda e: self._h(False))
        self._draw()

    def _h(self, v):
        self.hov = v
        self._draw()

    def select(self, v):
        self.sel = v
        self._draw()

    def _draw(self):
        self.delete("all")
        if self.sel:
            rrect(self, 8, 3, 188, 39, 12, fill=T["panel2"], outline="")
            rrect(self, 8, 9, 12, 33, 2, fill=self.c, outline="")
        elif self.hov:
            rrect(self, 8, 3, 188, 39, 12, fill=mix(T["panel2"], T["side"], 0.5), outline="")
        self.create_oval(24, 15, 36, 27, fill=self.c if self.sel or self.hov else mix(self.c, T["side"], 0.45), outline="")
        self.create_text(48, 21, text=self.label, anchor="w", font=FN["b"] if self.sel else FN["n"],
                         fill=T["text"] if self.sel else T["muted"])


def mk_entry(parent, var=None, width=10, justify="left", small=False, readonly=False):
    e = tk.Entry(parent, textvariable=var, width=width, bg=T["field"], fg=T["text"], insertbackground=T["cyan"],
                 relief="flat", highlightthickness=1, highlightbackground=T["border"], highlightcolor=T["cyan"],
                 font=FN["s"] if small else FN["n"], justify=justify, disabledbackground=T["field"],
                 disabledforeground=T["muted"], readonlybackground=T["field"], selectbackground=T["cyan"],
                 selectforeground=T["bg"])
    if readonly:
        e.config(state="readonly")
    return e


def lbl(parent, text, kind="n", color=None, **kw):
    fg = {"n": T["text"], "m": T["muted"], "d": T["dim"]}.get(kind, T["text"])
    font = {"n": FN["n"], "m": FN["s"], "d": FN["s"], "b": FN["b"], "h": FN["h"], "mid": FN["mid"]}.get(kind, FN["n"])
    if kind == "b":
        fg = T["text"]
    return tk.Label(parent, text=text, bg=parent_bg(parent), fg=col(color) if color else fg, font=font, **kw)


def make_card(parent, title=None, accent="cyan", pad=14, subtitle=None):
    outer = tk.Frame(parent, bg=T["panel"], highlightthickness=1, highlightbackground=T["border"])
    strip = tk.Frame(outer, bg=col(accent), height=3)
    strip.pack(fill="x")
    inner = tk.Frame(outer, bg=T["panel"])
    inner.pack(fill="both", expand=True, padx=pad, pady=(pad - 3, pad))
    if title:
        tk.Label(inner, text=title, bg=T["panel"], fg=col(accent), font=FN["b"], anchor="w").pack(fill="x")
    if subtitle:
        tk.Label(inner, text=subtitle, bg=T["panel"], fg=T["muted"], font=FN["s"], anchor="w", justify="left").pack(fill="x")
    body = tk.Frame(inner, bg=T["panel"])
    body.pack(fill="both", expand=True, pady=(8 if title else 0, 0))
    outer.strip = strip
    return outer, body


class ScrollFrame(tk.Frame):
    def __init__(self, parent, bg=None):
        bg = bg or T["bg"]
        super().__init__(parent, bg=bg)
        self.cv = tk.Canvas(self, bg=bg, highlightthickness=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.inner = tk.Frame(self.cv, bg=bg)
        self.win = self.cv.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width))
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)


# ======================================================================================
#  LIVE PLOT  (stacked lanes, overlay of setpoint vs measured, hover cursor)
# ======================================================================================
class LivePlot(tk.Canvas):
    def __init__(self, parent, app, lanes_fn, window=20, bg=None):
        super().__init__(parent, bg=bg or T["panel"], highlightthickness=0)
        self.app, self.lanes_fn, self.win_s = app, lanes_fn, window
        self.paused, self.frozen, self.hx = False, None, None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", lambda e: self._hover(None))
        app.plots.append(self)

    def set_window(self, s):
        self.win_s = s
        self.redraw()

    def set_paused(self, p):
        self.paused = p
        self.frozen = self.app.last_t if p else None
        self.redraw()

    def _hover(self, e):
        self.hx = e.x if e is not None else None
        self.redraw()

    def redraw(self):
        c = self
        c.delete("all")
        W, H = c.winfo_width(), c.winfo_height()
        if W < 160 or H < 90:
            return
        app = self.app
        lanes = [ln for ln in self.lanes_fn() if ln]
        if not lanes or app.last_t is None:
            c.create_text(W / 2, H / 2, fill=T["muted"], font=FN["n"], justify="center",
                          text="Waiting for data...\nConnect to a driver and keep 'Poll live data' on (Monitor tab).")
            return
        now = self.frozen if (self.paused and self.frozen) else app.last_t
        t0 = now - self.win_s
        L, R, Tp, B, gap = 62, 92, 6, 22, 8
        n = len(lanes)
        lh = (H - Tp - B - gap * (n - 1)) / n
        px1, px2 = L, W - R
        X = lambda t: px1 + (t - t0) / self.win_s * (px2 - px1)  # noqa: E731
        hover_t = t0 + (self.hx - px1) / (px2 - px1) * self.win_s if self.hx is not None and px1 <= self.hx <= px2 else None
        for li, lane in enumerate(lanes):
            y0 = Tp + li * (lh + gap)
            y1 = y0 + lh
            rrect(c, 4, y0, W - 4, y1, 10, fill=T["field"], outline=T["border"])
            data = {}
            for name in lane:
                pts = []
                for tt, vv in reversed(app.history.get(name, ())):
                    if tt < t0:
                        break
                    if tt <= now + 1e-6:
                        pts.append((tt, vv))
                pts.reverse()
                data[name] = pts
            allv = [v for p in data.values() for _, v in p]
            if allv:
                lo, hi = min(allv), max(allv)
                if hi - lo < 1e-9:
                    m = abs(lo) * 0.05 + 0.5
                    lo, hi = lo - m, hi + m
                pad = (hi - lo) * 0.12
                lo, hi = lo - pad, hi + pad
            else:
                lo, hi = -1, 1
            top, bot = y0 + 22, y1 - 8
            Y = lambda v, lo=lo, hi=hi, top=top, bot=bot: bot - (v - lo) / (hi - lo) * (bot - top)  # noqa: E731
            ticks, step = nice_ticks(lo, hi, 3)
            for tv in ticks:
                yy = Y(tv)
                if top - 2 <= yy <= bot + 2:
                    c.create_line(px1, yy, px2, yy, fill=T["panel2"])
                    c.create_text(px1 - 8, yy, text=tick_label(tv, step), anchor="e", font=FN["s"], fill=T["dim"])
            for k in range(1, 5):
                xx = px1 + (px2 - px1) * k / 5
                c.create_line(xx, top, xx, bot, fill=mix(T["panel2"], T["field"], 0.5))
            lx = 14
            for si, name in enumerate(lane):
                colr, dash = app.series_style(name)
                c.create_oval(lx, y0 + 8, lx + 8, y0 + 16, fill=colr, outline="")
                short = name if len(lane) == 1 else name.split(" [")[0]
                c.create_text(lx + 13, y0 + 12, text=short, anchor="w", font=FN["sb"], fill=T["text"])
                lx += FN["sb"].measure(short) + 34
                pts = data[name]
                if len(pts) >= 2:
                    stride = len(pts) // 700 + 1
                    sp = pts[::stride] + ([pts[-1]] if (len(pts) - 1) % stride else [])
                    flat = []
                    for tt, vv in sp:
                        flat += [X(tt), Y(vv)]
                    if si == 0 and len(lane) == 1 and not dash:
                        c.create_polygon([flat[0], bot] + flat + [flat[-2], bot], fill=mix(colr, T["field"], 0.45),
                                         outline="", stipple="gray25")
                    c.create_line(*flat, fill=colr, width=2, dash=(5, 3) if dash else (), capstyle="round", joinstyle="round")
                if pts:
                    lt, lv = pts[-1]
                    c.create_oval(X(lt) - 4, Y(lv) - 4, X(lt) + 4, Y(lv) + 4, fill=colr, outline="#ffffff")
                    c.create_text(W - R + 14, y0 + 30 + si * 24, text=fmtnum(lv), anchor="w", font=FN["mid"], fill=colr)
                else:
                    c.create_text(W - R + 14, y0 + 30 + si * 24, text="-", anchor="w", font=FN["mid"], fill=T["dim"])
            if hover_t is not None:
                c.create_line(self.hx, y0 + 18, self.hx, y1 - 4, fill=T["muted"], dash=(2, 3))
                for name in lane:
                    pts = data[name]
                    if pts:
                        tt, vv = min(pts, key=lambda p: abs(p[0] - hover_t))
                        colr, _ = app.series_style(name)
                        c.create_oval(X(tt) - 4, Y(vv) - 4, X(tt) + 4, Y(vv) + 4, outline="#ffffff", fill=colr)
                        txt = fmtnum(vv)
                        tw = FN["sb"].measure(txt) + 10
                        bx = min(px2 - tw, max(px1, X(tt) + 8))
                        rrect(c, bx, Y(vv) - 22, bx + tw, Y(vv) - 6, 6, fill=colr, outline="")
                        c.create_text(bx + tw / 2, Y(vv) - 14, text=txt, font=FN["sb"], fill=T["bg"])
        for k in range(6):
            xx = px1 + (px2 - px1) * k / 5
            tv = -self.win_s * (5 - k) / 5
            c.create_text(xx, H - 10, text="now" if k == 5 else "%gs" % round(tv, 1), font=FN["s"], fill=T["dim"])
        if hover_t is not None:
            c.create_text(self.hx, H - 10, text="%.1fs" % (hover_t - now), font=FN["sb"], fill=T["cyan"])
        if self.paused:
            rrect(c, W - R - 4, 2, W - 6, 2 + 18, 8, fill=T["amber"], outline="")
            c.create_text(W - R + 38 - 4, 11, text="PAUSED", font=FN["sb"], fill=T["bg"])


# ======================================================================================
#  API TABLES  (from the NDrive Z1 firmware 0.3.6 API reference)
# ======================================================================================
STATUS_NAMES = {0: "OK", 1: "ERROR", 2: "TIMEOUT", 3: "INVALID_ID",
                4: "DEVICE_NOT_CONNECTED", 5: "INTERFACE_NOT_UP", 6: "WRONG_ARGUMENT"}

# every method documented in the 0.3.6 API reference (used by the coverage check)
DOC_METHODS = """clearDriverErrors clearMAxxxOffAxisCalibration configureMotorEncoder configureOutputEncoder
disableBrakeResistor disableMotorThermalLimit disableOutputEncoder emergencyStop enableBrakeResistor
enableMotorThermalLimit enterDFUMode eraseConfigurations flash getBrakeCurrent getBrakeResistorState getBusCurrent
getBusVoltage getCANBaudRate getCANCommunicationStatus getControllerMode getControllerState
getCurrentControllerBandwidth getCurrentControllerGains getCurrentFilter getDCBusTripLevels getDCCalibPhaseCurrents
getDebugErrorCode getDriverFault getDriverTemperature getEncoderDataFilter getErrorCode getFirmwareCommit
getFirmwareVersion getGearBoxParameters getHallEncoderState getHallEncoderStateCounts getHardwareVersion
getIdqCurrents getMAxxxBCTValue getMAxxxFilterWindow getMAxxxSPIRegister getMAxxxTrimmingSettings
getMotorAcceleration getMotorCalibrationParameters getMotorEncoderBandwidth getMotorEncoderConfiguration
getMotorEncoderRawData getMotorEncoderState getMotorParameters getMotorPhaseCurrents getMotorPhaseParameters
getMotorPosition getMotorState getMotorTemperature getMotorThermistorConfiguration getMotorTorque
getMotorTorqueLimit getMotorType getMotorVelocity getNodeId getOutputAcceleration getOutputEncoderConfiguration
getOutputEncoderRawData getOutputEncoderState getOutputPosition getOutputTorque getOutputVelocity
getPositionControllerGain getRegenCurrentTripLevel getStartupConfigs getTrajectoryDoneStatus
getVelocityControllerGains getZeroPosition importConfiguration isConnected rebootDriver runCalibrationSequence
runEncoderCalibration runEncoderIndexSearch runEncoderMatching runMAxxxOffAxisCalibration saveConfigurations
setCANBaudRate setCurrentControllerBandwidth setCurrentFilter setCurrentPositionAs setCurrentPositionToZero
setDCBusTripLevels setDeviceToActive setDeviceToIdle setEncoderDataFilter setGearBoxParameters setMAxxxBCTValue
setMAxxxFilterWindow setMAxxxSPIRegister setMAxxxTrimmingSettings setMotorCalibrationParameters
setMotorEncoderBandwidth setMotorParameters setMotorPhaseParameters setMotorThermistorParameters
setMotorTorqueLimit setMotorType setNodeId setOpenLoopPositionControl setOpenLoopVelocityControl
setOutputLogStream setPositionControl setPositionControlWithFeedForward setPositionControllerGain
setRegenCurrentTripLevel setScurveTrajectoryControl setSensorlessVelocityControl setStartupConfigs
setTorqueControl setTorqueRampControl setTrapezoidalTrajectoryControl setVelocityControl
setVelocityControlWithFeedForward setVelocityControllerGains""".split()

GETTERS = {
    "getBrakeCurrent": ["brake_current"],
    "getBrakeResistorState": ["enable", "brake_resistance_value", "armed", "saturated"],
    "getBusCurrent": ["ibus"], "getBusVoltage": ["vbus_voltage"], "getCANBaudRate": ["baud_rate"],
    "getCANCommunicationStatus": ["connected_to_master", "receiving_heartbeat"],
    "getControllerMode": ["control_mode"], "getControllerState": ["controller_state"],
    "getCurrentControllerBandwidth": ["bandwidth"], "getCurrentControllerGains": ["p_gain", "i_gain"],
    "getCurrentFilter": ["current_filter"], "getDCBusTripLevels": ["undervoltage_level", "overvoltage_level"],
    "getDCCalibPhaseCurrents": ["phA", "phB", "phC"],
    "getDebugErrorCode": ["system", "axis", "motor", "encoder", "controller", "driver"],
    "getDriverFault": ["driver_error"], "getDriverTemperature": ["driver_temperature"],
    "getEncoderDataFilter": ["encoder_data_filter"], "getErrorCode": ["error_code"],
    "getFirmwareCommit": ["commit"], "getFirmwareVersion": ["major", "minor", "revision"],
    "getGearBoxParameters": ["gear_ratio"], "getHallEncoderState": ["hall_state"],
    "getHallEncoderStateCounts": ["h0", "h1", "h2", "h3", "h4", "h5", "h6", "h7"],
    "getHardwareVersion": ["tag", "major", "minor", "variant"], "getIdqCurrents": ["id_current", "iq_current"],
    "getMotorAcceleration": ["motor_acceleration"],
    "getMotorCalibrationParameters": ["motor_calib_voltage", "motor_calib_current"],
    "getMotorEncoderBandwidth": ["bandwidth"],
    "getMotorEncoderConfiguration": ["encoder_type", "resolution_param", "use_index"],
    "getMotorEncoderRawData": ["encoder_data"],
    "getMotorEncoderState": ["index_found", "is_ready", "is_hall_calibrated"],
    "getMotorParameters": ["pole_pairs", "kV_rating", "current_limit"],
    "getMotorPhaseCurrents": ["phA", "phB", "phC"],
    "getMotorPhaseParameters": ["phase_resistance", "phase_inductance"],
    "getMotorPosition": ["motor_position"], "getMotorState": ["is_calibrated", "is_armed"],
    "getMotorTemperature": ["motor_temperature"],
    "getMotorThermistorConfiguration": ["enable", "r_ref", "beta", "upper_limit", "lower_limit"],
    "getMotorTorque": ["rotor_torque"], "getMotorTorqueLimit": ["torque_limit"], "getMotorType": ["motor_type"],
    "getMotorVelocity": ["motor_velocity"], "getNodeId": ["node_id"],
    "getOutputAcceleration": ["output_acceleration"],
    "getOutputEncoderConfiguration": ["encoder_type", "resolution_param", "use_index"],
    "getOutputEncoderRawData": ["encoder_data"], "getOutputEncoderState": ["index_found", "is_ready"],
    "getOutputPosition": ["output_position"], "getOutputTorque": ["output_torque"],
    "getOutputVelocity": ["output_velocity"], "getPositionControllerGain": ["position_gain"],
    "getRegenCurrentTripLevel": ["regen_current_trip_level"],
    "getStartupConfigs": ["index_search", "encoder_matching", "closed_loop"],
    "getTrajectoryDoneStatus": ["is_done"],
    "getVelocityControllerGains": ["vel_gain", "vel_integrator_gain"], "getZeroPosition": ["zero_position"],
}

# Live channels: (title, getter, series names per returned value (None = text only), polled by default)
MON = [
    ("Motor position", "getMotorPosition", ["Motor position [rot]"], True),
    ("Motor velocity", "getMotorVelocity", ["Motor velocity [rps]"], True),
    ("Output position", "getOutputPosition", ["Output position [deg]"], True),
    ("Output velocity", "getOutputVelocity", ["Output velocity [deg/s]"], False),
    ("Motor torque", "getMotorTorque", ["Motor torque [Nm]"], True),
    ("Output torque", "getOutputTorque", ["Output torque [Nm]"], False),
    ("Bus voltage", "getBusVoltage", ["Bus voltage [V]"], True),
    ("Bus current", "getBusCurrent", ["Bus current [A]"], False),
    ("Id / Iq", "getIdqCurrents", ["Id [A]", "Iq [A]"], True),
    ("Phase currents", "getMotorPhaseCurrents", ["Phase A [A]", "Phase B [A]", "Phase C [A]"], False),
    ("Driver temperature", "getDriverTemperature", ["Driver temp [C]"], True),
    ("Motor temperature", "getMotorTemperature", ["Motor temp [C]"], False),
    ("Motor acceleration", "getMotorAcceleration", ["Motor accel [rps2]"], False),
    ("Brake current", "getBrakeCurrent", ["Brake current [A]"], False),
    ("Controller state", "getControllerState", ["Controller state"], True),
    ("Motor state (calibrated / armed)", "getMotorState", [None, None], True),
    ("Trajectory done", "getTrajectoryDoneStatus", [None], False),
    ("Driver fault", "getDriverFault", ["Driver fault"], True),
]
DERIVED = {"getMotorVelocity": ("Motor velocity [deg/s]", 360.0), "getMotorPosition": ("Motor position [deg]", 360.0)}
SETPOINTS = {  # SDK method -> series name of the commanded value (arg 0)
    "setVelocityControl": "Velocity setpoint [deg/s]", "setVelocityControlWithFeedForward": "Velocity setpoint [deg/s]",
    "setSensorlessVelocityControl": "Velocity setpoint [deg/s]",
    "setPositionControl": "Position setpoint [deg]", "setPositionControlWithFeedForward": "Position setpoint [deg]",
    "setTrapezoidalTrajectoryControl": "Position setpoint [deg]", "setScurveTrajectoryControl": "Position setpoint [deg]",
    "setTorqueControl": "Torque setpoint [Nm]", "setTorqueRampControl": "Torque setpoint [Nm]",
}
PARTNER = {"Velocity setpoint [deg/s]": "Motor velocity [deg/s]", "Position setpoint [deg]": "Output position [deg]",
           "Torque setpoint [Nm]": "Motor torque [Nm]"}
PLOTTABLE = ["Motor velocity [deg/s]", "Motor velocity [rps]", "Motor position [deg]", "Motor position [rot]",
             "Output position [deg]", "Output velocity [deg/s]", "Motor torque [Nm]", "Output torque [Nm]",
             "Iq [A]", "Id [A]", "Bus voltage [V]", "Bus current [A]", "Phase A [A]", "Phase B [A]", "Phase C [A]",
             "Driver temp [C]", "Motor temp [C]", "Motor accel [rps2]", "Brake current [A]", "Controller state",
             "Driver fault"]

# Control modes: (name, SDK method, [(param, unit, min, max, default, type)], note, gradient)
MODES = [
    ("Position", "setPositionControl",
     [("angle", "deg", -720, 720, 0, "float"), ("degrees_per_seconds", "deg/s", 0, 720, 90, "float")],
     "Move to an angle (degrees) at a given speed.", "cyan"),
    ("Velocity", "setVelocityControl",
     [("degrees_per_seconds", "deg/s", -720, 720, 0, "float")],
     "Spin at a velocity in degrees/second. Negative = reverse.", "green"),
    ("Torque", "setTorqueControl",
     [("torque", "Nm", -2, 2, 0, "float"), ("degrees_per_seconds", "vel limit deg/s", 0, 720, 360, "float")],
     "Command a torque (Nm) with a velocity limit.", "amber"),
    ("Torque ramp", "setTorqueRampControl",
     [("torque", "Nm", -2, 2, 0, "float"), ("torque_ramp_rate", "Nm ramp", 0, 5, 0.5, "float"),
      ("degrees_per_seconds", "vel limit deg/s", 0, 720, 360, "float")],
     "Ramp up to a torque at a given ramp rate.", "orange"),
    ("Trapezoidal", "setTrapezoidalTrajectoryControl",
     [("angle", "deg", -720, 720, 0, "float"), ("degrees_per_seconds", "deg/s", 0, 720, 90, "float"),
      ("accel_rate", "", 0, 1000, 100, "float"), ("decel_rate", "", 0, 1000, 100, "float")],
     "Trapezoidal velocity-profile move.", "violet"),
    ("S-Curve", "setScurveTrajectoryControl",
     [("angle", "deg", -720, 720, 0, "float"), ("degrees_per_seconds", "deg/s", 0, 720, 90, "float"),
      ("accel_rate", "", 0, 1000, 100, "float"), ("jerk_rate", "", 0, 5000, 500, "float")],
     "S-curve (jerk-limited) move.", "pink"),
    ("Position + FF", "setPositionControlWithFeedForward",
     [("angle", "deg", -720, 720, 0, "float"), ("velocity_ff", "deg/s", -720, 720, 0, "float"),
      ("torque_ff", "Nm", -2, 2, 0, "float")],
     "Position control with velocity and torque feed-forward.", "blue"),
    ("Velocity + FF", "setVelocityControlWithFeedForward",
     [("degrees_per_seconds", "deg/s", -720, 720, 0, "float"), ("torque_ff", "Nm", -2, 2, 0, "float")],
     "Velocity control with torque feed-forward.", "lime"),
    ("Sensorless vel", "setSensorlessVelocityControl",
     [("degrees_per_seconds", "deg/s", -720, 720, 0, "float"),
      ("ramp_rate_degrees_per_seconds", "ramp deg/s", 0, 720, 60, "float"), ("current", "A", 0, 20, 1, "float")],
     "Sensorless velocity control. Start with a LOW current.", "amber"),
    ("Open-loop vel", "setOpenLoopVelocityControl",
     [("vel", "pole-pair units", -400, 400, 0, "int"), ("accel", "pole-pair units", 0, 400, 20, "int"),
      ("current", "A", 0, 20, 1, "float")],
     "Open loop: vel = 8 with 8 pole-pairs means 1 rps. Needs enough current to stay locked in.", "red"),
    ("Open-loop pos", "setOpenLoopPositionControl",
     [("pos", "pole-pair units", -400, 400, 0, "int"), ("vel", "pole-pair units", -400, 400, 20, "int"),
      ("accel", "pole-pair units", 0, 400, 20, "int"), ("current", "A", 0, 20, 1, "float")],
     "Open loop: pos = 8 with 8 pole-pairs means 1 rotation. Reverse = negative pos AND vel.", "pink"),
]

ENC_TYPES = ["0 - NONE", "1 - ONBOARD_ENCODER", "2 - INCREMENTAL", "3 - SPI_ABS_AMS (AS5047P)",
             "4 - SPI_ABS_MAXXX (MA702/MA732)", "5 - SPI_ABS_MUXXX", "6 - SPI_ABS_CUI (AMT203)",
             "7 - SPI_ABS_AEAT", "8 - SPI_ABS_RLS", "9 - SPI_ABS_MA600", "20 - HALL_SENSOR"]
GROUP_COLORS = {"Motor": "cyan", "Controllers": "violet", "Encoders": "green", "Protection": "orange", "System": "blue"}


def card_spec(group, title, get=None, set=None, outs=None, fields=(), warn=None, apply_label="Apply", extra=()):
    return dict(group=group, title=title, get=get, set=set, outs=outs or [], fields=list(fields), warn=warn,
                apply_label=apply_label, extra=list(extra))


F = lambda name, typ="float", extra=None: (name, typ, extra)  # noqa: E731

CONFIG_CARDS = [
    card_spec("Motor", "Motor parameters", "getMotorParameters", "setMotorParameters",
              ["pole_pairs", "kV_rating", "current_limit"], [F("pole_pairs", "int"), F("kV_rating", "int"), F("current_limit")]),
    card_spec("Motor", "Phase resistance / inductance", "getMotorPhaseParameters", "setMotorPhaseParameters",
              ["phase_resistance", "phase_inductance"], [F("phase_resistance"), F("phase_inductance")]),
    card_spec("Motor", "Calibration voltage / current", "getMotorCalibrationParameters", "setMotorCalibrationParameters",
              ["motor_calib_voltage", "motor_calib_current"], [F("motor_calib_voltage"), F("motor_calib_current")]),
    card_spec("Motor", "Motor type", "getMotorType", "setMotorType", ["motor_type"],
              [F("motor_type", "choice", ["0 - HIGH_CURRENT_BLDC", "1 - GIMBAL"])]),
    card_spec("Motor", "Gearbox ratio (output / input)", "getGearBoxParameters", "setGearBoxParameters",
              ["gear_ratio"], [F("gear_ratio")]),
    card_spec("Motor", "Torque limit [Nm]", "getMotorTorqueLimit", "setMotorTorqueLimit", ["torque_limit"], [F("torque_limit")]),
    card_spec("Motor", "Set current position as angle [deg]", None, "setCurrentPositionAs", [], [F("angle")],
              apply_label="Set", extra=[("Set as ZERO", "setCurrentPositionToZero", None)]),
    card_spec("Motor", "Zero offset (read only)", "getZeroPosition", None, ["zero_position"], [F("zero_position")]),
    card_spec("Controllers", "Current controller bandwidth", "getCurrentControllerBandwidth", "setCurrentControllerBandwidth",
              ["bandwidth"], [F("bandwidth")]),
    card_spec("Controllers", "Current controller gains (read only)", "getCurrentControllerGains", None,
              ["p_gain", "i_gain"], [F("p_gain"), F("i_gain")]),
    card_spec("Controllers", "Velocity controller gains", "getVelocityControllerGains", "setVelocityControllerGains",
              ["vel_gain", "vel_integrator_gain"], [F("vel_gain"), F("vel_integrator_gain")]),
    card_spec("Controllers", "Position controller gain", "getPositionControllerGain", "setPositionControllerGain",
              ["position_gain"], [F("position_gain")]),
    card_spec("Controllers", "Current filter", "getCurrentFilter", "setCurrentFilter", ["current_filter"], [F("current_filter")]),
    card_spec("Controllers", "Encoder data filter", "getEncoderDataFilter", "setEncoderDataFilter",
              ["encoder_data_filter"], [F("encoder_data_filter")]),
    card_spec("Controllers", "Motor encoder bandwidth", "getMotorEncoderBandwidth", "setMotorEncoderBandwidth",
              ["bandwidth"], [F("bandwidth")]),
    card_spec("Controllers", "Startup behaviour", "getStartupConfigs", "setStartupConfigs",
              ["index_search", "encoder_matching", "closed_loop"],
              [F("index_search", "bool"), F("encoder_matching", "bool"), F("closed_loop", "bool")]),
    card_spec("Encoders", "Motor-side encoder", "getMotorEncoderConfiguration", "configureMotorEncoder",
              ["encoder_type", "resolution_param", "use_index"],
              [F("encoder_type", "choice", ENC_TYPES), F("resolution_param", "int"), F("use_index", "bool")],
              warn="Changing the encoder configuration usually requires re-running calibration. Continue?"),
    card_spec("Encoders", "Output-side encoder", "getOutputEncoderConfiguration", "configureOutputEncoder",
              ["encoder_type", "resolution_param", "use_index"],
              [F("encoder_type", "choice", ENC_TYPES), F("resolution_param", "int"), F("use_index", "bool")],
              warn="Output and motor encoders can't be the same type. Continue?",
              extra=[("Disable output encoder", "disableOutputEncoder", None)]),
    card_spec("Protection", "DC bus trip levels [V]", "getDCBusTripLevels", "setDCBusTripLevels",
              ["undervoltage_level", "overvoltage_level"], [F("undervoltage_level"), F("overvoltage_level")]),
    card_spec("Protection", "Regen current trip level [A]", "getRegenCurrentTripLevel", "setRegenCurrentTripLevel",
              ["regen_current_trip_level"], [F("regen_current_trip_level")]),
    card_spec("Protection", "Motor thermistor", "getMotorThermistorConfiguration", "setMotorThermistorParameters",
              ["enable", "r_ref", "beta", "upper_limit", "lower_limit"], [F("r_ref"), F("beta", "int")]),
    card_spec("Protection", "Motor thermal limit", "getMotorThermistorConfiguration", "enableMotorThermalLimit",
              ["enable", "r_ref", "beta", "upper_limit", "lower_limit"], [F("upper_limit", "int")],
              apply_label="Enable", extra=[("Disable", "disableMotorThermalLimit", None)]),
    card_spec("Protection", "Brake resistor", "getBrakeResistorState", "enableBrakeResistor",
              ["enable", "brake_resistance_value", "armed", "saturated"], [F("brake_resistance_value")],
              apply_label="Enable", extra=[("Disable", "disableBrakeResistor", None)]),
    card_spec("System", "CAN node ID", "getNodeId", "setNodeId", ["node_id"], [F("id", "int")],
              warn="The driver reboots after changing its node ID. You'll need to reconnect with the new ID. Continue?"),
    card_spec("System", "CAN baud rate (read only here; change in Maintenance)", "getCANBaudRate", None,
              ["baud_rate"], [F("baud_rate", "str")]),
]

CALIBRATION_BUTTONS = [
    ("Run full calibration sequence", "runCalibrationSequence", (), "orange",
     "The motor will beep/move during calibration. Make sure it is free to rotate and unloaded. Continue?"),
    ("Run encoder calibration", "runEncoderCalibration", (), "pink",
     "The motor will rotate. Make sure it is free to rotate. Continue?"),
    ("Run encoder index search", "runEncoderIndexSearch", (), "violet",
     "The motor will rotate to find the encoder index. Continue?"),
    ("Run encoder matching (motor <-> output)", "runEncoderMatching", (), "blue",
     "Motor and output will move. Continue?"),
]
PERSIST_BUTTONS = [
    ("Save configuration to driver", "saveConfigurations", (), "green", None),
    ("Erase configuration", "eraseConfigurations", (), "red", "This ERASES the stored configuration on the driver. Continue?"),
    ("Reboot driver", "rebootDriver", (), "amber", "Reboot the driver?"),
    ("Enter DFU mode", "enterDFUMode", (), "violet", "The driver will enter DFU (firmware update) mode and stop responding. Continue?"),
]
INFO_BUTTONS = [("Firmware version", "getFirmwareVersion"), ("Firmware commit", "getFirmwareCommit"),
                ("Hardware version", "getHardwareVersion"), ("Node ID", "getNodeId"), ("CAN baud rate", "getCANBaudRate"),
                ("CAN comm status", "getCANCommunicationStatus"), ("isConnected()", "isConnected")]
DIAG_BUTTONS = [
    ("Error code", "getErrorCode"), ("Driver fault", "getDriverFault"), ("Debug error codes (hex)", "getDebugErrorCode"),
    ("Controller mode", "getControllerMode"), ("Controller state", "getControllerState"), ("Motor state", "getMotorState"),
    ("Motor encoder state", "getMotorEncoderState"), ("Output encoder state", "getOutputEncoderState"),
    ("Motor encoder raw", "getMotorEncoderRawData"), ("Output encoder raw", "getOutputEncoderRawData"),
    ("Hall state", "getHallEncoderState"), ("Hall state counts", "getHallEncoderStateCounts"),
    ("DC-calib phase currents", "getDCCalibPhaseCurrents"), ("Phase currents", "getMotorPhaseCurrents"),
    ("Brake current", "getBrakeCurrent"), ("Motor acceleration", "getMotorAcceleration"),
    ("Output acceleration", "getOutputAcceleration"), ("Output torque", "getOutputTorque"),
]


# ======================================================================================
#  Helpers
# ======================================================================================
def split_result(res):
    if isinstance(res, tuple):
        return (res[0], res[1:]) if res else (None, ())
    return res, ()


def status_ok(s):
    try:
        return int(s) == 0
    except Exception:
        return "OK" in str(s).upper()


def status_name(s):
    try:
        return STATUS_NAMES.get(int(s), str(s))
    except Exception:
        return str(s)


def fmt(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return "%.4g" % v if abs(v) >= 1e4 or (v != 0 and abs(v) < 1e-3) else "%.3f" % v
    return str(v)


def list_ports():
    ports = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*")) + sorted(glob.glob("/dev/serial/by-id/*"))
    return ports + ["can0"]


def find_enum(name, demo=False):
    if demo:
        return MockCANBaud
    for mname, mod in list(sys.modules.items()):
        if mod is not None and "nmotion" in mname.lower():
            obj = getattr(mod, name, None)
            if obj is not None and hasattr(obj, "__members__"):
                return obj
    return None


# --------------------------------------------------------------------------------------
#  Demo-mode fake SDK
# --------------------------------------------------------------------------------------
class MockCANBaud(enum.Enum):
    CAN_125K = 0
    CAN_250K = 1
    CAN_500K = 2
    CAN_1M = 3


class MockUSB:
    def __init__(self, port):
        self.port = port

    def close(self):
        pass


class MockDriver:
    def __init__(self, *args):
        self.t0 = time.time()
        self.cmd = 0.0
        self.armed = False

    def isConnected(self):
        return True

    def __dir__(self):
        return sorted(set(DOC_METHODS) | set(GETTERS))

    def setDeviceToActive(self):
        self.armed = True
        return 0

    def setDeviceToIdle(self):
        self.armed = False
        self.cmd = 0.0
        return 0

    def setVelocityControl(self, v):
        self.cmd = v
        return 0

    def __getattr__(self, name):
        if name in GETTERS:
            n = len(GETTERS[name])

            def getter():
                t = time.time() - self.t0
                jitter = math.sin(t * 40) * 6 + math.sin(t * 13) * 3
                vel = (self.cmd + jitter) if self.armed else 0.0
                vals = [round(math.sin(t * (1 + i * 0.3) + len(name) % 7) * 5, 3) for i in range(n)]
                if name == "getMotorVelocity":
                    vals = [vel / 360.0]
                elif name == "getMotorPosition":
                    vals = [math.sin(t * 0.4) * 3 if self.armed else 0.5]
                elif name == "getOutputPosition":
                    vals = [math.sin(t * 0.4) * 3 * 360 if self.armed else 180.0]
                elif name == "getMotorTorque":
                    vals = [0.02 * math.sin(t * 3) * (1 if self.armed else 0.05)]
                elif name == "getBusVoltage":
                    vals = [24.0 + math.sin(t) * 0.1]
                elif name == "getIdqCurrents":
                    vals = [round(math.sin(t * 7) * 0.1, 3), round(1.2 * math.sin(t * 3 + 1) * (1 if self.armed else 0.1), 3)]
                elif name == "getMotorState":
                    vals = [True, self.armed]
                elif name == "getTrajectoryDoneStatus":
                    vals = [True]
                elif name == "getFirmwareCommit":
                    vals = ["demo123"]
                elif name == "getFirmwareVersion":
                    vals = [0, 3, 4]
                elif name == "getHardwareVersion":
                    vals = [3, 2, 0, 56]
                elif name == "getDriverTemperature":
                    vals = [38 + math.sin(t * 0.1) * 2]
                elif name == "getDCBusTripLevels":
                    vals = [8.0, 59.9]
                elif name == "getMotorTorqueLimit":
                    vals = [0.092]
                elif name == "getMotorParameters":
                    vals = [7, 900, 10.0]
                elif name == "getMotorEncoderConfiguration":
                    vals = [1, 16384, True]
                elif name == "getMotorEncoderState":
                    vals = [True, True, False]
                elif name == "getCANBaudRate":
                    vals = [MockCANBaud.CAN_1M]
                elif name in ("getDriverFault", "getErrorCode", "getControllerMode", "getNodeId"):
                    vals = [0] * n
                elif name == "getControllerState":
                    vals = [8 if self.armed else 1]
                elif name == "getVelocityControllerGains":
                    vals = [0.01, 0.01]
                elif name == "getDebugErrorCode":
                    vals = [0] * 6
                elif name == "getCANCommunicationStatus":
                    vals = [True, True]
                return (0,) + tuple(vals)
            return getter

        def other(*a):
            return 0
        return other


# --------------------------------------------------------------------------------------
#  Worker thread: every SDK call runs here so the GUI never freezes
# --------------------------------------------------------------------------------------
class Worker(threading.Thread):
    def __init__(self, ui_q):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.ui_q = ui_q

    def submit(self, job, done):
        self.q.put((job, done))

    def run(self):
        while True:
            job, done = self.q.get()
            try:
                res = job()
            except BaseException as e:  # noqa
                res = e
            self.ui_q.put((done, res))


# ======================================================================================
#  Parameter rows and config cards
# ======================================================================================
class ParamRow:
    """Two-line control:  name  unit .... [value] min max   /   gradient slider"""

    def __init__(self, parent, row, name, unit, lo, hi, default, typ="float", grad="cyan", on_change=None,
                 on_release=None, log=False, show_range=True, col=0):
        bg = parent_bg(parent)
        self.typ, self.on_change, self.on_release, self.name, self.unit = typ, on_change, on_release, name, unit
        parent.grid_columnconfigure(col, weight=1)
        box = tk.Frame(parent, bg=bg)
        box.grid(row=row, column=col, sticky="ew", padx=8, pady=(2, 8))
        line = tk.Frame(box, bg=bg)
        line.pack(fill="x")
        tk.Label(line, text=name, bg=bg, fg=T["text"], font=FN["b"], anchor="w").pack(side="left")
        tk.Label(line, text=unit, bg=bg, fg=T["muted"], font=FN["s"]).pack(side="left", padx=(8, 0))
        self.show_range = show_range
        if show_range:
            self.lov, self.hiv = tk.StringVar(value=fmtnum(lo)), tk.StringVar(value=fmtnum(hi))
            for text, v in (("max", self.hiv), ("min", self.lov)):
                e = mk_entry(line, v, width=5, justify="center", small=True)
                e.pack(side="right", padx=(2, 0), ipady=2)
                tk.Label(line, text=text, bg=bg, fg=T["dim"], font=FN["s"]).pack(side="right", padx=(8, 2))
                e.bind("<Return>", self._range)
                e.bind("<FocusOut>", self._range)
        self.var = tk.StringVar(value=fmtnum(default, typ))
        self.entry = mk_entry(line, self.var, width=8, justify="right")
        self.entry.pack(side="right", padx=(0, 10), ipady=3)
        self.entry.bind("<Return>", lambda e: self._commit(True))
        self.entry.bind("<FocusOut>", lambda e: self._commit(False))
        self.slider = FunSlider(box, lo, hi, default, typ=typ, log=log, grad=grad, command=self._moved,
                                release=self._released, default=default)
        self.slider.pack(fill="x")

    def _moved(self, v):
        self.var.set(fmtnum(v, self.typ))
        if self.on_change:
            self.on_change()

    def _released(self, v):
        if self.on_release:
            self.on_release(v)

    def _commit(self, fire):
        try:
            v = float(self.var.get())
        except ValueError:
            return
        if v < self.slider.lo or v > self.slider.hi:
            lo = min(self.slider.lo, v) if not self.slider.log else self.slider.lo
            hi = max(self.slider.hi, v)
            self.set_range(lo, hi)
        self.slider.set(v)
        if fire and self.on_release:
            self.on_release(self.get())

    def _range(self, _=None):
        try:
            self.slider.set_range(float(self.lov.get()), float(self.hiv.get()))
        except ValueError:
            pass

    def get(self):
        x = float(self.var.get())
        return int(round(x)) if self.typ == "int" else x

    def set(self, v):
        self.var.set(fmtnum(v, self.typ))
        if v < self.slider.lo or v > self.slider.hi:
            self.set_range(min(self.slider.lo, v) if not self.slider.log else self.slider.lo, max(self.slider.hi, v))
        self.slider.set(v)

    def set_range(self, lo, hi):
        self.slider.set_range(lo, hi)
        if self.show_range:
            self.lov.set(fmtnum(lo))
            self.hiv.set(fmtnum(hi))

    def reset(self):
        self.set(0 if self.slider.lo <= 0 <= self.slider.hi else self.slider.lo)


class ConfigCard(tk.Frame):
    def __init__(self, parent, app, spec):
        accent = GROUP_COLORS[spec["group"]]
        super().__init__(parent, bg=T["bg"])
        outer, body = make_card(self, spec["title"], accent, pad=12)
        outer.pack(fill="both", expand=True)
        self.app, self.spec, self.accent = app, spec, accent
        self.vars, self.types, self.choices = {}, {}, {}
        for i, (name, typ, extra) in enumerate(spec["fields"]):
            f = tk.Frame(body, bg=T["panel"])
            f.grid(row=0, column=i, padx=(0, 12), sticky="w")
            tk.Label(f, text=name, bg=T["panel"], fg=T["muted"], font=FN["s"]).pack(anchor="w")
            if typ == "bool":
                w = Toggle(f, False, color=accent)
                self.vars[name] = w
                w.pack(anchor="w", pady=3)
            elif typ == "choice":
                v = tk.StringVar()
                ttk.Combobox(f, textvariable=v, values=extra, state="readonly", width=28).pack(anchor="w", ipady=2)
                self.vars[name] = v
                self.choices[name] = extra
            else:
                v = tk.StringVar()
                mk_entry(f, v, width=13, readonly=(typ == "str" or spec["set"] is None)).pack(anchor="w", ipady=3)
                self.vars[name] = v
            self.types[name] = typ
        bf = tk.Frame(body, bg=T["panel"])
        bf.grid(row=1, column=0, columnspan=max(len(spec["fields"]), 1), sticky="w", pady=(10, 0))
        if spec["get"]:
            FancyButton(bf, "Read", self.read, "blue", height=28, width=72, radius=8).pack(side="left", padx=(0, 6))
        if spec["set"]:
            FancyButton(bf, spec["apply_label"], self.apply, "green", height=28, width=84, radius=8).pack(side="left", padx=(0, 6))
        for label, method, warn in spec["extra"]:
            FancyButton(bf, label, lambda m=method, w=warn: self.extra(m, w), "slate", height=28, radius=8).pack(side="left", padx=(0, 6))

    def read(self):
        self.app.dcall(self.spec["get"], cb=self._fill)

    def _fill(self, res):
        status, vals = split_result(res)
        if isinstance(res, Exception) or not status_ok(status):
            return
        for name, val in zip(self.spec["outs"], vals):
            if name not in self.vars:
                continue
            t = self.types[name]
            if t == "choice":
                self.vars[name].set(next((c for c in self.choices[name] if c.split()[0] == str(val)), str(val)))
            elif t == "bool":
                self.vars[name].set(bool(val), silent=True)
            elif t == "str" or self.spec["set"] is None:
                self._ro(name, str(val) if t == "str" else fmtnum(val) if isinstance(val, float) else str(val))
            else:
                self.vars[name].set(str(val))

    def _ro(self, name, text):
        self.vars[name].set(text)

    def apply(self):
        if self.spec["warn"] and not self.app.ask(self.spec["warn"]):
            return
        args = []
        try:
            for name, typ, _ in self.spec["fields"]:
                v = self.vars[name].get()
                args.append(bool(v) if typ == "bool" else int(str(v).split()[0]) if typ == "choice"
                            else int(float(v)) if typ == "int" else float(v))
        except (ValueError, IndexError):
            self.app.log("Fill in every field of '%s' with valid values first (use Read to load current ones)." % self.spec["title"], "err")
            return
        self.app.dcall(self.spec["set"], *args)

    def extra(self, method, warn):
        if warn and not self.app.ask(warn):
            return
        self.app.dcall(method)


# ======================================================================================
#  MAIN APPLICATION
# ======================================================================================
class App(tk.Tk):
    def __init__(self, args):
        super().__init__()
        init_fonts(self)
        self.title("NDrive Z1 Control Panel")
        self.geometry("1420x900")
        self.minsize(1180, 720)
        self.configure(bg=T["bg"])
        self.args = args
        self.drv = self.iface = None
        self.ui_q = queue.Queue()
        self.worker = Worker(self.ui_q)
        self.worker.start()
        # data
        self.history = {}
        self.rows = collections.deque(maxlen=30000)
        self.latest = {}
        self.setpoints = {}
        self.last_t = None
        self.plots = []
        self._colors = {}
        self._poll_busy = False
        self.poll_enabled, self.rate_hz = True, 8
        self.poll_times = collections.deque(maxlen=24)
        self.cmd_history, self.hist_idx = [], 0
        self.mon_text = {fn: tk.StringVar(value="-") for _, fn, _, _ in MON}
        self.limit_rows = []
        self.fw = None
        self._style()
        self._build_shell()
        self.bind("<Escape>", lambda e: self.dcall("setDeviceToIdle"))
        for ev in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            self.bind_all(ev, self._wheel)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(40, self._drain_ui)
        self.after(500, self._poll_tick)
        self.set_conn_state(False)
        self.show_page("Connect")
        if args.demo:
            self.log("DEMO MODE: simulated driver, no hardware is touched.", "warn")

    # ---------------- styling ----------------
    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("TCombobox", fieldbackground=T["field"], background=T["panel2"], foreground=T["text"],
                    arrowcolor=T["cyan"], bordercolor=T["border"], lightcolor=T["field"], darkcolor=T["field"],
                    selectbackground=T["field"], selectforeground=T["text"], padding=4)
        s.map("TCombobox", fieldbackground=[("readonly", T["field"])], foreground=[("readonly", T["text"])],
              selectbackground=[("readonly", T["field"])], selectforeground=[("readonly", T["text"])])
        s.configure("Vertical.TScrollbar", background=T["panel2"], troughcolor=T["bg"], bordercolor=T["bg"],
                    arrowcolor=T["muted"], lightcolor=T["panel2"], darkcolor=T["panel2"], gripcount=0)
        s.map("Vertical.TScrollbar", background=[("active", T["slate"])])
        self.option_add("*TCombobox*Listbox.background", T["panel2"])
        self.option_add("*TCombobox*Listbox.foreground", T["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", T["cyan"])
        self.option_add("*TCombobox*Listbox.selectForeground", T["bg"])
        self.option_add("*TCombobox*Listbox.font", FN["n"])

    def _wheel(self, e):
        if e.state & 4:  # Ctrl is for fine slider control
            return
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and not isinstance(w, ScrollFrame):
            w = getattr(w, "master", None)
        if isinstance(w, ScrollFrame):
            d = -1 if (getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0) else 1
            w.cv.yview_scroll(d * 2, "units")

    # ---------------- plumbing ----------------
    def _drain_ui(self):
        try:
            while True:
                done, res = self.ui_q.get_nowait()
                if done:
                    done(res)
        except queue.Empty:
            pass
        self.after(40, self._drain_ui)

    def log(self, msg, tag=None):
        self.logbox.config(state="normal")
        self.logbox.insert("end", time.strftime("%H:%M:%S  ") + msg + "\n", tag)
        if int(self.logbox.index("end-1c").split(".")[0]) > 3000:
            self.logbox.delete("1.0", "500.0")
        self.logbox.see("end")
        self.logbox.config(state="disabled")

    def dcall(self, name, *args, cb=None, quiet=False):
        """Run drv.<name>(*args) on the worker thread and log the result."""
        drv = self.drv
        if drv is None:
            self.log("Not connected. Use the Connect page first.", "err")
            return

        def job():
            return getattr(drv, name)(*args)

        def done(res):
            ok = self._report(name, args, res, quiet)
            if ok and name in SETPOINTS and args:
                self.setpoints[SETPOINTS[name]] = float(args[0])
            if ok and name in ("setDeviceToIdle", "emergencyStop"):
                self.setpoints.clear()
            if cb:
                cb(res)
        self.worker.submit(job, done)

    def _report(self, name, args, res, quiet=False):
        call = "%s(%s)" % (name, ", ".join(repr(a) for a in args))
        if isinstance(res, AttributeError):
            self.log("%s -> not available in this SDK/firmware version (%s)" % (call, res), "err")
            return False
        if isinstance(res, Exception):
            self.log("%s -> EXCEPTION %s: %s" % (call, type(res).__name__, res), "err")
            return False
        status, vals = split_result(res)
        if name == "getDebugErrorCode":
            vals = tuple(hex(v) if isinstance(v, int) else v for v in vals)
        if not isinstance(res, tuple) and not hasattr(res, "__int__") and res is not None:
            self.log("%s -> %r" % (call, res), "ok")
            return True
        ok = status_ok(status)
        if quiet and ok:
            return True
        txt = "%s -> %s" % (call, status_name(status))
        if vals:
            labels = GETTERS.get(name, [])
            txt += "   " + ", ".join("%s=%s" % (labels[i] if i < len(labels) else "v%d" % i, fmt(v)) for i, v in enumerate(vals))
        self.log(txt, "ok" if ok else "err")
        return ok

    def confirm_call(self, msg, name, *args):
        if msg and not self.ask(msg):
            return
        self.dcall(name, *args)

    def ask(self, msg, title="Please confirm", ok="Continue", color="amber"):
        d = tk.Toplevel(self)
        d.title(title)
        d.configure(bg=T["panel"])
        d.transient(self)
        d.resizable(False, False)
        tk.Frame(d, bg=col(color), height=4).pack(fill="x")
        tk.Label(d, text=title, bg=T["panel"], fg=col(color), font=FN["mid"]).pack(anchor="w", padx=22, pady=(16, 4))
        tk.Label(d, text=msg, bg=T["panel"], fg=T["text"], font=FN["n"], wraplength=440, justify="left").pack(padx=22, pady=(0, 14))
        res = [False]
        bf = tk.Frame(d, bg=T["panel"])
        bf.pack(pady=(0, 18))

        def close(v):
            res[0] = v
            d.destroy()
        FancyButton(bf, "Cancel", lambda: close(False), "slate", width=100).pack(side="left", padx=8)
        FancyButton(bf, ok, lambda: close(True), color, width=120).pack(side="left", padx=8)
        d.bind("<Escape>", lambda e: close(False))
        d.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - d.winfo_width()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - d.winfo_height()) // 3
        d.geometry("+%d+%d" % (x, y))
        try:
            d.wait_visibility()
            d.grab_set()
        except tk.TclError:
            pass
        self.wait_window(d)
        return res[0]

    def series_style(self, name):
        if name.endswith("setpoint [deg/s]") or "setpoint" in name:
            return T["amber"], True
        if name not in self._colors:
            self._colors[name] = col(PALETTE[len(self._colors) % len(PALETTE)])
        return self._colors[name], False

    # ---------------- shell: sidebar, header, pages, log ----------------
    def _build_shell(self):
        root = tk.Frame(self, bg=T["bg"])
        root.pack(fill="both", expand=True)
        # sidebar
        side = tk.Frame(root, bg=T["side"], width=196)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        logo = tk.Frame(side, bg=T["side"])
        logo.pack(fill="x", pady=(18, 14), padx=18)
        tk.Label(logo, text="NDrive", bg=T["side"], fg=T["text"], font=FN["h"]).pack(side="left")
        tk.Label(logo, text=" Z1", bg=T["side"], fg=T["cyan"], font=FN["h"]).pack(side="left")
        self.nav = {}
        for name, colr in (("Connect", "cyan"), ("Control", "green"), ("Tuning", "violet"), ("Monitor", "blue"),
                           ("Configuration", "amber"), ("Maintenance", "orange"), ("MAxxx encoder", "pink"),
                           ("Diagnostics", "lime"), ("Console", "muted")):
            n = NavItem(side, name, colr, lambda nm=name: self.show_page(nm))
            n.pack(pady=1)
            self.nav[name] = n
        tk.Label(side, text="nmotion_transport SDK\nAPI ref: firmware 0.3.6\nEsc = IDLE\nCtrl+wheel = fine slider",
                 bg=T["side"], fg=T["dim"], font=FN["s"], justify="left").pack(side="bottom", anchor="w", padx=18, pady=14)
        # right side
        right = tk.Frame(root, bg=T["bg"])
        right.pack(side="left", fill="both", expand=True)
        GradientBar(right).pack(fill="x")
        hdr = tk.Frame(right, bg=T["bg"])
        hdr.pack(fill="x", padx=20, pady=(12, 8))
        self.page_title = tk.Label(hdr, text="", bg=T["bg"], fg=T["text"], font=FN["h"])
        self.page_title.pack(side="left")
        FancyButton(hdr, "E-STOP", lambda: self.dcall("emergencyStop"), "red", width=104, height=38, font="mid").pack(side="right")
        FancyButton(hdr, "IDLE  (Esc)", lambda: self.dcall("setDeviceToIdle"), "slate", width=112, height=38).pack(side="right", padx=10)
        self.chip_fault = Chip(hdr, "no fault", "green")
        self.chip_fault.pack(side="right", padx=4)
        self.chip_state = Chip(hdr, "IDLE", "dim")
        self.chip_state.pack(side="right", padx=4)
        self.chip_conn = Chip(hdr, "DISCONNECTED", "red")
        self.chip_conn.pack(side="right", padx=4)
        pw = tk.PanedWindow(right, orient="vertical", bg=T["bg"], sashwidth=6, sashrelief="flat", bd=0)
        pw.pack(fill="both", expand=True, padx=(20, 20), pady=(0, 14))
        self.host = tk.Frame(pw, bg=T["bg"])
        pw.add(self.host, stretch="always", minsize=420)
        self._build_log(pw)
        self.pages = {}
        for name, builder in (("Connect", self._page_connect), ("Control", self._page_control), ("Tuning", self._page_tuning),
                              ("Monitor", self._page_monitor), ("Configuration", self._page_config),
                              ("Maintenance", self._page_maint), ("MAxxx encoder", self._page_maxxx),
                              ("Diagnostics", self._page_diag), ("Console", self._page_console)):
            f = tk.Frame(self.host, bg=T["bg"])
            f.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.pages[name] = f
            builder(f)

    def show_page(self, name):
        self.pages[name].tkraise()
        self.page_title.config(text=name)
        for n, w in self.nav.items():
            w.select(n == name)
        self.after(30, lambda: [p.redraw() for p in self.plots if p.winfo_ismapped()])

    def _build_log(self, pw):
        f = tk.Frame(pw, bg=T["panel"], highlightthickness=1, highlightbackground=T["border"])
        pw.add(f, minsize=70, height=170)
        top = tk.Frame(f, bg=T["panel"])
        top.pack(fill="x", padx=10, pady=(6, 2))
        tk.Label(top, text="LOG", bg=T["panel"], fg=T["cyan"], font=FN["b"]).pack(side="left")
        tk.Label(top, text="  green = OK   red = error   (drag the bar above to resize)", bg=T["panel"], fg=T["dim"], font=FN["s"]).pack(side="left")
        FancyButton(top, "Clear", self._clear_log, "slate", height=24, width=60, radius=7, font="s").pack(side="right")
        FancyButton(top, "Save...", self._save_log, "slate", height=24, width=64, radius=7, font="s").pack(side="right", padx=6)
        self.logbox = tk.Text(f, height=6, state="disabled", wrap="word", font=FN["mono"], bg=T["field"], fg=T["text"],
                              relief="flat", highlightthickness=0, padx=10, pady=6, selectbackground=T["slate"])
        sb = ttk.Scrollbar(f, command=self.logbox.yview)
        self.logbox.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(0, 2), pady=(0, 4))
        self.logbox.pack(fill="both", expand=True, padx=(8, 0), pady=(0, 6))
        self.logbox.tag_config("ok", foreground=T["green"])
        self.logbox.tag_config("err", foreground=T["red"])
        self.logbox.tag_config("warn", foreground=T["amber"])

    def _clear_log(self):
        self.logbox.config(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.config(state="disabled")

    def _save_log(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt")
        if p:
            with open(p, "w") as fh:
                fh.write(self.logbox.get("1.0", "end"))

    # ---------------- Connect page ----------------
    def _page_connect(self, page):
        left = tk.Frame(page, bg=T["bg"])
        left.pack(side="left", fill="y")
        outer, f = make_card(left, "Connection", "cyan", pad=18)
        outer.pack(fill="x")
        self.kind_var = tk.StringVar(value="USB (NLink Adapter)")
        self.port_var = tk.StringVar(value=self.args.port or (list_ports()[0] if list_ports() else "/dev/ttyACM0"))
        self.node_var = tk.StringVar(value=str(self.args.node))
        lbl(f, "Interface", "m").grid(row=0, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.kind_var, state="readonly", width=30,
                     values=["USB (NLink Adapter)", "Native CAN"]).grid(row=1, column=0, sticky="w", pady=(2, 10), ipady=2)
        lbl(f, "Port", "m").grid(row=2, column=0, sticky="w")
        pf = tk.Frame(f, bg=T["panel"])
        pf.grid(row=3, column=0, sticky="w", pady=(2, 10))
        self.port_cb = ttk.Combobox(pf, textvariable=self.port_var, width=34, values=list_ports())
        self.port_cb.pack(side="left", ipady=2)
        FancyButton(pf, "Rescan", lambda: self.port_cb.config(values=list_ports()), "slate", height=28, width=70, radius=8).pack(side="left", padx=8)
        lbl(f, "CAN node ID", "m").grid(row=4, column=0, sticky="w")
        mk_entry(f, self.node_var, width=8).grid(row=5, column=0, sticky="w", pady=(2, 10), ipady=3)
        df = tk.Frame(f, bg=T["panel"])
        df.grid(row=6, column=0, sticky="w", pady=(0, 14))
        self.direct_tg = Toggle(df, False, color="cyan")
        self.direct_tg.pack(side="left")
        lbl(df, "  Driver connected directly over USB (no NLink / no node ID)", "m").pack(side="left")
        bf = tk.Frame(f, bg=T["panel"])
        bf.grid(row=7, column=0, sticky="w")
        self.btn_connect = FancyButton(bf, "Connect", self.connect, "green", width=150, height=42, font="mid")
        self.btn_connect.pack(side="left")
        self.btn_disconnect = FancyButton(bf, "Disconnect", self.disconnect, "red", width=150, height=42, font="mid")
        self.btn_disconnect.pack(side="left", padx=12)
        o2, tips = make_card(left, "Tips", "violet", pad=14)
        o2.pack(fill="x", pady=(14, 0))
        lbl(tips, "• If the port can't be opened: add yourself to the 'dialout' group and\n   stop ModemManager if it grabs the port.\n"
                  "• After connecting the GUI waits ~2 s for the device to initialise.\n"
                  "• Changing the node ID reboots the driver - reconnect afterwards.\n"
                  "• Use the Console page for anything without a button.", "m", justify="left").pack(anchor="w")
        # device info
        right = tk.Frame(page, bg=T["bg"])
        right.pack(side="left", fill="both", expand=True, padx=(18, 0))
        outer, dev = make_card(right, "Device", "blue", pad=18)
        outer.pack(fill="x")
        self.dev = {}
        for i, (key, title) in enumerate((("fw", "Firmware"), ("hw", "Hardware"), ("commit", "Commit"), ("node", "Node ID"),
                                          ("enc", "Motor encoder"), ("limits", "Torque / current limit"))):
            tile = tk.Frame(dev, bg=T["panel2"], padx=16, pady=10)
            tile.grid(row=i // 3, column=i % 3, padx=6, pady=6, sticky="nsew")
            lbl(tile, title, "m").pack(anchor="w")
            v = tk.Label(tile, text="-", bg=T["panel2"], fg=T["text"], font=FN["mid"])
            v.pack(anchor="w")
            self.dev[key] = v
        for i in range(3):
            dev.grid_columnconfigure(i, weight=1)
        self.fw_chip = Chip(dev, "connect to read device info", "dim", bg=T["panel"])
        self.fw_chip.grid(row=2, column=0, columnspan=3, sticky="w", padx=6, pady=(6, 0))

    def set_conn_state(self, on):
        self.chip_conn.set("CONNECTED" if on else "DISCONNECTED", "green" if on else "red")
        self.btn_connect.set_enabled(not on)
        self.btn_disconnect.set_enabled(on)
        if not on:
            self.chip_state.set("IDLE", "dim")
            self.chip_fault.set("no fault", "green")

    def _load_sdk(self):
        if self.args.demo:
            return MockUSB, MockUSB, MockDriver
        try:
            from nmotion_transport import Driver, USBInterface
        except ImportError as e:
            raise RuntimeError("Could not import nmotion_transport (%s).\nPut the 'nmotion_transport' folder next to "
                               "ndrive_gui.py (or pass --sdk-path) and use Python 3.8-3.13." % e)
        try:
            from nmotion_transport import CANInterface
        except ImportError:
            CANInterface = None
        return USBInterface, CANInterface, Driver

    def connect(self):
        if self.drv:
            return
        try:
            USB, CAN, Driver = self._load_sdk()
            node = int(self.node_var.get())
        except Exception as e:
            self.log(str(e), "err")
            self.ask(str(e), "Cannot connect", "OK", "red")
            return
        port, native, direct = self.port_var.get().strip(), self.kind_var.get() == "Native CAN", self.direct_tg.get()
        if native and CAN is None:
            self.log("CANInterface not found in this SDK build.", "err")
            return
        self.btn_connect.set_enabled(False)
        self.log("Connecting to %s ..." % port)

        def job():
            iface = (CAN if native else USB)(port)
            drv = Driver(iface) if direct else Driver(node, iface)
            time.sleep(2)
            return iface, drv

        def done(res):
            if isinstance(res, Exception):
                self.log("Connect failed: %s: %s" % (type(res).__name__, res), "err")
                self.btn_connect.set_enabled(True)
                return
            self.iface, self.drv = res
            self.set_conn_state(True)
            self.log("Connected.", "ok")
            self.read_device_info()
        self.worker.submit(job, done)

    def read_device_info(self):
        def put(key, fn):
            def cb(res):
                st, v = split_result(res)
                if not isinstance(res, Exception) and status_ok(st):
                    self.dev[key].config(text=fn(v))
                    if key == "fw":
                        self.fw = tuple(v[:3])
                        same = self.fw == (0, 3, 6)
                        self.fw_chip.set("firmware %d.%d.%d  %s" % (v[0], v[1], v[2], "matches API reference 0.3.6" if same
                                         else "(docs have a 0.3.4 API page that matches this exactly; 0.3.6 may add commands)"),
                                         "green" if same else "amber")
            return cb
        self.dcall("getFirmwareVersion", cb=put("fw", lambda v: "%d.%d.%d" % tuple(v[:3])), quiet=True)
        self.dcall("getHardwareVersion", cb=put("hw", lambda v: "v%s.%s (tag %s, var %s)" % (v[1], v[2], v[0], v[3])), quiet=True)
        self.dcall("getFirmwareCommit", cb=put("commit", lambda v: str(v[0])), quiet=True)
        self.dcall("getNodeId", cb=put("node", lambda v: str(v[0])), quiet=True)
        self.dcall("getMotorEncoderConfiguration", cb=put("enc", lambda v: (ENC_TYPES[[int(e.split()[0]) for e in ENC_TYPES].index(v[0])].split(" - ", 1)[1]
                                                                            if v[0] in [int(e.split()[0]) for e in ENC_TYPES] else str(v[0]))), quiet=True)
        self.dcall("getMotorState", quiet=True)
        self.apply_limits()

    def apply_limits(self):
        """Scale torque / current sliders to the driver's own limits."""
        def tq(res):
            st, v = split_result(res)
            if not isinstance(res, Exception) and status_ok(st) and v and v[0] > 0:
                for r in self.limit_rows:
                    if r.unit == "Nm":
                        r.set_range(-float(v[0]), float(v[0]))
                self._tq_lim = float(v[0])
                self.dev["limits"].config(text="%.3g Nm" % v[0] + (" / %.3g A" % self._cur_lim if hasattr(self, "_cur_lim") else ""))

        def cur(res):
            st, v = split_result(res)
            if not isinstance(res, Exception) and status_ok(st) and len(v) >= 3 and v[2] > 0:
                for r in self.limit_rows:
                    if r.unit == "A":
                        r.set_range(0, float(v[2]))
                self._cur_lim = float(v[2])
        self.dcall("getMotorParameters", cb=cur, quiet=True)
        self.dcall("getMotorTorqueLimit", cb=tq, quiet=True)

    def disconnect(self, then=None):
        if not self.drv:
            if then:
                then()
            return
        holder, iface = [self.drv], self.iface
        self.drv = self.iface = None
        self.setpoints.clear()
        self.set_conn_state(False)

        def job():
            holder.clear()
            gc.collect()
            iface.close()
            return True

        def done(res):
            self.log("Disconnected." if res is True else "Disconnect problem: %s" % res, "ok" if res is True else "err")
            if then:
                then()
        self.worker.submit(job, done)

    def on_close(self):
        if self.drv:
            self.disconnect(then=self.destroy)
            self.after(4000, self.destroy)
        else:
            self.destroy()

    # ---------------- Control page ----------------
    def _page_control(self, page):
        top = tk.Frame(page, bg=T["bg"])
        top.pack(fill="x", pady=(0, 12))
        for text, fn, colr, w in (("►  ARM  (active)", lambda: self.dcall("setDeviceToActive"), "green", 150),
                                  ("■  IDLE", lambda: self.dcall("setDeviceToIdle"), "slate", 100),
                                  ("Clear errors", lambda: self.dcall("clearDriverErrors"), "amber", 120),
                                  ("Stop  (velocity = 0)", lambda: self.dcall("setVelocityControl", 0.0), "orange", 160),
                                  ("Set position as zero", lambda: self.dcall("setCurrentPositionToZero"), "violet", 160)):
            FancyButton(top, text, fn, colr, width=w, height=38).pack(side="left", padx=(0, 10))
        body = tk.Frame(page, bg=T["bg"])
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2, minsize=470)
        body.grid_rowconfigure(0, weight=1)
        # ---- left: modes
        self.mode_card, mbody = make_card(body, "Control mode", "green", pad=16)
        self.mode_card.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        chips = FlowFrame(mbody)
        chips.pack(fill="x")
        self.mode_chips, self.mode_frames = {}, {}
        panel_host = tk.Frame(mbody, bg=T["panel"])
        panel_host.pack(fill="both", expand=True, pady=(10, 0))
        for i, (name, method, params, note, g) in enumerate(MODES):
            chip = ToggleChip(chips, name, grad_of(g)[0], command=lambda ch, n=name: self.select_mode(n), font="sb")
            chips.add(chip)
            self.mode_chips[name] = chip
            fr = tk.Frame(panel_host, bg=T["panel"])
            self.mode_frames[name] = fr
            lbl(fr, "%s   -   %s()" % (note, method), "m").pack(anchor="w", pady=(0, 6))
            grid = tk.Frame(fr, bg=T["panel"])
            grid.pack(fill="x")
            rows, aid = [], [None]
            live = Toggle(fr, False, color=g)

            def send(m=method, rws=rows, lv=live):
                try:
                    vals = [r.get() for r in rws]
                except ValueError:
                    self.log("Invalid number in %s" % m, "err")
                    return
                self.dcall(m, *vals, quiet=lv.get())

            def changed(s=send, lv=live, a=aid):
                if lv.get():
                    if a[0]:
                        self.after_cancel(a[0])
                    a[0] = self.after(120, s)
            for k, (pname, unit, lo, hi, default, typ) in enumerate(params):
                r = ParamRow(grid, k, pname, unit, lo, hi, default, typ, grad=g, on_change=changed,
                             on_release=lambda v, s=send, lv=live: lv.get() and s())
                rows.append(r)
                if unit in ("Nm", "A"):
                    self.limit_rows.append(r)
            bf = tk.Frame(fr, bg=T["panel"])
            bf.pack(fill="x", pady=(16, 0))
            FancyButton(bf, "SEND  ►", send, g, width=150, height=42, font="mid").pack(side="left")
            live.pack(in_=bf, side="left", padx=(18, 6))
            tk.Misc.lift(live)
            lbl(bf, "Live send while dragging", "m").pack(side="left")
            FancyButton(bf, "Reset to 0", lambda rws=rows: [r.reset() for r in rws], "slate", width=100, height=30, radius=8).pack(side="right")
        self.select_mode("Velocity")
        # ---- right: gauges, tiles, mini plot
        rcol = tk.Frame(body, bg=T["bg"])
        rcol.grid(row=0, column=1, sticky="nsew")
        outer, tele = make_card(rcol, "Live telemetry", "blue", pad=12)
        outer.pack(fill="x")
        gf = tk.Frame(tele, bg=T["panel"])
        gf.pack()
        self.g_vel = ArcGauge(gf, "VELOCITY", "deg/s", "green", min_span=90)
        self.g_vel.pack(side="left", padx=4)
        self.g_tq = ArcGauge(gf, "TORQUE", "Nm", "amber", min_span=0.02)
        self.g_tq.pack(side="left", padx=4)
        tiles = tk.Frame(tele, bg=T["panel"])
        tiles.pack(fill="x", pady=(8, 0))
        self.tile = {}
        for i, (key, title, colr) in enumerate((("pos", "Position [deg]", "cyan"), ("iq", "Iq [A]", "pink"),
                                                ("vbus", "Bus [V]", "amber"), ("temp", "Driver [°C]", "orange"))):
            t = tk.Frame(tiles, bg=T["panel2"], padx=10, pady=6)
            t.grid(row=0, column=i, padx=3, sticky="nsew")
            tiles.grid_columnconfigure(i, weight=1)
            lbl(t, title, "m").pack(anchor="w")
            v = tk.Label(t, text="-", bg=T["panel2"], fg=col(colr), font=FN["mid"])
            v.pack(anchor="w")
            self.tile[key] = v
        o2, pb = make_card(rcol, "Setpoint vs measured", "violet", pad=8)
        o2.pack(fill="both", expand=True, pady=(12, 0))
        LivePlot(pb, self, lambda: [self.lane("Motor velocity [deg/s]"), self.lane("Output position [deg]")], window=15,
                 bg=T["panel"]).pack(fill="both", expand=True)

    def select_mode(self, name):
        for n, ch in self.mode_chips.items():
            ch.set_on(n == name)
            self.mode_frames[n].pack_forget()
        self.mode_frames[name].pack(fill="both", expand=True)
        g = next(m[4] for m in MODES if m[0] == name)
        self.mode_card.strip.config(bg=grad_of(g)[0])

    def lane(self, measured):
        """A plot lane = measured series + its setpoint when one is active."""
        out = [measured]
        for sp, part in PARTNER.items():
            if part == measured and self.last_t is not None:
                h = self.history.get(sp)
                if h and self.last_t - h[-1][0] < 30:
                    out.append(sp)
        return out

    # ---------------- Tuning page ----------------
    def _page_tuning(self, page):
        top = tk.Frame(page, bg=T["bg"])
        top.pack(fill="x", pady=(0, 10))
        for text, fn, colr, w in (("►  ARM", lambda: self.dcall("setDeviceToActive"), "green", 100),
                                  ("■  IDLE", lambda: self.dcall("setDeviceToIdle"), "slate", 90),
                                  ("Read gains from driver", self.tune_read, "blue", 190),
                                  ("Save to driver", lambda: self.dcall("saveConfigurations"), "amber", 130)):
            FancyButton(top, text, fn, colr, width=w, height=36).pack(side="left", padx=(0, 10))
        self.auto_apply = Toggle(top, True, color="green")
        self.auto_apply.pack(side="left", padx=(14, 6))
        lbl(top, "Auto-apply when I release a slider", "m").pack(side="left")
        body = tk.Frame(page, bg=T["bg"])
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        leftsf = ScrollFrame(body)
        leftsf.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left = leftsf.inner
        o1, t1 = make_card(left, "Test move", "green", pad=14, subtitle="Drag to command velocity live (ARM first). Double-click a slider to reset it.")
        o1.pack(fill="x")
        self.tune_vel = ParamRow(t1, 0, "velocity", "deg/s", -720, 720, 0, "float", grad="green", show_range=True,
                                 on_change=lambda: self._tune_send_vel(False), on_release=lambda v: self._tune_send_vel(True))
        o2, t2 = make_card(left, "Gains  (log scale where it helps)", "violet", pad=14,
                           subtitle="Change ONE thing at a time. Values are RAM-only until you click 'Save to driver'.")
        o2.pack(fill="x", pady=(12, 0))
        self.tune = {}
        spec = [
            ("vel_gain", "", 0.0005, 0.5, 0.01, True, "violet", None),
            ("vel_integrator_gain", "", 0.0005, 2.0, 0.01, True, "pink", None),
            ("position_gain", "", 0, 200, 60, False, "blue", "setPositionControllerGain"),
            ("motor_encoder_bandwidth", "", 0, 4000, 1000, False, "cyan", "setMotorEncoderBandwidth"),
            ("encoder_data_filter", "", 0, 1, 0.5, False, "green", "setEncoderDataFilter"),
            ("current_filter", "", 0, 1, 1.0, False, "lime", "setCurrentFilter"),
            ("current_ctrl_bandwidth", "", 0, 4000, 1000, False, "amber", "setCurrentControllerBandwidth"),
        ]
        for i, (name, unit, lo, hi, d, lg, g, setter) in enumerate(spec):
            self.tune[name] = ParamRow(t2, i // 2, name, unit, lo, hi, d, "float", grad=g, log=lg, show_range=True, col=i % 2,
                                       on_release=lambda v, n=name: self.tune_apply(n))
        right = tk.Frame(body, bg=T["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        o3, pb = make_card(right, "Live response", "cyan", pad=8)
        o3.pack(fill="both", expand=True)
        LivePlot(pb, self, lambda: [self.lane("Motor velocity [deg/s]"), ["Iq [A]"], ["Motor torque [Nm]"]], window=10,
                 bg=T["panel"]).pack(fill="both", expand=True)

    def _tune_send_vel(self, release):
        if not hasattr(self, "_tv_job"):
            self._tv_job = None
        if self._tv_job:
            self.after_cancel(self._tv_job)
        try:
            v = float(self.tune_vel.get())
        except ValueError:
            return
        self._tv_job = self.after(60 if not release else 0, lambda: self.dcall("setVelocityControl", v, quiet=True))

    def tune_read(self):
        def vg(res):
            st, v = split_result(res)
            if not isinstance(res, Exception) and status_ok(st) and len(v) >= 2:
                self.tune["vel_gain"].set(v[0])
                self.tune["vel_integrator_gain"].set(v[1])

        def one(name):
            def cb(res):
                st, v = split_result(res)
                if not isinstance(res, Exception) and status_ok(st) and v:
                    self.tune[name].set(float(v[0]))
            return cb
        self.dcall("getVelocityControllerGains", cb=vg)
        for name, g in (("position_gain", "getPositionControllerGain"), ("motor_encoder_bandwidth", "getMotorEncoderBandwidth"),
                        ("encoder_data_filter", "getEncoderDataFilter"), ("current_filter", "getCurrentFilter"),
                        ("current_ctrl_bandwidth", "getCurrentControllerBandwidth")):
            self.dcall(g, cb=one(name))

    def tune_apply(self, name):
        if not self.auto_apply.get():
            return
        try:
            if name in ("vel_gain", "vel_integrator_gain"):
                self.dcall("setVelocityControllerGains", self.tune["vel_gain"].get(), self.tune["vel_integrator_gain"].get())
            else:
                setter = {"position_gain": "setPositionControllerGain", "motor_encoder_bandwidth": "setMotorEncoderBandwidth",
                          "encoder_data_filter": "setEncoderDataFilter", "current_filter": "setCurrentFilter",
                          "current_ctrl_bandwidth": "setCurrentControllerBandwidth"}[name]
                self.dcall(setter, self.tune[name].get())
        except ValueError:
            self.log("Invalid number for %s" % name, "err")

    # ---------------- Monitor page ----------------
    def _page_monitor(self, page):
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(0, weight=1)
        left = tk.Frame(page, bg=T["bg"])
        left.grid(row=0, column=0, sticky="ns", padx=(0, 14))
        o1, b1 = make_card(left, "Polling", "blue", pad=12)
        o1.pack(fill="x")
        r = tk.Frame(b1, bg=T["panel"])
        r.pack(fill="x")
        self.poll_tg = Toggle(r, True, color="green", command=lambda v: setattr(self, "poll_enabled", v))
        self.poll_tg.pack(side="left")
        lbl(r, "  Poll live data", "n").pack(side="left")
        self.hz_lbl = lbl(r, "", "m")
        self.hz_lbl.pack(side="right")
        self.rate_slider = FunSlider(b1, 1, 40, self.rate_hz, typ="int", grad="blue", height=54,
                                     command=lambda v: setattr(self, "rate_hz", int(v)))
        self.rate_slider.pack(fill="x", pady=(6, 0))
        lbl(b1, "target rate [Hz] - actual rate shown above (limited by how many channels you poll)", "d").pack(anchor="w")
        o2, b2 = make_card(left, "Channels to poll", "cyan", pad=12)
        o2.pack(fill="both", expand=True, pady=(12, 0))
        self.mon_sel = {}
        chs = ScrollFrame(b2, bg=T["panel"])
        chs.pack(fill="both", expand=True)
        chs.inner.grid_columnconfigure(1, weight=1)
        for i, (title, fn, names, default) in enumerate(MON):
            tg = Toggle(chs.inner, default, color="cyan")
            tg.grid(row=i, column=0, pady=2)
            lbl(chs.inner, "  " + title, "n").grid(row=i, column=1, sticky="w")
            tk.Label(chs.inner, textvariable=self.mon_text[fn], bg=T["panel"], fg=T["cyan"], font=FN["b"], width=16, anchor="e").grid(row=i, column=2, sticky="e")
            self.mon_sel[fn] = tg
        right = tk.Frame(page, bg=T["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        o3, b3 = make_card(right, "Live plot", "violet", pad=10)
        o3.pack(fill="both", expand=True)
        tb = tk.Frame(b3, bg=T["panel"])
        tb.pack(fill="x")
        self.plot_sel = ["Motor velocity [deg/s]", "Iq [A]", "Output position [deg]"]
        self.win_chips = {}
        for s in (5, 10, 20, 60, 120):
            ch = ToggleChip(tb, "%gs" % s, "violet", on=(s == 20), command=lambda c, s=s: self._set_window(s))
            ch.pack(side="left", padx=2)
            self.win_chips[s] = ch
        self.pause_btn = FancyButton(tb, "Pause", self._toggle_pause, "amber", width=76, height=28, radius=8, font="s")
        self.pause_btn.pack(side="right", padx=3)
        FancyButton(tb, "Clear", self._clear_hist, "slate", width=64, height=28, radius=8, font="s").pack(side="right", padx=3)
        FancyButton(tb, "Export CSV", self.export_csv, "green", width=96, height=28, radius=8, font="s").pack(side="right", padx=3)
        lbl(b3, "Lanes to plot (setpoints appear automatically on their measured lane):", "m").pack(anchor="w", pady=(8, 2))
        self.sel_frame = FlowFrame(b3)
        self.sel_frame.pack(fill="x", pady=(0, 6))
        self.series_chips = {}
        for name in PLOTTABLE:
            ch = ToggleChip(self.sel_frame, name, self.series_style(name)[0], on=name in self.plot_sel, command=lambda c, n=name: self._toggle_series(n))
            self.series_chips[name] = ch
            self.sel_frame.add(ch)
        self.mon_plot = LivePlot(b3, self, self._monitor_lanes, window=20)
        self.mon_plot.pack(fill="both", expand=True)

    def _monitor_lanes(self):
        return [self.lane(n) for n in self.plot_sel]

    def _toggle_series(self, name):
        if name in self.plot_sel:
            self.plot_sel.remove(name)
        else:
            self.plot_sel.append(name)
            if len(self.plot_sel) > 6:
                self.series_chips[self.plot_sel.pop(0)].set_on(False)
        self.series_chips[name].set_on(name in self.plot_sel)
        self.mon_plot.redraw()

    def _set_window(self, s):
        for k, ch in self.win_chips.items():
            ch.set_on(k == s)
        self.mon_plot.set_window(s)

    def _toggle_pause(self):
        self.mon_plot.set_paused(not self.mon_plot.paused)
        self.pause_btn.set_text("Resume" if self.mon_plot.paused else "Pause")

    def _clear_hist(self):
        self.history.clear()
        self.rows.clear()
        self.last_t = None
        self.mon_plot.redraw()

    def export_csv(self):
        if not self.rows:
            self.log("Nothing to export yet.", "err")
            return
        p = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="ndrive_log.csv")
        if not p:
            return
        names = sorted({k for _, r in self.rows for k in r})
        t0 = self.rows[0][0]
        with open(p, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["time_s"] + names)
            for t, r in self.rows:
                w.writerow(["%.4f" % (t - t0)] + [r.get(n, "") for n in names])
        self.log("Exported %d rows to %s" % (len(self.rows), p), "ok")

    # ---------------- polling ----------------
    def _poll_tick(self):
        period = int(1000 / max(1, self.rate_hz))
        if self.drv and self.poll_enabled and not self._poll_busy and self.worker.q.empty():
            chans = [(t, fn, names) for t, fn, names, _ in MON if self.mon_sel[fn].get()]
            if chans:
                self._poll_busy = True
                drv = self.drv

                def job():
                    out = {}
                    for _, fn, _ in chans:
                        try:
                            out[fn] = getattr(drv, fn)()
                        except Exception as e:  # noqa
                            out[fn] = e
                    return out
                self.worker.submit(job, lambda r, c=chans: self._poll_done(r, c))
        self.after(max(12, period), self._poll_tick)

    def _poll_done(self, res, chans):
        self._poll_busy = False
        if isinstance(res, Exception) or not self.drv:
            return
        now = time.time()
        row = {}
        for title, fn, names in chans:
            r = res.get(fn)
            if isinstance(r, Exception):
                self.mon_text[fn].set("n/a")
                continue
            status, vals = split_result(r)
            if not status_ok(status):
                self.mon_text[fn].set(status_name(status))
                continue
            self.mon_text[fn].set(" / ".join(fmt(v) for v in vals))
            for i, v in enumerate(vals):
                nm = names[i] if i < len(names) else None
                if nm and isinstance(v, (int, float)):
                    row[nm] = float(v)
            if fn in DERIVED and vals and isinstance(vals[0], (int, float)):
                row[DERIVED[fn][0]] = float(vals[0]) * DERIVED[fn][1]
            if fn == "getMotorState" and len(vals) >= 2:
                self.latest["calibrated"], self.latest["armed"] = bool(vals[0]), bool(vals[1])
            if fn == "getTrajectoryDoneStatus" and vals:
                self.latest["traj"] = bool(vals[0])
        for sp, v in self.setpoints.items():
            row[sp] = v
        for nm, v in row.items():
            self.history.setdefault(nm, collections.deque(maxlen=6000)).append((now, v))
            self.latest[nm] = v
        if row:
            self.last_t = now
            self.rows.append((now, row))
        self.poll_times.append(now)
        if len(self.poll_times) > 2:
            hz = (len(self.poll_times) - 1) / max(1e-6, self.poll_times[-1] - self.poll_times[0])
            self.hz_lbl.config(text="actual %.1f Hz" % hz)
        self._update_live()
        for p in self.plots:
            if p.winfo_ismapped() and not p.paused:
                p.redraw()

    def _update_live(self):
        L = self.latest
        if "Motor velocity [deg/s]" in L:
            self.g_vel.set(L["Motor velocity [deg/s]"])
        if "Motor torque [Nm]" in L:
            self.g_tq.set(L["Motor torque [Nm]"])
        for key, nm, f in (("pos", "Output position [deg]", "%.1f"), ("iq", "Iq [A]", "%.3f"),
                           ("vbus", "Bus voltage [V]", "%.2f"), ("temp", "Driver temp [C]", "%.1f")):
            if nm in L:
                self.tile[key].config(text=f % L[nm])
        if "armed" in L:
            if not L.get("calibrated", True):
                self.chip_state.set("NOT CALIBRATED", "amber")
            elif L["armed"]:
                self.chip_state.set("ARMED", "green")
            else:
                self.chip_state.set("IDLE", "dim")
        if "Driver fault" in L:
            code = int(L["Driver fault"])
            self.chip_fault.set("FAULT 0x%X" % code if code else "no fault", "red" if code else "green")

    # ---------------- Configuration page ----------------
    def _page_config(self, page):
        top = tk.Frame(page, bg=T["bg"])
        top.pack(fill="x", pady=(0, 10))
        self.cards = []
        FancyButton(top, "Read ALL values", lambda: [c.read() for c in self.cards if c.spec["get"]], "blue", width=150, height=36).pack(side="left", padx=(0, 10))
        FancyButton(top, "Save configuration to driver", lambda: self.dcall("saveConfigurations"), "green", width=220, height=36).pack(side="left")
        lbl(top, "   Changes are RAM-only until you save them to the driver.", "m", color="amber").pack(side="left")
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        inner = sf.inner
        inner.grid_columnconfigure(0, weight=1, uniform="c")
        inner.grid_columnconfigure(1, weight=1, uniform="c")
        row = 0
        for group, gc_ in GROUP_COLORS.items():
            h = tk.Label(inner, text=group.upper(), bg=T["bg"], fg=col(gc_), font=FN["b"], anchor="w")
            h.grid(row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(14, 4))
            row += 1
            specs = [s for s in CONFIG_CARDS if s["group"] == group]
            for i, spec in enumerate(specs):
                cd = ConfigCard(inner, self, spec)
                cd.grid(row=row + i // 2, column=i % 2, sticky="nsew", padx=6, pady=5)
                self.cards.append(cd)
            row += (len(specs) + 1) // 2

    # ---------------- Maintenance page ----------------
    def _page_maint(self, page):
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        f = sf.inner
        f.grid_columnconfigure(0, weight=1, uniform="c")
        f.grid_columnconfigure(1, weight=1, uniform="c")

        def group(r, c, title, accent, buttons, span=1):
            o, b = make_card(f, title, accent, pad=14)
            o.grid(row=r, column=c, columnspan=span, sticky="nsew", padx=6, pady=6)
            for label, method, args, colr, msg in buttons:
                FancyButton(b, label, lambda m=method, a=args, g=msg: self.confirm_call(g, m, *a), colr, height=36).pack(fill="x", pady=4)
            return b
        group(0, 0, "Calibration  (the motor will move!)", "orange", CALIBRATION_BUTTONS)
        group(0, 1, "Persistence / power", "green", PERSIST_BUTTONS)
        o, b = make_card(f, "Device info", "blue", pad=14)
        o.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=6, pady=6)
        for i, (label, m) in enumerate(INFO_BUTTONS):
            FancyButton(b, label, lambda m=m: self.dcall(m), "blue", height=30, radius=8, font="s").grid(row=0, column=i, padx=4, sticky="w")
        o, b = make_card(f, "Configuration file / firmware", "violet", pad=14)
        o.grid(row=2, column=0, sticky="nsew", padx=6, pady=6)
        FancyButton(b, "Import configuration (JSON)...", self.import_cfg, "violet", height=36).pack(fill="x", pady=(0, 10))
        lbl(b, "Firmware file", "m").pack(anchor="w")
        self.fw_var = tk.StringVar()
        rr = tk.Frame(b, bg=T["panel"])
        rr.pack(fill="x", pady=(2, 6))
        mk_entry(rr, self.fw_var, width=30).pack(side="left", fill="x", expand=True, ipady=3)
        FancyButton(rr, "Browse", lambda: self.fw_var.set(filedialog.askopenfilename() or self.fw_var.get()), "slate", height=28, width=76, radius=8).pack(side="left", padx=6)
        dr = tk.Frame(b, bg=T["panel"])
        dr.pack(fill="x", pady=(0, 8))
        self.dfu_tg = Toggle(dr, False, color="violet")
        self.dfu_tg.pack(side="left")
        lbl(dr, "  Driver is already in DFU mode", "m").pack(side="left")
        FancyButton(b, "FLASH firmware", self.flash, "red", height=38).pack(fill="x")
        # CAN baud
        o, b = make_card(f, "CAN baud rate", "cyan", pad=14, subtitle="setCANBaudRate()  -  options come straight from your SDK's CANBaudRate enum.")
        o.grid(row=2, column=1, sticky="nsew", padx=6, pady=6)
        self.baud_var = tk.StringVar()
        self.baud_cb = ttk.Combobox(b, textvariable=self.baud_var, state="readonly", width=30, values=[])
        self.baud_cb.pack(anchor="w", ipady=2, pady=(0, 8))
        bb = tk.Frame(b, bg=T["panel"])
        bb.pack(anchor="w")
        FancyButton(bb, "Load options", self._load_baud, "slate", height=30, width=110, radius=8).pack(side="left", padx=(0, 6))
        FancyButton(bb, "Read current", lambda: self.dcall("getCANBaudRate"), "blue", height=30, width=110, radius=8).pack(side="left", padx=(0, 6))
        FancyButton(bb, "Set", self._set_baud, "green", height=30, width=70, radius=8).pack(side="left")

    def _load_baud(self):
        en = find_enum("CANBaudRate", self.args.demo)
        if en is None:
            self.log("CANBaudRate enum not found in the SDK - use the Console: setCANBaudRate(<value>)", "err")
            return
        self.baud_cb.config(values=list(en.__members__.keys()))
        self.log("Loaded %d CAN baud options from the SDK." % len(en.__members__), "ok")

    def _set_baud(self):
        en = find_enum("CANBaudRate", self.args.demo)
        name = self.baud_var.get()
        if en is None or name not in en.__members__:
            self._load_baud()
            self.log("Pick a baud rate from the list first.", "err")
            return
        self.confirm_call("Changing the CAN baud rate can make the driver unreachable on the bus until the master uses the same rate. Continue?",
                          "setCANBaudRate", en.__members__[name])

    def import_cfg(self):
        p = filedialog.askopenfilename(filetypes=[("JSON", "*.json"), ("All", "*")])
        if p:
            with open(p) as fh:
                text = fh.read()
            self.confirm_call("Write this configuration to the driver?", "importConfiguration", text)

    def flash(self):
        p = self.fw_var.get().strip()
        if not p or not os.path.isfile(p):
            self.log("Choose a firmware file first.", "err")
            return
        self.confirm_call("Flash firmware '%s'?\nDo NOT power off during flashing." % os.path.basename(p), "flash", p, self.dfu_tg.get())

    # ---------------- MAxxx page ----------------
    def _page_maxxx(self, page):
        o, f = make_card(page, "MA7xx / MA600 absolute encoder tools", "pink", pad=18,
                         subtitle="Applies to MA702 / MA732 / MA600 encoders configured as motor-side or output-side encoder.")
        o.pack(fill="x")
        self.side = tk.StringVar(value="Motor side encoder")
        lbl(f, "Encoder", "m").grid(row=0, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.side, state="readonly", width=24,
                     values=["Motor side encoder", "Output side encoder"]).grid(row=0, column=1, sticky="w", pady=6, ipady=2)
        enc = lambda: self.side.get().startswith("Output")  # noqa: E731
        self.bct, self.fw_w, self.reg, self.regdata, self.speed = (tk.StringVar(value=v) for v in ("", "", "0x00", "0x00", "30"))
        self.etx, self.ety = Toggle(f, False, color="pink"), Toggle(f, False, color="pink")

        def to_int(v):
            try:
                return int(str(v.get()), 0)
            except ValueError:
                self.log("Invalid number: %r" % v.get(), "err")
                return None

        def btn(text, fn, colr, r, c):
            FancyButton(f, text, fn, colr, height=28, width=78, radius=8, font="s").grid(row=r, column=c, padx=4)
        r = 1
        lbl(f, "BCT value", "n").grid(row=r, column=0, sticky="w", pady=8)
        mk_entry(f, self.bct, width=9).grid(row=r, column=1, sticky="w", ipady=3)
        btn("Get", lambda: self.dcall("getMAxxxBCTValue", enc(), cb=lambda res: self._fill(res, self.bct)), "blue", r, 2)
        btn("Set", lambda: (to_int(self.bct) is not None) and self.dcall("setMAxxxBCTValue", enc(), to_int(self.bct)), "green", r, 3)
        r += 1
        lbl(f, "Filter window", "n").grid(row=r, column=0, sticky="w", pady=8)
        mk_entry(f, self.fw_w, width=9).grid(row=r, column=1, sticky="w", ipady=3)
        btn("Get", lambda: self.dcall("getMAxxxFilterWindow", enc(), cb=lambda res: self._fill(res, self.fw_w)), "blue", r, 2)
        btn("Set", lambda: (to_int(self.fw_w) is not None) and self.dcall("setMAxxxFilterWindow", enc(), to_int(self.fw_w)), "green", r, 3)
        r += 1
        lbl(f, "Trimming  ETX / ETY", "n").grid(row=r, column=0, sticky="w", pady=8)
        tf = tk.Frame(f, bg=T["panel"])
        tf.grid(row=r, column=1, sticky="w")
        self.etx.pack(in_=tf, side="left")
        tk.Misc.lift(self.etx)
        lbl(tf, " ETX   ", "m").pack(side="left")
        self.ety.pack(in_=tf, side="left")
        tk.Misc.lift(self.ety)
        lbl(tf, " ETY", "m").pack(side="left")
        btn("Get", lambda: self.dcall("getMAxxxTrimmingSettings", enc(), cb=self._fill_trim), "blue", r, 2)
        btn("Set", lambda: self.dcall("setMAxxxTrimmingSettings", enc(), self.etx.get(), self.ety.get()), "green", r, 3)
        r += 1
        lbl(f, "SPI register  addr / data", "n").grid(row=r, column=0, sticky="w", pady=8)
        sf = tk.Frame(f, bg=T["panel"])
        sf.grid(row=r, column=1, sticky="w")
        mk_entry(sf, self.reg, width=6).pack(side="left", ipady=3)
        mk_entry(sf, self.regdata, width=6).pack(side="left", padx=6, ipady=3)
        btn("Read", lambda: (to_int(self.reg) is not None) and self.dcall(
            "getMAxxxSPIRegister", enc(), to_int(self.reg), cb=lambda res: self._fill(res, self.regdata, hexa=True)), "blue", r, 2)
        btn("Write", lambda: None if None in (to_int(self.reg), to_int(self.regdata)) else self.confirm_call(
            "Write SPI register %s = %s?" % (self.reg.get(), self.regdata.get()), "setMAxxxSPIRegister", enc(),
            to_int(self.reg), to_int(self.regdata)), "amber", r, 3)
        r += 1
        tk.Frame(f, bg=T["border"], height=1).grid(row=r, column=0, columnspan=5, sticky="ew", pady=12)
        r += 1
        lbl(f, "Off-axis calibration speed [deg/s]", "n").grid(row=r, column=0, sticky="w")
        mk_entry(f, self.speed, width=9).grid(row=r, column=1, sticky="w", ipady=3)

        def run_cal():
            try:
                spd = float(self.speed.get())
            except ValueError:
                self.log("Invalid speed", "err")
                return
            self.confirm_call("The motor will rotate at %.1f deg/s during calibration. Make sure it can spin freely. Continue?" % spd,
                              "runMAxxxOffAxisCalibration", enc(), spd)
        FancyButton(f, "Run off-axis calibration", run_cal, "orange", height=32, width=190, radius=9).grid(row=r, column=2, columnspan=2, padx=4)
        FancyButton(f, "Clear off-axis calibration", lambda: self.confirm_call("Clear off-axis calibration?", "clearMAxxxOffAxisCalibration", enc()),
                    "red", height=32, width=190, radius=9).grid(row=r, column=4, padx=4)

    def _fill(self, res, var, hexa=False):
        status, vals = split_result(res)
        if not isinstance(res, Exception) and status_ok(status) and vals:
            var.set(hex(vals[0]) if hexa else str(vals[0]))

    def _fill_trim(self, res):
        status, vals = split_result(res)
        if not isinstance(res, Exception) and status_ok(status) and len(vals) >= 2:
            self.etx.set(bool(vals[0]), silent=True)
            self.ety.set(bool(vals[1]), silent=True)

    # ---------------- Diagnostics page ----------------
    def _page_diag(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(1, weight=1)
        top = tk.Frame(page, bg=T["bg"])
        top.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        for text, fn, colr, w in (("Run health check", self.health_check, "green", 160),
                                  ("Read ALL errors", lambda: [self.dcall(m) for m in ("getErrorCode", "getDriverFault", "getDebugErrorCode")], "amber", 150),
                                  ("Clear driver errors", lambda: self.dcall("clearDriverErrors"), "orange", 160),
                                  ("Dump EVERY getter", self.dump_all, "violet", 160),
                                  ("Driver log -> terminal", self.log_stream, "slate", 170)):
            FancyButton(top, text, fn, colr, width=w, height=36).pack(side="left", padx=(0, 10))
        o, self.health = make_card(page, "Health check", "green", pad=14, subtitle="Click 'Run health check' for a quick traffic-light summary.")
        o.grid(row=1, column=0, sticky="nsew", padx=(0, 7))
        o2, b = make_card(page, "Individual reads", "lime", pad=14)
        o2.grid(row=1, column=1, sticky="nsew", padx=(7, 0))
        for i, (label, m) in enumerate(DIAG_BUTTONS):
            FancyButton(b, label, lambda m=m: self.dcall(m), "lime" if i % 2 == 0 else "cyan", height=28, radius=8, font="s").grid(
                row=i // 2, column=i % 2, padx=4, pady=3, sticky="ew")
        b.grid_columnconfigure(0, weight=1)
        b.grid_columnconfigure(1, weight=1)

    def log_stream(self):
        self.log("setOutputLogStream: low-level driver logs are sent to the terminal you started this script from.", "warn")
        self.dcall("setOutputLogStream", sys.stdout)

    def dump_all(self):
        if not self.drv:
            self.log("Not connected.", "err")
            return
        self.log("---- dump of every getter ----", "warn")
        for name in GETTERS:
            self.dcall(name)

    def health_check(self):
        drv = self.drv
        if not drv:
            self.log("Not connected.", "err")
            return
        fns = ("getBusVoltage", "getDCBusTripLevels", "getDriverFault", "getErrorCode", "getDebugErrorCode", "getMotorState",
               "getMotorEncoderState", "getMotorEncoderConfiguration", "getDriverTemperature", "getCANCommunicationStatus")

        def job():
            out = {}
            for fn in fns:
                try:
                    out[fn] = getattr(drv, fn)()
                except Exception as e:  # noqa
                    out[fn] = e
            return out

        def done(res):
            for w in self.health.winfo_children():
                w.destroy()
            if isinstance(res, Exception):
                self.log("Health check failed: %s" % res, "err")
                return

            def g(fn):
                r = res.get(fn)
                st, v = split_result(r)
                return v if not isinstance(r, Exception) and status_ok(st) else None
            rows = []
            vb, tr = g("getBusVoltage"), g("getDCBusTripLevels")
            if vb:
                if tr and len(tr) >= 2:
                    lo, hi = tr[0], tr[1]
                    st = "bad" if not lo < vb[0] < hi else "warn" if (vb[0] - lo < 2 or hi - vb[0] < 2) else "ok"
                    rows.append((st, "Bus voltage", "%.2f V  (trip levels %.1f - %.1f V)" % (vb[0], lo, hi)))
                else:
                    rows.append(("ok", "Bus voltage", "%.2f V" % vb[0]))
            else:
                rows.append(("bad", "Bus voltage", "could not read"))
            df, ec, dbg = g("getDriverFault"), g("getErrorCode"), g("getDebugErrorCode")
            fault_ok = (df is not None and not df[0]) and (ec is None or "NONE" in str(ec[0]).upper() or str(ec[0]) == "0")
            rows.append(("ok" if fault_ok else "bad", "Driver faults", "none" if fault_ok else "fault %s / %s" % (df, ec)))
            if dbg is not None:
                nz = [hex(x) for x in dbg if x]
                rows.append(("ok" if not nz else "warn", "Debug error codes", "all zero" if not nz else "non-zero: " + ", ".join(nz)))
            ms = g("getMotorState")
            if ms:
                rows.append(("ok" if ms[0] else "warn", "Motor calibrated", "yes" if ms[0] else "no - run calibration"))
                rows.append(("ok" if ms[1] else "dim", "Motor armed", "armed" if ms[1] else "idle (press ARM to drive)"))
            ecfg, est = g("getMotorEncoderConfiguration"), g("getMotorEncoderState")
            if ecfg is not None:
                rows.append(("warn" if ecfg[0] == 0 else "ok", "Motor encoder", "none configured - closed-loop modes unavailable" if ecfg[0] == 0 else "type %s configured" % ecfg[0]))
            if est and ecfg and ecfg[0] != 0:
                rows.append(("ok" if est[1] else "bad", "Encoder ready", "yes" if est[1] else "NOT ready"))
            tp = g("getDriverTemperature")
            if tp:
                rows.append(("ok" if tp[0] < 70 else "warn" if tp[0] < 85 else "bad", "Driver temperature", "%.1f °C" % tp[0]))
            can = g("getCANCommunicationStatus")
            if can:
                rows.append(("ok" if can[1] else "warn", "CAN heartbeat", "master connected: %s, heartbeat: %s" % (fmt(can[0]), fmt(can[1]))))
            colors = {"ok": "green", "warn": "amber", "bad": "red", "dim": "dim"}
            for i, (st, title, detail) in enumerate(rows):
                Chip(self.health, {"ok": "OK", "warn": "CHECK", "bad": "PROBLEM", "dim": "INFO"}[st], colors[st], bg=T["panel"]).grid(row=i, column=0, sticky="w", pady=3)
                tk.Label(self.health, text=title, bg=T["panel"], fg=T["text"], font=FN["b"]).grid(row=i, column=1, sticky="w", padx=12)
                tk.Label(self.health, text=detail, bg=T["panel"], fg=T["muted"], font=FN["n"]).grid(row=i, column=2, sticky="w")
        self.worker.submit(job, done)

    # ---------------- Console page ----------------
    def _page_console(self, page):
        o, f = make_card(page, "SDK console", "slate", pad=18,
                         subtitle="Run any SDK call. 'drv' is your Driver, 'iface' the interface. Results appear in the log below. Up/Down recalls history.")
        o.pack(fill="x")
        row = tk.Frame(f, bg=T["panel"])
        row.pack(fill="x")
        self.cmd = tk.StringVar()
        e = mk_entry(row, self.cmd)
        e.pack(side="left", fill="x", expand=True, ipady=6)
        e.bind("<Return>", lambda _: self.run_console())
        e.bind("<Up>", lambda _: self._hist(-1))
        e.bind("<Down>", lambda _: self._hist(1))
        FancyButton(row, "Run  ►", self.run_console, "green", width=100, height=36).pack(side="left", padx=(10, 0))
        tools = tk.Frame(f, bg=T["panel"])
        tools.pack(fill="x", pady=(12, 0))
        FancyButton(tools, "List SDK methods", self.list_methods, "blue", height=32, width=150).pack(side="left", padx=(0, 8))
        FancyButton(tools, "Check API coverage", self.coverage, "violet", height=32, width=160).pack(side="left", padx=(0, 8))
        lbl(f, "Quick snippets (click to insert)", "m").pack(anchor="w", pady=(14, 4))
        sn = FlowFrame(f)
        sn.pack(fill="x")
        for i, s in enumerate(("setVelocityControl(90)", "setPositionControl(180, 100)", "getMotorPosition()", "getVelocityControllerGains()",
                               "setVelocityControllerGains(0.02, 0.05)", "setTorqueControl(0.02, 360)", "isConnected()")):
            sn.add(ToggleChip(sn, s, PALETTE[i % len(PALETTE)], command=lambda c, s=s: self.cmd.set(s)))

    def _hist(self, d):
        if self.cmd_history:
            self.hist_idx = max(0, min(len(self.cmd_history) - 1, self.hist_idx + d))
            self.cmd.set(self.cmd_history[self.hist_idx])

    def run_console(self):
        text = self.cmd.get().strip()
        if not text:
            return
        if not self.cmd_history or self.cmd_history[-1] != text:
            self.cmd_history.append(text)
        self.hist_idx = len(self.cmd_history)
        drv, iface = self.drv, self.iface
        if drv is None:
            self.log("Not connected.", "err")
            return
        expr = text if text.startswith(("drv.", "iface.")) else "drv." + text
        self.log(">>> " + expr)

        def job():
            return eval(expr, {"drv": drv, "iface": iface, "time": time})  # noqa: S307 - your own console

        def done(res):
            self.log(("%s: %s" % (type(res).__name__, res)) if isinstance(res, Exception) else "= %r" % (res,),
                     "err" if isinstance(res, Exception) else "ok")
        self.worker.submit(job, done)

    def list_methods(self):
        if not self.drv:
            self.log("Not connected.", "err")
            return
        names = sorted(n for n in dir(self.drv) if not n.startswith("_"))
        self.log("Driver methods in YOUR SDK build (%d):\n  %s" % (len(names), ", ".join(names)), "warn")

    def coverage(self):
        if not self.drv:
            self.log("Not connected.", "err")
            return
        have = {n for n in dir(self.drv) if not n.startswith("_")}
        missing = [m for m in DOC_METHODS if m not in have]
        extra = sorted(have - set(DOC_METHODS))
        self.log("API coverage: %d/%d documented (0.3.6) methods exist in your SDK; every one has a control in this GUI." % (len(DOC_METHODS) - len(missing), len(DOC_METHODS)), "ok" if not missing else "warn")
        if missing:
            self.log("  Missing in your SDK build: " + ", ".join(missing), "err")
        if extra:
            self.log("  In your SDK but not in the 0.3.6 reference (use the Console): " + ", ".join(extra), "warn")


def main():
    ap = argparse.ArgumentParser(description="NDrive Z1 Control Panel")
    ap.add_argument("--demo", action="store_true", help="simulate a driver (no hardware needed)")
    ap.add_argument("--port", default="", help="prefill port, e.g. /dev/ttyACM0")
    ap.add_argument("--node", type=int, default=0, help="prefill CAN node ID")
    ap.add_argument("--sdk-path", default="", help="folder that contains the nmotion_transport package")
    args = ap.parse_args()
    if args.sdk_path:
        sys.path.insert(0, os.path.abspath(args.sdk_path))
    App(args).mainloop()


if __name__ == "__main__":
    main()
