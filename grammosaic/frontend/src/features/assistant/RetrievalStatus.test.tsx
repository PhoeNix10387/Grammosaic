// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import { RetrievalStatus } from "./RetrievalStatus";
vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
it("shows the backend initialization stage and elapsed time", async () => {
  vi.mocked(request).mockResolvedValue({
    state: "loading",
    stage: "正在加载重排模型权重",
    elapsed_seconds: 42.7,
    error: null,
  });
  render(<RetrievalStatus />);
  expect(await screen.findByText("正在加载重排模型权重")).toBeTruthy();
  expect(screen.getByText("42 秒")).toBeTruthy();
});
it("does not keep a busy banner after readiness", async () => {
  vi.mocked(request).mockResolvedValue({
    state: "ready",
    stage: "检索已就绪",
    elapsed_seconds: 42,
    error: null,
  });
  render(<RetrievalStatus />);
  await waitFor(() => expect(request).toHaveBeenCalled());
  expect(screen.queryByRole("status")).toBeNull();
});
it("shows failed initialization explicitly", async () => {
  vi.mocked(request).mockResolvedValue({
    state: "failed",
    stage: "初始化失败",
    elapsed_seconds: 5,
    error: "GPU 未配置",
  });
  render(<RetrievalStatus />);
  expect(await screen.findByText("检索初始化失败：GPU 未配置")).toBeTruthy();
});
