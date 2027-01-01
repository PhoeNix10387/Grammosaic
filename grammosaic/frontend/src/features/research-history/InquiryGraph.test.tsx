// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import type { InquiryOverview } from "../../shared/api/workspace";
import { codeApi, type NativeView } from "../../shared/api/code";
import { graphChanges, useGraphChanges } from "./graphChanges";
import { InquiryMap, type GraphPlace } from "./InquiryMap";
import { ResearchOverview } from "../../app/ResearchOverview";
import { graphDirectory } from "./GraphDirectory";
import type { Catalog } from "./activityWork";
import type { GraphReader } from "./useResearchGraph";
import { InquiryActivities } from "./InquiryActivities";
import { FigurePreview, previewBars, previewIntervals } from "./InquiryMiniature";
import { readingsFor } from "./inquiryReadings";
import { basis, findingLabel, graphPage, type Fact, type Branch, type Usage } from "./inquiryLayout";

afterEach(cleanup);
const table = (run: string) => ({ run_id: run, artifact_name: "same.csv" });
function question(id: string, links: string[]): Branch {
  return {
    id,
    version: 1,
    updated_at: "2026-12-13",
    origin: { actor: "user" },
    content: {
      kind: "question",
      text: "Question " + id,
      uses: links.map(
        (key): Usage => ({
          analysis_id: key,
          table: table(key),
          purpose: id + " uses " + key,
          role: "check",
        }),
      ),
    },
  };
}
const position = (id: string, pending = false) => ({
  question_id: id,
  scope_basis: "unspecified" as const,
  researcher_confirmed: false,
  status: pending ? ("pending" as const) : ("current" as const),
  decision: "apply",
  reason: "scope " + id,
});
function finding(id: string, questions: string[], work: string[], fields: Partial<Fact> = {}): Fact {
  return {
    id,
    title: "Title " + id,
    statement: "Statement " + id,
    positions: questions.map((q) => position(q)),
    analysis_ids: work,
    cited_analysis_ids: work,
    cited_records: [],
    readings: [],
    ...fields,
  };
}
const original = finding("shared", ["one", "two"], ["b"], {
  comparisons: [
    {
      outcome: "Has property",
      scope: "Included",
      index: 4,
      focal: { label: "Group", numerator: "2", denominator: "5", rate: 0.4 },
    },
  ],
});
const synthesis = finding("combined", ["one", "two"], ["a", "b", "c"], {
  judgment_kind: "interpretation",
});
const study: InquiryOverview = {
  title: "Study",
  interest: { text: "What did I ask?" },
  measurements: [],
  items: [question("one", ["a", "b"]), question("two", ["b", "c"])],
  analyses: ["a", "b", "c"].map((id) => ({
    id,
    title: "Analysis " + id,
    tables: [table(id)],
  })),
  findings: [synthesis, original],
  judgment_questions: ["one", "two"],
};

it("keeps unassigned, explicitly cited sources readable with no analysis, finding or run", () => {
  const items = [0, 1].map(i => ({
    title: "语法性　原文",
    activity_ids: [],
    target: {kind: "evidence" as const, id: "chapter",
      location: {kind: "passage" as const, id: "chapter", pointer: "/data/items/" + i}},
  }));
  const directory = graphDirectory({ activities: [], items, runs: [] });
  expect(directory.available).toEqual(["originals"]);
  expect(directory.groups.originals?.map(item => item.node.target)).toEqual(items.map(i => i.target));
  expect(new Set(directory.groups.originals?.map(item => item.caption)).size).toBe(2);
});

it("merges only repeated references to the same document, including the mandate's original", () => {
  const first = {
    id: "first", title: "比较", passages_to_review: 0,
    edition: { work_id: "paper", number: 1, delivered_at: "2026-12-13T10:00:00Z" },
  };
  const second = {
    ...first, id: "new", edition: { work_id: "paper", number: 2, delivered_at: "2026-12-14T10:00:00Z" },
  };
  const other = {
    ...first, id: "other", edition: { work_id: "handout", number: 1, delivered_at: "2026-12-15T10:00:00Z" },
  };
  const catalog: Catalog = {
    inquiry: { ...study, reports: [first, other, second] }, activities: [], runs: [],
    items: [first, other, second].map(r => ({
      title: r.title, target: { kind: "report", id: r.id }, activity_ids: ["activity"],
    })),
  };
  const { counts, groups, workByActivity } = graphDirectory(catalog, {
    research_id: "study", delegation_id: "mandate", report_id: "first",
    title: first.title, edition: first.edition, created_at: first.edition.delivered_at,
    closure_record_id: null, closure: null, closure_status: "active", replacement_record_id: null,
    artifacts: [], latest_report: { ...second, created_at: second.edition.delivered_at },
  });
  expect(counts.reports).toBe(3);
  expect(groups.reports?.map(entry => entry.node.target?.id)).toEqual(["new", "other"]);
  expect(groups.reports?.[0].caption).toMatch(/第 2 版/);
  expect(groups.reports?.[1].caption).not.toMatch(/旧版|第 1 版/);
  expect(workByActivity.get("activity")?.find(node => node.target?.id === "first")?.title)
    .toMatch(/旧版\s+第 1 版/);
  // When titles and display timestamps coincide, disambiguate the works, never number them as revisions.
  const twin = { ...other, edition: { ...other.edition, delivered_at: "2026-12-13T10:00:21Z" } };
  const labels = (reports: typeof first[]) => graphDirectory({
    inquiry: { ...study, reports }, activities: [], items: [], runs: [],
  }).groups.reports!.map(e => [e.node.target?.id, e.caption]);
  const sameMinute = labels([first, twin]);
  expect(sameMinute.map(([, label]) => label).sort()).toEqual(["同名作品 1", "同名作品 2"]);
  expect(labels([twin, first]).reverse()).toEqual(sameMinute);
});

