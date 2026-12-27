import { expect, it } from "vitest";
import { bagMaterials } from "./materials";
import { material } from "../test/materials";

it("resolves shelf order and current names from one material catalogue", () => {
  const first = material({ id: "grambank:A", sha256: "a" }, "名称已修改");
  const second = material({ id: "grambank:B", sha256: "b" });
  const research = { materials: [first, second], bag: [second.id, first.id] };
  expect(bagMaterials(research)).toEqual([second, first]);
  expect(bagMaterials(research)[1]).toBe(first);
});
it("rejects a dangling material reference instead of silently hiding it", () => {
  expect(() =>
    bagMaterials({ materials: [], bag: ["missing-material"] }),
  ).toThrow("固定列表引用的材料不存在：missing-material");
});
