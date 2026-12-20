"""Shared, welcoming desktop controls for the Foundry Workbench."""
from __future__ import annotations

import math
import tkinter as tk
from bisect import bisect_right
from tkinter import font as tkfont, ttk


INK = "#19343B"
TEAL = "#126F68"
GOLD = "#936000"
GOLD_HALO = "#F2D996"
SURFACE = "#E5EEEB"
MUTED = "#465C62"


class GlowButton(tk.Canvas):
    """A clear rounded button with one continuous gold arc circling its edge on hover."""

    def __init__(self, master, text="", command=None, style="TButton", state="normal", **kwargs):
        self._label = str(text)
        self._command = command
        self._style_name = style
        self._state = state
        self._font = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        self._height = 44
        self._width = max(94, self._font.measure(self._label) + 34)
        self._after_id = None
        self._phase_px = 0.0
        self._hovered = False
        self._focused = False
        self._parent_bg = self._background_for(master)
        super().__init__(master, width=self._width, height=self._height, bg=self._parent_bg,
                         highlightthickness=0, borderwidth=0, takefocus=1, **kwargs)
        self.bind("<Configure>", lambda _e: self._paint())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<FocusIn>", self._on_focus)
        self.bind("<FocusOut>", self._on_blur)
        self.bind("<Button-1>", self._on_click)
        self.bind("<KeyPress-space>", self._on_key)
        self.bind("<KeyPress-Return>", self._on_key)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._paint()

    @staticmethod
    def _background_for(widget):
        style = ttk.Style(widget)
        try:
            name = widget.cget("style") or "TFrame"
            return style.lookup(name, "background") or "#F5F7F5"
        except tk.TclError:
            return "#F5F7F5"

    def _colors(self):
        accent = self._style_name == "Accent.TButton"
        if self._state == "disabled":
            return "#E1E8E5", "#6D7E80", "#B9CAC5"
        if accent:
            return ("#0B5E58" if self._hovered else TEAL), "#FFFFFF", TEAL
        return ("#D7E8E2" if self._hovered else SURFACE), INK, "#AABDB7"

    @staticmethod
    def _rounded_path(width, height, margin=4, radius=11):
        """Sample a rounded rectangle perimeter in clockwise order."""
        left, top, right, bottom = margin, margin, width - margin, height - margin
        radius = min(radius, max(4, (bottom - top) / 2))
        specs = [
            ((right-radius, top+radius), -math.pi/2, 0.0),
            ((right-radius, bottom-radius), 0.0, math.pi/2),
            ((left+radius, bottom-radius), math.pi/2, math.pi),
            ((left+radius, top+radius), math.pi, 3*math.pi/2),
        ]
        points = [(left+radius, top), (right-radius, top)]
        for index, (center, start, end) in enumerate(specs):
            cx, cy = center
            for step in range(1, 13):
                angle = start + (end-start)*step/12
                points.append((cx+radius*math.cos(angle), cy+radius*math.sin(angle)))
            if index == 0:
                points.append((right, bottom-radius))
            elif index == 1:
                points.append((left+radius, bottom))
            elif index == 2:
                points.append((left, top+radius))
        return points

    @staticmethod
    def _path_lengths(points):
        lengths = [0.0]
        for a, b in zip(points, points[1:]):
            lengths.append(lengths[-1] + math.hypot(b[0]-a[0], b[1]-a[1]))
        lengths.append(lengths[-1] + math.hypot(points[0][0]-points[-1][0], points[0][1]-points[-1][1]))
        return lengths

    @staticmethod
    def _point_on_path(points, lengths, distance):
        total = lengths[-1]
        distance %= total
        index = max(0, min(len(points)-1, bisect_right(lengths, distance)-1))
        start_distance = lengths[index]
        end_distance = lengths[index+1]
        a = points[index]
        b = points[index+1] if index+1 < len(points) else points[0]
        span = max(1e-9, end_distance-start_distance)
        fraction = (distance-start_distance)/span
        return a[0]+fraction*(b[0]-a[0]), a[1]+fraction*(b[1]-a[1])

    def _gold_arc(self, width, height):
        path = self._rounded_path(width, height)
        cumulative = self._path_lengths(path)
        perimeter = cumulative[-1]
        arc_length = perimeter * 0.38
        start = self._phase_px % perimeter
        count = max(32, int(arc_length / 2.5))
        coords = []
        for n in range(count+1):
            x, y = self._point_on_path(path, cumulative, start + arc_length*n/count)
            coords.extend((x, y))
        accent = self._style_name == "Accent.TButton"
        halo = "#FFF0BD" if accent else GOLD_HALO
        gold = "#FFD15A" if accent else GOLD
        self.create_line(coords, fill=halo, width=7, capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True)
        self.create_line(coords, fill=gold, width=3, capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True)

    def _paint(self):
        if not self.winfo_exists():
            return
        self.delete("all")
        width = max(self._width, self.winfo_width())
        height = max(self._height, self.winfo_height())
        fill, foreground, outline = self._colors()
        self.create_round_rect(2, 2, width-2, height-2, 12, fill, outline)
        self.create_text(width/2, height/2, text=self._label, fill=foreground, font=self._font)
        if self._hovered and self._state != "disabled":
            self._gold_arc(width, height)
        elif self._focused and self._state != "disabled":
            focus_color = "#FFD15A" if self._style_name == "Accent.TButton" else INK
            self.create_round_rect(1, 1, width-1, height-1, 13, "", focus_color, 3)
        tk.Canvas.configure(self, cursor="hand2" if self._state != "disabled" else "arrow")

    def create_round_rect(self, x0, y0, x1, y1, radius, fill, outline, width=1):
        points = self._rounded_path(x1-x0, y1-y0, margin=0, radius=radius)
        points = [(x0+x, y0+y) for x, y in points]
        points = [coordinate for point in points for coordinate in point]
        return self.create_polygon(points, smooth=True, splinesteps=16, fill=fill, outline=outline, width=width)

    def _animate(self):
        self._after_id = None
        if not self._hovered or not self.winfo_exists():
            return
        self._phase_px += 3.0
        self._paint()
        self._after_id = self.after(40, self._animate)

    def _on_enter(self, _event=None):
        self._hovered = True
        self._paint()
        if self._after_id is None and self._state != "disabled":
            self._animate()

    def _on_leave(self, _event=None):
        self._hovered = False
        self._paint()
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None

    def _on_focus(self, _event=None):
        self._focused = True
        self._paint()

    def _on_blur(self, _event=None):
        self._focused = False
        self._paint()

    def _activate(self):
        if self._state != "disabled" and callable(self._command):
            self._command()

    def _on_click(self, _event=None):
        self.focus_set()
        self._activate()
        return "break"

    def _on_key(self, _event=None):
        self._activate()
        return "break"

    def _on_destroy(self, event):
        if event.widget is self and self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass

    def invoke(self):
        self._activate()

    def configure(self, cnf=None, **kwargs):
        if cnf:
            kwargs.update(cnf)
        for key, value in list(kwargs.items()):
            if key == "text":
                self._label = str(value)
                self._width = max(94, self._font.measure(self._label) + 34)
                tk.Canvas.configure(self, width=self._width)
                kwargs.pop(key)
            elif key == "command":
                self._command = value
                kwargs.pop(key)
            elif key == "style":
                self._style_name = value
                kwargs.pop(key)
            elif key == "state":
                self._state = value
                kwargs.pop(key)
        if kwargs:
            result = tk.Canvas.configure(self, **kwargs)
        else:
            result = None
        self._paint()
        return result

    config = configure
