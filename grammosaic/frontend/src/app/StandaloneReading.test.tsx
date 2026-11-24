// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import { StandaloneReading } from "./StandaloneReading";
const observed = vi.hoisted(() => ({
  results: {} as Record<string, unknown>,
  model: {} as Record<string, unknown>,
  toolbar: undefined as HTMLElement | undefined,
}));
vi.mock("../features/analysis/ResearchResults", () => ({
  ResearchResults: (props: Record<string, unknown>) => {
    observed.results = props;
    return (
      props.model as (active: boolean, toolbar?: HTMLElement) => React.ReactNode
    )(true, observed.toolbar);
  },
}));
vi.mock("../features/analysis/Relationships", () => ({
  Relationships: (props: Record<string, unknown>) => {
    observed.model = props;
    return null;
  },
}));
afterEach(cleanup);
it("suspends a hidden standalone reader without replacing its local context and forwards the shared toolbar", () => {
  const onReference = vi.fn();
  observed.toolbar = document.createElement("div");
  const props = {
    study: {
      server: { id: "study", analyses: [] },
      context: {},
      refresh: vi.fn(),
    },
    position: {
      kind: "code",
      run_id: "original-run",
      artifact_name: "original.csv",
    },
    controller: { plans: [], jobs: [] },
    code: { runs: [], error: "", busy: false, refresh: vi.fn() },
    onReference,
    onDiscussion: vi.fn(),
  } as unknown as ComponentProps<typeof StandaloneReading>;
  const view = render(<StandaloneReading {...props} active />);
  const local = (observed.model.study as { context: unknown }).context;
  expect(observed.results.active).toBe(true);
  expect(observed.model.toolbarTarget).toBe(observed.toolbar);
  view.rerender(<StandaloneReading {...props} active={false} />);
  expect(observed.results.active).toBe(false);
  expect(observed.results.onReference).toBeUndefined();
  expect(observed.model.active).toBe(false);
  expect(observed.model.requestedJob).toBeUndefined();
  expect((observed.model.study as { context: unknown }).context).toBe(local);
  view.rerender(<StandaloneReading {...props} active />);
  expect(observed.results.onReference).toBe(onReference);
  expect((observed.model.study as { context: unknown }).context).toBe(local);
});
