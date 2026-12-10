# HX711 采集卡硬件资料

当前工程板页是 `PCB1`，硬件版本为 **rev 1.0**。外壳按 58.42 × 58.42 mm 的名义板框设计。 [PCB 与原理图](Collecting_Card.epro) · [外壳文件和预览](enclosure)

## 器件修订

U6 采用安世 `74LVC125AD,118`（立创编号 `C6057`），电源接 3.3 V，负责 microSD 的 SPI 电平转换。早期装配曾使用 `74HCT125D,652`。核对旧板时查看 U6 的实装料号。两种器件对应同一 SO14 焊盘。 [U6 数据手册](https://assets.nexperia.com/documents/data-sheet/74LVC125A.pdf) · [实板联调说明](../docs/使用说明.md#实板联调)

## 制造文件

从 `Collecting_Card.epro` 导出时，在嘉立创EDA专业版打开 `PCB1`。导出 **PCB 制板文件（Gerber）**、**物料清单（BOM）** 和 **坐标文件（CPL）**。Gerber 应包含板框、铜层、阻焊、丝印和钻孔。提交贴片前核对 BOM 中的 U6、坐标中的面别和旋转角。坐标单位选择 mm，底层镜像按贴片厂要求设置。 [嘉立创EDA 制造文件导出](https://prodocs.lceda.cn/cn/quick-start.html) · [坐标字段](https://prodocs.lceda.cn/cn/pcb/export-pick-and-place-file/)

## 已知问题与验证进度

| 项目 | 情况 |
| --- | --- |
| USB 自动复位 | CH340K 的 DTR 经 C6 接到 RESET。打开串口可能中断当次采集，连续记录需在实板上核验。 |
| Zigbee 输入和串口争用 | 核对所装模块的 RXD 是否兼容 5 V。USB 烧录前按接线说明隔离 Zigbee 的 TXD → D0。 |
| SD 写入的时间空档 | 固件约每秒检查一次同步。实际影响待实板上对照插卡与无卡记录。 |
| 实物照片 | 待补。外壳目录有 CAD 预览，上位机截图见标定教程。 |

[整板验收](../docs/使用说明.md#整板验收) · [采样质量与 SD 对照](../docs/采样质量.md) · [上位机标定截图](../README.md#3-在上位机标定)
