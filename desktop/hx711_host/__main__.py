# SPDX-License-Identifier: MIT

import argparse
from pathlib import Path
import tkinter as tk

from hx711_host import __version__
from hx711_host.app import DesktopApp


def main() -> int:
    parser = argparse.ArgumentParser(description="HX711 采集卡上位机")
    parser.add_argument("--demo", action="store_true", help="启动后自动播放模拟数据")
    parser.add_argument("--smoke-test", type=Path, metavar="RESULT_JSON", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    if args.smoke_test:
        from hx711_host.selftest import run
        return run(args.smoke_test)
    root = tk.Tk()
    app = DesktopApp(root)
    if args.demo:
        app.start_demo()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