it("shows a manual exception as an original under its own question and opens its precise observation", () => {
  const first = question("one", []);
  const observation = {kind:"observation" as const, id:"frozen", source_record:{
    column_id:"adoption", object_key:"lang", observation_id:"record", ordinal:0,
  }};
  first.content.evidence_uses = [{
    role:"challenge", purpose:"语序相反", title:"Abu 原观察", target: observation,
  }];
  const inquiry = { ...study, items:[first], analyses:[], judgment_questions:[], findings:[] };
  const open = vi.fn();
  render(<InquiryMap overview={inquiry} onOpen={open} onSelect={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", {name:/提出反例.*Abu/}));
  expect(open).toHaveBeenCalledWith(expect.objectContaining({
    target:expect.objectContaining({kind:"evidence", location:observation}),
  }), "one");
  const { groups } = graphDirectory({inquiry, activities:[], items:[], runs:[]});
  expect(groups.purposes?.map(e => [e.question?.id, e.node.target?.location])).toEqual([["one", observation]]);
  expect(groups.analysis).toBeUndefined();
});

it("opens the stated row on either side of a shared analysis when a second analysis is present", () => {
  const first = question("one", ["b"]);
  const second = question("two", ["b", "c"]);
  first.content.uses![0].table = {...table("b"), row_indices:[0]};
  second.content.uses![0].table = {...table("b"), row_indices:[6]};
  const inquiry = { ...study, items:[first,second], analyses:study.analyses.slice(1),
    findings:[], judgment_questions:[] };
  const open = vi.fn();
  const { container } = render(<InquiryMap overview={inquiry} onOpen={open} onSelect={vi.fn()} />);
  const shared = container.querySelector<HTMLElement>(".graph-uses")!;
  for (const row of [1, 7])
    fireEvent.click(within(shared).getByRole("button", {name:new RegExp("第 " + row + " 行")}));
  expect(open.mock.calls.map(([node,id]) => [id,node.target.id,node.target.row_indices]))
    .toEqual([["one","b",[0]],["two","b",[6]]]);
});

it("leads with the single current question and links its exact finding without repeating it in the analysis", async () => {
  const first = question("one", ["a"]);
  first.clarification = "把六类一起计入。";
  const original = finding("earlier", ["one"], ["a"], { statement: "只比较两类时占 53.6%。" });
  const chosen = finding("revised", ["one"], ["a"], {
    statement: "六类合计时占 47.5%。", judgment_kind: "interpretation",
  });
  const data = { ...study, items: [first], analyses: [study.analyses[0]], findings: [original, chosen] };
  const { container, rerender } = render(<InquiryMap overview={data} onOpen={vi.fn()} onSelect={vi.fn()} />);
  expect(container.querySelector(".graph-title")).toBeNull();
  expect(screen.getByRole("button", { name: "Question one" })).toBeTruthy();
  fireEvent.click(screen.getByText("原始提问"));
  expect(screen.getByText(study.interest!.text)).toBeTruthy();
  fireEvent.click(screen.getByText("收起原话"));
  expect(screen.getByText(first.clarification).closest("details")?.open).toBe(false);
  screen.getByText("查看依据").focus();
  fireEvent.click(screen.getByText("查看依据"));
  expect(screen.getByText(chosen.statement)).toBeTruthy();
  expect(screen.queryByText(original.statement)).toBeNull();
  fireEvent.click(screen.getByText("返回研究图"));
  await waitFor(() => expect(document.activeElement).toBe(screen.getByText("查看依据")));
  fireEvent.click(screen.getByText("全部 2 条"));
  expect(screen.getByText(original.statement)).toBeTruthy();
  fireEvent.click(screen.getByText("返回研究图"));
  rerender(<InquiryMap overview={{ ...data, findings: [chosen] }} onOpen={vi.fn()} onSelect={vi.fn()} />);
  expect(screen.getAllByText(chosen.statement)).toHaveLength(1);
  expect(screen.getAllByText(chosen.title)).toHaveLength(1);
  expect(screen.getByText("one uses a")).toBeTruthy();
  expect(screen.getByRole("button", { name: "打开原表" })).toBeTruthy();
});

it("keeps direct findings and counterexamples together when preparatory uses come first", () => {
  const first = question("one", ["a"]);
  const roles = ["reference", "limit", "support", "check", "challenge"] as const;
  const uses = roles.map((role, i) => ({
    analysis_id: "a", role, purpose: role, table: {...table("a"), row_indices:[i]},
  }));
  const props = { onOpen:vi.fn(), onSelect:vi.fn() };
  const data = (n: number) => ({
    ...study, analyses:[study.analyses[0]], findings:[], judgment_questions:[],
    items:[{...first,content:{...first.content,uses:uses.slice(0,n)}}],
  });
  const view = render(<InquiryMap overview={data(4)} {...props} />);
  const listed = () => Array.from(view.container.querySelectorAll(".graph-card .graph-table-purpose"),
    entry => entry.textContent);
  expect(listed()).toEqual(roles.slice(0,4));
  view.rerender(<InquiryMap overview={data(5)} {...props} />);
  expect(listed()).toEqual(["support", "challenge"]);
  fireEvent.click(screen.getByRole("button",{name:/提出反例.*第 5 行/}));
  expect(props.onOpen.mock.calls[0][0].target.row_indices).toEqual([4]);
  expect(screen.getByRole("button",{name:"查看全部 5 处依据"})).toBeTruthy();
});

it("separates the displayed judgment's citations from earlier uses after a clarification", () => {
  const q = question("one", ["a"]);
  q.version = 3;
  q.clarification = "只查可以独立使用的代词。";
  const old = { run_id: "all", artifact_name: "rates.csv" };
  const current = { ...old, run_id: "independent" };
  q.content.uses = [
    { analysis_id: "a", purpose: "原口径的 224 种", role: "support", table: { ...old, row_indices: [0] } },
    { analysis_id: "a", purpose: "原口径的复核", role: "check", table: { ...old, row_indices: [1] } },
    { analysis_id: "a", purpose: "独立代词的 75 条", role: "support", table: { ...current, row_indices: [0] } },
    { analysis_id: "a", purpose: "复核不同编码", role: "check", table: { ...current, row_indices: [1] } },
    { analysis_id: "a", purpose: "未引用的两行", role: "support", table: { ...current, row_indices: [1, 2] } },
  ];
  const narrow = finding("old", ["one"], ["a"], {
    basis: "inference",
    positions: [{ ...position("one"), decision: "retain", scope_basis: "frozen", scope_limit: "只适用于原来 224 种。" }],
    readings: [{ kind: "code", id: old.run_id, artifact_name: old.artifact_name }],
  });
  const focused = finding("new", ["one"], ["a"], {
    positions: [{ ...position("one"), scope_basis: "frozen" }],
    readings: [{ kind: "code", id: current.run_id, artifact_name: current.artifact_name, row_indices: [0, 1] }],
  });
  const overview = { ...study, items: [q], analyses: [{ id: "a", title: "两次核查", tables: [old, current] }],
    findings: [narrow, focused], judgment_questions: ["one"] };
  const open = vi.fn();
  const { container } = render(<InquiryMap overview={overview} onOpen={open} onSelect={vi.fn()} />);
  expect(container.querySelector(".graph-conclusion")?.textContent).toContain(focused.title);
  expect(container.querySelector(".graph-card")?.textContent).not.toMatch(/原口径|未引用/);
  fireEvent.click(screen.getByRole("button", { name: /支持.*独立代词/ }));
  expect(open.mock.calls[0][0].target).toEqual({
    kind: "code", id: current.run_id, artifact_name: current.artifact_name, row_indices: [0],
  });
  fireEvent.click(screen.getByRole("button", { name: "查看全部 5 项用途" }));
  const prior = screen.getByRole("region", { name: "本题的其他用途" });
  expect(within(prior).getByText(/原口径的 224 种/)).toBeTruthy();
  expect(within(prior).queryByText(/独立代词的 75 条/)).toBeNull();
  expect(screen.getByText("只适用于原来 224 种。")).toBeTruthy();
  fireEvent.click(within(prior).getByRole("button", { name: /打开原表.*第 1 行/ }));
  expect(open.mock.calls.at(-1)![0].target).toEqual({
    kind: "code", id: old.run_id, artifact_name: old.artifact_name, row_indices: [0],
  });
});

it("keeps current evidence separate when a shared analysis opens a question on another page", () => {
  const fourth = question("four", ["a"]);
  fourth.clarification = "只计独立代词。";
  fourth.content.uses = ["原有的 224 种", "重新核对的 75 种"].map((purpose, index) => ({
    analysis_id: "a", role: "support", purpose, table: { ...table("a"), row_indices: [index] },
  }));
  const earlier = finding("earlier", ["one", "four"], ["a"], {
    positions: [position("one"), position("four", true)],
    readings: [{ kind: "code", id: "a", artifact_name: "same.csv", row_indices: [0] }],
  });
  const result = finding("current", ["four"], ["a"], {
    readings: [{ kind: "code", id: "a", artifact_name: "same.csv", row_indices: [1] }],
  });
  const overview = {
    ...study, items: [question("one", ["a"]), question("two", []), question("three", []), fourth],
    analyses: [study.analyses[0]], findings: [earlier, result], judgment_questions: ["one", "four"],
  };
  const open = vi.fn(), select = vi.fn();
  const changes = graphChanges({ ...overview, findings: [result] }, overview);
  render(<InquiryMap overview={overview} selected="one" explicit={false} onOpen={open} onSelect={select}
    changes={changes} reader={{ graph: { selectedFact: earlier.id } }} />);
  fireEvent.click(screen.getByRole("button", { name: /Analysis a/ }));
  fireEvent.click(screen.getByRole("button", { name: /Question four/ }));
  const other = screen.getByRole("region", { name: "本题的其他用途" });
  expect(other.textContent).toContain("原有的 224 种");
  expect(other.textContent).not.toContain("重新核对的 75 种");
  expect(screen.getByText(/重新核对的 75 种/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /打开原表.*第 2 行/ }));
  expect(open).toHaveBeenCalledWith(expect.objectContaining({
    target: { kind: "code", id: "a", artifact_name: "same.csv", row_indices: [1] },
  }), "four");
  fireEvent.click(screen.getByText("返回研究图"));
  expect(screen.getByRole("button", { name: /Question one/ })).toBeTruthy();
  expect(select).not.toHaveBeenCalled();
});

it("opens the cited file without claiming that an individual row was checked", () => {
  const q = question("one", ["a"]);
  q.clarification = "单看独立代词。";
  const rates = table("a");
  q.content.uses = [{
    analysis_id: "a", role: "support", purpose: "先前的筛选", table: { ...rates, row_indices: [0] },
  }];
  const result = finding("current", ["one"], ["a"], {
    readings: [{ kind: "code", id: rates.run_id, artifact_name: rates.artifact_name }],
  });
  const overview = { ...study, items: [q], analyses: [study.analyses[0]], findings: [result] };
  const open = vi.fn();
  const { container } = render(<InquiryMap overview={overview} onOpen={open} onSelect={vi.fn()} />);
  expect(container.querySelector(".graph-card")?.textContent).not.toMatch(/支持|第 1 行|先前/);
  fireEvent.click(screen.getByRole("button", { name: /判断引用.*same.csv/ }));
  expect(open.mock.calls[0][0].target).toEqual({ kind: "code", id: "a", artifact_name: rates.artifact_name });
});

it("opens a citation without choosing among competing purposes for exactly the same rows", () => {
  const q = question("one", ["a"]);
  q.clarification = "区分对照与主要依据。";
  q.content.uses = (["support", "reference"] as const).map((role, i) => ({
    analysis_id: "a", role, purpose: role, table: { ...table("a"), row_indices: i ? [2, 1] : [1, 2] },
  }));
  const result = finding("new", ["one"], ["a"], {
    readings: [{ kind: "code", id: "a", artifact_name: "same.csv", row_indices: [1, 2] }],
  });
  const overview = { ...study, items: [q], analyses: [study.analyses[0]], findings: [result] };
  const open = vi.fn();
  const { container } = render(<InquiryMap overview={overview} onOpen={open} onSelect={vi.fn()} />);
  expect(container.querySelector(".graph-card")?.textContent).not.toMatch(/支持|比较起点/);
  fireEvent.click(screen.getByRole("button", { name: /判断引用.*选中 2 行/ }));
  expect(open.mock.calls[0][0].target.row_indices).toEqual([1, 2]);
  fireEvent.click(screen.getByText("查看全部 2 项用途"));
  const prior = screen.getByRole("region", { name: "本题的其他用途" });
  expect(prior.textContent).toContain("支持");
  expect(prior.textContent).toContain("比较起点");
});

it("keeps the same file available in other questions and restores its role only on applicable citations", () => {
  const one = question("one", ["a"]);
  const two = question("two", ["a"]);
  for (const q of [one, two]) q.content.uses![0].role = "support";
  const original = finding("original", ["one", "two"], ["a"], {
    readings: [{ kind: "code", id: "a", artifact_name: table("a").artifact_name }],
    positions: [{ ...position("one"), scope_limit: "只限原分组。" }, position("two")],
  });
  const combined = finding("lead", ["one"], ["a"], {
    judgment_kind: "interpretation", cited_records: [original.id], basis: "inference",
  });
  const page = (facts: Fact[]) => graphPage({
    ...study, items: [one, two], findings: facts, analyses: [study.analyses[0]],
  }, "one", false, 0, 1200).visible[0];
  let card = page([original, combined]);
  expect(card.distinct).toBe(true);
  expect(card.uses.map(u => u.usage?.role)).toEqual([undefined, "support"]);
  one.clarification = "补充复核。";
  original.positions = [position("one", true), position("two")];
  expect(page([original, combined]).uses.map(u => u.usage?.role)).toEqual([undefined, "support"]);
  original.positions = [position("one"), position("two")];
  card = page([original, combined]);
  expect(card.uses.map(u => u.usage?.role)).toEqual(["support", "support"]);
});

it("opens each designated row of a single analysis in the same question and refuses a newer namesake", () => {
  const first = question("one", ["a"]);
  const original = { run_id: "published", artifact_name: "summary.csv" };
  const newer = { ...original, run_id: "new" };
  first.content.uses = [
    { analysis_id: "a", purpose: "全部 13 个语系", role: "reference", table: { ...original, row_indices: [6] } },
    { analysis_id: "a", purpose: "9 个可重复观察的语系", role: "check", table: { ...original, row_indices: [7] } },
  ];
  const analysis = { id: "a", title: "语系内比较", tables: [newer, original] };
  const overview = { ...study, items: [first], analyses: [analysis], findings: [], judgment_questions: [] };
  const open = vi.fn();
  const props = { selected: "one", explicit: true, onOpen: open, onSelect: vi.fn() };
  const ui = render(<InquiryMap overview={overview} {...props} />);
  function verifyRows() {
    for (const index of [6, 7]) {
      fireEvent.click(screen.getByRole("button", { name: new RegExp("第 " + (index + 1) + " 行") }));
      const [node, questionId] = open.mock.calls.at(-1)!;
      expect(node.target).toEqual({ kind: "code", id: "published", artifact_name: "summary.csv", row_indices: [index] });
      expect(questionId).toBe("one");
    }
  }
  verifyRows();
  fireEvent.click(screen.getByText("语系内比较"));
  expect(screen.getByText(/全部 13 个语系/)).toBeTruthy();
  expect(screen.getByText(/9 个可重复观察的语系/)).toBeTruthy();
  verifyRows();
  ui.rerender(<InquiryMap overview={{ ...overview, analyses: [{ ...analysis, tables: [newer] }] }} {...props} />);
  expect(screen.getAllByText(/原表暂不可用/)).toHaveLength(2);
  expect(screen.queryByRole("button", { name: /打开原表/ })).toBeNull();
});

it("keeps a specified whole chart even when a newer chart of the same name supports a later finding", () => {
  const q = question("one", ["a"]);
  const saved = {run_id: "published", artifact_name: "summary.view.json"};
  q.content.uses![0].table = saved;
  const newer = { ...saved, run_id: "new" };
  const later = finding("later", ["one"], ["a"], {
    readings: [{kind: "code", id: newer.run_id, artifact_name: newer.artifact_name}],
  });
  const analysis = { id: "a", title: "比较", tables: [], figures: [
    { ...newer, title: "分布" }, { ...saved, title: "分布" },
  ] };
  const overview = { ...study, items: [q], analyses: [analysis], findings: [later], judgment_questions: [] };
  const open = vi.fn(), props = { onOpen: open, onSelect: vi.fn() };
  const ui = render(<InquiryMap overview={overview} {...props} />);
  fireEvent.click(screen.getByRole("button", {name: "打开原图"}));
  expect(open.mock.calls.at(-1)?.[0].target).toEqual({kind:"code",id:"published",artifact_name:saved.artifact_name});
  ui.rerender(<InquiryMap overview={{...overview, analyses: [{ ...analysis, figures: analysis.figures.slice(0,1) }]}} {...props} />);
  expect(screen.getByText(/原图暂不可用/)).toBeTruthy();
  expect(screen.queryByRole("button", {name: "打开原图"})).toBeNull();
});

it("does not collapse matching numerators when the groups used for comparison differ", () => {
  const source = { run_id: "plot", artifact_name: "result.view.json" };
  const rows = (count: number) => Array.from({ length: count }, (_, index) => index);
  const location = (count: number) => ({
    ...source, selection_ids: ["same"],
    member_focus: {
      run_id: "data", artifact_name: "members.csv", role: "numerator" as const,
      row_indices: rows(58), reference_rows: rows(count),
    },
  });
  const items = [question("one", ["a"]), question("two", ["a"])];
  items[0].content.uses![0].table = location(93);
  items[1].content.uses![0].table = location(510);
  const overview = { ...study, items, findings: [], judgment_questions: [],
    analyses: [{ id: "a", title: "比较", tables: [], figures: [{ ...source, title: "分布" }] }],
  };
  expect(graphPage(overview, undefined, false, 0, 1200).visible[0].distinct).toBe(true);
  const open = vi.fn();
  render(<InquiryMap overview={overview} onOpen={open} onSelect={vi.fn()} />);
  for (const [count, questionId] of [[93, "one"], [510, "two"]] as const) {
    fireEvent.click(screen.getByRole("button", { name: new RegExp("58 行，参照 " + count + " 行") }));
    const [node, id] = open.mock.calls.at(-1)!;
    expect(node.target).toEqual({
      kind: "code", id: "plot", artifact_name: source.artifact_name, selection_ids: ["same"],
      member_focus: location(count).member_focus,
    });
    expect(id).toBe(questionId);
  }
  const changed = question("one", ["a"]);
  changed.content.uses![0].table = location(510);
  expect(graphChanges(overview, { ...overview, items: [changed, items[1]] })).toEqual([
    expect.objectContaining({ label: "关联已调整", question: "one" }),
  ]);
  changed.clarification = "相同分子只与原来的 93 种比较。";
  changed.content.uses = [510, 93].map(count => ({
    analysis_id: "a", table: location(count), purpose: String(count), role: "support",
  }));
  const cited = finding("revised", ["one"], ["a"], { readings: [{
    kind: "code", id: source.run_id, artifact_name: source.artifact_name,
    selection_ids: ["same"], member_focus: location(93).member_focus,
  }] });
  const actual = graphPage({ ...overview, items: [changed], findings: [cited] }, "one", true, 0, 1200);
  expect(actual.visible[0].reading.locations).toEqual([location(93)]);
});

it("shows both roles of a shared analysis before a finding is written", () => {
  const second = question("two", ["b"]);
  second.content.uses![0].role = "reference";
  const overview = { ...study, items: [question("one", ["b"]), second], findings: [], judgment_questions: [] };
  render(<InquiryMap overview={overview} explicit={false} onOpen={vi.fn()} onSelect={vi.fn()} />);
  expect(screen.getAllByText("Analysis b")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: /问题 1.*复核.*问题 2.*比较起点/ }));
  expect(screen.getByText("one uses b")).toBeTruthy();
  expect(screen.getByText("two uses b")).toBeTruthy();
});

