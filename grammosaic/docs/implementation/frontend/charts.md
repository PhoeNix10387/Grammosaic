# 图表与地图实现

领域统计图使用 Apache ECharts，地图投影、图元绑定和缩放使用 D3；开放结果的原 CSV 图形由轻量 React SVG 组件呈现。图形消费领域保存的事实与正式汇总，不增加科学计算或独立研究状态。

## ECharts

ECharts 6.1.0 按需导入，采用 SVG renderer。[EChart.tsx](../../../frontend/src/shared/EChart.tsx) 管理实例、容器尺寸、折叠后显示与销毁；[chartOptions.ts](../../../frontend/src/shared/chartOptions.ts) 把原值转换为绘图选项，不重新估计、拟合、分箱或生成预测。

当前覆盖／计数 bar、OR 点区间、预测模拟和保存概率分箱使用该封装。OR 用对数轴与 OR=1 参照；方向、中位数、区间及精确值保留。矩阵按钮显示两位小数，悬停与详情读原精度，绘图仍使用保存值；没有正值有效区间时说明不可绘制，不画成零。

预测图保留每次原模拟、区间、中位数与观察；分箱沿原边界和计数。覆盖保留各自单位／分母，未知不画成零。减少动画设置关闭过渡，折叠容器未显示时不初始化。精确表格、原生选择与来源入口继续可用，图形切换不触发计算。

## 地图与分类

d3-geo 3.1.1 负责 Natural Earth 投影、地理路径与经纬网，d3-selection 3.0.0 按原对象键绑定 SVG 图元，d3-zoom 3.0.0 管理视野。React 持有原事实、局部查看状态与侧栏。地图由 D3 操作专用 SVG 绘图组；分类树的节点／边由 React 提供，D3 只更新外层视野变换，平移缩放不触发整树测量汇总。

[basemap.ts](../../../frontend/src/features/samples/basemap.ts) 读取本地参考底图并转换路径。TopoJSON client 3.1.0 解码，server 3.0.1 只用于开发打包。固定 Natural Earth v5.1.2 来源、许可证、层与哈希见 [map-source.txt](../../../frontend/public/map-source.txt)，打包脚本为 [pack-basemap.mjs](../../../frontend/scripts/pack-basemap.mjs)。

几何路径按底图与投影缓存，不随高亮重算；标签在缩放／平移时更新并避让。底图不定义研究分组，不量化研究坐标，不使用运行时网络地图服务。地图与森林支持普通滚轮缩放、拖动平移及显式复位；Ctrl／⌘ 滚轮保留浏览器缩放，不把画布滚动传给背景。分类森林消费正式拓扑，按真实父子边横向绘制独立根与已展开分支；查找、原记录和未知映射进入窗口。图上边长只表示布局，没有分析枝长或自造谱系关系。

联动、数量和正式查看范围见[资料探索](data-exploration.md)。依赖及锁文件由 frontend 维护，不用运行时 CDN；重打包或重新安装不属于普通文档检查。

独立探索与保存领域图通过 [ExplorationTopology](../../../frontend/src/features/samples/ExplorationTopology.tsx) 共用 [ClassificationForest](../../../frontend/src/features/samples/ClassificationForest.tsx)。真实边绘成 SVG 曲线，圆点／楔形表示展开节点／折叠分支，各独立树按可见后代占用空间；D3 管理画布视野。初次只展开适量分支，复位定位第一棵树，搜索定位实际子树，不把所有根强行缩入一屏。节点标签、选择与展开保留键盘操作。

[treeMeasurement](../../../frontend/src/features/samples/treeMeasurement.tsx) 把当前一种测量附在树节点旁，复用原对象、正式分类成员和实际社会连接；类别条与数值范围不生成新估计，重复观察按未确定原对象计数。社会组成按原社会计数，无配对语言另列。原记录查看沿 [CorrespondenceLens](../../../frontend/src/features/samples/CorrespondenceLens.tsx) 打开单语言与实际社会的局部 SVG 连线图；社会测量可切换，数值轴翻页不变，原权重与所有测量按需读回；分类 `language_id` 与来源 `object_key` 显式对应。原测量矩阵组件、分页和双读法入口已删除。

[MissingPatternView](../../../frontend/src/features/samples/MissingPatternView.tsx) 将正式 `missing_patterns` 画成符号矩阵和频数条，原记录完整性是另一读法。选择组合按完整原因集合精确匹配 `sample_sites`；选中语言及某个社会时，高亮该社会对应，不能扩展到同语言的其他社会。`explorationMap` 集中处理这些原对象转换。组件使用现有 React/CSS 与领域读取，无新图形依赖或分析计算。

[GroupCoverageView](../../../frontend/src/features/samples/GroupCoverageView.tsx) 为独立探索与保存领域图提供两种共享读法：语系／Area 的逐变量覆盖条，以及同尺度的候选／共同样本条。后台 `grouped_coverage` 提供单位、计数和指向完整 `sample_sites` 的索引；图形不按当前观察页重算。每页八组，变量列分页，共同列保留，精确状态在选中后展开。选择同时返回原对象键和 `CoverageSelection`，因此零成员、同一成员的不同状态含义，以及特定社会对应均可在地图、树和讨论中保留。

## 加工前后

[TransformComparisonView](../../../frontend/src/features/analysis/TransformComparisonView.tsx) 接收同一 `TransformComparison`：类别流向按原对象计数，数值按同一对象配对，并列分布由后端提供。每页来源类别的全部目标必须同时出现，不把改名／合并后的对端另行分页筛掉。图元、对象列表与讨论共享原键；内部键不常驻列表。没有可用数值的对象保留在列表与原因中，不画为零。

