// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import { filesApi } from "../../shared/api/files";
import { FileUpload } from "./FileUpload";
import { uploadProblem, uploadPurpose } from "./uploadOriginal";

vi.mock("../../shared/api/files", () => ({
  filesApi: { upload: vi.fn(async () => ({ filename: "原表.csv" })) },
}));
afterEach(cleanup);

it.each([".png", ".JPEG", ".Jpg"])("accepts a raster upload %s for explicit page access", extension => {
  const item = new File(["image"], "例句" + extension);
  expect(uploadProblem(item)).toBeUndefined();
  expect(uploadPurpose(item)).toBe("literature");
  expect(uploadProblem(new File(["svg"],"图.svg"))).toBeTruthy();
});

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
