# HX711 Collecting Card

基于 ATmega328P 和 HX711 的测力采集板。固件读取接在 A 通道的桥式传感器，将测量数据写入 microSD，并通过硬件串口发送给 USB 转串口和 Zigbee 透明传输模块。

## 上位机快速上手

上位机是运行在电脑上的程序。它从串口接收数据，显示数值和实时曲线，并把选定时段保存成 CSV。采集卡使用本仓库的现有固件即可连接。

### 1. 下载并打开

1. 进入 GitHub 的 [Releases 下载页](https://github.com/baimo0001/HX711-Collecting-Card/releases/latest)，找到 **Assets**（发布附件）。下载下表中对应你电脑的 ZIP。打包版已经带有运行环境。

   | 电脑 | 下载哪个文件 | 解压后打开 |
   | --- | --- | --- |
   | Windows 10 / 11，64 位 x64 | 文件名以 `Windows-x64.zip` 结尾 | `HX711-Host.exe` |
   | Intel Mac | 文件名以 `macOS-universal.zip` 结尾 | `HX711-Host.app` |
   | Apple Silicon Mac，例如 M1、M2、M3 或更新机型 | 同一个 `macOS-universal.zip` | 同一个 `HX711-Host.app` |

2. **Windows** 右键 ZIP，选「全部解压缩」，进入解压后的文件夹，再双击 `HX711-Host.exe`。运行时请保留同文件夹里的 `_internal`。
3. **Mac** 双击 ZIP 解压，再打开里面的 `HX711-Host.app`。发布包采用临时签名，首次打开可能出现系统提示。确认来自本仓库后，可按 Apple 的说明为这一个应用添加打开例外，或使用下文的源码运行方法。 [Apple 的打开应用说明](https://support.apple.com/zh-cn/102445)

### 2. 连接采集卡

1. 确认板子已烧录本仓库固件。先接好传感器并让传感器**空载**，再用可传输数据的 USB 线连接电脑。如果走 Zigbee，电脑端需有已配对的透明串口接收端。 [接线、烧录与标定](docs/使用说明.md)
2. 关掉 Arduino IDE 的串口监视器和其他串口工具。打开上位机，点「刷新串口」，选刚出现的端口。Windows 一般显示为 `COM3`、`COM5` 等，Mac 常见为 `/dev/cu.usbserial-…` 或 `/dev/cu.wchusbserial…`。不知道选哪个时，可以拔下卡刷新一次，再插回去刷新，比较两个列表。
3. 波特率保留 `115200`，点「连接」。如果你改过固件的波特率，在这里填相同的数值。
4. 等到页面上出现实时数字和曲线后再施加载荷。板子如果在连接时复位，会重新去皮，界面可能先提示「正在去皮」。
5. 第一次可先看「去皮计数」：空载通常在零附近，施加载荷后应有变化。「力值」显示单位为牛顿（N），需先标定固件。显示「未提供」时，仍可用另外两个通道预览和记录。
6. 在曲线上方切换「原始计数」「去皮计数」或「力值」，也可选「10 秒」「30 秒」或「60 秒」调整画面显示范围。

### 3. 记录一段实验并导出

1. 曲线有数据后，点「开始记录」。左下角的行数会增加。每个有效样本会记录一行，曲线时长只控制屏幕显示。
2. 结束测量后点「结束记录」。曲线会继续显示最新数据，记录行数停在结束时的数值。断开串口时也会结束当前记录，保留已收数据供导出。
3. 点「导出为 CSV」，选择容易找到的保存位置，例如桌面，再输入文件名并保存。界面出现「已导出」后，可以双击 CSV 用 Excel 等软件查看。如果文件被 Excel 占用，关闭 Excel 中的该文件后再导出，或改用新文件名。
4. 新一次记录会替换上位机暂存的上一段记录。每次实验结束后先导出，再开始下一次或退出。

CSV 前四列依次为设备开机后的毫秒数、原始计数、去皮计数和力值。后面的列提供电脑接收时间（UTC）、设备运行段、数据来源和滤波信息。原始值会保留，滤波结果另列保存。 [CSV 字段说明](docs/serial-protocol.md#上位机导出的-csv)

### 4. 曲线抖动时试用卡尔曼滤波

1. 勾选「启用滤波」。浅蓝色曲线为原始数据，琥珀色曲线为滤波数据。滤波默认关闭，可随时切换。
2. 先用默认值 **Q = 0.02、R = 1、P₀ = 1** 观察一次加载和卸载。把鼠标移到每个参数名后的「！」上，会显示含义、默认值和调整方法。也可以点「！」打开说明。
3. 先只调 **Q**。曲线太抖可试 `0.01`，跟不上加载变化可试 `0.04`。输入后点「应用参数」。初次使用通常可保留 R 和 P₀ 的默认值。
4. 想重新比较时，点「恢复默认」。滤波开启或应用新参数时，会用下一条有效样本开始新的滤波估计。记录途中也能调整，CSV 会标明每行对应的参数。

### 常见问题

| 现象 | 可以检查什么 |
| --- | --- |
| 插板后列表没有新增串口 | 换一根确认能传数据的 USB 线，换 USB 口，再点刷新。Windows 可在「设备管理器 → 端口（COM 和 LPT）」查看。若系统缺少 CH340 驱动，可用 [WCH 官方驱动](https://www.wch-ic.com/downloads/ch341ser_exe.html)。 |
| 有端口，但「连接」失败 | 关闭其他程序的串口监视器，拔插后重新选择正确的端口。 |
| 显示已连接，但没有曲线 | 检查波特率、确认板子运行本仓库固件，再等待空载去皮完成。使用自制设备时，对照 [串口协议](docs/serial-protocol.md) 检查每行末尾是否发送了换行。 |
| 力值显示「未提供」 | 固件尚未输出标定力值。可先看去皮计数，需要牛顿读数时再按 [标定说明](docs/使用说明.md#csv-和标定) 完成标定。 |
| 导出按钮是灰色 | 先开始记录并等行数大于零，再点「结束记录」。 |
| 打开串口后读数又从零开始 | 有些 USB 串口驱动打开端口时会短暂切换 DTR，导致采集卡重启并重新去皮。建议在空载状态下打开串口。 |

## 把其他设备接入上位机

只要设备用相同的串口设置和数据格式发送，就能使用上位机。协议说明了每个字段、实际收发示例和异常行处理。示例默认每 100 ms 发送一行测试数据，可以先用它验证连接，再把测试值换成传感器读数。

- [公开串口协议](docs/serial-protocol.md)
- [Arduino 发送示例](examples/serial-protocol/arduino/HostProtocolExample/HostProtocolExample.ino)
- [STM32 CubeMX / HAL 发送示例和调用方法](examples/serial-protocol/stm32)
- [MIT 上位机源码、运行和构建说明](desktop)

## 工程文件

| 文件 | 用途 |
| --- | --- |
| [Collecting_Card.epro](hardware/Collecting_Card.epro) | 可在嘉立创EDA专业版导入的原理图和 PCB 工程 |
| [Collecting_Card_Logger.ino](firmware/Collecting_Card_Logger/Collecting_Card_Logger.ino) | Arduino 固件 |
| [使用说明](docs/使用说明.md) | 接线、烧录、标定和整板验收 |

## 采集卡固件快速开始

1. 在 Arduino IDE 安装 **Arduino AVR Boards**、Arduino **SD** 和 **HX711 Arduino Library**。编译验证使用 AVR Boards 1.8.6、SD 1.2.4 和 [HX711 Arduino Library 0.7.5](https://github.com/bogde/HX711/tree/0.7.5)。
2. 打开固件，选择 **Arduino Uno** 和 CH340 串口。ATmega328P 使用 16 MHz 时钟。通过 USB 上传时，先隔离 Zigbee 模块的 TXD → D0，以免和 CH340 的发送端争用。
3. 在断电状态插入 FAT16/FAT32 microSD，接好桥式传感器，空载启动。串口参数默认为 **115200、8N1**。看到 `# ZERO_COUNTS=...` 后即可施加负载。
4. 按说明输入实测标定系数。标定前，`force_N` 保持为空，原始计数和去皮计数仍会输出。

每次启动使用一个新的 `FORxxx.CSV` 文件。文件列为 `elapsed_ms,raw_counts,net_counts,force_N`。Zigbee 端使用同一波特率和透明传输模式。实板联调时还需核对模块 RXD 是否兼容 5 V，以及 USB 串口打开时是否会触发 DTR 复位。

## 硬件版本

嘉立创EDA 工程中的 U6 为安世 **74LVC125AD,118（C6057）**，以 3.3 V 供电，匹配 microSD 的逻辑电平。设计已核对 U6 焊盘和网络，并通过 PCB 常规 DRC。实板 SD 写入和 USB、Zigbee 同时收数需要台架验证。[U6 数据手册](https://assets.nexperia.com/documents/data-sheet/74LVC125A.pdf)

## 许可证

- 本项目 Arduino 固件、上位机源代码与协议示例采用 [MIT](LICENSES/MIT.txt)。
- 本项目原理图和 PCB 设计采用 [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt)。硬件设计署名 baimo0001，器件库资源保留各自适用的权利和许可。
- Arduino 核心、SD 和 HX711 库由使用者单独安装，适用各上游项目的许可证。
