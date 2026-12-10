# HX711 采集卡硬件资料

当前工程板页是 `PCB1`，硬件版本为 **rev 1.0**。外壳按 58.42 × 58.42 mm 的名义板框设计。 [PCB 与原理图](Collecting_Card.epro) · [外壳文件和预览](enclosure)

## 器件修订

U6 采用安世 `74LVC125AD,118`（立创编号 `C6057`），电源接 3.3 V，负责 microSD 的 SPI 电平转换。早期装配曾使用 `74HCT125D,652`。核对旧板时查看 U6 的实装料号。两种器件对应同一 SO14 焊盘。 [U6 数据手册](https://assets.nexperia.com/documents/data-sheet/74LVC125A.pdf) · [实板联调说明](../docs/使用说明.md#实板联调)

## 制造文件

[下载 HX711 硬件 rev 1.0 发布包](HX711-Hardware-rev1.0.zip)

| 包内文件 | 用途 |
| --- | --- |
| `HX711-rev1.0-Gerber.zip` | 四层板的制板文件，含 58.42 × 58.42 mm 板框、铜层、阻焊、丝印和钻孔。 |
| `HX711-rev1.0-BOM.csv` | 元件清单，共 29 组、49 个器件位号。 |
| `HX711-rev1.0-CPL.csv` | 49 个器件的贴片坐标、面别、旋转角和 SMD 标记，坐标单位为 mm。 |
| `Collecting_Card.epro` 和 `SHA256SUMS.txt` | 本次导出所用的原始工程和包内文件校验值。 |

文件由嘉立创EDA专业版 4.1.128 从 `PCB1` 导出。BOM 和 CPL 保留导出工具的 UTF-16、制表符分隔格式。已校验板框和层数，BOM 与 CPL 的位号一致，U6 的料号为 `74LVC125AD,118（C6057）`。专业版对导入后的 PCB 执行严格 DRC，结果通过。提交贴片前，在厂家预览中核对面别、旋转角和贴片范围。 [嘉立创EDA 制造文件导出](https://prodocs.lceda.cn/cn/quick-start.html) · [坐标字段](https://prodocs.lceda.cn/cn/pcb/export-pick-and-place-file/)

## 已知问题与验证进度

| 项目 | 情况 |
| --- | --- |
| USB 自动复位 | CH340K 的 DTR 经 C6 接到 RESET。打开串口可能中断当次采集，连续记录需在实板上核验。 |
| Zigbee 输入和串口争用 | 核对所装模块的 RXD 是否兼容 5 V。USB 烧录前按接线说明隔离 Zigbee 的 TXD → D0。 |
| SD 写入的时间空档 | 固件约每秒检查一次同步。实际影响待实板上对照插卡与无卡记录。 |
| 实物照片 | 待补。外壳目录有 CAD 预览，上位机截图见标定教程。 |

[整板验收](../docs/使用说明.md#整板验收) · [采样质量与 SD 对照](../docs/采样质量.md) · [上位机标定截图](../README.md#3-在上位机标定)
