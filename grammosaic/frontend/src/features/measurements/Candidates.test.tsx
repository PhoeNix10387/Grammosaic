import { material } from "../../test/materials";
// @vitest-environment jsdom
import {
  render,
  screen,
  fireEvent,
  waitFor,
  cleanup,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Candidates } from "./Candidates";
import { httpAdapter } from "../../shared/data";
import { request } from "../../shared/api/client";
vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
import type { Study } from "../../shared/study";
import type { Task } from "../assistant/taskState";
import type { components } from "../../shared/api/generated";
vi.mock("../../shared/data", () => ({
  httpAdapter: { measurement: vi.fn() },
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
type Candidate = components["schemas"]["Candidate"];
const language: Candidate = {
  measurement: { id: "grambank:GB059", sha256: "g" },
  name: "Alienability",
  database: "Grambank",
  unit: "language",
  definition: "Original language definition",
  source_summary: "Source facts",
  match_note: "Direct concept match",
  read_status: "read",
  definition_status: "definition",
  card: {
    parameter: { Description: "Original language definition" },
    codes: [{ ID: "1", Name: "Original category" }],
  },
};
const social: Candidate = {
  ...language,
  measurement: { id: "dplace:EA066", sha256: "e" },
  name: "Class differentiation",
  database: "D-PLACE",
  unit: "society",
  card: {
    parameter: { Description: "Original social definition" },
  },
};
beforeEach(() => {
  vi.mocked(request).mockResolvedValue({
    source: { database: "dplace", version: "v2" },
    variable: { variable_id: "EA066" },
    sources: [
      {
        release: "release",
        document_id: "source",
        title: "Original cited work",
        page: 10,
      },
    ],
    documents: [],
  });
  vi.mocked(httpAdapter.measurement).mockImplementation(async (ref) => {
    const candidate = ref.id.startsWith("grambank:") ? language : social;
    return {
      measurement: {
        id: ref.id,
        name: candidate.name,
        definition:
          candidate === language
            ? "Original language definition"
            : "Original social definition",
        object_kind: candidate.unit,
        observation_unit: candidate.unit,
        bindings: [
          {
            source: { source: candidate.database, version: "v2" },
            table: "values",
            object_fields: ["object_id"],
            object_table: "objects",
            object_key_fields: ["object_id"],
            value_path: ["value"],
          },
        ],
        value_domain: {
          categories:
            candidate === language
              ? [{ code: "1", label: "Original category" }]
              : [],
        },
      },
      measurement_ref: { id: ref.id, digest: "a".repeat(64) },
      interpretations: [],
      interpretation_refs: [],
    };
  });
});
const task = {
  id: "t",
  references: [],
  status: "succeeded",
  input: { question: "Question" },
  result: {
    candidate_groups: [
      {
        branch: {
          id: "possession",
          concept: "Alienability",
          queries: [],
          rationale: "",
        },
        candidates: [language, social],
        status: "available",
        gaps: [],
      },
      {
        branch: {
          id: "hierarchy",
          concept: "Hierarchy",
          queries: [],
          rationale: "",
        },
        candidates: [language],
        status: "available",
        gaps: [],
      },
    ],
  },
} as unknown as Task;
const concept = (name: RegExp) =>
  within(screen.getByRole("navigation", { name: "研究概念" })).getByRole(
    "button",
    { name },
  );
const reading = () =>
  within(screen.getByRole("region", { name: "当前定义预览" }));
const makeStudy = () =>
  ({
    context: {
      candidates: { task_id: "t", selected: [], query: "", scroll: 0 },
    },
    server: { bag: [], materials: [], exclusions: [] },
    draft: { question: "Question" },
    updateContext: vi.fn(),
  }) as unknown as Study;

const catalogueCard = {
  ...language.measurement,
  database: language.database,
  name: language.name,
  description: language.definition,
  path: "card.json",
};

it("keeps a saved unpinned source out of both add actions, even with a restored selection", async () => {
  const study = makeStudy();
  const original = material(language.measurement);
  original.adoption = { id: original.id, digest: "source" };
  study.server.materials = [original];
  study.context.candidates!.selected = [language.measurement.id];
  const readings = new Map([["source", {
    material: original, source_declaration: true, interpretation: "",
  }]]);
  const save = vi.fn(async () => {});
  render(<Candidates study={study} task={task} cards={[catalogueCard]} readings={readings}
    openCard={vi.fn()} save={save}/>);
  const suggestions = within(screen.getByRole("region", { name: "候选列表" }));
  const saved = suggestions.getByRole("checkbox", { name: "选择 Alienability" });
  expect(saved).toHaveProperty("checked", false);
  expect(saved).toHaveProperty("disabled", true);
  expect(suggestions.getByText("已保存，未固定").title).toContain("固定所选");
  expect(screen.queryByRole("button", { name: /加入研究（/ })).toBeNull();
  fireEvent.click(suggestions.getByRole("checkbox", { name: "选择 Class differentiation" }));
  expect(suggestions.getAllByRole("checkbox", { checked: true })).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "加入研究（1）" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith([social.measurement]));
  fireEvent.click(screen.getByRole("button", { name: "按名称或编号" }));
  expect(screen.getByRole("checkbox", { name: /Alienability/ })).toHaveProperty("disabled", true);
  expect(screen.getByRole("checkbox", { name: /Alienability/ })).toHaveProperty("checked", false);
  expect(within(screen.getByRole("region", { name: "按名称或编号查找" })).getByText("已保存，未固定")).toBeTruthy();
  expect(save).toHaveBeenCalledOnce();
});

it.each(["按名称或编号", "按研究问题"])("keeps one submission in flight when switching from %s", async (start) => {
  let finish!: () => void;
  const save = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
  render(<Candidates study={makeStudy()} task={task} cards={[catalogueCard]} openCard={vi.fn()} save={save} />);
  const switchTo = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  const select = () => fireEvent.click(screen.getByRole("checkbox", { name: /Alienability/ }));
  const other = start === "按名称或编号" ? "按研究问题" : "按名称或编号";
  switchTo(other);
  select();
  switchTo(start);
  select();
  switchTo("加入研究（1）");
  expect(screen.getByRole("button", { name: /取消选择/ })).toHaveProperty("disabled", true);
  switchTo(other);
  expect(screen.getByRole("button", { name: "加入研究（1）" })).toHaveProperty("disabled", true);
  finish();
  await waitFor(() => expect(screen.queryByRole("button", { name: /取消选择/ })).toBeNull());
  expect(screen.getByRole("checkbox", { name: /Alienability/ })).toHaveProperty("checked", false);
  expect(save).toHaveBeenCalledOnce();
});

it("allows saving the source alongside narrower scopes, alternate readings and older versions", async () => {
  const study = makeStudy();
  const original = material(language.measurement);
  const other = { ...original, id: "other", adoption: { id: "other", digest: "local" } };
  study.server.materials = [
    { ...original, id: "excluded-scope", scope: { kind: "language", family_roots: ["F"] } },
    { ...original, id: "narrow", scope: { kind: "language", excluded_family_roots: ["G"] } },
    { ...original, id: "codes", included_codes: ["1"] },
    material({ ...language.measurement, sha256: "old" }),
    other,
  ];
  study.server.bag = ["narrow", "codes", "other"];
  study.server.exclusions = [
    { kind: "material", id: "excluded-scope", reason: "", origin: { actor: "user" } },
  ];
  const readings = new Map([["local", {
    material: other, source_declaration: false, interpretation: "Other meaning",
  }]]);
  const save = vi.fn(async () => {});
  render(<Candidates study={study} task={task} cards={[catalogueCard]} readings={readings}
    openCard={vi.fn()} save={save}/>);
  expect(screen.getByRole("checkbox", { name: "选择 Alienability" })).toHaveProperty("disabled", false);
  fireEvent.click(screen.getByRole("button", { name: "按名称或编号" }));
  fireEvent.click(screen.getByRole("checkbox", { name: /Alienability/ }));
  fireEvent.click(screen.getByRole("button", { name: "加入研究（1）" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith([language.measurement]));
  fireEvent.click(screen.getByRole("button", { name: "按研究问题" }));
  expect(screen.getByRole("checkbox", { name: "选择 Alienability" })).toHaveProperty("disabled", true);
  expect(save).toHaveBeenCalledOnce();
});

it("respects exclusion of one original without hiding another available copy", () => {
  const study = makeStudy();
  const original = material(language.measurement);
  const other = { ...original, id: "other" };
  study.server.materials = [original];
  study.server.exclusions = [
    { kind: "material", id: original.id, reason: "", origin: { actor: "user" } },
  ];
  const view = render(<Candidates study={study} task={task}/>);
  const checkbox = screen.getByRole("checkbox", { name: "选择 Alienability" });
  expect(checkbox).toHaveProperty("checked", false);
  expect(checkbox).toHaveProperty("disabled", true);
  expect(screen.getByText(/已排除。可在“全部材料”的“已排除”中解除排除/)).toBeTruthy();
  for (const order of [[original, other], [other, original]]) {
    study.server.materials = order;
    view.rerender(<Candidates study={study} task={task}/>);
    expect(checkbox).toHaveProperty("checked", false);
    expect(checkbox).toHaveProperty("disabled", true);
    expect(screen.getByText("已保存，未固定")).toBeTruthy();
  }
});

it("shows each candidate's first source sentence and keeps its full name", () => {
  const known = {
    ...language,
    name: "Possessive constructions with explicitly marked alienability",
    card: {
      parameter: {
        Description:
          "This feature codes a possessive contrast. The next sentence discusses coding exceptions.",
      },
    },
  };
  const discovery = {
    ...task,
    result: {
      candidate_groups: [
        {
          branch: {
            id: "test",
            concept: "Compare",
            queries: [],
            rationale: "",
          },
          candidates: [known, social],
          status: "available",
          gaps: [],
        },
      ],
    },
  } as Task;
  render(<Candidates study={makeStudy()} task={discovery} />);
  const languagePreview = screen.getByRole("button", {
    name: `预览 ${known.name}`,
    description: "This feature codes a possessive contrast.",
  });
  expect(within(languagePreview).getByText(known.name)).toBeTruthy();
  expect(
    screen.getByRole("button", {
      name: `预览 ${social.name}`,
      description: "Original social definition",
    }),
  ).toBeTruthy();
  expect(screen.queryByText("Source facts")).toBeNull();
  expect(screen.queryByText(/coding exceptions/)).toBeNull();
});

it("previews independently of selection, switches concepts, and adds only once without closing or losing reading", async () => {
  const study = makeStudy();
  const existing = { id: "wals:81A", sha256: "existing" };
  study.server.materials = [material(existing)];
  study.server.bag = [material(existing).id];
  const save = vi.fn(async () => {});
  const assess = vi.fn(async () => {});
  const view = render(
    <Candidates study={study} task={task} save={save} assess={assess} />,
  );
  expect(screen.queryByRole("region", { name: "当前定义预览" })).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "预览 Class differentiation" }),
  );
  await screen.findByRole("tablist", { name: "原定义读法" });
  await reading().findByText("Original social definition");
  expect(
    screen
      .getAllByRole("checkbox")
      .some((checkbox) => (checkbox as HTMLInputElement).checked),
  ).toBe(false);
  fireEvent.click(
    screen.getByRole("checkbox", { name: "选择 Class differentiation" }),
  );
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Alienability" }));
  fireEvent.click(concept(/^Hierarchy/));
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(true);
  fireEvent.click(concept(/^Alienability/));
  fireEvent.click(screen.getByRole("button", { name: "预览 Alienability" }));
  await screen.findByRole("tablist", { name: "原定义读法" });
  fireEvent.click(screen.getByRole("button", { name: "请助手评估概念对应" }));
  await waitFor(() =>
    expect(assess).toHaveBeenCalledWith(language.measurement, "Alienability"),
  );
  const body = view.container.querySelector(".card-reader")!;
  body.scrollTop = 93;
  fireEvent.scroll(body);
  const list = view.container.querySelector(".candidate-list")!;
  list.scrollTop = 120;
  fireEvent.scroll(list);
  fireEvent.click(screen.getByRole("button", { name: "加入研究（2）" }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith([
      social.measurement,
      language.measurement,
    ]),
  );
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: /加入研究（/ })).toBeNull(),
  );
  expect(screen.getAllByText(/已加入/)).toHaveLength(2);
  expect(body.scrollTop).toBe(93);
  expect(list.scrollTop).toBe(120);
  expect(screen.getByRole("region", { name: "候选列表" })).toBeTruthy();
  expect(save).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: /比较/ })).toBeNull();
});

