import { describe, expect, it } from "vitest";
import type { Task } from "../features/assistant/taskState";
import type { CodeArtifact, CodeRunSummary } from "../shared/api/code";
import type { VisualizationSummary } from "../shared/api/visualizations";
import type { ResearchAnalysis } from "../shared/api/workspace";
import {
  selectResearchFollowingTargets,
  deliveredReading,
  type ResearchFollowingInput,
} from "./researchFollowing";

const earlier = "2026-10-24T01:00:00Z";

it("confirms only the actual edition or file on screen", () => {
  const report = { kind:"report", id:"second" } as const;
  expect(deliveredReading(report)).toBe(false);
  expect(deliveredReading(report, {kind:"report",report_id:"first"})).toBe(false);
  expect(deliveredReading(report, {kind:"report",report_id:"second"})).toBe(true);
  const file = {kind:"code", id:"run",artifact_name:"share.view.json"} as const;
  const selected = {kind:"code" as const, run_id:"run",artifact_name:file.artifact_name, selection_ids:["b"]};
  expect(deliveredReading(file, selected)).toBe(true);
  expect(deliveredReading(file, {...selected,artifact_name:"counts.csv"})).toBe(false);
  expect(deliveredReading({...file,id:"rerun"}, selected)).toBe(false);
});
const later = "2026-10-24T02:00:00Z";
const latest = "2026-10-24T03:00:00Z";
const artifact = (
  name = "figure.view.json",
  primary = false,
): CodeArtifact => ({
  name,
  origin: "execution",
  size: 200,
  sha256: "original-content-digest",
  media_type: "application/json",
  url: `/api/original/${name}`,
  view: {
    title: "保存的变量覆盖",
    description: "",
    primary,
    chart: {
      show_legend: true,
      kind: "bar",
      source: { artifact_name: "original.csv" },
      x: "group",
      y: "count",
    },
  },
});
const run = (patch: Partial<CodeRunSummary> = {}): CodeRunSummary => ({
  id: "code-1",
  research_id: "research-1",
  operation_id: "operation-1",
  title: "原始分析",
  language: "python",
  status: "succeeded",
  created_at: earlier,
  finished_at: later,
  artifacts: [artifact()],
  ...patch,
});
const visualization = (
  patch: Partial<VisualizationSummary> = {},
): VisualizationSummary => ({
  id: "domain-1",
  research_id: "research-1",
  created_at: earlier,
  title: "原保存领域图",
  material_ids: ["original-material"],
  view: "phylogeny",
  ...patch,
});
const analysis: ResearchAnalysis = {
  id: "analysis-1",
  title: "实际所属分析",
  question: "研究问题",
  common_sample_refs: [],
  code_run_ids: ["code-1"],
  visualization_ids: ["domain-1"],
};
const task = (patch: Partial<Task> = {}): Task =>
  ({
    id: "task-1",
    research_id: "research-1",
    created_at: earlier,
    updated_at: later,
    status: "running",
    partial_candidate_groups: [
      {
        branch: {
          id: "social",
          concept: "社会环境",
          rationale: "",
          queries: [],
        },
        status: "available",
        candidates: [{ measurement: { id: "EA001", sha256: "fixed-input" } }],
      },
    ],
    ...patch,
  }) as Task;
const select = (patch: Partial<ResearchFollowingInput> = {}) =>
  selectResearchFollowingTargets({
    researchId: "research-1",
    analyses: [],
    tasks: [],
    codeRuns: [],
    visualizations: [],
    ...patch,
  });

