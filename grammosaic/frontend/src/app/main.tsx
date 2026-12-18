import { beginResearch, startRequest, type ResearchStart, type StagedFile } from "./researchStart";
import { BrowserDrafts, DraftContext, sessionValue } from "../shared/browserDrafts";
import { Modal } from "../shared/Modal";
import { LocalAccount } from "../shared/ActionHint";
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
  preview,
  logout,
}: {
  research: Research;
  data: WorkspaceData;
  original?: FindingOriginal;
  preview?: string;
  user: User;
  choose: (unsentMessage: boolean) => void;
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
        initialUpload={preview}
        choose={(unsentMessage) => guard(() => choose(unsentMessage))}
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
  const drafts = React.useMemo(() => user?.id ? new BrowserDrafts(user.id) : undefined, [user?.id]);
  const [confirmExit, setConfirmExit] = useState(false);
  useEffect(() => drafts?.connect(() => {
    setUser(undefined);
    setResearch(undefined);
    setData(undefined);
    setCreatePending(undefined);
    setPicker(null);
    setConfirmExit(false);
    setAuth(true);
  }), [drafts]);
  const [auth, setAuth] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [data, setData] = useState<WorkspaceData>();
  const [original, setOriginal] = useState<{ study: string; target: FindingOriginal }>();
  const [research, setResearch] = useState<Research>();
  const [items, setItems] = useState<ResearchSummary[]>([]);
  const [picker, setPicker] = useState<{ unsentMessage?: boolean } | null>(null);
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
  const choose = async (unsentMessage = false) => {
    try {
      setError("");
      setItems(await request<ResearchSummary[]>("/researches"));
      setPicker({ unsentMessage });
    } catch (e) {
      showReadError(e);
    }
  };
  const select = async (r: ResearchSummary) => {
    setError("");
    try {
      const current = await request<Research>("/researches/" + r.id);
      setResearch(current);
      setPreview(undefined);
      sessionValue("research:" + user!.id, current.id);
      setPicker(null);
    } catch (e) {
      showReadError(e);
    }
  };
  useEffect(() => {
    if (!user) return;
    const resume = drafts?.read<ResearchStart>("creating");
    setCreatePending(resume);
    const c = new AbortController();
    Promise.all([
      httpAdapter.load(c.signal),
      request<ResearchSummary[]>("/researches", { signal: c.signal }),
    ])
      .then(async ([d, list]) => {
        setData(d);
        setItems(list);
        const address = reportAddress();
        const previous = address?.study ?? sessionValue("research:" + user.id);
        if (resume?.create && !address) {
          setPicker({});
          return;
        }
        const found = list.find((r) => r.id === previous && r.available);
        if (found) {
          setPicker({});
          const current = await request<Research>("/researches/" + found.id, {
            signal: c.signal,
          });
          if (address) {
            const report = await reportApi.read(found.id, address.report, c.signal);
            setOriginal({study: found.id, target: reportOriginal(report, address.index)});
          }
          setResearch(current);
          setPicker(null);
        } else {
          setPicker({});
          if (address) setError("当前账户无法打开这份报告所属的研究。");
        }
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => c.abort();
  }, [user?.id]);
  const [createPending, setCreatePending] = useState<ResearchStart>();
  const [startStatus, setStartStatus] = useState("");
  const [preview, setPreview] = useState<{research: string; file:string}>();
  const enterCreated = (r: Research, showFile?: string) => {
    setCreatePending(undefined);
    drafts?.write("creating","",undefined);
    drafts?.write("interest","",undefined);
    setResearch(r);
    setPreview(showFile ? {research:r.id,file:showFile} : undefined);
    setPicker(null);
    sessionValue("research:" + user!.id, r.id);
  };
  const rememberStart = (plan: ResearchStart) => {
    drafts?.write("creating","",plan);
    drafts?.write("interest","",undefined);
    setCreatePending(plan);
  };
  const create = async (question: string, allowWeb: boolean, files: StagedFile[] = []) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (createPending && createPending.create.question !== question.trim())
        throw new Error("前一次创建结果尚未确认，请用原问题重试后再编辑。");
      const plan = createPending ?? startRequest(question, allowWeb, files);
      const r = await beginResearch(plan, rememberStart, setStartStatus);
      enterCreated(r, !question.trim() ? r.files?.[0]?.id : undefined);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setStartStatus("");
      setBusy(false);
    }
  };
  const remove = async (r: ResearchSummary) => {
    setError("");
    const operation_id = deletePending.current.get(r.id) ?? operationId();
    deletePending.current.set(r.id, operation_id);
    const finishRemoval = () => {
      deletePending.current.delete(r.id);
      drafts?.clear(r.id);
      if (createPending?.id === r.id) setCreatePending(undefined);
      setItems((current) => current.filter((item) => item.id !== r.id));
      if (research?.id === r.id) {
        setResearch(undefined);
        sessionValue("research:" + user!.id,null);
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
    drafts?.logout();
    setConfirmExit(false);
    setUser(undefined);
    setCreatePending(undefined);
    setPreview(undefined);
    setResearch(undefined);
    setData(undefined);
    setPicker(null);
    setAuth(true);
  };
  const completeAuth = (signedIn: User) => {
    setUser(signedIn);
    setAuth(false);
  };
  return (
    <DraftContext.Provider value={drafts}>
      {user && research && data ? (
        <LocalAccount.Provider value={user.id}>
        <Active
          key={`${user.id}:${research.id}:${research.version}:${research.view_version}`}
          research={research}
          original={original?.study === research.id ? original.target : undefined}
          preview={preview?.research === research.id ? preview.file : undefined}
          data={data}
          user={user}
          choose={(unsentMessage) => void choose(unsentMessage)}
          logout={async () => {
            if (drafts?.hasDrafts()) setConfirmExit(true);
            else await logout();
          }}
        />
        </LocalAccount.Provider>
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
          unsentMessage={picker.unsentMessage}
          select={select}
          create={create}
          remove={remove}
          error={error}
          clearError={() => setError("")}
          busy={busy}
          pendingQuestion={createPending?.create.question}
          pendingWebSearch={createPending?.create.web_search_enabled}
          plan={createPending}
          status={startStatus}
          onUpdatePlan={rememberStart}
          openStarted={async () => {
            if (!createPending?.id) return;
            const study = await request<Research>("/researches/" + createPending.id);
            setError("");
            enterCreated(study, study.files?.[0]?.id);
          }}
          webSearchAvailable={user.web_search_available}
          close={research ? () => setPicker(null) : undefined}
        />
      )}
      {confirmExit && <Modal title="退出这个账户？" close={() => setConfirmExit(false)}>
        <div className="draft-notice">
          <p>退出会清除这个账户在此浏览器各个窗口中保存的草稿。已交给助手的问题和已登记的材料仍在研究中。</p>
          <div><button type="button" onClick={() => setConfirmExit(false)}>继续使用</button>
            <button type="button" onClick={() => void logout().catch(e => {setConfirmExit(false); showReadError(e);})}>
              清除草稿并退出
            </button></div>
        </div>
      </Modal>}
    </DraftContext.Provider>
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
