import { expect, it } from "vitest";
import { material } from "../test/materials";
import { processingReference, productInputs } from "./processingPages";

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
    kind: "processing_draft",
    draft: { variables: [source] },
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
    kind: "processing_draft",
    draft: {
      variables: [second, { ...first, scope: proposedScope }],
      focus: { variable_ids: [second.id, first.id] },
      transform_draft: null,
    },
  });
  expect(processingReference(page, [first])).toBeNull();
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
          id: original.id,
          adoption: original.adoption,
          scope,
        },
      ],
    },
  });
});

it("reopens the adoption used by a saved measurement after its source material was narrowed", () => {
  const saved = material({ id: "wals:81A", sha256: "word-order" });
  const input = {
    ...saved,
    adoption: { id: saved.id, digest: "world" },
    name: "优势语序",
  };
  const current = {
    ...input,
    adoption: { id: saved.id, digest: "local" },
    scope: {
      kind: "language" as const,
      family_roots: ["indo1319"],
    },
  };
  const other = {
    ...input,
    id: "another",
    adoption: { id: "another", digest: "world" },
  };
  expect(productInputs([input], [other, current])).toEqual([input]);
  expect(() => productInputs([saved], [saved])).toThrow(/原材料/);
  expect(() => productInputs([input], [other])).toThrow(/原材料/);
  expect(() =>
    productInputs(
      [input],
      [
        {
          ...current,
          measurement: { ...current.measurement, sha256: "different" },
        },
      ],
    ),
  ).toThrow(/原材料/);
});
