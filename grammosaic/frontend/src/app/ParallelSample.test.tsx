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
import { CommonSampleDialog } from "../features/samples/CommonSampleDialog";
import {
  EvidenceReader,
  type Location,
} from "../features/evidence/EvidenceReader";
import { request } from "../shared/api/client";
import type { CodeRunSummary } from "../shared/api/code";
import type { Study } from "../shared/study";
import {
  ParallelSampleContext,
  ReadingStage,
  useParallelReading,
  type ReadingPin,
} from "./ParallelReading";

HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
vi.mock("../shared/api/client", async (original) => ({
  ...(await original<object>()),
  request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const fixture = () => {
  const queries: Record<string, unknown>[] = [];
  const cell = {
    row: "ov",
    column: "post",
    row_label: "宾动",
    column_label: "后置",
    members: 2,
    weight: 2,
    row_members: 4,
    column_members: 22,
    total: 31,
    row_total: 4,
    column_total: 22,
    row_proportion: 0.5,
    column_proportion: 2 / 22,
    joint_proportion: 2 / 31,
    qualifications: {},
  };
  const value = {
    sample_ref: "frozen",
    unit: "original_language",
    count: 31,
    columns: { a: { name: "动宾语序" }, b: { name: "介词" } },
    selected_cell: cell,
  };
  vi.mocked(request).mockImplementation(async (_, init) => {
    const query = JSON.parse(String(init?.body));
    queries.push(query);
    return query.view === "members"
      ? {
          ...value,
          member_indices: [query.offset || 0],
          in_cell: [!query.offset],
          members: [{ language_name: query.metric + "-" + query.offset }],
        }
      : {
          ...value,
          table: {
            axes: ["a", "b"],
            cells: [cell],
            row_labels: { ov: "宾动" },
            column_labels: { post: "后置" },
          },
        };
  });
  return queries;
};

function Reader({
  open = true,
  wide = true,
  pin,
  target,
}: {
  open?: boolean;
  wide?: boolean;
  pin?: ReadingPin;
  target?: Location;
}) {
  const state = useParallelReading(
    { kind: "code", run_id: "other-run", artifact_name: "summary.csv" },
    {
      study: { server: { id: "r" } } as Study,
      runs: [
        {
          id: "other-run",
          research_id: "r",
          artifacts: [
            { name: "summary.csv", media_type: "text/csv", sha256: "output" },
          ],
        },
      ] as unknown as CodeRunSummary[],
      cards: [],
      openMaterials: vi.fn(),
    },
    wide,
    undefined,
    "another-analysis",
    pin,
  );
  return (
    <ParallelSampleContext.Provider value={state.samples}>
      <ReadingStage comparison={state}>另一次运行的结果</ReadingStage>
      {open && target && (
        <EvidenceReader
          key={JSON.stringify(target)}
          research="r"
          target={target}
          close={vi.fn()}
        />
      )}
      {open && !target && (
        <CommonSampleDialog
          research="r"
          sampleRef="frozen"
          close={vi.fn()}
          focus={{
            axes: ["a", "b"],
            cell: ["ov", "post"],
            metric: "column_proportion",
            weighting: "members",
          }}
        />
      )}
      <output data-testid="pin">{JSON.stringify(state.pin)}</output>
    </ParallelSampleContext.Provider>
  );
}

it("pins a denominator at its original offset, compares a second one, and reopens it beside another run", async () => {
  const queries = fixture();
  const ui = render(<Reader />);
  fireEvent.click(await screen.findByRole("button", { name: "查看完整分母" }));
  fireEvent.click(await screen.findByRole("button", { name: "下一页" }));
  await screen.findByText("column_proportion-20");
  fireEvent.click(screen.getByRole("button", { name: "固定对照" }));
  const pin = JSON.parse(screen.getByTestId("pin").textContent!);
  expect(pin).toMatchObject({
    sample: { members: "denominator", offset: 20 },
    reference: {
      kind: "common_sample",
      sample_ref: "frozen",
      sample_reading: {
        axes: ["a", "b"],
        cell: ["ov", "post"],
        metric: "column_proportion",
        weighting: "members",
      },
    },
  });
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(queries).toHaveLength(3);
  fireEvent.click(screen.getByRole("button", { name: /行内.*2 \/ 4/ }));
  await screen.findByText("row_proportion-0");
  const left = await screen.findByRole("complementary", { name: "固定对照" });
  expect(await within(left).findByText("column_proportion-20")).toBeTruthy();
  expect(queries.at(-1)).toMatchObject({
    member_scope: "denominator",
    column_ids: ["a", "b"],
    metric: "column_proportion",
    offset: 20,
  });
  expect(JSON.parse(screen.getByTestId("pin").textContent!)).toEqual(pin);
  ui.rerender(<Reader wide={false} />);
  expect(screen.queryByRole("complementary")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看固定对照" }));
  expect(screen.getByRole("complementary")).toBe(left);
  fireEvent.click(screen.getByRole("button", { name: "查看当前样本" }));
  expect(screen.getByText("row_proportion-0")).toBeTruthy();
  ui.rerender(<Reader open={false} />);
  const pane = await screen.findByRole("complementary");
  expect(await within(pane).findByText("column_proportion-20")).toBeTruthy();
  expect(screen.getByText("另一次运行的结果")).toBeTruthy();
  ui.unmount();
  render(<Reader open={false} pin={pin} />);
  expect(await screen.findByText("column_proportion-20")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "取消固定" }));
  await waitFor(() => expect(screen.queryByRole("complementary")).toBeNull());
});

it.each([
  {
    kind: "upload",
    id: "file",
    version: "original-version",
    row_indices: [5],
    column: "form",
  } as Location,
  {
    kind: "code",
    id: "other-run",
    artifact_name: "summary.csv",
    row_indices: [5],
    column: "form",
  } as Location,
])(
  "keeps the exact $kind source and its original row while comparing columns",
  async (target) => {
    const queries: Location[] = [];
    vi.mocked(request).mockImplementation(async (_, init) => {
      const location = JSON.parse(String(init?.body));
      queries.push(location);
      return {
        target: location,
        title: "核查表.csv",
        inputs: [],
        original: {
          table: {
            columns: ["name", "form"],
            row_indices: [5],
            rows: [["word", "aux"]],
          },
        },
      };
    });
    const ui = render(<Reader target={target} />);
    fireEvent.click(await screen.findByRole("button", { name: "固定对照" }));
    const pin = JSON.parse(screen.getByTestId("pin").textContent!);
    if (target.kind === "upload") {
      expect(pin.reference).toMatchObject({
        file_id: "file",
        sha256: "original-version",
        row_indices: [5],
        column: "form",
      });
    } else {
      expect(pin).toMatchObject({
        sha256: "output",
        column: "form",
        reference: { run_id: "other-run", row_indices: [5] },
      });
    }
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(queries).toEqual([target]);
    ui.rerender(<Reader target={{ ...target, column: "name" }} />);
    const fixed = await screen.findByRole("complementary");
    expect((await within(fixed).findByText("aux")).dataset.focus).toBe("true");
    expect(
      within(fixed).getByText(target.kind === "upload" ? "7" : "6"),
    ).toBeTruthy();
    expect(queries.at(-1)).toEqual(target);
    const current = document.querySelector(
      ".paired-current .evidence-sheet",
    )! as HTMLElement;
    expect(within(current).getByText("word").dataset.focus).toBe("true");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(JSON.parse(screen.getByTestId("pin").textContent!)).toEqual(pin);
    fireEvent.click(within(fixed).getByRole("button", { name: "取消固定" }));
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(screen.getByRole("button", { name: "固定对照" })).toBeTruthy();
  },
);
