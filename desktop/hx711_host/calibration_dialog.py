# SPDX-License-Identifier: MIT
"""Guide the operator through unloading, taking load samples and saving a fit."""

from datetime import datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Callable

from . import theme
from .acquisition import Acquisition, CALIBRATION_SAMPLES, Connection
from .calibration import CalibrationPoint, CalibrationProfile, load_calibration, mass_in_kg, save_calibration


def _number(value: Decimal, precision: int = 6) -> str:
    if not value:
        return "0"
    text = f"{value:.{precision}g}"
    return text.rstrip("0").rstrip(".") if "." in text and "e" not in text else text


class CalibrationDialog(tk.Toplevel):
    def __init__(
        self, parent: tk.Tk, acquisition: Acquisition,
        apply: Callable[[CalibrationProfile | None, str], None],
        active: CalibrationProfile | None, active_name: str,
    ):
        super().__init__(parent)
        self._acquisition = acquisition
        self._apply = apply
        self._run = None
        self._mass = None
        self._timer = None
        self._points = list(active.points) if active is not None else []
        self._fit = None
        self._weight = tk.StringVar(self)
        self._units = tk.StringVar(self, value="g")
        self._status = tk.StringVar(self, value="采集空载前，请卸下负载并等待计数稳定。")
        self._fit_summary = tk.StringVar(self)
        self._live_counts = tk.StringVar(self)
        self._active_text = tk.StringVar(self, value=self._source_text(active_name))

        self.title("HX711 标定向导")
        self.configure(background=theme.WINDOW)
        self.transient(parent)
        self.geometry("750x542")
        self.minsize(650, 495)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", self._close)
        self.bind("<Map>", self._on_map, add="+")
        self._layout()
        self._refresh_table()
        self._poll()

    @staticmethod
    def _source_text(name: str) -> str:
        return f"当前档案 · {name}" if name else "当前来源 · 设备力值"

    def _on_map(self, event):
        if event.widget is self:
            self.grab_set()
            self._zero_button.focus_set()

    def _layout(self):
        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="标定向导", style="Title.TLabel").pack(side="left")
        ttk.Label(header, textvariable=self._live_counts, style="State.TLabel").pack(side="right")
        ttk.Label(outer, textvariable=self._active_text, style="State.TLabel", wraplength=570).pack(
            anchor="w", pady=(3, 12),
        )

        capture = ttk.Frame(outer, style="Bordered.Panel.TFrame", padding=(12, 10))
        capture.pack(fill="x")
        ttk.Label(
            capture, text=f"每个标定点取 {CALIBRATION_SAMPLES} 个有效样本的平均值。"
                          "采完空载后，依次放上已知重量并等待读数稳定。",
            style="Muted.TLabel", wraplength=560,
        ).pack(anchor="w", pady=(0, 9))
        controls = ttk.Frame(capture, style="Panel.TFrame")
        controls.pack(fill="x")
        self._zero_button = ttk.Button(
            controls, text="采集空载", command=partial(self._start_capture, Decimal(0)),
        )
        self._zero_button.pack(side="left", padx=(0, 16))
        ttk.Label(controls, text="已知重量").pack(side="left", padx=(0, 6))
        self._weight_entry = ttk.Entry(controls, textvariable=self._weight, width=11)
        self._weight_entry.pack(side="left")
        self._weight_entry.bind("<Return>", self._start_load)
        self._units_box = ttk.Combobox(controls, textvariable=self._units, values=("g", "kg"),
                                     state="readonly", width=4)
        self._units_box.pack(side="left", padx=(5, 8))
        self._load_point_button = ttk.Button(controls, text="采集加载点", command=self._start_load)
        self._load_point_button.pack(side="left")

        table_area = ttk.Frame(outer, style="Bordered.Panel.TFrame", padding=(10, 9))
        table_area.pack(fill="both", expand=True, pady=10)
        style = ttk.Style(self)
        style.configure("Calibration.Treeview", background=theme.FIELD, fieldbackground=theme.FIELD,
                        foreground=theme.TEXT)
        style.configure("Calibration.Treeview.Heading", background=theme.CONTROL, foreground=theme.TEXT)
        style.map("Calibration.Treeview", background=[("selected", theme.SELECTED)])
        style.configure("Calibration.Vertical.TScrollbar", troughcolor=theme.FIELD,
                        background=theme.FIELD_BORDER, arrowcolor=theme.TEXT)

        table_box = ttk.Frame(table_area, style="Panel.TFrame")
        table_box.pack(fill="both", expand=True)
        columns = (
            ("mass", "重量 (g)", 100),
            ("counts", "平均去皮计数", 118),
            ("reference", "参考力 (N)", 106),
            ("fitted", "拟合力 (N)", 106),
            ("residual", "残差 (N)", 106),
        )
        self._table = ttk.Treeview(table_box, columns=tuple(key for key, _, _ in columns), show="headings",
                                   selectmode="browse", height=5, style="Calibration.Treeview")
        for key, title, width in columns:
            self._table.heading(key, text=title)
            self._table.column(key, width=width, minwidth=width - 16, anchor="e")
        self._table.bind("<<TreeviewSelect>>", lambda _event: self._update_controls())
        scrollbar = ttk.Scrollbar(table_box, orient="vertical", command=self._table.yview,
                                  style="Calibration.Vertical.TScrollbar")
        scrollbar.pack(side="right", fill="y")
        self._table.configure(yscrollcommand=scrollbar.set)
        self._table.pack(side="left", fill="both", expand=True)

        table_footer = ttk.Frame(table_area, style="Panel.TFrame")
        table_footer.pack(fill="x", pady=(7, 0))
        ttk.Label(table_footer, textvariable=self._fit_summary, style="Muted.TLabel", wraplength=440).pack(side="left")
        self._remove_button = ttk.Button(table_footer, text="移除加载点", command=self._remove_point,
                                         style="Detail.TButton")
        self._remove_button.pack(side="right")

        ttk.Label(outer, textvariable=self._status, style="State.TLabel", wraplength=570).pack(
            anchor="w", pady=(0, 8),
        )
        actions = ttk.Frame(outer)
        actions.pack(fill="x")
        self._load_file_button = ttk.Button(actions, text="载入档案…", command=self._load_file)
        self._load_file_button.pack(side="left", padx=(0, 6))
        self._device_button = ttk.Button(actions, text="使用设备力值", command=self._use_device)
        self._device_button.pack(side="left")
        ttk.Button(actions, text="关闭", command=self._close).pack(side="right")
        self._save_button = ttk.Button(actions, text="保存并启用…", command=self._save_file, style="Primary.TButton")
        self._save_button.pack(side="right", padx=(0, 6))

    def _update_controls(self):
        busy = self._mass is not None
        selected = self._table.selection()
        for widget, enabled in (
            (self._zero_button, not busy),
            (self._weight_entry, not busy),
            (self._units_box, not busy),
            (self._load_point_button, not busy and self._run is not None),
            (self._remove_button, not busy and bool(selected) and selected[0] != "0"),
            (self._load_file_button, not busy),
            (self._device_button, not busy),
            (self._save_button, not busy and self._fit is not None),
        ):
            widget.state(("!disabled",) if enabled else ("disabled",))

    def _start_load(self, _event=None):
        try:
            mass = mass_in_kg(self._weight.get(), self._units.get())
        except ValueError as error:
            self._status.set(str(error))
        else:
            self._start_capture(mass)

    def _start_capture(self, mass: Decimal):
        if self._mass is not None:
            return
        if mass > 0 and self._run is None:
            self._status.set("请先采集空载，再放上已知重量")
            return
        try:
            self._acquisition.start_calibration_capture(self._run if mass > 0 else None)
        except RuntimeError as error:
            self._status.set(str(error))
            return
        self._mass = mass
        self._update_controls()
        self._poll_capture()

    def _poll(self):
        state = self._acquisition.snapshot()
        value = "—"
        if (state.connection is Connection.LIVE and state.source == "serial" and state.latest is not None
                and time.monotonic() - state.last_received <= 2):
            value = f"{state.latest.sample.net_counts:,}"
        self._live_counts.set(f"实时去皮计数 · {value}")
        if self._mass is not None:
            self._poll_capture()
        self._timer = self.after(80, self._poll)

    def _poll_capture(self):
        capture = self._acquisition.calibration_capture()
        if capture is None:
            self._mass = None
            self._status.set("标定采样已取消")
            self._update_controls()
            return
        if capture.pending:
            label = "空载" if self._mass == 0 else "加载点"
            self._status.set(f"正在采集{label} · {capture.samples} / {CALIBRATION_SAMPLES}")
            return

        mass, self._mass = self._mass, None
        self._acquisition.cancel_calibration_capture()
        if capture.error:
            self._status.set(capture.error)
        else:
            point = CalibrationPoint(mass, capture.average_counts, capture.samples)
            if mass == 0:
                self._points = [point]
                self._run = capture.run
                self._status.set("空载已记录。放上第一个已知重量，待计数稳定后采集。")
                self._weight_entry.focus_set()
            else:
                self._points.append(point)
                self._status.set("加载点已记录。可采集另一组重量，或核对残差后保存。")
        self._refresh_table()

    def _refresh_table(self):
        self._fit = None
        summary = "残差 = 拟合力 − 参考力"
        if len(self._points) > 1:
            try:
                self._fit = CalibrationProfile(tuple(self._points))
            except ValueError as error:
                summary = str(error)
            else:
                max_error = max(abs(self._fit.residual_n(point)) for point in self._points)
                summary += f"    最大绝对残差 {_number(max_error, 5)} N"
        self._fit_summary.set(summary)
        self._table.delete(*self._table.get_children())
        for index, point in enumerate(self._points):
            fitted = _number(self._fit.force_n(point.average_counts)) if self._fit is not None else "—"
            residual = _number(self._fit.residual_n(point), 5) if self._fit is not None else "—"
            self._table.insert("", "end", iid=str(index), values=(
                "空载" if point.mass_kg == 0 else _number(point.mass_kg * 1000),
                f"{point.average_counts:,.2f}", _number(point.reference_force_n), fitted, residual,
            ))
        if self._points:
            self._table.see(str(len(self._points) - 1))
        self._update_controls()

    def _remove_point(self):
        selected = self._table.selection()
        if selected and selected[0] != "0":
            del self._points[int(selected[0])]
            self._status.set("已移除选中的加载点")
            self._refresh_table()

    def _save_file(self):
        filename = filedialog.asksaveasfilename(
            parent=self, title="保存标定档案", defaultextension=".json",
            filetypes=(("HX711 标定档案", "*.json"),),
            initialfile=datetime.now().strftime("HX711_标定_%Y%m%d_%H%M%S.json"),
        )
        if filename:
            target = Path(filename)
            try:
                save_calibration(target, self._fit)
                self._apply(self._fit, target.stem)
            except (OSError, RuntimeError) as error:
                self._status.set(f"保存或启用失败。{error}")
            else:
                self._active_text.set(self._source_text(target.stem))
                self._status.set("档案已保存并启用。关闭向导后可查看牛顿读数。")

    def _load_file(self):
        filename = filedialog.askopenfilename(
            parent=self, title="载入标定档案", filetypes=(("HX711 标定档案", "*.json"),),
        )
        if filename:
            source = Path(filename)
            try:
                profile = load_calibration(source)
                self._apply(profile, source.stem)
            except (OSError, ValueError, RuntimeError) as error:
                self._status.set(f"载入失败。{error}")
            else:
                self._run = None
                self._points = list(profile.points)
                self._active_text.set(self._source_text(source.stem))
                self._status.set("档案已载入并启用")
                self._refresh_table()

    def _use_device(self):
        try:
            self._apply(None, "")
        except RuntimeError as error:
            self._status.set(str(error))
        else:
            self._active_text.set(self._source_text(""))
            self._status.set("已切换到设备输出的力值")

    def _close(self, _event=None):
        if self._timer is not None:
            self.after_cancel(self._timer)
        self._acquisition.cancel_calibration_capture()
        self.destroy()
