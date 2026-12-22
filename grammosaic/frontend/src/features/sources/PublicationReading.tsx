import { literatureAuthors } from "../../shared/literature";

export type Chapter = {
  id?: string;
  title: string;
  authors?: string | unknown[];
  anchor?: string;
};

export type Publication = {
  database: string;
  version: string;
  scope: "measurement" | "group" | "chapter" | "other";
  variable_ids: string[];
  measurements: Array<{
    variable_id: string;
    name: string;
    card_id?: string | null;
  }>;
};

export type PublishedTable = {
  caption: string;
  columns: string[];
  rows: string[][];
};

export function chapterLabel(chapter: Chapter) {
  const byline = typeof chapter.authors === "string"
    ? chapter.authors
    : literatureAuthors(chapter.authors ?? []);
  const number = /^\d+$/.test(chapter.id ?? "") ? `第 ${chapter.id} 章` : "";
  return [number, byline].filter(Boolean).join("　");
}

export function RelatedMeasurements({
  publication, open,
}: {
  publication: Publication;
  open: (id: string) => void;
}) {
  const active = publication.scope === "measurement" || publication.scope === "group"
    ? publication.variable_ids
    : [];
  const label = publication.scope === "other"
    ? "本段引用了其他章的材料。以下列出本章的测量。"
    : active.length
      ? `本段${publication.scope === "group" ? "共同" : ""}说明 ${active.join("、")}。`
      : "本章讨论以下测量。各项的编码条件请查相应原文。";
  const items = [...publication.measurements].sort((a, b) =>
    a.variable_id.localeCompare(b.variable_id, "en", { numeric: true }));
  return (
    <nav aria-label="本章关联测量" className="reader-directory publication-measurements">
      <p>{label}</p>
      <ul>
        {items.map((item) => (
          <li key={item.variable_id}>
            <button
              type="button"
              className={active.includes(item.variable_id) ? "matches-passage" : undefined}
              disabled={!item.card_id}
              onClick={() => item.card_id && open(item.card_id)}
            >
              <b>{item.variable_id}</b>
              <span>{item.name}</span>
              {!item.card_id && <small>对应版本未安装</small>}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export function PublicationTable({ value }: { value: PublishedTable }) {
  return (
    <section className="publication-table">
      <table>
        {value.caption && <caption>{value.caption}</caption>}
        <thead>
          <tr>{value.columns.map((cell, i) => <th key={i} scope="col">{cell}</th>)}</tr>
        </thead>
        <tbody>
          {value.rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => j === 0
                ? <th key={j} scope="row">{cell}</th>
                : <td key={j}>{cell}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
