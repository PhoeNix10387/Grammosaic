// @vitest-environment jsdom
import React from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ContinuityControls } from "./ContinuityControls";
import { ApiError } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import type { ResearchContinuity } from "../../shared/api/continuity";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const a: ResearchContinuity = {
  version: "research-continuity-v1",
  reading: {
    kind: "reference",
    task_id: "original-task",
    reference: "result:original#/contrasts/0",
    scroll: 17,
  },
};
const b: ResearchContinuity = { ...a, reading: { ...a.reading!, scroll: 30 } };
it("waits for an existing study save, submits once when idle, and leaves failed writes for manual retry", async () => {
  const save = vi.fn().mockRejectedValueOnce(new Error("Network unknown"));
  const study = {
    server: { id: "r" },
    commandBusy: true,
    saveContinuity: save,
  } as unknown as Study;
  const view = render(
    <ContinuityControls study={study} value={a} autoSave quiet />,
  );
  expect(save).not.toHaveBeenCalled();
  view.rerender(
    <ContinuityControls
      study={{ ...study, commandBusy: false }}
      value={a}
      autoSave
      quiet
    />,
  );
  await screen.findByRole("alert");
  view.rerender(
    <ContinuityControls
      study={{ ...study, commandBusy: true }}
      value={a}
      autoSave
      quiet
    />,
  );
  view.rerender(
    <ContinuityControls
      study={{ ...study, commandBusy: false }}
      value={a}
      autoSave
      quiet
    />,
  );
  expect(save).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "重试保存" })).toBeTruthy();
});
it("retries the submitted value before later gestures and never closes for a late acknowledgement", async () => {
  let finish!: (value: unknown) => void;
  const save = vi
    .fn()
    .mockRejectedValueOnce(new Error("Network unknown"))
    .mockImplementationOnce(
      () =>
        new Promise((r) => {
          finish = r;
        }),
    )
    .mockResolvedValue({});
  const study = {
    server: { id: "r" },
    context: {},
    saveContinuity: save,
  } as unknown as Study;
  const closed = vi.fn();
  const view = render(
    <ContinuityControls study={study} value={a} onSaved={closed} />,
  );
  fireEvent.click(screen.getByRole("button"));
  await screen.findByRole("alert");
  view.rerender(
    <ContinuityControls study={study} value={b} onSaved={closed} />,
  );
  fireEvent.click(screen.getByRole("button"));
  fireEvent.click(screen.getByRole("button"));
  expect(save).toHaveBeenCalledTimes(2);
  expect(save.mock.calls[1][0]).toEqual(a);
  finish({});
  await screen.findByText(/当前页的更改仍在/);
  expect(closed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button"));
  await waitFor(() => expect(closed).toHaveBeenCalledOnce());
  expect(save.mock.calls[2][0]).toEqual(b);
});
it("retains edits after 409 and retries against current state without a review checkbox", async () => {
  const save = vi
    .fn()
    .mockRejectedValueOnce(new ApiError(409, "Changed version"))
    .mockResolvedValue({});
  const refresh = vi.fn(async () => {}),
    updateContext = vi.fn();
  const study = {
    server: { id: "r" },
    context: { center: "analysis" },
    saveContinuity: save,
    refresh,
    updateContext,
  } as unknown as Study;
  render(<ContinuityControls study={study} value={a} />);
  fireEvent.click(screen.getByRole("button"));
  await screen.findByRole("alert");
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "重试保存此处" }));
  await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
  expect(refresh).toHaveBeenCalledOnce();
  expect(updateContext).not.toHaveBeenCalled();
  expect(save.mock.calls[1][0]).toEqual(a);
});
it("saves on a close request without requiring another save gesture", async () => {
  const save = vi.fn(async () => ({})),
    closed = vi.fn();
  const study = {
    server: { id: "r" },
    saveContinuity: save,
  } as unknown as Study;
  const view = render(
    <ContinuityControls study={study} value={a} onSaved={closed} />,
  );
  view.rerender(
    <ContinuityControls study={study} value={a} onSaved={closed} autoSave />,
  );
  await waitFor(() => expect(closed).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledWith(a);
});