it("shows all uses during a material lookup and returns to the selected problem when dismissed", () => {
  const overview = { ...study, findings: [], judgment_questions: [] };
  const onSelect = vi.fn();
  const props = { overview, selected: "two", explicit: true, onOpen: vi.fn(), onSelect };
  const { rerender } = render(<InquiryMap {...props} />);
  expect(screen.getByRole("button", { name: /Question two/ }).getAttribute("aria-pressed")).toBe("true");
  const marks = new Map([
    ["one", { label: "有关联的分析", used: false }],
    ["b", { label: "经样本表", used: true }],
  ]);
  rerender(<InquiryMap {...props} locateMaterial={{}} materialHighlights={marks} />);
  expect(screen.getByRole("button", { name: /Question two/ }).getAttribute("aria-pressed")).toBe("false");
  expect(screen.getByText("Analysis a")).toBeTruthy();
  expect(screen.getAllByText("Analysis b")).toHaveLength(1);
  expect(document.querySelector('[data-material="used"]')?.getAttribute("aria-description")).toBe("经样本表");
  expect(document.querySelector('[data-material="related"]')?.getAttribute("aria-description")).toBe("有关联的分析");
  rerender(<InquiryMap {...props} />);
  expect(document.querySelector("[data-material]")).toBeNull();
  expect(screen.getByRole("button", { name: /Question two/ }).getAttribute("aria-pressed")).toBe("true");
  expect(onSelect).not.toHaveBeenCalled();
});

