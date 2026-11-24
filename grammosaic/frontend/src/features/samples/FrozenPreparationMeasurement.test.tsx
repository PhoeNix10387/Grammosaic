// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { wide } from "../../shared/api/wide";
import type { components } from "../../shared/api/generated";
import { FrozenPreparationMeasurement } from "./FrozenPreparationMeasurement";
vi.mock("../../shared/api/wide", () => ({ wide: { measurement: vi.fn() } }));
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value() {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value() {
      this.open = false;
    },
  });
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const preparation = {
  id: "saved-preparation",
  status: "ready",
  generation: 3,
  source_preparation_id: "original-source",
  preparation_id: "original-readable",
} as components["schemas"]["PreparationOut"];
const frozen = {
  preparation_job_id: preparation.id,
  generation: 3,
  read_only: true,
  execution_authorized: false,
  value: {
    variable: {
      id: "derived:axis",
      name: "Frozen axis",
      definition: "Definition at preparation",
      value_domain: {},
    },
    interpretations: [
      { statement: "Meaning at preparation", basis: "Saved evidence" },
    ],
  },
};
it("uses the original preparation binding and displays its exact adopted definition", async () => {
  vi.mocked(wide.measurement).mockResolvedValue(frozen as never);
  render(
    <FrozenPreparationMeasurement
      research="R"
      preparation={preparation}
      variable="derived:axis"
      close={vi.fn()}
    />,
  );
  await screen.findByText("Definition at preparation");
  expect(screen.getByText("Meaning at preparation")).toBeTruthy();
  expect(wide.measurement).toHaveBeenCalledWith(
    "R",
    preparation.id,
    {
      source_preparation_id: "original-source",
      preparation_id: "original-readable",
      expected_generation: 3,
      variable_id: "derived:axis",
    },
    expect.anything(),
  );
});
it("rejects definitions from a different preparation generation", async () => {
  vi.mocked(wide.measurement).mockResolvedValue({
    ...frozen,
    generation: 4,
  } as never);
  render(
    <FrozenPreparationMeasurement
      research="R"
      preparation={preparation}
      variable="derived:axis"
      close={vi.fn()}
    />,
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "冻结读取身份或代次不匹配",
  );
  expect(screen.queryByText("Definition at preparation")).toBeNull();
});
