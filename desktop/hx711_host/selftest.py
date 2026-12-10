# SPDX-License-Identifier: MIT
"""Smoke-test the GUI and export using the same entry point as a release build."""

import csv
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import platform
from queue import Empty, Queue
from tempfile import TemporaryDirectory
import time
import traceback
import tkinter as tk

from .acquisition import CALIBRATION_SAMPLES, Connection
from .app import DesktopApp, filedialog, messagebox
from .recording import CSV_COLUMNS


class _CountsOnlyWire:
    def __init__(self):
        self._queue = Queue()
        self._milliseconds = 0
        self._queue.put(b"\n")

    def send(self, net_counts):
        chunk = []
        for count in net_counts:
            self._milliseconds += 10
            chunk.append(f"{self._milliseconds},{250000 + count},{count},\r\n")
        self._queue.put("".join(chunk).encode("ascii"))

    def read_chunk(self):
        try:
            return self._queue.get(timeout=0.01)
        except Empty:
            return b""

    def close(self):
        pass


def run(result_path: Path) -> int:
    result = {"architecture": platform.machine(), "system": platform.system(), "ok": False}
    root = None
    app = None
    try:
        with TemporaryDirectory() as directory:
            csv_path = Path(directory) / "测试记录.csv"
            curve_path = Path(directory) / "仿真曲线.csv"
            calibration_path = Path(directory) / "传感器标定.json"
            calibrated_curve_path = Path(directory) / "标定曲线.csv"
            root = tk.Tk()
            app = DesktopApp(root)
            root.geometry("860x630")
            deadline = time.monotonic() + 15

            def wait_until(check, next_step):
                if check():
                    next_step()
                elif time.monotonic() > deadline:
                    raise TimeoutError(f"Waiting for {next_step.__name__}")
                else:
                    root.after(35, wait_until, check, next_step)

            def check_connection_feedback():
                idle = app.acquisition.snapshot()
                app._render(replace(idle, connection=Connection.LIVE, source="serial"))
                empty, = app.plot.find_withtag("empty_message")
                assert app.plot.itemcget(empty, "text") == "等待设备发送有效数据"
                error = "无法打开串口。设备已被占用，请关闭占用该串口的应用后重试。"
                app._render(replace(idle, connection_error=error, rejected=12))
                root.update_idletasks()
                assert app._device_details.winfo_ismapped()
                assert error in app._device_text.get() and "12" in app._device_text.get()
                app._render(idle)
                assert not app._device_details.winfo_manager()
                check_tooltip()

            def check_tooltip(index=0):
                marker, tooltip = app._help_markers[index]
                assert marker.cget("text") == "！"
                if index == 0:
                    marker.event_generate("<FocusIn>")
                    assert tooltip.window is not None
                    marker.event_generate("<FocusOut>")
                    assert tooltip.window is None
                marker.event_generate("<Enter>")

                def help_is_visible():
                    return tooltip.window is not None and tooltip.window.winfo_ismapped()

                def continue_after_help():
                    tooltip_label = tooltip.window.winfo_children()[0]
                    assert ("默认" in tooltip_label.cget("text"))
                    marker.event_generate("<Leave>")
                    assert tooltip.window is None
                    if index + 1 < len(app._help_markers):
                        check_tooltip(index + 1)
                    else:
                        app._demo_button.invoke()
                        wait_until(lambda: not app._start_button.instate(("disabled",)), start_record)

                wait_until(help_is_visible, continue_after_help)

            def start_record():
                app._thrust_view.invoke()
                app._start_button.invoke()
                wait_until(lambda: app.acquisition.snapshot().recorded >= 8, enable_filter)

            def enable_filter():
                app._filter_box.invoke()
                wait_until(lambda: app.acquisition.snapshot().recorded >= 30, check_plot)

            def check_plot():
                title, = app.plot.find_withtag("axis_title")
                assert app.plot.itemcget(title, "text") == "推力 (N)"
                assert app.plot.find_withtag("raw_trace"), "missing raw trace"
                assert app.plot.find_withtag("kalman_trace"), "missing filtered trace"
                assert app._impulse_button.instate(("disabled",))
                assert app._thrust_export_button.instate(("disabled",))
                app._stop_button.invoke()
                wait_until(lambda: not app._impulse_button.instate(("disabled",)), calculate)

            def calculate():
                assert app._thrust_export_button.winfo_ismapped()
                assert (app._thrust_export_button.winfo_rootx() + app._thrust_export_button.winfo_width()
                        <= root.winfo_rootx() + root.winfo_width())
                app._impulse_button.invoke()
                assert app._impulse_value.get() != "—"
                assert "最大采样间隔" in app._impulse_details.get()
                original_showinfo = messagebox.showinfo
                messages = []
                try:
                    messagebox.showinfo = lambda _title, body, **_kwargs: messages.append(body)
                    app._quality_button.invoke()
                finally:
                    messagebox.showinfo = original_showinfo
                assert len(messages) == 1 and "最大采样间隔" in messages[0] and "推算缺采" in messages[0]
                export(app._export_button, csv_path, verify)

            def export(button, path, next_step):
                original = filedialog.asksaveasfilename
                try:
                    filedialog.asksaveasfilename = lambda **_kwargs: str(path)
                    button.invoke()
                finally:
                    filedialog.asksaveasfilename = original
                wait_until(lambda: app._export_thread is None, next_step)

            def verify():
                with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream)
                    assert tuple(reader.fieldnames) == CSV_COLUMNS
                    rows = list(reader)
                assert len(rows) == app.acquisition.snapshot().recorded
                assert not app.acquisition.snapshot().unsaved
                assert all(row["source"] == "demo" for row in rows)
                assert all(row["force_source"] == "demo" and not row["calibration_id"] for row in rows)
                assert all(row["force_N"] for row in rows)
                assert rows[0]["kalman_force_N"] == ""
                assert rows[-1]["kalman_q"] == "0.02"
                assert any(
                    row["kalman_force_N"] and float(row["kalman_force_N"]) != float(row["force_N"])
                    for row in rows
                ), "filter did not change the trace"
                impulse_from_csv = sum(
                    (Decimal(left["force_N"]) + Decimal(right["force_N"]))
                    * (int(right["elapsed_ms"]) - int(left["elapsed_ms"])) / 2000
                    for left, right in zip(rows, rows[1:])
                )
                displayed_impulse = Decimal(app._impulse_value.get())
                expected_impulse = Decimal(f"{impulse_from_csv:.6g}")
                assert displayed_impulse == expected_impulse, (displayed_impulse, expected_impulse)
                result.update(csv_rows=len(rows), parameter_tooltips=3, impulse_verified=True)
                wait_until(
                    lambda: not app._thrust_export_button.instate(("disabled",)),
                    lambda: export(app._thrust_export_button, curve_path, verify_curve),
                )

            def verify_curve():
                with curve_path.open(encoding="utf-8-sig", newline="") as stream:
                    reader = csv.reader(stream)
                    assert next(reader) == ["time_s", "thrust_n"]
                    rows = [(Decimal(elapsed), Decimal(force)) for elapsed, force in reader]
                assert len(rows) >= 3 and rows[0] == (0, 0) and rows[-1][1] == 0
                assert all(left[0] < right[0] for left, right in zip(rows, rows[1:]))
                assert all(force >= 0 for _, force in rows) and any(force > 0 for _, force in rows)
                assert "已导出" in app._action_message.get()
                result.update(thrust_csv_rows=len(rows))
                app.acquisition.disconnect()
                wait_until(lambda: app.acquisition.snapshot().connection is Connection.IDLE, start_calibration_wire)

            wire = _CountsOnlyWire()

            def start_calibration_wire():
                app._open("serial", lambda: wire)
                wire.send([80])
                wait_until(lambda: app.acquisition.snapshot().latest is not None, open_wizard)

            def open_wizard():
                assert app._calibration_button.winfo_ismapped()
                app._calibration_button.invoke()
                wizard = app._calibration_window
                wizard._zero_button.invoke()
                wire.send([9, 11] * (CALIBRATION_SAMPLES // 2))
                wait_until(lambda: len(wizard._points) == 1, lambda: sample_weight(wizard, 1000, 110, 2))

            def sample_weight(wizard, grams, counts, expected_points):
                wizard._weight.set(str(grams))
                wizard._load_point_button.invoke()
                wire.send([counts - 1, counts + 1] * (CALIBRATION_SAMPLES // 2))
                next_step = (
                    (lambda: sample_weight(wizard, 2000, 220, 3)) if expected_points == 2
                    else (lambda: verify_calibration_profile(wizard))
                )
                wait_until(lambda: len(wizard._points) == expected_points, next_step)

            def verify_calibration_profile(wizard):
                assert [point.average_counts for point in wizard._points] == [10, 110, 220]
                assert len(wizard._table.get_children()) == 3
                assert Decimal(wizard._table.item("1", "values")[-1]) != 0
                expected_fit = wizard._fit
                original_save, original_open = filedialog.asksaveasfilename, filedialog.askopenfilename
                try:
                    filedialog.asksaveasfilename = filedialog.askopenfilename = lambda **_kwargs: str(calibration_path)
                    wizard._save_button.invoke()
                    assert calibration_path.is_file() and app._active_calibration == expected_fit
                    wizard._device_button.invoke()
                    assert app._active_calibration is None
                    wizard._load_file_button.invoke()
                    assert app._active_calibration == expected_fit
                finally:
                    filedialog.asksaveasfilename, filedialog.askopenfilename = original_save, original_open
                wizard._close()
                assert app._channel.get() == 2

                def start_calibrated_record():
                    app._start_button.invoke()
                    wire.send([10, 110, 10])
                    wait_until(lambda: app.acquisition.snapshot().recorded == 3
                               and not app._stop_button.instate(("disabled",)), stop_calibrated_record)

                def stop_calibrated_record():
                    app._stop_button.invoke()
                    wait_until(lambda: not app._thrust_export_button.instate(("disabled",)),
                               lambda: export(app._thrust_export_button, calibrated_curve_path, verify_calibrated_curve))

                def verify_calibrated_curve():
                    with calibrated_curve_path.open(encoding="utf-8-sig", newline="") as stream:
                        reader = csv.reader(stream)
                        assert next(reader) == ["time_s", "thrust_n"]
                        rows = [(Decimal(second), Decimal(force)) for second, force in reader]
                    assert rows == [(Decimal(0), Decimal(0)),
                                    (Decimal("0.01"), expected_fit.force_n(110)),
                                    (Decimal("0.02"), Decimal(0))]
                    result.update(ok=True, calibration_points=3, calibration_verified=True)
                    root.quit()

                wait_until(lambda: not app._start_button.instate(("disabled",)), start_calibrated_record)

            def callback_error(kind, value, stack):
                result["error"] = "".join(traceback.format_exception(kind, value, stack))
                root.quit()

            root.report_callback_exception = callback_error
            root.after(150, check_connection_feedback)
            root.mainloop()
    except Exception:
        result["error"] = traceback.format_exc()
    finally:
        if app is not None:
            app.acquisition.close()
        if root is not None:
            root.destroy()
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if result["ok"] else 1
