import { useState } from "react";
import { ReadFeedback } from "../../shared/ReadFeedback";
import type { components } from "../../shared/api/generated";
import { workspaceApi } from "../../shared/api/workspace";
import { materialScopeText, readingLabel, sourceNumber } from "../../shared/materials";
import { useObjectRead } from "../../shared/useObjectRead";
import "./adoption-details.css";

type S = components["schemas"];
type Item = { adoption: S["ContentReference"]; description?: string };
const roles = { adopted: "已采用", alternative: "备选", candidate: "候选" };

export function QuestionAdoptions({
  research,
  uses,
}: {
  research: string;
  uses: S["QuestionMaterial"][];
}) {
  const items = uses.map(({ adoption, purpose, role, reason }) => ({
    adoption,
    description: [roles[role], purpose, reason].filter(Boolean).join("，"),
  }));
  return <AdoptionDetails research={research} items={items} label="这一版问题选择的材料" />;
}

/** Look up the stored interpretations, even if the working copy was edited or unpinned. */
export function AdoptionDetails({
  research,
  items,
  label,
}: {
  research: string;
  items: Item[];
  label: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const references = items.map((item) => item.adoption);
  const read = useObjectRead(
    JSON.stringify([research, references]),
    (signal) => workspaceApi.materialReadings(research, references, signal),
    undefined, { enabled: expanded, reuseCompleted: true },
  );
  return (
    <details className="adoption-details"
      onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary>{label}</summary>
      {expanded && <>
        <ReadFeedback label="当时的材料" {...read} />
        {read.value && items.map(({ adoption, description }, i) => {
          const version = read.value?.find(({ material }) =>
            material.id === adoption.id && material.adoption?.digest === adoption.digest);
          const key = adoption.digest + i;
          if (!version) return <p key={key}>这一版材料暂时无法读取。</p>;
          const { material } = version;
          return (
            <div key={key}>
              <strong>{material.name}</strong>　{sourceNumber(material.measurement.id)}
              {description && <p>{description}</p>}
              <p>{readingLabel(version)}，{materialScopeText(material, version)}</p>
              {version.basis && <p>{version.basis}</p>}
            </div>
          );
        })}
      </>}
    </details>
  );
}
