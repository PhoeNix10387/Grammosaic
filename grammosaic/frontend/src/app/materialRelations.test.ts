import { expect, it } from "vitest";
import type { components } from "../shared/api/generated";
import { material } from "../test/materials";
import { materialRelations } from "./materialRelations";
import type { SavedSample } from "./tableInputs";
import type { MaterialQuestion } from "./useMaterialDesk";

type S = components["schemas"];
const original = material({ id: "grambank:GB043", sha256: "source" }, "名词双数");
const retained = { id: original.id, digest: "then" };
const revised = { ...retained, digest: "now" };
const other = { ...retained, id: "another-material" };
const ref = "sample:pairs";
const exact = ref + "/exact_glottocode";
const outputs = [{ name: "counts.csv" }];
const source = { run_id: "first", artifact_name: "counts.csv" };

function table(sample_ref: string, adoption: S["ContentReference"]): SavedSample {
  return {
    sample_ref, unit: "original_language", count: 2, language_count: 2,
    society_count: 0, counterfactual: false, matching: null,
    columns: [{
      id: "c", name: original.name, measurement_id: original.measurement.id, unit: "language",
      material: { ...original, id: adoption.id, adoption },
    }],
  };
}

function run(run_id: string, fields: Partial<S["SampleRun"]>): S["SampleRun"] {
  return { run_id, title: "双数比例", status: "succeeded", analysis_id: null, inputs: [], ...fields };
}

function mounted(adoption: S["ContentReference"]): S["MaterialRunInput"] {
  return { title: original.name, name: "dual", adoption, outputs };
}

const input = { kind: "common_sample", name: "pairs", sample_ref: ref, outputs };

it("matches both parts of a retained adoption in tables, mounts and question uses, never names", () => {
  const tables = [table(ref, retained), table("new", revised), table("other", other)];
  const questions: MaterialQuestion[] = [
    { id: "q1", text: "双数比例", uses: [{ adoption: retained, role: "adopted", purpose: "主分析" }] },
    { id: "q2", text: "双数比例", uses: [
      { adoption: other, role: "adopted", purpose: "主分析" },
      { adoption: retained, role: "alternative", purpose: "备选" },
    ] },
    { id: "q3", text: "双数比例", uses: [{ adoption: revised, role: "adopted", purpose: "新判读" }] },
    { id: "q4", text: "双数比例", uses: [{ adoption: other, role: "adopted", purpose: "另一个变量" }] },
  ];
  const links: S["SampleLinks"] = {
    runs: [
      run("first", { materials: [mounted(retained)] }),
      run("derived", { materials: [{ ...mounted(retained), source }] }),
      run("mount", { materials: [{ ...mounted(retained), outputs: [] }, mounted(revised)] }),
      run("unrelated", { materials: [mounted(revised), mounted(other)] }),
      ...tables.map(({ sample_ref }) => run(sample_ref, { inputs: [{ ...input, sample_ref }] })),
    ],
  };
  const { items, highlights } = materialRelations(links, undefined, retained, tables, questions);
  expect(new Set(items.map(item => item.id))).toEqual(new Set(["first", "derived", "mount", ref]));
  const byId = new Map(items.map(item => [item.id, item]));
  expect(byId.get("first")).toMatchObject({ kind: "run", used: true });
  expect(byId.get("derived")?.labels).toContain("经中间表");
  expect(byId.get("first")?.labels).not.toEqual(byId.get("derived")?.labels);
  expect(byId.get("mount")?.used).toBe(false);
  expect(byId.get(ref)?.used).toBe(true);
  expect(highlights.get("q1")?.used).toBe(true);
  expect(highlights.get("q2")?.used).toBe(false);
  expect(highlights.has("q3")).toBe(false);
  expect(highlights.has("q4")).toBe(false);
});

it("keeps the two question links to one analysis without attributing a calculation to either question", () => {
  const analysis_id = "shared";
  const links: S["SampleLinks"] = {
    analyses: [{
      analysis_id, title: "双数比例", attached_refs: [ref],
      questions: [
        { question_id: "q1", text: "按配对计数？", purpose: "初算" },
        { question_id: "q2", text: "按语言计数？", purpose: "复核" },
      ],
    }],
    runs: [
      run("first", { analysis_id, inputs: [{ ...input, sample_ref: exact }] }),
      run("second", { analysis_id, inputs: [{ ...input, kind: "artifact", sample_ref: exact, source }] }),
      run("third", { analysis_id, inputs: [{ ...input, outputs: [] }] }),
    ],
  };
  const { items, highlights } = materialRelations(links, ref, undefined, [], []);
  expect(items).toHaveLength(1);
  expect(items[0]).toMatchObject({ id: analysis_id, kind: "analysis", used: true });
  expect([...items[0].labels]).toEqual(expect.arrayContaining([
    "仅精确匹配", expect.stringMatching(/中间表.*精确匹配/), expect.stringMatching(/原表.*仅挂载/),
  ]));
  expect(highlights.get(analysis_id)?.used).toBe(true);
  expect(highlights.get("q1")?.used).toBe(false);
  expect(highlights.get("q2")?.used).toBe(false);
});

it("distinguishes attachments, mentions and unused mounts, rejecting similar table suffixes", () => {
  const links: S["SampleLinks"] = {
    analyses: [
      { analysis_id: "attached", title: "双数比例", attached_refs: [exact], questions: [] },
      { analysis_id: "copy", title: "双数比例", attached_refs: [exact + "-copy"], questions: [] },
    ],
    runs: [
      run("mounted", { inputs: [{ ...input, outputs: [] }, { ...input, sample_ref: ref + "-new" }] }),
      run("mentioned", { inputs: [{ ...input, kind: "value", outputs: [] }] }),
      run("near", { inputs: [{ ...input, sample_ref: exact + "_extra" }] }),
      run("nested", { inputs: [{ ...input, sample_ref: exact + "/exact_glottocode" }] }),
    ],
  };
  const { items } = materialRelations(links, ref, undefined, [], []);
  const labels = new Map(items.map(item => [item.id, [...item.labels].join()]));
  expect(items).toHaveLength(3);
  expect(items.every(item => !item.used)).toBe(true);
  expect(labels.get("attached")).toMatch(/仅关联/);
  expect(labels.get("mounted")).toMatch(/仅挂载/);
  expect(labels.get("mentioned")).toMatch(/引用/);
});
