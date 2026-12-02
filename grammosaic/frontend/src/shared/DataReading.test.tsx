// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "./api/generated";
import { DataReading } from "./DataReading";
const wideProps = vi.hoisted(() => vi.fn());
vi.mock("../features/samples/WidePreparationOverview", () => ({
  WidePreparationOverview: (props: unknown) => {
    wideProps(props);
    return <div>原单宽表窗口</div>;
  },
}));
vi.mock("../features/results/InclusionResult", () => ({
  InclusionResult: () => <div>原纳入结果</div>,
}));
type S = components["schemas"];
const position: S["DataPosition-Output"] = {
  kind: "data",
  scroll: 420,
  request: {
    kind: "wide",
    preparation_job_id: "original-p",
    read: {
      source_preparation_id: "source",
      preparation_id: "table",
      expected_generation: 4,
      query: {
        variable_ids: ["Y"],
        scope: { family_roots: ["F"], society_areas: null },
      },
      offset: 50,
      limit: 20,
    },
  },
};
const preparation = {
  id: "original-p",
  source_preparation_id: "source",
  preparation_id: "table",
  generation: 4,
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  wideProps.mockClear();
});
it("uses the original DataPosition identity/window and restores its existing scroll container after inner content grows", async () => {
  let resize: () => void = () => {},
    disconnected = false;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resize = callback;
      }
      observe() {}
      disconnect() {
        disconnected = true;
      }
    },
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify(preparation), {
          headers: { "Content-Type": "application/json" },
        }),
    ),
  );
  const view = render(
    <div className="modal-body">
      <DataReading research="r" position={position} />
    </div>,
  );
  const container = view.container.querySelector(".modal-body") as HTMLElement;
  let capacity = 100,
    offset = 0;
  Object.defineProperty(container, "scrollTop", {
    configurable: true,
    get: () => offset,
    set: (value: number) => {
      offset = Math.min(capacity, value);
    },
  });
  await screen.findByText("原单宽表窗口");
  expect(wideProps.mock.calls.at(-1)?.[0].initialWideRead).toEqual(
    position.request.read,
  );
  await waitFor(() => expect(container.scrollTop).toBe(100));
  capacity = 900;
  resize();
  expect(container.scrollTop).toBe(420);
  expect(disconnected).toBe(true);
});
it("refuses a replacement preparation and never falls back to the latest reader", async () => {
  const fetch = vi.fn(
    async (_url: unknown) =>
      new Response(
        JSON.stringify({
          ...preparation,
          source_preparation_id: "replacement",
        }),
        { headers: { "Content-Type": "application/json" } },
      ),
  );
  vi.stubGlobal("fetch", fetch);
  render(<DataReading research="r" position={position} />);
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain("原资料身份已变化"),
  );
  expect(wideProps).not.toHaveBeenCalled();
  expect(fetch).toHaveBeenCalledOnce();
  expect(String(fetch.mock.calls[0][0])).toContain("/preparations/original-p");
});
