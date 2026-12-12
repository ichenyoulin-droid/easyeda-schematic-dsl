# easyeda-schematic-dsl · 用 Python 画可编辑的嘉立创EDA原理图

[English](README.md) · [中文技能说明](SKILL.zh-CN.md) · [English Skill](SKILL.md) · [接口文档](references/spatial-dsl.md) · [几何检查细则](references/geometry.md)

**用 Python 声明真实引脚、网络与空间拓扑，先秒级生成可搜索矢量 PDF 审图，满意后用同一份源码无损导出可编辑的嘉立创EDA专业版（`.eprj3`）工程，并通过源图 + PDF 双重几何与网表核对。**

让 AI 画原理图通常容易掉进两个坑：要么直接用画图库画出一张“好看但没有电气网表”的假图；要么把器件按类型堆成左上角电容孤岛、悬空上拉短桩和互相压字的乱线。`easyeda-schematic-dsl` 用一套确定性的 Python 空间原语、无损矢量符号画布和双阶段检查器，把“读图美感”与“EDA 工程可用性”统一起来。

---

## 核心特性

### 1. 一份源码，两阶段工作流
- **阶段 1 — 秒级矢量 PDF 预览（`sheet.preview_pdf`）**：完整执行布局求解、硬性几何/净距检查、可读性告警分析，并用 PyMuPDF 秒级渲染可搜索矢量 PDF，迭代阶段无需启动嘉立创客户端或浏览器。
- **阶段 2 — 无损导出嘉立创工程与核验（`sheet.write(..., native=True)`）**：原样源码直接生成可编辑的 `.eprj3` / `.esch2` 文件夹工程；开启 `native=True` 时自动调用嘉立创 CLI 导出 Protel2 网表（`verify_protel2` 逐引脚比对），指定 `review_dir` 可保存 `schematic.pdf`、`schematic.net`、`geometry.json` 和匿名网络映射 `net-map.json`。

### 2. ReportLab 风格的无损符号画布（`SymbolCanvas`）
- 沿用熟悉的 ReportLab 绘图接口（`rect`、`circle`、`line`、`beginPath`、`draw*String`）精细绘制器件内部功能结构（如运放极性、DC-DC 方波图标、继电器线圈与触点、MCU 功能框图）。
- 用 `pin()` 建立真实电气引脚，用 `pinNumber()`、`pinName()`、`caption()` 显式指定字体、字号、颜色与对齐方式，绝不自动缩放或挤压文字。
- 严格无损校验：透明色、虚线、画布变换、贝塞尔路径和纯填充无轮廓矩形会在建模阶段立即报错，确保 1:1 映射嘉立创原生图元。

### 3. 面向读图的布线原语与正交跨线
- **`stub()`**：自动按同侧连续排针的最长网名对齐短网标末端，竖向引脚自动转向空位。
- **`branch()`**：直接从芯片引脚出发，串联去耦电容、限流/上拉电阻直达电源、地或目标网络。
- **`rows_at_pins(...).shared_rail()`**：汇合同侧排阻/排容支路到公共母线；水平母线（`side=UP/DOWN`）默认把共享电源/地符号居中引出在导轨中点（`label_at=UP/DOWN`），也可传 `LEFT/RIGHT` 放两端。
- **`wire(..., via=[...])` 与 `tap(pin, at=..., via=...)`**：支持指定折点连线，并可直接从芯片总线或母线中间 T 型引出上拉电阻、旁路电容或复位按键（自动拆段并绘制连接点）。
- **干净的正交十字穿越**：允许不同网络的一横一竖导线在各自内部干净十字交叉（交叉点须远离折点、引脚、连接点与文字），让总线 + 排阻上拉无需再拆成悬空孤岛，同时继续严厉拦截异网端点碰线、平行贴线与同网无节点交叉。
- **`local_nets()` / `style="local"` 与可旋转端点符号**：对局部点对点直连（如 `VRA1/VRA2` 旁路电容、晶振 `XI/XO`、电源 `SW` 节点）导出匿名导线。嘉立创自动分配的网名可能随导出变化，PCB 需要固定网名时请使用 `sheet.nets()`。`ground()` 与 `power()` 支持 90°/180°/270° 旋转。

