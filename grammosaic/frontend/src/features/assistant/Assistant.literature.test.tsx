// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Assistant } from "./Assistant";
import { workspaceApi } from "../../shared/api/workspace";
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
    result_ref: "E1",
  };
  const study = {
    server: { id: "r", literature: [] },
    context: {},
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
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
          sources: [source, { ...source, result_ref: "E2", page: 4 }],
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
  };
  const view = render(<Assistant {...props} />);
  expect(
    screen.getAllByRole("button", { name: "保存到文献材料" }),
  ).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Paper on languages Mei Li · 2024" }));
  expect(openSource).toHaveBeenCalledWith(
    expect.objectContaining({ document_id: "d", release: "release" }),
  );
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
    screen.getByRole("button", { name: "Paper on languages Mei Li · 2024" }),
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
