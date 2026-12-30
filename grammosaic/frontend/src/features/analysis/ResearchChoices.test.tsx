// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
import type { Study } from "../../shared/study";
import { ResearchChoices } from "./ResearchChoices";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});

const origin = { actor: "assistant", task_id: "task", message_event_id: 1 };
const proposal = {
  id: "suggestion",
  research_id: "r",
kind:"measurements",
  status: "pending",
  rationale: "范围覆盖目标语言",
  evidence_refs: ["source-1"],
 measurements:[{id:"GB030",sha256:"original-sha"}],
  based_on: [],
  origin,
};
function setup(proposals = [proposal], onAdopted = vi.fn()) {
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  const order: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        calls.push({ path, body: JSON.parse(String(init.body)) });
        order.push("resolve");
        return new Response(JSON.stringify({}));
      }
      return new Response(JSON.stringify(proposals));
    }),
  );
  const study = {
    server: {
      id: "r",
      version: 1,
      question: "亲属与语言是否有关",
      goal_origin: { actor: "user", task_id: null, message_event_id: 4 },
      materials: [{ id: "m", name: "亲属材料" }],
      updated_at: "2026-10-17T01:00:00Z",
analyses:[{id:"p",title:"共同样本比较"}],
      requirements: [
        {
          id: "requirement",
          version: 2,
          text: "保持源定义",
          origin,
          targets: [],
          status: "active",
          history: [],
        },
      ],
    },
    flush: vi.fn(async () => {
      order.push("research-save");
    }),
    refresh: vi.fn(async () => {
      order.push("refresh");
    }),
  } as unknown as Study;
  const beforeAdopt = vi.fn(async () => {
    order.push("editor-save");
  });
  const view = render(
    <ResearchChoices
      study={study}
      beforeAdopt={beforeAdopt}
      onAdopted={onAdopted}
    />,
  );
  return { calls, order, study, beforeAdopt, view, onAdopted };
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("shows targeted changes and flushes the editor before adoption without executing analyses", async () => {
  const { calls, order, study } = setup();
  await screen.findByText("范围覆盖目标语言");
expect(screen.getByText("GB030")).toBeTruthy();
  fireEvent.click(screen.getByText("采用建议"));
  await waitFor(() => expect(study.refresh).toHaveBeenCalled());
  expect(order).toEqual(["editor-save", "research-save", "resolve", "refresh"]);
  expect(calls).toHaveLength(1);
  expect(calls[0].path).toBe("/api/researches/r/proposals/suggestion/resolve");
  expect(calls[0].body).toEqual({
    operation_id: expect.any(String),
    outcome: "adopt",
  });
});
it("saves and removes current requirements using their own versions", async () => {
  const { calls } = setup([]);
  expect(screen.getByLabelText("专业指导").closest("details")?.open).toBe(
    false,
  );
  fireEvent.change(screen.getByLabelText("专业指导"), {
    target: { value: "保持原类别" },
  });
  fireEvent.click(screen.getByText("保存指导"));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toMatchObject({
    requirement_id: "requirement",
    expected_version: 2,
    text: "保持原类别",
    targets: [],
  });
  await waitFor(() =>
    expect(screen.getByText("撤回指导").hasAttribute("disabled")).toBe(false),
  );
  fireEvent.click(screen.getByText("撤回指导"));
  await waitFor(() => expect(calls).toHaveLength(2));
  expect(calls[1].path).toBe(
    "/api/researches/r/requirements/requirement/remove",
  );
  expect(calls[1].body).toMatchObject({ expected_version: 2 });
});

it("saves the shared research goal without requiring measurement adoption", async () => {
  const { calls, beforeAdopt } = setup([]);
  expect(screen.getByText("亲属与语言是否有关")).toBeTruthy();
  expect(screen.getByText("用户原话")).toBeTruthy();
  fireEvent.click(screen.getByText("修改目标"));
  fireEvent.change(screen.getByLabelText("当前研究目标"), {
    target: { value: "亲属与领属表达是否有关" },
  });
  fireEvent.click(screen.getByText("保存目标"));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0]).toEqual({
    path: "/api/researches/r/goal",
    body: {
      operation_id: expect.any(String),
      expected_version: 1,
      text: "亲属与领属表达是否有关",
    },
  });
  expect(beforeAdopt).not.toHaveBeenCalled();
});

