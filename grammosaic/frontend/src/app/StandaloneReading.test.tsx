// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import { StandaloneReading } from "./StandaloneReading";
const observed = vi.hoisted(() => ({
  results: {} as Record<string, unknown>,
}));
vi.mock("../features/analysis/ResearchResults", () => ({
  ResearchResults: (props: Record<string, unknown>) => {
    observed.results = props;
return null;
  },
}));
afterEach(cleanup);
it("suspends a hidden independent result and keeps its own run, file and original reading on return",()=>{
  const onReference = vi.fn();
  const member_focus = {
    run_id: "other", artifact_name: "source.csv", role: "numerator",
    row_indices: [7], reference_rows: [3, 5, 7],
  };
  const props = {
    study: {
      server: { id: "study", analyses: [] },
      context: {},
      refresh: vi.fn(),
    },
    position: {
      kind: "code",
      run_id: "original-run",
      artifact_name: "original.view.json",
      selection_ids: ["a"],
      member_focus,
    },
code:{runs:[{id:"original-run"},{id:"other"}],error:"",busy:false,refresh:vi.fn()},
    onReference,
    onDiscussion: vi.fn(),
  } as unknown as ComponentProps<typeof StandaloneReading>;
  const view = render(<StandaloneReading {...props} active />);
const local=observed.results.reading;
expect(local).toMatchObject({run_id:"original-run",artifact_name:"original.view.json",selection_ids:["a"],member_focus});
expect(observed.results.runs).toEqual([{id:"original-run"}]);
expect(observed.results.analysisId).toBeUndefined();
  expect(observed.results.active).toBe(true);
  view.rerender(<StandaloneReading {...props} active={false} />);
  expect(observed.results.active).toBe(false);
  expect(observed.results.onReference).toBeUndefined();
  view.rerender(<StandaloneReading {...props} active />);
  expect(observed.results.onReference).toBe(onReference);
expect(observed.results.reading).toBe(local);
});
