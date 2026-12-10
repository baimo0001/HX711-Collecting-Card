# HX711 采集卡上位机源码

界面使用 Python 的 Tkinter，串口使用 pySerial。日常使用见 [项目首页教程](../README.md#上位机快速上手)，设备接入见 [串口协议](../docs/serial-protocol.md)。

## 直接运行源码

安装 [Python 3.13](https://www.python.org/downloads/)。Windows 安装 Python 时保留 Tcl/Tk 选项。Mac 可使用 python.org 的 universal2 安装包，其中已带 Tcl/Tk。

在 GitHub 仓库主页点「Code → Download ZIP」并解压。下面的命令从解压后的仓库根目录开始运行。

Windows PowerShell

```powershell
cd desktop
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m hx711_host
```

macOS 终端

```bash
cd desktop
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m hx711_host
```

## 本地测试与打包

从 `desktop` 目录运行下列命令。将 `python` 替换为前一节对应的虚拟环境 Python 路径。

```text
python -m pip install -r requirements-build.txt
python -m unittest discover -s tests -v
python -m hx711_host --smoke-test gui-test.json
python build_app.py
```

打包程序会启动实际构建的应用，检查参数说明、标定档案、实时曲线、采样质量、总冲和 CSV 导出。运行成功后，ZIP 位于 `dist`。用 Windows x64 Python 构建 Windows 包，用 python.org 的 macOS universal2 Python 构建 Mac 通用包。GitHub Actions 在 Windows、Apple Silicon 和 Intel Mac 运行自动化检查。 [实板验收步骤](../docs/使用说明.md#整板验收)

在 Apple Silicon Mac 上用原生 Python 运行 `python build_app.py --macos-arch arm64`，可另外生成 `macOS-arm64.zip`。构建会核对可执行文件的架构，并启动打包版确认它以 arm64 运行。

主要模块

- `protocol.py` 识别串口字节流、分行和校验数据。
- `acquisition.py` 管理串口、时间轴、记录状态和采集线程。
- `calibration.py` 从空载及加载平均值拟合力值，并读写 JSON 标定档案。
- `kalman.py` 对各通道独立做可选滤波。
- `recording.py` 暂存完整记录，按设备时间计算总冲，并写入导出的 CSV 文件。
- `sampling.py` 统计设备时间戳，支持复核板载和上位机的完整 CSV。 [采样质量对照](../docs/采样质量.md)
- `app.py` 和 `widgets.py` 提供界面、实时绘图和参数说明。

上位机源代码的许可证见 [MIT](../LICENSES/MIT.txt)，发布包包含配套运行库的许可证。
