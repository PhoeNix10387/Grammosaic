// @vitest-environment jsdom
import React, { StrictMode, useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import type { ViewState } from "../../shared/api/client";
import type {
  RelationshipInput,
  RelationshipJob,
  RelationshipPlan,
  RelationshipResult,
} from "../../shared/api/relationships";
import { Relationships, emptyRelationshipFocus } from "./Relationships";
import {
  specificationForm,
  type PreparedRelationship,
} from "./RelationshipSpecification";
import { useRelationships } from "./useRelationships";
import type { RelationshipPosition } from "../results/RelationshipReading";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
const specification = {
  observation_model: "language-mean-linear-predictor-v1" as const,
  version: "wide-additive-binary-relationship-v3" as const,
  source_preparation_id: "ordinary-id",
  terms: [
    {
      variable_id: "dplace:TEST",
      kind: "nominal" as const,
      source_role: "society" as const,
      source_declared_type: "nominal",
      label: "TEST",
      levels: [
        {
          code_id: "x-reference",
          label: "Reference",
          definition: null,
          semantic: "substantive" as const,
          source: {
            source_preparation_id: "ordinary-id",
            artifact: "catalog" as const,
            pointer: "/codes/0",
          },
        },
        {
          code_id: "x-other",
          label: "Other",
          definition: null,
          semantic: "substantive" as const,
          source: {
            source_preparation_id: "ordinary-id",
            artifact: "catalog" as const,
            pointer: "/codes/1",
          },
        },
      ],
      prior: {
        version: "symmetric-centered-index-gaussian-v1" as const,
        pairwise_log_odds_sd: 1,
      },
      ordered_code_ids: null,
      order_source: null,
      source: {
        source_preparation_id: "ordinary-id",
        artifact: "catalog" as const,
        pointer: "/variables/x",
      },
      representation_reason: "Original nominal representation",
    },
  ],
  intercept_prior: {
    version: "independent-gaussian-v1" as const,
    center: 0,
    sd: 1.5,
  },
  y_id: "grambank:TEST",
  y_codes: { "y-event": 1 as const, "y-complement": 0 as const },
  society_collection_id: "societies",
  scope: { family_roots: null, society_areas: null },
  parameters: {
    phylogeny: { sigma: 1, probability: 0.05 },
    spatial: {
      range_km: 3000,
      range_probability: 0.5,
      sigma: 1,
      sigma_probability: 0.05,
      mesh_globe: 8,
    },
  },
};
const plan: RelationshipPlan = {
  version: "owned-wide-relationship-plan-v1",
  id: "plan",
  research_id: "research",
  revision: 1,
  research_version: 7,
  preparation: {
    preparation_job_id: "prepared-job",
    preparation_id: "readable-id",
    source_preparation_id: "ordinary-id",
    catalog_context_id: "catalog-id",
  },
  specification,
  reason: "Synthetic saved specification",
  created_at: "2026-10-10T00:00:00Z",
  updated_at: "2026-10-10T00:00:00Z",
};
const prepared = {
  id: "prepared-job",
  status: "ready",
  source_preparation_id: "ordinary-id",
  preparation_id: "readable-id",
  catalog_context_id: "catalog-id",
  research_id: "research",
  phase: "ready",
  analysis_requested: false,
  analysis_stopped: false,
  updated_at: plan.updated_at,
  created_at: plan.created_at,
  generation: 1,
  frozen_binding_state: "verified",
  frozen_binding: {
    version: "frozen-preparation-binding-v1",
    source_version: "synthetic",
    population_id: null,
    matching_id: null,
    request: { mode: "explicit", society_collection_id: "societies" },
    selection_method: "explicit",
    evidence: [],
    issues: [],
    state: "verified",
    source_preparation_id: "ordinary-id",
    catalog_context_id: "catalog-id",
    actual_society_collection_id: "societies",
    actual_society_collection_name: "Original societies",
  },
  input: {
    response_variable_id: specification.y_id,
    variables: [specification.y_id, specification.terms[0].variable_id],
    society_collection_id: "societies",
    research_version: 7,
    question: "Synthetic research",
    execution_input: {
      research_id: "research",
      execution_id: "prepared-job",
      materials: [specification.y_id, specification.terms[0].variable_id].map(
        (id) => ({
          research_id: "research",
          material_id: `material:${id}`,
          measurement: { id, digest: "a".repeat(64) },
          interpretations: [],
        }),
      ),
      parameters: {},
    },
    measurements: [],
  },
} as PreparedRelationship;
const inputJob: RelationshipJob = {
  version: "owned-wide-relationship-job-v1",
  id: "input-job",
  research_id: "research",
  plan_id: "plan",
  revision: 1,
  kind: "input",
  status: "ready",
  generation: 4,
  run_requested: false,
  ess_status: "not_computed",
  input_id: "input-id",
  created_at: plan.created_at,
  updated_at: plan.updated_at,
};
const location = {
  input_id: "input-id",
  artifact: "codebooks" as const,
  pointer: "/y/codes/0",
};
const category = (code: string) => ({
  code_id: code,
  label: code,
  definition: "Original source definition",
  semantic: "substantive",
  source: location,
  contributions: 2,
  languages: 2,
  weight_sum: 1.5,
});
// Synthetic current-format input used only for component checks.
const inputView = {
  version: "relationship-input-view-v3",
  specification,
  measurements: [],
  terms: [],
  design: {},
  planned_contrasts: [],
  input_id: "input-id",
  contract: specification.version,
  bindings: {
    source_preparation_id: "ordinary-id",
    catalog_context_id: "catalog-id",
    population_id: "population",
    matching_id: "matching",
    tree_sha256: "tree",
  },
  society_collection_id: "societies",
  scope: specification.scope,
  parameters: specification.parameters,
  outcome: {
    variable_id: specification.y_id,
    name: "Synthetic response",
    event: category("y-event"),
    complement: category("y-complement"),
  },
  sample: {
    languages: 3,
    contributions: 4,
    weight_sum: 3,
    multi_society_languages: 1,
    maximum_societies_per_language: 2,
  },
  exclusions: [],
  execution_code_matches: true,
  exclusion_unit: "wide_row_first_reason",
  limitations: [
    {
      code: "association",
      message: "Synthetic conditional association, no causal claim.",
    },
  ],
} as unknown as RelationshipInput["value"];
const ownedInput: RelationshipInput = {
  version: "owned-relationship-input-v1",
  job: inputJob,
  plan,
  current_specification_matches: true,
  value: inputView,
};
const runJob: RelationshipJob = {
  ...inputJob,
  id: "run-job",
  kind: "run",
  status: "succeeded",
  input_job_id: inputJob.id,
  result_handle: "result-handle",
  content_result_id: "content-result",
};
const ownedResult = {
  version: "owned-relationship-result-v1",
  id: "result-handle",
  run_id: runJob.id,
  input_job_id: inputJob.id,
  plan,
  current_specification_matches: true,
  value: {
    version: "relationship-result-view-v3",
    input: inputView,
    result_id: "content-result",
    contrasts: [],
    dependence: {},
    diagnostics: { warnings: [], ok: true },
    facts: [],
  },
} as unknown as RelationshipResult;

const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
type Call = {
  path: string;
  body?: Record<string, unknown>;
  signal?: AbortSignal | null;
  method: string;
};
function api(
  overrides?: (call: Call) => Response | Promise<Response> | undefined,
  initialPlans = [plan],
  initialJobs = [inputJob, runJob],
) {
  const calls: Call[] = [];
  let plans = initialPlans,
    jobs = initialJobs;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const call: Call = {
        path: url.replace(/^\/api/, ""),
        body: init.body ? JSON.parse(String(init.body)) : undefined,
        signal: init.signal,
        method: init.method ?? "GET",
      };
      calls.push(call);
      const response = overrides?.(call);
      if (response) return response;
      if (call.path.endsWith("/continuity"))
        return json({
          version: "owned-research-continuity-v1",
          research_id: "research",
          view_version: 1,
          value: { version: "research-continuity-v1" },
          current: { status: "applicable", differences: [] },
        });
      if (call.path.endsWith("/options"))
        return json({
          preparation_job_id: prepared.id,
          generation: 1,
          read_only: true,
          execution_authorized: false,
          measurements: [
            {
              variable_id: specification.terms[0].variable_id,
              numeric: false,
              interpretations: [],
              interpretation_refs: [],
              source: {
                source_preparation_id: prepared.source_preparation_id,
                artifact: "catalog",
                pointer: "/variables/0/description",
              },
              variable: {
                id: specification.terms[0].variable_id,
                name: "Synthetic X",
                definition: "Frozen synthetic X definition",
                value_domain: {
                  declared_scale: "Nominal",
                  unit: null,
                  categories: [],
                },
              },
            },
          ],
          value: {
            binding: prepared.frozen_binding,
            codes: [
              {
                variable_id: specification.y_id,
                code_id: "y-event",
                label: "Event",
              },
              {
                variable_id: specification.y_id,
                code_id: "y-complement",
                label: "Complement",
              },
              {
                variable_id: specification.terms[0].variable_id,
                code_id: "x-reference",
                label: "Reference",
              },
              {
                variable_id: specification.terms[0].variable_id,
                code_id: "x-other",
                label: "Other",
              },
            ].map((c, index) => ({
              ...c,
              semantic: "substantive",
              source: {
                source_preparation_id: prepared.source_preparation_id,
                artifact: "catalog",
                pointer: "/codes/" + index,
              },
            })),
            groups: [],
            conditions: [],
          },
        });
      if (call.path.endsWith("/preparations/prepared-job"))
        return json(prepared);
      if (call.path.endsWith("/relationships")) return json(plans);
      if (call.path.endsWith("/plans/plan/jobs")) return json(jobs);
      if (call.path.endsWith("/plans/plan")) return json(plans[0]);
      if (call.path.endsWith("/plans/plan?revision=1")) return json(plan);
      if (call.path.includes("/inputs/input-job?")) return json(ownedInput);
      if (call.path.includes("/results/")) return json(ownedResult);
      if (call.path.endsWith("/jobs/input-job"))
        return json(jobs.find((j) => j.id === "input-job"));
      if (call.path.endsWith("/jobs/run-job"))
        return json(jobs.find((j) => j.id === "run-job"));
      throw new Error(`Unexpected synthetic request: ${call.path}`);
    }),
  );
  return {
    calls,
    setPlans: (value: RelationshipPlan[]) => {
      plans = value;
    },
    setJobs: (value: RelationshipJob[]) => {
      jobs = value;
    },
  };
}
function harness(
  start: Partial<ViewState> = {},
  analysisId?: string,
  toolbarTarget?: HTMLElement,
) {
  let requestReading = (_position: RelationshipPosition) => {};
  let requestJob = (_job: RelationshipJob) => {};
  let updateView = (_patch: Partial<ViewState>) => {};
  const changes: Partial<ViewState>[] = [];
  const server = {
    plans: [],
    id: "research",
    version: 7,
    research_version: 7,
    question: "Synthetic research",
    execution_input: {
      research_id: "research",
      execution_id: "prepared-job",
      materials: [specification.y_id, specification.terms[0].variable_id].map(
        (id) => ({
          research_id: "research",
          material_id: `material:${id}`,
          measurement: { id, digest: "a".repeat(64) },
          interpretations: [],
        }),
      ),
      parameters: {},
    },
    measurements: [],
    view_version: 1,
  };
  const flush = vi.fn(async () => {
    server.version = 8;
  });
  const continuitySave = vi.fn(async (_value: unknown) => ({}));
  function Harness() {
    const [requestedPosition, setRequestedPosition] =
      useState<RelationshipPosition>();
    const [requestedJob, setRequestedJob] = useState<RelationshipJob>();
    const [context, setContext] = useState({
      ...emptyRelationshipFocus,
      center: "analysis",
      ...start,
    } as ViewState);
    requestReading = setRequestedPosition;
    requestJob = setRequestedJob;
    updateView = (patch) => setContext((old) => ({ ...old, ...patch }));
    const study = {
      server,
      context,
      flush,
      refresh: vi.fn(async () => {}),
      saveContinuity: continuitySave,
      snapshot: () => server,
      updateContext: (patch: Partial<ViewState>) => {
        changes.push(patch);
        setContext((old) => ({ ...old, ...patch }));
      },
    } as unknown as Study;
    const controller = useRelationships(server.id, true);
    return (
      <Relationships
        study={study}
        toolbarTarget={toolbarTarget}
        analysisId={analysisId}
        controller={controller}
        requestedPosition={requestedPosition}
        requestedJob={requestedJob}
      />
    );
  }
  const view = render(
    <StrictMode>
      <Harness />
    </StrictMode>,
  );
  return {
    view,
    changes,
    server,
    flush,
    continuitySave,
    requestReading: (position: RelationshipPosition) =>
      requestReading(position),
    requestJob: (job: RelationshipJob) => requestJob(job),
    updateView: (patch: Partial<ViewState>) => updateView(patch),
  };
}
const inputFocus = {
  analysis_contract: specification.version,
  analysis_plan: plan.id,
  analysis_revision: 1,
  analysis_input_job: inputJob.id,
  analysis_input_id: "input-id",
};
const resultFocus = {
  ...inputFocus,
  analysis_result: runJob.result_handle,
  analysis_content_result_id: runJob.content_result_id,
};

HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};

async function openRuntime() {
  const entry = await screen.findByRole("button", {
    name: /^(运行记录|切换模型)$/,
  });
  entry.focus();
  fireEvent.click(entry);
  return screen.findByRole("combobox", { name: "已保存的输入与结果" });
}

it("serializes only current form fields while preserving term and intercept priors", () => {
  const saved: RelationshipPlan["specification"] = {
    ...specification,
    intercept_prior: {
      ...specification.intercept_prior,
      center: -0.2,
      sd: 1.7,
    },
    terms: [
      ...specification.terms,
      {
        variable_id: "dplace:continuous",
        kind: "continuous",
        source_role: "society",
        source_declared_type: "continuous",
        label: "Original continuous measurement",
        source: specification.terms[0].source,
        representation_reason: "Original natural-unit comparison",
        transform: "identity",
        unit: "years",
        scale: {
          kind: "natural_unit",
          reference: 20,
          amount: 5,
          unit: "years",
        },
        prior: { version: "independent-gaussian-v1", center: 0.4, sd: 0.8 },
      },
    ],
  };
  const form = specificationForm(prepared, saved);
  const serialized = JSON.parse(JSON.stringify(form));
  for (const retired of ["x", "reference", "priorCenter", "priorSd"])
    expect(serialized).not.toHaveProperty(retired);
  expect(serialized.terms).toEqual(saved.terms);
  expect(serialized.terms[1].scale.reference).toBe(20);
  expect(serialized).toMatchObject({
    interceptCenter: "-0.2",
    interceptSd: "1.7",
    parameters: { spatial_range_km: "3000", mesh_globe: "8" },
  });
});

