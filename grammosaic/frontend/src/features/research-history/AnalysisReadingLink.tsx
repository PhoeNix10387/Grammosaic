import { Icon } from "../../shared/Icon";
import { codePart, codeTarget } from "../evidence/codeLocator";
import {
  sameFile,
  type Analysis,
  type AnalysisReading,
  type Visit,
} from "./inquiryLayout";

/** Open only the saved producer and file. A matching name in another run
 * does not make an unavailable citation usable. */
export function AnalysisReadingLink({
  analysis,
  reading,
  visit,
  compact,
  role,
  purpose,
}: {
  analysis: Analysis;
  reading: AnalysisReading;
  visit: Visit;
  compact?: boolean;
  role?: string;
  purpose?: string;
}) {
  const figure = analysis.figures?.find((item) => sameFile(item, reading));
  const part = codePart(reading);
  const name = figure?.title || reading.artifact_name;
  if (!figure && !analysis.tables.some((item) => sameFile(item, reading))) {
    const noun = reading.artifact_name.endsWith(".view.json") ? "图" : "表";
    return (
      <span className="inquiry-unavailable">
        原{noun}暂不可用（{name}）
      </span>
    );
  }
  const title = [name, part, purpose].filter(Boolean).join("　");
  const action = role ?? (figure ? "打开原图" : "打开原表");
  const explain = compact && role && purpose;
  return (
    <button
      className={explain ? "graph-table with-purpose" : compact ? "graph-table" : undefined}
      type="button"
      title={title}
      data-evidence={JSON.stringify(reading)}
      onClick={() => visit(codeTarget(reading), title)}
    >
      <Icon name={figure ? "chart" : "table"} size={14} />
      {explain ? <>
        <span className="graph-table-role">{role}</span>
        <span className="graph-table-purpose">{purpose === role ? name : purpose}</span>
        {part && <small>{part}</small>}
      </> : [action, (!compact || (role && !part)) && name, part].filter(Boolean).join("　")}
      {compact && <Icon name="chevron-right" size={13} />}
    </button>
  );
}
