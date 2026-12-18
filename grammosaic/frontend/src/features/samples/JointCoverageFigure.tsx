import type { components } from "../../shared/api/generated";
import type { ExplorationReference } from "../../app/explorationPages";
import "./joint-coverage.css";

type Figure = components["schemas"]["CoverageFigure"];

export function JointCoverageFigure({
  figure,
  onOpen,
}: {
  figure: Figure;
  onOpen: (reference: ExplorationReference) => void;
}) {
  const maximum = Math.max(1, ...figure.rows.map((row) => row.languages));
  const groups = new Map<string, Figure["rows"]>();
  for (const row of figure.rows) {
    if (!groups.has(row.collection)) groups.set(row.collection, []);
    groups.get(row.collection)!.push(row);
  }
  return (
    <figure className="joint-coverage" aria-label="共同样本覆盖">
      <figcaption>
        <h2>哪些测量有共同样本？</h2>
        <p>{figure.caption}</p>
      </figcaption>
      <div className="coverage-line coverage-head">
        <span>测量组合</span>
        <span>共同可用的语言</span>
        <span>社会</span>
        <span>{figure.rows.some(r => r.actual_pairs != null) ? "可用 / 实际配对" : "可用配对"}</span>
      </div>
      {Array.from(groups, ([collection, rows]) => (
        <section key={collection}>
          <h3>{collection.replace(/^dplace-dataset-/, "").toUpperCase()}</h3>
          {rows.map((row) => {
            const recommended = row.result_ref === figure.recommended_ref;
            const label = row.measurement_ids
              .map((id) => id.split(":").pop())
              .join(" × ");
            const content = (
              <>
                <span className="coverage-measures">
                  {label}
                  {recommended && <small>建议先看</small>}
                </span>
                <span className="coverage-scale">
                  <i style={{ width: (100 * row.languages) / maximum + "%" }} />
                  <b>{row.languages}</b>
                </span>
                <span>{row.societies}</span>
                <span>{row.contributions}{row.actual_pairs != null && (
                  <span className="coverage-pair-base"> / {row.actual_pairs}</span>
                )}</span>
              </>
            );
            return row.query ? (
              <button
                type="button"
                key={row.result_ref}
                className="coverage-line"
                title={row.query.input_materials
                  ?.map((m) => m.name)
                  .join(" × ")}
                aria-label={`查看 ${label} 的样本，${row.languages} 种语言`}
                onClick={() =>
                  onOpen({
                    kind: "exploration",
                    query: row.query!,
                    reading: { view: "missing" },
                  })
                }
              >
                {content}
              </button>
            ) : (
              <div key={row.result_ref} className="coverage-line">
                {content}
              </div>
            );
          })}
        </section>
      ))}
    </figure>
  );
}
