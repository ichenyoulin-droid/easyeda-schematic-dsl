# 用 Python 描述引脚、相对位置与分阶段输出

`scripts/schematic_dsl` 用 PyMuPDF 生成整页矢量 PDF 预览，再从同一份 Python 设计生成嘉立创EDA单页或多页文件夹工程。元件位号、引脚连接、位置和网络都在设计文件中定义。

## 多页工程

一个 `Sheet` 表示一张原理图页。简单电路直接用它即可；功能区分明或布线密集时先分页，再用 `Project(name, sheets, *, cross_nets=())` 统一管理。对工程调用 `preview_pdf(path, review_dir=...)`，审阅多页矢量 PDF 后调用 `write(directory, review_dir=..., native=True)`。

按输入顺序在同一个 Circuit 下生成 P1、P2 等图页。全工程位号唯一，同名网跨页合并，不同信号即使隐藏标签也必须用不同网名。可选的 `cross_nets` 要求每个指定网在至少两页有实际引脚。联合 Protel2 校验覆盖全部声明的引脚。

原生审计要求各页使用相同的 `clearance` 和可读性配置。预览和报告放在工程目录外，改变页数时使用新目录。

## 运行样例

直接运行设计脚本即可，无需手动配置环境变量。Windows x64 的标准 CPython 3.14 会自动启用随包分发的 Cython C 求解扩展来加速高密度图纸布局求解，缺少匹配扩展的环境会自动回退至纯 Python 实现。维护者在 Windows 更新求解源码后，可用 Cython 3 和 MinGW GCC 运行 `python scripts/build_resolver.py` 重新生成扩展。

在技能目录运行以下命令。预览、生成工程和独立几何检查使用 Python 3.10+ 和 PyMuPDF。预览与工程使用不同输出目录，避免首次预览生成的报告目录占用工程路径。单个符号用 `SymbolCanvas.drawOn()` 绘制时需要 ReportLab。只有使用 `native=True` 向客户端导出 Protel2 网表时才需要嘉立创EDA命令行，可用 `LCEDA_PRO_CLI` 指定路径。

```powershell
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/preview --preview-pdf out/preview/PinGroups.pdf
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups
python scripts/check_eprj3_geometry.py out/preview/PinGroups.pdf --project out/PinGroups/PinGroups.eprj3 --clearance 5 --output out/geometry.json
```

第二条命令会在输出目录生成可用嘉立创EDA打开的 `PinGroups.eprj3`。[完整示例代码](../examples/spatial_dsl.py)

## 写连接、位置与输出

```python
# Library 和 Sheet 从 schematic_dsl 导入。lib 中的 U1、C8、R2 是原型位号。
sheet = Sheet("PinGroupsDemo", lib)  # 默认横向 A4，grid=2，clearance=2
sense, key, reset, vdd, gnd = sheet.nets("SENSE", "KEY", "RESET_N", "3V3", "GND")
u1 = sheet.part("U1", "U1", pins={"PA0": sense, "PB1": key, "NRST": reset, "VDD": vdd})
c8 = sheet.part("C8", "C8", value="100nF", pins={1: vdd, 2: gnd})
r2 = sheet.part("R2", "R2", value="10k", pins={1: key, 2: vdd})
r3 = sheet.part("R3", "R2", value="10k", pins={1: reset, 2: vdd})

sheet.place(u1, at=(240, 230))
sheet.place(c8, at=(56, 140), rotation=270)
sheet.place(r2, at=(396, 320))
sheet.place(r3, at=(396, 220))
sheet.stub(u1["PA0"])
sheet.branch(u1["VDD"], exit=LEFT, through=[(c8, DOWN)], end=ground(gnd))
sheet.rows_at_pins([(u1["PB1"], r2), (u1["NRST"], r3)], side=RIGHT).shared_rail(vdd)

# 阶段 1：快速导出 PDF 预览（同时向 review_dir 写入 source-geometry.json）
sheet.preview_pdf("out/preview.pdf", review_dir="out/review")

# 导出同一份设计。加 native=True 时，同时复核预览和嘉立创EDA实际导出的网表。
# sheet.write("out/project", review_dir="out/review")
```

- **坐标系与默认参数**：每单位为 10 mil，Y 轴向上。`Sheet(...)` 默认 `grid=2`、`clearance=2`（20 mil 网格与最小净距）。`place()` 的坐标和 `wire(..., via=...)` 的折点须落在 `grid` 倍数上；如果习惯使用尾数为 5 的 50 mil 坐标，初始化时传 `grid=5`（或 `grid=1`）即可。
- `stub(pin)`：自动生成容纳完整网名的引线或放置电源符号。同一器件同侧、脚尖齐平且连续排列的水平文字短线会自动对齐末端列；有障碍时整组一起试探空位。
- `branch(pin, through=[(part, direction), ...], end=...)`：从固定引脚出发依次连接已 `place()` 的两端元件，方向参数用于校验元件朝向。
- `rows_at_pins(...).shared_rail(net)`：连接已经定位的一排元件并将同网一端汇接到母线，也支持直接传入一组同网裸引脚共线，`max_span` 可限制最大跨度。
- `wire(pin_a, pin_b, via=[...])`：在两个已定位的同网引脚间建立直连或按指定正交折点连线。
- `tap(pin, at=None, via=[...])`：将已定位引脚直接 T 型挂接到同网已有导线（或母线）上；省略 `at` 时沿引脚朝向自动命中正前方最近的同网导线，传入 `at=(x, y)` 和可选 `via=[...]` 时在主干线对应坐标处自动分拆节点并打连接点。