it("keeps unsaved goal edits when shared state changes and loads the saved goal only on request", () => {
  const { study, beforeAdopt, view } = setup([]);
  fireEvent.click(screen.getByText("修改目标"));
  fireEvent.change(screen.getByLabelText("当前研究目标"), {
    target: { value: "本地研究方向" },
  });
  const refreshed = {
    ...study,
    server: { ...study.server, question: "共同研究方向", version: 2 },
  };
  view.rerender(
    <ResearchChoices study={refreshed} beforeAdopt={beforeAdopt} />,
  );
  expect(
    (screen.getByLabelText("当前研究目标") as HTMLTextAreaElement).value,
  ).toBe("本地研究方向");
  expect(screen.getByText(/目标已有更新/)).toBeTruthy();
  fireEvent.click(screen.getByText("载入已保存目标"));
  expect(
    (screen.getByLabelText("当前研究目标") as HTMLTextAreaElement).value,
  ).toBe("共同研究方向");
});

it("saves specific guidance targets and preserves both text and targets after a conflict", async () => {
  const { calls, study, beforeAdopt, view } = setup([]);
  const picker = screen.getAllByLabelText(
    "指导适用对象",
  )[0] as HTMLSelectElement;
  for (const option of picker.options)
    option.selected = ["material:m", "analysis:p"].includes(option.value);
  fireEvent.change(picker);
  fireEvent.change(screen.getByLabelText("专业指导"), {
    target: { value: "本地专业判断" },
  });
  fireEvent.click(screen.getByText("保存指导"));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toMatchObject({
    text: "本地专业判断",
    targets: [
      { kind: "material", id: "m" },
      { kind: "analysis", id: "p" },
    ],
  });
  const requirement = study.server.requirements![0];
  const refreshed = {
    ...study,
    server: {
      ...study.server,
      requirements: [
        {
          ...requirement,
          version: 3,
          text: "另一条专业判断",
          targets: [{ kind: "analysis" as const, id: "p" }],
          history: [
            {
              version: requirement.version,
              text: requirement.text,
              origin: requirement.origin,
              targets: requirement.targets,
              status: requirement.status,
                withdrawal_reason: null,
                recorder: null,
                source_message: null,
                source_message_event_id: null,
              references: [],
            },
          ],
        },
      ],
    },
  };
  view.rerender(
    <ResearchChoices study={refreshed} beforeAdopt={beforeAdopt} />,
  );
  expect((screen.getByLabelText("专业指导") as HTMLTextAreaElement).value).toBe(
    "本地专业判断",
  );
  expect(
    Array.from(
      (screen.getAllByLabelText("指导适用对象")[0] as HTMLSelectElement)
        .selectedOptions,
    ).map((item) => item.value),
  ).toEqual(["material:m", "analysis:p"]);
  expect(screen.getByText(/此指导已有更新/)).toBeTruthy();
  expect(screen.getByText("保持源定义").closest("details")?.open).toBe(false);
  fireEvent.click(screen.getByText("载入已保存指导"));
  expect((screen.getByLabelText("专业指导") as HTMLTextAreaElement).value).toBe(
    "另一条专业判断",
  );
});

it("keeps withdrawn guidance separate from active guidance and its history readable", () => {
  const { study, beforeAdopt, view } = setup([]);
  const requirement = study.server.requirements![0];
  view.rerender(
    <ResearchChoices
      beforeAdopt={beforeAdopt}
      study={{
        ...study,
        server: {
          ...study.server,
          requirements: [
            {
              ...requirement,
              status: "withdrawn",
              version: 3,
              history: [
                {
                  version: requirement.version,
                  text: "原专业判断",
                  origin: requirement.origin,
                  targets: [],
                  status: "active",
                  withdrawal_reason: null,
                  recorder: null,
                  source_message: null,
                  source_message_event_id: null,
                  references: [],
                },
              ],
            },
          ],
        },
      }}
    />,
  );
  expect(screen.getByText("专业指导 · 0")).toBeTruthy();
  expect(screen.queryByLabelText("专业指导")).toBeNull();
  expect(screen.queryByText("撤回指导")).toBeNull();
  expect(screen.getByText("已撤回的指导").closest("details")?.open).toBe(false);
  expect(screen.getByText("原专业判断")).toBeTruthy();
});

