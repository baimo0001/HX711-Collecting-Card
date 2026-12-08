# SPDX-License-Identifier: MIT
"""Smoke-test the GUI and export using the same entry point as a release build."""

import csv
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import time
import traceback
import tkinter as tk

from .acquisition import Connection
from .app import DesktopApp, filedialog
from .recording import CSV_COLUMNS


def run(result_path: Path) -> int:
    result = {"architecture": platform.machine(), "system": platform.system(), "ok": False}
    root = None
    app = None
    try:
        with TemporaryDirectory() as directory:
            csv_path = Path(directory) / "测试记录.csv"
            curve_path = Path(directory) / "仿真曲线.csv"
            root = tk.Tk()
            app = DesktopApp(root)
            root.geometry("860x630")
            deadline = time.monotonic() + 12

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
                assert app._impulse_value.get() == f"{impulse_from_csv:.6g}"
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
                result.update(ok=True, thrust_csv_rows=len(rows))
                root.quit()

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
