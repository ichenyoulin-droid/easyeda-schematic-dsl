# easyeda-schematic-dsl · 用 Python 画原理图，先预览 PDF，满意后再出嘉立创工程

这个技能让设计者与 AI 用 **Python 描述引脚连接和相对位置，用与 ReportLab 极度相似的画布精细建模可接线符号**。日常迭代先秒级输出矢量 PDF 看图确认，确认满意后用**同一份源码**直接生成可编辑的嘉立创EDA单页工程并做几何与网表复核。

## 解决什么问题

| 常见画图痛点 | DSL 怎么解决 | 检查器能核对什么 |
|---|---|---|
| **标注漂移** | 位号和型号可锚定到器件外框角点并显式指定偏移与对齐，移动器件时跟随移动。 | 检查文字碰撞、净距和图纸越界，支持结合导出 PDF 实际字形复核。 |
| **引脚复用功能遗漏** | 查型号引脚表和复用表后，用 `SymbolCanvas` 显式排版可见脚名和脚号，再调整框体大小。 | 将脚名、脚号绑定到真实物理引脚，并校验边框与文字间的最小间距。 |
| **走线松垮或先看图再转工程返工** | 同一套 `Sheet` 代码描述摆放、折线与短网标：阶段 1 直接 `preview_pdf()` 秒出 PDF；阶段 2 满意后原样 `write(..., native=True)` 导出嘉立创工程。 | 校验全页碰撞、最小净距（默认 `grid=2`、`clearance=2`），并输出追线长度、沿线空旷度、可压缩余量和环路留白告警。 |

## 一份代码贯通两个阶段

```python
sheet = Sheet("Demo", lib)  # 默认横向 A4，grid=2，clearance=2
vdd, gnd, sig = sheet.nets("3V3", "GND", "SIG")
u1 = sheet.part("U1", u1_symbol, pins={1: sig, 2: vdd, 3: gnd})
c1 = sheet.part("C1", cap_symbol, value="100nF", pins={1: vdd, 2: gnd})

sheet.place(u1, at=(240, 230))
sheet.place(c1, at=(150, 140), rotation=270)
sheet.stub(u1[1])
sheet.branch(u1[2], exit=LEFT, through=[(c1, DOWN)], end=ground(gnd))

# 阶段 1：秒级出矢量 PDF 审阅（走完整求解 + C 扩展加速，不启动嘉立创客户端）
sheet.preview_pdf("out/preview.pdf", review_dir="out/review")

# 阶段 2：看图满意后，原样代码一键生成嘉立创工程并做网表复核
# sheet.write("out/project", review_dir="out/review", native=True)
```

[完整可运行示例](examples/spatial_dsl.py) · [详细接口文档](references/spatial-dsl.md) · [技能入口说明](SKILL.md)

## 快速开始

日常离线生成 `preview_pdf()` 与本地工程仅需 Python 3.10+ 和 PyMuPDF。Windows x64 的标准 CPython 3.14 会自动使用随包预编译的 C 求解扩展（高密度电路图布局求解显著更快），其他环境在缺少匹配扩展时自动使用纯 Python。

```sh
python -m pip install PyMuPDF

# 阶段 1：先输出矢量 PDF 预览
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups --preview-pdf out/PinGroups-preview.pdf

# 阶段 2：生成嘉立创工程（加 --native 导出客户端 PDF 与网表复核，需安装嘉立创EDA专业版命令行和 Chrome/Edge）
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups --native

# 独立检查已有嘉立创工程与导出 PDF
python scripts/check_eprj3_geometry.py MyBoard/review/schematic.pdf --project MyBoard/MyBoard.eprj3 --output geometry.json
```

独立检查命令的退出码：`0` 表示硬性检查通过，`1` 表示发现几何问题，`2` 表示检查覆盖不完整。[几何检查详情](references/geometry.md)

## 边界说明

- 器件引脚与复用功能须由设计者对照具体芯片型号与封装的厂商规格书核实；几何检查通过仅表示图形与连线规则通过，器件选型和电气功能仍需单独核对。
- `SymbolCanvas` 的独立 ReportLab `drawOn()` 仅用于单个器件符号预览；整页原理图一律通过 `Sheet` 编写并用 `sheet.preview_pdf()` 出图，确保确认后能零改动导成嘉立创工程。
