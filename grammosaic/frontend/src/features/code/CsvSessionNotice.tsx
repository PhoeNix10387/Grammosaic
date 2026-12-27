import { createContext, useContext } from "react";
import type { CodeArtifact, CodeRunSummary } from "../../shared/api/code";
import "./csv-source-download.css";

// Reply links and result readers know the source path but may not hold the file.
export const ArtifactRuns = createContext<readonly CodeRunSummary[]>([]);

type Source =
  | { file: CodeArtifact }
  | { files: Record<string, CodeArtifact> }
  | { research: string; run: string; name: string; inline?: boolean };

function hasSessionLinks(file?: CodeArtifact) {
  return file && /\.csv$/i.test(file.name) && (file.session_link_count ?? 0) > 0;
}

export function CsvSessionNotice(props: Source) {
  const runs = useContext(ArtifactRuns);
  let label = "表";
  if ("files" in props) {
    label = Object.keys(props.files).filter(key => hasSessionLinks(props.files[key])).join("和");
    if (!label) return null;
  } else {
    const file = "file" in props
      ? props.file
      : runs.find(run => run.research_id === props.research && run.id === props.run)
          ?.artifacts?.find(item => item.name === props.name);
    if (!hasSessionLinks(file)) return null;
  }
  const inline = "inline" in props && props.inline;
  return (
    <span role="note" className={inline ? "csv-session-inline" : "csv-session-notice"}>
      {inline
        ? "（表中短引用仅在原对话中有效）"
        : `${label}中的短引用仅在原对话中有效，下载后无法凭它们定位原件。`}
    </span>
  );
}