it("retains an unsaved guidance edit when the saved guidance is withdrawn elsewhere", () => {
  const { study, beforeAdopt, view } = setup([]);
  fireEvent.change(screen.getByLabelText("专业指导"), {
    target: { value: "尚未保存的判断" },
  });
  const requirement = study.server.requirements![0];
  view.rerender(
    <ResearchChoices
      beforeAdopt={beforeAdopt}
      study={{
        ...study,
        server: {
          ...study.server,
          requirements: [{ ...requirement, version: 3, status: "withdrawn" }],
        },
      }}
    />,
  );
  expect((screen.getByLabelText("专业指导") as HTMLTextAreaElement).value).toBe(
    "尚未保存的判断",
  );
  expect(screen.getByText(/此指导已有更新/)).toBeTruthy();
  expect(screen.getByText("保存指导").hasAttribute("disabled")).toBe(true);
});

it("saves an applicability-only revision and can return it to the whole research", async () => {
  const { calls } = setup([]);
  const picker = screen.getAllByLabelText(
    "指导适用对象",
  )[0] as HTMLSelectElement;
  for (const option of picker.options)
    option.selected = option.value === "material:m";
  fireEvent.change(picker);
  expect((screen.getByLabelText("专业指导") as HTMLTextAreaElement).value).toBe(
    "保持源定义",
  );
  expect(screen.getByText("保存指导").hasAttribute("disabled")).toBe(false);
  fireEvent.click(screen.getByText("保存指导"));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toMatchObject({
    text: "保持源定义",
    targets: [{ kind: "material", id: "m" }],
  });
  await waitFor(() => expect(picker.disabled).toBe(false));
  (
    picker.querySelector('option[value="research"]') as HTMLOptionElement
  ).selected = true;
  fireEvent.change(picker);
  expect(Array.from(picker.selectedOptions).map((item) => item.value)).toEqual([
    "research",
  ]);
});

it("refreshes after a goal version conflict without discarding the edit", async () => {
  const { study, calls } = setup([]);
  const ordinaryFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) =>
      init?.method === "POST"
        ? new Response(JSON.stringify({ detail: "目标版本已变化" }), {
            status: 409,
          })
        : ordinaryFetch(path, init),
    ),
  );
  fireEvent.click(screen.getByText("修改目标"));
  fireEvent.change(screen.getByLabelText("当前研究目标"), {
    target: { value: "本地研究方向" },
  });
  fireEvent.click(screen.getByText("保存目标"));
  await screen.findByText("目标版本已变化");
  expect(study.refresh).toHaveBeenCalledOnce();
  expect(
    (screen.getByLabelText("当前研究目标") as HTMLTextAreaElement).value,
  ).toBe("本地研究方向");
  expect(screen.queryByText("重试原操作")).toBeNull();
  expect(calls).toHaveLength(0);
});
it("allows dismissal of stale suggestions without offering adoption", async () => {
  const { calls, beforeAdopt } = setup([{ ...proposal, status: "outdated" }]);
  await screen.findByText(/已过时/);
  expect(screen.queryByText("采用建议")).toBeNull();
  fireEvent.click(screen.getByText("略过建议"));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toMatchObject({ outcome: "dismiss" });
  expect(beforeAdopt).not.toHaveBeenCalled();
});

it("retries an uncertain requirement save with its original operation identity", async () => {
  const { calls } = setup([]);
  const ordinaryFetch = globalThis.fetch;
  let fail = true;
  const bodies: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        bodies.push(String(init.body));
        if (fail) {
          fail = false;
          throw new TypeError("connection lost");
        }
      }
      return ordinaryFetch(path, init);
    }),
  );
  fireEvent.change(screen.getByLabelText("新增专业指导"), {
    target: { value: "只保留源内类别" },
  });
  fireEvent.click(screen.getByText("添加指导"));
  await screen.findByText("重试原操作");
  expect(screen.getByText("添加指导").hasAttribute("disabled")).toBe(true);
  fireEvent.click(screen.getByText("重试原操作"));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(bodies[1]).toBe(bodies[0]);
});

