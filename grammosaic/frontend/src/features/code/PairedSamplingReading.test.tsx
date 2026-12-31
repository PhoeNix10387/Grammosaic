// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact, type ResultSource, type ScientificReading } from "../../shared/api/code";
import { SavedCodeArtifact } from "./CodeRunsPanel";
import { readResampling } from "./resampling";
import { SamplingResultView } from "./SamplingResultView";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function artifact(name: string): CodeArtifact {
  return {
    name, sha256: "hash-" + name, url: codeApi.fileUrl("s", "r", name),
    size: 10, origin: "execution", media_type: name.endsWith(".csv") ? "text/csv" : "application/json",
  };
}

const draws = artifact("language.draws.csv");
const members = artifact("language.members.csv");
const design = artifact("language.sampling.json");
const reading = {
  ...artifact("language.science.json"),
  science: { title: "两组差异", count: 3, kinds: { resampling: 3 }, unassigned: 0, restricted: 2, unreadable: 0 },
};
const sample = { researchId: "s", runId: "r", artifact: draws, members, design };
const schemes = ["原方案", "对照方案", "方案差"];

// compare_sensitivity on three languages, values A=[0], B=[0,1]. The two
// schemes are identical. Keeping A fixed removes it from the random frame.
function files(fixed = false) {
  const names = fixed ? ["乙", "丙"] : ["甲", "乙", "丙"];
  const frame = "language_name,language_id,unit_key\n" +
    names.map((name, i) => [name, "lang:" + i, i].join(",")).join("\n");
  const positions = fixed ? ["1,1", "1,0", "0,0"] : ["1,1,2", "2,0,0", "2,2,0"];
  const series = ["scheme,draw,quantity,estimate,reason,member_rows,repeat,attempt,state"];
  const support = {
    shared_languages: 0,
    weight_scope: {input_rows: 4, contributing_rows: 3,
      excluded: {other_group: {rows: 1, shared_languages: 1}}},
    arms: ["A", "B"].map((group, i) => ({
      group, languages: i + 1, observations: null, contributing_rows: i + 1, weight_denominator: (i + 1) * 0.75,
      unknown_language_rows: 0, fixed: fixed && i === 0, largest_language_share: 1 / (i + 1),
    })),
  };
  const designs = ["baseline", "alternative", "delta"].map((endpoint, i) => {
    const difference = endpoint === "delta";
    const scheme = schemes[i];
    for (const [j, rows] of positions.entries()) {
      const failed = !fixed && j === 0;
      const reason = difference ? "baseline.reference|alternative.reference" : endpoint + ".reference";
      const value = difference ? 0 : fixed ? [1, 0.5, 0][j] : 1;
      series.push([scheme, j + 1 + "-1", "两组均值差", failed ? "" : value, failed ? reason : "",
        '"[' + rows + ']"', j + 1, 1, failed ? "not_estimable" : "estimated"].join(","));
    }
    return {
      scheme, target: difference ? "对照方案减原方案" : "B 减 A",
      design: {
        repeats: 3, unit: "language_id", seed: fixed ? 0 : 1, replacement: true, allocation: [],
        inference: {
          endpoint, observed: difference ? 0 : 0.5, confidence_level: 0.95,
          reference_mode: fixed ? "fixed" : "resampled",
          support: difference ? { baseline: support, alternative: support } : { [endpoint]: support },
          interval: fixed && !difference ? [0.025, 0.975] : null,
          interpretation: difference ? "identity" : fixed ? "percentile" : "insufficient_independent_units",
        },
      },
      summary: {
        units: names.length, strata: 1, attempts: 3, estimated: fixed ? 3 : 2, accepted: 3,
        rejected: 0, not_estimable: fixed ? 0 : 1, without_sample: 0,
        mandatory_in_proposal: 0, zero_chance_in_proposal: 0, never_in_accepted: 0,
      },
      units: names.map((_, j) => ({
        unit: "lang:" + j, rows: [j], stratum: [], proposal_status: "variable",
        proposal_inclusion: fixed ? 0.75 : 19 / 27,
      })),
    };
  });
  return { frame, plan: JSON.stringify({ designs }), text: series.join("\n") };
}

