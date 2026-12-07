---
name: easyeda-schematic-dsl
description: 用与 ReportLab 极度相似的 Python 矢量接口精细建模可接线符号，声明引脚、网络和空间关系，先快速预览矢量 PDF，满意后无损生成并复核嘉立创EDA单页原理图工程。
---
# 用代码画原理图

新建图纸默认用横向 A4（297 × 210 mm，即 `1169 × 827` 单位），直接调用 `Sheet(name, library)`。默认 `grid=2`、`clearance=2`（每单位 10 mil），如需以 5 为步长对齐传统 50 mil 网格或放置尾数为 5 的坐标，可显式传 `grid=5` 或 `grid=1`。

从本目录的 `scripts` 导入 `schematic_dsl`。用 `Library` 读取含有原生器件或图框的图页（全自绘器件时用 `Library(skill_dir / "assets/flags.esch2")` 载入图框与默认电源/地原型），用 `Sheet.part(..., pins=...)` 绑定物理引脚和电气网络，用 `sheet.place(part, at=(x, y), rotation=...)` 指定坐标和朝向。一个 `Sheet` 对应一个单页文件夹工程。[接口、网表和示例](references/spatial-dsl.md)

## 硬性流程：先出预览 PDF，满意后再导嘉立创工程

1. **任何整页原理图都必须通过 `Sheet` 编写**：必须完整声明 `nets()`、`part(..., pins=...)`、`place()` 和连线原语（`stub()` / `branch()` / `rows_at_pins()` / `wire()`）。**严禁绕开 `Sheet` 直接用 ReportLab 写死坐标绘制整张原理图**；`SymbolCanvas.drawOn()` 仅限调试预览单个器件符号。
2. **第一阶段（快速出 PDF 审阅）**：调用 `sheet.preview_pdf("preview.pdf", review_dir="review")`。该接口会完整运行 `Sheet.resolve()`（自动启用 C 求解加速、净距检查和布局告警），并用 PyMuPDF 秒级生成矢量 PDF，无需启动嘉立创客户端或浏览器。
3. **第二阶段（确认满意后转嘉立创工程）**：设计源码一行都不用重写，直接改为（或配合 CLI 参数）调用 `sheet.write(project_dir, review_dir="review", native=True)`，即可输出可编辑的 `.eprj3` 工程，并同步运行客户端网表复核与印刷几何检查（写入 `schematic.pdf`、`schematic.net` 和 `geometry.json`）。[独立几何检查说明](references/geometry.md)

## 自绘器件符号

默认配色：外框及符号图形 `#A00000`（外框无填充），引脚线 `#880000`，脚号和脚名 `#000000`，位号 `#000080`，型号、阻容值和网名 `#0000FF`，网络导线 `#008800`，分支连接点 `#CC0000`，端点标记 `#999999`。

- 按具体型号核对厂商引脚表和复用功能表，按所选封装核对物理脚号（常规阻容、常见二极管/三极管等基础小器件无需重复核对）。多功能引脚的可见脚名保留端口名，用 `/` 分隔用到的片上功能及调试、启动、晶振等特殊引脚；板上业务用途写在网名中（如 `OLED_CS`）。先定标注再调框体，确保每个脚名读全。
- 用 `SymbolCanvas` 直接建模（接口风格与 ReportLab 一致），用 `pin()` 声明真实电气引脚，用 `pinNumber()`、`pinName()`、`caption()` 显式排版可见文字。严禁先生成渲染图再反向猜测引脚。
- **模型精细是交付要求**：画出读图所需的内部结构（如隔离器、继电器线圈与触点、运放三角形与极性），保持比例、清楚的触点间隙与层级线宽。
- 必须无损映射嘉立创原生图元：透明色、虚线、画布变换、贝塞尔路径和纯填充无轮廓矩形会立即报错。[SymbolCanvas 接口细节](references/spatial-dsl.md#reportlab-风格的精细符号)

## 怎样决定一根线画多远

| 拓扑 | 在局部能看见什么 | DSL 表达 |
|---|---|---|
| 单网络拓扑 | 引脚把信号送出当前功能块，只须读到网名。 | `sheet.stub(pin)` 自动留出能容纳网名的引线并对齐同侧相邻排针；竖向引脚会自动找一侧转弯。 |
| 极简单拓扑 | 引脚经一到少量两端元件到达电源、地或另一网络（去耦、上拉、限流）。 | 先 `place()` 定位各元件，再用 `branch(pin, through=[...], end=...)`；相邻两脚也可用 `wire(a, b)` 直连。 |
| 复杂拓扑 | 需要沿多条路径读懂电路（运放反馈、分压抽头等）。 | 定位关键器件并留出路径，再用 `wire(..., via=[...])` 与局部支路组合；必要时配 `rows_at_pins(...).shared_rail(net)` 合并同侧排针母线。 |

## 交付检查与排错

- 默认允许设计者按电路语义与局部空间选用文字网标、T 形电源、多横线地或自定义符号，不改变网名。同组相邻排针文字短线之间的净距须大于 0，其他独立元素之间默认保持 `clearance=2` 净距。
- 若 `preview_pdf()` 或 `write()` 失败，会在终端列出全部几何问题，并在 `review_dir/last-geometry-failure.json` 保存失败清单（`stage=source` 对应设计坐标，`stage=native-export` 对应嘉立创导出复核）。
- 每次成功生成后，需逐条审阅终端输出的 `readability.warnings` 布局告警并按需要调整，再用 `preview_pdf()` 查看视觉排布；最后一次交付前执行 `native=True` 导出并核对功能块与网表。
