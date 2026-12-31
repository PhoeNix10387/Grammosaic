// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import { SavedCodeArtifact } from "./CodeRunsPanel";
import { samplingDesignText } from "../../shared/samplingArtifacts";
import { SamplingResultView } from "./SamplingResultView";
import { parsePosterior } from "./PosteriorDraws";
import { inclusionCounts, readResampling, samplingScale } from "./resampling";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";

const frame = "language,glottocode\nA,aaaa1111\nB,bbbb1111\nC,cccc1111";
const rows =
  'scheme,draw,quantity,estimate,reason,member_rows,baseline,neutral\na,1,平均差,-0.1,,"[2,0,2]",0.2,0\na,2,平均差,0.2,,[1],0.2,0\nb,1,平均差,,地区名额不足,[],0.2,0';
function artifact(name: string): CodeArtifact {
  return {
    name,
    url: "/" + name,
    sha256: name,
    media_type: "text/csv",
    size: 100,
    origin: "execution",
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("keeps raw sampling downloads together and exposes a single source menu for both CSVs", async () => {
  vi.spyOn(codeApi, "text").mockImplementation(async (url) => url.includes(".draws.") ? rows : frame);
  const saved = (name:string) => ({...artifact(name),url:codeApi.fileUrl("s","r",name)});
  const draws = saved("x.draws.csv"), members = saved("x.members.csv");
  const table = (count?: number) => <SamplingResultView researchId="s" runId="r"
    artifact={{ ...draws, session_link_count: count }} members={{ ...members, session_link_count: 1 }} />;
  const view = render(table());
  const menu = await screen.findByText("连同来源下载");
  expect(screen.getByRole("note").textContent).toMatch(/^成员表中的短引用/);
  view.rerender(table(2));
  expect(screen.getByRole("note").textContent).toMatch(/^各轮结果和成员表中的短引用/);
  expect(screen.getByRole("link", {name:"下载各轮结果"}).getAttribute("href")).toBe(draws.url);
  expect(screen.getByRole("link", {name:"下载成员表"}).getAttribute("href")).toBe(members.url);
  fireEvent.click(menu);
  expect(screen.getByRole("button", {name:"各轮结果和来源"})).toBeTruthy();
  const source=screen.getByRole("button", {name:"成员表和来源"});
  fireEvent.keyDown(source,{key:"Escape"});
  expect(menu.closest("details")?.open).toBe(false);
  expect(document.activeElement).toBe(menu);
});

it("keeps source row identity, multiplicity and missed quotas on a shared scale", () => {
  const result = readResampling(rows, frame);
  expect(result.draws[0].members).toEqual([2, 0, 2]);
  expect(inclusionCounts(result.draws, result.frame.length)).toEqual([1, 1, 1]);
  expect(result.draws[2].estimate).toBeNull();
  const scale = samplingScale(result.draws, [result.baseline, result.neutral])!;
  expect(scale.bin(-0.1)).toBe(0);
  expect(scale.bin(0.2)).toBe(scale.bins - 1);
  expect(() => readResampling(rows.replace("[1]", "[3]"), frame)).toThrow(
    /成员表/,
  );
});

it("opens the saved draw selection at its original row and can discuss a failed attempt", async () => {
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.includes(".draws.") ? rows : frame,
  );
  render(
    <SamplingResultView
      researchId="r"
      runId="run"
      artifact={artifact("contrast.draws.csv")}
      members={artifact("contrast.members.csv")}
      rowIndices={[2]}
    />,
  );
  expect(await screen.findByText("地区名额不足")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /地图与谱系/ })).toBeNull();
  const attached = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attached, { once: true });
  fireEvent.click(screen.getByText("讨论本轮"));
  expect(attached.mock.calls[0][0].detail.references[0].row_indices).toEqual([
    2,
  ]);
});

it("selects a bin, inspects its actual members and reports inclusion against just those attempts", async () => {
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.includes(".draws.") ? rows : frame,
  );
  render(
    <SamplingResultView
      researchId="r"
      runId="run"
      artifact={artifact("contrast.draws.csv")}
      members={artifact("contrast.members.csv")}
    />,
  );
  const low = await screen.findByRole("button", { name: /^-0.1 至 .*，1 轮$/ });
  fireEvent.click(low);
  fireEvent.click(screen.getByText("本轮成员名单"));
  const table = screen.getByRole("table", { name: "本轮成员名单" });
  expect(within(table).getAllByText("C")).toHaveLength(1);
  const repeated = within(table).getByLabelText("原表第 3 行抽中 2 次");
  fireEvent.click(repeated);
  expect(repeated.closest("details")?.textContent).toContain("1、3");
  expect(screen.getByText("2 条原记录，共抽中 3 次")).toBeTruthy();
  const attached = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attached, { once: true });
  fireEvent.change(screen.getByLabelText("查找本轮成员"), {
    target: { value: "cccc1" },
  });
  fireEvent.click(low);
  expect(screen.getByText("找到 1 条原记录，共抽中 2 次")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("查找本轮成员"), {
    target: { value: "aaaa1111" },
  });
  fireEvent.click(screen.getByLabelText("引用第 1 行和本轮抽样"));
  expect(attached.mock.calls[0][0].detail.references).toEqual([
    {
      kind: "code",
      run_id: "run",
      artifact_name: "contrast.members.csv",
      row_indices: [0],
    },
    {
      kind: "code",
      run_id: "run",
      artifact_name: "contrast.draws.csv",
      row_indices: [0],
    },
  ]);
  fireEvent.click(screen.getByText("成员入样频率"));
  expect(screen.getByText(/分母为当前选中的 1 轮/)).toBeTruthy();
  expect(screen.getAllByText("100%")).toHaveLength(2);
});