it("keeps the two uses and all three distinct producers when a synthesis spans both questions", () => {
  const result = graphPage(study, "two", false, 0, 1200);
  expect(result.visible.map((c) => c.here.map((s) => s.q.id))).toEqual([["one"], ["one", "two"], ["two"]]);
  expect(result.groups.map((g) => g.facts[0].id)).toEqual(["combined", "combined"]);
  const open = vi.fn();
  const reader: { graph?: GraphPlace } = {};
  const renderGraph = () => (
    <InquiryMap
      overview={study}
      reader={reader}
      selected="two"
      explicit={false}
      onOpen={open}
      onSelect={vi.fn()}
    />
  );
  const view = render(renderGraph());
  fireEvent.click(screen.getByRole("button", { name: /Has property/ }));
  expect(open.mock.calls[0][0].target).toEqual({
    kind: "evidence",
    id: "shared",
    location: { kind: "record", id: "shared", pointer: "/key_comparisons/4" },
  });
  fireEvent.click(screen.getByText("查看依据"));
  const nav = screen.getByRole("navigation");
  for (const id of ["a", "b", "c"]) expect(within(nav).getByText("Analysis " + id)).toBeTruthy();
  fireEvent.click(within(nav).getByText("Analysis c"));
  fireEvent.click(screen.getByText("打开完整分析"));
  expect(open.mock.calls.at(-1)?.[0].target).toEqual({
    kind: "analysis",
    id: "c",
  });
  view.unmount();
  render(renderGraph());
  expect(screen.getByRole("heading", { name: "Analysis c" })).toBeTruthy();
  fireEvent.click(screen.getByText("返回研究图"));
  expect(screen.getAllByText("查看依据")).toHaveLength(1);
});
it("keeps an off-page pending use separate from the shared judgment's current evidence", () => {
  const ids = ["one", "two", "three", "four"];
  const shared = finding("shared", ids, ["a"], {
    judgment_kind: "interpretation",
    cited_records: ["local"],
    positions: [
      ...ids.slice(0, 3).map(id => ({ ...position(id), scope_basis: "frozen" as const })),
      { ...position("four", true), scope_basis: "current", reason: "原件暂时无法读取。" },
    ],
  });
  const overview = {
    ...study,
    items: ids.map(id => question(id, id === "four" ? ["a", "b"] : ["a"])),
    findings: [shared, finding("local", ["four"], ["b"])],
    pending_questions: ["four"],
    judgment_questions: ids,
  };
  render(<InquiryMap overview={overview} onOpen={vi.fn()} onSelect={vi.fn()} />);
  fireEvent.click(screen.getByText("查看依据"));
  const dossier = within(screen.getByRole("region", { name: "分析与判断依据" }));
  expect(dossier.getByRole("button", { name: /Question four/ }).textContent).toMatch(/需复核.*原件暂时无法读取/);
  expect(dossier.getByRole("button", { name: /Question one/ }).textContent).toContain("仅限原始范围");
  expect(within(screen.getByRole("navigation")).queryByText("Analysis b")).toBeNull();
});

it("keeps a single observation visible once without merging its different scopes", () => {
  const first = question("one", ["b"]);
  const second = question("two", ["b"]);
  first.content.uses![0].role = "reference";
  first.clarification = "Stricter definition has not been counted.";
  const g = {
    ...study,
    items: [first, second],
    analyses: [study.analyses[1]],
    findings: [original],
  };
  const view = render(<InquiryMap overview={g} onOpen={vi.fn()} onSelect={vi.fn()} />);
  expect(view.container.querySelectorAll(".graph-card")).toHaveLength(1);
  expect(screen.getAllByRole("button", { name: /Has property/ })).toHaveLength(1);
  const [a, b] = Array.from(view.container.querySelectorAll(".graph-conclusion"));
  expect(a.textContent).toContain(first.clarification);
  expect(b.textContent).toContain("two uses b");
  expect(b.textContent).not.toContain(first.clarification);
  fireEvent.click(screen.getAllByText("查看依据")[0]);
  expect(screen.getByText(first.clarification)).toBeTruthy();
  expect(screen.getByText(original.statement)).toBeTruthy();
  expect(graphPage(g, "one", true, 0, 1100).displayed[0].scope?.text).toBe(first.clarification);
});

it("preserves distinct adoption reasons even for matching uses, and unifies identical applications", () => {
  const a = question("one", ["b"]);
  const b = question("two", ["b"]);
  b.content.uses![0].purpose = a.content.uses![0].purpose;
  const g = { ...study, items: [a, b], findings: [original] };
  const page = () => graphPage(g, undefined, false, 0, 1100);
  expect(page().displayed.map((group) => group.scope?.text)).toEqual(["scope one", "scope two"]);
  g.findings = [{ ...original, positions: original.positions.map((p) => ({ ...p, reason: "same" })) }];
  expect(page().displayed).toHaveLength(1);
  expect(page().displayed[0].scope).toBeUndefined();
});

