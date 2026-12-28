// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, it, expect, vi } from "vitest";
import { PageImageButton, type PageAccess } from "./PageImageButton";

const source = { kind: "upload", id: "f" } as const;
const base = "/api/researches/r%2F1/page-images/";
const access: PageAccess = {
  source,
  title: "文法",
  version: "v7",
  revision: 4,
  total_pages: 12,
  scope: "none",
  regions: [],
};
const send = vi.fn<typeof fetch>(),
  revoke = vi.fn();
beforeEach(() => {
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: {
      configurable: true,
      value() {
        this.open = true;
      },
    },
    close: {
      configurable: true,
      value() {
        this.open = false;
      },
    },
  });
  Object.defineProperties(URL, {
    createObjectURL: { configurable: true, value: () => "blob:preview" },
    revokeObjectURL: { configurable: true, value: revoke },
  });
  vi.stubGlobal("fetch", send);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  send.mockReset();
  revoke.mockReset();
});
const view = (
  props: Partial<React.ComponentProps<typeof PageImageButton>> = {},
) => <PageImageButton research="r/1" source={source} page={3} {...props} />;
const button = (name: string) =>
  screen.getByRole("button", { name }) as HTMLButtonElement;
const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), { status });
const png = () =>
  new Response(new Uint8Array([1]), {
    headers: { "Content-Type": "image/png" },
  });
const body = (index: number) =>
  JSON.parse(String(send.mock.calls[index][1]?.body));
