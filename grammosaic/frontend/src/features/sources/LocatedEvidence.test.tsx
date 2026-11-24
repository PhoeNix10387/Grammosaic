// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LocatedEvidence } from "./LocatedEvidence";
import { request, ApiError } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import type {
  NavigationOut,
  NavigationRequest,
} from "../../shared/api/navigation";
vi.mock("../../shared/api/client", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  request: vi.fn(),
}));
const read = vi.mocked(request);
const props = {
  research: "r",
  task: "original-task",
  reference: "result:original#/data/value/a~1b/~0key",
};
const returnTo = {
  kind: "interpretation",
  task_id: "original-task",
  pointer: "/result/result_interpretations/0/claims/0",
  scroll: 0,
} as const;
const response = (
  value: NavigationOut["value"] = [0, null],
): NavigationOut => ({
  version: "owned-reference-navigation-v1",
  research_id: props.research,
  task_id: props.task,
  reference: props.reference,
  status: "resolved",
  return_to: {
    kind: "reference",
    task_id: props.task,
    reference: props.reference,
    scroll: 0,
  },
  target: {
    kind: "reference",
    task_id: props.task,
    reference: props.reference,
    scroll: 0,
  },
  value,
});
async function expand(container: HTMLElement) {
  await act(async () => {
    const details = container.querySelector("details")!;
    details.open = true;
    fireEvent(details, new Event("toggle"));
  });
}
beforeEach(() => {
  read.mockResolvedValue(response());
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
it("resolves the original task/canonical escaped reference, preserves zero/null and caches a successful reopen", async () => {
  const { container } = render(<LocatedEvidence {...props} />);
  await expand(container);
  expect(screen.getByText("0")).toBeTruthy();
  expect(screen.getByText("Unknown / not recorded")).toBeTruthy();
  expect(read.mock.calls[0][0]).toBe("/researches/r/evidence/resolve");
  expect(JSON.parse(read.mock.calls[0][1]!.body as string)).toEqual({
    task_id: props.task,
    reference: props.reference,
    return_to: {
      kind: "reference",
      task_id: props.task,
      reference: props.reference,
      scroll: 0,
    },
  });
  await act(async () => {
    const details = container.querySelector("details")!;
    details.open = false;
    fireEvent(details, new Event("toggle"));
  });
  await expand(container);
  expect(read).toHaveBeenCalledOnce();
});
it("keeps failure distinct and prevents repeated manual retries while reading", async () => {
  let finish!: (value: unknown) => void;
  read
    .mockRejectedValueOnce(new Error("Original artifact unavailable"))
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
  const { container } = render(<LocatedEvidence {...props} />);
  await expand(container);
  const retry = await screen.findByRole("button", { name: "重试读取" });
  fireEvent.click(retry);
  fireEvent.click(retry);
  await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  await act(async () => finish(response("saved source")));
  expect(screen.getByText("saved source")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});
it("aborts switched references and refuses delayed replies", async () => {
  let finish!: (value: unknown) => void;
  read
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValueOnce({
      ...response("new reference"),
      reference: "result:another",
      return_to: {
        kind: "reference",
        task_id: props.task,
        reference: "result:another",
        scroll: 0,
      },
    });
  const { container, rerender } = render(<LocatedEvidence {...props} />);
  await expand(container);
  const signal = read.mock.calls[0][1]?.signal;
  rerender(<LocatedEvidence {...props} reference="result:another" />);
  await screen.findByText("new reference");
  await act(async () => finish(response("obsolete")));
  expect(signal?.aborted).toBe(true);
  expect(screen.queryByText("obsolete")).toBeNull();
});
it.each([
  { ...response(), version: "wrong-version" },
  {
    ...response(),
    status: "unknown",
    target: null,
    reason: "unknown_alias_mapping",
  },
  { ...response(), task_id: "different-task" },
  {
    ...response(),
    target: { ...response().target, task_id: "different-task" },
  },
])(
  "refuses unknown, wrong-version and mismatched original targets without a latest fallback",
  async (result) => {
    read.mockResolvedValue(result);
    const { container } = render(<LocatedEvidence {...props} />);
    await expand(container);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.queryByText("0")).toBeNull();
    expect(read).toHaveBeenCalledOnce();
  },
);
it("preserves the resolver's original focus, source and return position using Study.saveContinuity before navigation", async () => {
  const target: NavigationOut["target"] = {
    kind: "relationship",
    focus: {
      analysis_contract: "wide-additive-binary-relationship-v3",
      analysis_plan: "original-plan",
      analysis_revision: 1,
      analysis_input_job: "input-001",
      analysis_input_id: "original-input",
      analysis_result: "run-001",
      analysis_content_result_id: "original-result",
    },
    mode: "location",
    offset: 20,
    limit: 10,
    scroll: 17,
    location: null,
  };
  const out = { ...response("original fact"), target, return_to: returnTo };
  read.mockResolvedValue(out);
  const saveContinuity = vi.fn().mockResolvedValue({});
  const updateContext = vi.fn();
  const study = {
    server: { id: "r" },
    context: { center: "analysis", analysis_plan: "latest-plan" },
    saveContinuity,
    updateContext,
  } as unknown as Study;
  const onNavigate = vi.fn();
  const { container } = render(
    <LocatedEvidence
      {...props}
      study={study}
      returnTo={returnTo}
      onNavigate={onNavigate}
    />,
  );
  await expand(container);
  fireEvent.click(screen.getByRole("button", { name: "打开原引用" }));
  await waitFor(() => expect(onNavigate).toHaveBeenCalledWith(out));
  expect(saveContinuity).toHaveBeenCalledWith({
    version: "research-continuity-v1",
    reading: target,
    return_to: returnTo,
  });
  expect(updateContext).not.toHaveBeenCalled();
  expect(
    JSON.parse(read.mock.calls[0][1]!.body as string) as NavigationRequest,
  ).toEqual({
    task_id: props.task,
    reference: props.reference,
    return_to: returnTo,
  });
});
it("retains the exact uncertain reading payload and never navigates after closing during a delayed save", async () => {
  const saveContinuity = vi
    .fn()
    .mockRejectedValueOnce(new ApiError(0, "Unknown receipt"))
    .mockResolvedValueOnce({});
  const study = {
    server: { id: "r" },
    context: {},
    saveContinuity,
    updateContext: vi.fn(),
  } as unknown as Study;
  const onNavigate = vi.fn();
  const { container, unmount } = render(
    <LocatedEvidence {...props} study={study} onNavigate={onNavigate} />,
  );
  await expand(container);
  fireEvent.click(screen.getByRole("button", { name: "打开原引用" }));
  await screen.findByRole("button", { name: "重试保存" });
  fireEvent.click(screen.getByRole("button", { name: "重试保存" }));
  await waitFor(() => expect(onNavigate).toHaveBeenCalledOnce());
  expect(saveContinuity.mock.calls[0][0]).toBe(saveContinuity.mock.calls[1][0]);
  unmount();
  const delayed = render(
    <LocatedEvidence {...props} study={study} onNavigate={onNavigate} />,
  );
  await expand(delayed.container);
  let finish!: () => void;
  saveContinuity.mockImplementationOnce(
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
  );
  fireEvent.click(screen.getByRole("button", { name: "打开原引用" }));
  await waitFor(() => expect(saveContinuity).toHaveBeenCalledTimes(3));
  await act(async () => {
    const details = delayed.container.querySelector("details")!;
    details.open = false;
    fireEvent(details, new Event("toggle"));
  });
  await act(async () => finish());
  expect(onNavigate).toHaveBeenCalledOnce();
});

it("accepts semantically identical return positions with a different property order", async () => {
  const reordered = {
    scroll: returnTo.scroll,
    pointer: returnTo.pointer,
    task_id: returnTo.task_id,
    kind: returnTo.kind,
  };
  read.mockResolvedValue({
    ...response("saved original field"),
    return_to: reordered,
  });
  const { container } = render(
    <LocatedEvidence {...props} returnTo={returnTo} />,
  );
  await expand(container);
  expect(screen.getByText("saved original field")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("opens after a normalized save receipt without a second click", async () => {
  const onNavigate = vi.fn();
  const saveContinuity = vi.fn();
  function Reader() {
    const [continuity, setContinuity] = useState<unknown>();
    const study = {
      server: { id: "r" },
      context: { continuity },
      updateContext: vi.fn(),
      saveContinuity: async (value: Record<string, unknown>) => {
        saveContinuity(value);
        setContinuity(value);
        return {};
      },
    } as unknown as Study;
    return <LocatedEvidence {...props} study={study} onNavigate={onNavigate} />;
  }
  const { container } = render(<Reader />);
  await expand(container);
  fireEvent.click(screen.getByRole("button", { name: "打开原引用" }));
  await waitFor(() => expect(onNavigate).toHaveBeenCalledOnce());
  expect(saveContinuity).toHaveBeenCalledOnce();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("opens a real object with one click without showing fields and supports reopening", async () => {
  const target = {
    kind: "source",
    task_id: props.task,
    reference: props.reference,
    document_id: "original-document",
    release: "original-release",
    identity: "original-unit",
    mode: "text",
    page: 7,
    zoom: 1,
    scroll: 0,
    offset: 0,
  } as const;
  const out = {
    ...response({ technical_field: "hidden saved value" }),
    target,
  };
  read.mockResolvedValue(out);
  const saveContinuity = vi.fn().mockResolvedValue({});
  const study = {
    server: { id: "r" },
    context: {},
    saveContinuity,
    updateContext: vi.fn(),
  } as unknown as Study;
  const onNavigate = vi.fn();
  render(
    <LocatedEvidence
      {...props}
      study={study}
      onNavigate={onNavigate}
      mode="object"
      label="查看文献"
    />,
  );
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看文献" }));
  await waitFor(() => expect(onNavigate).toHaveBeenCalledWith(out));
  expect(saveContinuity).toHaveBeenCalledOnce();
  expect(JSON.parse(read.mock.calls[0][1]!.body as string).return_to).toBeUndefined();
  expect(screen.queryByText("hidden saved value")).toBeNull();
  expect(screen.queryByText("查看引用的源字段")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看文献" }));
  await waitFor(() => expect(onNavigate).toHaveBeenCalledTimes(2));
  expect(read).toHaveBeenCalledOnce();
  expect(saveContinuity).toHaveBeenCalledTimes(2);
});

it.each(["reference", "interpretation"] as const)(
  "does not open a generic %s as a product",
  async (kind) => {
    const target =
      kind === "reference"
        ? response().target
        : {
            kind,
            task_id: props.task,
            pointer: "/result/result_interpretations/0",
            scroll: 0,
          };
    read.mockResolvedValue({
      ...response({ field: "hidden technical value" }),
      target,
    });
    const saveContinuity = vi.fn();
    const onNavigate = vi.fn();
    const study = {
      server: { id: "r" },
      context: {},
      saveContinuity,
    } as unknown as Study;
    render(
      <LocatedEvidence
        {...props}
        study={study}
        onNavigate={onNavigate}
        mode="object"
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "查看依据" }));
    await screen.findByText("暂无可打开的材料。");
    expect(onNavigate).not.toHaveBeenCalled();
    expect(saveContinuity).not.toHaveBeenCalled();
    expect(screen.queryByText("hidden technical value")).toBeNull();
  },
);
