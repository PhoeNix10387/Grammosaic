import { useState } from "react";
import type { components } from "../../shared/api/generated";
import type { CodeRun } from "../../shared/api/code";
import { TraceButton } from "../evidence/EvidenceReader";
import { CommonSampleDialog } from "../samples/CommonSampleDialog";

const inputKinds: Record<
  components["schemas"]["ResolvedCodeFile"]["kind"],
  string
> = {
  materials: "已保存材料",
  knowledge: "本研究保留的编码或复算输入",
  upload: "用户上传文件",
  observations: "公开测量的原观察",
  source_table: "公开数据库原表与目录",
  attributes: "原对象属性",
  context: "材料的领域属性",
  sample: "从材料生成的样本",
  common_sample: "已选共同样本",
  prediction_frame: "逐项预测资料",
  pairing_scenario: "配对对照样本",
  chart_members: "图中选区的成员",
  matching: "固定配对",
  phylogeny: "数值谱系参照",
  artifact: "已有代码产物",
  recovery_file: "从未完成的计算中取回，使用前需核验",
};

export function CalculationInputs({
  run,
}: {
  run: Pick<CodeRun, "id" | "research_id" | "resolved_files">;
}) {
  const files = run.resolved_files;
  const [originalSample, setOriginalSample] = useState<{
    ref: string;
    paired: boolean;
    focus: components["schemas"]["SampleReading"];
  }>();
  if (!files?.length) return null;
  return (
    <>
      <ul aria-label="执行使用的文件输入">
        {files.map((file) => {
          const materials = file.provenance?.materials;
          const names = Array.isArray(materials)
            ? materials.flatMap((material) =>
                material &&
                typeof material === "object" &&
                typeof material.name === "string"
                  ? [material.name]
                  : [],
              )
            : [];
          const prediction = file.kind === "prediction_frame" ? file.provenance : null;
          const artifact = file.kind === "recovery_file"
            ? file.provenance?.failed_output
            : file.provenance?.artifact;
          const artifactName =
            artifact &&
            typeof artifact === "object" &&
            "name" in artifact &&
            typeof artifact.name === "string"
              ? artifact.name
              : undefined;
          return (
            <li key={file.name}>
              <strong>{file.name}</strong> <small>{file.format}</small>
              {file.rows != null &&
                `，${file.rows}${file.kind === "materials" || file.kind === "observations" ? " 行观察" : " 项"}`}
              <TraceButton research={run.research_id}
                target={{ kind: "input", id: run.id, artifact_name: file.name }}
                label="查看冻结输入" />
              <p>
                {file.kind === "common_sample" &&
                typeof file.provenance?.sample_ref === "string" ? (
                  <button
                    className="text-button"
                    onClick={() =>
                      setOriginalSample({
                        ref: String(file.provenance?.sample_ref),
                        paired:
                          file.provenance?.unit === "language_society_pair",
                        focus: (file.provenance?.sample_reading as
                          | components["schemas"]["SampleReading"]
                          | null) ?? {
                          weighting:
                            file.provenance?.weighting === "equal_language"
                              ? "equal_language"
                              : "members",
                        },
                      })
                    }
                  >
                    查看本次使用的共同样本
                  </button>
                ) : (
                  file.kind === "upload" && file.provenance?.reading === "public_download"
                    ? "从公开网站导入的文件"
                    : inputKinds[file.kind]
                )}
                {prediction && (
                  <>
                    {prediction.population === "eligible"
                      ? "，包含适用但缺少记录的对象"
                      : "，仅含共同样本中已有记录的对象"}
                    {typeof prediction.target_name === "string" && (
                      <span>（预测目标为{prediction.target_name}）</span>
                    )}
                  </>
                )}
                {names.length ? `：${names.join("、")}` : ""}
                {artifactName ? `：${artifactName}` : ""}
              </p>
            </li>
          );
        })}
      </ul>
      {originalSample && (
        <CommonSampleDialog
          research={run.research_id}
          sampleRef={originalSample.ref}
          paired={originalSample.paired}
          focus={originalSample.focus}
          close={() => setOriginalSample(undefined)}
        />
      )}
    </>
  );
}

export function CalculationChoices({
  run,
}: {
  run: Pick<CodeRun, "science_choices">;
}) {
  const choices = run.science_choices;
  if (!choices) return null;
  const facts = [
    ["要比较什么", choices.estimand],
    ["为何这样比较", choices.rationale],
    ["哪些记录进入计算", choices.sample_selection],
    ["每条记录如何计入", choices.weighting],
    ["计算方法与设置", choices.method],
    ["随机抽取与复算", choices.randomness],
  ];
  return (
    <dl className="calculation-choices">
      {facts.map(
        ([label, text]) =>
          text && (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{text}</dd>
            </div>
          ),
      )}
    </dl>
  );
}