it("keeps concept switching and supplement search on one toolbar", () => {
  render(<Candidates study={makeStudy()} task={task} retry={vi.fn()} />);
  expect(screen.queryByRole("combobox", { name: "候选来源" })).toBeNull();
  expect(screen.queryByRole("button", { name: "浏览完整目录" })).toBeNull();
  expect(screen.queryByRole("searchbox")).toBeNull();
  const toolbar = screen
    .getByRole("button", { name: "补充寻找" })
    .closest("header");
  expect(toolbar?.contains(concept(/^Hierarchy/))).toBe(true);
  expect(screen.getAllByRole("checkbox")).toHaveLength(2);
  fireEvent.click(concept(/^Hierarchy/));
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
});

it("opens an adjacent candidate from the concept overview and reads its domain definition", async () => {
  const stored = {
    ...task,
    result: {
      ...task.result,
      candidate_groups: [
        {
          ...task.result!.candidate_groups![0],
          candidates: [
            {
              ...language,
              card: {
                ...language.card,
                source_field_coverage: {
                  unit: "source table rows",
                  source_rows: 104,
                  field_present: 94,
                  nonnull: 91,
                },
              },
            },
          ],
          adjacent_candidates: [social],
        },
        task.result!.candidate_groups![1],
      ],
    },
  } as Task;
  render(<Candidates study={makeStudy()} task={stored} />);
  expect(concept(/^Alienability ?2 项$/)).toBeTruthy();
  expect(concept(/^Hierarchy ?1 项$/)).toBeTruthy();
  const adjacent = screen.getByRole("button", {
    name: "预览 Class differentiation",
  });
  expect(adjacent.closest("article")?.previousElementSibling?.textContent).toBe(
    "其他检索线索",
  );
  expect(screen.queryByText("来源覆盖")).toBeNull();
  fireEvent.click(adjacent);
  await screen.findByRole("tablist", { name: "原定义读法" });
  expect(reading().getByText("Original social definition")).toBeTruthy();
  expect(screen.queryByText("原定义未提供覆盖计数。")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "预览 Alienability" }));
  await screen.findByRole("tablist", { name: "原定义读法" });
  expect(screen.queryByText("Original category")).toBeNull();
  expect(reading().getByText("语言")).toBeTruthy();
  expect(reading().queryByRole("region", { name: "原定义资料" })).toBeNull();
  expect(reading().queryByText("原表")).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: /^编码/ }));
  expect(screen.getByText("Original category")).toBeTruthy();
});