这是保存事实的阅读组件，前端不计算加工公式。多输入只切当前比较轴，选中对象仍可查看全部输入；来源参数继续由既有加工详情提供，无新增绘图库或图形运行时。

## 关联、预测与模型对照

[FamilyComparisons](../../../frontend/src/features/results/FamilyComparisons.tsx) 将两个语系的原关联放在同一 SVG 尺度上，原联合差在旁边独立绘制。选项及 10＋3／组内支持来自 `familyOptions`，单语系与第二减第一的差值来自 `familyComparison`；浏览器只布置图元，不相减边缘区间。所有有向类别对可读；连续 X 仅沿当前科学契约开放单语系读取。结果讨论与阅读位置增加可选 `family_comparison`，后端按原输入与结果读取所选值；它不能与总体 `contrast_index` 同时存在。

[PredictiveGroups](../../../frontend/src/features/results/PredictiveGroups.tsx) 在固定 0–100% 尺度上并置保存分组，按原分母排序、搜索并每页显示八组。选择仍返回原 `PredictiveGroup`，不以排序后的位置替代原身份；外部讨论恢复与本地搜索选择分开处理。[PredictiveChecks](../../../frontend/src/features/results/PredictiveChecks.tsx) 保留每次原模拟的 ECharts 读法，组别名称来自保存贡献中的分类和测量定义。成员列表及地图只使用本组 `contribution_indices`；点击来源沿原输入定位，实际社会坐标缺失时不补点。原预测读取与重试契约未更换。

[ModelComparison](../../../frontend/src/features/results/ModelComparison.tsx) 以 A／B 多行区间图替换一次只看一条关系的布局。匹配键采用原 Y 及事件方向、X 测量身份、估计对象、类别方向或连续增量／单位；不包含运行 ID、参数名或界面名称。分解的冻结条件和估计对象保留，避免误配组内外关系。图形只缩放保存后验；ΔELPD、配对 SE 和可比条件继续来自领域比较读者。

这些组件的主要读数为四位有效数字，原精度保留在悬停或数值详情；坐标与计算仍使用原值。现有 ECharts、React SVG 和 D3 足够，不增加新图形框架。

## 开放结果与报告

[NativeCodeView](../../../frontend/src/features/code/NativeCodeView.tsx) 从共享 `/code-runs/{id}/views/{name}` 读取原列、原行索引和 `chart` 配置。四种读法为条形、点区间、散点、曲线；分组、轴名与原单位来自清单，绘制不估计新数值。`CodeRunsPanel` 选择当前视图，文件／代码／日志放到详情。

图元的选择来自确切 `selection_ids`，讨论包含原运行、图形文件和实际源行。声明了 `members` 才与保存领域图双向联动，原语义不由颜色或同名推断。再次从同条讨论返回是一次明确恢复操作；普通后台刷新不会清除用户新选集。全局原阅读位置由专用 continuity 命令保存，不通过普通页面切换重写。

图底的「查看原始数表」按原行顺序展开完整 CSV，滚动到第一条所选源记录，并高亮所有匹配的行。将该入口拖入助手或点击「引用到对话」可附上整表，引用包含运行和文件身份；单独选择数表记录时，引用另带原行号。点击加入讨论或把引用放到助手入口时，工作台展开助手、保留消息草稿并聚焦输入框。

工作台原生图与报告 SVG 都在原数据域内以整洁的十进制间隔放置刻度。图元与原表仍保留各自的数值。图形使用一次性可见提示，键盘操作说明随图提供给辅助技术。

原生图可下载 SVG。报告引用原清单，从同份 CSV 冻结静态图；领域报告图使用保存的原位置、分类森林、单位／分母和缺失原因。选择只高亮，不筛除样本，Glottolog图不冒充数值BM树。中间HTML仅可下载，不执行脚本；最终报告文档仍可独立预览。

助手使用开放代码时，只要该任务具有绘图权限，就同时取得从已有 CSV 创建首图或修改旧图的工具。对照多个组、观察分布或趋势时，可把读者需要从多行数值中辨别的关系直接画出来。精确查数直接回答，逐项核查保留原记录。绘图使用原运行和文件引用，工作台沿用原生图形及讨论入口。

## 随成果打开原选区

领域工具创建视图时可指定初始对象。已有图通过 workspace.visualization.read 指定 reading、object_keys 和 deliver=true 即可交付，同一份保存视图支持不同读法。静默读取保留核查功能。交付时保存轻量的本轮成果引用，任务列表无需重新扫描历次工具回执。工作台按保存引用打开原图，接续时分别传递原交付和专家后选的对象。报告快照保存报告作者选择的对象。

原生图发现按运行与图形文件身份归属，领域图按保存视图身份归属。多个图形共同支撑的判断在分析层呈现。旧记录仅指向整个运行时沿用其实际范围。编辑图表的预览使用当前 CSV 的原值，保存时登记替代关系。

单图发现显示在图形下方的独立阅读区。长发现可在区内单独滚动，图形保持在当前阅读位置；图形与原表有自己的滚动空间。领域图沿用同一阅读方式。

发现的定位保存于原研究记录的代码产物目标，使用运行 ID、原图文件名和可选的 `selection_ids`。同一原图的绘图元素与数表已有对应关系，点选发现复用这份关系。界面将发现的临时强调与专家的选区分别维护，引用、拖拽与数表选行仍取专家选区。

逐语言图可从“探索分布”按图例中的实际分组切换地图与谱系的样本范围。聚合图可将图元的来源绑定为 sample_members，指向带 glottocode 的成员表及其原行号。多选时仅共用成员表才能合并投影。地图和谱系中的语言选区以当前范围内的成员表行号进入讨论，同一语言的多条原观察均保留。普通说明表仍只作为依据。