describe("saved research presentations", () => {
  it("links a ready comparison to its actual analysis while another calculation still runs", () => {
    const saved = run({ artifacts: [artifact("comparison.view.json")] });
    const product = {
      label: "查看共同样本比较图",
      target: {
        kind: "code" as const,
        id: saved.id,
        artifact_name: "comparison.view.json",
      },
    };
    const ready = select({
      analyses: [{ ...analysis, code_run_ids: [saved.id, "pending"] }],
      tasks: [
        task({ products: [product], partial_candidate_groups: [] }),
        task({
          id: "interpretation",
          products: [product],
          partial_candidate_groups: [],
        }),
      ],
      codeRuns: [
        saved,
        run({
          id: "pending",
          status: "running",
          finished_at: null,
          artifacts: [],
        }),
      ],
    });
    expect(ready).toMatchObject([
      {
        kind: "code",
        analysisId: analysis.id,
        position: { run_id: saved.id, artifact_name: "comparison.view.json" },
      },
    ]);
  });

  it("filters every inventory to the current research", () => {
    expect(
      select({
        tasks: [task({ research_id: "other" })],
        codeRuns: [run({ research_id: "other" })],
        visualizations: [visualization({ research_id: "other" })],
      }),
    ).toEqual([]);
  });

  it("uses only explicit ownership and leaves independent products independent", () => {
    const independent = select({
      codeRuns: [run()],
      visualizations: [visualization()],
    });
    expect(independent.every((value) => value.analysisId === undefined)).toBe(
      true,
    );
    const owned = select({
      analyses: [analysis],
      codeRuns: [run()],
      visualizations: [visualization()],
    });
    expect(owned.every((value) => value.analysisId === analysis.id)).toBe(true);
    expect(
      select({
        analyses: [analysis],
        codeRuns: [run({ id: "unlisted", analysis_id: analysis.id })],
      })[0].analysisId,
    ).toBe(analysis.id);
  });

  it("ignores failed, unfinished and empty code runs plus raw non-view files", () => {
    const raw = [
      "README.md",
      "original.csv",
      "broken.view.json",
      "report.html",
    ].map((name) => ({ ...artifact(name), view: null }));
    expect(
      select({
        codeRuns: [
          run({ status: "failed" }),
          run({ status: "running" }),
          run({ status: "stopped" }),
          run({ status: "timed_out" }),
          run({ artifacts: [] }),
          run({ artifacts: raw }),
        ],
      }),
    ).toEqual([]);
  });

  it("follows one saved table by exact run and file, leaving the choice between multiple tables to the reader", () => {
    const csv = (name: string) => ({
      ...artifact(name),
      view: null,
      media_type: "text/csv",
    });
    const link = (name: string, id = "code-1") => ({
      label: name,
      target: { kind: "code" as const, id, artifact_name: name },
    });
    const codeRuns = [
      run({ artifacts: [csv("intervals.csv"), csv("members.csv")] }),
    ];
    const linked = (products: NonNullable<Task["products"]>) =>
      select({
        tasks: [task({ products, partial_candidate_groups: [] })],
        codeRuns,
      });
    expect(linked([link("intervals.csv", "other-run")])).toEqual([]);
    expect(linked([link("intervals.csv")])).toMatchObject([
      {
        kind: "code",
        position: { run_id: "code-1", artifact_name: "intervals.csv" },
      },
    ]);
    expect(linked([link("intervals.csv"), link("members.csv")])).toEqual([]);
    expect(
      select({
        tasks: [
          task({
            products: [link("intervals.csv")],
            partial_candidate_groups: [],
          }),
        ],
        codeRuns: [run({ artifacts: [csv("intervals.csv"), artifact()] })],
      })[0],
    ).toMatchObject({
      kind: "code",
      position: { artifact_name: "figure.view.json" },
    });
  });

  it("selects the declared primary view before other files and preserves all native figures", () => {
    const values = select({
      codeRuns: [
        run({
          artifacts: [
            { ...artifact("README.md"), view: null },
            artifact("a-secondary.view.json"),
            artifact("z-primary.view.json", true),
            artifact("another.view.json"),
          ],
        }),
      ],
    });
    expect(values).toHaveLength(3);
    expect(values[0]).toMatchObject({
      kind: "code",
      title: "保存的变量覆盖",
      presentedAt: later,
      position: {
        kind: "code",
        run_id: "code-1",
        artifact_name: "z-primary.view.json",
      },
    });
  });

  it("allows saved image output as a fallback when no native view exists", () => {
    const image = {
      ...artifact("plot.svg"),
      media_type: "image/svg+xml",
      view: null,
    };
    expect(
      select({ codeRuns: [run({ artifacts: [image] })] })[0],
    ).toMatchObject({ kind: "code", position: { artifact_name: "plot.svg" } });
    expect(
      select({ codeRuns: [run({ artifacts: [image, artifact()] })] }),
    ).toHaveLength(1);
  });

  it("follows a newly completed figure while compute and status changes keep the existing figure", () => {
    const original = select({ codeRuns: [run()] });
    expect(
      select({
        codeRuns: [
          run(),
          run({ id: "next", created_at: latest, status: "running" }),
        ],
      }),
    ).toEqual(original);
    const values = select({
      codeRuns: [run(), run({ id: "next", finished_at: latest })],
    });
    expect(values[0]).toMatchObject({
      kind: "code",
      position: { run_id: "next" },
    });
  });

  it("finds a saved domain presentation without requiring an open or owning analysis", () => {
    expect(select({ visualizations: [visualization()] })[0]).toMatchObject({
      kind: "domain",
      title: "原保存领域图",
      analysisId: undefined,
      position: {
        kind: "visualization",
        visualization_id: "domain-1",
        reading: "phylogeny",
      },
    });
  });

  it("keeps explicit native and domain replacement families stable and reads the actual replacement", () => {
    const next = artifact();
    next.view!.replaces = { run_id: "code-1", artifact_name: next.name };
    const old = select({
      codeRuns: [run()],
      visualizations: [visualization()],
    });
    const values = select({
      codeRuns: [
        run(),
        run({ id: "code-2", finished_at: latest, artifacts: [next] }),
      ],
      visualizations: [
        visualization(),
        visualization({
          id: "domain-2",
          replaces: "domain-1",
          created_at: latest,
        }),
      ],
    });
    expect(values).toHaveLength(2);
    expect(values.map((value) => value.key).sort()).toEqual(
      old.map((value) => value.key).sort(),
    );
    expect(values.find((value) => value.kind === "code")).toMatchObject({
      position: { run_id: "code-2" },
    });
    expect(values.find((value) => value.kind === "domain")).toMatchObject({
      position: { visualization_id: "domain-2" },
    });
  });

  it("does not apply replacement links across explicit analysis ownership", () => {
    const next = artifact();
    next.view!.replaces = { run_id: "code-1", artifact_name: next.name };
    expect(
      select({
        codeRuns: [
          run({ analysis_id: "one" }),
          run({
            id: "code-2",
            analysis_id: "two",
            finished_at: latest,
            artifacts: [next],
          }),
        ],
      }),
    ).toHaveLength(2);
  });

  it("retains a sealed reading even if a later diagnostic failed or is incomplete", () => {
    const saved = run({ artifacts: [artifact("comparison.view.json")] });
    const before = select({ codeRuns: [saved] });
    const after = select({
      codeRuns: [
        saved,
        run({ id: "post", status: "failed", finished_at: latest }),
        run({ id: "other", status: "queued", finished_at: null }),
      ],
    });
    expect(after).toEqual(before);
    expect(after[0]).toMatchObject({
      position: { run_id: saved.id, artifact_name: "comparison.view.json" },
    });
  });
  it("does not reorder a saved result when only discussion is updated", () => {
    const first = task({ partial_candidate_groups: [] });
    const second = { ...first, updated_at: latest };
    const runs = [run(), run({ id: "independent", finished_at: earlier })];
    expect(select({ codeRuns: runs, tasks: [second] })).toEqual(
      select({ codeRuns: runs, tasks: [first] }),
    );
  });

  it("offers candidate groups before figures exist with a stable key across task updates", () => {
    const original = select({ tasks: [task()] });
    expect(original[0]).toMatchObject({
      kind: "candidates",
      title: "社会环境",
      taskId: "task-1",
      groupId: "social",
    });
    expect(select({ tasks: [task({ updated_at: latest })] })).toEqual(original);
    const nextTask = task({ id: "task-2", created_at: latest });
    const revised = select({ tasks: [task(), nextTask] });
    expect(revised).toHaveLength(1);
    expect(revised[0]).toMatchObject({
      key: original[0].key,
      taskId: "task-2",
    });
    expect(select({ codeRuns: [run()], tasks: [nextTask] })[0].kind).toBe(
      "candidates",
    );
  });

  it("uses a newly appearing group's first observation without treating later tool receipts as new candidates", () => {
    const discovered = {
      tasks: [task()],
      codeRuns: [run()],
      candidateFirstSeenAt: { "candidates:social": latest },
    };
    const original = select(discovered);
    expect(original[0]).toMatchObject({
      kind: "candidates",
      presentedAt: latest,
    });
    expect(
      select({
        ...discovered,
        tasks: [task({ updated_at: "2026-10-24T04:00:00Z" })],
      }),
    ).toEqual(original);
    expect(select({ tasks: [task()], codeRuns: [run()] })[0].kind).toBe("code");
  });

  it("ignores candidate groups without actual saved matches", () => {
    const empty = task();
    empty.partial_candidate_groups![0].candidates = [];
    expect(select({ tasks: [empty] })).toEqual([]);
  });
});

it("keeps saved candidates discoverable after completion with an empty final candidate list", () => {
  const saved = task({
    status: "succeeded",
    result: { candidate_groups: [] },
  });
  expect(select({ tasks: [saved] })).toMatchObject([
    { kind: "candidates", taskId: saved.id, groupId: "social" },
  ]);
  saved.result!.candidate_groups = [
    {
      ...saved.partial_candidate_groups![0],
      candidates: [],
      status: "no_matches",
    },
  ];
  expect(select({ tasks: [saved] })).toEqual([]);
});