it("does not treat a missing draw or a missing estimate as a zero", async () => {
  const draws =
    "scheme,draw,quantity,estimate,reason,member_rows\na,1,e,0,,[0]\na,2,e,,single,[1]\na,3,e,,quota,[]";
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.includes(".draws.") ? draws : frame,
  );
  render(
    <SamplingResultView
      researchId="r"
      runId="run"
      artifact={artifact("t.draws.csv")}
      members={artifact("t.members.csv")}
    />,
  );
  expect(await screen.findByText("抽样均值 0")).toBeTruthy();
  fireEvent.click(screen.getByText("1 次已取样，无法估计，查看原因"));
  expect(screen.getByText("single")).toBeTruthy();
  fireEvent.click(screen.getByText("1 次未取得样本，查看原因"));
  fireEvent.click(screen.getByText("成员入样频率"));
  expect(screen.getByText(/无法计算成员入样频率/)).toBeTruthy();
});

it("reads posterior components from the very same row, preserving zero and missing", () => {
  const saved = parsePosterior("i,j,k,d\n9,1,1,0\n3,0.1,0.2,-0.1\n4,,,", {
    row_index: 2,
    artifact_name: "a.csv",
    value_column: "d",
    draw_column: "i",
    focal_column: "j",
    reference_column: "k",
  });
  expect(saved[0]).toMatchObject({
    label: "9",
    first: "1",
    second: "1",
    estimate: 0,
  });
  expect(saved[1]).toMatchObject({
    label: "3",
    first: "0.1",
    second: "0.2",
    estimate: -0.1,
  });
  expect(saved[2].estimate).toBeNull();
});

it("reports a missing referenced draw instead of opening the remaining one", async () => {
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.includes(".draws.") ? rows : frame,
  );
  render(
    <SamplingResultView
      researchId="r"
      runId="run"
      artifact={artifact("contrast.draws.csv")}
      members={artifact("contrast.members.csv")}
      rowIndices={[1, 8]}
    />,
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "原引用中的轮次",
  );
  expect(screen.queryByText("讨论本轮")).toBeNull();
});

it("separates accepted round counts, impossible draws and chance nonselection by unit", async () => {
  const data =
    "scheme,draw,quantity,estimate,reason,member_rows,repeat,attempt,state\n一个,1-1,强度,,未满足条件,[1],1,1,rejected\n一个,1-2,强度,3,,[0],1,2,estimated";
  const plan = JSON.stringify({
    designs: [
      {
        scheme: "一个",
        target: "各语系等权",
        design: {
          repeats: 1,
          seed: 1,
          replacement: false,
          shortfall: "fail",
          constraint: "同时覆盖",
          max_attempts: 2,
          allocation: [],
        },
        summary: {
          units: 3,
          strata: 2,
          attempts: 2,
          accepted: 1,
          rejected: 1,
          estimated: 1,
          not_estimable: 0,
          without_sample: 0,
          mandatory_in_proposal: 0,
          zero_chance_in_proposal: 1,
          never_in_accepted: 2,
        },
        units: ["a", "b", "c"].map((unit, i) => ({
          unit,
          rows: [i],
          stratum: ["一组"],
          proposal_inclusion: i < 2 ? 0.5 : 0,
          proposal_status: i < 2 ? "variable" : "excluded",
          inclusion: null,
        })),
      },
    ],
  });
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.endsWith(".json") ? plan : url.includes(".draws.") ? data : frame,
  );
  render(
    <SavedCodeArtifact
      researchId="r"
      runId="u"
      artifact={artifact("test.sampling.json")}
      siblings={[
        "test.members.csv",
        "test.sampling.json",
        "test.draws.csv",
      ].map(artifact)}
    />,
  );
  await screen.findByText("各语系等权");
  expect(screen.getByText("抽样均值 3")).toBeTruthy();
  fireEvent.click(screen.getByText("成员入样频率"));
  expect(screen.getByText(/实际入样次数只统计满足条件的样本/)).toBeTruthy();
  const table = screen.getByRole("table", { name: "设计机会与实际入样" });
  expect(within(table).getAllByText("50%")).toHaveLength(2);
  expect(within(table).getAllByText("100%")).toHaveLength(1);
  fireEvent.change(screen.getByLabelText("按入样机会筛选"), {
    target: { value: "possible" },
  });
  expect(within(table).queryByText("C")).toBeNull();
  expect(within(table).getByText("B")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("按入样机会筛选"), {
    target: { value: "excluded" },
  });
  const added = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, added, { once: true });
  fireEvent.click(screen.getByText("引用这些成员"));
  const ref = added.mock.calls[0][0].detail.references[0];
  expect(ref.artifact_name).toEqual("test.members.csv");
  expect(ref.row_indices).toEqual([2]);
});

it("shows proposal probabilities separately from realised counts at a design pointer", () => {
  const item = {
    scheme: "按语系抽取",
    target: "各语系等权",
    units: [],
    design: { repeats: 5, constraint: "覆盖两个地区" },
    summary: {
      units: 20,
      strata: 2,
      estimated: 4,
      attempts: 8,
      mandatory_in_proposal: 1,
      zero_chance_in_proposal: 0,
      never_in_accepted: 12,
      mean_among_estimated: 0.25,
    },
  };
  const summary = samplingDesignText("x.sampling.json", item);
  expect(summary).toContain("额外筛选前，1 个对象每轮必选");
  expect(summary).toContain("12 个对象从未出现");
  expect(summary).toContain("4 轮得到估计");
  expect(samplingDesignText("x.sampling.json", { units: [] })).toBeUndefined();
});
