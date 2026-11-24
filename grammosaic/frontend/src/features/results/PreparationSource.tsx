import { useState } from "react";
import type { components } from "../../shared/api/generated";
import { frozenRead, frozenReviewApi } from "../../shared/api/frozenReviews";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useRelationshipRead } from "../analysis/useRelationships";
import { ScientificValue } from "./ScientificTable";

type Schema = components["schemas"];
type Preparation = Schema["PreparationOut"];
type FrozenLocation = Schema["FrozenLocation"];

function sameLocation(a: FrozenLocation, b: FrozenLocation) {
  return (
    a.source_preparation_id === b.source_preparation_id &&
    (a.catalog_context_id ?? null) === (b.catalog_context_id ?? null) &&
    a.artifact === b.artifact &&
    a.pointer === b.pointer
  );
}

export function PreparationSource({
  research,
  preparation,
  location,
  ordinal,
}: {
  research: string;
  preparation: Preparation;
  location: FrozenLocation;
  ordinal: number;
}) {
  const [open, setOpen] = useState(false);
  const read = useRelationshipRead(
    open
      ? JSON.stringify([
          research,
          preparation.id,
          preparation.generation,
          location,
        ])
      : null,
    async (signal) => {
      const value = await frozenReviewApi.location(
        research,
        preparation.id,
        {
          ...frozenRead(preparation),
          location,
        },
        signal,
      );
      if (
        value.preparation_job_id !== preparation.id ||
        value.generation !== preparation.generation ||
        !sameLocation(value.location, location)
      )
        throw new Error("原来源响应与冻结准备或定位不一致。");
      return value;
    },
  );
  const label = "原类别来源";
  return (
    <div>
      <button aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "收起" : "读取"}
        {label} · {ordinal}
      </button>
      {open && (
        <>
          <ReadFeedback label={label} {...read} />
          {read.value && <ScientificValue value={read.value.value} />}
        </>
      )}
    </div>
  );
}
