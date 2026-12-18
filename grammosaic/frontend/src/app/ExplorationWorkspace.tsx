import { useState } from "react";
import { SourceExploration } from "../features/samples/SourceExploration";
import { Icon } from "../shared/Icon";
import {
  ResearchElement,
  hasResearchElementDrag,
  readResearchElementsDrop,
} from "../shared/ResearchElement";
import type { CardRef } from "../shared/contracts";
import type { Study } from "../shared/study";
import type { ExplorationReference } from "./explorationPages";
import { bagMaterials, materialLimits, sourceNumber } from "../shared/materials";
import "./exploration-workspace.css";

export function ExplorationWorkspace({
  study,
  cards,
  reference,
  active,
  onChange,
  onProcessing,
  onScope,
  openMaterials,
}: {
  study: Study;
  cards: CardRef[];
  reference: ExplorationReference;
  active: boolean;
  onChange: (reference: ExplorationReference) => void;
  onProcessing: () => void;
  onScope?: () => void;
  openMaterials: () => void;
}) {
  const [toolbar, setToolbar] = useState<HTMLDivElement | null>(null);
  const [error, setError] = useState("");
  const [groupReading, setGroupReading] = useState<ExplorationReference>();
  const ids = reference.query.variables;
  const available = bagMaterials(study.server);
  const pinned = reference.query.input_materials;
  const materialFor = (id: string) =>
    pinned?.find((m) => m.id === id) ??
    study.server.materials.find((m) => m.id === id);
  const sampleSources = new Set(
    (reference.query.sample_variables ?? ids).map(
      (id) => materialFor(id)?.measurement.id.split(":")[0],
    ),
  );
  const mixedLanguageSources =
    sampleSources.has("grambank") &&
    sampleSources.has("wals") &&
    sampleSources.has("dplace");
  const origins = ids.map((id) => {
    const material = materialFor(id);
    if (!material) return "";
    const source = sourceNumber(material.measurement.id);
    return [source, materialLimits(material)].filter(Boolean).join("，");
  });
  const name = (id: string) => materialFor(id)?.name ?? id;
  const changeMaterials = (next: string[]) => {
    if (!next.length) {
      setError("至少保留一份观察材料；关闭页面可结束本次阅读。");
      return;
    }
    setError("");
    if (next.length === ids.length && next.every((id, i) => id === ids[i])) return;
    setGroupReading(undefined);
    const sources = new Set(
      next.map((id) => materialFor(id)?.measurement.id.split(":")[0]),
    );
    const anchor = reference.query.matching_language_source;
    onChange({
      ...reference,
      query: {
        ...reference.query,
        variables: next,
        ...(pinned != null
          ? {
              input_materials: next.flatMap((id) => {
                const material = materialFor(id);
                return material ? [material] : [];
              }),
            }
          : {}),
        society_collection_id: null,
        matching_language_source:
          anchor && sources.has(anchor) && sources.has("dplace")
            ? anchor
            : null,
        sample_variables: null,
        offset: 0,
      },
      object_keys: null,
      coverage: null,
      reading: { view: "distribution" },
    });
  };
  return (
    <div
      className="object-exploration"
      onDragOver={(event) => {
        if (hasResearchElementDrag(event.dataTransfer)) event.preventDefault();
      }}
      onDrop={(event) => {
        const value = readResearchElementsDrop(event.dataTransfer);
        if (!value) return;
        event.preventDefault();
        if (value.researchId !== study.server.id) {
          setError("请取用当前研究的材料。");
          return;
        }
        const materials = value.references.flatMap((ref) =>
          ref.kind === "material" ? [ref.material_id] : [],
        );
        if (
          materials.length !== value.references.length ||
          materials.some((id) => !available.some((m) => m.id === id))
        ) {
          setError("请先将要观察的变量保存到材料架，再拖入这里。");
          return;
        }
        changeMaterials([...new Set([...ids, ...materials])]);
      }}
    >
      <header className="exploration-object-bar" aria-label="当前观察材料">
        <div className="exploration-origin">
          <span>{pinned ? "固定材料版本" : "研究材料"}</span>
          {ids.length > 1 && <span>{ids.length} 项</span>}
          {ids.length === 1 && origins[0] && <span>{origins[0]}</span>}
        </div>
        <h1 className="exploration-object-list" data-count={ids.length}>
          {ids.map((id, index) => (
            <span
              className="exploration-material-chip"
              title={[name(id), origins[index]].filter(Boolean).join("　")}
              data-side={materialFor(id)?.scope.kind}
              key={id}
            >
              <span className="exploration-material-caption">
                {ids.length > 1 && origins[index] && <small>{origins[index]}</small>}
                <ResearchElement
                  researchId={study.server.id}
                  reference={
                    pinned?.find((item) => item.id === id)
                      ? {
                          kind: "exploration",
                          query: {
                            variables: [id],
                            input_materials: [materialFor(id)!],
                            offset: 0,
                            limit: 100,
                          },
                        }
                      : { kind: "material", material_id: id }
                  }
                  label={name(id)}
                />
              </span>
              {ids.length > 1 && (
                <button
                  className="icon-button"
                  aria-label={`从当前观察移出 ${name(id)}`}
                  title="从当前观察移出"
                  onClick={() =>
                    changeMaterials(ids.filter((value) => value !== id))
                  }
                >
                  <Icon name="close" size={14} />
                </button>
              )}
            </span>
          ))}
        </h1>
        <div className="exploration-object-actions">
          <div
            className="exploration-material-operations"
            role="group"
            aria-label="材料操作"
          >
            <button
              className="text-button"
              onClick={onProcessing}
              aria-label="加工"
              title="加工"
            >
              <Icon name="settings" size={15} />加工
            </button>
            {onScope && (
              <button
                className="text-button"
                onClick={onScope}
                aria-label="设置范围"
                title="设置范围"
              >
                <Icon name="filter" size={15} />范围
              </button>
            )}
          </div>
          {mixedLanguageSources && (
            <select
              aria-label="语言—社会配对基准"
              title="语言—社会配对基准"
              value={reference.query.matching_language_source ?? ""}
              onChange={(event) =>
                onChange({
                  ...reference,
                  query: {
                    ...reference.query,
                    matching_language_source: (event.target.value || null) as
                      | "grambank"
                      | "wals"
                      | null,
                  },
                  object_keys: null,
                  coverage: null,
                })
              }
            >
              <option value="">默认（Grambank 优先）</option>
              <option value="grambank">Grambank</option>
              <option value="wals">WALS</option>
            </select>
          )}
        </div>
        <div ref={setToolbar} className="exploration-reading-toolbar" />
      </header>
      {(groupReading || !!reference.query.sample_variables?.length) && (
        <div className="exploration-sample-note">
          {groupReading && <button className="text-button" onClick={() => {
            onChange(groupReading);
            setGroupReading(undefined);
          }}>← 返回整组分布</button>}
          {reference.query.sample_variables?.length ? <>
            <span>共同样本：{reference.query.sample_variables.map(name).join("、")}</span>
            <button className="text-button" onClick={() => onChange({
              kind: "exploration",
              query: { ...reference.query, sample_variables: null, offset: 0 },
              reading: { view: "distribution" },
            })}>改用当前观察材料的共同样本</button>
          </> : <span>当前两项的共同样本</span>}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      <SourceExploration
        study={study}
        cards={cards}
        reference={reference}
        onReferenceChange={onChange}
        onPairReading={next => {
          setGroupReading(reference);
          onChange(next);
        }}
        active={active}
        toolbarTarget={toolbar}
        openMaterials={openMaterials}
      />
    </div>
  );
}