it("refreshes suggestions after shared content changes without a global version increment", async () => {
  const { study, beforeAdopt, view } = setup();
  await screen.findByText("范围覆盖目标语言");
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify([{ ...proposal, status: "outdated" }])),
    ),
  );
  const refreshed = {
    ...study,
    server: { ...study.server, updated_at: "2026-10-17T01:01:00Z" },
  };
  view.rerender(
    <ResearchChoices study={refreshed} beforeAdopt={beforeAdopt} />,
  );
  await screen.findByText(/已过时/);
  expect(screen.queryByText("采用建议")).toBeNull();
  expect(refreshed.server.version).toBe(study.server.version);
});
it("can refresh and resolve suggestions without an active assistant task", async () => {
  const { study, calls, beforeAdopt } = setup();
  await screen.findByText("范围覆盖目标语言");
  fireEvent.click(screen.getByRole("button", { name: "刷新建议与研究选择" }));
  await waitFor(() => expect(study.refresh).toHaveBeenCalledOnce());
  fireEvent.click(screen.getByText("略过建议"));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toMatchObject({ outcome: "dismiss" });
  expect(beforeAdopt).not.toHaveBeenCalled();
});

it("keeps pending suggestions open and reports adoption only after refreshed study", async () => {
  const onAdopted = vi.fn();
  const { study } = setup([proposal], onAdopted);
  const reason = await screen.findByText("范围覆盖目标语言");
  expect(reason.closest("details")).toBeNull();
  let release!: () => void;
  vi.mocked(study.refresh).mockImplementation(
    () =>
      new Promise<void>((resolve) => {
        release = resolve;
      }),
  );
  fireEvent.click(screen.getByText("采用建议"));
  await waitFor(() => expect(study.refresh).toHaveBeenCalledOnce());
  expect(onAdopted).not.toHaveBeenCalled();
  release();
  await waitFor(() => expect(onAdopted).toHaveBeenCalledWith(proposal));
 expect(screen.getByText(/已加入变量背包.*GB030/)).toBeTruthy();
});
it("keeps outdated suggestions collapsed and opens the original measurement",async()=>{
  const { study, view, beforeAdopt } = setup([
    { ...proposal, status: "outdated" },
  ]);
  const onInspectVariable = vi.fn();
  view.rerender(
    <ResearchChoices
      study={study}
      beforeAdopt={beforeAdopt}
      cards={[{id:"GB030", sha256:"new", name:"今天同编号的变量", database:"Grambank", path:"", description:""}]}
      onInspectVariable={onInspectVariable}
    />,
  );
  const reason = await screen.findByText("范围覆盖目标语言");
  expect(reason.closest("details")?.open).toBe(false);
  expect(screen.queryByText("今天同编号的变量")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name:/GB030/, hidden: true }),
  );
  expect(onInspectVariable).toHaveBeenCalledWith(proposal.measurements[0]);
});
it("does not report adoption when refreshing the study fails", async () => {
  const { study, onAdopted } = setup();
  await screen.findByText("范围覆盖目标语言");
  vi.mocked(study.refresh).mockRejectedValue(new Error("refresh failed"));
  fireEvent.click(screen.getByText("采用建议"));
  await screen.findByText(/refresh failed/);
  expect(onAdopted).not.toHaveBeenCalled();
  expect(screen.queryByText(/已加入变量背包/)).toBeNull();
});

it("shows named original variable objects with inspect and drag identity", async () => {
  const measurement = { id: "GB030", sha256: "original-sha" };
  const suggestion = {
    ...proposal,
    kind: "measurements",
    measurements: [measurement],
  };
  const { study, view, beforeAdopt } = setup([suggestion]);
  const onInspectVariable = vi.fn();
  view.rerender(
    <ResearchChoices
      study={study}
      beforeAdopt={beforeAdopt}
      cards={[
        {
          ...measurement,
          name: "性别区分",
          database: "Grambank",
          description: "",
          path: "",
        },
      ]}
      onInspectVariable={onInspectVariable}
    />,
  );
  const chip = await screen.findByRole("button", { name: /性别区分/ });
  fireEvent.click(chip);
  expect(onInspectVariable).toHaveBeenCalledWith(proposal.measurements[0]);
  const setData = vi.fn();
  fireEvent.dragStart(chip, { dataTransfer: { setData } });
  expect(setData).toHaveBeenCalledWith(
    RESEARCH_ELEMENT_MIME,
    JSON.stringify({
      researchId: "r",
      references: [{ kind: "variable", measurement }],
    }),
  );
});