function serve(fixed = false) {
  const { frame, plan, text } = files(fixed);
  return vi.spyOn(codeApi, "text").mockImplementation(async url => {
    if (url === members.url) return frame;
    if (url === design.url) return plan;
    if (url.endsWith("/" + draws.name)) return text;
    throw new Error(url);
  });
}

it("counts each ordered language draw once and separates unsupported intervals from identical estimates", async () => {
  serve();
  render(<SamplingResultView {...sample} />);
  expect(await screen.findByText("3 项估计共用 3 轮语言重抽")).toBeTruthy();
  expect(screen.getAllByText("2 / 3 次得到估计")).toHaveLength(3);
  expect(screen.getAllByText("原记录估计 0.5。")).toHaveLength(2);
  expect(screen.getAllByText(/至少一侧不足两种语言/)).toHaveLength(2);
  expect(screen.getByText(/相减必为零/)).toBeTruthy();
  expect(screen.queryByText(/重抽区间为/)).toBeNull();
  fireEvent.click(screen.getAllByText("1 次已取样，无法估计，查看原因")[0]);
  expect(screen.getByText("原方案的参照组没有可用于估计的记录。")).toBeTruthy();
});

it("does not equate row counts with paired draws or accept an inconsistent success count", () => {
  const { text, plan, frame } = files();
  expect(readResampling(text.replace("[1,1,2]", "[1,2,1]"), frame, plan).sharedRounds).toBe(0);
  expect(() => readResampling(text, frame, plan.replace('"estimated":2', '"estimated":3'))).toThrow(/抽样设计/);
});

it("locates a saved subset in the original table without assigning the whole design's interval to it", async () => {
  serve(true);
  const focus = vi.fn();
  render(<SamplingResultView {...sample} rowIndices={[1, 4, 7]} onReference={focus} />);
  expect(await screen.findByText("3 组结果，共 3 条抽样记录")).toBeTruthy();
  expect(screen.queryByText(/重抽区间为|相减必为零/)).toBeNull();
  expect(focus).toHaveBeenLastCalledWith({ kind: "code", run_id: "r", artifact_name: draws.name, row_indices: [1] });
  fireEvent.click(screen.getByText("成员入样频率"));
  expect(screen.getByText(/当前选中的 1 轮取得样本/).textContent).toContain("频率不代表完整抽样设计");
  fireEvent.change(screen.getByLabelText("查找对象或组别"), { target: { value: "丙" } });
  const table = within(screen.getByRole("table", { name: "设计机会与实际入样" }));
  expect(table.getByText("丙")).toBeTruthy();
  expect(table.getByText("100%")).toBeTruthy();
  expect(table.queryByText("乙")).toBeNull();
});

function openReading(change?: (source: ResultSource) => ResultSource) {
  const source = (file: CodeArtifact, role: string, pointer?: string): ResultSource =>
    ({ role, run_id: "r", artifact_name: file.name, sha256: file.sha256, pointer });
  const items: ScientificReading["items"] = schemes.map((key, position) => ({
    key, label: key, position, kind: "resampling", values: { point: position === 2 ? 0 : 0.5 },
    fields: { point: "point" }, references: [], diagnostics: [],
    source: source(design, "original", "/designs/" + position + "/summary"),
    relations: [
      source(design, "design", "/designs/" + position + "/design"),
      source(draws, "draws"), source(members, "members"),
    ].map(link => change ? change(link) : link),
  }));
  vi.spyOn(codeApi, "results").mockResolvedValue({
    name: reading.name, title: reading.science.title, run_id: "r", items, unassigned: [], unreadable: [],
  });
  const read = serve(true);
  const focus = vi.fn();
  render(<SavedCodeArtifact researchId="s" runId="r" artifact={reading}
    siblings={[members, design, draws, reading]} onReference={focus} />);
  return { read, focus };
}