### 4. 双阶段几何检查与可读性审计
- **Cython 预置加速**：Windows x64 标准 CPython 3.14 自动加载随包预编译的 `.pyd` C 扩展（`_use_c_resolver`），其余环境自动回退纯 Python 实现。
- **硬性几何检查**：拦截文字相碰、文字压线/压框、导线穿器件、器件重叠、越界、最小净距（`clearance`）及同侧排针短线正净距冲突。
- **局部布局可读性告警**：量化报告追线长度（`trace-length`）、沿线空旷度（`empty-corridor`）、可压缩余量（`compressible-run`）、两端引线不对称（`pin-asymmetry`）和空旷环路（`loop-void`）。

---

## 示例片段

```python
from pathlib import Path
from schematic_dsl import DOWN, LEFT, RIGHT, UP, Library, Sheet, ground, power

sheet = Sheet("BusAndLocal", Library(Path("assets/flags.esch2")), grid=5, clearance=5)
cmd, dat0, v33, gnd = sheet.nets("SD_CMD", "SD_DAT0", "3V3", "GND")
(sw,) = sheet.local_nets("SW_NODE")  # 导出匿名导线，DSL 内仍用 SW_NODE

# 器件定位、总线直连与 T 型上拉挂接
sheet.wire(u1["CMD"], j1["CMD"])
sheet.wire(u1["DAT0"], j1["DAT0"])
sheet.tap(r_cmd[1])                  # 自动 T 型挂接到 SD_CMD
sheet.tap(r_dat0[1])                 # 干净正交穿过 SD_CMD 挂接到 SD_DAT0
sheet.rows_at_pins([r_cmd[2], r_dat0[2]], side=UP).shared_rail(power(v33))
sheet.wire(u2["SW"], l1[1])          # 图面干净无多余 SW_NODE 文字

# 阶段 1：快速输出矢量 PDF 审图
sheet.preview_pdf("out/preview.pdf", review_dir="out/review")

# 阶段 2：同源码导出可编辑嘉立创工程并触发客户端网表/PDF 复核
# sheet.write("out/BusAndLocal", review_dir="out/review", native=True)
```

[完整可运行示例](examples/spatial_dsl.py)

---

## 多页工程

简单电路仍用一个 `Sheet`。高密度电路按功能分页，禁止为导出或验网强塞一张 A4。[Project 接口](references/spatial-dsl.md#多页工程)统一生成一份多页矢量 PDF、一个可编辑工程和一份联合 Protel2 网表。

## 快速开始

需要 Python 3.10+ 和 `PyMuPDF`。Windows x64 标准 CPython 3.14 会自动启用随包 C 求解扩展，其余环境使用纯 Python。

```sh
python -m pip install PyMuPDF

# 阶段 1：先生成矢量 PDF 预览并跑源图检查
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/preview --preview-pdf out/preview/PinGroups.pdf

# 阶段 2：导出可编辑的嘉立创EDA文件夹工程
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups

# 可选：调用嘉立创 CLI 同步导出 Protel2 网表与 PDF 复核
# （需安装支持命令行的嘉立创EDA专业版和 Chrome/Edge，可用 LCEDA_PRO_CLI 指定路径）
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups --native

# 离线检查匿名导线、分段网络、跨页连接及错接识别
python examples/check_local_nets.py

# 对任意嘉立创工程与导出矢量 PDF 运行独立几何检查
python scripts/check_eprj3_geometry.py out/preview/PinGroups.pdf --project out/PinGroups/PinGroups.eprj3 --clearance 5 --output out/geometry.json
```

独立检查器退出码：`0` = 硬性检查通过，`1` = 存在几何或净距冲突，`2` = 检查覆盖不完整（如光栅 PDF 或与源图线数不匹配）。

---

## 配合 AI 编码助手使用

让 AI 从 [SKILL.zh-CN.md](SKILL.zh-CN.md) 或 [SKILL.md](SKILL.md) 开始阅读。技能规范约束了厂商引脚核对、嘉立创/Cadence 配色层级、精细符号建模（禁空矩形）、功能块内聚排版（禁 BOM 式孤岛）以及“先 PDF 审阅、再出工程”的两阶段流程。

> **边界说明**：几何检查覆盖图面冲突、净距与网表连通性规则；器件耐压/功耗选型、引脚复用核实和上电时序等电路设计责任仍需设计者对照原厂规格书单独核对。