it("keeps different concepts when supplementary branches reuse an ID", () => {
  const next = {
    ...task,
    id: "second-search",
    result: {
      ...task.result,
      candidate_groups: [
        {
          ...task.result!.candidate_groups![0],
          branch: {
            ...task.result!.candidate_groups![0].branch,
            concept: "Property systems",
          },
          candidates: [social],
        },
      ],
    },
  } as Task;
  render(
    <Candidates
      study={makeStudy()}
      task={next}
      tasks={[task, next]}
      requestedGroup={{ id: "possession" }}
    />,
  );
  expect(concept(/^Property systems/).getAttribute("aria-pressed")).toBe(
    "true",
  );
  expect(
    screen.queryByRole("button", { name: "预览 Alienability" }),
  ).toBeNull();
  fireEvent.click(concept(/^Alienability/));
  expect(
    screen.getByRole("button", { name: "预览 Alienability" }),
  ).toBeTruthy();
});

it("opens the explicitly requested group and leaves later manual reading intact for the same request", () => {
  const study = makeStudy();
  const requestedGroup = { id: "hierarchy" };
  const view = render(
    <Candidates study={study} task={task} requestedGroup={requestedGroup} />,
  );
  expect(concept(/^Hierarchy/).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  fireEvent.click(concept(/^Alienability/));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Alienability" }));
  view.rerender(
    <Candidates
      study={study}
      task={{ ...task }}
      requestedGroup={requestedGroup}
    />,
  );
  expect(concept(/^Alienability/).getAttribute("aria-pressed")).toBe("true");
  expect(
    screen.getByRole("checkbox", { name: "选择 Alienability" }),
  ).toHaveProperty("checked", true);
});

it("returns to a group's first page and definition on a new request object for the same group", async () => {
  const study = makeStudy();
  const expanded = {
    ...task,
    result: {
      ...task.result,
      candidate_groups: [
        {
          ...task.result!.candidate_groups![1],
          candidates: Array.from({ length: 12 }, (_, index) => ({
            ...language,
            measurement: {
              id: `grambank:GB${index}`,
              sha256: `digest-${index}`,
            },
            name: `Hierarchy ${index + 1}`,
          })),
        },
      ],
    },
  } as Task;
  const view = render(
    <Candidates
      study={study}
      task={expanded}
      requestedGroup={{ id: "hierarchy" }}
    />,
  );
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Hierarchy 1" }));
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  expect(screen.getByText("2 / 2")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "预览 Hierarchy 12" }));
  await screen.findByRole("tablist", { name: "原定义读法" });
  expect(view.container.querySelector(".candidate-show-detail")).toBeTruthy();
  const list = view.container.querySelector(".candidate-list")!;
  list.scrollTop = 180;
  fireEvent.scroll(list);
  const body = view.container.querySelector(".card-reader")!;
  body.scrollTop = 100;
  fireEvent.scroll(body);
  view.rerender(
    <Candidates
      study={study}
      task={expanded}
      requestedGroup={{ id: "hierarchy" }}
    />,
  );
  expect(screen.getByText("1 / 2")).toBeTruthy();
  const firstCandidate = screen.getByRole("button", {
    name: "预览 Hierarchy 1",
  });
  expect(firstCandidate.getAttribute("aria-current")).toBeNull();
  expect(
    screen.getByRole("checkbox", { name: "选择 Hierarchy 1" }),
  ).toHaveProperty("checked", true);
  expect(view.container.querySelector(".candidate-show-detail")).toBeNull();
  expect(list.scrollTop).toBe(0);

  // A fresh explicit request returns to the overview. Reopening the definition
  // starts on the definition tab with its original scroll position.
  fireEvent.click(firstCandidate);
  await screen.findByRole("tablist", { name: "原定义读法" });
  const reader = view.container.querySelector(".card-reader")!;
  reader.scrollTop = 75;
  fireEvent.scroll(reader);
  fireEvent.click(screen.getByRole("tab", { name: "编码（1）" }));
  view.rerender(
    <Candidates
      study={study}
      task={expanded}
      requestedGroup={{ id: "hierarchy" }}
    />,
  );
  expect(screen.queryByRole("region", { name: "当前定义预览" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "预览 Hierarchy 1" }));
  await screen.findByRole("tablist", { name: "原定义读法" });
  expect(view.container.querySelector(".card-reader")!.scrollTop).toBe(0);
  expect(
    screen.getByRole("tab", { name: "定义" }).getAttribute("aria-selected"),
  ).toBe("true");
  expect(study.updateContext).toHaveBeenCalledWith({
    candidates: expect.objectContaining({
      query: "",
      scroll: 0,
      detail: false,
    }),
  });
});

