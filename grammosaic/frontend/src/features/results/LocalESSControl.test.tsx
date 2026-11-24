// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  relationshipApi,
  type RelationshipJob,
  type RelationshipResult,
} from "../../shared/api/relationships";
import { LocalESSControl } from "./LocalESSControl";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("requests ESS on the original published fit and reads the attached result", async () => {
  const job = {
    id: "run",
    status: "succeeded",
    generation: 2,
    result_handle: "saved",
    content_result_id: "content",
    ess_status: "not_computed",
  } as RelationshipJob;
  const result = {
    id: "saved",
    run_id: "run",
    value: { result_id: "content", input: { input_id: "input" } },
  } as RelationshipResult;
  const updated = {
    ...result,
    value: {
      ...result.value,
      ess: { version: "conditional-local-contrast-ess-v1" },
    },
  } as RelationshipResult;
  vi.spyOn(relationshipApi, "job")
    .mockResolvedValueOnce(job)
    .mockResolvedValue({ ...job, ess_status: "available" });
  const start = vi
    .spyOn(relationshipApi, "startESS")
    .mockResolvedValue({ ...job, ess_status: "running" });
  const read = vi.spyOn(relationshipApi, "result").mockResolvedValue(updated);
  const onRead = vi.fn();
  render(
    <LocalESSControl research="research" result={result} onRead={onRead} />,
  );
  const button = screen.getByRole("button", { name: "计算近似 ESS" });
  await waitFor(() =>
    expect((button as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(button);
  await waitFor(() => expect(onRead).toHaveBeenCalledWith(updated));
  expect(start).toHaveBeenCalledWith(
    "research",
    "run",
    expect.objectContaining({ expected_generation: 2 }),
  );
  expect(read).toHaveBeenCalledWith(
    "research",
    "saved",
    "input",
    "content",
    expect.any(AbortSignal),
  );
});
