// Combining marks belong to the base letter. Only the width estimate ignores them.
const baseLetters = (text: string) => [...text.replace(/\p{Mark}/gu, "")];
const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });
export const labelWidth = (text: string) =>
  baseLetters(text).reduce(
    (sum, c) => sum + (/\s/u.test(c) ? 3.5 : c.charCodeAt(0) > 255 ? 12 : 6.5),
    0,
  );

// Column headings and row labels must reserve their own width in exported SVG too.
export const headingWidth = (text: string) =>
  baseLetters(text).reduce(
    (sum, c) => sum + (/\s/u.test(c) ? 5 : c.charCodeAt(0) > 255 ? 14 : 11),
    0,
  );

// Keep short units and words together. Break long transcriptions at grapheme boundaries.
export function labelLines(
  text: string,
  width: number,
  measure = labelWidth,
): string[] {
  const lines: string[] = [];
  let line = "",
    used = 0;
  for (const token of text.match(
    /[（(][^（）()\n]+[）)]|[\p{Script=Latin}\p{M}0-9]+(?:[._-][\p{Script=Latin}\p{M}0-9]+)*|\s+|.\p{M}*/gu,
  ) ?? []) {
    const parts =
      measure(token) > width
        ? Array.from(graphemes.segment(token), (item) => item.segment)
        : [token];
    for (const part of parts) {
      const length = measure(part);
      if (line && used + length > width) {
        lines.push(line.trimEnd());
        line = "";
        used = 0;
      }
      if (!line && !part.trim()) continue;
      line += part;
      used += length;
    }
  }
  if (line) lines.push(line.trimEnd());
  return lines.length ? lines : [""];
}
