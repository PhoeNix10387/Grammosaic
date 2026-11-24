import {
  ScientificValue,
  ScientificFields,
  ScientificTable,
} from "./ScientificTable";
import { ResearchElement } from "../../shared/ResearchElement";
import { useState } from "react";
import type { components } from "../../shared/api/generated";
import { inclusions } from "../../shared/api/inclusions";
import { EChart } from "../../shared/EChart";
import {
  predictionOption,
  savedHistogramOption,
  stackedBarOption,
} from "../../shared/chartOptions";
import { formatNumber } from "../../shared/formatNumber";
import { useRelationshipRead } from "../analysis/useRelationships";
import { ReadFeedback } from "../../shared/ReadFeedback";
import "./inclusion-result.css";

type Schema = components["schemas"];
type Result = Schema["InclusionResultView"];
type Location = Schema["InclusionSourceRequest"]["location"];
type CheckKind = "prior" | "posterior";
export interface InclusionResultProps {
  research: string;
  job: Schema["JobOut"];
  onBack?: () => void;
  initialRequest?: Schema["InclusionDiscussion"];
}
const percent = (n: number | null) =>
  n == null ? "未知／未提供" : `${formatNumber(n * 100)}%`;
const number = (n: number | null) =>
  n == null ? "未知／未提供" : formatNumber(n);
const checkLabels = { prior: "先验预测", posterior: "后验预测" };
const areaStateLabels = {
  assigned: "已分类",
  point_unknown: "语言位置未知",
  no_reference_points: "无可用参照点",
};
const statusLabels = {
  not_performed: "尚未计算",
  running: "计算中，尚无完整检查",
  complete: "已保存",
  failed: "计算失败",
  stopped: "已停止",
};

function readBinding(job: Schema["JobOut"]): Schema["InclusionRead"] {
  if (!job.inclusion_input_id || !job.content_result_id)
    throw Error("此工作尚无完整纳入输入或结果。");
  return {
    inclusion_input_id: job.inclusion_input_id,
    content_result_id: job.content_result_id,
  };
}
function sameInput(input: Schema["InclusionInputView"], job: Schema["JobOut"]) {
  return (
    input.input_id === job.inclusion_input_id &&
    input.relationship_input_id === job.input_id
  );
}

