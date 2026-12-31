// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../shared/api/generated";
import * as client from "../shared/api/client";
import { workspaceApi } from "../shared/api/workspace";
import { material } from "../test/materials";
import type { TableActions } from "./TableBrowser";
import type { SavedSample } from "./tableInputs";
import { AnalysisInputs } from "./AnalysisInputs";
import { useMaterialRelations } from "./materialRelations";
import { useMaterialDesk } from "./useMaterialDesk";

type S = components["schemas"];
const ref = "sample:private";
const subset = ref + "/exact_glottocode";
const sample: SavedSample = {
  sample_ref: ref,
  unit: "language_society_pair",
  count: 530,
  language_count: 447,
  society_count: 530,
  exact_count: 409,
  exact_language_count: 397,
  counterfactual: false,
  columns: [
    { id: "c", name: "名词双数", measurement_id: "grambank:GB043", unit: "language" },
    { id: "g", name: "继承", measurement_id: "dplace:EA076", unit: "society" },
  ],
  matching: {
    selection: "explicit",
    language_source: "grambank",
    population_id: "p",
    matching_id: "m",
    society_collection_id: "ea",
  },
};
const reading: S["SampleReading"] = {
  weighting: "equal_language_within_group",
  design: { design_ref: "design:secret", use: "名词双数" },
  estimate: {
    part: "comparison_event",
    outcome_id: "c",
    category: "GB043-1",
    allocation_scope: "sample",
    retain_parent_weights: true,
    contrast: { column: "g", reference: "EA076-7", comparison: "EA076-1" },
  },
};
const file = { run_id: "r1", artifact_name: "detail.csv" };
const links: S["SampleLinks"] = {
  analyses: [
    {
      analysis_id: "a",
      title: "共同分析",
      attached_refs: [ref],
      questions: [
        {
          question_id: "q1",
          text: "不同计权有何影响？",
          purpose: "作为初始比较",
          role: "reference",
          table: file,
        },
        {
          question_id: "q2",
          text: "重分权重后呢？",
          purpose: "核对限制后的贡献",
          role: "check",
          table: { ...file, run_id: "r2" },
        },
      ],
    },
    { analysis_id: "b", title: "只关联", attached_refs: [ref], questions: [] },
  ],
  runs: [
    {
      analysis_id: "a",
      run_id: "r1",
      status: "succeeded",
      title: "两组比较",
      weighting: "说明中的计权",
      inputs: [
        {
          kind: "common_sample",
          name: "pairs",
          sample_ref: subset,
          weighting: reading.weighting,
          sample_reading: reading,
          selected_rows: 409,
          outputs: [{ name: "detail.csv", selected_rows: 18 }],
        },
      ],
    },
    {
      analysis_id: "a",
      run_id: "r2",
      status: "succeeded",
      title: "用中间表复核",
      sample_selection: "选取前两行",
      inputs: [
        {
          kind: "artifact",
          name: "data",
          sample_ref: subset,
          source: file,
          selected_rows: 2,
          outputs: [{ name: "detail.csv", source_rows_column: "source_rows" }],
        },
        {
          kind: "common_sample",
          name: "supplement",
          sample_ref: ref,
          weighting: "members",
          outputs: [],
        },
      ],
    },
    {
      analysis_id: null,
      run_id: "r3",
      title: "只引资料",
      status: "succeeded",
      inputs: [{ kind: "value", sample_ref: ref, name: "memo", outputs: [] }],
    },
    {
      analysis_id: null,
      run_id: "r4",
      title: "未计算",
      status: "failed",
      inputs: [
        {
          kind: "pairing_scenario",
          sample_ref: ref,
          name: "choice",
          scenario_ref: "trial",
          outputs: [],
        },
      ],
    },
  ],
};
function setup(data = links, samples = [sample]) {
  const api = vi
    .spyOn(client, "request")
    .mockImplementation(async (url) =>
      url.endsWith("/materials/uses") ? data : { samples },
    );
  const actions: TableActions = {
    research: "study",
    refresh: "revision",
    canApply: false,
    apply: vi.fn(),
    open: vi.fn(),
    browse: vi.fn(),
  };
  return { api, actions };
}
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("reuses a completed material lookup on the way to analysis, until the research changes", async () => {
  const { api, actions } = setup();
  const source = material({ id: "grambank:GB043", sha256: "source" }, "名词双数");
  function Lookup({ revision }: { revision: string }) {
    const desk = useMaterialDesk();
    const { inputs } = useMaterialRelations(desk, [], "study", revision);
    return desk.located
      ? inputs && <>
          <button onClick={desk.expand}>展开用途</button>
          <button onClick={desk.leave}>进入分析</button>
        </>
      : <>
          <button onClick={() => desk.reveal({ ...source, adoption: { id: source.id, digest: "version" } })}>查看用途</button>
          {desk.mode === "below" && <AnalysisInputs research="study" analysisId="a" questionId="q1"
            actions={{ ...actions, refresh: revision, inputs }} />}
        </>;
  }
  const view = render(<Lookup revision="one" />);
  fireEvent.click(screen.getByText("查看用途"));
  fireEvent.click(await screen.findByText("展开用途"));
  expect(screen.getByText("进入分析")).toBeTruthy();
  fireEvent.click(await screen.findByText("进入分析"));
  expect(await screen.findByText("作为初始比较")).toBeTruthy();
  expect(api).toHaveBeenCalledTimes(2);
  view.rerender(<Lookup revision="two" />);
  expect(screen.queryByText("作为初始比较")).toBeNull();
  expect(await screen.findByText("作为初始比较")).toBeTruthy();
  expect(api).toHaveBeenCalledTimes(4);
});

