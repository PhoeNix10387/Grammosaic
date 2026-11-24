import type { components } from "../../shared/api/generated";
import { wide } from "../../shared/api/wide";
import { frozenRead } from "../../shared/api/frozenReviews";
import { Modal } from "../../shared/Modal";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useRelationshipRead } from "../analysis/useRelationships";
import { FrozenMeasurementDefinition } from "../results/RelationshipReading";
import { checkFrozenIdentity } from "./useFrozenOptions";

export function FrozenPreparationMeasurement({
  research,
  preparation,
  variable,
  close,
}: {
  research: string;
  preparation: components["schemas"]["PreparationOut"];
  variable: string;
  close: () => void;
}) {
  const identity = JSON.stringify([
    research,
    preparation.id,
    preparation.generation,
    preparation.source_preparation_id,
    variable,
  ]);
  const reading = useRelationshipRead(identity, async (signal) => {
    const value = await wide.measurement(
      research,
      preparation.id,
      { ...frozenRead(preparation), variable_id: variable },
      signal,
    );
    checkFrozenIdentity(preparation, value);
    if (value.value.variable.id !== variable)
      throw new Error("冻结测量身份与请求不一致。");
    return value.value;
  });
  return (
    <Modal
      title="冻结测量定义与采用解释"
      close={close}
      layout="reading"
      discussionReference={{
        kind: "wide",
        preparation_job_id: preparation.id,
        read: {
          ...frozenRead(preparation),
          query: { variable_ids: [variable] },
          offset: 0,
          limit: 1,
        },
      }}
    >
      <ReadFeedback label="冻结测量定义" {...reading} />
      {reading.value && (
        <FrozenMeasurementDefinition
          variable={reading.value.variable}
          interpretations={reading.value.interpretations}
        />
      )}
    </Modal>
  );
}