it("never borrows another question's figures, data or disposition in a shared analysis", () => {
  const mixed = finding("mixed", ["one", "two"], ["b"], {
    positions: [position("one"), position("two", true)],
  });
  const g = { ...study, findings: [mixed], pending_questions: ["two"] };
  const result = graphPage(g, "two", false, 0, 1024);
  expect(result.visible[1].distinct).toBe(true);
  expect(result.visible[1].reading.fact).toBeUndefined();
  const view = render(<InquiryMap overview={g} onOpen={vi.fn()} onSelect={vi.fn()} />);
  expect(screen.getAllByText("查看依据")).toHaveLength(2);
  expect(view.container.querySelector(".graph-conclusion.pending")?.textContent).toContain("scope two");
  const ports = Array.from(view.container.querySelectorAll("[data-port]"), (node) =>
    node.getAttribute("data-port"),
  );
  expect(ports.length).toBe(new Set(ports).size);
  expect(screen.getByText("one uses b")).toBeTruthy();
  expect(screen.getByText("two uses b")).toBeTruthy();
});
it("opens the same table from either side of a shared card in the clicked question's scope", () => {
  const first = question("one", ["b"]);
  const second = question("two", ["b"]);
  second.content.uses![0].role = "reference";
  const mixed = finding("mixed", ["one", "two"], ["b"], {
    positions: [position("one", true), position("two")],
  });
  const overview = {
    ...study,
    items: [first, second],
    analyses: [study.analyses[1]],
    findings: [mixed],
    pending_questions: ["one"],
  };
  const open = vi.fn();
  render(
    <InquiryMap overview={overview} selected="two" explicit onOpen={open} onSelect={vi.fn()} />,
  );
  const links = screen.getAllByRole("button", { name: "打开原表" });
  expect(links).toHaveLength(2);
  for (const link of links) fireEvent.click(link);
  expect(open.mock.calls.map(([node, id]) => [node.target.id, node.target.artifact_name, id]))
    .toEqual([["b", "same.csv", "one"], ["b", "same.csv", "two"]]);
});
it("reaches other analyses on the same branch without changing the shared card's identity", () => {
  const many = {
    ...study,
    items: [question("one", ["a", "b", "c", "d", "e"]), question("two", ["b"])],
    analyses: [...study.analyses, ...["d", "e"].map((id) => ({ id, title: id, tables: [] }))],
  };
  const page = (p: number, q: string) => graphPage(many, q, true, p, 1150);
  expect(page(0, "one").pages).toBe(2);
  expect(page(1, "two").visible.map((c) => c.analysis.id)).toEqual(["d", "b", "e"]);
  expect(page(0, "one").visible[1].analysis).toBe(page(1, "two").visible[1].analysis);
  expect(graphPage(many, "two", true, 0, 640).visible.length).toBe(2);
  const resized = graphPage(study, "two", true, undefined, 690);
  expect(resized.visible.map((c) => c.analysis.id).sort()).toEqual(["b", "c"]);
});
it("respects the question's table until its purpose explicitly points to the cited figure", async () => {
  const q = question("one", ["a"]);
  const figure = {title:"Saved distribution",run_id:"r",artifact_name:"regions.view.json"};
  const distribution = finding("direct",["one"],["a"],{
    readings:[{kind:"code",id:"r",artifact_name:figure.artifact_name}],
  });
  const first = finding("other",["one"],["a"],{comparisons:original.comparisons});
  const data = {...study,items:[q], analyses:[{...study.analyses[0],title:study.title!,figures:[figure]}], findings:[first,distribution]};
  const source={run_id:"input",artifact_name:"source.csv"};
  const view = {columns:["x","y"],rows:Array.from({length:6},(_,i)=>["G"+i,String(i)]),
    row_indices:[7,2,1,12,8,21], chart:{source,kind:"bar",x:"x",y:"y",x_label:"Region (subset)",y_label:"All languages"},
    selections:[{id:"g",sources:[{...source,row_indices:[21]}]}]} as unknown as NativeView;
  const onOpen=vi.fn();
  const read=vi.spyOn(codeApi,"view").mockResolvedValueOnce(view);
  try{
    const {container,rerender}=render(<InquiryMap overview={data} research="test" onOpen={onOpen} onSelect={vi.fn()} />);
    expect(read).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button",{name:"打开原表"}));
    expect(onOpen.mock.calls.at(-1)?.[0].target).toEqual({kind:"code",id:"a",artifact_name:"same.csv"});
    const specifyFigure = {...q, content:{...q.content, uses:q.content.uses!.map(u=>({
      ...u, table:{run_id:figure.run_id,artifact_name:figure.artifact_name},
    }))}};
    rerender(<InquiryMap overview={{...data,items:[specifyFigure]}} research="test" onOpen={onOpen} onSelect={vi.fn()} />);
    expect(await screen.findByText("Region (subset)")).toBeTruthy();
    expect(screen.getByText("All languages")).toBeTruthy();
    expect(container.querySelector(".graph-branch .graph-conclusion")).toBeTruthy();
    expect(container.querySelector(".graph-card-head")?.textContent).toContain(figure.title);
    expect(container.querySelectorAll(".graph-rate")).toHaveLength(6);
    fireEvent.click(screen.getByText("G5"));
    expect(onOpen.mock.calls.at(-1)?.[0].target).toEqual({kind:"code",id:"r",artifact_name:figure.artifact_name,selection_ids:["g"]});
    fireEvent.click(screen.getByRole("button",{name:"打开原表"}));
    expect(onOpen.mock.calls.at(-1)?.[0].target).toEqual({kind:"code",id:"input",artifact_name:"source.csv"});
  }finally{ read.mockRestore(); }
});
it("uses exact unambiguous rows for interval previews without inventing a confidence level", () => {
  const source={run_id:"x",artifact_name:"table.csv"};
  const view={columns:["x","y","from","to"],rows:[["A","0.7","0.4","1.2"],["B","1.2","1.1","1.5"]],
    row_indices:[9,5],chart:{source,kind:"point_interval",x:"x",y:"y",lower:"from",upper:"to"},
    selections:[{id:"first",sources:[{...source,row_indices:[9]}]},{id:"ambiguous",sources:[{...source,row_indices:[9]}]},
      {id:"second",sources:[{...source,row_indices:[5]}]}]} as unknown as NativeView;
  expect(previewIntervals(view,"x")?.items.map(p=>p.mark?.id)).toEqual([undefined,"second"]);
  expect(previewIntervals(view,"x")?.guide).toBeUndefined();
  view.rows[0][3]="";
  expect(previewIntervals(view,"x")).toBeUndefined();
});
it("reuses shared data without using a disputed reading or an uncited statement as evidence", () => {
  const q=question("one",[]);
  const sample=finding("table",["one"],[],{basis:"program_fact",readings:[
    {kind:"common_sample",id:"s",sample_reading:{axes:["c1","c2"],weighting:"equal_language"}}
  ]});
  const pending={...sample,positions:[position("one",true)]};
  const hypothesis: Fact={...sample,judgment_kind:"hypothesis"};
  expect(readingsFor(q,[pending,hypothesis,synthesis])).toBeUndefined();
  expect(readingsFor(q,[pending,sample])?.entries[0].target).toEqual(sample.readings![0]);
  const passage=finding("citation",["one"],[],{basis:"source",readings:[
    {kind:"passage",id:"paper",pointer:"/article/3"},{kind:"passage",id:"paper",pointer:"/article/6"}
  ]});
  expect(readingsFor(q,[passage])?.entries.map(s=>s.target.pointer)).toEqual(["/article/3","/article/6"]);
  const open = vi.fn();
  render(<InquiryMap overview={{ ...study, items: [q], analyses: [], findings: [passage] }}
    onOpen={open} onSelect={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: /引文 2/ }));
  expect(open.mock.calls[0][0].target.location).toEqual(passage.readings![1]);
});

