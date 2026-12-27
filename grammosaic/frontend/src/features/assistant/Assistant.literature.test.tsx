// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Assistant } from "./Assistant";
import { workspaceApi } from "../../shared/api/workspace";
import { request } from "../../shared/api/client";
import { readResearchElementsDrop } from "../../shared/ResearchElement";
import type { Study } from "../../shared/study";
import type { Assistance } from "./useAssistant";
vi.mock("./useResearchActions", () => ({
  useResearchActions: () => ({ busy: false, unknown: false }),
}));
vi.mock("../../shared/api/client", () => ({ request: vi.fn(async () => []) }));
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: { addLiterature: vi.fn(async () => ({})) },
}));
afterEach(() => {
  cleanup();
  vi.mocked(request).mockReset().mockResolvedValue([]);
  vi.clearAllMocks();
});
it("lets the user save and drag a cited paper without sending another message or fabricating a source", async () => {
  const source = {
    work_id: "w",
    document_id: "d",
    release: "release",
    title: "Paper on languages",
    authors: [{ family: "Li", given: "Mei" }],
    year: 2024,
    page: 3,
    result_ref: "result:E1",
    identity: "chunk-one",
  };
  const citations = [
    source,
    { ...source, result_ref: "result:E2", identity: "chunk-two" },
    { ...source, result_ref: "result:E3", page: 4, identity: "chunk-three" },
  ];
  const study = {
    server: { id: "r", literature: [] },
    context: {},
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
    saveContinuity: vi.fn(async () => {}),
  } as unknown as Study;
  const send = vi.fn(),
    openSource = vi.fn();
  const assistance = {
    tasks: [
      {
        id: "t",
        status: "succeeded",
        references: [],
        result: {
          text: "参考这篇研究。",
          sources: citations,
        },
      },
    ],
    busy: false,
    send,
  } as unknown as Assistance;
  const props = {
    study,
    assistance,
    prompt: "尚未发送的问题",
    setPrompt: vi.fn(),
    openCard: vi.fn(),
    openSource,
    onNavigate: vi.fn(),
  };
  vi.mocked(request).mockImplementation(async (path, options) => {
    if (!path.endsWith("/evidence/resolve")) return [];
    const body = JSON.parse(String(options?.body));
    const citation = citations.find((item) => item.result_ref === body.reference)!;
    return {
      version: "owned-reference-navigation-v1",
      research_id: "r",
      task_id: body.task_id,
      reference: body.reference,
      status: "resolved",
      target: {
        kind: "source",
        task_id: body.task_id,
        reference: body.reference,
        document_id: citation.document_id,
        release: citation.release,
        identity: citation.identity,
        mode: "text",
        page: citation.page,
        zoom: 1,
        scroll: 0,
        offset: 0,
      },
    };
  });
  const view = render(<Assistant {...props} />);
  const literature = within(screen.getByRole("region", { name: "讨论文献" }));
  expect(
    screen.getAllByRole("button", { name: "保存到文献材料" }),
  ).toHaveLength(1);
  const wholeWork = literature.getByRole("button", { name: /^Paper on languages ?Mei Li，2024$/ });
  fireEvent.click(wholeWork);
  expect(openSource).toHaveBeenCalledExactlyOnceWith({ document_id: "d", release: "release" });
  expect(literature.getByRole("button", { name: "第 4 页" })).toBeTruthy();
  for (const [index, citation] of citations.slice(0, 2).entries()) {
    fireEvent.click(literature.getByRole("button", { name: `第 3 页（引文 ${index + 1}）` }));
    await waitFor(() => expect(props.onNavigate).toHaveBeenCalledWith(
      expect.objectContaining({
        task_id: "t",
        reference: citation.result_ref,
        target: expect.objectContaining({ page: 3, identity: citation.identity }),
      }),
    ));
  }
  const values: Record<string, string> = {};
  const transfer = {
    setData: (type: string, value: string) => {
      values[type] = value;
    },
    getData: (type: string) => values[type],
    get types() {
      return Object.keys(values);
    },
  };
  fireEvent.dragStart(
    wholeWork,
    { dataTransfer: transfer },
  );
  expect(readResearchElementsDrop(transfer)?.references).toEqual([
    { kind: "literature", work_id: "w", release: "release" },
  ]);
  fireEvent.click(screen.getByRole("button", { name: "保存到文献材料" }));
  await waitFor(() => expect(study.refresh).toHaveBeenCalled());
  expect(workspaceApi.addLiterature).toHaveBeenCalledExactlyOnceWith("r", {
    work_id: "w",
    release: "release",
  });
  expect(send).not.toHaveBeenCalled();
  view.rerender(
    <Assistant
      {...props}
      study={{
        ...study,
        server: {
          ...study.server,
          literature: [
            {
              ...source,
              origin: "library",
              doi: null,
              file_sha256: "sha",
              readable: true,
            },
          ],
        },
      }}
    />,
  );
  expect(
    (
      screen.getByRole("button", {
        name: "已保存到文献材料",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
});