it("allows multiple uses of one run in a single question to reopen different original rows", async () => {
  const data = structuredClone(links);
  const analysis = data.analyses![0];
  const original = analysis.questions![0];
  analysis.questions = [
    { ...original, table: { ...file, row_indices: [6] } },
    { ...original, role: "check", purpose: "仅比较至少两种语言的语系", table: { ...file, row_indices: [7] } },
  ];
  const { actions } = setup(data);
  render(<AnalysisInputs research="study" actions={actions} analysisId="a" questionId="q1" />);
  for (const number of [7, 8]) {
    fireEvent.click(await screen.findByRole("button", { name: new RegExp("detail.csv.*第 " + number + " 行") }));
    expect(actions.browse).toHaveBeenLastCalledWith({
      kind: "run", id: "r1", artifact: "detail.csv", row_indices: [number - 1],
    });
  }
});

it("scopes analysis and explicit question independently and preserves the exact contribution reading", async () => {
  const { api, actions } = setup();
  const props = { research: "study", actions };
  const view = render(<AnalysisInputs {...props} />);
  expect(api).not.toHaveBeenCalled();
  view.rerender(<AnalysisInputs {...props} analysisId="a" questionId="q1" />);
  expect(await screen.findByText("作为初始比较")).toBeTruthy();
  expect(screen.queryByText("核对限制后的贡献")).toBeNull();
  expect(screen.queryByText("只引资料")).toBeNull();
  expect(screen.getByText("两组比较").closest("details")?.open).toBe(true);
  expect(screen.getByText("用中间表复核").closest("details")?.open).toBe(false);
  const direct = within(screen.getByText("两组比较").closest("details")!);
  expect(direct.getByText("409 行")).toBeTruthy();
  expect(direct.getByText("取其中 18 行")).toBeTruthy();
  expect(direct.getByText(/说明中的计权/)).toBeTruthy();
  fireEvent.click(
    direct.getByRole("button", { name: /比较组分子.*组内语言条目等权.*沿用原权重.*仅精确匹配/ }),
  );
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "sample", id: subset, reading });
  fireEvent.click(direct.getByRole("button", { name: /原表\s+Grambank GB043 × D-PLACE EA076/ }));
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "sample", id: ref });
  fireEvent.click(direct.getByRole("button", { name: "核对配对" }));
  expect(actions.open).toHaveBeenLastCalledWith(sample, true);
  expect(actions.apply).not.toHaveBeenCalled();
  view.rerender(<AnalysisInputs {...props} analysisId="a" questionId="q2" />);
  expect(screen.getByText("用中间表复核").closest("details")?.open).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "核对限制后的贡献" }));
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "analysis", id: "a", questionId: "q2" });
  expect(api).toHaveBeenCalledTimes(2);
  expect(document.body.textContent).not.toMatch(/sample:private|design:secret/);
});

