import { visualizationsApi, type VisualizationDrawing } from "../../shared/api/visualizations";
import { sourceNumber } from "../../shared/materials";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { SourceObservation } from "../evidence/DatabaseReading";
import { materialBasis, ReferencedDefinition } from "../measurements/ReferencedDefinition";
import { availabilityLabel } from "./sampleReasons";

export function useSavedObservations(value: VisualizationDrawing, key: string) {
  return useObjectRead(JSON.stringify([value.research_id, value.id, key]), signal =>
    visualizationsApi.observations(value.research_id, value.id, key, signal));
}

export function VisualizationMember({ value, objectKey }: {
  value: VisualizationDrawing;
  objectKey: string;
}) {
  const read = useSavedObservations(value, objectKey);
  if (!read.value) return <ReadFeedback label="来源记录" {...read} />;
  // The correspondence lens also receives all societies linked to a language.
  // Only the clicked object's own records belong under its name here.
  const rows = read.value.filter(row => row.object_key === objectKey);
  if (!rows.length) return <p>原图没有保存这个对象的测量记录。</p>;
  return <div className="database-records">
    {rows.map((row, index) => {
      const matches = value.materials.filter(m => m.measurement.id === row.variable_id &&
        (!row.column_id || m.id === row.column_id));
      const material = matches.length === 1 ? matches[0] : undefined;
      const number = sourceNumber(row.variable_id);
      return <section key={index}>
        <header>
          <strong>{[number, material?.name ?? row.variable_id].filter(Boolean).join("　")}</strong>
          {row.status !== "usable" && <span>{availabilityLabel[row.status] ?? row.status}</span>}
          {material && <ReferencedDefinition research={value.research_id}
            basis={materialBasis(material)} label={number ? "查看 " + number + " 定义" : "查看变量定义"} className="text-button" />}
        </header>
        {row.status !== "no_observation" && <SourceObservation row={{
          raw_value: row.raw_value, raw_code: row.raw_code, raw_record: row.raw_record ?? undefined,
          semantic: row.semantic ?? undefined, physical_state: row.physical_state ?? undefined,
          source_location: row.ordinal != null ? {ordinal: row.ordinal} : undefined,
        }} />}
      </section>;
    })}
  </div>;
}
