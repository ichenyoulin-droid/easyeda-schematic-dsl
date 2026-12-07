# easyeda-schematic-dsl · 用 Python 画嘉立创EDA原理图

[English](README.md)

用 Python 描述实际引脚、网络、器件摆放和导线路径。先生成可搜索的矢量 PDF，再用同一份设计代码生成可编辑的嘉立创EDA单页文件夹工程。`SymbolCanvas` 提供 ReportLab 风格的绘图接口，同时记录电气引脚和显式排版的脚号、脚名。

## 快速开始

在仓库根目录运行下列命令。需要 Python 3.10 或更新版本以及 PyMuPDF。Windows x64 的标准 CPython 3.14 会自动加载与源码匹配的随包扩展，其余环境使用 Python 实现。

```sh
python -m pip install PyMuPDF

python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/preview --preview-pdf out/preview/PinGroups.pdf
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups
python scripts/check_eprj3_geometry.py out/preview/PinGroups.pdf --project out/PinGroups/PinGroups.eprj3 --clearance 5 --output out/geometry.json
```

先看 `out/preview/PinGroups.pdf`，再用嘉立创EDA打开 `out/PinGroups/PinGroups.eprj3`。预览和工程使用不同目录。导出要求目标目录尚未创建，或已包含本 DSL 生成的同一工程。示例将净距设为 5 个图纸单位，因此独立检查也传入 `--clearance 5`。

需要复核嘉立创EDA实际生成的网表时，在工程生成命令末尾加 `--native`。该模式用嘉立创EDA命令行导出 Protel2 网表，几何检查仍使用 PyMuPDF 输出的预览 PDF，并在工程的 `review/` 下保存 `schematic.pdf`、`schematic.net` 和 `geometry.json`。可设置 `LCEDA_PRO_CLI` 指定客户端路径。

几何检查涵盖碰撞、净距、越界等图面规则。器件选型、引脚功能和电路行为仍需单独核对。

[Python 接口](references/spatial-dsl.md) · [几何检查](references/geometry.md) · [中文技能说明](SKILL.zh-CN.md)