每个已声明的引脚都必须连线，未声明的引脚保持空置。求解阶段会检查不同网络相碰、线穿过未接引脚、元件与文字重叠、导线出界及净距冲突。

### 型号与位号的位置

`sheet.caption(u1, "Name", anchor="bottom_left", offset=(-5, -5), align="RIGHT_TOP")` 可微调单个实例的 `"Name"` 或 `"Designator"` 位置。`anchor` 取旋转后本体外接框的四个角点（`top_left`、`top_right`、`bottom_left`、`bottom_right`），`align` 可取 `LEFT`/`CENTER`/`RIGHT` 与 `_TOP`/`_BOTTOM` 的六种组合。

### 网络端点样式

端点样式可传给 `stub(pin, end=...)`、`branch(..., end=...)` 或 `shared_rail(...)`；也可在 `sheet.nets(..., style=...)` 时指定整网默认样式。所有样式均不改变原网名。

| 外观 | 单个端点 | 网络样式 |
|---|---|---|
| 自动 | 使用网络默认值 | `"auto"`：常见地网名用多横线地，常见电源名用 T 形电源，其余用文字网标 |
| 局部直连隐藏网标 | — | `"local"`（或 `sheet.local_nets(...)`）：全图仅此一处直连时不在导线上印可见网标，导出原生匿名导线（`NET.value=""`）。分段、跨页、显式标签和电源符号保留原名。PCB 规则需要固定网名时使用 `sheet.nets(...)` |
| 线上的网名 | `label(net)` | `"label"` |
| 向上的 T 形电源 | `power(net, rotation=0)` | `"power"`（支持 `rotation=90/180/270` 旋转） |
| 向下的多横线地 | `ground(net, rotation=0)` | `"ground"`（垂直空间受限时可用 `rotation=90/270` 打横） |
| 自定义原生电源符号 | `custom(net, prototype, rotation=90)` | 来自 `lib.power(...)` 的原型，支持四象限旋转 |

## 复核

`sheet.expected_nets()` 返回声明中的每个网名和物理引脚集合。用嘉立创EDA导出 Protel2 网表后，可交给 `verify_protel2(sheet, path)` 校验一致性。

校验返回以 DSL 网名为键的引脚集合。只有匿名局部导线允许按完整引脚集合一一匹配 `$1N22` 这类自动编号，其余网络严格比对原名和引脚。指定 `native=True` 和 `review_dir` 后，`net-map.json` 以 DSL 网名为键，保存对应的 `native` 编号和排序后的 `pins`。编号可能随导出变化，映射文件与同次导出的 `schematic.net` 配套使用。

```powershell
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups --verify-netlist examples/PinGroups.net
```

调整元件位置后重跑脚本即可同步更新预览与工程。[几何检查命令和报告说明](geometry.md)

## ReportLab 风格的精细符号

`SymbolCanvas` 是一套与 ReportLab 极度相似的符号画布，常用绘图方法直接记录嘉立创EDA原生图元，一份定义即可直接传入 `sheet.part()` 并被 `sheet.preview_pdf()` 和 `sheet.write()` 共享。

```python
from schematic_dsl import SymbolCanvas


def detailed_device():
    c = SymbolCanvas("DetailedDevice", body=(-60, -35, 60, 35), outline=False)
    c.setStrokeColor("#A00000")
    c.setFillColor("#000000")
    c.setLineWidth(1.2)
    c.rect(-60, -35, 120, 70, border=True)

    c.pin(1, "IN", root=(-60, 12), tip=(-80, 12))
    c.pinNumber(1, -70, 15, fontName="Helvetica", fontSize=6.5, align="CENTER")
    c.pinName(1, -49, 9, fontName="Helvetica", fontSize=8, align="LEFT")

    c.pin(2, "OUT", root=(60, -12), tip=(80, -12))
    c.pinNumber(2, 70, -9, fontName="Helvetica", fontSize=6.5, align="CENTER")
    c.pinName(2, 49, -15, fontName="Helvetica", fontSize=8, align="RIGHT")

    c.line(-28, 12, -8, 12)
    c.circle(0, 0, 5)
    c.line(8, -12, 28, -12)
    c.caption("Designator", -60, 45, fontName="Helvetica", fontSize=11, color="#000080")
    c.caption("Name", -60, -52, fontName="Helvetica", fontSize=9, color="#0000FF")
    return c
```

`pin()` 的 `root` 在器件本体侧、`tip` 是电气接点，两点必须构成水平或垂直线段。`pinNumber()` 与 `pinName()` 绑定到真实引脚并显式指定坐标与对齐方式；省略调用表示故意隐藏，生成器不会自动挤占或缩放。

需要单独预览某个符号时，也可将同一个 `SymbolCanvas` 画到 ReportLab Canvas（**仅限单个符号独立预览；整页原理图预览请始终使用 `sheet.preview_pdf()`**）：

```python
from reportlab.pdfgen.canvas import Canvas

pdf = Canvas("symbol.pdf")
canvas = detailed_device()
canvas.drawOn(pdf, at=(200, 300), scale=1.5, captions={"Designator": "U1", "Name": "DetailedDevice"})
pdf.save()
```

### 无损边界

- 支持实线、折线、闭合轮廓、带轮廓填充、圆、文字、真实引脚及引脚标签独立排版。
- 嘉立创EDA原生符号不支持的透明色、虚线、画布变换、贝塞尔路径和纯填充无边框矩形会立即报错，不静默近似。
- 符号硬检要求边框到可见文字的净距大于 `0.5` 个图纸单位，任意两段可见文字之间的净距大于两个数字 `0` 的宽度（取较大字号）。
