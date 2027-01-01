import { beginResearch, firstUpload, startRequest, type ResearchStart, type StagedFile } from "./researchStart";
import { BrowserDrafts, DraftContext, sessionValue } from "../shared/browserDrafts";
import { Modal } from "../shared/Modal";
import { LocalAccount } from "../shared/ActionHint";
import { SessionPaused } from "../shared/session";
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ApiError, request, operationId } from "../shared/api/client";
import type { Research, ResearchSummary, User } from "../shared/api/client";
import { httpAdapter } from "../shared/data";
import type { WorkspaceData } from "../shared/data";
import { startReading } from "./readingTrail";
import { reportApi } from "../shared/api/report";
import { reportAddress, reportOriginal } from "../features/report/reportOriginals";
import type { FindingOriginal } from "../features/research-history/ResearchHistoryView";
import { Auth, AuthLoading } from "./Auth";
import { useStudy } from "../shared/study";
import { readSignal } from "../shared/useObjectRead";
import { ResearchPicker as Picker } from "./ResearchPicker";
import "../style.css";

// Reuse an already loaded editor without suspending the first render. Only
// component code is shared across sessions. Never cache a study or user here.
let preparedWorkspace: typeof import("./Workspace").Workspace | undefined;
function prepareWorkspace() {
  if (preparedWorkspace) return;
  void import("./Workspace").then(
    (module) => { preparedWorkspace = module.Workspace; },
    () => { /* Let the foreground load handle failure without losing a draft. */ },
  );
}

