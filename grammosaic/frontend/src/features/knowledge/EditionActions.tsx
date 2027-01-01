import { useState, type FormEvent } from "react";
import { operationId, request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import {
  base,
  changed,
  kept,
  type Edition,
  type S,
  type Summary,
  type Target,
} from "./editions";
import { CompareEditions } from "./CompareEditions";

type Props = {
  research: string;
  entry: Edition;
  select: (target: Target) => void;
  viewPersonal?: (s: Summary | null) => void;
};
type Action =
  | "edit"
  | "retain"
  | "copy"
  | "withdraw"
  | "history"
  | "compare"
  | "export";
const labels = {
  export: "导出",
  compare: "比较",
  edit: "修订笔记",
  retain: "留给今后研究",
  copy: "另存到本研究",
  withdraw: "撤回此版",
  history: "查看版本",
};

function History({ entry, research, select, viewPersonal }: Props) {
  const [offset, setOffset] = useState(0);
  const result = useObjectRead(research + entry.id + offset, (signal) =>
    request<S["ReadingPage"]>(base(research) + "/find", {
      method: "POST",
      readOnly: true,
      signal,
      body: JSON.stringify({
        series: entry.series,
        collection: entry.collection,
        offset,
      }),
    }),
  );
  const page = result.value;
  return (
    <div className="knowledge-entry">
      <ReadFeedback label="其他版本" {...result} />
      {page?.items.map((x) => (
        <button
          type="button"
          key={x.id}
          className="knowledge-item"
          disabled={entry.id === x.id}
          onClick={() => (x.target ? select(x.target) : viewPersonal?.(x))}
        >
          <small>
            版本 {x.revision}　{x.created_at.slice(0, 10)}
            {x.id === entry.id ? "　当前查看" : ""}
          </small>
          <span>{x.title}</span>
        </button>
      ))}
      {offset > 0 && (
        <button
          type="button"
          className="text-button"
          onClick={() => setOffset(offset - 20)}
        >
          上一页
        </button>
      )}
      {page?.next_offset != null && (
        <button
          type="button"
          className="text-button"
          onClick={() => setOffset(page.next_offset!)}
        >
          下一页
        </button>
      )}
    </div>
  );
}

function Edit({ entry }: { entry: Edition }) {
  return (
    <>
      <label>
        名称
        <input required name="title" defaultValue={entry.title} />
      </label>
      <label>
        解读或判据
        <textarea
          required
          name="statement"
          rows={4}
          defaultValue={entry.statement}
        />
      </label>
      <label>
        适用范围
        <input name="scope" defaultValue={entry.scope ?? ""} />
      </label>
      <label>
        未确定之处
        <input name="unresolved" defaultValue={entry.unresolved ?? ""} />
      </label>
      {!!entry.relations?.length && (
        <label>
          <input name="keep_relations" type="checkbox" />
          新版沿用这 {entry.relations.length} 条出处关系及理由
        </label>
      )}
      <small>另存一个新版本。原来的研究和引用仍指向原版。</small>
    </>
  );
}

function selectedFiles(f: FormData) {
  return {
    scripts: f.has("scripts"),
    parameters: f.has("parameters"),
    input_files: f.getAll("inputs").map(String),
  };
}

function IncludedData({ entry, include, selected }: {
  entry: Edition;
  include: string;
  selected?: ReturnType<typeof selectedFiles>;
}) {
  if (include === "locations") return null;
  const contents = [];
  const recipe = entry.table?.recipe;
  const count = entry.sources.filter(s => s.excerpt != null).length;
  if (entry.table)
    contents.push(`完整编码表（${entry.table.rows} 行）` + (entry.table.linked_inputs?.length ? "及来源行对应表" : ""));
  if (include === "excerpts" && count) contents.push(`本版全部 ${count} 处原文或单元格内容`);
  // A personal edition is copied in full. Retention and download use the active checkboxes.
  if (recipe) {
    if (selected?.scripts ?? recipe.scripts_available)
      contents.push("脚本 " + Object.keys(recipe.scripts).join("、"));
    if (selected?.parameters ?? recipe.parameters_available)
      contents.push("运行参数与内嵌数据");
    const files = selected?.input_files ?? recipe.inputs.filter(i => i.available).map(i => i.name);
    if (files.length) contents.push("整份输入文件 " + files.join("、"));
  }
  return contents.length ? (
    <p className="knowledge-included-data" aria-live="polite">包含{contents.join("、")}。</p>
  ) : null;
}

function Keep({ entry, download }: { entry: Edition; download?: boolean }) {
  const excerpt = entry.sources.some((s) => s.excerpt != null);
  const recipe = entry.table?.recipe;
  const restricted = entry.retention === "locations";
  const [include, setInclude] = useState(restricted ? "locations" : "note");
  const [files, setFiles] = useState(() => selectedFiles(new FormData()));
  return (
    <>
      <small>
        {download
          ? "下载到本机。请核对来源许可，导出的文件不会随撤回而删除。"
          : "在你的其他研究中也能查到，删除本研究后仍保留。不会带上聊天或未选的原件。"}
      </small>
      <label>
        {download ? "导出内容" : "保留内容"}
        <select
          name="include"
          value={include}
          onChange={(e) => {
            setInclude(e.target.value);
            if (e.target.value === "locations") setFiles(selectedFiles(new FormData()));
          }}
        >
          {entry.sources.length > 0 && (
            <option value="locations">{kept.locations}</option>
          )}
          {!restricted && (
            <option value="note">
              {entry.kind === "coding" ? "编码结果和判据" : kept.note}
            </option>
          )}
          {excerpt && <option value="excerpts">{kept.excerpts}</option>}
        </select>
      </label>
      {recipe && include !== "locations" && (
        <details onChange={(event) => {
          setFiles(selectedFiles(new FormData(event.currentTarget.closest("form")!)));
        }}>
          <summary>另存复算资料（可选）</summary>
          <small>只选有权留存的资料。脚本与参数也可能包含原始数据。</small>
          {recipe.scripts_available && (
            <label>
              <input type="checkbox" name="scripts" /> 实际执行的脚本
            </label>
          )}
          {recipe.parameters_required && recipe.parameters_available && (
            <label>
              <input type="checkbox" name="parameters" /> 运行参数与内嵌数据
            </label>
          )}
          {recipe.inputs.map((i) => (
            <label key={i.name}>
              <input
                type="checkbox"
                name="inputs"
                disabled={!i.available}
                value={i.name}
              />{" "}
              整份输入　{i.name}
              {!i.available ? "（未留存）" : ""}
            </label>
          ))}
        </details>
      )}
      <IncludedData entry={entry} include={include} selected={files} />
      {download && (
        <details>
          <summary>署名与使用条件（可选）</summary>
          <label>
            署名
            <input name="attribution" />
          </label>
          <label>
            使用条件
            <input name="terms" />
          </label>
          {entry.sources.map((s, i) => (
            <small key={i}>
              {s.citation || s.label}　{s.rights || "未注明来源许可"}
            </small>
          ))}
        </details>
      )}
      {entry.retained_from && !download && (
        <label>
          <input name="revise" type="checkbox" />
          作为原个人笔记的新版本
        </label>
      )}
    </>
  );
}

export function EditionActions(props: Props) {
  const { entry, research, select, viewPersonal } = props;
  const [action, setAction] = useState<Action>();
  const [key, setKey] = useState(operationId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const actions: Action[] =
    entry.collection === "personal"
      ? ["copy", "withdraw"]
      : entry.kind === "coding"
        ? ["retain"]
        : ["retain", "edit"];
  actions.push("compare", "history", "export");
  const switchTo = (next?: Action) => {
    setAction(action === next ? undefined : next);
    setKey(operationId());
    setMessage("");
    setError("");
  };
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!action || busy || action === "history" || action === "compare") return;
    const f = new FormData(e.currentTarget);
    const val = (s: string) => String(f.get(s) ?? "").trim() || undefined;
    const choice = {
      id: entry.id,
      include: val("include"),
      ...selectedFiles(f),
    };
    const body =
      action === "retain"
        ? {
            entries: [
              {
                ...choice,
                revises: f.has("revise") ? entry.retained_from : undefined,
              },
            ],
          }
        : action === "edit"
          ? {
              id: entry.id,
              title: val("title"),
              statement: val("statement"),
              scope: val("scope"),
              unresolved: val("unresolved"),
              ...(entry.relations?.length ? { keep_relations: f.has("keep_relations") } : {}),
            }
          : { id: entry.id };
    setBusy(true);
    setError("");
    try {
      if (action === "export") {
        const blob = await request(
          base(research) + "/export",
          {
            method: "POST",
            readOnly: true,
            body: JSON.stringify({
              ...choice,
              attribution: val("attribution"),
              terms: val("terms"),
            }),
          },
          (r) => r.blob(),
        );
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.download =
          "Grammosaic-" +
          entry.title.replace(/[^\p{L}\p{N}_-]/gu, "_").slice(0, 48) +
          "-v" +
          entry.revision +
          ".zip";
        link.href = url;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        switchTo();
        setMessage("已生成第 " + entry.revision + " 版的资料包。");
        return;
      }
      const response = await request<
        Summary | Summary[] | { withdrawn: string }
      >(base(research) + "/" + action, {
        method: "POST",
        body: JSON.stringify({ ...body, operation_id: key }),
      });
      switchTo();
      changed();
      if (Array.isArray(response)) {
        const retention = response[0].retention;
        setMessage(
          "已存入个人笔记" +
            (retention ? "，保留了" + kept[retention] + "。" : "。"),
        );
      } else if ("withdrawn" in response) {
        viewPersonal?.(null);
      } else if (response.target) {
        if (viewPersonal) viewPersonal(null);
        select(response.target);
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="knowledge-controls">
        {actions.map((name) => (
          <button
            type="button"
            key={name}
            className="text-button"
            aria-expanded={action === name}
            disabled={busy}
            onClick={() => switchTo(name)}
          >
            {labels[name]}
          </button>
        ))}
      </div>
      {message && <p role="status">{message}</p>}
      {action === "compare" ? (
        <CompareEditions {...props} />
      ) : action === "history" ? (
        <History {...props} />
      ) : (
        action && (
          <form
            className="knowledge-entry"
            key={action}
            onChange={() => setKey(operationId())}
            onSubmit={submit}
          >
            <fieldset disabled={busy}>
              {(action === "retain" || action === "export") && (
                <Keep entry={entry} download={action === "export"} />
              )}
              {action === "edit" && <Edit entry={entry} />}
              {action === "withdraw" && (
                <p>
                  从个人笔记中删除第 {entry.revision}{" "}
                  版。此版将无法再检索或引用。另存到研究里的独立副本和已导出的文件会保留。
                </p>
              )}
              {action === "copy" && (
                <>
                  <p>保留此版的独立副本。以后撤回个人笔记时，这份副本仍可用。不会改变当前研究的分类或判断。</p>
                  <IncludedData entry={entry} include={entry.retention ?? "note"} />
                </>
              )}
              {error && <span role="alert">{error}</span>}
              <div className="knowledge-controls">
                <button className="text-button" type="submit">
                  {busy
                    ? "处理中…"
                    : action === "export"
                      ? "下载资料包"
                      : action === "withdraw"
                        ? "确认撤回"
                        : action === "edit"
                          ? "保存为新版"
                          : "确认保存"}
                </button>
                <button
                  className="text-button"
                  type="button"
                  onClick={() => switchTo()}
                >
                  取消
                </button>
              </div>
            </fieldset>
          </form>
        )
      )}
    </>
  );
}
