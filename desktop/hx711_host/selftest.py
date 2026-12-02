# SPDX-License-Identifier: MIT
"""Smoke-test the GUI and export using the same entry point as a release build."""

import csv
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import time
import traceback
import tkinter as tk

from .app import DesktopApp, filedialog
from .recording import CSV_COLUMNS


def run(result_path: Path) -> int:
    result = {"architecture": platform.machine(), "system": platform.system(), "ok": False}
    root = None
    app = None
    try:
        with TemporaryDirectory() as directory:
            csv_path = Path(directory) / "测试记录.csv"
            root = tk.Tk()
            app = DesktopApp(root)
            deadline = time.monotonic() + 12

            def wait_until(check, next_step):
                if check():
                    next_step()
                elif time.monotonic() > deadline:
                    raise TimeoutError(f"Waiting for {next_step.__name__}")
                else:
                    root.after(35, wait_until, check, next_step)

            def check_tooltip(index=0):
                marker, tooltip = app._help_markers[index]
                assert marker.cget("text") == "！"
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
                app._start_button.invoke()
                wait_until(lambda: app.acquisition.snapshot().recorded >= 8, enable_filter)

            def enable_filter():
                app._filter_box.invoke()
                wait_until(lambda: app.acquisition.snapshot().recorded >= 30, check_plot)

            def check_plot():
                assert app.plot.find_withtag("raw_trace"), "missing raw trace"
                assert app.plot.find_withtag("kalman_trace"), "missing filtered trace"
                app._stop_button.invoke()
                wait_until(lambda: not app._export_button.instate(("disabled",)), export)

            def export():
                original = filedialog.asksaveasfilename
                try:
                    filedialog.asksaveasfilename = lambda **_kwargs: str(csv_path)
                    app._export_button.invoke()
                finally:
                    filedialog.asksaveasfilename = original
                wait_until(lambda: app._export_thread is None, verify)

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
                result.update(ok=True, csv_rows=len(rows), parameter_tooltips=3)
                root.quit()

            def callback_error(kind, value, stack):
                result["error"] = "".join(traceback.format_exception(kind, value, stack))
                root.quit()

            root.report_callback_exception = callback_error
            root.after(150, check_tooltip)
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
