# HX711 采集卡保护壳

双件式外壳适配 `Collecting_Card` 的 `PCB1`。PCB 名义尺寸为 58.42 × 58.42 mm，合盖外形为 71.22 × 71.22 × 20.00 mm。壳体留有 USB-C、MicroSD、传感器接线、电源、ICSP、拨动开关、复位和指示灯的操作位置。 [嘉立创EDA 工程](../Collecting_Card.epro)

![合盖、后侧和拆装预览](Preview.png)

## 3D 打印

| 文件 | 用途 |
| --- | --- |
| [HX711_Base_Print.stl](HX711_Base_Print.stl) | 底壳，外底朝下 |
| [HX711_Lid_Print.stl](HX711_Lid_Print.stl) | 上盖，外顶朝下 |
| [打印与装配说明](Print-and-Assembly.pdf) | 切片、装配顺序和孔槽定位尺寸 |

在切片软件中使用毫米和 100% 比例。壳体按 PETG FDM 设计，配 4 颗 M3×10 圆柱头螺钉和 4 个 M3×5.7 热熔铜螺母。取下上盖后，可从底壳两侧缺口提起 PCB。实体配合以首件试装为准。

## SolidWorks 源文件

下载本目录的装配体和三个零件，把它们放在同一目录，再用 SolidWorks 2024 打开装配体。PCB 参考件用板框和接口包络表示装配位置与操作空间。

- [HX711_Enclosure.SLDASM](HX711_Enclosure.SLDASM) 装配体
- [HX711_Base.SLDPRT](HX711_Base.SLDPRT) 底壳
- [HX711_Lid.SLDPRT](HX711_Lid.SLDPRT) 上盖
- [PCB1_Fit_Reference.SLDPRT](PCB1_Fit_Reference.SLDPRT) PCB 尺寸参考件

保护壳设计署名 baimo0001，采用仓库的硬件许可证。 [CERN-OHL-P-2.0](../../LICENSES/CERN-OHL-P-2.0.txt)
