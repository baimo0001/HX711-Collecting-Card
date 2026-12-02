# SPDX-License-Identifier: MIT
"""Real-time plot and keyboard-accessible parameter help."""

from collections import deque
from math import ceil, floor, log10
import tkinter as tk

from .recording import Measurement

PLOT_BG = "#151C27"
PLOT_BORDER = "#384353"
PLOT_GRID = "#2B384B"
PLOT_MINOR = "#1D2735"
PLOT_TEXT = "#A8B5C8"
RAW_COLOR = "#83B6FF"
FILTER_COLOR = "#EDBD79"

CHANNELS = (
    ("原始计数", "counts", "raw_counts"),
    ("去皮计数", "counts", "net_counts"),
    ("力值", "N", "force_n"),
)


class Tooltip:
    def __init__(self, widget: tk.Widget, text: str):
        self.widget = widget
        self.text = text
        self._timer = None
        self.window = None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<FocusIn>", self.schedule, add="+")
        widget.bind("<FocusOut>", self.hide, add="+")
        widget.bind("<Escape>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, _event=None):
        self.hide()
        self._timer = self.widget.after(325, self.show)

    def show(self):
        self.hide()
        root = self.widget.winfo_toplevel()
        window = self.window = tk.Toplevel(root)
        window.withdraw()
        window.overrideredirect(True)
        tk.Label(
            window, text=self.text, background="#282F3B", foreground="#E1E8F2",
            justify="left", wraplength=280, padx=12, pady=8, font="TkDefaultFont",
            highlightthickness=1, highlightbackground=PLOT_BORDER,
        ).pack()
        window.update_idletasks()
        x = self.widget.winfo_rootx() + self.widget.winfo_width() + 6
        y = self.widget.winfo_rooty() - 5
        x = max(0, min(x, root.winfo_screenwidth() - window.winfo_reqwidth() - 8))
        y = max(0, min(y, root.winfo_screenheight() - window.winfo_reqheight() - 40))
        window.geometry(f"+{x}+{y}")
        window.deiconify()
        window.lift()

    def hide(self, _event=None):
        if self._timer is not None:
            self.widget.after_cancel(self._timer)
            self._timer = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


def _y_bounds(low: float, high: float):
    padding = max((high - low) * 0.08, abs(low) * 0.005 if low == high else 0, 1e-12)
    low, high = low - padding, high + padding
    rough_step = (high - low) / 4
    base = 10 ** floor(log10(rough_step))
    step = next(base * n for n in (1, 2, 2.5, 5, 10) if base * n >= rough_step)
    return floor(low / step) * step, ceil(high / step) * step, step


class LivePlot(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, background=PLOT_BG, highlightthickness=1, highlightbackground=PLOT_BORDER,
                         height=330, width=570)
        self._history = deque(maxlen=24_000)
        self._channel = 1
        self._seconds = 30
        self._filter_visible = False
        self._dirty = True
        self.bind("<Configure>", self._resize)

    def _resize(self, _event):
        self._dirty = True

    def update_series(
        self, pending: tuple[Measurement, ...], channel: int, seconds: int, filter_visible: bool,
        *, clear: bool = False,
    ):
        if clear:
            self._history.clear()
        self._history.extend(pending)
        options = channel, seconds, filter_visible
        if clear or pending or options != (self._channel, self._seconds, self._filter_visible):
            self._dirty = True
        self._channel, self._seconds, self._filter_visible = options
        if self._dirty:
            self._draw()

    def _draw(self):
        self._dirty = False
        self.delete("all")
        left, top = 78, 35
        right, bottom = self.winfo_width() - 19, self.winfo_height() - 43
        if bottom <= top or right <= left:
            return
        name, unit, key = CHANNELS[self._channel]
        last_ms = self._history[-1].plot_ms if self._history else 0
        latest_second = last_ms / 1000
        end_second = max(self._seconds, latest_second)
        start_second = end_second - self._seconds
        window = []
        for point in reversed(self._history):
            t = point.plot_ms / 1000
            if t < start_second:
                break
            measured = getattr(point.sample, key)
            filtered = point.filtered[self._channel] if point.filtered and self._filter_visible else None
            window.append((t, None if measured is None else float(measured), filtered, point.segment))
        window.reverse()
        values = [value for _, raw, smooth, _ in window for value in (raw, smooth) if value is not None]
        default_half_range = 1 if unit == "N" else 10
        low, high = (min(values), max(values)) if values else (-default_half_range, default_half_range)
        if low == high == 0:
            low, high = -default_half_range, default_half_range
        y_min, y_max, step = _y_bounds(low, high)

        def x_position(seconds):
            return left + (seconds - start_second) * (right - left) / self._seconds

        def y_position(value):
            return bottom - (value - y_min) * (bottom - top) / (y_max - y_min)

        self.create_text(14, 16, text=f"{name}  /  {unit}", fill=PLOT_TEXT, anchor="w")
        for index in range(round((y_max - y_min) / step) * 3 + 1):
            value = y_min + index * step / 3
            y = y_position(value)
            major = index % 3 == 0
            self.create_line(left, y, right, y, fill=PLOT_GRID if major else PLOT_MINOR)
            if major:
                label = "0" if abs(value) < step * 1e-6 else f"{value:.5g}"
                self.create_text(left - 8, y, text=label, fill=PLOT_TEXT, anchor="e")

        x_step = self._seconds / 20
        first_tick = ceil(start_second / x_step)
        for tick in range(first_tick, first_tick + 21):
            value = tick * x_step
            if value > end_second:
                break
            x = x_position(value)
            major = tick % 4 == 0
            self.create_line(x, top, x, bottom, fill=PLOT_GRID if major else PLOT_MINOR)
            if major:
                self.create_text(x, bottom + 9, text=f"{value:g}", fill=PLOT_TEXT, anchor="n")
        self.create_text(right, bottom + 31, text="时间 (s)", fill=PLOT_TEXT, anchor="e")

        if not values:
            text = "当前窗口没有标定力值" if window else "连接串口或启动模拟数据后开始绘图"
            self.create_text((left + right) / 2, (top + bottom) / 2, text=text, fill=PLOT_TEXT)
            return

        self._draw_trace(window, 1, x_position, y_position, RAW_COLOR, "raw_trace")
        if self._filter_visible:
            self._draw_trace(window, 2, x_position, y_position, FILTER_COLOR, "kalman_trace")

    def _draw_trace(self, window, index, x_position, y_position, color, tag):
        coordinates = []
        previous_segment = None

        def draw_segment():
            if len(coordinates) == 2:
                x, y = coordinates
                self.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="", tags=tag)
            elif coordinates:
                self.create_line(*coordinates, fill=color, width=1.6, tags=tag)

        for point in window:
            seconds, segment, value = point[0], point[3], point[index]
            if value is None or segment != previous_segment:
                draw_segment()
                coordinates.clear()
            if value is not None:
                coordinates.extend((x_position(seconds), y_position(value)))
            previous_segment = segment
        draw_segment()