it("reads and stops inclusion separately, without replacing the original relationship focus or scroll", async () => {
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 1;
  });
  const queued = {
    ...runJob,
    id: "inclusion-job",
    kind: "inclusion" as const,
    status: "queued" as const,
    result_handle: null,
    content_result_id: null,
    input_job_id: inputJob.id,
    input_id: "input-id",
    generation: 8,
  };
  const stopped = { ...queued, status: "stopped" as const, generation: 9 };
  const mock = api(
    (call) => {
      if (call.path.endsWith("/jobs/inclusion-job/stop")) {
        mock.setJobs([stopped]);
        return json(stopped);
      }
      if (call.path.endsWith("/jobs/inclusion-job")) return json(stopped);
      return undefined;
    },
    [plan],
    [queued],
  );
  const h = harness(resultFocus);
  const runs = await openRuntime();
  const parent = h.view.container.querySelector(
    ".relationship-panel",
  ) as HTMLElement;
  parent.scrollTop = 420;
  fireEvent.scroll(parent);
  const before = h.changes.length;
  fireEvent.change(runs, { target: { value: queued.id } });
  await screen.findByRole("heading", { name: "纳入分析" });
  parent.scrollTop = 900;
  fireEvent.scroll(parent);
  expect(
    h.changes
      .slice(before)
      .some(
        (change) => "analysis_result" in change || "analysis_scroll" in change,
      ),
  ).toBe(false);
  const stopButton = screen.getByRole("button", {
    name: "停止纳入分析",
  }) as HTMLButtonElement;
  await waitFor(() => expect(stopButton.disabled).toBe(false));
  fireEvent.click(stopButton);
  await waitFor(() =>
    expect(
      mock.calls.find((call) => call.path.endsWith("/jobs/inclusion-job/stop"))
        ?.body,
    ).toMatchObject({ expected_generation: 8 }),
  );
  fireEvent.click(screen.getByText("返回原关系视图"));
  expect(parent.scrollTop).toBe(420);
  expect(
    screen.getByRole("heading", { name: inputView.outcome.name }),
  ).toBeTruthy();
  expect(
    mock.calls.some((call) =>
      /\/inclusions\/.*\/(start|checks\/start)$/.test(call.path),
    ),
  ).toBe(false);
});

