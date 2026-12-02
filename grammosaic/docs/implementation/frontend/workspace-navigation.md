# 工作台导航

研究历程节点、首页交付和助手交付共用工作台的目标解析。历程节点可以指向保存的分析、方法、运行、图表、材料、报告或讨论。问题节点同时保留助手任务和问题标识，打开讨论时可定位到原追问。跨工作页定位后，工作台仍保留已经打开的分析及其阅读状态。[工作台装配](../../../frontend/src/app/Workspace.tsx) · [目标解析](../../../frontend/src/app/workspaceNavigation.ts)

原代码引用保留运行标识、具体产物及已保存的选区。原关系结果按保存的输入作业、输入标识、结果句柄和结果内容标识读取。历史记录和结果接口的身份须一致，才能切换到对应结果。工作台优先定位到持有产物的分析。刷新后仍查不到分析归属时，工作台提供独立阅读页。[原引用阅读](../../../frontend/src/features/sources/evidenceNavigation.ts)

从历程打开成果、讨论或原引用后，可以回到刚才的活动和关系选区。新的助手交付会开启新一轮历程定位。自动跟随使用交付时序决定显示哪一项，全程沿用相同的工作页和阅读上下文。[历程窗口状态](../../../frontend/src/features/research-history/useHistoryWindow.ts) · [交付与跟随](../../../frontend/src/app/researchFollowing.ts)

历程目录从保存的工作和判断生成活动摘要。打开时间线或搜索时，历史接口一次读取可见的讨论事件，并复用同一批结果构建活动来源和文字摘录。原消息仍按事件标识读取其正文和附件。[活动目录](../../../grammosaic/research/activities.py) · [历史读取](../../../grammosaic/research/history_reading.py)

工作台通过任务摘要显示进度和定位交付。材料概览保留准备标识和摘要，原始科学收据仍可在原任务详情完整读取。条件请求标签区分工作台投影与完整清单。[任务清单接口](../../../grammosaic/assistant/tasks/http.py)
