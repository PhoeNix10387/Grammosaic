import { formatNumber } from "../../shared/formatNumber";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Modal } from "../../shared/Modal";
import { Icon } from "../../shared/Icon";
import type { Study } from "../../shared/study";
import {
  ApiError,
  operationId,
  request,
  type Proposal,
} from "../../shared/api/client";
import type { CardRef } from "../../shared/contracts";
import { ResearchElement } from "../../shared/ResearchElement";
import "./ResearchChoices.css";
import { CodeSelectionSource } from "../code/CodeRunsPanel";
import { useRead } from "../../shared/useRead";
import { PendingReferenceReading } from "../assistant/ReferenceReading";
import type { ResearchObjectReference } from "../../shared/api/workspace";

const labels: Record<string, string> = {
  plan: "方案整体",
  title: "方案名称",
  question: "方案问题",
  variables: "方案变量",
  objective: "回答目标",
  outputs: "阅读输出",
  y_id: "语言变量 Y",
  y_codes: "事件编码",
  scope: "研究范围",
  family_roots: "语系",
  society_areas: "社会区域",
  term: "变量表示",
  terms: "变量表示",
  parameters: "执行参数",
  kind: "类型",
  detail: "说明",
  focus_variable_ids: "关注变量",
  interpretation_scale: "解释尺度",
  pairwise_contrasts: "两两对比",
  prior_predictive: "先验预测",
  posterior_predictive: "后验预测",
  ess: "ESS",
};
export function choiceLabel(field: string) {
  return (
    labels[field] ??
    labels[field.replace(/^definition\./, "").replace(/^scope\./, "")] ??
    field
  );
}
function readable(value: unknown): string {
  if (value == null) return "全部／未设置";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) return value.map(readable).join("、") || "空";
  if (typeof value === "object")
    return Object.entries(value)
      .map(([key, item]) => `${choiceLabel(key)}：${readable(item)}`)
      .join("；");
  return typeof value === "number" ? formatNumber(value) : String(value);
}

type Requirement = NonNullable<Study["server"]["requirements"]>[number];
type Target = Requirement["targets"][number];
type TargetOption = Target & { label: string };
type RequirementDraft = { text: string; targets: Target[]; base: Requirement };
type GuidanceReference = Extract<
  ResearchObjectReference,
  { kind: "code" | "visualization" | "exploration" | "research_path" }
>;

function GuidanceSource({
  researchId,
  reference,
}: {
  researchId: string;
  reference: GuidanceReference;
}) {
  const [open, setOpen] = useState(false);
  if (reference.kind === "code")
    return (
      <CodeSelectionSource researchId={researchId} reference={reference} />
    );
  const count = "object_keys" in reference ? reference.object_keys?.length : 0;
  const label =
    reference.kind === "visualization"
      ? "原图"
      : reference.kind === "exploration"
        ? "原探索"
        : "原研究节点";
  const title = `${label}${count ? ` · 所选 ${count} 个对象` : " · 选中范围"}`;
  return (
    <>
      <ResearchElement
        researchId={researchId}
        reference={reference}
        label={title}
        onOpen={() => setOpen(true)}
      />
      {open && (
        <Modal
          title={title}
          close={() => setOpen(false)}
          layout="reading"
          discussionReference={reference}
        >
          <PendingReferenceReading
            research={researchId}
            reference={reference}
          />
        </Modal>
      )}
    </>
  );
}
const targetKey = (target: Target) => `${target.kind}:${target.id}`;
const sameTargets = (left: Target[], right: Target[]) =>
  left.length === right.length &&
  left.every((item) =>
    right.some((other) => targetKey(item) === targetKey(other)),
  );
const originLabel = (origin: Requirement["origin"]) =>
  origin.actor === "assistant"
    ? "助手归纳"
    : origin.message_event_id != null
      ? "用户原话"
      : "用户操作";
