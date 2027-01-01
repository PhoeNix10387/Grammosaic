// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ReaderPlaceProvider, type ReaderPlaces } from "../../shared/readerPlace";
import { request } from "../../shared/api/client";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";
import { CommonSampleDialog } from "./CommonSampleDialog";
import { sampleTitle, type SampleReading } from "./sampleReadings";

HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
vi.mock("../../shared/api/client", async (original) => ({
  ...(await original<object>()),
  request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const pair = "language_society_pair";
const root = "sample:frozen";
const exact = root + "/exact_glottocode";
const contrast = { column: "g", reference: "EA076-7", comparison: "EA076-1" };
const target = { outcome_id: "y", category: "GB043-1", contrast, allocation_scope: "sample" as const };
const design = { design_ref: "design:shared", use: "比较双数标记" };
const columns = {
  g: { name: "继承方式", measurement_id: "dplace:EA076", kind: "categorical" },
  y: { name: "双数标记", measurement_id: "grambank:GB043", kind: "categorical" },
};
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const choose = (name: string, value: string) =>
  fireEvent.change(screen.getByRole("combobox", { name }), { target: { value } });

function reader({
  planned = false,
  mean = false,
  empty = false,
  huge = false,
  blocked = false,
  sharedObservations = 4,
} = {}) {
  const seen: Record<string, any>[] = [];
  vi.mocked(request).mockImplementation(async (url, init) => {
    const q = JSON.parse(String(init?.body));
    seen.push(q);
    if (url.endsWith("/trace"))
      return { target: q, title: "共同样本", original: {}, uses: [], inputs: [] };
    if (url.endsWith("/form"))
      return {
        joint: { sample_ref: root },
        uses: [
          { label: "单列说明", unit: "original_language", sample_ref: "single" },
          { label: design.use, unit: pair, sample_ref: "separate", weighting: "members", target },
        ],
      };
    const filtered = q.exact_only || q.sample_ref === exact;
    const base = {
      sample_ref: filtered ? exact : root,
      unit: mean ? "original_society" : pair,
      match_filter: filtered ? "exact_glottocode" : null,
      columns: mean ? { ...columns, y: { name: "观测量", kind: "continuous" } } : columns,
      count: filtered ? 409 : 530,
      language_count: filtered ? 397 : 447,
      society_count: 530,
      weighting: q.weighting,
      design_refs: planned ? [design.design_ref] : [],
    };
    if (q.view === "levels")
      return {
        ...base,
        levels:
          q.column_id === "y"
            ? { "GB043-1": "有", "GB043-0": "无", "": "保留原空码", unknown: "待定" }
            : { "EA076-7": "甲", "EA076-1": "乙", "EA076-9": "丙", missing: "无记录" },
        unavailable_codes:
          q.column_id === "y"
            ? { unknown: "unknown" }
            : { "EA076-9": "outside_selection", missing: "not_applicable" },
        ...(blocked &&
          q.column_id === "y" && { unavailable_roles: { group: "observed_empty_code" } }),
      };
    if (!q.estimate) return base;

    const pos = q.estimate;
    const keep = pos.retain_parent_weights;
    const within = q.weighting === "equal_language_within_group";
    const compared = pos.allocation_scope === "compared";
    // Fixed results for four counting rules, not statistics computed by the UI.
    const [a, b, c, d, delta] = mean
      ? [10, 2, 4, 2, -3]
      : filtered
        ? keep
          ? [37 / 3, 622 / 3, 5 / 2, 37, 93 / 11507]
          : [13, 208, 3, 37.5, 0.0175]
        : within
          ? [17, 235, 5, 48, 359 / 11280]
          : compared
            ? [193 / 12, 13937 / 60, 59 / 12, 2803 / 60, 0.03600422890725506]
            : q.weighting === "equal_language"
              ? [185 / 12, 3418 / 15, 53 / 12, 2743 / 60, 1085805 / 37502296]
              : [18, 244, 29, 85, 2773 / 10370];
    const swap = pos.contrast.reference !== "EA076-7";
    const removed = pos.part === "removed";
    const excluded = pos.part === "other_group";
    const original = {
      code: "EA076-7",
      label: "甲",
      rows: 244,
      languages: 235,
      event_rows: 18,
      weighted_numerator: huge ? null : a,
      weight_denominator: b,
      estimate: huge ? 1e308 : a / b,
    };
    const other = {
      code: "EA076-1",
      label: "乙",
      rows: 85,
      languages: 48,
      event_rows: 29,
      weighted_numerator: c,
      weight_denominator: d,
      estimate: c / d,
    };
    const estimate = {
      statistic: mean ? "mean" : "proportion",
      event_label: mean ? null : "有",
      estimate: empty ? null : huge ? -1e308 : swap ? -delta : delta,
      groups: [
        { side: "reference", ...(swap ? other : original) },
        {
          side: "comparison",
          ...(swap ? original : other),
          ...(empty
            ? { rows: 0, estimate: null, weighted_numerator: 0, weight_denominator: 0 }
            : {}),
        },
      ],
      shared_languages: 4,
      shared_observations: sharedObservations,
      allocation_rows: compared ? 329 : 530,
      language_count: 279,
      compared_rows: 329,
      other_group: 201,
      ...(pos.search === "Shoshoni" &&
        !removed && {
          selected_language: {
            name: "Shoshoni",
            reference: within ? "1" : "1/12",
            comparison: within ? "1" : "11/12",
          },
        }),
      selected_rows:
        pos.search === "无此名称"
          ? 0
          : pos.search === "Shoshoni" && !removed
            ? 12
            : pos.parent_index != null
              ? 1
              : ({ reference: 244, shared_languages: 21, repeated_languages: 70 } as Record<string, number>)[pos.part] ?? 1,
      restriction: filtered
        ? {
            full: 1085805 / 37502296,
            retained: 93 / 11507,
            redistributed: 0.0175,
            removed: 121,
            reweighted: 19,
          }
        : null,
    };
    return {
      ...base,
      estimate,
      sample_reading: {
        weighting: q.weighting,
        estimate: pos,
        ...(q.design && { design: q.design }),
      },
      members:
        q.view === "members"
          ? [
              {
                parent_index: pos.parent_index ?? (q.offset ? 94 : 52),
                language_name: q.offset ? "末页语言" : "Shoshoni",
                language_key: "grambank:shos1248",
                society_name: "记录一",
                society_key: "ea:A",
                qualification: "language_to_dialect",
                weight: compared && excluded ? 0 : 1 / 12,
                share_denominator: compared && excluded ? null : 12,
                original_weight: compared && excluded ? 0 : 1 / 12,
                ...(!removed && { selected_weight: compared && excluded ? 0 : 1 / 12 }),
                values: { g: excluded ? "EA076-2" : "EA076-7", y: "GB043-1" },
                observation_ids: { y: "GB043-shos1248" },
                ...(!removed && !excluded && { side: "reference", event: true }),
              },
            ]
          : undefined,
    };
  });
  return seen;
}

it("starts with the saved comparison, keeps its binding across rules and detaches an explicit reversal", async () => {
  const seen = reader({ planned: true });
  render(<CommonSampleDialog research="r" sampleRef={root} paired close={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
  expect(await screen.findByText("+26.741 个百分点")).toBeTruthy();
  expect(screen.getByText(/全表/).textContent).toBe("全表 530 对，447 个语言条目");
  expect(screen.getByText(/两组合计/).textContent).toBe("两组合计 329 对，279 个语言条目");
  expect(document.body.textContent).not.toContain(design.use);
  expect(document.body.textContent).not.toContain("·");
  expect(button("4 个语言条目跨组").parentElement?.textContent).toContain("共用 4 条结果观察");
  expect(seen.at(-1)).toMatchObject({
    view: "overview",
    weighting: "members",
    estimate: target,
    design,
  });
  expect(screen.queryByRole("combobox", { name: "结果测量" })).toBeNull();
  expect(button("参照组分子 18")).toBeTruthy();
  expect(button("比较组分母 85")).toBeTruthy();
  click("全样本语言条目等权");
  expect(await screen.findByText("+2.895 个百分点")).toBeTruthy();
  expect(button("参照组分母 227.867")).toBeTruthy();
  click("两组并集内语言条目等权");
  expect(await screen.findByText("+3.6 个百分点")).toBeTruthy();
  expect(button("参照组分子 16.083")).toBeTruthy();
  expect(button("参照组分母 232.283")).toBeTruthy();
  expect(button("比较组分子 4.917")).toBeTruthy();
  expect(button("比较组分母 46.717")).toBeTruthy();
  expect(screen.getByText(/事件 29 \/ 85 对/)).toBeTruthy();
  expect(screen.getByText(/分配权重时共 329 对/)).toBeTruthy();
  expect(seen.at(-1)).toMatchObject({
    weighting: "equal_language", estimate: { allocation_scope: "compared" }, design,
  });
  click("组内语言条目等权");
  expect(await screen.findByText("+3.183 个百分点")).toBeTruthy();
  expect(seen.at(-1)?.estimate.allocation_scope).toBe("sample");
  expect(seen.at(-1)).toMatchObject({ weighting: "equal_language_within_group", design });
  expect(button("比较组分子 5")).toBeTruthy();
  click("交换两组");
  expect(await screen.findByText("-3.183 个百分点")).toBeTruthy();
  expect(seen.at(-1)?.design).toBeUndefined();
  expect(seen.at(-1)?.estimate.contrast).toEqual({
    column: "g",
    reference: "EA076-1",
    comparison: "EA076-7",
  });
  click("← 返回共同样本");
  expect(screen.getByRole("dialog", { name: "共同样本" })).toBeTruthy();
});

it("keeps the two-group allocation and original observation when tracing shared and repeated entries", async () => {
  const seen = reader({ sharedObservations: 0 });
  const focus: SampleReading = {
    weighting: "equal_language",
    estimate: {
      ...target,
      allocation_scope: "compared",
      retain_parent_weights: false,
      part: "shared_languages",
    },
  };
  render(<CommonSampleDialog research="r" sampleRef={root} close={vi.fn()} focus={focus} />);
  expect(await screen.findByText(/共 21 对/, { selector: "caption" })).toBeTruthy();
  expect(screen.getByText("GB043-shos1248")).toBeTruthy();
  expect(button("两组并集内语言条目等权").getAttribute("aria-pressed")).toBe("true");
  expect(button("4 个语言条目跨组").getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText(/共用 0 条结果观察/)).toBeTruthy();
  expect(sampleTitle(focus)).toContain("两组共有的语言条目（两组并集内语言条目等权）");
  click("查看重复条目");
  await screen.findByText(/共 70 对/, { selector: "caption" });
  expect(screen.getByText("+3.6 个百分点")).toBeTruthy();
  expect(seen.at(-1)).toMatchObject({
    view: "members", weighting: "equal_language",
    estimate: { allocation_scope: "compared", part: "repeated_languages" },
  });
  click("下一页");
  await screen.findByText("末页语言");
  click("查看原记录");
  expect(seen.at(-1)).toMatchObject({
    id: root,
    sample_reading: {
      weighting: "equal_language",
      estimate: { allocation_scope: "compared", part: "repeated_languages", parent_index: 94 },
    },
  });
  fireEvent.click(screen.getAllByRole("button", { name: /关闭/ }).at(-1)!);
  click("4 个语言条目跨组");
  await screen.findByText(/共 21 对/, { selector: "caption" });
  expect(seen.at(-1)).toMatchObject({ offset: 0, ...focus });
  click("其他组 201 对");
  expect(await screen.findByRole("cell", { name: "0" })).toBeTruthy();
  expect(screen.queryByText("已退出")).toBeNull();
  expect(screen.getByText("+3.6 个百分点")).toBeTruthy();
  expect(seen.at(-1)?.estimate).toMatchObject({ allocation_scope: "compared", part: "other_group" });
  click("4 个语言条目跨组");
  click("全样本语言条目等权");
  await screen.findByText("+2.895 个百分点");
  expect(seen.at(-1)?.estimate).toMatchObject({ allocation_scope: "sample", part: "shared_languages" });
});

it.each(["row_proportion", "column_proportion"])(
  "takes the %s event and reference from the cell without guessing the second group",
  async (metric) => {
    const seen = reader();
    const row = metric === "row_proportion";
    render(
      <CommonSampleDialog
        research="r"
        sampleRef={root}
        close={vi.fn()}
        focus={{
          weighting: "members",
          axes: row ? ["g", "y"] : ["y", "g"],
          cell: row ? ["EA076-7", "GB043-1"] : ["GB043-1", "EA076-7"],
          metric,
        }}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
    await screen.findAllByRole("option", { name: /EA076-1/ });
    expect(seen.some((q) => q.estimate)).toBe(false);
    expect(
      (screen.getByRole("combobox", { name: "计入分子的事件" }) as HTMLSelectElement).value,
    ).toBe("GB043-1");
    expect((screen.getByRole("combobox", { name: "参照组" }) as HTMLSelectElement).value).toBe(
      "EA076-7",
    );
    choose("比较组", "EA076-1");
    await screen.findByText("+26.741 个百分点");
    expect(seen.at(-1)?.estimate).toMatchObject(target);
    click("参照组分子 18");
    expect(await screen.findByText("Shoshoni")).toBeTruthy();
    expect(seen.at(-1)?.estimate.part).toBe("reference_event");
    click("参照组分母 244");
    await screen.findByRole("navigation", { name: "贡献翻页" });
    click("下一页");
    await screen.findByText("末页语言");
    expect(seen.at(-1)).toMatchObject({ offset: 12, estimate: { part: "reference" } });
    click("查看原记录");
    expect(seen.at(-1)).toMatchObject({
      id: root,
      sample_reading: {
        weighting: "members",
        estimate: { ...target, part: "reference", parent_index: 94 },
      },
    });
  },
);

it("distinguishes retained and redistributed exact weights and preserves removed parent rows in a citation", async () => {
  const seen = reader();
  const close = vi.fn();
  render(
    <CommonSampleDialog
      research="r"
      sampleRef={root}
      close={close}
      focus={{
        weighting: "equal_language",
        estimate: { ...target, part: "compared", retain_parent_weights: false },
      }}
    />,
  );
  await screen.findByText("+2.895 个百分点");
  expect(await screen.findByRole("region", { name: "贡献明细" })).toBeTruthy();
  choose("配对范围", "exact");
  await screen.findByText("+1.75 个百分点");
  click(/沿用原权重/);
  await screen.findByText("+0.808 个百分点");
  expect(seen.at(-1)).toMatchObject({
    exact_only: true,
    estimate: { retain_parent_weights: true },
  });
  click(/重分后改变/);
  await screen.findByText("Shoshoni");
  expect(seen.at(-1)?.estimate.part).toBe("reweighted");
  click(/退出 121 对/);
  await screen.findByText(/排除前的权重/);
  expect(screen.getByText("1/12")).toBeTruthy();
  expect(screen.getByText("已退出")).toBeTruthy();
  click("查看原记录");
  expect(seen.at(-1)).toMatchObject({
    id: exact,
    sample_reading: {
      weighting: "equal_language",
      estimate: { ...target, part: "removed", retain_parent_weights: true, parent_index: 52 },
    },
  });
  fireEvent.click(screen.getAllByRole("button", { name: /关闭/ }).at(-1)!);
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Shoshoni" } });
  await screen.findByText("Shoshoni");
  const take = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, take, { once: true });
  click(/用所选记录继续讨论/);
  expect(close).not.toHaveBeenCalled();
  expect(take.mock.calls[0][0].detail.intent).toBe("ask");
  expect(take.mock.calls[0][0].detail.references).toEqual([
    {
      kind: "common_sample",
      sample_ref: exact,
      sample_reading: {
        weighting: "equal_language",
        estimate: { ...target, part: "removed", search: "Shoshoni", retain_parent_weights: true },
      },
    },
  ]);
});

it("reopens one member using its unfiltered index, including index zero, and can return to its group", async () => {
  const seen = reader({ planned: true });
  const focus: SampleReading = {
    weighting: "equal_language_within_group",
    design,
    estimate: {
      ...target,
      part: "reference",
      parent_index: 0,
      retain_parent_weights: true,
    },
  };
  render(<CommonSampleDialog research="r" sampleRef={exact} close={vi.fn()} focus={focus} />);
  await screen.findByText("Shoshoni");
  expect(seen[0].weighting).toBe("equal_language");
  expect(screen.getByText(/全表/).textContent).toBe("全表 530 对，447 个语言条目");
  expect(screen.getByText(/仅精确匹配 /, { selector: "span" }).textContent).toContain(
    "409 对，397 个语言条目",
  );
  expect(seen.find((q) => q.estimate && q.view === "members")).toMatchObject({
    ...focus,
    sample_ref: root,
    exact_only: true,
  });
  expect(seen.some((q) => q.mode === "read")).toBe(false);
  expect(sampleTitle(focus)).toContain("参照组分母");
  expect(sampleTitle(focus)).toContain("组内语言条目等权");
  expect(sampleTitle(focus)).toContain("原表第 1 条");
  expect(sampleTitle(focus)).toContain("沿用原权重");
  expect(button(/沿用原权重/).getAttribute("aria-pressed")).toBe("true");
  click("查看原记录");
  expect(seen.at(-1)).toMatchObject({ id: exact, sample_reading: focus });
  fireEvent.click(screen.getAllByRole("button", { name: /关闭/ }).at(-1)!);
  click("查看全部记录");
  await screen.findByRole("navigation", { name: "贡献翻页" });
  expect(seen.at(-1)?.estimate.parent_index).toBeUndefined();
  expect(seen.at(-1)).toMatchObject({
    weighting: focus.weighting,
    design,
    exact_only: true,
    estimate: { ...target, part: "reference", retain_parent_weights: true },
  });
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "无此名称" } });
  await screen.findByText(/没有符合条件的记录/);
  expect(seen.at(-1)?.estimate).toMatchObject({ part: "reference", search: "无此名称" });
});

it("uses all matching language shares supplied by the server, independent of the one visible member", async () => {
  reader();
  render(
    <CommonSampleDialog
      research="r"
      sampleRef={root}
      close={vi.fn()}
      focus={{
        weighting: "equal_language",
        estimate: { ...target, part: "compared", search: "Shoshoni", retain_parent_weights: false },
      }}
    />,
  );
  const caption = await screen.findByText(/共 12 对/, { selector: "caption" });
  expect(caption.textContent).toContain("Shoshoni 在参照组计 1/12 份，在比较组计 11/12 份");
  click("组内语言条目等权");
  expect((await screen.findByText(/共 12 对/, { selector: "caption" })).textContent).toContain(
    "Shoshoni 在参照组计 1 份，在比较组计 1 份",
  );
});

it("preserves a finite continuous mean when its sum is out of range", async () => {
  reader({ mean: true, huge: true });
  render(
    <CommonSampleDialog
      research="r"
      sampleRef={root}
      close={vi.fn()}
      focus={{
        weighting: "members",
        estimate: { outcome_id: "y", contrast, allocation_scope: "sample", part: "compared", retain_parent_weights: false },
      }}
    />,
  );
  expect(await screen.findByText("总和超出数值范围")).toBeTruthy();
  expect(screen.getByText("1e+308")).toBeTruthy();
  expect(screen.getByText("-1e+308")).toBeTruthy();
  expect(document.body.textContent).not.toContain("null");
});

it("chooses distinct columns without a plan and separates the empty string event from no selection", async () => {
  const seen = reader();
  render(<CommonSampleDialog research="r" sampleRef={root} close={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
  choose("结果测量", "y");
  await screen.findByRole("option", { name: /保留原空码/ });
  await screen.findAllByRole("option", { name: /EA076-1/ });
  expect((screen.getByRole("combobox", { name: "分组测量" }) as HTMLSelectElement).value).toBe("g");
  choose("参照组", "EA076-7");
  choose("比较组", "EA076-1");
  expect(seen.some((q) => q.estimate)).toBe(false);
  choose("计入分子的事件", "");
  await waitFor(() => expect(seen.at(-1)?.estimate).toMatchObject({ ...target, category: "" }));
});

it("resumes an incomplete comparison only on its own page and does not estimate early", async () => {
  const seen = reader();
  const places: ReaderPlaces = {};
  function open(value: ReaderPlaces, sampleRef = root, focus?: SampleReading) {
    return render(
      <ReaderPlaceProvider value={value}>
        <CommonSampleDialog research="r" sampleRef={sampleRef} close={vi.fn()} focus={focus} />
      </ReaderPlaceProvider>,
    );
  }
  const first = open(places);
  fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
  choose("结果测量", "y");
  await screen.findByRole("option", { name: /保留原空码/ });
  await screen.findAllByRole("option", { name: /EA076-1/ });
  choose("参照组", "EA076-7");
  first.unmount();
  const saved = JSON.parse(JSON.stringify(places));
  for (const [scope, ref] of [[{}, root], [saved, exact]] as const) {
    const elsewhere = open(scope, ref);
    expect(await screen.findByRole("button", { name: "比较两组" })).toBeTruthy();
    elsewhere.unmount();
  }
  const again = open(saved);
  await screen.findByRole("option", { name: /保留原空码/ });
  await screen.findAllByRole("option", { name: /EA076-1/ });
  expect((screen.getByRole("combobox", { name: "参照组" }) as HTMLSelectElement).value).toBe("EA076-7");
  choose("比较组", "EA076-1");
  expect(seen.some((q) => q.estimate)).toBe(false);
  choose("计入分子的事件", "");
  await waitFor(() => expect(seen.at(-1)?.estimate).toMatchObject({ ...target, category: "" }));
  again.unmount();

  // An issued reference must open the cited event even in the same window.
  const cited = open(saved, root, {
    weighting: "members",
    estimate: { ...target, part: "compared", retain_parent_weights: false },
  });
  await waitFor(() => expect(seen.at(-1)?.estimate).toMatchObject(target));
  cited.unmount();
  open(saved);
  await waitFor(() => expect(seen.at(-1)?.estimate).toMatchObject({ ...target, category: "" }));
});

it("returns to the original table after an explicit close while retaining exact matches and the draft", async () => {
  const seen = reader();
  const places: ReaderPlaces = {};
  const open = () => render(
    <ReaderPlaceProvider value={places}>
      <CommonSampleDialog research="r" sampleRef={root} close={vi.fn()} />
    </ReaderPlaceProvider>,
  );
  const first = open();
  await screen.findByRole("button", { name: "比较两组" });
  choose("配对范围", "exact");
  await waitFor(() => expect(seen.at(-1)?.exact_only).toBe(true));
  fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
  choose("结果测量", "y");
  await screen.findAllByRole("option", { name: /EA076-7/ });
  choose("参照组", "EA076-7");
  first.unmount();
  const resumed = open();
  await screen.findAllByRole("option", { name: /EA076-7/ });
  const value = (name: string) =>
    (screen.getByRole("combobox", { name }) as HTMLSelectElement).value;
  expect(value("配对范围")).toBe("exact");
  expect(value("参照组")).toBe("EA076-7");
  click("关闭窗口");
  resumed.unmount();
  open();
  await screen.findByRole("button", { name: "比较两组" });
  expect(value("配对范围")).toBe("exact");
  expect(screen.queryByRole("combobox", { name: "参照组" })).toBeNull();
  click("比较两组");
  await screen.findAllByRole("option", { name: /EA076-7/ });
  expect(value("参照组")).toBe("EA076-7");
  expect(seen.some((q) => q.estimate)).toBe(false);
});

it("keeps original labels but rejects unavailable event and group codes before estimating", async () => {
  const seen = reader();
  render(<CommonSampleDialog research="r" sampleRef={root} close={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
  const groups = await screen.findAllByRole("option", { name: /保留原空码/ });
  expect(groups).toHaveLength(2);
  for (const group of groups) {
    expect((group as HTMLOptionElement).disabled).toBe(true);
    expect(group.textContent).toContain("空串不能作组别");
  }
  const event = await screen.findByRole("option", { name: /无记录/ });
  expect((event as HTMLOptionElement).disabled).toBe(true);
  expect(event.textContent).toContain("不适用");
  choose("结果测量", "y");
  const unknown = await screen.findByRole("option", { name: /待定/ });
  expect((unknown as HTMLOptionElement).disabled).toBe(true);
  expect(unknown.textContent).toContain("未知");
  const excluded = await screen.findAllByRole("option", { name: /EA076-9/ });
  expect(excluded).toHaveLength(2);
  for (const group of excluded) {
    expect((group as HTMLOptionElement).disabled).toBe(true);
    expect(group.textContent).toContain("本表未纳入");
  }
  choose("参照组", "EA076-7");
  choose("比较组", "EA076-1");
  choose("计入分子的事件", "unknown");
  expect(seen.some((q) => q.estimate)).toBe(false);
  choose("计入分子的事件", "GB043-0");
  await waitFor(() => expect(seen.at(-1)?.estimate.category).toBe("GB043-0"));
});

it("explains an observed empty group code as a method limit and still allows that event", async () => {
  const seen = reader({ blocked: true });
  render(<CommonSampleDialog research="r" sampleRef={root} close={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
  await screen.findByText(/原表.*空串.*当前比较方法.*分组/);
  for (const name of ["参照组", "比较组"]) {
    expect((screen.getByRole("combobox", { name }) as HTMLSelectElement).disabled).toBe(true);
  }
  choose("结果测量", "y");
  const event = await screen.findByRole("option", { name: /保留原空码/ });
  expect((event as HTMLOptionElement).disabled).toBe(false);
  expect(screen.queryByText(/当前比较方法.*分组/)).toBeNull();
  choose("参照组", "EA076-7");
  choose("比较组", "EA076-1");
  choose("计入分子的事件", "");
  await waitFor(() => expect(seen.at(-1)?.estimate.category).toBe(""));
});

it("allows manual selection and treats a continuous outcome as a mean without an event or percentage points", async () => {
  const seen = reader({ mean: true });
  render(<CommonSampleDialog research="r" sampleRef={root} close={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "比较两组" }));
  await screen.findAllByRole("option", { name: /EA076-1/ });
  expect(screen.queryByRole("combobox", { name: "计入分子的事件" })).toBeNull();
  expect(screen.queryByText("组内语言条目等权")).toBeNull();
  choose("参照组", "EA076-7");
  choose("比较组", "EA076-1");
  await screen.findByText("-3");
  expect(seen.at(-1)?.estimate.category).toBeUndefined();
  expect(screen.queryByText(/百分点/)).toBeNull();
  expect(screen.queryByRole("button", { name: /分子/ })).toBeNull();
});

it("keeps an empty denominator distinct from a zero estimate", async () => {
  reader({ empty: true });
  render(
    <CommonSampleDialog
      research="r"
      sampleRef={root}
      close={vi.fn()}
      focus={{
        weighting: "members",
        estimate: { ...target, part: "compared", retain_parent_weights: false },
      }}
    />,
  );
  await screen.findByText(/无法计算差值/);
  expect(button("比较组分母 0")).toBeTruthy();
  expect(screen.queryByText("0 个百分点")).toBeNull();
});
