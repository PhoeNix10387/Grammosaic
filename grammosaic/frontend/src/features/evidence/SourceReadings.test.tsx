// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ReplyReading } from "../assistant/ReplyReading";
import { CitedMessage } from "./SourceReadings";

afterEach(cleanup);

const text = "**原书**\n\n|例句|页码|\n|---|---|\n|A|12|\n\n" +
  "[文献](https://example.org/book#page=12)\n\n![插图](https://example.org/image.jpg)";

it("keeps cited assistant prose behind the paragraph, alongside the original message route", async () => {
  const openMessage = vi.fn();
  const { container } = render(
    <ReplyReading.Provider value={{
      research: "r", openMessage, tasks: [], openTable: vi.fn(), openTarget: vi.fn(),
    }}>
      <CitedMessage research="r" index={3} navigate excerpt={{
        label: "助手原回复", text, message_id: "event-3", message_role: "assistant",
      }}/>
    </ReplyReading.Provider>,
  );
  expect(screen.queryByRole("table")).toBeNull();
  fireEvent.click(screen.getByText("助手原回复"));
  expect((await screen.findByRole("table")).textContent).toContain("页码");
  expect(screen.getByRole("link", { name: "文献" }).getAttribute("href"))
    .toBe("https://example.org/book#page=12");
  expect(container.querySelector("img")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看当时的讨论" }));
  expect(openMessage).toHaveBeenCalledWith("event-3");
});

it("shows a standalone reply directly and preserves researcher text literally even in a note", () => {
  const { container, rerender } = render(
    <CitedMessage research="r" index={0} excerpt={{
      label: "助手原回复", message_role: "assistant", text,
    }}/>,
  );
  expect(screen.getByRole("table")).toBeTruthy();
  rerender(<CitedMessage research="r" index={1} navigate excerpt={{
    label: "研究者原话", message_role: "user", text,
  }}/>);
  expect(container.querySelector("blockquote")?.textContent).toBe(text);
  expect(container.querySelector("details, a, img, table")).toBeNull();
});
