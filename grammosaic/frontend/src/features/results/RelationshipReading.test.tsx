// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import { ApiError } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import {
  RelationshipReading,
  type RelationshipFocus,
  type RelationshipPosition,
} from "./RelationshipReading";

const focus: RelationshipFocus = {
  analysis_contract: "wide-additive-binary-relationship-v3",
  analysis_plan: "original-plan",
  analysis_revision: 3,
  analysis_input_job: "input-001",
  analysis_input_id: "original-input",
  analysis_result: "run-001",
  analysis_content_result_id: "original-result",
};
const preparation = {
  id: "original-preparation-job",
  status: "ready",
  generation: 7,
  source_preparation_id: "original-ordinary",
  preparation_id: "original-readable",
  frozen_binding: { catalog_context_id: "original-catalog" },
} as components["schemas"]["PreparationOut"];
const source = {
  input_id: "original-input",
  artifact: "contributions",
  pointer: "/41",
};
const position: RelationshipPosition = {
  kind: "relationship",
  focus,
  mode: "contributions",
  offset: 20,
  limit: 10,
  scope: { family_roots: ["original-family"], society_areas: null },
  scroll: 112,
};
const returnTo: RelationshipPosition = {
  kind: "relationship",
  focus,
  mode: "result",
  offset: 0,
  limit: 20,
  scroll: 50,
};
const calls: { url: string; body: Record<string, unknown> }[] = [];
function page(body: Record<string, unknown>) {
  return {
    input_id: "original-input",
    offset: body.offset,
    limit: body.limit,
    total: 50,
    coverage: { totals: { languages: 41, contributions: 50 } },
    next_offset: Number(body.offset) + Number(body.limit),
    rows: Array.from({ length: Number(body.limit) }, (_, i) => ({
      language_name: i === 0 ? "原语言" : `语言${i}`,
      society_name: "原社会",
      source,
      values: { X: 2 },
      original_cells: { X: { value: 2, status: "usable" } },
      y: 1,
      weight: 1,
      n_societies: 1,
    })),
    read_only: true,
    changes_model_scope: false,
  };
}
function response(value: unknown) {
  return new Response(JSON.stringify(value), {
    headers: { "Content-Type": "application/json" },
  });
}
function study(saveContinuity = vi.fn(async () => ({}))) {
  return {
    server: { id: "original-research" },
    context: {
      continuity: {
        version: "research-continuity-v1",
      },
    },
    saveContinuity,
  } as unknown as Study;
}
function reader(extra: Record<string, unknown> = {}) {
  return (
    <RelationshipReading
      research="original-research"
      inputJob="input-001"
      inputId="original-input"
      resultHandle="run-001"
      focus={focus}
      target={{ kind: "contributions" }}
      preparation={preparation}
      returnTo={returnTo}
      close={vi.fn()}
      {...extra}
    />
  );
}
beforeEach(() => {
  calls.length = 0;
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value() {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value() {
      this.open = false;
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      calls.push({ url, body });
      return response(page(body));
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("restores original filters, page size and scroll and saves the reading position through Study", async () => {
  const savedStudy = study();
  render(reader({ position, study: savedStudy, restored: true }));
  await screen.findByText("原语言 · 原社会");
  expect(screen.getByText("第 21–30 条，共 50 条")).toBeTruthy();
  expect(screen.getByText(/50 条记录来自 41 种语言/)).toBeTruthy();
  expect(calls[0].body).toEqual({
    input_id: "original-input",
    offset: 20,
    limit: 10,
    scope: position.scope,
  });
  await waitFor(() =>
    expect(
      screen.getByRole("dialog").querySelector(".modal-body")?.scrollTop,
    ).toBe(112),
  );
  expect(savedStudy.saveContinuity).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  await waitFor(() => expect(calls.at(-1)?.body.offset).toBe(30));
  expect(await screen.findByText("第 31–40 条，共 50 条")).toBeTruthy();
  const scrollBody = screen.getByRole("dialog").querySelector(".modal-body")!;
  scrollBody.scrollTop = 245;
  fireEvent.scroll(scrollBody);
  fireEvent.click(screen.getByRole("button", { name: "保存阅读位置" }));
  await waitFor(() => expect(savedStudy.saveContinuity).toHaveBeenCalledOnce());
  expect(vi.mocked(savedStudy.saveContinuity).mock.calls[0][0]).toEqual({
    version: "research-continuity-v1",
    reading: {
      ...position,
      offset: 30,
      scroll: 245,
      variable_id: null,
      location: null,
    },
    return_to: returnTo,
  });
});

it("does not apply another plan's same-revision reading position", async () => {
  render(
    reader({
      position: {
        ...position,
        focus: { ...focus, analysis_plan: "another-plan" },
      },
    }),
  );
  await screen.findByText("原语言 · 原社会");
  expect(calls[0].body).toMatchObject({
    offset: 0,
    limit: 20,
    scope: null,
  });
});

it("preserves the reader on 409 and returns to the exact original target only after acknowledgement", async () => {
  const close = vi.fn();
  const save = vi.fn().mockRejectedValue(new ApiError(409, "原版本冲突"));
  render(reader({ study: study(save), close }));
  await screen.findByText("原语言 · 原社会");
  fireEvent.click(screen.getByLabelText("关闭窗口"));
  expect(close).not.toHaveBeenCalled();
  await screen.findByText(/原版本冲突/);
  expect(close).not.toHaveBeenCalled();
  expect(save.mock.calls[0][0].reading).toMatchObject({
    kind: "relationship",
    mode: "contributions",
    focus,
  });
  expect(save.mock.calls[0][0].return_to).toEqual(returnTo);
});

it("reads the frozen definition and adopted interpretations without current material substitution", async () => {
  const frozen = {
    input_id: focus.analysis_input_id,
    variable: {
      id: "derived:original",
      name: "Frozen measurement",
      definition: "Original adopted definition",
      observation_unit: "original_society_record",
      value_domain: {
        declared_scale: "nominal",
        categories: [{ code: "a", label: "Original category" }],
        unit: null,
        missing_markers: ["NA"],
      },
    },
    interpretations: [
      {
        statement: "Original adopted interpretation",
        basis: "Original source evidence",
      },
    ],
  };
  const fetch = vi.fn(async (_url: string) => response(frozen));
  vi.stubGlobal("fetch", fetch);
  render(
    <RelationshipReading
      research="original-research"
      inputJob="input-001"
      inputId="original-input"
      resultHandle="run-001"
      target={{ kind: "measurement", variable: "derived:original" }}
      close={vi.fn()}
    />,
  );
  await screen.findByText("Original adopted definition");
  expect(screen.getByText("Original adopted interpretation")).toBeTruthy();
  expect(screen.getByText("Original category")).toBeTruthy();
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(String(fetch.mock.calls[0][0])).toContain(
    "/inputs/input-001/measurement?input_id=original-input&variable_id=derived%3Aoriginal",
  );
});
