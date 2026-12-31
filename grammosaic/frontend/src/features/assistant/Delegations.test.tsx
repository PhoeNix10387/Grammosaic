// @vitest-environment jsdom
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { expect, it, vi } from "vitest";
import { Delegations } from "./Delegations";
import { request } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import type { Task } from "./taskState";

vi.mock("../../shared/api/client", async () => ({
  ...(await vi.importActual<typeof import("../../shared/api/client")>(
    "../../shared/api/client",
  )),
  request: vi.fn(),
}));

function renderOpen(list: ReactElement) {
  const view = render(list);
  const details = screen.getByText("委托与交付").closest("details")!;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  return view;
}

it("counts requested versions by delivery status even if the displayed list changes", () => {
  const show = (visible: string[], pending: string[]) => {
    const study = { server: {
      id: "r", bag: visible, pending_shelf_item_ids: pending,
      delegations: [{
        id: "d", request: "保存两项可复用材料", targets: [], status: "waiting",
        shelf_delivery: [
          { id: "a", label: "双数标记" }, { id: "b", label: "继承规则" },
          { id: "c", label: "原判读", withdrawn: true },
        ],
      }],
    } } as unknown as Study;
    return <Delegations study={study} openTask={vi.fn()} />;
  };
  const view = renderOpen(show(["a", "b"], ["b"]));
  const status = "已备妥 1/2 项可复用材料，继承规则待补充或更新";
  expect(screen.getByText(status)).toBeTruthy();
  view.rerender(show([], ["b"]));
  expect(screen.getByText(status)).toBeTruthy();
  view.rerender(show([], []));
  expect(screen.getByText("已备妥 2/2 项可复用材料")).toBeTruthy();
  view.unmount();
});

it("opens the actual follow-up and exact table instead of the interrupted parent", () => {
  const open = vi.fn(), product = vi.fn();
  const target = { kind: "code", id: "run-1", artifact_name: "comparison.csv" };
  const study = { server: { id: "r", delegations: [{
    id: "d", request: "独立做完，给我表和结论。", targets: [], status: "completed",
    task_id: "parent", delivered_reply: { task_id: "follow-up", generation: 1 },
    delivered_artifacts: [{ target, artifact_category: "table", label: "分组表" }],
  }] } } as unknown as Study;
  const view = renderOpen(<Delegations study={study} openTask={open} openProduct={product} />);
  fireEvent.click(screen.getByRole("button", {name: "阅读委托答复"}));
  fireEvent.click(screen.getByRole("button", {name: "打开原表"}));
  expect(open).toHaveBeenCalledWith("follow-up");
  expect(product).toHaveBeenCalledWith(target);
  expect(screen.queryByText("继续研究")).toBeNull();
  view.unmount();
});

it("opens the original clarification instead of resuming a delivery that needs an answer", () => {
  vi.mocked(request).mockClear();
  const open = vi.fn();
  const study = {
    server: {
      id: "r",
      delegations: [
        {
          id: "d",
          targets: [],
          request: "解释结果",
          status: "needs_input",
          task_id: "clarification",
        },
      ],
    },
  } as unknown as Study;
  const view = renderOpen(
    <Delegations
      study={study}
      tasks={[{ id: "clarification", status: "waiting_for_input" } as Task]}
      openTask={open}
    />,
  );
  expect(screen.queryByText("继续研究")).toBeNull();
  expect(screen.queryByText("查看原工作与交付")).toBeNull();
  fireEvent.click(screen.getByText("补充原委托"));
  expect(open).toHaveBeenCalledWith("clarification");
  expect(request).not.toHaveBeenCalled();
  view.unmount();
});

it("keeps original request and pending delivery visible, and opens delivery only on request", async () => {
  const open = vi.fn(),
    refresh = vi.fn();
  const value = {
    id: "d",
    targets: [],
    request: "按方案完成分析并解释",
feedback:"检查共同样本后解释原问题",
    status: "waiting",
    task_id: "original-task",
  };
  const study = {
    server: { id: "r", delegations: [value] },
    refresh,
  } as unknown as Study;
  const view = renderOpen(<Delegations study={study} openTask={open} />);
  expect(screen.getByText("按方案完成分析并解释")).toBeTruthy();
expect(screen.getByText("等待后台工作")).toBeTruthy();
 expect(screen.getByText("检查共同样本后解释原问题")).toBeTruthy();
  view.rerender(
    <Delegations
      study={
        {
          ...study,
          server: {
            ...study.server,
            delegations: [
              {
                ...value,
                status: "completed",
                task_id: "delivery-task",
              },
            ],
          },
        } as unknown as Study
      }
      openTask={open}
    />,
  );
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("查看原工作与交付"));
  expect(open).toHaveBeenCalledWith("delivery-task");
  view.rerender(<Delegations study={study} openTask={open} />);
  await act(async () => fireEvent.click(screen.getByText("停止此委托")));
  expect(request).toHaveBeenCalledWith(
    "/researches/r/delegations/d/stop",
    expect.objectContaining({ method: "POST" }),
  );
  expect(refresh).toHaveBeenCalledOnce();
  view.unmount();
});

