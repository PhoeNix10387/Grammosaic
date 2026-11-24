// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Card } from "./VariableDefinition";
import { request } from "../../shared/api/client";
vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
import { httpAdapter } from "../../shared/data";
import type { CardRef } from "../../shared/contracts";
vi.mock("../../shared/data", () => ({
  httpAdapter: { measurement: vi.fn() },
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const ref = {
  id: "grambank:GB001",
  sha256: "fixed",
  database: "grambank",
  name: "Original definition",
} as CardRef;
const reading = {
  measurement: {
    id: ref.id,
    name: ref.name,
    definition: "Original wording",
    object_kind: "language",
    observation_unit: "original_language_record",
    bindings: [
      {
        source: { source: "synthetic", version: "1" },
        table: "values",
        object_fields: ["Object_ID"],
        object_table: "objects",
        object_key_fields: ["ID"],
        value_path: ["Value"],
      },
    ],
    value_domain: {
      declared_scale: "nominal",
      unit: null,
      categories: [
        { code: "NA", label: "Missing /p/", description: "Phoneme absence" },
      ],
    },
  },
  measurement_ref: { id: ref.id, digest: "a".repeat(64) },
  interpretations: [
    {
      id: "shared",
      measurement: { id: ref.id, digest: "a".repeat(64) },
      author: "Project",
      statement: "Phoneme absence is substantive",
      basis: "Source definition",
      category_rules: [
        {
          code: "NA",
          semantic: "substantive",
          support: "source_declared",
          basis: "Codebook",
        },
      ],
    },
  ],
  interpretation_refs: [],
} as Awaited<ReturnType<typeof httpAdapter.measurement>>;
it("reads the domain definition and code meanings without transmitting an original card", async () => {
  vi.mocked(httpAdapter.measurement).mockResolvedValue(reading);
  render(
    <Card
      reference={ref}
      position={37}
      savePosition={() => {}}
      initialValue={{ parameter: { Description: "Superseded interpretation" } }}
    />,
  );
  await screen.findByText("Original wording");
  expect(screen.queryByText("Superseded interpretation")).toBeNull();
  expect(document.querySelector(".card-reader")?.scrollTop).toBe(37);
  expect(screen.getByText("Phoneme absence is substantive")).toBeTruthy();
  fireEvent.click(screen.getByRole("tab", { name: "编码（1）" }));
  const body = within(screen.getByRole("tabpanel"));
  expect(body.getByText("NA")).toBeTruthy();
  expect(body.getByText("Missing /p/")).toBeTruthy();
});
it("retries a failed definition without duplicate pending requests", async () => {
  let finish!: (value: typeof reading) => void;
  vi.mocked(httpAdapter.measurement)
    .mockRejectedValueOnce(Error("offline"))
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
  render(<Card reference={ref} position={0} savePosition={() => {}} />);
  await screen.findByRole("alert");
  const retry = screen.getByRole("button", { name: "重试读取" });
  fireEvent.click(retry);
  fireEvent.click(retry);
  expect(httpAdapter.measurement).toHaveBeenCalledTimes(2);
  finish(reading);
  await screen.findByText("Original wording");
});
it("aborts switched definitions and ignores late replies", async () => {
  let finish!: (value: typeof reading) => void;
  vi.mocked(httpAdapter.measurement)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValue({
      ...reading,
      measurement: { ...reading.measurement, id: "grambank:GB002" },
    });
  const view = render(
    <Card reference={ref} position={0} savePosition={() => {}} />,
  );
  const signal = vi.mocked(httpAdapter.measurement).mock.calls[0][1]!;
  view.rerender(
    <Card
      reference={{ ...ref, id: "grambank:GB002" }}
      position={0}
      savePosition={() => {}}
    />,
  );
  await screen.findByText("Original wording");
  expect(signal.aborted).toBe(true);
  finish({
    ...reading,
    measurement: { ...reading.measurement, definition: "Wrong late wording" },
  });
  await waitFor(() =>
    expect(screen.queryByText("Wrong late wording")).toBeNull(),
  );
});
it("loads a source directory, then only the selected section or full document", async () => {
  vi.mocked(httpAdapter.measurement).mockResolvedValue(reading);
  vi.mocked(request)
    .mockResolvedValueOnce({
      source: { database: "grambank", version: "v2" },
      variable: { variable_id: "GB001" },
      documents: [
        {
          title: "Original chapter",
          document_id: "doc:1",
          kind: "chapter",
        },
      ],
      sections: [
        {
          document_id: "doc:1",
          section_id: "part:1",
          heading_path: ["Procedure"],
          content_role: "coding",
        },
      ],
      links: [{ section_id: "part:1", scope: "chapter" }],
    })
    .mockResolvedValueOnce({ section: { text: "Procedure text" } })
    .mockResolvedValueOnce({ document: { text: "Original chapter text" } });
  render(<Card reference={ref} position={0} savePosition={() => {}} />);
  await screen.findByText("Original wording");
  expect(request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("tab", { name: "来源" }));
  const select = await screen.findByRole("combobox", {
    name: "Original chapter：阅读内容",
  });
  expect(request).toHaveBeenCalledTimes(1);
  expect(
    screen.getByRole("option", { name: "Procedure · 编码判据 · 章内共享" }),
  ).toBeTruthy();
  expect(screen.queryByText("Original chapter text")).toBeNull();
  fireEvent.change(select, { target: { value: "part:1" } });
  await screen.findByText("Procedure text");
  expect(request).toHaveBeenLastCalledWith(
    "/measurements/grambank%3AGB001/source?section_id=part%3A1",
    expect.objectContaining({ signal: expect.anything() }),
  );
  fireEvent.change(select, { target: { value: "document" } });
  await screen.findByText("Original chapter text");
  expect(request).toHaveBeenLastCalledWith(
    "/measurements/grambank%3AGB001/source?document_id=doc%3A1",
    expect.objectContaining({ signal: expect.anything() }),
  );
  fireEvent.change(select, { target: { value: "part:1" } });
  await screen.findByText("Procedure text");
  expect(request).toHaveBeenCalledTimes(3);
  expect(request).toHaveBeenCalledWith(
    "/measurements/grambank%3AGB001/source",
    expect.objectContaining({ signal: expect.anything() }),
  );
  fireEvent.click(screen.getByRole("tab", { name: "定义" }));
  expect(screen.getByText("Original wording")).toBeTruthy();
});
it("retains concept assessment as its own reading", async () => {
  vi.mocked(httpAdapter.measurement).mockResolvedValue(reading);
  render(
    <Card
      reference={ref}
      position={0}
      savePosition={() => {}}
      assessmentContent={<p>Assessment result</p>}
    />,
  );
  await screen.findByText("Original wording");
  fireEvent.click(screen.getByRole("tab", { name: "概念评估" }));
  expect(screen.getByText("Assessment result")).toBeTruthy();
  expect(screen.queryByText("Original wording")).toBeNull();
});

it("reads an adopted material definition independently of the current shared default", async () => {
  vi.mocked(request).mockResolvedValue({
    ...reading,
    material_id: "saved-material",
    adopted: true,
    measurement: {
      ...reading.measurement,
      definition: "Frozen adopted definition",
    },
  });
  render(
    <Card
      reference={ref}
      position={0}
      savePosition={() => {}}
      materialReading={{ research: "R", id: "saved-material" }}
    />,
  );
  await screen.findByText("Frozen adopted definition");
  expect(httpAdapter.measurement).not.toHaveBeenCalled();
  expect(request).toHaveBeenCalledWith(
    "/researches/R/materials/saved-material/interpretation",
    expect.objectContaining({ signal: expect.anything() }),
  );
});

it("keeps two scoped materials of the same measurement attached to their own readings", async () => {
  vi.mocked(request).mockImplementation(async (path) => ({
    ...reading,
    material_id: String(path).includes("second") ? "second" : "first",
    adopted: true,
    measurement: {
      ...reading.measurement,
      definition: String(path).includes("second")
        ? "Second scope adoption"
        : "First scope adoption",
    },
  }));
  const view = render(
    <Card
      reference={ref}
      position={0}
      savePosition={() => {}}
      materialReading={{ research: "R", id: "first" }}
    />,
  );
  await screen.findByText("First scope adoption");
  view.rerender(
    <Card
      reference={ref}
      position={0}
      savePosition={() => {}}
      materialReading={{ research: "R", id: "second" }}
    />,
  );
  await screen.findByText("Second scope adoption");
  expect(screen.queryByText("First scope adoption")).toBeNull();
  expect(request).toHaveBeenLastCalledWith(
    "/researches/R/materials/second/interpretation",
    expect.objectContaining({ signal: expect.anything() }),
  );
  expect(httpAdapter.measurement).not.toHaveBeenCalled();
});

it("rejects a material response belonging to another measurement", async () => {
  vi.mocked(request).mockResolvedValue({
    ...reading,
    measurement: { ...reading.measurement, id: "other:measurement" },
  });
  render(
    <Card
      reference={ref}
      position={0}
      savePosition={() => {}}
      materialReading={{ research: "R", id: "second" }}
    />,
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "材料定义与当前测量身份不一致",
  );
  expect(httpAdapter.measurement).not.toHaveBeenCalled();
});

it("waits for the matching definition before loading source text after a derived switch", async () => {
  let finish!: (value: typeof reading) => void;
  vi.mocked(httpAdapter.measurement)
    .mockResolvedValueOnce(reading)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
  vi.mocked(request).mockResolvedValue({
    documents: [{ title: "Chapter", document_id: "doc:1", kind: "chapter" }],
  });
  const view = render(
    <Card reference={ref} position={0} savePosition={() => {}} />,
  );
  await screen.findByText("Original wording");
  fireEvent.click(screen.getByRole("tab", { name: "来源" }));
  await screen.findByRole("combobox", { name: "Chapter：阅读内容" });
  expect(request).toHaveBeenCalledTimes(1);
  view.rerender(
    <Card
      reference={{ ...ref, id: "derived:pending" }}
      position={0}
      savePosition={() => {}}
    />,
  );
  expect(request).toHaveBeenCalledTimes(1);
  finish({
    ...reading,
    measurement: {
      ...reading.measurement,
      id: "derived:pending",
      bindings: [],
    },
  });
  await screen.findByRole("tab", { name: "来源" });
  expect(request).toHaveBeenCalledTimes(1);
});

it("refreshes a stable material when its current adoption changes", async () => {
  vi.mocked(request)
    .mockResolvedValueOnce({
      ...reading,
      measurement: { ...reading.measurement, definition: "Original adoption" },
    })
    .mockResolvedValueOnce({
      ...reading,
      measurement: { ...reading.measurement, definition: "Current adoption" },
    });
  const props = { reference: ref, position: 0, savePosition: () => {} };
  const view = render(
    <Card
      {...props}
      materialReading={{ research: "R", id: "stable", revision: "old" }}
    />,
  );
  await screen.findByText("Original adoption");
  view.rerender(
    <Card
      {...props}
      materialReading={{ research: "R", id: "stable", revision: "current" }}
    />,
  );
  await screen.findByText("Current adoption");
  expect(screen.queryByText("Original adoption")).toBeNull();
});

it("keeps the definition focused while retaining source coding semantics and expert explanations", async () => {
  vi.mocked(httpAdapter.measurement).mockResolvedValue({
    ...reading,
    interpretations: [
      ...reading.interpretations,
      {
        ...reading.interpretations[0],
        id: "source-default",
        author: "deterministic-source-reader",
        statement: "Shared reading of source category declarations",
        basis: "Exact measurement definition and original value-domain declarations",
      },
    ],
  });
  render(
    <Card
      reference={ref}
      position={0}
      savePosition={() => {}}
      definitionOverview={{ recordUnit: "language" }}
    />,
  );
  await screen.findByText("Original wording");
  expect(screen.getByText("Phoneme absence is substantive")).toBeTruthy();
  expect(document.querySelector("details")).toBeNull();
  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.queryByText(/deterministic-source-reader/)).toBeNull();
  expect(screen.queryByText("Shared reading of source category declarations")).toBeNull();
  expect(screen.queryByText("原定义未提供覆盖计数。")).toBeNull();
  expect(screen.getByText("original_language_record")).toBeTruthy();
  fireEvent.click(screen.getByRole("tab", { name: "编码（1）" }));
  expect(screen.getByRole("table")).toBeTruthy();
  expect(screen.getByText("Missing /p/")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "来源编码解释" })).toBeTruthy();
  expect(screen.getByText(/Codebook/)).toBeTruthy();
});