export function InclusionResult(props: InclusionResultProps) {
  const { research, job, onBack } = props;
  const identity = JSON.stringify([
    research,
    job.id,
    job.input_job_id,
    job.input_id,
    job.inclusion_input_id,
    job.content_result_id,
    job.result_handle,
  ]);
  if (
    job.kind !== "inclusion" ||
    job.research_id !== research ||
    !job.input_job_id ||
    !job.input_id ||
    (job.result_handle != null && job.result_handle !== job.id)
  ) {
    return (
      <section className="inclusion-result">
        <p role="alert">此纳入工作不属于当前研究或原关系输入。</p>
        {onBack && (
          <button type="button" onClick={onBack}>
            返回
          </button>
        )}
      </section>
    );
  }
  if (!job.inclusion_input_id || !job.content_result_id) {
    return (
      <section className="inclusion-result">
        <h2>语言纳入 S</h2>
        <p>
          {job.status === "failed"
            ? "纳入计算失败，尚无完整结果。"
            : job.status === "stopped" || job.status === "interrupted"
              ? "纳入工作已停止，尚无完整结果。"
              : "纳入结果尚未形成。"}
        </p>
        {job.error && <p role="alert">{job.error}</p>}
        {onBack && (
          <button type="button" onClick={onBack}>
            返回
          </button>
        )}
      </section>
    );
  }
  return <OwnedInclusionView key={identity} {...props} />;
}
function OwnedInclusionView({
  research,
  job,
  onBack,
  initialRequest,
}: InclusionResultProps) {
  const binding = readBinding(job);
  const state = useRelationshipRead(
    JSON.stringify([research, job.id, binding]),
    async (signal) => {
      const response = await inclusions.result(
        research,
        job.id,
        binding,
        signal,
      );
      const owner = response.job;
      if (
        owner.id !== job.id ||
        owner.kind !== "inclusion" ||
        owner.status !== "succeeded" ||
        owner.generation !== job.generation ||
        owner.research_id !== research ||
        owner.input_job_id !== job.input_job_id ||
        owner.input_id !== job.input_id ||
        owner.inclusion_input_id !== binding.inclusion_input_id ||
        owner.content_result_id !== binding.content_result_id ||
        (owner.result_handle != null && owner.result_handle !== job.id) ||
        response.relationship_input_id !== job.input_id ||
        !sameInput(response.value.input, job) ||
        response.value.result_id !== binding.content_result_id
      ) {
        throw Error(
          "读取的纳入结果不属于该工作及其原关系输入，未显示其他结果。",
        );
      }
      return response.value;
    },
  );
  return (
    <section className="inclusion-result" aria-label="语言纳入结果">
      <header className="inclusion-heading">
        <div>
          <h2>语言纳入 S</h2>
          <p>S = 语言是否进入分析样本；总体为所选 Y 有源有效值的原语言。</p>
        </div>
        {onBack && (
          <button type="button" onClick={onBack}>
            返回研究
          </button>
        )}
      </header>
      {state.value && (
        <ResearchElement
          researchId={research}
          label="纳入结果"
          reference={{
            kind: "inclusion",
            job_id: job.id,
            read: { ...readBinding(job), query: {}, offset: 0, limit: 50 },
          }}
        />
      )}
      <ReadFeedback label="纳入结果" {...state} />
      {state.value && (
        <ResultReading
          research={research}
          job={job}
          value={state.value}
          initialRequest={initialRequest}
        />
      )}
    </section>
  );
}
function ResultReading({
  research,
  job,
  value,
  initialRequest,
}: {
  research: string;
  job: Schema["JobOut"];
  value: Result;
  initialRequest?: Schema["InclusionDiscussion"];
}) {
  const [tab, setTab] = useState<"summary" | "members" | "checks">(
    initialRequest?.prediction_kind
      ? "checks"
      : initialRequest
        ? "members"
        : "summary",
  );
  const [opened, setOpened] = useState({
    members: !!initialRequest,
    checks: !!initialRequest?.prediction_kind,
  });
  const [source, setSource] = useState<{ location: Location; label: string }>();
  const openSource = (location: Location, label: string) =>
    setSource({ location, label });
  return (
    <>
      <div className="inclusion-totals">
        <strong>
          {value.input.included_languages} 纳入 /{" "}
          {value.input.language_observations} 有效 Y 语言
        </strong>
        <span>实际纳入率 {percent(value.inclusion_rate)}</span>
      </div>
      <p>
        纳入与关系模型分别拟合；此结果不表示选择偏倚已经校正。临时筛选仅改变所看成员。
      </p>
      <nav className="inclusion-tabs" aria-label="纳入结果阅读内容">
        {(["summary", "members", "checks"] as const).map((name) => (
          <button
            key={name}
            type="button"
            aria-pressed={tab === name}
            onClick={() => {
              setTab(name);
              if (name !== "summary")
                setOpened((old) => ({ ...old, [name]: true }));
            }}
          >
            {name === "summary"
              ? "估计与语言 Area"
              : name === "members"
                ? "原语言成员"
                : "预测检查 S"}
          </button>
        ))}
      </nav>
      <div className={`inclusion-reading${source ? " has-source" : ""}`}>
        <div className="inclusion-panels">
          <div hidden={tab !== "summary"} className="inclusion-panel">
            <Summary value={value} openSource={openSource} />
          </div>
          <div hidden={tab !== "members"} className="inclusion-panel">
            {opened.members && (
              <Members
                initialRequest={initialRequest}
                research={research}
                job={job}
                value={value}
                openSource={openSource}
              />
            )}
          </div>
          <div hidden={tab !== "checks"} className="inclusion-panel">
            {opened.checks && (
              <Checks
                initialRequest={initialRequest}
                research={research}
                job={job}
                value={value}
                openSource={openSource}
              />
            )}
          </div>
        </div>
        {source && (
          <SourceReading
            key={JSON.stringify(source.location)}
            research={research}
            job={job}
            value={value}
            source={source}
            close={() => setSource(undefined)}
          />
        )}
      </div>
    </>
  );
}
type OpenSource = (location: Location, label: string) => void;
function Posterior({
  value,
  probability = false,
}: {
  value: Schema["InclusionPosterior"];
  probability?: boolean;
}) {
  const format = probability ? percent : number;
  return (
    <span>
      中位数 {format(value.median)} · 95% 等尾区间 [{format(value.q025)},{" "}
      {format(value.q975)}] · 均值 {format(value.mean)}
    </span>
  );
}
function Summary({
  value,
  openSource,
}: {
  value: Result;
  openSource: OpenSource;
}) {
  const estimates: [string, Schema["InclusionEstimate"]][] = [
    ["截距", value.intercept],
    ["Y 的纳入 log-odds 差", value.y_log_odds],
    ["Y 的纳入 OR", value.y_odds_ratio],
    ["谱系 BM 尺度", value.phylogeny_sigma],
    ["空间 SPDE nominal 尺度", value.spatial_sigma],
    ["空间范围", value.spatial_range],
  ];
  return (
    <>
      <h3>保存的纳入估计</h3>
      <p>
        原 Y：{value.input.y_id} · 原码映射{" "}
        {Object.entries(value.input.y_codes)
          .map(([code, y]) => `${code} → ${y}`)
          .join("；")}{" "}
        · 参照 {value.input.reference}
      </p>
      <div className="inclusion-table">
        <table>
          <thead>
            <tr>
              <th>参数</th>
              <th>保存的后验摘要</th>
              <th>原定义与来源</th>
            </tr>
          </thead>
          <tbody>
            {estimates.map(([label, estimate]) => (
              <tr key={label}>
                <th scope="row">
                  {label}
                  {estimate.unit === "km" ? "（km）" : ""}
                </th>
                <td>
                  <Posterior value={estimate.posterior} />
                </td>
                <td>
                  <p>{estimate.meaning}</p>
                  <button
                    type="button"
                    onClick={() => openSource(estimate.source, label)}
                  >
                    读取{label}来源
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Y 纳入 log-odds 差大于 0 的后验概率：
        {percent(value.y_probability_positive)}。区间校准尚未建立。
      </p>
      <h3>语言 Area</h3>
      <p>
        按语言采用坐标读取固定 paper_nearest 标签；未知 Area 语言{" "}
        {value.area_unknown_languages}。地区平均纳入概率使用有效 Y
        总体中的全部语言；未提供地区联合区间。
      </p>
      <div className="inclusion-table">
        <table>
          <thead>
            <tr>
              <th>语言 Area</th>
              <th>有效 Y 语言</th>
              <th>S=1 纳入</th>
              <th>S=0 未纳入</th>
              <th>计数图</th>
              <th>实际纳入率</th>
              <th>平均后验纳入概率</th>
            </tr>
          </thead>
          <tbody>
            {value.by_area.map((area, index) => (
              <tr key={index}>
                <th scope="row">{area.area ?? "未知 Area"}</th>
                <td>{area.languages}</td>
                <td>{area.included}</td>
                <td>{area.not_included}</td>
                <td className="inclusion-count-chart">
                  {area.languages > 0 ? (
                    <EChart
                      height={25}
                      label={`${area.area ?? "未知 Area"}：纳入 ${area.included}，未纳入 ${area.not_included}`}
                      option={stackedBarOption(
                        [
                          {
                            name: "S=1 纳入",
                            count: area.included,
                            color: "#0369a1",
                          },
                          {
                            name: "S=0 未纳入",
                            count: area.not_included,
                            color: "#ccdce4",
                          },
                        ],
                        area.languages,
                      )}
                    />
                  ) : (
                    "无语言"
                  )}
                </td>
                <td>
                  {area.languages === 0 && area.observed_rate == null
                    ? "无语言分母，未定义"
                    : percent(area.observed_rate)}
                </td>
                <td>
                  {area.languages === 0 &&
                  area.posterior_mean_probability == null
                    ? "无语言分母，未定义"
                    : percent(area.posterior_mean_probability)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details>
        <summary>原 Y／语系的保存概览</summary>
        {(
          [
            ["原 Y", value.by_y],
            ["语系", value.by_family],
          ] as const
        ).map(([label, groups]) => (
          <div key={label}>
            <h4>{label}</h4>
            <div className="inclusion-table">
              <table>
                <thead>
                  <tr>
                    <th>分组</th>
                    <th>语言数</th>
                    <th>纳入数</th>
                    <th>实际纳入率</th>
                    <th>平均后验概率</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((group) => (
                    <tr key={group.key}>
                      <th scope="row">{group.key}</th>
                      <td>{group.languages}</td>
                      <td>{group.included}</td>
                      <td>{percent(group.observed_rate)}</td>
                      <td>{percent(group.posterior_mean_probability)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </details>
      <details>
        <summary>原输入、参数与限制</summary>
        <p>{value.input.model}</p>
        {value.warnings.concat(value.limitations).map((text, i) => (
          <p key={i}>{text}</p>
        ))}
        <p>先验敏感性：尚未计算。</p>
        <button
          type="button"
          onClick={() => openSource(value.input.source, "原纳入输入")}
        >
          读取原纳入输入
        </button>
        <ScientificFields
          rows={[
            ["原语言数", value.input.language_observations],
            ["纳入语言数", value.input.included_languages],
            ["截距先验", value.input.intercept_prior],
            ["Y 先验", value.input.y_prior],
            ["谱系参数", value.input.dependence_parameters?.phylogeny],
            ["空间参数", value.input.dependence_parameters?.spatial],
            ["拟合耗时（秒）", value.fit_seconds],
          ]}
        />
      </details>
    </>
  );
}
function Members({
  research,
  job,
  value,
  openSource,
  initialRequest,
}: {
  research: string;
  job: Schema["JobOut"];
  value: Result;
  openSource: OpenSource;
  initialRequest?: Schema["InclusionDiscussion"];
}) {
  const [query, setQuery] = useState<Schema["InclusionMemberQuery"]>(
    initialRequest?.read.query ?? {},
  );
  const [offset, setOffset] = useState(initialRequest?.read.offset ?? 0);
  const limit = initialRequest?.read.limit ?? 50;
  const body = { ...readBinding(job), query, offset, limit };
  const state = useRelationshipRead(
    JSON.stringify([research, job.id, body]),
    async (signal) => {
      const response = await inclusions.members(research, job.id, body, signal);
      if (
        response.job_id !== job.id ||
        response.value.input_id !== value.input.input_id ||
        response.value.result_id !== value.result_id ||
        response.value.area_catalog_id !== value.area_catalog_id ||
        response.value.offset !== offset ||
        response.value.limit !== limit
      )
        throw Error("成员页不属于原纳入输入、结果或本次分页。");
      return response.value;
    },
  );
  const update = (patch: Schema["InclusionMemberQuery"]) => {
    setQuery((old) => ({ ...old, ...patch }));
    setOffset(0);
  };
  const members = state.value;
  return (
    <>
      <h3>原语言成员</h3>
      <div className="inclusion-filters">
        <label>
          语系
          <select
            value={query.family_roots?.[0] ?? ""}
            onChange={(e) =>
              update({ family_roots: e.target.value ? [e.target.value] : null })
            }
          >
            <option value="">全部语系</option>
            {value.by_family.map((g) => (
              <option key={g.key} value={g.key}>
                {g.key}
              </option>
            ))}
          </select>
        </label>
        <label>
          语言 Area
          <select
            value={
              query.area_known === false
                ? "unknown"
                : (query.language_areas?.[0] ?? "")
            }
            onChange={(e) =>
              update(
                e.target.value === "unknown"
                  ? { area_known: false, language_areas: null }
                  : {
                      area_known: null,
                      language_areas: e.target.value ? [e.target.value] : null,
                    },
              )
            }
          >
            <option value="">全部 Area</option>
            <option value="unknown">未知 Area</option>
            {value.area_options.map((area) => (
              <option key={area} value={area}>
                {area}
              </option>
            ))}
          </select>
        </label>
        <label>
          纳入 S
          <select
            value={query.included == null ? "" : String(query.included)}
            onChange={(e) =>
              update({
                included:
                  e.target.value === "" ? null : e.target.value === "true",
              })
            }
          >
            <option value="">全部状态</option>
            <option value="true">S=1 纳入</option>
            <option value="false">S=0 未纳入</option>
          </select>
        </label>
        <label>
          空间组
          <select
            value={query.spatial_group ?? ""}
            onChange={(e) =>
              update({
                spatial_group:
                  e.target.value === ""
                    ? null
                    : (e.target.value as "higher" | "lower"),
              })
            }
          >
            <option value="">全部空间组</option>
            <option value="higher">保存均值 &gt; 0</option>
            <option value="lower">保存均值 ≤ 0</option>
          </select>
        </label>
      </div>
      <p>空间组按保存的空间项后验均值划分，未传播分组不确定性。</p>
      <ReadFeedback label="原语言成员" {...state} />
      {members && (
        <>
          <p>
            总体 {members.population_languages} 原语言 · 筛选后{" "}
            {members.filtered_languages} · 本页 {members.members.length}
            {members.members.length > 0 && `（起点 ${members.offset + 1}）`}
          </p>
          <div className="inclusion-table">
            <table>
              <thead>
                <tr>
                  <th>语言</th>
                  <th>语系／语言 Area</th>
                  <th>原 Y 码</th>
                  <th>纳入 S</th>
                  <th>配对／可用社会</th>
                  <th>纳入概率</th>
                  <th>来源</th>
                </tr>
              </thead>
              <tbody>
                {members.members.map((member) => (
                  <tr key={member.language_key}>
                    <th scope="row">
                      {member.language_name ?? member.language_id}
                      <small>
                        {member.language_id} · {member.language_key}
                      </small>
                    </th>
                    <td>
                      {member.family_root ?? "未知语系"} /{" "}
                      {member.language_area ?? "未知 Area"}
                      <small>
                        Area 状态：{areaStateLabels[member.language_area_state]}
                      </small>
                    </td>
                    <td>
                      {member.y_code} → {member.y}
                    </td>
                    <td>{member.included ? "S=1 纳入" : "S=0 未纳入"}</td>
                    <td>
                      {member.paired_societies} / {member.usable_societies}
                    </td>
                    <td>
                      <Posterior value={member.probability} probability />
                      <small>
                        谱系项均值 {number(member.phylogeny_effect_mean)}
                        ；空间项均值 {number(member.spatial_effect_mean)}
                      </small>
                    </td>
                    <td>
                      <button
                        type="button"
                        onClick={() =>
                          openSource(
                            member.source,
                            `${member.language_name ?? member.language_id} 原成员`,
                          )
                        }
                      >
                        原成员来源
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          openSource(
                            member.area_source,
                            `${member.language_name ?? member.language_id} 语言 Area`,
                          )
                        }
                      >
                        语言 Area 来源
                      </button>
                      <small>
                        采用坐标 {formatNumber(member.latitude)},{" "}
                        {formatNumber(member.longitude)} · 谱系{" "}
                        {member.phylogeny_reference_id}
                      </small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {members.members.length === 0 && <p>此筛选没有语言成员。</p>}
          </div>
          <div className="inclusion-pagination">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - limit))}
            >
              上一页
            </button>
            <button
              type="button"
              disabled={members.next_offset == null}
              onClick={() => {
                if (members.next_offset != null) setOffset(members.next_offset);
              }}
            >
              下一页
            </button>
          </div>
        </>
      )}
    </>
  );
}
function SourceReading({
  research,
  job,
  value,
  source,
  close,
}: {
  research: string;
  job: Schema["JobOut"];
  value: Result;
  source: { location: Location; label: string };
  close: () => void;
}) {
  const state = useRelationshipRead(
    JSON.stringify([research, job.id, source.location]),
    async (signal) => {
      const location = source.location;
      if ("input_id" in location) {
        if (
          location.input_id !== value.input.input_id ||
          (location.result_id != null &&
            location.result_id !== value.result_id) ||
          ((location.artifact === "result" ||
            location.artifact === "members" ||
            (location.artifact === "predictive" &&
              location.kind === "posterior")) &&
            location.result_id !== value.result_id)
        )
          throw Error("来源定位不属于原纳入输入或结果。");
      } else if (
        location.source_preparation_id !== value.input.source_preparation_id ||
        (location.artifact === "catalog" &&
          (location.catalog_context_id !== value.input.catalog_context_id ||
            location.catalog_context_id !== value.area_catalog_id))
      ) {
        throw Error("语言 Area 来源不属于原准备或固定目录。");
      }
      const response = await inclusions.source(
        research,
        job.id,
        { ...readBinding(job), location },
        signal,
      );
      if (response.job_id !== job.id) throw Error("来源响应不属于该纳入工作。");
      return response;
    },
  );
  return (
    <aside className="inclusion-source" aria-label="原纳入来源">
      <header>
        <h3>{source.label}</h3>
        <button type="button" onClick={close}>
          返回阅读
        </button>
      </header>
      <ReadFeedback label="原纳入来源" {...state} />
      {state.value && <ScientificValue value={state.value.value} />}
    </aside>
  );
}
function Checks({
  research,
  job,
  value,
  openSource,
  initialRequest,
}: {
  research: string;
  job: Schema["JobOut"];
  value: Result;
  openSource: OpenSource;
  initialRequest?: Schema["InclusionDiscussion"];
}) {
  const [kind, setKind] = useState<CheckKind>(
    initialRequest?.prediction_kind ?? "prior",
  );
  const [posteriorOpened, setPosteriorOpened] = useState(
    initialRequest?.prediction_kind === "posterior",
  );
  return (
    <>
      <h3>已保存的预测检查：响应 S</h3>
      <p>
        每个原语言一次 Bernoulli
        纳入模拟；先验检查看模型允许的样本，后验检查看模型能否重现实际纳入结构。
      </p>
      <div className="inclusion-tabs" aria-label="纳入预测检查类型">
        {(["prior", "posterior"] as const).map((mode) => (
          <button
            type="button"
            key={mode}
            aria-pressed={kind === mode}
            onClick={() => {
              setKind(mode);
              if (mode === "posterior") setPosteriorOpened(true);
            }}
          >
            {checkLabels[mode]} S
          </button>
        ))}
      </div>
      <div hidden={kind !== "prior"}>
        <CheckReading
          research={research}
          job={job}
          value={value}
          kind="prior"
          openSource={openSource}
        />
      </div>
      <div hidden={kind !== "posterior"}>
        {posteriorOpened && (
          <CheckReading
            research={research}
            job={job}
            value={value}
            kind="posterior"
            openSource={openSource}
          />
        )}
      </div>
    </>
  );
}
function CheckReading({
  research,
  job,
  value,
  kind,
  openSource,
}: {
  research: string;
  job: Schema["JobOut"];
  value: Result;
  kind: CheckKind;
  openSource: OpenSource;
}) {
  const body = { ...readBinding(job), kind };
  const check = value.predictive_checks?.find((item) => item.kind === kind);
  const savedStatus = check?.status ?? value[`${kind}_predictive`];
  const state = useRelationshipRead(
    JSON.stringify([research, job.id, body]),
    async (signal) => {
      const response = await inclusions.predictive(
        research,
        job.id,
        body,
        signal,
      );
      const review = response.value;
      if (
        response.job_id !== job.id ||
        (response.status === "complete" && !review) ||
        (response.status === "not_performed" && review) ||
        (review &&
          (review.kind !== kind ||
            !sameInput(review.input, job) ||
            review.input.source_preparation_id !==
              value.input.source_preparation_id ||
            review.input.catalog_context_id !==
              value.input.catalog_context_id ||
            review.area_catalog_id !== value.area_catalog_id ||
            (kind === "prior"
              ? review.result_id !== null
              : review.result_id !== value.result_id)))
      )
        throw Error("预测检查不属于该纳入输入、原结果或所选检查类型。");
      return response;
    },
  );
  return (
    <>
      <p>
        {checkLabels[kind]}保存状态：{statusLabels[savedStatus]}
        {check?.reason ? ` · ${check.reason}` : ""}
      </p>
      <ReadFeedback label={checkLabels[kind]} {...state} />
      {state.value?.status === "not_performed" && (
        <p>
          {savedStatus === "failed"
            ? "检查计算失败，未保存完整检查。"
            : savedStatus === "stopped"
              ? "检查已停止，未保存完整检查。"
              : savedStatus === "running"
                ? "检查计算中，尚无完整检查。"
                : savedStatus === "complete"
                  ? "保存状态显示完成，但尚未读取到完整检查。"
                  : "此项检查尚未计算。"}
        </p>
      )}
      {state.value?.value && (
        <SavedCheck review={state.value.value} openSource={openSource} />
      )}
    </>
  );
}
function Distribution({
  distribution,
  label,
  max,
  signed = false,
}: {
  distribution: Schema["PredictiveDistribution"];
  label: string;
  max: number;
  signed?: boolean;
}) {
  const option = predictionOption(distribution);
  // Axis geometry uses saved values; no new scientific summaries or draws.
  const positions = [
    ...distribution.draws,
    ...distribution.interval,
    distribution.median,
  ];
  if (distribution.observed != null) positions.push(distribution.observed);
  option.xAxis = {
    type: "value",
    min: signed ? Math.min(-1, ...positions) : 0,
    max: Math.max(max, ...positions),
    axisLabel: { formatter: formatNumber },
  };
  return (
    <section className="inclusion-distribution">
      <h4>{label}</h4>
      <EChart
        option={option}
        height={145}
        label={`${label}：模拟中位数 ${formatNumber(distribution.median)}，区间 ${distribution.interval.map(formatNumber).join(" 至 ")}，原观察 ${number(distribution.observed ?? null)}`}
      />
      <p>
        模拟中位数 {number(distribution.median)} ·{" "}
        {percent(distribution.interval_probability)} 模拟区间 [
        {distribution.interval.map(number).join(", ")}] · ◆ 原观察{" "}
        {number(distribution.observed ?? null)}
      </p>
      <details>
        <summary>原模拟值与描述性尾部比例</summary>
        <p>尾部比例不是校准 p 值。</p>
        <ScientificFields
          rows={[
            ["不高于原观察的比例", distribution.fraction_at_or_below_observed],
            ["不低于原观察的比例", distribution.fraction_at_or_above_observed],
          ]}
        />
        <ScientificTable
          rows={distribution.draws}
          columns={[
            { label: "抽样", value: (_, index) => index + 1 },
            { label: "模拟值", value: (value) => value },
          ]}
        />
      </details>
    </section>
  );
}
function SavedCheck({
  review,
  openSource,
}: {
  review: Schema["InclusionPredictiveReview"];
  openSource: OpenSource;
}) {
  const [selected, setSelected] = useState(0);
  const [draw, setDraw] = useState(0);
  const group = review.groups[selected];
  const dimensions = {
    overall: "总体",
    y: "原 Y 码",
    family: "语系",
    language_area: "语言 Area",
  };
  const groupLabel = (g: Schema["InclusionPredictiveGroup"]) =>
    `${dimensions[g.dimension]}${g.dimension === "overall" ? "" : ` · ${g.key ?? "未知组"}`}`;
  const histogram = review.probability_histogram;
  const counts = histogram.counts_by_draw[draw];
  const spatial = review.geographic_clustering;
  return (
    <>
      <p>
        {review.draw_count} 次已保存完整模型联合抽样 · seed {review.seed} ·{" "}
        {review.components.join(" / ")}
      </p>
      <label>
        预测分组
        <select
          value={selected}
          onChange={(e) => setSelected(Number(e.target.value))}
        >
          {review.groups.map((g, i) => (
            <option key={i} value={i}>
              {groupLabel(g)}
            </option>
          ))}
        </select>
      </label>
      {group && (
        <>
          <p>
            {groupLabel(group)}：{group.languages} 原语言，实际 S=1{" "}
            {group.observed_included}，实际纳入率 {percent(group.observed_rate)}
          </p>
          <Distribution
            distribution={group.included_count}
            label={`${groupLabel(group)} 模拟 S=1 语言数`}
            max={Math.max(1, group.languages)}
          />
          {group.inclusion_rate ? (
            <p>
              保存的模拟纳入率摘要：
              <Posterior value={group.inclusion_rate} probability />
            </p>
          ) : (
            <p>无语言分母，纳入率未定义。</p>
          )}
        </>
      )}
      <details>
        <summary>语言纳入概率分布</summary>
        <p>
          每根柱是该次已保存联合抽样落在原区间内的语言数；分母{" "}
          {histogram.denominator} 原语言。
        </p>
        {histogram.counts_by_draw.length > 0 && (
          <label>
            已保存抽样 {draw + 1}
            <input
              aria-label="纳入概率抽样"
              type="range"
              min={0}
              max={histogram.counts_by_draw.length - 1}
              value={draw}
              onChange={(e) => setDraw(Number(e.target.value))}
            />
          </label>
        )}
        {counts ? (
          <EChart
            label={`第 ${draw + 1} 次纳入概率语言分布`}
            height={210}
            option={savedHistogramOption(histogram.edges, counts)}
          />
        ) : (
          <p>未保存概率直方图计数。</p>
        )}
        {counts && (
          <ScientificTable
            rows={counts}
            columns={[
              {
                label: "概率区间",
                value: (_, index) =>
                  `${formatNumber(histogram.edges[index])}–${formatNumber(histogram.edges[index + 1])}`,
              },
              { label: "语言数", value: (value) => value },
            ]}
          />
        )}
      </details>
      <details>
        <summary>极端概率与地理聚集</summary>
        <Distribution
          distribution={review.extreme_probability_share}
          label="概率小于 0.01 或大于 0.99 的语言比例"
          max={1}
        />
        <p>
          Moran I：{spatial.neighbors} 个最近语言采用位置邻居 · 已定义{" "}
          {spatial.defined_draws} 次，未定义 {spatial.undefined_draws} 次。全 0
          或全 1 模拟的未定义值单列保留。
        </p>
        {spatial.distribution ? (
          <Distribution
            distribution={spatial.distribution}
            label="纳入 S 的地理 Moran I"
            max={1}
            signed
          />
        ) : (
          <p>地理聚集未定义：{spatial.unavailable_reason ?? "未提供原因"}</p>
        )}
      </details>
      <details>
        <summary>原语言预测概率</summary>
        <p>
          此处是语言概率不确定性；上面的模拟 S=1 数还包含 Bernoulli 状态变化。
        </p>
        <div className="inclusion-table">
          <table>
            <thead>
              <tr>
                <th>语言</th>
                <th>语系／语言 Area</th>
                <th>原 Y</th>
                <th>实际 S</th>
                <th>纳入概率摘要</th>
              </tr>
            </thead>
            <tbody>
              {review.members.map((member) => (
                <tr key={member.language_key}>
                  <th>
                    {member.language_id}
                    <small>{member.language_key}</small>
                  </th>
                  <td>
                    {member.family_root ?? "未知语系"} /{" "}
                    {member.language_area ?? "未知 Area"}
                  </td>
                  <td>{member.y_code}</td>
                  <td>{member.observed_included ? 1 : 0}</td>
                  <td>
                    <Posterior value={member.probability} probability />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <button
        type="button"
        onClick={() =>
          openSource(review.source, `${checkLabels[review.kind]} S 来源`)
        }
      >
        读取{checkLabels[review.kind]} S 来源
      </button>
      {review.limitations.map((text, i) => (
        <p key={i}>{text}</p>
      ))}
      <section aria-label="检查生成条件">
        <h4>检查生成条件</h4>
        <p>
          每原语言一次 Bernoulli 纳入模拟，保留完整模型的固定项、谱系与空间项。
        </p>
        <ScientificFields
          rows={[
            ["联合抽样数", review.draw_count],
            ["随机种子", review.seed],
            ["截距先验", review.input.intercept_prior],
            ["Y 先验", review.input.y_prior],
          ]}
        />
      </section>
    </>
  );
}
