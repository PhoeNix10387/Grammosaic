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
import { MaterialScopeEditor } from "./MaterialScopeEditor";
import type { Material } from "../../shared/api/workspace";
afterEach(cleanup);
it("sorts original counts and separates all-source exclusions from explicit selections", () => {
  const changed = vi.fn();
  function View() {
    const [scope, setScope] = useState<
      Extract<Material["scope"], { kind: "society" }>
    >({ kind: "society", society_areas: null, excluded_society_areas: ["B"] });
    return (
      <MaterialScopeEditor
        options={{ nodes: [], areas: ["A", "B"] }}
        languageCount={0}
        societyCount={2}
        languageScope={null}
        societyScope={scope}
        onLanguageChange={vi.fn()}
        onSocietyChange={(value) => {
          setScope(value);
          changed(value);
        }}
        sampleComposition={{
          area_composition: [
            { area: "A", units: 3 },
            { area: "B", units: 8 },
          ],
        }}
      />
    );
  }
  render(<View />);
  const rows = () =>
    Array.from(document.querySelectorAll(".material-scope-choice")).map(
      (row) => row.querySelector(":scope > span:last-of-type")?.textContent,
    );
  expect(rows()).toEqual(["8", "3"]);
  expect(screen.getByTitle("原保存范围的共同样本社会数")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "切换Area样本数排序" }));
  expect(rows()).toEqual(["3", "8"]);
  expect(screen.queryByRole("checkbox", { name: "纳入 A" })).toBeNull();
  const mode = screen.getByLabelText<HTMLSelectElement>("社会包含范围");
  fireEvent.click(screen.getByRole("checkbox", { name: "排除 A" }));
  expect(mode.value).toBe("all");
  expect(changed).toHaveBeenLastCalledWith({
    kind: "society",
    society_areas: null,
    excluded_society_areas: ["B", "A"],
  });
  fireEvent.change(mode, { target: { value: "groups" } });
  expect(screen.getByText("尚未选择分类，此范围为空。")).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "纳入 A" }));
  expect(changed).toHaveBeenLastCalledWith({
    kind: "society",
    society_areas: ["A"],
    excluded_society_areas: ["B"],
  });
  expect(rows()).toEqual(["3", "8"]);
  fireEvent.click(screen.getByRole("checkbox", { name: "排除 A" }));
  expect(changed).toHaveBeenLastCalledWith({
    kind: "society",
    society_areas: [],
    excluded_society_areas: ["B", "A"],
  });
  expect(
    screen.getByRole<HTMLInputElement>("checkbox", { name: "纳入 A" }).checked,
  ).toBe(false);
});
it("keeps branch selection discoverable without inventing branch counts", () => {
  render(
    <MaterialScopeEditor
      options={{
        nodes: [
          { id: "root", name: "Root", parent_id: null },
          { id: "branch", name: "Branch", parent_id: "root" },
        ],
        areas: [],
      }}
      languageCount={1}
      societyCount={0}
      languageScope={{
        kind: "language",
        family_roots: null,
        excluded_family_roots: [],
      }}
      societyScope={null}
      onLanguageChange={vi.fn()}
      onSocietyChange={vi.fn()}
      sampleComposition={{ family_composition: [{ root: "root", units: 5 }] }}
    />,
  );
  expect(screen.queryByRole("checkbox", { name: "排除 Branch" })).toBeNull();
  fireEvent.change(screen.getByRole("searchbox", { name: "查找谱系范围" }), {
    target: { value: "Branch" },
  });
  expect(screen.getByRole("checkbox", { name: "排除 Branch" })).toBeTruthy();
  expect(
    within(screen.getByRole("group", { name: "谱系范围列表" })).getByText("—"),
  ).toBeTruthy();
});

it("retains ancestor exclusions and keeps a selected branch recoverable", () => {
  const changed = vi.fn();
  function View() {
    const [scope, setScope] = useState<
      Extract<Material["scope"], { kind: "language" }>
    >({
      kind: "language",
      family_roots: ["branch"],
      excluded_family_roots: [],
    });
    return (
      <MaterialScopeEditor
        options={{
          nodes: [
            { id: "root", name: "Root", parent_id: null },
            { id: "branch", name: "Branch", parent_id: "root" },
          ],
          areas: [],
        }}
        languageCount={1}
        societyCount={0}
        languageScope={scope}
        societyScope={null}
        onLanguageChange={(value) => {
          setScope(value);
          changed(value);
        }}
        onSocietyChange={vi.fn()}
      />
    );
  }
  render(<View />);
  const excludeRoot = screen.getByRole("checkbox", { name: "排除 Root" });
  const includeBranch = screen.getByRole<HTMLInputElement>("checkbox", {
    name: "纳入 Branch",
  });
  expect(screen.getByText("纳入部分下级")).toBeTruthy();
  fireEvent.click(excludeRoot);
  expect(screen.getByText("上级已排除")).toBeTruthy();
  expect(includeBranch.disabled).toBe(true);
  expect(changed).toHaveBeenLastCalledWith({
    kind: "language",
    family_roots: ["branch"],
    excluded_family_roots: ["root"],
  });
  fireEvent.click(excludeRoot);
  expect(includeBranch.disabled).toBe(false);
  expect(includeBranch.checked).toBe(true);
});
