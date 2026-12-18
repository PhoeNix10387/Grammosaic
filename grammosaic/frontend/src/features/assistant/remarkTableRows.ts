import type { Root, TableCell } from "mdast";
import { uploadedTable, type ResearchFile } from "../../shared/api/files";

function literal(cell: TableCell) {
  const [value] = cell.children;
  return cell.children.length === 1 && value.type === "text"
    ? value.value.trim()
    : "";
}

// A row number is meaningful only with a coordinate system and one original.
// Never scan prose for numbers or attribute a blank cell to a previous file.
export function remarkTableRows({
  research,
  files,
}: {
  research?: string;
  files?: ResearchFile[];
}) {
  return (root: Root) => {
    if (!research || !files?.length) return;
    root.children.forEach((block, index) => {
      if (block.type !== "table") return;
      const [header, ...rows] = block.children;
      const labels = header.children.map(literal);
      const numbers = labels.flatMap((title, col) =>
        /^(?:原表)?行号(?:[（(]含表头[）)])?$/u.test(title) ? [col] : [],
      );
      if (numbers.length !== 1) return;
      const column = numbers[0];
      const lead = root.children[index - 1];
      const declared =
        lead?.type === "paragraph" &&
        lead.children.some(
          (part) =>
            part.type === "text" &&
            /(?:^|[（(，。；：:、])\s*表头(?:算|为|是|记作)第\s*(?:1|一)\s*行/u.test(
              part.value,
            ),
        );
      if (!declared && !labels[column].includes("含表头")) return;
      let prior: { col: number; url: string } | undefined;
      for (const row of rows) {
        const sources = row.children.flatMap((cell, col) => {
          const [item] = cell.children;
          if (cell.children.length === 1 && item.type === "link")
            return [{ col, url: item.url }];
          if (prior?.col === col && literal(cell) === "同上") return [prior];
          return [];
        });
        prior = undefined;
        const source = sources[0];
        if (
          sources.length !== 1 ||
          !uploadedTable(source.url, research, files) ||
          source.url.includes("#")
        )
          continue;
        const cell = row.children[column];
        const number = cell && literal(cell);
        if (
          !number ||
          !/^[1-9]\d*$/.test(number) ||
          !Number.isSafeInteger(+number) ||
          +number < 2
        )
          continue;
        prior = source;
        cell.children = [
          {
            type: "link",
            url: source.url + "#row=" + number,
            children: cell.children,
          },
        ];
      }
    });
  };
}
