import { Icon } from "../shared/Icon";
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ApiError, request, operationId } from "../shared/api/client";
import type { Research, ResearchSummary, User } from "../shared/api/client";
import { httpAdapter } from "../shared/data";
import type { WorkspaceData } from "../shared/data";
import { Workspace } from "./Workspace";
import { reportApi } from "../shared/api/report";
import { reportAddress, reportOriginal } from "../features/report/reportOriginals";
import type { FindingOriginal } from "../features/research-history/ResearchHistoryView";
import { Auth, AuthLoading } from "./Auth";
import { useStudy } from "../shared/study";
import { ResearchPicker as Picker } from "./ResearchPicker";
import "../style.css";
function Active({
  research,
  data,
  user,
  choose,
  original,
  logout,
}: {
  research: Research;
  data: WorkspaceData;
  original?: FindingOriginal;
  user: User;
  choose: () => void;
  logout: () => Promise<void>;
}) {
  const study = useStudy(research);
  const [error, setError] = useState("");
  const guard = (fn: () => unknown) => {
    setError("");
    void study
      .flush()
      .then(fn)
      .catch((e) => setError(e.message));
  };
  return (
    <>
      {error && (
        <div className="save-warning" role="alert">
          未保存，仍保留在当前研究：{error}
          <button onClick={() => setError("")}>关闭</button>
        </div>
      )}
      <Workspace
        study={study}
        data={data}
        username={user.username}
        webSearchAvailable={user.web_search_available}
        initialOriginal={original}
        choose={() => guard(choose)}
        logout={() => guard(logout)}
      />
    </>
  );
}
function EmptyWorkbench({ open }: { open: () => void }) {
  return (
    <div className="app-shell initial-workbench">
      <aside className="workspace-sidebar" aria-label="工作台导航">
        <button
          className="sidebar-button"
          aria-label="我的研究／新研究"
          title="我的研究／新研究"
          aria-haspopup="dialog"
          onClick={open}
        >
          <Icon name="folder" size={22} />
        </button>
      </aside>
      <main className="workspace-empty">
        <button className="primary" onClick={open}>
          打开或新建研究
        </button>
      </main>
    </div>
  );
}
export function App() {
  const [user, setUser] = useState<User>();
  const [auth, setAuth] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [data, setData] = useState<WorkspaceData>();
  const [original, setOriginal] = useState<{ study: string; target: FindingOriginal }>();
  const [research, setResearch] = useState<Research>();
  const [items, setItems] = useState<ResearchSummary[]>([]);
  const [picker, setPicker] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const deletePending = React.useRef(new Map<string, string>());
  // The authentication dialog handles a rejected read. Keep an unresolved
  // write or a save conflict visible independently of signing back in.
  const showReadError = (cause: unknown) => {
    if (cause instanceof ApiError && cause.status === 401) return;
    if (cause instanceof Error && cause.name === "AbortError") return;
    setError(cause instanceof Error ? cause.message : "暂时无法读取研究。");
  };
  useEffect(() => {
    request<User>("/auth/me")
      .then(setUser)
      .catch(() => setAuth(true))
      .finally(() => setLoaded(true));
    const expired = () => setAuth(true);
    window.addEventListener("session-expired", expired);
    return () => window.removeEventListener("session-expired", expired);
  }, []);
  const choose = async () => {
    try {
      setError("");
      setItems(await request<ResearchSummary[]>("/researches"));
      setPicker(true);
    } catch (e) {
      showReadError(e);
    }
  };
  const select = async (r: ResearchSummary) => {
    setError("");
    try {
      const current = await request<Research>("/researches/" + r.id);
      setResearch(current);
      sessionStorage.setItem("research:" + user!.id, current.id);
      setPicker(false);
    } catch (e) {
      showReadError(e);
    }
  };
  useEffect(() => {
    if (!user) return;
    const c = new AbortController();
    Promise.all([
      httpAdapter.load(c.signal),
      request<ResearchSummary[]>("/researches", { signal: c.signal }),
    ])
      .then(async ([d, list]) => {
        setData(d);
        setItems(list);
        const address = reportAddress();
        const previous = address?.study ?? sessionStorage.getItem("research:" + user.id);
        const found = list.find((r) => r.id === previous && r.available);
        if (found) {
          setPicker(true);
          const current = await request<Research>("/researches/" + found.id, {
            signal: c.signal,
          });
          if (address) {
            const report = await reportApi.read(found.id, address.report, c.signal);
            setOriginal({study: found.id, target: reportOriginal(report, address.index)});
          }
          setResearch(current);
          setPicker(false);
        } else {
          setPicker(true);
          if (address) setError("当前账户无法打开这份报告所属的研究。");
        }
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => c.abort();
  }, [user?.id]);
  const createPending = React.useRef<{
    operation_id: string;
    question: string;
    web_search_enabled: boolean;
    start_discussion: boolean;
  } | null>(null);
  const create = async (question: string, allowWeb: boolean) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (
        createPending.current &&
        createPending.current.question !== question.trim()
      )
        throw new Error("前一次创建结果尚未确认，请用原问题重试后再编辑。");
      if (!createPending.current)
        createPending.current = {
          operation_id: operationId(),
          question: question.trim(),
          web_search_enabled: allowWeb,
          start_discussion: true,
        };
      const r = await request<Research>("/researches", {
        method: "POST",
        body: JSON.stringify(createPending.current),
      });
      createPending.current = null;
      setResearch(r);
      sessionStorage.setItem("research:" + user!.id, r.id);
      setPicker(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const remove = async (r: ResearchSummary) => {
    setError("");
    const operation_id = deletePending.current.get(r.id) ?? operationId();
    deletePending.current.set(r.id, operation_id);
    const finishRemoval = () => {
      deletePending.current.delete(r.id);
      setItems((current) => current.filter((item) => item.id !== r.id));
      if (research?.id === r.id) {
        setResearch(undefined);
        sessionStorage.removeItem("research:" + user!.id);
      }
    };
    try {
      await request(`/researches/${r.id}`, {
        method: "DELETE",
        body: JSON.stringify({ operation_id, expected_version: r.version }),
      });
      finishRemoval();
    } catch (e) {
      if (e instanceof ApiError && e.status === 0) {
        let message =
          "无法确认删除结果，研究列表已保留。请恢复连接后重试确认。";
        // A timed out DELETE may still commit; only repeat bounded, read-only checks.
        for (let attempt = 0; attempt < 4; attempt++) {
          if (attempt > 0)
            await new Promise((resolve) => window.setTimeout(resolve, 2000));
          try {
            const current = await request<ResearchSummary[]>("/researches", {
              signal: AbortSignal.timeout(3000),
            });
            if (!current.some((item) => item.id === r.id)) {
              finishRemoval();
              return;
            }
            message =
              "删除结果仍待确认，研究暂时保留在列表中。请稍后重试确认。";
          } catch (readError) {
            if (readError instanceof ApiError && readError.status !== 0) {
              setError(readError.message);
              throw readError;
            }
            message =
              "无法确认删除结果，研究列表已保留。请恢复连接后重试确认。";
          }
        }
        setError(message);
        throw new Error(message);
      } else if (e instanceof ApiError && e.status === 409) {
        deletePending.current.delete(r.id);
        try {
          setItems(await request<ResearchSummary[]>("/researches"));
        } catch {
          /* Keep the current list. */
        }
        setError("研究已被修改。请取消删除、检查刷新后的研究，再重新确认。");
      } else {
        setError((e as Error).message);
      }
      throw e;
    }
  };
  const logout = async () => {
    await request("/auth/logout", { method: "POST" });
    setUser(undefined);
    setResearch(undefined);
    setData(undefined);
    setPicker(false);
    setAuth(true);
  };
  const completeAuth = (signedIn: User) => {
    setUser(signedIn);
    setAuth(false);
  };
  return (
    <>
      {user && research && data ? (
        <Active
          key={`${user.id}:${research.id}:${research.version}:${research.view_version}`}
          research={research}
          original={original?.study === research.id ? original.target : undefined}
          data={data}
          user={user}
          choose={() => void choose()}
          logout={logout}
        />
      ) : user ? (
        <EmptyWorkbench open={() => void choose()} />
      ) : auth && loaded ? (
        <Auth complete={completeAuth} />
      ) : (
        <AuthLoading />
      )}
      {error && (
        <div className="save-warning" role="alert">
          {error}
          <button onClick={() => setError("")}>关闭</button>
        </div>
      )}
      {auth && loaded && user && (
        <Auth expected={user} complete={completeAuth} />
      )}
      {picker && user && !auth && (
        <Picker
          items={items}
          currentId={research?.id}
          select={select}
          create={create}
          remove={remove}
          error={error}
          clearError={() => setError("")}
          busy={busy}
          pendingQuestion={createPending.current?.question}
          pendingWebSearch={createPending.current?.web_search_enabled}
          webSearchAvailable={user.web_search_available}
          close={research ? () => setPicker(false) : undefined}
        />
      )}
    </>
  );
}
class Boundary extends React.Component<
  { children: React.ReactNode },
  { error: string }
> {
  state = { error: "" };
  static getDerivedStateFromError(error: Error) {
    return { error: error.message };
  }
  render() {
    return this.state.error ? (
      <div className="loading" role="alert">
        {this.state.error}
        <button onClick={() => location.reload()}>重新载入</button>
      </div>
    ) : (
      this.props.children
    );
  }
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Boundary>
      <App />
    </Boundary>
  </React.StrictMode>,
);