it("limits transitive support to active cited facts and handles reference cycles", () => {
  const conclusion = finding("A", ["one"], ["subject"], {
    cited_analysis_ids: [],
    cited_records: ["B"],
  });
  const intermediate = finding("B", ["one"], ["data"], {
    cited_records: ["A"],
  });
  expect([...basis(conclusion, [conclusion, intermediate])]).toEqual(["data"]);
  expect([...basis(conclusion, [conclusion])]).toEqual([]);
});
it("distinguishes adopting a hypothesis from verifying it, including on a restricted sample", () => {
  const hypothesis = finding("idea", ["one"], [], { judgment_kind: "hypothesis" });
  const use = { ...hypothesis.positions[0], researcher_confirmed: true };
  expect(findingLabel(hypothesis, use)).toBe("已采用为假设，待检验");
  expect(findingLabel(hypothesis, { ...use, decision: "narrow" })).toBe("限定范围的假设，待检验");
  expect(findingLabel(hypothesis, { ...use, status: "pending" })).toBe("需复核");
});
it("shows an untitled, unassigned observation once, and never ascribes it to a new question", () => {
  const first = finding("one", [], ["b"], {
    title: "",
    judgment_kind: "hypothesis",
  });
  const input = { ...study, items: [], findings: [first] };
  const view = render(<InquiryMap overview={input} onOpen={vi.fn()} onSelect={vi.fn()} />);
  expect(screen.getByText("待检验的解释")).toBeTruthy();
  fireEvent.click(screen.getByText("查看依据"));
  fireEvent.click(screen.getByText("返回研究图"));
  view.rerender(
    <InquiryMap overview={{ ...input, items: study.items }} onOpen={vi.fn()} onSelect={vi.fn()} />,
  );
  expect(screen.queryByText("待检验的解释")).toBeNull();
});
it("keeps named activities, exact products and relation readings accessible inside the one graph", () => {
  const select = vi.fn(),
    open = vi.fn(),
    read = vi.fn();
  const node = {
    id: "analysis",
    title: "Original comparison",
    summary: "",
    kind: "work",
    role: "analysis",
    status: "saved",
    target: { kind: "analysis", id: "b" },
  } as const;
  const base = { created_at: "", updated_at: "", question: "" };
  render(
    <InquiryMap overview={study} onSelect={vi.fn()} onOpen={open}>
      <InquiryActivities
        research="r"
        activities={[
          { ...base, id: "A", title: "Source checks" },
          {
            ...base,
            id: "B",
            title: "Comparison",
            parent_id: "A",
            relations: [{ target_id: "A", kind: "contrast", record_id: "because" }],
          },
        ]}
        work={new Map([["B", [node]]])}
        select={select}
        open={open}
        read={read}
      />
    </InquiryMap>,
  );
  const directory = within(screen.getByRole("region", { name: "按研究活动查阅" }));
  fireEvent.click(directory.getByText("Comparison"));
  expect(select).toHaveBeenCalledWith("B");
  fireEvent.click(directory.getByText(/对照/));
  expect(read).toHaveBeenCalledWith("B", "because");
  fireEvent.click(directory.getByText(/项分析与成果/));
  fireEvent.click(directory.getByText("Original comparison"));
  expect(open).toHaveBeenCalledWith(node);
});
it("binds repeated values to original noncontiguous rows, preserves zeros and refuses ambiguous marks", () => {
  const source = { artifact_name: "same.csv", run_id: "previous" };
  const bar = {
    chart: {
      kind: "bar",
      x: "x",
      y: "y",
      group: "g",
      source,
      category_order: ["A", "B"],
      group_order: ["f", "m"],
    },
    columns: ["x", "y", "g"],
    rows: [
      ["B", "3", "m"],
      ["A", "0", "m"],
      ["A", "0", "f"],
      ["B", "3", "f"],
    ],
    row_indices: [90, 25, 60, 20],
    selections: [
      {
        id: "wrong",
        sources: [{ ...source, run_id: "other", row_indices: [60] }],
      },
      { id: "right", sources: [{ ...source, row_indices: [60] }] },
    ],
  } as unknown as NativeView;
  const preview = previewBars(bar, "run");
  expect(preview?.bars.map((b) => b.value)).toEqual([0, 0, 3, 3]);
  const triple = {
    ...bar,
    rows: [...bar.rows, ["B", "1", "third"], ["A", "2", "third"]],
    row_indices: [...bar.row_indices, 29, 32],
  };
  const matrix = previewBars(triple, "run");
  expect(matrix?.labels).toEqual(["A", "B"]);
  expect(matrix?.groups).toEqual(["f", "m", "third"]);
  expect(matrix?.bars.map((b) => b.value)).toEqual([0, 0, 2, 3, 3, 1]);
  expect(matrix?.bars[0].mark?.id).toBe("right");
  expect(previewBars({ ...triple, rows: triple.rows.slice(0, -1) }, "run")).toBeUndefined();
  expect(preview?.bars[0].mark?.id).toBe("right");
  expect(preview?.bars[1].mark).toBeUndefined();
  expect(previewBars({ ...bar, rows: bar.rows.slice(1) }, "run")).toBeUndefined();
  expect(
    previewBars({ ...bar, selections: [...bar.selections!, bar.selections![1]] }, "run")?.bars[0].mark,
  ).toBeUndefined();
});

it("keeps unassigned analyses discoverable without duplicating shared work or unrelated judgments", () => {
  const inquiry = {
    ...study,
    analyses: [...study.analyses, { id: "free", title: "独立检查", tables: [table("d"), table("a")] }],
  };
  const catalog: Catalog = {
    inquiry,
    runs: [],
    activities: [],
    items: [
      { title: "复查", activity_ids: [], target: { kind: "analysis", id: "b" } },
      { title: "独立检查", activity_ids: ["act"], target: { kind: "analysis", id: "free" } },
      {
        title: "表",
        activity_ids: ["act"],
        artifact_category: "table",
        target: { kind: "code", id: "d", artifact_name: "same.csv" },
      },
      {
        title: "其他原表",
        activity_ids: [],
        artifact_category: "table",
        target: { kind: "code", id: "outside", artifact_name: "source.csv" },
      },
      {
        title: "图",
        activity_ids: [],
        artifact_category: "figure",
        target: { kind: "code", id: "f", artifact_name: "fig" },
      },
      {
        title: "未画图的计算",
        activity_ids: [],
        artifact_category: "work",
        target: { kind: "code", id: "d" },
      },
    ],
    research_path: {
      research_id: "r",
      question: "",
      findings: [],
      pending_judgments: { shared: "已在问题下", free: "未关联的判断" },
    },
  };
  const { counts, groups, other } = graphDirectory(catalog);
  const open = vi.fn();
  render(
    <ResearchOverview
      question="Study"
      catalog={catalog}
      reader={{}}
      inquiryFocus={{ select: vi.fn() }}
      onEdit={vi.fn()}
      onHistory={vi.fn()}
      onEvidence={open}
      error=""
      retry={vi.fn()}
      onOpen={vi.fn()}
    />,
  );
  expect(screen.queryByText("独立检查")).toBeNull();
  expect(screen.queryByRole("button", { name: /未关联问题的分析/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "成果目录" }));
  fireEvent.click(screen.getByRole("button", { name: /未关联问题的分析/ }));
  fireEvent.click(screen.getByRole("button", { name: "独立检查" }));
  expect(open.mock.calls[0][0].target).toEqual({ kind: "analysis", id: "free" });
  expect(counts).toMatchObject({
    analysis: 3,
    unassigned: 1,
    tables: 5,
    figures: 1,
    results: 1,
    findings: 1,
  });
  expect(groups.analysis?.find((row) => row.node.target?.id === "b")?.caption).toBe("2 个问题共用");
  expect(groups.unassigned?.[0].node.target?.id).toBe("free");
  const beforeCitation = graphDirectory({ ...catalog, items: [] });
  expect(groups.tables?.find((e) => e.node.target?.id === "d")?.node.id).toBe(
    beforeCitation.groups.tables?.find((e) => e.node.target?.id === "d")?.node.id,
  );
  expect(groups.tables?.map((row) => row.node.target?.id)).toEqual(["a", "b", "c", "d", "outside"]);
  expect(other?.pending_judgments).toEqual({ free: "未关联的判断" });
  expect(
    graphPage(inquiry, undefined, false, undefined, 1100).cards.some((c) => c.analysis.id === "free"),
  ).toBe(false);
  expect(
    graphDirectory({ ...catalog, inquiry: { ...inquiry, items: [], findings: [] } }).counts.analysis,
  ).toBe(4);
});

