# HX711 Collecting Card

基于 ATmega328P 和 HX711 的测力采集板。固件读取接在 A 通道的桥式传感器，将测量数据写入 microSD，并通过硬件串口发送给 USB 转串口和 Zigbee 透明传输模块。

## 工程文件

| 文件 | 用途 |
| --- | --- |
| [Collecting_Card.epro](hardware/Collecting_Card.epro) | 可在嘉立创EDA专业版导入的原理图和 PCB 工程 |
| [Collecting_Card_Logger.ino](firmware/Collecting_Card_Logger/Collecting_Card_Logger.ino) | Arduino 固件 |
| [使用说明](docs/使用说明.md) | 接线、烧录、标定和整板验收 |

## 快速开始

1. 在 Arduino IDE 安装 **Arduino AVR Boards**、Arduino **SD** 和 **HX711 Arduino Library**。编译验证使用 AVR Boards 1.8.6、SD 1.2.4 和 [HX711 Arduino Library 0.7.5](https://github.com/bogde/HX711/tree/0.7.5)。
2. 打开固件，选择 **Arduino Uno** 和 CH340 串口。ATmega328P 使用 16 MHz 时钟。通过 USB 上传时，先隔离 Zigbee 模块的 TXD → D0，以免和 CH340 的发送端争用。
3. 在断电状态插入 FAT16/FAT32 microSD，接好桥式传感器，空载启动。串口参数默认为 **115200、8N1**。看到 `# ZERO_COUNTS=...` 后即可施加负载。
4. 按说明输入实测标定系数。标定前，`force_N` 保持为空，原始计数和去皮计数仍会输出。

每次启动使用一个新的 `FORxxx.CSV` 文件。文件列为 `elapsed_ms,raw_counts,net_counts,force_N`。Zigbee 端使用同一波特率和透明传输模式。实板联调时还需核对模块 RXD 是否兼容 5 V，以及 USB 串口打开时是否会触发 DTR 复位。

## 硬件版本

嘉立创EDA 工程中的 U6 为安世 **74LVC125AD,118（C6057）**，以 3.3 V 供电，匹配 microSD 的逻辑电平。设计已核对 U6 焊盘和网络，并通过 PCB 常规 DRC。实板 SD 写入和 USB、Zigbee 同时收数需要台架验证。[U6 数据手册](https://assets.nexperia.com/documents/data-sheet/74LVC125A.pdf)

## 许可证

- 本项目 Arduino 固件源代码采用 [MIT](LICENSES/MIT.txt)。
- 本项目原理图和 PCB 设计采用 [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt)。硬件设计署名 baimo0001，器件库资源保留各自适用的权利和许可。
- Arduino 核心、SD 和 HX711 库由使用者单独安装，适用各上游项目的许可证。