it("stops with the actual generation and ignores the stale running receipt", async () => {
  const running = {
    ...runJob,
    status: "running" as const,
    generation: 9,
    result_handle: null,
    content_result_id: null,
  };
  const mock = api(
    (call) => {
      if (call.path.endsWith("/jobs/run-job/stop")) {
        mock.setJobs([{ ...running, status: "stopped", generation: 10 }]);
        return json(running);
      }
    },
    [plan],
    [running],
  );
  harness({ analysis_plan: "plan", analysis_revision: 1 });
  fireEvent.click(await screen.findByRole("button", { name: "停止数值运行" }));
  const runtime = await openRuntime();
  await within(runtime).findByRole("option", { name: /模型拟合.*已停止/ });
  expect(
    mock.calls.find((call) => call.path.endsWith("/stop"))?.body,
  ).toMatchObject({ expected_generation: 9 });
  expect(screen.queryByRole("button", { name: "停止数值运行" })).toBeNull();
});

it("reads and closes an original input source without creating a new input", async () => {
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
  const mock = api((call) =>
    call.path.endsWith("/location")
      ? json({
          input_id: "input-id",
          location: call.body?.location,
          value: "Original source retained",
          read_only: true,
        })
      : undefined,
  );
  const h = harness(inputFocus);
  act(() =>
    h.requestReading({
      kind: "relationship",
      focus: {
        ...inputFocus,
        analysis_result: null,
        analysis_content_result_id: null,
      },
      mode: "location",
      location,
      offset: 0,
      limit: 20,
      scroll: 0,
    }),
  );
  await screen.findByText(/Original source retained/);
  fireEvent.click(
    within(screen.getByRole("dialog")).getByLabelText("关闭窗口"),
  );
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(h.continuitySave).toHaveBeenCalled();
  expect(
    mock.calls.some(
      (c) =>
        c.path.endsWith("/inputs") ||
        c.path.endsWith("/runs") ||
        /\/relationships\/plans\/[^/]+\/start$/.test(c.path),
    ),
  ).toBe(false);
});

