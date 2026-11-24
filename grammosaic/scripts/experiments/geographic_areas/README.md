# 历史 Area 赋值实验

这里保存比较方法和复查旧实验所用的代码。当前工作台读取 [research-data 的地理关联](../../../../research-data/docs/geographic-areas.md)。正式预处理对需要补充 Area 的对象使用最近参照点自身的标签；本目录的论文近邻实现重现旧实验中按供体码再次抽取标签的做法。

| 要复查的内容 | 命令模块 |
|---|---|
| 澳大利亚 18°S 界线与原码标签的一致性 | evaluate_area_pilot |
| 原码、纬度界线和论文近邻方法的比较 | compare_area_methods |
| 全球近邻赋值与原码标签的比较 | evaluate_global_area |
| 手绘轮廓与已冻结的全球比较结果 | evaluate_coordinate_area |
| 重现旧工作台的冻结目录 | build_frozen_catalog |

在应用根目录加载开发环境，使用 `python -m scripts.experiments.geographic_areas.<模块名> --help` 查看参数。各命令需显式传入历史快照的 `--data-root` 和运行目录内的全新输出路径。旧表位于快照的 `databases/prepared`，轮廓评估还校验快照的底图。冻结目录及试验结果的校验、读写在 evaluation_bundle.py；应用读取旧目录时使用 grammosaic/data/samples/area_catalog.py。历史方法的测试与轮廓夹具放在 tests/data/area_experiments。
