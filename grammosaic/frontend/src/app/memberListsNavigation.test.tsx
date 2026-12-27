// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemberLists, KeepMembers } from "../shared/MemberLists";
import type { Study } from "../shared/study";
import { material } from "../test/materials";
import { ExplorationWorkspace } from "./ExplorationWorkspace";
import {
  explorationIdentity,
  materialExploration,
  type ExplorationReference,
} from "./explorationPages";

vi.mock("../features/samples/LazyExploration", () => ({
  SourceExploration: () => null,
}));
afterEach(cleanup);

const first = material({ id: "wals:37A", sha256: "original" }, "冠词");
const second = material({ id: "wals:33A", sha256: "snapshot" }, "复数");
const inputs = [first, second];
const study = {
  server: { id: "project", bag: [], materials: inputs, exclusions: [] },
} as unknown as Study;
const page: ExplorationReference = {
  ...materialExploration(inputs.map((m) => m.id)),
  query: {
    variables: inputs.map((m) => m.id),
    input_materials: inputs,
    member_list_ref: "list:a",
    offset: 100,
    limit: 50,
  },
  common_sample_ref: "sample:a",
  object_keys: ["wals:hun"],
  selection_mode: "selected",
  site_indices: [4],
};

it("distinguishes editions in work pages, independent of highlights", () => {
  const identity = explorationIdentity(page);
  expect(explorationIdentity({ ...page, object_keys: ["wals:est"] })).toBe(
    identity,
  );
  for (const member_list_ref of ["list:b", null]) {
    expect(
      explorationIdentity({
        ...page,
        query: { ...page.query, member_list_ref },
      }),
    ).not.toBe(identity);
  }
});

it("keeps the edition while changing measurements and clears frozen positions on release", () => {
  const onChange = vi.fn<(next: ExplorationReference) => void>();
  const browse = vi.fn();
  const view = (reference: ExplorationReference) => (
    <MemberLists.Provider value={{ keep: vi.fn(), browse }}>
      <ExplorationWorkspace
        active
        cards={[]}
        study={study}
        reference={reference}
        onChange={onChange}
        onProcessing={vi.fn()}
        openMaterials={vi.fn()}
      />
    </MemberLists.Provider>
  );
  const { rerender } = render(view(page));
  fireEvent.click(screen.getByRole("button", { name: "从当前观察移出 冠词" }));
  const changed = onChange.mock.calls[0][0];
  expect(changed.query).toMatchObject({
    member_list_ref: "list:a",
    input_materials: [second],
    variables: [second.id],
    offset: 0,
  });
  expect(changed.common_sample_ref).toBeFalsy();
  expect(changed.object_keys).toBeFalsy();
  fireEvent.click(screen.getByRole("button", { name: "解除名单" }));
  const released = onChange.mock.calls[1][0];
  expect(released.query).toEqual({
    ...page.query,
    member_list_ref: null,
    offset: 0,
  });
  expect(released.object_keys).toBeFalsy();
  expect(released.site_indices).toBeFalsy();
  expect(released.common_sample_ref).toBeFalsy();
  expect(released.selection_mode).toBeFalsy();
  rerender(view(released));
  fireEvent.click(screen.getByRole("button", { name: "名单" }));
  expect(browse).toHaveBeenCalledOnce();
});

it("does not offer a save action for an empty or unanchored selection", () => {
  render(
    <MemberLists.Provider value={{ keep: vi.fn(), browse: vi.fn() }}>
      <KeepMembers source={page} count={0} />
      <KeepMembers source={{ ...page, object_keys: [] }} />
      <KeepMembers source={{ ...page, common_sample_ref: null }} />
    </MemberLists.Provider>,
  );
  expect(screen.queryByRole("button")).toBeNull();
});
