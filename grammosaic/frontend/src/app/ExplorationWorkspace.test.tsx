// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  readResearchElementsDrop,
  writeResearchElementsDrag,
} from "../shared/ResearchElement";
import type { Study } from "../shared/study";
import { material } from "../test/materials";
import { ExplorationWorkspace } from "./ExplorationWorkspace";
import {
  materialExploration,
  type ExplorationReference,
} from "./explorationPages";

vi.mock("../features/samples/LazyExploration", () => ({
  SourceExploration: () => null,
}));
afterEach(cleanup);

it("adds, removes and drops actual materials independently of their shared measurement", () => {
  const first = material({ id: "grambank:GB001", sha256: "sha" }, "全范围材料");
  const second = {
    ...first,
    id: "scoped",
    name: "限定范围材料",
    included_codes: [0, 1],
    scope: {
      kind: "language" as const,
      family_roots: ["fami1234"],
      excluded_family_roots: [],
    },
  };
  const study = {
    server: {
      id: "study",
      bag: [first.id],
      exclusions: [],
      materials: [first, second],
    },
  } as unknown as Study;
  const onChange = vi.fn();
  const onScope = vi.fn();
  const onProcessing = vi.fn();
  function View() {
    const [reference, setReference] = useState<ExplorationReference>({
      ...materialExploration([first.id]),
      object_keys: ["language"],
      reading: { view: "map" as const },
    });
    return (
      <ExplorationWorkspace
        study={study}
        cards={[]}
        reference={reference}
        active
        onChange={(next) => {
          onChange(next);
          setReference(next);
        }}
        onProcessing={onProcessing}
        onScope={onScope}
        openMaterials={vi.fn()}
      />
    );
  }
  render(<View />);
  const toolbar = within(screen.getByLabelText("当前观察材料"));
  const operations = within(screen.getByRole("group", { name: "材料操作" }));
  fireEvent.click(operations.getByRole("button", { name: "设置范围" }));
  fireEvent.click(operations.getByRole("button", { name: "加工" }));
  expect(onScope).toHaveBeenCalledOnce();
  expect(onProcessing).toHaveBeenCalledOnce();
  expect(onChange).not.toHaveBeenCalled();
  expect(
    toolbar.queryByRole("button", { name: "从当前观察移出 全范围材料" }),
  ).toBeNull();
  expect(toolbar.queryByRole("button", { name: "添加材料" })).toBeNull();
  expect(toolbar.queryByRole("button", { name: "样本对照" })).toBeNull();

  const data = new Map<string, string>();
  const dataTransfer = {
    setData: (type: string, content: string) => {
      data.set(type, content);
    },
    getData: (type: string) => data.get(type) ?? "",
    get types() {
      return [...data.keys()];
    },
  } as unknown as DataTransfer;
  writeResearchElementsDrag(dataTransfer, "another-study", [
    { kind: "material", material_id: second.id },
  ]);
  fireEvent.drop(screen.getByLabelText("当前观察材料"), { dataTransfer });
  expect(screen.getByRole("alert").textContent).toBe("请取用当前研究的材料。");
  expect(onChange).not.toHaveBeenCalled();
  writeResearchElementsDrag(dataTransfer, "study", [
    { kind: "material", material_id: first.id },
  ]);
  fireEvent.drop(screen.getByLabelText("当前观察材料"), { dataTransfer });
  // Dropping the same object does not clear the map selection or the common sample.
  expect(onChange).not.toHaveBeenCalled();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(toolbar.getByText("Grambank GB001")).toBeTruthy();
  writeResearchElementsDrag(dataTransfer, "study", [
    { kind: "material", material_id: second.id },
  ]);
  fireEvent.drop(screen.getByLabelText("当前观察材料"), { dataTransfer });
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({
      query: expect.objectContaining({ variables: [first.id, second.id] }),
    }),
  );
  expect(toolbar.getByText("Grambank GB001，已限定范围，仅纳入 2 类")).toBeTruthy();
  fireEvent.click(
    toolbar.getByRole("button", { name: "从当前观察移出 限定范围材料" }),
  );
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({
      query: expect.objectContaining({ variables: [first.id] }),
    }),
  );
  expect(screen.queryByRole("alert")).toBeNull();
});

it("preserves pinned material copies when adding and removing current materials", () => {
  const pinned = material(
    { id: "grambank:GB001", sha256: "old" },
    "保存时名称",
  );
  const added = material({ id: "grambank:GB002", sha256: "new" }, "新增材料");
  const current = {
    ...pinned,
    name: "当前名称",
    measurement: { ...pinned.measurement, sha256: "changed" },
  };
  const study = {
    server: {
      id: "study",
      bag: [current.id, added.id],
      exclusions: [],
      materials: [current, added],
    },
  } as unknown as Study;
  const onChange = vi.fn();
  function View() {
    const [reference, setReference] = useState<ExplorationReference>({
      kind: "exploration",
      query: {
        variables: [pinned.id],
        input_materials: [pinned],
        offset: 0,
        limit: 100,
      },
    });
    return (
      <ExplorationWorkspace
        study={study}
        cards={[]}
        reference={reference}
        active
        onChange={(next) => {
          onChange(next);
          setReference(next);
        }}
        onProcessing={vi.fn()}
        openMaterials={vi.fn()}
      />
    );
  }
  render(<View />);
  expect(screen.getByText("保存时名称")).toBeTruthy();
  expect(screen.getByText("Grambank GB001")).toBeTruthy();
  expect(screen.queryByText("当前名称")).toBeNull();
  const data = new Map<string, string>();
  const dataTransfer = {
    setData: (type: string, content: string) => data.set(type, content),
    getData: (type: string) => data.get(type) ?? "",
    get types() {
      return [...data.keys()];
    },
  } as unknown as DataTransfer;
  writeResearchElementsDrag(dataTransfer, "study", [
    { kind: "material", material_id: added.id },
  ]);
  fireEvent.drop(screen.getByLabelText("当前观察材料"), { dataTransfer });
  expect(onChange.mock.lastCall?.[0].query.input_materials).toEqual([
    pinned,
    added,
  ]);
  fireEvent.click(
    screen.getByRole("button", { name: "从当前观察移出 新增材料" }),
  );
  expect(onChange.mock.lastCall?.[0].query.input_materials).toEqual([pinned]);
  fireEvent.dragStart(screen.getByText("保存时名称"), { dataTransfer });
  expect(readResearchElementsDrop(dataTransfer)?.references).toEqual([
    {
      kind: "exploration",
      query: {
        variables: [pinned.id],
        input_materials: [pinned],
        offset: 0,
        limit: 100,
      },
    },
  ]);
});