it("ignores an unavailable requested group and applies it once when saved candidates arrive", () => {
  const study = makeStudy();
  const requestedGroup = { id: "later" };
  const view = render(
    <Candidates study={study} task={task} requestedGroup={requestedGroup} />,
  );
  expect(concept(/^Alienability/).getAttribute("aria-pressed")).toBe("true");
  const updated = {
    ...task,
    result: {
      ...task.result,
      candidate_groups: [
        ...task.result!.candidate_groups!,
        {
          ...task.result!.candidate_groups![1],
          branch: {
            ...task.result!.candidate_groups![1].branch,
            id: "later",
            concept: "Later group",
          },
        },
      ],
    },
  } as Task;
  view.rerender(
    <Candidates study={study} task={updated} requestedGroup={requestedGroup} />,
  );
  expect(concept(/^Later group/).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(concept(/^Hierarchy/));
  view.rerender(<Candidates study={study} task={{ ...updated }} />);
  expect(concept(/^Hierarchy/).getAttribute("aria-pressed")).toBe("true");
});

it("preserves list and definition through same-window source reading and narrow return", async () => {
  const study = makeStudy();
  const closeSource = vi.fn();
  const openSource = vi.fn();
  const view = render(
    <Candidates
      study={study}
      task={task}
      openSource={openSource}
      closeSource={closeSource}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "预览 Class differentiation" }),
  );
  await screen.findByRole("tablist", { name: "原定义读法" });
  await reading().findByText("Original social definition");
  const body = view.container.querySelector(".card-reader")!;
  body.scrollTop = 74;
  fireEvent.scroll(body);
  fireEvent.click(
    screen.getByRole("checkbox", { name: "选择 Class differentiation" }),
  );
  fireEvent.click(screen.getByRole("tab", { name: "来源" }));
  body.scrollTop = 57;
  fireEvent.scroll(body);
  const source = await screen.findByRole("button", {
    name: "Original cited work · p. 10",
  });
  fireEvent.click(source);
  expect(openSource).toHaveBeenCalledWith(
    expect.objectContaining({ document_id: "source", page: 10 }),
  );
  view.rerender(
    <Candidates
      study={study}
      task={task}
      openSource={openSource}
      closeSource={closeSource}
      sourcePreview={<p>Original cited passage</p>}
    />,
  );
  expect(screen.getByText("Original cited passage")).toBeTruthy();
  const back = screen.getByRole("button", { name: "返回原定义" });
  expect(document.activeElement).toBe(back);
  fireEvent.click(back);
  expect(closeSource).toHaveBeenCalled();
  view.rerender(
    <Candidates
      study={study}
      task={task}
      openSource={openSource}
      closeSource={closeSource}
    />,
  );
  expect(document.activeElement).toBe(source);
  expect(body.scrollTop).toBe(57);
  fireEvent.click(screen.getByRole("tab", { name: "定义" }));
  expect(body.scrollTop).toBe(74);
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择 Class differentiation",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "返回候选列表" }));
  expect(view.container.querySelector(".candidate-show-detail")).toBeNull();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "预览 Class differentiation" }),
  );
});

it("returns focus to the citation opened from a saved concept assessment", async () => {
  const study = makeStudy();
  const source = {
    result_ref: "assessment-source",
    document_id: "source",
    release: "release",
    title: "Assessment cited work",
    page: 4,
  };
  const assessment = {
    id: "assessment",
    status: "succeeded",
    references: [
      {
        kind: "variable",
        request: {
          kind: "variable",
          measurement: social.measurement,
          concept: "Alienability",
        },
      },
    ],
    result: { sources: [source] },
  } as Task;
  const props = {
    study,
    task,
    tasks: [task, assessment],
    openSource: vi.fn(),
    closeSource: vi.fn(),
  };
  const view = render(<Candidates {...props} />);
  fireEvent.click(
    screen.getByRole("button", { name: "预览 Class differentiation" }),
  );
  await screen.findByRole("tablist", { name: "原定义读法" });
  fireEvent.click(screen.getByRole("tab", { name: "概念评估" }));
  const citation = screen.getByRole("button", {
    name: "Assessment cited work p. 4",
  });
  fireEvent.click(citation);
  expect(props.openSource).toHaveBeenCalledWith(source);
  view.rerender(
    <Candidates {...props} sourcePreview={<p>Assessment passage</p>} />,
  );
  const back = screen.getByRole("button", { name: "返回原定义" });
  expect(document.activeElement).toBe(back);
  fireEvent.click(back);
  view.rerender(<Candidates {...props} />);
  expect(document.activeElement).toBe(citation);
});

