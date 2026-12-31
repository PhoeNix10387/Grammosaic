import { expect, it } from "vitest";
import {
  changeExplorationMaterials,
  explorationIdentity,
  explorationLabel,
  findExploration,
  materialExploration,
  updateExplorationPage,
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
  expect(scoped.title).toBe("固定 WALS 81A　排除 Sino-Tibetan，仅取 SOV");
  expect(scoped.tooltip).toContain("Sino-Tibetan (sino1245)，仅取 SOV (81A-1)");
  expect(label({...saved, scope: source.scope}).title).toBe("固定 WALS 81A　仅取 SOV");
  expect(label({...saved, included_codes: ["81A-2"]}).title).not.toContain("SOV");
  expect(label({...source, adoption: {id: source.id, digest: "all"}}).title).toBe("固定 WALS 81A　全部语系");
  expect(explorationLabel(original, [saved], summaries).title).toBe("探索 WALS 81A　排除 Sino-Tibetan，仅取 SOV");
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

const a = material({ id: "wals:81A", sha256: "1" }, "主宾动");
const b = material({ id: "wals:85A", sha256: "2" }, "介词");
const c = material({ id: "dplace:EA076", sha256: "3" }, "继承");
const adopted = {...a, adoption: { id: a.id, digest: "initial" }};

it("identifies the columns actually read, including hidden sample columns, independently of supplied copy order", () => {
  const base = materialExploration([a.id, b.id]);
  const query = {
    ...base.query,
    sample_variables: [a.id, b.id, c.id],
    input_materials: [adopted, b, c],
  };
  const key = (patch: Partial<typeof base.query>) => explorationIdentity({...base, query:{...query, ...patch}});
  const normalized = {...adopted, scope:{kind:"language" as const}};
  expect(key({input_materials:[c, normalized, b], offset: 20, limit: 20})).toBe(key({}));
  expect(key({sample_variables:null})).toBe(key({sample_variables:null, input_materials:[b, adopted]}));
  for (const patch of [
    {variables:[b.id, a.id]}, {sample_variables:null}, {sample_variables:[a.id, b.id]},
    {input_materials:null}, {input_materials:[adopted, b]},
    {input_materials:[adopted, b, {...c, included_codes:[1]}]},
    {input_materials:[a, b, c]}, {member_list_ref:"list:1"},
    {society_collection_id:"ea"}, {matching_language_source:"wals" as const},
    {pairing_from:{sample_ref:"abc", scenario_ref:"alternative"}},
  ]) expect(key(patch)).not.toBe(key({}));
});

it("resumes the selected live page only while every input is still current, including across a reload", () => {
  const ref = materialExploration([a.id]);
  const live = {id:"current", title:"观察", reference:ref};
  const fixed = {...ref, query:{...ref.query, input_materials:[adopted]}};
  const selection = {
    ...fixed, object_keys:["language:a"], common_sample_ref:"old:s", reading:{view:"table" as const},
  };
  const held = updateExplorationPage(live, selection, [adopted]);
  const explicit = updateExplorationPage({...live, id:"saved", reference:fixed}, selection, [adopted]);
  const pages = JSON.parse(JSON.stringify([explicit, held]));
  expect(findExploration(pages, ref, [adopted], explicit.id)).toEqual(held);
  expect(findExploration(pages, fixed, [adopted], held.id)).toEqual(explicit);
  expect(updateExplorationPage(held, fixed, [adopted]).reference).toEqual(ref);
  expect(updateExplorationPage(explicit, fixed, [adopted]).reference).toEqual(fixed);
  const changed = [{...adopted, included_codes:["1"]}];
  expect(findExploration(pages, ref, changed)).toBeUndefined();
  expect(findExploration(pages, fixed, changed, held.id)).toEqual(held);
  expect(updateExplorationPage(held, fixed, changed).reference).toEqual(fixed);
  expect(findExploration([held], ref, [])).toBeUndefined();
  expect(held.reference).toEqual(selection);
});

it("keeps registered additions live, preserves other versions and never overwrites a working scope", () => {
  const other = {...b, adoption:{id:b.id, digest:"other"}};
  const inputs = [adopted, other];
  const ref = materialExploration([a.id]);
  const next = [a.id,b.id];
  expect(changeExplorationMaterials(ref, next, inputs, [adopted, other]).query.input_materials).toBeUndefined();
  const old = {...other, adoption:{id:b.id, digest:"first"}};
  expect(changeExplorationMaterials(ref, next, inputs, [old]).query.input_materials).toEqual([adopted, old]);
  expect(() => changeExplorationMaterials(ref, next, inputs, [old, other])).toThrow("另一版本");
  const subset = {...adopted, included_codes:["1"]};
  const working = {...ref, query:{...ref.query, input_materials:[subset]}};
  expect(() => changeExplorationMaterials(working, next, inputs, inputs)).toThrow("范围");
  expect(changeExplorationMaterials(working, next, inputs, [other]).query.input_materials).toEqual([subset, other]);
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
