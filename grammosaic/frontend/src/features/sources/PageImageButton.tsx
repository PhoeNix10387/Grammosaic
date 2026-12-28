import { useState } from "react";
import { createPortal } from "react-dom";
import { request } from "../../shared/api/client";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { PageImageSurface } from "./PageImageSurface";
import "./page-image.css";

export type PageSource = {
  kind: "upload" | "library" | "web" | "artifact";
  id: string;
  release?: string;
  artifact_name?: string;
};
type Selection = { page: number; region: number[] };
export type PageAccess = {
  source: PageSource;
  version: string;
  title: string;
  total_pages: number;
  revision: number;
  scope: "none" | "regions" | "document";
  regions: Selection[];
};
type Props = {
  research: string;
  source: PageSource;
  page?: number;
  region?: number[];
  version?: string;
  label?: string;
};

/** A stored evidence link identifies a physical page. Only inspect can report current access. */
export function ReferencedPage({
  research,
  image,
  inline,
}: {
  research: string;
  image: unknown;
  inline?: boolean;
}) {
  const item = image as Pick<
    PageAccess,
    "source" | "version" | "title" | "total_pages"
  > & {
    page: number;
    region?: number[] | null;
    permission_required?: boolean;
  };
  if (!item?.source?.id || !item.version || !Number.isInteger(item.page))
    return <span>原页定位信息不完整。</span>;
  const button = (
    <PageImageButton
      research={research}
      source={item.source}
      version={item.version}
      page={item.page}
      region={item.region ?? undefined}
      label="查看原页"
    />
  );
  if (inline) return button;
  return (
    <div>
      <span>
        {item.title}　文件第 {item.page} 页{item.region && "，已标出引用范围"}
      </span>{" "}
      {button}
      {item.permission_required && (
        <p className="evidence-note">
          当时尚未获准查看这处图像。打开原页后可以设置本研究的权限。
        </p>
      )}
    </div>
  );
}

export function PageImageButton(props: Props) {
  const { research, source, version, page, region } = props;
  return (
    <ImageControl
      key={JSON.stringify([research, source, version, page, region])}
      {...props}
    />
  );
}

function ImageControl({ label = "查看与授权", ...props }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className="text-button page-image-button"
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
      >
        {label}
      </button>
      {open &&
        createPortal(
          <ModalAssistantContext.Provider value={null}>
            <Modal
              title="查看原件与设置图像权限"
              layout="reading"
              className="page-image-dialog"
              close={() => setOpen(false)}
            >
              <InspectImage {...props} />
            </Modal>
          </ModalAssistantContext.Provider>,
          document.body,
        )}
    </>
  );
}

function InspectImage({ research, source, page = 1, region, version }: Props) {
  const url = "/researches/" + encodeURIComponent(research) + "/page-images/";
  const inspect = useObjectRead(url, (signal) =>
    request<PageAccess>(url + "inspect", {
      method: "POST",
      readOnly: true,
      signal,
      body: JSON.stringify({ source }),
    }),
  );
  const data = inspect.value;
  if (inspect.pending)
    return <ReadFeedback {...inspect} label="文件与图像权限" />;
  if (!data || (version && data.version !== version))
    return (
      <>
        {data ? (
          <p role="alert">这份文件的版本与引用时不同。请先核对来源。</p>
        ) : (
          <ReadFeedback {...inspect} label="文件与图像权限" />
        )}
        <WithdrawOnly url={url} source={source} version={version} />
      </>
    );
  if (
    !Number.isInteger(page) ||
    page < 1 ||
    page > data.total_pages ||
    (region &&
      (region.length !== 4 ||
        region.some((n) => !Number.isFinite(n) || n < 0 || n > 1) ||
        region[0] >= region[2] ||
        region[1] >= region[3]))
  )
    return <p role="alert">无法在这份文件中定位所引的页或区域。</p>;
  return (
    <AccessPanel
      initial={data}
      url={url}
      initialPage={page}
      initialRegion={region}
      reload={inspect.retry}
    />
  );
}

function PermissionError({
  error,
  reload,
}: {
  error: string;
  reload: () => void;
}) {
  return (
    <div role="alert">
      {error}{" "}
      <button type="button" className="text-button" onClick={reload}>
        重新核对权限
      </button>
    </div>
  );
}