it("opens only the chosen paired estimate from its saved reading and restores the reference", async () => {
  const { read, focus } = openReading();
  fireEvent.click(await screen.findByRole("button", { name: /^对照方案/ }));
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("核查计算依据"));
  expect(screen.getByRole("button", { name: "计算设计" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "参与记录" })).toBeTruthy();
  expect(screen.getAllByTitle(draws.name)).toHaveLength(1);
  fireEvent.click(screen.getByText("查看抽样轮次与成员"));
  const view = within(await screen.findByRole("region", { name: "抽样结果" }));
  expect(view.getByRole("button", { name: "对照方案" })).toBeTruthy();
  expect(view.queryByRole("button", { name: "原方案" })).toBeNull();
  expect(view.getByText(/固定实测参照值/).textContent).toContain("95% 重抽区间为 0.025 至 0.975");
  fireEvent.click(view.getByText("查看各组的语言数与权重"));
  expect(view.getByText("参照 A（固定）")).toBeTruthy();
  expect(view.getByTitle("0.75")).toBeTruthy();
  expect(view.getByText(/3 条用于估计/).textContent).toContain("1 种语言在比较的两组以外也有记录");
  fireEvent.change(view.getByLabelText("查看轮次"), { target: { value: "4" } });
  expect(focus).toHaveBeenLastCalledWith({ kind: "code", run_id: "r", artifact_name: draws.name, row_indices: [4] });
  fireEvent.click(view.getByText("本轮成员名单"));
  fireEvent.click(view.getByRole("button", { name: "对照方案" }));
  expect(view.getByLabelText("查看轮次")).toHaveProperty("value", "4");
  expect(focus).toHaveBeenLastCalledWith({ kind: "code", run_id: "r", artifact_name: draws.name, row_indices: [4] });
  expect(view.getByText("乙")).toBeTruthy();
  expect(view.queryByText("甲")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "返回逐项结果" }));
  expect(focus).toHaveBeenLastCalledWith({ kind: "code", run_id: "r", artifact_name: reading.name });
  expect(screen.getByRole("button", { name: /^对照方案/ }).getAttribute("aria-pressed")).toBe("true");
});

it("never substitutes another scheme when a named estimate has no draw records", async () => {
  serve(true);
  render(<SamplingResultView {...sample} scheme="备选方案三" />);
  expect((await screen.findByRole("alert")).textContent).toContain("找不到这项估计对应的抽样方案");
  expect(screen.queryByRole("region", { name: "抽样结果" })).toBeNull();
});

const unrelated: [string, Partial<ResultSource>][] = [
  ["members", { run_id: "other-run" }],
  ["design", { sha256: "changed" }],
  ["draws", { row_indices: [1] }],
];
it.each(unrelated)("does not join an unrelated or partial %s source to the full design", async (role, conflict) => {
  const { read } = openReading(src => src.role === role ? { ...src, ...conflict } : src);
  const page = vi.spyOn(codeApi, "table").mockImplementation(async (_, __, ___, query) => {
    const indices = query.row_indices ?? [0, 1, 2];
    return {
      columns:["draw"], rows:indices.map(i => [String(i)]), row_indices:indices,
      sha256:query.sha256, total_rows:3, count:indices.length, offset:0, deferred:[],
    };
  });
  const raw = await screen.findByRole("button", { name: "查看抽样原表" });
  expect(screen.getAllByTitle(draws.name)).toEqual([raw]);
  fireEvent.click(raw);
  expect(await screen.findByRole("link", { name: "下载 " + draws.name })).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  expect(page).toHaveBeenCalledOnce();
  expect(page).toHaveBeenCalledWith("s", "r", draws.name,
    expect.objectContaining({sha256: draws.sha256, row_indices: conflict.row_indices}), expect.any(AbortSignal));
  expect(screen.queryByLabelText("抽样结果")).toBeNull();
});
