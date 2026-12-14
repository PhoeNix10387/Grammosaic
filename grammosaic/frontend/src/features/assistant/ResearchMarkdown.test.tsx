// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { ResearchMarkdown } from "./ResearchMarkdown";

afterEach(cleanup);
it("opens the exact saved file in the workbench from its reply, including encoded names", () => {
  const target = {kind: "code" as const, id: "original-run", artifact_name: "数表 1.csv"};
  const prefix = "/api/researches/study/code-runs/original-run/files/";
  const url = "\u200b" + prefix + encodeURIComponent(target.artifact_name);
  const task = {reply_links: { [decodeURIComponent(url)]: target }};
  const text = `[打开原表](${url}) [另一项研究](${url.replace("/study/", "/other/")}) [未登记](${prefix}unknown.csv)`;
  const open = vi.fn();
  const view = render(<ResearchMarkdown text={text} task={task} onOpenDelivery={open} />);
  fireEvent.click(screen.getByRole("button", {name: "打开原表"}));
  expect(open.mock.calls).toEqual([[target]]);
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(screen.queryByRole("link")).toBeNull();
  view.rerender(<ResearchMarkdown text={text} task={{reply_links: {}}} onOpenDelivery={open} />);
  expect(screen.queryByRole("button")).toBeNull();
});

it("renders original prose and code without adding a technical inspection drawer", () => {
  const { container } = render(
    <ResearchMarkdown
      text={
        '## 分析结果\n\n**农业**的概率为 42%。\n\n- 保留原样本\n\n|变量|读数|\n|-|-|\n|农业|42%|\n\n```json\n{"result_id":"saved-original","draws":300}\n```'
      }
    />,
  );
  expect(screen.getByRole("heading", { name: "分析结果" })).toBeTruthy();
  expect(container.querySelector("strong")?.textContent).toBe("农业");
  expect(screen.getByRole("listitem").textContent).toBe("保留原样本");
  expect(screen.getByRole("table")).toBeTruthy();
  expect(container.querySelector("details")).toBeNull();
  expect(container.querySelector("pre")?.textContent).toContain('"draws":300');
});
it("allows line breaks before parenthetical table details without changing copied values", () => {
  const { container } = render(
    <ResearchMarkdown text={"|组别|比例|注释|\n|---|---:|---|\n|甲|**83.3%**（5/6）|a (b)|"} />,
  );
  const cells = container.querySelectorAll("td");
  expect(cells[1].textContent).toBe("83.3%（5/6）");
  expect(cells[1].querySelector("strong + wbr")).toBeTruthy();
  expect(cells[1].style.textAlign).toBe("right");
  expect(cells[2].querySelector("wbr")).toBeTruthy();
});

it("does not execute HTML or code, load images, or activate unsafe links", () => {
  const { container } = render(
    <ResearchMarkdown
      text={
        '<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n[危险](javascript:alert%281%29) [研究来源](https://example.org/paper)\n\n![原图说明](https://example.org/tracker.png)'
      }
    />,
  );
  expect(container.querySelector("script, img")).toBeNull();
  expect(screen.getByText("危险").closest("a")).toBeNull();
  const link = screen.getByRole("link", { name: "研究来源" });
  expect(link.getAttribute("href")).toBe("https://example.org/paper");
  expect(link.getAttribute("rel")).toContain("noopener");
  expect(screen.getByText("原图说明")).toBeTruthy();
});

it("rounds generated prose and table values while preserving literal sources", () => {
  const text = [
    "估计 **+0.123456**；区间 [−0.000012346, 12.34567%]。",
    "| 指标 | 数值 |\n| - | - |\n| 标准差 | 1.234567e-8 |\n| 坐标 | 1,999.99999 |",
    "版本 v1.2.34567，编号 area-0.123456，时间 08:00:01.123456。",
    "[0.123456](https://example.org/0.123456) 与 `0.123456`",
    "> 原文 0.123456",
  ].join("\n\n");
  const { container, rerender } = render(<ResearchMarkdown text={text} />);
  expect(screen.getByText("+0.123")).toBeTruthy();
  expect(container.textContent).toContain("[−1.235e-5, 12.346%]");
  expect(screen.getByRole("cell", { name: "1.235e-8" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "2,000" })).toBeTruthy();
  expect(container.textContent).toContain(
    "版本 v1.2.34567，编号 area-0.123456，时间 08:00:01.123456。",
  );
  expect(
    screen.getByRole("link", { name: "0.123456" }).getAttribute("href"),
  ).toBe("https://example.org/0.123456");
  expect(container.querySelector("code")?.textContent).toBe("0.123456");
  expect(container.querySelector("blockquote")?.textContent).toContain(
    "原文 0.123456",
  );
  rerender(<MarkdownReading text={text} />);
  expect(screen.getByText("+0.123456")).toBeTruthy();
});