it("resumes failed research without re-opening a completed delegation",async()=>{
  const refresh = vi.fn();
  const value = {
    id: "d",
    targets: [],
    request: "解释本次结果",
    status: "failed",
  };
  const study = {
    server: { id: "r", delegations: [value] },
    refresh,
  } as unknown as Study;
  const view = renderOpen(<Delegations study={study} openTask={vi.fn()} />);
  await act(async () => fireEvent.click(screen.getByText("继续研究")));
  expect(request).toHaveBeenCalledWith(
    "/researches/r/delegations/d/resume",
    expect.objectContaining({ method: "POST" }),
  );
  expect(refresh).toHaveBeenCalledOnce();
  for (const status of ["completed"]) {
    view.rerender(
      <Delegations
        study={
          {
            ...study,
            server: { ...study.server, delegations: [{ ...value, status }] },
          } as unknown as Study
        }
        openTask={vi.fn()}
      />,
    );
    expect(screen.queryByText("继续研究")).toBeNull();
  }
  view.unmount();
});

it("shows an active research request and stops or resumes through the existing delegation", async () => {
  vi.mocked(request).mockClear();
  const refresh = vi.fn();
  const value = {
    id: "d",
    request: "寻找亲属与领属表达的材料",
    targets: [],
    status: "active",
    task_id: "research-task",
  };
  const study = {
    server: { id: "r", delegations: [value] },
    refresh,
  } as unknown as Study;
  const view = renderOpen(<Delegations study={study} openTask={vi.fn()} />);
  expect(screen.getByText(value.request)).toBeTruthy();
  expect(screen.getByText("研究未完成")).toBeTruthy();
expect(screen.queryByText(/尚需交付/)).toBeNull();
  await act(async () => fireEvent.click(screen.getByText("停止此委托")));
  expect(request).toHaveBeenLastCalledWith(
    "/researches/r/delegations/d/stop",
    expect.objectContaining({ method: "POST" }),
  );
  view.rerender(
    <Delegations
      study={
        {
          ...study,
          server: {
            ...study.server,
            delegations: [{ ...value, status: "interrupted" }],
          },
        } as unknown as Study
      }
      openTask={vi.fn()}
    />,
  );
  await act(async () => fireEvent.click(screen.getByText("继续研究")));
  expect(request).toHaveBeenLastCalledWith(
    "/researches/r/delegations/d/resume",
    expect.objectContaining({ method: "POST" }),
  );
  expect(refresh).toHaveBeenCalledTimes(2);
  view.unmount();
});

it("continues idle or stopped research through the original delegation after its task finishes", async () => {
  vi.mocked(request).mockClear();
  const value = {
    id: "d",
    request: "寻找材料后继续分析",
    targets: [],
    status: "active",
    task_id: "t",
  };
  const study = {
    server: { id: "r", delegations: [value] },
    refresh: vi.fn(),
  } as unknown as Study;
  const props = {
    tasks: [{ id: "t", status: "succeeded" } as Task],
    openTask: vi.fn(),
  };
  const view = renderOpen(<Delegations study={study} {...props} />);
  expect(screen.getByText("研究未完成")).toBeTruthy();
  expect(screen.queryByText("正在研究")).toBeNull();
  await act(async () => fireEvent.click(screen.getByText("继续研究")));
  expect(request).toHaveBeenLastCalledWith(
    "/researches/r/delegations/d/resume",
    expect.objectContaining({ method: "POST" }),
  );
  view.rerender(
    <Delegations
      study={
        {
          ...study,
          server: {
            ...study.server,
            delegations: [{ ...value, status: "stopped" }],
          },
        } as unknown as Study
      }
      {...props}
    />,
  );
  await act(async () => fireEvent.click(screen.getByText("继续研究")));
  expect(request).toHaveBeenLastCalledWith(
    "/researches/r/delegations/d/resume",
    expect.objectContaining({ method: "POST" }),
  );
  expect(study.refresh).toHaveBeenCalledTimes(2);
  view.unmount();
});

it("does not repeat active research and returns clarification to the existing task", () => {
  const study = {
    server: {
      id: "r",
      delegations: [
        {
          id: "d",
          request: "继续研究",
          targets: [],
          status: "active",
          task_id: "t",
        },
      ],
    },
  } as unknown as Study;
  const openTask = vi.fn();
  const view = renderOpen(
    <Delegations
      study={study}
      tasks={[{ id: "t", status: "running" } as Task]}
      openTask={openTask}
    />,
  );
  expect(screen.getByText("正在研究")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "继续研究" })).toBeNull();
  view.rerender(
    <Delegations
      study={study}
      tasks={[{ id: "t", status: "waiting_for_input" } as Task]}
      openTask={openTask}
    />,
  );
  expect(screen.getByText("等待补充")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "继续研究" })).toBeNull();
  fireEvent.click(screen.getByText("补充原委托"));
  expect(openTask).toHaveBeenCalledWith("t");
  view.unmount();
});