it("keeps each derived file tied to the correct run and never infers its upstream weights", async () => {
  const { actions } = setup();
  render(<AnalysisInputs research="study" actions={actions} runId="r2" questionId="q1" />);
  await screen.findByText("用中间表复核");
  expect(screen.queryByText("两组比较")).toBeNull();
  expect(screen.queryByText(/组内语言条目等权|说明中的计权/)).toBeNull();
  expect(screen.getByText(/来自另一次运行/)).toBeTruthy();
  const current = within(screen.getByText("用中间表复核").closest("details")!);
  expect(current.getByText("上游产物")).toBeTruthy();
  expect(current.getByText("未注明计算用途")).toBeTruthy();
  expect(current.getByText("按 source_rows 列回查原行")).toBeTruthy();
  const files = current.getAllByRole("button", { name: "detail.csv" });
  fireEvent.click(files[0]);
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: "r1", artifact: "detail.csv" });
  fireEvent.click(files[1]);
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: "r2", artifact: "detail.csv" });
  fireEvent.click(current.getByRole("button", { name: "核对运行与脚本" }));
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: "r2" });
});

it("leaves the question unselected, and never fills a missing run or question from a different one", async () => {
  const { actions } = setup();
  const props = { research: "study", actions, analysisId: "a" };
  const view = render(<AnalysisInputs {...props} />);
  const summary = await screen.findByText("2 个问题共用这项分析");
  expect(summary.closest("details")?.open).toBe(false);
  fireEvent.click(summary);
  expect(screen.getByRole("button", { name: "作为初始比较" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "核对限制后的贡献" })).toBeTruthy();
  view.rerender(<AnalysisInputs {...props} questionId="unrelated" />);
  expect(screen.getByText(/当前问题没有注明/)).toBeTruthy();
  expect(screen.queryByText("作为初始比较")).toBeNull();
  view.rerender(<AnalysisInputs {...props} runId="missing" />);
  expect(screen.getByText(/本次运行没有可回查/)).toBeTruthy();
  expect(screen.queryByText("两组比较")).toBeNull();
  view.rerender(<AnalysisInputs {...props} analysisId="b" />);
  expect(screen.getByText(/分析关联了以下样本/)).toBeTruthy();
  expect(screen.queryByText("用中间表复核")).toBeNull();
  expect(actions.browse).not.toHaveBeenCalled();
});

it("separates plain citations from unbound pairing trials with no analysis owner", async () => {
  const { actions } = setup();
  const view = render(<AnalysisInputs research="study" actions={actions} runId="r3" />);
  expect(await screen.findByText("仅引用")).toBeTruthy();
  view.rerender(<AnalysisInputs research="study" actions={actions} runId="r4" />);
  expect(screen.getByText(/仅挂载，未注明计算用途/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "配对试算" }));
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "sample", id: ref, scenario: "trial" });
});