it("shows checked direct candidates when an adjacent candidate remains unread", () => {
  const groups = task.result!.candidate_groups!;
  const adjacent: Candidate = {
    ...social,
    read_status: "unread",
    data_gaps: ["Full definition unread"],
  };
  const view = render(
    <Candidates
      study={makeStudy()}
      task={{
        ...task,
        result: {
          ...task.result!,
          candidate_groups: [
            {
              ...groups[0],
              candidates: [language],
              adjacent_candidates: [adjacent],
            },
            groups[1],
          ],
        },
      }}
    />,
  );
  expect(screen.getByRole("status").textContent).toBe("查找已完成");
  expect(screen.getByRole("heading", { name: "其他检索线索" })).toBeTruthy();
  view.rerender(
    <Candidates
      study={makeStudy()}
      task={{
        ...task,
        result: {
          ...task.result!,
          candidate_groups: [
            {
              ...groups[0],
              status: "partial",
              gaps: ["Source definition not provided: grambank:GB059"],
              candidates: [language],
              adjacent_candidates: [adjacent],
            },
            groups[1],
          ],
        },
      }}
    />,
  );
  expect(screen.getByRole("status").textContent).toBe("部分候选已返回");
});

it("retains honest partial, running and failed states without substituting the catalogue", async () => {
  const partial = {
    ...task,
    status: "running",
    result: undefined,
    partial_candidate_groups: [
      {
        ...task.result!.candidate_groups![0],
        status: "partial",
        gaps: ["Candidate screening not completed"],
        candidates: [
          {
            ...language,
            data_gaps: ["Source definition not provided: grambank:GB059"],
          },
        ],
      },
    ],
  } as Task;
  const view = render(<Candidates study={makeStudy()} task={partial} />);
  expect(screen.getByRole("status").textContent).toBe("查找中，已有候选可看");
  fireEvent.click(screen.getByRole("button", { name: "预览 Alienability" }));
  await screen.findByRole("tablist", { name: "原定义读法" });
  await reading().findByText("Original language definition");
  expect(
    screen.queryByText(
      /Candidate screening not completed|Source definition not provided/,
    ),
  ).toBeNull();
  view.rerender(
    <Candidates
      study={makeStudy()}
      task={{
        ...partial,
        status: "failed",
        error: "Search offline",
        partial_candidate_groups: [],
      }}
      cards={[
        {
          ...language.measurement,
          name: language.name,
          database: language.database,
          description: language.definition,
          path: "card.json",
        },
      ]}
    />,
  );
  expect(screen.getByRole("alert").textContent).toBe("查找未完成");
  expect(screen.queryByText("Search offline")).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByText("原始变量目录")).toBeNull();
});

it("keeps excluded candidates unselected and save failure visible without claiming success", async () => {
  const study = makeStudy();
  study.server.exclusions = [
    {
      kind: "measurement",
      id: language.measurement.id,
      reason: "",
      origin: { actor: "user" },
    },
  ];
  const save = vi.fn(async () => {
    throw Error("Save offline");
  });
  render(<Candidates study={study} task={task} save={save} />);
  const checkbox = screen.getByRole("checkbox", {
    name: "选择 Alienability",
  }) as HTMLInputElement;
  expect(checkbox.disabled).toBe(true);
  expect(checkbox.checked).toBe(false);
  fireEvent.click(
    screen.getByRole("checkbox", { name: "选择 Class differentiation" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "加入研究（1）" }));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Save offline",
  );
  expect(screen.queryByText(/已加入/)).toBeNull();
  expect(
    (
      screen.getByRole("button", {
        name: "加入研究（1）",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(false);
});

it("uses the refreshed research after adding, including a later exclusion", async () => {
  const study = makeStudy();
  const save = vi.fn(async () => {});
  const view = render(<Candidates study={study} task={task} save={save} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Alienability" }));
  fireEvent.click(screen.getByRole("button", { name: "加入研究（1）" }));
  await within(
    screen.getByRole("button", { name: "预览 Alienability" }),
  ).findByText("已加入研究");
  study.server.materials = [material(language.measurement)];
  study.server.bag = [material(language.measurement).id];
  view.rerender(<Candidates study={study} task={task} save={save} />);
  study.server.bag = [];
  study.server.exclusions = [
    {
      kind: "measurement",
      id: language.measurement.id,
      reason: "",
      origin: { actor: "user" },
    },
  ];
  view.rerender(<Candidates study={study} task={task} save={save} />);
  expect(screen.queryByText(/已加入/)).toBeNull();
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择 Alienability",
      }) as HTMLInputElement
    ).checked,
  ).toBe(false);
});

it("offers a first search directly and sends it only on submit", async () => {
  const retry = vi.fn(async () => {});
  render(<Candidates study={makeStudy()} retry={retry} />);
  expect(screen.queryByRole("button", { name: "补充寻找" })).toBeNull();
  const query = screen.getByRole("textbox", { name: "想查找什么变量？" });
  fireEvent.change(query, { target: { value: "亲属关系" } });
  expect(retry).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "请助手寻找" }));
  await waitFor(() => expect(retry).toHaveBeenCalledWith("亲属关系", false));
});

