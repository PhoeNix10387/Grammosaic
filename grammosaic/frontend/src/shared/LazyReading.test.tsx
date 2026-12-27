// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { lazyReading } from "./LazyReading";

afterEach(cleanup);

it("keeps the draft and uses the current selection after retrying a failed reader", async () => {
  const load = vi.fn(async (attempt: number) => {
    if (!attempt) throw new Error("offline");
    return ({ selection }: { selection: string }) => <p>{selection}</p>;
  });
  const Reader = lazyReading("样本探索", load);
  function Desk({ selection }: { selection: string }) {
    return (
      <>
        <textarea aria-label="草稿" />
        <Reader selection={selection} />
      </>
    );
  }

  const { rerender } = render(<Desk selection="A" />);
  expect(screen.getByRole("status").textContent).toContain("正在打开样本探索");
  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "尚未发送" },
  });
  expect((await screen.findByRole("alert")).textContent).toContain(
    "样本探索暂时无法打开",
  );
  rerender(<Desk selection="B" />);
  fireEvent.click(screen.getByRole("button", { name: "重试" }));
  await screen.findByText("B");
  expect(load.mock.calls).toEqual([[0], [1]]);
  expect(screen.getByDisplayValue("尚未发送")).toBeTruthy();
});