const targetKindLabel = { material: "材料", plan: "方案", trial: "试验" };
const targetLabel = (target: Target, options: TargetOption[]) =>
  options.find((option) => targetKey(option) === targetKey(target))?.label ??
  `${targetKindLabel[target.kind]} · ${target.id}`;

function TargetPicker({
  value,
  options,
  onChange,
  busy,
}: {
  value: Target[];
  options: TargetOption[];
  onChange: (value: Target[]) => void;
  busy: boolean;
}) {
  const available = [
    ...options,
    ...value
      .filter(
        (target) =>
          !options.some((option) => targetKey(option) === targetKey(target)),
      )
      .map((target) => ({ ...target, label: targetLabel(target, options) })),
  ];
  return (
    <label className="requirement-targets">
      适用于
      <select
        aria-label="指导适用对象"
        multiple
        value={value.length ? value.map(targetKey) : ["research"]}
        disabled={busy}
        onChange={(event) => {
          const selected = Array.from(event.target.selectedOptions).map(
            (option) => option.value,
          );
          if (value.length && selected.includes("research")) {
            onChange([]);
            return;
          }
          const keys = selected.filter((key) => key !== "research");
          onChange(
            available
              .filter((option) => keys.includes(targetKey(option)))
              .map(({ kind, id }) => ({ kind, id })),
          );
        }}
      >
        <option value="research">本研究</option>
        {available.map((option) => (
          <option key={targetKey(option)} value={targetKey(option)}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function RequirementEditor({
  researchId,
  requirement,
  draft,
  setDraft,
  save,
  remove,
  busy,
  options,
}: {
  researchId: string;
  requirement: Requirement;
  draft: RequirementDraft;
  setDraft: (draft: RequirementDraft) => void;
  save: (
    id: string,
    version: number,
    text: string,
    targets: Target[],
  ) => Promise<void>;
  remove: (id: string, version: number) => Promise<void>;
  busy: boolean;
  options: TargetOption[];
}) {
  const { text, targets, base } = draft;
  const setText = (text: string) => setDraft({ text, targets, base });
  const savedDraft = () => ({
    text: requirement.text,
    targets: requirement.targets,
    base: requirement,
  });
  useEffect(() => {
    if (
      (text === base.text && sameTargets(targets, base.targets)) ||
      (text === requirement.text && sameTargets(targets, requirement.targets))
    ) {
      setDraft(savedDraft());
    }
  }, [requirement]);
  return (
    <li>
      {requirement.status === "withdrawn" && (
        <p>
          {requirement.text}{" "}
          <small>已撤回 · {originLabel(requirement.origin)}</small>
        </p>
      )}
      {(requirement.status === "active" ||
        text !== base.text ||
        !sameTargets(targets, base.targets)) && (
        <>
          <textarea
            aria-label="专业指导"
            value={text}
            onChange={(event) => setText(event.target.value)}
            disabled={busy || requirement.status === "withdrawn"}
          />
          <TargetPicker
            value={targets}
            options={options}
            busy={busy || requirement.status === "withdrawn"}
            onChange={(targets) => setDraft({ text, targets, base })}
          />
          {base.version !== requirement.version && (
            <p role="status">
              此指导已有更新，当前编辑仍保留。
              <span>当前保存：{requirement.text}</span>
              <button
                onClick={() => {
                  setDraft(savedDraft());
                }}
              >
                载入已保存指导
              </button>
            </p>
          )}
          <small>{originLabel(requirement.origin)}</small>
          <button
            disabled={
              busy ||
              requirement.status === "withdrawn" ||
              !text.trim() ||
              (text === requirement.text &&
                sameTargets(targets, requirement.targets))
            }
            onClick={() =>
              void save(requirement.id, base.version, text, targets)
            }
          >
            保存指导
          </button>
          <button
            disabled={busy || requirement.status === "withdrawn"}
            onClick={() => void remove(requirement.id, requirement.version)}
          >
            撤回指导
          </button>
        </>
      )}
      <small>
        {requirement.targets.length
          ? requirement.targets
              .map((target) => targetLabel(target, options))
              .join("、")
          : "本研究"}
      </small>
      {requirement.references?.map((reference, index) => (
        <GuidanceSource
          key={index}
          researchId={researchId}
          reference={reference}
        />
      ))}
      {!!requirement.history.length && (
        <details className="requirement-history">
          <summary>修订记录 · {requirement.history.length}</summary>
          {requirement.history.map((revision) => (
            <div key={revision.version}>
              {revision.text}
              {revision.references?.map((reference, index) => (
                <GuidanceSource
                  key={index}
                  researchId={researchId}
                  reference={reference}
                />
              ))}
              <br />
              <small>
                {originLabel(revision.origin)} ·{" "}
                {revision.targets.length
                  ? revision.targets
                      .map((target) => targetLabel(target, options))
                      .join("、")
                  : "本研究"}
              </small>
            </div>
          ))}
        </details>
      )}
    </li>
  );
}

export function ResearchChoices({
  study,
  open = true,
  onClose,
  beforeAdopt,
  cards = [],
  onInspectVariable,
  onInspectPlan,
  onAdopted,
}: {
  study: Study;
  open?: boolean;
  onClose?: () => void;
  beforeAdopt: () => Promise<void>;
  cards?: CardRef[];
  onInspectVariable?: (id: string) => void;
  onInspectPlan?: (id: string) => void;
  onAdopted?: (proposal: Proposal) => void;
}) {
  const [requirementDrafts, setRequirementDrafts] = useState<
    Record<string, RequirementDraft>
  >({});
  const inspect = (action: () => void) => {
    if (onClose) flushSync(onClose);
    action();
  };
  const root = `/researches/${encodeURIComponent(study.server.id)}`;
  const proposals = useRead(`${root}/${study.server.updated_at}`, (signal) =>
    request<Proposal[]>(`${root}/proposals`, { signal }),
  );
  const [text, setText] = useState("");
  const [targets, setTargets] = useState<Target[]>([]);
  const [goalEditing, setGoalEditing] = useState(false);
  const [goalDraft, setGoalDraft] = useState({
    text: study.server.question,
    baseText: study.server.question,
    version: study.server.version,
  });
  useEffect(() => {
    setGoalDraft((current) =>
      current.text === current.baseText ||
      current.text === study.server.question
        ? {
            text: study.server.question,
            baseText: study.server.question,
            version: study.server.version,
          }
        : current.baseText === study.server.question
          ? { ...current, version: study.server.version }
          : current,
    );
  }, [study.server.question, study.server.version]);
  const [adopted, setAdopted] = useState<Proposal | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  const retry = useRef<(() => Promise<void>) | null>(null);
  const perform = async (
    work: () => Promise<void>,
    afterRefresh?: () => void,
  ) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    retry.current = () => perform(work, afterRefresh);
    const performWork = async () => {
      await work();
      await study.refresh();
      afterRefresh?.();
    };
    try {
      await performWork();
      proposals.retry();
      retry.current = null;
    } catch (cause) {
      if (
        cause instanceof ApiError &&
        cause.status >= 400 &&
        cause.status < 500
      )
        retry.current = null;
      if (cause instanceof ApiError && cause.status === 409) {
        try {
          await study.refresh();
        } catch (refreshCause) {
          setError(
            `${(cause as Error).message}；${(refreshCause as Error).message}`,
          );
          return;
        }
      }
      setError((cause as Error).message);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };
  const save = async (
    id: string | null,
    version: number | null,
    value: string,
    selectedTargets: Target[],
  ) => {
    const body = JSON.stringify({
      operation_id: operationId(),
      requirement_id: id,
      expected_version: version,
      text: value,
      targets: selectedTargets,
    });
    return perform(async () => {
      await request(`${root}/requirements`, { method: "POST", body });
      if (!id) {
        setText("");
        setTargets([]);
      }
    });
  };
  const saveGoal = () => {
    const body = JSON.stringify({
      operation_id: operationId(),
      expected_version: goalDraft.version,
      text: goalDraft.text,
    });
    return perform(
      async () => {
        await request(`${root}/goal`, { method: "POST", body });
      },
      () => setGoalEditing(false),
    );
  };
  const remove = async (id: string, version: number) => {
    const body = JSON.stringify({
      operation_id: operationId(),
      expected_version: version,
    });
    return perform(async () => {
      await request(`${root}/requirements/${encodeURIComponent(id)}/remove`, {
        method: "POST",
        body,
      });
    });
  };
  const resolve = (proposal: Proposal, outcome: "adopt" | "dismiss") => {
    const body = JSON.stringify({ operation_id: operationId(), outcome });
    return perform(
      async () => {
        if (outcome === "adopt") {
          await beforeAdopt();
          await study.flush();
        }
        await request(
          `${root}/proposals/${encodeURIComponent(proposal.id)}/resolve`,
          { method: "POST", body },
        );
      },
      outcome === "adopt"
        ? () => {
            setAdopted(proposal);
            onAdopted?.(proposal);
          }
        : undefined,
    );
  };
  const variableName = (id: string) => {
    const card = cards.find((item) => item.id === id);
    return card ? card.name : id;
  };
  const readableValue = (value: unknown): string => {
    if (typeof value === "string") return variableName(value);
    if (Array.isArray(value))
      return value.map(readableValue).join("、") || "空";
    if (value && typeof value === "object")
      return Object.entries(value)
        .map(([key, item]) => `${choiceLabel(key)}：${readableValue(item)}`)
        .join("；");
    return readable(value);
  };
  const associatedVariables = (proposal: Proposal) => {
    const ids = new Set((proposal.measurements ?? []).map((item) => item.id));
    for (const update of proposal.updates ?? []) {
      if ("variable_id" in update) ids.add(update.variable_id);
      if (
        update.field === "definition.y_id" &&
        typeof update.value === "string"
      )
        ids.add(update.value);
      if (update.field === "variables" && Array.isArray(update.value)) {
        for (const item of update.value)
          if (item && typeof item === "object" && "measurement" in item)
            ids.add(item.measurement.id);
      }
    }
    return [...ids].map((id) => ({ id, proposal }));
  };
  const variableElement = ({
    id,
    proposal,
  }: {
    id: string;
    proposal: Proposal;
  }) => {
    const measurement =
      proposal.measurements?.find((item) => item.id === id) ??
      proposal.updates
        ?.flatMap((update) =>
          update.field === "variables" ? update.value : [],
        )
        .find((item) => item.measurement.id === id)?.measurement ??
      study.server.plans
        .find((plan) => plan.id === proposal.plan_id)
        ?.variables?.find((item) => item.measurement.id === id)?.measurement ??
      cards.find((item) => item.id === id);
    return (
      <ResearchElement
        key={id}
        researchId={study.server.id}
        reference={
          measurement
            ? {
                kind: "variable",
                measurement: { id, sha256: measurement.sha256 },
              }
            : null
        }
        label={variableName(id)}
        onOpen={
          onInspectVariable
            ? () => inspect(() => onInspectVariable(id))
            : undefined
        }
      />
    );
  };
  const renderProposal = (proposal: Proposal) => (
    <article
      className="research-suggestion"
      key={proposal.id}
      aria-label={proposal.kind === "plan" ? "方案建议" : "变量建议"}
    >
      <div className="suggestion-heading">
        <Icon name={proposal.kind === "plan" ? "flask" : "plus"} size={14} />
        <strong>{proposal.kind === "plan" ? "方案建议" : "变量建议"}</strong>
        <div className="suggestion-targets">
          <small>
            {proposal.kind === "plan" ? "修改目标：" : "加入变量背包："}
          </small>
          {proposal.kind === "plan" && proposal.plan_id && (
            <ResearchElement
              researchId={study.server.id}
              reference={{ kind: "plan", plan_id: proposal.plan_id }}
              label={
                study.server.plans.find((plan) => plan.id === proposal.plan_id)
                  ?.title ?? proposal.plan_id
              }
              onOpen={
                onInspectPlan
                  ? () => inspect(() => onInspectPlan(proposal.plan_id!))
                  : undefined
              }
            />
          )}
          {associatedVariables(proposal).map(variableElement)}
        </div>
        <span>
          {" "}
          ·{" "}
          {
            {
              pending: "待选择",
              adopted: "已采用",
              dismissed: "已略过",
              outdated: "已过时，请重新提出建议",
            }[proposal.status]
          }
        </span>
      </div>
      <p className="suggestion-rationale">{proposal.rationale}</p>
      {proposal.kind !== "measurements" && (
        <ul>
          {(proposal.updates ?? []).map((update, index) => (
            <li key={index}>
              {choiceLabel(update.field)}
              {"variable_id" in update
                ? ` · ${variableName(update.variable_id)}`
                : ""}
              ：{readableValue(update.value)}
            </li>
          ))}
        </ul>
      )}
      <div className="suggestion-actions">
        {proposal.status === "pending" && (
          <>
            <button
              disabled={disabled}
              onClick={() => void resolve(proposal, "adopt")}
            >
              <Icon name="check" size={13} />
              采用建议
            </button>
          </>
        )}
        {(proposal.status === "pending" || proposal.status === "outdated") && (
          <button
            disabled={disabled}
            onClick={() => void resolve(proposal, "dismiss")}
          >
            <Icon name="close" size={13} />
            略过建议
          </button>
        )}
      </div>
    </article>
  );
  const disabled = busy || !!retry.current;
  const targetOptions: TargetOption[] = [
    ...(study.server.materials ?? []).map((material) => ({
      kind: "material" as const,
      id: material.id,
      label: `材料 · ${material.name}`,
    })),
    ...study.server.plans.map((plan) => ({
      kind: "plan" as const,
      id: plan.id,
      label: `方案 · ${plan.title}`,
    })),
    ...(study.server.trial
      ? [
          {
            kind: "trial" as const,
            id: study.server.trial.id,
            label: "当前试验",
          },
        ]
      : []),
  ];
  const renderRequirement = (requirement: Requirement) => (
    <RequirementEditor
      key={requirement.id}
      researchId={study.server.id}
      requirement={requirement}
      draft={
        requirementDrafts[requirement.id] ?? {
          text: requirement.text,
          targets: requirement.targets,
          base: requirement,
        }
      }
      setDraft={(draft) =>
        setRequirementDrafts((current) => ({
          ...current,
          [requirement.id]: draft,
        }))
      }
      busy={disabled}
      options={targetOptions}
      save={save}
      remove={remove}
    />
  );
  if (!open) return null;
  const content = (
    <section className="research-choices" aria-label="研究目标、指导与建议">
      <section className="research-goal" aria-label="研究目标">
        <header>
          <strong>研究目标</strong>
          {study.server.goal_origin && (
            <small>{originLabel(study.server.goal_origin)}</small>
          )}
        </header>
        {goalEditing ? (
          <>
            <textarea
              aria-label="当前研究目标"
              value={goalDraft.text}
              disabled={disabled}
              onChange={(event) =>
                setGoalDraft({ ...goalDraft, text: event.target.value })
              }
            />
            {goalDraft.baseText !== study.server.question && (
              <p role="status">
                目标已有更新，当前编辑仍保留。
                <span>当前保存：{study.server.question}</span>
                <button
                  disabled={disabled}
                  onClick={() =>
                    setGoalDraft({
                      text: study.server.question,
                      baseText: study.server.question,
                      version: study.server.version,
                    })
                  }
                >
                  载入已保存目标
                </button>
              </p>
            )}
            <button
              disabled={
                disabled ||
                !goalDraft.text.trim() ||
                goalDraft.text === study.server.question
              }
              onClick={() => void saveGoal()}
            >
              保存目标
            </button>
            <button disabled={disabled} onClick={() => setGoalEditing(false)}>
              收起编辑
            </button>
          </>
        ) : (
          <>
            <p>{study.server.question || "尚未设置"}</p>
            <button disabled={disabled} onClick={() => setGoalEditing(true)}>
              修改目标
            </button>
          </>
        )}
      </section>
      <section className="research-suggestions" aria-label="助手建议">
        <header className="research-suggestions-heading">
          <strong>
            助手建议 ·{" "}
            {proposals.value?.filter(
              (proposal) => proposal.status === "pending",
            ).length ?? 0}{" "}
            待选
          </strong>
          <button
            aria-label="刷新建议与研究选择"
            title="刷新建议与研究选择"
            disabled={busy}
            onClick={() => {
              void study
                .refresh()
                .then(proposals.retry)
                .catch((cause: Error) => setError(cause.message));
            }}
          >
            <Icon name="loader" size={13} />
          </button>
        </header>
        {proposals.error && (
          <p role="alert">
            {proposals.error}
            <button onClick={proposals.retry}>重试读取建议</button>
          </p>
        )}
        {!proposals.value && !proposals.error && <p role="status">读取建议…</p>}
        {proposals.value
          ?.filter((proposal) => proposal.status === "pending")
          .map(renderProposal)}
        {proposals.value &&
          !proposals.value.some(
            (proposal) => proposal.status === "pending",
          ) && <p>暂无待选建议。</p>}
        {adopted && (
          <p role="status" className="suggestion-adopted">
            已采用建议 ·{" "}
            {adopted.kind === "plan"
              ? (study.server.plans.find((plan) => plan.id === adopted.plan_id)
                  ?.title ?? adopted.plan_id)
              : "变量背包"}
            ：
            {adopted.kind === "plan"
              ? (adopted.updates ?? [])
                  .map(
                    (update) =>
                      `${choiceLabel(update.field)}${"variable_id" in update ? ` · ${variableName(update.variable_id)}` : ""}：${readableValue(update.value)}`,
                  )
                  .join("；")
              : (adopted.measurements ?? [])
                  .map((item) => variableName(item.id))
                  .join("、")}
          </p>
        )}
        {!!proposals.value?.some(
          (proposal) => proposal.status !== "pending",
        ) && (
          <details>
            <summary>
              以往建议 ·{" "}
              {
                proposals.value.filter(
                  (proposal) => proposal.status !== "pending",
                ).length
              }
            </summary>
            {proposals.value
              .filter((proposal) => proposal.status !== "pending")
              .map(renderProposal)}
          </details>
        )}
      </section>
      <details className="research-requirements">
        <summary>
          专业指导 ·{" "}
          {study.server.requirements?.filter((item) => item.status === "active")
            .length ?? 0}
        </summary>
        <ul>
          {study.server.requirements
            ?.filter((item) => item.status === "active")
            .map(renderRequirement)}
        </ul>
        {study.server.requirements?.some(
          (item) => item.status === "withdrawn",
        ) && (
          <details>
            <summary>已撤回的指导</summary>
            <ul>
              {study.server.requirements
                .filter((item) => item.status === "withdrawn")
                .map(renderRequirement)}
            </ul>
          </details>
        )}
        <textarea
          aria-label="新增专业指导"
          value={text}
          onChange={(event) => setText(event.target.value)}
          disabled={disabled}
        />
        <TargetPicker
          value={targets}
          options={targetOptions}
          onChange={setTargets}
          busy={disabled}
        />
        <button
          disabled={disabled || !text.trim()}
          onClick={() => void save(null, null, text, targets)}
        >
          添加指导
        </button>
      </details>
      {error && (
        <p role="alert">
          {error}
          {retry.current && (
            <button
              disabled={busy}
              onClick={() => {
                if (retry.current) void retry.current();
              }}
            >
              重试原操作
            </button>
          )}
        </p>
      )}
    </section>
  );
  return onClose ? (
    <Modal
      title="研究目标、指导与建议"
      close={onClose}
      layout="reading"
      className="research-choices-modal"
    >
      {content}
    </Modal>
  ) : (
    content
  );
}
