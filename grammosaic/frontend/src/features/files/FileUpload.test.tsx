// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import { filesApi } from "../../shared/api/files";
import { FileUpload } from "./FileUpload";

vi.mock("../../shared/api/files", () => ({
  filesApi: { upload: vi.fn(async () => ({ filename: "原表.csv" })) },
}));
afterEach(cleanup);

it("keeps the upload receipt when refreshing the file list fails", async () => {
  const study = {
    server: { id: "study" },
    flush: vi.fn(),
    refresh: vi.fn().mockRejectedValue(new Error("离线")),
  } as unknown as Study;
  render(<FileUpload study={study}/>);
  fireEvent.change(screen.getByLabelText("选择上传文件"), {
    target: { files: [new File(["x"], "原表.csv")] },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认上传" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "文件已上传，文件列表刷新失败。离线");
  expect(screen.getByRole("status").textContent).toBe("已上传 原表.csv");
  expect(screen.queryByRole("button", { name: "确认上传" })).toBeNull();
  expect(filesApi.upload).toHaveBeenCalledOnce();
});