it("returns from an exact table to its filtered section and then the selected graph reading", () => {
  const files = ["first", "second", "3", "4", "5", "6", "7"].map((run, index) =>
    index < 2 ? table(run) : { run_id: run, artifact_name: "table-" + run + ".csv" },
  );
  const catalog: Catalog = {
    activities: [],
    runs: [],
    items: [],
    inquiry: { ...study, analyses: [{ ...study.analyses[1], tables: files }] },
  };
  const reader: GraphReader = {};
  const open = vi.fn();
  const home = () => (
    <ResearchOverview
      question="Study"
      catalog={catalog}
      reader={reader}
      inquiryFocus={{ questionId: "two", explicit: true, select: vi.fn(), reset: vi.fn() }}
      onEdit={vi.fn()}
      onHistory={vi.fn()}
      onEvidence={open}
      error=""
      retry={vi.fn()}
      onOpen={vi.fn()}
    />
  );
  const view = render(home());
  fireEvent.click(screen.getByText("原始提问"));
  const graph = screen.getByRole("region", { name: "研究图画布" });
  expect(graph.contains(screen.getByRole("group", { name: "研究图工具" }))).toBe(false);
  graph.scrollTop = 160;
  fireEvent.click(screen.getByRole("button", { name: "成果目录" }));
  expect(reader.position?.top).toBe(160);
  fireEvent.click(screen.getByRole("button", { name: /^原表/ }));
  const search = () => screen.getByRole("searchbox", { name: "在本组查找" }) as HTMLInputElement;
  fireEvent.change(search(), { target: { value: "SAME" } });
  const row = screen.getByRole("button", { name: /same.csv.*第 2 份/ });
  row.focus();
  fireEvent.click(row);
  expect(open.mock.calls[0][0].target).toEqual({ kind: "code", id: "second", artifact_name: "same.csv" });
  view.unmount();
  render(home());
  expect(search().value).toBe("SAME");
  expect(document.activeElement).toBe(screen.getByRole("button", { name: /same.csv.*第 2 份/ }));
  fireEvent.click(screen.getByRole("button", { name: "返回研究图" }));
  expect(screen.getByText("What did I ask?")).toBeTruthy();
  expect(screen.getByRole("button", { name: /Question two/ }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("region", { name: "研究图画布" }).scrollTop).toBe(160);
  expect(reader.directory).toBeUndefined();
});

it("does not turn early saved work into a directory visit while the graph is loading", () => {
  const reader: GraphReader = {};
  const home = (catalog?: Catalog) => (
    <ResearchOverview
      question="Study"
      reader={reader}
      catalog={catalog}
      drafts={{ count: 1, content: <div>Saved processing</div> }}
      inquiryFocus={{ select: vi.fn() }}
      onEdit={vi.fn()}
      onHistory={vi.fn()}
      onEvidence={vi.fn()}
      error=""
      retry={vi.fn()}
      onOpen={vi.fn()}
    />
  );
  const first = render(home());
  expect(reader.directory).toBeUndefined();
  first.unmount();
  render(home({ activities: [], runs: [], items: [], inquiry: study }));
  expect(screen.getByRole("button", { name: "成果目录" })).toBeTruthy();
  expect(screen.queryByRole("region", { name: "成果目录" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "成果目录" }));
  fireEvent.click(screen.getByRole("button", { name: /^加工草稿/ }));
  expect(screen.getByText("Saved processing")).toBeTruthy();
  expect(reader.directory?.section).toBe("drafts");
});

it("keeps the review for each question separate and lists all questions beyond the page", () => {
  const questions = ["one", "two", "three", "four", "five"];
  const g = {
    ...study,
    items: questions.map((id) => question(id, ["b"])),
    pending_questions: ["two"],
    judgment_questions: questions,
  };
  render(<InquiryMap overview={g} onSelect={vi.fn()} onOpen={vi.fn()} />);
  const button = screen.getByRole("button", { name: "判断与变化" });
  fireEvent.click(button);
  const list = within(screen.getByRole("region", { name: "按问题查看判断" }));
  expect(list.getAllByRole("button")).toHaveLength(5);
  expect(list.getByRole("button", { name: /Question two/ }).textContent).toContain("需复核");
  expect(list.getByRole("button", { name: /Question one/ }).textContent).not.toContain("需复核");
  fireEvent.keyDown(list.getByRole("button", { name: /Question five/ }), { key: "Escape" });
  expect(screen.queryByRole("region", { name: "按问题查看判断" })).toBeNull();
  expect(document.activeElement).toBe(button);
});

it("keeps the exact figure available while its preview loads and when the preview fails", async () => {
  const figure = { run_id: "r12", artifact_name: "counts.view.json", title: "语系分布" };
  const visit = vi.fn();
  const read = vi.spyOn(codeApi, "view").mockRejectedValueOnce(new Error("offline"));
  try {
    render(<FigurePreview figure={figure} research="study" visit={visit} />);
    expect(screen.getByRole("status").textContent).toContain("正在读取原图");
    fireEvent.click(screen.getByRole("button", { name: "打开原图" }));
    const original = await screen.findByRole("button", { name: "语系分布" });
    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.click(original);
    expect(read).toHaveBeenCalledTimes(1);
    expect(visit.mock.calls).toEqual(
      Array(2).fill([
        { kind: "code", id: figure.run_id, artifact_name: figure.artifact_name },
        figure.title,
      ]),
    );
  } finally {
    read.mockRestore();
  }
});

it("names a new finding separately from the question and counts only its own changes", () => {
  const initial = { ...study, items: [], findings: [] };
  const changes = graphChanges(initial, study);
  const question = changes.find((c) => c.kind === "question" && c.question === "one");
  const finding = changes.find((c) => c.kind === "judgment" && c.question === "one");
  expect(finding?.title).toBe(question?.title);
  expect(finding?.statement).toEqual(study.findings?.[0].statement);
  expect(finding?.records).toHaveLength(2);
});

it("marks only the affected use of a shared judgment and never mistakes a discussion for a graph change", () => {
  const next = {
    ...study,
    items: study.items.map((i) => ({ ...i, version: 2, updated_at: "2026-12-14" })).reverse(),
    findings: [original, { ...synthesis, positions: [position("two"), position("one")] }],
    analyses: [...study.analyses].reverse(),
  };
  expect(graphChanges(study, next)).toEqual([]);
  const reviewed = {
    ...study,
    pending_questions: ["two"],
    findings: [original, { ...synthesis, positions: [position("one"), position("two", true)] }],
  };
  const changes = graphChanges(study, reviewed);
  expect(changes).toEqual([
    expect.objectContaining({ label: "判断待复核", question: "two", records: ["combined"] }),
  ]);
  const props = { onSelect: vi.fn(), onOpen: vi.fn() };
  const view = render(<InquiryMap {...props} overview={reviewed} changes={changes} />);
  expect(view.container.querySelector("[data-port=one]")!.getAttribute("data-progress")).toBeNull();
  expect(view.container.querySelector("[data-port=two]")?.getAttribute("data-progress")).toBe("review");
  // Neither the first question nor a different statement visible under the second is pending.
  expect(view.container.querySelector(".graph-conclusion[data-progress]")).toBeNull();
  const corrected = {
    ...study,
    findings: [
      original,
      { ...synthesis, positions: [position("one"), { ...position("two"), reason: "only a subset" }] },
    ],
  };
  expect(graphChanges(reviewed, corrected)).toEqual([
    expect.objectContaining({ label: "判断已修订", question: "two", review: false }),
  ]);
});

it("compares every publication with the turn's starting graph and acknowledges only visible changes", () => {
  const { result, rerender } = renderHook(({ id, g, turn }) => useGraphChanges(id, g, turn), {
    initialProps: { id: "r", g: study, turn: "prior" },
  });
  expect(result.current.changes).toEqual([]);
  const updated = {
    ...study,
    analyses: [...study.analyses, { id: "extra", title: "Analysis a", tables: [table("a")] }],
  };
  rerender({ id: "r", g: updated, turn: "run" });
  expect(result.current.changes).toMatchObject([
    { kind: "analysis", analysis: "extra", label: "新增分析" },
  ]);
  const corrected = { ...updated, findings: [{ ...synthesis, statement: "Corrected" }, original] };
  rerender({ id: "r", g: corrected, turn: "run" });
  expect(result.current.changes.map((c) => c.label)).toEqual(["新增分析", "判断已修订", "判断已修订"]);
  act(() => result.current.clear());
  rerender({ id: "r", g: { ...corrected }, turn: "run" });
  expect(result.current.changes).toEqual([]);
  rerender({ id: "other", g: study, turn: "run" });
  expect(result.current.changes).toEqual([]);
});

it("compares re-entry against this window's last catalog without saving descriptions or evidence", () => {
  const edition = { id: "first", title: "Confidential report", passages_to_review: 0 };
  const before = { ...study, reports: [edition] };
  const first = renderHook(() => useGraphChanges("r", before));
  expect(first.result.current.changes).toEqual([]);
  const raw = JSON.stringify(first.result.current.stamp);
  expect(raw).not.toMatch(/Confidential|Question | uses |same\.csv|scope |Has property|Statement |Included/);
  first.unmount();
  const prior = JSON.parse(raw);
  const revised = {
    ...before,
    findings: [original, { ...synthesis, positions: [position("one"), position("two", true)] }],
    reports: [edition, { ...edition, id: "second" }],
  };
  const read = renderHook(
    ({ graph, turn }: { graph?: InquiryOverview; turn?: string }) => useGraphChanges("r", graph, turn, prior),
    { initialProps: {} },
  );
  expect(read.result.current.stamp).toEqual(prior);
  expect(read.result.current.changes).toEqual([]);
  read.rerender({ graph: revised });
  const changes = [
    { kind: "judgment", label: "判断待复核", question: "two", records: ["combined"] },
    { kind: "report", label: "报告已完成", report: "second" },
  ];
  expect(read.result.current.changes).toMatchObject(changes);
  // Catalog and task list load independently during the same re-entry.
  read.rerender({ graph: { ...revised }, turn: "latest" });
  expect(read.result.current.changes).toMatchObject(changes);
  act(() => read.result.current.clear());
  const latest = JSON.parse(JSON.stringify(read.result.current.stamp));
  read.unmount();
  expect(renderHook(() => useGraphChanges("r", revised, "latest", latest)).result.current.changes).toEqual([]);
  expect(renderHook(() => useGraphChanges("different", revised, undefined, prior)).result.current.changes).toEqual([]);
});

it("notices a revised sample reading and denominator but never infers use from a mount", () => {
  const priorSample: Fact = {
    ...original,
    positions: [position("one")],
    readings: [
      { kind: "common_sample", id: "members", sample_reading: { axes: ["a", "b"], weighting: "members" } },
      { kind: "code", id: "a", artifact_name: "result.csv", row_indices: [5, 8] },
    ],
  };
  const before = { ...study, findings: [priorSample] };
  const first = renderHook(() => useGraphChanges("r", before));
  const stamp = first.result.current.stamp;
  first.unmount();
  const extraInput = {
    ...before,
    comparison_runs: [{ id: "extra", title: "Mounted", created_at: "2026-12-02",
      status: "succeeded" as const, sample_refs: ["unused"] }],
    findings: [{ ...priorSample, readings: [
      { ...priorSample.readings![1], row_indices: [8, 5] }, priorSample.readings![0],
    ] }],
  };
  expect(renderHook(() => useGraphChanges("r", extraInput, undefined, stamp)).result.current.changes).toEqual([]);
  const comparison = priorSample.comparisons![0];
  for (const update of [
    { readings: [{ ...priorSample.readings![0], id: "new-members" }, priorSample.readings![1]] },
    { comparisons: [{ ...comparison, focal: { ...comparison.focal, denominator: "10", rate: 0.2 } }] },
  ]) {
    const next = { ...before, findings: [{ ...priorSample, ...update }] };
    const read = renderHook(() => useGraphChanges("r", next, undefined, stamp));
    expect(read.result.current.changes).toMatchObject([
      { kind: "judgment", question: "one", label: "判断已修订", records: [priorSample.id] },
    ]);
  }
});

it("locates a specific new analysis even on a later page with duplicate titles", () => {
  const ids = ["a", "b", "c", "d", "e"];
  const g = {
    ...study,
    items: [question("one", ids)],
    analyses: ids.map((id) => ({ id, title: "Comparison", tables: [table(id)] })),
  };
  const page = graphPage(g, "one", true, undefined, 1200, "e");
  expect(page.index).toBe(1);
  expect(page.visible.map((c) => c.analysis.id)).toContain("e");
});

it("shows the requested pending interpretation without turning it into evidence or relabeling the new observation", () => {
  const revised = {
    ...study,
    findings: [
      { ...synthesis, positions: [position("one"), position("two", true)] },
      original,
      finding("extra", ["two"], ["c"], { judgment_kind: "observation" }),
    ],
  };
  const changes = graphChanges(study, revised);
  expect(changes.map((c) => [c.question, c.label, c.records])).toEqual([
    ["two", "判断待复核", ["combined"]],
    ["two", "新增判断", ["extra"]],
  ]);
  const show = graphPage(revised, "two", true, undefined, 1200, undefined, "combined");
  expect(show.displayed[0].facts[0].id).toBe("combined");
  expect(show.displayed[0].live.map((f) => f.id)).not.toContain("combined");
  const { container } = render(
    <InquiryMap
      overview={revised}
      selected="two"
      explicit
      reader={{ graph: { reveal: changes[0] } }}
      changes={changes}
      onSelect={vi.fn()}
      onOpen={vi.fn()}
    />,
  );
  expect(container.querySelector(".graph-conclusion[data-progress=review]")?.textContent).toContain(
    "scope two",
  );
});

it("keeps failed comparisons, distinguishes targets and opens the exact rows behind the reference", () => {
  const open = vi.fn();
  const source = { kind: "code" as const, id: "a", artifact_name: "same.csv", row_indices:[17,3] };
  const overview: InquiryOverview = {
    ...study,
    items: [...study.items, {
      id:"comparison", version:1, compared_question_version:1, origin:{actor:"assistant"},updated_at:"2026-12-15",
      content:{kind:"comparison",question_id:"two",name:"组别影响",reason:"辨别构成差异",target:"语言等权",
        baseline:{label:"每种语言",sources:[source]},
        alternatives:[
          {label:"共同支持",changes:{membership:"两类俱全"},sources:[{kind:"code",id:"failed"}]},
          {label:"每组",changes:{weights:"组等权"},different_target:"组的平均值"},
        ]},
    }],
    comparison_runs:[
      {id:"a",status:"succeeded",title:"原分析",created_at:"2026-12-13"},
      {id:"failed",status:"failed",title:"未完成的核查",created_at:"2026-12-14",sample_refs:["subset"]},
    ],
  };
  const reader = {};
  const view = (id:string) => <InquiryMap overview={overview} reader={reader} selected={id}
    explicit={true} onOpen={open} onSelect={vi.fn()}/>;
  const graph=render(view("one"));
  expect(screen.queryByText("比较方案")).toBeNull();
  graph.rerender(view("two"));
  fireEvent.click(screen.getByText("比较方案"));
  const panel = within(screen.getByRole("region",{name:"比较方案"}));
  expect(panel.getByText("另一个目标")).toBeTruthy();
  expect(panel.getByText("组的平均值")).toBeTruthy();
  expect(panel.getByText("失败")).toBeTruthy();
  expect(panel.getByText("可读取 1 份样本")).toBeTruthy();
  expect(panel.getByText("尚未关联分析或结果")).toBeTruthy();
  fireEvent.click(panel.getByRole("button",{name:/原分析/}));
  expect(open.mock.calls.at(-1)?.[0].target).toEqual(source);
  fireEvent.click(panel.getByText("未完成的核查"));
  expect(open.mock.calls.at(-1)?.[0].target).toEqual({kind:"code",id:"failed"});
  fireEvent.click(screen.getByText("返回研究图"));
  expect(screen.getByText("比较方案")).toBeTruthy();
});

it("marks a challenged judgment once, keeping a branch alert for hidden objections", () => {
  const challenged = finding("judgment", ["one"], ["b"], {
    positions: [{ ...position("one", true), researcher_confirmed: true, argument_roles: ["challenge"] }],
  });
  const graph = { ...study, items: [question("one", ["b"])], findings: [challenged], pending_questions: ["one"] };
  const changes = graphChanges(study, graph);
  const props = { onSelect: vi.fn(), onOpen: vi.fn(), changes };
  const view = render(<InquiryMap {...props} overview={graph} />);
  const card = () => view.container.querySelector(".graph-branch")!.textContent!;
  expect(card().match(/复核/g)).toHaveLength(1);
  expect(card()).toContain("判断待复核");
  view.rerender(<InquiryMap {...props} overview={{
    ...graph, findings: [challenged, { ...challenged, id: "also-pending" }],
  }} />);
  expect(view.container.querySelector(".graph-branch-head")?.textContent).toContain("需复核");
});

it("places an analysis used only in one objection solely on that question", () => {
  const graph: InquiryOverview = {
    ...study, items: [question("one", []), question("two", [])], analyses: [study.analyses[1]],
    findings: [{ ...synthesis, analysis_ids: [], cited_analysis_ids: [], positions: [
      position("one"),
      { ...position("two"), status: "pending", argument_roles: ["challenge"], argument_analysis_ids: ["b"] },
    ] }],
  };
  const [card] = graphPage(graph, "one", false, 0, 1200).cards;
  expect(card.here.map(item => item.q.id)).toEqual(["two"]);
  expect(card.reading.fact).toBeUndefined();
});

it("keeps opposite roles of one source local to their questions, including after review", () => {
  const items = [question("one", ["b"]), question("two", ["b"])];
  for (const item of items) item.content.uses![0].role = "support";
  const graph = (reviewed: boolean): InquiryOverview => ({
    ...study, items, analyses: [study.analyses[1]],
    findings: [{ ...synthesis, analysis_ids: ["b"], cited_analysis_ids: ["b"], positions: [
      { ...position("one"), argument_roles: ["support"] },
      { ...position("two"), argument_roles: reviewed ? ["limit"] : ["challenge"] },
    ] }],
  });
  const props = { onSelect: vi.fn(), onOpen: vi.fn() };
  const view = render(<InquiryMap {...props} overview={graph(false)} />);
  expect(screen.getByText("查看支持依据")).toBeTruthy();
  expect(screen.getByText("查看质疑")).toBeTruthy();
  expect(graphPage(graph(false), "two", false, 0, 1200).visible[0].usage).toBeUndefined();
  expect(graphChanges(graph(false), graph(true))).toEqual([
    expect.objectContaining({ kind: "judgment", question: "two" }),
  ]);
  view.rerender(<InquiryMap {...props} overview={graph(true)} />);
  expect(screen.getByText("查看限制")).toBeTruthy();
  expect(screen.queryByText("查看质疑")).toBeNull();
});
