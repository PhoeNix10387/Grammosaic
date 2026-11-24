import { RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { RelationshipResult as OwnedResult } from "../../shared/api/relationships";
import { AdditiveResultExplorer } from "./AdditiveResultExplorer";
import {
  RelationshipResult,
  additiveContrastLabel,
} from "./RelationshipResult";

import {
  syntheticResultValue as value,
  syntheticOwnedResult as owned,
} from "./syntheticResult.fixture";
type Saved = OwnedResult["value"];
function Harness() {
  const [selected, setSelected] = useState(0);
  return (
    <AdditiveResultExplorer
      value={value}
      selected={selected}
      onSelect={setSelected}
      contrastLabel={(contrast) => additiveContrastLabel(value.input, contrast)}
      research="research"
      reference={(index) => ({
        kind: "result",
        result_handle: "original-handle",
        input_id: "original-input",
        content_result_id: "original-content",
        contrast_index: index,
      })}
    />
  );
}
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
it("keeps comparison selection and ESS without duplicate value or definition entries", () => {
  render(<Harness />);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(
    screen.queryByRole("button", { name: /全部数值|X 原定义/ }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "OR 对比与近似 ESS" }));
  expect(screen.getByText("OR 中位数")).toBeTruthy();
});
it("preserves draggable identities and technical interpretation for the selected contrast", () => {
  render(<Harness />);
  fireEvent.change(screen.getByLabelText("查看的 X"), {
    target: { value: "z" },
  });
  expect(drag("当前原结果与对比").contrast_index).toBe(2);
  fireEvent.click(screen.getByRole("button", { name: "OR 对比与近似 ESS" }));
  expect(screen.getByText(/原单位增量；参照值 100 km/)).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: /原估计来源|ESS 来源/ }),
  ).toBeNull();
});
it("does not borrow a saved contrast for an unestimated X", () => {
  render(<Harness />);
  fireEvent.change(screen.getByLabelText("查看的 X"), {
    target: { value: "empty" },
  });
  expect(screen.queryByText("当前原结果与对比")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "OR 对比与近似 ESS" }));
  expect(screen.getByText(/不补算/)).toBeTruthy();
});
it("switches result readings exclusively while retaining original event and selected reference", () => {
  render(<RelationshipResult result={owned()} research="research" />);
  expect(screen.getByText(/事件：出现（Y=1） · 对照：未出现（Y=0）/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "方法与诊断" }));
  fireEvent.click(screen.getByText("原方法、输入与来源"));
  expect(screen.getByText(/事件：出现（1）；补集：未出现（0）/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  fireEvent.change(screen.getByLabelText("查看的 X"), {
    target: { value: "z" },
  });
  expect(drag("当前原结果与对比")).toEqual({
    kind: "result",
    result_handle: "original-handle",
    input_id: "original-input",
    content_result_id: "original-content",
    contrast_index: 2,
  });
  fireEvent.click(screen.getByRole("button", { name: "方法与诊断" }));
  expect(screen.getByRole("combobox", { name: "查看的 X" })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "参数后验与依赖" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  expect(drag("当前原结果与对比").contrast_index).toBe(2);
  expect((screen.getByLabelText("查看的 X") as HTMLSelectElement).value).toBe(
    "z",
  );
  fireEvent.change(screen.getByLabelText("查看的 X"), {
    target: { value: "empty" },
  });
  expect((screen.getByLabelText("查看的 X") as HTMLSelectElement).value).toBe(
    "empty",
  );
  expect(screen.queryByText("当前原结果与对比")).toBeNull();
});
it("keeps numerical warnings visible and opens complete limitations on request", () => {
  const result = owned();
  result.value = {
    ...value,
    diagnostics: {
      warnings: ["保存的数值警告"],
      prior_predictive: "failed",
      posterior_predictive: "complete",
    },
    input: {
      ...value.input,
      limitations: [{ code: "limit", message: "保存的模型限制" }],
    },
  } as Saved;
  render(<RelationshipResult result={result} research="research" />);
  expect(screen.queryByText("保存的数值警告")).toBeNull();
  expect(screen.queryByText("保存的模型限制")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "方法与诊断" }));
  expect(screen.getByText("保存的数值警告")).toBeTruthy();
  expect(screen.getByText("保存的模型限制")).toBeTruthy();
});
it("keeps LOO risk visible beside the graph and opens the original diagnostics", () => {
  const result = owned();
  result.value.loo = {
    status: "complete",
    result: {
      looic: 12,
      elpd_loo: -6,
      p_loo: 2,
      observations: 5,
      draws: 600,
      seed: 123,
      posterior_approximation: "INLA_joint_configuration_posterior",
      relative_efficiency: 1,
      loo_version: "2.9.0",
      pareto_k_threshold: 0.64,
      bad_pareto_k_count: 2,
      nonfinite_pareto_k_count: 0,
      reliable: false,
      mcse_elpd_loo: 0.15,
      method: "psis_loo",
      observation_unit: "language",
      source: value.contrasts[0].source,
    },
  };
  render(<RelationshipResult result={result} research="research" />);
  expect(screen.getByRole("alert").textContent).toBe("预测比较需核查");
  fireEvent.click(screen.getByRole("button", { name: /反向查看/ }));
  const selected = drag("类别乙 相对于 类别甲");
  expect(selected.contrast_index).toBe(1);
  fireEvent.click(screen.getByRole("button", { name: "方法与诊断" }));
  const diagnostics = screen.getByRole("dialog", { name: "方法与诊断" });
  expect(screen.getByText(/模型表现 · LOOIC 12/)).toBeTruthy();
  fireEvent.click(screen.getByText(/模型表现 · LOOIC 12/));
  expect(screen.getByText("完整 PSIS-LOO 与逐语言数值")).toBeTruthy();
  fireEvent.click(
    within(diagnostics).getByRole("button", { name: "关闭窗口" }),
  );
  expect(screen.getByRole("combobox", { name: "查看的 X" })).toHaveProperty(
    "value",
    "x",
  );
  expect(drag("类别乙 相对于 类别甲")).toEqual(selected);
});
function drag(label: string) {
  const setData = vi.fn();
  fireEvent.dragStart(
    document.querySelector(".result-explorer-footer .research-element")!,
    { dataTransfer: { setData } },
  );
  expect(setData).toHaveBeenCalledWith(
    RESEARCH_ELEMENT_MIME,
    expect.any(String),
  );
  return JSON.parse(setData.mock.calls[0][1]).references[0];
}
it("opens a requested contrast and its X together within an already displayed result", () => {
  const saved = owned();
  const onResultReference = vi.fn();
  const { rerender } = render(
    <RelationshipResult
      result={saved}
      research="research"
      onResultReference={onResultReference}
    />,
  );
  expect(screen.getByLabelText("查看的 X")).toHaveProperty("value", "x");
  rerender(
    <RelationshipResult
      result={saved}
      research="research"
      onResultReference={onResultReference}
      requestedPosition={{
        kind: "relationship",
        mode: "result",
        focus: {
          analysis_contract: saved.value.input.contract,
          analysis_plan: saved.plan.id,
          analysis_revision: saved.plan.revision,
          analysis_input_job: saved.input_job_id,
          analysis_input_id: saved.value.input.input_id,
          analysis_result: saved.id,
          analysis_content_result_id: saved.value.result_id,
        },
        contrast_index: 2,
        offset: 0,
        limit: 20,
        scroll: 0,
      }}
    />,
  );
  expect(screen.getByLabelText("查看的 X")).toHaveProperty("value", "z");
  expect(drag("当前原结果与对比").contrast_index).toBe(2);
  expect(onResultReference).toHaveBeenLastCalledWith({
    kind: "result",
    result_handle: saved.id,
    input_id: saved.value.input.input_id,
    content_result_id: saved.value.result_id,
    contrast_index: 2,
  });
});
it("opens one predictive reader or one diagnostics reader on demand", () => {
  render(<RelationshipResult result={owned()} research="research" />);
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "预测检查" }));
  const predictive = screen.getByRole("dialog", { name: "先验与后验预测检查" });
  expect(
    within(predictive).getByRole("group", { name: "预测检查类型" }),
  ).toBeTruthy();
  fireEvent.click(within(predictive).getByRole("button", { name: "关闭窗口" }));
  fireEvent.click(screen.getByRole("button", { name: "方法与诊断" }));
  const method = screen.getByRole("dialog", { name: "方法与诊断" });
  expect(
    within(method).getByRole("heading", { name: "参数后验与依赖" }),
  ).toBeTruthy();
  expect(screen.getAllByRole("dialog")).toEqual([method]);
});
it("reads diagnostic values at useful precision with readable units and retains original precision in details", () => {
  const saved = owned();
  saved.value = {
    ...saved.value,
    parameters: [
      {
        parameter: "alpha",
        estimand: "overall",
        variable_id: null,
        code_id: null,
        role: "global_intercept",
        unit: "log_odds",
        posterior: {
          mean: -1.6,
          sd: 0.3,
          median: -1.6430645231115781,
          q025: -2.27417742337348,
          q975: -1.0828606157746279,
        },
        source: value.contrasts[0].source,
      },
    ],
  };
  render(<RelationshipResult result={saved} research="research" />);
  fireEvent.click(screen.getByRole("button", { name: "方法与诊断" }));
  const diagnostics = screen.getByRole("region", {
    name: "参数后验与依赖状态",
  });
  const table = within(diagnostics).getByRole("table");
  expect(table.textContent).toContain("-1.643");
  expect(table.textContent).toContain("[-2.274, -1.083]");
  expect(table.textContent).toContain("对数优势");
  expect(table.textContent).not.toContain("-1.6430645231115781");
  expect(table.querySelector('td[title="-1.6430645231115781"]')).toBeNull();
  expect(screen.queryByText("完整数值、依赖与技术身份")).toBeNull();
});