it("loads a newly selected result's own preparation within the same mounted workbench", async () => {
  const laterPreparation = { ...prepared, id: "later-preparation" };
  const laterResult = {
    ...ownedResult,
    plan: {
      ...plan,
      preparation: {
        ...plan.preparation,
        preparation_job_id: laterPreparation.id,
      },
    },
  };
  const mock = api(
    (call) => {
      if (call.path.includes("/results/")) return json(laterResult);
      if (call.path.endsWith("/preparations/later-preparation"))
        return json(laterPreparation);
    },
    [plan],
    [inputJob],
  );
  const h = harness(inputFocus);
  await waitFor(() =>
    expect(
      mock.calls.some((call) =>
        call.path.endsWith("/preparations/prepared-job"),
      ),
    ).toBe(true),
  );
  act(() => h.updateView(resultFocus));
  fireEvent.click(await screen.findByRole("button", { name: /^查看样本/ }));
  expect(
    await screen.findByRole("dialog", { name: "纳入分析的样本记录" }),
  ).toBeTruthy();
  expect(
    mock.calls.some((call) =>
      call.path.endsWith("/preparations/later-preparation"),
    ),
  ).toBe(true);
  expect(mock.calls.some((call) => call.path.endsWith("/preparations"))).toBe(
    false,
  );
});