const LazyWorkspace = React.lazy(async () => {
  try {
    return { default: (await import("./Workspace")).Workspace };
  } catch {
    throw new Error("工作台暂时无法打开，请检查连接后重新载入。");
  }
});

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
  choose: (unsentMessage: boolean) => Promise<void>;
  logout: () => Promise<void>;
}) {
  const [Workspace] = useState(() => preparedWorkspace ?? LazyWorkspace);
  const book = React.useContext(DraftContext);
  const [start] = useState(() => startReading(research,book,!!original||!!preview));
  const study = useStudy({...research, view:start.view, processing_drafts:start.editors});
  const [error, setError] = useState("");
  const [switching, setSwitching] = useState(false);
  const guard = (fn: () => Promise<void>) => {
    if (switching) return;
    setSwitching(true);
    setError("");
    void study.processing.flush()
      .then(() => study.flush())
      .then(() => { if (!book?.signedOut) return fn(); })
      .catch((e) => {
        if (!study.processing.failures.some(({error}) => error === e)) setError(e.message);
      })
      .finally(() => setSwitching(false));
  };
  return (
    <>
      {error && (
        <div className="save-warning" role="alert">
          未保存，仍保留在当前研究：{error}
          <button onClick={() => setError("")}>关闭</button>
        </div>
      )}
      <React.Suspense fallback={<div className="loading" role="status">正在打开工作台…</div>}>
        <Workspace
          switching={switching}
          start={start}
          study={study}
          data={data}
          username={user.username}
          webSearchAvailable={user.web_search_available}
          initialOriginal={original}
          initialUpload={preview}
          choose={(unsentMessage) => guard(() => choose(unsentMessage))}
          logout={() => guard(logout)}
        />
      </React.Suspense>
    </>
  );
}
function EmptyWorkbench({ open }: { open: () => void }) {
  return (
    <div className="app-shell">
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
  const [auth, setAuth] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [data, setData] = useState<WorkspaceData>();
  const [catalogError, setCatalogError] = useState("");
  const [catalogAttempt, retryCatalog] = React.useReducer((n: number) => n + 1, 0);
  const [original, setOriginal] = useState<{ study: string; target: FindingOriginal }>();
  const [research, setResearch] = useState<Research>();
  const [items, setItems] = useState<ResearchSummary[]>([]);
  const [picker, setPicker] = useState<{ unsentMessage?: boolean; removed?: boolean } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const deletePending = React.useRef(new Map<string, string>());
  const pendingRead = React.useRef<AbortController | undefined>(undefined);
  const restoring = React.useRef<string | undefined>(undefined);
  const [createPending, setCreatePending] = useState<ResearchStart>();
  const [startStatus, setStartStatus] = useState("");
  const [preview, setPreview] = useState<{research: string; file:string}>();
  const leaveAccount = () => {
    if (reportAddress())
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    pendingRead.current?.abort();
    deletePending.current.clear();
    setUser(undefined);
    setResearch(undefined);
    setItems([]);
    setBusy(false);
    setStartStatus("");
    setError("");
    setPreview(undefined);
    setOriginal(undefined);
    setData(undefined);
    setCatalogError("");
    setCreatePending(undefined);
    setPicker(null);
    setConfirmExit(false);
    setAuth(true);
  };
  useEffect(() => drafts?.connect(leaveAccount, (id) => {
    const local = deletePending.current.delete(id);
    setCreatePending((plan) => plan?.id === id ? undefined : plan);
    setPreview((file) => file?.research === id ? undefined : file);
    setOriginal((entry) => entry?.study === id ? undefined : entry);
    setItems((list) => list.filter((row) => row.id !== id));
    if (reportAddress()?.study === id)
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    if (restoring.current === id) pendingRead.current?.abort();
    if (research?.id === id || restoring.current === id) {
      setResearch(undefined);
      setPicker({ removed: !local });
      setError("");
    }
  }), [drafts, research?.id]);

  const readDirectory = async (signal?: AbortSignal) => {
    const known = drafts?.savedResearches();
    const rows = await request<ResearchSummary[]>("/researches", signal ? { signal } : undefined);
    if (!signal?.aborted && drafts && known) {
      // A full directory includes unreadable studies. Do not infer deletion from a
      // failed request, a missing child object, or a filtered list in the picker.
      const listed = new Set(rows.map(({ id }) => id));
      for (const id of known) if (!listed.has(id)) drafts.removeResearch(id);
    }
    return rows.filter(({ id }) => !drafts?.wasDeleted(id));
  };
  const beginRead = () => {
    restoring.current = undefined;
    pendingRead.current?.abort();
    pendingRead.current = new AbortController();
    return pendingRead.current.signal;
  };
  useEffect(() => () => pendingRead.current?.abort(), [user?.id]);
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
    const expired = () => {
      pendingRead.current?.abort();
      setAuth(true);
    };
    window.addEventListener("session-expired", expired);
    return () => window.removeEventListener("session-expired", expired);
  }, []);
  const choose = async (unsentMessage = false) => {
    const signal = beginRead();
    try {
      setError("");
      const list = await readDirectory(signal);
      if (signal.aborted) return;
      setItems(list.filter(({ id }) => !drafts?.wasDeleted(id)));
      setPicker({ unsentMessage });
    } catch (e) {
      if (!signal.aborted) showReadError(e);
    }
  };
  const failedOpen = async (id: string, cause: unknown, signal: AbortSignal) => {
    if (signal.aborted) return;
    if (cause instanceof ApiError && (cause.status === 404 || cause.code === "research_unreadable")) {
      // A restore, deletion or change can land between the list and the GET.
      // Only a confirmed problem with this saved study should disable its row.
      setItems((rows) => cause.status === 404
        ? rows.filter((r) => r.id !== id)
        : rows.map((r) => r.id === id
            ? { ...r, available: false, unavailable_reason: cause.message }
            : r));
      try {
        const fresh = await readDirectory(signal);
        if (!signal.aborted) setItems(fresh);
      } catch {
        // Keep the direct response. A failed refresh says nothing about other studies.
      }
    }
    if (!signal.aborted) showReadError(cause);
  };
  const enterResearch = (current: Research, showFile?: string) => {
    // An explicit choice supersedes the report link only once opening succeeds.
    if (reportAddress())
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    setResearch(current);
    setOriginal(undefined);
    setPreview(showFile ? { research: current.id, file: showFile } : undefined);
    sessionValue("research:" + user!.id, current.id);
    setPicker(null);
  };
  const select = async (r: ResearchSummary) => {
    const signal = beginRead();
    setError("");
    try {
      const current = await request<Research>("/researches/" + r.id, { signal });
      if (signal.aborted || drafts?.wasDeleted(r.id)) return;
      enterResearch(current);
    } catch (e) {
      await failedOpen(r.id, e, signal);
    }
  };
  useEffect(() => {
    if (!user || research) return;
    const resume = drafts?.read<ResearchStart>("creating");
    setCreatePending(resume);
    const signal = beginRead();
    readDirectory(signal)
      .then(async (list) => {
        if (signal.aborted) return;
        setItems(list.filter(({ id }) => !drafts?.wasDeleted(id)));
        const address = reportAddress();
        const previous = address?.study ?? sessionValue("research:" + user.id);
        if (resume?.create && !address) {
          setPicker({});
          return;
        }
        const found = list.find((r) => r.id === previous && !drafts?.wasDeleted(r.id));
        if (found?.available === true) {
          prepareWorkspace();
          restoring.current = found.id;
          let current: Research;
          try {
            current = await request<Research>("/researches/" + found.id, { signal });
          } catch (e) {
            if (signal.aborted) return;
            setPicker({});
            await failedOpen(found.id, e, signal);
            return;
          }
          if (signal.aborted) return;
          if (address) {
            try {
              const report = await reportApi.read(found.id, address.report, signal);
              if (signal.aborted) return;
              setOriginal({study: found.id, target: reportOriginal(report, address.index)});
            } catch (e) {
              if (signal.aborted) return;
              setPicker({});
              showReadError(e);
              return;
            }
          }
          setResearch(current);
          setPicker(null);
        } else {
          setPicker({});
          if (address) setError(found?.unavailable_reason ?? "当前账户无法打开这份报告所属的研究。");
        }
      })
      .catch((e) => {
        if (signal.aborted) return;
        showReadError(e);
      })
      .finally(() => {
        if (pendingRead.current?.signal === signal) restoring.current = undefined;
      });
  }, [user]);
  // The picker needs only directory summaries. Keep the catalog request alive
  // across opening, switching and submitting, but never across logins.
  useEffect(() => {
    if (!user || data || auth) return;
    const controller = new AbortController();
    setCatalogError("");
    httpAdapter.load(readSignal(controller))
      .then((result) => {
        if (!controller.signal.aborted) setData(result);
      })
      .catch((cause) => {
        if (!controller.signal.aborted)
          setCatalogError(cause instanceof Error ? cause.message : "变量目录加载失败。");
      });
    return () => controller.abort();
  }, [user, auth, data, catalogAttempt]);
  useEffect(() => {
    if (picker && user && !auth) prepareWorkspace();
  }, [picker, user, auth]);
  const enterCreated = (r: Research, showFile?: string) => {
    if (drafts?.signedOut) return;
    setCreatePending(undefined);
    drafts?.write("creating","",undefined);
    if (drafts?.wasDeleted(r.id)) return;
    drafts?.write("interest","",undefined);
    enterResearch(r, showFile);
  };
  const rememberStart = (plan: ResearchStart) => {
    if (drafts?.signedOut || (plan.id && drafts?.wasDeleted(plan.id))) return;
    drafts?.write("creating","",plan);
    drafts?.write("interest","",undefined);
    setCreatePending(plan);
  };
  const create = async (question: string, allowWeb: boolean, files: StagedFile[] = []) => {
    if (busy || drafts?.signedOut) return;
    setBusy(true);
    setError("");
    try {
      if (createPending && (createPending.retry?.question.trim() ?? createPending.create.question) !== question.trim())
        throw new Error("前一次创建结果尚未确认，请用原问题重试后再编辑。");
      const plan = createPending ?? startRequest(question, allowWeb, files);
      const r = await beginResearch(plan, rememberStart, setStartStatus, drafts?.untilLogout);
      enterCreated(r, !question.trim() ? firstUpload(r, plan) : undefined);
    } catch (e) {
      if (drafts?.signedOut) return;
      if (e instanceof ApiError && e.code === "research_deleted") {
        setCreatePending(undefined);
        drafts?.write("creating", "", undefined);
      }
      setError((e as Error).message);
    } finally {
      if (!drafts?.signedOut) {
        setStartStatus("");
        setBusy(false);
      }
    }
  };
  const remove = async (r: ResearchSummary) => {
    setError("");
    const operation_id = deletePending.current.get(r.id) ?? operationId();
    deletePending.current.set(r.id, operation_id);
    const finishRemoval = () => {
      drafts?.removeResearch(r.id);
    };
    try {
      await request(`/researches/${r.id}`, {
        method: "DELETE",
        body: JSON.stringify({ operation_id, expected_version: r.version }),
      });
      finishRemoval();
    } catch (e) {
      if (drafts?.signedOut) return;
      if (drafts?.wasDeleted(r.id) || (e instanceof ApiError && e.status === 404 && e.code === "not_found")) {
        finishRemoval();
        return;
      } else if (e instanceof ApiError && e.status === 0) {
        let message =
          "无法确认删除结果，研究列表已保留。请恢复连接后重试确认。";
        // A timed out DELETE may still commit; only repeat bounded, read-only checks.
        for (let attempt = 0; attempt < 4; attempt++) {
          if (attempt > 0)
            await new Promise((resolve) => window.setTimeout(resolve, 2000));
          if (drafts?.signedOut) return;
          try {
            const current = await request<ResearchSummary[]>("/researches", {
              signal: AbortSignal.timeout(3000),
            });
            if (drafts?.signedOut) return;
            if (!current.some((item) => item.id === r.id)) {
              finishRemoval();
              return;
            }
            message =
              "删除结果仍待确认，研究暂时保留在列表中。请稍后重试确认。";
          } catch (readError) {
            if (drafts?.signedOut) return;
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
        if (e.code === "research_busy") {
          setError(e.message);
          throw e;
        }
        try {
          const latest = await readDirectory();
          if (!drafts?.signedOut) setItems(latest);
        } catch {
          /* Keep the current list. */
        }
        if (drafts?.signedOut) return;
        setError("研究已被修改。请取消删除、检查刷新后的研究，再重新确认。");
      } else {
        setError((e as Error).message);
      }
      throw e;
    }
  };
  const logout = async () => {
    await request("/auth/logout", { method: "POST" });
    if (drafts?.signedOut) return;
    drafts?.logout();
    leaveAccount();
  };
  const completeAuth = (signedIn: User) => {
    setUser(signedIn);
    setAuth(false);
  };
  return (
    <DraftContext.Provider value={drafts}>
      {user && research && data ? (
        <LocalAccount.Provider value={user.id}>
          <SessionPaused.Provider value={auth}>
            <Active
              key={`${user.id}:${research.id}:${research.version}:${research.view_version}`}
              research={research}
              original={original?.study === research.id ? original.target : undefined}
              preview={preview?.research === research.id ? preview.file : undefined}
              data={data}
              user={user}
              choose={choose}
              logout={async () => {
                if (drafts?.hasDrafts()) setConfirmExit(true);
                else await logout();
              }}
            />
          </SessionPaused.Provider>
        </LocalAccount.Provider>
      ) : user && research ? (
        <div className="loading" role={catalogError ? "alert" : "status"}>
          {catalogError ? <>
            研究已保存，变量目录未能载入。{catalogError}
            <button type="button" onClick={retryCatalog}>重试加载</button>
            <button type="button" onClick={() => void choose()}>我的研究</button>
          </> : "正在打开工作台…"}
        </div>
      ) : user ? (
        <EmptyWorkbench open={() => void choose()} />
      ) : auth && loaded ? (
        <Auth complete={completeAuth} />
      ) : (
        <AuthLoading />
      )}
      {error && !picker && (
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
          removedElsewhere={picker.removed}
          select={select}
          create={create}
          remove={remove}
          error={error}
          clearError={() => setError("")}
          busy={busy}
          pendingQuestion={createPending?.retry?.question ?? createPending?.create.question}
          pendingWebSearch={createPending?.create.web_search_enabled}
          plan={createPending}
          status={startStatus}
          onUpdatePlan={rememberStart}
          openStarted={async () => {
            if (!createPending?.id) return;
            const signal = beginRead();
            const study = await request<Research>("/researches/" + createPending.id, { signal });
            if (signal.aborted || drafts?.signedOut) return;
            setError("");
            enterCreated(study, firstUpload(study, createPending));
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
// Vite can re-evaluate the entry when a shared component is refreshed.
// Keep a single workbench and its drafts in the document.
const hotData = import.meta.hot?.data;
const root = (hotData?.root as ReturnType<typeof createRoot> | undefined)
  ?? createRoot(document.getElementById("root")!);
if (hotData) hotData.root = root;
root.render(
  <React.StrictMode>
    <Boundary>
      <App />
    </Boundary>
  </React.StrictMode>,
);
