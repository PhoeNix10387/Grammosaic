// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { CodeArtifactPreview, csvRows } from "./CodeArtifactPreview";
afterEach(cleanup);
it("keeps intermediate HTML available as a file without embedding a page", () => {
  render(
    <CodeArtifactPreview
      name="figure.html"
      mediaType="text/html"
      text="<script>bad()</script>"
      url="/original"
    />,
  );
  expect(document.querySelector("iframe")).toBeNull();
  expect(screen.getByText("HTML 文件可从原文件入口下载。")).toBeTruthy();
});
it("reads original SVG through an image element", () => {
  render(
    <CodeArtifactPreview
      name="figure.svg"
      mediaType="image/svg+xml"
      text="<svg/>"
      url="/original.svg"
    />,
  );
  expect(screen.getByRole("img").getAttribute("src")).toBe("/original.svg");
  expect(document.querySelector("iframe")).toBeNull();
});
it("renders CSV and JSON as literal text rather than markup", () => {
  render(
    <CodeArtifactPreview
      name="table.csv"
      mediaType="text/csv"
      text="<img src=x onerror=bad()>"
      url="/original"
    />,
  );
  expect(screen.getByText("<img src=x onerror=bad()>")).toBeTruthy();
  expect(document.querySelector("img")).toBeNull();
});
it("uses the original file URL for raster figures", () => {
  render(
    <CodeArtifactPreview
      name="figure.png"
      mediaType="image/png"
      url="/api/original/figure.png"
    />,
  );
  expect(screen.getByRole("img").getAttribute("src")).toBe(
    "/api/original/figure.png",
  );
});
it("renders CSV quoted commas, escaped quotes and multiline fields as cells", () => {
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      url="/original"
      text={'label,value\r\n"a,b","say ""yes"""\r\n"two\nlines",3\r\n'}
    />,
  );
  expect(screen.getByRole("table", { name: "数表：values.csv" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "a,b" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: 'say "yes"' })).toBeTruthy();
  expect(screen.getByRole("cell", { name: /two\s+lines/ }).textContent).toBe(
    "two\nlines",
  );
  expect(screen.getAllByRole("row")).toHaveLength(3);
});
it("reports malformed CSV while keeping its original text readable", () => {
  render(
    <CodeArtifactPreview
      name="broken.csv"
      mediaType="text/csv"
      url="/original"
      text={'"unclosed'}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain("引号未闭合");
  expect(screen.getByText('"unclosed')).toBeTruthy();
});

it("selects original CSV records, drags exact indices and clears on file changes", () => {
  const props = {
    name: "values.csv",
    mediaType: "text/csv",
    url: "/original",
    text: 'name,value\n"two\nlines",1\nb,2',
    researchId: "study",
    runId: "run",
  };
  const view = render(<CodeArtifactPreview {...props} />);
  expect(screen.getByRole("columnheader", { name: "name" })).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择第 2 条记录" }));
  const element = screen
    .getByText("所选数表对象 · 1 条")
    .closest("[draggable]")!;
  const saved: Record<string, string> = {};
  fireEvent.dragStart(element, {
    dataTransfer: {
      setData: (kind: string, value: string) => {
        saved[kind] = value;
      },
    },
  });
  expect(JSON.parse(Object.values(saved)[0]).references[0]).toEqual({
    kind: "code",
    run_id: "run",
    artifact_name: "values.csv",
    row_indices: [1],
  });
  expect(
    screen
      .getByRole("checkbox", { name: "选择第 2 条记录" })
      .closest("tr")
      ?.getAttribute("aria-selected"),
  ).toBe("true");
  view.rerender(<CodeArtifactPreview {...props} runId="other" />);
  expect(screen.queryByText("所选数表对象 · 1 条")).toBeNull();
});
it("reopens the selected records from a discussion without selecting the header", () => {
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      url="/original"
      text={"name,value\na,1\nb,2"}
      researchId="study"
      runId="run"
      rowIndices={[0]}
    />,
  );
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择第 1 条记录",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  expect(screen.getAllByRole("checkbox")).toHaveLength(2);
});

it("matches original CSV record indices through a BOM, empty and quoted empty records", () => {
  expect(csvRows('\uFEFF"name",value\n\na,1\n""')).toEqual([
    ["name", "value"],
    [""],
    ["a", "1"],
    [""],
  ]);
});
it("reports unavailable original selections without silently dragging a reduced subset", () => {
  const onReference = vi.fn();
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      url="/original"
      text={"name\na"}
      researchId="study"
      runId="run"
      rowIndices={[0, 4]}
      onReference={onReference}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain(
    "原选择中的记录不在这份数表中",
  );
  expect(screen.queryByText(/所选数表对象/)).toBeNull();
  expect(screen.queryByRole("button", { name: "询问助手" })).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(null);
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "code", run_id: "run", artifact_name: "values.csv", row_indices: null,
  });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("preserves full long CSV values in hover text while exposing bounded cell content", () => {
  const key = "x".repeat(64);
  render(
    <CodeArtifactPreview
      name="objects.csv"
      mediaType="text/csv"
      url="/original"
      text={`object_key,language\n${key},Language name`}
    />,
  );
  expect(screen.getByText(key).getAttribute("title")).toBe(key);
  expect(screen.getByText(key).className).toBe("code-table-cell-value");
  expect(screen.getByText("object_key").getAttribute("title")).toBe(
    "object_key",
  );
  expect(screen.getByRole("cell", { name: "Language name" })).toBeTruthy();
});

it("formats numeric cells and tooltips while preserving original file values and IDs", () => {
  const text = "id,estimate\n1.234567,0.0000123456\n001,1.234567";
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      text={text}
      url="/original"
    />,
  );
  expect(screen.getByRole("cell", { name: "1.235e-5" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "1.235" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "1.234567" })).toBeTruthy();
  expect(screen.getByTitle("1.235e-5")).toBeTruthy();
  expect(csvRows(text)[1][1]).toBe("0.0000123456");
});