it("submits a supplementary natural-language search while retaining saved candidates", async () => {
  const retry = vi.fn(async (_description: string) => {});
  render(<Candidates study={makeStudy()} task={task} retry={retry} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Alienability" }));
  const supplement = screen.getByRole("button", { name: "补充寻找" });
  fireEvent.click(supplement);
  expect(retry).not.toHaveBeenCalled();
  const direction = screen.getByRole("textbox", {
    name: "描述希望补充寻找的变量或研究概念",
  });
  expect(document.activeElement).toBe(direction);
  fireEvent.change(direction, {
    target: { value: "  寻找更多亲属关系变量  " },
  });
  fireEvent.click(screen.getByRole("button", { name: "请助手寻找" }));
  await waitFor(() =>
    expect(retry).toHaveBeenCalledWith("寻找更多亲属关系变量", true),
  );
  expect(document.activeElement).toBe(supplement);
  expect(supplement.getAttribute("aria-expanded")).toBe("false");
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择 Alienability",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  expect(screen.getAllByRole("checkbox")).toHaveLength(2);
});

it("adjusts the fixed candidate pane width with the splitter keyboard", async () => {
  const view = render(<Candidates study={makeStudy()} task={task} />);
  fireEvent.click(screen.getByRole("button", { name: "预览 Alienability" }));
  await screen.findByRole("tablist", { name: "原定义读法" });
  const splitter = screen.getByRole("separator", { name: "调整候选列表宽度" });
  expect(splitter.getAttribute("aria-valuenow")).toBe("270");
  fireEvent.keyDown(splitter, { key: "ArrowRight" });
  expect(splitter.getAttribute("aria-valuenow")).toBe("290");
  expect(
    (
      view.container.querySelector(".candidate-browser") as HTMLElement
    ).style.getPropertyValue("--candidate-list-width"),
  ).toBe("290px");
});

it("shows removable selection tags across concepts without explanatory footer text", async () => {
  render(
    <Candidates study={makeStudy()} task={task} save={vi.fn(async () => {})} />,
  );
  expect(screen.queryByText("查找变量")).toBeNull();
  expect(screen.queryByRole("searchbox")).toBeNull();
  expect(screen.queryByText("勾选后加入研究，预览不会改变选择。")).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Alienability" }));
  fireEvent.click(
    screen.getByRole("checkbox", { name: "选择 Class differentiation" }),
  );
  const tags = screen.getByRole("list", { name: "待加入变量" });
  expect(within(tags).getAllByRole("listitem")).toHaveLength(2);
  fireEvent.click(concept(/^Hierarchy/));
  fireEvent.click(
    within(tags).getByRole("button", {
      name: "取消选择 Class differentiation",
    }),
  );
  expect(within(tags).getAllByRole("listitem")).toHaveLength(1);
  expect(screen.getByRole("button", { name: "加入研究（1）" })).toBeTruthy();
  expect(screen.queryByRole("region", { name: "当前定义预览" })).toBeNull();
  fireEvent.click(concept(/^Alienability/));
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择 Class differentiation",
      }) as HTMLInputElement
    ).checked,
  ).toBe(false);
  fireEvent.click(
    within(tags).getByRole("button", { name: "取消选择 Alienability" }),
  );
  expect(within(tags).queryByRole("listitem")).toBeNull();
  expect(screen.queryByRole("button", { name: /加入研究（/ })).toBeNull();
});

it("restores a saved batch, checked choices and both reading positions after remount", async () => {
  const study = makeStudy();
  vi.mocked(study.updateContext).mockImplementation((patch) => {
    Object.assign(study.context, patch);
  });
  const expanded = {
    ...task,
    result: {
      ...task.result,
      candidate_groups: [
        task.result!.candidate_groups![0],
        {
          ...task.result!.candidate_groups![1],
          candidates: Array.from({ length: 12 }, (_, index) => ({
            ...language,
            measurement: {
              id: `grambank:GB${index}`,
              sha256: `digest-${index}`,
            },
            name: `Hierarchy ${index + 1}`,
          })),
        },
      ],
    },
  } as Task;
  const view = render(<Candidates study={study} task={expanded} />);
  fireEvent.click(concept(/^Hierarchy/));
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Hierarchy 12" }));
  fireEvent.click(screen.getByRole("button", { name: "预览 Hierarchy 12" }));
  await screen.findByRole("tablist", { name: "原定义读法" });
  const list = view.container.querySelector(".candidate-list")!;
  const reader = view.container.querySelector(".card-reader")!;
  list.scrollTop = 180;
  reader.scrollTop = 100;
  fireEvent.scroll(list);
  fireEvent.scroll(reader);
  view.unmount();

  const later = {
    ...task,
    id: "later",
    result: {
      ...task.result,
      candidate_groups: [
        {
          ...task.result!.candidate_groups![1],
          candidates: [{ ...language, name: "Hierarchy from a later batch" }],
        },
      ],
    },
  } as Task;
  const restored = render(
    <Candidates study={study} task={expanded} tasks={[expanded, later]} />,
  );
  expect(concept(/^Hierarchy/).getAttribute("aria-pressed")).toBe("true");
  expect(
    within(screen.getByRole("region", { name: "候选列表" })).getByText("12 项"),
  ).toBeTruthy();
  expect(screen.getByText("2 / 2")).toBeTruthy();
  expect(
    screen.getByRole("checkbox", { name: "选择 Hierarchy 12" }),
  ).toHaveProperty("checked", true);
  expect(
    screen
      .getByRole("button", { name: "预览 Hierarchy 12" })
      .getAttribute("aria-current"),
  ).toBe("true");
  expect(
    restored.container.querySelector(".candidate-show-detail"),
  ).toBeTruthy();
  expect(restored.container.querySelector(".candidate-list")!.scrollTop).toBe(
    180,
  );
  await screen.findByRole("tablist", { name: "原定义读法" });
  expect(restored.container.querySelector(".card-reader")!.scrollTop).toBe(100);
  fireEvent.click(concept(/^Hierarchy/));
  expect(screen.getByText("2 / 2")).toBeTruthy();
  expect(restored.container.querySelector(".card-reader")!.scrollTop).toBe(100);
  fireEvent.click(screen.getByRole("button", { name: "返回候选列表" }));
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "预览 Hierarchy 12" }),
  );
  expect(restored.container.querySelector(".candidate-list")!.scrollTop).toBe(
    180,
  );
});