/** A missing book or disabled web connection must not prevent withdrawal. */
function WithdrawOnly({
  url,
  source,
  version,
}: Pick<Props, "source" | "version"> & { url: string }) {
  const grant = useObjectRead(url, (signal) =>
    request<PageAccess | null>(url + "grant", {
      method: "POST",
      readOnly: true,
      signal,
      body: JSON.stringify({ source }),
    }),
  );
  const [withdrawn, setWithdrawn] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const prior = grant.value;
  async function revoke() {
    if (!prior || busy) return;
    setBusy(true);
    try {
      await request(url + "permission", {
        method: "POST",
        body: JSON.stringify({
          source,
          version: prior.version,
          revision: prior.revision,
          scope: "none",
          regions: [],
        }),
      });
      setWithdrawn(true);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (withdrawn)
    return (
      <p role="status">已收回图像权限，先前发送的内容仍保留在原会话中。</p>
    );
  if (error)
    return (
      <PermissionError
        error={error}
        reload={() => {
          setError("");
          grant.retry();
        }}
      />
    );
  if (grant.pending || grant.error)
    return <ReadFeedback {...grant} label="已授予的权限" />;
  if (
    !prior ||
    prior.scope === "none" ||
    (version && version !== prior.version)
  )
    return null;
  return (
    <div>
      仍可收回本研究对《{prior.title}》的图像权限。
      <button type="button" disabled={busy} onClick={() => void revoke()}>
        收回全部图像权限
      </button>
    </div>
  );
}

function AccessPanel({
  initial,
  url,
  initialPage,
  initialRegion,
  reload,
}: {
  initial: PageAccess;
  url: string;
  initialPage: number;
  initialRegion?: number[];
  reload: () => void;
}) {
  const [access, setAccess] = useState(initial);
  const [page, setPage] = useState(initialPage);
  const [region, setRegion] = useState(initialRegion);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const {
    scope,
    regions,
    source,
    version,
    revision,
    total_pages: total,
  } = access;
  const restricted = scope === "regions";
  const current =
    scope === "document"
      ? "已允许查看整份文件"
      : restricted
        ? "已允许查看 " + regions.length + " 处"
        : "未允许助手查看图像";
  const selected = region && { page, region };
  const already =
    selected &&
    regions.some(
      (r) => r.page === page && r.region.every((n, i) => n === region[i]),
    );
  function go(next: number, box?: number[]) {
    if (!Number.isInteger(next) || next < 1 || next > total) return;
    if (next !== page) setReady(false);
    setPage(next);
    setRegion(box);
  }
  async function save(scope: PageAccess["scope"], regions: Selection[] = []) {
    if (busy || error) return;
    setBusy(true);
    try {
      const next = await request<PageAccess>(url + "permission", {
        method: "POST",
        body: JSON.stringify({ source, version, revision, scope, regions }),
      });
      setAccess(next);
      setRegion(undefined);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="page-image-review">
      <div className="page-image-layout">
        <PageImageSurface
          key={page}
          url={url}
          access={access}
          page={page}
          go={go}
          disabled={busy}
          ready={ready}
          setReady={setReady}
          region={region}
          select={setRegion}
        />
        <aside aria-label="图像权限">
          <strong>{access.title}</strong>
          <p role="status">{busy ? "正在保存…" : current}</p>
          {restricted && (
            <details>
              <summary>核对已允许的区域</summary>
              <ol>
                {regions.map((r, i) => (
                  <li key={i}>
                    <button
                      className="text-button"
                      type="button"
                      disabled={busy}
                      onClick={() => go(r.page, r.region)}
                    >
                      第 {r.page} 页，第 {i + 1} 处
                    </button>
                    <button
                      className="text-button"
                      type="button"
                      disabled={busy || !!error}
                      aria-label={`收回第 ${i + 1} 处`}
                      onClick={() =>
                        void save(
                          regions.length === 1 ? "none" : "regions",
                          regions.filter((_, n) => n !== i),
                        )
                      }
                    >
                      收回
                    </button>
                  </li>
                ))}
              </ol>
            </details>
          )}
          <div className="page-image-help">
            在原页上拖动框选。查看原件不会把图像发给助手。
            {restricted && "绿色虚线内已获授权。"}
            {scope !== "none" &&
              selected &&
              !(already && regions.length === 1) &&
              "只允许选区会取代原范围。"}
          </div>
          <fieldset disabled={busy || !!error}>
            <legend className="sr-only">设置本研究的图像权限</legend>
            <button
              type="button"
              disabled={
                !ready || !selected || !!(already && regions.length === 1)
              }
              onClick={() => selected && void save("regions", [selected])}
            >
              只允许助手看选区
            </button>
            {restricted && (
              <button
                type="button"
                disabled={!ready || !selected || already}
                onClick={() =>
                  selected && void save("regions", [...regions, selected])
                }
              >
                保留原范围并加入选区
              </button>
            )}
            <button
              type="button"
              disabled={!ready || scope === "document"}
              onClick={() => void save("document")}
            >
              允许本研究查看整份文件
            </button>
            {scope !== "none" && (
              <button
                type="button"
                className="text-button"
                onClick={() => void save("none")}
              >
                收回全部图像权限
              </button>
            )}
          </fieldset>
          {error && <PermissionError error={error} reload={reload} />}
          <small>
            {source.kind === "upload" &&
              "允许整份文件后，助手还可在本研究的代码工作区处理原件。"}
            收回权限会停止后续发图。已发送的内容仍留在原会话中，文字读取权限不变。
          </small>
        </aside>
      </div>
    </section>
  );
}
