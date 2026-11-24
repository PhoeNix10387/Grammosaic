import { expect, it } from "vitest";
import type { components } from "./api/generated";
import { materialSelectionScope } from "./researchVariables";

it("composes material sides and rejects inconsistent same-side scopes", () => {
  const language: components["schemas"]["Material"] = {
    id: "material:y",
    measurement: { id: "grambank:Y", sha256: "hash" },
    name: "Y",
    scope: {
      kind: "language",
      family_roots: ["branch"],
      excluded_family_roots: [],
    },
  };
  const society: components["schemas"]["Material"] = {
    id: "material:x",
    measurement: { id: "dplace:X", sha256: "hash" },
    name: "X",
    scope: {
      kind: "society",
      society_areas: ["A"],
      excluded_society_areas: [],
    },
  };
  expect(materialSelectionScope([language, society])).toMatchObject({
    family_roots: ["branch"],
    society_areas: ["A"],
  });
  expect(
    materialSelectionScope([
      language,
      {
        ...language,
        id: "other",
        scope: {
          kind: "language",
          family_roots: [],
          excluded_family_roots: [],
        },
      },
    ]),
  ).toBeNull();
});
