# SPDX-License-Identifier: MIT
"""Real-time plot and keyboard-accessible parameter help."""

from collections import deque
from math import ceil, floor, log10
import tkinter as tk

from . import theme
from .recording import Measurement

CHANNELS = (
    ("原始计数", "counts", "raw_counts"),
    ("去皮计数", "counts", "net_counts"),
    ("推力", "N", "force_n"),
)
THRUST_CHANNEL = 2


class Tooltip:
    def __init__(self, widget: tk.Widget, text: str):
        self.widget = widget
        self.text = text
        self._timer = None
        self.window = None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<FocusIn>", lambda _event: self.show(), add="+")
        widget.bind("<FocusOut>", self.hide, add="+")
        widget.bind("<Escape>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, _event=None):
        if self._timer is None and self.window is None:
            self._timer = self.widget.after(325, self.show)

    def show(self):
        if self.window is not None:
            return
        self.hide()
        root = self.widget.winfo_toplevel()
        window = self.window = tk.Toplevel(root)
        window.withdraw()
        window.overrideredirect(True)
        tk.Label(
            window, text=self.text, background=theme.CONTROL, foreground=theme.TEXT,
            justify="left", wraplength=280, padx=12, pady=8, font=theme.BODY_FONT,
            highlightthickness=1, highlightbackground=theme.BORDER,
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
        super().__init__(master, background=theme.PLOT, highlightthickness=1, highlightbackground=theme.BORDER,
                         height=330, width=570)
        self._history = deque(maxlen=24_000)
        self._channel = 1
        self._seconds = 30
        self._filter_visible = False
        self._empty_message = ""
        self._dirty = True
        self.bind("<Configure>", self._resize)

    def _resize(self, _event):
        self._dirty = True

    def update_series(
        self, pending: tuple[Measurement, ...], channel: int, seconds: int, filter_visible: bool,
        *, empty_message: str, clear: bool = False,
    ):
        if clear:
            self._history.clear()
        self._history.extend(pending)
        options = channel, seconds, filter_visible, empty_message
        if clear or pending or options != (self._channel, self._seconds, self._filter_visible, self._empty_message):
            self._dirty = True
        self._channel, self._seconds, self._filter_visible, self._empty_message = options
        if self._dirty:
            self._draw()

    def _draw(self):
        self._dirty = False
        self.delete("all")
        left, top = 74, 38
        right, bottom = self.winfo_width() - 22, self.winfo_height() - 48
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
        elif self._channel == THRUST_CHANNEL:
            low, high = min(0.0, low), max(0.0, high)
        y_min, y_max, step = _y_bounds(low, high)

        def x_position(seconds):
            return left + (seconds - start_second) * (right - left) / self._seconds

        def y_position(value):
            return bottom - (value - y_min) * (bottom - top) / (y_max - y_min)

        self.create_text(14, 17, text=f"{name} ({unit})", fill=theme.AXIS_TEXT, anchor="w",
                         font=theme.AXIS_FONT, tags="axis_title")
        for index in range(round((y_max - y_min) / step) + 1):
            value = y_min + index * step
            y = y_position(value)
            zero = abs(value) < step * 1e-6
            self.create_line(left, y, right, y, fill=theme.ZERO_LINE if zero else theme.GRID,
                             width=1.5 if zero else 1)
            label = "0" if zero else f"{value:.5g}"
            self.create_text(left - 9, y, text=label, fill=theme.AXIS_TEXT, anchor="e", font=theme.AXIS_FONT)

        x_step = self._seconds / 5
        first_tick = ceil(start_second / x_step)
        for tick in range(first_tick, first_tick + 6):
            value = tick * x_step
            if value > end_second:
                break
            x = x_position(value)
            self.create_line(x, top, x, bottom, fill=theme.GRID)
            self.create_text(x, bottom + 8, text=f"{value:g}", fill=theme.AXIS_TEXT, anchor="n", font=theme.AXIS_FONT)
        self.create_text(right, bottom + 33, text="时间 (s)", fill=theme.AXIS_TEXT, anchor="e", font=theme.AXIS_FONT)

        if not values:
            text = "等待设备发送标定后的力值 (N)" if window else self._empty_message
            self.create_text((left + right) / 2, (top + bottom) / 2, text=text, fill=theme.MUTED,
                             font=theme.BODY_FONT, tags="empty_message")
            return

        self._draw_trace(window, 1, x_position, y_position, theme.ACCENT, "raw_trace")
        if self._filter_visible:
            self._draw_trace(window, 2, x_position, y_position, theme.FILTER, "kalman_trace")

    def _draw_trace(self, window, index, x_position, y_position, color, tag):
        coordinates = []
        previous_segment = None

        def draw_segment():
            if len(coordinates) == 2:
                x, y = coordinates
                self.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="", tags=tag)
            elif coordinates:
                self.create_line(*coordinates, fill=color, width=2, tags=tag)

        for point in window:
            seconds, segment, value = point[0], point[3], point[index]
            if value is None or segment != previous_segment:
                draw_segment()
                coordinates.clear()
            if value is not None:
                coordinates.extend((x_position(seconds), y_position(value)))
            previous_segment = segment
        draw_segment()