it("rejects a preparation whose identity differs from the selected input binding", async () => {
  api(
    (call) =>
      call.path.endsWith("/preparations/prepared-job")
        ? json({ ...prepared, source_preparation_id: "different-source" })
        : undefined,
    [plan],
    [inputJob],
  );
  harness(inputFocus);
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("原准备资料身份"),
  );
  expect(screen.getByRole("button", { name: "重试读取" })).toBeTruthy();
});

it("retries only a failed predictive check and stops it without replacing the completed fit", async () => {
  let current: RelationshipJob = {
    ...runJob,
    generation: 8,
    predictive: {
      draws: 300,
      seed: 1,
      prior: "failed",
      posterior: "available",
      errors: { prior: "synthetic failure" },
    },
  };
  const mock = api(
    (call) => {
      if (call.path.endsWith("/jobs/run-job/predictive/prior/retry")) {
        current = {
          ...current,
          generation: 9,
          predictive: { ...current.predictive!, prior: "running" },
        };
        mock.setJobs([inputJob, current]);
        return json(current);
      }
      if (call.path.endsWith("/jobs/run-job/stop")) {
        current = {
          ...current,
          generation: 10,
          predictive: { ...current.predictive!, prior: "stopped" },
        };
        mock.setJobs([inputJob, current]);
        return json(current);
      }
    },
    [plan],
    [inputJob, current],
  );
  const h = harness(resultFocus);
  fireEvent.click(
    await screen.findByRole("button", { name: "重新运行先验预测检查" }),
  );
  await screen.findByText("先验预测检查执行中；原结果仍可阅读。");
  expect(
    screen.getByRole("heading", { name: inputView.outcome.name }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "停止数值运行" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "停止预测检查" }));
  await screen.findByRole("button", { name: "重新运行先验预测检查" });
  const writes = mock.calls.filter(
    (call) => call.method === "POST" && !call.path.endsWith("/continuity"),
  );
  expect(writes.map((call) => call.path)).toEqual([
    "/researches/research/relationships/jobs/run-job/predictive/prior/retry",
    "/researches/research/relationships/jobs/run-job/stop",
  ]);
  expect(writes[0].body).toMatchObject({
    expected_generation: 8,
    operation_id: expect.any(String),
  });
  expect(writes[1].body).toMatchObject({ expected_generation: 9 });
  expect(
    h.changes.every(
      (patch) =>
        patch.analysis_result === undefined ||
        patch.analysis_result === "result-handle",
    ),
  ).toBe(true);
  expect(
    screen.getByRole("heading", { name: inputView.outcome.name }),
  ).toBeTruthy();
});

it("reopens an existing result with its original revision after the current predictor changes", async () => {
  const changedPlan: RelationshipPlan = {
    ...plan,
    revision: 2,
    specification: {
      ...plan.specification,
      terms: [
        { ...plan.specification.terms[0], variable_id: "dplace:CHANGED" },
      ],
    },
  };
  const mock = api(undefined, [changedPlan]);
  const harnessed = harness({ analysis_plan: plan.id, analysis_revision: 2 });
  fireEvent.change(await openRuntime(), { target: { value: runJob.id } });
  await waitFor(() =>
    expect(harnessed.changes).toContainEqual(
      expect.objectContaining(resultFocus),
    ),
  );
  await waitFor(() =>
    expect(
      mock.calls.some((call) => call.path.includes("/results/result-handle")),
    ).toBe(true),
  );
  expect(
    mock.calls.some((call) => call.path.endsWith("/plans/plan?revision=1")),
  ).toBe(true);
  expect(mock.calls.filter((call) => call.method !== "GET")).toEqual([]);
});

