// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import { capturePosition, restorePosition } from "./readingPosition";

afterEach(() => document.body.replaceChildren());

function reader() {
  const view = document.createElement("article");
  document.body.append(view);
  // Simulate the browser clamping scrollTop until the original text arrives.
  let top = 0;
  Object.defineProperty(view, "scrollTop", {
    get: () => top,
    set: (position: number) => {
      top = view.querySelector("p") ? position : 0;
    },
  });
  function work() {
    for (const key of ["one", "two"]) {
      const group = document.createElement("section");
      group.dataset.turnItem = key;
      const link = document.createElement("button");
      link.dataset.evidence = "same-table";
      group.append(link);
      view.append(group);
    }
  }
  view.append(document.createElement("p"));
  work();
  view.querySelectorAll("button")[1].focus();
  view.scrollTop = 356;
  const place = capturePosition(view);
  view.replaceChildren();
  work();
  view.scrollTop = 0;
  return { view, place };
}

it("restores both axes of a zoomed graph independently of the surrounding reader", () => {
  const view = document.createElement("article");
  const graph = document.createElement("div");
  graph.dataset.readerScroll = "";
  view.append(graph);
  graph.scrollLeft = 609;
  graph.scrollTop = 97;
  const place = capturePosition(view);
  graph.scrollLeft = graph.scrollTop = 0;
  const cancel = restorePosition(view, place);
  expect([graph.scrollLeft, graph.scrollTop, view.scrollLeft]).toEqual([609, 97, 0]);
  cancel?.();
});

it("waits for the original message even when its evidence links are already visible", async () => {
  const { view, place } = reader();
  const cancel = restorePosition(view, place);
  expect(view.scrollTop).toBe(0);
  view.prepend(document.createElement("p"));
  await Promise.resolve();
  expect(view.scrollTop).toBe(356);
  expect(document.activeElement).toBe(view.querySelectorAll("button")[1]);
  cancel?.();
});

it("does not lock onto the answer while the question above it is loading", async () => {
  const { view, place } = reader();
  const placeholder = document.createElement("p");
  placeholder.dataset.readerPending = "";
  view.prepend(placeholder);
  view.append(document.createElement("p"));
  const cancel = restorePosition(view, place);
  expect(document.activeElement).toBe(document.body);
  placeholder.replaceWith(document.createElement("p"));
  await Promise.resolve();
  expect(view.scrollTop).toBe(356);
  expect(document.activeElement).toBe(view.querySelectorAll("button")[1]);
  cancel?.();
});

it("respects a manual scroll before the text arrives", async () => {
  const { view, place } = reader();
  const cancel = restorePosition(view, place);
  view.dispatchEvent(new WheelEvent("wheel"));
  view.prepend(document.createElement("p"));
  await Promise.resolve();
  expect(view.scrollTop).toBe(0);
  expect(document.activeElement).toBe(document.body);
  cancel?.();
});
