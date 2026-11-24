// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import { NativeChartEditor } from "./NativeChartEditor";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
it.each([false, true])(
  "saves chart settings and resets category identity only for a new group column (%s)",
  async (changeGroup) => {
    const artifact = {
      name: "new.view.json",
      origin: "authored_view",
    } as CodeArtifact;
    const save = vi.spyOn(codeApi, "saveChart").mockResolvedValue(artifact);
    const saved = vi.fn();
    render(
      <NativeChartEditor
        researchId="study"
        runId="saved-run"
        columns={["category", "value", "group"]}
        rows={[
          ["B", "2", "two"],
          ["A", "3", "one"],
        ]}
        initial={{
          title: "Original",
          description: "",
          primary: false,
          chart: {
            show_legend: true,
            kind: "bar",
            source: { run_id: "saved-run", artifact_name: "data.csv" },
            x: "category",
            y: "value",
            group: "group",
            color_namespace: "catalog:variable",
            group_keys: { one: "原编码" },
          },
          selections: [],
          replaces: {
            run_id: "saved-run",
            artifact_name: "original.view.json",
          },
        }}
        onSaved={saved}
        close={vi.fn()}
        renderPreview={() => null}
      />,
    );
    if (changeGroup)
      fireEvent.change(screen.getByLabelText("分组列"), {
        target: { value: "value" },
      });
    fireEvent.click(screen.getByRole("button", { name: "顺序与图例" }));
    fireEvent.click(screen.getByRole("button", { name: "上移 A" }));
    fireEvent.change(screen.getByLabelText("A"), { target: { value: "甲" } });
    fireEvent.click(screen.getByLabelText("显示图例"));
    fireEvent.click(screen.getByRole("button", { name: "保存图形" }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith(artifact));
    expect(save).toHaveBeenCalledWith(
      "study",
      "saved-run",
      expect.objectContaining({
        chart: expect.objectContaining({
          category_order: ["A", "B"],
          category_labels: { A: "甲" },
          group: changeGroup ? "value" : "group",
          color_namespace: changeGroup ? "" : "catalog:variable",
          group_keys: changeGroup ? {} : { one: "原编码" },
          show_legend: false,
          source: { run_id: "saved-run", artifact_name: "data.csv" },
        }),
        replaces: { run_id: "saved-run", artifact_name: "original.view.json" },
      }),
    );
    expect(save.mock.calls[0][2]).not.toHaveProperty("rows");
  },
);

it("writes an explicit category scatter from original codes and key columns", async () => {
  const saved = vi.fn();
  const save = vi.spyOn(codeApi, "saveChart").mockResolvedValue({name: "new.view.json"} as CodeArtifact);
  render(
    <NativeChartEditor
      researchId="study"
      runId="run"
      columns={["code", "value", "key"]}
      rows={[["49A-9", "1", "wals:one"], ["49A-6", "2", "wals:two"]]}
      initial={{
        title: "原图",
        description: "",
        primary: false,
        chart: {kind: "scatter", source: {artifact_name: "table.csv"}, x: "value", y: "value", show_legend: false},
      }}
      onSaved={saved}
      close={vi.fn()}
      renderPreview={() => null}
    />,
  );
  fireEvent.change(screen.getByLabelText("横轴类型"), {target: {value: "category"}});
  fireEvent.change(screen.getByLabelText("横轴列"), {target: {value: "code"}});
  fireEvent.change(screen.getByLabelText("原始对象键"), {target: {value: "key"}});
  fireEvent.change(screen.getByLabelText("类别内抖动"), {target: {value: "0.16"}});
  fireEvent.click(screen.getByRole("button", {name: "顺序与图例"}));
  fireEvent.click(screen.getByRole("button", {name: "上移 49A-6"}));
  fireEvent.change(screen.getByLabelText("49A-6"), {target: {value: "6–7 格"}});
  fireEvent.click(screen.getByRole("button", {name: "保存图形"}));
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][2].chart).toMatchObject({
    x: "code", x_scale: "category", category_order: ["49A-6", "49A-9"],
    category_labels: {"49A-6": "6–7 格"}, point_key: "key", x_jitter: 0.16,
  });
});