async function arrive(page = 3) {
  const img = await screen.findByAltText("文法，文件第 " + page + " 页");
  Object.defineProperties(img, {
    naturalWidth: { value: 400 },
    naturalHeight: { value: 200 },
  });
  fireEvent.load(img);
  const sheet = img.parentElement!;
  sheet.setPointerCapture = vi.fn();
  sheet.getBoundingClientRect = () => new DOMRect(70, 55, 400, 200);
  return sheet;
}
it("opens for the human only, preserves physical page and normalized selection and allows withdrawal", async () => {
  send.mockResolvedValueOnce(json(access)).mockResolvedValueOnce(png());
  render(view());
  expect(send).not.toHaveBeenCalled();
  fireEvent.click(button("查看与授权"));
  const page = await arrive();
  expect(send.mock.calls.map(([url]) => url)).toEqual([
    base + "inspect",
    base + "preview",
  ]);
  expect(body(0)).toEqual({ source });
  expect(body(1)).toEqual({ source, version: "v7", page: 3 });
  expect(button("只允许助手看选区").disabled).toBe(true);
  fireEvent.pointerDown(page, {
    button: 0,
    pointerId: 1,
    clientX: 370,
    clientY: 205,
  });
  fireEvent.pointerMove(page, { pointerId: 1, clientX: 170, clientY: 155 });
  fireEvent.pointerUp(page, { pointerId: 1, clientX: 170, clientY: 105 });
  expect(send).toHaveBeenCalledTimes(2);
  const regions = [{ page: 3, region: [0.25, 0.25, 0.75, 0.75] }];
  send.mockResolvedValueOnce(
    json({ ...access, scope: "regions", regions, revision: 5 }),
  );
  fireEvent.click(button("只允许助手看选区"));
  await screen.findByText("已允许查看 1 处");
  expect(body(2)).toEqual({
    source,
    version: "v7",
    revision: 4,
    scope: "regions",
    regions,
  });
  expect(send.mock.calls[2][0]).toBe(base + "permission");
  expect(send).toHaveBeenCalledTimes(3);
  send.mockResolvedValueOnce(json({ ...access, revision: 6 }));
  fireEvent.click(button("收回全部图像权限"));
  await screen.findByText("未允许助手查看图像");
  expect(body(3)).toEqual({
    source,
    version: "v7",
    revision: 5,
    scope: "none",
    regions: [],
  });
  fireEvent.click(button("关闭窗口"));
  expect(revoke).toHaveBeenCalledWith("blob:preview");
});
it("navigates between cited and permitted areas without widening a library grant", async () => {
  const prior = { page: 4, region: [0, 0, 0.2, 0.1] };
  const library = { kind: "library", id: "book", release: "edition" } as const;
  const page3 = { page: 3, region: [0.1, 0.2, 0.3, 0.4] };
  const old = {
    ...access,
    source: library,
    scope: "regions",
    regions: [prior],
  };
  send.mockResolvedValueOnce(json(old)).mockResolvedValueOnce(png());
  render(view({ source: library, region: page3.region, version: "v7" }));
  fireEvent.click(button("查看与授权"));
  const sheet = await arrive();
  expect(body(1)).toEqual({ source: library, version: "v7", page: 3 });
  expect(
    sheet.querySelector<HTMLElement>(".page-image-focus")?.style.left,
  ).toBe("10%");
  expect(screen.queryByText(/代码工作区/)).toBeNull();
  send.mockResolvedValueOnce(
    json({ ...old, regions: [prior, page3], revision: 5 }),
  );
  fireEvent.click(button("保留原范围并加入选区"));
  await screen.findByText("已允许查看 2 处");
  expect(body(2).regions).toEqual([prior, page3]);
  send.mockResolvedValueOnce(png());
  fireEvent.click(screen.getByText("核对已允许的区域"));
  fireEvent.click(button("第 4 页，第 1 处"));
  await arrive(4);
  expect(revoke).toHaveBeenCalledTimes(1);
  send.mockResolvedValueOnce(json({ ...old, regions: [page3], revision: 6 }));
  fireEvent.click(button("收回第 1 处"));
  await screen.findByText("已允许查看 1 处");
  expect(body(4)).toEqual({
    source: library,
    version: "v7",
    revision: 5,
    scope: "regions",
    regions: [page3],
  });
});
it("never upgrades to document access after a conflicting edit without a new choice", async () => {
  send
    .mockResolvedValueOnce(json(access))
    .mockResolvedValueOnce(png())
    .mockResolvedValueOnce(json({ detail: "权限已经变化" }, 409));
  render(view());
  fireEvent.click(button("查看与授权"));
  await arrive();
  expect(screen.getByText(/代码工作区处理原件/)).toBeTruthy();
  fireEvent.click(button("允许本研究查看整份文件"));
  await screen.findByText(/权限已经变化/);
  expect(body(2).scope).toBe("document");
  send
    .mockResolvedValueOnce(json({ ...access, revision: 14 }))
    .mockResolvedValueOnce(png());
  fireEvent.click(button("重新核对权限"));
  await arrive();
  expect(send).toHaveBeenCalledTimes(5);
  expect(send.mock.calls[3][0]).toBe(base + "inspect");
  send.mockResolvedValueOnce(
    json({ ...access, scope: "document", revision: 15 }),
  );
  fireEvent.click(button("允许本研究查看整份文件"));
  await screen.findByText("已允许查看整份文件");
  expect(body(5)).toEqual({
    scope: "document",
    revision: 14,
    version: "v7",
    source,
    regions: [],
  });
});
it("blocks a stale source, invalid page or inverted crop without silently opening a different image", async () => {
  for (const props of [
    { version: "v6" },
    { page: 0 },
    { page: 13 },
    { region: [0.6, 0.2, 0.1, 0.3] },
  ]) {
    send.mockResolvedValueOnce(json(access));
    if (props.version)
      send.mockResolvedValueOnce(json({ ...access, scope: "document" }));
    const item = render(view(props));
    fireEvent.click(button("查看与授权"));
    await screen.findByRole("alert");
    expect(screen.queryByText("收回全部图像权限")).toBeNull();
    item.unmount();
  }
  expect(send.mock.calls.map(([url]) => url)).toEqual([
    base + "inspect",
    base + "grant",
    base + "inspect",
    base + "inspect",
    base + "inspect",
  ]);
});
it("can withdraw a stored grant even after web access is disabled", async () => {
  const web = { kind: "web", id: "result:pdf" } as const;
  send
    .mockResolvedValueOnce(json({ detail: "网页访问已关闭" }, 403))
    .mockResolvedValueOnce(json({ ...access, source: web, scope: "document" }))
    .mockResolvedValueOnce(json({ ...access, source: web, revision: 5 }));
  render(view({ source: web, version: "v7" }));
  fireEvent.click(button("查看与授权"));
  fireEvent.click(
    await screen.findByRole("button", { name: "收回全部图像权限" }),
  );
  await screen.findByText(/已收回图像权限/);
  expect(send.mock.calls.map(([url]) => url)).toEqual([
    base + "inspect",
    base + "grant",
    base + "permission",
  ]);
  expect(body(2)).toEqual({
    source: web,
    version: "v7",
    revision: 4,
    scope: "none",
    regions: [],
  });
});
it("checks the latest grant after an offline conflict before requesting another withdrawal", async () => {
  const web = { kind: "web", id: "result:pdf" } as const;
  const prior = { ...access, source: web, scope: "document" };
  send
    .mockResolvedValueOnce(json({ detail: "网页访问已关闭" }, 403))
    .mockResolvedValueOnce(json(prior))
    .mockResolvedValueOnce(json({ detail: "权限已经变化" }, 409))
    .mockResolvedValueOnce(json({ ...prior, revision: 10 }))
    .mockResolvedValueOnce(json({ ...access, source: web, revision: 11 }));
  render(view({ source: web, version: "v7" }));
  fireEvent.click(button("查看与授权"));
  const withdraw = () =>
    screen.findByRole("button", { name: "收回全部图像权限" });
  fireEvent.click(await withdraw());
  await screen.findByText(/权限已经变化/);
  fireEvent.click(button("重新核对权限"));
  await withdraw();
  expect(send.mock.calls.map(([url]) => url)).toEqual([
    base + "inspect",
    base + "grant",
    base + "permission",
    base + "grant",
  ]);
  fireEvent.click(await withdraw());
  await screen.findByText(/已收回图像权限/);
  expect(body(4).revision).toBe(10);
});
it("abandons an in-flight preview on study change and does not reopen it on return", async () => {
  send
    .mockResolvedValueOnce(json(access))
    .mockReturnValueOnce(new Promise(() => {}));
  const item = render(view());
  fireEvent.click(button("查看与授权"));
  await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
  item.rerender(view({ research: "another" }));
  item.rerender(view());
  expect(send.mock.calls[1][1]?.signal?.aborted).toBe(true);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(send).toHaveBeenCalledTimes(2);
});
