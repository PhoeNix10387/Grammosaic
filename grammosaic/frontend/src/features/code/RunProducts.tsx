import type { CodeArtifact, CodeRunSummary } from "../../shared/api/code";
import type { components } from "../../shared/api/generated";
import { Icon } from "../../shared/Icon";
import { TraceButton } from "../evidence/EvidenceReader";
import { isTable, outputLinks, outputRoles, published } from "./runOutputs";
import "./run-products.css";

type LinkedRun = components["schemas"]["SampleRun"];

/** Use the recorded output links only. A file mounted in a run need not
 * have been used for every table or chart that run produced. */
export function RunProducts({
  run,
  runs,
  linked,
  onOpen,
}: {
  run: CodeRunSummary;
  runs: CodeRunSummary[];
  linked?: LinkedRun;
  onOpen: (name: string) => void;
}) {
  if (!published(run)) return null;
  const files = run.artifacts ?? [];
  const products = files.filter(
    (file) =>
      !file.view_error &&
      file.size !== 0 &&
      (isTable(file) ||
        file.view ||
        file.science ||
        file.media_type.startsWith("image/") ||
        file.name.endsWith(".measurement.json")),
  );
  if (!products.length)
    return files.length ? (
      <small>可在运行记录中查看或下载 {files.length} 个计算文件。</small>
    ) : null;
  const outputs = new Set([
    ...outputLinks(run).map((use) => use.output),
    ...[
      ...(linked?.inputs ?? []),
      ...(linked?.materials ?? []),
      ...(linked?.originals ?? []),
    ].flatMap((source) => source.outputs?.map((use) => use.name) ?? []),
  ]);
  const role = outputRoles(run, runs);
  const link = (file: CodeArtifact) => {
    const title = file.view?.title || file.science?.title;
    const repeated =
      title &&
      products.some(
        (item) =>
          item !== file && (item.view?.title || item.science?.title) === title,
      );
    const label = role(file);
    return (
      <button type="button" key={file.name} onClick={() => onOpen(file.name)}>
        <Icon
          name={
            file.view || file.media_type.startsWith("image/")
              ? "chart"
              : "table"
          }
          size={15}
        />
        <span>
          {title || file.name}
          {repeated && "（" + file.name + "）"}
        </span>
        <small>
          {label === "数表" && outputs.has(file.name) ? "结果表" : label}
        </small>
      </button>
    );
  };
  const originals = new Map(
    (linked?.originals ?? [])
      .filter((item) =>
        item.outputs?.some((use) =>
          products.some((file) => file.name === use.name),
        ),
      )
      .map((item) => [JSON.stringify(item.target), item]),
  );
  const additional = products.filter(
    (file) => isTable(file) && !outputs.has(file.name) && role(file) === "数表",
  );
  const compact = additional.length > 5 && products.length > additional.length;
  return (
    <div className="run-products">
      {[...originals].map(([id, input]) => (
        <TraceButton
          key={id}
          research={run.research_id}
          label={
            (input.target.kind === "upload" ? "上传原件　" : "编码表　") +
            input.title
          }
          target={input.target}
        />
      ))}
      {products
        .filter((file) => !compact || !additional.includes(file))
        .map(link)}
      {compact && (
        <details>
          <summary>其他数表（{additional.length}）</summary>
          <div className="run-products">{additional.map(link)}</div>
        </details>
      )}
    </div>
  );
}
