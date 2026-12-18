// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ReadFeedback } from "./ReadFeedback";

it("retries only the read, without submitting the parent form or announcing a second pending status", () => {
  const retry = vi.fn();
  const submit = vi.fn();
  const form = (pending: boolean) => (
    <form onSubmit={submit}>
      <ReadFeedback label="材料" error="连接中断" pending={pending} retry={retry} />
    </form>
  );
  const view = render(form(false));
  const button = screen.getByRole("button", { name: "重试读取" });
  expect(button.getAttribute("aria-describedby")).toBe(screen.getByRole("alert").id);
  fireEvent.click(button);
  view.rerender(form(true));
  expect(screen.getByRole("button", { name: "正在重试…" })).toBe(button);
  expect(screen.queryByRole("status")).toBeNull();
  fireEvent.click(button);
  expect(retry).toHaveBeenCalledTimes(1);
  expect(submit).not.toHaveBeenCalled();
});
