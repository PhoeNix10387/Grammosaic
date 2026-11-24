// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  RESEARCH_ATTACHMENT_EVENT,
  readResearchElementsDrop,
} from "../../shared/ResearchElement";
import { codeApi } from "../../shared/api/code";
import { NativeSourceTable } from "./NativeSourceTable";

const originalScroll = Object.getOwnPropertyDescriptor(
  HTMLElement.prototype,
  "scrollIntoView",
);

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  if (originalScroll)
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", originalScroll);
  else Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
});

it("opens the complete saved table at the selected original records", async () => {
  const scroll = vi.fn();
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    configurable: true,
    value: scroll,
  });
  const read = vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts: [{ name: "source.csv", url: "/api/source.csv" }],
  } as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockResolvedValue("label,value\nfirst,1\nsecond,2\nthird,3");
  render(<NativeSourceTable researchId="study" runId="origin" name="source.csv" rowIndices={[1]} />);
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看原始数表" }));
  const selected = await screen.findByRole("checkbox", { name: "选择第 2 条记录" });
  expect((selected as HTMLInputElement).checked).toBe(true);
  expect(selected.closest("tr")?.getAttribute("aria-selected")).toBe("true");
  await waitFor(() => expect(scroll.mock.contexts).toContain(selected.closest("tr")));
  expect(screen.getAllByRole("row")).toHaveLength(4);
  expect(screen.getByRole("cell", { name: "first" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "third" })).toBeTruthy();
});

it("attaches the whole table by click or drag even with selected rows", () => {
  render(<NativeSourceTable researchId="study" runId="origin" name="source.csv" rowIndices={[1]} />);
  const button = screen.getByRole("button", { name: "引用到对话" });
  const source = screen.getByRole("button", { name: "查看原始数表" });
  const clickAttachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, clickAttachment, { once: true });
  fireEvent.click(button);
  const values = new Map<string, string>();
  fireEvent.dragStart(source, {
    dataTransfer: { setData: (kind: string, value: string) => values.set(kind, value) },
  });
  const payload = {
    researchId: "study",
    references: [{ kind: "code", run_id: "origin", artifact_name: "source.csv" }],
  };
  expect(clickAttachment.mock.calls[0][0].detail).toEqual(payload);
  expect(readResearchElementsDrop({
    types: [...values.keys()],
    getData: (type) => values.get(type) ?? "",
  })).toEqual(payload);
});
