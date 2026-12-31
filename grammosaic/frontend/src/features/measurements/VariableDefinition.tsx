import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { interpretationMeaningLabels } from "../samples/MeasurementInterpretation";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { databaseName, materialScopeText } from "../../shared/materials";
import { useObjectRead } from "../../shared/useObjectRead";
import { httpAdapter } from "../../shared/data";
import type { CardRef } from "../../shared/contracts";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { MarkdownReading } from "../../shared/MarkdownReading";

export type DefinitionSource = {
  document_id: string;
  identity?: string | null;
  page?: number;
  release: string;
};
const object = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
const asText = (value: unknown): string =>
  value === null || value === undefined
    ? "—"
    : Array.isArray(value)
      ? value.map(asText).join("; ")
      : typeof value === "object"
        ? Object.entries(object(value))
            .map(([key, item]) => `${key}: ${asText(item)}`)
            .join("; ")
        : String(value);
const recordUnitNames: Record<string, string> = {
  language: "语言",
  original_language_record: "来源语言记录",
  society: "社会",
  original_society_record: "来源社会记录",
  external_record: "外部资料记录",
};
const scaleNames: Record<string, string> = {
  nominal: "无序类别", ordinal: "有序类别", categorical: "分类",
  continuous: "连续量", binary: "二分类", count: "计数",
};
export function DefinitionFacts({recordUnit, valueUnit, sourceScale}: {
  recordUnit?: string; valueUnit?: string | null; sourceScale?: string | null;
}) {
  if (recordUnit == null && valueUnit == null && sourceScale == null) return null;
  return (
    <dl className="variable-definition-facts">
      {recordUnit != null && (
        <div>
          <dt>记录单位</dt>
          <dd>{recordUnitNames[asText(recordUnit)] ?? asText(recordUnit)}</dd>
        </div>
      )}
      {valueUnit != null && (
        <div>
          <dt>取值单位</dt>
          <dd>{asText(valueUnit)}</dd>
        </div>
      )}
      {sourceScale != null && (
        <div>
          <dt>来源尺度</dt>
          <dd>{scaleNames[sourceScale] ?? sourceScale}</dd>
        </div>
      )}
    </dl>
  );
}

