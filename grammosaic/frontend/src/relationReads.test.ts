// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { it, expect } from "vitest";
import { useRead } from "./shared/useRead";
it("never publishes an earlier relationship response after a newer gesture", async () => {
  const pending: Record<string, (v: string) => void> = {};
  const { result, rerender, unmount } = renderHook(
    ({ key }) =>
      useRead(
        key,
        () => new Promise<string>((resolve) => (pending[key] = resolve)),
      ),
    { initialProps: { key: "old" } },
  );
  rerender({ key: "new" });
  await act(async () => pending.new("new members"));
  expect(result.current.value).toBe("new members");
  await act(async () => pending.old("stale members"));
  expect(result.current.value).toBe("new members");
  unmount();
});
it("hides old counts while loading and exposes failed reads without success", async () => {
  const { result, rerender, unmount } = renderHook(
    ({ key }) =>
      useRead(key, async () => {
        if (key === "broken") throw Error("unavailable");
        return "old count";
      }),
    { initialProps: { key: "ok" } },
  );
  await act(async () => {});
  expect(result.current.value).toBe("old count");
  rerender({ key: "broken" });
  expect(result.current.value).toBeUndefined();
  await act(async () => {});
  expect(result.current.error).toBe("unavailable");
  expect(result.current.value).toBeUndefined();
  unmount();
});
