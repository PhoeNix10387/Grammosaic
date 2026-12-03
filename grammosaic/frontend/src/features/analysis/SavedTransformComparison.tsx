import { useState } from "react";
import { workspaceApi, type ResearchObjectReference } from "../../shared/api/workspace";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { TransformComparisonView } from "./TransformComparisonView";
import { useRelationshipRead } from "./useRelationships";

export function SavedTransformComparison({
  research, variableId, initialInput, initialSelection, onReferenceChange, active = true,
}: {
  research: string;
  variableId: string;
  initialInput?: string | null;
  initialSelection?: string[] | null;
  onReferenceChange?: (value: ResearchObjectReference | null) => void;
  active?: boolean;
}) {
  const [selection, setSelection] = useState(initialSelection ?? []);
  const [input, setInput] = useState(initialInput ?? undefined);
  const read = useRelationshipRead(
    JSON.stringify([research, variableId]),
    signal => workspaceApi.transformComparison(research, variableId, signal),
    undefined,
    { enabled: active, reuseCompleted: true },
  );
  return <>
    <ReadFeedback label="加工对照" {...read} />
    {read.value && <TransformComparisonView
      value={read.value} researchId={research} selectedObjects={selection} onSelection={setSelection}
      inputVariableId={input} onInputChange={setInput} onReferenceChange={onReferenceChange} referenceActive={active}
    />}
  </>;
}
