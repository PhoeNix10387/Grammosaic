import { useContext, useState } from "react";
import { createPortal } from "react-dom";
import type { components } from "../../shared/api/generated";
import { workspaceApi, type Material } from "../../shared/api/workspace";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { databaseName, materialScopeText, sourceNumber } from "../../shared/materials";
import { Modal } from "../../shared/Modal";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { CodeTable, DefinitionFacts } from "./VariableDefinition";
import { ReplyReading } from "../assistant/ReplyReading";
import "./referenced-definition.css";

type S = components["schemas"];
type Basis = S["VariableDefinitionRequest"];

export function variableLabel(id: string) {
  const label = sourceNumber(id) ?? id;
  return label.length > 36 ? label.slice(0, 20) + "…" + label.slice(-8) : label;
}

export function materialBasis(material: Material, reading?: Record<string, unknown>): Basis {
  const reference = reading?.measurement;
  const definition = reference && typeof reference === "object" &&
    "id" in reference && typeof reference.id === "string" &&
    "digest" in reference && typeof reference.digest === "string"
    ? { id: reference.id, digest: reference.digest } : undefined;
  return { measurement: material.measurement, adoption: material.adoption, definition };
}

// Render only what the lookup verified. The ordinary card may also load
// chapters and coverage by current catalogue id, which could be another edition.
function Definition({ title, reading }: { title: string; reading: S["SourceMeasurementReading"] }) {
  const { measurement } = reading;
  const { value_domain: domain, bindings = [] } = measurement;
  const sources = new Map(bindings.map(({ source }) => {
    const name = databaseName(source.source);
    const full = name + " " + source.version;
    return [full, /^[0-9a-f]{32,}$/i.test(source.version) ? name + " " + source.version.slice(0, 8) : full];
  }));
  const codes = domain.categories?.map(({ code, label, description }) => ({ id: code, name: label, description }));
  const unit = bindings.some(b => b.source.source === "dplace") && domain.unit === "(blank)" ? null : domain.unit;
  return (
    <section className="referenced-definition" aria-label={title}>
      <header>
        <strong>{title}</strong>
        {[...sources].map(([full, label]) => <span key={full} title={full}>{label}</span>)}
      </header>
      <h3>{measurement.name}</h3>
      <DefinitionFacts recordUnit={measurement.observation_unit} valueUnit={unit} sourceScale={domain.declared_scale} />
      {measurement.definition ? <MarkdownReading text={measurement.definition} />
        : <p>这份定义没有单独的说明文字。</p>}
      {measurement.derivation && <p>加工来源　{measurement.derivation.inputs.map(item => variableLabel(item.id)).join("、")}</p>}
      {!!domain.category_order?.length && <p>类别顺序　{domain.category_order.map(String).join("、")}</p>}
      {!!domain.missing_markers?.length && <p>缺失标记　{domain.missing_markers.map(item => item === "" ? "空字符串" : JSON.stringify(item)).join("、")}</p>}
      {!!codes?.length && <CodeTable codes={codes} />}
    </section>
  );
}

function Comparison({ value }: { value: S["VariableDefinitionComparison"] }) {
  const { status, original, current } = value;
  const same = status === "exact";
  return (
    <>
      <p className="definition-verdict" role="status">
        {status === "exact" && "引用的变量卡与现库一致。"}
        {status === "equivalent" && "变量卡版本不同，已核对两版定义一致。"}
        {status === "changed" && "变量定义已变更。请核对引用时的定义与现库定义。"}
        {status === "unverified" && original && current && "现有依据不足，无法确认两版定义是否一致。"}
        {!same && !original && "无法核实引用时的定义。"}
        {!current && "现库中暂时查不到这项定义。"}
      </p>
      <div className="definition-editions">
        {!same && original && <Definition title="引用时的定义" reading={original} />}
        {current && <Definition title={same ? "引用时与现库的定义" : "现库定义"} reading={current} />}
      </div>
    </>
  );
}

export function DefinitionDialog({
  research, basis, material, close,
}: {
  research: string;
  basis: Basis;
  material?: Material;
  close: () => void;
}) {
  const key = JSON.stringify([research, basis]);
  const read = useObjectRead(key, signal => workspaceApi.variableDefinition(research, basis, signal));
  const id = basis.measurement.id;
  const workspace = useContext(ReplyReading);
  const current = read.value?.current_measurement;
  const openCurrent = !read.pending && workspace?.research === research &&
    current?.id === id && read.value?.current && workspace.currentVariable?.(current);
  return createPortal(
    <Modal title={"核对变量定义　" + variableLabel(id)} layout="reading"
      className="research-detail-window definition-window" close={close}
      headingContent={openCurrent && (
        <button type="button" onClick={() => { close(); openCurrent(); }}>打开现库变量卡</button>
      )}>
      {material && <p className="definition-verdict">{material.name}　{materialScopeText(material)}</p>}
      {read.value ? <Comparison value={read.value} /> : <ReadFeedback label="变量定义" {...read} />}
    </Modal>,
    document.body,
  );
}

export function ReferencedDefinition({
  research, basis, label = "查看变量定义", className,
}: {
  research: string;
  basis: Basis;
  label?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={className} aria-haspopup="dialog" onClick={() => setOpen(true)}>{label}</button>
      {open && <DefinitionDialog research={research} basis={basis} close={() => setOpen(false)} />}
    </>
  );
}
