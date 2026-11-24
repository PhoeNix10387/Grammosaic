// @vitest-environment jsdom
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ResultInterpretations } from "./ResultInterpretations";
import type { NavigationOut } from "../../shared/api/navigation";
import { request } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import type { Source, Task } from "./taskState";

vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
const mock = vi.mocked(request);
const source = {
  result_ref: "result:source-old",
  release: "release-original",
  work_id: "work-original",
  document_id: "document-original",
  file_sha256: "checksum-original",
  title: "Original source",
  identity: "unit-original",
  page: 7,
} satisfies Source;
const study = {
  server: { id: "research-original" },
  context: { analysis_result: "latest-result", analysis_plan: "latest-plan" },
  updateContext: vi.fn(),
  saveContinuity: vi.fn().mockResolvedValue({}),
} as unknown as Study;
const task = {
  id: "task-original",
  result: {
    result_interpretations: [
      {
        result_ref: "result:original",
        contrast_names: ["B / A"],
        fact_refs: ["result:original#/data/value/input/sample"],
        claims: [
          {
            text: "Saved contrast explanation",
            basis: "inference",
            qualification: "Conditional on the original model",
            citation_status: "unresolved",
            citation_issues: ["One citation remains unavailable"],
            analysis_fact_refs: ["result:original#/data/value/contrasts/0"],
            evidence_refs: [
              "result:original#/data/value/facts/0/value",
              source.result_ref,
            ],
          },
        ],
        caveats: [
          {
            explanation: "No posterior predictive check",
            fact_refs: ["result:original#/data/value/diagnostics"],
          },
        ],
        limitations: ["No causal interpretation"],
      },
    ],
  },
} as unknown as Task;

beforeEach(() => {
  mock.mockReset();
  vi.clearAllMocks();
});
afterEach(cleanup);

function show(value = task) {
  const openCard = vi.fn();
  return {
    ...render(
      <ResultInterpretations
        study={study}
        task={value}
        sources={[source]}
        openCard={openCard}
      />,
    ),
    openCard,
  };
}

function resolved(
  reference: string,
  target: NavigationOut["target"],
  value: NavigationOut["value"] = null,
): NavigationOut {
  return {
    version: "owned-reference-navigation-v1",
    research_id: study.server.id,
    task_id: task.id,
    reference,
    status: "resolved",
    target,
    value,
  };
}

it("keeps scientific explanation and limitations in the page with no audit dialogs or field readers", () => {
  const current = structuredClone(task);
  current.result!.result_interpretations![0].claims[0].evidence_refs.push("result:unbound");
  show(current);
  expect(screen.queryByRole("button", {name: /查看依据/})).toBeNull();
  for (const prose of [
    "Saved contrast explanation",
    "Conditional on the original model",
    "No posterior predictive check",
    "No causal interpretation",
  ])
    expect(screen.getByText(prose)).toBeTruthy();
  expect(screen.getByRole("button", { name: "查看结果" })).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "查看文献 · Original source" }),
  ).toBeTruthy();
  for (const label of [
    "原引用身份",
    "来源身份",
    "原结果与依据",
    "来源与依据",
    "查看引用的源字段",
    "One citation remains unavailable",
    task.id,
    source.file_sha256,
  ])
    expect(screen.queryByText(label)).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(mock).not.toHaveBeenCalled();
});

it("opens the original result directly and saves its exact return position", async () => {
  const target: NavigationOut["target"] = {
    kind: "relationship",
    mode: "result",
    offset: 0,
    limit: 20,
    scroll: 0,
    focus: {
      analysis_contract: "wide-additive-binary-relationship-v3",
      analysis_plan: "original-plan",
      analysis_revision: 1,
      analysis_input_job: "input-job",
      analysis_input_id: "original-input",
      analysis_result: "original-run",
      analysis_content_result_id: "original-result",
    },
  };
  mock.mockImplementation(async (_path, options) => {
    const body = JSON.parse(options!.body as string);
    return { ...resolved(body.reference, target), return_to: body.return_to };
  });
  show();
  fireEvent.click(screen.getByRole("button", { name: "查看结果" }));
  await waitFor(() =>
    expect(study.updateContext).toHaveBeenCalledWith(
      expect.objectContaining({ analysis_result: "original-run" }),
    ),
  );
  expect(study.saveContinuity).toHaveBeenCalledWith(
    expect.objectContaining({
      reading: target,
      return_to: {
        kind: "interpretation",
        task_id: task.id,
        pointer: "/result/result_interpretations/0",
        scroll: 0,
      },
    }),
  );
  expect(mock).toHaveBeenCalledOnce();
  expect(JSON.parse(mock.mock.calls[0][1]!.body as string).reference).toBe(
    "result:original",
  );
});

it("opens cited literature directly at its saved page without identity or evidence dialogs", async () => {
  const target: NavigationOut["target"] = {
    kind: "source",
    task_id: task.id,
    reference: source.result_ref,
    document_id: source.document_id,
    release: source.release,
    identity: source.identity,
    mode: "text",
    page: source.page,
    zoom: 1,
    scroll: 0,
    offset: 0,
  };
  mock.mockImplementation(async (_path, options) => {
    const body = JSON.parse(options!.body as string);
    return { ...resolved(body.reference, target), return_to: body.return_to };
  });
  show();
  fireEvent.click(
    screen.getByRole("button", { name: "查看文献 · Original source" }),
  );
  await waitFor(() =>
    expect(study.updateContext).toHaveBeenCalledWith(
      expect.objectContaining({
        center: "source",
        reader: expect.objectContaining({
          document_id: source.document_id,
          page: source.page,
        }),
      }),
    ),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByText(source.file_sha256)).toBeNull();
});

it("does not present generic evidence as an original result", async () => {
  mock.mockImplementation(async (_path, options) => {
    const body = JSON.parse(options!.body as string);
    return {
      ...resolved(
        body.reference,
        {
          kind: "reference",
          task_id: task.id,
          reference: body.reference,
          scroll: 0,
        },
        { technical_field: "must not appear" },
      ),
      return_to: body.return_to,
    };
  });
  show();
  fireEvent.click(screen.getByRole("button", { name: "查看结果" }));
  await screen.findByText("暂无可打开的材料。");
  expect(study.updateContext).not.toHaveBeenCalled();
  expect(study.saveContinuity).not.toHaveBeenCalled();
  expect(screen.queryByText("must not appear")).toBeNull();
  expect(screen.getByText("Conditional on the original model")).toBeTruthy();
});
