# 历史 Area 赋值实验

这里保存比较方法和复查旧实验所用的代码。当前工作台读取 [research-data 的地理关联](../../../../research-data/docs/geographic-areas.md)。正式预处理对需要补充 Area 的对象使用最近参照点自身的标签；本目录的论文近邻实现重现旧实验中按供体码再次抽取标签的做法。

| 要复查的内容 | 命令模块 |
|---|---|
| 澳大利亚 18°S 界线与原码标签的一致性 | evaluate_area_pilot |
| 原码、纬度界线和论文近邻方法的比较 | compare_area_methods |
| 全球近邻赋值与原码标签的比较 | evaluate_global_area |
| 手绘轮廓与已冻结的全球比较结果 | evaluate_coordinate_area |

在四项目根目录运行 `source grammosaic/scripts/dev/env.sh`，进入 `grammosaic/` 后使用 `python -m scripts.experiments.geographic_areas.<模块名> --help` 查看参数。各命令的 `--data-root` 指向已安装的 research-data 根目录，`--output` 指向本次实验的新输出目录。

前三条命令通过 [evaluation_bundle.py](evaluation_bundle.py) 读取 D-PLACE 和 AUTOTYP，记录来源版本并保存比较结果。轮廓评估还需要以 `--baseline` 指定全球比较结果，以 `--draft` 指定待评估轮廓，复用基线中的近邻结果。测试与轮廓样例见 [tests/data/area_experiments](../../../tests/data/area_experiments)。
