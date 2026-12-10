# SPDX-License-Identifier: MIT
"""Tk presentation for the acquisition card."""

from datetime import datetime
from functools import partial
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import time
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk

from . import theme
from .acquisition import Acquisition, Connection, Snapshot
from .calibration import CalibrationProfile
from .calibration_dialog import CalibrationDialog
from .kalman import DEFAULT_SETTINGS, KalmanSettings
from .protocol import BAUD_RATE
from .streams import DemoStream, SerialStream, available_ports
from .widgets import CHANNELS, THRUST_CHANNEL, LivePlot, Tooltip

PARAMETERS = (
    ("Q", "q", "Q 是读数每 0.1 秒内可能实际变化的程度。增大 Q，曲线跟得更快，也会多保留抖动。"
     "减小 Q，曲线更平滑，但跟随变化更慢。默认 0.02，可先试 0.01 或 0.04。"),
    ("R", "r", "R 是你认为原始测量有多嘈杂。增大 R，曲线更平滑。减小 R，曲线更贴近原始读数。"
     "默认 1。先固定 R、只调 Q，更容易比较效果。"),
    ("P₀", "p0", "P₀ 是滤波刚启动时对首个读数的不确定程度。增大 P₀，滤波开始时更快采纳后来的读数。"
     "减小 P₀，开始时更相信首点。主要影响刚启动的几次更新，通常保留默认 1。"),
)

DEVICE_NOTICES = {
    "TARE_UNLOADED": "采集卡正在去皮，请保持传感器空载",
    "HX711_NOT_READY": "采集卡报告 HX711 未就绪",
    "HX711_READY": "HX711 已就绪",
    "SD_INIT_FAILED": "板载 SD 卡初始化失败",
    "SD_OPEN_FAILED": "板载 SD 卡文件打开失败",
    "SD_HEADER_FAILED": "板载 SD 卡表头写入失败",
    "SD_NO_FREE_FILENAME": "板载 SD 卡没有可用文件名",
    "SD_SYNC_FAILED": "板载 SD 卡同步失败",
    "SD_WRITE_FAILED": "板载 SD 卡写入失败",
}


def _notice_text(notice: str) -> str:
    if notice.startswith("ZERO_COUNTS="):
        return "采集卡已去皮，零点 " + notice.split("=", 1)[1]
    if notice.startswith("SD_FILE="):
        return "板载 SD 文件 " + notice.split("=", 1)[1]
    return DEVICE_NOTICES.get(notice, notice)


class DesktopApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.acquisition = Acquisition()
        self._ports = {}
        self._connection_id = 0
        self._export_thread = None
        self._export_result = SimpleQueue()
        self._action_message = tk.StringVar()
        self._filter_on = tk.BooleanVar(value=False)
        self._params = {}
        self._help_markers = []
        self._state_text = tk.StringVar(value="未连接")
        self._device_text = tk.StringVar()
        self._record_text = tk.StringVar(value="尚未记录")
        self._impulse_value = tk.StringVar(value="—")
        self._impulse_details = tk.StringVar()
        self._baud = tk.StringVar(value=str(BAUD_RATE))
        self._port_name = tk.StringVar()
        self._calibration_window = None
        self._active_calibration = None
        self._calibration_name = ""
        self._force_source = tk.StringVar(value="力值来源 · 设备")
        self._readings = [tk.StringVar(value="—") for _ in CHANNELS]
        self._channel = tk.IntVar(value=1)
        self._span = tk.StringVar(value="30 秒")

        root.title("HX711 采集卡上位机")
        root.configure(background=theme.WINDOW)
        root.geometry("1160x750")
        root.minsize(860, 630)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._styles()
        self._layout()
        self._refresh_ports()
        self._poll()

    def _styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self._fonts = {}
        for name, family, size, weight in (
            ("body", theme.BODY_FONT, theme.BODY_SIZE, "normal"),
            ("label", theme.BODY_FONT, theme.LABEL_SIZE, "normal"),
            ("section", theme.BODY_FONT, theme.SECTION_SIZE, "bold"),
            ("title", theme.BODY_FONT, theme.TITLE_SIZE, "bold"),
            ("readout", theme.NUMBER_FONT, theme.READOUT_SIZE, "bold"),
            ("count", theme.NUMBER_FONT, theme.COUNT_SIZE, "normal"),
        ):
            face = font.nametofont(family).copy()
            face.configure(size=size, weight=weight)
            self._fonts[name] = face

        style.configure(
            ".", font=self._fonts["body"], background=theme.PANEL, foreground=theme.TEXT, bordercolor=theme.BORDER,
            lightcolor=theme.PANEL, darkcolor=theme.PANEL, selectbackground=theme.SELECTED,
            selectforeground=theme.TEXT, focuscolor=theme.ACCENT,
        )
        style.configure("TFrame", background=theme.WINDOW)
        style.configure("Panel.TFrame", background=theme.PANEL)
        style.configure("Bordered.Panel.TFrame", borderwidth=1, relief="solid",
                        lightcolor=theme.BORDER, darkcolor=theme.BORDER)
        style.configure("TLabel", background=theme.PANEL, foreground=theme.TEXT)
        style.configure("Muted.TLabel", foreground=theme.MUTED, font=self._fonts["label"])
        style.configure("Title.TLabel", background=theme.WINDOW, font=self._fonts["title"])
        style.configure("Heading.TLabel", font=self._fonts["section"])
        style.configure("Value.TLabel", font=self._fonts["readout"])
        style.configure("Impulse.Value.TLabel", foreground=theme.ACCENT)
        style.configure("Count.TLabel", font=self._fonts["count"])
        style.configure("State.TLabel", background=theme.WINDOW, foreground=theme.MUTED)
        style.configure("Live.State.TLabel", foreground=theme.LIVE)
        field_edges = [("disabled", theme.BORDER), ("focus", theme.ACCENT)]
        style.configure("TEntry", fieldbackground=theme.FIELD, insertcolor=theme.TEXT,
                        bordercolor=theme.FIELD_BORDER, padding=(8, 6))
        style.map("TEntry", bordercolor=field_edges)
        style.configure("TCombobox", fieldbackground=theme.FIELD, arrowcolor=theme.MUTED,
                        bordercolor=theme.FIELD_BORDER, padding=(8, 6))
        style.map("TCombobox", fieldbackground=[("readonly", theme.FIELD)],
                  selectbackground=[("readonly", theme.FIELD)], bordercolor=field_edges)
        self.root.option_add("*TCombobox*Listbox.background", theme.FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground", theme.TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", theme.SELECTED)
        self.root.option_add("*TCombobox*Listbox.selectForeground", theme.TEXT)
        style.configure("TCheckbutton", indicatorbackground=theme.FIELD, indicatorforeground=theme.TEXT, padding=(2, 3))
        style.map("TCheckbutton", background=[("active", theme.PANEL)],
                  indicatorbackground=[("selected", theme.PRIMARY)], indicatorcolor=[("selected", theme.PRIMARY)])
        style.configure("TButton", padding=(10, 7), background=theme.CONTROL, borderwidth=1)
        style.map("TButton", background=[("disabled", theme.PANEL), ("pressed", theme.SELECTED), ("active", theme.HOVER)],
                  foreground=[("disabled", theme.DISABLED)], bordercolor=[("focus", theme.ACCENT)])
        style.configure("Primary.TButton", background=theme.PRIMARY, foreground=theme.ON_PRIMARY)
        style.map(
            "Primary.TButton",
            background=[("disabled", theme.PANEL), ("pressed", theme.PRIMARY_PRESSED), ("active", theme.PRIMARY_HOVER)],
        )
        style.configure("Stop.TButton", foreground=theme.FILTER)
        style.configure("Help.TButton", padding=(3, 5), foreground=theme.ACCENT)
        style.configure("Detail.TButton", padding=(8, 4))
        style.configure("Channel.Toolbutton", background=theme.PANEL, foreground=theme.MUTED, padding=(9, 6))
        style.map("Channel.Toolbutton", background=[("selected", theme.SELECTED), ("active", theme.HOVER)],
                  foreground=[("selected", theme.TEXT)],
                  bordercolor=[("focus", theme.ACCENT), ("selected", theme.BORDER)])
        style.configure("TSeparator", background=theme.BORDER, lightcolor=theme.BORDER, darkcolor=theme.BORDER)

    def _layout(self):
        outer = ttk.Frame(self.root, padding=(18, 15))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(outer)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        ttk.Label(toolbar, text="HX711 采集卡上位机", style="Title.TLabel").pack(side="left")
        self._state_label = ttk.Label(toolbar, textvariable=self._state_text, style="State.TLabel")
        self._state_label.pack(side="right")
        self._quality_button = ttk.Button(toolbar, text="采样质量", style="Detail.TButton",
                                          command=self._show_sampling_quality)
        self._quality_button.pack(side="right", padx=(10, 0), before=self._state_label)
        self._device_details = ttk.Button(toolbar, text="设备消息", style="Detail.TButton",
                                          command=self._show_device_details)

        sidebar = ttk.Frame(outer, style="Bordered.Panel.TFrame", padding=(15, 14))
        sidebar.grid(row=1, column=0, sticky="ns", padx=(0, 12))
        self._connection_controls(sidebar)
        self._filter_controls(sidebar)

        viewer = ttk.Frame(outer, style="Bordered.Panel.TFrame", padding=(14, 13))
        viewer.grid(row=1, column=1, sticky="nsew")
        self._viewer(viewer)

        footer = ttk.Frame(outer, style="Bordered.Panel.TFrame", padding=(13, 9))
        footer.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self._record_text, style="Heading.TLabel").grid(row=0, column=0, sticky="w")

        actions = ttk.Frame(footer, style="Panel.TFrame")
        actions.grid(row=0, column=1, sticky="e")
        self._start_button = ttk.Button(actions, text="开始记录", style="Primary.TButton", command=self._start)
        self._stop_button = ttk.Button(actions, text="结束记录", style="Stop.TButton", command=self._stop)
        self._impulse_button = ttk.Button(actions, text="计算总冲", command=self._calculate_impulse)
        self._export_button = ttk.Button(actions, text="导出为 CSV", command=self._request_export)
        self._thrust_export_button = ttk.Button(
            actions, text="导出仿真 CSV", command=partial(self._request_export, thrust_curve=True),
        )
        for column, button in enumerate((
            self._start_button, self._stop_button, self._impulse_button,
            self._export_button, self._thrust_export_button,
        )):
            button.grid(row=0, column=column, padx=(6, 0))

        ttk.Label(footer, textvariable=self._action_message, style="Muted.TLabel", wraplength=460).grid(
            row=1, column=0, sticky="w", pady=(4, 0)
        )
        ttk.Label(footer, textvariable=self._impulse_details, style="Muted.TLabel").grid(
            row=1, column=1, sticky="e", pady=(4, 0)
        )

    def _connection_controls(self, panel):
        box = ttk.Frame(panel, style="Panel.TFrame")
        box.pack(fill="x")
        box.columnconfigure(0, weight=1)
        ttk.Label(box, text="串口连接", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(box, text="串口", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(9, 2))
        self._port_box = ttk.Combobox(box, textvariable=self._port_name, width=20)
        self._port_box.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Label(box, text="波特率", style="Muted.TLabel").grid(row=3, column=0, sticky="w", pady=(9, 2))
        self._baud_box = ttk.Combobox(
            box, textvariable=self._baud, values=("9600", "19200", "38400", "57600", "115200", "230400"),
            width=8,
        )
        self._baud_box.grid(row=4, column=0, sticky="ew")
        self._refresh_button = ttk.Button(box, text="刷新串口", command=self._refresh_ports)
        self._refresh_button.grid(row=4, column=1, padx=(5, 0), sticky="ew")
        self._connect_button = ttk.Button(box, text="连接", command=self._connect)
        self._connect_button.grid(row=5, column=0, pady=(8, 0), sticky="ew")
        self._demo_button = ttk.Button(box, text="模拟数据", command=self.start_demo)
        self._demo_button.grid(row=5, column=1, padx=(5, 0), pady=(8, 0), sticky="ew")
        self._calibration_button = ttk.Button(box, text="标定向导", command=self._open_calibration)
        self._calibration_button.grid(row=6, column=0, columnspan=2, pady=(8, 2), sticky="ew")
        ttk.Label(box, textvariable=self._force_source, style="Muted.TLabel").grid(
            row=7, column=0, columnspan=2, sticky="w",
        )
        ttk.Separator(panel).pack(fill="x", pady=15)

    def _filter_controls(self, panel):
        box = ttk.Frame(panel, style="Panel.TFrame")
        box.pack(fill="x")
        box.columnconfigure(2, weight=1)
        ttk.Label(box, text="卡尔曼滤波", style="Heading.TLabel").grid(row=0, columnspan=3, sticky="w")
        self._filter_box = ttk.Checkbutton(
            box, text="启用滤波", variable=self._filter_on, command=self._toggle_filter,
        )
        self._filter_box.grid(row=1, columnspan=3, sticky="w", pady=(5, 6))
        for row, (label, name, help_text) in enumerate(PARAMETERS, 2):
            ttk.Label(box, text=label, width=3).grid(row=row, column=0, sticky="w", pady=2)
            marker = ttk.Button(box, text="！", width=2, style="Help.TButton")
            marker.grid(row=row, column=1, padx=(0, 8))
            tooltip = Tooltip(marker, help_text)
            marker.configure(command=tooltip.show)
            self._help_markers.append((marker, tooltip))
            value = self._params[name] = tk.StringVar(value=f"{getattr(DEFAULT_SETTINGS, name):g}")
            entry = ttk.Entry(box, textvariable=value, width=12)
            entry.grid(row=row, column=2, sticky="ew", pady=2)
            entry.bind("<Return>", lambda _event: self._apply_filter())
        buttons = ttk.Frame(panel, style="Panel.TFrame")
        buttons.pack(fill="x", pady=(7, 0))
        buttons.columnconfigure((0, 1), weight=1)
        ttk.Button(buttons, text="应用参数", command=self._apply_filter).grid(row=0, column=0, sticky="ew")
        ttk.Button(buttons, text="恢复默认", command=self._restore_filter).grid(
            row=0, column=1, sticky="ew", padx=(5, 0)
        )

    def _viewer(self, viewer):
        readings = ttk.Frame(viewer, style="Panel.TFrame")
        readings.pack(fill="x")
        readouts = (
            ("当前推力 (N)", self._readings[THRUST_CHANNEL], "Value.TLabel"),
            ("本次总冲 (N·s)", self._impulse_value, "Impulse.Value.TLabel"),
            ("去皮计数", self._readings[1], "Count.TLabel"),
            ("原始计数", self._readings[0], "Count.TLabel"),
        )
        for index, (label, value, style) in enumerate(readouts):
            column = index * 2
            readings.columnconfigure(column, weight=1, uniform="readings")
            ttk.Label(readings, text=label, style="Muted.TLabel").grid(row=0, column=column, sticky="w", padx=8)
            ttk.Label(readings, textvariable=value, style=style).grid(row=1, column=column, sticky="w", padx=8, pady=(3, 0))
            if index < len(readouts) - 1:
                ttk.Separator(readings, orient="vertical").grid(row=0, column=column + 1, rowspan=2, sticky="ns")

        ttk.Separator(viewer).pack(fill="x", pady=(12, 8))
        tools = ttk.Frame(viewer, style="Panel.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        self._thrust_view = ttk.Radiobutton(tools, text="推力曲线", value=THRUST_CHANNEL,
                                            variable=self._channel, style="Channel.Toolbutton")
        self._thrust_view.pack(side="left")
        for index in (1, 0):
            ttk.Radiobutton(tools, text=CHANNELS[index][0], value=index, variable=self._channel,
                            style="Channel.Toolbutton").pack(side="left", padx=(3, 0))
        ttk.Combobox(
            tools, state="readonly", width=6, textvariable=self._span, values=("10 秒", "30 秒", "60 秒"),
        ).pack(side="right")
        legend = ttk.Frame(tools, style="Panel.TFrame")
        legend.pack(side="right", padx=(0, 8))
        self._legend_item(legend, "原始", theme.ACCENT)
        self._kalman_key = ttk.Frame(legend, style="Panel.TFrame")
        self._legend_item(self._kalman_key, "滤波", theme.FILTER)
        self.plot = LivePlot(viewer)
        self.plot.pack(fill="both", expand=True)

    @staticmethod
    def _legend_item(legend, label, color):
        key_line = tk.Canvas(legend, width=13, height=10, background=theme.PANEL, highlightthickness=0)
        key_line.create_line(0, 5, 13, 5, fill=color, width=2)
        key_line.pack(side="left")
        ttk.Label(legend, text=label, style="Muted.TLabel").pack(side="left", padx=(4, 8))

    def _refresh_ports(self):
        selection = self._ports.get(self._port_name.get(), self._port_name.get().strip())
        try:
            ports = available_ports()
        except (OSError, ValueError) as error:
            self._action_message.set(f"无法列出串口。{error}")
            return
        self._ports = {
            f"{device} ({description})" if description and description != "n/a" else device: device
            for device, description in ports
        }
        self._port_box.configure(values=tuple(self._ports))
        matching = next((label for label, device in self._ports.items() if device == selection), None)
        if matching is None and selection:
            matching = selection
        if matching is None:
            matching = next(
                (label for label in self._ports if "usb" in label.lower() or label.startswith("COM")),
                "",
            )
        self._port_name.set(matching)

    def _connect(self):
        state = self.acquisition.snapshot()
        if state.connection is not Connection.IDLE:
            self.acquisition.disconnect()
            return
        value = self._port_name.get().strip()
        port = self._ports.get(value, value)
        try:
            baud = int(self._baud.get())
            if not 1 <= baud <= 4_000_000:
                raise ValueError
        except ValueError:
            self._action_message.set("请输入 1 到 4000000 之间的整数波特率")
            return
        if not port:
            self._action_message.set("请选择串口，或先插入采集卡再刷新串口列表")
            return
        self._open("serial", partial(SerialStream, port, baud))

    def start_demo(self):
        self._open("demo", DemoStream)

    def _open_calibration(self):
        if self._calibration_window is not None and self._calibration_window.winfo_exists():
            self._calibration_window.lift()
        elif not self.acquisition.snapshot().recording:
            self._calibration_window = CalibrationDialog(
                self.root, self.acquisition, self._apply_calibration,
                self._active_calibration, self._calibration_name,
            )

    def _apply_calibration(self, profile: CalibrationProfile | None, name: str):
        self.acquisition.set_calibration(profile, name)
        if self._active_calibration != profile:
            self._connection_id = -1
        self._active_calibration = profile
        self._calibration_name = name
        if profile is not None:
            self._channel.set(THRUST_CHANNEL)

    def _show_device_details(self):
        messagebox.showinfo("设备消息", self._device_text.get(), parent=self.root)

    def _show_sampling_quality(self):
        try:
            quality = self.acquisition.recording_quality()
        except RuntimeError as error:
            self._action_message.set(str(error))
        else:
            messagebox.showinfo("本次记录的采样质量", quality.describe(), parent=self.root)

    def _open(self, source, open_stream):
        try:
            self.acquisition.connect(source, open_stream)
            self._action_message.set("")
        except RuntimeError as error:
            self._action_message.set(str(error))

    def _toggle_filter(self):
        if self._filter_on.get():
            if not self._apply_filter():
                self._filter_on.set(False)
        else:
            self.acquisition.set_filter(None)
            self._action_message.set("卡尔曼滤波已关闭")

    def _apply_filter(self):
        try:
            values = {}
            for label, name, _ in PARAMETERS:
                try:
                    values[name] = float(self._params[name].get())
                except ValueError:
                    raise ValueError(f"请为 {label} 输入数字，小数点用英文句点") from None
            settings = KalmanSettings(**values)
        except ValueError as error:
            self._action_message.set(str(error))
            return False
        self.acquisition.set_filter(settings if self._filter_on.get() else None)
        self._action_message.set("已应用滤波参数" if self._filter_on.get() else "参数已设置，勾选后启用")
        return True

    def _restore_filter(self):
        for name, value in self._params.items():
            value.set(f"{getattr(DEFAULT_SETTINGS, name):g}")
        self._apply_filter()

    def _start(self):
        state = self.acquisition.snapshot()
        if state.unsaved and not messagebox.askyesno(
            "完整记录未导出", "开始新记录会替换上一段完整记录。继续吗？", parent=self.root
        ):
            return
        try:
            self.acquisition.start_recording()
            self._action_message.set("")
            self._impulse_value.set("—")
            self._impulse_details.set("")
        except (OSError, RuntimeError) as error:
            self._action_message.set(f"无法开始记录。{error}")

    def _stop(self):
        self.acquisition.stop_recording()
        self._action_message.set("")

    def _calculate_impulse(self):
        try:
            result = self.acquisition.total_impulse()
        except (RuntimeError, ValueError) as error:
            self._action_message.set(str(error))
            return
        self._impulse_value.set(f"{result.newton_seconds:.6g}")
        self._impulse_details.set(
            f"积分时长 {result.duration_ms / 1000:g} s，"
            f"最大采样间隔 {result.max_interval_ms:,} ms"
        )
        self._action_message.set("")

    def _request_export(self, *, thrust_curve: bool = False):
        filename = "HX711_thrust_%Y%m%d_%H%M%S.csv" if thrust_curve else "HX711_%Y%m%d_%H%M%S.csv"
        path = filedialog.asksaveasfilename(
            parent=self.root, title="导出仿真推力曲线" if thrust_curve else "导出采集记录", defaultextension=".csv",
            filetypes=(("CSV 文件", "*.csv"),),
            initialfile=datetime.now().strftime(filename),
        )
        if path:
            self.export(Path(path), thrust_curve=thrust_curve)

    def export(self, path: Path, *, thrust_curve: bool = False):
        def write():
            try:
                result = self.acquisition.export_last(path, thrust_curve=thrust_curve)
            except (OSError, RuntimeError, ValueError) as error:
                self._export_result.put(f"导出失败。{error}")
            else:
                message = f"已导出 {path.name}"
                if result is not None:
                    changes = [
                        f"{count:,} 行{action}" for count, action in (
                            (result.duplicate_rows, "同毫秒合并"),
                            (result.clipped_rows, "负值置零"),
                            (result.added_endpoints, "零端点补入"),
                        ) if count
                    ]
                    if changes:
                        message += " · " + "，".join(changes)
                self._export_result.put(message)

        if self._export_thread is None:
            self._action_message.set("正在导出 CSV…")
            self._export_thread = Thread(target=write, daemon=True)
            self._export_thread.start()

    def _render(self, state: Snapshot):
        active = state.connection is not Connection.IDLE
        live = state.connection is Connection.LIVE
        stalled = live and state.last_received is not None and time.monotonic() - state.last_received > 2
        demo_label = f"模拟数据 · {DemoStream.SAMPLE_RATE_HZ} 样本/秒"
        label = {
            Connection.IDLE: "串口未连接",
            Connection.OPENING: "正在连接串口",
            Connection.LIVE: demo_label if state.source == "demo" else "串口已连接",
            Connection.CLOSING: "正在断开串口",
        }[state.connection]
        if state.connection_error:
            label = "串口连接异常"
        elif stalled and state.source == "serial":
            label = "串口暂无数据"
        self._state_text.set(label)
        self._state_label.configure(style="Live.State.TLabel" if live and not stalled else "State.TLabel")
        source = "设备"
        if live and state.source == "demo":
            source = "模拟源"
        elif self._active_calibration is not None:
            source = "上位机标定"
        self._force_source.set(f"力值来源 · {source}")
        self._connect_button.configure(text="断开" if active else "连接")
        self._connect_button.state(("disabled",) if state.connection is Connection.CLOSING else ("!disabled",))
        for widget in (self._port_box, self._baud_box, self._refresh_button, self._demo_button):
            widget.state(("disabled",) if active else ("!disabled",))

        info = []
        if state.connection_error:
            info.append("串口连接中断或打开失败。" + state.connection_error)
        elif state.notice:
            info.append(_notice_text(state.notice))
        if live and state.last_received is None:
            info.append("等待有效的串口数据")
        elif stalled:
            info.append("最近 2 秒未收到有效样本")
        if state.rejected:
            info.append(f"已跳过 {state.rejected:,} 行无效数据")
        self._device_text.set("\n".join(info))
        if info and not self._device_details.winfo_manager():
            self._device_details.pack(side="right", before=self._state_label, padx=(10, 0))
        elif not info and self._device_details.winfo_manager():
            self._device_details.pack_forget()

        busy = self._export_thread is not None
        can_impulse = state.recorded >= 2 and not state.recording and not state.record_error
        can_export = state.recorded > 0 and not state.recording and not busy
        for control, enabled in (
            (self._quality_button, state.recorded > 0),
            (self._calibration_button, not state.recording),
            (self._start_button, live and not state.recording and not busy),
            (self._stop_button, state.recording),
            (self._impulse_button, can_impulse),
            (self._export_button, can_export),
            (self._thrust_export_button, can_export and state.recorded >= 3 and not state.record_error),
        ):
            control.state(("!disabled",) if enabled else ("disabled",))
        for control, primary in ((self._start_button, not can_impulse), (self._impulse_button, can_impulse)):
            style = "Primary.TButton" if primary else "TButton"
            if control.cget("style") != style:
                control.configure(style=style)
        if state.record_error:
            self._record_text.set(f"写入中止，已保留 {state.recorded:,} 行")
        elif state.recording:
            self._record_text.set(f"正在记录，已采集 {state.recorded:,} 行")
        elif state.recorded:
            summary = "待导出" if state.unsaved else "已导出"
            self._record_text.set(f"{state.recorded:,} 行，{summary}")
        else:
            self._record_text.set("尚无记录")

        sample = state.latest.sample if state.latest else None
        for index, (_, _, key) in enumerate(CHANNELS):
            value = getattr(sample, key) if sample else None
            if value is None:
                text = "—" if not sample else "未提供"
            else:
                text = f"{value:.6g}" if index == THRUST_CHANNEL else f"{value:,}"
            self._readings[index].set(text)
        if self._filter_on.get():
            self._kalman_key.pack(side="left")
        else:
            self._kalman_key.pack_forget()
        empty_message = {
            Connection.IDLE: "串口连接异常，请查看设备消息" if state.connection_error else "连接后显示实时曲线",
            Connection.OPENING: "正在打开串口…",
            Connection.LIVE: "等待设备发送有效数据",
            Connection.CLOSING: "正在断开串口…",
        }[state.connection]
        self.plot.update_series(
            state.pending, self._channel.get(),
            int(self._span.get().split()[0]), self._filter_on.get(),
            empty_message=empty_message,
            clear=state.connection_id != self._connection_id,
        )
        self._connection_id = state.connection_id

    def _poll(self):
        try:
            message = self._export_result.get_nowait()
        except Empty:
            pass
        else:
            self._export_thread = None
            self._action_message.set(message)
        self._render(self.acquisition.snapshot(drain_plot=True))
        self.root.after(80, self._poll)

    def _close(self):
        if self._export_thread is not None:
            self._action_message.set("请等待当前 CSV 导出完成")
            return
        state = self.acquisition.snapshot()
        if (state.recording or state.unsaved) and not messagebox.askyesno(
            "完整记录未导出", "退出时会丢弃本次完整记录。继续吗？", parent=self.root
        ):
            return
        self.acquisition.close()
        self.root.destroy()
