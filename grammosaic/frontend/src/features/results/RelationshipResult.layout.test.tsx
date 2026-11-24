// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { RelationshipResult as SavedResult } from "../../shared/api/relationships";
import { syntheticResultValue } from "./syntheticResult.fixture";
import { RelationshipResult } from "./RelationshipResult";
import { Modal } from "../../shared/Modal";
import { useDiagnosticScroll } from "../../shared/useDiagnosticScroll";

vi.mock("./AdditiveResultExplorer", () => ({
  AdditiveResultExplorer: () => <div>主要概率图</div>,
}));
vi.mock("./FamilyComparisons", () => ({
  FamilyComparisons: () => <div>语系比较内容</div>,
}));
vi.mock("./DecompositionResult", () => ({
  DecompositionResult: () => <div>两层关系图</div>,
}));
vi.mock("./ModelPerformance", () => ({
  ModelPerformance: () => <div>完整预测评分</div>,
}));
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
afterEach(cleanup);

function result(extra: Record<string, unknown> = {}): SavedResult {
  return {
    id: "saved-result",
    input_job_id: "original-job",
    plan: { id: "original-plan", revision: 1 },
    current_specification_matches: true,
    value: { ...syntheticResultValue, ...extra },
  } as unknown as SavedResult;
}

it("gives the primary graph the first reading and loads family detail only on request", () => {
  render(
    <RelationshipResult
      research="research"
      result={result({ family_heterogeneity: {} })}
    />,
  );
  expect(screen.getByText("主要概率图").closest("[hidden]")).toBeNull();
  const eventDefinition = screen.getByText(/^事件：/);
  expect(eventDefinition.textContent).toContain("Y=1");
  expect(eventDefinition.textContent).toContain("Y=0");
  expect(eventDefinition.closest("[hidden]")).toBeNull();
  expect(screen.getByRole("button", { name: /^查看样本：/ })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "查看样本" })).toBeNull();
  expect(screen.queryByText("语系比较内容")).toBeNull();
  expect(screen.queryByText("完整预测评分")).toBeNull();
  fireEvent.change(screen.getByRole("combobox", { name: "关系图" }), {
    target: { value: "family" },
  });
  expect(screen.getByText("语系比较内容")).toBeTruthy();
  expect(screen.getByText("主要概率图").closest("[hidden]")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "方法与诊断" }));
  expect(screen.getByText("完整预测评分")).toBeTruthy();
});

it("keeps unreliable prediction warnings visible before opening diagnostics", () => {
  render(
    <RelationshipResult
      research="research"
      result={result({
        loo: {
          status: "complete",
          result: { reliable: false, bad_pareto_k_count: 2 },
        },
      })}
    />,
  );
  expect(screen.getByRole("alert").textContent).toBe("预测比较需核查");
  expect(screen.queryByText("完整预测评分")).toBeNull();
  expect(screen.queryByRole("button", { name: "查看诊断" })).toBeNull();

  expect(screen.queryByText("方法与记录")).toBeNull();
  expect(screen.queryByRole("button", { name: "运行记录" })).toBeNull();
  const method = screen.getByRole("button", { name: "方法与诊断" });
  method.focus();
  fireEvent.click(method);
  expect(screen.getByRole("dialog", { name: "方法与诊断" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  expect(document.activeElement).toBe(method);
});

it("separates the two-level relationship from its saved probability reading", () => {
  render(
    <RelationshipResult
      research="research"
      result={result({
        family_decomposition: { focal_variable_id: "x" },
      })}
    />,
  );
  expect(screen.getByText("两层关系图")).toBeTruthy();
  expect(screen.getByText("主要概率图").closest("[hidden]")).toBeTruthy();
  fireEvent.change(screen.getByRole("combobox", { name: "关系图" }), {
    target: { value: "probability" },
  });
  expect(screen.queryByText("两层关系图")).toBeNull();
  expect(screen.getByText("主要概率图").closest("[hidden]")).toBeNull();
});

it("restores and tracks a diagnostic's own modal scroll without moving the result", async () => {
  const changed = vi.fn();
  function Diagnostic() {
    const { root, scroll } = useDiagnosticScroll({
      identity: "saved-check",
      initial: 90,
      ready: true,
      enabled: true,
      changed,
    });
    return (
      <section ref={root} aria-label="诊断详情">
        {scroll}
      </section>
    );
  }
  const { container } = render(
    <div className="relationship-panel">
      <Modal title="预测检查读法" layout="reading">
        <Diagnostic />
      </Modal>
    </div>,
  );
  const result = container.querySelector<HTMLElement>(".relationship-panel")!;
  const dialog = screen.getByRole("dialog");
  const modalReader = dialog.querySelector<HTMLElement>(".modal-body")!;
  const diagnostic = screen.getByRole("region", { name: "诊断详情" });
  result.scrollTop = 52;
  await waitFor(() => expect(modalReader.scrollTop).toBe(90));
  expect(result.scrollTop).toBe(52);
  modalReader.getBoundingClientRect = () => new DOMRect(0, 0, 300, 300);
  diagnostic.getBoundingClientRect = () => new DOMRect(0, 0, 200, 200);
  modalReader.scrollTop = 124;
  fireEvent.scroll(modalReader);
  await waitFor(() => expect(diagnostic.textContent).toBe("124"));
  expect(changed).toHaveBeenCalledTimes(1);
  expect(result.scrollTop).toBe(52);
});