it("keeps a single saved result inline without an unnecessary model selector", async () => {
  api();
  harness(resultFocus);
  await screen.findByRole("heading", { name: inputView.outcome.name });
  expect(
    screen.queryByRole("combobox", { name: "已保存的模型结果" }),
  ).toBeNull();
  expect(screen.getByText(/^已保存 ·/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "运行记录" })).toBeTruthy();
});

it("selects saved model results directly in the shared header with their original input identities", async () => {
  const other = {
    ...runJob,
    id: "other-saved-run",
    result_handle: "other-result",
    content_result_id: "other-content",
    input_job_id: "other-input-job",
    input_id: "other-input",
  };
  const mock = api(undefined, [plan], [inputJob, runJob, other]);
  const target = document.createElement("div");
  document.body.append(target);
  try {
    const h = harness(resultFocus, undefined, target);
    const selector = await screen.findByRole("combobox", {
      name: "已保存的模型结果",
    });
    expect(target.contains(selector)).toBe(true);
    expect(
      h.view.container.querySelector(".relationship-reading-identity"),
    ).toBeNull();
    expect(screen.queryByRole("dialog", { name: "运行记录" })).toBeNull();
    fireEvent.change(selector, { target: { value: other.id } });
    await waitFor(() =>
      expect(h.changes).toContainEqual(
        expect.objectContaining({
          ...resultFocus,
          analysis_result: other.result_handle,
          analysis_content_result_id: other.content_result_id,
          analysis_input_job: other.input_job_id,
          analysis_input_id: other.input_id,
        }),
      ),
    );
    expect(mock.calls.filter((call) => call.method !== "GET")).toEqual([]);
  } finally {
    target.remove();
  }
});

it("opens saved inputs and results from the runtime directory on request", async () => {
  const mock = api();
  const h = harness(resultFocus);
  await screen.findByRole("heading", { name: inputView.outcome.name });
  const selector = await openRuntime();
  const options = within(selector).getAllByRole("option");
  expect(options.map((option) => option.textContent)).toEqual([
    "选择已保存的输入或结果",
    expect.stringMatching(/原模型 · 分析输入.*输入已就绪/),
    expect.stringMatching(/原模型 · 模型结果.*执行成功/),
  ]);
  expect(screen.queryByRole("button", { name: "已有分析与结果" })).toBeNull();
  expect(screen.queryByRole("button", { name: "返回方案" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "分析任务与结果" })).toBeNull();
  expect(screen.getByRole("dialog", { name: "运行记录" })).toBeTruthy();
  expect(selector.textContent).not.toMatch(/· v\d|规格/);
  fireEvent.change(selector, { target: { value: inputJob.id } });
  await waitFor(() =>
    expect(h.changes).toContainEqual(
      expect.objectContaining({
        ...inputFocus,
        analysis_result: null,
        analysis_content_result_id: null,
      }),
    ),
  );
  await screen.findByText("已准备的分析输入与来源");
  expect(screen.queryByRole("dialog", { name: "运行记录" })).toBeNull();
  const inputRuntime = await openRuntime();
  expect(inputRuntime).toHaveProperty("value", inputJob.id);
  fireEvent.change(inputRuntime, { target: { value: runJob.id } });
  await screen.findByRole("heading", { name: inputView.outcome.name });
  expect(await openRuntime()).toHaveProperty("value", runJob.id);
  expect(mock.calls.filter((call) => call.method !== "GET")).toEqual([]);
});

