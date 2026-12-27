import { expect, it } from "vitest";
import {
  changeExplorationMaterials,
  explorationIdentity,
  explorationLabel,
  materialExploration,
} from "./explorationPages";
import { material } from "../test/materials";

it("identifies editions of a fixed list by the saved version and size regardless of tab order", () => {
  const source = material({ id: "wals:81A", sha256: "word-order" }, "主要语序");
  const original = materialExploration([source.id]);
  const label = (ref: string, list: {ref: string; count: number; edition: number}) => explorationLabel({
    ...original, query: { ...original.query, member_list_ref: ref, input_materials: [source] },
  }, [], new Map(), { ...list, title: "双后置" });
  const second = { ref: "v2", count: 57, edition: 2 };
  expect(label("v2", second).title).toBe("名单第 2 版，57 条　WALS 81A　双后置");
  const first = label("v1", { ref: "v1", count: 58, edition: 1 });
  expect(first.title).toBe("名单第 1 版，58 条　WALS 81A　双后置");
  expect(first.tooltip).toContain("主要语序");
  expect(label("v1", second).title).not.toContain("57 条");
});

it("names same-title versions by their own scope and does not relabel a different selection", () => {
  const source = material({id: "wals:81A", sha256: "word-order"}, "Order of Subject, Object and Verb");
  const saved = {
    ...source, adoption: {id: source.id, digest: "sov"}, included_codes: ["81A-1"],
    scope: {kind: "language" as const, excluded_family_roots: ["sino1245"]},
  };
  const original = materialExploration([source.id]);
  const summaries = new Map([["sov", {
    material: saved, interpretation: "", source_declaration: true,
    scope_labels: {sino1245: "Sino-Tibetan"}, included_labels: ["SOV"],
  }]]);
  const label = (copy: typeof source) => explorationLabel({
    ...original, query: { ...original.query, input_materials: [copy] },
  }, [source], summaries);
  const scoped = label(saved);
  expect(scoped.title).toBe("排除 Sino-Tibetan，仅取 SOV　WALS 81A");
  expect(scoped.tooltip).toContain("Sino-Tibetan (sino1245)，仅取 SOV (81A-1)");
  expect(label({...saved, scope: source.scope}).title).toBe("仅取 SOV　WALS 81A");
  expect(label({...saved, included_codes: ["81A-2"]}).title).not.toContain("SOV");
  expect(label({...source, adoption: {id: source.id, digest: "all"}}).title).toBe("全部语系　WALS 81A");
  expect(explorationLabel(original, [source], summaries).title).toBe("探索 " + source.name);
});

it("distinguishes explicit adopted inputs while sharing reading modes on one page", () => {
  const saved = material({ id: "grambank:GB001", sha256: "old" }, "saved");
  const original = materialExploration([saved.id]);
  const pinned = {
    ...original,
    query: { ...original.query, input_materials: [saved] },
  };
  expect(explorationIdentity(pinned)).not.toBe(explorationIdentity(original));
  expect(explorationIdentity({ ...pinned, reading: { view: "map" } })).toBe(
    explorationIdentity(pinned),
  );
  expect(
    explorationIdentity({
      ...pinned,
      query: {
        ...pinned.query,
        input_materials: [
          { ...saved, measurement: { ...saved.measurement, sha256: "new" } },
        ],
      },
    }),
  ).not.toBe(explorationIdentity(pinned));
});

it("opens joint distribution only for distinct materials", () => {
  expect(materialExploration(["a", "a"]).reading?.view).toBe("map");
  expect(materialExploration(["b", "a"]).reading?.view).toBe("distribution");
  expect(materialExploration(["b", "a"]).query.variables).toEqual(["b", "a"]);
});

it("keeps a retained adoption on add and remove and never swaps versions on a duplicate drop", () => {
  const a = material({ id: "grambank:GB043", sha256: "1" }, "名词双数");
  const b = material({ id: "dplace:EA076", sha256: "2" }, "继承");
  const old = { ...a, adoption: { id: a.id, digest: "applied" } };
  const today = { ...a, adoption: { id: a.id, digest: "edited" } };
  const base = materialExploration([a.id]);
  const page = { ...base, query: { ...base.query, input_materials: [old] } };
  const add = (next = b) =>
    changeExplorationMaterials(
      page,
      [...new Set([a.id, next.id])],
      [today, b],
      [next],
    );
  expect(add().query.input_materials).toEqual([old, b]);
  expect(
    changeExplorationMaterials(add(), [a.id], [today, b]).query.input_materials,
  ).toEqual([old]);
  expect(() => add(today)).toThrow("另一版本");
  expect(add(old)).toBe(page);
  expect(
    explorationIdentity({
      ...page,
      query: { ...page.query, input_materials: [{ ...old, name: "改名" }] },
    }),
  ).toBe(explorationIdentity(page));
});