it("shows the saved association before probabilities and replaces it when saved probabilities arrive", () => {
  function Progressive({ saved }: { saved: Saved }) {
    const [selected, setSelected] = useState(0);
    return (
      <AdditiveResultExplorer
        value={saved}
        selected={selected}
        onSelect={setSelected}
        contrastLabel={(contrast) =>
          additiveContrastLabel(saved.input, contrast)
        }
        research="research"
        reference={(index) => ({
          kind: "result",
          result_handle: "original-handle",
          input_id: "original-input",
          content_result_id: "original-content",
          contrast_index: index,
        })}
      />
    );
  }
  const initial: Saved = {
    ...value,
    category_probabilities: {
      status: "not_computed",
      result: null,
      reason: null,
    },
  };
  const view = render(<Progressive saved={initial} />);
  expect(
    screen.getByRole("heading", { name: "已保存关联估计 · 优势比" }),
  ).toBeTruthy();
  expect(
    screen.getByRole("img", { name: /类别甲 相对于 类别乙：OR/ }),
  ).toBeTruthy();
  fireEvent.change(screen.getByLabelText("比较方向"), {
    target: { value: "1" },
  });
  expect(
    screen.getByRole("img", { name: /类别乙 相对于 类别甲：OR/ }),
  ).toBeTruthy();
  expect(drag("当前原结果与对比").contrast_index).toBe(1);
  view.rerender(<Progressive saved={value} />);
  expect(
    screen.queryByRole("heading", { name: "已保存关联估计 · 优势比" }),
  ).toBeNull();
  expect(
    screen.getByRole("region", { name: "原保存类别概率与概率差" }),
  ).toBeTruthy();
  expect(drag("当前原结果与对比").contrast_index).toBe(1);
});
