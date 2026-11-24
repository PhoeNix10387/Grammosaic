// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import { MeasurementInterpretation } from "./MeasurementInterpretation";
vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
it("reads on demand and saves against the exact read interpretation references", async () => {
  const reading = {
    material_id: "material-1",
    measurement: { definition: "Original definition", value_domain: { categories: [] } },
    measurement_ref: { id: "M", digest: "a".repeat(64) },
    interpretation_refs: [{ id: "I", digest: "b".repeat(64) }],
    adopted: false,
    interpretations: [
      {
        statement: "Source starting point",
        basis: "Codebook",
        category_rules: [
          {
            code: 99,
            semantic: "uninterpreted",
            support: "insufficient",
            basis: "Bare code",
            evidence: [],
          },
        ],
      },
      {
        statement: "Research override",
        basis: "Expert guidance",
        category_rules: [
          {
            code: 99,
            semantic: "unknown",
            support: "project_interpreted",
            basis: "Explicit guidance",
            evidence: [],
          },
        ],
      },
    ],
  };
  vi.mocked(request).mockResolvedValue(reading);
  const saved = vi.fn();
  render(
    <MeasurementInterpretation
      research="R"
      material="material-1"
      onSaved={saved}
    />,
  );
  expect(request).not.toHaveBeenCalled();
  // jsdom toggle events do not change the native details state.
  const details = screen.getByText("本研究的测量解释")
    .parentElement as HTMLDetailsElement;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  await screen.findByText("Original definition");
  expect(screen.getAllByLabelText("编码 99 的含义")).toHaveLength(1);
  fireEvent.change(screen.getByLabelText("编码 99 的含义"), {
    target: { value: "unknown" },
  });
  fireEvent.click(screen.getByText("保存本研究解释"));
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  const options = vi.mocked(request).mock.calls.at(-1)![1]!;
  const body = JSON.parse(options.body as string);
  expect(body.measurement).toEqual(reading.measurement_ref);
  expect(body.expected_interpretations).toEqual(reading.interpretation_refs);
  expect(body.category_rules[0]).toMatchObject({
    code: 99,
    semantic: "unknown",
    support: "project_interpreted",
  });
});