it("retains previous candidates and active choices while a supplementary task returns new groups", async () => {
  const study = makeStudy();
  const view = render(<Candidates study={study} task={task} tasks={[task]} />);
  fireEvent.click(
    screen.getByRole("checkbox", { name: "选择 Class differentiation" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "预览 Class differentiation" }),
  );
  await screen.findByRole("tablist", { name: "原定义读法" });
  const next = {
    ...task,
    id: "supplement",
    status: "running",
    result: undefined,
    partial_candidate_groups: [],
  } as Task;
  view.rerender(<Candidates study={study} task={next} tasks={[task, next]} />);
  expect(screen.getAllByRole("checkbox")).toHaveLength(2);
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择 Class differentiation",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  expect(await reading().findByText("Original social definition")).toBeTruthy();
  view.rerender(
    <Candidates
      study={study}
      task={{
        ...next,
        partial_candidate_groups: [
          {
            ...task.result!.candidate_groups![0],
            candidates: [
              {
                ...language,
                measurement: { id: "grambank:NEW", sha256: "new" },
                name: "Supplement",
              },
            ],
          },
        ],
      }}
      tasks={[task]}
    />,
  );
  expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  expect(
    screen
      .getByRole("button", { name: "预览 Class differentiation" })
      .getAttribute("aria-current"),
  ).toBe("true");
});

it("discusses the visible candidate independently of checked choices and clears it for source reading", async () => {
  const study = makeStudy();
  const changed = vi.fn();
  const view = render(
    <Candidates study={study} task={task} onDiscussionReference={changed} />,
  );
  expect(changed).toHaveBeenLastCalledWith(null);
  fireEvent.click(
    screen.getByRole("checkbox", { name: "选择 Class differentiation" }),
  );
  expect(changed).toHaveBeenLastCalledWith(null);
  fireEvent.click(
    screen.getByRole("button", { name: "预览 Class differentiation" }),
  );
  await screen.findByRole("tablist", { name: "原定义读法" });
  expect(changed).toHaveBeenLastCalledWith({
    kind: "variable",
    measurement: social.measurement,
    concept: "Alienability",
  });
  view.rerender(
    <Candidates
      study={study}
      task={task}
      onDiscussionReference={changed}
      sourcePreview={<p>Original literature</p>}
    />,
  );
  expect(changed).toHaveBeenLastCalledWith(null);
  view.rerender(
    <Candidates study={study} task={task} onDiscussionReference={changed} />,
  );
  expect(changed).toHaveBeenLastCalledWith({
    kind: "variable",
    measurement: social.measurement,
    concept: "Alienability",
  });
  fireEvent.click(concept(/^Hierarchy/));
  expect(changed).toHaveBeenLastCalledWith(null);
});

it.each(["succeeded", "stopped", "failed"] as const)(
  "keeps saved discovery candidates readable after %s with an empty final answer",
  (status) => {
    const saved = {
      ...task,
      status,
      result: { candidate_groups: [] },
      partial_candidate_groups: task.result!.candidate_groups,
    } as Task;
    render(
      <Candidates
        study={makeStudy()}
        task={saved}
        requestedGroup={{ id: "hierarchy" }}
      />,
    );
    expect(concept(/Hierarchy/).getAttribute("aria-pressed")).toBe("true");
    expect(
      screen.getByRole("button", { name: "预览 Alienability" }),
    ).toBeTruthy();
    expect(
      screen
        .getByRole("checkbox", { name: "选择 Alienability" })
        .getAttribute("checked"),
    ).toBeNull();
    expect(screen.queryByRole("button", { name: /加入研究（/ })).toBeNull();
    if (status === "succeeded")
      expect(screen.getByRole("status").textContent).toBe("部分候选已返回");
  },
);

it("keeps an explicit final no-match decision authoritative over earlier discovery candidates", () => {
  const final = {
    ...task,
    result: {
      candidate_groups: [
        {
          ...task.result!.candidate_groups![0],
          candidates: [],
          status: "no_matches",
        },
      ],
    },
    partial_candidate_groups: task.result!.candidate_groups,
  } as Task;
  render(<Candidates study={makeStudy()} task={final} />);
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.getByText("暂无可审阅的候选。")).toBeTruthy();
});

it("switches between many concept groups by their complete name and retains the selected candidates", () => {
  const base = task.result!.candidate_groups![0];
  const names = [
    "亲属称谓",
    "亲属称谓的区别",
    "亲属称谓的地区分布",
    "亲属称谓中母系与父系的区别",
  ];
  const groups = names.map((concept, index) => ({
    ...base,
    branch: { ...base.branch, id: `group-${index}`, concept },
    candidates: index === 3 ? [social] : [language],
  }));
  render(
    <Candidates
      study={makeStudy()}
      task={
        {
          ...task,
          result: { ...task.result, candidate_groups: groups },
        } as Task
      }
    />,
  );
  const picker = screen.getByRole("combobox", { name: "研究概念" });
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 Alienability" }));
  fireEvent.change(picker, { target: { value: "group-3" } });
  expect(
    screen.getByRole("button", { name: "预览 Class differentiation" }),
  ).toBeTruthy();
  fireEvent.change(picker, { target: { value: "group-0" } });
  expect(
    screen.getByRole("checkbox", { name: "选择 Alienability" }),
  ).toHaveProperty("checked", true);
});

