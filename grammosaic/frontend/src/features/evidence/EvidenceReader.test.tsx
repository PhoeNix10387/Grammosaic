// @vitest-environment jsdom
import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ProgressReport } from "../../shared/api/report";
import { request } from "../../shared/api/client";
import { reportOriginal } from "../report/reportOriginals";
import { EvidenceReader, VisitOriginal, type Location } from "./EvidenceReader";

vi.mock("../../shared/Modal", () => ({
  Modal: ({ children, headingContent }: { children: ReactNode; headingContent?: ReactNode }) =>
    <div>{headingContent}{children}</div>,
}));
vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const mark = {
  kind: "code",
  id: "run",
  artifact_name: "both.view.json",
  selection_ids: ["both-0"],
} as const;
const cell = {
  kind: "common_sample",
  id: "pairs",
  sample_reading: {
    weighting: "equal_language",
    axes: ["parent", "location"],
    cell: ["mother", "island"],
    metric: "row_proportion",
  },
};

function open(target: Location) {
  const visit = vi.fn();
  render(
    <VisitOriginal.Provider value={visit}>
      <EvidenceReader research="study" target={target} close={vi.fn()} />
    </VisitOriginal.Provider>,
  );
  return visit;
}

it("preserves distinct citation captions and identifies the original page", async () => {
  const target = {kind: "task", id: "answer"} as const;
  const passage = {kind: "passage", id: "result:paper", pointer: "/data/value/units/2/text"};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "助手答复",
    inputs: [{role: "cited", target: passage, label: "重新分析", detail: "重新分析"}],
  }).mockResolvedValueOnce({
    target: passage, title: "来源读件",
    original: {
      source: {title: "An original study", year: 2023},
      reading: {location: {page: 8}}, content: {text: "Original wording."},
    },
  });
  open(target);
  fireEvent.click(await screen.findByRole("button", {name: /重新分析/}));
  expect(await screen.findByRole("heading", {name: "An original study"})).toBeTruthy();
  expect(screen.getByText(/2023\s+第 8 页/)).toBeTruthy();
  expect(screen.getByText("Original wording.")).toBeTruthy();
});

it("preserves the cited mark when navigating through the same answer twice", async () => {
  const task = { kind: "task", id: "answer" } as const;
  const answer = {
    target: task,
    title: "助手答复",
    inputs: [
      { role: "cited", label: "依据", target: mark },
      {
        role: "available",
        label: "另一份资料",
        target: { kind: "input", id: "run", artifact_name: "other.csv" },
      },
    ],
  };
  const chart = {
    target: mark,
    title: "地区图",
    original: { marks: ["母系组"] },
  };
  vi.mocked(request)
    .mockResolvedValueOnce(answer)
    .mockResolvedValueOnce(chart)
    .mockResolvedValueOnce(answer)
    .mockResolvedValueOnce(chart);
  const visit = open(task);
  const clickMark = async () =>
    fireEvent.click(await screen.findByRole("button", { name: /图中选区/ }));
  await clickMark();
  await screen.findByRole("heading", { name: "母系组" });
  fireEvent.click(screen.getByRole("button", { name: /返回上一处/ }));
  await clickMark();
  fireEvent.click(await screen.findByRole("button", { name: /打开原件/ }));
  expect(visit).toHaveBeenCalledWith(mark);
  const [path, opts] = vi.mocked(request).mock.calls.at(-1)!;
  expect(path).toBe("/researches/study/evidence/trace");
  expect(JSON.parse(String(opts?.body))).toEqual(mark);
});

it("keeps the weighting and denominators from the report to the sample", async () => {
  const el = document.createElement("a");
  el.dataset.workbenchObject = JSON.stringify(cell);
  const original = reportOriginal({ html: el.outerHTML } as ProgressReport, 0);
  expect(original).toEqual(cell);
  if (original.kind !== "common_sample") throw new Error();
  vi.mocked(request).mockResolvedValueOnce({
    title: "语言与社会",
    target: cell,
    original: {
      weighting: "equal_language",
      count: 110,
      total_weight: 93,
      cell_labels: ["母系", "岛屿"],
      selected_cell: {
        members: 27,
        weight: 24.5,
        row_total: 28,
        row_proportion: 0.875,
        column_total: 49,
        column_proportion: 0.5,
      },
    },
  });
  const visit = open(original);
  const node = await screen.findByLabelText("所选单元格");
  expect(node.querySelector('[data-focus="true"]')?.textContent).toContain(
    "24.5 / 28",
  );
  expect(node.textContent).toContain("24.5 / 49");
  fireEvent.click(screen.getByRole("button", { name: /查看样本/ }));
  expect(visit).toHaveBeenCalledWith(cell);
});

it("retains the exact saved result reading instead of replacing it with the entire fit", () => {
  const target = {
kind:"code",id:"fit",artifact_name:"fit.science.json",pointer:"/items/0",
  };
  const link = document.createElement("a");
  link.dataset.workbenchObject = JSON.stringify(target);
  expect(reportOriginal({ html: link.outerHTML } as ProgressReport, 0)).toEqual(
    { kind: "evidence", target },
  );
});

it("shows a selected member at its original position on the full sample", async () => {
  const target: Location = {
    kind: "common_sample",
    id: "pairs",
    sample_reading: {
      weighting: "equal_language",
      member_index: 43,
      metric: "weight",
    },
  };
  vi.mocked(request).mockResolvedValueOnce({
    target,
    title: "共同样本",
    original: {
      weighting: "equal_language",
      count: 110,
      total_weight: 93,
      language_count: 93,
      members: [
        { language_name: "Marshallese", society_name: "Jaluit", weight: 0.5 },
      ],
    },
  });
  const visit = open(target);
  const member = await screen.findByLabelText("所选成员");
  expect(member.textContent).toContain("第 44 条");
  expect(member.textContent).toContain("Marshallese × Jaluit");
  fireEvent.click(screen.getByRole("button", { name: /查看样本/ }));
  expect(visit).toHaveBeenCalledWith(target);
});

it("keeps the return to the cited edition reachable inside the evidence dialog", async () => {
  const back = vi.fn();
  const close = vi.fn();
  const target = {kind:"record", id:"correction"} as const;
  vi.mocked(request).mockResolvedValueOnce({ target, title: "组内比较", original: {text: "七组资料"} });
  render(<EvidenceReader research="study" target={target} close={close} returnToReport={back} />);
  await screen.findByText("七组资料");
  fireEvent.click(screen.getByRole("button", {name:"返回报告"}));
  expect(back).toHaveBeenCalledOnce();
  expect(close).not.toHaveBeenCalled();
});
