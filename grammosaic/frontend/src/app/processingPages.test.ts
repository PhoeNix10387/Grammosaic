import { expect, it } from "vitest";
import { draft, material } from "../test/materials";
import { processingReference, resumeMaterialIds, productInputs } from "./processingPages";

it("discusses the exact output on reopening a completed page and its inputs when editing the scope", () => {
  const source = material({ id: "wals:81A", sha256: "source" });
  const output = material({ id: "derived:one", sha256: "saved" }, "是否为 SOV");
  const page = {
    id: "saved",
    title: "语序",
    mode: "transform" as const,
    revision: 1,
    material_ids: [source.id],
    draft: { input_materials: [source], output_material_id: output.id },
  };
  expect(processingReference(page, [source, output])).toEqual({
    kind: "material",
    material_id: output.id,
  });
  expect(processingReference(page, [source])).toBeNull();
  expect(
    processingReference({ ...page, mode: "scope" }, [source, output]),
  ).toMatchObject({
    kind: "trial",
    draft: { variables: [{ source_material_id: source.id }] },
  });
});

it("freezes the pending scope against exact ordered source materials", () => {
  const first = material({ id: "grambank:GB001", sha256: "one" });
  const second = material({ id: "dplace:EA001", sha256: "two" });
  const proposedScope = {
    kind: "language" as const,
    family_roots: ["fami1234"],
    excluded_family_roots: [],
  };
  const page = {
    id: "scope",
    title: "范围",
    mode: "scope" as const,
    material_ids: [second.id, first.id],
    draft: { scopes: { language: proposedScope } },
    revision: 1,
  };
  const saved = [first, second];
  expect(processingReference(page, saved)).toMatchObject({
    kind: "trial",
    draft: {
      variables: [
        { id: second.id, source_material_id: second.id, scope: second.scope },
        { id: first.id, source_material_id: first.id, scope: proposedScope },
      ],
      focus: { variable_ids: [second.id, first.id] },
      transform_draft: null,
    },
  });
  expect(processingReference(page, [first])).toBeNull();
});

it("restores only exact scoped measurement versions while preserving input order", () => {
  const first = material(
    { id: "grambank:GB001", sha256: "one" },
    "same display name",
  );
  const second = material({ id: "grambank:GB002", sha256: "two" });
  const scoped = {
    ...first,
    id: "saved-scope",
    scope: {
      kind: "language" as const,
      family_roots: ["root0001", "root0002"],
      excluded_family_roots: [],
    },
  };
  const revised = {
    ...scoped,
    id: "newer-source",
    measurement: { ...first.measurement, sha256: "other" },
  };
  const original = draft({
    ...scoped,
    scope: { ...scoped.scope, family_roots: ["root0002", "root0001"] },
  });
  const other = draft(second);
  expect(
    resumeMaterialIds(
      [original, other],
      [other.id, original.id],
      [first, revised, second, scoped],
    ),
  ).toEqual([second.id, scoped.id]);
  expect(() =>
    resumeMaterialIds([original], [original.id], [first, revised]),
  ).toThrow();
});

it("keeps the adoption captured when scope editing began", () => {
  const original = {
    ...material({ id: "grambank:GB001", sha256: "one" }),
    adoption: { id: "stable", digest: "old" },
  };
  const current = {
    ...original,
    adoption: { id: "stable", digest: "current" },
  };
  const scope = { kind: "language" as const, family_roots: ["family"] };
  const page = {
    id: "scope",
    title: "范围",
    mode: "scope" as const,
    material_ids: [original.id],
    revision: 1,
    draft: { input_materials: [original], scopes: { language: scope } },
  };
  expect(processingReference(page, [current])).toMatchObject({
    draft: {
      variables: [
        {
          source_material_id: original.id,
          adoption: original.adoption,
          scope,
        },
      ],
    },
  });
});

it("resumes the saved source identity instead of another reading of the same measurement", () => {
  const first = material({ id: "grambank:GB001", sha256: "one" });
  const second = { ...first, id: "another-reading" };
  const choice = draft(second);
  expect(resumeMaterialIds([choice], [choice.id], [first, second])).toEqual([
    second.id,
  ]);
  expect(() =>
    resumeMaterialIds(
      [{ ...choice, source_material_id: null }],
      [choice.id],
      [first, second],
    ),
  ).toThrow();
});

it("resumes only matching category selections regardless of set order", () => {
  const first = {
    ...material({ id: "dplace:EA001", sha256: "one" }),
    included_codes: [1, "1"],
  };
  const choice = draft(first);
  expect(
    resumeMaterialIds(
      [choice],
      [choice.id],
      [{ ...first, included_codes: ["1", 1] }],
    ),
  ).toEqual([first.id]);
  expect(() =>
    resumeMaterialIds(
      [choice],
      [choice.id],
      [{ ...first, included_codes: [1] }],
    ),
  ).toThrow();
  expect(() =>
    resumeMaterialIds(
      [{ ...choice, included_codes: [] }],
      [choice.id],
      [{ ...first, included_codes: null }],
    ),
  ).toThrow();
});

it("reopens the adoption used by a saved measurement after its source material was narrowed", () => {
  const saved = material({id: "wals:81A", sha256: "word-order"});
  const input = {...saved, adoption:{id: saved.id, digest: "world"}, name: "优势语序"};
  const current = {...input, adoption:{id:saved.id, digest:"local"}, scope:{
    kind:"language" as const, family_roots:["indo1319"]
  }};
  const other = {...input,id:"another",adoption:{id:"another",digest:"world"}};
  expect(productInputs([input], [other, current])).toEqual([input]);
  expect(() => productInputs([input], [other])).toThrow(/原材料/);
  expect(() => productInputs([input], [{...current,measurement:{...current.measurement,sha256:"different"}}])).toThrow(/原材料/);
});
