import { formatNumberText } from "./formatNumberText";

type MarkdownNode = {
  type: string;
  value?: string;
  children?: MarkdownNode[];
};

const verbatim = new Set(["blockquote", "link", "linkReference"]);

export function remarkFormatNumbers({ figure = false } = {}) {
  return function formatText(node: MarkdownNode): void {
    if (verbatim.has(node.type)) return;
    if (node.type === "text" && node.value) {
      node.value = formatNumberText(node.value, figure);
    }
    node.children?.forEach(formatText);
  };
}
