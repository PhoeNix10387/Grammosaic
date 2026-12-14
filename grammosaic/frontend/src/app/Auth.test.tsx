// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, request } from "../shared/api/client";
import { Auth, AuthLoading } from "./Auth";

vi.mock("../shared/api/client", async (original) => ({
  ...(await original<typeof import("../shared/api/client")>()),
  request: vi.fn(),
}));
const call = vi.mocked(request);
const originalShowModal = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  "showModal",
);
const originalClose = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  "close",
);
beforeEach(() => {
  call.mockReset();
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute("open", "");
      this.querySelector<HTMLInputElement>("input")?.focus();
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute("open");
    },
  });
});
afterEach(() => {
  cleanup();
  if (originalShowModal)
    Object.defineProperty(
      HTMLDialogElement.prototype,
      "showModal",
      originalShowModal,
    );
  else Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  if (originalClose)
    Object.defineProperty(HTMLDialogElement.prototype, "close", originalClose);
  else Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
});
function fillCredentials(password = "  saved-password  ") {
  fireEvent.change(screen.getByLabelText("用户名"), {
    target: { value: "researcher" },
  });
  fireEvent.change(screen.getByLabelText("密码"), {
    target: { value: password },
  });
}

it("presents a full-page login with password-manager fields and restores the workspace body layout after unmount", async () => {
  const complete = vi.fn();
  call.mockResolvedValue({ id: "u", username: "researcher" });
  const view = render(<Auth complete={complete} />);
  expect(screen.getByRole("heading", { name: "登录账户" })).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.body.classList.contains("auth-page-active")).toBe(true);
  expect(document.activeElement).toBe(screen.getByLabelText("用户名"));
  expect(screen.getByLabelText("用户名").getAttribute("autocomplete")).toBe(
    "username",
  );
  expect(screen.getByLabelText("密码").getAttribute("autocomplete")).toBe(
    "current-password",
  );
  fillCredentials();
  fireEvent.click(screen.getByRole("button", { name: "显示密码" }));
  expect(screen.getByLabelText("密码").getAttribute("type")).toBe("text");
  expect(
    screen
      .getByRole("button", { name: "隐藏密码" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  fireEvent.submit(screen.getByLabelText("密码").closest("form")!);
  await waitFor(() =>
    expect(complete).toHaveBeenCalledWith({ id: "u", username: "researcher" }),
  );
  expect(call).toHaveBeenCalledWith("/auth/login", {
    method: "POST",
    body: JSON.stringify({
      username: "researcher",
      password: "  saved-password  ",
    }),
  });
  view.unmount();
  expect(document.body.classList.contains("auth-page-active")).toBe(false);
});

it("focuses an inline credential error, retains inputs and permits retry", async () => {
  const complete = vi.fn();
  call
    .mockRejectedValueOnce(new ApiError(401, "用户名或密码不正确"))
    .mockResolvedValueOnce({ id: "u", username: "researcher" });
  render(<Auth complete={complete} />);
  fillCredentials();
  fireEvent.click(screen.getByRole("button", { name: "登录" }));
  const error = await screen.findByRole("alert");
  expect(error.textContent).toBe("用户名或密码不正确");
  await waitFor(() => expect(document.activeElement).toBe(error));
  expect((screen.getByLabelText("用户名") as HTMLInputElement).value).toBe(
    "researcher",
  );
  expect((screen.getByLabelText("密码") as HTMLInputElement).value).toBe(
    "  saved-password  ",
  );
  expect(complete).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "登录" }));
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("shows a login-specific network failure without promising saved research state", async () => {
  call.mockRejectedValue(
    new ApiError(0, "网络连接中断，尚未确认请求结果。"),
  );
  render(<Auth complete={vi.fn()} />);
  fillCredentials();
  fireEvent.click(screen.getByRole("button", { name: "登录" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "网络连接中断，请检查连接后重试。",
  );
});

it("switches modes with only the username retained, and requires an invitation for registration", async () => {
  const complete = vi.fn();
  call
    .mockRejectedValueOnce(new ApiError(401, "用户名或密码不正确"))
    .mockResolvedValueOnce({ id: "u", username: "researcher" });
  render(<Auth complete={complete} />);
  fillCredentials();
  fireEvent.click(screen.getByRole("button", { name: "显示密码" }));
  fireEvent.click(screen.getByRole("button", { name: "登录" }));
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "创建账户" }));
  expect(screen.queryByRole("alert")).toBeNull();
  expect((screen.getByLabelText("用户名") as HTMLInputElement).value).toBe(
    "researcher",
  );
  expect((screen.getByLabelText("密码") as HTMLInputElement).value).toBe("");
  expect(screen.getByLabelText("密码").getAttribute("type")).toBe("password");
  expect(screen.getByLabelText("密码").getAttribute("autocomplete")).toBe(
    "new-password",
  );
  expect(screen.getByLabelText("密码").getAttribute("minlength")).toBe("6");
  expect(screen.getByLabelText("密码").getAttribute("maxlength")).toBe("256");
  expect(screen.getByLabelText("用户名").getAttribute("maxlength")).toBe("64");
  fireEvent.change(screen.getByLabelText("密码"), {
    target: { value: "new-password" },
  });
  const invitation = screen.getByLabelText("邀请码") as HTMLInputElement;
  expect(invitation.required).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "创建账户" }));
  expect(call).toHaveBeenCalledTimes(1);
  expect(invitation.validity.valueMissing).toBe(true);
  fireEvent.change(invitation, { target: { value: "test-invitation" } });
  fireEvent.click(screen.getByRole("button", { name: "创建账户" }));
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1));
  expect(call).toHaveBeenLastCalledWith("/auth/register", {
    method: "POST",
    body: JSON.stringify({
      username: "researcher",
      password: "new-password",
      invite_code: "test-invitation",
    }),
  });
  fireEvent.click(screen.getByRole("button", { name: "返回登录" }));
  expect((screen.getByLabelText("密码") as HTMLInputElement).value).toBe("");
  expect(screen.getByLabelText("用户名").hasAttribute("pattern")).toBe(false);
  expect(screen.queryByLabelText("邀请码")).toBeNull();
  fillCredentials();
  fireEvent.click(screen.getByRole("button", { name: "登录" }));
  await waitFor(() => expect(call).toHaveBeenCalledTimes(3));
  expect(call).toHaveBeenLastCalledWith("/auth/login", {
    method: "POST",
    body: JSON.stringify({
      username: "researcher",
      password: "  saved-password  ",
    }),
  });
  fireEvent.click(screen.getByRole("button", { name: "创建账户" }));
  expect((screen.getByLabelText("邀请码") as HTMLInputElement).value).toBe("");
});

