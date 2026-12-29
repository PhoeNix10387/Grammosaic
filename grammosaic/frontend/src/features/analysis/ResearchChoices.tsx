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
import {
  type OpenExploration,
  PendingReferenceReading,
} from "../assistant/ReferenceReading";
import type { ResearchObjectReference } from "../../shared/api/workspace";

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
  onExplore,
}: {
  researchId: string;
  reference: GuidanceReference;
  onExplore?: OpenExploration;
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
            retained
            onExplore={onExplore}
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
const targetKindLabel = { material: "材料", analysis: "分析" };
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
  onExplore,
  requirement,
  draft,
  setDraft,
  save,
  remove,
  busy,
  options,
}: {
  researchId: string;
  onExplore?: OpenExploration;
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
          onExplore={onExplore}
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
                  onExplore={onExplore}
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
  onExplore,
  onAdopted,
}: {
  study: Study;
  open?: boolean;
  onClose?: () => void;
  beforeAdopt: () => Promise<void>;
  cards?: CardRef[];
  onInspectVariable?: (id: string) => void;
  onExplore?: OpenExploration;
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
  const variableElement = ({
    id,
    proposal,
  }: {
    id: string;
    proposal: Proposal;
  }) => {
    const measurement =
      proposal.measurements?.find((item) => item.id === id) ??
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
      aria-label="变量建议"
    >
      <div className="suggestion-heading">
        <Icon name="plus" size={14} />
        <strong>变量建议</strong>
        <div className="suggestion-targets">
          <small>加入变量背包</small>
          {proposal.measurements?.map(({id}) => variableElement({id,proposal}))}
        </div>
        <span>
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
      label: `材料　${material.name}`,
    })),
    ...(study.server.analyses ?? []).map((analysis) => ({
      kind: "analysis" as const,
      id: analysis.id,
      label: `分析　${analysis.title}`,
    })),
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
      onExplore={onExplore && ((reference) => inspect(() => onExplore(reference)))}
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
            已加入变量背包　{adopted.measurements?.map(({id}) => variableName(id)).join("、")}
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
