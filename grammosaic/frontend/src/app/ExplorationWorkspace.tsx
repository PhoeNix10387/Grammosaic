import { useState } from "react";
import { SourceExploration } from "../features/samples/LazyExploration";
import { BrowseMembers } from "../shared/MemberLists";
import { droppedMaterials } from "../features/measurements/droppedMaterials";
import { Icon } from "../shared/Icon";
import {
  ResearchElement,
  hasResearchElementDrag,
  readResearchElementsDrop,
} from "../shared/ResearchElement";
import type { CardRef } from "../shared/contracts";
import type { Study } from "../shared/study";
import { changeExplorationMaterials, type ExplorationReference } from "./explorationPages";
import type { Material } from "../shared/api/workspace";
import { materialExcluded, materialLimits, sourceNumber, type MaterialReadingSummary } from "../shared/materials";
import {pairingMime,type PairingReference} from "./tableInputs";
import {PairingTools} from "./PairingTools";
import "./exploration-workspace.css";

export function ExplorationWorkspace({
  study,
  cards,
  reference,
  active,
  onChange,
  onReusePairing,
  onProcessing,
  onScope,
  openMaterials,
  readings,
}: {
  study: Study;
  cards: CardRef[];
  reference: ExplorationReference;
  active: boolean;
  onReusePairing?: (ref:PairingReference,here:boolean)=>void;
  onChange: (reference: ExplorationReference) => void;
  onProcessing: () => void;
  onScope?: () => void;
  openMaterials: () => void;
  readings?: ReadonlyMap<string, MaterialReadingSummary>;
}) {
  const [toolbar, setToolbar] = useState<HTMLDivElement | null>(null);
  const [error, setError] = useState("");
  const [groupReading, setGroupReading] = useState<ExplorationReference>();
  const ids = reference.query.variables;
  const available = study.server.materials.filter(m => !m.reference_only && !materialExcluded(study.server,m));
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
  const changeMaterials = (next:string[], added:Material[] = []) => {
    if (!next.length) {
      setError("至少保留一份观察材料。关闭页面可结束本次阅读。");
      return;
    }
    setError("");
    try {
      const updated = changeExplorationMaterials(reference,next,study.server.materials,added);
      if (updated === reference) return;
      setGroupReading(undefined);
      onChange(updated);
    } catch (error) {
      setError((error as Error).message);
    }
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
        const table = event.dataTransfer.getData(pairingMime);
        if (table && onReusePairing && value.references.length === 1 &&
            value.references[0].kind === "common_sample" && value.references[0].sample_ref === table) {
          setError("");
          onReusePairing({sample_ref:table},true);
          return;
        }
        try {
          const materials = droppedMaterials(value.references, available, readings);
          changeMaterials([...new Set([...ids, ...materials.map(m => m.id)])],materials);
        } catch (error) {
          setError((error as Error).message);
        }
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
                      : { kind: "material", material_id: id, adoption_digest: materialFor(id)?.adoption?.digest }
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
            {reference.query.member_list_ref ?
              <button className="text-button" type="button" title="取消名单限制，查看这些材料原有范围内的记录"
                onClick={() => {
                  setGroupReading(undefined);
                  onChange({
                    kind:"exploration",
                    query:{...reference.query, member_list_ref:null, offset:0},
                    reading:reference.reading,
                  });
                }}>解除名单</button>
              : <BrowseMembers title="名单" />}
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
          {mixedLanguageSources && !reference.query.pairing_from && (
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
                  site_indices: null, selection_mode: null, common_sample_ref: null, matrix_base: null,
                  missing_pattern: null, missing_scope: null, selection_label: null,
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
      {reference.query.pairing_from && (
        <PairingTools research={study.server.id} available={available} current={ids.flatMap(id=>materialFor(id)??[])}
          reference={reference}
          replace={(old,next)=> changeMaterials(ids.map(id=>id===old?next.id:id),[next])}
          release={next=>{setGroupReading(undefined);setError("");onChange(next)}}
        />
      )}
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
        onReusePairing={onReusePairing ? ref=>onReusePairing(ref,false) : undefined}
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
