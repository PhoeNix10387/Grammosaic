import { Wordmark } from "./Wordmark";
import fieldNotes from "../assets/field-notes.webp";
import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, request } from "../shared/api/client";
import type { User } from "../shared/api/client";
import { Modal } from "../shared/Modal";
import "./auth.css";

function AuthPage({ children }: { children: ReactNode }) {
  useEffect(() => {
    document.body.classList.add("auth-page-active");
    return () => document.body.classList.remove("auth-page-active");
  }, []);
  return <main className="auth-page">{children}</main>;
}

export function AuthLoading() {
  return (
    <AuthPage>
      <div className="auth-loading" role="status" aria-live="polite">
        <div className="auth-wordmark"><Wordmark /></div>
        <p>正在连接…</p>
      </div>
    </AuthPage>
  );
}

export function Auth({
  complete,
  expected,
}: {
  complete: (user: User) => void;
  expected?: User;
}) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState(expected?.username ?? "");
  const [password, setPassword] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const errorRef = useRef<HTMLDivElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const id = useId();
  const creating = mode === "register" && !expected;
  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);

  const form = (
    <form
      className="auth-form"
      aria-busy={busy}
      onSubmit={async (event) => {
        event.preventDefault();
        if (pending.current) return;
        pending.current = true;
        setBusy(true);
        setError("");
        try {
          const user = await request<User>(
            creating ? "/auth/register" : "/auth/login",
            {
              method: "POST",
              body: JSON.stringify(
                creating
                  ? { username, password, invite_code: inviteCode }
                  : { username, password },
              ),
            },
          );
          if (expected && user.id !== expected.id) {
            await request("/auth/logout", { method: "POST" });
            throw new Error("请登录原账户，当前编辑尚未保存。");
          }
          complete(user);
        } catch (cause) {
          setError(
            cause instanceof ApiError && cause.status === 0
              ? "网络连接中断，请检查连接后重试。"
              : (cause as Error).message,
          );
        } finally {
          pending.current = false;
          setBusy(false);
        }
      }}
    >
      {error && (
        <div className="auth-error" role="alert" tabIndex={-1} ref={errorRef}>
          {error}
        </div>
      )}
      <div className="auth-field">
        <label htmlFor={id + "-username"}>用户名</label>
        <input
          id={id + "-username"}
          name="username"
          autoFocus={!expected}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={64}
          pattern={creating ? "[A-Za-z0-9][A-Za-z0-9_.\\-]*" : undefined}
          title={
            creating ? "以字母或数字开头，可包含点、下划线或连字符" : undefined
          }
          aria-describedby={creating ? id + "-username-hint" : undefined}
          required
          disabled={busy}
          value={username}
          onChange={(event) => setUsername(event.target.value)}
        />
        {creating && (
          <small id={id + "-username-hint"}>
            1–64
            个字符，以字母或数字开头，可使用字母、数字、点、下划线或连字符。
          </small>
        )}
      </div>
      <div className="auth-field">
        <label htmlFor={id + "-password"}>密码</label>
        <div className="auth-password">
          <input
            id={id + "-password"}
            ref={passwordRef}
            name="password"
            type={showPassword ? "text" : "password"}
            autoComplete={creating ? "new-password" : "current-password"}
            minLength={6}
            maxLength={256}
            aria-describedby={creating ? id + "-password-hint" : undefined}
            required
            disabled={busy}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <button
            className="auth-password-toggle"
            type="button"
            aria-label={showPassword ? "隐藏密码" : "显示密码"}
            aria-pressed={showPassword}
            disabled={busy}
            onClick={() => setShowPassword((visible) => !visible)}
          >
            {showPassword ? "隐藏" : "显示"}
          </button>
        </div>
        {creating && (
          <small id={id + "-password-hint"}>密码长度为 6–256 个字符。</small>
        )}
      </div>
      {creating && (
        <div className="auth-field">
          <label htmlFor={id + "-invite-code"}>邀请码</label>
          <input
            id={id + "-invite-code"}
            name="invite_code"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            required
            disabled={busy}
            value={inviteCode}
            onChange={(event) => setInviteCode(event.target.value)}
          />
        </div>
      )}
      <button className="auth-primary" disabled={busy} type="submit">
        {busy
          ? creating
            ? "正在创建账户…"
            : "正在登录…"
          : expected
            ? "重新登录"
            : creating
              ? "创建账户"
              : "登录"}
      </button>
      {busy && (
        <span className="auth-progress" role="status">
          {creating ? "正在创建账户，请稍候。" : "正在登录，请稍候。"}
        </span>
      )}
      {!expected && (
        <div className="auth-mode">
          <span>{creating ? "已有账户？" : "还没有账户？"}</span>
          <button
            className="auth-mode-switch"
            type="button"
            disabled={busy}
            onClick={() => {
              setMode(creating ? "login" : "register");
              setPassword("");
              setInviteCode("");
              setError("");
              setShowPassword(false);
            }}
          >
            {creating ? "返回登录" : "创建账户"}
          </button>
        </div>
      )}
    </form>
  );

  if (expected)
    return (
      <Modal
        className="auth-dialog"
        title="重新登录以继续保存"
        initialFocusRef={passwordRef}
      >
        <div className="auth-reauth-content">
          <p className="auth-notice" role="status">
            会话已过期。请使用原账户重新登录，继续保存当前编辑。
          </p>
          {form}
        </div>
      </Modal>
    );

  return (
    <AuthPage>
      <section className="auth-card" aria-labelledby={id + "-heading"}>
        <div className="auth-imprint">
          <div className="auth-wordmark"><Wordmark /></div>
          <p>语言类型学研究工作台</p>
          <img src={fieldNotes} alt="" />
        </div>
        <div className="auth-account">
          <h1 id={id + "-heading"}>{creating ? "创建账户" : "登录账户"}</h1>
          {form}
        </div>
      </section>
    </AuthPage>
  );
}