it("keeps the professional guidance source draggable as the same original selection", async () => {
  const { study, view, beforeAdopt } = setup([]);
  const reference = {
    kind: "code" as const,
    run_id: "original",
    artifact_name: "table.csv",
    row_indices: [2, 4],
  };
  view.rerender(
    <ResearchChoices
      beforeAdopt={beforeAdopt}
      study={
        {
          ...study,
          server: {
            ...study.server,
            requirements: [
              { ...study.server.requirements![0], references: [reference] },
            ],
          },
        } as Study
      }
    />,
  );
  const source = screen.getByRole("button", { name: /table.csv.*原选择/ });
  const values: Record<string, string> = {};
  fireEvent.dragStart(source, {
    dataTransfer: {
      setData: (kind: string, value: string) => {
        values[kind] = value;
      },
    },
  });
  expect(JSON.parse(values[RESEARCH_ELEMENT_MIME]).references).toEqual([
    reference,
  ]);
  expect(
    (screen.getByRole("textbox", { name: "专业指导" }) as HTMLTextAreaElement)
      .value,
  ).toBe("保持源定义");
});

vi.mock("../assistant/ReferenceReading", () => ({
  PendingReferenceReading: ({
    research,
    reference,
    retained,
    onExplore,
  }: {
    research: string;
    reference: { kind: string };
    retained?: boolean;
    onExplore?: (reference: unknown) => void;
  }) => (
    <>
      <div aria-label="原指导资料">{JSON.stringify({ research, reference })}</div>
      {reference.kind === "exploration" && retained && onExplore && (
        <button onClick={() => onExplore({ ...reference, query: { variables: ["saved"] } })}>
          在工作区查看
        </button>
      )}
    </>
  ),
}));

it.each([
  [
    {
      kind: "visualization",
      visualization_id: "original-map",
      reading: "map",
      object_keys: ["language:north"],
    },
    "原图 · 所选 1 个对象",
  ],
  [
    {
      kind: "exploration",
      query: {
        variables: ["GB030"],
        family_roots: ["north"],
        society_areas: null,
      },
      object_keys: ["language:north"],
      reading: { view: "phylogeny" },
    },
    "原探索 · 所选 1 个对象",
  ],
  [
    { kind: "research_path", node_id: "original-finding" },
    "原研究节点 · 选中范围",
  ],
])(
  "opens and drags the original graphical guidance source %j, including revision history",
  (reference, label) => {
    const { study, view, beforeAdopt } = setup([]);
    const onExplore = vi.fn();
    const requirement = study.server.requirements![0];
    view.rerender(
      <ResearchChoices
        beforeAdopt={beforeAdopt}
        onExplore={onExplore}
        study={
          {
            ...study,
            server: {
              ...study.server,
              requirements: [
                {
                  ...requirement,
                  references: [reference],
                  history: [
                    {
                      ...requirement,
                      version: 1,
                      text: "原指导",
                      references: [reference],
                    },
                  ],
                },
              ],
            },
          } as unknown as Study
        }
      />,
    );
    const sources = screen.getAllByRole("button", {
      name: label as string,
      hidden: true,
    });
    expect(sources).toHaveLength(2);
    for (const source of sources) {
      const setData = vi.fn();
      fireEvent.dragStart(source, { dataTransfer: { setData } });
      expect(setData).toHaveBeenCalledWith(
        RESEARCH_ELEMENT_MIME,
        JSON.stringify({ researchId: "r", references: [reference] }),
      );
      fireEvent.click(source);
      expect(
        JSON.parse(screen.getByLabelText("原指导资料").textContent!),
      ).toEqual({ research: "r", reference });
      if (typeof reference !== "string" && reference.kind === "exploration") {
        fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
        expect(onExplore).toHaveBeenLastCalledWith({
          ...reference,
          query: { variables: ["saved"] },
        });
      }
      fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
    }
  },
);