const dual = material({ id: "grambank:GB043", sha256: "v1" }, "名词双数");
const adoption = { id: dual.id, digest: "retained" };
const mounted: S["MaterialRunInput"] = { name: "dual", adoption, title: dual.name };
it("traces each original version through one intermediate table without inventing a sample", async ({ onTestFinished }) => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = vi.fn();
    onTestFinished(() => { Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal"); });
  }
  const originals: S["OriginalRunInput"][] = [
    { title: "同名表", name: "records", target: { kind: "knowledge", id: "edition" } },
    { title: "同名表", name: "records", target: { kind: "upload", id: "upload", version: "v1" } },
  ];
  const source = { run_id: "earlier", artifact_name: "merged.csv" };
  const run = {
    ...materialRun([]),
    originals: originals.map((item) => ({ ...item, source, outputs: [{ name: "totals.csv" }] })),
  };
  const { actions, api } = setup({ runs: [run] }, []);
  render(<AnalysisInputs research="study" actions={actions} runId="current" />);
  expect(await screen.findByText("注明用于 1 项输出")).toBeTruthy();
  const buttons = (name: RegExp) => screen.getAllByRole("button", { name });
  fireEvent.click(buttons(/经中间表 merged/)[0]);
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: "earlier", artifact: "merged.csv" });
  fireEvent.click(buttons(/注明用于 totals/)[0]);
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: "current", artifact: "totals.csv" });
  for (const [index, label] of [/编码表.*同名表/, /上传原件.*同名表/].entries()) {
    api.mockReturnValueOnce(new Promise(() => {}));
    fireEvent.click(buttons(label)[0]);
    const [path, options] = api.mock.calls.at(-1)!;
    expect(path).toBe("/researches/study/evidence/trace");
    expect(JSON.parse(String(options?.body))).toEqual(originals[index].target);
    fireEvent.click(document.querySelector("dialog button.close")!);
  }
});

function materialRun(materials: S["MaterialRunInput"][]): S["SampleRun"] {
  return {
    run_id: "current", title: "统计双数", status: "succeeded", analysis_id: null,
    inputs: [], materials,
  };
}

it("opens the frozen interpretation of a material-only run, even if a namesake and a revision exist", async () => {
  const { actions } = setup({ runs: [materialRun([mounted])] }, []);
  const versions = [
    { ...adoption, id: "namesake" },
    { ...adoption, digest: "new" },
    adoption,
  ];
  const readings = vi.spyOn(workspaceApi, "materialReadings").mockResolvedValue(
    versions.map(version => ({
      material: { ...dual, id: version.id, adoption: version },
      source_declaration: false,
      interpretation: version === adoption ? "仅指名词上的双数" : "其他判读",
    })),
  );
  render(<AnalysisInputs research="study" actions={actions} runId="current" />);
  expect(await screen.findByText(dual.name)).toBeTruthy();
  expect(screen.getByText(mounted.name)).toBeTruthy();
  expect(screen.getByText("统计双数").textContent).toMatch(/仅挂载/);
  expect(screen.queryByRole("button", { name: /原表/ })).toBeNull();
  expect(readings).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText(/判读与范围/));
  expect(await screen.findByText(/仅指名词上的双数/)).toBeTruthy();
  expect(screen.queryByText(/其他判读/)).toBeNull();
  expect(readings).toHaveBeenCalledWith("study", [adoption], expect.any(AbortSignal));
  expect(actions.browse).not.toHaveBeenCalled();
});

it("opens an intermediate and its same-named output in their own runs, and stdout on the run itself", async () => {
  const run = materialRun([
    { ...mounted, source: file, outputs: [{ name: file.artifact_name }, { name: "stdout" }] },
  ]);
  const { actions } = setup({ runs: [run] }, []);
  render(<AnalysisInputs research="study" actions={actions} runId={run.run_id} />);
  await screen.findByText(run.title);
  fireEvent.click(screen.getByRole("button", { name: /中间表.*detail\.csv/ }));
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: file.run_id, artifact: file.artifact_name });
  fireEvent.click(screen.getByRole("button", { name: /用于.*detail\.csv/ }));
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: run.run_id, artifact: file.artifact_name });
  fireEvent.click(screen.getByRole("button", { name: /标准输出|stdout/ }));
  expect(actions.browse).toHaveBeenLastCalledWith({ kind: "run", id: run.run_id });
  expect(actions.apply).not.toHaveBeenCalled();
});