it("keeps a failed initial search beside its editable question without opening an empty candidate reader", async () => {
  const retry = vi
    .fn()
    .mockRejectedValueOnce(new Error("查找服务暂不可用，请稍后重试"));
  render(<Candidates study={makeStudy()} retry={retry} />);
  const question = screen.getByRole("textbox", { name: "想查找什么变量？" });
  fireEvent.change(question, { target: { value: "语序和介词" } });
  fireEvent.click(screen.getByRole("button", { name: "请助手寻找" }));
  const error = await screen.findByRole("alert");
  expect(error.textContent).toContain("查找服务暂不可用");
  expect(error.closest("form")).toBe(question.closest("form"));
  expect(question).toHaveProperty("value", "语序和介词");
  expect(screen.queryByRole("region", { name: "候选列表" })).toBeNull();
  expect(screen.getByRole("button", { name: "请助手寻找" })).toHaveProperty(
    "disabled",
    false,
  );
});

it("keeps problem drafts separate from direct lookup and saves only selected versions", async () => {
  const study = makeStudy();
  study.server.exclusions = [
    {
      kind: "measurement",
      id: "wals:82A",
      reason: "",
      origin: { actor: "user" },
    },
  ];
  const cards = ["81A", "82A", "85A"].map((code) => ({
    id: "wals:" + code,
    database: "wals",
    name: "Order " + code,
    description: "",
    path: "",
    sha256: code,
  }));
  cards.push({ ...cards[0], id: "grambank:GB012", name: "Grambank entry", database: "grambank", sha256: "GB012" });
  const retry = vi.fn();
  const save = vi
    .fn()
    .mockRejectedValueOnce(new Error("保存失败"))
    .mockResolvedValue(undefined);
  const openCard = vi.fn();
  render(<Candidates {...{ study, cards, retry, save, openCard }} />);
  const click = (name: string | RegExp) =>
    fireEvent.click(screen.getByRole("button", { name }));
  click("语序与介词");
  expect(retry).not.toHaveBeenCalled();
  click("按名称或编号");
  const query = screen.getByRole("searchbox", { name: "变量名或编号" });
  expect(
    (screen.getByRole("checkbox", { name: /82A/ }) as HTMLInputElement)
      .disabled,
  ).toBe(true);
  fireEvent.change(query, { target: { value: "ＷＡＬＳ 81a" } });
  click(/Grambank/);
  expect(screen.getByText(/其他数据库有 1 项/)).toBeTruthy();
  click("查看其他数据库的结果");
  expect(document.activeElement).toBe(query);
  expect(query).toHaveProperty("value", "ＷＡＬＳ 81a");
  expect(retry).not.toHaveBeenCalled();
  click(/查看原定义.*81A/);
  expect(openCard).toHaveBeenCalledWith(cards[0]);
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.change(query, { target: { value: "85A" } });
  fireEvent.click(screen.getByRole("checkbox"));
  click("加入研究（2）");
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "保存失败",
  );
  click("加入研究（2）");
  await waitFor(() =>
    expect(screen.queryByLabelText("待加入的目录变量")).toBeNull(),
  );
  expect(save).toHaveBeenLastCalledWith([
    { id: "wals:81A", sha256: "81A" },
    { id: "wals:85A", sha256: "85A" },
  ]);
  click("按研究问题");
  expect(screen.getByDisplayValue(/查找描述主语/)).toBeTruthy();
  expect(retry).not.toHaveBeenCalled();
});

it("uses the latest explicit correspondence for this question and reopens each prior reading", () => {
  const original = task.result!.candidate_groups![0];
  const old = {
    ...task,
    id: "first",
    inquiry_id: "q",
    result: {
      ...task.result!,
      candidate_groups: [{ ...original, candidates: [language] }],
    },
  };
  const next = {
    ...task,
    id: "again",
    inquiry_id: "q",
    result: {
      ...task.result!,
      candidate_groups: [
        {
          ...original,
          branch: { ...original.branch, id: "new-local-id" },
          candidates: [],
          adjacent_candidates: [
            {
              ...language,
              definition_status: "source_text" as const,
              applicability: "只涵盖一个子类。",
            },
          ],
        },
      ],
    },
  };
  const other = { ...old, id: "other", inquiry_id: "a different question" };
  const initial = { ...old, id: "initial", inquiry_id: undefined };
  const history = [initial, old, other, next];
  const view = render(
    <Candidates study={makeStudy()} tasks={history} task={next} />,
  );
  expect(screen.getByRole("heading", { name: "其他检索线索" })).toBeTruthy();
  // A single merged concept needs no separate concept navigator.
  expect(screen.queryByRole("navigation", { name: "研究概念" })).toBeNull();
  expect(
    screen.getAllByRole("button", { name: "预览 Alienability" }),
  ).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "预览 Alienability" }));
  expect(reading().getByText("只涵盖一个子类。")).toBeTruthy();
  view.rerender(<Candidates study={makeStudy()} tasks={history} task={old} />);
  expect(screen.queryByRole("heading", { name: "其他检索线索" })).toBeNull();
  expect(screen.queryByText("只涵盖一个子类。")).toBeNull();
});

it("previews the earlier candidate without reading a new card by id", async () => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  const study = makeStudy();
  study.server.id = "r";
  const later = { ...catalogueCard, sha256: "new", name: "Later meaning" };
  vi.mocked(request).mockResolvedValue({
    status: "unverified", original: null, current: null, current_measurement: null,
  });
  render(<Candidates study={study} task={task} cards={[later]} />);
  fireEvent.click(screen.getByRole("button", {name: "预览 Alienability"}));
  expect(reading().getByText("Original language definition")).toBeTruthy();
  expect(reading().queryByText("Later meaning")).toBeNull();
  expect(httpAdapter.measurement).not.toHaveBeenCalled();
  fireEvent.click(reading().getByRole("button", {name: "查看变量定义"}));
  await screen.findByText(/无法核实引用时的定义/);
  expect(request).toHaveBeenCalledWith("/researches/r/references/variable", expect.objectContaining({
    readOnly: true, body: JSON.stringify({ measurement: language.measurement }),
  }), undefined);
});