it("keeps another running job out of the current result and exposes its stop only after selecting it", async () => {
  const other: RelationshipJob = {
    ...runJob,
    id: "other-run",
    status: "running",
    result_handle: null,
    content_result_id: null,
    created_at: "2026-10-10T01:30:00Z",
  };
  const mock = api(undefined, [plan], [inputJob, runJob, other]);
  const h = harness(resultFocus);
  await screen.findByRole("heading", { name: inputView.outcome.name });
  expect(screen.queryByText(/当前运行/)).toBeNull();
  expect(screen.queryByRole("button", { name: "停止数值运行" })).toBeNull();
  const selector = await openRuntime();
  expect(
    within(selector).getByRole("option", { name: /模型拟合.*01:30.*执行中/ }),
  ).toBeTruthy();
  fireEvent.change(selector, { target: { value: other.id } });
  await screen.findByRole("button", { name: "停止数值运行" });
  expect(await openRuntime()).toHaveProperty("value", other.id);
  expect(h.changes).toContainEqual(
    expect.objectContaining({
      analysis_input_job: inputJob.id,
      analysis_input_id: inputJob.input_id,
      analysis_result: null,
      analysis_content_result_id: null,
    }),
  );
  expect(mock.calls.filter((call) => call.method !== "GET")).toEqual([]);
});

it("reads saved numerical results after explanation failure while retaining the exact input and only recovering once", async () => {
  const mock = api();
  const h = harness(inputFocus);
  await screen.findByRole("heading", { name: inputView.outcome.name });
  expect(h.changes).toContainEqual(expect.objectContaining(resultFocus));
  expect(
    mock.calls.some((call) => call.path.includes("/results/result-handle")),
  ).toBe(true);
  const recovered = h.changes.filter(
    (patch) => patch.analysis_result === runJob.result_handle,
  ).length;
  act(() =>
    h.updateView({ analysis_result: null, analysis_content_result_id: null }),
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("heading", { name: inputView.outcome.name }),
    ).toBeNull(),
  );
  expect(
    h.changes.filter((patch) => patch.analysis_result === runJob.result_handle),
  ).toHaveLength(recovered);
  expect(mock.calls.filter((call) => call.method !== "GET")).toEqual([]);
});

it("opens a sealed fit while diagnostics are still running and retains it after stopping", async () => {
  let current: RelationshipJob = {
    ...runJob,
    status: "running",
    postprocessing_stage: "loo",
    updated_at: "phase-loo",
  };
  const mock = api(
    (call) => {
      if (call.path.endsWith("/jobs/run-job/stop")) {
        current = {
          ...current,
          status: "stopped",
          updated_at: "phase-stopped",
        };
        mock.setJobs([inputJob, current]);
        return json(current);
      }
    },
    [plan],
    [inputJob, current],
  );
  const h = harness(inputFocus);
  await screen.findByRole("heading", { name: inputView.outcome.name });
  expect(screen.getByText(/留一预测评分正在计算中/)).toBeTruthy();
  expect(h.changes).toContainEqual(expect.objectContaining(resultFocus));
  fireEvent.click(screen.getByRole("button", { name: "停止数值运行" }));
  await screen.findByText(/后续计算已停止/);
  expect(
    screen.getByRole("heading", { name: inputView.outcome.name }),
  ).toBeTruthy();
  await waitFor(() =>
    expect(
      mock.calls.filter((call) => call.path.includes("/results/result-handle"))
        .length,
    ).toBeGreaterThan(1),
  );
});

it("does not read or open a different analysis from global focus or a requested job", async () => {
  const { calls } = api(undefined, [plan], []);
  const h = harness(
    {
      ...inputFocus,
      analysis_plan: "other-plan",
      analysis_result: "other-result",
      analysis_content_result_id: "other-content",
    },
    "analysis-one",
  );
  await waitFor(() =>
    expect(calls.some((call) => call.path.endsWith("/relationships"))).toBe(
      true,
    ),
  );
  await act(async () =>
    h.requestJob({
      ...runJob,
      id: "other-run",
      plan_id: "other-plan",
      result_handle: "other-result",
    }),
  );
  expect(
    calls.some(
      (call) =>
        call.path.includes("other-result") || call.path.includes("other-plan"),
    ),
  ).toBe(false);
  expect(h.changes.some((patch) => patch.analysis_plan === "other-plan")).toBe(
    false,
  );
  await act(async () => h.updateView({ analysis_plan: "plan" }));
  expect(calls.some((call) => call.path.includes("other-result"))).toBe(false);
});
