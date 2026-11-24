import type { Activity } from "./researchHistoryProjection";

// Saved seven-activity plurality study, with stable fixture identities.
export const pluralityActivities: Activity[] = [
  {
    id: "question",
    title: "主问题：阶级分化与 bound plural marking",
    question: "EA066 的阶级分化类型与 GB044 所测能产名词复数标记是否有关？",
    created_at: "2026-11-17T13:20:00Z",
    updated_at: "2026-11-17T13:20:00Z",
    relations: [],
  },
  ...(
    [
      [
        "free",
        "结局范围：free 标记与两类标记并集",
        "把主结局换成 free 标记或两类标记并集后，回答范围有何改变？",
        "contrast",
      ],
      [
        "coding",
        "社会编码替换：SCCS158 复核",
        "采用 SCCS158 后的结果及与 EA 主样本的重叠怎样限制复核意义？",
        "contrast",
      ],
      [
        "history",
        "历史依赖与样本支撑：分解和限制样本",
        "语系层次、限制样本及趋势摘要能否改变主差异的解释？",
        "contrast",
      ],
      [
        "slavery",
        "遗漏维度：EA070 slavery 补充",
        "EA066 第一类未涵盖的 slavery 是否在已存加性模型中吸收主差异？",
        "progression",
      ],
      [
        "strategy",
        "手段选择：仅 bound 与仅 free 的条件比较",
        "在恰有一种手段的语言中，社会类别是否对应策略偏好？",
        "progression",
      ],
      [
        "report",
        "既有报告：证据解释、读者反馈与图注修订",
        "已保存报告怎样整合研究，后续修订改变了哪些解释或呈现？",
        "progression",
      ],
    ] as const
  ).map(([id, title, question, kind], index) => ({
    id,
    parent_id: "question",
    title,
    question,
    created_at: `2026-11-17T13:21:${String(index).padStart(2, "0")}Z`,
    updated_at: `2026-11-17T13:21:${String(index).padStart(2, "0")}Z`,
    relations: [
      { target_id: "question", kind, record_id: "saved-organization" },
    ],
  })),
];