it("keeps duplicate-username feedback in registration and permits correction", async () => {
  call
    .mockRejectedValueOnce(new ApiError(409, "用户名已存在"))
    .mockResolvedValueOnce({ id: "new", username: "another-name" });
  const complete = vi.fn();
  render(<Auth complete={complete} />);
  fireEvent.click(screen.getByRole("button", { name: "创建账户" }));
  fillCredentials();
  fireEvent.change(screen.getByLabelText("邀请码"), {
    target: { value: "test-invitation" },
  });
  fireEvent.click(screen.getByRole("button", { name: "创建账户" }));
  expect((await screen.findByRole("alert")).textContent).toBe("用户名已存在");
  expect((screen.getByLabelText("邀请码") as HTMLInputElement).value).toBe(
    "test-invitation",
  );
  fireEvent.change(screen.getByLabelText("用户名"), {
    target: { value: "another-name" },
  });
  fireEvent.click(screen.getByRole("button", { name: "创建账户" }));
  await waitFor(() =>
    expect(complete).toHaveBeenCalledWith({
      id: "new",
      username: "another-name",
    }),
  );
});

it("locks inputs, password visibility and mode changes while rejecting duplicate form submissions", async () => {
  let finish!: (value: unknown) => void;
  call.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const complete = vi.fn();
  render(<Auth complete={complete} />);
  fillCredentials();
  const form = screen.getByLabelText("密码").closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(call).toHaveBeenCalledTimes(1);
  expect(form.getAttribute("aria-busy")).toBe("true");
  for (const element of [
    screen.getByLabelText("用户名"),
    screen.getByLabelText("密码"),
    screen.getByRole("button", { name: "显示密码" }),
    screen.getByRole("button", { name: "创建账户" }),
    screen.getByRole("button", { name: "正在登录…" }),
  ]) {
    expect(element.hasAttribute("disabled")).toBe(true);
  }
  finish({ id: "u", username: "researcher" });
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1));
  expect(form.getAttribute("aria-busy")).toBe("false");
});

it("reauthenticates only the original account over a retained research draft, without a close or registration action", async () => {
  const expected = { id: "original", username: "researcher", web_search_available: true };
  const complete = vi.fn();
  call
    .mockResolvedValueOnce({ id: "other", username: "another-user" })
    .mockResolvedValueOnce(undefined)
    .mockResolvedValueOnce(expected);
  function Harness() {
    const [notes, setNotes] = useState("Unsubmitted research notes");
    const [expired, setExpired] = useState(true);
    return (
      <>
        <textarea
          aria-label="研究笔记"
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
        />
        {expired && (
          <Auth
            expected={expected}
            complete={(user) => {
              complete(user);
              setExpired(false);
            }}
          />
        )}
      </>
    );
  }
  render(<Harness />);
  const notes = screen.getByLabelText("研究笔记");
  const dialog = screen.getByRole("dialog", { name: "重新登录以继续保存" });
  expect(document.body.classList.contains("auth-page-active")).toBe(false);
  expect(document.activeElement).toBe(screen.getByLabelText("密码"));
  expect(screen.queryByRole("button", { name: "关闭窗口" })).toBeNull();
  expect(screen.queryByRole("button", { name: "创建账户" })).toBeNull();
  const cancel = new Event("cancel", { cancelable: true, bubbles: true });
  fireEvent(dialog, cancel);
  expect(cancel.defaultPrevented).toBe(true);
  fillCredentials();
  fireEvent.click(screen.getByRole("button", { name: "重新登录" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "请登录原账户，当前编辑尚未保存。",
  );
  expect(call).toHaveBeenNthCalledWith(2, "/auth/logout", { method: "POST" });
  expect(complete).not.toHaveBeenCalled();
  expect(screen.getByLabelText("研究笔记")).toBe(notes);
  expect((notes as HTMLTextAreaElement).value).toBe(
    "Unsubmitted research notes",
  );
  fireEvent.click(screen.getByRole("button", { name: "重新登录" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(complete).toHaveBeenCalledWith(expected);
  expect(screen.getByLabelText("研究笔记")).toBe(notes);
});

it("uses the same anonymous layout while checking the initial session", () => {
  const view = render(<AuthLoading />);
  expect(screen.getByRole("status").textContent).toContain("正在连接…");
  expect(document.body.classList.contains("auth-page-active")).toBe(true);
  view.unmount();
  expect(document.body.classList.contains("auth-page-active")).toBe(false);
});
