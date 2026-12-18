// @vitest-environment jsdom
import { act, renderHook, waitFor, cleanup } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "./api/client";
import { useObjectRead } from "./useObjectRead";
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});
it("describes a read timeout without suggesting the saved fit is uncertain", async () => {
  const { result } = renderHook(() =>
    useObjectRead("saved", async () => {
      throw new ApiError(
        0,
        "请求超时，尚未确认操作结果，请检查后重试。",
        "request_timeout",
      );
    }),
  );
  await waitFor(() => expect(result.current.pending).toBe(false));
  expect(result.current.error).toBe("读取超时，请重新读取已保存资料。");
});

it("can reuse a completed scoped reading on return while retry and identity changes read fresh data", async () => {
  const reader = vi.fn(async () => ({ count: 42 }));
  const { result, rerender } = renderHook(
    ({ id, enabled }) =>
      useObjectRead(id, reader, undefined, { enabled, reuseCompleted: true }),
    { initialProps: { id: "original", enabled: false } },
  );
  expect(reader).not.toHaveBeenCalled();
  rerender({ id: "original", enabled: true });
  await waitFor(() => expect(result.current.value?.count).toBe(42));
  rerender({ id: "original", enabled: false });
  expect(result.current.value?.count).toBe(42);
  rerender({ id: "original", enabled: true });
  expect(reader).toHaveBeenCalledTimes(1);
  rerender({ id: "changed", enabled: false });
  expect(result.current.value).toBeUndefined();
  rerender({ id: "changed", enabled: true });
  await waitFor(() => expect(result.current.value?.count).toBe(42));
  act(() => result.current.retry());
  await waitFor(() => expect(reader).toHaveBeenCalledTimes(3));
});
