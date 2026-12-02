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

from .acquisition import Acquisition, Connection, Snapshot
from .kalman import DEFAULT_SETTINGS, KalmanSettings
from .protocol import BAUD_RATE
from .streams import DemoStream, SerialStream, available_ports
from .widgets import CHANNELS, FILTER_COLOR, RAW_COLOR, LivePlot, Tooltip

BACKGROUND = "#191E26"
PANEL = "#222934"
SURFACE = "#282F3B"
INPUT = "#1A2029"
TEXT = "#E1E8F2"
MUTED = "#A8B5C8"
DIM = "#8998AD"
ACCENT = RAW_COLOR
BLUE = "#3268B9"
SELECTED = "#2E486C"
BORDER = "#384353"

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
        self._baud = tk.StringVar(value=str(BAUD_RATE))
        self._port_name = tk.StringVar()
        self._readings = [tk.StringVar(value="—") for _ in CHANNELS]
        self._channel = tk.StringVar(value=CHANNELS[1][0])
        self._span = tk.StringVar(value="30 秒")

        root.title("HX711 采集卡上位机")
        root.configure(background=BACKGROUND)
        root.geometry("1080x710")
        root.minsize(860, 630)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._styles()
        self._layout()
        self._refresh_ports()
        self._poll()

    def _styles(self):
        default_font = font.nametofont("TkDefaultFont")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self._bold = default_font.copy()
        self._bold.configure(weight="bold")
        self._title_font = default_font.copy()
        self._title_font.configure(size=14, weight="bold")
        self._value_font = default_font.copy()
        self._value_font.configure(size=17, weight="bold")
        style.configure(
            ".", font=default_font, background=PANEL, foreground=TEXT, bordercolor=BORDER,
            lightcolor=PANEL, darkcolor=PANEL, selectbackground=SELECTED, selectforeground=TEXT, focuscolor=ACCENT,
        )
        style.configure("TFrame", background=BACKGROUND)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("Bordered.Panel.TFrame", background=PANEL, borderwidth=1, relief="solid",
                        lightcolor=BORDER, darkcolor=BORDER)
        style.configure("Metric.TFrame", background=SURFACE)
        style.configure("TLabel", background=PANEL, foreground=TEXT)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Shell.TLabel", background=BACKGROUND, foreground=MUTED)
        style.configure("Title.TLabel", background=BACKGROUND, foreground=TEXT, font=self._title_font)
        style.configure("Heading.TLabel", font=self._bold, foreground=ACCENT)
        style.configure("Caption.TLabel", background=SURFACE, foreground=MUTED)
        style.configure("Value.TLabel", background=SURFACE, font=self._value_font)
        style.configure("State.TLabel", background=BACKGROUND, foreground=MUTED, font=self._bold)
        style.configure("Live.State.TLabel", background=BACKGROUND, foreground="#7BD6BB", font=self._bold)
        style.configure("TEntry", fieldbackground=INPUT, insertcolor=TEXT, padding=(6, 4))
        style.configure("TCombobox", fieldbackground=INPUT, arrowcolor=MUTED, padding=(6, 4))
        style.map("TCombobox", fieldbackground=[("readonly", INPUT)], selectbackground=[("readonly", INPUT)])
        self.root.option_add("*TCombobox*Listbox.background", INPUT)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", SELECTED)
        self.root.option_add("*TCombobox*Listbox.selectForeground", TEXT)
        style.configure("TCheckbutton", indicatorbackground=INPUT, indicatorforeground=TEXT, padding=(2, 0))
        style.map("TCheckbutton", background=[("active", PANEL)],
                  indicatorbackground=[("selected", BLUE)], indicatorcolor=[("selected", BLUE)])
        style.configure("TButton", padding=(8, 5), background=SURFACE, borderwidth=1)
        style.map("TButton", background=[("disabled", PANEL), ("pressed", SELECTED), ("active", "#354357")],
                  foreground=[("disabled", DIM)], bordercolor=[("focus", ACCENT), ("active", "#526888")])
        style.configure("Primary.TButton", font=self._bold, padding=(11, 5), background=BLUE, foreground="#FFFFFF")
        style.map(
            "Primary.TButton", background=[("disabled", SURFACE), ("pressed", "#285696"), ("active", "#3D79CF")],
            foreground=[("disabled", DIM)],
        )
        style.configure("Stop.TButton", padding=(9, 5), foreground=FILTER_COLOR)
        style.configure("Help.TButton", padding=(1, 2), foreground=ACCENT, font=self._bold)
        style.configure("TSeparator", background=BORDER)

    def _layout(self):
        outer = ttk.Frame(self.root, padding=(12, 10))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(2, weight=1)

        toolbar = ttk.Frame(outer)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(toolbar, text="HX711 采集卡上位机", style="Title.TLabel").pack(side="left")
        self._start_button = ttk.Button(toolbar, text="开始记录", style="Primary.TButton", command=self._start)
        self._stop_button = ttk.Button(toolbar, text="结束记录", style="Stop.TButton", command=self._stop)
        self._export_button = ttk.Button(toolbar, text="导出为 CSV", command=self._request_export)
        for button in (self._export_button, self._stop_button, self._start_button):
            button.pack(side="right", padx=(5, 0))
        self._state_label = ttk.Label(outer, textvariable=self._state_text, style="State.TLabel")
        self._state_label.grid(row=1, column=1, sticky="e", pady=(0, 7))
        status = ttk.Label(outer, textvariable=self._device_text, style="Shell.TLabel", wraplength=650)
        status.grid(row=3, column=1, sticky="e", pady=(6, 0))

        sidebar = ttk.Frame(outer, style="Bordered.Panel.TFrame", padding=(13, 11))
        sidebar.grid(row=2, column=0, sticky="ns", padx=(0, 8))
        self._connection_controls(sidebar)
        self._filter_controls(sidebar)

        viewer = ttk.Frame(outer, style="Bordered.Panel.TFrame", padding=(10, 9))
        viewer.grid(row=2, column=1, sticky="nsew")
        self._viewer(viewer)

        ttk.Label(outer, textvariable=self._record_text, style="State.TLabel").grid(
            row=3, column=0, sticky="w", pady=(6, 0)
        )
        ttk.Label(outer, textvariable=self._action_message, style="Shell.TLabel", wraplength=800).grid(
            row=4, column=0, columnspan=2, sticky="w"
        )

    def _connection_controls(self, panel):
        box = ttk.Frame(panel, style="Panel.TFrame")
        box.pack(fill="x")
        box.columnconfigure(0, weight=1)
        ttk.Label(box, text="串口连接", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(box, text="串口", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(9, 2))
        self._port_box = ttk.Combobox(box, textvariable=self._port_name, width=21)
        self._port_box.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Label(box, text="波特率", style="Muted.TLabel").grid(row=3, column=0, sticky="w", pady=(9, 2))
        self._baud_box = ttk.Combobox(
            box, textvariable=self._baud, values=("9600", "19200", "38400", "57600", "115200", "230400"),
            width=10,
        )
        self._baud_box.grid(row=4, column=0, sticky="ew")
        self._refresh_button = ttk.Button(box, text="刷新串口", command=self._refresh_ports)
        self._refresh_button.grid(row=4, column=1, padx=(5, 0), sticky="ew")
        self._connect_button = ttk.Button(box, text="连接", command=self._connect)
        self._connect_button.grid(row=5, column=0, pady=(8, 0), sticky="ew")
        self._demo_button = ttk.Button(box, text="模拟数据", command=self.start_demo)
        self._demo_button.grid(row=5, column=1, padx=(5, 0), pady=(8, 0), sticky="ew")
        ttk.Separator(panel).pack(fill="x", pady=13)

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
        readings.columnconfigure((0, 1, 2), weight=1, uniform="reading")
        for column, (name, unit, _) in enumerate(CHANNELS):
            card = ttk.Frame(readings, style="Metric.TFrame", padding=(9, 5))
            card.grid(row=0, column=column, sticky="ew", padx=(0, 5) if column < 2 else 0)
            ttk.Label(card, text=f"{name} ({unit})", style="Caption.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=self._readings[column], style="Value.TLabel").pack(anchor="w")

        ttk.Separator(viewer).pack(fill="x", pady=(9, 6))
        tools = ttk.Frame(viewer, style="Panel.TFrame")
        tools.pack(fill="x", pady=(0, 6))
        ttk.Label(tools, text="实时曲线", style="Heading.TLabel").pack(side="left", padx=(3, 7))
        ttk.Combobox(
            tools, state="readonly", width=8, textvariable=self._channel, values=[c[0] for c in CHANNELS],
        ).pack(side="left")
        ttk.Combobox(
            tools, state="readonly", width=6, textvariable=self._span, values=("10 秒", "30 秒", "60 秒"),
        ).pack(side="left", padx=6)
        legend = tk.Frame(tools, background=PANEL)
        legend.pack(side="right")
        tk.Label(legend, text="━", fg=RAW_COLOR, bg=PANEL, font=self._bold).pack(side="left")
        ttk.Label(legend, text="原始").pack(side="left", padx=(3, 8))
        self._kalman_key = tk.Frame(legend, background=PANEL)
        tk.Label(self._kalman_key, text="━", fg=FILTER_COLOR, bg=PANEL, font=self._bold).pack(side="left")
        ttk.Label(self._kalman_key, text="滤波").pack(side="left", padx=(3, 1))
        self.plot = LivePlot(viewer)
        self.plot.pack(fill="both", expand=True)

    def _refresh_ports(self):
        selection = self._ports.get(self._port_name.get(), self._port_name.get().strip())
        try:
            ports = available_ports()
        except (OSError, ValueError) as error:
            self._action_message.set(f"无法列出串口 · {error}")
            return
        self._ports = {
            f"{device}  ·  {description}" if description and description != "n/a" else device: device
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
            "上一段记录未导出", "开始新记录会替换上一段尚未导出的记录。继续吗？", parent=self.root
        ):
            return
        try:
            self.acquisition.start_recording()
            self._action_message.set("")
        except (OSError, RuntimeError) as error:
            self._action_message.set(f"无法开始记录 · {error}")

    def _stop(self):
        self.acquisition.stop_recording()
        self._action_message.set("")

    def _request_export(self):
        path = filedialog.asksaveasfilename(
            parent=self.root, title="导出采集记录", defaultextension=".csv",
            filetypes=(("CSV 文件", "*.csv"),),
            initialfile=datetime.now().strftime("HX711_%Y%m%d_%H%M%S.csv"),
        )
        if path:
            self.export(Path(path))

    def export(self, path: Path):
        def write():
            try:
                self.acquisition.export_last(path)
            except (OSError, RuntimeError, ValueError) as error:
                self._export_result.put(f"导出失败 · {error}")
            else:
                self._export_result.put(f"已导出 {path.name}")

        if self._export_thread is None:
            self._action_message.set("正在导出 CSV…")
            self._export_thread = Thread(target=write, daemon=True)
            self._export_thread.start()

    def _render(self, state: Snapshot):
        active = state.connection is not Connection.IDLE
        live = state.connection is Connection.LIVE
        label = {
            Connection.IDLE: "●  未连接",
            Connection.OPENING: "●  正在连接",
            Connection.LIVE: "●  模拟数据" if state.source == "demo" else "●  串口已连接",
            Connection.CLOSING: "●  正在断开",
        }[state.connection]
        self._state_text.set(label)
        self._state_label.configure(style="Live.State.TLabel" if live else "State.TLabel")
        self._connect_button.configure(text="断开" if active else "连接")
        self._connect_button.state(("disabled",) if state.connection is Connection.CLOSING else ("!disabled",))
        for widget in (self._port_box, self._baud_box, self._refresh_button, self._demo_button):
            widget.state(("disabled",) if active else ("!disabled",))

        info = []
        if state.connection_error:
            info.append("串口连接中断或打开失败 · " + state.connection_error)
        elif state.notice:
            info.append(_notice_text(state.notice))
        if live and state.last_received is None:
            info.append("等待有效的串口数据")
        elif live and time.monotonic() - state.last_received > 2:
            info.append("最近 2 秒未收到有效样本")
        if state.rejected:
            info.append(f"已跳过 {state.rejected:,} 行无效数据")
        self._device_text.set("  ·  ".join(info) if info else (
            "模拟信号 · 80 样本/秒" if live and state.source == "demo" else
            "115200 / 8N1 是采集卡的出厂串口设置" if not active else "实时采集"
        ))

        busy = self._export_thread is not None
        self._start_button.state(("!disabled",) if live and not state.recording and not busy else ("disabled",))
        self._stop_button.state(("!disabled",) if state.recording else ("disabled",))
        self._export_button.state(("!disabled",) if state.recorded and not state.recording and not busy else ("disabled",))
        if state.record_error:
            self._record_text.set(f"写入中止 · 已保留 {state.recorded:,} 行")
        elif state.recording:
            self._record_text.set(f"●  正在记录 · {state.recorded:,} 行")
        elif state.recorded:
            summary = "待导出" if state.unsaved else "已导出"
            self._record_text.set(f"{summary} · {state.recorded:,} 行")
        else:
            self._record_text.set("尚无记录")

        sample = state.latest.sample if state.latest else None
        for index, (_, _, key) in enumerate(CHANNELS):
            value = getattr(sample, key) if sample else None
            if value is None:
                text = "—" if not sample else "未提供"
            else:
                text = f"{value:,}" if index < 2 else f"{float(value):,.6g}"
            self._readings[index].set(text)
        if self._filter_on.get():
            self._kalman_key.pack(side="left")
        else:
            self._kalman_key.pack_forget()
        self.plot.update_series(
            state.pending, [c[0] for c in CHANNELS].index(self._channel.get()),
            int(self._span.get().split()[0]), self._filter_on.get(),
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
            "还有记录未导出", "退出时会丢弃尚未导出的本次记录。继续吗？", parent=self.root
        ):
            return
        self.acquisition.close()
        self.root.destroy()
