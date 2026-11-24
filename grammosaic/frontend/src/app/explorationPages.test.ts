import { expect, it } from "vitest";
import { explorationIdentity, materialExploration } from "./explorationPages";
import { material } from "../test/materials";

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