export function CodeTable({codes}: {
  codes: { id: unknown; name?: string | null; description?: string | null }[];
}) {
  return (
    <table className="variable-codes">
      <thead>
        <tr>
          <th scope="col">原始代码</th>
          <th scope="col">含义</th>
        </tr>
      </thead>
      <tbody>
        {codes.map(({ id, name, description }, index) => (
          <tr key={index}>
            <td>
              <code>{asText(id)}</code>
            </td>
            <td>
              {asText(name ?? description)}
              {name != null && description != null && description !== name && (
                <p className="code-description">{asText(description)}</p>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

type Reading = "definition" | "codes" | "sources" | "assessment" | "comparison";
type CardReading = components["schemas"]["SourceMeasurementReading"] &
  Pick<components["schemas"]["MeasurementReading"], "material" | "scope_labels">;

const sourceBasis = new Map([
  ["Meaning stated by source category", "依据原资料中的类别说明"],
  ["Explicit source declaration", "原资料已明确说明"],
  ["Source declarations disagree", "原资料中的说明不一致"],
  ["Numeric category with explicit unit and measurement definition", "原资料给出了数值的单位和测量定义"],
  ["Category meaning is not established by a bare code", "仅凭编号无法确定含义"],
  ["Repeated source code has inconsistent category declarations", "同一编码在原资料中的说明不一致"],
]);

function SourceRules({ rules, codes }: {
  rules: components["schemas"]["CategoryInterpretation-Output"][];
  codes: { id: unknown }[];
}) {
  const first = rules[0];
  const sameReading = rules.length > 1 && rules.length === codes.length &&
    rules.every((rule, index) => JSON.stringify(rule.code) === JSON.stringify(codes[index].id)
      && rule.semantic === first.semantic && rule.support === first.support
      && rule.basis === first.basis
      && !rule.known_information && !rule.unresolved_information);
  if (sameReading) return (
    <p>原表的 {rules.length} 个编码均归为“{interpretationMeaningLabels[first.semantic]}”
      （{sourceBasis.get(first.basis) ?? first.basis}）。</p>
  );
  return rules.map((rule, index) => (
    <p key={index}>
      <code>{asText(rule.code)}</code>　{interpretationMeaningLabels[rule.semantic]}
      （{sourceBasis.get(rule.basis) ?? rule.basis}）
    </p>
  ));
}

function SavedScope({ material, codes, title, scopeLabels }: {
  material: components["schemas"]["Material"];
  codes: { id: unknown; name?: string | null }[];
  title: string;
  scopeLabels?: CardReading["scope_labels"];
}) {
  const labels = new Map(codes.map(c => [JSON.stringify(c.id), c.name]));
  const scope = materialScopeText(material, {
    scope_labels: scopeLabels,
    included_labels: (material.included_codes ?? []).map(code => labels.get(JSON.stringify(code)) ?? null),
  }) + (codes.length && material.included_codes == null ? "，未限定类别" : "");
  const label = material.name === title ? "当时的材料范围" : "当时的材料　" + material.name;
  if (scope.length > 84) return (
    <details className="saved-material-scope">
      <summary>{label}　查看范围与类别</summary>{scope}
    </details>
  );
  return <p className="saved-material-scope"><strong>{label}</strong>　{scope}</p>;
}
const sourceRoleLabels: Record<string, string> = {
  definition: "定义",
  coding: "编码判据",
  explanation: "说明",
  example: "示例",
  references: "参考资料",
  comment: "来源备注",
  metadata: "资料信息",
};

type PublicationCounts = {
  collection?: string;
  total: number;
  with_value: number;
  only_missing: number;
  unrecorded: number;
};

type Directory = Record<string, unknown> & { source_coverage?: PublicationCounts[] };

function SourceCoverage({ rows }: { rows: PublicationCounts[] }) {
  const counts = rows.map(row => {
    const unit = row.collection ? "个社会" : "种语言";
    const name = row.collection?.replace(/^dplace-dataset-/, "").toUpperCase();
    return (
      <div key={row.collection ?? "languages"} className="source-coverage-row">
        {name && <span>{name}</span>}
        <span><strong>{row.with_value.toLocaleString("zh-CN")}</strong> / {row.total.toLocaleString("zh-CN")} {unit}有值</span>
        {row.total > 0 && (
          <span className="source-coverage-strip" aria-hidden="true">
            <span style={{ width: `${100 * row.with_value / row.total}%` }} />
            <span style={{ width: `${100 * row.only_missing / row.total}%` }} />
          </span>
        )}
        {row.only_missing > 0 && <span>{row.only_missing.toLocaleString("zh-CN")} {unit}只记录了缺失值</span>}
        {row.unrecorded > 0 && <span>{row.unrecorded.toLocaleString("zh-CN")} {unit}无记录</span>}
      </div>
    );
  });
  return (
    <section className="source-coverage" aria-label="来源覆盖">
      {rows.length === 1 ? <><span>来源覆盖</span>{counts}</> : (
        <details>
          <summary>来源覆盖按 {rows.length} 个社会名录分别统计</summary>
          {counts}
        </details>
      )}
    </section>
  );
}

function ChapterDefinition({ id, section, open }: {
  id: string; section: Record<string, unknown>; open: () => void;
}) {
  const query = new URLSearchParams({ section_id: String(section.section_id) });
  const url = `/measurements/${encodeURIComponent(id)}/source?${query}`;
  const read = useObjectRead(url, signal => request<Record<string, unknown>>(url, { signal }));
  const text = object(read.value?.section).text;
  const paragraph = typeof text === "string"
    ? text.split(/\n\s*\n/).find(p => p.trim() && !/^[#>|!]/.test(p.trim())) : "";
  return <>
    <button type="button" className="text-button" onClick={open}>
      原章　{Array.isArray(section.heading_path) ? section.heading_path.join(" › ") : "编码说明"}
    </button>
    {!read.value && <ReadFeedback label="原章定义" {...read} />}
    {paragraph && <MarkdownReading text={paragraph} />}
  </>;
}

function SourceDocument({
  measurementId,
  document,
  sections,
  links,
  initialSection,
}: {
  initialSection?: string;
  measurementId: string;
  document: Record<string, unknown>;
  sections: Record<string, unknown>[];
  links: Record<string, unknown>[];
}) {
  const [selection, setSelection] = useState(initialSection ?? "");
  const [content, setContent] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const cached = content[selection];
  useEffect(() => {
    if (!selection || cached !== undefined) return;
    const controller = new AbortController();
    setError("");
    const query = new URLSearchParams(
      selection === "document"
        ? { document_id: String(document.document_id) }
        : { section_id: selection },
    );
    request<Record<string, unknown>>(
      `/measurements/${encodeURIComponent(measurementId)}/source?${query}`,
      { signal: controller.signal },
    )
      .then((value) => {
        if (!controller.signal.aborted) {
          const body = object(value.section ?? value.document);
          setContent((previous) => ({
            ...previous,
            [selection]: asText(body.text),
          }));
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(cause.message);
      });
    return () => controller.abort();
  }, [selection, cached, measurementId, document.document_id]);
  return (
    <section>
      <h3>{asText(document.title)}</h3>
      <select
        aria-label={`${asText(document.title)}：阅读内容`}
        value={selection}
        onChange={(event) => setSelection(event.target.value)}
      >
        <option value="">选择章节</option>
        {sections.map((section) => (
          <option
            key={String(section.section_id)}
            value={String(section.section_id)}
          >
            {Array.isArray(section.heading_path) && section.heading_path.length
              ? section.heading_path.join(" › ")
              : "正文"}
            {sourceRoleLabels[String(section.content_role)]
              ? `（${sourceRoleLabels[String(section.content_role)]}）`
              : ""}
            {links.some(
              (link) =>
                link.section_id === section.section_id &&
                link.scope === "chapter",
            )
              ? "（章内共享）"
              : ""}
          </option>
        ))}
        <option value="document">完整原文</option>
      </select>
      {error && <p role="alert">{error}</p>}
      {selection && cached === undefined && !error && (
        <p role="status">正在读取…</p>
      )}
      {cached !== undefined && <MarkdownReading text={cached} />}
    </section>
  );
}

export function Card({
  reference,
  position,
  savePosition,
  materialReading,
  openSource,
  sourcePreview,
  closeSource,
  relatedContent,
  sourceContent,
  comparisonContent,
  heading,
  assessmentAction,
  materialAction,
  exploreSaved,
  assessmentContent,
  definitionOverview,
}: {
  reference: CardRef;
  position: number;
  savePosition: (value: number) => void;
  initialValue?: Record<string, unknown>;
  materialReading?: { research: string; id: string; revision?: string; digest?: string | null };
  openSource?: (source: DefinitionSource) => void;
  sourcePreview?: ReactNode;
  closeSource?: () => void;
  relatedContent?: ReactNode;
  sourceContent?: ReactNode;
  comparisonContent?: (active: boolean) => ReactNode;
  heading?: ReactNode;
  assessmentAction?: ReactNode;
  materialAction?: ReactNode;
  exploreSaved?: (material: components["schemas"]["Material"]) => void;
  assessmentContent?: ReactNode;
  definitionOverview?: { recordUnit?: string };
}) {
  const reading = useRef<HTMLDivElement>(null);
  const [chapterTarget, setChapterTarget] = useState<{ identity: string; section: string }>();
  const sourceTrigger = useRef<HTMLButtonElement>(null);
  const sourceBack = useRef<HTMLButtonElement>(null);
  const identity = `${reference.id}:${reference.sha256}:${materialReading?.research ?? ""}:${materialReading?.id ?? ""}:${materialReading?.digest ?? materialReading?.revision ?? ""}`;
  const [loaded, setLoaded] = useState<{
    identity: string;
    value: CardReading;
  }>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState(true);
  const readingRequest = useRef(false);
  const requestIdentity = useRef("");
  const [tab, setTab] = useState<Reading>("definition");
  const [visitedComparison, setVisitedComparison] = useState(false);
  const showTab = (next: Reading) => {
    if (next === "comparison") setVisitedComparison(true);
    setTab(next);
  };
  const tabsId = useId();
  const positions = useRef(new Map<string, number>());
  useEffect(() => {
    const controller = new AbortController();
    if (requestIdentity.current !== identity) setError("");
    requestIdentity.current = identity;
    setPending(true);
    readingRequest.current = true;
    const signal = AbortSignal.any([
      controller.signal,
      AbortSignal.timeout(30000),
    ]);
    const reading: Promise<CardReading> = materialReading
      ? request<components["schemas"]["MeasurementReading"]>(
          `/researches/${encodeURIComponent(materialReading.research)}/materials/${encodeURIComponent(materialReading.id)}/interpretation` +
            (materialReading.digest ? "?adoption_digest=" + encodeURIComponent(materialReading.digest) : ""),
          { signal },
        )
      : httpAdapter.measurement(reference, signal);
    reading
      .then((value) => {
        if (value.measurement.id !== reference.id)
          throw new Error("材料定义与当前测量身份不一致。");
        if (materialReading?.digest && (value.material?.id !== materialReading.id ||
            value.material.adoption?.digest !== materialReading.digest))
          throw new Error("无法确认当时保存的材料版本。");
        if (!controller.signal.aborted) {
          setError("");
          setLoaded({ identity, value });
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(cause.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          readingRequest.current = false;
          setPending(false);
        }
      });
    return () => {
      controller.abort();
      readingRequest.current = false;
    };
  }, [identity, attempt]);
  const value = loaded?.identity === identity ? loaded.value : undefined;
  const measurement = value?.measurement;
  const binding = measurement?.bindings?.find(b =>
    b.source.source === reference.database && b.table === "observations" &&
    `${b.source.source}:${b.selector?.variable_id}` === reference.id,
  );
  // A public directory carries counts and section headings. Full texts are read separately.
  const needDirectory = !!measurement?.bindings?.length &&
    (!!binding || tab === "sources" || (tab === "definition" && !measurement.definition));
  const directory = useObjectRead(value ? identity : null, async signal => {
    const result = await request<Directory>(
      `/measurements/${encodeURIComponent(reference.id)}/source`, { signal },
    );
    const from = object(result.source);
    if (binding && (from.database !== reference.database || from.version !== binding.source.version))
      throw new Error("来源版本与这份材料不同，无法用当前目录核对。");
    return result;
  }, undefined, { enabled: needDirectory, reuseCompleted: true });
  const showingSource = !!value && !!sourcePreview;
  useLayoutEffect(() => {
    if (value && reading.current)
      reading.current.scrollTop =
        positions.current.get(`${identity}:${tab}`) ??
        (tab === "definition" ? position : 0);
  }, [value, identity, tab, sourcePreview]);
  useLayoutEffect(() => {
    if (showingSource) sourceBack.current?.focus({ preventScroll: true });
    else {
      sourceTrigger.current?.focus({ preventScroll: true });
      sourceTrigger.current = null;
    }
  }, [showingSource]);
  if (!value)
    return (
      <ReadFeedback
        label="变量定义"
        error={error}
        pending={pending}
        retry={() => {
          if (readingRequest.current) return;
          readingRequest.current = true;
          setPending(true);
          setAttempt((n) => n + 1);
        }}
      />
    );
  const original: Directory = directory.value ?? {};
  const definitionValue = value.measurement;
  const source = object(original.source);
  const variable = object(original.variable);
  const dataset = object(original.dataset);
  const sources = (Array.isArray(original.sources) ? original.sources : []).map(
    object,
  );
  const documents = (
    Array.isArray(original.documents) ? original.documents : []
  ).map(object);
  const collections = Array.isArray(original.society_collections)
    ? original.society_collections
    : [];
  const codes = (definitionValue.value_domain.categories ?? []).map(
    (category) => ({
      id: category.code,
      name: category.label,
      description: category.description,
    }),
  );
  const sections = Array.isArray(original.sections) ? original.sections.map(object) : [];
  const links = Array.isArray(original.links) ? original.links.map(object) : [];
  const linked = sections.filter(section => links.some(link => link.section_id === section.section_id));
  const specific = linked.filter(section => links.some(link =>
    link.section_id === section.section_id && link.scope !== "chapter"));
  const definitionSection = specific.find(s => s.content_role === "definition") ??
    specific.find(s => s.content_role === "coding") ??
    linked.find(s => s.content_role === "definition") ?? linked.find(s => s.content_role === "coding");
  const definition = definitionValue.definition;
  const originalText = definition ? asText(definition) : "";
  const leadingHeading = /^#{1,6}[ \t]+([^\r\n]+)\r?\n/.exec(originalText);
  const definitionText =
    leadingHeading?.[1].trim() === reference.name
      ? originalText.slice(leadingHeading[0].length).trimStart() || originalText
      : originalText;
  const coverage = binding ? original.source_coverage : undefined;
  const unit = definitionValue.observation_unit ?? definitionOverview?.recordUnit;
  const coveredUnit = coverage?.length === 1 && (coverage[0].collection ? "society" : "language");
  const recordUnit = unit === coveredUnit ? undefined : unit;
  const codingReference = binding ? object(original.coding_reference) : {};
  const unitText = definitionValue.value_domain.unit;
  const valueUnit = binding?.source.source === "dplace" && unitText === "(blank)" ? null : unitText;
  const sourceScale = definitionValue.value_domain.declared_scale;
  const scale = scaleNames[asText(sourceScale)] ?? asText(sourceScale);
  const expertInterpretations = (value.interpretations ?? []).filter(
    (item) => item.author !== "deterministic-source-reader" && item.author !== "explicit-measurement-derivation",
  );
  const sourceInterpretations = (value.interpretations ?? []).filter(
    (item) => item.author === "deterministic-source-reader",
  );
  const derivedRules = (value.interpretations ?? [])
    .filter(item => item.author === "explicit-measurement-derivation")
    .flatMap(item => item.category_rules ?? []);
  const tabs: [Reading, string][] = [
    ["definition", "定义"],
    ["codes", "编码"],
    ["sources", "来源"],
    ...(comparisonContent ? [["comparison", "加工前后"] as [Reading, string]] : []),
    ...(assessmentContent !== undefined
      ? [["assessment", "概念评估"] as [Reading, string]]
      : []),
  ];
  return (
    <section
      className="variable-reading"
      aria-label={`${reference.name}原定义`}
    >
      <div className="variable-reading-content" hidden={showingSource}>
        <header className="variable-reading-heading">
          {heading !== undefined ? (
            <div className="variable-reading-identity">{heading}</div>
          ) : (
            <div>
              <p className="variable-reading-identity">
                <span>{databaseName(reference.database)}</span>
                <code>{reference.id.split(":").pop()}</code>
              </p>
              <h1>{reference.name}</h1>
            </div>
          )}
          {value.publication && openSource && (
            <button type="button" className="publication-link"
              title={String(value.publication.chapter.title ?? "查看发表原文")}
              onClick={(event) => {
                sourceTrigger.current = event.currentTarget;
                const location = value.publication!;
                openSource({
                  document_id: location.document_id,
                  release: location.release,
                  identity: location.unit_id,
                });
              }}
            >
              查看原文
            </button>
          )}
          {materialAction}
          {materialReading?.digest && value.material && exploreSaved && (
            <button type="button" className="publication-link"
              title="固定本版材料，已打开时接着看" onClick={() => exploreSaved(value.material!)}>探索这个版本</button>
          )}
          {assessmentAction}
        </header>
        <div
          className="variable-reading-tabs"
          role="tablist"
          aria-label="原定义读法"
        >
          {tabs.map(([key, name], index) => (
            <button
              key={key}
              type="button"
              id={`${tabsId}-${key}`}
              role="tab"
              aria-selected={tab === key}
              aria-controls={`${tabsId}-body`}
              tabIndex={tab === key ? 0 : -1}
              data-reading={key}
              onClick={() => showTab(key)}
              onKeyDown={(event) => {
                const step =
                  event.key === "ArrowRight"
                    ? 1
                    : event.key === "ArrowLeft"
                      ? -1
                      : 0;
                if (!step && event.key !== "Home" && event.key !== "End")
                  return;
                event.preventDefault();
                const next =
                  event.key === "Home"
                    ? 0
                    : event.key === "End"
                      ? tabs.length - 1
                      : (index + step + tabs.length) % tabs.length;
                showTab(tabs[next][0]);
                document.getElementById(`${tabsId}-${tabs[next][0]}`)?.focus();
              }}
            >
              {name}
              {key === "codes" ? `（${codes.length}）` : ""}
            </button>
          ))}
        </div>
        <div
          className="card-reader"
          role="tabpanel"
          id={`${tabsId}-body`}
          aria-labelledby={`${tabsId}-${tab}`}
          tabIndex={0}
          ref={reading}
          onScroll={(event) => {
            positions.current.set(
              `${identity}:${tab}`,
              event.currentTarget.scrollTop,
            );
            if (tab === "definition")
              savePosition(event.currentTarget.scrollTop);
          }}
        >
          {(tab === "definition" || tab === "codes") && materialReading?.digest && value.material && (
              <SavedScope material={value.material} codes={codes} title={reference.name}
                scopeLabels={value.scope_labels} />
          )}
          {tab === "definition" && (
            <>
              <div
                className="variable-definition-layout"
              >
                <DefinitionFacts recordUnit={recordUnit} valueUnit={valueUnit} sourceScale={sourceScale} />
                {coverage?.length ? <SourceCoverage rows={coverage} /> : null}
                {typeof codingReference.variable_id === "string" && (
                  <p className="variable-coding-reference" title={asText(codingReference.source_note)}>
                    来源注明此项与 {codingReference.variable_id} 的编码相同。两份资料各自覆盖哪些社会，仍需分别核对。
                  </p>
                )}
                {needDirectory && !directory.value && (
                  <ReadFeedback label="来源目录" {...directory} />
                )}
                <article className="variable-definition-text">
                  {definitionText ? <MarkdownReading text={definitionText} /> :
                    definitionSection ? <ChapterDefinition key={String(definitionSection.section_id)} id={reference.id} section={definitionSection}
                      open={() => { setChapterTarget({identity, section:String(definitionSection.section_id)}); setTab("sources"); }} /> :
                    codes.length && (!needDirectory || directory.value) ? (
                      <p>来源未提供单独的定义。可在「编码」中核对各个取值。</p>
                    ) : null}
                  {expertInterpretations.map((interpretation) => (
                    <section
                      className="variable-expert-interpretation"
                      key={interpretation.id}
                    >
                      <h3>
                        {interpretation.research_id ? "本研究解释" : "共享解释"}{" "}
                        · {interpretation.author}
                      </h3>
                      <p>{interpretation.statement}</p>
                      <p>{interpretation.basis}</p>
                      {(interpretation.category_rules ?? []).map(
                        (rule, index) => (
                          <p key={index}>
                            {asText(rule.code)} ·{" "}
                            {interpretationMeaningLabels[rule.semantic]} ·{" "}
                            {rule.basis}
                          </p>
                        ),
                      )}
                    </section>
                  ))}
                </article>
              </div>
              {relatedContent}
            </>
          )}
          {visitedComparison && comparisonContent && (
            <div className="variable-comparison-reading" hidden={tab !== "comparison"}>{comparisonContent(tab === "comparison")}</div>
          )}
          {tab === "assessment" && assessmentContent}
          {tab === "codes" && (
            <>
              {(sourceScale != null || valueUnit != null) && (
                <dl className="variable-reading-facts">
                  {sourceScale != null && (
                    <>
                      <dt>来源尺度</dt>
                      <dd>
                        {scale}
                        {codes.length > 0 && sourceScale !== "ordinal" && (
                          <small>请按编码定义理解各类，显示顺序不表示大小。</small>
                        )}
                      </dd>
                    </>
                  )}
                  {valueUnit != null && (
                    <>
                      <dt>来源单位</dt>
                      <dd>{asText(valueUnit)}</dd>
                    </>
                  )}
                </dl>
              )}
              {codes.length ? <CodeTable codes={codes} /> : <p>来源未声明类别编码。</p>}
              {derivedRules.length > 0 && (
                <section className="variable-source-interpretation">
                  <h3>加工编码解释</h3>
                  {derivedRules.map((rule, index) => (
                    <p key={index}><code>{asText(rule.code)}</code> · {interpretationMeaningLabels[rule.semantic]}</p>
                  ))}
                </section>
              )}
              {sourceInterpretations.some(
                (item) => item.category_rules?.length,
              ) && (
                <section className="variable-source-interpretation">
                  <h3>来源编码解释</h3>
                  {sourceInterpretations.map((item) => (
                    <SourceRules key={item.id} rules={item.category_rules ?? []} codes={codes} />
                  ))}
                </section>
              )}
            </>
          )}
          {tab === "sources" && (
            <>
              {needDirectory && !directory.value && <ReadFeedback label="来源目录" {...directory} />}
              {sourceContent}
              {definitionValue.derivation && (
                <section>
                  <h3>加工来源</h3>
                  <p>
                    {definitionValue.derivation.operation} ·{" "}
                    {definitionValue.derivation.execution_ref}
                  </p>
                  <ul>
                    {definitionValue.derivation.inputs.map((input) => (
                      <li key={input.digest}>{input.id}</li>
                    ))}
                  </ul>
                </section>
              )}

              {sources.length > 0 && (
                <ul className="variable-source-links">
                  {sources.map((source, index) => {
                    const title = asText(
                      source.title ?? source.work_id ?? source.document_id,
                    );
                    const label =
                      title +
                      (source.page != null
                        ? ` · p. ${asText(source.page)}`
                        : "");
                    return (
                      <li key={index}>
                        {openSource &&
                        typeof source.document_id === "string" &&
                        typeof source.release === "string" ? (
                          <button
                            type="button"
                            className="definition-source-link"
                            onClick={(event) => {
                              sourceTrigger.current = event.currentTarget;
                              openSource(source as DefinitionSource);
                            }}
                          >
                            {label}
                          </button>
                        ) : (
                          label
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
              {documents.map((document) => (
                <SourceDocument
                  key={`${identity}:${document.document_id}`}
                  initialSection={chapterTarget?.identity === identity && sections.some(s => s.document_id === document.document_id && s.section_id === chapterTarget.section) ? chapterTarget.section : undefined}
                  measurementId={reference.id}
                  document={document}
                  links={(Array.isArray(original.links)
                    ? original.links
                    : []
                  ).map(object)}
                  sections={(Array.isArray(original.sections)
                    ? original.sections
                    : []
                  )
                    .map(object)
                    .filter(
                      (section) => section.document_id === document.document_id,
                    )}
                />
              ))}
              <dl className="variable-reading-facts">
                <dt>数据源</dt>
                <dd>{databaseName(asText(source.database ?? reference.database))}</dd>
                {source.version != null && (
                  <>
                    <dt>来源版本</dt>
                    <dd>{asText(source.version)}</dd>
                  </>
                )}
                <dt>来源变量</dt>
                <dd>
                  {asText(variable.variable_id ?? variable.id ?? reference.id)}
                </dd>
                {definitionValue.observation_unit != null && (
                  <>
                    <dt>记录单位</dt>
                    <dd>{recordUnitNames[definitionValue.observation_unit] ?? definitionValue.observation_unit}</dd>
                  </>
                )}
                {Object.keys(dataset).length > 0 && (
                  <>
                    <dt>资料集</dt>
                    <dd>
                      {asText(dataset.name ?? dataset.title ?? dataset.id)}
                    </dd>
                  </>
                )}
                {collections.length > 0 && (
                  <>
                    <dt>社会集</dt>
                    <dd>{collections.map(asText).join("; ")}</dd>
                  </>
                )}
              </dl>
            </>
          )}
        </div>
      </div>
      {sourcePreview && (
        <div className="definition-source-preview">
          {closeSource && (
            <button
              type="button"
              className="definition-source-back"
              ref={sourceBack}
              onClick={closeSource}
            >
              返回原定义
            </button>
          )}
          {sourcePreview}
        </div>
      )}
    </section>
  );
}
