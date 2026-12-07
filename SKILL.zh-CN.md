# 用 Python 画嘉立创EDA原理图

[English](SKILL.md) · [接口、可运行命令和网表](references/spatial-dsl.md) · [几何检查细则](references/geometry.md)

从技能目录的 `scripts/` 导入 `schematic_dsl`。`Library` 读取带图框和原生器件的 `.esch2` 图页。全部使用自绘符号时，可从 `assets/flags.esch2` 载入图框和电源符号原型。每个 `Sheet` 生成一个可编辑的单页工程，默认横向 A4。图纸单位为 10 mil，默认网格为 2 单位，未指定净距时沿用网格。

1. 用 `nets()` 声明网络，`part(..., pins=...)` 绑定物理引脚，`place()` 定位器件。
2. 用 `stub()` 画局部短网标，`branch()` 画去耦、上拉等两端器件支路，`rows_at_pins().shared_rail()` 汇合同侧支路。反馈等需要明确走向的连线用 `wire(..., via=[...])` 指定折点。
3. 用 `sheet.preview_pdf(path, review_dir=...)` 求解、检查源几何并生成 PyMuPDF 矢量预览。查看图面和布局告警后调整设计。
4. 用 `sheet.write(project_dir)` 导出同一份设计。预览与报告应放在首次导出的工程目录以外。独立几何检查器读取预览 PDF 与对应工程，净距应使用该图纸的设定值。如需核对嘉立创EDA实际导出的网表，使用 `write(..., native=True, review_dir=...)`，在同一目录取得已检查的预览 PDF、Protel2 网表和报告。

## 自绘符号

用 `SymbolCanvas` 表达影响读图的内部结构，例如继电器线圈与触点、运放极性。用 `pin()` 声明电气接点，用 `pinNumber()`、`pinName()` 和 `caption()` 显式排版。按具体型号和封装核实物理针脚，脚名保留相关复用功能，板上用途写入 `OLED_CS` 等网名。

使用原生图元可表达的实线和折线路径。透明色、虚线、画布变换、贝塞尔曲线和纯填充图形会报错。`SymbolCanvas.drawOn()` 用于单个器件的 ReportLab 预览，整页使用 `Sheet.preview_pdf()`。

## 检查

硬性几何问题会中断生成。指定 `review_dir` 时，几何失败详情写入 `last-geometry-failure.json`。终端的布局告警用于审阅过长走线、空旷环路和可收紧区域。同组相邻短网标采用正净距规则。结合电路要求复核反馈路径、去耦支路和引脚功能。